# camprobe collector

Every 3 minutes it:
1. Checks every camera (about 386 Austin stills and 38 usable LA/SF video feeds).
   An Austin image that hasn't changed since last time is skipped.
2. Finds every vehicle (YOLO11s) and drops ones that haven't moved (parked cars)
   or are narrower than 40 px.
3. Scores each remaining vehicle for "looks like an AV" (CLIP zero-shot × a small
   classifier trained on reference photos) → `av_score`, 0 to 1.
4. Writes one row per frame and one per vehicle to Postgres, and saves crop
   images to disk: every vehicle with `av_score >= 0.5`, plus a random 10% of the
   rest as negatives for training. One downscaled full frame per camera every
   3 hours is kept for context, plus any frame with a car scoring 0.9 or higher.

Video feeds smaller than 480 px tall are switched off automatically (cars are
too small there). Feeds that fail 3 times in a row are retried every 20th cycle.

## One-time setup

Run these from the collector folder. Windows blocks .ps1 scripts by default, so each
command starts PowerShell with that check turned off for that one script only.


1. **Save your Postgres password** in your own PowerShell window (not in chat).
   The first line asks for it without showing it:
   ```powershell
   $p = Read-Host "Postgres password" -AsSecureString
   ```
   ```powershell
   [Environment]::SetEnvironmentVariable("PGPASSWORD", [Net.NetworkCredential]::new("", $p).Password, "User")
   ```
   This stores it as plain text in your Windows user settings, readable by
   programs running as you. The collector reads it from there.
2. **Create the database, tables and camera list:**
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run_collector.ps1 init
   ```
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run_collector.ps1 cameras
   ```

## Running it

The collector runs as the Windows scheduled task **"camprobe collector"**. It
starts at every logon, runs hidden, and `run_forever.ps1` restarts it a minute
after it ever exits. It doesn't depend on any app or window staying open.
The computer must stay awake (set Windows sleep to "Never" while collecting).

- Output log: `D:\camprobe_data\logs\collector-<date>.log` (one line per cycle).
- Stop it (until next logon): `powershell -ExecutionPolicy Bypass -File .\stop_collector.ps1`
- Start it again: `Start-ScheduledTask -TaskName "camprobe collector"`
- Remove the task for good: `Unregister-ScheduledTask -TaskName "camprobe collector"`
  (run `stop_collector.ps1` first).

If you start `run_collector.ps1 run` by hand while the task runs, the task's
loop notices the second copy and waits, but your copy and the task's copy can
still overlap for a cycle, so stop the task first.

Check progress at any time:
```powershell
powershell -ExecutionPolicy Bypass -File .\run_collector.ps1 stats
```

## Where things go

