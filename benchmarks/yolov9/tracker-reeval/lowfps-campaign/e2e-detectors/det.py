#!/usr/bin/env python3
"""Experiment 1: run one detector rung over MOT17 (native frames) or the PP22
keyframes and cache person detections in MOT det format, one file per sequence.

Pre/post-processing is core's (plugins/cairn-detect), as reproduced in
cairn-rockchip tools/rknn-export/decode_split.py (`core` rules, proven within
0.02 AP of the Rust decoder on val2017):
  * resize: cv2 bilinear into a top-left letterbox (core `Letterbox{pad:114}`,
    even-floored content sides, per-axis un-projection);
  * yolov9split: RGB / 255; split-DFL decode; yolox: raw BGR 0..255,
    grid-objectness decode, score = objectness x best class score;
  * one class per anchor (argmax, last of ties), floor, top 300 candidates,
    class-aware greedy NMS at IoU >= 0.45, wire rounding (bbox 4 dp normalised,
    score 3 dp).
Person-only camera config is emulated: anchors whose argmax is not person are
dropped before the 300-candidate cut. Deviation from shipping: the per-frame
cap is 100, not core's MAX_DETS 32 (MOT17 crowds exceed 32 at a 0.05 floor).

Output: WORK/dets/<rung>/<ds>/<seq>.txt with lines frame,-1,x,y,w,h,score
(frame = dense MOT frame), written atomically; existing files are skipped.

  python det.py --rung v9-s --ds mot17 --seqs MOT17-02 ... --threads 2
"""
from __future__ import annotations
import argparse, time
from pathlib import Path

import numpy as np

RUNGS = {
    # name: (onnx, (w, h), kind)
    "v9-t": ("/workspaces/cairn-nvr/tools/rknn-export/work/mit/onnx/v9-t-fused.onnx", (640, 640), "v9"),
    "v9-s": ("/workspaces/cairn-nvr/tools/rknn-export/work/mit/onnx/v9-s-fused.onnx", (640, 640), "v9"),
    "v9-m": ("/workspaces/cairn-nvr/tools/rknn-export/work/mit/onnx/v9-m-fused.onnx", (640, 640), "v9"),
    "v9-t-384": ("/workspaces/cairn-nvr/tools/rknn-export/work/mit/onnx/v9-t-fused-640x384.onnx", (640, 384), "v9"),
    # follow-up: 640x384 exports of the heavier rungs (rect_build.py / export_mit_yolov9.py --size 640x384)
    "v9-m-384": ("/workspaces/cairn-nvr/tools/mot-bench/data/work/lowfps/e2e-detectors/rect/onnx/v9-m-fused-640x384.onnx", (640, 384), "v9"),
    "v9-s-384": ("/workspaces/cairn-nvr/tools/mot-bench/data/work/lowfps/e2e-detectors/rect/onnx/v9-s-fused-640x384.onnx", (640, 384), "v9"),
    "yolox-s": ("/workspaces/cairn-nvr/tools/rknn-export/work/rungs/yolox_s.onnx", (640, 640), "yolox"),
    "yolox-tiny": ("/workspaces/cairn-nvr/tools/rknn-export/work/rungs/yolox_tiny.onnx", (416, 416), "yolox"),
}
DATA = Path("/workspaces/cairn-nvr/tools/mot-bench/data")
WORK = DATA / "work/lowfps/e2e-detectors"
FLOOR = 0.05
PAD = 114
STRIDES = (8, 16, 32)
MAX_EXTENT = 4.0


