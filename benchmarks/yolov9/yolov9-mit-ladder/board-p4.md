# P4 board record — YOLOv9 MIT rungs on the HA Green (RK3566)

Runtime: librknnrt 2.3.2, driver 0.9.8.

## Rungs on the board (sha256 checked after transfer)

| rung | file | sha256 |
| --- | --- | --- |
| v9-t | v9-t-clamp32_i8_mmse_coco100.rknn | 473e1243… |
| v9-s | v9-s-clamp32_i8_normal_coco200.rknn | bde9b516… |
| v9-m | v9-m_i8_normal_coco200.rknn | 818de1e1… |

## Container starts

| # | what | result |
| --- | --- | --- |
| 1–2 | which image has python / the probe binary | probe image has python + numpy; cairn-rockchip image has `cairn-rockchip-probe`, no python |
| 3 | `rk.py info` v9-s, add-on running | loads on the NPU, init 56 ms, outputs box/cls/sum ×3 by name |
| 4–6 | `coco_acc.py`, 500 val2017 frames, v9-t / v9-s / v9-m, add-on running | rc 0 each; `rknn_run` p50 100 / 145 / 241 ms (shared NPU, not a timing) |
| 7 | timing session `run-probe.sh` (22 cases), add-on stopped 18:03Z | see P4-T3 |

## P4-T2 — the board's NPU against the simulator (11-28)

First 500 val2017 images (ids 139..56545), letterboxed by the scorer's own `prepare`, run through
librknnrt 2.3.2 on the Green, outputs fetched as float and bound by name, decoded on the host by
the code that scored the simulator. `board_coco.py` + `board/coco_acc.py` (cairn-rockchip branch
`p4-board-coco`, f2449e1). Board `.rknn` sha256 equals the simulator build's in all three.

AP on those 500 images, board / simulator:

| rung | rules | AP | AP50 | AP75 | sim→board | board→sim | score diff median / max |
| --- | --- | --- | --- | --- | --- | --- | --- |
| v9-t clamp32 mmse100 | reference | 41.65 / 41.58 | 55.66 / 55.85 | 45.45 / 45.14 | 0.940 | 0.937 | 0.012 / 0.278 |
| | core | 40.16 / 40.12 | 54.29 / 54.76 | 43.08 / 42.88 | 0.948 | 0.953 | 0.012 / 0.278 |
| v9-s clamp32 normal200 | reference | 50.17 / 49.49 | 66.54 / 65.82 | 55.39 / 54.41 | 0.941 | 0.947 | 0.015 / 0.328 |
| | core | 47.78 / 47.04 | 64.07 / 63.22 | 51.82 / 51.13 | 0.946 | 0.947 | 0.015 / 0.327 |
| v9-m normal200 | reference | 54.87 / 55.21 | 71.27 / 71.49 | 60.16 / 60.34 | 0.954 | 0.961 | 0.008 / 0.217 |
| | core | 52.42 / 52.81 | 68.87 / 69.30 | 56.91 / 57.00 | 0.956 | 0.965 | 0.008 / 0.168 |

"sim→board": share of simulator detections at score ≥ 0.25 with a board detection of the same
image and class at IoU ≥ 0.9. The board is not bit-equal to the simulator (about 5 % of confident
detections move or cross 0.25, median score shift ≈ 0.01), and the AP difference has no sign:
+0.07, +0.68, −0.34. The simulator's COCO numbers stand for the board.

Raw tensors (2.3 GB per rung) deleted on the board and the host; detections and `board.json` kept in
the session scratchpad `p4/score/`.

## P4-T3 — timings, start 7 (11-28 18:04–18:13 UTC)

Rust probe of image `cairn-rockchip-aarch64:86ed75d4…`, clip syn1080, `--pad 114 --every 1
--samples 200 --input copy`, `performance`, add-on stopped 18:03 and started 18:14 (`Up`, checked).
SoC 32.5–33.8 °C. Every case rc 0; the three contexts' outputs agree in every case. Scripts:
`/root/cairn-v9/run-probe.sh`, `in/cases.sh`; raw results in the session scratchpad `p4/tout/`.
Smaller sizes and 640×384 are timing builds (clamp32, `normal`/200), not scored rungs.

