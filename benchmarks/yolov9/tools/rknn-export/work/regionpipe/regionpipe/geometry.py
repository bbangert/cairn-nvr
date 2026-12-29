"""Box geometry, Frigate's region shape and clustering, and Frigate's merge of overlapping detections.

Copied from work/regions/frigate_regions.py (Frigate dev @ 3ecd17e, MIT; see work/regions/frigate_logic.md), with the
letterbox placement used for full-frame passes added. Boxes are (x0, y0, x1, y1) in frame pixels.
"""
import math
from collections import defaultdict

import cv2
import numpy as np

# frigate/const.py
LABEL_CONSOLIDATION_MAP = {2: 0.8}  # car (COCO id 2); Frigate also lists face, which COCO has not
LABEL_CONSOLIDATION_DEFAULT = 0.9
LABEL_NMS_MAP = {2: 0.6}  # car
LABEL_NMS_DEFAULT = 0.4


def calculate_region(frame_shape, xmin, ymin, xmax, ymax, model_size, multiplier=2):
    """util/image.py calculate_region: a square of side = longest box edge x multiplier (floored to /4), at least
    model_size, centred on the box and shifted (never shrunk) to stay inside the frame; a side larger than the frame
    starts at 0 and runs past the far edge (the crop pads it with black)."""
    size = int((max(xmax - xmin, ymax - ymin) * multiplier) // 4 * 4)
    size = max(size, model_size)
    x = int((xmax - xmin) / 2.0 + xmin - size / 2.0)
    x = 0 if x < 0 else (max(0, frame_shape[1] - size) if x > frame_shape[1] - size else x)
    y = int((ymax - ymin) / 2.0 + ymin - size / 2.0)
    y = 0 if y < 0 else (max(0, frame_shape[0] - size) if y > frame_shape[0] - size else y)
    return (x, y, x + size, y + size)


def area(b):  # inclusive pixels, as Frigate
    return (b[2] - b[0] + 1) * (b[3] - b[1] + 1)


def intersection(a, b):
    if a[2] < b[0] or a[0] > b[2] or a[1] > b[3] or a[3] < b[1]:
        return None
    return (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


def iou(a, b):
    i = intersection(a, b)
    if i is None:
        return 0.0
    ia = max(0, i[2] - i[0] + 1) * max(0, i[3] - i[1] + 1)
    return ia / float(area(a) + area(b) - ia) if ia else 0.0


def clipped(box, region, frame_shape):
    """Within 5 px of a region border that is not itself within 5 px of the frame edge."""
    return ((region[0] > 5 and box[0] - region[0] <= 5) or (region[1] > 5 and box[1] - region[1] <= 5)
            or (frame_shape[1] - region[2] > 5 and region[2] - box[2] <= 5)
            or (frame_shape[0] - region[3] > 5 and region[3] - box[3] <= 5))


def get_min_region_size(model_w, model_h):
    """Models of 320 and above all get a 320 minimum region."""
    d = max(model_w, model_h)
    if d < 320:
        return d if d % 4 == 0 else int((d + 3) / 4) * 4
    return 320


def box_overlaps(b1, b2):
    return not (b1[2] < b2[0] or b1[0] > b2[2] or b1[1] > b2[3] or b1[3] < b2[1])


def box_inside(outer, inner):
    return inner[0] >= outer[0] and inner[1] >= outer[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def intersects_any(a, boxes):
    return any(box_overlaps(a, b) for b in boxes)


def inside_any(a, boxes):
    return any(box_inside(b, a) for b in boxes)


def get_cluster_boundary(box, min_region):
    """A box may be as small as 10 % of its region's area."""
    bw, bh = box[2] - box[0], box[3] - box[1]
    max_region_size = max(min_region, int(math.sqrt(abs(bw * bh) / 0.1)))
    cx, cy = bw / 2 + box[0], bh / 2 + box[1]
    dx = int(max_region_size - bw / 2 * 1.1)
    dy = int(max_region_size - bh / 2 * 1.1)
    return [int(cx - dx), int(cy - dy), int(cx + dx), int(cy + dy)]


def union(boxes, idx):
    return (min(boxes[i][0] for i in idx), min(boxes[i][1] for i in idx),
            max(boxes[i][2] for i in idx), max(boxes[i][3] for i in idx))


def get_cluster_region(frame_shape, min_region, cluster, boxes, multiplier=1.35):
    return calculate_region(frame_shape, *union(boxes, cluster), min_region, multiplier=multiplier)


def get_cluster_candidates(frame_shape, min_region, boxes):
    """Greedy in list order: a box joins the seed's cluster when it lies inside the seed's cluster boundary and, if
    the merged region would exceed min_region, every member keeps >= 5 % of the merged region's area."""
    out, used = [], set()
    for i, b in enumerate(boxes):
        if i in used:
            continue
        cluster = [i]
        used.add(i)
        boundary = get_cluster_boundary(b, min_region)
        for j, c in enumerate(boxes):
            if j in used or not box_inside(boundary, c):
                continue
            pot = cluster + [j]
            reg = get_cluster_region(frame_shape, min_region, pot, boxes)
            if reg[2] - reg[0] > min_region and any(area(boxes[k]) / area(reg) < 0.05 for k in pot):
                continue
            cluster.append(j)
            used.add(j)
        out.append(cluster)
    return [list(t) for t in sorted({tuple(sorted(c)) for c in out})]


def nms_boxes(boxes_xywh, scores, score_thr, nms_thr):
    if not boxes_xywh:
        return []
    idx = cv2.dnn.NMSBoxes([list(map(float, b)) for b in boxes_xywh], [float(s) for s in scores], score_thr, nms_thr)
    return [int(i) for i in np.array(idx).reshape(-1)]


def reduce_detections(frame_shape, dets, nms_score=0.5):
    """util/object.py reduce_detections. dets: tuples (label, score, box, area, region, source); region None for a
    full-frame pass or a seeded box.
    1) per label cv2.dnn.NMSBoxes(score >= 0.5, IoU 0.4; car 0.6); a detection clipped by its region enters with 0.6;
    2) consolidation, smallest first: drop a detection > 90 % (car 80 %) inside a larger same-label one, unless it is
       < 5 % of that one's area."""
    groups = defaultdict(list)
    for d in dets:
        groups[d[0]].append(d)
    sel = []
    for label, g in groups.items():
        boxes = [(o[2][0], o[2][1], o[2][2] - o[2][0], o[2][3] - o[2][1]) for o in g]
        conf = [0.6 if (o[4] is not None and clipped(o[2], o[4], frame_shape)) else o[1] for o in g]
        sel += [g[i] for i in nms_boxes(boxes, conf, nms_score, LABEL_NMS_MAP.get(label, LABEL_NMS_DEFAULT))]
    groups = defaultdict(list)
    for d in sel:
        groups[d[0]].append(d)
    out = []
    for label, g in groups.items():
        if len(g) == 1:
            out.append(g[0])
            continue
        s = sorted(g, key=lambda o: o[3])
        thr = LABEL_CONSOLIDATION_MAP.get(label, LABEL_CONSOLIDATION_DEFAULT)
        for i, cur in enumerate(s):
            ca = area(cur[2])
            inside = False
            for other in s[i + 1:]:
                if ca / area(other[2]) < 0.05:
                    continue
                ib = intersection(cur[2], other[2])
                if ib is not None and area(ib) / ca > thr:
                    inside = True
                    break
            if not inside:
                out.append(cur)
    return out


# ---------------------------------------------------------------- full-frame letterbox (top-left, pad 114)
def letterbox_scale(W, H, size):
    return min(size / W, size / H)


def letterbox(frame, size, pad=114):
    """Top-left letterbox of an RGB frame onto a size x size canvas (the placement the models were verified with)."""
    H, W = frame.shape[:2]
    s = letterbox_scale(W, H, size)
    nw, nh = max(1, round(W * s)), max(1, round(H * s))
    canvas = np.full((size, size, 3), pad, np.uint8)
    interp = cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR
    canvas[:nh, :nw] = cv2.resize(frame, (nw, nh), interpolation=interp)
    return canvas, s


def crop_region(frame, reg, size):
    """Square region -> size x size model input; parts past the frame edge are black (as Frigate's crop)."""
    H, W = frame.shape[:2]
    x0, y0, x1, y1 = reg
    s = x1 - x0
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if cx0 == x0 and cy0 == y0 and cx1 == x1 and cy1 == y1:
        src = frame[y0:y1, x0:x1]
    else:
        src = np.zeros((s, s, 3), np.uint8)
        src[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0] = frame[cy0:cy1, cx0:cx1]
    if s == size:
        return np.ascontiguousarray(src)
    return cv2.resize(src, (size, size), interpolation=cv2.INTER_AREA if s > size else cv2.INTER_LINEAR)


def map_rows(rows, scale, x0, y0, W, H):
    """Model-pixel rows [score, cls, x1, y1, x2, y2] -> frame boxes: (x, y) / scale + offset, clamped to the frame;
    boxes that start at the far edge or collapse are dropped. Returns [N, 6] as x1, y1, x2, y2, score, cls."""
    if len(rows) == 0:
        return np.zeros((0, 6), np.float32)
    r = np.asarray(rows, np.float32)
    b = r[:, 2:6] / scale
    b[:, [0, 2]] += x0
    b[:, [1, 3]] += y0
    b[:, [0, 2]] = b[:, [0, 2]].clip(0, W - 1)
    b[:, [1, 3]] = b[:, [1, 3]].clip(0, H - 1)
    keep = (b[:, 0] < W - 1) & (b[:, 1] < H - 1) & (b[:, 2] > b[:, 0]) & (b[:, 3] > b[:, 1])
    return np.concatenate([b, r[:, 0:2]], axis=1)[keep]
