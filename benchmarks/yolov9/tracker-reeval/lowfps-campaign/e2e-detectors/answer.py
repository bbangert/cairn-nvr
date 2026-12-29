#!/usr/bin/env python3
"""Experiment 4: the per-camera-count answer table, plus the tracking-matrix
tables, from matrix.csv.

Budget rule (inferred from the board capacity numbers handed to this
workstream, not measured here): per-camera fps = passes/s x 0.8 / cameras
(20 % of the NPU left to the embedder). The operating point is the highest
evaluated rate <= budget x 1.05 (5 % rounding slack); budgets above the top
evaluated rate (MOT17 10 fps, PP22 5 fps) are capped there and marked `cap`.

Head-to-heads: paired per-sequence bootstrap (combined/cagg.paired, 2000
resamples, 95 % CI) of HOTA, winner vs each other rung at its own operating point.

  python -I answer.py FLOOR [--split held]
"""
from __future__ import annotations
import csv, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "combined"))
import cagg  # noqa: E402
from track import FPS, RATES, WORK, run_name  # noqa: E402

PPS = {"v9-m": 5.0, "v9-s": 11.2, "yolox-s": 14.0, "v9-t": 20.9, "v9-t-384": 34.4, "yolox-tiny": 46.0}
RUNGS = list(PPS)
METRICS = ["HOTA", "DetA", "AssA", "IDF1", "IDSW", "MOTA"]


def load(floor):
    m = {}
    for r in csv.DictReader(open(HERE / "matrix.csv")):
        if r["floor"] == floor:
            m[(r["rung"], r["dataset"], r["rate"], r["cell"], r["split"])] = r
    return m


def op_point(ds, rung, cams, share=0.8):
    b = PPS[rung] * share / cams
    best = None
    for lab in RATES[ds]:
        f = FPS[(ds, lab)]
        if f <= b * 1.05 and (best is None or f > FPS[(ds, best)]):
            best = lab
    top = max(RATES[ds], key=lambda l: FPS[(ds, l)])
    return best, b, (best == top and b > FPS[(ds, top)] * 1.05)


def matrix_md(m, floor, split):
    out = [f"# Tracking matrix (floor {floor}, split {split})", "",
           "HOTA / DetA / AssA / IDF1 / IDSW / MOTA per rung x rate x tracker. "
           "spine = shipped; K = K_H0.3_0.2 (motion only); F = KHs2_B + INT8 OSNet sidecar.", ""]
    for ds in ("mot17", "pp22"):
        out += [f"## {ds}", "", "| rung | fps | tracker | " + " | ".join(METRICS) + " |",
                "|---|---|---|" + "---|" * len(METRICS)]
        for rung in RUNGS:
            for lab in RATES[ds]:
                for cell in ("spine", "K", "F"):
                    r = m.get((rung, ds, lab, cell, split))
                    if r:
                        out.append(f"| {rung} | {FPS[(ds, lab)]} | {cell} | " + " | ".join(r[k] for k in METRICS) + " |")
        out.append("")
    return out


def answer_md(m, floor, split, share=0.8):
    tag = "" if share == 0.8 else f" (embedder off the NPU: share {share})"
    out = [f"# Answer table{tag}: F at the rate the board gives each rung (floor {floor}, split {split})", ""]
    for ds in ("pp22", "mot17"):
        out += [f"## {ds}", ""]
        for cams in (1, 2, 3, 4, 6, 8):
            rows = []
            for rung in RUNGS:
                lab, b, capped = op_point(ds, rung, cams, share)
                if lab is None:
                    rows.append((rung, b, None, None, None)); continue
                r = m.get((rung, ds, lab, "F", split))
                rows.append((rung, b, lab, capped, r))
            ok = [x for x in rows if x[4]]
            if not ok:
                continue
            win = max(ok, key=lambda x: float(x[4]["HOTA"]))
            out += [f"### {cams} camera{'s' if cams > 1 else ''}", "",
                    "| rung | budget fps/cam | evaluated fps | F HOTA | AssA | IDF1 | IDSW | winner - this (95 % CI, better/worse seqs) |",
                    "|---|---|---|---|---|---|---|---|"]
            for rung, b, lab, capped, r in rows:
                if r is None:
                    out.append(f"| {rung} | {b:.2f} | below 1 fps / not run | | | | | |"); continue
                cmp_ = ""
                if rung != win[0]:
                    pa = WORK / "out" / run_name(rung, ds, lab, "F", floor) / "detailed.csv"
                    pb = WORK / "out" / run_name(win[0], ds, win[2], "F", floor) / "detailed.csv"
                    p = cagg.paired(ds, pa, pb, which=split if split in ("tune", "held") else "all")
                    cmp_ = f"{p['diff']:+.2f} [{p['lo']:+.2f}, {p['hi']:+.2f}] ({p['better']}/{p['worse']} of {p['n']})"
                mark = " (cap)" if capped else ""
                star = "**" if rung == win[0] else ""
                out.append(f"| {star}{rung}{star} | {b:.2f} | {FPS[(ds, lab)]}{mark} | {r['HOTA']} | {r['AssA']} | {r['IDF1']} | {r['IDSW']} | {cmp_} |")
            out.append("")
    return out


def main():
    floor = sys.argv[1]
    split = sys.argv[3] if len(sys.argv) > 3 and sys.argv[2] == "--split" else "all"
    m = load(floor)
    (HERE / f"tables_matrix_{floor}_{split}.md").write_text("\n".join(matrix_md(m, floor, split)) + "\n")
    txt = answer_md(m, floor, split) + [""] + answer_md(m, floor, split, share=1.0)
    (HERE / f"tables_answer_{floor}_{split}.md").write_text("\n".join(txt) + "\n")


if __name__ == "__main__":
    main()