One context, p50 ms per pass (30 passes): RGA blit 4.3 in every case.

| rung | input | `rknn_run` | output fetch (float) | solo passes/s | K = 3 passes/s | gain |
| --- | --- | --- | --- | --- | --- | --- |
| yolox_s 640 (shipping) | 1.1 | 81.9 | 0.8 | 12.0 | 13.96 | 1.16 |
| yolox_s 640, again at the end | 1.2 | 82.0 | 0.8 | 12.0 | 13.94 | 1.16 |
| yolox_tiny 416 (shipping) | 0.6 | 29.9 | 0.4 | 32.7 | 40.9 | 1.25 |
| v9-t 640 | 1.2 | 43.4 | 10.5 | 19.5 | 20.9 | 1.07 |
| v9-t 640×384 | 0.8 | 27.2 | 7.3 | 28.1 | 34.4 | 1.22 |
| v9-t 416 | 0.6 | 20.8 | 3.7 | 40.2 | 50.9 | 1.27 |
| v9-t 320 | 0.4 | 13.3 | 3.5 | 62.1 | 74.9 | 1.21 |
| v9-s 640 | 1.2 | 85.0 | 7.0 | 10.3 | 11.2 | 1.09 |
| v9-s 416 | 0.6 | 38.9 | 3.5 | 23.3 | 26.7 | 1.15 |
| v9-s 320 | 0.4 | 23.7 | 3.6 | 37.7 | 41.9 | 1.11 |
| v9-m 640 | 1.1 | 196.3 | 10.1 | 4.8 | 5.0 | 1.03 |

- The K = 3 column is `rknn_run` only, three threads on one frame; the output fetch and the DFL
  decode are host CPU on top and are not in it.
- Under `performance` one context is faster than the pool study saw at `schedutil` (yolox_s 640:
  82 ms against 100) and the three-context total is where it was (14.0), so the gain is smaller.
- The split head's fetch is 3.5–10.5 ms per pass against under 1 ms for YOLOX: 24 % of v9-t 640's
  NPU time, 8 % of v9-s 640's. The decode after it is not measured: `yolov9split` is in no core tag.
- v9-s 640 costs the NPU what yolox_s 640 does (85 against 82 ms); v9-t 640 half of it; v9-m 2.4×.

## P4-T3b: v9-t at 640×384, scored (simulator, 11-28)

`p4-rect.sh`, COCO val2017 5,000 images letterboxed to 640×384, clamp32. Every build `cpu: ok`,
320 ops on the NPU. Results in `work/mit/p4/rect/{sim,builds}`.

| build | AP | AP50 | AP75 | AP, core's rules |
| --- | --- | --- | --- | --- |
| float (ONNX) | 35.88 | 50.31 | 38.67 | 34.19 |
| FP16 | 35.88 | 50.30 | 38.67 | 34.20 |
| INT8 `normal` 200 | 35.41 | 49.73 | 38.31 | 33.74 |
| INT8 `mmse` 100 | 35.51 | 49.82 | 38.34 | 33.83 |

- Against v9-t at 640 square (float 38.21): 2.3 AP lower for 27.2 ms of NPU time against 43.4.
  COCO is mostly 4:3, so a 640×384 letterbox shrinks its images more than it would 16:9 footage;
  the number is a floor for camera footage, not a like-for-like with the 640 row.
- A score on 16:9 footage is only possible against the 640 rung's detections, not labels. Not run.
- The board-timed 640×384 build (7380d9b3df89, `normal` 200) is the timing build, not one of the
  three scored here (fp16 6cab22083f82, mmse100 c58256dfc09f, normal200 d5dec9626f40). The scored
  640×384 builds were not run on the board; the three 640 rungs were (P4-T2).

