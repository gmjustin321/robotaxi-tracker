# Robotaxi Tracker

Counts robotaxis (Waymo, Zoox, Tesla Cybercab) on public traffic cameras with computer vision, and shows where
and how often they drive on a live map.

**Live map: https://robotaxi-austin-pings.duckdns.org**

![The live map: robotaxi passes per Austin traffic camera, a company leaderboard and a "Waymo spotted!" bubble](docs/map.jpg)

## What it found (Austin, Dec 2026)

- Robotaxis are about **0.9% of the moving vehicles** that central Austin's traffic cameras see over Dec 20–27, and about
  1.1% in the latest full day (0.4% before the retrains).
- **Waymo makes up about half** of robotaxi passes, Zoox a quarter, Tesla's Cybercab about 18% and Avride about 6%.
  (Before the Cybercab scorer was retrained on camera crops on Dec 26, it missed ~9 in 10 Cybercabs:
  [CYBERCAB_RETRAIN.md](CYBERCAB_RETRAIN.md). Before the Dec 27 retrain, about 4 in 10 Waymos and Zoox were counted by
  day and Avrides were counted as Waymos: [WAYMO_ZOOX_ACCURACY.md](WAYMO_ZOOX_ACCURACY.md). A second Dec 27 pass
  evened detection out: about 3 in 4 Waymos, Zoox and Avrides are now counted by day, against about 84% of Cybercabs.)
- Detection gets much weaker at night: about two thirds of the vehicles it flags at night are too dark or blurry to judge.

## How it works

```mermaid
flowchart LR
  A[490 public traffic cameras<br/>City of Austin, Caltrans] -->|every 2.5 min| B[collector<br/>YOLO finds vehicles<br/>CLIP probes score robotaxis]
  B --> C[(PostgreSQL<br/>frames, detections)]
  L[Claude API labeler<br/>+ manual review] --> C
  C --> D[dbt<br/>staging → intermediate → marts<br/>42 tests]
  D --> E[map server<br/>read-only]
  E --> F[Caddy<br/>HTTPS] --> G((visitors))
```

1. **Collect.** `collector.py` checks each camera every 2.5 minutes. Austin's cameras take a new picture
   every 5 minutes, so checking twice as often catches every one. Unchanged pictures are skipped without running
   the models, and a full round of new pictures takes about 4 minutes on 4 ARM cores.
2. **Detect.** YOLO11 finds every vehicle. Each one is scored with small classifiers trained on CLIP image embeddings:
   a robotaxi score (roof sensor kits), a Cybercab score (its shape), and Waymo vs. Zoox vs. other.
3. **Label.** `llm_label.py` sends saved crops to Claude, which answers with a company and a 0–100 confidence.
   Answers at 95+ are trusted; the rest wait for a person on the labeling page. About 0.7¢ per image.
4. **Model.** dbt turns raw rows into the tables the map reads: one row per *pass* (a car stopped at a light for
   three frames counts once), hourly traffic per camera, leaderboards and observed operating areas.
   `agg_camera_traffic_hourly` is incremental and can't be fully rebuilt, so the daily cleanup can delete raw rows
   after 90 days without changing any all-time count.
5. **Serve.** A small Python server answers the map's API from the dbt marts. In public mode it is read-only,
   connects as a database user that can only read, caches answers for a minute and only serves robotaxi photos.

## Accuracy

Measured on a stratified random sample of 132 detections (by score band and day/night), labeled by Claude and
spot-checked by eye (`accuracy_test.py`, results in `accuracy_report.md` and `accuracy_companies.md`):

| Cutoff | Share that are real robotaxis |
|---|---|
| score ≥ 0.9 (the map's default) | about 97% |
| score ≥ 0.8 | about 74% |

The company is right 96% of the time. Not measured yet: how many robotaxis the model misses (recall).

## Crash rates

NHTSA's self-driving crash reports for Austin, joined with our pass counts (`load_nhtsa.py`, details in
[CRASH_RATES.md](CRASH_RATES.md)). First comparison, Aug–Oct 2026 crashes against December passes: Waymo is
involved in crashes somewhat more than its share of passes (1.24×), Cybercabs more (1.53×), Avride about as many
(1.24×, few crashes) and Zoox far fewer (0.07×).
(An earlier "Cybercabs 6×" came from undercounting Cybercabs; see CYBERCAB_RETRAIN.md.) A true
monthly rate per 1,000 passes starts with NHTSA's Feb 2027 release.

## Stack

Python · PostgreSQL · dbt · PyTorch (YOLO11, OpenCLIP) · scikit-learn · Claude API · Leaflet · Docker Compose · Caddy ·
Oracle Cloud (Always Free ARM server)

## Run it

```sh
sh docker/download_models.sh          # the two model files (625 MB), checked against their hashes
cp .env.example .env                   # then set PGPASSWORD (e.g. openssl rand -hex 24)
docker compose up -d --build           # Postgres, collector, dbt and the map on http://localhost:8780
```

On a first start the collector loads the camera list and looks up each camera's street (one request a second, per
OpenStreetMap's policy). `docker/ORACLE_SETUP.md` covers running it on a free Oracle Cloud server and making the map
public with HTTPS; `COLLECTOR.md` documents the collector, labeling and retention.

## Privacy

It looks for robotaxis, which are commercial fleets, and reads no licence plates. Photos of ordinary cars are kept
for 30 days for spot checks, never shown publicly, and not part of this repo. Camera images come from the public feeds
of the City of Austin and Caltrans; street names from OpenStreetMap (Nominatim); jobs and residents from the US Census
(LODES 2024 and 2020 Census).

## Files

| Path | What |
|---|---|
| `collector.py` | camera list, collection, scoring, retention cleanup |
| `llm_label.py` | Claude labeling layer |
| `accuracy_test.py`, `retrain.py` | accuracy measurement and retraining experiments |
| `load_nhtsa.py`, `CRASH_RATES.md` | NHTSA crash reports loader and the crash-rate analysis |
| `train_cybercab_camera.py`, `cybercab_labels.json`, `CYBERCAB_RETRAIN.md` | Cybercab scorer trained on real camera crops, its labels, and the before/after test |
| `dbt/` | dbt project: sources, staging, intermediate, marts, tests |
| `app/` | map server and pages |
| `docker/`, `docker-compose.yml`, `Dockerfile*` | containers, server setup, public HTTPS |
| `refs/*.csv` | the Wikimedia Commons reference photos used for training, with authors and licences |
