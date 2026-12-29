#!/usr/bin/env python3
"""Summarise one capacity cell into one JSON line (<results>.jsonl) and one text line (<results>.txt).

  parse.py <cell dir> <rk-cell run dir[,second run dir]> <results path without extension>

Steady window: the embedder's run minus its first 10 s (embed cells), or engine-ready + 20 s to
ready + CELL_SECONDS (baseline cells). NPU load, temperature, detector-container cores, machine
cores and load average are read inside that window. Engine latency is the `infer latency` 100-pass
windows (backend.run only) after the first two; `p50_ms` is the harness's whole-pass figure.
"""
import json, os, re, statistics as st, sys

cell, rks, res = sys.argv[1], sys.argv[2].split(","), sys.argv[3]


def kv(line):
    return dict(x.split("=", 1) for x in line.split() if "=" in x)


meta = {}
for l in open(os.path.join(cell, "meta")):
    meta.update(kv(l))
secs = int(meta["seconds"])
# One rk-cell run per detector container: rkcell.txt (one container) or rkcell-a/-b.txt (two-model cell).
rkfiles = sorted(f for f in os.listdir(cell) if f.startswith("rkcell") and f.endswith(".txt"))


def read_rk(rk, rkfile, prefix):
    out = open(os.path.join(rk, "out.log"), errors="replace").read() if os.path.isdir(rk) else ""
    txt = open(os.path.join(cell, rkfile), errors="replace").read() if rkfile else ""
    m = re.search(r"^cell \S+ streams=\S+ rc=(\S+)", txt, re.M)
    c = {"rk_run": os.path.basename(rk), "rc": m.group(1) if m else "?", "cams": []}
    for m in re.finditer(r"stats (\S+)/decoder=%\{.*?sampled: (\d+), emitted: (\d+), replaced: (\d+)\}", out):
        c["cams"].append({"cam": prefix + m.group(1)[-2:].lstrip("-"), "sampled": int(m.group(2)),
                          "emitted": int(m.group(3)), "replaced": int(m.group(4))})
    c["win"] = [(float(x), float(y)) for x, y in re.findall(r"infer latency: backend=\S+ n=\d+ p50=([\d.]+)ms p95=([\d.]+)ms", out)]
    m = re.search(r"engine n=1 health=\S+ p50_ms=([\d.]+) inferences=(\d+)", out)
    c["eng_p50"], c["infs"] = (float(m.group(1)), int(m.group(2))) if m else (None, None)
    m = re.search(r"result streams=\d+ .*total_obs=(\d+) min_obs=(\d+) max_obs=(\d+)", out)
    c["obs"] = [int(m.group(i)) for i in (1, 2, 3)] if m else None
    c["backend"] = sorted(set(re.findall(r"infer latency: backend=(\S+)", out)))
    m = re.search(r"summary \S* t=\d+s streams=\d+ observations=(\d+) objects=(\d+)", out)
    c["objects"] = int(m.group(2)) if m else None
    m = re.search(r"profile=(\S+) input size=(\S+)", out)
    c["profile"], c["input_size"] = (m.group(1), m.group(2)) if m else (None, None)
    return c


conts = [read_rk(rk, rkfiles[i] if i < len(rkfiles) else None, "" if len(rks) == 1 else "abcd"[i] + ":")
         for i, rk in enumerate(rks)]
rk = rks[0]
rc = "0" if all(c["rc"] == "0" for c in conts) else ",".join(c["rc"] for c in conts)
cams = [x for c in conts for x in c["cams"]]
win = [w for c in conts for w in c["win"]]
steady = [w for c in conts for w in (c["win"][2:] if len(c["win"]) > 3 else c["win"])]
eng_p50, infs = conts[0]["eng_p50"], sum(c["infs"] or 0 for c in conts)
obs = conts[0]["obs"]
backend = sorted(set(b for c in conts for b in c["backend"]))
objects = sum(c["objects"] for c in conts) if all(c["objects"] is not None for c in conts) else None
profile = "+".join(str(c["profile"]) for c in conts)
insize = "+".join(str(c["input_size"]) for c in conts)

emb = None
ep = os.path.join(cell, "embed.json")
if os.path.exists(ep):
    emb = json.load(open(ep))
ready = int(meta["ready"]) if meta.get("ready", "-") not in ("-", "") else None
gpu = None
gp = os.path.join(cell, "gpu.jsonl")
if os.path.exists(gp):
    for l in open(gp):
        try:
            d = json.loads(l)
        except ValueError:
            continue
        if d.get("kind") == "paced":
            gpu = d
if gpu and meta.get("gstart") and meta.get("gend"):
    w0, w1 = int(meta["gstart"]) + 14, int(meta["gend"]) - 2
