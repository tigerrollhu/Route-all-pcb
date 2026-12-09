#!/bin/bash
# fillscan.sh <out name>: box/fillscan.py over L0 (all arms, both queues), gate2's sets (running: boards so far),
# P3's sets (boards so far), E1 at 4307add (H37), E1 / M6 at 762180c (their S0 sets ht35_e1_762180c/{int,mrg}; e1_ and
# m6_strict_762180c keep no board file), and the HT-P S0 dirs of the pair work (classgap ON / OFF at fc51a6a, min-via);
# then every S0 log kept beside them grepped for a segfault, and the rc files. python + grep only, nice 10
# (coordinator 11-15) (G)
R=/root/pcbr/data/runs/box; P=/root/pcbr/data/runs; O=$R/${1:-fillscan_1115b}
[ -e $O ] && { echo "exists $O"; exit 1; }
mkdir -p $O
args=""
for s in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn \
         pw679_4307add_G2old pw679_4307add_G2new pw679_4307add_G2newn pwm36_4307add_G2old pwm36_4307add_G2new pwm36_4307add_G2newn \
         pw679_fd79fd0_P3s1 pw679_fd79fd0_P3s2 pw679_fd79fd0_P3l25 pw679_fd79fd0_P3l100 pwm36_fd79fd0_P3s1 pwm36_fd79fd0_P3s2 \
         e1h37_4307add e1h37_4307add_r2 e1_762180c m6_strict_762180c; do
  [ -d $R/$s ] && args="$args $s=$R/$s" || echo "absent: $s"
done
args="$args ht35_762180c_int=$P/ht35_e1_762180c/int=762180c-202611150149 ht35_762180c_mrg=$P/ht35_e1_762180c/mrg=762180c-202611150149"
args="$args classgap_on=$P/pair/classgap_boards=fc51a6a-202611150500 classgap_off=$P/pair/classgap_boards_off=fc51a6a-202611150500"
args="$args minvia=$P/pair/minvia_boards=fc51a6a-202611150500+MINVIA"
echo "start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)"
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 nice -n 10 /root/pcbr/venv/bin/python -I /root/pcbr/tmp/fillscan.py $O $args > $O/scan.log 2>&1
rc=$?; echo "scan rc=$rc $(date -u +%FT%TZ)"
# S0 logs beside the HT / pair S0 runs, and the rc files
{ echo "== segfault lines in S0 logs (batch.log, *.log, *stderr*) under ht35_e1_762180c, pair/{classgap_boards,classgap_boards_off,minvia_boards}"
  for d in $P/ht35_e1_762180c $P/pair/classgap_boards $P/pair/classgap_boards_off $P/pair/minvia_boards; do
    n=$(find $d \( -name '*.log' -o -iname '*stderr*' \) -type f | wc -l)
    hits=$(find $d \( -name '*.log' -o -iname '*stderr*' \) -type f -print0 | xargs -0 -r grep -l -i -E 'segmentation fault|sigsegv|core dumped|signal 11|rc=-11|returncode -11' 2>/dev/null)
    echo "$d: $n log files; naming a segfault: $(echo -n "$hits" | grep -c .)"; [ -n "$hits" ] && echo "$hits"
  done
  echo "== rc files"; for f in $P/ht35_e1_762180c/rc.txt $P/pair/*rc*.txt $P/pair/minvia_s0.out $P/pair/classgap_cmp.log; do [ -f $f ] && { echo "-- $f"; grep -v 'rc=0' $f | head -20; echo "(lines $(grep -c . $f), rc!=0 shown above)"; }; done
  echo "== the set rows: crash / error rows per L0 / G2 / P3 set"
  for s in $(ls $R | grep -E '_(L0|G2|P3)'); do [ -f $R/$s/rows.jsonl ] && echo "$s rows $(grep -c . $R/$s/rows.jsonl) crash $(grep -c '"crash": true' $R/$s/rows.jsonl) error $(grep -c '"error": "' $R/$s/rows.jsonl)"; done
} > $O/LOGS.txt 2>&1
cat $O/LOGS.txt
echo "end $(date -u +%FT%TZ)"
