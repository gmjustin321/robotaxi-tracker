"""camprobe collector: grab traffic-camera frames on a schedule, crop every
vehicle, score how AV-like it looks, and record it all in a database.

Commands
  python -E -P collector.py init          create the database and tables
  python -E -P collector.py cameras       refresh the camera list from the open sources
  python -E -P collector.py build-probe   train the small AV scorer from the reference photos
  python -E -P collector.py run           collect forever (Ctrl+C to stop)
  python -E -P collector.py run --once    one cycle, then exit (add --only CT- for just the video cameras)
  python -E -P collector.py geocode       add street / city / state / ZIP to cameras missing them
  python -E -P collector.py stats         counts so far
  python -E -P collector.py backfill-direction   add travel direction to likely-AV sightings saved earlier
  python -E -P collector.py build-cybercab       first Cybercab scorer, from press photos (now train_cybercab_camera.py)
  python -E -P collector.py backfill-cybercab    add the Cybercab score to crops saved earlier (--all: re-score all)
  python -E -P collector.py build-brand          train the Waymo-or-Zoox scorer from refs
  python -E -P collector.py backfill-brand       add Waymo-or-Zoox to crops saved earlier
  python -E -P collector.py backfill-av          re-score saved crops with the current robotaxi and brand scorers

Settings (environment variables, all optional)
  CAMPROBE_DATA    where crops and frames go        default: %USERPROFILE%\\camprobe_data
  CAMPROBE_DB      "postgres" (default) or "sqlite:<file>"
  PGHOST PGPORT PGUSER PGDATABASE PGPASSWORD   standard Postgres settings
                   (defaults localhost / 5432 / postgres / camprobe; the password is read
                    from PGPASSWORD, or from your saved user environment if this window
                    was opened before you set it)
  CAMPROBE_DEPS    extra folder to import Python packages from
  CAMPROBE_FFMPEG  path to ffmpeg.exe (for video cameras)

What gets stored
  * one row per frame and one row per vehicle seen (box, size, scores)
  * a vehicle that has not moved since the previous frame (parked) is skipped
  * crop images are saved for every vehicle that scores as possibly-AV, plus a
    random sample of the rest (negatives for training): CAMPROBE_SAMPLE, default 0.10
  * one downscaled full frame per camera every 3 hours (CAMPROBE_FULL_EVERY_S), and any frame with a car scoring >= 0.9
Nothing here reads licence plates; crops are whole vehicles for labelling.
"""
import argparse, concurrent.futures as cf, csv, datetime as dt, email.utils, hashlib, io
import json, os, random, subprocess, sys, tempfile, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
if os.environ.get("CAMPROBE_DEPS"):
    sys.path.insert(0, os.environ["CAMPROBE_DEPS"])

DATA = os.environ.get("CAMPROBE_DATA") or os.path.join(os.path.expanduser("~"), "camprobe_data")
UA = {"User-Agent": "camprobe/0.2 (research; low-rate)"}
SOURCES = {
    "caltrans_d4": "https://cwwp2.dot.ca.gov/data/d4/cctv/cctvStatusD04.json",
    "caltrans_d7": "https://cwwp2.dot.ca.gov/data/d7/cctv/cctvStatusD07.json",
    "austin": "https://data.austintexas.gov/resource/b4k4-adkb.json?$limit=5000",
}
# AV service areas (coarse boxes)
ZONES = {
    "SF": lambda lat, lon, county: county == "San Francisco",
    "LA": lambda lat, lon, county: 33.94 <= lat <= 34.11 and -118.52 <= lon <= -118.23,
    "Austin": lambda lat, lon, county: 30.21 <= lat <= 30.33 and -97.79 <= lon <= -97.69,
}
MIN_CROP_W = 40          # narrower cars can't show roof sensors
MIN_VIDEO_H = 480        # video cameras below this are switched off automatically
CANDIDATE = 0.50         # av_score above this always keeps the crop
FRAME_CANDIDATE = 0.90   # av_score above this also keeps the whole frame (full frames are ~180 KB each)
FULL_EVERY_S = int(os.environ.get("CAMPROBE_FULL_EVERY_S", str(3 * 3600)))  # context frame per camera
SAMPLE = float(os.environ.get("CAMPROBE_SAMPLE", "0.10"))
VEH = {2: "car", 5: "bus", 7: "truck"}
BURST_FRAMES, BURST_FPS = 6, 8   # video: a 0.6-second clip, so moving AVs can be followed frame to frame
# Which way a car faces in a still crop (CLIP, no training). Front = coming toward the camera.
FACING = {
    "front": ["a photo of the front of a car", "a car facing the camera, headlights and grille visible",
              "a car driving toward the camera"],
    "back": ["a photo of the back of a car", "the rear of a car with tail lights and license plate",
             "a car driving away from the camera"],
    "side": ["a side view of a car", "a car seen from the side, driving across the frame", "a profile view of a car"],
}
TRAVEL_FROM_FACING = {"front": "toward", "back": "away", "side": "across"}
# Tesla Cybercab: no roof sensors, so it gets its own score from its shape (two seats, no mirrors, teardrop roof).
CYBERCAB_POS = ["a photo of a Tesla Cybercab", "a small two-seat Tesla robotaxi with no side mirrors",
                "a small futuristic two-door coupe with a sloping teardrop roof and butterfly doors"]
CYBERCAB_NEG = ["a photo of a Tesla Model Y", "a photo of a Tesla Model 3", "a Tesla Cybertruck",
                "an ordinary sedan", "an SUV", "a small hatchback", "a sports car", "a minivan"]
# Waymo or Zoox: for vehicles the sensor-kit score caught. zoox_prob is the chance it's a Zoox.
BRAND_WAYMO = ["a Waymo robotaxi, a white Jaguar I-Pace SUV with a sensor dome on the roof",
               "a white electric SUV with a large lidar dome on its roof and sensors on the fenders",
               "a Waymo self-driving minivan with a roof sensor dome",
               "a Waymo Zeekr robotaxi, a tall boxy electric van with roof sensors"]
BRAND_ZOOX = ["a Zoox robotaxi, a boxy carriage-shaped pod with no hood and sensors on all four roof corners",
              "a symmetrical driverless shuttle pod that looks the same from the front and the back",
              "a small boxy driverless pod with a flat face and black sensor towers on its corners",
              "a Toyota Highlander SUV test car with Zoox sensors on the roof"]
COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]

# --------------------------------------------------------------------- database
DDL_PG = """
CREATE TABLE IF NOT EXISTS cameras (
  id text PRIMARY KEY, source text, city text, name text, lat double precision,
  lon double precision, kind text, url text, enabled boolean DEFAULT true,
  width int, height int, fail_count int DEFAULT 0, last_ok timestamptz, last_etag text,
  updated_at timestamptz DEFAULT now());
CREATE TABLE IF NOT EXISTS frames (
  id bigserial PRIMARY KEY, camera_id text REFERENCES cameras(id),
  captured_at timestamptz NOT NULL, image_time timestamptz, width int, height int,
  sha1 text, brightness real, n_vehicles int, n_new int, saved_path text);
CREATE TABLE IF NOT EXISTS detections (
  id bigserial PRIMARY KEY, frame_id bigint REFERENCES frames(id), camera_id text,
  captured_at timestamptz, cls text, conf real, x1 int, y1 int, x2 int, y2 int,
  box_w int, box_h int, crop_path text, clip_zero_shot real, clip_probe real, av_score real,
  label text, label_source text, labeled_at timestamptz);
CREATE INDEX IF NOT EXISTS det_score ON detections (av_score DESC);
CREATE INDEX IF NOT EXISTS det_label ON detections (label);
CREATE INDEX IF NOT EXISTS det_cam_time ON detections (camera_id, captured_at);
CREATE INDEX IF NOT EXISTS det_frame ON detections (frame_id);
CREATE INDEX IF NOT EXISTS frame_cam_time ON frames (camera_id, captured_at);
"""
# Location columns, added later; ALTERs so existing databases pick them up too.
LOCATION_COLS = ["street text", "city_name text", "county text", "state text", "zip text", "geocoded_at timestamptz",
                 "heading_deg real"]   # heading_deg: compass direction the camera looks (0 = north), set by hand
