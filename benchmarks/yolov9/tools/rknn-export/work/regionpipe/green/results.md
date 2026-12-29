# HA Green (RK3566), region pipeline on the built-in NPU, 2026-12-07 06:06–06:38 UTC (add-on stopped)
region-probe 5165634 (binary 6323ecd1…), one process, N cameras sharing K=3 region + K=3 full contexts, `--cap 3`,
governor performance, 120 s realtime per case, 1080p30 clips decoded in full (quiet = cam2-20261207a, busy = mot17-09 x10).
Self-test: v9-s 320 = 24 ms/pass (42 passes/s), contexts identical. Steady = 30–115 s of each camera's run.
Earlier stops today for failed harness attempts: 05:13–05:26, 05:40–05:50.

| # | mode | fps | cameras | model | missed whole | steady: missed, latency p50/p95/max ms | steady passes/s region / full |
|---|---|---|---|---|---|---|---|
| 1 | regions | 5 | 4 quiet | v9-s | 7.8 % | 0 %, 6/32/85 | 2.9 / 0 |
| 2 | regions | 5 | 8 quiet | v9-s | 30.0 % | 21.3 %, 6/756/1173 | 5.2 / 2.7 |
| 3 | regions | 5 | 1 busy + 3 quiet | v9-s | 7.5 % | busy 0 %, 106/121/145; quiet 0 %, 6/37/182 | 1.6 / 5.0 |
| 4 | full frame | 5 | 2 | v9-s | 0 | 0 %, 92/95/102 | 0 / 10 |
| 5 | full frame | 5 | 3 | v9-s | 27.4 % | 27.5 %, 355/442/475 | 0 / 10.9 |
| 6 | regions | 2 | 8 quiet | v9-s | 14.0 % | 15.2 %, 7/1218/1542 | 3.1 / 3.8 |
| 7 | regions | 2 | 12 quiet | v9-s | 39.8 % | 47.4 %, 864/1587/1919 | 3.0 / 6.5 |
| 8 | regions | 2 | 2 busy + 6 quiet | v9-s | 15.8 % | busy 15.6 %; quiet 17.4 % | 2.6 / 6.3 |
| 9 | regions | 2 | 6 busy | v9-s | 20.1 % | 21.5 %, 746/968/1037 | 0 / 9.4 |
| 10 | full frame | 2 | 6 | v9-s | 13.0 % | 13.5 %, 768/995/1019 | 0 / 10.4 |
| 11 | regions | 5 | 8 quiet | v9-t | 10.1 % | 0.4 %, 6/23/545 | 6.3 / 0.1 |
| 12 | regions | 5 | 2 busy + 6 quiet | v9-t | 11.8 % | busy 0.4 %, 107/161/539; quiet 1.9 %, 7/71/764 | 5.4 / 10.2 |
| 13 | full frame | 5 | 4 | v9-t | 0 | 0 %, 54/106/152 | 0 / 20 |
| 14 | regions, start staggered 3 s | 5 | 8 quiet | v9-s | 21.1 % | 16.3 %, 6/427/943 | 5.7 / 2.0 |

Notes: full-frame ceiling here ≈ 10–11 passes/s v9-s and ≥ 20 v9-t; this harness missed at 6 x 2 fps v9-s (12 passes/s
wanted) where Cairn's engine measured 6 cameras clean on a sub-stream clip. Case 2 vs 1 and 11: the same quiet footage
overflows to full frame on 8 % of steady frames with v9-s at 8 cameras but 0–0.3 % at 4 cameras or with v9-t: skipped
frames widen the gap the motion detector sees, which makes more motion and more full-frame fallbacks (it does not
recover from the start-up burst). At 2 fps 26 % of quiet frames overflow (n_motion mean 4.7 vs 0.2 at 5 fps).
