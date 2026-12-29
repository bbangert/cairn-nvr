"""Run the pipeline on a video file (or a directory of numbered images) and write one JSON line per frame.

  python -m regionpipe.run SOURCE --model REGION_MODEL [--full-model FULL_MODEL] [--mode frigate|hybrid|fullframe]
         [--startup full|tiles|none] [--cap 12] [--fps 5] [--pace max|realtime] [--out frames.jsonl]

REGION_MODEL / FULL_MODEL: `*_cut.onnx` (OnnxBackend, host) or `*.rknn` with its `.weight` next to it
(CardBackend, RK1820). The summary is printed at the end and written to OUT.summary.json.
"""
import argparse
import json
import os
import sys
import time

import numpy as np

from . import detector as dt
from .frames import open_source
from .pipeline import COCO_TRACKED, KINDS, MODES, Pipeline
from .startup import MODES as STARTUP_MODES

STAGES = ("decode", "motion", "select", "crop", "detect", "track")


def make_backend(path, args, contexts, masks):
    if path.endswith(".onnx"):
        return dt.OnnxBackend(path, threads=args.threads)
    if path.endswith(".rknn"):
        return dt.CardBackend(path, contexts=contexts, masks=masks, processes=args.card_processes,
                              verbose=args.card_verbose)
    raise SystemExit(f"unknown model type: {path} (want *_cut.onnx or *.rknn)")


def parse_masks(s):
    return [int(v, 16) for v in s.split(",")] if s else None


def pct(v, q):
    return round(float(np.percentile(v, q)), 3) if len(v) else None


def summarize(recs, wall, cpu, args, backends):
    n = len(recs)
    rp = np.array([r["n_region_passes"] for r in recs])
    fp = np.array([r["n_full_passes"] for r in recs])
    out = {
        "source": os.path.basename(args.source.rstrip("/")), "mode": args.mode, "startup": args.startup, "cap": args.cap,
        "frames": n, "wall_s": round(wall, 2), "fps_achieved": round(n / wall, 2) if wall else None,
        "regions_per_frame_mean": round(float(rp.mean()), 3) if n else None, "regions_per_frame_p95": pct(rp, 95),
        "zero_region_frames_share": round(float((rp == 0).mean()), 3) if n else None,
        "zero_pass_frames_share": round(float(((rp + fp) == 0).mean()), 3) if n else None,
        "region_passes_per_frame": round(float(rp.mean()), 3) if n else None,
        "full_passes_per_frame": round(float(fp.mean()), 3) if n else None,
        "passes_per_frame": round(float((rp + fp).mean()), 3) if n else None,
        "overflow_frames": int(sum(r["overflow"] for r in recs)),
        "kinds_per_frame": {k: round(sum(r["regions"][k] for r in recs) / max(n, 1), 3) for k in KINDS},
        "stage_ms": {s: {"mean": round(float(np.mean([r["ms"][s] for r in recs])), 3), "p95": pct([r["ms"][s] for r in recs], 95)}
                     for s in STAGES} if n else {},
        "cpu_s_process": round(cpu[0], 2), "cpu_s_children": round(cpu[1], 2),
        "backends": {name: b.stats() for name, b in backends.items()},
    }
    tot = [sum(r["ms"][s] for s in STAGES) for r in recs]
    out["frame_ms"] = {"mean": round(float(np.mean(tot)), 3), "p95": pct(tot, 95)} if n else {}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source")
    ap.add_argument("--model", required=True, help="region model (320): *_cut.onnx or *.rknn")
    ap.add_argument("--full-model", help="full-frame model (640) for fullframe/hybrid/start-up/overflow passes")
    ap.add_argument("--mode", choices=MODES, default="frigate")
    ap.add_argument("--startup", choices=STARTUP_MODES, default="full")
    ap.add_argument("--cap", type=int, default=12, help="max regions per frame; more -> one full-frame pass")
    ap.add_argument("--fps", type=float, default=5.0, help="processed frames per second of the source timeline")
    ap.add_argument("--pace", choices=("max", "realtime"), default="max")
    ap.add_argument("--max-frames", type=int, default=0)
    ap.add_argument("--labels", default=",".join(COCO_TRACKED.values()),
                    help="tracked labels (person,car,cat,dog or COCO ids)")
    ap.add_argument("--min-score", type=float, default=0.5)
    ap.add_argument("--tracker", choices=("simple", "norfair"), default="simple",
                    help="norfair: Frigate's NorfairTracker on the norfair library (as region-probe tracks)")
    ap.add_argument("--threshold", type=float, default=0.7, help="median score that makes a track a true positive")
    ap.add_argument("--cold-motion", action="store_true", help="motion detector starts uncalibrated (fresh Frigate)")
    ap.add_argument("--out", help="per-frame JSON lines (default: none)")
    ap.add_argument("--threads", type=int, default=12, help="onnxruntime threads (host)")
    ap.add_argument("--contexts", type=int, default=8, help="card contexts for the region model")
    ap.add_argument("--masks", help="card core masks for the region model, e.g. 0x01,0x02 (overrides --contexts)")
    ap.add_argument("--full-contexts", type=int, default=2, help="card contexts for the full-frame model")
    ap.add_argument("--full-masks", default="0x40,0x80", help="card core masks for the full-frame model")
    ap.add_argument("--card-processes", action="store_true", help="one process per card context instead of threads")
    ap.add_argument("--card-verbose", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)

    names = {v: k for k, v in COCO_TRACKED.items()}
    labels = [int(x) if x.isdigit() else names[x] for x in a.labels.split(",") if x]
    cpu0 = time.process_time()
    rb = make_backend(a.model, a, a.contexts, parse_masks(a.masks))
    fb = make_backend(a.full_model, a, a.full_contexts, parse_masks(a.full_masks)) if a.full_model else None
    backends = {"region": rb} | ({"full": fb} if fb else {})
    out = open(a.out + ".tmp", "w") if a.out else None
    recs, pl = [], None
    t_start = time.perf_counter()
    try:
        for k, src_i, t_s, bgr, dec_ms in open_source(a.source, a.fps, a.max_frames):
            if a.pace == "realtime":
                lag = t_s - (time.perf_counter() - t_start)
                if lag > 0:
                    time.sleep(lag)
            if pl is None:
                pl = Pipeline(bgr.shape[:2], rb, fb, a.mode, a.startup, a.cap, labels, a.min_score,
                              warm_motion=not a.cold_motion, threshold=a.threshold, tracker=a.tracker)
            rec = pl.step(bgr, t_s)
            rec["src_frame"] = src_i
            rec["ms"]["decode"] = round(dec_ms, 3)
            recs.append({k_: rec[k_] for k_ in ("n_region_passes", "n_full_passes", "overflow", "regions", "ms")})
            if out:
                out.write(json.dumps(rec, separators=(",", ":")) + "\n")
            if not a.quiet and k % 25 == 0:
                print(f"frame {k}: {rec['n_region_passes']} regions + {rec['n_full_passes']} full, "
                      f"{len(rec['detections'])} dets, {sum(o['present'] for o in rec['tracked'])} objects, "
                      f"{sum(rec['ms'].values()):.0f} ms", flush=True)
    finally:
        wall = time.perf_counter() - t_start
        for b in backends.values():
            b.close()
        cpu = (time.process_time() - cpu0, dt.process_cpu_children())
        if out:
            out.close()
            os.replace(a.out + ".tmp", a.out)
    s = summarize(recs, wall, cpu, a, backends)
    print(json.dumps(s, indent=1))
    if a.out:
        with open(a.out + ".summary.json", "w") as f:
            json.dump(s, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
