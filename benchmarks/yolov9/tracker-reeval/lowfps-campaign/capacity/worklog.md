# Capacity workstream worklog (2026-11-30)

Question: detector (yolox_s 640 K=3) for N cams x R fps + OSNet-x0.25 INT8 embedder per person box; where does it break.
Phase 1 = inspect/prepare only. No add-on stop, no cells, until "go" from main.

## Log
- read board-pool.md, scratchpad, npu/cpu kit READMEs, npu_bench.py.
- 15:16 board read-only look: governor performance, SoC ~39 C, NPU ~42-48 % from the live add-on (ghcr cairn-rockchip 0.1.0, K=1, 2 cams, infer p50 ~90 ms, up 14 h).
  Images: dc0fa64 (bench-k3), 86ed75d (three-contexts-budgets commit; check86 cell ran 6 cams clean on it 11-26), 463c726 (K4), 30ee711 (K1), 10d7792, 69f31e4, probe 0.2.0, python 3.12-slim. A fresh <none> image appeared (other workstream).
  Harness h/board_pipeline.ex cc4cab4e (matches check86 meta). Disk /root 14.5 G free.
  Output to parse: stats <cam>/decoder sampled/emitted/replaced; `infer latency` 100-pass windows p50/p95 (backend.run only); engine p50_ms; samples.log (npu, temp, freq, container cpu ticks every 5 s).
- Wrote local: embed.py (burst pacer: events = cams x measured rate, P crops each, one crop per call; npu via npu_bench Model, cpu via ai_edge_litert),
  cell.sh (rk-cell.sh + embed container started at engine-ready, host /proc/stat sampler, parse container), parse.py, matrix.sh (resumable, WEDGE abort), cases-*.txt.
  npu_bench.py and rk-cell.sh copied unmodified (sha 9ff3451e / ec2c52f3). parse tested locally on b2 out.log; embed tested with RKNN_FAKE.
- Embed cell's crop target = cams x base cell's measured sampled/s/cam x people (no fixed table).
- 15:3x board prep (no NPU/CPU load): /root/cairn-lowfps/cap created; harness, clip, s640/t416 rungs, librknnrt copied from cairn-pool (cp, sources untouched), OSNet rknn + tflite int8 copied; scripts uploaded, hashes match.
- PHASE 1 done; plan sent to main; waiting for "go". Nothing stopped, no cell started.
- After go: (1) pip --target pylib (ai-edge-litert 2.4.1, numpy 2.4.6) in python:3.12-slim --network host; (2) 5 s NPU + CPU embed smoke beside the live add-on;
  (3) stop add-on, proof (cases-proof.txt, CELL_SECONDS=60, results name proof); (4) launch matrix via Elixir spawn wrapper that starts the add-on when matrix.sh ends.
