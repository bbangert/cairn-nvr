"""Plain-assert tests: python -m regionpipe.tests (no pytest needed; numpy + OpenCV only)."""
import sys
import traceback

import numpy as np

from . import geometry as g
from . import startup as su
from .detector import FakeBackend, op_rules
from .pipeline import FULL, OVERFLOW, STARTUP, Pipeline
from .regions import MOTION, OBJECT, RECHECK, RegionSelector
from .tracker import Tracker

H, W = 1080, 1920
SHAPE = (H, W)


# ---------------------------------------------------------------- region geometry
def test_region_min_size_and_clamp():
    for box in [(0, 0, 10, 10), (1900, 1060, 1919, 1079), (900, 500, 950, 560), (-50, -50, 5, 5)]:
        r = g.calculate_region(SHAPE, *box, 320, multiplier=2)
        assert r[2] - r[0] == r[3] - r[1] >= 320, r
        assert 0 <= r[0] and 0 <= r[1] and r[2] <= W and r[3] <= H, r
    r = g.calculate_region(SHAPE, 100, 100, 700, 300, 320, multiplier=1.35)  # longest edge 600 -> 810
    assert r[2] - r[0] == 808, r  # floored to /4
    r = g.calculate_region(SHAPE, 0, 0, 1900, 1000, 320, multiplier=1.35)  # larger than the frame: starts at 0
    assert r[0] == 0 and r[1] == 0 and r[2] - r[0] > H, r


def test_region_covers_box():
    rng = np.random.default_rng(1)
    for _ in range(500):
        x0, y0 = rng.integers(0, W - 40), rng.integers(0, H - 40)
        w, h = rng.integers(5, min(600, W - x0)), rng.integers(5, min(600, H - y0))
        b = (int(x0), int(y0), int(x0 + w), int(y0 + h))
        for m in (1.35, 2.0):
            r = g.calculate_region(SHAPE, *b, 320, multiplier=m)
            assert g.box_inside(r, b), (b, r, m)
            assert r[2] - r[0] >= 320


def test_cluster_merging():
    near = [(500, 500, 540, 600), (560, 500, 600, 600)]  # two people side by side -> one cluster
    far = [(100, 100, 140, 200), (1500, 800, 1540, 900)]  # far apart -> two clusters
    assert g.get_cluster_candidates(SHAPE, 320, near) == [[0, 1]]
    assert sorted(g.get_cluster_candidates(SHAPE, 320, far)) == [[0], [1]]
    # a tiny box does not join a huge one when it would keep < 5 % of the merged region
    big_small = [(100, 100, 900, 900), (950, 950, 955, 955)]
    assert sorted(g.get_cluster_candidates(SHAPE, 320, big_small)) == [[0], [1]]


class _T:  # tracker stand-in for the selector
    def __init__(self, tracks=(), untracked=()):
        self.ts, self.untracked = list(tracks), list(untracked)

    def tracked(self):
        return self.ts

    def estimate(self, t):
        return t["box"]


def _track(i, box, motionless=0, disappeared=0):
    return {"id": i, "box": box, "motionless": motionless, "disappeared": disappeared}


def test_selector_motion_object_stationary():
    sel = RegionSelector(SHAPE)
    tr = _T([_track(0, (100, 100, 150, 250)), _track(1, (1000, 600, 1100, 800), motionless=60)], [(1500, 100, 1550, 200)])
    s = sel.select(tr, motion_boxes=[(1200, 900, 1260, 960)], calibrating=False)
    assert [t["id"] for t in s.seeds] == [1], "still object without motion -> seeded, no region"
    assert sorted(s.kinds) == sorted([OBJECT, OBJECT, MOTION]), s.kinds
    for r in s.regions:
        assert r[2] - r[0] >= 320
    # motion touching the stationary box wakes it: it gets a region (kind recheck) and is not seeded
    s = sel.select(tr, motion_boxes=[(1050, 650, 1080, 700)], calibrating=False)
    assert not s.seeds and RECHECK in s.kinds, s.kinds
    # while calibrating motion is ignored: no motion region, the still object stays seeded
    s = sel.select(tr, motion_boxes=[(1050, 650, 1080, 700)], calibrating=True)
    assert MOTION not in s.kinds and [t["id"] for t in s.seeds] == [1]


