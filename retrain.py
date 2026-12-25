"""Retrain the robotaxi scorers on labeled camera crops, and test old vs new on cameras neither trained on.

  .venv\\Scripts\\python.exe -E -P retrain.py            train + test, write retrain_report.md (changes nothing live)
  .venv\\Scripts\\python.exe -E -P retrain.py --save     also save the new scorers as probe_v2.npz / kind_v2.npz

Labels used (a crop with a human label uses that; otherwise Claude's):
  robotaxi      your waymo / zoox / cybercab / other / av labels, and Claude's robotaxi labels at 95%+
  not robotaxi  your "not a robotaxi" labels, Claude's "not a robotaxi" at 80%+ (checked by eye: reliable),
                and a random sample of saved crops the old scorer put under 0.3 (the 10% sample of ordinary
                traffic; almost all ordinary cars)
Split: whole cameras go to either training or test (about 20% of cameras are held out), so the test can't be
passed by memorizing a camera's view or the same car seen twice.
Both models score the same saved JPEG crops, so the comparison is like for like.
"""
import argparse, hashlib, json, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import collector  # noqa: E402

CACHE = os.path.join(HERE, "retrain_cache.npz")
KINDS = ["waymo", "zoox", "cybercab", "other"]
LLM_KIND = {"waymo": "waymo", "zoox": "zoox", "cybercab": "cybercab", "other_robotaxi": "other"}


def gather(db, n_easy, seed=7):
    local = ("(d.captured_at AT TIME ZONE CASE WHEN c.city = 'Austin' THEN 'America/Chicago' "
             "ELSE 'America/Los_Angeles' END)")
    night = f"(extract(hour FROM {local}) >= 18 OR extract(hour FROM {local}) < 7)"
    base = (f"SELECT d.id, d.crop_path, d.camera_id, {night}, d.label, d.label_kind, d.llm_label, d.llm_conf "
            f"FROM detections d JOIN cameras c ON c.id = d.camera_id WHERE d.crop_path IS NOT NULL")
    rows = db.q(base + " AND (d.label_source = 'human' OR d.llm_label IS NOT NULL)").fetchall()
    out = []
    for det, path, cam, nt, lab, lkind, llm, conf in rows:
        if lab in ("av",) or lkind:
            y, kind, src = 1, lkind, "you"
        elif lab == "not_av":
            y, kind, src = 0, None, "you"
        elif lab is None and llm in LLM_KIND and conf >= 95:
            y, kind, src = 1, LLM_KIND[llm], "claude"
        elif lab is None and llm == "not_robotaxi" and conf >= 80:
            y, kind, src = 0, None, "claude"
        else:
            continue          # 'unsure', 'can't tell', or Claude not confident enough
        out.append((det, path, cam, bool(nt), y, kind, src))
    db.q("SELECT setseed(%s)", (seed / 100,))
    easy = db.q(base + " AND d.label IS NULL AND d.llm_label IS NULL "
                "AND greatest(d.av_score, coalesce(d.cybercab_score, 0)) < 0.3 ORDER BY random() LIMIT %s",
                (n_easy,)).fetchall()
    out += [(r[0], r[1], r[2], bool(r[3]), 0, None, "low score") for r in easy]
    return [r for r in out if os.path.exists(os.path.join(collector.DATA, r[1]))]


