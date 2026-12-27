"""camprobe map app: a small local web server over the collector's Postgres data.

Run:  ..\\.venv\\Scripts\\python.exe -E -P server.py      then open http://127.0.0.1:8780
(or: powershell -ExecutionPolicy Bypass -File ..\\run_app.ps1)

Only listens on this computer (127.0.0.1). Read-only except for /api/label (your verdict on a sighting:
waymo / zoox / cybercab / av / not_av / unsure) and /api/heading (which way a camera looks).
/label is the keyboard labeling page; its queue shows unlabeled crops, night ones first.

Where the numbers come from
  Robotaxi sightings and passes are read from the dbt marts (analytics_marts.fct_robotaxi_sightings and
  fct_robotaxi_passes, built from the collector's tables by C:\\Users\\gmjus\\camprobe\\dbt and refreshed every
  ~2 minutes by dbt_loop.ps1). The rules (cutoff, Claude trust, Zoox cut, 4-minute pass gap) live there, in one
  place, and are tested on every build. Moving-vehicle totals still come straight from the frames table.
  Labels you set here show up in the counts after the next refresh.
"""
import json
import time
import re, os, sys, urllib.parse
from datetime import timedelta
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import collector  # noqa: E402  (reuses its Postgres connection settings)

DATA = os.environ.get("CAMPROBE_DATA", r"D:\camprobe_data")
PORT = int(os.environ.get("CAMPROBE_APP_PORT", "8780"))
HOST = os.environ.get("CAMPROBE_APP_HOST", "127.0.0.1")        # 0.0.0.0 inside the container
READ_ONLY = os.environ.get("CAMPROBE_READ_ONLY") == "1"         # public server: no labeling or heading edits
PRIVATE = ("/label", "/api/queue", "/api/label_stats")
# Public mode (READ_ONLY): only the time ranges and cutoffs the page offers, answers cached for a minute so
# visitors and bots can't hammer the database, generic error messages, and images limited to robotaxi crops
# and camera snapshots (the 10% sample of ordinary cars stays private).
PUBLIC_HOURS = {"1", "24", "168", "0"}
# Areas the map offers (the server collects Austin only, so its map shows only Austin)
SHOW_AREAS = [a for a in os.environ.get("CAMPROBE_AREAS", "Austin,SF,LA").split(",") if a.strip()]
CACHE, CACHE_SECONDS, CACHE_MAX = {}, 60, 400
IMG_RE = re.compile(r"^(crops|frames)/[A-Za-z0-9_./-]+\.jpg$")   # 8765 belongs to the trading terminal (its phone link)
GAP = timedelta(minutes=4)
STREAK_GAP = timedelta(minutes=5)   # passes less than this apart form one streak (the map's "x3" counter)
os.environ.setdefault("CAMPROBE_DB", "postgres")


def db():
    return collector.DB()


KINDS = ("all", "waymo", "zoox", "avride", "cybercab", "other")   # the map's vehicle filter; other = a robotaxi you labeled as none of these
# A sighting's kind: Cybercab if its Cybercab score beats its sensor-kit score; otherwise Waymo, Zoox or Avride by
# the brand scorer (avride_prob when it is the largest of the three, else Zoox at zoox_prob >= 0.35, else Waymo).
# The model's guess, and the kind the map uses: your label when you gave one, otherwise the guess.
# Zoox cut at 0.35, not 0.5: checking crops by eye, real Zoox often scored 0.35-0.5 and Waymos below 0.35.
MODEL_KIND_SQL = ("CASE WHEN coalesce(d.cybercab_score, 0) > d.av_score THEN 'cybercab' "
                  "WHEN coalesce(d.avride_prob, 0) >= greatest(coalesce(d.zoox_prob, 0), "
                  "1 - coalesce(d.zoox_prob, 0) - coalesce(d.avride_prob, 0)) THEN 'avride' "
                  "WHEN coalesce(d.zoox_prob, 0) >= 0.35 THEN 'zoox' ELSE 'waymo' END")
