"""Measure how often a robotaxi sighting is really a robotaxi (precision), on a fresh random sample.

The labels collected so far came mostly from the highest-scoring crops, so they say little about the
crops near the map's cutoffs. This script draws a random sample from each score band, day and night,
labels what isn't labeled yet (with llm_label.py), and weights each band by its real size.

  python accuracy_test.py sample           # draw the sample, save accuracy_sample.json
  python llm_label.py --ids accuracy_sample.json --max-dollars 0.70
  python accuracy_test.py report           # precision per cutoff, written to accuracy_report.md
  python accuracy_test.py companies        # the same, per company, written to accuracy_companies.md

What counts as the true answer for a crop, in this order:
  1. your own label on the labeling page;
  2. Claude's label, if it is at least 80% sure and didn't answer "can't tell";
  3. otherwise "unclear". Unclear crops are left out of the main number and shown as a range
     (all unclear = not robotaxi ... all unclear = robotaxi).
"""
import json, math, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collector

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = os.path.join(HERE, "accuracy_sample.json")
REPORT = os.path.join(HERE, "accuracy_report.md")
TRUTH_CONF = 80

BANDS = [("0.80-0.90", 0.80, 0.90), ("0.90-0.95", 0.90, 0.95), ("0.95+", 0.95, 1.01)]
# How many to draw from each band (day, night). Night 0.95+ is small enough to take all of it.
PLAN = {("0.80-0.90", False): 25, ("0.80-0.90", True): 15,
        ("0.90-0.95", False): 20, ("0.90-0.95", True): 15,
        ("0.95+", False): 25, ("0.95+", True): 10_000}

SCORE = "greatest(d.av_score, coalesce(d.cybercab_score, 0))"
LOCAL = ("(d.captured_at AT TIME ZONE CASE WHEN c.city = 'Austin' THEN 'America/Chicago' "
         "ELSE 'America/Los_Angeles' END)")
NIGHT = f"(extract(hour FROM {LOCAL}) >= 18 OR extract(hour FROM {LOCAL}) < 7)"
MODEL_KIND = ("CASE WHEN coalesce(d.cybercab_score, 0) > d.av_score THEN 'cybercab' "
              "WHEN coalesce(d.zoox_prob, 0) >= 0.35 THEN 'zoox' ELSE 'waymo' END")


def band_of(s):
    for name, lo, hi in BANDS:
        if lo <= s < hi:
            return name


def cmd_sample():
    db = collector.DB()
    rows = db.q(f"SELECT d.id, {SCORE}, {NIGHT} FROM detections d JOIN cameras c ON c.id = d.camera_id "
                f"WHERE d.crop_path IS NOT NULL AND {SCORE} >= 0.8").fetchall()
    strata = {}
    for det, s, night in rows:
        strata.setdefault((band_of(float(s)), bool(night)), []).append(det)
    rng = random.Random(20261224)
    out = {"strata": []}
    for (band, night), want in PLAN.items():
        ids = sorted(strata.get((band, night), []))
        pick = ids if want >= len(ids) else rng.sample(ids, want)
        out["strata"].append({"band": band, "night": night, "population": len(ids), "ids": sorted(pick)})
        print(f"{band:10s} {'night' if night else 'day  '}  population {len(ids):5d}  sampled {len(pick)}")
    out["ids"] = sorted(i for s in out["strata"] for i in s["ids"])
    json.dump(out, open(SAMPLE, "w"), indent=1)
    n_un = db.q("SELECT count(*) FROM detections WHERE id = ANY(%s) AND label IS NULL AND llm_label IS NULL",
                (out["ids"],)).fetchone()[0]
    print(f"{len(out['ids'])} crops sampled, {n_un} still need a label -> {SAMPLE}")


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def truth(label, label_kind, llm_label, llm_kind, llm_conf):
    """-> ('robotaxi', kind) / ('not', None) / ('unclear', None) and where it came from."""
    if label == "av":
        return "robotaxi", label_kind, "you"
    if label == "not_av":
        return "not", None, "you"
    if llm_label and llm_label != "cant_tell" and (llm_conf or 0) >= TRUTH_CONF:
        if llm_label == "not_robotaxi":
            return "not", None, "claude"
        return "robotaxi", llm_kind, "claude"
    return "unclear", None, "claude" if llm_label else "none"


