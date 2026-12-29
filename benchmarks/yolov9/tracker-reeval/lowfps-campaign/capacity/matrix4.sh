#!/bin/sh
# Phase-4 capacity run (matrix3 plus two-model cells and predicted camera counts).
#
#   sh matrix4.sh <plan file> <results name>      (from /root/cairn-lowfps/cap)
#
# plan lines:
#   B <rung> <cams> <start_fps>            bracket: at most 3 base cells over the sample_fps levels
#                                          1 2 3 4 5 10 15 (the 15 fps clip makes the others
#                                          duplicates); up after a clean cell, down after an unclean one
#   E <rung> <cams> <embed> <people>       an embed cell at that bracket's highest clean level
#   C <id> <rung> <cams> <fps> <embed> <people> <base_id>   an explicit cell
#   N <rung> <cams>                        one base cell at the level predicted from the rung's
#                                          2-camera bracket (2 x its rate spread over <cams>, 5 %
#                                          slack); an E line for <rung> <cams> then runs only if clean
# A rung "a+b" is a two-model cell (cell.sh): two detector containers, one camera each, cams 2.
# Embed cells take the event rate from their base cell's measured rate (cams x rate/cam).
# One CELL line per cell in $RESULTS.txt (+ .jsonl); a cell that has one is not rerun, so a
# restart replays the same decisions. BRACKET lines go to $LOG. Aborts on WEDGE or two failed
# cells in a row; ends with MATRIX-DONE. Changes nothing outside $CAP.
CAP=${CAP:-/root/cairn-lowfps/cap}
cd $CAP || exit 1
PLAN=$1; NAME=$2
export CAP RESULTS=$CAP/$NAME CELL_SECONDS=${CELL_SECONDS:-120}
export IMAGE=${IMAGE:-docker.io/library/cairn-rockchip-aarch64:86ed75d46cc801fec2e994c09d556037c0de0602}
export IMAGE_V9=${IMAGE_V9:-docker.io/library/cairn-rockchip-aarch64:7dd19c57ac7a0c4b3efc22013f14ea059620dff6}
LOG=$CAP/$NAME.log
: >>$RESULTS.txt
echo "== $(date -u +%FT%TZ) matrix4 $NAME plan=$PLAN seconds=$CELL_SECONDS image=$IMAGE image_v9=$IMAGE_V9 gov=$(cat /sys/devices/system/cpu/cpufreq/policy0/scaling_governor)" >>$LOG
if podman ps --format '{{.Names}}' | grep -q -e addon_fd999e6c_cairn_rockchip -e cairn-bench-cell -e cap-embed; then
  echo "REFUSED $(date -u +%FT%TZ): the add-on or a cell is running" >>$LOG
  echo "MATRIX-DONE $(date -u +%FT%TZ) refused" >>$LOG
  exit 2
fi
FAILS=0
NODET=0
STOP=0

# run_cell id rung cams fps emb ppl base -> sets LINE (the cell's CELL line); STOP=1 on abort
run_cell() {
  id=$1; rung=$2; cams=$3; fps=$4; emb=$5; ppl=$6; base=$7
  LINE=$(grep "^CELL $id " $RESULTS.txt | tail -n 1)
  if [ -n "$LINE" ]; then echo "skip $id (done)" >>$LOG; return 0; fi
  evr=0
  if [ "$emb" != none ]; then
    rate=$(grep "^CELL $base " $RESULTS.txt | tail -n 1 | sed -n 's/.* rate=\([0-9.]*\) .*/\1/p')
    if [ -z "$rate" ]; then echo "SKIP $id: base $base has no rate" >>$LOG; LINE=; return 0; fi
    evr="$cams*$rate"
  fi
  echo "-- $(date -u +%FT%TZ) $id $rung cams=$cams fps=$fps embed=$emb people=$ppl events_per_s=$evr" >>$LOG
  LINE=$(sh $CAP/cell.sh $id $rung $cams $fps $emb $ppl $evr </dev/null 2>>$LOG | tail -n 1)
  echo "   $LINE" >>$LOG
  case $LINE in *WEDGE*) echo "ABORT $(date -u +%FT%TZ): $id flagged WEDGE" >>$LOG; STOP=1; return 0 ;; esac
  case $LINE in *MEMSTOP*) echo "ABORT $(date -u +%FT%TZ): $id stopped on low memory" >>$LOG; STOP=1; return 0 ;; esac
  case $LINE in *NO-DETECTIONS*) NODET=$((NODET + 1)) ;; esac
  if [ $NODET -ge 2 ]; then echo "ABORT $(date -u +%FT%TZ): zero detections twice" >>$LOG; STOP=1; return 0; fi
  case $LINE in *FAILED* | *NO-DETECTIONS* | "") FAILS=$((FAILS + 1)) ;; *) FAILS=0 ;; esac
  if [ $FAILS -ge 2 ]; then echo "ABORT $(date -u +%FT%TZ): two failed cells in a row" >>$LOG; STOP=1; fi
  sleep 15
}

