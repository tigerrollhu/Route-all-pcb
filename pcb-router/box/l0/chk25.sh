#!/bin/bash
# chk25.sh [wait s]: the pair-close smoke test's state (G)
O=/root/pcbr/data/runs/box/m5c_smoke; sleep ${1:-0}
date -u +%FT%TZ; cut -d' ' -f1-3 /proc/loadavg; cat $O/ENV.txt; echo "--- s0j"; tail -n 5 $O/s0j.log; cat $O/s0j/*.status.json 2>/dev/null | grep -E '"(ok|error|roles_mode|s)"|report_has' -A3 | head -20
tail -n 8 $O/s0j/_env/*/stdout.txt 2>/dev/null | cut -c1-200
echo "--- pair"; cat $O/c0_dash/walls.txt 2>/dev/null; cat $O/TALLY_dash.txt 2>/dev/null | head -12
echo "--- judge"; tail -n 5 $O/judge.log 2>/dev/null; tail -n 15 $O/judge/_env/*/stdout.txt 2>/dev/null | cut -c1-220
cat $O/judge/dash/*/m5c_judge.json 2>/dev/null | head -60
echo "--- report"; head -30 $O/M5CLOSE.md 2>/dev/null; tail -5 $O/report.log 2>/dev/null; cat /root/pcbr/data/runs/box/m5c_smoke.out
