#!/usr/bin/env python3
"""Experiment 5: reliability, per ground-truth person rather than per box.

On the evaluated frame axis (the rate's gt tree), every frame: gt targets
(MOT17: flag 1, class 1, any visibility, as TrackEval scores them; PP22: all)
matched one-to-one to predicted boxes by Hungarian on IoU, IoU >= 0.5. For each
gt track g with L frames on that axis:
  * id switches: changes of matched predicted id between consecutive matched
    frames of g (gaps ignored, as CLEAR IDSW);
  * covered: matched frames / L;
  * one-id share: frames matched to g's single most frequent predicted id / L;
  * KEPT (the headline): one-id share >= 0.8, i.e. ONE predicted identity is on
    the person for at least 80 % of the frames the person is in view at that
    rate (missed frames count against it);
  * id purity: one-id share / covered (identity consistency where tracked).
Height bin = median gt box height of g in native pixels (<64, 64-128, >=128).
Per minute = per minute of video (native duration).
Sparse: native-timeline 10 s windows (windows.py's cut and class rule: mean gt
people per native frame in [0.5, 3]); gt tracks are cut to the window and scored as
above (KEPT within the window).

  python -I rel.py RUN...   (RUN = a track.py run name; writes rel/<run>.json)
  python -I rel.py --table FLOOR   (rel.md / rel.csv over all rel/*.json of that floor)
"""
from __future__ import annotations
import csv, json, sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from track import FPS, WORK, gt_seq_dir, info, seqs  # noqa: E402

BINS = [("<64", 0, 64), ("64-128", 64, 128), (">=128", 128, 1e9)]
REL = WORK / "rel"


def iou(a, b):
    ax2, ay2 = a[:, 0] + a[:, 2], a[:, 1] + a[:, 3]
    bx2, by2 = b[:, 0] + b[:, 2], b[:, 1] + b[:, 3]
    iw = np.clip(np.minimum(ax2[:, None], bx2) - np.maximum(a[:, 0, None], b[:, 0]), 0, None)
    ih = np.clip(np.minimum(ay2[:, None], by2) - np.maximum(a[:, 1, None], b[:, 1]), 0, None)
    inter = iw * ih
    return inter / (a[:, 2:4].prod(1)[:, None] + b[:, 2:4].prod(1) - inter)


def load(path, gt, ds):
    if not path.exists() or path.stat().st_size == 0:
        return np.zeros((0, 6))
    d = np.loadtxt(path, delimiter=",", ndmin=2)
    if gt and ds.startswith("mot17"):
        d = d[(d[:, 6] == 1) & (d[:, 7] == 1)]
    return d[:, :6]


def assign(g, p):
    """-> {(frame, gt id): pred id}"""
    out = {}
    pf = defaultdict(list)
    for r in p:
        pf[int(r[0])].append(r)
    gf = defaultdict(list)
    for r in g:
        gf[int(r[0])].append(r)
    for f, gr in gf.items():
        pr = pf.get(f)
        if not pr:
            continue
        gr, pr = np.array(gr), np.array(pr)
        m = iou(gr[:, 2:6], pr[:, 2:6])
        r_, c_ = linear_sum_assignment(-m)
        for i, j in zip(r_, c_):
            if m[i, j] >= 0.5:
                out[(f, int(gr[i, 1]))] = int(pr[j, 1])
    return out


def track_stats(g, amap, frames=None):
    """per gt track: dict(L, cov, share, sw, h)"""
    res = []
    for gid in np.unique(g[:, 1]).astype(int):
        rows = g[g[:, 1] == gid]
        if frames is not None:
            rows = rows[np.isin(rows[:, 0], frames)]
        if not len(rows):
            continue
        rows = rows[np.argsort(rows[:, 0])]
        ids = [amap.get((int(f), gid)) for f in rows[:, 0]]
        m = [i for i in ids if i is not None]
        sw = sum(1 for a, b in zip(m, m[1:]) if a != b)
        share = (max(np.unique(m, return_counts=True)[1]) / len(rows)) if m else 0.0
        res.append(dict(L=len(rows), cov=len(m) / len(rows), share=float(share), sw=sw,
                        h=float(np.median(rows[:, 5]))))
    return res


