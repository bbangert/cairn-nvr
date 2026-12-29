#!/bin/sh
# Follow-up (640x384 heavier rungs, 16:9 vs 4:3): detections on the 4:3 crops, then descriptors
# for every new (rung, dataset), then the tracking matrix. Each stage is resumable.
HERE=$(cd "$(dirname "$0")" && pwd)
W=/workspaces/cairn-nvr/tools/mot-bench/data/work/lowfps/e2e-detectors
# wait for the 16:9 detections of the 384 rungs (run_det.sh RUNGS="v9-m-384 v9-s-384")
[ -n "$WAITPID" ] && while kill -0 "$WAITPID" 2>/dev/null; do sleep 30; done
J=3 RUNGS="v9-m v9-s v9-m-384 v9-s-384" DSETS="mot17c pp22c" sh "$HERE/run_det.sh"
J=6 SCRIPT=emb.py RUNGS="v9-m-384 v9-s-384" DSETS="mot17 pp22" sh "$HERE/run_det.sh"
J=6 SCRIPT=emb.py RUNGS="v9-m v9-s v9-m-384 v9-s-384" DSETS="mot17c pp22c" sh "$HERE/run_det.sh"
PY=/workspaces/cairn-nvr/tools/mot-bench/.venv/bin/python
$PY -I "$HERE/track.py" --rungs v9-m-384 v9-s-384 --datasets mot17 pp22 --cells spine K F --floors m0.25d0.1 --jobs 3 --scorers 3
$PY -I "$HERE/track.py" --rungs v9-m v9-s v9-m-384 v9-s-384 --datasets mot17c pp22c --cells spine K F --floors m0.25d0.1 --jobs 3 --scorers 3
echo "RECT ALL DONE"