def embed(m, rows, batch=64):
    from PIL import Image
    torch = m.torch
    ids = [r[0] for r in rows]
    if os.path.exists(CACHE):
        z = np.load(CACHE)
        have = dict(zip(z["ids"].tolist(), z["emb"]))
    else:
        have = {}
    todo = [r for r in rows if r[0] not in have]
    print(f"embedding {len(todo)} crops ({len(rows) - len(todo)} cached)", flush=True)
    for i in range(0, len(todo), batch):
        part = todo[i:i + batch]
        with torch.no_grad():
            e = m.clip.encode_image(torch.stack([m.pre(Image.open(os.path.join(collector.DATA, r[1])).convert("RGB"))
                                                 for r in part]))
            e = (e / e.norm(dim=-1, keepdim=True)).numpy()
        for r, v in zip(part, e):
            have[r[0]] = v
        if (i // batch) % 10 == 0:
            print(f"  {min(i + batch, len(todo))}/{len(todo)}", flush=True)
    np.savez(CACHE, ids=np.array(list(have)), emb=np.stack(list(have.values())))
    return np.stack([have[d] for d in ids])


def old_scores(m, E):
    """The live scorers, applied to the same embeddings: (robotaxi score, kind guess)."""
    t = m.text.numpy()
    zs = np.exp(100 * E @ t.T); zs = zs[:, :m.n_av].sum(1) / zs.sum(1)
    pr = 1 / (1 + np.exp(-(E @ m.coef + m.icpt)))
    av = np.sqrt(zs * pr)
    text, n_pos, coef, icpt = m.cc
    cz = np.exp(100 * E @ text.numpy().T); cz = cz[:, :n_pos].sum(1) / cz.sum(1)
    cyb = np.sqrt(cz / (1 + np.exp(-(E @ coef + icpt))))
    text, n_w, coef, icpt = m.brand
    bz = np.exp(100 * E @ text.numpy().T); bz = bz[:, n_w:].sum(1) / bz.sum(1)
    zoox = (bz + 1 / (1 + np.exp(-(E @ coef + icpt)))) / 2
    kind = np.where(cyb > av, "cybercab", np.where(zoox >= 0.35, "zoox", "waymo"))
    return np.maximum(av, cyb), av, cyb, zs, kind


def fit_lr(X, y, C, multi=False):
    from sklearn.linear_model import LogisticRegression
    return LogisticRegression(C=C, max_iter=5000, class_weight="balanced").fit(X, y)


def metrics(score, y, cut):
    flagged = score >= cut
    tp = int((flagged & (y == 1)).sum()); fp = int((flagged & (y == 0)).sum()); pos = int((y == 1).sum())
    return {"flagged": int(flagged.sum()), "precision": tp / max(1, tp + fp), "recall": tp / max(1, pos),
            "false": fp, "missed": pos - tp}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--easy", type=int, default=2000, help="low-score crops to sample as ordinary traffic")
    ap.add_argument("--save", action="store_true", help="save the new scorers (probe_v2.npz, kind_v2.npz)")
    a = ap.parse_args()
    from sklearn.metrics import average_precision_score
    from sklearn.model_selection import GroupKFold

    db = collector.DB()
    rows = gather(db, a.easy)
    m = collector.Models()
    E = embed(m, rows)
    ids = np.array([r[0] for r in rows]); cams = np.array([r[2] for r in rows]); night = np.array([r[3] for r in rows])
    y = np.array([r[4] for r in rows]); kind = np.array([r[5] or "" for r in rows]); src = np.array([r[6] for r in rows])
    hard = src != "low score"
    # Hold out ~20% of cameras, by a hash of the camera id (stable from run to run).
    test = np.array([int(hashlib.md5(c.encode()).hexdigest(), 16) % 5 == 0 for c in cams])
    print(f"{len(rows)} crops: {int(y.sum())} robotaxi, {int((y == 0).sum())} not ({int((~hard).sum())} of them low-score "
          f"ordinary traffic); test = {int(test.sum())} crops from {len(set(cams[test]))} held-out cameras", flush=True)

    old, old_av, old_cyb, zs, old_kind = old_scores(m, E)

    # Choose the new robotaxi scorer by cross-validation on the training cameras only (the test set stays unseen).
    tr = ~test
    variants = {"new probe": lambda p: p, "new probe x zero-shot": lambda p: np.sqrt(p * zs[tr_idx]),
                "new probe, or old Cybercab score": lambda p: np.maximum(p, old_cyb[tr_idx]),
                "new probe x zero-shot, or old Cybercab": lambda p: np.maximum(np.sqrt(p * zs[tr_idx]), old_cyb[tr_idx])}
    cv = {}
    for C in (0.5, 1, 2, 4, 8):
        for name, f in variants.items():
            aps = []
            for fi, (i_tr, i_va) in enumerate(GroupKFold(5).split(E[tr], y[tr], cams[tr])):
                clf = fit_lr(E[tr][i_tr], y[tr][i_tr], C)
                tr_idx = np.where(tr)[0][i_va]
                p = clf.predict_proba(E[tr][i_va])[:, 1]
                hv = hard[tr][i_va]
                aps.append(average_precision_score(y[tr][i_va][hv], f(p)[hv]) if y[tr][i_va][hv].min() == 0 else np.nan)
            cv[(name, C)] = np.nanmean(aps)
    (best_name, best_C), best_ap = max(cv.items(), key=lambda kv: kv[1])
    print(f"picked by cross-validation on training cameras: {best_name}, C={best_C} (avg precision {best_ap:.3f})", flush=True)

    clf = fit_lr(E[tr], y[tr], best_C)
    p_all = clf.predict_proba(E)[:, 1]
    tr_idx = np.arange(len(rows))
    new = variants[best_name](p_all)

    # New type scorer: Waymo / Zoox / Cybercab / Avride, trained on robotaxi crops with a known type.
    kmask = (y == 1) & (kind != "")
    kclf = fit_lr(E[kmask & tr], kind[kmask & tr], 2.0)
    new_kind = kclf.predict(E)

    rep = {"crops": len(rows), "test_crops": int(test.sum()), "test_cameras": len(set(cams[test])),
           "picked": f"{best_name}, C={best_C}", "groups": {}}
    lines = ["# Retraining test: old vs new robotaxi scorer", "",
             f"{len(rows)} labeled crops ({int(y.sum())} robotaxi, {int((y == 0).sum())} not). "
             f"Test: {int(test.sum())} crops from {len(set(cams[test]))} cameras neither model trained on. "
             f"New scorer: {best_name} (C={best_C}), picked by cross-validation on the training cameras.", ""]
    for gname, g in (("all test crops", test), ("flagged crops only (old score >= 0.5)", test & hard),
                     ("day", test & ~night), ("night", test & night)):
        if not g.any() or y[g].sum() == 0:
            continue
        r = {"n": int(g.sum()), "robotaxis": int(y[g].sum())}
        if y[g].min() == 0:
            r["avg_precision"] = {"old": average_precision_score(y[g], old[g]), "new": average_precision_score(y[g], new[g])}
        for cut in (0.8, 0.9):
            r[str(cut)] = {"old": metrics(old[g], y[g], cut), "new": metrics(new[g], y[g], cut)}
        rep["groups"][gname] = r
        lines.append(f"## {gname}: {r['n']} crops, {r['robotaxis']} robotaxis")
        if "avg_precision" in r:
            lines.append(f"- average precision (ranking quality, 1 = perfect): old {r['avg_precision']['old']:.3f}, "
                         f"new {r['avg_precision']['new']:.3f}")
        for cut in ("0.8", "0.9"):
            o, n = r[cut]["old"], r[cut]["new"]
            lines.append(f"- at score >= {cut}: old {o['precision']:.0%} precision, {o['recall']:.0%} recall "
                         f"({o['false']} false, {o['missed']} missed) | new {n['precision']:.0%} precision, "
                         f"{n['recall']:.0%} recall ({n['false']} false, {n['missed']} missed)")
        lines.append("")
    kt = kmask & test
    if kt.any():
        ok_old = float((old_kind[kt] == kind[kt]).mean()); ok_new = float((new_kind[kt] == kind[kt]).mean())
        per = {k: (int((kind[kt] == k).sum()), int(((old_kind == kind) & kt & (kind == k)).sum()),
                   int(((new_kind == kind) & kt & (kind == k)).sum())) for k in KINDS}
        rep["type"] = {"n": int(kt.sum()), "old": ok_old, "new": ok_new, "per_kind": per}
        lines.append(f"## Robotaxi type, {int(kt.sum())} test robotaxis with a known type")
        lines.append(f"- right: old {ok_old:.0%}, new {ok_new:.0%}")
        for k, (n_, o_, w_) in per.items():
            if n_:
                lines.append(f"  - {k}: {n_} crops; old right {o_}, new right {w_}")
    open(os.path.join(HERE, "retrain_report.md"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    json.dump(rep, open(os.path.join(HERE, "retrain_report.json"), "w"), indent=1, default=float)
    print("\n".join(lines))
    if a.save:
        # Final scorers train on every labeled crop, training and test cameras alike.
        full = fit_lr(E, y, best_C); kfull = fit_lr(E[kmask], kind[kmask], 2.0)
        np.savez(os.path.join(HERE, "probe_v2.npz"), coef=full.coef_[0], intercept=full.intercept_[0],
                 variant=best_name, trained_on=len(rows))
        np.savez(os.path.join(HERE, "kind_v2.npz"), coef=kfull.coef_, intercept=kfull.intercept_,
                 classes=kfull.classes_, trained_on=int(kmask.sum()))
        print("saved probe_v2.npz and kind_v2.npz (not used live until switched on)")


if __name__ == "__main__":
    main()
