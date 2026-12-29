"""Person recall at IoU 0.5 by ground-truth height for a run on a MOTChallenge sequence (host-side check).

  python -m regionpipe.evalmot FRAMES.jsonl GT.txt [--W 1920 --H 1080] [--min-score 0.5] [--what detections|tracked]

GT handling and buckets as work/regions/score_regions.py: valid = class 1, flag 1, visibility >= 0.25, clipped to
the frame; greedy matching at IoU >= 0.5 in detection order. `detections` scores the merged per-frame detections
(Frigate's output, incl. seeded stationary boxes); `tracked` scores the tracked objects present on the frame.
FP/frame = person boxes matching no valid GT box and no don't-care box (IoU < 0.5).
"""
import argparse
import csv
import json
from collections import defaultdict

import numpy as np

BUCKETS = [(0, 32, "<32"), (32, 64, "32-64"), (64, 128, "64-128"), (128, 256, "128-256"), (256, 1e9, ">=256")]


def load_gt(path, W, H):
    g = defaultdict(lambda: ([], []))
    with open(path) as f:
        for row in csv.reader(f):
            fr, x, y, w, h = int(row[0]), *map(float, row[2:6])
            flag, cls, vis = int(row[6]), int(row[7]), float(row[8])
            box = [max(x, 0), max(y, 0), min(x + w, W), min(y + h, H)]
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            if cls == 1 and flag == 1 and vis >= 0.25:
                g[fr][0].append(box)
            elif cls in (1, 2, 7, 8, 12):
                g[fr][1].append(box)
    return g


def iou_matrix(a, b):
    a, b = np.asarray(a, float).reshape(-1, 4), np.asarray(b, float).reshape(-1, 4)
    lt = np.maximum(a[:, None, :2], b[None, :, :2])
    rb = np.minimum(a[:, None, 2:], b[None, :, 2:])
    inter = np.clip(rb - lt, 0, None).prod(-1)
    ar = lambda r: (r[:, 2] - r[:, 0]) * (r[:, 3] - r[:, 1])  # noqa: E731
    union = ar(a)[:, None] + ar(b)[None, :] - inter
    return np.where(union > 0, inter / np.maximum(union, 1e-9), 0.0)


def greedy_match(dets, gts, thr=0.5):
    gm, dm = np.zeros(len(gts), bool), np.zeros(len(dets), bool)
    if len(dets) and len(gts):
        m = iou_matrix(dets, gts)
        for i in range(len(dets)):
            cand = np.where(gm, -1, m[i])
            j = int(cand.argmax())
            if cand[j] >= thr:
                gm[j], dm[i] = True, True
    return gm, dm


def score(path, gt_path, W=1920, H=1080, min_score=0.5, what="detections"):
    gt = load_gt(gt_path, W, H)
    n, tp = defaultdict(int), defaultdict(int)
    fp, frames = 0, 0
    with open(path) as f:
        for line in f:
            r = json.loads(line)
            valid, dc = gt[r["src_frame"]]
            if what == "detections":
                d = [x[:4] for x in sorted(r["detections"], key=lambda x: -x[4]) if x[5] == 0 and x[4] >= min_score]
            else:
                d = [o["box"] for o in sorted(r["tracked"], key=lambda o: -o["score"])
                     if o["present"] and o["cls"] == 0 and o["score"] >= min_score]
            d = np.asarray(d, float).reshape(-1, 4)
            valid = np.asarray(valid, float).reshape(-1, 4)
            gm, dm = greedy_match(d, valid)
            un = d[~dm]
            if len(un) and len(dc):
                un = un[iou_matrix(un, dc).max(1) < 0.5]
            fp += len(un)
            frames += 1
            for h, m in zip(valid[:, 3] - valid[:, 1], gm):
                b = next(nm for lo, hi, nm in BUCKETS if lo <= h < hi)
                n[b] += 1
                tp[b] += int(m)
    out = {b: {"gt": n[b], "recall": round(100 * tp[b] / n[b], 1) if n[b] else None} for _, _, b in BUCKETS}
    tot = sum(n.values())
    out["all"] = {"gt": tot, "recall": round(100 * sum(tp.values()) / max(tot, 1), 1)}
    out["fp_per_frame"] = round(fp / max(frames, 1), 2)
    out["frames"] = frames
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("frames")
    ap.add_argument("gt")
    ap.add_argument("--W", type=int, default=1920)
    ap.add_argument("--H", type=int, default=1080)
    ap.add_argument("--min-score", type=float, default=0.5)
    ap.add_argument("--what", choices=("detections", "tracked"), default="detections")
    a = ap.parse_args()
    print(json.dumps(score(a.frames, a.gt, a.W, a.H, a.min_score, a.what)))


if __name__ == "__main__":
    main()
