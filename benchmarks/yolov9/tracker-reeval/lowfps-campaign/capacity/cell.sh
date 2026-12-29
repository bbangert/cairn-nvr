#!/bin/sh
# One capacity cell: the detector bench cell (rk-cell.sh, one container) and, once its engine is
# ready, the paced embedder beside it (one container), then the parse (one container, no devices).
#
#   sh cell.sh <id> <rung|rungA+rungB> <cams> <sample_fps> <embed none|npu|cpu|gpu> <people> <events_per_s>
#
# rung: s640 t416 (yolox, IMAGE) or v9m v9s v9t v9t384 (yolov9split, IMAGE_V9: needs core 0.1.12's
# split decode). events_per_s may be "cams*rate" (no float arithmetic on this host: mul below).
# Env: CAP (/root/cairn-lowfps/cap), CELL_SECONDS (120), IMAGE, IMAGE_V9, RESULTS (a path
# directly under $CAP, no extension).
# Writes $CAP/runs/<id>/ and appends one line to $RESULTS.txt / $RESULTS.jsonl via parse.py.
# Reads /sys and /proc only; writes nothing outside $CAP.
set -u
ID=$1; RUNG=$2; CAMS=$3; FPS=$4; EMB=$5; PPL=$6; EVR=$7
CAP=${CAP:-/root/cairn-lowfps/cap}
CELL_SECONDS=${CELL_SECONDS:-120}
RESULTS=${RESULTS:-$CAP/results}
PROBE=ghcr.io/bbangert/ha-bench-addons/aarch64-rockchip-probe:0.2.0
PYIMG=docker.io/library/python:3.12-slim
A=/artifacts
LIBH=$CAP/bench/artifacts/d31fc19c85b85f6091b2bd0f6af9d962d5264a4e410bfb536402ec92bac738e8
# rung_of <rung> -> sets M SZ PROF IMG for one detector container.
rung_of() {
  case $1 in
    s640) M=$A/c61524bca75d6f5df3fd255c8f27b5eaca544c94cbd05d4ce835a82a48733282; SZ=640 ;;
    t416) M=$A/832df464bc84259d8d612bb7e9d4f6dd8573acb94f9847e051cce4c438c78304; SZ=416 ;;
    v9m) M=$A/818de1e1fb35cc926120072d6293824ed376233987a3784e872dd9ce705c9972; SZ=640 ;;
    v9s) M=$A/bde9b5161157e3c3b553151d05f41d12c1db54fb65d39fc7f43284b51b323c55; SZ=640 ;;
    v9t) M=$A/473e124391b35086982345694b477b709d687e640afd8cf475ec5e67f8add8ae; SZ=640 ;;
    v9t384) M=$A/c58256dfc09f20cddafb1e97f6dc6127d83a0a41453a4e3c3de2de2416894409; SZ=640x384 ;;
    v9m384) M=$A/ed65b21d7d4ca063e6f907aa9613cf77bf21981c762730e47d6a5b8e76c19876; SZ=640x384 ;;
    v9s384) M=$A/c1dde47001a80e019c149e608ee277c4869baa112ff406e3bd59d0ec2354c8bf; SZ=640x384 ;;
    *) echo "cell: bad rung $1"; exit 2 ;;
  esac
  PROF=yolox; IMG=$IMAGE
  case $1 in v9*) PROF=yolov9split; IMG=$IMAGE_V9 ;; esac
}
# A rung "a+b" is a two-model cell: two detector containers at once, one camera each (CAMS = 2),
# named cairn-bench-cell-a / -b (rk-cell.sh takes CELL_NAME). One rung: one container, CAMS cameras.
case $RUNG in
  *+*) PARTS="${RUNG%%+*} ${RUNG#*+}"; PER=1; NAMES="cairn-bench-cell-a cairn-bench-cell-b"; SUF="a b" ;;
  *) PARTS=$RUNG; PER=$CAMS; NAMES=cairn-bench-cell; SUF=- ;;
