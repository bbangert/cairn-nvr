#!/bin/sh
# P5-T1 boundary cells (yolov9-mit-ladder plan): per ladder rung, the camera count where the engine
# stops taking every sample at sample_fps 2, by the method of rk3566-capacity-20261126.md
# (300 s cells, each boundary row run twice).
#
#   sh p5t1.sh <results name>        (from $CAP; the add-on must be stopped)
#
# Per rung: r1 cells walk the camera count from a start value (up after a clean cell, down after a
# miss) until a clean count sits next to a missing one; then r2 of both. Clean = cell.sh's
# clean=1 (rc 0, no decoder replaced a sample). One CELL line per cell in <name>.txt/.jsonl; a
# cell that has one is not rerun. Aborts on WEDGE, MEMSTOP or two failed cells in a row; ends
# with P5T1-DONE. Changes nothing outside $CAP.
CAP=${CAP:-/root/cairn-lowfps/cap}
cd $CAP || exit 1
NAME=${1:-p5t1}
IMG=${IMG:-docker.io/library/cairn-rockchip-aarch64:7dd19c57ac7a0c4b3efc22013f14ea059620dff6}
export CAP RESULTS=$CAP/$NAME CELL_SECONDS=${CELL_SECONDS:-300} IMAGE=$IMG IMAGE_V9=$IMG
MAXC=${MAXC:-16}
LOG=$CAP/$NAME.log
: >>$RESULTS.txt
echo "== $(date -u +%FT%TZ) p5t1 $NAME seconds=$CELL_SECONDS image=$IMG gov=$(cat /sys/devices/system/cpu/cpufreq/policy0/scaling_governor 2>/dev/null)" >>$LOG
if podman ps --format '{{.Names}}' | grep -q -e addon_fd999e6c_cairn_rockchip -e cairn-bench-cell -e cap-embed; then
  echo "REFUSED $(date -u +%FT%TZ): the add-on or a cell is running" >>$LOG
  echo "P5T1-DONE $(date -u +%FT%TZ) refused" >>$LOG
  exit 2
fi
STOP=0
FAILS=0

# run_cell rung cams rep -> V = clean | miss | none
run_cell() {
  id=p5-$1-${2}cam-r$3
  LINE=$(grep "^CELL $id " $RESULTS.txt | tail -n 1)
  if [ -n "$LINE" ]; then
    echo "skip $id (done)" >>$LOG
  else
    echo "-- $(date -u +%FT%TZ) $id" >>$LOG
    LINE=$(sh $CAP/cell.sh $id $1 $2 2 none 0 0 </dev/null 2>>$LOG | tail -n 1)
    echo "   $LINE" >>$LOG
    case $LINE in *WEDGE*) echo "ABORT $(date -u +%FT%TZ): $id flagged WEDGE" >>$LOG; STOP=1 ;; esac
    case $LINE in *MEMSTOP*) echo "ABORT $(date -u +%FT%TZ): $id stopped on low memory" >>$LOG; STOP=1 ;; esac
    case $LINE in "CELL "*FAILED* | "CELL "*NO-DETECTIONS*) FAILS=$((FAILS + 1)) ;; "CELL "*) FAILS=0 ;; *) FAILS=$((FAILS + 1)) ;; esac
    if [ $FAILS -ge 2 ]; then echo "ABORT $(date -u +%FT%TZ): two failed cells in a row" >>$LOG; STOP=1; fi
    sleep ${GAP:-15}
  fi
  case $LINE in
    "CELL "*FAILED* | "CELL "*NO-DETECTIONS* | "CELL "*WEDGE* | "CELL "*MEMSTOP*) V=none ;;
    "CELL "*" clean=1 "*) V=clean ;;
    "CELL "*) V=miss ;;
    *) V=none ;;
  esac
}

# search rung start
search() {
  rung=$1; n=$2; lo=; hi=; k=0
  while [ $STOP = 0 ] && [ $k -lt 6 ]; do
    run_cell $rung $n 1; k=$((k + 1))
    case $V in
      clean) lo=$n; [ -n "$hi" ] && break; [ $n -ge $MAXC ] && break; n=$((n + 1)) ;;
      miss) hi=$n; [ -n "$lo" ] && break; [ $n -le 1 ] && break; n=$((n - 1)) ;;
      *) break ;;
    esac
  done
  echo "BOUNDARY $rung clean=${lo:-none} miss=${hi:-none} r1cells=$k" >>$LOG
  if [ $STOP = 0 ] && [ -n "$lo" ]; then run_cell $rung $lo 2; fi
  if [ $STOP = 0 ] && [ -n "$hi" ]; then run_cell $rung $hi 2; fi
}

while read rung start; do
  [ $STOP = 0 ] || break
  case $rung in ''|\#*) continue ;; esac
  search $rung $start
done <<PLAN
v9m 2
v9s 5
s640 6
v9t 10
v9t384 14
PLAN
echo "P5T1-DONE $(date -u +%FT%TZ) stop=$STOP gov=$(cat /sys/devices/system/cpu/cpufreq/policy0/scaling_governor 2>/dev/null)" >>$LOG