- 15:4x main: image 86ed75d, include tiny 6 cells, keep 4x5 npu cells (cases-all.txt = 40 cells). pip+smoke allowed only when no gpu-* container; gpu-cv running at 15:4x -> waiting. Do NOT stop add-on until go.
- 15:40 no gpu-* container. pip --target pylib rc 0 (ai-edge-litert 2.4.1, numpy 2.4.6). Smoke beside live add-on: NPU embed 5 s, target 18.8 achieved 19.0/s, crop p50 6.43 p95 69.1 ms, 0.04 cores; CPU tflite int8 1 thr, target 7.5 achieved 7.6/s, crop p50 20.0 p95 21.3 ms, 0.15 cores. Both rc 0. Waiting for go (add-on still up).
- 15:51:48 UTC add-on STOPPED (Vagus.App.stop :ok; container gone by 15:51:55). Launching proof.
- 15:52-15:58 proof run 1: base cell ok (rc0 clean, rate 1.85, infer p50 220) but (a) busybox has no touch -> host sampler never ended, cell hung until I wrote .end by hand; (b) ready never detected: out.log is block-buffered via sed|cut, so no embedder started. Killed proof at npu2 (container stopped clean). Fix: ': >' for touch, ready via 'podman logs cairn-bench-cell'. Detector starts used so far: 2 (base + aborted npu2).
- 15:58-16:03 proof run 2 (3 detector starts; total 5): all rc 0 but parse read the wrong run dir (ls order not time order; the aborted run-1 dirs were still in bench/runs). Fixed cell.sh to take run= from rk-cell's last line; re-parsed into proof-fixed.txt: base 4x2 clean rate 1.85 inf p50 220/p95 223 NPU 48.4 % det 0.44 cores; npu2 (14.8/s) clean, achieved 14.81, crop p50 6.8 p95 150 p99 189, NPU 55.3; cpu2 clean, achieved 14.81, crop p50 19.8 p95 22.3, 0.29 cores. Sane vs earlier (65 ms NPU/pass). Launching matrix cases-all.txt (40 cells).
- 16:05:49 matrix launched (wrapper restores add-on). 16:15: 4 cells done, ~2.5 min/cell -> expect end ~17:47. 1x2 base inf p50 87 ms NPU 11.7 %; npu embed 1x2 crop p95 6.4 ms (no queue at low load).
- 16:41: 14/40 done, all clean so far, no abort.
- 17:11: 26/40 done, 0 unclean so far.
- 17:44:09 MATRIX-DONE rc 0, 40/40 cells; 17:44:11 add-on start :ok; 17:47 add-on up, infer p50 88 ms rknn, NPU 48 %. Results fetched to out/.
- DONE. Table in out/table.md (from out/results.jsonl). Detector clean (replaced 0) in all 37 cells except s640 4x5 (base 421 replaced of ~1980 sampled; npu2 475; npu5 486).
  Embedder first falls behind at s640 4x3 npu5 (target 51.7, achieved 46.1, NPU 90 %); at 4x5 npu2 25/33, npu5 30/83.
  NPU per crop inferred ~4.5-5 ms (dNPU%/crops). Starts: detector 45 (2 aborted proof1 + 3 proof2 + 40), NPU embed containers 26 (1 smoke + 1 proof + 24), CPU embed 6 (1 smoke + 1 proof + 4); no wedge.
  Add-on down 15:51:48 -> 17:44:11 UTC; 17:47 detecting p50 88 ms.
- 17:5x PHASE 3 request from main: v9 rungs (m,s,t,t384) at 1-2 cams bracketing, gpu embedder (mnn_pace) as third route, gpu cells for s640 2x5/4x3. Prep only until go.
- 18:2x phase-3 prep (add-on UP, nothing stopped):
  * No published image has the split decode (cairn-rockchip tags v0.1.0/v0.1.1 only). The PR #19 Image-workflow artifact (run 46340878877, PR head e20e2076, tree 1ca16b56 == main 3a402aa's tree) downloaded (345 MB tar, sha 1c458ef9...), loaded on the board as docker.io/library/cairn-rockchip-aarch64:7dd19c57ac7a0c4b3efc22013f14ea059620dff6 (768 MB). Tar deleted on board. Harness cc4cab4e unchanged at core v0.1.12.
  * v9 rungs staged into cap/bench/artifacts by sha: m 818de1e1, s bde9b516, t 473e1243 (copied from /root/cairn-v9/models), t 640x384 c58256df (the shipped mmse100 build, from cairn-models release rk3566-yolov9-1; the board only had the normal200 timing build).
  * GPU: copied mnn_pace, osnet_b2.mnn, in_b2.f32, setup-gpu.sh, libmali into cap/gpu; built osnet_b5.mnn + in_b5.f32 locally (static batch 5 from b4 onnx, mnnconvert; b4 reconversion equals theirs except the embedded uuid); rebuilt mnn_pace as mnn_pace2 with MNN_PACE_IDLE_S (its idle phase was secs/2). Smoke beside add-on: P2 5 ev/s 3.3 ms CPU/crop, ev p50 79/p95 115; P5 5 ev/s 1.7 ms/crop, p50 87/p95 168; host mali utilisation readable (container read 0).
  * cell.sh: rungs v9m/v9s/v9t/v9t384 (profile yolov9split, IMAGE_V9), gpu embed kind, mali util in host.log, mul() for events/s. rk-cell.sh copy accepts WxH. parse.py: gpu jsonl, gpu_util, objects, generic WEDGE (p50>300 & NPU<20), NO-DETECTIONS flag. matrix3.sh: bracket driver (dry-run tested locally). results3.txt seeded with s640-2x5-base and s640-4x3-base lines from phase 2 (copies).
