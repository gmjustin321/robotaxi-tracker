# Retraining test: old vs new robotaxi scorer

2505 labeled crops (412 robotaxi, 2093 not). Test: 462 crops from 61 cameras neither model trained on. New scorer: new probe (C=8), picked by cross-validation on the training cameras.

## all test crops: 462 crops, 71 robotaxis
- average precision (ranking quality, 1 = perfect): old 1.000, new 1.000
- at score >= 0.8: old 97% precision, 100% recall (2 false, 0 missed) | new 100% precision, 99% recall (0 false, 1 missed)
- at score >= 0.9: old 100% precision, 97% recall (0 false, 2 missed) | new 100% precision, 93% recall (0 false, 5 missed)

## flagged crops only (old score >= 0.5): 78 crops, 71 robotaxis
- average precision (ranking quality, 1 = perfect): old 1.000, new 1.000
- at score >= 0.8: old 97% precision, 100% recall (2 false, 0 missed) | new 100% precision, 99% recall (0 false, 1 missed)
- at score >= 0.9: old 100% precision, 97% recall (0 false, 2 missed) | new 100% precision, 93% recall (0 false, 5 missed)

## day: 370 crops, 69 robotaxis
- average precision (ranking quality, 1 = perfect): old 1.000, new 1.000
- at score >= 0.8: old 97% precision, 100% recall (2 false, 0 missed) | new 100% precision, 99% recall (0 false, 1 missed)
- at score >= 0.9: old 100% precision, 97% recall (0 false, 2 missed) | new 100% precision, 93% recall (0 false, 5 missed)

## night: 92 crops, 2 robotaxis
- average precision (ranking quality, 1 = perfect): old 1.000, new 1.000
- at score >= 0.8: old 100% precision, 100% recall (0 false, 0 missed) | new 100% precision, 100% recall (0 false, 0 missed)
- at score >= 0.9: old 100% precision, 100% recall (0 false, 0 missed) | new 100% precision, 100% recall (0 false, 0 missed)

## Robotaxi type, 66 test robotaxis with a known type
- right: old 97%, new 97%
  - waymo: 38 crops; old right 38, new right 38
  - zoox: 24 crops; old right 24, new right 22
  - cybercab: 2 crops; old right 2, new right 2
  - other: 2 crops; old right 0, new right 2
