#!/usr/bin/env python3
"""Re-ID embedder timing on the RK3566 NPU through librknnrt (ctypes, 2.3.2 header layout).

Needs only python3 + numpy (runs in the aarch64-rockchip-probe image, numpy 1.24).

  npu_bench.py bench  [--iters 300] [--warmup 30] [--out bench.json] [MODEL ...]
  npu_bench.py pace   [--rates 5,10,20,40,max] [--secs 15] [--out pace.json] [MODEL ...]
  npu_bench.py all    [--out-dir out]          bench on every model, then pace on the pace set

Each timed iteration is split into rknn_inputs_set, rknn_run and rknn_outputs_get(want_float=1)
(+ release), each bracketing one ctypes call. Inputs are fixed-seed uint8 NHWC (mean/std are
folded into the models); every model's first output is checked against the toolkit simulator's
output for the same input (check/*.npy, cosine). NPU load is sampled at 1 Hz from
/proc/rknpu/load while timing. RKNN_LIB names librknnrt (default /usr/lib/librknnrt.so).
RKNN_FAKE=1 swaps in a numpy stand-in so the script can be exercised off the board.
"""
import ctypes as C, glob, json, os, platform, sys, threading, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FAKE = os.environ.get("RKNN_FAKE") == "1"
MAX_DIMS, NAME_LEN = 16, 256
Q_IN_OUT, Q_IN, Q_OUT, Q_SDK, Q_MEM = 0, 1, 2, 5, 6
UINT8, NHWC = 3, 1
PACE_SET = ["osnet_x0_25_256_i8.rknn", "osnet_x1_0_256_i8.rknn", "osnet_x0_25_256_b4_i8.rknn"]


class IONum(C.Structure):
    _fields_ = [("n_input", C.c_uint32), ("n_output", C.c_uint32)]


class Attr(C.Structure):
    _fields_ = [("index", C.c_uint32), ("n_dims", C.c_uint32), ("dims", C.c_uint32 * MAX_DIMS),
                ("name", C.c_char * NAME_LEN), ("n_elems", C.c_uint32), ("size", C.c_uint32),
                ("fmt", C.c_int), ("type", C.c_int), ("qnt_type", C.c_int), ("fl", C.c_int8),
                ("zp", C.c_int32), ("scale", C.c_float), ("w_stride", C.c_uint32),
                ("size_with_stride", C.c_uint32), ("pass_through", C.c_uint8), ("h_stride", C.c_uint32)]

    def d(self):
        return {"name": self.name.decode(), "dims": list(self.dims[: self.n_dims]), "fmt": self.fmt,
                "type": self.type, "zp": self.zp, "scale": self.scale}


class Input(C.Structure):
    _fields_ = [("index", C.c_uint32), ("buf", C.c_void_p), ("size", C.c_uint32),
                ("pass_through", C.c_uint8), ("type", C.c_int), ("fmt", C.c_int)]


class Output(C.Structure):
    _fields_ = [("want_float", C.c_uint8), ("is_prealloc", C.c_uint8), ("index", C.c_uint32),
                ("buf", C.c_void_p), ("size", C.c_uint32)]


class SDK(C.Structure):
    _fields_ = [("api", C.c_char * 256), ("drv", C.c_char * 256)]


class MemSize(C.Structure):
    _fields_ = [("weight", C.c_uint32), ("internal", C.c_uint32), ("dma", C.c_uint64),
                ("sram_total", C.c_uint32), ("sram_free", C.c_uint32), ("res", C.c_uint32 * 10)]


ctx_t = C.c_uint64
rk = None


def load_lib():
    global rk
    rk = C.CDLL(os.environ.get("RKNN_LIB", "/usr/lib/librknnrt.so"))
    rk.rknn_init.argtypes = [C.POINTER(ctx_t), C.c_void_p, C.c_uint32, C.c_uint32, C.c_void_p]
    rk.rknn_query.argtypes = [ctx_t, C.c_int, C.c_void_p, C.c_uint32]
    rk.rknn_inputs_set.argtypes = [ctx_t, C.c_uint32, C.c_void_p]
    rk.rknn_run.argtypes = [ctx_t, C.c_void_p]
    rk.rknn_outputs_get.argtypes = [ctx_t, C.c_uint32, C.c_void_p, C.c_void_p]
    rk.rknn_outputs_release.argtypes = [ctx_t, C.c_uint32, C.c_void_p]
    rk.rknn_destroy.argtypes = [ctx_t]


def ck(r, what):
    if r != 0:
        raise RuntimeError(f"{what} -> {r}")


