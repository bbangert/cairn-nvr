#!/usr/bin/env python3
"""640x384 rungs of v9-m / v9-s for the board, built with the shipped 640x640 rungs' recipe, and
checked in the RKNN toolkit simulator against their float ONNX.

Recipe (from tools/rknn-export/work/mit/quant/builds/*.json of the shipped rungs, and the P4
640x384 timing builds in yolov9-mit-ladder/p4-builds.sh):
  v9-m: v9-m_i8_normal_coco200       <- v9-m-fused.onnx (no clamp), INT8, normal, coco640 x 200
  v9-s: v9-s-clamp32_i8_normal_coco200 <- v9-s-fused-clamp32.onnx, INT8, normal, coco640 x 200
  all: --std 255,255,255 (RGB 0..255 in, model sees 0..1), opt level 3, rk3566, --refuse-cpu.
At 640x384 the calibration set is coco640x384 (the same 500 seeded train2017 ids letterboxed to
640x384, prep_calib.py), first 200, as the v9-t 640x384 rung (P4-T3b) was.

The simulator only runs a graph built in the same process, so this builds (writing NAME.rknn
and NAME.json into rect/builds), then on a handful of real frames runs the simulator and
onnxruntime on the float export through det.py's preprocess and core decode and compares the
person detections. --full also runs every PP22 keyframe through the simulator as rung
`<rung>-i8sim`. Run with the toolkit venv, -I -B.
"""
from __future__ import annotations
import argparse, json, os, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RK = os.environ["RKNN_EXPORT_DIR"]
sys.path.insert(0, str(HERE))
sys.path.insert(0, RK)
import numpy as np  # noqa: E402
import det  # noqa: E402

RECT = det.WORK / "rect"
CALIB = RK + "/work/mit/quant/calib/coco640x384"
SPECS = {
    "v9-m-384": dict(name="v9-m-640x384_i8_normal_coco200", onnx=RECT / "onnx/v9-m-fused-640x384.onnx",
                     float_onnx=RECT / "onnx/v9-m-fused-640x384.onnx"),
    "v9-s-384": dict(name="v9-s-clamp32-640x384_i8_normal_coco200", onnx=RECT / "onnx/v9-s-fused-clamp32-640x384.onnx",
                     float_onnx=RECT / "onnx/v9-s-fused-640x384.onnx"),
}
CHECK_FRAMES = [("pp22", "uid_vid_00008", 1), ("pp22", "uid_vid_00008", 80), ("pp22", "uid_vid_00048", 40),
                ("pp22", "uid_vid_00098", 100), ("pp22", "uid_vid_00170", 90), ("mot17", "MOT17-02", 1),
                ("mot17", "MOT17-04", 500), ("mot17", "MOT17-05", 300), ("mot17", "MOT17-09", 200),
                ("mot17", "MOT17-13", 400)]
SIZE = (640, 384)


def iou(a, b):
    ax2, ay2 = a[:, 0] + a[:, 2], a[:, 1] + a[:, 3]
    bx2, by2 = b[:, 0] + b[:, 2], b[:, 1] + b[:, 3]
    iw = np.clip(np.minimum(ax2[:, None], bx2) - np.maximum(a[:, 0, None], b[:, 0]), 0, None)
    ih = np.clip(np.minimum(ay2[:, None], by2) - np.maximum(a[:, 1, None], b[:, 1]), 0, None)
    inter = iw * ih
    return inter / (a[:, 2:4].prod(1)[:, None] + b[:, 2:4].prod(1) - inter)