# Direction columns. travel: toward / away / left / right (video, measured) or toward / away / across (stills,
# from which way the car faces). motion_*: pixels moved over the clip and how much the box grew.
DIRECTION_COLS = ["facing text", "facing_conf real", "travel text", "travel_source text",
                  "motion_dx real", "motion_dy real", "motion_scale real", "cybercab_score real",
                  "zoox_prob real", "avride_prob real",
                  # set by the labeling page and llm_label.py; created here too so a fresh database has them
                  "label_kind text", "llm_label text", "llm_kind text", "llm_conf real", "llm_reason text",
                  "llm_model text", "llm_at timestamptz"]
VIEW = """
CREATE VIEW detections_located AS
SELECT d.*, c.name AS camera_name, c.street, c.city_name AS city, c.county, c.state, c.zip, c.lat, c.lon,
       c.heading_deg AS camera_heading
FROM detections d JOIN cameras c ON c.id = d.camera_id
"""
DDL_SQLITE = (DDL_PG.replace("bigserial PRIMARY KEY", "integer PRIMARY KEY AUTOINCREMENT")
              .replace("timestamptz", "text").replace("double precision", "real")
              .replace("DEFAULT now()", "DEFAULT CURRENT_TIMESTAMP"))


def pg_password_from_saved_env():
    """A window opened before the user set PGPASSWORD won't have it; read the saved value."""
    if os.environ.get("PGPASSWORD") or os.name != "nt":
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            os.environ["PGPASSWORD"] = winreg.QueryValueEx(k, "PGPASSWORD")[0]
    except OSError:
        pass


class DB:
    def __init__(self):
        spec = os.environ.get("CAMPROBE_DB", "postgres")
        self.sqlite = spec.startswith("sqlite:")
        if self.sqlite:
            import sqlite3
            self.conn = sqlite3.connect(spec[7:], timeout=30)
        else:
            import psycopg
            pg_password_from_saved_env()
            self.conn = psycopg.connect(
                host=os.environ.get("PGHOST", "localhost"), port=os.environ.get("PGPORT", "5432"),
                user=os.environ.get("PGUSER", "postgres"), dbname=os.environ.get("PGDATABASE", "camprobe"),
                autocommit=False)

    def q(self, sql, args=()):
        if self.sqlite:
            sql = sql.replace("%s", "?")
        cur = self.conn.cursor()
        cur.execute(sql, args)
        return cur

    def script(self, ddl):
        if self.sqlite:
            self.conn.executescript(ddl)
        else:
            for stmt in [s for s in ddl.split(";") if s.strip()]:
                self.conn.execute(stmt)
        self.conn.commit()


