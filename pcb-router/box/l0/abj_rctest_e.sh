#!/bin/bash
# abj_rctest_e.sh [dev name]: the router-contract test on A's 1115e dev tree before the L1 A/B (coordinator 11-15:
# "Re-run the router-contract test on dev_e before the A/B"). Waits until abj_go_l1.sh has built /root/pcbr/abj/<dev>
# (its ENV.txt says "waiting for L1_05a3269_DONE"), checks the package's four file hashes, then:
#  1. abj_viatest.sh on the dev tree (H38, judge S0 by the tree's ingest.py = router 05a3269, a landing report; the four
#     lk_viatest cases, fab_floor --no-drc, lk_viatest_rows.py); verdicts compared line for line with 1115d's run
#     (R/abj_viatest_H38_d, = 1115c), and the cases' fab_floor output (by_type, via_below_class, router_contract,
#     human_* and examples) compared key by key with 1115d's; v5's new fields printed;
#  2. lk_rc_unchecked.py <dev> (checked 0 / 2, not checked, absent, fab v2 row);
#  3. lk_banner_test.py <dev> <L0 NEW PW-M rows.jsonl> <scratch> (stale-rows banner, Freerouting exemption).
# One KiCad process at a time, nice 5. Out $R/abj_rctest_<dev>/RCTEST.txt; marker $R/ABJ_RCTEST_DONE (G)
. /root/pcbr/env.sh
DN=${1:-dev_e}; A=/root/pcbr/abj; D=$A/$DN; R=$PCBR_DATA/runs/box; W=$R/abj_rctest_$DN; GO=$R/abj_${DN}_l1/ENV.txt
PY=/root/pcbr/venv/bin/python; V=$R/abj_viatest_H38_${DN#dev_}; VD=$R/abj_viatest_H38_d
trap 'echo "rc=$? t=$(date -u +%FT%TZ)" > $R/ABJ_RCTEST_DONE' EXIT
[ -e $W ] && { echo "exists $W"; exit 1; }; [ -e $V ] && { echo "exists $V"; exit 1; }; mkdir -p $W
n=0; until grep -q 'waiting for L1_05a3269_DONE' $GO 2>/dev/null; do sleep 10; n=$((n + 1)); [ $n -gt 90 ] && { echo "no dev tree after 15 min" > $W/RCTEST.txt; exit 1; }; done
{ echo "dev tree $D (abj_go_l1.sh build: $(head -n 1 $GO))  start $(date -u +%FT%TZ) load $(cut -d' ' -f1-3 /proc/loadavg)"
  echo "== package hashes (coordinator: fab_floor b35d9d6a84231dd3, bench 2e1fe5333bfa8ca6, evaluate 94533b68e33bf7b1, judge_ab e7f081695d1db97a)"
  sha256sum $D/tools/fab_floor.py $D/router/py/bench.py $D/harness/evaluate.py $D/results/S0_LAND/scripts/judge_ab.py \
    $D/results/S0_LAND/scripts/lk_*.py /root/pcbr/tmp/abj_viatest.sh $0 | cut -c1-16,65-; } > $W/RCTEST.txt
ok=1
for p in tools/fab_floor.py:b35d9d6a84231dd3 router/py/bench.py:2e1fe5333bfa8ca6 harness/evaluate.py:94533b68e33bf7b1 results/S0_LAND/scripts/judge_ab.py:e7f081695d1db97a; do
  [ "$(sha256sum $D/${p%%:*} | cut -c1-16)" = "${p##*:}" ] || { echo "HASH MISMATCH ${p%%:*}" >> $W/RCTEST.txt; ok=0; }
done
[ $ok = 1 ] || exit 1
# 1. viatest
echo "== 1. viatest (abj_viatest.sh $D $V)" >> $W/RCTEST.txt
nice -n 5 bash /root/pcbr/tmp/abj_viatest.sh $D $V > $W/viatest.txt 2>&1
grep -E ' rc ' $V/ENV.txt >> $W/RCTEST.txt
echo "rows: $(tail -n 1 $V/verdicts.txt)" >> $W/RCTEST.txt
if cmp -s $VD/verdicts.txt $V/verdicts.txt; then echo "verdicts 1115e = 1115d, line for line" >> $W/RCTEST.txt
else echo "verdicts 1115e DIFFER from 1115d:" >> $W/RCTEST.txt; diff $VD/verdicts.txt $V/verdicts.txt >> $W/RCTEST.txt; fi
$PY -I - $VD/cases $V/cases >> $W/RCTEST.txt 2>&1 <<'EOF'
import json, os, sys
d, e = sys.argv[1:3]
keys = ("by_type", "via_below_class", "human_via_below_class", "router_contract", "pair_gap_neck", "human_fab_by_type",
        "examples")
for c in ("base", "vA", "vB", "vC"):
    x = json.load(open(os.path.join(d, c + ".fab.json"), encoding="utf-8"))
    y = json.load(open(os.path.join(e, c + ".fab.json"), encoding="utf-8"))
    diff = [k for k in keys if x.get(k) != y.get(k)]
    print("fab %s: %s; v5 fields fab_floor_version=%s fab_inputs=%s fab_inputs_missing=%s router_contract=%s" % (
        c, "1115e = 1115d on " + ",".join(keys) if not diff else "DIFFER on " + ",".join(diff),
        y.get("fab_floor_version"), y.get("fab_inputs"), y.get("fab_inputs_missing"), y.get("router_contract")))
    for k in diff:
        print("   %s: 1115d %s | 1115e %s" % (k, json.dumps(x.get(k))[:300], json.dumps(y.get(k))[:300]))
EOF
# 2. rc_unchecked
echo "== 2. lk_rc_unchecked.py" >> $W/RCTEST.txt
$PY -I $D/results/S0_LAND/scripts/lk_rc_unchecked.py $D >> $W/RCTEST.txt 2>&1; echo "rc_unchecked rc=$?" >> $W/RCTEST.txt
# 3. banner + Freerouting exemption
echo "== 3. lk_banner_test.py (old rows: $R/pwm36_fd79fd0_L0new/rows.jsonl, $(wc -l < $R/pwm36_fd79fd0_L0new/rows.jsonl) rows)" >> $W/RCTEST.txt
$PY -I $D/results/S0_LAND/scripts/lk_banner_test.py $D $R/pwm36_fd79fd0_L0new/rows.jsonl $W/banner_scratch >> $W/RCTEST.txt 2>&1
echo "banner rc=$?" >> $W/RCTEST.txt
echo "end $(date -u +%FT%TZ)" >> $W/RCTEST.txt
exit 0
