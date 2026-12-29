# RK3576 320x320 YOLOv9 builds and the 320-vs-640 context sweep

INT8 RKNN builds for the RK3576's own NPU (RKNN-Toolkit2 2.3.2, `--target rk3576`), made with the
recipes of `../rk3576/build.sh` at 320x320. How they were made: `build.sh` (log `run.log`).

| File | Source ONNX | Quant | MB | sha256 |
|---|---|---|---|---|
| v9-t-clamp32-320_i8_mmse_coco100.rknn | mit/p4/onnx/v9-t-fused-clamp32-320.onnx | mmse, 100 frames | 11.5 | c72d8e9b45c7d8a0a991a4a2bbef9642e101289b9cbf270f8663133536bf4f33 |
| v9-s-clamp32-320_i8_normal_coco200.rknn | mit/p4/onnx/v9-s-fused-clamp32-320.onnx | normal, 200 | 16.6 | af9b5cd235a9dfed2c5d6d872206011a7ad1bfda8f67a19e613faa8e189e1313 |
| v9-m-320_i8_normal_coco200.rknn | onnx/v9-m-fused-320.onnx (exported here) | normal, 200 | 32.1 | 446c6c1d915972f37e79c6a897795f7e93ed4d45e90125fcef5e764c4bc726b5 |
| v9-c-320_i8_normal_coco200.rknn | mit/sizes/onnx/v9c-9out-320x320.onnx | normal, 200 (v9-m's recipe; no 640 sibling) | 33.1 | 7632554a75c2c27d343324bc49c9f52f028bcfb48428ff79b7bb9700e372b7bd |

Calibration: `mit/quant/calib/coco320`, the same 500 COCO frames as `coco640`, letterboxed to 320
by `prep_calib.py` (png, rgb); the first 100/200 used. All four: every step ok, 10 CPU ops (as the
640 builds), nothing off the NPU, no float16 layers.

Simulator parity (`*.parity.json`, 90 held-out frames in `parity/heldout320`, the heldout640
sources at 320; bar: recall 0.85, person recall 0.9, box 1 px):

| Build | recall | person recall | box px | verdict |
|---|---|---|---|---|
| v9-t 320 | 0.674 (380 positives) | 0.977 | 0.79 | fail (recall) |
| v9-s 320 | 0.810 | 0.991 | 0.42 | fail (recall) |
| v9-m 320 | 0.898 | 0.956 | 0.30 | pass |
| v9-c 320 | 0.866 | 0.991 | 0.39 | pass |

These are for timing. Their accuracy is not measured on COCO.

## Upload (host → board)

```
work/rk3576-320/v9-t-clamp32-320_i8_mmse_coco100.rknn   → /root/cairn-bench/rungs320/v9-t-clamp32-320_i8_mmse_coco100.rknn
work/rk3576-320/v9-s-clamp32-320_i8_normal_coco200.rknn → /root/cairn-bench/rungs320/v9-s-clamp32-320_i8_normal_coco200.rknn
work/rk3576-320/v9-m-320_i8_normal_coco200.rknn         → /root/cairn-bench/rungs320/v9-m-320_i8_normal_coco200.rknn
work/rk3576-320/v9-c-320_i8_normal_coco200.rknn         → /root/cairn-bench/rungs320/v9-c-320_i8_normal_coco200.rknn
work/rk3576-320/sweep320.sh                             → /root/cairn-bench/sweep320.sh
```

(host paths are under `/workspaces/cairn-nvr/tools/rknn-export/`). These must already be on the
board from the earlier sweep; the script lists any that are missing as `MISSING` lines:
`/root/cairn-bench/bench/artifacts/{aaf300e5…(v9-t 640), 796656c0…(v9-s 640), d31fc19c…(librknnrt)}`,
`/root/cairn-bench/sweep-in/syn1080.h264`, and the image
`docker.io/library/cairn-rockchip-aarch64:7dd19c57ac7a0c4b3efc22013f14ea059620dff6`.

## Run

```
sh /root/cairn-bench/sweep320.sh
```

Foreground, one container start. It refuses if a container named like the add-on or a bench cell
is running. Expected time: 8 to 10 minutes. This is an estimate scaled from the 640 sweep, not a
measurement. A case is not started after 510 s (`DEADLINE`) and each case is cut off at 75 s, so
the run ends before 10 min. v9-c 320 runs last and is the case most likely to be skipped. If it is
skipped, run `ONLY="v9c320" sh /root/cairn-bench/sweep320.sh` (about 2 to 3 min). Tags:
`v9t320 v9t640 v9s320 v9s640 v9m320 v9c320`.

Output: `/root/cairn-bench/sweep320.log`, appended to on each run and ending in a
`SWEEP320-DONE <time>` line, plus the raw probe output in `/root/cairn-bench/sweep320-out/`
(`<tag>-k<K>.jsonl/.err`, replaced on each run).

## Log

```
MODEL <sha256 first 16> <path>       one per model file, as the container sees it
R v9t320-k1 model=v9t320 size=320x320 k=1 rc=0 pps=… p50=… p95=… from=v9t320-k2
R v9t320-k2 model=v9t320 size=320x320 k=2 rc=0 pps=… wall_s=… gain=… solo_pps=… solo_p50=… ctx_p50=a,b ctx_pps=a,b agree=1 rss_kb=start/open/end temp_mC=… t=… secs=…
R v9c320-k8 … skipped deadline
```

- `pps` on a k≥2 line: total passes/s over all K contexts (the probe's `ctx_total`, K×200 passes).
- `k=1` lines: 200 passes on one context, taken from the `ctx_solo` baseline of the k=2 case. Every
  case runs one; `solo_pps` on each line shows drift across the run.
- `ctx_p50`: each context's `rknn_run` p50 in ms. `gain` = pps / solo pps. `agree=0` means a
  context's output hash differed from context 0's. The earlier 640 sweep already had this on v9-t
  at k=5, 6 and 8. `rc` 124 means the 75 s timeout hit.

Table of total passes/s by model and K:

```
grep -e '^R ' sweep320.log | sed -e 's/^R \([^ ]*\) .* k=\([0-9]*\) rc=\([0-9]*\) pps=\([^ ]*\).*/\1 k=\2 rc=\3 pps=\4/'
```