def create_database():
    """Create the 'camprobe' database on the Postgres server if it isn't there yet."""
    import psycopg
    pg_password_from_saved_env()
    name = os.environ.get("PGDATABASE", "camprobe")
    with psycopg.connect(host=os.environ.get("PGHOST", "localhost"), port=os.environ.get("PGPORT", "5432"),
                         user=os.environ.get("PGUSER", "postgres"), dbname="postgres", autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
            c.execute(f'CREATE DATABASE "{name}"')
            print("created database", name)


# --------------------------------------------------------------------- http
def http_get(url, timeout=20, headers=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), b""
    except Exception as e:
        return None, {"error": repr(e)}, b""


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


# --------------------------------------------------------------------- cameras
def cmd_cameras(db):
    rows = []
    for key in ("caltrans_d4", "caltrans_d7"):
        st, _, body = http_get(SOURCES[key], timeout=60)
        if st != 200:
            print(key, "list failed", st); continue
        for r in json.loads(body)["data"]:
            c = r["cctv"]; loc = c["location"]; img = c["imageData"]
            try:
                lat, lon = float(loc["latitude"]), float(loc["longitude"])
            except ValueError:
                continue
            city = next((z for z, f in ZONES.items() if f(lat, lon, loc.get("county", ""))), None)
            stream = img.get("streamingVideoURL", "")
            # Caltrans stills are 320x260 (cars ~15 px), so only the video feeds are useful
            if city and stream and c.get("inService") == "true":
                cid = "CT-" + loc["locationName"].split(" --")[0].strip()
                rows.append((cid, key, city, loc["locationName"], lat, lon, "video", stream))
    st, _, body = http_get(SOURCES["austin"], timeout=60)
    if st == 200:
        for c in json.loads(body):
            co = (c.get("location") or {}).get("coordinates") or [None, None]
            if co[0] is None or c.get("camera_status") != "TURNED_ON" or not c.get("screenshot_address"):
                continue
            lat, lon = float(co[1]), float(co[0])
            if ZONES["Austin"](lat, lon, ""):
                rows.append(("ATX-" + c["camera_id"], "austin", "Austin", (c.get("location_name") or "").strip(),
                             lat, lon, "snapshot", c["screenshot_address"]))
    else:
        print("austin list failed", st)
    up = ("INSERT INTO cameras (id, source, city, name, lat, lon, kind, url) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) "
          "ON CONFLICT (id) DO UPDATE SET name=excluded.name, lat=excluded.lat, lon=excluded.lon, url=excluded.url")
    for r in rows:
        db.q(up, r)
    db.conn.commit()
    by = {}
    for r in rows:
        by[(r[2], r[6])] = by.get((r[2], r[6]), 0) + 1
    print("cameras:", ", ".join(f"{c} {k} {n}" for (c, k), n in sorted(by.items())))
    cmd_geocode(db)


def add_columns(db):
    """Columns added after the first version; safe to run any number of times."""
    for table, cols in (("cameras", LOCATION_COLS), ("detections", DIRECTION_COLS)):
        for col in cols:
            try:
                if db.sqlite:
                    db.q(f"ALTER TABLE {table} ADD COLUMN {col.replace('timestamptz', 'text')}")
                else:
                    db.q(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col}")
                db.conn.commit()
            except Exception:      # sqlite: column already there
                db.conn.rollback()
    if db.sqlite:
        db.conn.executescript("DROP VIEW IF EXISTS detections_located;" + VIEW + ";")
    else:
        db.q("DROP VIEW IF EXISTS detections_located"); db.q(VIEW)
    db.conn.commit()


add_location_columns = add_columns   # older name


def compass(deg):
    return COMPASS[round((deg % 360) / 45) % 8]


def travel_compass(travel, heading):
    """Turn 'toward/away/left/right' into a compass direction, given which way the camera looks."""
    off = {"away": 0, "right": 90, "toward": 180, "left": 270}.get(travel)
    return None if heading is None or off is None else compass(heading + off)


def follow(first_box, later_boxes):
    """Follow one vehicle through the burst: nearest centre, similar size, a small step each frame.
    Returns (dx, dy, scale) between the first and last frame it was found in, or None."""
    path = [first_box]
    for boxes in later_boxes:
        p = path[-1]; pw = p[2] - p[0]; pcx, pcy = (p[0] + p[2]) / 2, (p[1] + p[3]) / 2
        ok = [(((b[0] + b[2]) / 2 - pcx) ** 2 + ((b[1] + b[3]) / 2 - pcy) ** 2, b) for b in boxes
              if 0.75 < (b[2] - b[0]) / pw < 1.33]
        ok = [o for o in ok if o[0] ** 0.5 < 0.6 * pw]
        if not ok:
            break
        path.append(min(ok, key=lambda o: o[0])[1])
    if len(path) < 4:
        return None
    f, l = path[0], path[-1]
    return ((l[0] + l[2]) / 2 - (f[0] + f[2]) / 2, (l[1] + l[3]) / 2 - (f[1] + f[3]) / 2, (l[2] - l[0]) / (f[2] - f[0]))


def travel_from_motion(dx, dy, scale, box_w):
    """Toward / away if the box grew or shrank; otherwise left / right; None if it barely moved."""
    if (dx * dx + dy * dy) ** 0.5 < 0.15 * box_w and 0.95 < scale < 1.05:
        return None
    # traffic cameras sit high, so a car coming closer also moves down the picture
    if scale >= 1.04 or (dy > 0.5 * abs(dx) and scale >= 1.0):
        return "toward"
    if scale <= 0.96 or (dy < -0.5 * abs(dx) and scale <= 1.0):
        return "away"
    return "right" if dx > 0 else "left"


def cmd_geocode(db):
    """Fill street / city / county / state / ZIP for cameras that don't have them yet.

    Street, city and ZIP come from OpenStreetMap's Nominatim (its usage policy allows
    at most 1 request a second; this is a one-time lookup per camera). If OSM has no
    ZIP, the US Census geocoder's ZIP Code Tabulation Area is used instead.
    Street is the road nearest the camera pole; the camera's own name keeps the
    cross streets it watches.
    """
    add_location_columns(db)
    todo = db.q("SELECT id, lat, lon FROM cameras WHERE geocoded_at IS NULL ORDER BY id").fetchall()
    if not todo:
        print("geocode: every camera already has a location"); return
    print(f"geocode: looking up {len(todo)} cameras (about {len(todo) * 1.2 / 60:.0f} min at 1 request/s)")
    states = {"Texas": "TX", "California": "CA", "Arizona": "AZ", "Georgia": "GA", "Nevada": "NV", "Florida": "FL"}
    for n, (cid, lat, lon) in enumerate(todo, 1):
        t0 = time.time()
        st, _, body = http_get(f"https://nominatim.openstreetmap.org/reverse?lat={lat}&lon={lon}"
                               "&format=jsonv2&zoom=17&addressdetails=1", timeout=30)
        a = json.loads(body).get("address", {}) if st == 200 else {}
        street = a.get("road") or a.get("highway")
        city = a.get("city") or a.get("town") or a.get("village") or a.get("suburb")
        county, state, zip_ = a.get("county"), states.get(a.get("state"), a.get("state")), a.get("postcode")
        if zip_:
            zip_ = zip_.split(";")[0].split("-")[0].strip()
        if not zip_ or not state or not county:
            st2, _, b2 = http_get("https://geocoding.geo.census.gov/geocoder/geographies/coordinates?"
                                  f"x={lon}&y={lat}&benchmark=Public_AR_Current&vintage=Current_Current"
                                  "&layers=all&format=json", timeout=60)
            if st2 == 200:
                g = json.loads(b2)["result"]["geographies"]
                z = g.get("2020 Census ZIP Code Tabulation Areas") or []
                zip_ = zip_ or (z[0].get("ZCTA5") if z else None)
                state = state or ((g.get("States") or [{}])[0].get("STUSAB"))
                county = county or ((g.get("Counties") or [{}])[0].get("NAME"))
        db.q("UPDATE cameras SET street=%s, city_name=%s, county=%s, state=%s, zip=%s, geocoded_at=%s WHERE id=%s",
             (street, city, county, state, zip_, now_utc().isoformat(), cid))
        db.conn.commit()
        if n % 50 == 0 or n == len(todo):
            print(f"  {n}/{len(todo)}  {cid}: {street}, {city}, {state} {zip_}", flush=True)
        time.sleep(max(0, 1.1 - (time.time() - t0)))


# --------------------------------------------------------------------- fetching
def ffmpeg_exe():
    """Path to ffmpeg, or None if there isn't one (video cameras are then skipped)."""
    import shutil
    exe = os.environ.get("CAMPROBE_FFMPEG")
    if exe:
        return exe if os.path.exists(exe) else None
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


def fetch(cam, ffmpeg):
    """Return (status, jpeg_bytes, image_time, etag). status: ok / unchanged / fail."""
    cid, kind, url, etag = cam["id"], cam["kind"], cam["url"], cam["last_etag"]
    if kind == "snapshot":
        hdr = {"If-None-Match": etag} if etag and not etag.startswith("sha1:") else {}
        st, h, body = http_get(url, headers=hdr)
        if st == 304:
            return "unchanged", None, None, etag
        if st != 200 or not body:
            return "fail", None, None, etag
        sha = "sha1:" + hashlib.sha1(body).hexdigest()
        if etag == sha or (h.get("ETag") and h.get("ETag") == etag):
            return "unchanged", None, None, etag
        lm = h.get("Last-Modified")
        it = email.utils.parsedate_to_datetime(lm) if lm else None
        return "ok", body, it, h.get("ETag") or sha
    # video: pull a short burst from the live HLS stream (first frame is scored; the rest show movement)
    with tempfile.TemporaryDirectory() as td:
        try:
            subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-user_agent", UA["User-Agent"],
                            "-rw_timeout", "15000000", "-i", url, "-vf", f"fps={BURST_FPS}",
                            "-frames:v", str(BURST_FRAMES), "-q:v", "2", os.path.join(td, "f%d.jpg")],
                           timeout=45, check=False, capture_output=True)
        except subprocess.TimeoutExpired:
            return "fail", None, None, etag
        fs = [os.path.join(td, f"f{i}.jpg") for i in range(1, BURST_FRAMES + 1)]
        fs = [f for f in fs if os.path.exists(f) and os.path.getsize(f) >= 2000]
        if not fs:
            return "fail", None, None, etag
        frames = [open(f, "rb").read() for f in fs]
        return "ok", frames[0], None, etag, frames[1:]


