### sample-A (98 frames at 5 fps)

Detections per frame (merged, score >= 0.5) by class, and objects tracked-present per frame:

| model | person | car | cat | dog | tracked-present objects/frame | distinct track ids (present) |
|---|---|---|---|---|---|---|
| v9-s | 0.86 | 0.15 | 0.00 | 0.01 | 0.82 | 5 |
| v9-m | 0.87 | 0.32 | 0.00 | 0.06 | 0.89 | 7 |
| v9-c | 0.87 | 0.11 | 0.00 | 0.08 | 0.77 | 6 |

Agreement with v9-c (tracked; share of v9-c's objects also found, IoU >= 0.5, same class; and reverse = share of the other model's objects v9-c also has):

| model | person (n) | car (n) | cat (n) | dog (n) | all (n) | reverse, all |
|---|---|---|---|---|---|---|
| v9-s | 95.9 (73) | 100.0 (1) | - (0) | 0.0 (1) | 94.7 (75) | 88.8 (80) |
| v9-m | 97.3 (73) | 100.0 (1) | - (0) | 0.0 (1) | 96.0 (75) | 82.8 (87) |

Agreement with v9-c (detections; share of v9-c's objects also found, IoU >= 0.5, same class; and reverse = share of the other model's objects v9-c also has):

| model | person (n) | car (n) | cat (n) | dog (n) | all (n) | reverse, all |
|---|---|---|---|---|---|---|
| v9-s | 91.8 (85) | 45.5 (11) | - (0) | 12.5 (8) | 80.8 (104) | 84.0 (100) |
| v9-m | 97.6 (85) | 63.6 (11) | - (0) | 50.0 (8) | 90.4 (104) | 77.0 (122) |

Per-class detection score distribution (p10 / p50 / p90, n):

| model | person | car | cat | dog |
|---|---|---|---|---|
| v9-s | 0.72 / 0.89 / 0.92, n=84 | 0.51 / 0.56 / 0.77, n=15 | n=0 | 0.68 / 0.68 / 0.68, n=1 |
| v9-m | 0.68 / 0.88 / 0.92, n=85 | 0.52 / 0.60 / 0.74, n=31 | n=0 | 0.54 / 0.60 / 0.83, n=6 |
| v9-c | 0.59 / 0.89 / 0.92, n=85 | 0.52 / 0.56 / 0.76, n=11 | n=0 | 0.63 / 0.69 / 0.82, n=8 |

### sample-B (75 frames at 5 fps)

Detections per frame (merged, score >= 0.5) by class, and objects tracked-present per frame:

| model | person | car | cat | dog | tracked-present objects/frame | distinct track ids (present) |
|---|---|---|---|---|---|---|
| v9-s | 0.67 | 1.17 | 0.00 | 0.00 | 1.63 | 3 |
| v9-m | 0.68 | 1.83 | 0.00 | 0.00 | 2.37 | 3 |
| v9-c | 0.69 | 1.97 | 0.00 | 0.00 | 2.48 | 4 |

Agreement with v9-c (tracked; share of v9-c's objects also found, IoU >= 0.5, same class; and reverse = share of the other model's objects v9-c also has):

| model | person (n) | car (n) | cat (n) | dog (n) | all (n) | reverse, all |
|---|---|---|---|---|---|---|
| v9-s | 98.0 (49) | 54.7 (137) | - (0) | - (0) | 66.1 (186) | 100.0 (122) |
| v9-m | 95.9 (49) | 93.4 (137) | - (0) | - (0) | 94.1 (186) | 97.8 (178) |

Agreement with v9-c (detections; share of v9-c's objects also found, IoU >= 0.5, same class; and reverse = share of the other model's objects v9-c also has):

| model | person (n) | car (n) | cat (n) | dog (n) | all (n) | reverse, all |
|---|---|---|---|---|---|---|
| v9-s | 96.2 (52) | 57.4 (148) | - (0) | - (0) | 67.5 (200) | 97.1 (138) |
| v9-m | 96.2 (52) | 89.2 (148) | - (0) | - (0) | 91.0 (200) | 96.3 (188) |

Per-class detection score distribution (p10 / p50 / p90, n):

| model | person | car | cat | dog |
|---|---|---|---|---|
| v9-s | 0.85 / 0.91 / 0.92, n=50 | 0.56 / 0.85 / 0.88, n=88 | n=0 | n=0 |
| v9-m | 0.87 / 0.91 / 0.93, n=51 | 0.56 / 0.73 / 0.93, n=137 | n=0 | n=0 |
| v9-c | 0.85 / 0.91 / 0.93, n=52 | 0.60 / 0.80 / 0.92, n=148 | n=0 | n=0 |
