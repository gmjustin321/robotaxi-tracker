# AV recognition experiments (2026-12-16)

Data: one frame from each of 618 free cameras (Austin, SF, LA), captured 4:38 pm PT
(Austin was after dark). Reference photos: 223 freely licensed Wikimedia Commons
images (Waymo, Zoox, Cruise robotaxis; plain Jaguar I-Pace, plain Pacifica, police cars).

## Experiment 1 — pixels per car (`detect.py`)

Stock YOLO11s, 410 images, 3,440 vehicles.

| Source | Images | Median car width | Cars >= 60 px |
|---|---|---|---|
| Austin snapshot 1080p | 289 | 122 px | 1,202 of 1,437 |
| Austin snapshot 3328/4K | 8 | 82–279 px | 45 of 64 |
| LA video 1080p | 3 | 88 px | 34 of 40 |
| LA video 720p | 24 | 59 px | 136 of 274 |
| SF video 720p | 3 | 64 px | 42 of 76 |
| SF video 720x480 | 3 | 26 px | 12 of 70 |
| SF/LA snapshots 320x260 | 60 | 14–16 px | 13 of 1,284 |
| SF video 352x240 | 11 | 17 px | 0 of 118 |

## Experiment 2/3 — recognition vs image quality (`clip_tests.py`)

CLIP ViT-B/32 (LAION-2B). 180 reference car crops (92 AV, 88 look-alikes),
5-fold cross-validation. AUC: 1.0 = perfect ranking, 0.5 = coin flip.

| Car width | Zero-shot | Probe (clean training) | Probe (degraded training) |
|---|---|---|---|
| full photo | 0.95 | 0.995 | 0.99 |
| 128 px | 0.88 | 0.96 | 0.96 |
| 96 px | 0.85 | 0.92 | 0.94 |
| 64 px | 0.69 | 0.87 | 0.92 |
| 48 px | 0.66 | 0.76 | 0.84 |
| 32 px | 0.61 | 0.60 | 0.70 |
| 16 px | 0.49 | 0.42 | 0.50 |
| 128 px, night | 0.79 | 0.89 | 0.92 |
| 64 px, night | 0.58 | 0.60 | 0.73 |

## Experiment 4 — scan of 1,862 real camera crops (>= 40 px wide)

Ranking by the geometric mean of zero-shot and degraded-probe scores put three real
robotaxis at ranks 1–3 (`out/found_avs.jpg`):
- Zoox, ATX-582 Cesar Chavez St / Red River St
- Zoox, ATX-1505 Cesar Chavez St / Nueces St
- Waymo Jaguar I-Pace, ATX-508 Enfield Rd / Exposition Blvd

No crop scored above 0.9 on the probe, and false positives near the top are mostly
night headlight glare and a Cybertruck light bar. `out/camera_scores.csv` has every score.
