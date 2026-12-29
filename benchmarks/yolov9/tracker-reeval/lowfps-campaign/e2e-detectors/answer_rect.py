#!/usr/bin/env python3
"""Follow-up answer: 640x384 vs 640x640 for v9-m / v9-s, separately for 16:9 and 4:3 sources.

Source groups (scores recombined exactly from TrackEval per-sequence detail, cagg):
  16:9  PP22 all 74 videos (68 x 1920x1080, 5 x 3840x2160, 1 x 1280x718) and the 6 MOT17
        1920x1080 sequences (MOT17-05 excluded);
  4:3   pp22c: every PP22 video cut to its centred 4:3 window (make_crop.py) and mot17c: the six
        16:9 MOT17 sequences cut the same way plus MOT17-05 (640x480, the only native 4:3 source);
        MOT17-05 alone is also listed.
Budgets (frames/s for the whole board, the detector pass and everything else included):
  measured on the board 11-30: v9-m 640 2 x 1.84 = 3.68, v9-s 640 2 x 4.0 = 8.0; 640x384 variants
  1.6x those until measured (5.89, 12.8); v9-t 640x384 from the earlier rule (34.4 x 0.8). Per
  camera = budget / cameras; operating point = highest evaluated rate <= per-camera x 1.05.
Head-to-heads: paired per-sequence bootstrap (cagg.paired; 2000 resamples, 95 % CI).

  python -I answer_rect.py [--budget v9-m-384=6.1,v9-s-384=13]   writes tables_rect.md
"""
from __future__ import annotations
import csv, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "combined"))
import numpy as np  # noqa: E402
import cagg  # noqa: E402
from track import FPS, RATES, WORK, run_name  # noqa: E402

FLOOR = "m0.25d0.1"
BUDGET = {"v9-m": 3.68, "v9-s": 8.0, "v9-m-384": 3.68 * 1.6, "v9-s-384": 8.0 * 1.6, "v9-t-384": 34.4 * 0.8}
RUNGS = ["v9-m", "v9-m-384", "v9-s", "v9-s-384", "v9-t-384"]
M17_169 = {f"MOT17-{n}-FRCNN" for n in ("02", "04", "09", "10", "11", "13")}
GROUPS = {  # name: (dataset, base ds for cagg, sequence subset or None, rungs it has)
    "16:9 PP22 (74)": ("pp22", "pp22", None),
    "16:9 MOT17 (6)": ("mot17", "mot17", M17_169),
    "4:3 PP22 crops (74)": ("pp22c", "pp22", None),
    "4:3 MOT17 crops + MOT17-05 (7)": ("mot17c", "mot17", None),
    "4:3 native MOT17-05 only (1)": ("mot17", "mot17", {"MOT17-05-FRCNN"}),
}
METRICS = ["HOTA", "DetA", "AssA", "IDF1", "IDSW"]


def det_path(rung, ds, lab, cell="F"):
    return WORK / "out" / run_name(rung, ds, lab, cell, FLOOR) / "detailed.csv"


def score(rung, ds, base, only, lab, cell="F"):
    p = det_path(rung, ds, lab, cell)
    if not p.exists():
        return None
    names, arr, _ = cagg.load(p)
    w = np.array([(only is None or s in only) for s in names], float)
    if base == "pp22":
        w *= np.array([s in cagg.PX74 for s in names], float)
    c = cagg.combine(arr, w)
    return {k: float(v) for k, v in c.items()}


def paired(base, pa, pb, only):
    if base == "pp22":
        only = cagg.PX74 if only is None else only & cagg.PX74
    return cagg.paired(base, pa, pb, only=only)


def op(ds, rung, cams):
    b = BUDGET[rung] / cams
    best = None
    for lab in RATES[ds]:
        if FPS[(ds, lab)] <= b * 1.05 and (best is None or FPS[(ds, lab)] > FPS[(ds, best)]):
            best = lab
    return best, b


def fmt_p(p):
    return f"{p['diff']:+.2f} [{p['lo']:+.2f}, {p['hi']:+.2f}] ({p['better']}/{p['worse']} of {p['n']})"


