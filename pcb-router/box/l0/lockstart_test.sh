#!/bin/bash
# lockstart_test.sh: one-board check of start_lock.sh.new before the per-set lock switch (coordinator 11-15): board
# 0021 of PW-679 at code/current (not re-pointed), 1 worker x 2 threads, L0 NEW's options; the driver's environment
# (PCBR_KICAD_LOCK, XDG_*), the set's judge lock file, JUDGE_LOCK.txt, the header line in the log, the row (G)
. /root/pcbr/env.sh
R=$PCBR_DATA/runs/box; G=/root/pcbr/tmp; PY=/root/pcbr/venv/bin/python
C=$(readlink -f /root/pcbr/code/current); s7=$(basename $C); s7=${s7%%-*}; S=lockstart_test_$s7${1:-}; O=$G/lockstart_test${1:-}
[ -e $R/$S ] && { echo "exists $S"; exit 1; }
rm -rf $O; mkdir -p $O
SRC=$(ls $C/baseline/q5_pcbworld_679.json $C/box/q5_pcbworld_679.json 2>/dev/null | head -1)
$PY - $SRC $O/q.json <<'EOF'
import json, sys
q = json.load(open(sys.argv[1], encoding="utf-8"))
sub = [x for x in q if x["id"].startswith("0021_")]
json.dump(sub, open(sys.argv[2], "w", encoding="utf-8"), indent=1)
print(len(sub), "boards:", [x["id"] for x in sub])
EOF
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_ROLES PCBR_BGA_MINVIA PCBR_BACKSTOP
echo "code/current $C start $(date -u +%FT%TZ)" > $O/ENV.txt
LOCK_LOG=$O/ENV.txt bash $G/start_lock.sh.new $S $O/q.json 1 2 --timeout 900 --timeout-hard 3600 --env PCBR_S3_ADAPT=0 --env PCBR_A16=0
echo "start_lock rc=$?"
pid=$($PY -c "import json,sys; print(json.load(open(sys.argv[1]))['pid'])" $R/$S/driver.pid)
echo "== driver $pid environment"; tr '\0' '\n' < /proc/$pid/environ | grep -E '^(PCBR_KICAD_LOCK|XDG_CONFIG_HOME|XDG_CACHE_HOME|PCBR_S3_ADAPT|PCBR_A16)=' | sort
while [ ! -s $R/$S/DONE.json ]; do sleep 5; done
echo "== done $(date -u +%FT%TZ)"
echo "== ENV.txt"; cat $O/ENV.txt
echo "== JUDGE_LOCK.txt"; cat "$R/$S/JUDGE_LOCK.txt"
echo "== judgecfg"; ls -la $R/judgecfg/$S $R/judgecfg/$S/cache
echo "== row"; $PY - $R/$S/rows.jsonl <<'EOF'
import json, sys
for x in open(sys.argv[1], encoding="utf-8"):
    r = json.loads(x)
    print({k: r.get(k) for k in ("id", "status", "all4", "verdict", "vias", "wirelength_mm", "kicad_lock_wait_s", "fab_floor")} )
    print(sorted(k for k in r if "lock" in k.lower()))
EOF