def test_selector_periodic_recheck():
    sel = RegionSelector(SHAPE, stationary_interval=50)
    tr = _T([_track(0, (1000, 600, 1100, 800), motionless=60)])
    rechecks = [i for i in range(120) if sel.select(tr, [], False).recheck_frame]
    assert rechecks == [50, 101], rechecks  # counter runs 1..50, then a re-check frame resets it


def test_cap_overflow():
    fb = FakeBackend()
    pl = Pipeline(SHAPE, fb, mode="frigate", startup="none", cap=3)
    img = np.zeros((H, W, 3), np.uint8)
    pl.step(img)  # first frame: background learned
    moved = img.copy()
    for i in range(6):  # six separate moving blobs -> six motion regions > cap 3
        x = 100 + i * 300
        moved[200:300, x:x + 60] = 255
    rec = pl.step(moved)
    assert rec["overflow"] and rec["wanted_regions"] == 6, rec["wanted_regions"]
    assert rec["n_region_passes"] == 0 and rec["n_full_passes"] == 1 and rec["regions"][OVERFLOW] == 1
    pl2 = Pipeline(SHAPE, FakeBackend(), mode="frigate", startup="none", cap=12)
    pl2.step(img)
    rec = pl2.step(moved)
    assert not rec["overflow"] and rec["n_region_passes"] == 6 and rec["n_full_passes"] == 0


def test_startup_modes():
    img = np.zeros((H, W, 3), np.uint8)
    rec = Pipeline(SHAPE, FakeBackend(), startup="full").step(img)
    assert rec["regions"][STARTUP] == 1 and rec["n_full_passes"] == 1
    rec = Pipeline(SHAPE, FakeBackend(), startup="none").step(img)
    assert rec["n_full_passes"] == 0 and rec["n_region_passes"] == 0
    rec = Pipeline(SHAPE, FakeBackend(), startup="tiles").step(img)
    tl = su.tiles(W, H, 320)
    assert rec["n_region_passes"] == len(tl) and rec["n_full_passes"] == 1
    cover = np.zeros((H, W), bool)
    for x0, y0, x1, y1 in tl:
        assert x1 - x0 == 320
        cover[y0:y1, x0:x1] = True
    assert cover.all()
    rec = Pipeline(SHAPE, FakeBackend(), mode="fullframe").step(img)
    assert rec["regions"][FULL] == 1 and rec["n_region_passes"] == 0


def test_edge_filter():
    d = np.array([[100, 100, 200, 200, .9, 0], [318, 10, 330, 50, .9, 0], [10, 10, 50, 50, .9, 0]], np.float32)
    out = su.edge_filter(d, (0, 0, 320, 320), W, H)  # interior right edge at 320: the second box touches it
    assert len(out) == 2 and out[:, 0].tolist() == [100, 10]
    d2 = np.array([[1700, 100, 1919, 200, .9, 0], [1600, 100, 1650, 200, .9, 0]], np.float32)
    out = su.edge_filter(d2, (1600, 0, 1920, 320), W, H)  # right side is the frame edge (kept), left is interior
    assert len(out) == 1 and out[0, 0] == 1700


# ---------------------------------------------------------------- letterbox / box mapping
def test_letterbox_round_trip():
    for (h, w) in ((1080, 1920), (1920, 2560), (480, 640), (720, 720)):
        img = np.zeros((h, w, 3), np.uint8)
        for size in (320, 640):
            canvas, s = g.letterbox(img, size)
            assert canvas.shape == (size, size, 3)
            box = np.array([0.25 * w, 0.3 * h, 0.6 * w, 0.9 * h])
            rows = [[0.9, 0, *(box * s)]]
            back = g.map_rows(rows, s, 0, 0, w, h)
            assert np.abs(back[0, :4] - box).max() < 1e-3 * max(w, h), (back, box)
            assert back[0, 4] == np.float32(0.9) and back[0, 5] == 0


def test_region_crop_round_trip():
    img = np.zeros((H, W, 3), np.uint8)
    img[400:600, 1000:1100] = 255  # a white object
    reg = g.calculate_region(SHAPE, 1000, 400, 1100, 600, 320, multiplier=1.35)
    crop = g.crop_region(img, reg, 320)
    ys, xs = np.nonzero(crop[..., 0] > 127)
    s = 320 / (reg[2] - reg[0])
    rows = [[0.8, 0, xs.min(), ys.min(), xs.max() + 1, ys.max() + 1]]
    back = g.map_rows(rows, s, reg[0], reg[1], W, H)[0]
    assert np.abs(back[:4] - [1000, 400, 1100, 600]).max() <= 2 / s, back
    # a region past the frame edge pads black and maps back clamped
    reg = (W - 200, H - 200, W + 120, H + 120)
    crop = g.crop_region(img, reg, 320)
    assert crop.shape == (320, 320, 3) and crop[-100:, -100:].max() == 0
    back = g.map_rows([[0.9, 0, 150, 150, 319, 319]], 1.0, reg[0], reg[1], W, H)
    assert back[0, 2] == W - 1 and back[0, 3] == H - 1