up() { case $1 in 1) echo 2 ;; 2) echo 3 ;; 3) echo 4 ;; 4) echo 5 ;; 5) echo 10 ;; 10) echo 15 ;; *) echo ;; esac; }
down() { case $1 in 15) echo 10 ;; 10) echo 5 ;; 5) echo 4 ;; 4) echo 3 ;; 3) echo 2 ;; 2) echo 1 ;; *) echo ;; esac; }

bracket() {
  rung=$1; cams=$2; cur=$3; best=; bad=; n=0; tried=
  while [ $n -lt 3 ] && [ $STOP = 0 ]; do
    run_cell $rung-${cams}x$cur-base $rung $cams $cur none 0 -
    n=$((n + 1))
    case $LINE in
      *" clean=1 "*) tried="$tried $cur:clean"; best=$cur; nx=$(up $cur)
        [ -z "$nx" ] && break; [ "$nx" = "$bad" ] && break; cur=$nx ;;
      "") tried="$tried $cur:none"; break ;;
      *) tried="$tried $cur:drops"; bad=$cur; [ -n "$best" ] && break; nx=$(down $cur)
        [ -z "$nx" ] && break; cur=$nx ;;
    esac
  done
  key=$(echo "$rung" | sed 's/+/_/g')
  eval "BR_${key}_$cams=${best:-none}"
  echo "BRACKET $rung cams=$cams best=${best:-none} tried=$tried" >>$LOG
}

# measured per-camera rates (milli) of the sample levels on the 15 fps clip
lrate() { case $1 in 1) echo 940 ;; 2) echo 1842 ;; 3) echo 2555 ;; 4) echo 3650 ;; 5) echo 4100 ;; 10) echo 7100 ;; 15) echo 9700 ;; esac; }
predict() {
  rung=$1; cams=$2
  key=$(echo "$rung" | sed 's/+/_/g'); eval "b2=\${BR_${key}_2:-none}"
  if [ "$b2" = none ]; then echo "SKIP N $rung $cams: no 2-camera point" >>$LOG; return 0; fi
  tot=$(( $(lrate $b2) * 2 * 105 / 100 )); pick=
  for l in 1 2 3 4 5 10 15; do [ $(( $(lrate $l) * cams )) -le $tot ] && pick=$l; done
  [ -n "$pick" ] || pick=1
  run_cell $rung-${cams}x$pick-base $rung $cams $pick none 0 -
  case $LINE in *" clean=1 "*) eval "BR_${key}_$cams=$pick" ;; *) eval "BR_${key}_$cams=none" ;; esac
  echo "PREDICT $rung cams=$cams level=$pick from 2cam=$b2 -> $(eval echo \$BR_${key}_$cams)" >>$LOG
}

while read t a b c d e f g; do
  [ $STOP = 0 ] || break
  case $t in
    B) bracket $a $b $c ;;
    E) key=$(echo "$a" | sed 's/+/_/g'); eval "fps=\${BR_${key}_$b:-none}"
       if [ "$fps" = none ]; then echo "SKIP E $a $b $c $d: no clean bracket point" >>$LOG; continue; fi
       run_cell $a-${b}x$fps-$c$d $a $b $fps $c $d $a-${b}x$fps-base ;;
    C) run_cell $a $b $c $d $e $f $g ;;
    N) predict $a $b ;;
  esac
done <$PLAN
echo "MATRIX-DONE $(date -u +%FT%TZ) gov=$(cat /sys/devices/system/cpu/cpufreq/policy0/scaling_governor)" >>$LOG