# --------------------------------------------------------------------- models
class Models:
    def __init__(self):
        import numpy as np, torch, open_clip
        from ultralytics import YOLO
        self.np, self.torch = np, torch
        torch.set_num_threads(max(1, (os.cpu_count() or 2) - 2))
        self.yolo = YOLO(os.path.join(HERE, "yolo11s.pt"))
        self.clip, _, self.pre = open_clip.create_model_and_transforms(
            "ViT-B-32", pretrained=os.path.join(HERE, "weights", "clip_vitb32_laion2b.bin"))
        self.clip.eval()
        p = os.path.join(HERE, "probe.npz")
        if not os.path.exists(p):
            sys.exit("probe.npz missing: run  python -E -P collector.py build-probe  first")
        z = np.load(p)
        self.text, self.n_av = torch.tensor(z["text"]), int(z["n_av"])
        self.coef, self.icpt = z["coef"], float(z["intercept"])
        # Sensor-kit score trained on real camera crops (Dec 2026); without it, the first zero-shot x probe score
        self.av_cam = None
        ap = os.path.join(HERE, "av_probe.npz")
        if os.path.exists(ap):
            za = np.load(ap); self.av_cam = (za["coef"], float(za["intercept"]))
        tok = open_clip.get_tokenizer("ViT-B-32")
        with torch.no_grad():
            t = []
            for k in FACING:
                e = self.clip.encode_text(tok(FACING[k])); e = e / e.norm(dim=-1, keepdim=True)
                t.append(e.mean(0))
            t = torch.stack(t); self.facing_text = t / t.norm(dim=-1, keepdim=True)
            cc = os.path.join(HERE, "cybercab_probe.npz")
            self.cc = None
            if os.path.exists(cc):
                z = np.load(cc)
                if "mode" in z and str(z["mode"]) == "camera":   # trained on real camera crops (train_cybercab_camera.py)
                    self.cc = (None, 0, z["coef"], float(z["intercept"]))
                else:                                              # first version: press photos + a text check
                    self.cc = (torch.tensor(z["text"]), int(z["n_pos"]), z["coef"], float(z["intercept"]))
            br = os.path.join(HERE, "brand_probe.npz")
            self.brand = None
            if os.path.exists(br):
                z = np.load(br)
                if "mode" in z and str(z["mode"]) == "camera":   # Waymo / Zoox / Avride, trained on camera crops
                    self.brand = (None, 0, z["coef"], z["intercept"])
                else:                                              # first version: Waymo or Zoox, text + probe
                    self.brand = (torch.tensor(z["text"]), int(z["n_waymo"]), z["coef"], float(z["intercept"]))

    def detect(self, im):
        r = self.yolo.predict(im, imgsz=1280, conf=0.25, classes=list(VEH),
                              agnostic_nms=True, verbose=False)[0]  # one box per vehicle, not car+truck
        return [(VEH[int(b.cls)], float(b.conf), *[float(v) for v in b.xyxy[0]]) for b in r.boxes]

    def score(self, crops):
        if not crops:
            return []
        torch, np = self.torch, self.np
        with torch.no_grad():
            e = self.clip.encode_image(torch.stack([self.pre(c) for c in crops]))
            e = e / e.norm(dim=-1, keepdim=True)
            zs = (100 * e @ self.text.T).softmax(dim=-1)[:, :self.n_av].sum(dim=1).numpy()
            fp = (100 * e @ self.facing_text.T).softmax(dim=-1).numpy()
        pr = 1 / (1 + np.exp(-(e.numpy() @ self.coef + self.icpt)))
        avs = (zs * pr) ** 0.5
        if self.av_cam is not None:
            pr = avs = 1 / (1 + np.exp(-(e.numpy() @ self.av_cam[0] + self.av_cam[1])))
        cyber = np.zeros(len(crops))
        if self.cc is not None:
            text, n_pos, coef, icpt = self.cc
            if text is None:
                cyber = 1 / (1 + np.exp(-(e.numpy() @ coef + icpt)))
            else:
                with torch.no_grad():
                    czs = (100 * e @ text.T).softmax(dim=-1)[:, :n_pos].sum(dim=1).numpy()
                cyber = (czs / (1 + np.exp(-(e.numpy() @ coef + icpt)))) ** 0.5
        zoox, avride = [None] * len(crops), [None] * len(crops)
        if self.brand is not None:
            text, n_w, coef, icpt = self.brand
            if text is None:         # Waymo / Zoox / Avride probabilities
                lg = e.numpy() @ coef.T + icpt; p = np.exp(lg - lg.max(axis=1, keepdims=True)); p /= p.sum(axis=1, keepdims=True)
                zoox, avride = p[:, 1], p[:, 2]
            else:                    # Waymo or Zoox: average of the zero-shot check and the trained one
                with torch.no_grad():
                    bzs = (100 * e @ text.T).softmax(dim=-1)[:, n_w:].sum(dim=1).numpy()
                zoox = (bzs + 1 / (1 + np.exp(-(e.numpy() @ coef + icpt)))) / 2
        names = list(FACING)
        # (zero-shot, probe, av_score, facing, facing confidence, cybercab_score, zoox_prob, avride_prob)
        return [(float(a), float(b), float(v), names[int(f.argmax())], float(f.max()), float(cc),
                 None if z is None else float(z), None if r is None else float(r))
                for a, b, v, f, cc, z, r in zip(zs, pr, avs, fp, cyber, zoox, avride)]


def flag(s):
    """The score that decides whether a vehicle is kept: sensor-kit AV or Cybercab, whichever is higher."""
    return max(s[2], s[5])


def pad_crop(im, x1, y1, x2, y2):
    W, H = im.size; bw, bh = x2 - x1, y2 - y1
    return im.crop((max(0, x1 - .15 * bw), max(0, y1 - .35 * bh), min(W, x2 + .15 * bw), min(H, y2 + .10 * bh)))


def safe_dir(cid):
    """Camera ids like 'CT-I-10 : (105) E of ...' contain characters Windows folders can't."""
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in cid)[:60]


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter + 1e-9)


# --------------------------------------------------------------------- run
# --------------------------------------------------------------------- retention
# Off by default (your PC keeps everything); docker-compose.yml turns it on for the server. The cleanup keeps
# everything small and meaningful forever and deletes bulky raw material once it is old:
#   kept forever: labeled vehicles and their images, robotaxi sightings (score 0.8+) and their images,
#                 rows scoring 0.5+, and dbt's summary tables (traffic per camera per hour, passes, ...)
#   images of ordinary cars (score < 0.5)       after CAMPROBE_KEEP_SAMPLE_IMAGES_DAYS (30)
#   images of "maybe" vehicles (0.5 - 0.8)      after CAMPROBE_KEEP_MAYBE_IMAGES_DAYS (90)
#   full camera frames (images)                 after CAMPROBE_KEEP_FRAME_IMAGES_DAYS (30)
#   rows of ordinary cars, and frames left without any vehicle row    after CAMPROBE_KEEP_ROWS_DAYS (90),
#                 and only once dbt's hourly traffic rollup has counted them
RETENTION = os.environ.get("CAMPROBE_RETENTION") == "1"
KEEP_DAYS = {k: int(os.environ.get(f"CAMPROBE_KEEP_{k}_DAYS", d)) for k, d in
             (("SAMPLE_IMAGES", "30"), ("MAYBE_IMAGES", "90"), ("FRAME_IMAGES", "30"), ("ROWS", "90"))}
KEEP_DAYS["ROWS"] = max(KEEP_DAYS["ROWS"], 8)      # the map's 1 h / 24 h / 7 d ranges read raw frames
MIN_FREE_GB = float(os.environ.get("CAMPROBE_MIN_FREE_GB", "5"))
MARTS = os.environ.get("CAMPROBE_MARTS", "analytics_marts")
ROBOTAXI_KEEP = 0.8
SCORE = "greatest(av_score, coalesce(cybercab_score, 0))"
UNLABELED = "label IS NULL AND llm_label IS NULL"


def disk_free_gb():
    import shutil
    os.makedirs(DATA, exist_ok=True)
    return shutil.disk_usage(DATA).free / 1e9


def remove_files(rels):
    n = 0
    for rel in rels:
        try:
            os.remove(os.path.join(DATA, rel.replace("\\", "/") if os.sep == "/" else rel)); n += 1
        except FileNotFoundError:
            pass
    return n


