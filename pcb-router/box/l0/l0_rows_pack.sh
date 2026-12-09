#!/bin/bash
# l0_rows_pack.sh <s7> <tag>: the files tools/l0_table.py (a55aadb) and the judge's bench.evaluate_row read, for the
# six L0 sets, into one tar.xz for an independent checker (coordinator 11-15). JSON and text only:
#   per set: rows.jsonl set.json DONE.json TABLE.md CENSUS.md
#   per board: boards/<id>/row.json out_stats.json bare_stats.json, judge/<id>/human_stats.json (evaluate_row's human),
#              boards/<id>/board.pcbr of PW-679 OLD (FP vip group) and NEW (non-guide neck group) only
#   code: the package's baseline/q5_pcbworld_679.json, baseline/q1_pcbworld_test.json, router/py/bench.py, ingest.py,
#         plat.py (evaluate_row, human_stats, judge_dir_for) and tools/l0_table.py as run (/root/pcbr/tmp)
# MANIFEST.txt: sha256, size, box path of every file. Output /root/pcbr/tmp/L0_rows_<s7>.tar.xz
S7=$1; T=$2; B=/root/pcbr/data/runs/box; C=/root/pcbr/code/$T; O=/root/pcbr/tmp/L0_rows_$S7
[ -e $O ] && { echo "exists $O"; exit 1; }
mkdir -p $O
lst=$O.list; : > $lst
for q in pw679 pwm36; do for a in old new newn; do
  s=${q}_${S7}_L0$a
  for f in rows.jsonl set.json DONE.json TABLE.md CENSUS.md; do [ -f $B/$s/$f ] && echo "$B/$s/$f" >> $lst; done
  for d in $B/$s/boards/*/; do
    id=$(basename "$d")
    for f in row.json out_stats.json bare_stats.json; do [ -f "$d$f" ] && echo "$d$f" >> $lst; done
    [ -f "$B/$s/judge/$id/human_stats.json" ] && echo "$B/$s/judge/$id/human_stats.json" >> $lst
    if [ $q = pw679 ] && { [ $a = old ] || [ $a = new ]; }; then [ -f "${d}board.pcbr" ] && echo "${d}board.pcbr" >> $lst; fi
  done
done; done
for f in $C/baseline/q5_pcbworld_679.json $C/baseline/q1_pcbworld_test.json $C/router/py/bench.py $C/router/py/ingest.py $C/router/py/plat.py /root/pcbr/tmp/l0_table.py; do echo "$f" >> $lst; done
# copy keeping the path under / (data/runs/box/<set>/..., code/<tag>/...)
while IFS= read -r f; do
  rel=${f#/root/pcbr/}; mkdir -p "$O/$(dirname "$rel")"; cp -p "$f" "$O/$rel"
done < $lst
( cd $O && while IFS= read -r f; do rel=${f#/root/pcbr/}; printf '%s  %s  %s  %s\n' "$(sha256sum "$rel" | cut -d' ' -f1)" "$(stat -c %s "$rel")" "$rel" "$f"; done < $lst ) > $O/MANIFEST.txt
echo "files $(wc -l < $lst), bytes $(du -sb $O | cut -f1)"
tar -C /root/pcbr/tmp -cJf /root/pcbr/tmp/L0_rows_$S7.tar.xz L0_rows_$S7
ls -la /root/pcbr/tmp/L0_rows_$S7.tar.xz; sha256sum /root/pcbr/tmp/L0_rows_$S7.tar.xz
