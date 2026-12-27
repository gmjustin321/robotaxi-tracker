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

## Retrain (Dec 27, 2026)

The sensor-kit score (Waymo, Zoox, Avride) and the company split were retrained on real camera crops, the same way
as the Cybercab score. Files: `av_probe.npz`, `brand_probe.npz`, labels in `robotaxi_labels.json`, rebuild with
`train_robotaxi_camera.py`. The first versions are kept as `probe.npz` (still used for the zero-shot column) and
`brand_probe_prototype.npz`.

**Training data.** Bulk rows (2,707 crops scoring 0.9+ or confidently labeled robotaxis, 2,518 random low-scoring
crops) plus 673 crops labeled by eye in four rounds. Each round ranked unlabeled crops with the current model and
labeled the top of the ranking and its boundary: hidden Waymos and Zoox in the 0.5–0.9 band, robotaxis among the
"not a robotaxi" training rows, 144 night crops found among all 18,813 saved night crops below 0.5, and Avride
look-alikes. Hand labels are weighted 4×. Avride has 110 training crops (white-and-lavender Hyundai Ioniq 5s
with AVRIDE on the doors).

**Test.** The same held-out sample as above, which no training round touched:

| At the 0.9 cutoff | Old day | New day | Old night | New night |
|---|---|---|---|---|
| Share of robotaxi sightings counted | ~43% | ~60% | ~10% | ~32% |
| Share of counted that are real | ~97% | ~94% | 100% | 100% |

- The new score finds most robotaxis that scored 0.5–0.9 before (a70 day: 4 of 7 now pass, a70 night 7 of 11,
  a50 night 2 of 2). The day precision dip comes from one false match in the sample (a white Audi in glare).
- What it still misses: very blurry or tiny daytime crops, and night crops washed out by headlights that scored
  below 0.5 before. Those are a large share of the estimated total but rest on few test crops (2 day, 5 night),
  so the recall figures have wide ranges.
- Spot check on the PC's copy of Dec 20–25: of 48 random sightings the new score adds at 0.9+, 47 are real
  robotaxis (the miss is a white minivan). Of 48 random sightings it drops below 0.9, about 19 are real (most of
  those just under 0.9) and the rest ordinary cars.
- Company split on the held-out robotaxis: 77 of 83 right (Waymo 60/62, Zoox 11/11, Avride 6/10). Before, every
  Avride was called a Waymo.

**Limits.** History can only be re-scored where a crop was saved (every vehicle scoring 0.5+ under the old score,
plus a 10% sample). Night robotaxis that the old score put below 0.5 were mostly not saved, so counts before Dec 27
stay lower than counts after it, at night most of all.

**Result on the map (Austin, Dec 20–27, cutoff 0.9, after re-scoring every saved crop):** 6,544 robotaxi passes:
Waymo 3,319 (51%), Cybercab 1,538 (24%), Zoox 1,312 (20%), Avride 375 (6%). Robotaxis are about 0.7% of moving
vehicles over the week and about 0.9% in the first full day scored live with these models. Avride sightings drop
to almost none on Dec 24–25 (checked by eye: no Ioniq 5s among 48 daytime crops), which looks like a holiday pause
rather than a detection fault.

**Still uneven:** about 84% of Cybercabs are counted by day against about 60% of Waymo, Zoox and Avride, and about
a third at night. Next steps for consistency: more night training crops, and re-running this test on new days.
