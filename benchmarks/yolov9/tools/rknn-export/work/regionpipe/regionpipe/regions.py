"""Region selection per frame, Frigate's rules (video/detect.py process_frames, util/object.py; dev @ 3ecd17e), as in
work/regions/run_stationary.py `FsPipeline.step`. The region grid is empty (no learned history), so motion regions
are plain x2 regions and there are no grid start-up regions; start-up scans live in startup.py.

Per frame:
- stationary objects (motionless >= threshold, matched last frame, box not touching a motion box) get no region and
  their last box is seeded into the detections; every `interval` frames nothing counts as stationary (re-check);
- object regions: clusters of tracked boxes (the estimate for moving objects, the last box for stationary ones) and
  last frame's untracked detections, each cluster -> a square of 1.35 x its union, at least min_region;
- motion regions (only while the motion detector is calibrated): motion boxes not wholly inside an object region,
  clustered the same way, each cluster -> a square of 2 x its union, at least min_region;
- every region is clamped into the frame by shifting (a region larger than the frame starts at 0).
"""
from dataclasses import dataclass, field

from .geometry import (calculate_region, get_cluster_candidates, get_cluster_region, get_min_region_size,
                       inside_any, intersects_any, union)

OBJECT, RECHECK, MOTION, STARTUP = "object", "recheck", "motion", "startup"


@dataclass
class Selection:
    regions: list = field(default_factory=list)  # [(x0, y0, x1, y1)]
    kinds: list = field(default_factory=list)
    seeds: list = field(default_factory=list)  # stationary tracks carried without a region
    recheck_frame: bool = False


class RegionSelector:
    def __init__(self, frame_shape, model_size=320, stationary_threshold=50, stationary_interval=50,
                 object_multiplier=1.35, motion_multiplier=2.0):
        self.shape = frame_shape
        self.min_region = get_min_region_size(model_size, model_size)
        self.thr, self.interval = stationary_threshold, stationary_interval
        self.om, self.mm = object_multiplier, motion_multiplier
        self.counter = 0

    def select(self, tracker, motion_boxes, calibrating):
        sel = Selection()
        tracked = tracker.tracked()
        if self.counter == self.interval:  # every `interval` frames no object is treated as stationary
            self.counter = 0
            sel.recheck_frame = True
            stationary = []
        else:
            self.counter += 1
            wake = [] if calibrating else motion_boxes
            stationary = [t for t in tracked if t["motionless"] >= self.thr and t["disappeared"] == 0
                          and not intersects_any(t["box"], wake)]
        sid = {t["id"] for t in stationary}
        sel.seeds = stationary
        boxes, is_stat = [], []
        for t in tracked:
            if t["id"] in sid:
                continue
            st = t["motionless"] >= self.thr
            boxes.append(tuple(int(v) for v in t["box"]) if st else tracker.estimate(t))
            is_stat.append(st)
        for b in tracker.untracked:
            boxes.append(tuple(int(v) for v in b))
            is_stat.append(False)
        for c in get_cluster_candidates(self.shape, self.min_region, boxes):
            sel.regions.append(get_cluster_region(self.shape, self.min_region, c, boxes, self.om))
            sel.kinds.append(RECHECK if all(is_stat[i] for i in c) else OBJECT)
        if not calibrating:
            standalone = [b for b in motion_boxes if not inside_any(b, sel.regions)]
            for c in get_cluster_candidates(self.shape, self.min_region, standalone):
                sel.regions.append(calculate_region(self.shape, *union(standalone, c), self.min_region, self.mm))
                sel.kinds.append(MOTION)
        return sel
