#!/bin/bash
# netpchk3.sh: the PC paths tune_m6's apply / judge stages reach on the box (pipeline.kicad_lock, tune_kicad, judge_hard),
# and what ROLES needs before chain6b can start it (G)
C=/root/pcbr/code/4307add-202611150243
grep -n 'def kicad_lock' -A 14 $C/router/py/pipeline.py | head -n 24
echo "== tune_kicad"; grep -n 'C:\\\|KICAD\|kicad_env\|def apply\|def board_with_len_rules\|subprocess\|python' $C/router/py/tune_kicad.py | head -n 20
echo "== judge_hard"; grep -n '^[A-Z_0-9]* = \|^def judge\|^def resolve_slug' $C/tools/judge_hard.py | head -n 30
echo "== harness/kicad_env.py"; grep -n 'KICAD_PY\|def ' $C/harness/kicad_env.py | head -n 12
echo "== box K9 / human cache"; ls -d /root/pcbr/data/boards/hardtier_k9 /root/pcbr/data/runs/judge_hard/human_cache 2>&1; ls /root/pcbr/data/boards/hardtier_k9 | head -n 5
echo "== ROLES prerequisites"; cat /root/pcbr/code/4d75aec-202611150419/BUILD.done; ls -la /root/pcbr/data/runs/box/LOCK_PERSET_PASS /root/pcbr/data/runs/box/ABJ_L1_DONE
echo "== m6_ja1 how"; ls /root/pcbr/data/runs/box/m6_ja1 | head; head -c 600 /root/pcbr/data/runs/box/m6_ja1/ENV.txt 2>/dev/null