def cmd_cleanup(db, dry_run=False):
    """Delete old raw images and rows (see the retention notes above). Safe to run any number of times."""
    db.q("CREATE INDEX IF NOT EXISTS det_frame ON detections (frame_id)"); db.conn.commit()
    t0, report = time.time(), []

    def images(table, path_col, where, label):
        rows = db.q(f"SELECT id, {path_col} FROM {table} WHERE {path_col} IS NOT NULL AND {where}").fetchall()
        if not dry_run and rows:
            remove_files(r[1] for r in rows)
            ids = [r[0] for r in rows]
            for i in range(0, len(ids), 20000):
                db.q(f"UPDATE {table} SET {path_col} = NULL WHERE id = ANY(%s)", (ids[i:i + 20000],))
            db.conn.commit()
        report.append(f"{len(rows):,} {label}")

    old = "captured_at < now() - %d * interval '1 day'"
    images("detections", "crop_path", f"{old % KEEP_DAYS['SAMPLE_IMAGES']} AND {UNLABELED} AND {SCORE} < {CANDIDATE}",
           f"ordinary-car images over {KEEP_DAYS['SAMPLE_IMAGES']} days")
    images("detections", "crop_path", f"{old % KEEP_DAYS['MAYBE_IMAGES']} AND {UNLABELED} AND {SCORE} >= {CANDIDATE} "
           f"AND {SCORE} < {ROBOTAXI_KEEP}", f"'maybe' images over {KEEP_DAYS['MAYBE_IMAGES']} days")
    images("frames", "saved_path", old % KEEP_DAYS["FRAME_IMAGES"], f"full frames over {KEEP_DAYS['FRAME_IMAGES']} days")

    # rows: only hours that dbt's permanent traffic rollup has already counted
    try:
        covered = db.q(f"SELECT max(hour_utc) FROM {MARTS}.agg_camera_traffic_hourly").fetchone()[0]
    except Exception:
        db.conn.rollback(); covered = None
    cutoff = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(days=KEEP_DAYS["ROWS"])
    if covered is None or covered < cutoff:
        report.append(f"rows kept: dbt's traffic rollup ({MARTS}.agg_camera_traffic_hourly) doesn't cover "
                      f"{cutoff:%Y-%m-%d} yet")
    else:
        days = KEEP_DAYS["ROWS"]

        def deletable(a=""):     # an old, unlabeled ordinary car (a = table alias)
            return (f"{a}captured_at < now() - {days} * interval '1 day' AND {a}label IS NULL AND {a}llm_label IS NULL "
                    f"AND greatest({a}av_score, coalesce({a}cybercab_score, 0)) < {CANDIDATE}")
        # a frame row goes once it is old and every vehicle row on it is gone (or about to go)
        fwhere = (f"frames.captured_at < now() - {days} * interval '1 day' AND NOT EXISTS (SELECT 1 FROM detections d "
                  f"WHERE d.frame_id = frames.id AND NOT ({deletable('d.')}))")
        n_det = db.q(f"SELECT count(*) FROM detections WHERE {deletable()}").fetchone()[0]
        if dry_run:
            n_fr = db.q(f"SELECT count(*) FROM frames WHERE {fwhere}").fetchone()[0]
        else:
            remove_files(r[0] for r in db.q(f"SELECT crop_path FROM detections WHERE {deletable()} "
                                            "AND crop_path IS NOT NULL").fetchall())
            db.q(f"DELETE FROM detections WHERE {deletable()}")
            remove_files(r[0] for r in db.q(f"SELECT saved_path FROM frames WHERE {fwhere} "
                                            "AND saved_path IS NOT NULL").fetchall())
            n_fr = db.q(f"DELETE FROM frames WHERE {fwhere}").rowcount
            db.conn.commit()
        report.append(f"{n_det:,} ordinary-car rows and {n_fr:,} frame rows over {KEEP_DAYS['ROWS']} days")
    if not dry_run:       # drop day folders the cleanup emptied
        for top in ("crops", "frames"):
            for root, dirs, files in os.walk(os.path.join(DATA, top), topdown=False):
                if not dirs and not files and root != os.path.join(DATA, top):
                    try:
                        os.rmdir(root)
                    except OSError:
                        pass
    print(f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] cleanup{' (dry run: nothing deleted)' if dry_run else ''}: "
          + "; ".join(report) + f" | {disk_free_gb():.1f} GB free | {time.time() - t0:.0f}s", flush=True)


def cleanup_due():
    """Once a day; the time of the last run is kept in the data folder, so restarts don't repeat it."""
    stamp = os.path.join(DATA, ".last_cleanup")
    try:
        if time.time() - os.path.getmtime(stamp) < 24 * 3600:
            return False
    except OSError:
        pass
    open(stamp, "w").close()
    return True


def cmd_run(db, once, limit, interval, only=""):
    from PIL import Image, ImageStat
    add_columns(db)
    m = Models()
    ffmpeg = ffmpeg_exe()
    if not ffmpeg:
        print("ffmpeg not found (set CAMPROBE_FFMPEG): skipping video cameras this run")
    prev_boxes, last_full = {}, {}
    cycle = 0
    while True:
        cycle += 1
        t0 = time.time()
        save_images = disk_free_gb() >= MIN_FREE_GB      # safety net: a full disk would stop everything
        if not save_images:
            print(f"only {disk_free_gb():.1f} GB free (under {MIN_FREE_GB:g}): counting vehicles but not saving "
                  "images this cycle", flush=True)
        cams = [dict(zip(["id", "kind", "url", "last_etag", "fail_count", "height", "city"], r)) for r in db.q(
            "SELECT id, kind, url, last_etag, fail_count, height, city FROM cameras WHERE enabled ORDER BY id").fetchall()]
        # cameras that keep failing are retried only every 20th cycle
        cams = [c for c in cams if (c["fail_count"] or 0) < 3 or cycle % 20 == 1]
        if not ffmpeg:
            cams = [c for c in cams if c["kind"] != "video"]
        if only:
            cams = [c for c in cams if c["id"].startswith(only)]
        if limit:
            cams = cams[:limit]
        stats = {"ok": 0, "unchanged": 0, "fail": 0, "vehicles": 0, "new": 0, "candidates": 0, "crops": 0}
        with cf.ThreadPoolExecutor(8) as ex:
            futs = {ex.submit(fetch, c, ffmpeg): c for c in cams}
            for fu in cf.as_completed(futs):
                c = futs[fu]
                extra = []
                try:
                    res = fu.result()
                    status, body, img_time, etag = res[:4]
                    extra = res[4] if len(res) > 4 else []
                except Exception as e:
                    print("fetch error", c["id"], e); status, body = "fail", None
                stats[status] += 1
                ts = now_utc()
                if status == "fail":
                    db.q("UPDATE cameras SET fail_count = fail_count + 1 WHERE id=%s", (c["id"],)); db.conn.commit()
                    continue
                if status == "unchanged":
                    continue
                im = Image.open(io.BytesIO(body)).convert("RGB")
                W, H = im.size
                upd = "UPDATE cameras SET fail_count=0, last_ok=%s, last_etag=%s, width=%s, height=%s"
                if c["kind"] == "video" and H < MIN_VIDEO_H:
                    upd += ", enabled=false"            # too small to see roof sensors
                    print(f"  switching off {c['id']}: video is only {W}x{H}")
                db.q(upd + " WHERE id=%s", (ts.isoformat(), etag, W, H, c["id"]))
                if c["kind"] == "video" and H < MIN_VIDEO_H:
                    db.conn.commit(); continue
                bright = ImageStat.Stat(im.convert("L")).mean[0]
                boxes = m.detect(im)
                # skip vehicles that haven't moved since last frame (parked cars)
                old = prev_boxes.get(c["id"], [])
                fresh = [b for b in boxes if (b[4] - b[2]) >= MIN_CROP_W and not any(iou(b[2:], o) > 0.85 for o in old)]
                prev_boxes[c["id"]] = [b[2:] for b in boxes]
                crops = [pad_crop(im, *b[2:]) for b in fresh]
                scores = m.score(crops)
                # direction: on video, follow each likely AV through the burst; on stills, which way it faces
                motion = [None] * len(fresh)
                if extra and any(flag(s) >= CANDIDATE for s in scores):
                    later = [[b[2:] for b in m.detect(Image.open(io.BytesIO(x)).convert("RGB"))] for x in extra]
                    for i, (b, s) in enumerate(zip(fresh, scores)):
                        if flag(s) >= CANDIDATE:
                            motion[i] = follow(b[2:], later)
                stats["vehicles"] += len(boxes); stats["new"] += len(fresh)
                cand = any(flag(s) >= FRAME_CANDIDATE for s in scores)
                day = ts.strftime("%Y-%m-%d"); stamp = ts.strftime("%H%M%S")
                saved = None
                if save_images and (cand or ts.timestamp() - last_full.get(c["id"], 0) >= FULL_EVERY_S):
                    small = im.copy(); small.thumbnail((1280, 1280))
                    rel = os.path.join("frames", day, safe_dir(c["id"]), stamp + ".jpg")
                    os.makedirs(os.path.join(DATA, os.path.dirname(rel)), exist_ok=True)
                    small.save(os.path.join(DATA, rel), quality=85)
                    saved, last_full[c["id"]] = rel, ts.timestamp()
                fid = db.q("INSERT INTO frames (camera_id, captured_at, image_time, width, height, sha1, brightness, "
                           "n_vehicles, n_new, saved_path) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                           (c["id"], ts.isoformat(), img_time.isoformat() if img_time else None, W, H,
                            hashlib.sha1(body).hexdigest(), round(bright, 1), len(boxes), len(fresh), saved)).fetchone()[0]
                for n, (b, crop, s, mo) in enumerate(zip(fresh, crops, scores, motion)):
                    keep = save_images and (flag(s) >= CANDIDATE or random.random() < SAMPLE)
                    rel = None
                    if keep:
                        rel = os.path.join("crops", day, safe_dir(c["id"]), f"{stamp}_{n}.jpg")
                        os.makedirs(os.path.join(DATA, os.path.dirname(rel)), exist_ok=True)
                        crop.save(os.path.join(DATA, rel), quality=92)
                        stats["crops"] += 1
                    stats["candidates"] += flag(s) >= CANDIDATE
                    x1, y1, x2, y2 = b[2:]
                    travel, src = None, None
                    if mo:
                        travel, src = travel_from_motion(mo[0], mo[1], mo[2], x2 - x1), "video"
                        stats["tracked"] = stats.get("tracked", 0) + 1
                    if travel is None and flag(s) >= CANDIDATE and s[4] >= 0.6:
                        travel, src = TRAVEL_FROM_FACING[s[3]], "facing"
                    db.q("INSERT INTO detections (frame_id, camera_id, captured_at, cls, conf, x1, y1, x2, y2, box_w, "
                         "box_h, crop_path, clip_zero_shot, clip_probe, av_score, facing, facing_conf, travel, "
                         "travel_source, motion_dx, motion_dy, motion_scale, cybercab_score, zoox_prob, avride_prob) VALUES "
                         "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                         (fid, c["id"], ts.isoformat(), b[0], round(b[1], 3), round(x1), round(y1), round(x2), round(y2),
                          round(x2 - x1), round(y2 - y1), rel, round(s[0], 4), round(s[1], 4), round(s[2], 4),
                          s[3], round(s[4], 3), travel, src,
                          round(mo[0], 1) if mo else None, round(mo[1], 1) if mo else None,
                          round(mo[2], 3) if mo else None, round(s[5], 4),
                          None if s[6] is None else round(s[6], 4), None if s[7] is None else round(s[7], 4)))
                db.conn.commit()
        took = time.time() - t0
        print(f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] cycle {cycle}: {len(cams)} cameras, "
              f"{stats['ok']} new frames, {stats['unchanged']} unchanged, {stats['fail']} failed | "
              f"{stats['vehicles']} vehicles, {stats['new']} moving, {stats['candidates']} AV candidates, "
              f"{stats['crops']} crops saved, {stats.get('tracked', 0)} followed on video | {took:.0f}s", flush=True)
        if once:
            return
        if RETENTION and cleanup_due():
            try:
                cmd_cleanup(db)
            except Exception as e:       # a failed cleanup must never stop collecting
                db.conn.rollback(); print("cleanup failed:", repr(e), flush=True)
        time.sleep(max(5, interval - (time.time() - t0)))


