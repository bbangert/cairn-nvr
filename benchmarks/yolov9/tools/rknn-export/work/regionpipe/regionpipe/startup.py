"""Start-up scan on the first frame, so objects that are already still when the pipeline starts get detected (current
Frigate has none without a learned region grid; see work/regions/results_stationary.md).

Modes:
  none   no scan (Frigate with an empty grid);
  full   one full-frame letterboxed pass (with the full-frame model when one is given);
  tiles  the full-frame pass plus native-resolution tiles of the region model's input size with ~15 % overlap;
         tile detections touching an interior tile edge are dropped (the other tile or the full frame has the whole
         object), as the tiled reference of work/regions.
The detections join the first frame's merge like any other; they become tracked objects after 2 more hits, which
come from the untracked-box regions of the next frames.
"""
import math

import numpy as np

OVERLAP = 0.15
EDGE = 2.0
MODES = ("none", "full", "tiles")


def axis_starts(L, w, overlap=OVERLAP):
    if L <= w:
        return [0]
    n = math.ceil((L - w) / (w * (1 - overlap))) + 1
    return [int(round(v)) for v in np.linspace(0, L - w, n)]


def tiles(W, H, size, overlap=OVERLAP):
    """Square native tiles (x0, y0, x1, y1) of side `size` covering the frame (a frame side shorter than `size`
    gives tiles running past it; the crop pads with black)."""
    return [(x, y, x + size, y + size) for y in axis_starts(H, size, overlap) for x in axis_starts(W, size, overlap)]


def edge_filter(dets, tile, W, H, edge=EDGE):
    """dets [N, 6] x1, y1, x2, y2, score, cls in frame pixels: drop boxes within `edge` px of a tile side that is not
    a frame side."""
    if len(dets) == 0:
        return dets
    x0, y0, x1, y1 = tile
    x1, y1 = min(x1, W), min(y1, H)
    bad = np.zeros(len(dets), bool)
    if x0 > 0:
        bad |= dets[:, 0] <= x0 + edge
    if y0 > 0:
        bad |= dets[:, 1] <= y0 + edge
    if x1 < W:
        bad |= dets[:, 2] >= x1 - edge
    if y1 < H:
        bad |= dets[:, 3] >= y1 - edge
    return dets[~bad]
