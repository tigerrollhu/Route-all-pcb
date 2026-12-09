#!/bin/bash
# abj_l0_note.sh: ABJ.md of the L0 A/B rewritten so the vacuous router contract reads as such (coordinator 11-15): the
# first version kept as ABJ_v1.md / .json; abj_cmp.py (new version: router_contract real / vacuous per board) on the
# same rejudges; judge_fields.py on L0's six sets (FIELDS.md: the pre-landing reports lack class_dru_min_nm,
# pair_gap_nm, fab_via) (G)
. /root/pcbr/env.sh
A=/root/pcbr/abj; R=$PCBR_DATA/runs/box; O=$R/abj_1115d; TL=$A/tools; PY=/root/pcbr/venv/bin/python
SETS="pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn"
[ -e $O/ABJ_v1.md ] || { cp -a $O/ABJ.md $O/ABJ_v1.md; cp -a $O/ABJ.json $O/ABJ_v1.json; }
$PY $TL/judge_fields.py $O $(for s in $SETS; do echo $R/$s; done) > $O/fields.log 2>&1; echo "fields rc=$?"
$PY $TL/abj_cmp.py $R $O --head-code $A/head --dev-code $A/dev_d --head-root $O/head --dev-root $O/dev_d --sets $SETS \
  --dev-label judge_A_1115d.tar > $O/abj_cmp_v2.log 2>&1; echo "abj_cmp rc=$?"
{ echo ""; echo "## Verdict (coordinator 11-15)"; echo ""
  echo "NOT PASSED. L0's judge-side reports are the fd79fd0 S0's, before 05a3269's landing: they carry no fab_via block"
  echo "(nor class_dru_min_nm / pair_gap_nm; FIELDS.md), so router_contract_violations 0 on L0 is vacuous, not a pass,"
  echo "and fab_floor v4 falls back to the old neck rule (0199, the humans). Rerun on L1's six sets with A's 1115e"
  echo "(fab_floor v5): box/l0/abj_go_l1.sh."; } >> $O/ABJ.md
cat $O/FIELDS.md; grep -n 'router_contract\|Verdict\|NOT PASSED' $O/ABJ.md | head -12
