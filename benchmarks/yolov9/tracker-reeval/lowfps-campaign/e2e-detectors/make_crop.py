#!/usr/bin/env python3
"""4:3 stand-in datasets mot17c / pp22c: every 16:9 sequence cut to its centred 4:3 window
(det.crop43_x0: 1920x1080 -> 1440x1080 at x0 240; 3840x2160 -> 2880x2160; 1280x718 -> 956x718).
MOT17-05 (already 640x480) is unchanged. Ground truth, at every rate the campaign scores, is cut
the same way: a box is kept if at least half its width lies inside the window, clipped to it and
shifted by -x0; seqinfo imWidth becomes the crop width.
Writes WORK/gt/<ds>c/<label>/<bench>-<split>/<seq>/{gt/gt.txt,seqinfo.ini}."""
from __future__ import annotations
import configparser, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from det import crop43_x0  # noqa: E402
from track import RATES, WORK, bench, gt_seq_dir, seqs  # noqa: E402

for base in ("mot17", "pp22"):
    dsc = base + "c"
    b, s = bench(base)
    for label in RATES[base]:
        for name in seqs(base):
            out = WORK / "gt" / dsc / label / f"{b}-{s}" / name
            if (out / "gt/gt.txt").exists():
                continue
            src = gt_seq_dir(base, label, name)
            c = configparser.ConfigParser(); c.optionxform = str; c.read(src / "seqinfo.ini")
            w, h = int(c["Sequence"]["imWidth"]), int(c["Sequence"]["imHeight"])
            x0, cw = crop43_x0(w, h)
            lines = []
            for line in (src / "gt/gt.txt").read_text().splitlines():
                if not line.strip():
                    continue
                f = line.split(",")
                x, bw = float(f[2]), float(f[4])
                nx1, nx2 = max(x, x0), min(x + bw, x0 + cw)
                if bw <= 0 or nx2 - nx1 < 0.5 * bw:
                    continue
                f[2], f[4] = f"{nx1 - x0:g}", f"{nx2 - nx1:g}"
                lines.append(",".join(f))
            c["Sequence"]["imWidth"] = str(cw)
            (out / "gt").mkdir(parents=True, exist_ok=True)
            with open(out / "seqinfo.ini", "w") as fh:
                c.write(fh, space_around_delimiters=False)
            (out / "gt/gt.txt").write_text("\n".join(lines) + "\n")
print("ok")
