#!/bin/bash
# l1_rows_pack.sh: L1's rows for an independent check (coordinator 11-15), the layout of L0_rows_fd79fd0
# (l0_rows_pack.sh): paths kept under /root/pcbr/, MANIFEST.txt = sha256, size, rel path, box path of every file.
#   per set (pw679 / pwm36 x L1new / L1newn): rows.jsonl set.json DONE.json TABLE.md CENSUS.md
#   per board: boards/<id>/{row.json,row_base.json,out_stats.json,bare_stats.json,s0_stats.json};
#              judge/<id>/{human_stats.json,ingest_report.json,fab_floor/fab_floor.json} (the judge side)
#   S0_SHA256.txt: per arm and board, boards/<id>/board.pcbr sha256 of gate2 (4307add G2) and of L1, same / DIFF
#   code: 05a3269's baseline/q5_pcbworld_679.json, baseline/q1_pcbworld_test.json, router/py/{bench,ingest,plat}.py,
#         tools/fab_floor.py; the l1_tools as run (/root/pcbr/l1_tools: l0_table.py, l1_cmp.py, pcbworld_d3.json,
#         q_pwt.json) and /root/pcbr/tmp/{l1cmp.sh,l1ro.sh}
# Prints the byte total before packing. Output /root/pcbr/tmp/L1_rows_05a3269.tar.xz (G)
B=/root/pcbr/data/runs/box; C=/root/pcbr/code/05a3269-202611150251; N=L1_rows_05a3269; O=/root/pcbr/tmp/$N
[ -e $O ] && { echo "exists $O"; exit 1; }
mkdir -p $O
lst=$O.list; : > $lst
for q in pw679 pwm36; do for a in new newn; do
  s=${q}_05a3269_L1$a
  for f in rows.jsonl set.json DONE.json TABLE.md CENSUS.md; do [ -f $B/$s/$f ] && echo "$B/$s/$f" >> $lst; done
  for d in $B/$s/boards/*/; do
    id=$(basename "$d")
    for f in row.json row_base.json out_stats.json bare_stats.json s0_stats.json; do [ -f "$d$f" ] && echo "$d$f" >> $lst; done
    for f in human_stats.json ingest_report.json fab_floor/fab_floor.json; do [ -f "$B/$s/judge/$id/$f" ] && echo "$B/$s/judge/$id/$f" >> $lst; done
  done
done; done
for f in $C/baseline/q5_pcbworld_679.json $C/baseline/q1_pcbworld_test.json $C/router/py/bench.py $C/router/py/ingest.py \
  $C/router/py/plat.py $C/tools/fab_floor.py /root/pcbr/l1_tools/l0_table.py /root/pcbr/l1_tools/l1_cmp.py \
  /root/pcbr/l1_tools/pcbworld_d3.json /root/pcbr/l1_tools/q_pwt.json /root/pcbr/tmp/l1cmp.sh /root/pcbr/tmp/l1ro.sh; do
  [ -f $f ] && echo "$f" >> $lst || echo "missing $f"; done
echo "files $(wc -l < $lst), bytes $(tr '\n' '\0' < $lst | du -cb --files0-from=- | tail -n 1 | cut -f1)"
while IFS= read -r f; do
  rel=${f#/root/pcbr/}; mkdir -p "$O/$(dirname "$rel")"; cp -p "$f" "$O/$rel"
done < $lst
# S0 board.pcbr sha256, gate2 -> L1, per arm
{ echo "# arm  board  gate2_sha256  L1_sha256  same|DIFF   (boards/<id>/board.pcbr; gate2 = <q>_4307add_G2<arm>, L1 = <q>_05a3269_L1<arm>)"
  for q in pw679 pwm36; do for a in new newn; do
    G=$B/${q}_4307add_G2$a; L=$B/${q}_05a3269_L1$a
    for d in $L/boards/*/; do id=$(basename "$d")
      x=$(sha256sum "$G/boards/$id/board.pcbr" 2>/dev/null | cut -d' ' -f1); y=$(sha256sum "$L/boards/$id/board.pcbr" | cut -d' ' -f1)
      [ -n "$x" ] || x=missing
      printf '%s_%s  %s  %s  %s  %s\n' $q $a "$id" $x $y "$( [ "$x" = "$y" ] && echo same || echo DIFF )"; done
  done; done; } > $O/S0_SHA256.txt
echo "$O/S0_SHA256.txt" >> $lst
( cd $O && while IFS= read -r f; do rel=${f#/root/pcbr/}; [ "$f" = "$O/S0_SHA256.txt" ] && rel=S0_SHA256.txt
  printf '%s  %s  %s  %s\n' "$(sha256sum "$rel" | cut -d' ' -f1)" "$(stat -c %s "$rel")" "$rel" "$f"; done < $lst ) > $O/MANIFEST.txt
echo "S0 DIFF per arm:"; awk 'NR > 1 && $NF == "DIFF" {print $1}' $O/S0_SHA256.txt | sort | uniq -c
echo "copied bytes $(du -sb $O | cut -f1)"
nice -n 10 tar -C /root/pcbr/tmp -cJf /root/pcbr/tmp/$N.tar.xz $N
ls -la /root/pcbr/tmp/$N.tar.xz; sha256sum /root/pcbr/tmp/$N.tar.xz
