#!/usr/bin/env python3
"""INT8 spot check: the board's v9-t build recipe (v9-t-fused-clamp32.onnx, i8,
mmse, coco640 calibration x 100 = v9-t-clamp32_i8_mmse_coco100, the .rknn on
the board) rebuilt in the RKNN toolkit 2.3.2 host simulator, run over a list
of sequences through det.py's preprocess and core decode. Output rung name
`v9-t-i8sim`. Run with the toolkit venv:

  /workspaces/cairn-nvr/tools/rknn-export/venv/bin/python -I -B sim_det.py --ds pp22 --seqs ...
"""
from __future__ import annotations
import argparse, os, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RK = os.environ["RKNN_EXPORT_DIR"]
sys.path.insert(0, str(HERE))
sys.path.insert(0, RK)
import numpy as np  # noqa: E402
import det  # noqa: E402

ONNX = "/workspaces/cairn-nvr/tools/rknn-export/work/mit/onnx/v9-t-fused-clamp32.onnx"
CALIB = RK + "/work/mit/quant/calib/coco640"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ds", required=True)
    ap.add_argument("--seqs", nargs="+", required=True)
    ap.add_argument("--tag", default="0")
    a = ap.parse_args()
    import cv2
    import convert, sim_coco  # noqa: E401
    log = open(det.WORK / f"sim_det_{a.tag}.log", "a", buffering=1)
    todo = [s for s in a.seqs if not (det.WORK / "dets/v9-t-i8sim" / a.ds / f"{s}.txt").exists()]
    if not todo:
        return
    out_dir = str(det.WORK / f"sim_build_{a.tag}")
    b = convert.parser().parse_args(["v9-t-clamp32_i8_mmse_coco100", ONNX, "i8", "--std", "255,255,255",
                                     "--algo", "mmse", "--calib", CALIB, "--calib-count", "100", "--out", out_dir])
    convert.check_args(b)
    t0 = time.time()
    r, rec = sim_coco.build_quietly(b)
    names = convert.output_names(b)
    log.write(f"built in {time.time() - t0:.0f}s graph_id {rec.get('graph_id')} rknn {rec.get('rknn_sha256')}\n")
    size = (640, 640)
    for seq in todo:
        out = det.WORK / "dets/v9-t-i8sim" / a.ds / f"{seq}.txt"
        frames = sorted(det.image_dir(a.ds, seq).glob("*.jpg"))
        t0 = time.time(); lines = []
        for fp in frames:
            canvas, pl = det.prepare(cv2.imread(str(fp), cv2.IMREAD_COLOR), size)
            rgb = np.ascontiguousarray(canvas[:, :, ::-1])
            o = dict(zip(names, r.inference(inputs=[rgb[None]], data_format="nhwc")))
            outs = [o[f"{k}{i}"] for i in range(3) for k in ("box", "cls", "sum")]
            xyxy, sc = det.decode_v9(outs, size)
            boxes, scores = det.core_person(xyxy, sc, pl, size)
            for bx, s in zip(boxes, scores):
                lines.append(f"{int(fp.stem)},-1,{bx[0]:.2f},{bx[1]:.2f},{bx[2]:.2f},{bx[3]:.2f},{s:.3f}")
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part")
        tmp.write_text("\n".join(lines) + ("\n" if lines else ""))
        tmp.rename(out)
        log.write(f"{seq}: {len(frames)} frames {time.time() - t0:.0f}s {len(lines)} dets\n")


if __name__ == "__main__":
    main()