# --------------------------------------------------------------------- probe
def cmd_build_probe():
    """Train the small AV scorer on CLIP features of the reference photos (clean + degraded)."""
    import numpy as np, torch, open_clip
    from PIL import Image, ImageEnhance
    from sklearn.linear_model import LogisticRegression
    from ultralytics import YOLO
    random.seed(0); np.random.seed(0)
    yolo = YOLO(os.path.join(HERE, "yolo11s.pt"))
    model, _, pre = open_clip.create_model_and_transforms(
        "ViT-B-32", pretrained=os.path.join(HERE, "weights", "clip_vitb32_laion2b.bin"))
    tok = open_clip.get_tokenizer("ViT-B-32"); model.eval()
    av = ["a photo of a self-driving car with lidar sensors on the roof", "a robotaxi with a sensor dome on top",
          "an autonomous vehicle covered in cameras and sensors", "a driverless taxi"]
    other = ["a photo of an ordinary car", "a police car with a light bar on the roof", "a taxi with a sign on the roof",
             "a car with a roof rack", "a minivan", "a pickup truck", "a van"]
    crops, y = [], []
    for r in csv.DictReader(open(os.path.join(HERE, "refs", "refs.csv"), encoding="utf-8")):
        im = Image.open(os.path.join(HERE, "refs", r["file"])).convert("RGB"); W, H = im.size
        bs = [(float((b.xyxy[0][2] - b.xyxy[0][0]) * (b.xyxy[0][3] - b.xyxy[0][1])), *[float(v) for v in b.xyxy[0]])
              for b in yolo.predict(im, imgsz=640, conf=0.3, classes=list(VEH), verbose=False)[0].boxes]
        if not bs or max(bs)[0] < 0.15 * W * H:
            continue
        crops.append(pad_crop(im, *max(bs)[1:])); y.append(1 if r["label"] == "av" else 0)

    def degrade(im):
        w = random.choice([24, 32, 48, 64, 96, 128, 0])
        if w and im.width > w:
            im = im.resize((w, max(4, round(im.height * w / im.width))), Image.BILINEAR)
        if random.random() < 0.3:
            im = ImageEnhance.Brightness(im).enhance(0.35)
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=random.choice([30, 45, 70, 90])); buf.seek(0)
        return Image.open(buf).convert("RGB")

    train = crops + [degrade(c) for c in crops] + [degrade(c) for c in crops]
    Y = np.array(y * 3)
    with torch.no_grad():
        E = torch.cat([model.encode_image(torch.stack([pre(c) for c in train[i:i + 64]])) for i in range(0, len(train), 64)])
        E = (E / E.norm(dim=-1, keepdim=True)).numpy()
        t = model.encode_text(tok(av + other)); t = (t / t.norm(dim=-1, keepdim=True)).numpy()
    clf = LogisticRegression(C=2.0, max_iter=3000, class_weight="balanced").fit(E, Y)
    np.savez(os.path.join(HERE, "probe.npz"), coef=clf.coef_[0], intercept=clf.intercept_[0], text=t, n_av=len(av))
    print(f"probe trained on {len(crops)} reference crops ({sum(y)} AV) x3 with degradations -> probe.npz")


