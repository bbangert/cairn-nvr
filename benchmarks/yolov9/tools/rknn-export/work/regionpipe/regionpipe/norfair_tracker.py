"""Frigate's NorfairTracker (track/norfair_tracker.py, dev @ 3ecd17e) on the real `norfair` library, for a static
camera: the car tracker (R 3.4, Q 0.03) and the default one (R 3.4) with frigate_distance at 2.5,
initialization_delay = min_initialized, hit_counter_max = max_disappeared, no re-ID (Frigate passes its keys only for
PTZ labels). Kept apart from `tracker.py` because it needs norfair; `Pipeline(tracker="norfair")` selects it and
tests/gen_golden.py in region-probe uses it as the reference for the Rust tracker.

Not Frigate: the visual stationary classifier is off (as with `detect.stationary.classifier: false`), ids are
sequential integers from registration instead of "<frame_time>-<random>", and frame time is the frame index.
Score history and the true-positive rule are track/tracked_object.py's, as in `tracker.py`.
"""
import statistics

import numpy as np
from norfair.filter import OptimizedKalmanFilterFactory
from norfair.tracker import Detection, Tracker as NfTracker

from .geometry import area, iou

DEFAULT_T = (0.2, 0.6, 0.9, 10)
DYNAMIC_T = (0.2, 0.6, 0.75, 10)
LABEL_T = {1: DYNAMIC_T, 2: DYNAMIC_T, 3: DYNAMIC_T, 7: DYNAMIC_T, 8: DYNAMIC_T}
CAR = 2


def distance(detection, estimate):
    """norfair_tracker.py `distance`."""
    estimate_dim = np.diff(estimate, axis=0).flatten()
    detection_dim = np.diff(detection, axis=0).flatten()
    if (not np.all(np.isfinite(estimate_dim)) or not np.all(np.isfinite(detection_dim)) or estimate_dim[0] <= 0
            or estimate_dim[1] <= 0 or detection_dim[0] <= 0 or detection_dim[1] <= 0):
        return float("inf")
    detection_position = np.array([np.average(detection[:, 0]), np.max(detection[:, 1])])
    estimate_position = np.array([np.average(estimate[:, 0]), np.max(estimate[:, 1])])
    d = (detection_position - estimate_position).astype(float)
    d[0] /= estimate_dim[0]
    d[1] /= estimate_dim[1]
    widths = np.sort([estimate_dim[0], detection_dim[0]])
    heights = np.sort([estimate_dim[1], detection_dim[1]])
    change = np.append(d, np.array([widths[1] / widths[0] - 1.0, heights[1] / heights[0] - 1.0]))
    return float(np.linalg.norm(change))


def frigate_distance(detection, tracked_object):
    return distance(detection.points, tracked_object.estimate)


def _average(boxes):
    n = len(boxes)
    return [sum(b[i] for b in boxes) / n for i in range(4)]


def _median(boxes):
    s = sorted(boxes, key=area)
    return s[int(len(s) / 2.0)]