elif emb:
    w0, w1 = emb["start_epoch"] + 10, emb["end_epoch"] - 1
elif ready:
    w0, w1 = ready + 20, ready + secs
else:
    w0 = w1 = None

npu, temp, freq, memav = [], [], [], []
for i, (c, rkd) in enumerate(zip(conts, rks)):
    cpu, rss = [], []
    sp = os.path.join(rkd, "samples.log")
    if os.path.exists(sp) and w0:
        for l in open(sp):
            p = l.split()
            if not p or not p[0].isdigit():
                continue
            t, d = int(p[0]), kv(l)
            if not (w0 <= t <= w1):
                continue
            if i == 0 and d.get("npu", "-").isdigit():
                npu.append(int(d["npu"]))
            if i == 0 and d.get("temp", "-").lstrip("-").isdigit():
                temp.append(int(d["temp"]) / 1000)
            if i == 0 and d.get("freq", "-").isdigit():
                freq.append(int(d["freq"]) / 1e6)
            if i == 0 and d.get("memavail", "-").isdigit():
                memav.append(int(d["memavail"]))
            if d.get("rss", "-").isdigit():
                rss.append(int(d["rss"]))
            if "," in d.get("cpu", ""):
                u, s_ = d["cpu"].split(",")
                cpu.append((t, int(u) + int(s_)))
    c["cores"] = round((cpu[-1][1] - cpu[0][1]) / 100 / (cpu[-1][0] - cpu[0][0]), 3) if len(cpu) >= 2 and cpu[-1][0] > cpu[0][0] else None
    c["rss_max_kb"] = max(rss) if rss else None
det_cores = round(sum(c["cores"] for c in conts), 3) if all(c["cores"] is not None for c in conts) else None
mp = os.path.join(cell, "mem.log")
if os.path.exists(mp) and w0:
    memav = [int(l.split()[1]) for l in open(mp) if len(l.split()) == 2 and l.split()[1].isdigit() and w0 <= int(l.split()[0]) <= w1] or memav

hs, la, gu = [], [], []
if w0:
    for l in open(os.path.join(cell, "host.log")):
        p = l.split()
        if len(p) < 12 or p[0] != "T":
            continue
        t = int(p[1])
        if not (w0 <= t <= w1):
            continue
        v = [int(x) for x in p[3:13] if x.isdigit()]
        tot, idle = sum(v[:8]), v[3] + v[4]
        hs.append((tot, idle))
        if "L" in p:
            la.append(float(p[p.index("L") + 1]))
        if "G" in p and p.index("G") + 1 < len(p) and p[p.index("G") + 1].isdigit():
            gu.append(int(p[p.index("G") + 1]))
mach = round((1 - (hs[-1][1] - hs[0][1]) / (hs[-1][0] - hs[0][0])) * 4, 3) if len(hs) >= 2 and hs[-1][0] > hs[0][0] else None

rate = round(st.mean(c["sampled"] for c in cams) / secs, 3) if cams else None
replaced = sum(c["replaced"] for c in cams) if cams else None
clean = bool(cams) and replaced == 0 and rc == "0"
p50m = round(st.median(a for a, _ in steady), 1) if steady else None
p95m = round(st.median(b for _, b in steady), 1) if steady else None
p95x = round(max(b for _, b in steady), 1) if steady else None
npu_mean = round(st.mean(npu), 1) if npu else None
flags = []
if meta["rung"] == "s640" and p50m and p50m > 300 and npu_mean is not None and npu_mean < 40:
    flags.append("WEDGE")
if p50m and p50m > 300 and npu_mean is not None and npu_mean < 20:
    flags.append("WEDGE")  # any rung: long passes with an idle NPU = CPU fallback
if objects == 0:
    flags.append("NO-DETECTIONS")
if meta["rung"] == "s640" and int(meta["cams"]) == 1 and meta["embed"] == "none" and p50m and p50m > 250:
    flags.append("WEDGE")
if "rknn" not in backend:
    flags.append("NOT-RKNN")
if rc != "0" or not cams:
    flags.append("FAILED")
if meta.get("memstop"):
    flags.append("MEMSTOP")

