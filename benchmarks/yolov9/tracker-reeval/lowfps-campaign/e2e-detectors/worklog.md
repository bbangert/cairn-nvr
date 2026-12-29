# e2e-detectors worklog

Bulky intermediates: `tools/mot-bench/data/work/lowfps/e2e-detectors/` (dets, emb, trees, side, preds, out).

## 2026-11-30

- No GPU on the dev box (no nvidia-smi). CPU ORT 1.32 (appearance venv).
- Worktree: copied deps + _build/dev, applied combined/source.diff, `mix compile` ok.
- Detector pre/post: core's rules, reproduced from cairn-rockchip
  tools/rknn-export/decode_split.py (`core_nms`) + a port of heads.rs
  `grid_objectness` for YOLOX (catalog.rs: YOLOX = raw BGR, letterbox pad 114;
  yolov9split = unit RGB, letterbox pad 114). Floor 0.05, person-only, cap 100
  per frame (shipping cap is 32: deviation).
- ONNX: mit/onnx/v9-{t,s,m}-fused.onnx, v9-t-fused-640x384.onnx, rungs/yolox_s.onnx (640),
  rungs/yolox_tiny.onnx (416).
- Timing (30 MOT17-09 frames, 2 ORT threads): v9-m 294 ms/frame, yolox-s 97, v9-t 41.
  Total over 5316 MOT17 frames + 9311 PP22 keyframes x 6 rungs at 4 workers x 2 threads
  estimated ~40-60 min: no subsampling; every MOT17 frame and every PP22 keyframe of the
  74 videos with pixels is run.
- Detection done 18:5x UTC: 14,627 frames per rung (5,316 MOT17 + 9,311 PP22 keyframes), all six rungs,
  no errors. Wall: ~75 min at 4 workers x 2 threads (v9-m 5,228 s of worker time, v9-s 1,838,
  yolox-s 1,739, v9-t 737, yolox-tiny 516, v9-t-384 488).
- Sanity: v9-m MOT17-09 recall 0.92 / precision 0.79 at score 0.5 (quick check, no ignore set).
- Floor probe (tune split only; K cell, then F on v9-m): `--min-score` (stage-one floor) x `--det-min`
  (drop floor). Tune-split HOTA is flat within ~0.3 between m0.15d0.05, m0.2d0.05, m0.25d0.1 and
  falls steadily above m0.3 (m0.5d0.5 -3 to -5). Per rung tune mean (MOT17 t5,t2; PP22 native,t2):
  v9-m K: m0.15d0.05 42.48, m0.25d0.1 42.35, m0.3d0.1 41.90; v9-m F: m0.15d0.05 45.51, m0.25d0.1 45.31,
  m0.35d0.1 44.53; yolox-s K: m0.25d0.1 best (40.19); v9-t K: m0.15d0.05 37.68, m0.25d0.1 36.89.
  Chosen for every rung and cell: m0.25d0.1 (the combined workstream's min-score 0.25; within
  0.2-0.8 of the per-rung tune optimum, never re-picked on held). The public-detection PP22
  `--det-min 0.5` is NOT used: on real detections it costs 3-5 HOTA.
- Sanity: F with no sidecar (F_noemb) equals K byte for byte on MOT17-09 t5 and in every probe row.
- Embedder thresholds (app_*) not re-tuned: F beats K by +2.5 to +13 HOTA on v9-m out of the box.
- Embeddings: 405 sequence files (6 rungs x 81 seqs, less 1 cached test), INT8 OSNet x0.25 256x128 on
  every det with score >= 0.15 (sidecar then gives them to stage-one boxes, score >= 0.25). ~4 ms/crop.
- Detector quality: det_quality.md / det_quality.csv. v9-t at 640x384 equals v9-t at 640 on these
  16:9 / 4:3 sources (both letterbox the 1920x1080 frame to 640x360 content), within 0.1 AP50.
- Tracking matrix: 6 rungs x (MOT17 30/10/5/3/2/1/0.5, PP22 5/2.5/1.67/1/0.5) x (spine, K, F),
  floor m0.25d0.1: 216 runs, all scored, no failures. matrix.csv; tables_matrix_*.md.
  0.5 fps (t05) is extra: gt resampled here by make_gt05.py (resample.py rule).
  MOT17 `native` = each sequence's own rate (30; -05 14, -13 25), listed as 30.
- Answer tables: tables_answer_m0.25d0.1_{all,held}.md (budget rule, camera counts 1/2/3/4/6/8,
  plus the variant with the embedder off the NPU). Paired bootstrap = combined/cagg.paired.
