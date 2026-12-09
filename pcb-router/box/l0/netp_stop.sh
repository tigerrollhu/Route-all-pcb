#!/bin/bash
# netp_stop.sh: stop the hung m6_netp.sh by its exact PID (G, 11-15). Its tune_m6.py runs ended rc=1 on all three boards
# (tune_prep.HT is a PC path on the box), its judge-start then died (no boards.json), and it sat in its JUDGE_MARK wait.
# chain5.sh then logs the rc and writes CHAIN5_DONE, so chain6b.sh goes on to the ROLES gate. Nothing is deleted.
R=/root/pcbr/data/runs/box
a=$(tr '\0' ' ' < /proc/389063/cmdline 2>/dev/null)
[ "$a" = "bash /root/pcbr/tmp/m6_netp.sh " ] || { echo "389063 is not m6_netp.sh: [$a]"; exit 1; }
kill 389063; sleep 3
[ -d /proc/389063 ] && echo "389063 still alive" || echo "389063 stopped $(date -u +%FT%TZ)"
sleep 40
tail -n 2 $R/CHAIN5.log; cat $R/CHAIN5_DONE; tail -n 2 $R/CHAIN6.log
pgrep -af 'roles_gate|run_set.py' | cut -c1-150 | head -n 5