## P4-T4 spike: getting the split head's outputs out cheaper (start 8, 11-29 06:28–06:34 UTC)

Standalone `v9fetch` (session scratchpad `p4/spike/`, not in any repo), run in the cairn-rockchip
image with the add-on stopped 06:28–06:35, `performance`, SoC 31–34 °C, one context, 20 val2017
frames cycled for 200 passes (v9-m 100), conf 0.25, all six cases rc 0. Each variant's detections
are checked against the float fetch's on 20 passes.

p50 ms, v9-t 640 (v9-s and v9-m are within 0.3 ms of it on fetch and decode):

| variant | `rknn_run` | fetch | decode | run + fetch + decode | same detections |
| --- | --- | --- | --- | --- | --- |
| a: `rknn_outputs_get`, float (today) | 43.5 | 7.4 | 2.5 | 53.4 | reference |
| b: `rknn_outputs_get`, int8 | 43.6 | 3.9 | 1.5 | 49.0 | yes |
| c: output mems, native NC1HWC2 int8 | 42.9 | 0.1 | 3.5 | 46.5 | yes |
| d: output mems, NCHW int8 | 44.0 | 0.1 | 1.5 | 45.6 | yes, with the sync |

- Decode here is the spike's own: best class per cell first, DFL only for cells at or over conf.
  It is not core's `yolov9split`, which is still unmeasured.
- Fetch for c and d is `rknn_mem_sync` from the device per output (0.09–0.13 ms). Without it d
  read stale class data on one of 20 checked passes (8 detections 0.66 from the threshold); with
  it, none. c without the sync showed none in three runs, which proves nothing.
- d's layout conversion happens inside `rknn_run` and costs about 1.1 ms against c. c's decode is
  slower only because the spike's class scan over NC1HWC2 is per cell and does not vectorize.
- Half of today's fetch is the float conversion (a − b = 3.5 ms), half is `rknn_outputs_get`'s
  own copy (b − d = 3.8 ms).
- Rejecting on the `sum*` outputs is not usable as it stands: on v9-t nearly every cell's sum is
  over 0.25 (decode 6–7 ms, slower than the class scan), on v9-s and v9-m it is fast (0.2 ms),
  and at conf 0.05 it drops detections at the rounding edge (21 in 20 passes).
- The float fetch is 7.0–7.4 ms on all three rungs here. The Rust probe's 10.5 (v9-t) against
  7.0 (v9-s) in P4-T3 is therefore not a property of the models.
- Native output attrs: every 4-D output is NC1HWC2 with C2 = 8, int8, per-tensor zp/scale.

## Home-use slices of the INT8 simulator detections (11-29)

This is home use, not crowded scenes, so overall COCO AP is not the measure. Same stored
5,000-image INT8 detections, sliced by class and COCO object size (small < 32² px, medium to 96²,
large above) with `research/home_classes.py`; full output in `research/home-classes-20261129.json`.
Recall is at score ≥ 0.3, IoU 0.5.

| rung | AP all 80 | person AP | person recall small / medium / large | car recall medium / large | dog recall medium / large | cat recall medium / large |
| --- | --- | --- | --- | --- | --- | --- |
| v9-t 640×384 | 35.5 | 49.7 | 25 / 73 / 93 | 70 / 82 | 55 / 80 | 51 / 86 |
| v9-t 640 | 37.9 | 53.3 | 32 / 78 / 93 | 74 / 82 | 53 / 77 | 65 / 85 |
| v9-s 640 | 46.2 | 59.2 | 40 / 81 / 95 | 80 / 84 | 66 / 83 | 68 / 91 |
| v9-m 640 | 50.8 | 62.5 | 47 / 85 / 96 | 85 / 89 | 77 / 85 | 78 / 93 |

Large people are found by every rung (93–96 %); the bigger models buy small and medium objects.
COCO is still crowded, daytime, 4:3 stills: no night or IR, no camera angles. YOLOX not sliced
(never scored on COCO).
