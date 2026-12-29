"""Card self-test, run on the board before anything else:

  python -m regionpipe.cardtest MODEL.rknn MODEL.weight [--image IMG] [--contexts 8] [--passes 128]
         [--processes] [--full FULL.rknn] [--verbose]

1. environment: Python, rknn3lite version, LD_LIBRARY_PATH, the library files rknn3lite will try, devices;
2. one context (core mask 0x01): tensor attributes, raw outputs of random input (shape, dtype, rows), latency,
   and one real image (letterboxed) with its detections;
3. K contexts (masks 0x01, 0x02, ...) through CardBackend with threads: open time, throughput against one context,
   per-context pass counts, and whether every context returns the same rows for the same image;
4. with --processes: the same with one process per context;
5. with --full: the full-frame model opened next to the K region contexts (masks 0x40, 0x80) and run concurrently.
Every failure is printed verbatim (return codes, exceptions with tracebacks; rknn3lite prints its own log lines);
the test goes on with the next step where it can.
"""
import argparse
import os
import platform
import sys
import time
import traceback

import cv2
import numpy as np

from . import detector as dt
from .geometry import letterbox

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_IMAGE = os.path.join(HERE, "assets", "coco_000000000139.jpg")
COCO = ("person bicycle car motorcycle airplane bus train truck boat traffic_light fire_hydrant stop_sign parking_meter "
        "bench bird cat dog horse sheep cow elephant bear zebra giraffe backpack umbrella handbag tie suitcase frisbee "
        "skis snowboard sports_ball kite baseball_bat baseball_glove skateboard surfboard tennis_racket bottle "
        "wine_glass cup fork knife spoon bowl banana apple sandwich orange broccoli carrot hot_dog pizza donut cake "
        "chair couch potted_plant bed dining_table toilet tv laptop mouse remote keyboard cell_phone microwave oven "
        "toaster sink refrigerator book clock vase scissors teddy_bear hair_drier toothbrush").split()


def step(title):
    print(f"\n=== {title}", flush=True)


def guarded(fn):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - print verbatim and continue
        print("FAILED:")
        traceback.print_exc()
        sys.stdout.flush()
        return None


def env():
    step("environment")
    print("python", sys.version.replace("\n", " "), platform.machine(), platform.libc_ver())
    print("LD_LIBRARY_PATH =", os.environ.get("LD_LIBRARY_PATH", "(unset)"))
    try:
        import importlib.metadata
        print("rknn3-toolkit-lite", importlib.metadata.version("rknn3-toolkit-lite"))
    except Exception as e:  # noqa: BLE001
        print("rknn3-toolkit-lite version unknown:", e)
    from rknn3lite.api import rknn3_types
    paths = rknn3_types.get_rknn3_lib_paths()
    print("library candidates (in rknn3lite's order):", [(p, os.path.exists(p)) for p in paths])
    from rknn3lite.api import RKNN3Lite
    print("devices:", guarded(lambda: RKNN3Lite().get_devices_id(target="rk1820")))


def one_context(rknn, weight, image, verbose):
    step("one context, core mask 0x01")
    t = time.perf_counter()
    r = dt.card_open(rknn, weight, 0x01, verbose)
    print(f"open: {1000 * (time.perf_counter() - t):.0f} ms")
    try:
        from rknn3lite.api import dump_tensor_attr
        for a in r.get_inputs_tensor_attr():
            dump_tensor_attr(a, prefix="input")
        for a in r.get_outputs_tensor_attr():
            dump_tensor_attr(a, prefix="output")
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    try:
        from rknn3lite.api.rknn3_types import RKNN3QueryCmd
        for cmd in ("RKNN3_QUERY_SDK_VERSION", "RKNN3_QUERY_CORE_NUMBER"):
            v = r.rknn3_query(getattr(RKNN3QueryCmd, cmd))
            print(cmd, "->", {k: getattr(v, k) for k in dir(v) if not k.startswith("_")} if hasattr(v, "_fields_") else v)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    size = dt.card_input_size(r, dt.size_from_name(rknn))
    print("input size:", size)
    rng = np.random.default_rng(0)
    x = rng.integers(0, 256, (1, size, size, 3), dtype=np.uint8)
    outs = r.inference(inputs=[x], data_format=["nhwc"])
    if outs is None:
        print("inference returned None")
    else:
        for i, o in enumerate(outs):
            o = np.asarray(o)
            print(f"raw output {i}: type {type(outs[i]).__name__} shape {o.shape} dtype {o.dtype} "
                  f"min {o.min():.4g} max {o.max():.4g}; rows with score > 0: {int((o.reshape(-1, 6)[:, 0] > 0).sum()) if o.size % 6 == 0 else 'n/a'}")
    ms = []
    for _ in range(20):
        t = time.perf_counter()
        dt.card_run(r, x[0])
        ms.append(1000 * (time.perf_counter() - t))
    print(f"random input x20: {np.mean(ms[2:]):.2f} ms mean, min {np.min(ms):.2f}, max {np.max(ms):.2f} (first {ms[0]:.1f})")
    bgr = cv2.imread(image)
    if bgr is None:
        print("cannot read image", image)
    else:
        canvas, s = letterbox(bgr, size)
        rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
        rows = dt.card_run(r, rgb)
        print(f"{os.path.basename(image)} ({bgr.shape[1]}x{bgr.shape[0]}, letterbox scale {s:.4f}): {len(rows)} rows")
        for row in rows[:15]:
            c = int(row[1])
            print(f"  {row[0]:.3f} {COCO[c] if 0 <= c < 80 else c:>14s} model px {np.round(row[2:], 1).tolist()} "
                  f"image px {np.round(row[2:] / s, 1).tolist()}")
    dt.card_close(r)
    return size


