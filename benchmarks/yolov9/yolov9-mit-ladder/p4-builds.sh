#!/bin/sh
# P4-T3 timing builds: v9-t and v9-s at 416 and 320, v9-t at 640x384, all clamp32,
# INT8 `normal` on 200 frames. Board time does not depend on calibration, so these
# are for timing only; a rung that ships is rebuilt with its winning settings and scored.
# About ten minutes. Log: work/mit/p4/builds.log, last line ALLDONE.
T=${RKNN_EXPORT_DIR:?Set RKNN_EXPORT_DIR to the Rockchip tools/rknn-export directory}
P=$T/work/mit/p4; Q=$T/work/mit/quant
mkdir -p "$P/onnx" "$P/builds"
exec >>"$P/builds.log" 2>&1
for sz in 416 320 640x384; do
  [ -f "$Q/calib/coco$sz/set.json" ] ||
    "$T/venv/bin/python" -I -B "$T/prep_calib.py" "$T/work/coco/train2017-calib" "$Q/calib/coco$sz" "$sz" png rgb \
      --list "$T/coco_calib_ids.txt" || echo "FAILED prep $sz"
done
for ms in v9-t:416 v9-t:320 v9-t:640x384 v9-s:416 v9-s:320; do
  m=${ms%%:*}; sz=${ms##*:}; f=$m-fused-clamp32-$sz; n=$m-clamp32-${sz}_i8_normal_coco200
  [ -f "$P/onnx/$f.onnx.json" ] ||
    "$T/work/mit/venv/bin/python" -B -I "$T/export_mit_yolov9.py" "$m" --out "$P/onnx/$f.onnx" --fuse --class-clamp 32 \
      --size "$sz" || { echo "FAILED export $f"; continue; }
  [ -f "$P/builds/$n.rknn" ] ||
    "$T/venv/bin/python" -I -B "$T/convert.py" "$n" "$P/onnx/$f.onnx" i8 --std 255,255,255 --algo normal \
      --calib "$Q/calib/coco$sz" --calib-count 200 --refuse-cpu --out "$P/builds" || echo "FAILED build $n"
  echo "done $n $(date -u +%FT%TZ)"
done
echo ALLDONE
