# RF-DETR nano in the in-crop comparison (host, float ONNX)

Extends results.md section 2 and 3. Scripts and data in `rfdetr/` (rfdetr_lib.py, coco_ap.py, incrop_rfdetr.py, home_rfdetr.py, home_eval_rfdetr.py;
raw tables incrop384.md, home_rfdetr.md). Host onnxruntime, graph optimisations disabled for RF-DETR (ORT_DISABLE_ALL), 12 threads.

## Post-processing (from roboflow/rf-detr `src/rfdetr/models/postprocess.py`, `assets/coco_classes.py`, `export/_onnx/inference.py`)

- Scores: `sigmoid(logits)` over [300 queries x 91 classes], flattened, top-300 (stable argsort descending); query = idx // 91, label = idx % 91. No NMS.
- Class mapping: the 91-way head is indexed by raw COCO category id (with gaps), so **index 1 = person** (3 car, 17 cat, 18 dog). Checked on 5 val2017 images
  with large GT people: detections > 0.5 by category id were mostly {1} (plus the occasional other object), counts matched the annotations.
- Boxes: `pred_boxes` normalised cx,cy,w,h of the model input, times the input size, to xyxy.
- Input: plain square resize to 384x384 (no letterbox), bilinear half-pixel, antialias off (= cv2.INTER_LINEAR), RGB/255, ImageNet mean/std.
- COCO sanity: first 500 val2017 images (sorted image ids), pycocotools bbox, 384x384, no letterbox: **AP 51.1, AP50 69.2** (published full-set 48.4; first-500 runs a few points high, as for YOLOv9-c 57.4 vs 52.6). Accepted.
- YOLOv9-c 384: `export_mit_yolov9.py v9-c --size 384x384 --fuse`, then make_pp.py --size 384; cut graph vs decode_split max box diff 6e-5 px, scores identical.

## In-crop recall, same 1,076 regions / 3,119 GT persons as results.md section 2

Regions scaled to 384x384 for the two new rows (same crop_region), boxes scored at the 320 scale so buckets and IoUs are comparable. RF-DETR rows: person label only, no NMS.
Cost = accelerator ms per pass, one core: measured except v9-c 384 (~38, estimate by area from 416 = 44.4); RF-DETR is unquantised FP16 (its 8-bit build fails).

**Score >= 0.5**

| model (ms/pass) | <24 | 24-48 | 48-96 | 96-192 | >=192 | all | FP/region |
|---|---|---|---|---|---|---|---|
| v9-s @320 (15.0) | 1.3 | 33.9 | 71.6 | 84.9 | 95.1 | 69.7 | 0.26 |
| v9-m @320 (24 est.) | 3.5 | 36.2 | 68.8 | 82.7 | 97.2 | 69.7 | 0.25 |
| v9-c @320 (28.4) | 2.8 | 39.1 | 69.0 | 83.0 | 97.0 | 70.2 | 0.26 |
| v9-c @384 (~38 est.) | 7.0 | 45.5 | 69.7 | 85.1 | 98.2 | 72.6 | 0.27 |
| RF-DETR nano @384 (91, FP16) | 11.4 | 55.7 | 82.3 | 89.9 | 98.7 | 78.3 | 0.46 |

**Score >= 0.25**

| model (ms/pass) | <24 | 24-48 | 48-96 | 96-192 | >=192 | all | FP/region |
|---|---|---|---|---|---|---|---|
| v9-s @320 (15.0) | 9.8 | 55.2 | 85.1 | 88.8 | 97.4 | 77.8 | 0.79 |
| v9-m @320 (24 est.) | 11.4 | 57.2 | 82.3 | 87.9 | 98.7 | 77.9 | 0.67 |
| v9-c @320 (28.4) | 13.6 | 59.3 | 82.5 | 88.4 | 98.4 | 78.5 | 0.66 |
| v9-c @384 (~38 est.) | 21.5 | 64.3 | 84.0 | 89.9 | 99.2 | 80.9 | 0.69 |
| RF-DETR nano @384 (91, FP16) | 32.3 | 75.1 | 90.5 | 96.2 | 99.3 | 86.6 | 2.30 |

## Home clips (RF-DETR nano 384 as the region model, v9-c 640 full-frame, same pipeline args as results.md section 3)

Each side runs its own pipeline (regions differ), so agreement mixes model and pipeline effects; counts are tens of objects. Frames read in place, only boxes/scores kept.

#### sample-A (98 frames at 5 fps)

Detections per frame (merged, score >= 0.5) by class, and objects tracked-present per frame:

| model | person | car | cat | dog | tracked-present objects/frame | distinct track ids (present) |
|---|---|---|---|---|---|---|
| RF-DETR nano 384 | 0.80 | 0.18 | 0.00 | 0.11 | 0.86 | 8 |
| v9-c 320 | 0.87 | 0.11 | 0.00 | 0.08 | 0.77 | 6 |

