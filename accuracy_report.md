# Accuracy test: how often a sighting is really a robotaxi

Random sample of 132 saved crops scoring 0.8 or higher, drawn by score band and day/night, then weighted by how many crops each band really has.

True answer: your label first, else Claude's label at 80%+ confidence; anything else is 'unclear' and left out of the main number.

Sources of the true answers: 116 claude, 7 none, 9 you

## Precision by cutoff (share of sightings at or above the cutoff that are real robotaxis)

| Cutoff | When | Crops in database | Sampled: real / not / unclear | Precision | 95% range | If all unclear were wrong / right |
|---|---|---|---|---|---|---|
| 0.80 | day | 6,461 | 50 / 7 / 13 | **73%** | 52%-86% | 57% / 83% |
| 0.80 | night | 907 | 46 / 2 / 14 | **83%** | 53%-95% | 53% / 90% |
| 0.80 | all | 7,368 | 96 / 9 / 27 | **74%** | 52%-87% | 57% / 84% |
| 0.90 | day | 2,447 | 41 / 0 / 4 | **100%** | 84%-100% | 92% / 100% |
| 0.90 | night | 228 | 39 / 0 / 8 | **100%** | 74%-100% | 70% / 100% |
| 0.90 | all | 2,675 | 80 / 0 / 12 | **100%** | 83%-100% | 90% / 100% |
| 0.95 | day | 987 | 22 / 0 / 3 | **100%** | 85%-100% | 88% / 100% |
| 0.95 | night | 32 | 29 / 0 / 3 | **100%** | 88%-100% | 91% / 100% |
| 0.95 | all | 1,019 | 51 / 0 / 6 | **100%** | 85%-100% | 88% / 100% |

## By score band (not cumulative)

| Band | When | Crops in database | real / not / unclear | Precision |
|---|---|---|---|---|
| 0.80-0.90 | day | 4,014 | 9 / 7 / 9 | 56% |
| 0.80-0.90 | night | 679 | 7 / 2 / 6 | 78% |
| 0.90-0.95 | day | 1,460 | 19 / 0 / 1 | 100% |
| 0.90-0.95 | night | 196 | 10 / 0 / 5 | 100% |
| 0.95+ | day | 987 | 22 / 0 / 3 | 100% |
| 0.95+ | night | 32 | 29 / 0 / 3 | 100% |

## Which robotaxi (model's guess vs true answer, 94 real robotaxis)

Right type: 90/94 = 96% (unweighted).

| True | Model said | Count |
|---|---|---|
| waymo | waymo | 66 |
| zoox | zoox | 18 |
| cybercab | cybercab | 6 |
| other | waymo | 3 |
| zoox | waymo | 1 |

Precision is weighted by band size. The 95% range combines each band's Wilson interval, weighted the same way (on the cautious side); it is wide where few crops were sampled. 'Unclear' includes crops Claude couldn't judge and any sampled crops that were never labeled. Recall (how many robotaxis the scores miss) is not measured here.
