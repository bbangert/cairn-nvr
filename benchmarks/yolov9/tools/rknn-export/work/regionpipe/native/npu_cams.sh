#!/bin/sh
# N cameras on the RK3576's own NPU: N region-probe processes at once, each its own container on the same
# clip, out of phase (camera i starts (i-1)*STEP s into the clip), realtime pace at FPS processing for SECS.
#
#   sh npu_cams.sh MODE N REGION.rknn FULL.rknn|- CLIP.h264 CLIP_FPS
#
#   MODE      frigate | hybrid | fullframe
#   N         cameras (processes), 1 or more
#   REGION    the region model (board path), e.g. /root/cairn-bench/rungs320/v9-s-clamp32-320_i8_normal_coco200.rknn
#   FULL      the full-frame model (board path), or - for none (full-frame passes then go to the region model)
#   CLIP      an Annex-B H.264 file (board path); it must hold (N-1)*STEP + SECS seconds, else a camera ends
#             early at the end of the file (its line says end=eof)
#   CLIP_FPS  the clip's frame rate (--src-fps)
#
# Env (defaults): SECS=120 FPS=5 STEP=10 CONTEXTS=4 FULL_CONTEXTS=2 RP=/data/rk1820/cairn/regionpipe
#   BIN=$RP/bin/region-probe  OUT=$RP/runs  LIB=/root/cairn-bench/bench/artifacts/d31fc19c...(librknnrt)
#   IMG=docker.io/library/cairn-rockchip-aarch64:7dd19c57ac7a0c4b3efc22013f14ea059620dff6  EXTRA= (more probe flags)
#
# Refuses to start while a container named like cairn_rockchip, cairn-bench or cairn-rp runs. Starts its own
# containers cairn-rp-npu1..N and removes only those, on exit or interrupt; never touches any other container.
# Writes $OUT/npucams-<mode>-n<N>-<time>/ (camI.out: stdout, camI.err: stderr, camI.jsonl and
# camI.jsonl.summary.json) and prints one CAM line per camera, a TOTAL line, and NPUCAMS-DONE last.
set -u

MODE=${1:-}
N=${2:-}
REGION=${3:-}
FULL=${4:-}
CLIP=${5:-}
CLIP_FPS=${6:-}
SECS=${SECS:-120}
FPS=${FPS:-5}
STEP=${STEP:-10}
CONTEXTS=${CONTEXTS:-4}
FULL_CONTEXTS=${FULL_CONTEXTS:-2}
RP=${RP:-/data/rk1820/cairn/regionpipe}
BIN=${BIN:-$RP/bin/region-probe}
OUT=${OUT:-$RP/runs}
LIB=${LIB:-/root/cairn-bench/bench/artifacts/d31fc19c85b85f6091b2bd0f6af9d962d5264a4e410bfb536402ec92bac738e8}
IMG=${IMG:-docker.io/library/cairn-rockchip-aarch64:7dd19c57ac7a0c4b3efc22013f14ea059620dff6}
EXTRA=${EXTRA:-}

NAMES=""
done_line() {
  echo "NPUCAMS-DONE $(date -u +%FT%TZ) $1"
}
refuse() {
  echo "npu_cams: $1"
  done_line refused
  exit 2
}
cleanup() {
  for c in $NAMES; do
    podman rm -f -t 2 "$c" >/dev/null 2>&1
  done
}

case $MODE in frigate | hybrid | fullframe) ;; *) refuse "MODE must be frigate, hybrid or fullframe, got '$MODE'" ;; esac
case $N in '' | *[!0-9]*) refuse "N must be a number, got '$N'" ;; esac
[ "$N" -ge 1 ] || refuse "N must be 1 or more"
case $CLIP_FPS in '' | *[!0-9.]*) refuse "CLIP_FPS must be a number, got '$CLIP_FPS'" ;; esac
for f in "$REGION" "$CLIP" "$BIN" "$LIB"; do
  [ -f "$f" ] || refuse "missing file '$f'"
done
[ "$FULL" = - ] || [ -f "$FULL" ] || refuse "missing file '$FULL' (give - for no full model)"
if podman ps --format '{{.Names}}' | grep -q -e cairn_rockchip -e cairn-bench -e cairn-rp; then
  echo "npu_cams: a container that may use the NPU is running:"
  podman ps --format '{{.Names}}'
  refuse "stop it first"
fi

RUN=$OUT/npucams-$MODE-n$N-$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$RUN" || refuse "cannot make $RUN"
trap cleanup EXIT
trap 'cleanup; done_line interrupted; exit 130' INT TERM HUP

FULLV=""
FULLA=""
if [ "$FULL" != - ]; then
  FULLV="-v ${FULL%/*}:/mf:ro"
  FULLA="--full-model /mf/${FULL##*/} --full-contexts $FULL_CONTEXTS"
