#!/bin/bash
# vip7_p5.sh: the post-T2 slot before the HT-35 gate (coordinator 11-15 ~22:20Z and ~22:40Z). Owner G.
#  - Start: R/P5_f8a1aa4_DONE and R/T2_e4262d1_DONE (any rc), then no t2_box.sh, no run_set driver, no pcbr worker
#    alive (never beside T2; the same conditions as the HT-35 gate's).
#  - KiCad config: its own byte copy of /root/pcbr/xdg/config under R/judgecfg/vip7_P5_f8a1aa4 (as vip7_go.sh; its
#    listing hash against P5's per-set copy d9c873407d0423a8 logged), so the shared config is never written.
#  - Rejudge (the admitted-list replay, F with G1b and G_R100 dropped): box/rejudge_cand.py with P5's tag, unchanged,
#    on the 12 changed non-base picks' stored copper (adm_new.tsv) -> R/p5adm_f8a1aa4_new, and on the kept candidates
#    of the same 12 boards (adm_ctl.tsv, the control) -> R/p5adm_f8a1aa4_ctl; 4 jobs each, one set after the other,
#    nice 5; P5's set env (S3_ADAPT=0, A16=0, ROLES=interim, its GENERATORS), P5's unset list unset.
#  - Listing: A's vip7_A_1115j tree as staged for vip7_go.sh (2da9729), /root/pcbr/tmp/vip7A/vip7A_1115j, inbox tar
#    sha256 cc40713c... and its SHA256SUMS re-checked now; its vip7_box.sh unchanged with RUNS = the two P5 sets (all
#    679 + 36 boards, base-kept boards included) and the two rejudge dirs, OUT = R/vip7_P5_f8a1aa4: lk_vip_v7_list.py
#    on code/ (router cfae244 py/, judge be03e3f tools/ + harness/: fab_floor v7's via_in_pad by KiCad's PAD.HitTest),
#    one KiCad python at a time, nice 19, KPY /usr/bin/python3; vip7_box.sh also repeats the human listing (compared
#    with vip7_A_1115j's by the read-out). No judge lock. Peak RSS of the listing sampled every 2 s.
#  - Read-out: box/p5_v7.py (l0_table_v7.py 758c15c's all4' rule executed from the file, tools/l0_table.py 77c35f0,
#    the P5 tag's bench; the admitted list from adm_picks.tsv and the two rejudge dirs) -> R/vip7_P5_f8a1aa4_ro/.
#  - Marker R/VIP7_P5_f8a1aa4_DONE on every exit after the queue line (rc, time, step); the HT-35 gate
#    (roles_ht35b.sh) waits for it. Pack outbox/vip7_P5_f8a1aa4.tgz: listing, read-out, the rejudge dirs (no kcfg/).
. /root/pcbr/env.sh
R=$PCBR_DATA/runs/box; G=/root/pcbr/tmp; PY=/root/pcbr/venv/bin/python
D=/root/pcbr/tmp/vip7A/vip7A_1115j; A=/root/pcbr/inbox/vip7_A_1115j.tar
OUT=$R/vip7_P5_f8a1aa4; RO=$R/vip7_P5_f8a1aa4_ro; JC=$R/judgecfg/vip7_P5_f8a1aa4; M=$R/VIP7_P5_f8a1aa4_DONE
C=/root/pcbr/code/f8a1aa4-L0-202611150747; V=$G/p5v7; P=/root/pcbr/outbox/vip7_P5_f8a1aa4.tgz
AN=$R/p5adm_f8a1aa4_new; AC=$R/p5adm_f8a1aa4_ctl
for x in $OUT $RO $JC $M $P $AN $AC; do [ -e $x ] && { echo "exists $x"; exit 1; }; done
mkdir -p $RO; LOG=$RO/ENV.txt; step=queued
finish() { rc=$?; echo "rc=$rc t=$(date -u +%FT%TZ) step=$step" > $M; echo "$(date -u +%FT%TZ) marker rc=$rc step=$step" >> $LOG; }
trap finish EXIT
echo "queued=$(date -u +%FT%TZ) driver sha256 $(sha256sum $0 | cut -c1-16) load $(cut -d' ' -f1-3 /proc/loadavg)" > $LOG
# 1. start condition
step=wait
while [ ! -s $R/P5_f8a1aa4_DONE ] || [ ! -s $R/T2_e4262d1_DONE ]; do sleep 60; done
echo "$(date -u +%FT%TZ) P5_f8a1aa4_DONE: $(cat $R/P5_f8a1aa4_DONE); T2_e4262d1_DONE: $(cat $R/T2_e4262d1_DONE)" >> $LOG
while pgrep -f '[t]2_box.sh' > /dev/null || [ "$(pgrep -fc '[r]un_set.py run')" -gt 0 ] || pgrep -x pcbr > /dev/null; do sleep 60; done
echo "$(date -u +%FT%TZ) no T2 set or worker alive (no t2_box.sh, no run_set driver, no pcbr); load $(cut -d' ' -f1-3 /proc/loadavg)" >> $LOG
# 2. checks
step=check
[ "$(sha256sum $A | cut -c1-64)" = cc40713c3d70e86b6f781dc2e9d8b883b339df6c283e1472b42834b54e697eb2 ] || { echo "tar sha256 differs" >> $LOG; exit 1; }
(cd $D && sha256sum -c --quiet SHA256SUMS) >> $LOG 2>&1 || { echo "SHA256SUMS check failed" >> $LOG; exit 1; }
echo "$(date -u +%FT%TZ) A's tree $D: SHA256SUMS OK ($(grep -c . $D/SHA256SUMS) files); vip7_box.sh $(sha256sum $D/vip7_box.sh | cut -c1-16), lk_vip_v7_list.py $(sha256sum $D/lk_vip_v7_list.py | cut -c1-16)" >> $LOG
for f in p5v7/l0_table.py p5v7/l0_table_v7.py p5v7/L0_TABLE_v7.json p5v7/adm_picks.tsv p5v7/adm_new.tsv p5v7/adm_ctl.tsv p5_v7.py rejudge_cand.py; do
  [ -s $G/$f ] || { echo "no $G/$f" >> $LOG; exit 1; }; echo "$(sha256sum $G/$f | cut -c1-16) $f" >> $LOG; done
