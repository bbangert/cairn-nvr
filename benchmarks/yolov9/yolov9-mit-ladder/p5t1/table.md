# P5-T1 boundary cells — HA Green, 2026-12-05 21:06–23:12 UTC

300 s cells, sample_fps 2, K = 3, governor `performance`, image cairn-rockchip main 3a402aa
(`cairn-rockchip-aarch64:7dd19c57…`, core 0.1.12, int8 output path), clip `tier1-sub.aus`, add-on
stopped 21:05:57 → 23:12:29. Driver `p5t1.sh` (sha 49fe0873…) over the capacity kit's `cell.sh`.
Clean = 552 observations per camera and no decoder replaced a sample. First pass 23 cells, all rc 0, no flags.

| Rung | Cameras | Lowest obs/camera r1 / r2 | Replaced r1 / r2 | Infer p50 ms | NPU % | Machine cores | |
|---|---|---|---|---|---|---|---|
| v9-m 640 | 2 | 552 / 552 | 0 / 0 | 395 | 72 | 0.21 | clean ×2 |
| v9-m 640 | 3 | 506 / 503 | 134 / 143 | 589–594 | 99 | 0.29 | miss ×2 |
| v9-s 640 | 5 | 552 | 0 | 253 | 77 | 0.42 | clean (r1 only) |
| v9-s 640 | 6 | 552 / 552 | 0 / 0 | 257 | 93 | 0.47–0.51 | clean ×2 |
| v9-s 640 | 7 | 486 / 481 | 411 / 414 | 258 | 97 | 0.52–0.55 | miss ×2 |
| yolox_s 640 | 6 | 552 | 0 | 220 | 73 | 0.71 | clean (r1 only) |
| yolox_s 640 | 7 | 552 / 552 | 0 / 0 | 217 | 85–86 | 0.83–0.84 | clean ×2 |
| yolox_s 640 | 8 | 501 / 499 | 375 / 389 | 218–219 | 90 | 0.91 | miss ×2 |
| v9-t 640 | 10 | 552 | 0 | 133 | 80 | 0.74 | clean (r1 only) |
| v9-t 640 | 11 | 552 / 552 | 0 / 0 | 133 | 88 | 0.79–0.80 | clean ×2 |
| v9-t 640 | 12 | 541 / 541 | 93 / 91 | 135 | 96 | 0.84–0.85 | miss ×2 |
| v9-t 640×384 | 14 | 552 | 0 | 84 | 71 | 0.95 | clean (r1 only) |
| v9-t 640×384 | 15 | 552 / 552 | 0 / 0 | 84 | 75 | 0.97–0.99 | clean ×2 |
| v9-t 640×384 | 16 | 552 / 548 | 0 / 0 | 84–85 | 81 | 1.05–1.07 | r1 clean; r2 two cameras' samplers at 548, nothing replaced |
| v9-t 640×384 | 17 | 548 | 0 | 85 | 86 | 1.16 | r1 only: sampler short (548), nothing replaced |
| v9-t 640×384 | 18 | 548 / 552 | 0 / 0 | 85 | 91 | 1.22–1.23 | r1 sampler short (548), r2 clean; nothing replaced |
| v9-t 640×384 | 19 | 532 / 532 | 282 / 276 | 86 | 94 | 1.22–1.28 | miss ×2, every decoder replaced samples |

Second pass (driver `p5t1b.sh`, sha 1e492994…, add-on stopped 23:41:28 → 00:14:35 UTC): 15 r2, 17, 18, 19
and the repeats of 18 and 19. 29 cells in all, all rc 0, no flags. For v9-t 640×384 the engine takes
every sample through 18 cameras and misses at 19; 15 is the most that read 552 on every camera in
both repeats (the 2026-11-26 record's rule), so the budget takes 15.

Budgets at the 1.875 passes/s floor: v9-m 2 × 1.875 = 3.75; v9-s 6 × = 11.25; yolox_s 7 × = 13.125
(shipped profile: 6 × = 11.25, measured at schedutil on core 0.1.10); v9-t 11 × = 20.625;
v9-t 640×384 15 × = 28.125 (18 × = 33.75 if "nothing replaced" were the rule). Add-on after each
pass: rknn infer p50 87.5 / 88.5 ms.
Raw: `p5t1.txt`, `p5t1.jsonl`, `p5t1.log`; run dirs on the board under `/root/cairn-lowfps/cap/runs/p5-*`.