fi
echo "npu_cams: mode=$MODE n=$N secs=$SECS fps=$FPS step=$STEP contexts=$CONTEXTS full_contexts=$FULL_CONTEXTS"
echo "npu_cams: region=$REGION full=$FULL clip=$CLIP clip_fps=$CLIP_FPS"
echo "npu_cams: gov=$(cat /sys/devices/system/cpu/cpufreq/policy0/scaling_governor 2>/dev/null) npu_gov=$(cat /sys/class/devfreq/27700000.npu/governor 2>/dev/null) temp_mC=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null) out=$RUN"

i=1
while [ "$i" -le "$N" ]; do
  name=cairn-rp-npu$i
  NAMES="$NAMES $name"
  skip=$(((i - 1) * STEP))
  # The loader runs the binary, so it needs no execute bit on the board.
  # shellcheck disable=SC2086
  podman run --rm --name "$name" --network none --security-opt unmask=/sys/firmware \
    --device /dev/mpp_service --device /dev/rga --device /dev/dri/card1 --device /dev/dri/renderD129 \
    --device /dev/dma_heap/system --device /dev/dma_heap/system-uncached \
    -v "${BIN%/*}:/rpbin:ro" -v "$LIB:/opt/rknn/librknnrt.so:ro" -v "${REGION%/*}:/mr:ro" $FULLV \
    -v "${CLIP%/*}:/clips:ro" -v "$RUN:/out" \
    --entrypoint /lib/ld-linux-aarch64.so.1 "$IMG" /rpbin/"${BIN##*/}" /clips/"${CLIP##*/}" \
    --backend rknn2 --rknn-lib /opt/rknn/librknnrt.so --model /mr/"${REGION##*/}" $FULLA \
    --contexts "$CONTEXTS" --mode "$MODE" --src-fps "$CLIP_FPS" --fps "$FPS" --pace realtime \
    --duration "$SECS" --skip-secs "$skip" --quiet --status-secs 30 --out /out/cam$i.jsonl $EXTRA \
    >"$RUN/cam$i.out" 2>"$RUN/cam$i.err" &
  i=$((i + 1))
done

# Contexts open and the clip pre-rolls before the clock starts, so allow a margin past SECS.
deadline=$(($(date +%s) + SECS + 150))
while podman ps --format '{{.Names}}' | grep -q -e cairn-rp-npu; do
  if [ "$(date +%s)" -gt "$deadline" ]; then
    echo "npu_cams: still running $((SECS + 150)) s after the start; removing its containers"
    cleanup
    break
  fi
  sleep 5
done
wait

# field <line> <key> -> the integer after " key="
field() {
  echo "$1" | sed -n "s/.* $2=\(-\{0,1\}[0-9]*\).*/\1/p"
}
hund() {
  v=$1
  [ "$v" -lt 0 ] && { echo na; return; }
  printf '%d.%02d' $((v / 100)) $((v % 100))
}
t_pps=0 t_skip=0 t_due=0 t_cores=0 t_rpf=0 max_p95=-1 ok=0
i=1
while [ "$i" -le "$N" ]; do
  line=$(grep -e '^result ' "$RUN/cam$i.err" 2>/dev/null | tail -n 1)
  if [ -z "$line" ]; then
    echo "CAM $i FAILED: $(tail -n 3 "$RUN/cam$i.err" 2>/dev/null | cut -c1-300)"
    i=$((i + 1))
    continue
  fi
  end=$(echo "$line" | sed -n 's/.* end=\([a-z]*\).*/\1/p')
  rpf=$(field "$line" rpf100)
  pps=$(field "$line" pps100)
  cores=$(field "$line" cores100)
  skipped=$(field "$line" skipped_n)
  due=$(field "$line" due_n)
  p95=$(field "$line" lat_p95_ms)
  lmax=$(field "$line" lat_max_ms)
  echo "CAM $i skip_s=$(((i - 1) * STEP)) end=$end regions/frame=$(hund "$rpf") passes/s=$(hund "$pps") frames_due=$due skipped=$skipped latency_p95_ms=$p95 latency_max_ms=$lmax cores_busy=$(hund "$cores")"
  ok=$((ok + 1))
  t_pps=$((t_pps + pps))
  t_skip=$((t_skip + skipped))
  t_due=$((t_due + due))
  t_cores=$((t_cores + cores))
  t_rpf=$((t_rpf + rpf))
  [ "$p95" -gt "$max_p95" ] && max_p95=$p95
  i=$((i + 1))
done
mean_rpf=-1
[ "$ok" -gt 0 ] && mean_rpf=$((t_rpf / ok))
echo "TOTAL mode=$MODE cameras=$N ok=$ok regions/frame_mean=$(hund "$mean_rpf") passes/s=$(hund "$t_pps") frames_due=$t_due skipped=$t_skip latency_p95_ms_worst=$max_p95 cores_busy=$(hund "$t_cores") temp_mC=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null) out=$RUN"
done_line ok
