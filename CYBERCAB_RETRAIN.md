# Cybercab scorer: retrained on real camera crops (Dec 26, 2026)

## The problem
The first Cybercab scorer learned from 41 prototype and press photos. Real Cybercabs on Austin's traffic cameras
(small, angled, compressed) mostly scored 0.5–0.9, below the map's 0.9 cutoff, so they were never counted.

How we found out: a random sample of saved crops from each score band (PC copy of the data, Dec 20–25, ~916K
vehicles), checked by eye. Only crops where the Cybercab score beat the roof-sensor score were sampled.

| Old Cybercab score | Crops in band | Real Cybercabs in sample | Estimated real Cybercabs |
|---|---|---|---|
| 0.9+ (counted) | 143 | 57 of 63 | ~129 |
| 0.7–0.9 | 2,220 | 33 of 95 | ~770 |
| 0.5–0.7 | 9,518 | 5 of 94 | ~510 |
| 0.3–0.5 | 3,459 saved | 0 of 64 | ~0 |

At the 0.9 cutoff the old scorer found about **9%** of Cybercab sightings (precision 90%).

## The fix
`train_cybercab_camera.py`: a logistic probe on the same CLIP image embedding the collector already computes,
trained on real crops (`cybercab_labels.json`): 200 Cybercab crops (hand-checked, plus sure ones: old score 0.9+,
120+ px wide, daytime) and 5,398 others (hand-checked, your and Claude's labels of other vehicles, and a random
sample of ordinary cars). Two rounds: train, hand-label the crops the scorer was least sure about, retrain.
The old scorer is kept as `cybercab_probe_prototype.npz`.

## Test (crops the new scorer never trained on)
The test crops above (316 hand-labeled, unsure ones left out), with no training crop from the same camera within
2 hours of a test crop. Band-weighted estimates:

| | Recall at 0.9 | Precision at 0.9 | Ranking quality (weighted average precision) |
|---|---|---|---|
| Old scorer | ~9% | ~90% | 0.51 |
| New scorer | ~84% | ~100% (0 false in the test set) | 0.98 |

Also checked:
- **Ordinary cars:** 2,329 random ordinary-car crops held out from training. 4 scored 0.9+, and all 4 were real
  Cybercabs that the old scorer had put below 0.5.
- **Waymo and Zoox:** of 7,439 crops the roof-sensor score caught, 4 would switch to Cybercab: 3 were real
  Cybercabs, 1 was a Cybertruck.
- **New hits:** a random 48 of the ~900 saved crops that newly reach 0.9 were all real Cybercabs.

## Limits
- The test set covers crops whose old Cybercab score was 0.3+ and beat the sensor score. Cybercabs the old scorer
  put lower (seen in the ordinary-car sample) are only partly measured. The true count may be higher still.
- Few test Cybercabs were under ~90 px wide or at night, so recall there is less certain.
- Past counts improve only where a crop was saved: every vehicle scoring 0.5+, and a 10% sample of the rest.
  Cybercabs the old scorer put below 0.5 without a saved crop stay uncounted before the switch. New data is scored
  in full.
- These are sightings: a parked Cybercab seen in several snapshots counts once per pass window (4 minutes).