Agreement with v9-c (tracked; share of v9-c's objects also found, IoU >= 0.5, same class; and reverse = share of the other model's objects v9-c also has):

| model | person (n) | car (n) | cat (n) | dog (n) | all (n) | reverse, all |
|---|---|---|---|---|---|---|
| RF-DETR nano 384 | 94.5 (73) | 0.0 (1) | - (0) | 100.0 (1) | 93.3 (75) | 83.3 (84) |

Agreement with v9-c (detections; share of v9-c's objects also found, IoU >= 0.5, same class; and reverse = share of the other model's objects v9-c also has):

| model | person (n) | car (n) | cat (n) | dog (n) | all (n) | reverse, all |
|---|---|---|---|---|---|---|
| RF-DETR nano 384 | 88.2 (85) | 27.3 (11) | - (0) | 87.5 (8) | 81.7 (104) | 79.4 (107) |

Per-class detection score distribution (p10 / p50 / p90, n):

| model | person | car | cat | dog |
|---|---|---|---|---|
| RF-DETR nano 384 | 0.74 / 0.93 / 0.95, n=78 | 0.54 / 0.61 / 0.76, n=18 | n=0 | 0.59 / 0.68 / 0.81, n=11 |
| v9-c 320 | 0.59 / 0.89 / 0.92, n=85 | 0.52 / 0.56 / 0.76, n=11 | n=0 | 0.63 / 0.69 / 0.82, n=8 |

#### sample-B (75 frames at 5 fps)

Detections per frame (merged, score >= 0.5) by class, and objects tracked-present per frame:

| model | person | car | cat | dog | tracked-present objects/frame | distinct track ids (present) |
|---|---|---|---|---|---|---|
| RF-DETR nano 384 | 0.72 | 1.81 | 0.05 | 0.00 | 2.32 | 5 |
| v9-c 320 | 0.69 | 1.97 | 0.00 | 0.00 | 2.48 | 4 |

Agreement with v9-c (tracked; share of v9-c's objects also found, IoU >= 0.5, same class; and reverse = share of the other model's objects v9-c also has):

| model | person (n) | car (n) | cat (n) | dog (n) | all (n) | reverse, all |
|---|---|---|---|---|---|---|
| RF-DETR nano 384 | 95.9 (49) | 87.6 (137) | - (0) | - (0) | 89.8 (186) | 95.4 (174) |

Agreement with v9-c (detections; share of v9-c's objects also found, IoU >= 0.5, same class; and reverse = share of the other model's objects v9-c also has):

| model | person (n) | car (n) | cat (n) | dog (n) | all (n) | reverse, all |
|---|---|---|---|---|---|---|
| RF-DETR nano 384 | 96.2 (52) | 87.2 (148) | - (0) | - (0) | 89.5 (200) | 91.8 (194) |

Per-class detection score distribution (p10 / p50 / p90, n):

| model | person | car | cat | dog |
|---|---|---|---|---|
| RF-DETR nano 384 | 0.79 / 0.92 / 0.94, n=54 | 0.63 / 0.83 / 0.94, n=136 | 0.53 / 0.62 / 0.70, n=4 | n=0 |
| v9-c 320 | 0.85 / 0.91 / 0.93, n=52 | 0.60 / 0.80 / 0.92, n=148 | n=0 | n=0 |


## Reading

RF-DETR nano @384 recovers markedly more small people in the same crops than any YOLOv9 row (24-48 px: 55.7 vs 39.1 for v9-c 320 and 45.5 for v9-c 384; all 78.3 vs 72.6 at the same crop size), but at 91 ms FP16 it costs about 2.4x v9-c 384 and 3.2x v9-c 320, and it emits more unmatched person boxes (0.46 FP/region at 0.5, 2.30 at 0.25 vs 0.27/0.69).
On the home clips it agrees with v9-c on persons (94-96 % tracked) and on sample-B cars (88 %); the sample-A car n is 1 and its dog/car counts are single digits to tens, so no conclusion there.

## Caveats

- FP/region counts person boxes matching no valid GT person in the region and no ignore-class box; MOT17 GT omits visibility < 0.25 people and RF-DETR's extra "false positives" may include genuinely visible unlabelled people, so its FP is an upper bound.
- RF-DETR measured as float; the accelerator build is FP16 and its 8-bit build does not run there. Host ORT with fusions off; accelerator numerics unmeasured.
- v9-c @384 cost is an area estimate. Regions were chosen by the v9-c 320 pipeline run (identical crops for all rows); the home runs use each model's own regions (RF-DETR region size derived from 384).
- Crops were downscaled with INTER_AREA (same crop_region as the YOLO rows); RF-DETR was trained and evaluated without antialiasing, a small mismatch that may slightly understate it.
- Recall ceiling below 100 % from occluded GT (visibility >= 0.25); small-n buckets (<24: 316 samples).