# LLM layer (llm_label.py): Claude labels saved crops with a 0-100 confidence. The map trusts a label only at
# LLM_CONF or above and only where you haven't labeled the crop; below that the crop waits for you.
# Order of trust: your label, then a confident LLM label, then the scores.
LLM_CONF = 95
LLM_TRUST = f"(d.label IS NULL AND coalesce(d.llm_conf, 0) >= {LLM_CONF} AND coalesce(d.llm_label, 'cant_tell') <> 'cant_tell')"
KIND_SQL = f"coalesce(d.label_kind, CASE WHEN {LLM_TRUST} THEN d.llm_kind END, {MODEL_KIND_SQL})"


MARTS = "analytics_marts"
CUTOFFS = (0.8, 0.9, 0.95)   # the cutoffs dbt builds (map_cutoffs in dbt/dbt_project.yml)


def check_cutoff(cutoff):
    c = min(CUTOFFS, key=lambda x: abs(x - cutoff))
    if abs(c - cutoff) > 1e-9:
        raise ValueError("min must be one of " + ", ".join(map(str, CUTOFFS)))
    return c


def mart_rows(conn, table, cols, hours, cutoff, camera=None, kind="all", time_col="captured_at"):
    sql = f"SELECT {cols} FROM {MARTS}.{table} WHERE cutoff = %s"
    args = [cutoff]
    if kind != "all":
        sql += " AND kind = %s"; args.append(kind)
    if hours:
        sql += f" AND {time_col} >= now() - %s * interval '1 hour'"; args.append(hours)
    if camera:
        sql += " AND camera_id = %s"; args.append(camera)
    return conn.q(sql + f" ORDER BY camera_id, {time_col}", args).fetchall()


def per_camera(conn, hours, cutoff, camera=None, kind="all"):
    """{camera: (passes, sightings, last_seen, best, travel counts, kinds, streak, last_kind)} from the dbt marts.
    Passes come from fct_robotaxi_passes (one definition, tested on every build); the vehicle filter keeps the
    passes of that kind, so the per-company numbers always add up to "All robotaxis".
    streak = passes in the latest run of sighting frames that are each less than STREAK_GAP apart."""
    sight = mart_rows(conn, "fct_robotaxi_sightings", "camera_id, frame_id, captured_at, robotaxi_score, crop_path",
                      hours, cutoff, camera, kind)
    passes = mart_rows(conn, "fct_robotaxi_passes", "camera_id, frame_id, passed_at, kind, travel",
                       hours, cutoff, camera, kind, "passed_at")
    out = {}
    new_in_frame = {}
    for cam, frame, t, k, tr in passes:
        o = out.setdefault(cam, {"passes": 0, "travel": {}, "kinds": {}, "last_kind": None})
        o["passes"] += 1
        tr = tr or "unknown"
        o["travel"][tr] = o["travel"].get(tr, 0) + 1
        o["kinds"][k] = o["kinds"].get(k, 0) + 1
        o["last_kind"] = k
        new_in_frame[frame] = new_in_frame.get(frame, 0) + 1
    frames = {}
    for cam, frame, t, score, crop in sight:
        o = out.setdefault(cam, {"passes": 0, "travel": {}, "kinds": {}, "last_kind": None})
        o["sightings"] = o.get("sightings", 0) + 1
        o["last"] = t
        if crop and (o.get("best") is None or score > o["best"][0]):
            o["best"] = (score, crop)
        frames.setdefault(cam, {})[frame] = t
    for cam, fr in frames.items():
        streak, prev = 0, None
        for frame, t in sorted(fr.items(), key=lambda kv: (kv[1], kv[0])):
            new = new_in_frame.get(frame, 0)
            streak = new if prev is None or t - prev > STREAK_GAP else streak + new
            prev = t
        out[cam]["streak"] = streak
    return {cam: (o["passes"], o.get("sightings", 0), o.get("last"), o.get("best"), o["travel"], o["kinds"],
                  o.get("streak", 0), o["last_kind"]) for cam, o in out.items()}


def built_at(conn):
    r = conn.q(f"SELECT max(built_at) FROM {MARTS}.fct_robotaxi_sightings").fetchone()
    return r[0].isoformat() if r and r[0] else None


def with_compass(travel, heading):
    """{'toward': 3, ...} -> {'S': 3, ...} when the camera's heading is known."""
    if heading is None:
        return None
    out = {}
    for k, n in travel.items():
        c = collector.travel_compass(k, heading) or ("crossing" if k in ("across",) else "unknown")
        out[c] = out.get(c, 0) + n
    return out