def main():
    for arg in sys.argv[1:]:
        if arg.startswith("--budget"):
            pass
    if "--budget" in sys.argv:
        for kv in sys.argv[sys.argv.index("--budget") + 1].split(","):
            k, v = kv.split("="); BUDGET[k] = float(v)
    out = ["# 640x384 vs 640x640 (v9-m, v9-s): tracker F, by source aspect", "",
           "Budgets (frames/s, whole board): " + ", ".join(f"{k} {v:.2f}" for k, v in BUDGET.items()) +
           ". 640x640 v9-m/v9-s measured on the board; 384 variants = 1.6x until measured; v9-t-384 earlier rule.", ""]
    # 1. same-rate head-to-heads: is 384 free?
    out += ["## Same frame rate: 640x384 minus 640x640 (F HOTA, paired bootstrap)", ""]
    for g, (ds, base, only) in GROUPS.items():
        rates = RATES[ds]
        out += [f"### {g}", "", "| rung | fps | 640 HOTA | 384 HOTA | 384 - 640 (95 % CI, better/worse) | 640 DetA | 384 DetA | 640 AssA | 384 AssA |",
                "|---|---|---|---|---|---|---|---|---|"]
        for big in ("v9-m", "v9-s"):
            small = big + "-384"
            for lab in rates:
                a, b = score(big, ds, base, only, lab), score(small, ds, base, only, lab)
                if not a or not b:
                    continue
                p = paired(base, det_path(big, ds, lab), det_path(small, ds, lab), only)
                out.append(f"| {big} | {FPS[(ds, lab)]} | {a['HOTA']:.2f} | {b['HOTA']:.2f} | {fmt_p(p)} | "
                           f"{a['DetA']:.2f} | {b['DetA']:.2f} | {a['AssA']:.2f} | {b['AssA']:.2f} |")
        out.append("")
    # 2. answer table per camera count
    out += ["## Answer: each variant at the rate its budget allows (F)", ""]
    for g, (ds, base, only) in GROUPS.items():
        out += [f"### {g}", ""]
        for cams in (1, 2, 3, 4):
            rows = []
            for rung in RUNGS:
                lab, b = op(ds, rung, cams)
                r = score(rung, ds, base, only, lab) if lab else None
                rows.append((rung, b, lab, r))
            ok = [x for x in rows if x[3]]
            if not ok:
                continue
            win = max(ok, key=lambda x: x[3]["HOTA"])
            out += [f"**{cams} camera{'s' if cams > 1 else ''}**", "",
                    "| rung | fps/cam budget | evaluated fps | F HOTA | AssA | IDF1 | IDSW | winner - this (95 % CI) |",
                    "|---|---|---|---|---|---|---|---|"]
            for rung, b, lab, r in rows:
                if not r:
                    out.append(f"| {rung} | {b:.2f} | {'not run' if lab else '< 0.5'} | | | | | |"); continue
                cmp_ = "" if rung == win[0] else fmt_p(paired(base, det_path(rung, ds, lab), det_path(win[0], ds, win[2]), only))
                star = "**" if rung == win[0] else ""
                out.append(f"| {star}{rung}{star} | {b:.2f} | {FPS[(ds, lab)]} | {r['HOTA']:.2f} | {r['AssA']:.2f} | "
                           f"{r['IDF1']:.2f} | {int(r['IDSW'])} | {cmp_} |")
            out.append("")
    # 3. the full F/K/spine grid for the four variants
    out += ["## Full grid (HOTA), spine / K / F", ""]
    for g, (ds, base, only) in GROUPS.items():
        out += [f"### {g}", "", "| rung | tracker | " + " | ".join(str(FPS[(ds, l)]) for l in RATES[ds]) + " |",
                "|---|---|" + "---|" * len(RATES[ds])]
        for rung in RUNGS:
            for cell in ("spine", "K", "F"):
                vals = [score(rung, ds, base, only, l, cell) for l in RATES[ds]]
                if any(vals):
                    out.append(f"| {rung} | {cell} | " + " | ".join(f"{v['HOTA']:.2f}" if v else "-" for v in vals) + " |")
        out.append("")
    (HERE / "tables_rect.md").write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
