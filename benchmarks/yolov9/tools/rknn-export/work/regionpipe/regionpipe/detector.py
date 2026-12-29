"""Detection backends. All take uint8 RGB images of the model's square input size (HWC) and return, per image, an
[N, 6] float32 array of rows (score, class_id, x1, y1, x2, y2) in model-input pixels, score-descending: the contract
of Rockchip's exYoloPostProcess operator as compiled into the card models (K = 512 rows, unused rows zero; only the
used rows are returned here).

  OnnxBackend   float "_cut" ONNX on the host (onnxruntime); the operator's rules applied in numpy.
  CardBackend   the RK1820 card through rknn3lite: K one-core contexts (masks 1 << i), one worker per context,
                images dispatched from a shared queue (whichever context is free takes the next image).
  FakeBackend   scripted detections, for tests.

`submit(images)` starts the work and returns a handle whose `result()` waits; `detect(images)` does both.
"""
import os
import queue
import threading
import time
import traceback

import numpy as np

CONF, IOU, K = 0.25, 0.7, 512


# ---------------------------------------------------------------- exYoloPostProcess rules (host)
def _iou_one(b, rest):
    lt = np.maximum(b[:2], rest[:, :2])
    rb = np.minimum(b[2:], rest[:, 2:])
    inter = np.clip(rb - lt, 0, None).prod(axis=1)
    ua = (b[2] - b[0]) * (b[3] - b[1]) + (rest[:, 2] - rest[:, 0]) * (rest[:, 3] - rest[:, 1]) - inter
    return np.where(ua > 0, inter / np.maximum(ua, 1e-9), 0.0)


def op_rules(pp_sum, pp_cls, pp_box, conf=CONF, iou=IOU, k=K):
    """The operator's semantics, as the toolkit's numpy reference (work/mit/pp/NOTES.md): one class per anchor
    (argmax); keep if clip(sum) > conf and score >= conf; score-descending stable sort; class-wise greedy suppression
    at IoU > iou; at most k rows. Inputs [1,1,1,N], [1,nc,1,N], [1,4,1,N]."""
    sums = pp_sum.reshape(-1)
    cls = pp_cls[0, :, 0, :]
    box = pp_box[0, :, 0, :].T.astype(np.float32)
    s = cls.max(axis=0)
    c = cls.argmax(axis=0)
    idx = np.nonzero((sums > conf) & (s >= conf))[0]
    idx = idx[np.argsort(-s[idx], kind="stable")]
    keep = []
    alive = np.ones(len(idx), bool)
    for a in range(len(idx)):
        if not alive[a]:
            continue
        keep.append(idx[a])
        if len(keep) == k:
            break
        rest = np.nonzero(alive[a + 1:])[0] + a + 1
        if rest.size:
            same = c[idx[rest]] == c[idx[a]]
            if same.any():
                ov = _iou_one(box[idx[a]], box[idx[rest[same]]])
                alive[rest[same][ov > iou]] = False
    keep = np.asarray(keep, np.int64)
    return np.concatenate([s[keep, None], c[keep, None].astype(np.float32), box[keep]], axis=1).astype(np.float32)


class _Done:
    def __init__(self, value):
        self.value = value

    def result(self):
        return self.value


class Backend:
    input_size = 320
    name = "backend"

    def submit(self, images):
        return _Done(self.detect(images))

    def detect(self, images):
        return self.submit(images).result()

    def close(self):
        pass

    def stats(self):
        return {}


# ---------------------------------------------------------------- host
class OnnxBackend(Backend):
    """Float `_cut` model (outputs pp_sum, pp_cls, pp_box) with onnxruntime on the CPU."""

    def __init__(self, path, threads=12):
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads = threads, 1
        self.sess = ort.InferenceSession(path, o, providers=["CPUExecutionProvider"])
        inp = self.sess.get_inputs()[0]
        self.in_name = inp.name
        self.input_size = int(inp.shape[-1])
        self.out_names = [o.name for o in self.sess.get_outputs()]
        assert self.out_names == ["pp_sum", "pp_cls", "pp_box"], f"{path}: not a _cut model: {self.out_names}"
        self.name = os.path.basename(path)
        self.n, self.secs = 0, 0.0

    def detect(self, images):
        out = []
        for img in images:
            assert img.shape == (self.input_size, self.input_size, 3) and img.dtype == np.uint8, img.shape
            x = np.ascontiguousarray(img.transpose(2, 0, 1)[None], dtype=np.float32) / 255.0
            t = time.perf_counter()
            s, c, b = self.sess.run(self.out_names, {self.in_name: x})
            out.append(op_rules(s, c, b))
            self.secs += time.perf_counter() - t
            self.n += 1
        return out

    def stats(self):
        return {"passes": self.n, "ms_per_pass": round(1000 * self.secs / max(self.n, 1), 2)}


