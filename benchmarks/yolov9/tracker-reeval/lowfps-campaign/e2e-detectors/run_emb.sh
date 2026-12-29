#!/bin/sh
# Experiment 2 driver: INT8 OSNet descriptors for every rung's cached detections. Resumable.
HERE=$(cd "$(dirname "$0")" && pwd)
PY=/workspaces/cairn-nvr/tools/mot-bench/data/work/lowfps/appearance/venv/bin/python
J=${J:-8}
RUNGS=${RUNGS:-"v9-m v9-s yolox-s v9-t v9-t-384 yolox-tiny"}
PP=$(ls /workspaces/cairn-nvr/tools/mot-bench/data/work/lowfps/appearance/pp22_frames)
export OMP_NUM_THREADS=1
jobs() {
  for r in $RUNGS; do
    for s in MOT17-02 MOT17-04 MOT17-05 MOT17-09 MOT17-10 MOT17-11 MOT17-13; do echo "$r mot17 $s"; done
    echo $PP | tr ' ' '\n' | paste -d' ' - - - - - - | while read -r c; do echo "$r pp22 $c"; done
  done
}
jobs | xargs -P "$J" -L 1 sh -c 'r=$1; d=$2; shift 2; exec '"$PY"' -I '"$HERE"'/emb.py --rung "$r" --ds "$d" --seqs "$@"' _
echo "EMB DONE"