def density():
    """Census jobs and resident workers per square mile on the map's grid squares (dbt: agg_density_grid)."""
    rows = db().q(f"SELECT lat_min, lat_max, lon_min, lon_max, jobs_per_sq_mi, residents_per_sq_mi, jobs, "
                  f"resident_workers FROM {MARTS}.agg_density_grid").fetchall()
    return {"cells": [[float(a), float(b), float(c), float(d), int(e), int(f), int(g), int(h)]
                      for a, b, c, d, e, f, g, h in rows],
            "source": "US Census Bureau LEHD LODES 2024: jobs located in each block, and workers who live there"}


def footprint():
    """Where each company has been seen, per half-mile square with a working camera (dbt: agg_company_footprint)."""
    rows = db().q(f"SELECT kind, gi, gj, lat_min, lat_max, lon_min, lon_max, cameras, frames, passes "
                  f"FROM {MARTS}.agg_company_footprint").fetchall()
    return {"cells": [[k, gi, gj, float(a), float(b), float(c), float(d), int(n), int(f), int(p)]
                      for k, gi, gj, a, b, c, d, n, f, p in rows]}


def summary(hours, cutoff, kind="all"):
    conn = db()
    cams = conn.q("SELECT id, city, name, lat, lon, street, city_name, state, zip, kind, heading_deg FROM cameras "
                  "WHERE enabled OR id IN (SELECT DISTINCT camera_id FROM detections)").fetchall()
    cutoff = check_cutoff(cutoff)
    per = per_camera(conn, hours, cutoff, kind=kind)
    # moving vehicles seen per camera in the same window, for the AV share of traffic. Time ranges up to 7 days
    # read the raw frames (always kept that long); "All" reads dbt's permanent hourly rollup, because raw frames
    # older than CAMPROBE_KEEP_ROWS_DAYS are deleted by the retention job.
    span = conn.q(f"SELECT min(first_frame_at), (SELECT max(captured_at) FROM frames), sum(frames)::bigint "
                  f"FROM {MARTS}.agg_camera_traffic_hourly").fetchone()
    if hours:
        moving = dict(conn.q("SELECT camera_id, sum(n_new) FROM frames WHERE captured_at >= now() - %s * interval '1 hour' "
                             "GROUP BY camera_id", (hours,)).fetchall())
    else:
        moving = dict(conn.q(f"SELECT camera_id, sum(moving_vehicles)::bigint FROM {MARTS}.agg_camera_traffic_hourly "
                             f"GROUP BY camera_id").fetchall())
    out = []
    for c in cams:
        if c[1] not in SHOW_AREAS:
            continue
        p, s, last, best, travel, kinds, streak, last_kind = per.get(c[0], (0, 0, None, None, {}, {}, 0, None))
        out.append({"id": c[0], "area": c[1], "name": c[2], "lat": c[3], "lon": c[4], "street": c[5],
                    "city": c[6], "state": c[7], "zip": c[8], "kind": c[9], "passes": p, "sightings": s,
                    "heading": c[10], "travel": travel, "compass": with_compass(travel, c[10]),
                    "cybercab": kinds.get("cybercab", 0), "waymo": kinds.get("waymo", 0),
                    "zoox": kinds.get("zoox", 0), "avride": kinds.get("avride", 0), "other": kinds.get("other", 0), "moving": int(moving.get(c[0]) or 0),
                    "last_seen": last.isoformat() if last else None, "streak": streak, "last_kind": last_kind,
                    "best_crop": best[1] if best else None, "best_score": round(best[0], 2) if best else None})
    tot = {"passes": sum(x["passes"] for x in out), "sightings": sum(x["sightings"] for x in out),
           "cybercab": sum(x["cybercab"] for x in out),
           "waymo": sum(x["waymo"] for x in out), "zoox": sum(x["zoox"] for x in out), "avride": sum(x["avride"] for x in out),
           "other": sum(x["other"] for x in out), "moving": sum(x["moving"] for x in out),
           "cameras_with_av": sum(1 for x in out if x["passes"]), "cameras": len(out),
           "last_seen": max((x["last_seen"] for x in out if x["last_seen"]), default=None),
           "collecting_since": span[0].isoformat() if span[0] else None,
           "latest_frame": span[1].isoformat() if span[1] else None, "frames": span[2], "counts_built_at": built_at(conn)}
    conn.conn.close()
    fleet = json.load(open(os.path.join(HERE, "fleet.json"), encoding="utf-8"))
    fleet.pop("_about", None)
    return {"totals": tot, "cameras": out, "hours": hours, "cutoff": cutoff, "kind": kind, "fleet": fleet, "read_only": READ_ONLY, "areas": SHOW_AREAS}


