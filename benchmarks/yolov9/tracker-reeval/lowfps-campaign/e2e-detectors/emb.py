#!/usr/bin/env python3
"""Experiment 2: OSNet-x0.25 descriptors (the real-calibrated INT8 export,
osnet_x0_25_256x128_int8_pct.onnx, 256x128 crops from the full-resolution
frame, the appearance workstream's cues.OSNet/crops) for every cached
detection of a rung with score >= EMB_MIN.

Output: WORK/emb/<rung>/<ds>/<seq>.npz: `line` (index into the det file's
lines) and `q` (int8 [N, 512], L2-normalised x 127 rounded: the wire format
the --emb sidecar carries). Atomic; existing files skipped.
"""
from __future__ import annotations
import argparse, os, sys, time
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "appearance"))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from cues import OSNet, crops  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from det import WORK, image_dir, load_image  # noqa: E402

EMB_MIN = 0.15
MODEL = "osnet_x0_25_256x128_int8_pct.onnx"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rung", required=True)
    ap.add_argument("--ds", required=True)
    ap.add_argument("--seqs", nargs="+", required=True)
    ap.add_argument("--threads", type=int, default=1)
    a = ap.parse_args()
    cv2.setNumThreads(1)
    net = OSNet(MODEL, (256, 128), threads=a.threads)
    for seq in a.seqs:
        src = WORK / "dets" / a.rung / a.ds / f"{seq}.txt"
        out = WORK / "emb" / a.rung / a.ds / f"{seq}.npz"
        if out.exists():
            print(f"{a.rung}/{a.ds}/{seq}: cached", flush=True); continue
        if not src.exists():
            print(f"{a.rung}/{a.ds}/{seq}: NO DETS", flush=True); continue
        t0 = time.time()
        rows = [l.split(",") for l in src.read_text().splitlines() if l.strip()]
        fr = np.array([int(r[0]) for r in rows], np.int64)
        box = np.array([[float(v) for v in r[2:6]] for r in rows], np.float64).reshape(-1, 4)
        sc = np.array([float(r[6]) for r in rows])
        want = np.nonzero(sc >= EMB_MIN)[0]
        lines, qs = [], []
        idir = image_dir(a.ds, seq)
        for f in np.unique(fr[want]):
            idx = want[fr[want] == f]
            img = load_image(a.ds, seq, idir / f"{f:06d}.jpg")
            v = net(crops(img, box[idx])).astype(np.float64)
            n = np.linalg.norm(v, axis=1)
            ok = n > 1e-6
            q = np.clip(np.rint(v[ok] / n[ok, None] * 127), -127, 127).astype(np.int8)
            lines.append(idx[ok]); qs.append(q)
        line = np.concatenate(lines) if lines else np.zeros(0, np.int64)
        q = np.concatenate(qs) if qs else np.zeros((0, 512), np.int8)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.stem + ".part.npz")
        np.savez(tmp, line=line, q=q)
        os.replace(tmp, out)
        print(f"{a.rung}/{a.ds}/{seq}: {len(line)} descriptors in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
