# YOLOv9 on HA Green and RK3576

This archive covers the November 30 to December 7, 2026 experiments. The two-camera result came from a detector running alongside a paced NPU embedding workload. The camera capacity and motion-region experiments used different workloads. The tables below link to the original records.

## Camera capacity at 2 fps

Each pipeline decoded the clip with MPP, scaled it with RGA and ran RKNN detection with three contexts. Each boundary test ran for 300 seconds. The numbers are camera counts observed twice.

| MIT YOLOv9 model | HA Green (RK3566) | Seeed reComputer (RK3576) |
|---|---:|---:|
| M 640×640 | 2 | 10 |
| S 640×640 | 6 | 25 |
| T 640×640 | 11 | 37 |
| T 640×384 | 15 | ≥40 |

Green required 552 observations per camera and zero replacements in both runs. The rectangular model had zero replacements through 18 cameras, but samplers fell short above 15. The preliminary RK3576 results required zero replacements and allowed short samplers. The sweep stopped at 40. These counts describe the tested clips and settings, and the different criteria limit direct comparisons.

* **Green** — [results](yolov9-mit-ladder/p5t1/table.md), [raw rows](yolov9-mit-ladder/p5t1/p5t1.jsonl), [first pass](yolov9-mit-ladder/p5t1/p5t1.sh), [follow-up](yolov9-mit-ladder/p5t1/p5t1b.sh). The drivers use the [capacity kit](tracker-reeval/lowfps-campaign/capacity/) including [cell.sh](tracker-reeval/lowfps-campaign/capacity/cell.sh), rk-cell.sh and [parse.py](tracker-reeval/lowfps-campaign/capacity/parse.py).
* **RK3576** — [results](yolov9-mit-ladder/rk3576-bench/results.md), [raw rows](yolov9-mit-ladder/rk3576-bench/out/walk.jsonl), [walk.sh](yolov9-mit-ladder/rk3576-bench/walk.sh), [cell.sh](yolov9-mit-ladder/rk3576-bench/cell.sh), [parse.py](yolov9-mit-ladder/rk3576-bench/parse.py) and [context sweep](yolov9-mit-ladder/rk3576-bench/out/sweep-out/).

## What “two cameras at 1.8 fps, about 0.19 cores” measured

Look up `v9m-2x2-npu5` in the [raw data](tracker-reeval/lowfps-campaign/capacity/out/results3.jsonl) or [comparison table](tracker-reeval/lowfps-campaign/capacity/out/table3.md). Green ran YOLOv9-M 640 at 1.842 fps per camera with 221 samples per camera and no replacements. Whole-machine CPU averaged 0.192 cores, detector CPU 0.098 cores and NPU utilization 80%. The detector-only row measured 0.166 machine cores and the five-input GPU embedding row measured 0.219.

The [embedder](tracker-reeval/lowfps-campaign/capacity/embed.py) used [librknnrt bindings](tracker-reeval/lowfps-campaign/capacity/npu_bench.py) and [OSNet x0.25 INT8](tracker-reeval/lowfps-campaign/board-kits/npu/models/). It submitted five synthetic inputs per event at 3.684 events/s and achieved 18.43 crops/s. The inputs were independent of live detections. The 0.192 figure excludes live crop preparation and cannot establish end-to-end tracking cost. See the separate [OpenCL crop kernel](tracker-reeval/lowfps-campaign/gpu/scripts/mnn_pace.cpp), [GPU driver](tracker-reeval/lowfps-campaign/gpu/scripts/pace_gpu_in.sh) and [measurements](tracker-reeval/lowfps-campaign/gpu/worklog.txt).

## Multi-camera region detection