class Model:
    def __init__(self, path):
        self.blob = open(path, "rb").read()
        self.buf = C.create_string_buffer(self.blob, len(self.blob))
        self.ctx = ctx_t(0)
        t = time.perf_counter()
        ck(rk.rknn_init(C.byref(self.ctx), self.buf, len(self.blob), 0, None), "rknn_init")
        self.init_ms = (time.perf_counter() - t) * 1e3
        io = IONum()
        ck(rk.rknn_query(self.ctx, Q_IN_OUT, C.byref(io), C.sizeof(io)), "query io")
        self.n_out = io.n_output
        self.ins = [self.attr(Q_IN, i) for i in range(io.n_input)]
        self.outs = [self.attr(Q_OUT, i) for i in range(io.n_output)]
        d = list(self.ins[0].dims[: self.ins[0].n_dims])
        # attr dims follow attr.fmt; NHWC models report [N,H,W,C]
        self.shape = (d[0], d[1], d[2], d[3]) if self.ins[0].fmt == NHWC else (d[0], d[2], d[3], d[1])
        self.outarr = (Output * self.n_out)()

    def attr(self, cmd, i):
        a = Attr(); a.index = i
        ck(rk.rknn_query(self.ctx, cmd, C.byref(a), C.sizeof(a)), f"query {cmd}/{i}")
        return a

    def info(self):
        sdk, ms = SDK(), MemSize()
        rk.rknn_query(self.ctx, Q_SDK, C.byref(sdk), C.sizeof(sdk))
        rk.rknn_query(self.ctx, Q_MEM, C.byref(ms), C.sizeof(ms))
        return {"api": sdk.api.decode(), "drv": sdk.drv.decode(), "init_ms": round(self.init_ms, 1),
                "weight_mb": round(ms.weight / 1e6, 2), "internal_mb": round(ms.internal / 1e6, 2),
                "inputs": [a.d() for a in self.ins], "outputs": [a.d() for a in self.outs]}

    def set_input(self, x):
        self._x = x  # keep the buffer alive across the call
        inp = Input(0, x.ctypes.data, x.nbytes, 0, UINT8, NHWC)
        ck(rk.rknn_inputs_set(self.ctx, 1, C.byref(inp)), "inputs_set")

    def run(self):
        ck(rk.rknn_run(self.ctx, None), "run")

    def get(self):
        for i in range(self.n_out):
            self.outarr[i] = Output(1, 0, i, None, 0)
        ck(rk.rknn_outputs_get(self.ctx, self.n_out, self.outarr, None), "outputs_get")

    def copy_out(self):
        o, a = self.outarr[0], self.outs[0]
        return np.ctypeslib.as_array(C.cast(o.buf, C.POINTER(C.c_float)), (o.size // 4,)).copy() \
            .reshape(list(a.dims[: a.n_dims]))

    def release(self):
        ck(rk.rknn_outputs_release(self.ctx, self.n_out, self.outarr), "outputs_release")

    def close(self):
        rk.rknn_destroy(self.ctx)


class FakeModel:
    """Off-board stand-in: same interface, numpy work of roughly a small model."""

    def __init__(self, path):
        n = os.path.basename(path)
        b = 8 if "_b8" in n else 4 if ("_b4" in n or "_rb4" in n) else 1
        h, w = (128, 64) if "_128" in n else (256, 128)
        self.shape, self.init_ms, self.n_out = (b, h, w, 3), 1.0, 1
        self.w = np.random.default_rng(1).standard_normal((h * w * 3 // 64, 512)).astype(np.float32)

    def info(self):
        return {"api": "FAKE", "drv": "FAKE", "init_ms": 1.0, "inputs": [{"dims": list(self.shape)}]}

    def set_input(self, x):
        self.x = x.reshape(x.shape[0], -1)[:, ::64].astype(np.float32)

    def run(self):
        self.y = np.maximum(self.x @ self.w, 0)

    def get(self):
        pass

    def copy_out(self):
        return self.y.copy()

    def release(self):
        pass

    def close(self):
        pass


def open_model(p):
    return FakeModel(p) if FAKE else Model(p)


def read(p):
    try:
        with open(p) as f:
            return f.read().strip()
    except OSError:
        return None


def npu_load():
    s = read("/proc/rknpu/load")  # e.g. "NPU load:  Core0: 12%,"
    if not s:
        return None
    try:
        return int(s.split(":")[-1].strip().rstrip(",").rstrip("%").split("%")[0])
    except ValueError:
        return None


def temps():
    out = []
    for z in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
        v = read(z)
        if v and v.lstrip("-").isdigit():
            out.append(int(v) / 1000)
    return out


def environment():
    cpu = {}
    for d in sorted(glob.glob("/sys/devices/system/cpu/cpu[0-9]*")):
        cpu[os.path.basename(d)] = {"governor": read(d + "/cpufreq/scaling_governor"),
                                    "cur_khz": read(d + "/cpufreq/scaling_cur_freq")}
    devfreq = {}
    for d in sorted(glob.glob("/sys/class/devfreq/*")):
        devfreq[os.path.basename(d)] = {k: read(f"{d}/{k}") for k in ("governor", "cur_freq", "max_freq")}
    return {"time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "machine": platform.machine(),
            "python": platform.python_version(), "numpy": np.__version__, "rknn_lib": os.environ.get("RKNN_LIB"),
            "fake": FAKE, "loadavg": read("/proc/loadavg"), "cpufreq": cpu, "devfreq": devfreq,
            "rknpu_load": read("/proc/rknpu/load"), "rknpu_version": read("/proc/rknpu/version"),
            "rknpu_freq": read("/proc/rknpu/freq"), "temps": temps(),
            "mem_available_kb": next((l.split()[1] for l in open("/proc/meminfo") if l.startswith("MemAvailable")), None)}


class Sampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True); self.loads, self.stop = [], False

    def run(self):
        while not self.stop:
            v = npu_load()
            if v is not None:
                self.loads.append(v)
            time.sleep(1)

    def summary(self):
        if not self.loads:
            return {"npu_load_mean": None, "npu_load_max": None, "npu_load_samples": 0}
        return {"npu_load_mean": round(float(np.mean(self.loads)), 1), "npu_load_max": max(self.loads),
                "npu_load_samples": len(self.loads)}


def stats(v):
    v = np.asarray(v, np.float64)
    if v.size == 0:
        return None
    return {"n": int(v.size), "mean": round(float(v.mean()), 3), "p50": round(float(np.percentile(v, 50)), 3),
            "p95": round(float(np.percentile(v, 95)), 3), "p99": round(float(np.percentile(v, 99)), 3),
            "min": round(float(v.min()), 3), "max": round(float(v.max()), 3)}


def probe_input(shape):
    return np.ascontiguousarray(np.random.default_rng(1234).integers(0, 256, shape, dtype=np.uint8))


def cosine(a, b):
    a, b = np.ravel(a).astype(np.float64), np.ravel(b).astype(np.float64)
    return round(float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12)), 5)


def check(name, m, x):
    """First output vs the simulator's output for the same probe input, per batch slot."""
    ref_p = os.path.join(HERE, "check", name.replace(".rknn", ".sim.npy"))
    m.set_input(x); m.run(); m.get(); y = m.copy_out(); m.release()
    res = {"finite": bool(np.isfinite(y).all()), "out_shape": list(y.shape)}
    if os.path.exists(ref_p):
        ref = np.load(ref_p).reshape(y.shape[0], -1)
        yy = y.reshape(y.shape[0], -1)
        res["cos_vs_sim"] = [cosine(yy[i], ref[i]) for i in range(len(yy))]
    return res


def bench_one(path, iters, warmup):
    name = os.path.basename(path)
    m = open_model(path)
    x = probe_input(m.shape)
    res = {"model": name, "batch": m.shape[0], "input_nhwc": list(m.shape), "info": m.info(), "check": check(name, m, x)}
    for _ in range(warmup):
        m.set_input(x); m.run(); m.get(); m.release()
    ts, tr, tg, tt = [], [], [], []
    s = Sampler(); s.start()
    for _ in range(iters):
        a = time.perf_counter(); m.set_input(x)
        b = time.perf_counter(); m.run()
        c = time.perf_counter(); m.get()
        d = time.perf_counter(); m.release()
        e = time.perf_counter()
        ts.append((b - a) * 1e3); tr.append((c - b) * 1e3); tg.append((e - c) * 1e3); tt.append((e - a) * 1e3)
    s.stop = True; s.join()
    m.close()
    res.update({"iters": iters, "warmup": warmup, "inputs_set_ms": stats(ts), "run_ms": stats(tr),
                "outputs_get_release_ms": stats(tg), "total_ms": stats(tt),
                "run_ms_per_crop_p50": round(float(np.percentile(tr, 50)) / m.shape[0], 3),
                "total_ms_per_crop_p50": round(float(np.percentile(tt, 50)) / m.shape[0], 3),
                "crops_per_s_at_total_p50": round(1000.0 * m.shape[0] / float(np.percentile(tt, 50)), 1),
                **s.summary()})
    return res


def pace_one(path, rates, secs):
    """Crops arrive at a paced rate; each call embeds one batch (batch-N models take N crops per call).
    No catch-up bursts: a late call starts immediately and the schedule moves on."""
    name = os.path.basename(path)
    m = open_model(path)
    x = probe_input(m.shape); bsz = m.shape[0]
    for _ in range(10):
        m.set_input(x); m.run(); m.get(); m.release()
    out = []
    for r in rates:
        lat, late, n = [], [], 0
        period = None if r == "max" else bsz / float(r)
        s = Sampler(); s.start()
        t0 = time.perf_counter(); nxt = t0; end = t0 + secs
        while True:
            now = time.perf_counter()
            if now >= end:
                break
            if period is not None and now < nxt:
                time.sleep(min(nxt - now, end - now)); continue
            if period is not None:
                late.append((now - nxt) * 1e3)
            a = time.perf_counter()
            m.set_input(x); m.run(); m.get(); m.release()
            lat.append((time.perf_counter() - a) * 1e3); n += 1
            if period is not None:
                nxt = max(nxt + period, a)  # no bursts after a stall
        el = time.perf_counter() - t0
        s.stop = True; s.join()
        out.append({"target_crops_per_s": r, "seconds": round(el, 2), "calls": n,
                    "achieved_crops_per_s": round(n * bsz / el, 2), "latency_ms": stats(lat),
                    "start_lateness_ms": stats(late), "loadavg_end": read("/proc/loadavg"), **s.summary()})
        print(f"  pace {name} {r!s:>4}/s -> {out[-1]['achieved_crops_per_s']:7.2f}/s  "
              f"p50 {out[-1]['latency_ms']['p50']:.2f} p99 {out[-1]['latency_ms']['p99']:.2f} ms  "
              f"npu {out[-1]['npu_load_mean']}", flush=True)
    m.close()
    return {"model": name, "batch": bsz, "secs_per_rate": secs, "rates": out}


def main():
    args = sys.argv[1:]
    if not args or args[0] not in ("bench", "pace", "all"):
        raise SystemExit(__doc__)
    cmd, opt, pos, i = args[0], {}, [], 1
    while i < len(args):
        if args[i].startswith("--"):
            opt[args[i][2:]] = args[i + 1]; i += 2
        else:
            pos.append(args[i]); i += 1
    if not FAKE:
        load_lib()
    models = pos or sorted(glob.glob(os.path.join(HERE, "models", "*.rknn")))
    iters, warmup = int(opt.get("iters", 300)), int(opt.get("warmup", 30))
    rates = [r if r == "max" else float(r) for r in opt.get("rates", "5,10,20,40,max").split(",")]
    secs = float(opt.get("secs", 15))
    od = opt.get("out-dir", ".")
    os.makedirs(od, exist_ok=True)
    env0 = environment()
    print("env:", json.dumps({k: env0[k] for k in ("machine", "loadavg", "rknpu_load", "rknpu_version", "rknpu_freq")}), flush=True)
    doc = {"env_start": env0, "bench": [], "pace": []}
    if cmd in ("bench", "all"):
        for p in models:
            try:
                r = bench_one(p, iters, warmup)
                print(f"bench {r['model']:30} b{r['batch']} run p50 {r['run_ms']['p50']:7.2f} p99 {r['run_ms']['p99']:7.2f}  "
                      f"set {r['inputs_set_ms']['p50']:.2f} get {r['outputs_get_release_ms']['p50']:.2f}  "
                      f"per-crop {r['total_ms_per_crop_p50']:.2f} ms  npu {r['npu_load_mean']}  check {r['check'].get('cos_vs_sim')}",
                      flush=True)
            except Exception as e:
                r = {"model": os.path.basename(p), "error": f"{type(e).__name__}: {e}"}
                print("bench", r, flush=True)
            doc["bench"].append(r)
    if cmd in ("pace", "all"):
        pm = models if (cmd == "pace" and pos) else [p for p in models if os.path.basename(p) in PACE_SET]
        for p in pm:
            try:
                doc["pace"].append(pace_one(p, rates, secs))
            except Exception as e:
                doc["pace"].append({"model": os.path.basename(p), "error": f"{type(e).__name__}: {e}"})
                print("pace", doc["pace"][-1], flush=True)
    doc["env_end"] = environment()
    out = opt.get("out") or os.path.join(od, f"npu_{cmd}.json")
    with open(out, "w") as f:
        json.dump(doc, f, indent=1)
    print("wrote", out, flush=True)


if __name__ == "__main__":
    main()
