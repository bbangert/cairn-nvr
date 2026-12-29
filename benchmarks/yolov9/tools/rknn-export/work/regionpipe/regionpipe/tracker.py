"""Frigate's object lifecycle and stationary rules (track/norfair_tracker.py, dev @ 3ecd17e), copied from
work/regions/frigate_stationary.py `FsTracker`.

Kept from Frigate: norfair's hit counter (a new track starts at 1; every update -1, a match +2, cap
max_disappeared = 25; removed once below 0; becomes a tracked object when the counter exceeds min_initialized = 2,
i.e. on its 3rd consecutive hit), `disappeared` (frames since the last match), `update_position` (per-label
stationary thresholds, average and median boxes, percentile position box), `motionless` counting, and
`update_frame_times` (a frame with no regions feeds every present object back as its own detection).
Not Frigate: association is greedy same-label IoU >= 0.2 against a constant-velocity estimate (norfair uses a Kalman
filter and frigate_distance); no stationary visual classifier; no max_frames.
"""
import statistics

import numpy as np

from .geometry import area, iou

# track/stationary_classifier.py: (known_active_iou, stationary_check_iou, active_check_iou, history)
DEFAULT_T = (0.2, 0.6, 0.9, 10)
DYNAMIC_T = (0.2, 0.6, 0.75, 10)  # bicycle, car, motorcycle, truck, boat (COCO 1, 2, 3, 7, 8)
LABEL_T = {1: DYNAMIC_T, 2: DYNAMIC_T, 3: DYNAMIC_T, 7: DYNAMIC_T, 8: DYNAMIC_T}


def _average(boxes):
    n = len(boxes)
    return [sum(b[i] for b in boxes) / n for i in range(4)]