The [board guide](tools/rknn-export/work/regionpipe/native/BOARD.md) covers both the RK1820 card and the built-in NPU. For RK3576 use the built-in NPU section, `--backend rknn2`, the [320 models](tools/rknn-export/work/rk3576-320/) and a matching square [640 model](tools/rknn-export/work/rk3576/). The rectangular model belongs to the capacity tests. The [launcher](tools/rknn-export/work/regionpipe/native/npu_cams.sh) and [AArch64 executable](tools/rknn-export/work/regionpipe/native/bin/region-probe) accompany the [pinned Rust source](https://github.com/bbangert/cairn-rockchip/tree/51656344a2b1c2ffcb118861148b9e94d67e63c5/native/region_probe).

The [RK3576 report](tools/rknn-export/work/rk3576-320/board/results.md) includes the 320 vs 640 sweep and earlier one-process-per-camera tests with startup failures. The [Green report](tools/rknn-export/work/regionpipe/green/results.md) used the December 7 single-process build with shared contexts. Distinguish steady-state misses from startup misses. The binary supports multiple streams, but its use in the December 24 discussion remains unconfirmed.

## Additional experiments and artifacts

| Question | Evidence |
|---|---|
| Did the Green run the model on two live streams? | [December 6 validation](yolov9-mit-ladder/board-p5t6.md) records both streams detecting on M in run 5. This separate, unpublished build used revision `d25da5f86d37d8d588ef7ab4d2402ef78e114d56`. It did not measure embedding costs. |
| How did mixed models and rectangular inputs behave? | [21 additional capacity results](tracker-reeval/lowfps-campaign/capacity/out/table4.md), [raw rows](tracker-reeval/lowfps-campaign/capacity/out/results4.jsonl) and [driver](tracker-reeval/lowfps-campaign/capacity/matrix4.sh). |
| How much did crop preparation cost? | [CPU, NPU and MNN measurements](tracker-reeval/lowfps-campaign/gpu/results/pace/) include idle and active runs. Check the prep and batch fields before comparing rows. |
| What was the accuracy tradeoff? | [Detector and tracker tables](tracker-reeval/lowfps-campaign/e2e-detectors/), [68 simulator evaluations](tools/rknn-export/work/mit/quant/sim/summary.tsv), [float baselines](tools/rknn-export/work/mit/baseline/) and [board checks](yolov9-mit-ladder/board-p4.md). Some tracking tables use estimated throughput. |
| Where are the six Green binaries? | [Square M/S/T](tools/rknn-export/work/mit/quant/builds/), [rectangular T](tools/rknn-export/work/mit/p4/rect/builds/) and [rectangular M/S](tools/mot-bench/data/work/lowfps/e2e-detectors/rect/builds/) match the capacity driver hashes. |
| What ran on the RK1820 card? | [Four model and weight pairs](tools/rknn-export/work/regionpipe/deploy/models/), [deployment notes](tools/rknn-export/work/regionpipe/deploy/README.md), [Python reference](tools/rknn-export/work/regionpipe/regionpipe/) and [comparisons](tools/rknn-export/work/regionpipe/model_cmp/). These require the card backend. |
| Where are individual runs? | [Green case summaries](tools/rknn-export/work/regionpipe/green/multi-20261207T060634Z/), [RK3576 camera timings](tools/rknn-export/work/rk3576-320/board/npucams/) and [mixed workloads](tools/rknn-export/work/rk3576-320/board/mix/). |

The public copies use sample aliases and omit access instructions, private clip identifiers and session paths. The 59,090 per-frame records retain relative timing, pass counts and workload flags. Object detections, tracks, boxes and motion maps are excluded. Some reports retain anonymized aggregate class metrics. The seed-area regression test uses synthetic coordinates.

Set `RKNN_EXPORT_DIR` to the Rockchip tools/rknn-export checkout for the conversion scripts. The archived experiments also reference external datasets, vendor libraries, and tracker helpers in sibling combined and appearance directories that are outside this archive.

## Reproduction requirements and gaps

* The recorded local image was `docker.io/library/cairn-rockchip-aarch64:7dd19c57ac7a0c4b3efc22013f14ea059620dff6` ([build revision](https://github.com/bbangert/cairn-rockchip/tree/7dd19c57ac7a0c4b3efc22013f14ea059620dff6), core v0.1.12). No published copy was located. The published `ghcr.io/bbangert/cairn-nvr-aarch64:0.1.12` supports [yolov9split](../../plugins/cairn-detect/README.md), but lacks the equivalent Rockchip setup. Rockchip tag 0.1.1 [pins core v0.1.11](https://github.com/bbangert/cairn-rockchip/blob/v0.1.1/CORE_REF).
* The private camera clip is excluded. From the repository root, pack your own video with `mix run tools/board-pipeline/pack_clip.exs input.mp4 tier1-sub.aus`. The original SHA-256 was `ba787b8332f6a7cd6bc9fac6e23c839df9110dac69c8e96faf0c9a39eec08916`. Region-probe takes Annex-B H.264 instead. Different footage can change throughput.
* These are archived board scripts. Review container names, mounts, device access and paths before running. Stage the appropriate kit under its CAP directory on a dedicated board, supply the runtime libraries and image, and set IMG for the boundary driver. The scripts expect board-specific artifacts and may stop benchmark containers. See the [RK3566 model release](https://github.com/bbangert/cairn-models/releases/tag/rk3566-yolov9-1) and [RK3576 model hashes](yolov9-mit-ladder/rk3576-bench/rungs.txt). Some original logs, calibration inputs and external build dependencies are outside this archive.
* From this directory run `sha256sum -c SHA256SUMS` to check the archived payload. The original board LAN address was removed from the RK3576 summary.

The 21 raw RK3576 context sweep files retain a non-JSON RGA version banner. To read their JSON events, use `grep -h '^{' yolov9-mit-ladder/rk3576-bench/out/sweep-out/*.jsonl | jq -c .`.
