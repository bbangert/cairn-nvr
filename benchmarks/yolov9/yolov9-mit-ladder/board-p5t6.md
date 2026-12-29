# P5-T6 — the branch image on the HA Green (2026-12-06, 01:17–01:36 UTC)

Image: `cairn-rockchip-aarch64:d25da5f86d37d8d588ef7ab4d2402ef78e114d56` = branch `yolov9-ladder-profile`
head, Image workflow run 47589275964 (dispatch, not published), tarball sha256 `2ba0e71cc84c70bb…`,
checked on the board before `podman load`. Hand-run container `cairn-p5t6` by the phase-11 recipe
(`/root/cairn-p5t6/{lib.sh,look.exs,run1..5.sh}`, logs `run1..5.log`, container logs of runs 3–5):
host network, the add-on's devices, `/config` read-only, **no model mount, no operator profile
directory, no `CAIRN_RKNN_LIBRARY`**. Config: `plugins.detect.profile: rk3566-tier1`,
`allow_experimental: true`, two cameras. The add-on was stopped for each run and restarted by the
launcher (five windows of 2.5–3 min between 01:17:15 and 01:36:25; it detects again after each).

| Run | Data dir | Result |
|---|---|---|
| 1 | empty; cameras imported from the phase-11 config | 11 files fetched and verified in 22 s (librknnrt, 4 YOLOv9 rungs, 4 twins, yolox_s, yolox_tiny 416), every stored file hashes to its name; two cameras resolve to `yolov9_m_640_i8.rknn`; engine `:ready` on `rknn`, canary `:passed`; sample-B detects (infer p50 201–226 ms); `sample-A` never opened |
| 2 | run 1's | no fetch; health `:healthy`, status "detecting on rknn"; `sample-A` still closed |
| 3 | run 1's, the add-on's current config file | as run 2; log shows `sample-A: ffmpeg exited with status 143`, bridge bounces |
| 4 | empty, the add-on's current config file | as run 1; `sample-A` closed with the same ffmpeg lines |
| 5 | empty artifacts + the existing camera configuration database | 11 fetched and verified, 2 reloads; **both cameras detect** on v9-m: `:infer` pushed 184→248 and 170→231 in 34 s (≈1.9 and 1.8 passes/s), 0 errors, 0 dropped, decoder `open(Cairn.Rockchip.Native)` through `DecodeScale`; infer p50 308–370 ms with both cameras, NPU 79 %; UI `GET /` 200; no `[error]` line after the two first-boot refusals |

What this shows
- The release reaches NPU detection on the YOLOv9 ladder from an empty artifact store, on its own
  shipped profile: every rung and twin of both profiles is fetched, verified and stored by hash.
- Two cameras resolve to rung 1 (v9-m), as the tests say.
- `sample-A` in runs 1–4 was a camera-definition difference, not the image: the cameras the
  add-on runs are rows in its database, and the config files on hand describe that camera in a way
  that no longer connects. With the add-on's database both cameras run.

Observations, not fixed here
- First boot: health reads `:not_applicable` ("no CPU baseline to judge it against") because the
  rung's twin arrives after the engine has started (rung at 01:17:45, twin at 01:18:03 in run 1);
  the reload that follows the twin does not take a baseline. After a restart it is `:healthy`
  (run 2). Core behaviour with fetched twins; candidate follow-up.
- Only rung 1 was resolved on live cameras. The other four rungs ran in the P5-T1 cells with the
  same files (by sha256); the 640x384 rung has not run on a live camera.