- 18:4x main GO for phase 3 with trims: no 1-cam gpu5, cpu2 only v9m/v9s. plan3.txt updated (34 lines).
- 18:32:35 UTC add-on STOPPED (phase 3). Launching proof plan3-proof (60 s).
- 18:37 proof3 OK: v9s 2x5 base clean, rate 4.0, infer p50 170 NPU 67 %, det 0.14 cores, objects 1553; gpu5 clean, 40.0/40.1 crops/s, ev p50 84 p95 126, gpu util 65 %, embed 0.07 cores, det infer p50 182 (+12), NPU 73. Launching matrix3 (plan3.txt) with wrapper. Detector starts: 45 + 2 proof = 47.
- 19:02: 10 phase-3 cells done. v9s 2cam best=5 (4.0/s; 10 -> 7.1/s drops 337); v9s 1cam best=15 (clip gives 9.8/s at fps 15). All embed cells clean.
- 19:31: 21 phase-3 cells; brackets v9t 2cam 15 clean, v9t 1cam 15, v9t384 2cam 15 (all at clip ceiling). No flags.
- 20:00: 33 phase-3 cells, no flags; v9t384 1cam 15; v9m 2cam best=2 (3 drops). Remaining v9m 1cam + s640 gpu.
- 20:18:19 matrix3 DONE rc 0 (41 new cells + 2 seeded copies); 20:18:21 add-on start :ok; 20:22 add-on up, rknn infer p50 87.0-87.5 ms, NPU 41 %. Results in out/results3.*, table out/table3.md.
  Brackets: v9s 2cam 5 (10 drops), 1cam 15(clip); v9t 2cam 15, 1cam 15; v9t384 2cam 15, 1cam 15; v9m 2cam 2 (3 drops 7), 1cam 5 (10 drops).
  Only non-clean embed cells: v9t-2x15-npu2 and npu5 (1 replaced sample each, NPU 96-97 %). No flags. Starts phase 3: 43 detector (2 proof + 41) -> day 88.
  Phase-3 downtime 18:32:35 -> 20:18:21 UTC.
- 20:3x PHASE 4 request: rect v9m/v9s 640x384 (2-cam bracket + npu2/npu5/gpu5; v9m384 1/3/4 cam), two-model cell (v9m384 + v9m, 1 cam each, 2 detector containers), C optional. ~30 starts. Proceed without go after proof.
- 20:4x phase-4 prep: rect models ed65b21d (v9m384) / c1dde470 (v9s384) uploaded, hashes verified on board. MemAvailable 2.26 GB with add-on up.
  rk-cell.sh copy: NAME=${CELL_NAME:-cairn-bench-cell}. cell.sh: rung "a+b" = two detector containers (cairn-bench-cell-a/-b, 1 camera each, tags <id>-a/-b), waits for both ready, memory guard (<500 MB avail -> stop all, memstop in meta), parse over both run dirs. parse.py: per-container rep/p50/p95/cores/rss, memavail min, MEMSTOP flag. matrix4.sh: N (predicted camera count) lines, '+' rungs, MEMSTOP abort, zero-detections-twice abort. Dry-run OK (20 cells max = 26 starts + proof 3).
  Trimmed: C (v9s two-model) entirely.
- 21:51:43 UTC add-on STOPPED (phase 4). MemAvailable 2.65 GB. Launching plan4-proof (60 s).
- 21:56 proof4 OK: v9m384 2x3 clean 2.53/s inf p50 235 (square v9m 2x2: 395) NPU 60 % objects 1069 input 640x384; dual 2x2 clean, a(384) p50 240 b(640) p50 316, NPU 57 %, rss 246/268 MB, memavail min 2.17 GB. Detector starts: 88 + 3 = 91. Launching matrix4 plan4.txt.
- 22:24: 11 phase-4 cells; v9m384 2cam best=5 (3,4,5 clean; 3-cell cap reached, no drop seen); v9s384 2cam best=10 (15 drops). No flags.
- 22:48:09 matrix4 DONE rc 0, 21 cells; 22:48:11 add-on start :ok; 22:52 up, infer p50 88.0-88.3 ms, NPU 40 %. Table out/table4.md.
  v9m384 2cam clean to 4.15/s (98 % NPU) but every embedder there drops 38-50; v9s384 2cam clean 7.1/s, all embedders clean there; dual (384+640, 1 cam each) clean 2.5/s each, drops 3.65; embedders at 2.5 clean & met. v9m384 1cam 7.1, 3cam 2.6, 4cam 1.84 clean; 4x2 npu5 detector clean, embedder 55 %.
  Phase-4 starts 29 (proof 3 + 26) -> day 117. Down 21:51:43 -> 22:48:11. Trimmed C.
