#!/bin/sh
# P4-T3b: v9-t at 640x384 (clamp32) scored on COCO val2017: float, FP16, INT8 normal/200 and the
# 640 winner's settings, mmse/100. A few hours; every step skips itself when its result exists.
# Log: work/mit/p4/rect/rect.log, last line DONE or FAILED lines above it.
set -u
T=${RKNN_EXPORT_DIR:?Set RKNN_EXPORT_DIR to the Rockchip tools/rknn-export directory}
TPY="$T/venv/bin/python"; MPY="$T/work/mit/venv/bin/python"
R="$T/work/mit/p4/rect"; B="$R/builds"; S="$R/sim"; LOG="$R/rect.log"
ONNX="$T/work/mit/p4/onnx/v9-t-fused-clamp32-640x384.onnx"
CAL="$T/work/mit/quant/calib/coco640x384"
ANN="$T/work/coco/annotations/instances_val2017.json"
mkdir -p "$B" "$S"
export PYTHONDONTWRITEBYTECODE=1
if ! mkdir "$R/.lock" 2>/dev/null; then echo "$R/.lock exists: already running?" >&2; exit 1; fi
trap 'rmdir "$R/.lock" 2>/dev/null' EXIT
log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >>"$LOG"; }
step() { st_name="$1"; st_done="$2"; shift 2
    [ -f "$st_done" ] && { log "skip $st_name"; return 0; }
    log "start $st_name"
    if "$@" >>"$LOG" 2>&1; then log "end $st_name"; return 0; fi
    log "FAILED $st_name"; return 1; }
score() { for r in "" -core; do
    step "score $2$r" "$1$r.json" "$MPY" -I -B "$T/score_coco.py" "$ANN" "$1$r.npz" --meta "$1$r.meta.json" --out "$1$r.json" --label "$2$r"
  done; }
log begin
stem=$("$TPY" -I -B "$T/sim_coco.py" --out-dir "$S" --print-stem onnx "$ONNX") &&
  step "ort float" "$S/$stem-core.meta.json" "$TPY" -I -B "$T/sim_coco.py" --out-dir "$S" onnx "$ONNX" && score "$S/$stem" float
variant() { name="$1"; mode="$2"; shift 2
    stem=$("$TPY" -I -B "$T/sim_coco.py" --out-dir "$S" --print-stem rknn "$name" "$ONNX" "$mode") || { log "FAILED stem $name"; return; }
    step "build+sim $name" "$S/$stem-core.meta.json" "$TPY" -I -B "$T/sim_coco.py" --out-dir "$S" \
        rknn "$name" "$ONNX" "$mode" --std 255,255,255 --refuse-cpu --out "$B" "$@" && score "$S/$stem" "$name"; }
variant v9-t-clamp32-640x384_fp16 fp16
variant v9-t-clamp32-640x384_i8_normal_coco200 i8 --algo normal --calib "$CAL" --calib-count 200
variant v9-t-clamp32-640x384_i8_mmse_coco100 i8 --algo mmse --calib "$CAL" --calib-count 100
log DONE