def test_op_rules():
    n = 6
    s = np.zeros((1, 1, 1, n), np.float32)
    c = np.zeros((1, 80, 1, n), np.float32)
    b = np.zeros((1, 4, 1, n), np.float32)
    boxes = [(0, 0, 10, 10), (1, 0, 11, 10), (0, 0, 10, 10), (50, 50, 60, 60), (0, 0, 10, 10), (70, 70, 80, 80)]
    cls_score = [(0, .9), (0, .8), (2, .7), (0, .3), (0, .2), (5, .1)]
    for i, (bb, (cl, sc)) in enumerate(zip(boxes, cls_score)):
        b[0, :, 0, i] = bb
        c[0, cl, 0, i] = sc
        s[0, 0, 0, i] = min(1.0, sc)
    rows = op_rules(s, c, b)
    # 1 suppressed by 0 (same class, IoU 0.82 > 0.7); 2 kept (other class); 3 kept; 4 and 5 below 0.25
    assert np.allclose(rows[:, 0], [0.9, 0.7, 0.3]), rows
    assert rows[:, 1].tolist() == [0, 2, 0]


# ---------------------------------------------------------------- tracker lifecycle
def _det(box, score=0.9, label=0, src="det"):
    return (label, score, box, (box[2] - box[0]) * (box[3] - box[1]), None, src)


def test_tracker_init_and_drop(T=Tracker):
    tr = T(SHAPE)
    box = (100, 100, 150, 250)
    tr.update([_det(box)], 0)
    tr.update([_det(box)], 1)
    assert not tr.tracked(), "not yet a tracked object after 2 hits"
    tr.update([_det(box)], 2)
    assert len(tr.tracked()) == 1, "tracked on the 3rd hit"
    for f in range(3, 40):  # seen long enough to reach the hit-counter cap
        tr.update([_det(box)], f)
    misses = 0
    while tr.tracked():
        tr.update([], 40 + misses)
        misses += 1
        assert misses < 100
    assert misses == 26, misses  # 25 missed frames survive, the 26th removes it


def test_tracker_stationary_and_carry(T=Tracker):
    tr = T(SHAPE, stationary_threshold=50)
    box = (500, 300, 560, 450)
    for f in range(60):
        tr.update([_det(box)], f)
    t = tr.tracked()[0]
    assert t["motionless"] >= 50 and tr.report()[0]["stationary"]
    # a frame without regions: carried forward, reported present and carried
    tr.update_frame_times(60)
    rep = tr.report()[0]
    assert rep["present"] and rep["carried"] and rep["box"] == list(box) and rep["age_since_det"] == 1
    # walking away 15 px per frame (matched every frame): motionless resets, no longer stationary
    reset = False
    for f in range(61, 75):
        dx = 15 * (f - 60)
        tr.update([_det((500 + dx, 300, 560 + dx, 450))], f)
        reset |= tr.tracked()[0]["motionless"] == 0
    assert reset and not tr.report()[0]["stationary"] and len(tr.tracked()) == 1


def test_seed_area_consolidates_partial_box():
    """A synthetic seed carries its own area into reduce_detections, so a partial box
    of it (92 % inside) is consolidated away instead of becoming a new track (as it did with area 0)."""
    from .geometry import reduce_detections
    van, part = (200, 100, 560, 250), (320, 105, 580, 245)
    seed = (2, 0.86, van, (van[2] - van[0]) * (van[3] - van[1]), None, "seed")
    det = (2, 0.88, part, (part[2] - part[0]) * (part[3] - part[1]), (321, 0, 641, 320), "det")
    assert [d[5] for d in reduce_detections(SHAPE, [seed, det])] == ["seed"]
    assert len(reduce_detections(SHAPE, [seed[:3] + (0,) + seed[4:], det])) == 2  # the old area-0 seed


