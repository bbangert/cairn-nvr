#!/usr/bin/env python3
"""Experiment 3: Cairn's tracker (this worktree + combined/source.diff) over
real-detector trees, scored with TrackEval.

Trees: WORK/trees/<rung>/<ds>/<label>/<Seq>/ with the gt tree's seqinfo.ini and
the rung's cached detections resampled onto the same frame axis
(keep native frame f when (f - 1) % n == 0, renumber (f - 1) // n + 1;
n = native fps / tree fps, convert/resample.py's rule, the tracker-rate gt).
MOT17 sequences carry the -FRCNN suffix only so the existing gt trees match;
the detections are this rung's.

Cells (flags verbatim from combined/ccells.py): spine, K_H0.3_0.2, F
(= F_int8: KHs2_B with the INT8 OSNet sidecar). Floors: `--min-score M` (the
stage-one / stage-two split) and `--det-min D` (dropped before the tracker);
descriptors go to stage-one boxes only (score >= M), as in the combined runs.

Resumable at every level: tree, sidecar, preds (all <seq>.txt present),
TrackEval detail (detailed.csv). matrix.csv is rewritten after each scored run.

  python -I track.py --rungs v9-s --datasets mot17 --rates t5 --cells F --floors m0.25d0.1
MOT17 `native` is each sequence's own rate (30 fps; MOT17-05 14, MOT17-13 25), listed as 30.
"""
from __future__ import annotations
import argparse, configparser, csv, os, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMB = Path(str(Path(__file__).resolve().parents[1] / "combined"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(COMB))
import numpy as np  # noqa: E402
import cagg  # noqa: E402
from ccells import CELLS as CCELLS  # noqa: E402

DATA = Path("/workspaces/cairn-nvr/tools/mot-bench/data")
ROOT = DATA.parent
WORK = DATA / "work/lowfps/e2e-detectors"
REPO = HERE.parents[4]
PY = str(ROOT / ".venv/bin/python")
OUTCSV = HERE / "matrix.csv"
MOT17 = ["MOT17-02", "MOT17-04", "MOT17-05", "MOT17-09", "MOT17-10", "MOT17-11", "MOT17-13"]
RATES = {"mot17": ["native", "t10", "t5", "t3", "t2", "t1", "t05"], "pp22": ["native", "t3", "t2", "t1", "t05"]}
FPS = {("mot17", "native"): 30, ("mot17", "t10"): 10, ("mot17", "t5"): 5, ("mot17", "t3"): 3, ("mot17", "t2"): 2, ("mot17", "t1"): 1, ("mot17", "t05"): 0.5, ("pp22", "t05"): 0.5,
       ("pp22", "native"): 5, ("pp22", "t3"): 2.5, ("pp22", "t2"): 1.67, ("pp22", "t1"): 1}
# follow-up: 4:3 centre crops of the 16:9 sources (crop43 in det.py; gt by make_crop.py)
for _b in ("mot17", "pp22"):
    RATES[_b + "c"] = RATES[_b]
    for _l in RATES[_b]:
        FPS[(_b + "c", _l)] = FPS[(_b, _l)]
CELLS = {"spine": (CCELLS["spine"]["flags"], False),
         "K": (CCELLS["K_H0.3_0.2"]["flags"], False),
         "F": (CCELLS["F_int8"]["flags"], True),
         "F_noemb": (CCELLS["F_int8"]["flags"], False)}
KEYS = ["rung", "floor", "dataset", "rate", "fps", "cell", "split", "n", "HOTA", "DetA", "AssA", "LocA", "IDF1",
        "MOTA", "IDSW"]


def parse_floor(tag):
    m, d = tag[1:].split("d")
    return float(m), float(d)


def pp22_seqs():
    return sorted(p.name for p in (DATA / "work/lowfps/appearance/pp22_frames").iterdir())


def base_ds(ds):
    return ds[:-1] if ds.endswith("c") else ds


def seqs(ds):
    return [f"{s}-FRCNN" for s in MOT17] if base_ds(ds) == "mot17" else pp22_seqs()


def gt_root(ds, label):
    if ds.endswith("c"):  # 4:3 crops: every rate's gt cut by make_crop.py
        return WORK / "gt" / ds / label
    if label == "t05":  # 0.5 fps: resampled here by make_gt05.py (tracker-rate has no such tree)
        return WORK / "gt" / ds / label
    if label == "native":
        return DATA / ("trackeval_gt/data/gt/mot_challenge" if ds == "mot17" else "personpath22/trackeval")
    return DATA / "work/lowfps/tracker-rate/gt" / ds / label


def bench(ds):
    return ("MOT17", "train") if base_ds(ds) == "mot17" else ("PP22", "test")


def gt_seq_dir(ds, label, name):
    b, s = bench(ds)
    return gt_root(ds, label) / f"{b}-{s}" / name


def info(p):
    c = configparser.ConfigParser(); c.optionxform = str; c.read(p)
    return float(c["Sequence"]["frameRate"]), int(c["Sequence"]["seqLength"])


def det_file(rung, ds, name):
    return WORK / "dets" / rung / ds / f"{name.replace('-FRCNN', '')}.txt"


def emb_npz(rung, ds, name):
    return WORK / "emb" / rung / ds / f"{name.replace('-FRCNN', '')}.npz"


def tree(rung, ds, label, name):
    """-> tree dir; also writes lines.npy (det-file line index of each det.txt line)."""
    td = WORK / "trees" / rung / ds / label / name
    if (td / "det/det.txt").exists():
        return td
    nat_fps, _ = info(gt_seq_dir(ds, "native", name) / "seqinfo.ini")
    fps, _ = info(gt_seq_dir(ds, label, name) / "seqinfo.ini")
    n = int(round(nat_fps / fps))
    out, idx = [], []
    for i, line in enumerate(det_file(rung, ds, name).read_text().splitlines()):
        if not line.strip():
            continue
        f = line.split(",")
        fr = int(f[0])
        if (fr - 1) % n:
            continue
        f[0] = str((fr - 1) // n + 1)
        out.append(",".join(f)); idx.append(i)
    (td / "det").mkdir(parents=True, exist_ok=True)
    shutil.copy(gt_seq_dir(ds, label, name) / "seqinfo.ini", td / "seqinfo.ini")
    np.save(td / "lines.npy", np.array(idx, np.int64))
    tmp = td / "det/det.part"
    tmp.write_text("\n".join(out) + ("\n" if out else ""))
    tmp.rename(td / "det/det.txt")
    return td


def sidecar(rung, ds, label, name, min_score):
    out = WORK / "side" / rung / ds / label / f"m{min_score}" / f"{name}.txt"
    if out.exists():
        return out
    import base64
    td = tree(rung, ds, label, name)
    idx = np.load(td / "lines.npy")
    z = np.load(emb_npz(rung, ds, name))
    pos = {int(l): k for k, l in enumerate(z["line"])}
    q = z["q"]
    scores = [float(l.split(",")[6]) for l in (td / "det/det.txt").read_text().splitlines() if l.strip()]
    lines = []
    for i, s in zip(idx, scores):
        k = pos.get(int(i))
        lines.append("" if (k is None or s < min_score) else base64.b64encode(q[k].tobytes()).decode())
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part")
    tmp.write_text("\n".join(lines) + "\n")
    tmp.rename(out)
    return out


BATCH_EVAL = (
    "for line <- String.split(System.get_env(\"MOT_JOBS\"), \"\\n\", trim: true) do "
    "[seq, out | flags] = String.split(line, \"\\t\"); "
    "Mix.Tasks.Cairn.Mot.Track.run([seq, \"--out\", out | flags]) end"
)


def run_batch(lines):
    env = dict(os.environ, MOT_JOBS="\n".join(lines), ELIXIR_ERL_OPTIONS="+S 2:2 +sbwt none",
               MISE_TRUSTED_CONFIG_PATHS=str(REPO))
    r = subprocess.run(["mix", "run", "--no-start", "--no-compile", "--no-deps-check", "-e", BATCH_EVAL], cwd=REPO,
                       env=env, capture_output=True, text=True, timeout=7200)
    return None if r.returncode == 0 else f"FAILED batch: {r.stdout[-400:]} {r.stderr[-800:]}"


def track(rung, ds, label, cell, floor, preds, jobs):
    flags, use_emb = CELLS[cell]
    m, d = parse_floor(floor)
    names = [n for n in seqs(ds) if not (preds / f"{n}.txt").exists()]
    if not names:
        return []
    trees = {n: tree(rung, ds, label, n) for n in names}
    names.sort(key=lambda n: -(trees[n] / "det/det.txt").stat().st_size)

    def line(n):
        f = list(flags) + ["--min-score", str(m), "--det-min", str(d)]
        if use_emb:
            f += ["--emb", str(sidecar(rung, ds, label, n, m))]
        return "\t".join([str(trees[n]), str(preds / f"{n}.txt"), *f])

    groups = [names[i::jobs] for i in range(jobs) if names[i::jobs]]
    lines = [[line(n) for n in g] for g in groups]
    with ThreadPoolExecutor(len(groups)) as pool:
        return [e for e in pool.map(run_batch, lines) if e]


def score(ds, label, run, preds, out):
    if (out / "detailed.csv").exists():
        return
    b, s = bench(ds)
    out.mkdir(parents=True, exist_ok=True)
    name = f"e2e-{run}"
    r = subprocess.run([PY, str(ROOT / "score.py"), "--preds", str(preds), "--tracker-name", name,
                        "--gt-root", str(gt_root(ds, label)), "--benchmark", b, "--split", s, "--out", str(out)],
                       cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"score failed {run}: {r.stdout[-800:]} {r.stderr[-800:]}")
    wr = ROOT / "data/work" / f"{name}-{b}-{s}"
    det = wr / "trackers/mot_challenge" / f"{b}-{s}" / name / "pedestrian_detailed.csv"
    shutil.copy(det, out / "detailed.csv.part")
    (out / "detailed.csv.part").rename(out / "detailed.csv")
    shutil.rmtree(wr, ignore_errors=True)


def run_name(rung, ds, label, cell, floor):
    return f"{rung}-{ds}-{label}-{cell}-{floor}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rungs", nargs="+", required=True)
    ap.add_argument("--datasets", nargs="+", default=["mot17", "pp22"])
    ap.add_argument("--rates", nargs="*", default=None)
    ap.add_argument("--cells", nargs="+", required=True)
    ap.add_argument("--floors", nargs="+", required=True, help="m<min-score>d<det-min>, e.g. m0.25d0.1")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--scorers", type=int, default=2)
    a = ap.parse_args()
    scorer = ThreadPoolExecutor(a.scorers)
    pending, fails = [], []
    for floor in a.floors:
        for rung in a.rungs:
            for ds in a.datasets:
                for label in RATES[ds]:
                    if a.rates and label not in a.rates:
                        continue
                    for cell in a.cells:
                        run = run_name(rung, ds, label, cell, floor)
                        preds = WORK / "preds" / run
                        preds.mkdir(parents=True, exist_ok=True)
                        errs = track(rung, ds, label, cell, floor, preds, a.jobs)
                        if errs:
                            fails.append((run, errs[:1])); print("FAIL", run, errs[:1], flush=True); continue
                        fut = scorer.submit(score, ds, label, run, preds, WORK / "out" / run)
                        pending.append((rung, floor, ds, label, cell, run, fut))
                        pending = drain(pending, fails, block=False)
    drain(pending, fails, block=True)
    if fails:
        with (HERE / "failures.txt").open("a") as f:
            f.write("\n".join(f"{r}: {e}" for r, e in fails) + "\n")


def drain(pending, fails, block):
    left = []
    for item in pending:
        rung, floor, ds, label, cell, run, fut = item
        if not block and not fut.done():
            left.append(item); continue
        try:
            fut.result()
        except Exception as e:  # noqa: BLE001
            fails.append((run, [str(e)])); print("FAIL score", run, e, flush=True); continue
        rows = cagg.split_rows(base_ds(ds), label, cell, WORK / "out" / run / "detailed.csv")
        for r in rows:
            r.update(dataset=ds, rung=rung, floor=floor, fps=FPS[(ds, label)])
        cagg.write_rows(OUTCSV, rows, keys=KEYS, key=("rung", "floor", "dataset", "rate", "cell", "split"))
        print("done", run, " ".join(f"{r['split']}={r['HOTA']}" for r in rows), flush=True)
    return left


if __name__ == "__main__":
    main()