def cmd_report():
    sample = json.load(open(SAMPLE))
    db = collector.DB()
    rows = db.q(f"SELECT d.id, {SCORE}, {NIGHT}, d.label, d.label_kind, d.llm_label, d.llm_kind, d.llm_conf, "
                f"{MODEL_KIND}, c.city, d.box_w FROM detections d JOIN cameras c ON c.id = d.camera_id "
                f"WHERE d.id = ANY(%s)", (sample["ids"],)).fetchall()
    by_id = {r[0]: r for r in rows}
    cells = {}   # (band, night) -> counts
    kind_ok = kind_n = 0
    kind_cm = {}
    sources = {}
    for st in sample["strata"]:
        key = (st["band"], st["night"])
        c = cells.setdefault(key, {"pop": st["population"], "real": 0, "not": 0, "unclear": 0})
        for det in st["ids"]:
            r = by_id.get(det)
            if not r:
                continue
            t, kind, src = truth(*r[3:8])
            sources[src] = sources.get(src, 0) + 1
            c[{"robotaxi": "real", "not": "not", "unclear": "unclear"}[t]] += 1
            if t == "robotaxi" and kind:
                kind_n += 1
                kind_ok += kind == r[8]
                kind_cm[(kind, r[8])] = kind_cm.get((kind, r[8]), 0) + 1

    def estimate(keys):
        """Population-weighted precision over the given cells, plus a rough 95% range."""
        pop = sum(cells[k]["pop"] for k in keys)
        p = lo = hi = ci_lo = ci_hi = 0.0
        n_real = n_not = n_unc = 0
        for k in keys:
            c = cells[k]
            w = c["pop"] / pop
            n = c["real"] + c["not"]
            n_all = n + c["unclear"]
            pk = c["real"] / n if n else 0.0
            p += w * pk
            wl, wh = wilson(c["real"], n)
            ci_lo += w * wl; ci_hi += w * wh
            lo += w * (c["real"] / n_all if n_all else 0.0)
            hi += w * ((c["real"] + c["unclear"]) / n_all if n_all else 0.0)
            n_real += c["real"]; n_not += c["not"]; n_unc += c["unclear"]
        return {"pop": pop, "p": p, "ci": (ci_lo, ci_hi), "worst": lo, "best": hi,
                "real": n_real, "not": n_not, "unclear": n_unc}

    lines = ["# Accuracy test: how often a sighting is really a robotaxi", "",
             f"Random sample of {len(sample['ids'])} saved crops scoring 0.8 or higher, drawn by score band and "
             "day/night, then weighted by how many crops each band really has.", "",
             f"True answer: your label first, else Claude's label at {TRUTH_CONF}%+ confidence; anything else is "
             "'unclear' and left out of the main number.", "",
             "Sources of the true answers: " + ", ".join(f"{v} {k}" for k, v in sorted(sources.items())), "",
             "## Precision by cutoff (share of sightings at or above the cutoff that are real robotaxis)", "",
             "| Cutoff | When | Crops in database | Sampled: real / not / unclear | Precision | 95% range | If all unclear were wrong / right |",
             "|---|---|---|---|---|---|---|"]
    order = [b[0] for b in BANDS]
    results = {}
    for ci, (cut_name, lo, _) in enumerate(BANDS):
        bands = order[ci:]
        for label, nights in (("day", [False]), ("night", [True]), ("all", [False, True])):
            keys = [(b, n) for b in bands for n in nights if (b, n) in cells]
            e = estimate(keys)
            results[(lo, label)] = e
            lines.append(f"| {lo:.2f} | {label} | {e['pop']:,} | {e['real']} / {e['not']} / {e['unclear']} | "
                         f"**{e['p']:.0%}** | {e['ci'][0]:.0%}-{e['ci'][1]:.0%} | {e['worst']:.0%} / {e['best']:.0%} |")
    lines += ["", "## By score band (not cumulative)", "",
              "| Band | When | Crops in database | real / not / unclear | Precision |", "|---|---|---|---|---|"]
    for (band, night), c in cells.items():
        n = c["real"] + c["not"]
        lines.append(f"| {band} | {'night' if night else 'day'} | {c['pop']:,} | {c['real']} / {c['not']} / "
                     f"{c['unclear']} | {c['real'] / n:.0%} |" if n else
                     f"| {band} | {'night' if night else 'day'} | {c['pop']:,} | 0 / 0 / {c['unclear']} | - |")
    lines += ["", f"## Which robotaxi (model's guess vs true answer, {kind_n} real robotaxis)", "",
              f"Right type: {kind_ok}/{kind_n} = {kind_ok / max(kind_n, 1):.0%} (unweighted).", "",
              "| True | Model said | Count |", "|---|---|---|"]
    for (t, m), n in sorted(kind_cm.items(), key=lambda kv: -kv[1]):
        lines.append(f"| {t} | {m} | {n} |")
    lines += ["", "Precision is weighted by band size. The 95% range combines each band's Wilson interval, weighted the "
              "same way (on the cautious side); it is wide where few crops were sampled. 'Unclear' includes crops "
              "Claude couldn't judge and any sampled crops that were never labeled. Recall (how many robotaxis the "
              "scores miss) is not measured here."]
    open(REPORT, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))