class FakeBackend(Backend):
    """script(call_index, image_index, image) -> rows [[score, cls, x1, y1, x2, y2], ...] in model pixels; or a
    dict mapping a key to rows, where key(image) picks the entry (default: no detections)."""

    def __init__(self, script=None, input_size=320):
        self.script = script or (lambda *a: [])
        self.input_size = input_size
        self.calls = []

    def detect(self, images):
        out = []
        for i, img in enumerate(images):
            rows = self.script(len(self.calls), i, img)
            out.append(np.asarray(rows, np.float32).reshape(-1, 6))
        self.calls.append(len(images))
        return out


# ---------------------------------------------------------------- RK1820 card through rknn3lite
# Everything that depends on the on-board Python API is in these small functions.
def card_open(rknn_path, weight_path, core_mask, verbose=False):
    """load_rknn -> init_runtime(target='rk1820', core_mask). Returns the RKNN3Lite object; raises with the return
    code otherwise (rknn3lite prints its own error lines to the log)."""
    from rknn3lite.api import RKNN3Lite
    r = RKNN3Lite(verbose=verbose)
    ret = r.load_rknn(model_path=rknn_path, weight_path=weight_path)
    if ret != 0:
        raise RuntimeError(f"load_rknn({rknn_path}, {weight_path}) returned {ret}")
    ret = r.init_runtime(target="rk1820", core_mask=core_mask)
    if ret != 0:
        r.release()
        raise RuntimeError(f"init_runtime(target='rk1820', core_mask=0x{core_mask:x}) returned {ret}")
    return r


def card_input_size(r, fallback=None):
    """Square input side from the first input's attributes (NHWC or NCHW logical shape). The attributes are
    ctypes RKNN3TensorAttr structs per the examples (shape[], n_dims); a dict is accepted too. Falls back to the
    `_320` / `_640` in the model file name when the query fails."""
    try:
        a = r.get_inputs_tensor_attr()[0]
        if isinstance(a, dict):
            shape = [int(v) for v in a.get("shape", a.get("dims"))]
        else:
            shape = [int(a.shape[i]) for i in range(a.n_dims)]
        return shape[1] if shape[-1] in (3, 4) else shape[-1]
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        if fallback:
            print(f"input size from the file name: {fallback}")
            return fallback
        raise


def size_from_name(path):
    for s in (320, 416, 480, 640):
        if f"_{s}" in os.path.basename(path):
            return s
    return None


def card_run(r, img):
    """One uint8 RGB HWC image -> [N, 6] float32 live rows. The model takes uint8 NHWC (converted with input_attrs
    uint8/NHWC, mean 0, std 255) and returns one tensor [1, 512, 6] (float16 in the compiled model)."""
    outs = r.inference(inputs=[np.ascontiguousarray(img[None])], data_format=["nhwc"])
    if outs is None:
        raise RuntimeError("inference returned None (see the rknn3lite log lines above)")
    rows = np.asarray(outs[0], dtype=np.float32).reshape(-1, 6)
    return rows[rows[:, 0] > 0]


def card_close(r):
    try:
        r.release()
    except Exception:  # noqa: BLE001 - shutting down
        traceback.print_exc()


class _Batch:
    def __init__(self, n):
        self.out = [None] * n
        self.err = None
        self.left = n
        self.cv = threading.Condition()

    def put(self, i, rows=None, err=None):
        with self.cv:
            if err is not None and self.err is None:
                self.err = err
            self.out[i] = rows
            self.left -= 1
            if self.left == 0:
                self.cv.notify_all()

    def result(self):
        with self.cv:
            while self.left:
                self.cv.wait()
        if self.err is not None:
            raise RuntimeError(f"card inference failed: {self.err}")
        return self.out


def masks_for(n, first_core=0):
    return [1 << ((first_core + i) % 8) for i in range(n)]