def camera_detail(cam, hours, cutoff, kind="all"):
    conn = db()
    cutoff = check_cutoff(cutoff)
    p = per_camera(conn, hours, cutoff, cam, kind).get(cam, (0, 0, None, None, {}, {}, 0, None))
    rows = mart_rows(conn, "fct_robotaxi_sightings",
                     "detection_id, camera_id, frame_id, captured_at, robotaxi_score, box_w, crop_path, human_label, "
                     "travel, travel_source, facing, null, kind", hours, cutoff, cam, kind)
    heading = conn.q("SELECT heading_deg FROM cameras WHERE id=%s", (cam,)).fetchone()[0]
    frame = conn.q("SELECT saved_path FROM frames WHERE camera_id=%s AND saved_path IS NOT NULL "
                   "ORDER BY captured_at DESC LIMIT 1", (cam,)).fetchone()
    rows = sorted(rows, key=lambda r: r[3], reverse=True)[:60]
    conn.conn.close()
    return {"camera": cam, "passes": p[0], "travel": p[4], "heading": heading, "cybercab": p[5].get("cybercab", 0),
            "waymo": p[5].get("waymo", 0), "zoox": p[5].get("zoox", 0), "avride": p[5].get("avride", 0), "other": p[5].get("other", 0),
            "compass": with_compass(p[4], heading), "frame": frame[0] if frame else None, "sightings": [
        {"id": r[0], "time": r[3].isoformat(), "score": round(r[4], 2), "box_w": r[5], "crop": r[6], "label": r[7],
         "travel": r[8], "source": r[9], "facing": r[10], "kind": r[12],
         "compass": collector.travel_compass(r[8], heading) if r[8] else None}
        for r in rows]}


def wilson(x, n, z=1.96):
    """95% range for a share x/n (Wilson score interval)."""
    if not n:
        return None, None
    p = x / n
    d = 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def crash_rates():
    """Austin robotaxi crashes (NHTSA reports) against our camera passes (dbt: agg_av_crash_vs_exposure,
    agg_av_crash_rates, fct_av_crashes). The range is for the crash share only: pass shares come from
    thousands of passes, so their own uncertainty is much smaller."""
    conn = db()
    rows = conn.q(f"SELECT kind, crash_months_from, crash_months_to, crashes, crash_share_pct, passes, "
                  f"pass_share_pct, crash_to_pass_ratio FROM {MARTS}.agg_av_crash_vs_exposure").fetchall()
    if not rows:
        conn.conn.close()
        return {"rows": [], "monthly": []}
    frm, to = rows[0][1], rows[0][2]
    extra = {k: (s, i) for k, s, i in conn.q(
        f"SELECT coalesce(our_kind, CASE WHEN company = 'Tesla' THEN 'tesla_model_y' ELSE lower(company) END), "
        f"count(*) FILTER (WHERE robotaxi_was_stopped), count(*) FILTER (WHERE has_injury) "
        f"FROM {MARTS}.fct_av_crashes WHERE incident_month BETWEEN %s AND %s "
        f"AND company IN ('Waymo', 'Zoox', 'Tesla') GROUP BY 1", (frm, to)).fetchall()}
    days = conn.q(f"SELECT min(local_date), max(local_date), count(DISTINCT local_date) FROM {MARTS}.fct_robotaxi_passes "
                  f"WHERE cutoff = 0.9 AND area = 'Austin'").fetchone()
    monthly = conn.q(f"SELECT month, kind, crashes, passes_est, crashes_per_1000_passes FROM {MARTS}.agg_av_crash_rates "
                     f"WHERE crashes_per_1000_passes IS NOT NULL ORDER BY month, kind").fetchall()
    conn.conn.close()
    n = sum(r[3] for r in rows if r[5] is not None)
    out = []
    for k, _, _, crashes, cshare, passes, pshare, ratio in rows:
        lo = hi = None
        if passes and pshare:
            a, b = wilson(crashes, n)
            lo, hi = round(a / (float(pshare) / 100), 2), round(b / (float(pshare) / 100), 2)
        st, inj = extra.get(k, (0, 0))
        out.append({"kind": k, "crashes": crashes, "crash_share": float(cshare) if cshare is not None else None,
                    "passes": passes, "pass_share": float(pshare) if pshare is not None else None,
                    "ratio": float(ratio) if ratio is not None else None, "lo": lo, "hi": hi,
                    "stopped": st, "injury": inj})
    order = {"waymo": 0, "zoox": 1, "avride": 2, "cybercab": 3, "tesla_model_y": 4}
    out.sort(key=lambda r: order.get(r["kind"], 9))
    return {"crash_from": frm.isoformat(), "crash_to": to.isoformat(),
            "pass_from": days[0].isoformat() if days[0] else None, "pass_to": days[1].isoformat() if days[1] else None,
            "pass_days": days[2], "rows": out,
            "monthly": [{"month": m.isoformat(), "kind": k, "crashes": c, "passes_est": int(p) if p is not None else None,
                         "per_1000": float(r)} for m, k, c, p, r in monthly]}


