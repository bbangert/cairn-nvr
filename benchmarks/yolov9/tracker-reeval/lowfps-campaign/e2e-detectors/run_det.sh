#!/bin/sh
# Experiment 1 driver: every rung over MOT17 (7 seqs) and the 74 PP22 videos with pixels.
# Resumable: det.py skips a sequence whose output exists. J workers x 2 ORT threads.
# DSETS picks the datasets: mot17 / pp22, or their 4:3 centre crops mot17c / pp22c (follow-up).
# SCRIPT=emb.py reuses the same job list for the descriptors.
HERE=$(cd "$(dirname "$0")" && pwd)
PY=/workspaces/cairn-nvr/tools/mot-bench/data/work/lowfps/appearance/venv/bin/python
J=${J:-4}
RUNGS=${RUNGS:-"v9-m v9-s yolox-s v9-t v9-t-384 yolox-tiny"}
DSETS=${DSETS:-"mot17 pp22"}
SCRIPT=${SCRIPT:-det.py}
EXTRA=""; [ "$SCRIPT" = det.py ] && EXTRA="--threads 2"
PP=$(ls /workspaces/cairn-nvr/tools/mot-bench/data/work/lowfps/appearance/pp22_frames)
export OMP_NUM_THREADS=1
jobs() {
  for r in $RUNGS; do
    for d in $DSETS; do
      case $d in
        mot17*) for s in MOT17-02 MOT17-04 MOT17-05 MOT17-09 MOT17-10 MOT17-11 MOT17-13; do echo "$r $d $s"; done ;;
        pp22*) echo $PP | tr ' ' '\n' | paste -d' ' - - - - - - | while read -r c; do echo "$r $d $c"; done ;;
      esac
    done
  done
}
jobs | xargs -P "$J" -L 1 sh -c 'r=$1; d=$2; shift 2; exec '"$PY"' -I '"$HERE/$SCRIPT"' '"$EXTRA"' --rung "$r" --ds "$d" --seqs "$@"' _
echo "$SCRIPT DONE"
