#!/bin/sh
# Inside the bench container with the NPU nodes and librknnrt mounted, the NPU kit at /k (read-only).
O=/w/out/pace; mkdir -p $O; J=$O/npu.jsonl; S=${SECS:-15}
export GPUW=/w NPUKIT=/k RKNN_LIB=/opt/rknn/librknnrt.so
run() { echo "== $(date -u +%T) $*" >> $O/npu.log; "$@" >> $O/npu.log 2>&1; echo "rc=$?" >> $O/npu.log; }
run python -I /w/scripts/pace_py.py npu /k/models/osnet_x0_25_256_i8.rknn 1 2,5,10,20 $S $J --prep
run python -I /w/scripts/pace_py.py npu /k/models/osnet_x0_25_256_b4_i8.rknn 4 2,5,10,20 $S $J --prep
run python -I /w/scripts/pace_py.py npu /k/models/osnet_x0_25_256_b8_i8.rknn 8 2,5,10,20 $S $J --prep
run python -I /w/scripts/pace_py.py npu /k/models/osnet_x0_25_256_b4_i8.rknn 4 2,5,10 $S $J
echo PACE-NPU-DONE >> $O/npu.log