cp -p $V/adm_picks.tsv $V/adm_new.tsv $V/adm_ctl.tsv $RO/
for q in pw679_f8a1aa4_P5 pwm36_f8a1aa4_P5; do echo "$q: rows $(grep -c . $R/$q/rows.jsonl), boards $(ls $R/$q/boards | wc -l), out.kicad_pcb $(ls $R/$q/boards/*/out.kicad_pcb | wc -l)" >> $LOG; done
listing() { (cd $1 && find . -type f | sort | while read f; do echo "$(sha256sum "$f" | cut -c1-64) $(stat -c %s "$f") $f"; done); }
mkdir -p $JC/cache; ok=0
for try in 1 2 3 4 5 6 7 8 9 10; do
  cp -a /root/pcbr/xdg/config $JC/config.try$try || exit 1
  [ "$(listing $JC/config.try$try)" = "$(listing /root/pcbr/xdg/config)" ] && { mv $JC/config.try$try $JC/config; ok=1; break; }
  sleep 2
done
[ $ok = 1 ] || { echo "config copy never equal" >> $LOG; exit 1; }
h=$(listing $JC/config | sha256sum | cut -c1-16)
echo "$(date -u +%FT%TZ) KiCad config copy $h (try $try) in $JC; P5's per-set copy d9c873407d0423a8: $([ $h = d9c873407d0423a8 ] && echo equal || echo DIFFERS)" >> $LOG
export XDG_CONFIG_HOME=$JC/config XDG_CACHE_HOME=$JC/cache
# 3. the rejudge of the admitted list's changed picks, and the control
step=rejudge
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_LAMBDA_FREE_MM PCBR_LAMBDA_NM PCBR_ROLES PCBR_LB_PTH
unset PCBR_BGA_MINVIA PCBR_BACKSTOP PCBR_SEED0 PCBR_GENERATORS PCBR_F_TAU0 PCBR_F_BAND2 PCBR_F_BAND2_P PCBR_VIP
export PCBR_S3_ADAPT=0 PCBR_A16=0 PCBR_ROLES=interim PCBR_GENERATORS=G1a,G1b,G2,G_S5R,G_VIA,G_OPEN,G_R25,G_R100
echo "PCBR_* for the rejudge: $(env | grep '^PCBR_' | sort | tr '\n' ' ')" >> $LOG
for k in new ctl; do
  echo "$(date -u +%FT%TZ) rejudge $k start; load $(cut -d' ' -f1-3 /proc/loadavg)" >> $LOG
  nice -n 5 $PY $G/rejudge_cand.py run $R/pw679_f8a1aa4_P5 $R/p5adm_f8a1aa4_$k --code $C --picks $V/adm_$k.tsv --jobs 4 --timeout 600 > $RO/rejudge_$k.log 2>&1
  rc=$?; echo "$(date -u +%FT%TZ) rejudge $k rc=$rc rows $(grep -c . $R/p5adm_f8a1aa4_$k/rows.jsonl 2>/dev/null); $(grep -c '"check_ok": true' $R/p5adm_f8a1aa4_$k/logs/*.log 2>/dev/null | grep -c ':1$') boards with check_ok" >> $LOG
  cat $R/p5adm_f8a1aa4_$k/runs.jsonl >> $LOG 2>/dev/null
  [ $rc = 0 ] || echo "$(date -u +%FT%TZ) REJUDGE $k FAILED (rc=$rc): the listing and the P5 read-out go on without it" >> $LOG
