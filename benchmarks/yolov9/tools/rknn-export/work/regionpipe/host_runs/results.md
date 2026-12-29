| source | mode | frames | regions/f mean | p95 | zero-pass frames | full passes/f | passes/f | overflow frames | ms decode / motion / select / crop / detect / track (mean) | detect p95 | CPU s/frame |
|---|---|---|---|---|---|---|---|---|---|---|---|
| mot09 | frigate | 88 | 6.96 | 12 | 0 % | 0.26 | 7.22 | 22 | 3.9 / 0.6 / 0.2 / 9.6 / 264.9 / 1.0 | 417 | 3.33 |
| mot09 | frigate-nocap | 88 | 11.29 | 17 | 0 % | 0.01 | 11.31 | 0 | 3.9 / 0.6 / 0.2 / 13.7 / 386.5 / 1.3 | 568 | 4.82 |
| mot09 | hybrid | 88 | 7.76 | 12 | 0 % | 1.00 | 8.76 | 6 | 4.0 / 0.6 / 0.2 / 6.7 / 432.3 / 1.2 | 574 | 5.27 |
| mot09 | fullframe | 88 | 0.00 | 0 | 0 % | 1.00 | 1.00 | 0 | 3.8 / 0.0 / 0.0 / 1.7 / 115.7 / 0.8 | 121 | 1.46 |
| sample-A | frigate | 98 | 3.50 | 9 | 10 % | 0.03 | 3.53 | 2 | 6.0 / 0.9 / 0.3 / 12.9 / 128.9 / 0.2 | 302 | 1.71 |
| sample-A | hybrid | 98 | 3.03 | 9 | 0 % | 1.00 | 4.03 | 1 | 6.0 / 0.8 / 0.3 / 6.6 / 281.2 / 0.3 | 470 | 3.47 |
| sample-A | fullframe | 98 | 0.00 | 0 | 0 % | 1.00 | 1.00 | 0 | 6.3 / 0.0 / 0.0 / 4.2 / 120.8 / 0.2 | 146 | 1.57 |
| sample-B | frigate | 75 | 5.49 | 12 | 0 % | 0.11 | 5.60 | 7 | 5.5 / 0.7 / 0.1 / 12.2 / 203.0 / 0.4 | 438 | 2.60 |
| sample-B | hybrid | 75 | 5.17 | 11 | 0 % | 1.00 | 6.17 | 4 | 5.7 / 0.7 / 0.1 / 6.2 / 351.7 / 0.4 | 531 | 4.30 |
| sample-B | fullframe | 75 | 0.00 | 0 | 0 % | 1.00 | 1.00 | 0 | 6.0 / 0.0 / 0.0 / 2.3 / 113.0 / 0.2 | 130 | 1.46 |

MOT17-09 person recall % at IoU 0.5, score >= 0.5 (88 frames at 5 fps; GT 64-128: 2, 128-256: 222, >=256: 403)

| scheme | 64-128 | 128-256 | >=256 | all | FP/frame |
|---|---|---|---|---|---|
| frigate (detections) | 100.0 | 95.0 | 98.3 | 97.1 | 0.66 |
| frigate (tracked) | 50.0 | 82.4 | 85.9 | 84.5 | 0.14 |
| frigate-nocap (detections) | 100.0 | 96.4 | 99.0 | 98.1 | 1.2 |
| frigate-nocap (tracked) | 50.0 | 85.1 | 86.8 | 86.1 | 0.53 |
| hybrid (detections) | 100.0 | 95.9 | 98.3 | 97.4 | 0.94 |
| hybrid (tracked) | 50.0 | 87.4 | 86.8 | 86.9 | 0.33 |
| fullframe (detections) | 100.0 | 93.2 | 97.8 | 96.2 | 0.19 |
| fullframe (tracked) | 50.0 | 80.2 | 86.1 | 83.9 | 0.07 |
| research S1 | 100.0 | 95.0 | 99.3 | 97.8 | 0.25 |
| research Fs-320-full0 | 100.0 | 96.4 | 99.0 | 98.1 | 1.1 |
| research Hs-320 | 100.0 | 95.9 | 98.8 | 97.8 | 1.12 |
| research Fs-320-empty | 100.0 | 95.5 | 98.0 | 97.1 | 1.12 |

Notes: OnnxBackend, float v9c `_cut` models (320 regions, 640 full frame), 12 CPU threads, `--pace max`, start-up
`full`, cap 12 (`frigate-nocap` = cap 100). Detect times are host CPU onnxruntime, not card numbers. mot09 =
MOT17-09 (1920x1080, 30 -> 5 fps); sample-A = one 2560x1920 clip (19.6 s), sample-B = one 1920x1080 clip (15 s);
`labels` person for MOT, person/car/cat/dog for home. research rows = work/regions/raw/v9-c-mot17-stationary.jsonl
re-scored with regionpipe.evalmot (ref_mot09.py).
