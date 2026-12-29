# regionpipe on the RK3576 + RK1820 card

A prototype of a Frigate-style detection pipeline: motion → regions → YOLOv9 on the card → Frigate's merge →
tracker, one frame in and tracked objects out. Built and checked on an x86 host with float ONNX models. **Nothing
here has run on the card yet.** Run the self-test first.

## Original deployment layout

This archive stores the [Python package](../regionpipe/) one directory above this guide. Supply the external wheels and dependencies separately. The included SHA256SUMS covers the 12 model files only.

| path | what |
|---|---|
| `regionpipe/` | the package (pure Python, numpy and OpenCV); `python -m regionpipe.tests` runs its unit tests |
| `models/v9s_pp_320.*`, `models/v9c_pp_320.*` | region models: 320x320, w8a8 with the decode at w16a16, `core_num=1`, Rockchip's `exYoloPostProcess` built in (output `[1,512,6]` fp16: score, class, x1, y1, x2, y2 in model pixels) |
| `models/v9s_pp_640.*`, `models/v9c_pp_640.*` | full-frame models (640x640, same recipe), for `--mode fullframe/hybrid`, the start-up scan and the overflow pass |
| `wheels/` | `rknn3_toolkit_lite` 1.2.0 for cp311 and cp312 (aarch64), from `airockchip/rknn3-toolkit` tag v1.2.0 |
| `requirements-board.txt` | numpy, opencv-python-headless, and which wheel (with sha256) |
| `SHA256SUMS` | model files only |

Each `.json` next to a model lists its source ONNX hash, the converter settings and the build steps.

## Where things must be visible

- `librknn3_api.so` / `librknn3_api_rkcp.so` 1.2.0 (on the board in `/data/rk1820/rk1820-bundle/lib`). rknn3lite
  looks for them in this order: every directory in `LD_LIBRARY_PATH`, then its own package directory, then
  `/usr/lib`. So set `LD_LIBRARY_PATH=/data/rk1820/rk1820-bundle/lib` (or the path that directory is mounted at
  inside the container). `python -m regionpipe.cardtest` prints the list of candidates it found.
- The card's runtime talks over **abstract unix sockets**. They belong to the network namespace, so a container
  needs `--network host`.
- `/dev/dma_heap/system` must be accessible: pass it as a device.

## Environment

Python 3.11 or 3.12 is required (those are the wheels). If the board's own Python is one of them, a venv is enough:

```sh
cd deploy
python3 -m venv ~/rp-venv && . ~/rp-venv/bin/activate
pip install numpy opencv-python-headless
pip install --no-deps wheels/rknn3_toolkit_lite-1.2.0-cp312-cp312-*.whl   # or the cp311 wheel
export LD_LIBRARY_PATH=/data/rk1820/rk1820-bundle/lib
```

Otherwise use a container (podman):

```sh
cd deploy
podman run --rm -it --network host --device /dev/dma_heap/system \
  -v /data/rk1820/rk1820-bundle/lib:/opt/rk1820/lib:ro -e LD_LIBRARY_PATH=/opt/rk1820/lib \
  -v "$PWD":/work -v /path/to/videos:/videos:ro -w /work \
  docker.io/library/python:3.12-slim bash
# inside:
pip install numpy opencv-python-headless
pip install --no-deps wheels/rknn3_toolkit_lite-1.2.0-cp312-cp312-*.whl
```

If SELinux blocks the device or the mounts, add `--security-opt label=disable`. If the `.so` files need a newer
glibc than the image provides, use an image with a newer glibc, or use the venv route. If `import rknn3lite` asks
for `transformers`, `pip install transformers`. The runtime modules of 1.2.0 do not import it; only the
LLM examples need it.

## 1. Self-test (run this first)

```sh
python -m regionpipe.cardtest models/v9s_pp_320.rknn models/v9s_pp_320.weight \
  --contexts 8 --passes 128 --processes --full models/v9s_pp_640.rknn 2>&1 | tee cardtest-v9s.log
python -m regionpipe.cardtest models/v9c_pp_320.rknn models/v9c_pp_320.weight --full models/v9c_pp_640.rknn \
  2>&1 | tee cardtest-v9c.log
```