def dets_of(outs, pl):
    xyxy, sc = det.decode_v9(outs, SIZE)
    return det.core_person(xyxy, sc, pl, SIZE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rung", choices=list(SPECS))
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()
    import cv2
    import onnxruntime as ort
    import convert, sim_coco  # noqa: E401
    sp = SPECS[a.rung]
    log = open(RECT / f"{a.rung}.log", "a", buffering=1)
    b = convert.parser().parse_args([sp["name"], str(sp["onnx"]), "i8", "--std", "255,255,255", "--algo", "normal",
                                     "--calib", CALIB, "--calib-count", "200", "--refuse-cpu",
                                     "--out", str(RECT / "builds")])
    convert.check_args(b)
    t0 = time.time()
    r, rec = sim_coco.build_quietly(b)
    names = convert.output_names(b)
    log.write(f"built {sp['name']} in {time.time() - t0:.0f}s: steps {rec['steps']} op_targets {rec.get('op_targets')} "
              f"off_npu {rec.get('off_npu')} rknn_sha256 {rec.get('rknn_sha256')}\n")
    so = ort.SessionOptions(); so.intra_op_num_threads = 2
    fs = ort.InferenceSession(str(sp["float_onnx"]), so, providers=["CPUExecutionProvider"])
    fin = fs.get_inputs()[0].name
    fnames = [o.name for o in fs.get_outputs()]
    order = [f"{k}{i}" for i in range(3) for k in ("box", "cls", "sum")]
    rows = []
    for ds, seq, fr in CHECK_FRAMES:
        img = cv2.imread(str(det.image_dir(ds, seq) / f"{fr:06d}.jpg"), cv2.IMREAD_COLOR)
        canvas, pl = det.prepare(img, SIZE)
        rgb = np.ascontiguousarray(canvas[:, :, ::-1])
        so_ = dict(zip(names, r.inference(inputs=[rgb[None]], data_format="nhwc")))
        fo = dict(zip(fnames, fs.run(None, {fin: (rgb.astype(np.float32) / 255).transpose(2, 0, 1)[None]})))
        bs, ss = dets_of([so_[k] for k in order], pl)
        bf, sf = dets_of([fo[k] for k in order], pl)
        bs, ss, bf, sf = bs[ss >= 0.25], ss[ss >= 0.25], bf[sf >= 0.25], sf[sf >= 0.25]
        m = iou(bf, bs) if len(bf) and len(bs) else np.zeros((len(bf), len(bs)))
        f_found = int((m.max(1) >= 0.5).sum()) if m.size else 0
        s_found = int((m.max(0) >= 0.5).sum()) if m.size else 0
        best = m.max(1)[m.max(1) >= 0.5] if m.size else np.zeros(0)
        rows.append(dict(ds=ds, seq=seq, frame=fr, src=f"{img.shape[1]}x{img.shape[0]}", float_dets=len(bf),
                         sim_dets=len(bs), float_matched=f_found, sim_matched=s_found,
                         mean_iou=float(best.mean()) if len(best) else None,
                         cls0_max_abs=float(np.abs(so_["cls0"] - fo["cls0"]).max())))
    tot_f = sum(x["float_dets"] for x in rows); tot_s = sum(x["sim_dets"] for x in rows)
    summary = dict(rung=a.rung, name=sp["name"], onnx=str(sp["onnx"]), float_onnx=str(sp["float_onnx"]),
                   rknn=str(RECT / "builds" / f"{sp['name']}.rknn"), rknn_sha256=rec.get("rknn_sha256"),
                   graph_id=rec.get("graph_id"), op_targets=rec.get("op_targets"), off_npu=rec.get("off_npu"),
                   steps=rec["steps"], outputs=rec.get("outputs"), frames=rows,
                   float_dets=tot_f, sim_dets=tot_s,
                   float_recovered=sum(x["float_matched"] for x in rows) / max(1, tot_f),
                   sim_supported=sum(x["sim_matched"] for x in rows) / max(1, tot_s))
    (RECT / f"{a.rung}.simcheck.json").write_text(json.dumps(summary, indent=1, default=str))
    log.write(f"simcheck: float {tot_f} dets, sim {tot_s}; float recovered {summary['float_recovered']:.3f}, "
              f"sim supported {summary['sim_supported']:.3f}\n")
    if not a.full:
        return
    rung = f"{a.rung}-i8sim"
    for seq in sorted(p.name for p in (det.DATA / "work/lowfps/appearance/pp22_frames").iterdir()):
        out = det.WORK / "dets" / rung / "pp22" / f"{seq}.txt"
        if out.exists():
            continue
        lines = []
        t0 = time.time()
        frames = sorted(det.image_dir("pp22", seq).glob("*.jpg"))
        for fp in frames:
            canvas, pl = det.prepare(cv2.imread(str(fp), cv2.IMREAD_COLOR), SIZE)
            rgb = np.ascontiguousarray(canvas[:, :, ::-1])
            o = dict(zip(names, r.inference(inputs=[rgb[None]], data_format="nhwc")))
            bx, sc = dets_of([o[k] for k in order], pl)
            for bb, s in zip(bx, sc):
                lines.append(f"{int(fp.stem)},-1,{bb[0]:.2f},{bb[1]:.2f},{bb[2]:.2f},{bb[3]:.2f},{s:.3f}")
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part")
        tmp.write_text("\n".join(lines) + ("\n" if lines else ""))
        tmp.rename(out)
        log.write(f"{rung} {seq}: {len(frames)} frames {time.time() - t0:.0f}s\n")


if __name__ == "__main__":
    main()