def crop43_x0(w, h):
    """4:3 centre crop of a wider frame -> (x0, crop width); identity for 4:3 or narrower."""
    cw = int(round(h * 4 / 3)) // 2 * 2
    return (0, w) if cw >= w else ((w - cw) // 2, cw)


def load_image(ds, seq, fp):
    """BGR frame; for the `c` datasets (mot17c / pp22c) its 4:3 centre crop."""
    import cv2
    img = cv2.imread(str(fp), cv2.IMREAD_COLOR)
    if ds.endswith("c"):
        x0, cw = crop43_x0(img.shape[1], img.shape[0])
        img = np.ascontiguousarray(img[:, x0:x0 + cw])
    return img


def image_dir(ds, seq):
    ds = ds[:-1] if ds.endswith("c") else ds
    if ds == "mot17":
        return DATA / "mot17_img_hf/train" / f"{seq}-FRCNN" / "img1"
    return DATA / "work/lowfps/appearance/pp22_frames" / seq


def scaled_dim(side, ratio, limit):
    even = (min(int(np.floor(side * ratio)), limit) // 2) * 2
    return max(min(max(even, 2), limit), 1)


def prepare(bgr, size):
    import cv2
    w, h = size
    sh, sw = bgr.shape[:2]
    r = min(w / sw, h / sh)
    nw, nh = scaled_dim(sw, r, w), scaled_dim(sh, r, h)
    canvas = np.full((h, w, 3), PAD, np.uint8)
    canvas[:nh, :nw] = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
    return canvas, (sw, sh, nw / sw, nh / sh)


def decode_v9(outs, size):
    w, h = size
    # outputs: box0, cls0, sum0, box1, ...
    xyxy, scores = [], []
    for i, stride in enumerate(STRIDES):
        b, c = outs[3 * i], outs[3 * i + 1]
        gh, gw = h // stride, w // stride
        logits = np.asarray(b, np.float64).reshape(4, 16, gh, gw)
        logits -= logits.max(axis=1, keepdims=True)
        p = np.exp(logits); p /= p.sum(axis=1, keepdims=True)
        ltrb = np.tensordot(np.arange(16, dtype=np.float64), p, axes=(0, 1)) * stride
        ys, xs = np.mgrid[0:gh, 0:gw]
        ax, ay = (xs + 0.5) * stride, (ys + 0.5) * stride
        xyxy.append(np.stack([ax - ltrb[0], ay - ltrb[1], ax + ltrb[2], ay + ltrb[3]], -1).reshape(-1, 4))
        scores.append(np.asarray(c, np.float32)[0].transpose(1, 2, 0).reshape(gh * gw, -1))
    return np.concatenate(xyxy), np.concatenate(scores)


def decode_yolox(out, size):
    w, h = size
    v = np.asarray(out, np.float64)[0]
    gx, gy, st = [], [], []
    for stride in STRIDES:
        gh, gw = h // stride, w // stride
        ys, xs = np.mgrid[0:gh, 0:gw]
        gx.append(xs.ravel()); gy.append(ys.ravel()); st.append(np.full(gh * gw, stride))
    gx, gy, st = map(np.concatenate, (gx, gy, st))
    cx, cy = (v[:, 0] + gx) * st, (v[:, 1] + gy) * st
    bw, bh = np.exp(v[:, 2]) * st, np.exp(v[:, 3]) * st
    xyxy = np.stack([cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2], -1)
    return xyxy, (v[:, 4:5] * v[:, 5:]).astype(np.float64)


def rhalf(x, places):
    v = np.asarray(x, np.float64) * 10.0 ** places
    t = np.trunc(v)
    return (t + np.where(np.abs(v - t) >= 0.5, np.sign(v), 0)) / 10.0 ** places


def wire(box, pl):
    sw, sh, kx, ky = pl
    n = np.array(box, np.float64).reshape(-1, 4)
    n /= [kx, ky, kx, ky]
    n /= [sw, sh, sw, sh]
    n = n.clip(0, 1)
    w = rhalf(np.maximum(n[:, 2] - n[:, 0], 0), 4)
    h = rhalf(np.maximum(n[:, 3] - n[:, 1], 0), 4)
    return rhalf(n[:, 0], 4), rhalf(n[:, 1], 4), w, h, (w != 0) & (h != 0)


def core_person(xyxy, scores, pl, size, floor=FLOOR, iou=0.45, max_cand=300, max_det=100):
    w, h = size
    nc = scores.shape[1]
    c = nc - 1 - scores[:, ::-1].argmax(axis=1)
    s = scores[np.arange(len(c)), c].astype(np.float64)
    box = np.asarray(xyxy, np.float64)
    ok = (c == 0) & (s >= floor) & np.isfinite(box).all(axis=1)
    ok &= (box[:, 2] - box[:, 0] <= MAX_EXTENT * w) & (box[:, 3] - box[:, 1] <= MAX_EXTENT * h)
    box, s = box[ok], s[ok]
    alive = wire(box, pl)[4]
    box, s = box[alive], s[alive]
    order = np.argsort(-s, kind="stable")[:max_cand]
    box, s = box[order], s[order]
    keep = np.ones(len(s), bool)
    area = np.clip(box[:, 2] - box[:, 0], 0, None) * np.clip(box[:, 3] - box[:, 1], 0, None)
    for i in range(len(s)):
        if not keep[i]:
            continue
        rest = np.nonzero(keep[i + 1:])[0] + i + 1
        if not rest.size:
            break
        inter = np.prod(np.clip(np.minimum(box[i, 2:], box[rest, 2:]) - np.maximum(box[i, :2], box[rest, :2]), 0, None), axis=1)
        union = area[i] + area[rest] - inter
        with np.errstate(divide="ignore", invalid="ignore"):
            ov = np.where(union > 0, inter / union, 0.0)
        keep[rest[ov >= iou]] = False
    box, s = box[keep][:max_det], s[keep][:max_det]
    x0, y0, bw, bh, _ = wire(box, pl)
    sw, sh = pl[0], pl[1]
    return np.stack([x0 * sw, y0 * sh, bw * sw, bh * sh], 1), rhalf(s.clip(0, 1), 3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rung", required=True)
    ap.add_argument("--ds", required=True)
    ap.add_argument("--seqs", nargs="+", required=True)
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0, help="timing: first N frames, no output")
    a = ap.parse_args()
    import cv2
    import onnxruntime as ort
    cv2.setNumThreads(1)
    onnx, size, kind = RUNGS[a.rung]
    so = ort.SessionOptions()
    so.intra_op_num_threads = a.threads
    so.inter_op_num_threads = 1
    sess = ort.InferenceSession(onnx, so, providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0].name
    for seq in a.seqs:
        out = WORK / "dets" / a.rung / a.ds / f"{seq}.txt"
        if out.exists() and not a.limit:
            print(f"{a.rung}/{a.ds}/{seq}: cached", flush=True); continue
        frames = sorted(image_dir(a.ds, seq).glob("*.jpg"))
        if a.limit:
            frames = frames[:a.limit]
        t0 = time.time(); tinf = 0.0
        lines = []
        for fp in frames:
            fr = int(fp.stem)
            bgr = load_image(a.ds, seq, fp)
            canvas, pl = prepare(bgr, size)
            if kind == "v9":
                x = (canvas[:, :, ::-1].astype(np.float32) / 255.0).transpose(2, 0, 1)[None]
            else:
                x = canvas.astype(np.float32).transpose(2, 0, 1)[None]
            t1 = time.time()
            outs = sess.run(None, {inp: np.ascontiguousarray(x)})
            tinf += time.time() - t1
            xyxy, sc = decode_v9(outs, size) if kind == "v9" else decode_yolox(outs[0], size)
            boxes, scores = core_person(xyxy, sc, pl, size)
            for b, s in zip(boxes, scores):
                lines.append(f"{fr},-1,{b[0]:.2f},{b[1]:.2f},{b[2]:.2f},{b[3]:.2f},{s:.3f}")
        dt = time.time() - t0
        n = max(1, len(frames))
        msg = (f"{a.rung}/{a.ds}/{seq}: {len(frames)} frames {dt:.0f}s ({1000 * dt / n:.0f} ms/frame, "
               f"infer {1000 * tinf / n:.0f}), {len(lines)} dets")
        if not a.limit:
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".part")
            tmp.write_text("\n".join(lines) + ("\n" if lines else ""))
            tmp.rename(out)
        print(msg, flush=True)


if __name__ == "__main__":
    main()