COMPANIES = os.path.join(HERE, "accuracy_companies.md")
NAMES = {"waymo": "Waymo", "zoox": "Zoox", "cybercab": "Cybercab", "other": "Avride / other"}


def cmd_companies():
    """Accuracy per company: of the crops the model calls Waymo (Zoox, Cybercab), how many really are."""
    sample = json.load(open(SAMPLE))
    db = collector.DB()
    rows = db.q(f"SELECT d.id, {SCORE}, d.label, d.label_kind, d.llm_label, d.llm_kind, d.llm_conf, "
                f"{MODEL_KIND}, c.city FROM detections d JOIN cameras c ON c.id = d.camera_id "
                f"WHERE d.id = ANY(%s)", (sample["ids"],)).fetchall()
    by_id = {r[0]: r for r in rows}
    crops = []   # (score, weight, model_kind, outcome, true_kind, city)
    for st in sample["strata"]:
        w = st["population"] / max(len(st["ids"]), 1)
        for det in st["ids"]:
            r = by_id.get(det)
            if not r:
                continue
            t, kind, _ = truth(*r[2:7])
            if t == "robotaxi" and not kind:   # an old "AV" label with no company: can't check the company
                t = "unclear"
            crops.append((float(r[1]), w, r[7], t, kind, r[8]))
    lines = ["# Accuracy by robotaxi company", "",
             "Same random sample as accuracy_report.md. Each crop is weighted by how many crops its score band "
             "really has, so the shares describe the whole database, not just the sample.", ""]
    for cut in (0.9, 0.8):
        cs = [c for c in crops if c[0] >= cut]
        lines += [f"## Cutoff {cut}: of the sightings the model calls each company, how many really are", "",
                  "| Model says | Sampled: right / wrong company / not robotaxi / unclear | "
                  "Precision (clear crops, weighted) | 95% range |", "|---|---|---|---|"]
        for mk in ("waymo", "zoox", "cybercab"):
            g = [c for c in cs if c[2] == mk]
            if not g:
                continue
            W = sum(c[1] for c in g)
            ok = sum(c[1] for c in g if c[3] == "robotaxi" and c[4] == mk)
            other = sum(c[1] for c in g if c[3] == "robotaxi" and c[4] != mk)
            no = sum(c[1] for c in g if c[3] == "not")
            unc = sum(c[1] for c in g if c[3] == "unclear")
            clear = ok + other + no
            n_ok = sum(1 for c in g if c[3] == "robotaxi" and c[4] == mk)
            n_other = sum(1 for c in g if c[3] == "robotaxi" and c[4] != mk)
            n_no = sum(1 for c in g if c[3] == "not")
            n_unc = sum(1 for c in g if c[3] == "unclear")
            gc = [c for c in g if c[3] != "unclear"]
            if clear:
                p = ok / clear
                n_eff = sum(c[1] for c in gc) ** 2 / sum(c[1] ** 2 for c in gc)   # effective sample size
                lo, hi = wilson(p * n_eff, n_eff)
                pct = f"{p:.1%}" if 0.99 <= p < 1 else f"{p:.0%}"
                lines.append(f"| {NAMES[mk]} | {n_ok} / {n_other} / {n_no} / {n_unc} | **{pct}** | {lo:.0%}-{hi:.0%} |")
            else:
                lines.append(f"| {NAMES[mk]} | 0 / 0 / 0 / {n_unc} | - | - |")
        lines += ["", f"Of the real robotaxis at {cut}+, how many the model gave the right company:", "",
                  "| Really | Sampled | Model said the right company | Model's other answers |", "|---|---|---|---|"]
        for tk in ("waymo", "zoox", "cybercab", "other"):
            g = [c for c in cs if c[3] == "robotaxi" and c[4] == tk]
            if not g:
                continue
            W = sum(c[1] for c in g)
            ok = sum(c[1] for c in g if c[2] == tk)
            wrong = {}
            for c in g:
                if c[2] != tk:
                    wrong[NAMES[c[2]]] = wrong.get(NAMES[c[2]], 0) + 1
            n_ok = sum(1 for c in g if c[2] == tk)
            lines.append(f"| {NAMES[tk]} | {len(g)} | {n_ok} of {len(g)} | "
                         f"{', '.join(f'{v} called {k}' for k, v in wrong.items()) or '-'} |")
        lines.append("")
    out_aus = sum(1 for c in crops if c[2] == "cybercab" and c[5] != "Austin")
    lines += [f"Cybercab calls outside Austin in the sample: {out_aus} (Cybercabs only run in Austin).", "",
              "Robotaxis you labeled before labels had a company count as unclear here. The model has no Avride class, so every Avride counts as a wrong company. Ranges are Wilson "
              "intervals on the sampled counts; they are wide where a company has few sampled crops."]
    open(COMPANIES, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    {"sample": cmd_sample, "report": cmd_report, "companies": cmd_companies}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()
