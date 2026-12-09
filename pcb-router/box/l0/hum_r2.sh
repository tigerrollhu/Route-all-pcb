#!/bin/bash
# hum_r2.sh: the L1 A/B's PW humans again (G, 11-15). The first run (abj_go_l1b.sh step 3, R/abj_dev_e_l1/humans) errored
# on all 679 boards: abj_humans.py's `one` lacked harness/ on sys.path (ModuleNotFoundError: kicad_env). Fixed copy
# /root/pcbr/abj/tools/abj_humans_r2.py (judge repo box/abj_humans.py; also keeps the DRC copies: nothing deleted).
# Smoke on 0301 first (both sides rc 0), then all 679 into R/abj_dev_e_l1/humans_r2 (nice 19, 8 jobs, beside ROLES).
# The old humans/ stays as it is. Marker R/HUMANS_R2_DONE.
. /root/pcbr/env.sh
unset PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_H_RETRY PCBR_ROLES
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
R=/root/pcbr/data/runs/box; O=$R/abj_dev_e_l1; S=$R/pw679_05a3269_L1new; PY=/root/pcbr/venv/bin/python
T=/root/pcbr/abj/tools/abj_humans_r2.py; K="--head /root/pcbr/abj/head --devd /root/pcbr/abj/dev_e"
[ -e $O/humans_r2 ] && { echo "exists $O/humans_r2"; exit 1; }
M=$O/humans_r2_smoke; mkdir -p $M/_env/config
cp -a /root/.config/kicad $M/_env/config/
id=$(grep -o '"id": "0301[^"]*"' $S/rows.jsonl | head -n 1 | cut -d'"' -f4)
echo "smoke $id start $(date -u +%FT%TZ)"
XDG_CONFIG_HOME=$M/_env/config XDG_CACHE_HOME=$M/_env/cache $PY $T one $S $M --id "$id" $K > $M/stdout.txt 2>&1
echo "smoke rc=$? $(date -u +%FT%TZ)"; tail -n 5 $M/stdout.txt
$PY - $M/one_$id.json <<'EOF'
import json, sys
r = json.load(open(sys.argv[1]))
print(json.dumps({k: r.get(k) for k in ("id", "error", "head", "dev_d")})[:900])
ok = not r.get("error") and (r.get("head") or {}).get("rc") == 0 and (r.get("dev_d") or {}).get("rc") == 0
open(sys.argv[1] + ".ok", "w").write("ok" if ok else "bad")
EOF
grep -q '^ok$' $M/one_$id.json.ok || { echo "rc=1 smoke failed t=$(date -u +%FT%TZ)" > $R/HUMANS_R2_DONE; exit 1; }
echo "full run start $(date -u +%FT%TZ) load $(cut -d' ' -f1 /proc/loadavg)"
nice -n 19 $PY $T run $S $O/humans_r2 $K --jobs 8 > $O/humans_r2.log 2>&1; rc=$?
echo "full run rc=$rc $(date -u +%FT%TZ)"; head -n 12 $O/humans_r2/HUMANS.md
echo "rc=$rc t=$(date -u +%FT%TZ)" > $R/HUMANS_R2_DONE
