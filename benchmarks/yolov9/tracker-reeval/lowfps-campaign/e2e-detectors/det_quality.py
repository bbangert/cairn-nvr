#!/usr/bin/env python3
"""Experiment 1 scoring: each rung's person detections on their own.

Per frame (every native MOT17 frame, every PP22 keyframe) detections with
score >= S are matched one-to-one to ground truth by IoU >= 0.5
(Hungarian on IoU). Targets: MOT17 class 1 (pedestrian), flag 1, visibility
>= 0.25; PP22 every gt box. Ignore set: MOT17 distractor classes (2, 7, 8, 12),
flag-0 rows, and pedestrians under 0.25 visibility; a detection matched to an
ignore box (after target matching) is neither TP nor FP.
Recall is binned by gt box height, precision by detection box height (native
pixels): <64, 64-128, >=128. Also AP50 (all heights) from the full 0.05 cache.

Writes det_quality.csv and det_quality.md beside this script.
"""
from __future__ import annotations
import csv, sys
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from det import DATA, RUNGS, WORK  # noqa: E402

MOT17 = ["MOT17-02", "MOT17-04", "MOT17-05", "MOT17-09", "MOT17-10", "MOT17-11", "MOT17-13"]
BINS = [("<64", 0, 64), ("64-128", 64, 128), (">=128", 128, 1e9), ("all", 0, 1e9)]
SCORES = [0.25, 0.5]


def pp22_seqs():
    return sorted(p.name for p in (DATA / "work/lowfps/appearance/pp22_frames").iterdir())


def load_gt(ds, seq):
    """-> {frame: (targets [N,4] xywh, ignore [M,4])}"""
    if ds.endswith("c"):  # 4:3 crops (make_crop.py), native rate
        b = "MOT17-train" if ds == "mot17c" else "PP22-test"
        name = f"{seq}-FRCNN" if ds == "mot17c" else seq
        g = np.loadtxt(WORK / "gt" / ds / "native" / b / name / "gt/gt.txt", delimiter=",")
    elif ds == "mot17":
        g = np.loadtxt(DATA / "mot17/train" / f"{seq}-FRCNN/gt/gt.txt", delimiter=",")
    else:
        g = np.loadtxt(DATA / "personpath22/trackeval/PP22-test" / seq / "gt/gt.txt", delimiter=",")
    g = g.reshape(-1, g.shape[-1]) if g.size else np.zeros((0, 9))
    if ds.startswith("mot17"):
        tgt = (g[:, 6] == 1) & (g[:, 7] == 1) & (g[:, 8] >= 0.25)
        ign = ~tgt & ((np.isin(g[:, 7], [2, 7, 8, 12])) | ((g[:, 7] == 1)))
    else:
        tgt = np.ones(len(g), bool); ign = np.zeros(len(g), bool)
    out = {}
    for f in np.unique(g[:, 0]).astype(int):
        m = g[:, 0] == f
        out[f] = (g[m & tgt, 2:6], g[m & ign, 2:6])
    return out


def load_dets(rung, ds, seq):
    p = WORK / "dets" / rung / ds / f"{seq}.txt"
    if not p.exists():
        return None
    d = np.loadtxt(p, delimiter=",", ndmin=2)
    return {f: d[d[:, 0] == f][:, [2, 3, 4, 5, 6]] for f in np.unique(d[:, 0]).astype(int)} if len(d) else {}


def iou(a, b):
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    ax2, ay2 = a[:, 0] + a[:, 2], a[:, 1] + a[:, 3]
    bx2, by2 = b[:, 0] + b[:, 2], b[:, 1] + b[:, 3]
    iw = np.clip(np.minimum(ax2[:, None], bx2) - np.maximum(a[:, 0, None], b[:, 0]), 0, None)
    ih = np.clip(np.minimum(ay2[:, None], by2) - np.maximum(a[:, 1, None], b[:, 1]), 0, None)
    inter = iw * ih
    return inter / (a[:, 2:4].prod(1)[:, None] + b[:, 2:4].prod(1) - inter)


def match(d, t, thr=0.5):
    m = iou(d, t)
    if m.size == 0:
        return np.zeros(len(d), bool), np.zeros(len(t), bool)
    r, c = linear_sum_assignment(-m)
    ok = m[r, c] >= thr
    dm = np.zeros(len(d), bool); tm = np.zeros(len(t), bool)
    dm[r[ok]] = True; tm[c[ok]] = True
    return dm, tm