def cmd_build_cybercab():
    """Train the Cybercab scorer: Cybercab photos against other Teslas, look-alikes and the AV reference set."""
    import numpy as np, torch, open_clip
    from PIL import Image, ImageEnhance
    from sklearn.linear_model import LogisticRegression
    from ultralytics import YOLO
    random.seed(1); np.random.seed(1)
    yolo = YOLO(os.path.join(HERE, "yolo11s.pt"))
    model, _, pre = open_clip.create_model_and_transforms(
        "ViT-B-32", pretrained=os.path.join(HERE, "weights", "clip_vitb32_laion2b.bin"))
    tok = open_clip.get_tokenizer("ViT-B-32"); model.eval()
    crops, y, missed = [], [], 0
    for folder in ("refs_cybercab", "refs"):
        for r in csv.DictReader(open(os.path.join(HERE, folder, "refs.csv"), encoding="utf-8")):
            im = Image.open(os.path.join(HERE, folder, r["file"])).convert("RGB"); W, H = im.size
            bs = [(float((b.xyxy[0][2] - b.xyxy[0][0]) * (b.xyxy[0][3] - b.xyxy[0][1])), *[float(v) for v in b.xyxy[0]])
                  for b in yolo.predict(im, imgsz=640, conf=0.3, classes=list(VEH), verbose=False)[0].boxes]
            pos = r["label"] == "cybercab"
            if not bs or max(bs)[0] < 0.15 * W * H:
                missed += pos
                continue
            crops.append(pad_crop(im, *max(bs)[1:])); y.append(1 if pos else 0)

    def degrade(im):
        w = random.choice([24, 32, 48, 64, 96, 128, 0])
        if w and im.width > w:
            im = im.resize((w, max(4, round(im.height * w / im.width))), Image.BILINEAR)
        if random.random() < 0.3:
            im = ImageEnhance.Brightness(im).enhance(0.35)
        if random.random() < 0.3:
            im = ImageEnhance.Color(im).enhance(0.0)   # night cameras / colour washed out: not only gold
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=random.choice([30, 45, 70, 90])); buf.seek(0)
        return Image.open(buf).convert("RGB")

    n = len(crops)
    train = crops + [degrade(c) for c in crops] + [degrade(c) for c in crops]
    Y = np.array(y * 3); photo = np.array(list(range(n)) * 3)
    with torch.no_grad():
        E = torch.cat([model.encode_image(torch.stack([pre(c) for c in train[i:i + 64]])) for i in range(0, len(train), 64)])
        E = (E / E.norm(dim=-1, keepdim=True)).numpy()
        t = model.encode_text(tok(CYBERCAB_POS + CYBERCAB_NEG)); t = (t / t.norm(dim=-1, keepdim=True)).numpy()
    zs = np.exp(100 * E @ t.T); zs = zs[:, :len(CYBERCAB_POS)].sum(1) / zs.sum(1)
    # 5-fold check, all copies of one photo in the same fold, so the score is on photos it never saw
    fold = np.random.permutation(n) % 5
    cv = np.zeros(len(Y))
    for k in range(5):
        te = fold[photo] == k
        clf = LogisticRegression(C=2.0, max_iter=3000, class_weight="balanced").fit(E[~te], Y[~te])
        cv[te] = clf.predict_proba(E[te])[:, 1]
    final = np.sqrt(zs * cv)
    for name, m in (("clean photos", np.arange(len(Y)) < n), ("degraded copies", np.arange(len(Y)) >= n)):
        p, q = final[m & (Y == 1)], final[m & (Y == 0)]
        print(f"  {name}: Cybercabs >= 0.5: {(p >= .5).sum()}/{len(p)}   others >= 0.5: {(q >= .5).sum()}/{len(q)}")
    clf = LogisticRegression(C=2.0, max_iter=3000, class_weight="balanced").fit(E, Y)
    # The collector now uses train_cybercab_camera.py's scorer (cybercab_probe.npz); this first version is kept for comparison.
    np.savez(os.path.join(HERE, "cybercab_probe_prototype.npz"), coef=clf.coef_[0], intercept=clf.intercept_[0], text=t,
             n_pos=len(CYBERCAB_POS))
    print(f"cybercab scorer trained on {n} photos ({sum(y)} Cybercab; {missed} Cybercab photos had no usable car box)"
          f" -> cybercab_probe_prototype.npz")


def cmd_build_brand():
    """Train the Waymo-or-Zoox scorer from the AV reference photos (Waymo Jaguar, Ojai, Pacifica vs Zoox)."""
    import numpy as np, torch, open_clip
    from PIL import Image, ImageEnhance
    from sklearn.linear_model import LogisticRegression
    from ultralytics import YOLO
    random.seed(2); np.random.seed(2)
    yolo = YOLO(os.path.join(HERE, "yolo11s.pt"))
    model, _, pre = open_clip.create_model_and_transforms(
        "ViT-B-32", pretrained=os.path.join(HERE, "weights", "clip_vitb32_laion2b.bin"))
    tok = open_clip.get_tokenizer("ViT-B-32"); model.eval()
    crops, y, groups = [], [], []
    for r in csv.DictReader(open(os.path.join(HERE, "refs", "refs.csv"), encoding="utf-8")):
        g = r["group"]
        if r["label"] != "av" or not (g.startswith("waymo") or g.startswith("zoox")):
            continue
        im = Image.open(os.path.join(HERE, "refs", r["file"])).convert("RGB"); W, H = im.size
        bs = [(float((b.xyxy[0][2] - b.xyxy[0][0]) * (b.xyxy[0][3] - b.xyxy[0][1])), *[float(v) for v in b.xyxy[0]])
              for b in yolo.predict(im, imgsz=640, conf=0.3, classes=list(VEH), verbose=False)[0].boxes]
        if not bs or max(bs)[0] < 0.15 * W * H:
            continue
        crops.append(pad_crop(im, *max(bs)[1:])); y.append(1 if g.startswith("zoox") else 0); groups.append(g)

    def degrade(im):
        w = random.choice([32, 48, 64, 96, 128, 0])
        if w and im.width > w:
            im = im.resize((w, max(4, round(im.height * w / im.width))), Image.BILINEAR)
        if random.random() < 0.3:
            im = ImageEnhance.Brightness(im).enhance(0.35)
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=random.choice([30, 45, 70, 90])); buf.seek(0)
        return Image.open(buf).convert("RGB")

    n = len(crops)
    train = crops + [degrade(c) for c in crops] + [degrade(c) for c in crops]
    Y = np.array(y * 3); photo = np.array(list(range(n)) * 3)
    with torch.no_grad():
        E = torch.cat([model.encode_image(torch.stack([pre(c) for c in train[i:i + 64]])) for i in range(0, len(train), 64)])
        E = (E / E.norm(dim=-1, keepdim=True)).numpy()
        t = model.encode_text(tok(BRAND_WAYMO + BRAND_ZOOX)); t = (t / t.norm(dim=-1, keepdim=True)).numpy()
    zs = np.exp(100 * E @ t.T); zs = zs[:, len(BRAND_WAYMO):].sum(1) / zs.sum(1)
    fold = np.random.permutation(n) % 5
    cv = np.zeros(len(Y))
    for k in range(5):
        te = fold[photo] == k
        clf = LogisticRegression(C=2.0, max_iter=3000, class_weight="balanced").fit(E[~te], Y[~te])
        cv[te] = clf.predict_proba(E[te])[:, 1]
    final = (zs + cv) / 2
    for name, m in (("clean photos", np.arange(len(Y)) < n), ("degraded copies", np.arange(len(Y)) >= n)):
        w, zx = final[m & (Y == 0)], final[m & (Y == 1)]
        print(f"  {name}: Waymo called Waymo {(w < .5).sum()}/{len(w)}   Zoox called Zoox {(zx >= .5).sum()}/{len(zx)}"
              f"   (zero-shot alone: {((zs[m & (Y == 0)] < .5).sum())}/{len(w)}, {((zs[m & (Y == 1)] >= .5).sum())}/{len(zx)})")
    clf = LogisticRegression(C=2.0, max_iter=3000, class_weight="balanced").fit(E, Y)
    np.savez(os.path.join(HERE, "brand_probe_prototype.npz"), coef=clf.coef_[0], intercept=clf.intercept_[0], text=t,
             n_waymo=len(BRAND_WAYMO))
    print(f"brand scorer trained on {n} photos ({n - sum(y)} Waymo, {sum(y)} Zoox) -> brand_probe_prototype.npz (the collector uses the camera-trained brand_probe.npz)")


def cmd_backfill_brand(db, batch=64):
    """Add Waymo-or-Zoox (zoox_prob) to saved crops that don't have it yet."""
    from PIL import Image
    add_columns(db)
    m = Models()
    if m.brand is None:
        sys.exit("brand_probe.npz missing: run  collector.py build-brand  first")
    rows = db.q("SELECT id, crop_path FROM detections WHERE zoox_prob IS NULL AND crop_path IS NOT NULL "
                "ORDER BY id").fetchall()
    print(len(rows), "saved crops to score")
    done = 0
    for i in range(0, len(rows), batch):
        part = [(r[0], os.path.join(DATA, r[1])) for r in rows[i:i + batch]]
        part = [(d, p) for d, p in part if os.path.exists(p)]
        if not part:
            continue
        for (det, _), s in zip(part, m.score([Image.open(p).convert("RGB") for _, p in part])):
            db.q("UPDATE detections SET zoox_prob=%s WHERE id=%s", (round(s[6], 4), det))
        db.conn.commit(); done += len(part)
        if done % 1280 < batch:
            print(f"  {done}/{len(rows)}", flush=True)
    print("done", done)


