# Region model comparison: YOLOv9-s vs -m vs -c at 320 (host, float ONNX)

Setup: `regionpipe.run --mode frigate --startup full --cap 12 --fps 5 --pace max`, full-frame model fixed to v9-c 640 for all
three runs, so only the 320 region model varies. v9-m 320 built here: `export_mit_yolov9.py v9-m --size 320x320 --fuse`, then
`convert/make_pp.py --size 320` (cut graph checked against decode_split: max box diff 6e-5 px, scores identical).
Cost = accelerator ms per 320 pass on one core; v9-s and v9-c measured, **v9-m = 0.85 x v9-c, an estimate**.
MOT17-02 (first 20 s, 100 frames), MOT17-04 (first 15 s, 75 frames), MOT17-09 (whole sequence, 88 frames), person labels only,
static cameras, GT = class 1, flag 1, visibility >= 0.25. Scripts: run_all.sh, run_025.sh, pipe_eval.py, incrop_eval.py, home_eval.py.

## 1. Pipeline recall at IoU 0.5 by GT person height (px in the 1080p frame)

Score >= 0.5 is the pipeline's normal filter. The >= 0.25 numbers come from separate runs with `--min-score 0.25`
(the filter feeds the tracker and region selection, so those runs differ in dynamics, not only in the cut).
Totals are low because MOT17-02/04 are crowded with small/occluded people and the full-frame pass is v9-c 640 in every run;
read the model differences, not the absolute level. MOT17-04 is almost all full-frame passes (0.43 regions + 0.96 full per frame), so the region model hardly matters there.

**MOT17-02** (score >= 0.5; GT persons: <32 7, 32-64 242, 64-128 767, 128-256 121, >=256 426, all 1563)

| model (ms/320 pass) | 32-64 | 64-128 | 128-256 | >=256 | all | FP/frame | regions/frame | full passes/frame |
|---|---|---|---|---|---|---|---|---|
| v9-s (15.0) | 4.1 | 37.2 | 79.3 | 98.1 | 51.8 | 0.59 | 4.18 | 0.61 |
| v9-m (24 est.) | 4.1 | 32.7 | 78.5 | 98.4 | 49.6 | 0.47 | 3.91 | 0.62 |
| v9-c (28.4) | 3.7 | 32.6 | 80.2 | 98.4 | 49.6 | 0.49 | 4.32 | 0.59 |

**MOT17-04** (score >= 0.5; GT persons: <32 0, 32-64 69, 64-128 262, 128-256 2471, >=256 35, all 2837)

| model (ms/320 pass) | 32-64 | 64-128 | 128-256 | >=256 | all | FP/frame | regions/frame | full passes/frame |
|---|---|---|---|---|---|---|---|---|
| v9-s (15.0) | 1.4 | 11.1 | 36.4 | 88.6 | 33.9 | 0.16 | 0.43 | 0.96 |
| v9-m (24 est.) | 1.4 | 11.1 | 36.0 | 88.6 | 33.5 | 0.13 | 0.43 | 0.96 |
| v9-c (28.4) | 1.4 | 11.5 | 36.5 | 88.6 | 33.9 | 0.17 | 0.43 | 0.96 |

**MOT17-09** (score >= 0.5; GT persons: <32 0, 32-64 0, 64-128 2, 128-256 222, >=256 403, all 627)

| model (ms/320 pass) | 32-64 | 64-128 | 128-256 | >=256 | all | FP/frame | regions/frame | full passes/frame |
|---|---|---|---|---|---|---|---|---|
| v9-s (15.0) | - | 100.0 | 95.5 | 98.5 | 97.4 | 0.65 | 8.19 | 0.14 |
| v9-m (24 est.) | - | 100.0 | 94.6 | 98.8 | 97.3 | 0.76 | 6.99 | 0.24 |
| v9-c (28.4) | - | 100.0 | 95.0 | 98.3 | 97.1 | 0.66 | 6.95 | 0.26 |

**pooled MOT17-02 + 04 + 09** (score >= 0.5; GT persons: <32 7, 32-64 311, 64-128 1031, 128-256 2814, >=256 864, all 5027)

| model (ms/320 pass) | 32-64 | 64-128 | 128-256 | >=256 | all | FP/frame | regions/frame | full passes/frame |
|---|---|---|---|---|---|---|---|---|
| v9-s (15.0) | 3.5 | 30.6 | 42.9 | 97.9 | 47.4 | 0.49 | 4.45 | 0.55 |
| v9-m (24 est.) | 3.5 | 27.4 | 42.5 | 98.1 | 46.5 | 0.47 | 3.95 | 0.59 |
| v9-c (28.4) | 3.2 | 27.4 | 43.0 | 97.9 | 46.7 | 0.46 | 4.09 | 0.59 |

### Same, score >= 0.25 (separate runs)

**MOT17-02** (score >= 0.25; GT persons: <32 7, 32-64 242, 64-128 767, 128-256 121, >=256 426, all 1563)

| model (ms/320 pass) | 32-64 | 64-128 | 128-256 | >=256 | all | FP/frame | regions/frame | full passes/frame |
|---|---|---|---|---|---|---|---|---|
| v9-s (15.0) | 4.5 | 35.9 | 78.5 | 98.1 | 51.1 | 1.06 | 3.64 | 0.66 |
| v9-m (24 est.) | 5.8 | 33.2 | 80.2 | 98.4 | 50.2 | 1.06 | 3.87 | 0.64 |
| v9-c (28.4) | 4.5 | 32.5 | 79.3 | 98.4 | 49.6 | 0.86 | 3.49 | 0.67 |

