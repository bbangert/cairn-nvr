# Plain RK3576 (built-in NPU), bare-runtime context sweep, 320 vs 640, 2026-12-07
Raw: sweep320.log (200 passes per context, duplicated contexts, governor schedutil as found).
Total passes/s by contexts K:

| model | K=1 | 2 | 3 | 4 | 6 | 8 |
|---|---|---|---|---|---|---|
| v9-t 320 | 34.6 | 89.6 | 127 | 192 | 204 | 189 |
| v9-t 640 | 19.6 | 42.9 | 55.4 | 61.4 | 68.4 | 78.9 |
| v9-s 320 | 27.5 | 68.2 | 87.7 | 106 | 128 | 153 |
| v9-s 640 | 14.2 | 28.9 | 40.9 | 42.4 | 43.8 | 43.4 |
| v9-m 320 | 23.5 | 45.8 | 55.7 | 57.0 | 59.1 | (skipped) |
| v9-c 320 | 20.7 | 41.1 | 54.8 | 56.9 | 56.9 | 55.9 |
(v9-m 640 from the 12-05 sweep: 8.3 / 16.3 / 19.1 / 19.5 / 19.7 / 20.0)

Ceiling ratio 320:640 ≈ 3.0–3.5 (v9-s), ≈ 2.9 (v9-m), ≈ 2.5–3 (v9-t): a region pass costs about a third of a
full-frame pass, so regions are cheaper below about 3 regions per frame.
Open: many cases report agree=0 (a context's output hash differs from context 0's), also at 640; not investigated.

## End to end on the built-in NPU (region-probe --backend rknn2, commit 3681ce5), 2026-12-07
Self-test: all PASS; 4 duplicated contexts give identical rows; v9-s 320 16–20 ms per pass alone, head decode 0.2 ms;
4 contexts 142–151 passes/s. N cameras = N processes on footage/cam2-20261207a.h264 (quiet home scene), 5 fps,
120 s, v9-s 320 regions + v9-s 640 full. Whole run / after the first 30 s:

| mode | cameras | passes/s (whole) | frames missed (whole) | steady: missed | steady latency p50 / p95 / max ms | steady passes/s | CPU cores (whole) |
|---|---|---|---|---|---|---|---|
| regions, cap 12 | 1 | 2.4 | 0 | 0 | 8 / 41 / 56 | 0.3 | 0.10 |
| regions, cap 12 | 8 | 26 | 5.8 % | 0 | 8 / 41 / 63 | 5.5 | 1.07 |
| regions, cap 3 | 8 | 12 | 0 | 0 | 8 / 40 / 80 | 5.1 | 0.70 |
| regions, cap 3 | 12 | 16 | 2.0 % | 0 | 8 / 40 / 86 | 6.5 | 1.02 |
| regions, cap 3 | 16 | 22 | 6.2 % | 0 | 8 / 41 / 98 | 8.6 | 1.40 |
| full frame | 8 | 40 | 0 | 0 | 97 / 124 / 156 | 40 | 1.28 |
| full frame | 12 (9 started; 3 failed "invalid device fd") | 44 | 2.7 % | 0 (9 cams) | 113 / 149 / 205 | 45 | 1.47 |

All misses in region mode fall 8–21 s after start: every camera's motion model is still settling, wants > cap
regions and falls back to a 640 pass each frame, so N cameras ask for N x 5 full passes/s at once (> 43 at N >= 9).
"hybrid" mode = a full-frame pass every frame plus regions (64 passes/s, 18.6 % missed at 8 cameras): not a cost cap.
Per-camera logs: npucams/. Busy-scene block (mot17-09 x10, 4/8 cameras) started 01:40 UTC; results not fetched (ssh
key signing refused from 01:50 UTC).

### Busy scene (mot17-09 looped x10, STEP 3 s), same setup, 2 region + 1 full context per process
| mode | cameras | regions/frame | passes/s | frames missed | latency p95 ms (worst camera) | CPU cores |
|---|---|---|---|---|---|---|
| regions, cap 12 | 4 | 8.3 | 139 | 16.3 % | 452 | 1.85 |
| regions, cap 12 | 8 | 8.5 | 140 | 58.2 % | 743 | 2.86 |
| regions, cap 3 | 8 | 0 (every frame fell back to one 640 pass) | 39 | 0 | 126 | 1.71 |
| full frame | 8 | - | 39 | 0 | 136 | 1.53 |
Reading: with cap 3 the pipeline is never slower than full frame (busy: equal; quiet: ~1/8 of the passes, 1/3 of the
latency, 16 cameras clean in steady state); Frigate's cap 12 saturates the NPU at 4 busy cameras.

### Mixed busy + quiet cameras (after the 0.17.1 update; self-test PASS, same speeds), v9-s, 5 fps, 120 s
Busy = mot17-09 looped, quiet = cam2 footage; steady = after the first 30 s. Per-camera logs: mix/.

| cap | cameras that ran | busy: missed / latency p50, p95 ms / passes/s | quiet: missed / latency p50, p95 ms / passes/s |
|---|---|---|---|
| 3 | 2 busy + 6 quiet | 0.1 % / 78, 87 / 10 (all full-frame) | 0 / 8, 44 / 4.9 |
| 3 | 2 busy + 9 quiet (a third busy one failed to start) | 0 / 79, 96 / 10 | 0 / 8, 45 / 5.3 |
| 3 | 1 busy + 12 quiet (three busy ones failed to start) | 0.9 % / 72, 93 / 5 | 0 / 8, 43 / 7.4 |
| 12 | 2 busy + 6 quiet | 0 / 168, 234 / 86 | 0 / 8, 42 / 4.7 |
Whole-run misses (start-up included): cap 3: 0–0.1 % at 8 cameras, about 2 % at 11, 5–6 % at 13; cap 12 at 8: 5–8 %.
Start failures are "invalid device fd" from librknnrt when many processes open the NPU at once (harness limit).