def set_heading(cam, heading):
    if heading is not None:
        heading = float(heading) % 360
    conn = db()
    conn.q("UPDATE cameras SET heading_deg=%s WHERE id=%s", (heading, cam))
    conn.conn.commit(); conn.conn.close()


LABELS = ("av", "not_av", "unsure", "waymo", "zoox", "avride", "cybercab", "other")


def set_label(det_id, label):
    """waymo / zoox / cybercab / other store label 'av' plus which one it is; null clears the label."""
    if label not in LABELS + (None,):
        raise ValueError("label must be one of " + ", ".join(LABELS) + " or null")
    kind = label if label in ("waymo", "zoox", "avride", "cybercab", "other") else None
    conn = db()
    conn.q("UPDATE detections SET label=%s, label_kind=%s, label_source=%s, "
           "labeled_at=CASE WHEN %s THEN now() END WHERE id=%s",
           ("av" if kind else label, kind, "human" if label else None, label is not None, det_id))
    conn.conn.commit(); conn.conn.close()


# Local time at the camera, and night = 6 pm to 7 am there (December: dark by about 5:45 pm in Austin).
LOCAL_SQL = ("(d.captured_at AT TIME ZONE CASE WHEN c.city = 'Austin' THEN 'America/Chicago' "
             "ELSE 'America/Los_Angeles' END)")
NIGHT_SQL = f"(extract(hour FROM {LOCAL_SQL}) >= 18 OR extract(hour FROM {LOCAL_SQL}) < 7)"
SCORE_SQL = "greatest(d.av_score, coalesce(d.cybercab_score, 0))"


def label_queue(when, cutoff, area, limit=40, exclude=(), source="you"):
    """Unlabeled saved crops for the labeling page, highest score first.
    source "you": the crops the LLM hasn't confidently labeled (the ones that need you).
    source "llm": crops the LLM labeled at LLM_CONF or above, to spot-check whether its confidence holds up."""
    sql = (f"SELECT d.id, d.camera_id, c.name, coalesce(c.street, ''), {LOCAL_SQL}, {SCORE_SQL}, d.av_score, "
           f"coalesce(d.cybercab_score, 0), d.zoox_prob, d.box_w, d.crop_path, {MODEL_KIND_SQL}, {NIGHT_SQL}, d.travel, "
           f"d.llm_label, d.llm_conf, d.llm_reason "
           f"FROM detections d JOIN cameras c ON c.id = d.camera_id "
           f"WHERE d.crop_path IS NOT NULL AND d.label IS NULL AND {SCORE_SQL} >= %s "
           f"AND {'' if source == 'llm' else 'NOT '}{LLM_TRUST}")
    args = [cutoff]
    if when == "night":
        sql += f" AND {NIGHT_SQL}"
    elif when == "day":
        sql += f" AND NOT {NIGHT_SQL}"
    if area != "all":
        sql += " AND c.city = %s"; args.append(area)
    if exclude:
        sql += " AND d.id <> ALL(%s)"; args.append(list(exclude))
    conn = db()
    rows = conn.q(sql + f" ORDER BY {SCORE_SQL} DESC, d.id DESC LIMIT %s", args + [limit]).fetchall()
    left = conn.q(sql.replace(sql[:sql.index(" FROM detections")], "SELECT count(*)"), args).fetchone()[0]
    conn.conn.close()
    return {"left": left, "items": [
        {"id": r[0], "camera": r[1], "name": r[2], "street": r[3], "local": r[4].strftime("%a %b %-d, %-I:%M %p")
         if os.name != "nt" else r[4].strftime("%a %b %#d, %#I:%M %p"), "score": round(r[5], 2),
         "av": round(r[6], 2), "cybercab": round(r[7], 2), "zoox": None if r[8] is None else round(r[8], 2),
         "box_w": r[9], "crop": r[10], "guess": r[11], "night": r[12], "travel": r[13],
         "llm": None if r[14] is None else {"label": r[14], "conf": round(r[15]), "reason": r[16]}} for r in rows]}


