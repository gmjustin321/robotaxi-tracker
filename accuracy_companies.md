# Accuracy by robotaxi company

Same random sample as accuracy_report.md. Each crop is weighted by how many crops its score band really has, so the shares describe the whole database, not just the sample.

## Cutoff 0.9: of the sightings the model calls each company, how many really are

| Model says | Sampled: right / wrong company / not robotaxi / unclear | Precision (clear crops, weighted) | 95% range |
|---|---|---|---|
| Waymo | 59 / 3 / 0 / 7 | **99.8%** | 89%-100% |
| Zoox | 15 / 0 / 0 / 1 | **100%** | 71%-100% |
| Cybercab | 1 / 0 / 0 / 6 | **100%** | 21%-100% |

Of the real robotaxis at 0.9+, how many the model gave the right company:

| Really | Sampled | Model said the right company | Model's other answers |
|---|---|---|---|
| Waymo | 59 | 59 of 59 | - |
| Zoox | 16 | 15 of 16 | 1 called Waymo |
| Cybercab | 1 | 1 of 1 | - |
| Avride / other | 2 | 0 of 2 | 2 called Waymo |

## Cutoff 0.8: of the sightings the model calls each company, how many really are

| Model says | Sampled: right / wrong company / not robotaxi / unclear | Precision (clear crops, weighted) | 95% range |
|---|---|---|---|
| Waymo | 66 / 4 / 4 / 13 | **82%** | 66%-91% |
| Zoox | 18 / 0 / 4 / 5 | **56%** | 30%-78% |
| Cybercab | 6 / 0 / 1 / 11 | **94%** | 54%-100% |

Of the real robotaxis at 0.8+, how many the model gave the right company:

| Really | Sampled | Model said the right company | Model's other answers |
|---|---|---|---|
| Waymo | 66 | 66 of 66 | - |
| Zoox | 19 | 18 of 19 | 1 called Waymo |
| Cybercab | 6 | 6 of 6 | - |
| Avride / other | 3 | 0 of 3 | 3 called Waymo |

Cybercab calls outside Austin in the sample: 8 (Cybercabs only run in Austin).

Robotaxis you labeled before labels had a company count as unclear here. The model has no Avride class, so every Avride counts as a wrong company. Ranges are Wilson intervals on the sampled counts; they are wide where a company has few sampled crops.
