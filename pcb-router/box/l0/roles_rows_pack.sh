#!/bin/bash
# roles_rows_pack.sh [--size]: the ROLES gate's rows for its independent check (coordinator 11-15), the layout of
# L1_rows_05a3269 (paths kept under /root/pcbr/, MANIFEST.txt = sha256, size, rel path, box path):
#   per set (pw679 / pwm36 _4d75aec_ROLESnew): rows.jsonl set.json DONE.json TABLE.md CENSUS.md JUDGE_LOCK.txt
#   per board: boards/<id>/{row,row_base,out_stats,bare_stats,s0_stats}.json; judge/<id>/{human_stats.json,
#              ingest_report.json, fab_floor/fab_floor.json}
#   board.pcbr of both sides (L1new and ROLES) for the inner-layer boards: PW-679's 40 and PW-M's 36
#   S0_SHA256.txt: per arm and board, boards/<id>/board.pcbr sha256 of L1new and of ROLES, same / DIFF
#   ROUTES_SHA256.tsv: per board and routes file (S3 detail*, S5 opt*, S6 others), both sides, raw and route_gate-filtered
#   sha256 (box/roles_rhash.py), with a same / DIFF pair line
#   tools: /root/pcbr/tmp/{roles_cmp.py (r1, 2cbccb4b), roles_cmp_r2.py (r2), route_gate.py, roles_row2.py,
#          roles_chk2.py, roles_rhash.py, roles_gate.sh}; out: R/roles_4d75aec (ENV, GATE_*, ROLES_* r1, r2/)
# With --size: prints the byte total of the copy list and stops. Output /root/pcbr/tmp/ROLES_rows_4d75aec.tar.xz (G)
B=/root/pcbr/data/runs/box; N=ROLES_rows_4d75aec; O=/root/pcbr/tmp/$N; PY=/root/pcbr/venv/bin/python
[ -e $O ] && { echo "exists $O"; exit 1; }
lst=/root/pcbr/tmp/$N.list; : > $lst
for q in pw679 pwm36; do
  s=${q}_4d75aec_ROLESnew; L=${q}_05a3269_L1new
  for f in rows.jsonl set.json DONE.json TABLE.md CENSUS.md JUDGE_LOCK.txt; do [ -f $B/$s/$f ] && echo "$B/$s/$f" >> $lst; done
  for d in $B/$s/boards/*/; do
    id=$(basename "$d")
    for f in row.json row_base.json out_stats.json bare_stats.json s0_stats.json; do [ -f "$d$f" ] && echo "$d$f" >> $lst; done
    for f in human_stats.json ingest_report.json fab_floor/fab_floor.json; do [ -f "$B/$s/judge/$id/$f" ] && echo "$B/$s/judge/$id/$f" >> $lst; done
    if [ "$(grep -c '^LAYER ' "$B/$L/boards/$id/board.pcbr")" -gt 2 ]; then
      echo "$B/$L/boards/$id/board.pcbr" >> $lst; echo "${d}board.pcbr" >> $lst; fi
  done
done
for f in /root/pcbr/tmp/roles_cmp.py /root/pcbr/tmp/roles_cmp_r2.py /root/pcbr/tmp/route_gate.py /root/pcbr/tmp/roles_row2.py \
  /root/pcbr/tmp/roles_chk2.py /root/pcbr/tmp/roles_rhash.py /root/pcbr/tmp/roles_gate.sh; do [ -f $f ] && echo "$f" >> $lst || echo "missing $f"; done
find $B/roles_4d75aec -type f | sort >> $lst
echo "files $(wc -l < $lst), bytes $(tr '\n' '\0' < $lst | du -cb --files0-from=- | tail -n 1 | cut -f1); inner-layer board.pcbr files $(grep -c 'board.pcbr$' $lst)"
[ "$1" = --size ] && exit 0
mkdir -p $O
while IFS= read -r f; do rel=${f#/root/pcbr/}; mkdir -p "$O/$(dirname "$rel")"; cp -p "$f" "$O/$rel"; done < $lst
{ echo "# arm  board  L1new_sha256  ROLES_sha256  same|DIFF   (boards/<id>/board.pcbr; L1new = <q>_05a3269_L1new, ROLES = <q>_4d75aec_ROLESnew)"
  for q in pw679 pwm36; do L=$B/${q}_05a3269_L1new; S=$B/${q}_4d75aec_ROLESnew
    for d in $S/boards/*/; do id=$(basename "$d")
      x=$(sha256sum "$L/boards/$id/board.pcbr" 2>/dev/null | cut -d' ' -f1); y=$(sha256sum "$S/boards/$id/board.pcbr" | cut -d' ' -f1)
      [ -n "$x" ] || x=missing
      printf '%s  %s  %s  %s  %s\n' $q "$id" $x $y "$( [ "$x" = "$y" ] && echo same || echo DIFF )"; done; done; } > $O/S0_SHA256.txt
printf 'arm\tboard\tfile\tstage\tside\traw_sha256\tfiltered_sha256\n' > $O/ROUTES_SHA256.tsv
for q in pw679 pwm36; do $PY /root/pcbr/tmp/roles_rhash.py $B/${q}_05a3269_L1new $B/${q}_4d75aec_ROLESnew $q $O/ROUTES_SHA256.tsv; done
echo "S0 DIFF per arm:"; awk 'NR > 1 && $NF == "DIFF" {print $1}' $O/S0_SHA256.txt | sort | uniq -c
echo "$O/S0_SHA256.txt" >> $lst; echo "$O/ROUTES_SHA256.tsv" >> $lst
( cd $O && while IFS= read -r f; do rel=${f#/root/pcbr/}; case "$f" in $O/*) rel=${f#$O/};; esac
  printf '%s  %s  %s  %s\n' "$(sha256sum "$rel" | cut -d' ' -f1)" "$(stat -c %s "$rel")" "$rel" "$f"; done < $lst ) > $O/MANIFEST.txt
echo "copied bytes $(du -sb $O | cut -f1)"
nice -n 10 tar -C /root/pcbr/tmp -cJf /root/pcbr/tmp/$N.tar.xz $N
ls -la /root/pcbr/tmp/$N.tar.xz; sha256sum /root/pcbr/tmp/$N.tar.xz