def label_stats():
    """How the scores hold up against your labels, day vs night: share of labeled crops that were robotaxis."""
    conn = db()
    rows = conn.q(f"SELECT {NIGHT_SQL}, d.label, d.label_kind, {SCORE_SQL}, {MODEL_KIND_SQL} "
                  f"FROM detections d JOIN cameras c ON c.id = d.camera_id "
                  f"WHERE d.label IN ('av', 'not_av') AND d.label_source = 'human'").fetchall()
    today = conn.q("SELECT count(*) FROM detections WHERE label_source = 'human' AND labeled_at >= now() - interval '24 hours'").fetchone()[0]
    # The LLM layer: how much it has labeled, how much it trusted, and how it compares with your labels.
    llm = conn.q(f"SELECT count(*), count(*) FILTER (WHERE coalesce(d.llm_conf, 0) >= {LLM_CONF} "
                 f"AND d.llm_label <> 'cant_tell') FROM detections d WHERE d.llm_label IS NOT NULL").fetchone()
    pairs = conn.q("SELECT d.llm_label, d.llm_conf, d.label, d.label_kind FROM detections d "
                   "WHERE d.llm_label IS NOT NULL AND d.llm_label <> 'cant_tell' AND d.label IN ('av', 'not_av') "
                   "AND d.label_source = 'human'").fetchall()
    conn.conn.close()
    out = {"labeled": len(rows), "last_24h": today, "kinds": {}, "by_time": {},
           "llm": {"labeled": llm[0], "trusted": llm[1], "conf": LLM_CONF, "checked": {}}}
    for lab, conf, human, hkind in pairs:
        # Agree: both say not a robotaxi, or both say robotaxi and (if you gave a type) the same type.
        if human == "not_av":
            agree = lab == "not_robotaxi"
        else:
            agree = lab != "not_robotaxi" and (hkind is None or {"other_robotaxi": "other"}.get(lab, lab) == hkind)
        b = out["llm"]["checked"].setdefault("trusted" if conf >= LLM_CONF else "below", {"n": 0, "agree": 0})
        b["n"] += 1; b["agree"] += agree
    for night, label, kind, score, guess in rows:
        if kind:
            out["kinds"][kind] = out["kinds"].get(kind, 0) + 1
        t = out["by_time"].setdefault("night" if night else "day", {})
        for cut in (0.5, 0.8, 0.9):
            if score >= cut:
                b = t.setdefault(str(cut), {"n": 0, "robotaxi": 0, "kind_known": 0, "kind_right": 0})
                b["n"] += 1; b["robotaxi"] += label == "av"
                if kind:
                    b["kind_known"] += 1; b["kind_right"] += kind == guess
    return out


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "max-age=3600" if ctype == "image/jpeg" else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            hours = float(q.get("hours", "24")) or None
            cutoff = float(q.get("min", "0.9"))
            kind = q.get("kind", "all")
            if kind not in KINDS:
                raise ValueError("kind must be one of " + ", ".join(KINDS))
            if READ_ONLY and u.path in PRIVATE:
                return self.send(404, b"not found", "text/plain")
            if READ_ONLY and u.path.startswith("/api/"):
                if q.get("hours", "24") not in PUBLIC_HOURS:
                    raise ValueError("hours must be 1, 24, 168 or 0")
                hit = CACHE.get((u.path, q.get("hours", "24"), q.get("min", "0.9"), kind, q.get("id")))
                if hit and time.time() - hit[0] < CACHE_SECONDS:
                    return self.send(200, hit[1])
            if u.path == "/":
                return self.send(200, open(os.path.join(HERE, "index.html"), "rb").read(), "text/html; charset=utf-8")
            if u.path == "/label":
                return self.send(200, open(os.path.join(HERE, "label.html"), "rb").read(), "text/html; charset=utf-8")
            if u.path == "/api/queue":
                ex = [int(x) for x in q.get("exclude", "").split(",") if x.strip().isdigit()]
                return self.send(200, label_queue(q.get("when", "night"), float(q.get("min", "0.5")),
                                                  q.get("area", "all"), int(q.get("limit", "40")), ex,
                                                  "llm" if q.get("source") == "llm" else "you"))
            if u.path == "/api/label_stats":
                return self.send(200, label_stats())
            api = {"/api/footprint": lambda: footprint(), "/api/density": lambda: density(),
                   "/api/summary": lambda: summary(hours, cutoff, kind), "/api/crashes": lambda: crash_rates(),
                   "/api/camera": lambda: camera_detail(q["id"], hours, cutoff, kind)}
            if u.path in api:
                body = api[u.path]()
                if READ_ONLY:
                    if len(CACHE) >= CACHE_MAX:
                        CACHE.clear()
                    CACHE[(u.path, q.get("hours", "24"), q.get("min", "0.9"), kind, q.get("id"))] = (time.time(), body)
                return self.send(200, body)
            if u.path.startswith("/img/"):
                rel = urllib.parse.unquote(u.path[5:])
                if READ_ONLY and not public_image(rel):
                    return self.send(404, b"not found", "text/plain")
                rel = rel.replace("/", os.sep)
                full = os.path.realpath(os.path.join(DATA, rel))
                if not full.startswith(os.path.realpath(DATA) + os.sep) or not os.path.isfile(full):
                    return self.send(404, b"not found", "text/plain")
                return self.send(200, open(full, "rb").read(), "image/jpeg")
            self.send(404, b"not found", "text/plain")
        except Exception as e:
            if READ_ONLY:
                print(f"error on {self.path}: {e!r}", flush=True)
                return self.send(400 if isinstance(e, (ValueError, KeyError)) else 500, {"error": "bad request"})
            self.send(500, {"error": repr(e)})

    def do_POST(self):
        if READ_ONLY or self.path not in ("/api/label", "/api/heading"):
            return self.send(404, b"not found", "text/plain")
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            if self.path == "/api/heading":
                set_heading(body["id"], body.get("heading"))
            else:
                set_label(int(body["id"]), body.get("label"))
            self.send(200, {"ok": True})
        except Exception as e:
            self.send(400, {"error": repr(e)})