def cmd_backfill_cybercab(db, batch=64, rescore=False, since=None, csv_out=None):
    """Score saved crops for Cybercab: those without a score, or with --all every saved crop (after the scorer
    changed), optionally only those captured at or after --since. --csv writes id,score lines instead of updating."""
    from PIL import Image
    add_columns(db)
    m = Models()
    where = ["crop_path IS NOT NULL"] + ([] if rescore else ["cybercab_score IS NULL"])
    args = ()
    if since:
        where.append("captured_at >= %s"); args = (since,)
    rows = db.q(f"SELECT id, crop_path FROM detections WHERE {' AND '.join(where)} ORDER BY id", args).fetchall()
    print(len(rows), "saved crops to score", flush=True)
    out = open(csv_out, "w") if csv_out else None
    done = 0
    for i in range(0, len(rows), batch):
        part = [(r[0], os.path.join(DATA, r[1])) for r in rows[i:i + batch]]
        part = [(d, p) for d, p in part if os.path.exists(p)]
        if not part:
            continue
        for (det, _), s in zip(part, m.score([Image.open(p).convert("RGB") for _, p in part])):
            if out:
                out.write(f"{det},{round(s[5], 4)}\n")
            else:
                db.q("UPDATE detections SET cybercab_score=%s WHERE id=%s", (round(s[5], 4), det))
        db.conn.commit(); done += len(part)
        if done % 1280 < batch:
            print(f"  {done}/{len(rows)}", flush=True)
    print("done", done)


def cmd_backfill_av(db, batch=64, since=None, csv_out=None):
    """Re-score saved crops with the current sensor-kit and brand scorers (clip_probe, av_score, zoox_prob,
    avride_prob), optionally only those captured at or after --since. --csv writes the scores instead of updating."""
    from PIL import Image
    add_columns(db)
    m = Models()
    where, args = ["crop_path IS NOT NULL"], ()
    if since:
        where.append("captured_at >= %s"); args = (since,)
    rows = db.q(f"SELECT id, crop_path FROM detections WHERE {' AND '.join(where)} ORDER BY id", args).fetchall()
    print(len(rows), "saved crops to score", flush=True)
    out = open(csv_out, "w") if csv_out else None
    done = 0
    r4 = lambda v: None if v is None else round(v, 4)
    for i in range(0, len(rows), batch):
        part = [(r[0], os.path.join(DATA, r[1])) for r in rows[i:i + batch]]
        part = [(d, p) for d, p in part if os.path.exists(p)]
        if not part:
            continue
        for (det, _), s in zip(part, m.score([Image.open(p).convert("RGB") for _, p in part])):
            v = (r4(s[1]), r4(s[2]), r4(s[6]), r4(s[7]))
            if out:
                out.write(f"{det},{','.join('' if x is None else str(x) for x in v)}\n")
            else:
                db.q("UPDATE detections SET clip_probe=%s, av_score=%s, zoox_prob=%s, avride_prob=%s WHERE id=%s", (*v, det))
        db.conn.commit(); done += len(part)
        if done % 1280 < batch:
            print(f"  {done}/{len(rows)}", flush=True)
    print("done", done)


def cmd_backfill_direction(db, batch=64):
    """Work out which way the car faces for saved likely-AV crops recorded before direction existed."""
    from PIL import Image
    add_columns(db)
    m = Models()
    rows = db.q("SELECT id, crop_path FROM detections WHERE facing IS NULL AND crop_path IS NOT NULL "
                "AND av_score >= %s ORDER BY id", (CANDIDATE,)).fetchall()
    print(len(rows), "saved crops to check")
    done = 0
    for i in range(0, len(rows), batch):
        part = [(r[0], os.path.join(DATA, r[1])) for r in rows[i:i + batch]]
        part = [(d, p) for d, p in part if os.path.exists(p)]
        if not part:
            continue
        for (det, _), s in zip(part, m.score([Image.open(p).convert("RGB") for _, p in part])):
            travel = TRAVEL_FROM_FACING[s[3]] if s[4] >= 0.6 else None
            db.q("UPDATE detections SET facing=%s, facing_conf=%s, travel=%s, travel_source=%s "
                 "WHERE id=%s AND travel IS NULL", (s[3], round(s[4], 3), travel, "facing" if travel else None, det))
        db.conn.commit(); done += len(part)
        print(f"  {done}/{len(rows)}", flush=True)


def cmd_stats(db):
    one = lambda s: db.q(s).fetchone()[0]
    print("cameras enabled:", one("SELECT count(*) FROM cameras WHERE enabled"),
          "| frames:", one("SELECT count(*) FROM frames"),
          "| vehicles recorded:", one("SELECT count(*) FROM detections"),
          "| crops saved:", one("SELECT count(*) FROM detections WHERE crop_path IS NOT NULL"),
          f"| AV candidates (score >= {CANDIDATE}):", one(f"SELECT count(*) FROM detections WHERE av_score >= {CANDIDATE}"))
    print("top candidates:")
    for r in db.q("SELECT camera_id, captured_at, round(CAST(av_score AS numeric), 2), box_w, crop_path FROM detections "
                  "WHERE crop_path IS NOT NULL ORDER BY av_score DESC LIMIT 10").fetchall():
        print("  ", *r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "cameras", "geocode", "build-probe", "run", "stats", "backfill-direction",
                                    "build-cybercab", "backfill-cybercab", "build-brand", "backfill-brand", "backfill-av", "cleanup"])
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="cleanup: report what would be deleted, delete nothing")
    ap.add_argument("--limit", type=int, default=0, help="only the first N cameras (testing)")
    ap.add_argument("--only", default="", help="only cameras whose id starts with this, e.g. ATX- or CT-")
    ap.add_argument("--interval", type=int, default=180, help="seconds between cycles")
    ap.add_argument("--all", action="store_true", help="backfill-cybercab: re-score every saved crop, not only unscored")
    ap.add_argument("--since", default=None, help="backfill-cybercab, backfill-av: only crops captured at or after this time")
    ap.add_argument("--csv", default=None, help="backfill-cybercab, backfill-av: write the scores to this file instead of updating")
    a = ap.parse_args()
    if a.cmd == "build-probe":
        return cmd_build_probe()
    if a.cmd == "build-cybercab":
        return cmd_build_cybercab()
    if a.cmd == "build-brand":
        return cmd_build_brand()
    if a.cmd == "init" and not os.environ.get("CAMPROBE_DB", "postgres").startswith("sqlite:"):
        create_database()
    db = DB()
    if a.cmd == "init":
        db.script(DDL_SQLITE if db.sqlite else DDL_PG); add_columns(db); print("tables ready; data folder:", DATA)
    elif a.cmd == "backfill-direction":
        cmd_backfill_direction(db)
    elif a.cmd == "backfill-cybercab":
        cmd_backfill_cybercab(db, rescore=a.all, since=a.since, csv_out=a.csv)
    elif a.cmd == "backfill-av":
        cmd_backfill_av(db, since=a.since, csv_out=a.csv)
    elif a.cmd == "backfill-brand":
        cmd_backfill_brand(db)
    elif a.cmd == "cameras":
        cmd_cameras(db)
    elif a.cmd == "geocode":
        cmd_geocode(db)
    elif a.cmd == "run":
        os.makedirs(DATA, exist_ok=True)
        try:
            cmd_run(db, a.once, a.limit, a.interval, a.only)
        except KeyboardInterrupt:
            print("stopped")
    elif a.cmd == "cleanup":
        cmd_cleanup(db, a.dry_run)
    elif a.cmd == "stats":
        cmd_stats(db)


if __name__ == "__main__":
    main()
