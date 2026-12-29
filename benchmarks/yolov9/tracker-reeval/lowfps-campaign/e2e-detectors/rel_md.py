#!/usr/bin/env python3
"""tables_reliability.md from rel.csv (rel.py --table). Definitions are rel.py's docstring."""
from __future__ import annotations
import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNGS = ["v9-m", "v9-s", "yolox-s", "v9-t", "v9-t-384", "yolox-tiny"]
rows = list(csv.DictReader(open(HERE / "rel.csv")))
idx = {(r["rung"], r["dataset"], r["rate"], r["cell"], r["scope"], r["height"]): r for r in rows}
RATES = {"pp22": [("native", "5"), ("t3", "2.5"), ("t2", "1.67"), ("t1", "1"), ("t05", "0.5")],
         "mot17": [("native", "30"), ("t10", "10"), ("t5", "5"), ("t3", "3"), ("t2", "2"), ("t1", "1"), ("t05", "0.5")]}
# operating points (embedder on the NPU, 0.8 share): {cams: {rung: rate label}} per dataset
OPS = {"pp22": {1: dict(zip(RUNGS, ["t3", "native", "native", "native", "native", "native"])),
                2: dict(zip(RUNGS, ["t2", "t3", "native", "native", "native", "native"])),
                4: dict(zip(RUNGS, ["t1", "t2", "t3", "t3", "native", "native"]))},
       "mot17": {1: dict(zip(RUNGS, ["t3", "t5", "t10", "t10", "t10", "t10"])),
                 2: dict(zip(RUNGS, ["t2", "t3", "t5", "t5", "t10", "t10"])),
                 4: dict(zip(RUNGS, ["t1", "t2", "t2", "t3", "t5", "t5"]))}}
FPS = {ds: dict(v) for ds, v in RATES.items()}
COLS = ["n", "idsw", "idsw_per_min", "idsw_per_person", "kept80", "covered80", "kept_given_cov", "purity", "zero_sw"]
HEAD = "| n gt tracks | IDSW | IDSW/min | IDSW/person | KEPT80 % | covered80 % | KEPT80 given covered80 % | id purity % | no-switch % |"

out = ["# Reliability (per ground-truth person)", "",
       "Definitions (rel.py): frames are the evaluated rate's frames; gt-to-prediction matching per frame, "
       "Hungarian, IoU >= 0.5. KEPT80 = share of gt tracks for which ONE predicted id covers >= 80 % of the "
       "track's frames (missed frames count against it). covered80 = share of gt tracks detected-and-tracked "
       "(any id) on >= 80 % of their frames; KEPT80 given covered80 = KEPT80 / covered80, identity holding when the detector does. id purity = frames on the dominant id / tracked frames (mean over "
       "tracks). no-switch = share of gt tracks with zero id switches. IDSW/min per minute of video; "
       "IDSW/person = switches / gt tracks. Height = gt track median box height, native px. "
       "Sparse = 10 s native-timeline windows with a mean of 0.5-3 gt people per native frame (windows.py rule; tracks cut to the window).", ""]
for ds in ("pp22", "mot17"):
    out += [f"## {ds}: F at the operating points (all heights)", ""]
    for cams, ops in OPS[ds].items():
        out += [f"### {cams} camera{'s' if cams > 1 else ''}", "", "| rung | fps | " + HEAD[2:], "|---|---|" + "---|" * 9]
        for rung in RUNGS:
            r = idx.get((rung, ds, ops[rung], "F", "all", "all"))
            if r:
                out.append(f"| {rung} | {FPS[ds][ops[rung]]} | " + " | ".join(r[c] for c in COLS) + " |")
        out.append("")
    out += [f"## {ds}: tracker comparison, v9-m and v9-t (all heights)", "",
            "| rung | fps | tracker | " + HEAD[2:], "|---|---|---|" + "---|" * 9]
    for rung in ("v9-m", "v9-t"):
        for lab, f in RATES[ds]:
            for cell in ("spine", "K", "F"):
                r = idx.get((rung, ds, lab, cell, "all", "all"))
                if r:
                    out.append(f"| {rung} | {f} | {cell} | " + " | ".join(r[c] for c in COLS) + " |")
    out.append("")
    out += [f"## {ds}: F by gt height at the 2-camera operating points", "",
            "| rung | fps | height | " + HEAD[2:], "|---|---|---|" + "---|" * 9]
    for rung in RUNGS:
        lab = OPS[ds][2][rung]
        for h in ("<64", "64-128", ">=128"):
            r = idx.get((rung, ds, lab, "F", "all", h))
            if r:
                out.append(f"| {rung} | {FPS[ds][lab]} | {h} | " + " | ".join(r[c] for c in COLS) + " |")
    out.append("")
    out += [f"## {ds}: sparse windows (1-3 people), F", ""]
    any_r = next((r for r in rows if r["dataset"] == ds and r["scope"] == "sparse" and r["cell"] == "F"), None)
    out += ["Sparse data available per rate: " + ", ".join(
        f"{f} fps: {idx[('v9-m', ds, lab, 'F', 'sparse', 'all')]['windows']} windows, "
        f"{idx[('v9-m', ds, lab, 'F', 'sparse', 'all')]['minutes']} min, "
        f"{idx[('v9-m', ds, lab, 'F', 'sparse', 'all')]['n']} gt track pieces"
        for lab, f in RATES[ds] if ('v9-m', ds, lab, 'F', 'sparse', 'all') in idx), ""]
    out += ["| rung | fps | height | " + HEAD[2:], "|---|---|---|" + "---|" * 9]
    for rung in RUNGS:
        for lab, f in RATES[ds]:
            if lab not in set(OPS[ds][c][rung] for c in OPS[ds]):
                continue
            for h in ("all", ">=128"):
                r = idx.get((rung, ds, lab, "F", "sparse", h))
                if r and r.get("n") not in (None, "", "0"):
                    out.append(f"| {rung} | {f} | {h} | " + " | ".join(r.get(c, "") for c in COLS) + " |")
    out.append("")
(HERE / "tables_reliability.md").write_text("\n".join(out) + "\n")
