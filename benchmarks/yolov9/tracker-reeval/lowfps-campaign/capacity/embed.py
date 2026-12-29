#!/usr/bin/env python3
"""Paced re-ID embedder load for the capacity cells.

Detections arrive as events (one per sampled frame across all cameras, evenly spaced); each event
embeds P person crops back to back, one crop per call. A late event starts at once and the
schedule moves on (no catch-up bursts), so a backend that cannot keep up shows as achieved < target.

  embed.py --backend npu|cpu --model PATH --events-per-s E --per-event P --secs S --out OUT.json
           [--threads 1]

npu: librknnrt via npu_bench.py's ctypes Model (RKNN_LIB names the library), uint8 NHWC input.
cpu: ai_edge_litert Interpreter (XNNPACK), the kit's int8 model with float I/O.
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if os.path.isdir("/pylib"):
    sys.path.insert(0, "/pylib")  # cpu cells: ai-edge-litert + numpy installed with pip --target
import numpy as np


def stats(v):
    v = np.asarray(v, np.float64)
    if v.size == 0:
        return None
    return {"n": int(v.size), "mean": round(float(v.mean()), 3), "p50": round(float(np.percentile(v, 50)), 3),
            "p95": round(float(np.percentile(v, 95)), 3), "p99": round(float(np.percentile(v, 99)), 3),
            "max": round(float(v.max()), 3)}


def npu_runner(path):
    import npu_bench as nb
    if not nb.FAKE:
        nb.load_lib()
    m = nb.open_model(path)  # RKNN_FAKE=1: numpy stand-in, for off-board tests
    x = nb.probe_input(m.shape)
    if m.shape[0] != 1:
        raise SystemExit("one crop per call: use the batch-1 model")

    def one():
        m.set_input(x); m.run(); m.get(); m.release()
    return one, m.close, m.info()


def cpu_runner(path, threads):
    from ai_edge_litert.interpreter import Interpreter
    it = Interpreter(model_path=path, num_threads=threads)
    it.allocate_tensors()
    i, o = it.get_input_details()[0], it.get_output_details()[0]
    x = np.random.default_rng(1234).standard_normal(i["shape"]).astype(np.float32)
    if i["dtype"] != np.float32:
        s, z = i["quantization"]
        x = np.clip(np.round(x / s + z), np.iinfo(i["dtype"]).min, np.iinfo(i["dtype"]).max).astype(i["dtype"])

    def one():
        it.set_tensor(i["index"], x); it.invoke(); it.get_tensor(o["index"])
    return one, (lambda: None), {"input": [int(d) for d in i["shape"]], "input_dtype": str(np.dtype(i["dtype"])),
                                "threads": threads}


def npu_load():
    try:
        s = open("/proc/rknpu/load").read()
        return int(s.split(":")[-1].strip().split("%")[0])
    except (OSError, ValueError):
        return None


def main():
    a = sys.argv[1:]
    opt = {a[k][2:]: a[k + 1] for k in range(0, len(a), 2)}
    backend, path = opt["backend"], opt["model"]
    ev_rate = 1.0
    for f in opt["events-per-s"].split("*"):  # "cams*rate": the host shell has no float arithmetic
        ev_rate *= float(f)
    per, secs = int(opt["per-event"]), float(opt["secs"])
    threads = int(opt.get("threads", 1))
    t_init = time.time()
    one, close, info = npu_runner(path) if backend == "npu" else cpu_runner(path, threads)
    for _ in range(10):
        one()
    init_s = time.time() - t_init
    period = 1.0 / ev_rate
    crop_lat, ev_lat, late, per_sec, npu = [], [], [], {}, []
    n_crops = n_ev = 0
    c0 = os.times()
    t0 = time.perf_counter(); e0 = time.time(); nxt = t0; end = t0 + secs; last_npu = t0 - 1
    while True:
        now = time.perf_counter()
        if now >= end:
            break
        if now - last_npu >= 1.0:
            v = npu_load(); last_npu = now
            if v is not None:
                npu.append([round(time.time(), 1), v])
        if now < nxt:
            time.sleep(min(nxt - now, end - now, 0.25)); continue
        late.append((now - nxt) * 1e3)
        a0 = time.perf_counter()
        for _ in range(per):
            b = time.perf_counter(); one(); c = time.perf_counter()
            crop_lat.append((c - b) * 1e3); n_crops += 1
            k = int(c - t0); per_sec[k] = per_sec.get(k, 0) + 1
        ev_lat.append((time.perf_counter() - a0) * 1e3); n_ev += 1
        nxt = max(nxt + period, a0)
    el = time.perf_counter() - t0
    c1 = os.times()
    close()
    cpu_s = (c1.user - c0.user) + (c1.system - c0.system)
    target = ev_rate * per
    sec_counts = [per_sec.get(k, 0) for k in range(int(el))]
    doc = {"backend": backend, "model": os.path.basename(path), "info": info, "init_s": round(init_s, 2),
           "start_epoch": round(e0, 2), "end_epoch": round(e0 + el, 2), "seconds": round(el, 2),
           "events_per_s_target": ev_rate, "per_event": per, "target_crops_per_s": round(target, 2),
           "events": n_ev, "crops": n_crops, "achieved_crops_per_s": round(n_crops / el, 2),
           "achieved_ratio": round(n_crops / el / target, 3) if target else None,
           "crop_ms": stats(crop_lat), "event_ms": stats(ev_lat), "start_late_ms": stats(late),
           "events_late_over_period": int(sum(1 for x in late if x > period * 1e3)),
           "cpu_cores": round(cpu_s / el, 3), "per_second_crops": sec_counts, "npu_load": npu,
           "loadavg_end": open("/proc/loadavg").read().strip()}
    with open(opt["out"], "w") as f:
        json.dump(doc, f)
    cm = doc["crop_ms"] or {}
    print(f"embed {backend} target {target:.1f}/s achieved {doc['achieved_crops_per_s']}/s "
          f"crop p50 {cm.get('p50')} p95 {cm.get('p95')} p99 {cm.get('p99')} cores {doc['cpu_cores']}", flush=True)


if __name__ == "__main__":
    main()
