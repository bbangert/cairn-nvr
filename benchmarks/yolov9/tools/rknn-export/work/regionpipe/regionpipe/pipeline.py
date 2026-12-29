"""The streaming loop body: one frame in, merged detections and tracked objects out.

Modes:
  frigate    motion -> regions (Frigate's rules, regions.py) -> region model; a start-up scan on frame 0
             (startup.py); stationary objects carried without inference; more than `cap` regions -> one
             full-frame pass instead ("fullframe-overflow").
  hybrid     a full-frame letterboxed pass every frame plus the frigate regions, minus regions that add no
             resolution over the full frame (side >= region_input x max(W, H) / full_input, work/regions H-320).
  fullframe  the full-frame letterboxed pass only (the tracker still runs, so objects get ids).

Full-frame passes use the full-frame backend (the 640 model) when given, else the region model letterboxed.
Detections pass Frigate's per-object filter (tracked labels, score >= min_score) and are merged with Frigate's
reduce_detections before the tracker.
"""
import time

import cv2
import numpy as np

from . import startup as su
from .geometry import crop_region, letterbox, map_rows, reduce_detections
from .motion import MotionDetector
from .regions import MOTION, OBJECT, RECHECK, STARTUP, RegionSelector
from .tracker import Tracker

FULL, OVERFLOW, TILE = "fullframe", "fullframe-overflow", "startup-tile"
KINDS = (STARTUP, TILE, MOTION, OBJECT, RECHECK, FULL, OVERFLOW)
MODES = ("frigate", "hybrid", "fullframe")
COCO_TRACKED = {0: "person", 2: "car", 15: "cat", 16: "dog"}


class Pipeline:
    def __init__(self, frame_shape, region_backend, full_backend=None, mode="frigate", startup="full", cap=12,
                 labels=tuple(COCO_TRACKED), min_score=0.5, warm_motion=True, stationary_threshold=50,
                 stationary_interval=50, max_disappeared=25, min_init=2, threshold=0.7,
                 tracker="simple"):
        assert mode in MODES and startup in su.MODES
        self.shape = frame_shape
        self.H, self.W = frame_shape
        self.rb, self.fb = region_backend, full_backend or region_backend
        self.mode, self.startup, self.cap = mode, startup, cap
        self.labels, self.min_score = set(labels), min_score
        self.m = self.rb.input_size
        self.motion = MotionDetector(frame_shape, warm=warm_motion)
        self.selector = RegionSelector(frame_shape, self.m, stationary_threshold, stationary_interval)
        if tracker == "norfair":  # Frigate's NorfairTracker on the real norfair library (needs norfair installed)
            from .norfair_tracker import Tracker as NorfairTracker
            self.tracker = NorfairTracker(frame_shape, min_init, max_disappeared, stationary_threshold, threshold)
        else:
            self.tracker = Tracker(frame_shape, min_init, max_disappeared, stationary_threshold, threshold)
        self.max_useful_side = self.m * max(self.W, self.H) / self.fb.input_size
        self.k = 0

    # ------------------------------------------------------------ helpers
    def _dets(self, arr, region, src="det"):
        """[N, 6] frame boxes -> Frigate detection tuples (label, score, box, area, region, source)."""
        out = []
        for x0, y0, x1, y1, s, c in arr:
            c = int(c)
            if c not in self.labels or s < self.min_score:
                continue
            box = (int(x0), int(y0), int(x1), int(y1))
            out.append((c, float(s), box, (box[2] - box[0]) * (box[3] - box[1]), region, src))
        return out

    def _plan(self, motion_boxes, calibrating):
        """-> (regions [(box, kind)], full_kind or None, seeds, extra info)."""
        info = {"recheck_frame": False, "skipped": 0, "overflow": False, "wanted": 0}
        if self.mode == "fullframe":
            regions, seeds, full = [], [], FULL
        else:
            sel = self.selector.select(self.tracker, motion_boxes, calibrating)
            info["recheck_frame"] = sel.recheck_frame
            regions, seeds = list(zip(sel.regions, sel.kinds)), sel.seeds
            full = FULL if self.mode == "hybrid" else None
            if self.mode == "hybrid":
                keep = [(r, k) for r, k in regions if r[2] - r[0] < self.max_useful_side]
                info["skipped"] = len(regions) - len(keep)
                regions = keep
            info["wanted"] = len(regions)
            if len(regions) > self.cap:
                info["overflow"] = True
                regions = []
                full = full or OVERFLOW
        if self.k == 0 and self.startup != "none":
            if full is None:
                full = STARTUP
            if self.startup == "tiles":
                regions += [(t, TILE) for t in su.tiles(self.W, self.H, self.m)]
        return regions, full, seeds, info

    # ------------------------------------------------------------ one frame
    def step(self, bgr, t_s=0.0):
        k = self.k
        tm = {}
        t0 = time.perf_counter()
        if self.mode == "fullframe":
            motion_boxes, calibrating = [], False
        else:
            motion_boxes = self.motion.detect_frame(bgr, "bgr")
            calibrating = self.motion.calibrating
        t1 = time.perf_counter()
        regions, full, seeds, info = self._plan(motion_boxes, calibrating)
        t2 = time.perf_counter()
        rimgs = [cv2.cvtColor(crop_region(bgr, r, self.m), cv2.COLOR_BGR2RGB) for r, _ in regions]
        if full:
            fimg, fscale = letterbox(bgr, self.fb.input_size)
            fimg = cv2.cvtColor(fimg, cv2.COLOR_BGR2RGB)
        t3 = time.perf_counter()
        fh = self.fb.submit([fimg]) if full else None
        rh = self.rb.submit(rimgs) if rimgs else None
        fout = fh.result() if fh else []
        rout = rh.result() if rh else []
        t4 = time.perf_counter()
        dets = [(t["label"], t["score"], tuple(int(v) for v in t["box"]), t["area"], t["region"], "seed") for t in seeds]
        if full:
            dets += self._dets(map_rows(fout[0], fscale, 0, 0, self.W, self.H), None)
        for (r, kind), rows in zip(regions, rout):
            arr = map_rows(rows, self.m / (r[2] - r[0]), r[0], r[1], self.W, self.H)
            if kind == TILE:
                arr = su.edge_filter(arr, r, self.W, self.H)
            dets += self._dets(arr, r)
        merged = reduce_detections(self.shape, dets)
        if regions or full:
            self.tracker.update(merged, k)
        else:
            self.tracker.update_frame_times(k)
        t5 = time.perf_counter()
        tm.update(motion=1000 * (t1 - t0), select=1000 * (t2 - t1), crop=1000 * (t3 - t2), detect=1000 * (t4 - t3),
                  track=1000 * (t5 - t4))
        counts = {kd: 0 for kd in KINDS}
        for _, kd in regions:
            counts[kd] += 1
        if full:
            counts[full] += 1
        self.k += 1
        return {
            "frame": k, "t": round(t_s, 3),
            "regions": counts, "n_region_passes": len(regions), "n_full_passes": int(bool(full)),
            "region_boxes": [list(r) + [kd] for r, kd in regions if kd != TILE],
            "wanted_regions": info["wanted"], "overflow": info["overflow"], "skipped_hybrid": info["skipped"],
            "recheck_frame": info["recheck_frame"], "n_motion": len(motion_boxes), "calibrating": bool(calibrating),
            "n_seeded": len(seeds),
            "detections": [list(d[2]) + [round(d[1], 4), d[0], d[5]] for d in merged],
            "tracked": self.tracker.report(),
            "ms": {k_: round(v, 3) for k_, v in tm.items()},
        }
