# How many Waymos and Zoox the detector misses (Dec 26, 2026)

Same method as the Cybercab check ([CYBERCAB_RETRAIN.md](CYBERCAB_RETRAIN.md)): random saved crops from each
robotaxi-score band (sensor score beating the Cybercab score), Austin cameras, PC copy of Dec 20–25, split day
(7:00–17:59) and night, labeled by eye as Waymo, Zoox, other robotaxi or not. Below 0.5, where only a 10% sample of
crops is saved, 2,196 random ordinary-car crops were ranked with a quick robotaxi probe and the top 96 checked.

## Recall at the 0.9 cutoff (share of sightings counted)

| | Day | Night |
|---|---|---|
| Waymo | ~38% | ~14% |
| Zoox | ~37% | ~4% |
| Cybercab (retrained) | ~84% | few night examples in the test |

Estimated sightings per band (95% ranges are wide: each band rests on 30–50 hand-checked crops):

| Band (sensor score) | Waymo day | Waymo night | Zoox day | Zoox night |
|---|---|---|---|---|
| 0.9+ (counted) | ~1,630 | ~210 | ~310 | ~45 |
| 0.7–0.9 | ~1,250 | ~290 | ~210 | ~40 |
| 0.5–0.7 | ~1,380 | ~370 | ~0 | ~0 |
| below 0.5 | not found in the sample* | ~700 | ~320 | ~1,050 |

\* The ranking probe found night misses well but ranked daytime robotaxis poorly, so the day figures below 0.5 are
lower bounds. The 0.9+ band itself is clean: 62 of 63 sampled crops were real robotaxis.

## Other findings
- **Avride is counted as Waymo.** About 1 in 5 daytime "Waymo" sightings at 0.9+ (6 of 32) are white Hyundai
  Ioniq 5s with roof sensors. One crop shows "Avride" on the car. They are real robotaxis, but they inflate
  Waymo's count.
- **Waymo vs Zoox split is accurate:** 53 of 54 sampled 0.9+ robotaxis got the right company.
- **Why the earlier retraining test said 97% recall:** it measured recall only on crops that had been labeled,
  which were mostly ones already scoring high. A random sample across score bands is the fair test.

## What it means
- All counts are lower bounds. Night counts are far too low, Zoox's at night most of all.
- After the Cybercab fix, companies are detected unevenly: about 84% of Cybercabs against about 38% of Waymos by
  day. So shares of passes now overstate Cybercab against Waymo and Zoox, and the crash ratios shift with them.
- Fix: retrain the sensor-kit robotaxi scorer on real camera crops, the same way as the Cybercab one, with Avride
  as its own company.