def rel_run(run):
    out = REL / f"{run}.json"
    if out.exists():
        return json.loads(out.read_text())
    ds = next(d for d in ("mot17c", "pp22c", "mot17", "pp22") if f"-{d}-" in run)
    rung, rest = run.split(f"-{ds}-")
    label = rest.split("-")[0]
    preds = WORK / "preds" / run
    allt, sparse, minutes, sparse_min, nwin = [], [], 0.0, 0.0, 0
    for name in seqs(ds):
        gd = gt_seq_dir(ds, label, name)
        g = load(gd / "gt/gt.txt", True, ds)
        p = load(preds / f"{name}.txt", False, ds)
        fps, n = info(gd / "seqinfo.ini")
        nat_fps, nat_len = info(gt_seq_dir(ds, "native", name) / "seqinfo.ini")
        minutes += nat_len / nat_fps / 60
        amap = assign(g, p)
        for t in track_stats(g, amap):
            t["seq"] = name; allt.append(t)
        # sparse windows: 10 s on the native timeline -> frames on this axis
        step = int(round(nat_fps / fps))
        W = int(round(10 * nat_fps))
        # people per NATIVE frame (windows.py's rule: mean over the window's native frames, sparse 0.5-3)
        gn = load(gt_seq_dir(ds, "native", name) / "gt/gt.txt", True, ds)
        cnt = defaultdict(int)
        for f in gn[:, 0].astype(int):
            cnt[f] += 1
        for w0 in range(1, nat_len + 1, W):
            nfs = list(range(w0, min(w0 + W, nat_len + 1)))
            mean = sum(cnt.get(nf, 0) for nf in nfs) / len(nfs)
            fr = [((nf - 1) // step) + 1 for nf in nfs if (nf - 1) % step == 0]
            if not fr or not (0.5 <= mean <= 3.0):
                continue
            nwin += 1
            sparse_min += len(nfs) / nat_fps / 60
            for t in track_stats(g, amap, np.array(fr)):
                t["seq"] = name; sparse.append(t)
    res = dict(run=run, ds=ds, label=label, minutes=minutes, sparse_minutes=sparse_min, sparse_windows=nwin,
               tracks=allt, sparse=sparse)
    REL.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res))
    return res


def summarize(tracks, minutes):
    if not tracks:
        return dict(n=0)
    sw = sum(t["sw"] for t in tracks)
    kept = np.mean([t["share"] >= 0.8 for t in tracks])
    cov = np.mean([t["cov"] >= 0.8 for t in tracks])
    pur = [t["share"] / t["cov"] for t in tracks if t["cov"] > 0]
    return dict(n=len(tracks), idsw=sw, idsw_per_min=sw / max(minutes, 1e-9), idsw_per_person=sw / len(tracks),
                kept80=100 * kept, covered80=100 * cov, purity=100 * float(np.mean(pur)) if pur else 0.0,
                kept_given_cov=100 * kept / cov if cov else 0.0,
                zero_sw=100 * float(np.mean([t["sw"] == 0 for t in tracks])))


def table(floor, runs_filter=None):
    rows = []
    for p in sorted(REL.glob(f"*-{floor}.json")):
        r = json.loads(p.read_text())
        run = r["run"]
        if runs_filter and not any(s in run for s in runs_filter):
            continue
        cell = run[:-len(floor) - 1].rsplit("-", 1)[1]
        rung = run.split(f"-{r['ds']}-")[0]
        base = dict(rung=rung, dataset=r["ds"], rate=r["label"], fps=FPS[(r["ds"], r["label"])], cell=cell, floor=floor)
        for scope, tr, mins in (("all", r["tracks"], r["minutes"]), ("sparse", r["sparse"], r["sparse_minutes"])):
            for hb, lo, hi in [("all", 0, 1e9)] + BINS:
                t = [x for x in tr if lo <= x["h"] < hi]
                s = summarize(t, mins)
                rows.append(dict(**base, scope=scope, height=hb, minutes=f"{mins:.1f}",
                                 windows=r["sparse_windows"] if scope == "sparse" else "",
                                 **{k: (f"{v:.2f}" if isinstance(v, float) else v) for k, v in s.items()}))
    keys = ["rung", "dataset", "rate", "fps", "cell", "floor", "scope", "height", "minutes", "windows", "n", "idsw",
            "idsw_per_min", "idsw_per_person", "kept80", "covered80", "kept_given_cov", "purity", "zero_sw"]
    with open(HERE / "rel.csv", "w", newline="") as f:
        w = csv.DictWriter(f, keys, extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    return rows


if __name__ == "__main__":
    if sys.argv[1] == "--table":
        table(sys.argv[2])
    else:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(4) as ex:
            for r in ex.map(rel_run, sys.argv[1:]):
                print("rel", r["run"], flush=True)