def multi(rknn, weight, k, passes, image, processes, size):
    label = "processes" if processes else "threads"
    step(f"{k} contexts ({label}), masks {[hex(m) for m in dt.masks_for(k)]}")
    rng = np.random.default_rng(1)
    imgs = [rng.integers(0, 256, (size, size, 3), dtype=np.uint8) for _ in range(8)]
    bgr = cv2.imread(image)
    if bgr is not None:
        canvas, _ = letterbox(bgr, size)
        imgs[0] = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
    t = time.perf_counter()
    one = dt.CardBackend(rknn, weight, masks=[0x01], processes=processes)
    print(f"1 context open: {1000 * (time.perf_counter() - t):.0f} ms")
    one.detect(imgs[:2])
    t = time.perf_counter()
    one.detect([imgs[i % 8] for i in range(passes // 4)])
    w1 = (time.perf_counter() - t) / (passes // 4)
    one.close()
    print(f"1 context: {1000 * w1:.2f} ms per pass, {1 / w1:.1f} passes/s")
    t = time.perf_counter()
    be = dt.CardBackend(rknn, weight, contexts=k, processes=processes)
    print(f"{k} contexts open: {1000 * (time.perf_counter() - t):.0f} ms")
    be.detect(imgs * max(1, k // 8))  # warm-up
    ref = be.detect([imgs[0]] * k * 2)
    same = all(len(a) == len(ref[0]) and np.allclose(a, ref[0]) for a in ref)
    print(f"same image on every context gives identical rows: {same} ({len(ref[0])} rows)")
    t = time.perf_counter()
    be.detect([imgs[i % 8] for i in range(passes)])
    wk = time.perf_counter() - t
    print(f"{k} contexts: {passes} passes in {1000 * wk:.0f} ms = {passes / wk:.1f} passes/s "
          f"(x{(passes / wk) * w1:.2f} of one context)")
    cpu = time.process_time()
    t = time.perf_counter()
    be.detect([imgs[i % 8] for i in range(passes)])
    wall = time.perf_counter() - t
    print(f"process CPU during {passes} passes: {time.process_time() - cpu:.2f} s over {wall:.2f} s wall")
    print("per-context:", be.stats())
    be.close()


def with_full(rknn, weight, full, k, passes, size):
    step(f"{k} region contexts + full-frame model {os.path.basename(full)} on masks 0x40, 0x80, concurrently")
    rb = dt.CardBackend(rknn, weight, contexts=k)
    fb = dt.CardBackend(full, masks=[0x40, 0x80])
    print("full-frame model input size:", fb.input_size)
    rng = np.random.default_rng(2)
    ri = [rng.integers(0, 256, (size, size, 3), dtype=np.uint8) for _ in range(passes)]
    fi = [rng.integers(0, 256, (fb.input_size, fb.input_size, 3), dtype=np.uint8) for _ in range(max(2, passes // 8))]
    fb.detect(fi[:2])
    t = time.perf_counter()
    h1, h2 = fb.submit(fi), rb.submit(ri)
    h1.result(), h2.result()
    w = time.perf_counter() - t
    print(f"{len(fi)} full + {len(ri)} region passes in {1000 * w:.0f} ms")
    print("region:", rb.stats())
    print("full:", fb.stats())
    rb.close()
    fb.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rknn")
    ap.add_argument("weight")
    ap.add_argument("--image", default=DEFAULT_IMAGE)
    ap.add_argument("--contexts", type=int, default=8)
    ap.add_argument("--passes", type=int, default=128)
    ap.add_argument("--processes", action="store_true", help="also test one process per context")
    ap.add_argument("--full", help="full-frame .rknn (its .weight next to it) to run alongside")
    ap.add_argument("--verbose", action="store_true", help="rknn3lite verbose logging for the single context")
    a = ap.parse_args()
    guarded(env)
    size = guarded(lambda: one_context(a.rknn, a.weight, a.image, a.verbose)) or 320
    guarded(lambda: multi(a.rknn, a.weight, a.contexts, a.passes, a.image, False, size))
    if a.processes:
        guarded(lambda: multi(a.rknn, a.weight, a.contexts, a.passes, a.image, True, size))
    if a.full:
        guarded(lambda: with_full(a.rknn, a.weight, a.full, a.contexts, a.passes, size))
    print("\ncardtest finished")


if __name__ == "__main__":
    main()