esac
for r in $PARTS; do rung_of $r; done
# "4*1.842" -> 7.368: integer milli-units, rates carry at most 3 decimals.
mul() {
  a=${1%%\**}; r=${1#*\*}; i=${r%%.*}; f=${r#*.}; [ "$f" = "$r" ] && f=
  f=$(printf '%s000' "$f" | cut -c1-3)
  m=$(( (i * 1000 + 10#$f) * a ))
  printf '%d.%03d' $((m / 1000)) $((m % 1000))
}
case $EVR in *\**) EVR=$(mul "$EVR") ;; esac
for n in cairn-bench-cell cairn-bench-cell-a cairn-bench-cell-b cap-embed cap-parse; do
  if podman container exists $n 2>/dev/null; then echo "cell: container $n exists"; exit 2; fi
done
D=$CAP/runs/$ID
rm -rf "$D"; mkdir -p "$D"
GOV=$(cat /sys/devices/system/cpu/cpufreq/policy0/scaling_governor 2>/dev/null)
NGOV=$(cat /sys/class/devfreq/fde40000.npu/governor 2>/dev/null)
echo "id=$ID rung=$RUNG cams=$CAMS fps=$FPS embed=$EMB people=$PPL events_per_s=$EVR seconds=$CELL_SECONDS image=$IMG gov=$GOV npu_gov=$NGOV start=$(date +%s)" >"$D/meta"

# Whole-machine CPU and load average, 1 Hz, until the cell ends.
: >"$D/host.log"
( while [ ! -e "$D/.end" ]; do
    echo "T $(date +%s) $(grep '^cpu ' /proc/stat) L $(cat /proc/loadavg) G $(cat /sys/class/misc/mali0/device/utilisation 2>/dev/null)"; sleep 1
  done >>"$D/host.log" ) &
HPID=$!

# Memory guard (two-model cells): under ~500 MB available, stop every container of this cell.
( while [ ! -e "$D/.end" ]; do
    ma=$(sed -n 's/^MemAvailable: *\([0-9]*\) kB$/\1/p' /proc/meminfo)
    echo "$(date +%s) $ma" >>"$D/mem.log"
    if [ -n "$ma" ] && [ "$ma" -lt 500000 ]; then
      echo "memstop=$(date +%s) memavail=$ma" >>"$D/meta"
      for n in $NAMES cap-embed; do podman stop -t 5 $n >/dev/null 2>&1; done
      break
    fi
    sleep 2
  done ) &
MPID=$!

RKPIDS=
set -- $SUF
for r in $PARTS; do
  rung_of $r
  sfx=$1; shift
  if [ "$sfx" = - ]; then tag=$ID; cn=cairn-bench-cell; out=rkcell.txt
  else tag=$ID-$sfx; cn=cairn-bench-cell-$sfx; out=rkcell-$sfx.txt; fi
  ( CELL_NAME=$cn MODEL=$M MODEL_PROFILE=$PROF INPUT_SIZE=$SZ SAMPLE_FPS=$FPS BASE=$CAP/bench CLIP=/h/tier1-sub.aus \
    RKNN_LIBRARY=$A/d31fc19c85b85f6091b2bd0f6af9d962d5264a4e410bfb536402ec92bac738e8 \
    CELL_SECONDS=$CELL_SECONDS IMAGE=$IMG sh $CAP/rk-cell.sh "$tag" "$PER" </dev/null >"$D/$out" 2>&1 ) &
  RKPIDS="$RKPIDS $!"
done

# Engine ready in every container: the harness starts the cameras right after this line.
# out.log is written through a block-buffered pipe (sed | cut), so read the containers' own logs.
READY=
i=0
while [ $i -lt 180 ]; do
  ok=1
  for n in $NAMES; do
    podman logs $n 2>/dev/null | grep -q 'engine Cairn.Native.Host ready' || ok=0
  done
  if [ $ok = 1 ]; then READY=$(date +%s); break; fi
  alive=0; for p in $RKPIDS; do kill -0 $p 2>/dev/null && alive=1; done
  [ $alive = 1 ] || break
  i=$((i + 1)); sleep 1
done
echo "ready=${READY:--}" >>"$D/meta"

EPID=
if [ -n "$READY" ] && [ "$EMB" != none ]; then
  ES=$((CELL_SECONDS - 8))
  if [ "$EMB" = npu ]; then
    podman run --rm --name cap-embed --network none \
      --device /dev/dri/card1 --device /dev/dri/renderD129 --device /dev/dma_heap/system \
      --security-opt unmask=/sys/firmware \
      -v "$LIBH":/opt/rknn/librknnrt.so:ro -e RKNN_LIB=/opt/rknn/librknnrt.so \
      -v "$CAP":/c -w /c --entrypoint /usr/bin/python3 $PROBE -I -B /c/embed.py \
      --backend npu --model /c/models/osnet_x0_25_256_i8.rknn --events-per-s "$EVR" --per-event "$PPL" \
      --secs $ES --out /c/runs/$ID/embed.json >"$D/embed.log" 2>&1 &
  elif [ "$EMB" = gpu ]; then
    # MNN OpenCL with command-buffer replay (GPU workstream's mnn_pace, idle phase cut to 1 s),
    # one batch of $PPL crops per event; the tuning cache in gpu/ makes load ~0.25 s.
    echo "gstart=$(date +%s)" >>"$D/meta"
    ( podman run --rm --name cap-embed --network none --device /dev/mali0 \
      -v "$CAP/gpu":/w -v "$CAP/gpu/libmali":/opt/mali:ro -v "$D":/o -e MNNCB_WAIT=block -e MNN_PACE_IDLE_S=1 \
      localhost/cairn-gpu-bench:2 sh /w/setup-gpu.sh /w/mnn_pace2 /w/osnet_b$PPL.mnn $PPL low 68 "$EVR" \
      $((CELL_SECONDS - 10)) 1 host /w/cache_b$PPL /o/gpu.jsonl /w/in_b$PPL.f32 >"$D/embed.log" 2>&1
      echo "gend=$(date +%s)" >>"$D/meta" ) &
  else
    podman run --rm --name cap-embed --network none \
      -v "$CAP":/c -v "$CAP/pylib":/pylib:ro -w /c $PYIMG python3 -I -B /c/embed.py \
      --backend cpu --model /c/models/osnet_x0_25_256_int8.tflite --threads 1 --events-per-s "$EVR" \
      --per-event "$PPL" --secs $ES --out /c/runs/$ID/embed.json >"$D/embed.log" 2>&1 &
  fi
  EPID=$!
fi
for p in $RKPIDS; do wait $p; done
[ -n "$EPID" ] && wait $EPID
echo "end=$(date +%s)" >>"$D/meta"
: >"$D/.end"; wait $HPID 2>/dev/null  # no touch on this host
wait $MPID 2>/dev/null
# rk-cell.sh names its run dir on its last line (ls order is not time order here).
RS=
for f in "$D"/rkcell*.txt; do
  R=$(sed -n 's/^cell .* run=//p' "$f" | tail -n 1)
  RS="$RS${RS:+,}/c/bench/runs/${R##*/}"
done
podman run --rm --name cap-parse --network none -v "$CAP":/c --entrypoint /usr/bin/python3 $PROBE \
  -I -B /c/parse.py /c/runs/$ID "$RS" "/c/${RESULTS##*/}" >"$D/parse.out" 2>&1
tail -n 1 "$D/parse.out"
