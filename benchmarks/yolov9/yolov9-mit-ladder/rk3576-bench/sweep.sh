#!/bin/sh
# Waits for the camera-count walk to end, then one container start for the context sweep.
D=/root/cairn-bench
IMG=docker.io/library/cairn-rockchip-aarch64:7dd19c57ac7a0c4b3efc22013f14ea059620dff6
exec >>"$D/sweep.log" 2>&1
echo "== $(date -u +%FT%TZ) sweep waiting for the walk"
n=0
until grep -q -e "^WALK-DONE" -e "^ABORT" "$D/walk.log" && ! podman ps --format '{{.Names}}' | grep -q cairn-bench; do
  n=$((n + 1)); [ $n -gt 360 ] && { echo "walk never ended"; echo "SWEEP-DONE gave-up"; exit 2; }
  sleep 20
done
sleep 20
echo "== $(date -u +%FT%TZ) sweep start gov=$(cat /sys/devices/system/cpu/cpufreq/policy0/scaling_governor)"
rm -rf "$D/sweep-out"; mkdir -p "$D/sweep-out"
podman run --rm --name cairn-bench-sweep --network none \
  --security-opt unmask=/sys/firmware \
  --device /dev/mpp_service --device /dev/rga \
  --device /dev/dri/card1 --device /dev/dri/renderD129 \
  --device /dev/dma_heap/system --device /dev/dma_heap/system-uncached \
  -e CAIRN_RKNN_LIBRARY=/artifacts/d31fc19c85b85f6091b2bd0f6af9d962d5264a4e410bfb536402ec92bac738e8 \
  -v "$D/bench/artifacts:/artifacts:ro" -v "$D/sweep-in:/clips:ro" -v "$D/sweep-in:/in:ro" \
  -v "$D/sweep-out:/out" \
  --entrypoint /bin/sh "$IMG" /in/cases.sh
echo "podman run exit=$?"
echo "SWEEP-DONE $(date -u +%FT%TZ)"