**MOT17-04** (score >= 0.25; GT persons: <32 0, 32-64 69, 64-128 262, 128-256 2471, >=256 35, all 2837)

| model (ms/320 pass) | 32-64 | 64-128 | 128-256 | >=256 | all | FP/frame | regions/frame | full passes/frame |
|---|---|---|---|---|---|---|---|---|
| v9-s (15.0) | 1.4 | 11.1 | 36.4 | 88.6 | 33.8 | 0.25 | 0.43 | 0.96 |
| v9-m (24 est.) | 1.4 | 11.1 | 36.3 | 88.6 | 33.7 | 0.28 | 0.43 | 0.96 |
| v9-c (28.4) | 1.4 | 11.5 | 36.5 | 88.6 | 33.9 | 0.24 | 0.43 | 0.96 |

**MOT17-09** (score >= 0.25; GT persons: <32 0, 32-64 0, 64-128 2, 128-256 222, >=256 403, all 627)

| model (ms/320 pass) | 32-64 | 64-128 | 128-256 | >=256 | all | FP/frame | regions/frame | full passes/frame |
|---|---|---|---|---|---|---|---|---|
| v9-s (15.0) | - | 100.0 | 94.6 | 98.0 | 96.8 | 1.19 | 7.89 | 0.17 |
| v9-m (24 est.) | - | 100.0 | 95.0 | 98.3 | 97.1 | 1.40 | 7.98 | 0.20 |
| v9-c (28.4) | - | 100.0 | 95.5 | 98.5 | 97.4 | 0.95 | 6.18 | 0.36 |

**pooled MOT17-02 + 04 + 09** (score >= 0.25; GT persons: <32 7, 32-64 311, 64-128 1031, 128-256 2814, >=256 864, all 5027)

| model (ms/320 pass) | 32-64 | 64-128 | 128-256 | >=256 | all | FP/frame | regions/frame | full passes/frame |
|---|---|---|---|---|---|---|---|---|
| v9-s (15.0) | 3.9 | 29.7 | 42.8 | 97.7 | 47.1 | 0.87 | 4.14 | 0.58 |
| v9-m (24 est.) | 4.8 | 27.7 | 42.8 | 97.9 | 46.8 | 0.95 | 4.26 | 0.59 |
| v9-c (28.4) | 3.9 | 27.3 | 43.0 | 98.0 | 46.7 | 0.71 | 3.52 | 0.65 |


## 2. In-crop recall (pure crop quality, identical crops)

Crops = the regions the v9-c pipeline sent (MOT17-02/04/09 pooled); each model run on the exact same 320x320 crop. GT = valid persons whose centre
lies in the region, box clipped to the region and scaled to 320; IoU 0.5; height = height in the crop. A person in several regions counts once per region.
Recall ceiling is below 100 % because GT includes occluded persons down to visibility 0.25.

in-crop samples (1076 regions from the v9-c runs; a person in several regions counts once per region): <24 316, 24-48 442, 48-96 538, 96-192 954, >=192 869, all 3119

**In-crop person recall %, score >= 0.5** (height in the 320 crop)

| model (ms/320 pass) | <24 | 24-48 | 48-96 | 96-192 | >=192 | all | FP/region |
|---|---|---|---|---|---|---|---|
| v9-s (15.0) | 1.3 | 33.9 | 71.6 | 84.9 | 95.1 | 69.7 | 0.26 |
| v9-m (24 est.) | 3.5 | 36.2 | 68.8 | 82.7 | 97.2 | 69.7 | 0.25 |
| v9-c (28.4) | 2.8 | 39.1 | 69.0 | 83.0 | 97.0 | 70.2 | 0.26 |

**In-crop person recall %, score >= 0.25** (height in the 320 crop)

| model (ms/320 pass) | <24 | 24-48 | 48-96 | 96-192 | >=192 | all | FP/region |
|---|---|---|---|---|---|---|---|
| v9-s (15.0) | 9.8 | 55.2 | 85.1 | 88.8 | 97.4 | 77.8 | 0.79 |
| v9-m (24 est.) | 11.4 | 57.2 | 82.3 | 87.9 | 98.7 | 77.9 | 0.67 |
| v9-c (28.4) | 13.6 | 59.3 | 82.5 | 88.4 | 98.4 | 78.5 | 0.66 |


## 3. Home clips (no labels): sample-A (2560x1920, 98 frames) and sample-B (1920x1080, 75 frames)

Each model runs its own pipeline (regions differ slightly), so "agreement" mixes model and pipeline differences. Counts are tiny (tens of objects).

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


## Caveats

- Host float ONNX, not the w8a8 RK1820 models; quantisation may cost s more than c.
- Few samples: MOT17-09 has 2 GT persons below 128 px; home clips are 1-2 events of 75-98 frames, class counts of car/dog are in the tens.
- v9-m cost is an estimate (0.85 x v9-c), not measured.
- Pipeline numbers are dominated by the fixed v9-c 640 full-frame pass and the tracker; differences of 1-2 points between models are noise.
- In-crop recall is capped by occluded GT (visibility >= 0.25 counted as valid).
- Detect timings in the run summaries are host CPU, not accelerator.