def test_tracker_true_positive_rule(T=Tracker):
    tr = T(SHAPE)
    a, b = (100, 100, 150, 250), (800, 100, 850, 250)
    for f, s in enumerate([0.9, 0.5, 0.6]):
        tr.update([_det(a, s), _det(b, 0.57)], f)
    assert tr.report()[0]["false_positive"] and tr.report()[0]["computed_score"] == 0.0
    tr.update([_det(a, 0.8), _det(b, 0.57)], 3)  # [0.9, 0.5, 0.6, 0.8] -> 0.7
    r = tr.report()
    assert not r[0]["false_positive"] and r[0]["computed_score"] == 0.7 and r[1]["false_positive"]
    for f in range(4, 8):
        tr.update([_det(b, 0.57)], f)
    r = tr.report()
    assert not r[0]["false_positive"] and r[0]["computed_score"] == 0.25, r[0]
    assert r[1]["false_positive"] and r[1]["computed_score"] == 0.57


def test_norfair_tracker_lifecycle():
    """The same lifecycle on Frigate's NorfairTracker over the norfair library (skipped without norfair)."""
    try:
        from .norfair_tracker import Tracker as NT
    except ImportError:
        print("     (norfair not installed: skipped)")
        return
    for f in (test_tracker_init_and_drop, test_tracker_stationary_and_carry, test_tracker_true_positive_rule):
        f(NT)


def blob_script(call, i, img):
    """Fake detector: one 'person' row for the bright pixels of the model input (white object on black)."""
    ys, xs = np.nonzero(img[..., 0] > 200)
    if not len(xs):
        return []
    return [[0.9, 0, xs.min(), ys.min(), xs.max() + 1, ys.max() + 1]]


def test_pipeline_stationary_carry_with_fake_backend():
    """A person standing still from the first frame: found by the start-up pass, tracked from object-region
    detections, stationary after 50 frames, then carried with no inference except the periodic re-check."""
    fb = FakeBackend(blob_script)
    pl = Pipeline(SHAPE, fb, mode="frigate", startup="full", cap=12)
    img = np.zeros((H, W, 3), np.uint8)
    img[400:560, 900:960] = 255
    recs = [pl.step(img) for _ in range(160)]
    assert all(any(o["present"] for o in r["tracked"]) for r in recs[2:]), "tracked from the 3rd frame on"
    ids = {o["id"] for r in recs for o in r["tracked"]}
    assert len(ids) == 1, ids
    st = [r["frame"] for r in recs if any(o["stationary"] for o in r["tracked"])]
    assert st and st[0] <= 60, st[:3]
    after = recs[st[0] + 1:]
    checks = [r for r in after if r["recheck_frame"]]
    zero = [r for r in after if r["n_region_passes"] == 0 and r["n_full_passes"] == 0]
    assert checks and all(r["regions"][RECHECK] == 1 for r in checks), [r["regions"] for r in checks]
    assert len(zero) == len(after) - len(checks), (len(zero), len(after), len(checks))
    assert all(o["carried"] and o["present"] for r in zero for o in r["tracked"])
    # without a start-up scan nothing ever moves, so nothing is found (Frigate with an empty grid)
    pl = Pipeline(SHAPE, FakeBackend(blob_script), mode="frigate", startup="none")
    recs = [pl.step(img) for _ in range(20)]
    assert not any(r["tracked"] for r in recs) and all(r["n_region_passes"] == 0 for r in recs)


def test_pipeline_moving_object_regions():
    """A walking object: motion regions find it, then object regions follow it; boxes map back to the frame."""
    pl = Pipeline(SHAPE, FakeBackend(blob_script), mode="frigate", startup="none")
    recs = []
    for k in range(30):
        img = np.zeros((H, W, 3), np.uint8)
        x = 300 + 20 * k
        img[500:660, x:x + 60] = 255
        recs.append((x, pl.step(img)))
    for x, r in recs[4:]:
        d = [d for d in r["detections"] if d[6] == "det"]
        assert d and abs(d[0][0] - x) <= 3 and abs(d[0][1] - 500) <= 3, (x, d)
        assert any(o["present"] for o in r["tracked"])
        assert r["regions"][OBJECT] >= 1


def main():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for n, f in tests:
        try:
            f()
            print(f"ok   {n}")
        except Exception:  # noqa: BLE001
            failed += 1
            print(f"FAIL {n}")
            traceback.print_exc()
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
