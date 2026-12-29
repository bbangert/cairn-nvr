#!/bin/sh
# Inside the bench container: TFLite INT8 one thread and OpenCV crop-prep, paced, same units.
O=/w/out/pace; mkdir -p $O; J=$O/cpu.jsonl; S=${SECS:-15}; T=/w/tflite/osnet_x0_25_256_int8.tflite
run() { echo "== $(date -u +%T) $*" >> $O/cpu.log; "$@" >> $O/cpu.log 2>&1; echo "rc=$?" >> $O/cpu.log; }
run python -I /w/scripts/pace_py.py prep float 1 10 $S $J
run python -I /w/scripts/pace_py.py prep float 8 5 $S $J
run python -I /w/scripts/pace_py.py prep uint8 8 5 $S $J
for P in 1 4 8; do run python -I /w/scripts/pace_py.py tflite $T $P 2,5,10,20 $S $J --prep; done
run python -I /w/scripts/pace_py.py tflite $T 4 2,5,10 $S $J
echo PACE-CPU-DONE >> $O/cpu.log
