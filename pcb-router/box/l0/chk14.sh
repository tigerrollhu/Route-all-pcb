#!/bin/bash
# chk14.sh: L0's wall times per set (start / DONE), env.sh's PCBR lines, and the P3 switches in L0's rows (G)
R=/root/pcbr/data/runs/box
for s in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn; do
  st=$(/root/pcbr/venv/bin/python -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("started") or d.get("t") or d.get("start") or list(d)[:8])' $R/$s/set.json 2>/dev/null)
  dn=$(/root/pcbr/venv/bin/python -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("t"), d.get("run_id"))' $R/$s/DONE.json 2>/dev/null)
  echo "$s start=$st done=$dn"
done
grep -n PCBR /root/pcbr/env.sh
grep -c '"arm"' $R/pw679_fd79fd0_L0new/rows.jsonl
grep -h 'PW-679\|PW-M\|rc=' $R/L0_fd79fd0* 2>/dev/null; ls $R | grep -i 'l0.*log\|L0_' | head
cat /proc/loadavg; date -u +%FT%TZ
