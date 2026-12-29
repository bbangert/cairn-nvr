"""Frame sources at a target rate on the source timeline. Each yields (index, source_frame_number, time_s, bgr,
decode_ms); decode_ms includes the frames skipped (grabbed, not retrieved) to reach this one.

  video file      cv2.VideoCapture; source fps from the container (CAP_PROP_FPS)
  image sequence  a directory of numbered images (MOTChallenge img1/), fps from ../seqinfo.ini or --seq-fps
"""
import configparser
import glob
import os
import time

import cv2


def _keep(i, src_fps, fps, nxt):
    t = i / src_fps
    return t + 1e-9 >= nxt, t


def video_frames(path, fps=5.0, max_frames=0):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise FileNotFoundError(path)
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    i, k, nxt = 0, 0, 0.0
    t0 = time.perf_counter()
    try:
        while not max_frames or k < max_frames:
            if not cap.grab():
                break
            keep, t = _keep(i, src_fps, fps, nxt)
            if keep:
                ok, bgr = cap.retrieve()
                if not ok:
                    break
                ms = 1000 * (time.perf_counter() - t0)
                yield k, i, t, bgr, ms
                k += 1
                nxt += 1.0 / fps
                t0 = time.perf_counter()
            i += 1
    finally:
        cap.release()


def seq_fps(img_dir, default=30.0):
    ini = os.path.join(os.path.dirname(os.path.abspath(img_dir)), "seqinfo.ini")
    if os.path.exists(ini):
        c = configparser.ConfigParser()
        c.read(ini)
        return float(c["Sequence"]["frameRate"])
    return default


def image_frames(img_dir, fps=5.0, max_frames=0, src_fps=None):
    files = sorted(glob.glob(os.path.join(img_dir, "*.jpg")) + glob.glob(os.path.join(img_dir, "*.png")))
    if not files:
        raise FileNotFoundError(f"no images in {img_dir}")
    src_fps = src_fps or seq_fps(img_dir)
    k, nxt = 0, 0.0
    for i, f in enumerate(files):
        if max_frames and k >= max_frames:
            break
        keep, t = _keep(i, src_fps, fps, nxt)
        if not keep:
            continue
        t0 = time.perf_counter()
        bgr = cv2.imread(f, cv2.IMREAD_COLOR)
        yield k, int(os.path.splitext(os.path.basename(f))[0]) if os.path.basename(f)[:1].isdigit() else i + 1, t, bgr, \
            1000 * (time.perf_counter() - t0)
        k += 1
        nxt += 1.0 / fps


def open_source(path, fps=5.0, max_frames=0):
    if os.path.isdir(path):
        return image_frames(path, fps, max_frames)
    return video_frames(path, fps, max_frames)