class CardBackend(Backend):
    """K contexts, one per core mask, each its own RKNN3Lite object with the same .rknn/.weight, created, used and
    released in its own worker thread. rknn3lite calls librknn3_api through ctypes.CDLL (rknn3lite/api/rknn3_types.py
    and the compiled rknn3_runtime module), and ctypes releases the GIL for the duration of each foreign call, so
    the K blocking rknn3_run calls overlap; the numpy packing around them holds the GIL briefly.
    With processes=True each context runs in its own process instead (multiprocessing, images through shared
    memory) for the case that threads turn out to serialize on the board."""

    def __init__(self, rknn_path, weight_path=None, contexts=8, masks=None, processes=False, verbose=False):
        self.rknn = os.path.abspath(rknn_path)
        self.weight = os.path.abspath(weight_path or rknn_path[:-5] + ".weight")
        self.masks = list(masks) if masks else masks_for(contexts)
        self.name = os.path.basename(rknn_path)
        self.processes = processes
        self.n = [0] * len(self.masks)
        self.busy = [0.0] * len(self.masks)
        self.q = queue.Queue()
        self.ready = queue.Queue()
        self.workers = []
        target = self._proc_worker if processes else self._worker
        for i, m in enumerate(self.masks):
            th = threading.Thread(target=target, args=(i, m, verbose), daemon=True, name=f"card-{m:#04x}")
            th.start()
            self.workers.append(th)
        sizes, errors = [], []
        for _ in self.masks:
            ok, v = self.ready.get()
            (sizes if ok else errors).append(v)
        if errors:
            self.close()
            raise RuntimeError("card contexts failed to open:\n" + "\n".join(errors))
        assert len(set(sizes)) == 1, sizes
        self.input_size = sizes[0]

    def _worker(self, i, mask, verbose):
        try:
            r = card_open(self.rknn, self.weight, mask, verbose)
            self.ready.put((True, card_input_size(r, size_from_name(self.rknn))))
        except Exception as e:  # noqa: BLE001 - reported to the constructor
            self.ready.put((False, f"mask {mask:#04x}: {type(e).__name__}: {e}\n{traceback.format_exc()}"))
            return
        try:
            while True:
                job = self.q.get()
                if job is None:
                    break
                batch, j, img = job
                t = time.perf_counter()
                try:
                    rows = card_run(r, img)
                    batch.put(j, rows)
                except Exception as e:  # noqa: BLE001 - handed to the caller
                    batch.put(j, err=f"mask {mask:#04x}: {type(e).__name__}: {e}")
                self.busy[i] += time.perf_counter() - t
                self.n[i] += 1
        finally:
            card_close(r)

    def _proc_worker(self, i, mask, verbose):
        """Thread that feeds one worker process: same queue discipline, inference in the child."""
        import multiprocessing as mp
        from multiprocessing import shared_memory
        ctx = mp.get_context("spawn")
        shm = shared_memory.SharedMemory(create=True, size=1024 * 1024 * 3)  # one image up to 1024x1024x3
        conn, child = ctx.Pipe()
        p = ctx.Process(target=_card_process, args=(child, shm.name, self.rknn, self.weight, mask, verbose),
                        daemon=True)
        p.start()
        msg = conn.recv()
        if msg[0] != "ok":
            self.ready.put((False, f"mask {mask:#04x} (process): {msg[1]}"))
            p.join(5)
            shm.close()
            shm.unlink()
            return
        self.ready.put((True, msg[1]))
        try:
            while True:
                job = self.q.get()
                if job is None:
                    conn.send(None)
                    break
                batch, j, img = job
                t = time.perf_counter()
                np.ndarray(img.shape, np.uint8, buffer=shm.buf)[...] = img
                conn.send(img.shape)
                kind, val = conn.recv()
                if kind == "ok":
                    batch.put(j, val)
                else:
                    batch.put(j, err=f"mask {mask:#04x} (process): {val}")
                self.busy[i] += time.perf_counter() - t
                self.n[i] += 1
        finally:
            p.join(10)
            shm.close()
            shm.unlink()

    def submit(self, images):
        batch = _Batch(len(images))
        for j, img in enumerate(images):
            assert img.shape == (self.input_size, self.input_size, 3) and img.dtype == np.uint8, img.shape
            self.q.put((batch, j, img))
        return batch

    def close(self):
        for _ in self.workers:
            self.q.put(None)
        for th in self.workers:
            th.join(10)
        self.workers = []

    def stats(self):
        return {"contexts": [f"{m:#04x}" for m in self.masks], "passes": list(self.n),
                "busy_ms_per_pass": [round(1000 * b / max(n, 1), 2) for b, n in zip(self.busy, self.n)]}


def _card_process(conn, shm_name, rknn, weight, mask, verbose):
    """Child process: one context; images arrive in shared memory, rows go back through the pipe."""
    from multiprocessing import shared_memory
    shm = shared_memory.SharedMemory(name=shm_name)
    try:
        r = card_open(rknn, weight, mask, verbose)
        conn.send(("ok", card_input_size(r, size_from_name(rknn))))
    except Exception as e:  # noqa: BLE001
        conn.send(("err", f"{type(e).__name__}: {e}\n{traceback.format_exc()}"))
        shm.close()
        return
    try:
        while True:
            shape = conn.recv()
            if shape is None:
                break
            try:
                img = np.ndarray(shape, np.uint8, buffer=shm.buf).copy()
                conn.send(("ok", card_run(r, img)))
            except Exception as e:  # noqa: BLE001
                conn.send(("err", f"{type(e).__name__}: {e}"))
    finally:
        card_close(r)
        shm.close()


def process_cpu_children():
    """CPU seconds of finished child processes (process mode); os.times covers waited-for children."""
    t = os.times()
    return t.children_user + t.children_system
