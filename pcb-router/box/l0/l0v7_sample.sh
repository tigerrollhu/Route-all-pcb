#!/bin/bash
# l0v7_sample.sh <LIST>: the L0v7 sample (coordinator 11-15) as one tarball, outbox/L0v7_sample.tgz. LIST from box/l0v7_sample_list.py
# (lines "<group> <path>": set files relative to R = /root/pcbr/data/runs/box, human source boards absolute).
# Sizes first; over 1.5 GB (1.5e9 bytes) the new_vias group is cut to its first 10 (newn_vias is 10 already).
# Tar paths: <set>/boards/<id>/out.kicad_pcb as in R, human boards relative to /root/pcbr/data/boards; MANIFEST.txt
# (sha256 size group tar-path, and the two base dirs) and LIST.txt at the top. Reads only; nice 19 (G)
R=/root/pcbr/data/runs/box; HB=/root/pcbr/data/boards; L=$1; S=/root/pcbr/tmp/l0v7s; OUT=/root/pcbr/outbox/L0v7_sample.tgz
[ -f "$L" ] || { echo "no list $L"; exit 1; }
for x in $S $OUT; do [ -e $x ] && { echo "exists $x"; exit 1; }; done
mkdir -p $S /root/pcbr/outbox
miss=0; tot=0
while read g p; do
  case $p in /*) f=$p ;; *) f=$R/$p ;; esac
  [ -f "$f" ] || { echo "MISSING $g $f"; miss=$((miss + 1)); continue; }
  s=$(stat -c %s "$f"); tot=$((tot + s)); echo "$g $s $f" >> $S/sizes.txt
done < $L
echo "$(date -u +%FT%TZ) files $(grep -c . $S/sizes.txt) missing $miss total $tot bytes"
for g in flip_pw679_old flip_pwm_old new_vias newn_vias human_ii; do
  echo "  $g: $(grep -c "^$g " $S/sizes.txt) files, $(awk -v g=$g '$1 == g {t += $2} END {print t + 0}' $S/sizes.txt) bytes"; done
[ $miss = 0 ] || { echo "missing files: stop"; exit 1; }
cp $L $S/LIST.txt
if [ $tot -gt 1500000000 ]; then
  awk 'BEGIN {n = 0} $1 == "new_vias" {n++; if (n > 10) next} {print}' $L > $S/LIST.txt
  echo "over 1.5e9 bytes: new_vias cut to 10; $(grep -c . $S/LIST.txt) files"
fi
setf=(); humf=()
{ echo "# L0v7 sample (coordinator 11-15). Set files are relative to $R, human source boards to $HB."
  echo "# sha256 size group tar-path"
  while read g p; do
    case $p in /*) f=$p; t=${p#$HB/}; humf+=("$t") ;; *) f=$R/$p; t=$p; setf+=("$t") ;; esac
    echo "$(sha256sum "$f" | cut -c1-64) $(stat -c %s "$f") $g $t"
  done < $S/LIST.txt
} > $S/MANIFEST.txt
# (the brace group and its while loop run in this shell, so setf / humf keep their entries)
echo "$(date -u +%FT%TZ) MANIFEST $(grep -vc '^#' $S/MANIFEST.txt) files; set ${#setf[@]}, human ${#humf[@]}"
nice -n 19 tar -czf $OUT -C $S MANIFEST.txt LIST.txt sizes.txt -C $R "${setf[@]}" -C $HB "${humf[@]}" || { echo "tar failed"; exit 1; }
echo "$(date -u +%FT%TZ) $(sha256sum $OUT | cut -c1-64) $(stat -c %s $OUT) $OUT"
tar -tzf $OUT | grep -c .
