#!/usr/bin/env python3
"""0.5 fps gt trees (beyond the campaign's 1 fps floor, to show where a rung
falls off when cameras push it under 1 fps): convert/resample.py's rule,
keep native frame f when (f - 1) % n == 0, n = round(native fps / 0.5).
Writes WORK/gt/<ds>/t05/<bench>-<split>/<seq>/{gt/gt.txt,seqinfo.ini}."""
from __future__ import annotations
import configparser, math, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from track import WORK, bench, gt_seq_dir, seqs  # noqa: E402

for ds in ("mot17", "pp22"):
    b, s = bench(ds)
    for name in seqs(ds):
        src = gt_seq_dir(ds, "native", name)
        out = WORK / "gt" / ds / "t05" / f"{b}-{s}" / name
        if (out / "gt/gt.txt").exists():
            continue
        c = configparser.ConfigParser(); c.optionxform = str; c.read(src / "seqinfo.ini")
        fps, n_len = float(c["Sequence"]["frameRate"]), int(c["Sequence"]["seqLength"])
        n = int(round(fps / 0.5))
        lines = []
        for line in (src / "gt/gt.txt").read_text().splitlines():
            f = line.split(",")
            fr = int(float(f[0]))
            if (fr - 1) % n:
                continue
            f[0] = str((fr - 1) // n + 1)
            lines.append(",".join(f))
        c["Sequence"]["frameRate"] = f"{fps / n:g}"
        c["Sequence"]["seqLength"] = str(math.ceil(n_len / n))
        (out / "gt").mkdir(parents=True, exist_ok=True)
        with open(out / "seqinfo.ini", "w") as fh:
            c.write(fh, space_around_delimiters=False)
        (out / "gt/gt.txt").write_text("\n".join(lines) + "\n")
print("ok")