def score_rung(rung, ds, seqs):
    acc = {s: {b[0]: [0, 0, 0, 0] for b in BINS} for s in SCORES}  # tp_gt, n_gt, tp_det, n_det(non-ignored)
    ap_rows = []  # (score, is_tp) for AP50
    n_gt_total = 0
    for seq in seqs:
        gt = load_gt(ds, seq)
        dets = load_dets(rung, ds, seq)
        if dets is None:
            return None
        for f, (t, ig) in gt.items():
            d = dets.get(f, np.zeros((0, 5)))
            n_gt_total += len(t)
            # AP pass: greedy by score over the whole cache
            order = np.argsort(-d[:, 4], kind="stable")
            dd = d[order]
            used = np.zeros(len(t), bool)
            mi = iou(dd[:, :4], t); mig = iou(dd[:, :4], ig)
            for k in range(len(dd)):
                cand = np.where(~used, mi[k], -1) if len(t) else np.zeros(0)
                if len(cand) and cand.max() >= 0.5:
                    used[cand.argmax()] = True; ap_rows.append((dd[k, 4], 1))
                elif len(ig) and mig[k].max() >= 0.5:
                    continue
                else:
                    ap_rows.append((dd[k, 4], 0))
            for s in SCORES:
                ds_ = d[d[:, 4] >= s][:, :4]
                dm, tm = match(ds_, t)
                rest = ds_[~dm]
                im, _ = match(rest, ig)
                fp_boxes = rest[~im]
                th = t[:, 3]
                for name, lo, hi in BINS:
                    inb = (th >= lo) & (th < hi)
                    a = acc[s][name]
                    a[0] += int(tm[inb].sum()); a[1] += int(inb.sum())
                    tpd = ds_[dm][:, 3]; fph = fp_boxes[:, 3]
                    a[2] += int(((tpd >= lo) & (tpd < hi)).sum())
                    a[3] += int(((tpd >= lo) & (tpd < hi)).sum() + ((fph >= lo) & (fph < hi)).sum())
    ap_rows.sort(key=lambda r: -r[0])
    tp = np.cumsum([r[1] for r in ap_rows]); fp = np.cumsum([1 - r[1] for r in ap_rows])
    rec = tp / max(1, n_gt_total); prec = tp / np.maximum(1, tp + fp)
    # VOC-style all-point interpolated AP
    mrec = np.concatenate([[0], rec, [rec[-1] if len(rec) else 0]]); mpre = np.concatenate([[1], prec, [0]])
    for i in range(len(mpre) - 2, -1, -1):
        mpre[i] = max(mpre[i], mpre[i + 1])
    ap = float(np.sum((mrec[1:] - mrec[:-1]) * mpre[1:]))
    rows = []
    for s in SCORES:
        for name, _, _ in BINS:
            a = acc[s][name]
            rows.append(dict(rung=rung, dataset=ds, score=s, height=name, gt=a[1],
                             recall=f"{100 * a[0] / max(1, a[1]):.1f}",
                             dets=a[3], precision=f"{100 * a[2] / max(1, a[3]):.1f}", ap50=f"{100 * ap:.1f}"))
    return rows


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--rungs", nargs="*", default=list(RUNGS))
    ap.add_argument("--datasets", nargs="*", default=["mot17", "pp22"])
    ap.add_argument("--mot17-seqs", nargs="*", default=MOT17)
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    rows = []
    for ds in a.datasets:
        seqs = a.mot17_seqs if ds.startswith("mot17") else pp22_seqs()
        for rung in a.rungs:
            r = score_rung(rung, ds, seqs)
            if r is None:
                print("missing", rung, ds); continue
            rows += r
            print(rung, ds, "done", flush=True)
    keys = list(rows[0])
    with open(HERE / f"det_quality{a.tag}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, keys); w.writeheader(); w.writerows(rows)
    md = ["# Detector quality per rung (person, IoU >= 0.5)", "",
          "Recall by gt height / precision by detection height (native pixels). AP50 over all heights from the 0.05 cache.", ""]
    for ds in a.datasets:
        for s in SCORES:
            md += [f"## {ds}, score >= {s}", "",
                   "| rung | AP50 | R <64 | R 64-128 | R >=128 | R all | P <64 | P 64-128 | P >=128 | P all |",
                   "|---|---|---|---|---|---|---|---|---|---|"]
            for rung in a.rungs:
                rr = {r["height"]: r for r in rows if r["rung"] == rung and r["dataset"] == ds and r["score"] == s}
                if not rr:
                    continue
                md.append(f"| {rung} | {rr['all']['ap50']} | " + " | ".join(rr[b[0]]["recall"] for b in BINS) + " | "
                          + " | ".join(rr[b[0]]["precision"] for b in BINS) + " |")
            gtc = {r["height"]: r["gt"] for r in rows if r["dataset"] == ds and r["score"] == s}
            md += ["", "gt boxes per bin: " + ", ".join(f"{b[0]} {gtc.get(b[0], 0)}" for b in BINS), ""]
    (HERE / f"det_quality{a.tag}.md").write_text("\n".join(md) + "\n")


if __name__ == "__main__":
    main()