class Tracker:
    """Same interface as `tracker.Tracker`; tracked objects are dicts with Frigate's keys plus the report's."""

    def __init__(self, frame_shape, min_init=2, max_disappeared=25, stationary_threshold=50, threshold=0.7):
        self.H, self.W = frame_shape
        self.sthr, self.threshold = stationary_threshold, threshold

        def make(factory):
            return NfTracker(distance_function=frigate_distance, distance_threshold=2.5,
                             initialization_delay=min_init, hit_counter_max=max_disappeared,
                             filter_factory=factory)
        self.trackers = {CAR: make(OptimizedKalmanFilterFactory(R=3.4, Q=0.03))}
        self.default_tracker = make(OptimizedKalmanFilterFactory(R=3.4))
        self.objects = {}  # id -> object, in registration order
        self.track_id_map = {}  # norfair global_id -> id
        self.untracked = []
        self.next_id = 0
        self.frame = -1

    def tracked(self):
        return list(self.objects.values())

    def estimate(self, t):
        return tuple(int(v) for v in t["estimate"])

    def _register(self, gid, nobj, past):
        o = dict(nobj, id=self.next_id, motionless=0, position_changes=0, disappeared=0, registered=self.frame,
                 score_history=[p.data["score"] for p in past], computed_score=0.0, false_positive=True,
                 last_det_frame=max((p.data["frame_time"] for p in past if p.data["src"] == "det"), default=-1))
        self.next_id += 1
        boxes = [p.data["box"] for p in past]
        xs = [list(c) for c in zip(*boxes)]
        o["pos"] = {"xs": xs, "box": [0, 0, self.W, self.H]}
        o["hist"] = [list(b) for b in boxes]
        self.track_id_map[gid] = o["id"]
        self.objects[o["id"]] = o

    def _update_position(self, o, box, stationary):
        known_active, st_iou, act_iou, hist_n = LABEL_T.get(o["label"], DEFAULT_T)
        o["hist"] = (o["hist"] + [list(box)])[-hist_n:]
        avg_iou = iou(box, _average(o["hist"]))
        med = _median(o["hist"])

        def reset():
            o["pos"] = {"xs": [[box[0]], [box[1]], [box[2]], [box[3]]], "box": list(box)}

        if avg_iou < known_active:
            reset()
            return False
        thr = st_iou if stationary else act_iou
        if avg_iou < thr and iou(o["pos"]["box"], med) < thr:
            reset()
            return False
        xs = o["pos"]["xs"]
        if len(xs[0]) < 10:
            for i in range(4):
                xs[i].append(box[i])
            o["pos"]["box"] = [float(np.percentile(xs[0], 15)), float(np.percentile(xs[1], 15)),
                               float(np.percentile(xs[2], 85)), float(np.percentile(xs[3], 85))]
        return True

    def _update(self, o, nobj):
        o["disappeared"] = 0
        stationary = o["motionless"] >= self.sthr
        if self._update_position(o, nobj["box"], stationary):
            o["motionless"] += 1
        else:
            if o["position_changes"] == 0 or o["motionless"] >= self.sthr:
                o["position_changes"] += 1
            o["motionless"] = 0
            o["hist"] = []
        o.update(nobj)
        if nobj["src"] == "det":
            o["last_det_frame"] = self.frame

    def update(self, dets, frame):
        """match_and_update; dets are (label, score, box, area, region, source)."""
        self.frame = frame
        by_type = {}
        for d in dets:
            box = tuple(d[2])
            by_type.setdefault(d[0], []).append(Detection(
                points=np.array([[box[0], box[1]], [box[2], box[3]]]), label=d[0],
                data={"label": d[0], "score": d[1], "box": box, "area": d[3], "region": d[4], "frame_time": frame,
                      "src": d[5]}))
        active = []
        for label, tr in self.trackers.items():
            active += [(t, tr) for t in tr.update(detections=by_type.get(label, []))]
        rest = [x for label, ds in by_type.items() if label not in self.trackers for x in ds]
        active += [(t, self.default_tracker) for t in self.default_tracker.update(detections=rest)]
        active_ids = []
        for t, _ in active:
            e = tuple(t.estimate.flatten().astype(int))
            e = (max(0, e[0]), max(0, e[1]), min(self.W - 1, e[2]), min(self.H - 1, e[3]))
            nobj = {**t.last_detection.data, "estimate": e}
            gid = str(t.global_id)
            active_ids.append(gid)
            if gid not in self.track_id_map:
                self._register(gid, nobj, t.past_detections)
            elif t.last_detection.data["frame_time"] != frame:
                o = self.objects[self.track_id_map[gid]]
                o["disappeared"] += 1
                if e[0] < e[2] and e[1] < e[3]:
                    o["estimate"] = e
            else:
                self._update(self.objects[self.track_id_map[gid]], nobj)
        for gid in [g for g in self.track_id_map if g not in active_ids]:
            del self.objects[self.track_id_map.pop(gid)]
        for o in self.objects.values():
            if o["registered"] < frame:
                o["score_history"] = (o["score_history"] + [o["score"] if o["frame_time"] == frame else 0.0])[-10:]
                o["computed_score"] = statistics.median(o["score_history"])
                o["false_positive"] = o["false_positive"] and o["computed_score"] < self.threshold
        boxes = {tuple(o["box"]) for o in self.objects.values()}
        self.untracked = [tuple(d[2]) for d in dets if tuple(d[2]) not in boxes]

    def update_frame_times(self, frame):
        dets = [(o["label"], o["score"], tuple(o["box"]), o["area"], o["region"], "carry")
                for o in self.objects.values() if o["disappeared"] == 0]
        self.update(dets, frame)

    def report(self):
        out = []
        for o in self.objects.values():
            present = o["frame_time"] == self.frame
            out.append({"id": o["id"], "cls": int(o["label"]), "box": [int(v) for v in o["box"]],
                        "score": round(float(o["score"]), 4), "stationary": o["motionless"] >= self.sthr,
                        "present": present, "carried": present and o["src"] in ("seed", "carry"),
                        "age_since_det": self.frame - o["last_det_frame"], "false_positive": o["false_positive"], "computed_score": round(float(o["computed_score"]), 4)})
        return out
