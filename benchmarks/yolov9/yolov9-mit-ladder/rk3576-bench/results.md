# RK3576 preliminary pipeline results — Seeed reComputer RK3576, 2026-12-05/06

Preliminary: cut short at Ben's request (02:59 UTC) to free the board; everything launched had finished.
Vagus 0.17.0, kernel 6.1.172, RKNPU 0.9.8, librknnrt 2.3.2 (the file Cairn pins), CPU governor
`schedutil` as found, NPU governor `rknpu_ondemand`. Image `cairn-rockchip-aarch64:7dd19c57…`
(cairn-rockchip main 3a402aa on core 0.1.12, three contexts, no core mask set), copied from the Green.
Rungs: the Green ladder's ONNX files converted with `--target rk3576` (same calibration; local branch
`rk3576-target`, hashes in `rungs.txt`); their accuracy on this chip is not measured.
No NPU load figure: this board has no `/proc/rknpu/load`, and devfreq `load` reads 100 always.

## Pipeline cells (decode rkmpp → RGA → RKNN detect), 300 s, 2 fps sampling, K = 3

Clean = no decoder replaced a sample (the parser's rule). Most clean cells have some camera's sampler
at 548–551 of 552, so few are clean by the Green record's stricter rule.

| Rung | Clean ×2 at | Miss ×2 at | Infer p50 ms | Passes/s at the clean count | Machine cores | RSS MB |
|---|---|---|---|---|---|---|
| v9-m 640 | 10 cameras | 11 | 155 | 18.4 | 0.72 | 391 |
| v9-s 640 | 25 | 26 | 61–62 | 46.0 | 1.12 | 459 |
| yolox_s 640 | 29 | 30 | 49 | 53.4 | 1.25–1.30 | 466 |
| v9-t 640 | 37 | 38 | 40 | 68.1 | 1.55–1.58 | 549 |
| v9-t 640×384 | 40 (the cap; no miss) | not reached | 28 | 73.6 | 1.51 | 484 |

Also clean (r1 only): yolox_s 13–20, v9-m 4, 5, v9-t 34–36, v9-t 640×384 36–39. First cell: 1 camera
yolox_s 60 s, infer p50 49.9 ms, 448 objects. SoC ≤ 45.3 °C; lowest MemAvailable 5.9 GB of 8.
"Machine cores" is whole-machine CPU over 8 cores as cell.sh reports it.

## Context sweep (probe binary, bare runtime, 200 passes per context, duplicated contexts)

Total passes/s (per-context p50 ms):

| Contexts | yolox_s 640 | v9-m 640 | v9-t 640 |
|---|---|---|---|
| 1 (solo) | 22 | 8.3 | 20 |
| 2 | 43.5 (41) | 16.3 (117) | 38.8 (47) |
| 3 | 56.4 (47) | 19.1 (153) | 57.1 (49) |
| 4 | 61.6 (59) | 19.5 (200) | 60.8 (59) |
| 5 | 60.3 (75) | 19.7 (251) | 63.3 (70) |
| 6 | 59.8 (95) | 19.7 (300) | 65.4 (80) |
| 8 | 60.7 (124) | 20.0 (397) | 79.5 (92) |

RSS per added context: ≈ 18 MB (yolox_s), ≈ 30 MB (v9-m), ≈ 17 MB (v9-t). All 21 cases rc 0.

Reading: two contexts double the rate (both NPU cores busy). Past that, v9-m is flat at ≈ 20 passes/s
and yolox_s at ≈ 61 from four contexts: the NPU is the ceiling, and three contexts already reach
93–97 % of it. v9-t keeps rising to eight (79.5, +39 % over three); its passes carry more CPU work.
The pipeline's boundaries sit at 92–96 % of the three-context bare rate (v9-m 18.4 of 19.1, yolox_s
53.4 of 56.4), v9-t at 68 of 57 bare — above it, so the bare v9-t figure at three contexts is not a ceiling.

Not done: `performance` governor, a build with more contexts in the pipeline, v9-s / 640×384 in the
sweep, accuracy of the rk3576 conversions, counts above 40, anything with live cameras or the add-on.
Raw: `out/` (walk.txt/.jsonl/.log, proof.*, sweep-out/). Board left as is: `/root/cairn-bench/`
(scripts, rungs, run directories) and the image; nothing running.