def _median(boxes):
    s = sorted(boxes, key=area)
    return s[len(s) // 2]


class Tracker:
    """Detections are tuples (label, score, box, area, region, source); source is "det", "seed" (a stationary
    object's last box put back without a detection pass) or "carry" (fed back on a frame without regions)."""

    def __init__(self, frame_shape, min_init=2, max_disappeared=25, stationary_threshold=50, threshold=0.7):
        self.H, self.W = frame_shape
        self.threshold = threshold  # objects.filters.<label>.threshold (track/tracked_object.py)
        self.min_init, self.hmax, self.sthr = min_init, max_disappeared, stationary_threshold
        self.tracks = []  # initialising and initialised
        self.untracked = []  # last update's detection boxes that are not a tracked object (Frigate's untracked_object_boxes)
        self.next_id = 0
        self.frame = -1

    def tracked(self):
        return [t for t in self.tracks if t["init"]]

    def is_stationary(self, t):
        return t["init"] and t["motionless"] >= self.sthr

    def estimate(self, t):
        b = t["est"]
        return (int(max(0, b[0])), int(max(0, b[1])), int(min(self.W - 1, b[2])), int(min(self.H - 1, b[3])))

    def _register(self, t):
        t["init"] = True
        t["motionless"] = 0
        t["position_changes"] = 0
        past = [p[0] for p in t["past"][-4:]]
        # track/tracked_object.py: score history starts from norfair's past detections; false positive until the
        # median of the last 10 scores (0.0 for an unmatched frame) reaches the threshold, then for ever not
        t["score_history"] = [p[1] for p in t["past"][-4:]]
        t["registered"] = self.frame
        t["computed_score"], t["false_positive"] = 0.0, True
        t["hist"] = [list(b) for b in past]
        t["pos"] = {"xs": [[b[i] for b in past] for i in range(4)], "box": [0, 0, self.W, self.H]}

    def _update_position(self, t, box, stationary):
        """norfair_tracker.py update_position, classifier off. True = not moved."""
        known_active, st_iou, act_iou, hist_n = LABEL_T.get(t["label"], DEFAULT_T)
        t["hist"] = (t["hist"] + [list(box)])[-hist_n:]
        avg_iou = iou(box, _average(t["hist"]))
        med = _median(t["hist"])

        def reset():
            t["pos"] = {"xs": [[box[0]], [box[1]], [box[2]], [box[3]]], "box": list(box)}

        if avg_iou < known_active:
            reset()
            return False
        thr = st_iou if stationary else act_iou
        if avg_iou < thr and iou(t["pos"]["box"], med) < thr:
            reset()
            return False
        xs = t["pos"]["xs"]
        if len(xs[0]) < 10:
            for i in range(4):
                xs[i].append(box[i])
            t["pos"]["box"] = [float(np.percentile(xs[0], 15)), float(np.percentile(xs[1], 15)),
                               float(np.percentile(xs[2], 85)), float(np.percentile(xs[3], 85))]
        return True

    def _hit(self, t, d):
        stationary = t.get("motionless", 0) >= self.sthr
        nb = tuple(d[2])
        ob = t["box"]
        t["vel"] = ((nb[0] + nb[2] - ob[0] - ob[2]) / 2, (nb[1] + nb[3] - ob[1] - ob[3]) / 2)
        t.update(box=nb, est=nb, score=d[1], area=d[3], region=d[4], src=d[5], seen=self.frame)
        if d[5] == "det":
            t["last_det_frame"] = self.frame
        t["past"] = (t["past"] + [(nb, d[1])])[-4:]
        t["hc"] = min(t["hc"] + 2, self.hmax)
        if not t["init"]:
            if t["hc"] > self.min_init:
                self._register(t)
            return
        t["disappeared"] = 0
        if self._update_position(t, nb, stationary):
            t["motionless"] += 1
        else:
            if t["position_changes"] == 0 or t["motionless"] >= self.sthr:
                t["position_changes"] += 1
            t["motionless"] = 0
            t["hist"] = []

    def update(self, dets, frame):
        """match_and_update with this frame's merged detections."""
        self.frame = frame
        for t in self.tracks:
            t["hc"] -= 1
            v = t["vel"]
            t["est"] = (t["est"][0] + v[0], t["est"][1] + v[1], t["est"][2] + v[0], t["est"][3] + v[1])
        self.tracks = [t for t in self.tracks if t["hc"] >= 0]
        pairs = []
        for ti, t in enumerate(self.tracks):
            for di, d in enumerate(dets):
                if d[0] == t["label"]:
                    v = iou(t["est"], d[2])
                    if v >= 0.2:
                        pairs.append((v, ti, di))
        pairs.sort(key=lambda p: -p[0])
        tu, du = set(), set()
        for _, ti, di in pairs:
            if ti in tu or di in du:
                continue
            tu.add(ti)
            du.add(di)
            self._hit(self.tracks[ti], dets[di])
        for ti, t in enumerate(self.tracks):
            if ti not in tu and t["init"]:
                t["disappeared"] += 1
        for di, d in enumerate(dets):
            if di not in du:
                nb = tuple(d[2])
                self.tracks.append(dict(label=d[0], box=nb, est=nb, score=d[1], area=d[3], vel=(0.0, 0.0), hc=1,
                                        init=False, disappeared=0, past=[(nb, d[1])], region=d[4], id=self.next_id, seen=frame,
                                        src=d[5], last_det_frame=frame, motionless=0))
                self.next_id += 1
        for t in self.tracks:
            if t["init"] and t["registered"] < frame:
                t["score_history"] = (t["score_history"] + [t["score"] if t["seen"] == frame else 0.0])[-10:]
                t["computed_score"] = statistics.median(t["score_history"])
                t["false_positive"] = t["false_positive"] and t["computed_score"] < self.threshold
        tracked_boxes = {tuple(t["box"]) for t in self.tracks if t["init"]}
        self.untracked = [tuple(d[2]) for d in dets if tuple(d[2]) not in tracked_boxes]

    def update_frame_times(self, frame):
        """No regions ran: every tracked object present last frame is fed back as its own detection."""
        dets = [(t["label"], t["score"], tuple(t["box"]), t["area"], t["region"], "carry")
                for t in self.tracked() if t["disappeared"] == 0]
        self.update(dets, frame)

    def report(self):
        """Every tracked object; `present` = matched on this frame (fresh, seeded or carried)."""
        out = []
        for t in self.tracked():
            present = t["seen"] == self.frame
            out.append({"id": t["id"], "cls": int(t["label"]), "box": [int(v) for v in t["box"]],
                        "score": round(float(t["score"]), 4), "stationary": t["motionless"] >= self.sthr,
                        "present": present, "carried": present and t["src"] in ("seed", "carry"),
                        "age_since_det": self.frame - t["last_det_frame"],
                        "false_positive": t["false_positive"], "computed_score": round(float(t["computed_score"]), 4)})
        return out
