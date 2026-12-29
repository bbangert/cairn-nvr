#!/bin/sh
# Host side. usage: sh pace_board.sh gpu|cpu|npu   (launch through launch.sh; poll /root/cairn-lowfps/gpu/w/out/pace/*.log)
cd /root/cairn-lowfps/gpu/w && mkdir -p out/pace
B="podman run --rm --network none -v /root/cairn-lowfps/gpu/w:/w -v /root/cairn-lowfps/gpu/libmali:/opt/mali:ro -e SECS=${SECS:-15} -e WAIT=${WAIT:-block}"
case $1 in
  gpu) $B --name gpu-pace --device /dev/mali0 localhost/cairn-gpu-bench:2 sh /w/scripts/setup-gpu.sh sh /w/scripts/pace_gpu_in.sh ;;
  cpu) $B --name gpu-pace-cpu --device /dev/mali0 localhost/cairn-gpu-bench:2 sh /w/scripts/setup-gpu.sh sh /w/scripts/pace_cpu_in.sh ;;
  npu) $B --name gpu-pace-npu --device /dev/dri/card1 --device /dev/dri/renderD129 --device /dev/dma_heap/system \
         --security-opt unmask=/sys/firmware -v /root/cairn-v9/librknnrt.so:/opt/rknn/librknnrt.so:ro \
         -v /root/cairn-lowfps/npu:/k:ro localhost/cairn-gpu-bench:2 sh /w/scripts/pace_npu_in.sh ;;
esac
echo "LAUNCH-DONE $1 rc=$?" >> /root/cairn-lowfps/gpu/w/out/pace/launch.log