- Reliability: rel.py -> rel.csv -> tables_reliability.md. Sparse windows use windows.py's rule
  (mean 0.5-3 gt people per native frame over 10 s): PP22 has only 7 such windows (0.5 min, 27 track
  pieces), MOT17 none. A first cut with "1-3 on every frame" found 3; replaced.
- GT persons visible at all on the sampled frames: PP22 4121 (5 fps) / 4048 (1 fps) / 3882 (0.5 fps);
  MOT17 546 (30) / 508 (1) / 473 (0.5). Lower-rate scores do not see persons present for less than
  one sampling interval (1.8 % of PP22 persons at 1 fps, 5.8 % at 0.5 fps; 7 % / 13 % on MOT17).
- INT8 spot check (sim_det.py): v9-t rebuilt with the board recipe (clamp32, i8, mmse, coco640 x 100)
  in the toolkit 2.3.2 simulator, run on the 74 PP22 videos as rung `v9-t-i8sim`. mmse build ~55 min.
- INT8 spot check result: rebuilt graph_id ebeea9ee... equals the board build's recorded graph_id
  (rknn file hashes differ between identical builds, as the rknn-export notes say). PP22, 74 videos:
  person AP50 50.7 vs float 50.7; recall/precision by height within 0.3 pt. F HOTA INT8 - float:
  5 fps -0.27 [-0.67, +0.12], 2.5 -0.28 [-0.56, -0.00], 1.67 -0.08 [-0.46, +0.38], 1 -0.35 [-0.63, -0.07],
  0.5 -0.27 [-0.53, -0.04] (paired bootstrap, 74 seqs). Float stands in for INT8 to ~0.3 HOTA on v9-t.
- Key head-to-heads (PP22, F, paired bootstrap; different rates are scored on different gt frame
  subsets of the same sequences): v9-m 1 fps - v9-s 5 fps +1.70 [+0.69, +2.59]; v9-m 1 - yolox-s 5
  +3.38 [+2.28, +4.45]; v9-m 0.5 - v9-t 5 +4.67 [+3.32, +5.97]; v9-m 0.5 - v9-s 5 +1.26 [-0.08, +2.54];
  v9-m 1 - v9-m 5 -0.81 [-2.03, +0.36]; v9-m vs v9-s both 1 fps +2.56 [+2.00, +3.13].
  MOT17 (7 seqs): v9-m 3 - yolox-s 10 +0.63 [-0.10, +1.82] (tie).
- F vs the others, PP22: v9-m 1 fps F - K +7.84 [+6.70, +9.03], F - spine +10.51; v9-t 5 fps F - K +2.52.

## Follow-up: 640x384 v9-m / v9-s (2026-11-30 evening)

- Exports (cairn-rockchip export_mit_yolov9.py, mit venv, --fuse --size 640x384): rect/onnx/
  v9-m-fused-640x384.onnx, v9-s-fused-640x384.onnx (float, for accuracy), v9-s-fused-clamp32-640x384.onnx.
- Builds (rect_build.py; shipped recipe: INT8 normal, std 255, opt 3, rk3566, --refuse-cpu; calib coco640x384 x 200):
  rect/builds/v9-m-640x384_i8_normal_coco200.rknn sha256 ed65b21d...6876 (CPU 1 / NPU 247 as shipped v9-m),
  rect/builds/v9-s-clamp32-640x384_i8_normal_coco200.rknn sha256 c1dde470...c8bf (CPU 1 / NPU 320 as shipped v9-s).
  Simulator vs float on 10 frames: v9-m 98.6 % / 97.9 % detections agree, v9-s 95.7 % / 98.2 %, matched IoU 0.97.
  Paths/hashes sent to main.
- Source aspects: PP22 74 = 68 x 1920x1080, 5 x 3840x2160, 1 x 1280x718 (all 16:9); MOT17 = 6 x 1920x1080,
  MOT17-05 640x480 (4:3, moving camera, low resolution).
- 4:3 stand-in: pp22c / mot17c = centred 4:3 crops of the 16:9 sources (det.load_image, make_crop.py; gt
  kept if >= half its width is inside, clipped). MOT17-05 included uncropped in mot17c and also alone.
- Tables: det_quality_rect169.md, det_quality_rect43.md, det_quality_rect_mot17_05.md, tables_rect.md (answer_rect.py).
- INT8 check v9-m-384 on PP22 (simulator, all 74 videos): AP50 58.7 vs float 58.9; F HOTA INT8 - float
  -0.23..+0.04, every CI spans 0.