What to look for in the output:
- **one context**: the input attribute (expect `[1,320,320,3]`, uint8, NHWC) and the raw output (expect `(1, 512, 6)`, float16
  or float32), the latency (expect about 15 ms for v9s and 28 ms for v9c), and detections on the bundled COCO image
  (people, a TV, chairs and so on). If the image gives 0 rows, the operator or the input format is wrong.
- **8 contexts (threads)**: `passes/s` and `x… of one context`. With 8 independent cores, expect close to x8. If
  it stays near x1 while `process CPU` is low, the API does not overlap across threads. Then compare the
  `(processes)` block and run the pipeline with `--card-processes`.
- `same image on every context gives identical rows: True`.
- **full alongside**: tests whether a 640 context can share cores 6 and 7 with region contexts. If it fails, give the
  full-frame model its own cores (`--masks 0x01,…,0x20 --full-masks 0x40,0x80`).
- Any `FAILED:` block: the traceback and rknn3lite's own `E` lines above it are the API error, verbatim.

## 2. Runs on a video file (one mode each)

`--pace realtime` holds to the source timeline at `--fps` (default 5). `--pace max` runs as fast as it can.
`--labels` defaults to person, car, cat and dog.

```sh
V=/videos/clip.mp4
# Frigate-style: motion + object regions at 320, start-up full-frame pass at 640, cap 12 regions/frame
python -m regionpipe.run $V --model models/v9c_pp_320.rknn --full-model models/v9c_pp_640.rknn \
  --mode frigate --startup full --cap 12 --pace realtime --out frigate.jsonl
# hybrid: full frame (640) every frame + regions
python -m regionpipe.run $V --model models/v9c_pp_320.rknn --full-model models/v9c_pp_640.rknn \
  --mode hybrid --pace realtime --out hybrid.jsonl
# full frame only (640)
python -m regionpipe.run $V --model models/v9c_pp_320.rknn --full-model models/v9c_pp_640.rknn \
  --mode fullframe --pace realtime --out fullframe.jsonl
```

Swap `v9c` for `v9s` for the small model. Repeat with `--pace max` to measure throughput. `--startup tiles` adds
native 320 tiles to the first frame. `--startup none` is Frigate without a learned region grid.

Card options: `--contexts 8` (region contexts on masks 0x01…0x80), or `--masks 0x01,0x02,…`. Full-frame model:
`--full-contexts`, `--full-masks` (default `0x40,0x80`). `--card-processes` runs one process per context instead of
one thread. `--card-verbose` turns on rknn3lite's logs.

Output: one JSON line per frame (`--out`). Each line has the frame index, the time, region counts by kind
(startup, startup-tile, motion, object, recheck, fullframe, fullframe-overflow), the region boxes, the merged
detections `[x1,y1,x2,y2,score,class,source]`, the tracked objects (id, class, box, score, stationary, present,
carried), and stage times in ms (decode, motion, select, crop, detect, track). At the end a summary is printed and
written to `OUT.summary.json`: frames, fps achieved, regions per frame (mean and p95), the share of frames with no
regions and with no passes, passes per frame, overflow frames, stage times (mean and p95), process and child CPU
seconds, and per-context pass counts.

## Behaviour (the spec it implements)

Frigate dev @ 3ecd17e, as written up in `tools/rknn-export/work/regions/frigate_logic.md` in the repo:

- Motion is Frigate's detector on luma at 100 px height.
- Motion regions are 2x the cluster union. Object regions are 1.35x the cluster of tracked boxes plus last frame's
  untracked detections. Regions are square, at least 320 px, and shifted into the frame. A region is cropped from
  the full-resolution frame and resized to 320 (INTER_AREA when shrinking).
- Merge: per-label NMS 0.4 (car 0.6) at score 0.5, where a clipped detection enters at 0.6, then consolidation.
- Tracker: a new object needs 3 hits. It becomes stationary after 50 frames without moving. Stationary objects get
  no region and are carried with their last box. They are re-checked every 50 frames, or when motion touches
  their box. An object is dropped after 25 missed frames.
- More than `--cap` regions on a frame: they are all replaced by one full-frame letterboxed pass, and the frame
  is counted as overflow.
- Not Frigate: association is greedy IoU, not norfair's Kalman filter. There is no learned region grid. The
  start-up scan is ours (Frigate has none without a grid).