- Crops and frames: `D:\camprobe_data\crops\<date>\<camera>\` and `...\frames\...` (set in `run_collector.ps1`)
- Tables: `cameras`, `frames`, `detections` in the `camprobe` database.
  `detections.label` / `label_source` / `labeled_at` are empty, ready for labelling.

Useful query, best candidates first:
```sql
SELECT camera_id, captured_at, av_score, box_w, crop_path
FROM detections WHERE crop_path IS NOT NULL ORDER BY av_score DESC LIMIT 50;
```

## Expected size

From the test run: a full cycle takes about 80–120 s on this PC (CPU only), and
storage is roughly 2 GB a day (about 40 GB over 3 weeks). Postgres grows by
roughly 500,000 vehicle rows (about 100 MB) a day.

## What's in this folder

- `collector.py`: the collector. `run_collector.ps1` runs it with `.venv`.
- `run_forever.ps1`: what the scheduled task runs; keeps the collector going and writes the log.
- `stop_collector.ps1`: stops the task and the collector.
- `.venv\`: its own Python environment (torch, YOLO, CLIP, psycopg, ffmpeg).
  To rebuild it: `python -m venv .venv`, then `.venv\Scripts\python.exe -m pip install -r requirements.txt`.
- `yolo11s.pt`, `weights\`: the car detector and CLIP model (about 620 MB).
- `probe.npz`: the small AV scorer. Rebuild it from `refs\` with `run_collector.ps1 build-probe`.
- `refs\`: the 223 Wikimedia Commons reference photos (licences and authors in `refs\refs.csv`).
- `RESULTS.md`: the experiments behind the scoring.

## Direction of travel

Each likely AV (score 0.5 or higher) gets a `travel` value in the `detections` table:

- **Video cameras (LA, SF):** the collector grabs a 0.6-second clip (6 frames), follows the car through it, and records
  `toward`, `away`, `left` or `right` (relative to the camera), with `travel_source = 'video'` and the raw movement in
  `motion_dx`, `motion_dy` (pixels) and `motion_scale` (how much the car grew; above 1 = coming closer).
- **Still cameras (Austin), or when a car can't be followed:** the image model guesses which way the car faces
  (`facing` = front / back / side, `facing_conf`). Front becomes `toward`, back `away`, side `across`;
  `travel_source = 'facing'`. Only guesses with confidence 0.6 or higher are used. This doesn't work on Zoox
  vehicles, which have no front or back.

To turn that into north / south / east / west, set which way a camera looks in the map app (stored in
`cameras.heading_deg`, 0 = north, 90 = east). Austin's cameras can be turned remotely, so a heading can go stale.

To add facing to crops saved before this existed (or while an old copy of the collector was running):

    powershell -ExecutionPolicy Bypass -File C:\Users\gmjus\camprobe\run_collector.ps1 backfill-direction

## Map app

    powershell -ExecutionPolicy Bypass -File C:\Users\gmjus\camprobe\run_app.ps1

Opens http://127.0.0.1:8780: robotaxi passes per camera, direction, sighting photos with AV / Not AV buttons
(saved as labels), and the camera-heading setting. It only listens on this computer.

## Tesla Cybercab

Cybercabs have no roof sensors, so the sensor-kit score can't see them. Each vehicle also gets a
`cybercab_score` (0–1) from its shape: a CLIP zero-shot check plus a small classifier trained on the
Cybercab photos in `refs_cybercab` (Wikimedia Commons, freely licensed; see `refs_cybercab\refs.csv`)
against other Teslas (Model Y, Model 3, Cybertruck) and the AV reference set. A crop is kept, and a
pass counted, when either score clears the cutoff; the map marks which one it was.

    .\run_collector.ps1 build-cybercab       # retrain after adding photos to refs_cybercab
    .\run_collector.ps1 backfill-cybercab    # score crops saved before the Cybercab score existed

Limits: every reference photo is the gold show car, mostly in showrooms, and Tesla's Model Y robotaxis
look like private Model Ys from a traffic camera, so they are not counted.

## Waymo or Zoox

Vehicles caught by the roof-sensor score also get `zoox_prob`: the chance it's a Zoox rather than a Waymo
(CLIP zero-shot plus a classifier trained on the 90 Waymo and Zoox reference photos in `refs\`). The map calls a
vehicle Zoox at `zoox_prob >= 0.35` (checked by eye: real Zoox often score 0.35-0.5, Waymos below 0.35).

- Retrain: `run_collector.ps1 build-brand` (writes `brand_probe.npz`)
- Score crops saved before it existed: `run_collector.ps1 backfill-brand`

## Labeling

Open http://127.0.0.1:8780/label (or "Label crops" on the map). Night crops first, highest score first.
Keys: 1 Waymo, 2 Zoox, 3 Cybercab, N/0 not a robotaxi, S can't tell, U/Backspace undo.
Labels are stored in `detections.label` ('av', 'not_av', 'unsure') and `detections.label_kind`
(waymo / zoox / cybercab) and override the model on the map. The side panel shows accuracy by day and night.

## LLM labeling layer

`llm_label.py` sends saved crops to Claude (model `claude-opus-5-5`), which labels each one Waymo, Zoox,
Cybercab, other robotaxi, not a robotaxi, or can't tell, with a 0-100 confidence and a one-line reason.

- **95% or more:** the map trusts the label without you: "not a robotaxi" removes the sighting, and a robotaxi
  label sets its type (`LLM_CONF` in `app/server.py`).
- **Below 95%, or "can't tell":** the crop stays in the labeling page's **Needs you** queue, which shows the
  LLM's guess and reason.
- **Your label always wins.** The **Check the LLM** queue shows crops the LLM was 95%+ sure about, so you can
  spot-check them; the side panel shows how often it matched you. If it's right much less than 95% of the time,
  raise `LLM_CONF`.

Run it (it labels the highest-scoring unlabeled crops first and stops at the dollar limit):

    .venv\Scripts\python.exe -E -P llm_label.py --limit 30 --max-dollars 1
    .venv\Scripts\python.exe -E -P llm_label.py --limit 2000 --max-dollars 25

It needs Claude API credentials, billed to a Claude Console account (separate from claude.ai): either sign in
with Anthropic's `ant` CLI (`ant auth login`), or put an API key in the Windows user setting `ANTHROPIC_API_KEY`.
Every crop costs a little; the script prints the running cost.

## Retraining test

`retrain.py` retrains the robotaxi scorer and the type scorer on labeled camera crops (your labels, Claude's
confident ones, and a sample of low-score ordinary traffic) and tests old vs new on about 20% of cameras that
neither model trains on. It writes `retrain_report.md` and changes nothing live; `--save` also saves the new
scorers as `probe_v2.npz` / `kind_v2.npz`.

    .venv\Scripts\python.exe -E -P retrain.py

First run (Dec 22, 412 robotaxi crops): old and new both near-perfect on the test cameras, so the test couldn't
tell them apart. Almost every labeled robotaxi was a crop the old scorer already rated highest, and only 7 test
crops were look-alikes. The test needs labels on a random sample of crops, especially scores 0.5-0.9 and night.

## dbt models (analytics tables)

`C:\Users\gmjus\camprobe\dbt` builds tested tables from the raw data into the `analytics_staging`,
`analytics_intermediate` and `analytics_marts` schemas of the `camprobe` database. `analytics_marts.fct_robotaxi_passes`
is where the map now gets its counts (checked against the old map code: 2,489 = 2,489 on Dec 24). The scheduled task
"camprobe dbt build" keeps `dbt_loop.ps1` running: the map's two tables refresh every 2 minutes, and everything is
rebuilt and tested hourly. Run it by hand with `run_dbt.ps1`. Details and example queries: `dbt\README.md`.

## Accuracy test (precision on a random sample)

`accuracy_test.py` measures how often a sighting at or above a cutoff is really a robotaxi. It draws a
random sample from each score band (0.80-0.90, 0.90-0.95, 0.95+), day and night, so the result isn't
skewed toward the easy top-scoring crops, then weights each band by how many crops it really has.

```powershell
$env:CAMPROBE_DATA = "D:\camprobe_data"
.\.venv\Scripts\python.exe -E -P accuracy_test.py sample                       # draws accuracy_sample.json
.\.venv\Scripts\python.exe -E -P llm_label.py --ids accuracy_sample.json --max-dollars 1
.\.venv\Scripts\python.exe -E -P accuracy_test.py report                       # writes accuracy_report.md
```

The true answer is your label first, else Claude's at 80%+; anything else counts as "unclear" and is
shown as a best/worst-case range. Labeling sampled crops yourself on the labeling page makes the number
independent of Claude. First run (Dec 24, 132 crops): 100% of clear crops at 0.9+ were robotaxis
(95% range 83-100%), 74% at 0.8+; type right 96% of the time.

## Census background layer (jobs and residents)

The map's **Jobs / Residents** buttons shade the Austin area by US Census density: LEHD LODES 2024 jobs
located in each census block, and workers who live in each block (the block population count needs a
Census API key, so "residents" means resident workers). `load_census.py` loads the blocks from
`D:\camprobe_data\census` into the `census_blocks` table (checked against the Census SHA-256 sums); dbt
builds `agg_density_grid` (quarter-mile squares the map draws) and `dim_camera_context` (jobs and
resident workers within half a mile of each camera, next to its passes). The data changes once a year:
re-run `load_census.py` after downloading a newer year.

## Where seen (observed operating areas)

No company publishes its Austin geofence for reuse (Waymo's site terms forbid copying its map data), so the
map's **Where seen** layer draws each company's area from our own cameras instead. dbt's
`agg_company_footprint` splits Austin into half-mile squares and, for each company and square with a working
camera, marks it regular (10+ passes at the 0.9 cutoff), occasional (2-9), once (could be a false match) or
watched-but-never-seen (500+ frames, no passes). The outline goes round every square seen twice or more. It
only reaches as far as the cameras do. The thresholds are vars in `dbt/dbt_project.yml`.

## Running it in containers / on a cloud server

`Dockerfile`, `Dockerfile.dbt` and `docker-compose.yml` package the database, collector, dbt and the map
as four containers; settings go in `.env` (copy `.env.example`). `docker/ORACLE_SETUP.md` walks through
moving it all to Oracle's free ARM server, including copying the database over with
`docker/package_for_server.ps1` and `docker/import_data.sh`.

## Retention (deleting old raw data)

Off on this PC; on in the containers (`CAMPROBE_RETENTION=1`). Once a day the collector runs a cleanup
(`collector.py cleanup`, or `cleanup --dry-run` to only report):

| Data | Kept |
|---|---|
| Labeled vehicles, robotaxi sightings (0.8+) and their images, all rows scoring 0.5+ | forever |
| dbt summaries: traffic per camera per hour, passes, sightings, footprints | forever |
| Images of "maybe" vehicles (0.5-0.8) | 90 days (`CAMPROBE_KEEP_MAYBE_IMAGES_DAYS`) |
| Images of ordinary cars, full camera frames | 30 days (`..._SAMPLE_IMAGES_DAYS`, `..._FRAME_IMAGES_DAYS`) |
| Rows of ordinary cars, frames with no vehicle row left | 90 days (`CAMPROBE_KEEP_ROWS_DAYS`, at least 8) |

Traffic counts survive because dbt's `agg_camera_traffic_hourly` is incremental with `full_refresh=false`:
each run re-adds only the last 3 hours and never rebuilds from the raw rows. The cleanup deletes rows only
when that rollup is up to date. Passes need no change: they come from rows scoring 0.8+ or labeled, which
are never deleted. If free disk drops below `CAMPROBE_MIN_FREE_GB` (5), the collector keeps counting but
stops saving images. Tested on an aged copy of the database: every all-time number on the map was identical
before and after the cleanup, also after `dbt build --full-refresh`.