doc = {"id": meta["id"], "rung": meta["rung"], "cams": int(meta["cams"]), "sample_fps": int(meta["fps"]),
       "embed": meta["embed"], "people": int(meta["people"]), "rc": rc, "clean": clean, "flags": flags,
       "rate_per_cam": rate, "replaced_total": replaced, "per_cam": cams, "obs": obs,
       "engine_p50_ms": eng_p50, "inferences": infs, "infer_p50_ms": p50m, "infer_p95_ms": p95m,
       "infer_p95_max_ms": p95x, "infer_windows": win,
       "npu_mean": npu_mean, "npu_n": len(npu), "temp_max": max(temp) if temp else None,
       "cpu0_ghz_mean": round(st.mean(freq), 2) if freq else None, "det_cores": det_cores, "machine_cores": mach,
       "load1_mean": round(st.mean(la), 2) if la else None, "load1_max": max(la) if la else None,
       "objects": objects, "profile": profile, "input_size": insize,
       "gpu_util_mean": round(st.mean(gu), 1) if gu else None, "gpu_util_n": len(gu),
       "gov": meta.get("gov"), "npu_gov": meta.get("npu_gov"), "window": [w0, w1], "ready": ready,
       "image": meta.get("image"), "rk_run": ",".join(os.path.basename(r) for r in rks),
       "memavail_min_kb": min(memav) if memav else None,
       "containers": [{k: c[k] for k in ("rk_run", "rc", "cams", "eng_p50", "objects", "profile", "input_size",
                                          "cores", "rss_max_kb")} | {
           "replaced": sum(x["replaced"] for x in c["cams"]),
           "infer_p50_ms": round(st.median(a_ for a_, _ in (c["win"][2:] if len(c["win"]) > 3 else c["win"])), 1) if c["win"] else None,
           "infer_p95_ms": round(st.median(b_ for _, b_ in (c["win"][2:] if len(c["win"]) > 3 else c["win"])), 1) if c["win"] else None}
           for c in conts]}
if emb:
    doc["emb"] = {k: emb.get(k) for k in ("backend", "target_crops_per_s", "achieved_crops_per_s", "achieved_ratio",
                                          "events_per_s_target", "per_event", "events", "crops", "crop_ms", "event_ms",
                                          "start_late_ms", "events_late_over_period", "cpu_cores", "init_s",
                                          "seconds", "start_epoch", "end_epoch")}
elif gpu:
    tgt = float(meta["events_per_s"]) * int(meta["people"])
    ach = gpu["events"] * gpu["P"] / gpu["wall_s"] if gpu["wall_s"] else None
    doc["emb"] = {"backend": "gpu", "target_crops_per_s": round(tgt, 2),
                  "achieved_crops_per_s": round(ach, 2) if ach is not None else None,
                  "achieved_ratio": round(ach / tgt, 3) if ach and tgt else None,
                  "events_per_s_target": float(meta["events_per_s"]), "per_event": gpu["P"], "events": gpu["events"],
                  "event_ms": {"p50": gpu["lat_p50_ms"], "p95": gpu["lat_p95_ms"], "max": gpu["lat_max_ms"]},
                  "crop_ms": None, "cpu_cores": gpu["cores_avg"], "cpu_ms_per_crop": gpu["cpu_ms_per_crop"],
                  "seconds": gpu["wall_s"], "load_ms": gpu.get("load_ms"), "start_epoch": meta.get("gstart"),
                  "end_epoch": meta.get("gend")}
elif meta["embed"] != "none":
    doc["emb"] = {"error": "no embed.json", "log": open(os.path.join(cell, "embed.log"), errors="replace").read()[-400:]
                  if os.path.exists(os.path.join(cell, "embed.log")) else None}
    flags.append("EMBED-FAILED")

with open(res + ".jsonl", "a") as f:
    f.write(json.dumps(doc) + "\n")
e = doc.get("emb") or {}
cm = e.get("crop_ms") or {}
line = (f"CELL {doc['id']} rc={rc} clean={int(clean)} rate={rate} replaced={replaced} "
        f"rep_per_cam={','.join(str(c['replaced']) for c in cams)} eng_p50={eng_p50} inf_p50={p50m} inf_p95={p95m} "
        f"npu={npu_mean} det_cores={det_cores} mach_cores={mach} load1={doc['load1_mean']} temp={doc['temp_max']} "
        f"gov={doc['gov']} emb_target={e.get('target_crops_per_s')} emb_ach={e.get('achieved_crops_per_s')} "
        f"emb_p50={cm.get('p50')} emb_p95={cm.get('p95')} emb_p99={cm.get('p99')} emb_cores={e.get('cpu_cores')} "
        f"ev_p50={(e.get('event_ms') or {}).get('p50')} ev_p95={(e.get('event_ms') or {}).get('p95')} "
        f"gpu_util={doc['gpu_util_mean']} objects={objects} memavail_min={doc['memavail_min_kb']} "
        + ("".join(f"[{c['rk_run'].split('-')[-3] if len(conts) > 1 else 'c'}: rep={c['replaced']} p50={c['infer_p50_ms']} "
                   f"p95={c['infer_p95_ms']} cores={c['cores']} rss={c['rss_max_kb']} in={c['input_size']}] "
                   for c in doc['containers']) if len(conts) > 1 else "") +
        f"flags={','.join(flags) or '-'}")
with open(res + ".txt", "a") as f:
    f.write(line + "\n")
print(line)