def public_image(rel):
    """Public mode serves a crop only if it is a robotaxi sighting on the map, plus camera snapshots."""
    if not IMG_RE.match(rel) or ".." in rel:
        return False
    if rel.startswith("frames/"):
        return True
    conn = db()
    try:
        return conn.q(f"SELECT 1 FROM {MARTS}.fct_robotaxi_sightings WHERE replace(crop_path, chr(92), '/') = %s "
                      "LIMIT 1", (rel,)).fetchone() is not None
    finally:
        conn.conn.close()


def ensure_columns():
    """label_kind: which robotaxi you said it was; llm_*: the LLM layer's label (see llm_label.py)."""
    conn = db()
    for col in ("label_kind text", "llm_label text", "llm_kind text", "llm_conf real", "llm_reason text",
                "llm_model text", "llm_at timestamptz"):
        conn.q(f"ALTER TABLE detections ADD COLUMN IF NOT EXISTS {col}")
    conn.conn.commit(); conn.conn.close()


if __name__ == "__main__":
    if not READ_ONLY:      # public mode connects as a read-only user; the collector adds these columns anyway
        ensure_columns()
    print(f"camprobe map: http://{HOST}:{PORT}{'  (read-only)' if READ_ONLY else ''}  (Ctrl+C to stop)", flush=True)
    ThreadingHTTPServer((HOST, PORT), H).serve_forever()
