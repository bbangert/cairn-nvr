#!/bin/sh
# Inside the bench container (/w mounted): the MNN-OpenCL paced matrix. Logs to /w/out/pace/*.
O=/w/out/pace; mkdir -p $O; J=$O/mnn.jsonl; M=/w/mnn; X=$M/mnn_pace
chmod +x $X
S=${SECS:-15}
run() { echo "== $(date -u +%T) $*" >> $O/mnn.log; "$@" >> $O/mnn.log 2>&1; echo "rc=$?" >> $O/mnn.log; }
cache() { echo /w/out/pace/cache_$1_b$2; }
# 1. wait policies, P=1, plain enqueue, 10 events/s
for w in block event poll:200 poll:1000 flushpoll:200; do
  MNNCB_WAIT=$w run $X $M/osnet_b1.mnn 1 low 68 10 $S 0 host $(cache low 1) $J $M/in_b1.f32
done
# 2. command-buffer replay vs plain, P in 1 2 4 8, rates 2 5 10 20 (wait policy from env, default block)
for cb in 0 1; do for P in 1 2 4 8; do
  MNNCB_WAIT=${WAIT:-block} run $X $M/osnet_b$P.mnn $P low 68 2,5,10,20 $S $cb host $(cache low $P) $J $M/in_b$P.f32
done; done
# 3. GPU crop prep (frame + boxes in, kernel resizes/normalises), cmdbuf on
for P in 1 2 4 8; do
  MNNCB_WAIT=${WAIT:-block} run $X $M/osnet_b$P.mnn $P low 68 2,5,10 $S 1 gpu $(cache low $P) $J $M/frame.bgr 1920 1080 $M/boxes.f32
done
echo PACE-GPU-DONE >> $O/mnn.log
