# Sessions 23–27 (2026-12-06/07): RF-DETR on the RK1820 corrected, live sample-B run

## RF-DETR on the card
- `rknn3_model_test` reads a 4-D .npy as NCHW and transposes it for NHWC inputs: feed uint8 images as [1,3,H,W]
  (`work/rfdetr2/bisect/inputs_u8nchw/`). Session 22/23's "patch embedding wrong" was this feeding error.
- With correct input, original `rfdetr_nogs_rank_fp` is still wrong on the card (float detections matched 3/13, 1/2);
  `a3_full_r4_lns` (decoder tensors rank <= 4 + layer-norm prescale) matches float: 13/13 and 2/2, score diff <= 0.005.
  On the board as `regionpipe/models/rfdetr_a3.{rknn,weight}`. FP16, ~114–123 ms per pass on one core.

## Region model comparison, native pipeline, frigate mode (card, 8 one-core contexts)
| clip | model | person recall | FP/frame | frame ms mean / p95 | ms per pass | card busy |
|---|---|---|---|---|---|---|
| MOT17-09 | v9-c 320 | 96.3 | 0.86 | 95 / 129 | 35.5 | 0.14 |
| MOT17-09 | v9-s 320 | 96.3 | 0.69 | 74 / 128 | 21.8 | 0.09 |
| MOT17-09 | RF-DETR nano 384 (a3) | 96.8 | 1.62 | 208 / 278 | 123 | 0.45 |
| MOT17-02 | v9-c 320 | 51.2 | 0.37 | 101 / 131 | 36.4 | 0.10 |
| MOT17-02 | v9-s 320 | 51.7 | 0.42 | 92 / 130 | 23.2 | 0.07 |
| MOT17-02 | RF-DETR nano 384 (a3) | 56.8 | 1.65 | 171 / 271 | 123 | 0.30 |
MOT17-02 by height, v9-c / RF-DETR: 32–64 px 4.2 / 8.4, 64–128 px 36.4 / 45.6, 128–256 px 78.5 / 82.6, >=256 px 96.0 / 96.5.

## Live sample-B (1920x1080, 30 fps main stream), 600 s, v9-c regions, processed at 5 fps
0.098 cores busy for the whole process (decode of every frame included); card busy share 1.4 %; 54 % of frames
needed no inference; 0.96 regions per frame mean, 4 at p95; 21 overflow frames. Stream saved as live/sample-B.h264 on
the board and replayed at max pace per model: tracked cars v9-c 35 ids / 294 moving frames, v9-s 3 / 53,
RF-DETR 9 / 65; one person in all three (19–20 frames). No ground truth for this footage.

## Session 28: int8-weight RF-DETR builds on the card (one core, rknn3_model_test, 10 loops)
| build | run ms | float detections matched (img139, img785) | simulator AP (500 val images; float 51.1) |
|---|---|---|---|
| a3 FP16 | 91.8 | 13/13, 2/2 | 51.1 |
| c1 w8a16 | 92.4 | 13/13, 2/2 | 51.1 |
| c2 int8 backbone + FP16 transformer | 81.8 | 12/13, 2/2 | 47.9 |
No build is materially faster than FP16. Board cleaned: live/sample-B.h264, rfbisect/, rfchk/ deleted.

## Session 29 (12-07): Frigate-matched merge + tracker (norfair-rs 0.5.2, seeded areas, true-positive median rule)
Binary sha256 a31a21d4…; changes staged, uncommitted, on local branch region-probe; differences left: FRIGATE_DIFF.md.
New sample-B footage `footage/sample-B.h264` (board and work/regionpipe/footage/), 600 s, max pace:
v9-c: 1 car reported + 5 internal never-true-positive tracks
(score ~0.56); v9-s: 1 car, 0 internal. Old build on the earlier 10 minutes: 35 / 3.
MOT17 v9-c, old -> new: MOT17-09 detections recall 96.3 -> 95.8, tracked recall 85.9 -> 89.6, distinct tracks 58 -> 28
(+3 internal); MOT17-02 detections 51.2 -> 51.5, tracked 43.9 -> 46.3, distinct 55 -> 27 (+10 internal).
Results in board_cmp3/.

## Session 30 (12-07): RF-DETR nano re-exported at 320 (rfdetr 1.13.0), build rfdetr_nano_320_a3 (work/rfdetr320/)
Float 320 on 500 val images: AP 47.6, person 52.0 (384: 51.1 / 56.2). Card matches float (11/11, 2/2). 70 ms/pass alone.
Region model, card, frigate mode (new tracker): MOT17-09 recall v9-c 95.8 / RF-DETR 384 96.5 / RF-DETR 320 96.2;
MOT17-02 51.5 / 57.3 / 55.5; ms per pass in the pool 36 / 122–124 / 96–98; FP/frame 0.4–0.7 / 1.4–1.6 / 1.4–1.6.