done
unset PCBR_S3_ADAPT PCBR_A16 PCBR_ROLES PCBR_GENERATORS
RA=""; ADM=""
for k in new ctl; do ls $R/p5adm_f8a1aa4_$k/boards/*/out.kicad_pcb > /dev/null 2>&1 && RA="$RA p5adm_f8a1aa4_$k"; done
[ "$RA" = " p5adm_f8a1aa4_new p5adm_f8a1aa4_ctl" ] && ADM="--adm-picks $V/adm_picks.tsv --adm-new $AN --adm-ctl $AC"
echo "rejudge dirs listed:${RA:- none}; admitted-list read-out: $([ -n "$ADM" ] && echo yes || echo NO)" >> $LOG
# 4. the listing
step=listing
( peak=0; while [ ! -e $RO/listing.end ]; do
    s=$(ps -eo rss,args | awk '/[l]k_vip_v7_list/ {t += $1} END {print t + 0}')
    [ "$s" -gt "$peak" ] && { peak=$s; echo $peak > $RO/peak_rss_kb.txt; }; sleep 2; done ) &
echo "$(date -u +%FT%TZ) listing start; load $(cut -d' ' -f1-3 /proc/loadavg)" >> $LOG
(cd $D && R=$R OUT=$OUT RUNS="pw679_f8a1aa4_P5 pwm36_f8a1aa4_P5$RA" KPY=/usr/bin/python3 PY=$PY sh vip7_box.sh) >> $LOG 2>&1; rc=$?
touch $RO/listing.end
echo "$(date -u +%FT%TZ) vip7_box.sh rc=$rc; peak RSS of the listing processes $(cat $RO/peak_rss_kb.txt 2>/dev/null) kB" >> $LOG
cat $OUT/RUNLOG.txt $OUT/SUMMARY.txt >> $LOG 2>&1
[ $rc = 0 ] || exit 1
(cd $OUT && sha256sum * > $RO/vip7_P5_f8a1aa4_SHA256.txt)
# 5. the read-out
step=readout
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 10 $PY -I $G/p5_v7.py --runs $R --code $C \
  --l0-table $V/l0_table.py --v7 $V/l0_table_v7.py --vip-l0 $R/vip7_A_1115j --vip-p5 $OUT --expect $V/L0_TABLE_v7.json \
  --q5 $C/baseline/q5_pcbworld_679.json --out $RO --human-old $R/vip7_A_1115j/human_pw679.jsonl \
  --human-new $OUT/human_pw679.jsonl $ADM > $RO/p5_v7.log 2>&1; rrc=$?
echo "$(date -u +%FT%TZ) p5_v7.py rc=$rrc; $(grep -m1 'Result:' $RO/P5_V7.md)" >> $LOG
# 6. pack
step=pack
tar -czf $P --exclude=kcfg --exclude=locks -C $R vip7_P5_f8a1aa4 vip7_P5_f8a1aa4_ro $(cd $R && ls -d p5adm_f8a1aa4_new p5adm_f8a1aa4_ctl 2>/dev/null) || exit 1
echo "$(sha256sum $P | cut -c1-64) $(stat -c %s $P) $P" >> $LOG
step=done
exit $rrc
