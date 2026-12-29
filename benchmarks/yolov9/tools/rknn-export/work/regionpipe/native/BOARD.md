# region-probe on the RK3576 + RK1820 card, or on the RK3576's own NPU

Sections 1 to 4 are the RK1820 card (`--backend rknn3`, the default). The RK3576's built-in NPU
(`--backend rknn2`, librknnrt) is the section "Built-in NPU" at the end; the pacing, `--skip-secs` and the
summary fields under "Pacing and the summary" apply to both.

`bin/region-probe` is the regionpipe prototype with every pixel stage on hardware: MPP decodes every access unit,
one RGA blit makes the motion luma (a 178x100 NV12 image, of which the detector reads the Python's 177x100), the motion detector,
regions, start-up scan, tracker and merge run in Rust (a port checked against the Python's own outputs; the tracker
is Frigate's NorfairTracker on the norfair-rs crate, checked against Frigate's wrapper on the Python norfair
library, see `FRIGATE_DIFF.md` in the crate), and each
region is ONE RGA blit from the decoded 1080p NV12 frame straight into a card context's input buffer (320x320 RGB);
full-frame passes are one letterbox blit into 640x640. Nothing is copied to the CPU at full resolution.

Source: `cairn-rockchip` branch `region-probe` (local commit), crate `native/region_probe`. Built on the x86 host:
`cargo +1.100.0 build --release --target aarch64-unknown-linux-gnu` (linker `aarch64-linux-gnu-gcc`).
The binary needs only `libc.so.6` (GLIBC_2.34 at most), `libm.so.6` and `libgcc_s.so.1`; it dlopens `librockchip_mpp.so.1`
and `librga.so.2` (the image's `/opt/rockchip/lib`, on its loader path) and `librknn3_api.so` (`--rknn3-lib` or
`RKNN3_LIBRARY`; its sibling `librknn3_api_rkcp.so` is preloaded from the same directory), or with `--backend rknn2`
`librknnrt.so` (`--rknn-lib`, else `CAIRN_RKNN_LIBRARY`, else the loader's search path).

Current build (2026-12-07, branch `region-probe`, with several cameras in one process): sha256
`6323ecd1c7bc549e5cd0e263addfed5e84afadecfd9108d8471408a22dfa14e9` (72c935ba, the first multi-camera build, had
the watchdog fault below).

Input: an H.264 **Annex-B** elementary stream only (no mp4, no H.265), from a file, or live from stdin (`-`) or a
FIFO (section 3). A file carries no timestamps, so its sampling uses `--src-fps` (default 30): give the source's
rate. Make one on the host with

```sh
ffmpeg -i in.mp4 -c:v copy -bsf:v h264_mp4toannexb -an out.h264
ffprobe -v error -select_streams v -show_entries stream=r_frame_rate -of csv=p=0 in.mp4   # -> --src-fps
```

`mot17-09.h264` and `mot17-02.h264` here are the two clips the Python ran on the board (both 1920x1080, 30 fps).

## Files on the board

| host (this directory) | board |
|---|---|
| `bin/region-probe` | `/data/rk1820/cairn/regionpipe/bin/region-probe` (`chmod +x`) |
| `mot17-09.h264`, `mot17-02.h264` | `/data/rk1820/cairn/regionpipe/videos/` |
| (already there) | `/data/rk1820/cairn/regionpipe/models/v9{c,s}_pp_{320,640}.{rknn,weight}` |

```sh
mkdir -p /data/rk1820/cairn/regionpipe/{bin,videos,runs}
```

## The container

```sh
IMG=docker.io/library/cairn-rockchip-aarch64:7dd19c57ac7a0c4b3efc22013f14ea059620dff6
RP="podman run --rm --network host --security-opt unmask=/sys/firmware \
  --device /dev/mpp_service --device /dev/rga --device /dev/dri/card1 --device /dev/dri/renderD129 \
  --device /dev/dma_heap/system --device /dev/dma_heap/system-uncached \
  -v /data/rk1820/rk1820-bundle/lib:/opt/rk1820/lib:ro -v /data/rk1820/cairn/regionpipe:/work -w /work \
  -e RKNN3_LIBRARY=/opt/rk1820/lib/librknn3_api.so -e LD_LIBRARY_PATH=/opt/rk1820/lib \
  --entrypoint /work/bin/region-probe $IMG"
M="--model models/v9c_pp_320.rknn --full-model models/v9c_pp_640.rknn"
```

Each `.rknn` needs its `.weight` beside it. If SELinux refuses a device or mount, add `--security-opt label=disable`.

## 1. Self-test first

```sh
$RP videos/mot17-09.h264 --selftest $M 2>&1 | tee runs/selftest.log
```

Each step starts with a `---- name` line and ends with one `PASS`/`FAIL` line with its time. Card pools print
each context's sub-steps as they start (`region ctx 3 (0x08): rknn3_model_init…`, `job 5: blit…`, `job 5: run…`,
only a context's first pass), so the last lines show where anything stops. A pool that makes no progress for
`--watchdog` seconds (default 20) FAILs with every context's last sub-step and pass count, its threads are left
behind, and the self-test goes on. A failure also prints the library's error code verbatim a failure prints the library's error code verbatim
(`rknn3_xxx returned -N (RKNN3_ERR_...)`, `improcess returned N: <librga text>`, `mpp_xxx returned N (...)`):

1. `libraries`, `dma-heap` — librknn3_api, librga (its version line is printed above), `/dev/dma_heap/system`.
2. `mpp decode` — 60 pictures flat out (`--frames N`); expect `nv12 true` and 1920x1080 (strides 1984x1088 on this
   board; every blit takes the strides from the frame).
3. `rga motion blit` — the motion luma: ms per luma, then each blit's ms. RGA scales at most 16x per blit, so a
   frame more than 16x the motion size (1920 rows to 100) takes two blits through a scratch NV12 picture kept
   between frames: 2560x1920 -> 640x480 -> 134x100, 3840x2160 -> 960x540 -> 178x100 (a quarter of the source,
   else the geometric mean). 1080p stays one blit. Any blit past 16x, a region crop over 16 model sides
   included, takes the same two steps; one that two steps cannot do fails naming its stage.
4. `rga crop blit 320` — a 640x640 centre rectangle of the frame to 320x320 RGB, and `rga letterbox blit 640`
   (1920x1080 -> 640x360, pad 114): expect ~2 ms/blit and plausible mean RGB.
5. `card context 0x01, input copy | from-fd | mem-fd` — one context per line: load, tensor query (the line ends
   with the SDK version, core count and both tensor attributes: expect input `[1,320,320,3]` uint8 NHWC, dtype 3
   layout 2, and output `[1,512,6]` float16, dtype 1), the crop blitted in, six runs, the top rows
   (score, class, x1, y1, x2, y2 in model pixels; MOT17-09's centre should give persons, class 0). `rows identical
   to copy's: Some(true)` on `from-fd` and `mem-fd` means that binding feeds the card correctly; a FAIL there only
   rules that binding out (see "input memory" below).
6. `card 8 contexts in parallel [ctx-init …, rga-lock …, input …]` — four lines, one cause changed at a time from
   the first, which is closest to the Python (contexts created one at a time, one librga call at a time, input
   copied): `[serial, on, copy]`, `[serial, on, mem-fd]`, `[serial, off, copy]`, `[parallel, on, copy]`. Each opens
   a fresh pool and runs 16 passes per context (`--passes N`): passes/s, `x… of one context` (expect close to x8 at
   ~27 ms per pass for v9c), identical rows on every context, each context's binding (`input_mode`).
7. `full model on [0x40, 0x80] beside 8 region contexts` — with the flags' own settings (below), both pools loaded
   at once, the 640 model's contexts sharing cores 6 and 7. If this fails, give the full model its own cores:
   `--masks 0x01,0x02,0x04,0x08,0x10,0x20 --full-masks 0x40,0x80`.

The fix for the earlier hang at step 6: the pool waited for every context's "ready" channel to close, and the
contexts kept it open while they served passes, so it waited for ever once all eight had loaded (reproduced on the
host with fake contexts; a host test now holds it). The self-test that hung was not the card.

## 2. Runs (one per mode), as the Python ran them

```sh
for mode in frigate hybrid fullframe; do
  $RP videos/mot17-09.h264 --src-fps 30 $M --mode $mode --startup full --cap 12 --pace realtime \
    --out runs/mot17-09-$mode-rt-v9c.jsonl 2>&1 | tee runs/mot17-09-$mode-rt-v9c.out
  $RP videos/mot17-09.h264 --src-fps 30 $M --mode $mode --startup full --cap 12 --pace max \
    --out runs/mot17-09-$mode-max-v9c.jsonl 2>&1 | tee runs/mot17-09-$mode-max-v9c.out
done
$RP videos/mot17-02.h264 --src-fps 30 $M --mode frigate --pace max --out runs/mot17-02-frigate-max-v9c.jsonl \
  2>&1 | tee runs/mot17-02-frigate-max-v9c.out
```

Swap `v9c` for `v9s` for the small model. Other flags as the Python's: `--fps 5`, `--max-frames N`, `--labels
person,car,cat,dog`, `--min-score 0.5`, `--threshold 0.7` (Frigate's `objects.filters.<label>.threshold`: a tracked
object is a false positive until the median of its last 10 scores, 0.0 for each frame it was not matched, reaches
it; then it is a true positive for good), `--contexts 8` or `--masks …`, `--full-masks 0x40,0x80`, `--startup
none|full|tiles`, `--cold-motion`, `--quiet`. Without `--full-model`, full-frame passes letterbox into the 320 model.
`--input-mem auto|mem-fd|from-fd|copy` picks the input binding (`auto` takes the first that works, in that order).
`--ctx-init serial|parallel` (default serial) creates, loads and binds contexts one at a time or all at once;
`--rga-lock on|off` (default off since the board passed every variant without it) puts one process-wide lock
around every librga call; `--watchdog SECS` (default
20): while contexts open, how long no opening step may move; while running, a pool is stuck when one pass has run
that long, or when it has had passes outstanding (queued or running) and answered none for that long. An idle pool
is never stuck, nor is a pass queued long behind other cameras' (it is late, and the pacer skips). The run then
fails naming each context's step.

Output: `--out` gets one JSON line per frame with the Python's fields (`frame`, `t`, `regions` by kind,
`n_region_passes`, `n_full_passes`, `region_boxes`, `wanted_regions`, `overflow`, `skipped_hybrid`,
`recheck_frame`, `n_motion`, `calibrating`, `n_seeded`, `detections`, `tracked`, `src_frame`), class names
(each tracked object has `id`, `cls` and `class_id` (COCO 80-index), `label`, `box`, `score`, `stationary`,
`present`, `carried`, `age_since_det`, `false_positive`, `computed_score` (that median; 0.0 on the frame the
object registers); each detection is `[x1, y1, x2, y2, score, class_id, source, label]`),
`cpu_ms` (all the process's CPU since the previous frame's line: this frame and the decoding before it, so the
lines sum to the run), `cpu_process_ms` (this frame's processing alone) and `ms`:
`decode` (feeding MPP and waiting for this sampled picture), `motion_blit`, `motion`, `select`, `crop` (the sum of
this frame's RGA crop blits, done on the context threads inside `detect`; each one is any pad fill, the import of
the decoded frame's dma-buf into RGA, the blit or two, the release, and with `--rga-lock on` the wait for the
lock, where a frame's crops start together and queue), `card` (the sum of the passes' run
times), `detect` (wall, from the first job to the last answer), `track` (merge + tracker). The summary (stdout and
`OUT.summary.json`) has the Python's keys plus `cpu_s_user`, `cpu_s_system`, `cpu_ms_per_frame`, `cpu_cores_busy`
(process CPU from `getrusage`, all threads; the card's proxy process is not in it), `decoder` counts and per-context
`input_mode`, passes, blit and run ms per pass; and `end` (eof, maxframes, duration, stall), `frames_processed`,
`pictures_decoded`, `card_busy_share` (sum of pass run ms / (wall x all contexts)), `by_motion` (`with_motion` /
`without_motion`: frames, CPU ms sum and mean, processing CPU mean, card ms mean, split by `n_motion > 0`),
`labels` (per label: `distinct_tracked`, the ids that became true positives; `object_frames_moving` and
`object_frames_stationary`, present frames while a true positive; `false_positive_tracks`, the ids that were present
but never became one), `region_side` and
`region_head`. Compare `cpu_ms_per_frame` with the Python board run
(`cpu_s_process` / `frames`: mot17-09 frigate max v9c was 39.3 s / 88 = 447 ms per frame).

## 3. Live camera

A live stream is its own clock. Every access unit is decoded as it arrives (the AU parser works on the bytes as
they come); only the newest decoded picture is kept, and it is processed once `1/--fps` s (default 0.2 s) has
passed since the last processed one. A frame that takes longer than that does not build a backlog: the next one
is simply the newest picture by then. `t` in the lines is wall seconds since the start. `--duration SECS` stops and
writes the summary; the end of the stream does too; no bytes for `--stall-secs` (default 10) writes the summary
and exits 1 (`watchdog: no input …`). A resolution change mid-stream stops with an error naming both sizes
(repeated SPS/PPS are fine). Every `--status-secs` (default 30) a line on stderr gives frames, regions per frame
over the interval, the tracked objects now by label and the cores busy. `--tee FILE` saves the stream as it was
read, an Annex-B file you can re-run later with other modes or models (`--src-fps` = the camera's rate).

ffmpeg runs in the same container, piping into the probe (so the entrypoint is `sh`; `-i` is not needed since
nothing comes from the host's stdin):

```sh
LIVE="podman run --rm --network host --security-opt unmask=/sys/firmware \
  --device /dev/mpp_service --device /dev/rga --device /dev/dri/card1 --device /dev/dri/renderD129 \
  --device /dev/dma_heap/system --device /dev/dma_heap/system-uncached \
  -v /data/rk1820/rk1820-bundle/lib:/opt/rk1820/lib:ro -v /data/rk1820/cairn/regionpipe:/work -w /work \
  -e RKNN3_LIBRARY=/opt/rk1820/lib/librknn3_api.so -e LD_LIBRARY_PATH=/opt/rk1820/lib \
  --entrypoint sh $IMG -c"
CAM='rtsp://USER:PASS@CAMERA/STREAM'
$LIVE "ffmpeg -nostdin -loglevel error -rtsp_transport tcp -i '$CAM' -c:v copy -bsf:v h264_mp4toannexb -an -f h264 - \
  | /work/bin/region-probe - $M --mode frigate --duration 3600 --tee runs/live-cam.h264 \
    --out runs/live-frigate-v9c.jsonl" 2>&1 | tee runs/live-frigate-v9c.out
# later, the same footage again from the file, e.g. full frame only:
$RP runs/live-cam.h264 --src-fps 20 $M --mode fullframe --pace realtime --out runs/live-fullframe-v9c.jsonl
```

If ffmpeg's `LD_LIBRARY_PATH` clash with the card's bundle makes it fail, drop `-e LD_LIBRARY_PATH` (the probe
preloads the rkcp library from `RKNN3_LIBRARY`'s directory).

## 4. RF-DETR nano as the region model

Copy `/workspaces/cairn-nvr/tools/rknn-export/work/rfdetr/out/rfdetr_nogs_rank_fp.{rknn,weight}` (FP16, input
`pixel_values` uint8 NHWC [1,384,384,3] with the ImageNet mean/std inside) to `/data/rk1820/cairn/regionpipe/models/`.

```sh
R="--model models/rfdetr_nogs_rank_fp.rknn --full-model models/v9c_pp_640.rknn"
$RP videos/mot17-09.h264 --selftest $R 2>&1 | tee runs/selftest-rfdetr.log
$RP videos/mot17-09.h264 --src-fps 30 $R --mode frigate --pace realtime --out runs/mot17-09-frigate-rt-rfdetr.jsonl \
  2>&1 | tee runs/mot17-09-frigate-rt-rfdetr.out
```

The head is chosen from the model's outputs: one `[1,K,6]` tensor is Rockchip's YOLO post-processing, boxes
`[1,Q,4]` plus logits `[1,Q,C]` is RF-DETR (sigmoid over Q x C, the stable top 300, the class a COCO category id
mapped to the 80-index, `cxcywh` x the input side; scores under `--min-score` dropped; then the pipeline's merge
as for YOLO); `--model-kind yolo-pp|rfdetr` insists on one. Outputs are read as float16, float32, or int8/uint8/
int16 through their scale and zero point. The region size follows the model: the input side (384 here) is both
the crop size and the smallest region side (at 320 this is Frigate's rule; above it Frigate would keep 320 and
upscale). The full-frame model stays the YOLO 640. The self-test's card lines print each row with its label.

## Input memory: how the crop reaches the card

All three bindings blit with RGA, never the CPU, from the decoded frame into a buffer the card reads:

- `mem-fd`: `rknn3_create_mem`'s own input memory, when it has a dma-buf fd at offset 0: RGA imports that fd and
  blits into it (true zero copy on the host side).
- `from-fd`: a `/dev/dma_heap/system` buffer RGA writes, handed to the card with `rknn3_create_mem_from_fd`.
- `copy`: the same heap buffer, then one CPU `memcpy` of 300 KB (1.2 MB at 640) into `rknn3_create_mem`'s memory.

In all three `rknn3_mem_sync(TO_DEVICE)` then moves the input over PCIe, `rknn3_run` runs, and
`rknn3_mem_sync(FROM_DEVICE)` brings back the `[1,512,6]` fp16 rows.

## If something fails

- RGA import errors on a board with RAM above 4 GiB: RGA2 addresses 32 bits. Try `--heap
  /dev/dma_heap/system-dma32` (pass that device too) if the board has it.
- `MPP frame format … is not linear NV12`: the decoder handed out a compressed (FBC) layout; send the line.
- Anything else: send `runs/selftest.log` and the `.out` file.

## Pacing and the summary (both backends)

`--pace realtime` holds a file to its timeline: a sample is due at its place on it, the clock starting at the first
sample processed. A sample reached when the next one is already due is **skipped** (as a camera's frame is dropped
while the previous one is still being processed) instead of building a backlog; before this build realtime never
skipped and fell behind instead. Each processed frame's line has `latency_ms`, due time to result (merge and tracker
done). `--skip-secs S` starts the run S s into the file: feeding starts at the last IDR at or before that picture
(the stream's SPS/PPS put in front of it when that AU has none), the pictures before S are decoded but not processed,
and S is the timeline's zero. Not for a live stream.

New summary keys: `backend`, `skip_secs`, `start_au` (the AU feeding started at); `realtime` (null at `--pace
max` and live): `frames_due` (processed + skipped), `frames_processed`, `frames_skipped`, `latency_ms`
{`mean`,`p95`,`max`}; `passes_per_s` (region + full passes / wall); `pass_cpu_ms_per_frame` {`mean`,`p95`} (the
context threads' CPU over a frame's passes; part of `cpu_process_ms`, which counts every thread);
`stage_ms.head` (the head's decode, summed over a frame's passes; 0 on rknn3, where `card` includes it); and in
`backends.region` / `backends.full` per context `decode_ms_per_pass` (rknn2; null on rknn3) and `cpu_ms_per_pass`,
plus `per_pass` over all contexts: `passes`, `blit_ms`, `run_ms`, `decode_ms`, `cpu_ms` (wall ms of each part of
a pass, and the context thread's CPU). Frame lines gain `ms.head` and `pass_cpu_ms`. What existed already:
`fps_achieved` (processed frames / wall), `frame_ms` (the stages' sum per frame, not the latency),
`cpu_cores_busy`, `regions_per_frame_mean`, `card_busy_share`.

The last stderr line is the summary flat, for scripts without a JSON reader:
`result backend=… mode=… end=… frames_due=… frames_processed=… frames_skipped=… regions_per_frame=…
passes_per_frame=… passes_per_s=… latency_mean_ms=… latency_p95_ms=… latency_max_ms=… cores_busy=… wall_s=…`
then integers for a shell to total: `rpf100 pps100 cores100` (hundredths), `skipped_n due_n lat_p95_ms
lat_max_ms`; -1 where a figure does not apply.

## Built-in NPU (`--backend rknn2`)

The same pipeline with the passes on the RK3576's own NPU through librknnrt. Each crop is one RGA blit from the
decoded frame into the context's bound input, as on the card. `--contexts K` (default 4) region contexts and
`--full-contexts` (default 2) full-model contexts: per model one `rknn_init`, the rest `rknn_dup_context` of it
(the bench probe's `--context-mode dup`; another load where the runtime lacks it), no core mask (Cairn sets none;
the runtime picks a core per run). Every output is bound as an int8 NCHW output mem, synced from the device after
the run, and the nine-output YOLOv9 head (box `[1,64,H,W]`, class `[1,80,H,W]`, score sum `[1,1,H,W]` per stride
8/16/32, bound by shape; the sums are not read) is decoded from the int8 codes on the context's thread (Cairn's
`split_head_i8`, ported, then NMS IoU 0.45 within a class over the best 300, floor `--min-score`). Its time is
`decode_ms`; its CPU is in the per-pass and per-frame CPU figures. Models: the librknnrt `.rknn` files alone (no
`.weight`), square input, int8 split head, input uint8 with std 255 folded in (the rk3576 and rk3576-320 builds);
anything else is refused at open naming the tensors. `--masks`, `--full-masks`, `--rknn3-lib` and `--model-kind`
are refused with this backend.

`--input-mem` (default `auto`, the first that binds in this order):
- `mem-fd`: `rknn_create_mem`'s input buffer, its dma-buf imported into RGA, which blits into it: zero copy, no
  sync (Cairn found on the RK3566 that the NPU reads what RGA wrote).
- `from-fd`: a `/dev/dma_heap/system` buffer RGA writes, wrapped by `rknn_create_mem_from_fd`: zero copy.
- `copy`: that heap buffer, read under the dma-buf sync and copied by the CPU into `rknn_create_mem`'s buffer (300 KB
  at 320, 1.2 MB at 640), then `rknn_mem_sync(TO_DEVICE)`: one copy.

Which one each context bound is the summary's `backends.*.input_mode` and the self-test's lines.

Files: the binary as above (`/data/rk1820/cairn/regionpipe/bin/region-probe`); the 320 models in
`/root/cairn-bench/rungs320/` (from `rk3576-320/README.md`); the 640 models already on the board by sha256 in
`/root/cairn-bench/bench/artifacts/` (`aaf300e5…` v9-t 640, `796656c0…` v9-s 640, `021ca1e0…` v9-m 640; there is no
v9-c 640). The image does **not** contain librknnrt (its Dockerfile says so): every bench script mounts it from
`/root/cairn-bench/bench/artifacts/d31fc19c85b85f6091b2bd0f6af9d962d5264a4e410bfb536402ec92bac738e8`, as below.
The board has no `chmod`, so the container runs the binary through the loader (`/lib/ld-linux-aarch64.so.1`), which
needs no execute bit.

```sh
IMG=docker.io/library/cairn-rockchip-aarch64:7dd19c57ac7a0c4b3efc22013f14ea059620dff6
A=/root/cairn-bench/bench/artifacts
NPU="podman run --rm --name cairn-rp-npu --network none --security-opt unmask=/sys/firmware \
  --device /dev/mpp_service --device /dev/rga --device /dev/dri/card1 --device /dev/dri/renderD129 \
  --device /dev/dma_heap/system --device /dev/dma_heap/system-uncached \
  -v $A/d31fc19c85b85f6091b2bd0f6af9d962d5264a4e410bfb536402ec92bac738e8:/opt/rknn/librknnrt.so:ro \
  -v /root/cairn-bench/rungs320:/rungs320:ro -v $A:/artifacts:ro \
  -v /data/rk1820/cairn/regionpipe:/work -w /work \
  --entrypoint /lib/ld-linux-aarch64.so.1 $IMG /work/bin/region-probe"
M2="--backend rknn2 --rknn-lib /opt/rknn/librknnrt.so \
  --model /rungs320/v9-s-clamp32-320_i8_normal_coco200.rknn \
  --full-model /artifacts/796656c0b5e348046ea8b600836e3bcb4951f51959e57be7fede29489c58cec1"
```

Self-test first (one context per input binding, then K duplicated contexts in parallel per binding, then the full
model's contexts beside the region ones):

```sh
$NPU videos/mot17-09.h264 --selftest $M2 2>&1 | tee runs/selftest-npu.log
```

`npu context, input copy|from-fd|mem-fd`: open (the line ends with the SDK version, `duplicate`, the head's bound
outputs and every tensor attr), the crop blitted in, six runs, ms per run split NPU / decode, the top rows (MOT17-09's
centre: persons, class 0); `rows identical to copy's: Some(true)` means that binding feeds the NPU correctly.
`npu K contexts in parallel [rga-lock off, input …]`: passes/s, `x…` of one context, `identical rows: true`
(required, this step FAILs otherwise: the bare-runtime sweep saw context hashes differ and never found out why),
`same as one context's`, then the pool report with `per_pass` {blit, run, decode, cpu ms}. Then a run:

```sh
$NPU videos/mot17-09.h264 --src-fps 30 $M2 --mode frigate --pace realtime --out runs/mot17-09-frigate-rt-npu-v9s.jsonl \
  2>&1 | tee runs/mot17-09-frigate-rt-npu-v9s.out
```

### N cameras: `npu_cams.sh`

Upload `npu_cams.sh` (this directory) to `/data/rk1820/cairn/regionpipe/npu_cams.sh` and run it with `sh`:

```sh
sh /data/rk1820/cairn/regionpipe/npu_cams.sh MODE N REGION.rknn FULL.rknn|- CLIP.h264 CLIP_FPS
# e.g.
sh /data/rk1820/cairn/regionpipe/npu_cams.sh frigate 4 \
  /root/cairn-bench/rungs320/v9-s-clamp32-320_i8_normal_coco200.rknn \
  /root/cairn-bench/bench/artifacts/796656c0b5e348046ea8b600836e3bcb4951f51959e57be7fede29489c58cec1 \
  /data/rk1820/cairn/regionpipe/videos/LONG.h264 30
```

It refuses to start while a container named like `cairn_rockchip`, `cairn-bench` or `cairn-rp` runs, starts N
containers `cairn-rp-npu1..N` at once (camera i `--skip-secs (i-1)*STEP`), each at `--pace realtime --fps 5
--duration 120`, waits (removing them if they are still up 270 s after the start), removes only its own
containers on exit or interrupt, and prints one `CAM i` line per camera (regions/frame, passes/s, frames due,
skipped, latency p95 and max, cores busy), a `TOTAL` line (passes/s, skipped, frames due and cores busy summed; the
worst camera's latency p95; mean regions/frame) and `NPUCAMS-DONE <time> ok|refused|interrupted` last. A camera
whose probe failed prints `CAM i FAILED:` and its last stderr lines. Raw output: `runs/npucams-<mode>-n<N>-<time>/`
(`camI.out` stdout with the JSON summary, `camI.err` stderr, `camI.jsonl` and `camI.jsonl.summary.json`).

Env overrides: `SECS` (120), `FPS` (5), `STEP` (10), `CONTEXTS` (4), `FULL_CONTEXTS` (2), `RP`
(`/data/rk1820/cairn/regionpipe`), `BIN`, `OUT`, `LIB` (librknnrt), `IMG`, `EXTRA` (more probe flags, e.g. `EXTRA="--input-mem
copy"`). **The clip must hold (N-1)·STEP + SECS seconds** (190 s for N=8 at the defaults): MOT17-09 and MOT17-02 are
under 20 s, so a camera on them ends at the end of the file (`end=eof`) and its figures cover less than SECS. The
processes start together, so their samples are due at nearly the same instants (spread only by container start-up);
`--skip-secs` makes their content differ, not their timing.

A camera kept up when `skipped` is 0 (or near it) and `latency_p95_ms` is under the 200 ms frame period at 5 fps.

## Several cameras in one process (`--cam`)

`npu_cams.sh` starts one process per camera, and each opens librknnrt. On the RK3566 (HA Green) and at times on the
RK3576 that fails ("invalid device fd", "can not find memory for freeing", a pool watchdog), and it is not the
product's shape anyway: Cairn has one engine, K contexts and many cameras. `--cam` runs that shape in one process:

```sh
region-probe --cam CLIP[:SKIP_SECS[:SRC_FPS]] [--cam ...] --model REGION.rknn [--full-model FULL.rknn] \
  --backend rknn2 --contexts K [--full-contexts F] --pace realtime --fps 5 --duration 120 --out DIR \
  [--phase spread|same] [--startup-stagger SECS] [the other run flags]
```

- Each `--cam` is a camera: its own thread, MPP decoder, motion detector, region selection, tracker and output
  file, run exactly as a one-input run (pacing, skips, `latency_ms`, the per-frame fields). `SKIP_SECS` (default 0)
  is its `--skip-secs`, `SRC_FPS` its clip's rate (default `--src-fps`). Files only (no live input); `--skip-secs`
  and `--tee` are refused with `--cam`. A clip given to several cameras is read into memory once.
- All cameras share ONE region pool (`--contexts`) and ONE full-frame pool (`--full-contexts`), one librknnrt.
- **Queueing:** each camera submits on its own lane of a pool; a free context takes the oldest pass of the next
  lane in turn that has one (round-robin between cameras, FIFO within a camera). One camera's burst of passes thus
  delays another camera's pass by about one pass per context, not the whole burst. One camera alone is plain FIFO,
  as before. Each pass's queue wait is `ms.wait` per frame (summed over its passes), `stage_ms.wait`, and
  `backends.*.per_pass.wait_ms`.
- **Phase:** in real time camera i's samples fall on `start + i/N x interval + k x interval` (`--phase spread`,
  the default), so cameras do not all come due together; `--phase same` puts every camera on the same instants
  (the worst case). The first sample waits for the camera's next grid instant; the rest follow the clip's
  timeline from there, with the usual skip rule.
- `--startup-stagger SECS` (default 0): camera i starts i x SECS after the pools are open.
- `--duration` ends every camera at the same instant, counted from the pools being open. A camera that fails
  stops the others (`end=stopped`); the summary is still written with `total.first_failure` {`camera`, `at_s`,
  `error`}, stderr says `first failure: cam I at T s: …` and the `total` line ends `first_failed_cam=I` (-1 if
  none); the exit status is 1.
- A sample's passes hold its decoded frame: it is released only after the last of them has blitted (or been
  cancelled, when the camera gives up on that sample after an error), so a queued pass never crops a released
  picture.

Output in `--out DIR`: `camI.jsonl` (I from 0, in `--cam` order; the one-input run's lines) and `summary.json`:
`{"total": …, "cameras": [one block per camera]}`. A camera's block is the one-input summary (with `realtime`)
plus `camera`, `start_s`, `phase_offset_ms`, without `backends` (the pools are the run's, in `total`); its CPU
figures (`cpu_s_*`, `cpu_cores_busy`, frame `cpu_ms`, `cpu_process_ms`) are **its own thread's** (decode feeding,
motion, selection, merge, tracker; `cpu_scope: "camera thread"`), its passes' CPU being `pass_cpu_ms`. `total`:
`cameras`, `cameras_ok`, `wall_s`, `frames_due` / `frames_processed` / `frames_skipped` summed, `latency_ms`
{`mean`,`p50`,`p95`,`max`} over every processed sample of every camera, `passes_per_s`, `pools.region` /
`pools.full` {`contexts`, `passes`, `passes_per_s`, `busy_share` = sum of pass run ms / (wall x contexts),
`occupied_share` = the same with the blit and the head decode}, `cpu_s_process` and `cpu_cores_busy` (the whole
process), `peak_rss_mib` (the process's peak RSS, the clips held in memory included), and `backends` (the pool
reports). stdout gets the same JSON.

stderr ends with one line per camera and a total:

```
result cam=I clip=NAME skip_s=S backend=… mode=… end=… frames_due=… … rpf100=… pps100=… cores100=… skipped_n=… due_n=… lat_p95_ms=… lat_max_ms=…
total cameras=N ok=N mode=… phase=… frames_due=… frames_processed=… frames_skipped=… passes_per_s=… region_passes_per_s=…
  full_passes_per_s=… latency_p50_ms=… latency_p95_ms=… latency_max_ms=… region_busy=… full_busy=… cores_busy=…
  peak_rss_mib=… wall_s=… pps100=… cores100=… skipped_n=… due_n=… lat_p50_ms=… lat_p95_ms=… lat_max_ms=…
  region_busy100=… full_busy100=… rss_mib=…
```

(the `total` line is one line; `cores_busy` in a `result cam=` line is that camera's thread). Status lines and
failures are prefixed `cam I:`.

### `cams1.sh`: cases of busy and quiet cameras in one process

Upload `cams1.sh` beside the binary and run `sh cams1.sh CASES`. Each line of CASES is one case:

```
# mode     fps nbusy nquiet region_model                                   full_model  contexts extra...
frigate    5   2     2      v9-s-clamp32-320_i8_normal_coco200.rknn        -           3
frigate    5   2     6      v9-s-clamp32-320_i8_normal_coco200.rknn        <v9-s 640>  3   --full-contexts 1
fullframe  5   0     4      <v9-t 640>                                     -           3
```

Model names are looked up in `$MODELS`, then `$ARTIFACTS` (or give an absolute path); `-` is no full model. For
each case it starts ONE container `cairn-rp-multi` (the `npu_cams.sh` devices and mounts; the binary through
`/lib/ld-linux-aarch64.so.1`, so no execute bit) with nbusy cameras on `$BUSY_CLIP` (camera i at (i-1)x3 s) and
nquiet on `$QUIET_CLIP` (camera i at (i-1)x30 s), `--pace realtime --duration $SECS` (120), waits (removing it if
still up 180 s past SECS), and prints a `CASE k …` line then the probe's `result cam=` and `total` lines (or
`CASE k FAILED (exit N):` and the last stderr lines; a bad line is `CASE k SKIPPED: why`), `BLOCK-DONE <time>
ok|refused|interrupted` last. It refuses to start while a container named like `cairn_rockchip`, `cairn-bench`,
`cairn-rp` or `cap-embed` runs (and skips a case if one has appeared), and removes only its own container. Raw
output: `$WORK/runs/multi-<time>/` (`cases.txt`, `caseK/{out.json,err.txt,summary.json,camI.jsonl}`).

Env, all required: `WORK` (`bin/region-probe` in it, `runs/` written), `BUSY_CLIP` `BUSY_SRC_FPS` `QUIET_CLIP`
`QUIET_SRC_FPS`, `MODELS`, `ARTIFACTS`, `LIB` (librknnrt), `IMG`. Optional: `SECS` (120), `PAUSE` (10, s between
cases), `EXTRA` (flags for every case), `BIN`, `OUT`, `DEVICES` (default `/dev/mpp_service /dev/rga /dev/dri/card1
/dev/dri/renderD129 /dev/dma_heap/system /dev/dma_heap/system-uncached`, each must exist). The busy clip must hold
(nbusy-1)x3 + SECS s and the quiet one (nquiet-1)x30 + SECS s, else a camera ends early (`end=eof`).
