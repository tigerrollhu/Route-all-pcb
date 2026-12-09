#!/bin/bash
# t2r_r4.sh (11-16): T2R's R4 on the box (director 11-16, R4; ledger 11-16 11:23 and 11:24): the v2 copy judged again
# on the copper the run kept, then the frozen read-out's report on it. It runs after G's crash-retry identity test (A)
# and S5 U1 (B), never beside U1 (the quiet check refuses to start while either runs). Steps, stopping at the first
# failure:
#   1. quiet check and RUNARGS.txt in <log dir> (design/RUN_RECORDS.md: argv, cwd, sha256 of every file used, env by
#      prefix only); the kit, the frozen scripts and R1's inputs checked by sha256 (KIT.sha256, R1_INPUTS.sha256: the
#      files the checker read in the pull t2r_9c73490_full_ro_pull_1116);
#   2. per set, one after the other: rejudge_l0_kept.py run, the same call as t2r_full.sh:82 (L0's pack, --jobs 16, the
#      env of t2r_full.sh: env.sh and the unset list of t2r_full.sh:44-45) except the script and the new out dir
#      $R/t2r_9c73490_full_r4/v2k_<set>; then every board's process rc 0 and one row per board of the set;
#   3. t2r_valid.py --v2 on the new dirs, as t2r_full.sh:84 -> $R/t2r_9c73490_full_r4/VALID_v2.txt (must read PASS);
#   4. t2r_ro.py verdicts (frozen, d9589f6) per set under L0, as t2r_ro.sh:25 -> $R/t2r_9c73490_full_r4_ro/v2_<set>.json;
#   5. the controls, t2r_r4_ctl.py, on the four sets with --rows -> R4_CTL.txt; a FAIL stops everything here (rc 2);
#   6. NOTES.txt = R1's NOTES.txt plus the R4 lines (label, the 22:14 sentence, R1 kept on file, the controls' lines);
#   7. t2r_ro.py report with t2r_ro.sh:77-85's arguments except the four --v2 files, the second --valid-txt and --notes
#      (the new ones) and --md / --json (the new RO dir); every other input is R1's, as it is;
#   8. the marker $R/t2r_9c73490_full_r4_ro/T2R_R4_DONE (rc, step, the report's last line).
# The frozen t2r_ro.py / t2r_valid.py are used as they are. Deletes nothing: both out roots must not exist yet
# (rejudge_l0's own rmtree only clears a board's out dir inside the new root, which is fresh).
# Usage: bash t2r_r4.sh <log dir>   (the dir exists; RUNARGS.txt must not)
set -u
. /root/pcbr/env.sh
L=${1:-}
{ [ -n "$L" ] && [ -d "$L" ]; } || { echo "usage: bash t2r_r4.sh <log dir (must exist)>"; exit 1; }
[ -e "$L/RUNARGS.txt" ] && { echo "exists $L/RUNARGS.txt"; exit 1; }
SELF=$(readlink -f "$0"); K=$(dirname "$SELF")
s7=9c73490; T=9c73490-202611151253; SF=T2R; R=$PCBR_DATA/runs/box; PY=/root/pcbr/venv/bin/python
C=/root/pcbr/code/$T; L0=/root/pcbr/code/fd79fd0-202611142309; PT=/root/pcbr/p5tools
D=/root/pcbr/tmp/t2rro; DV=/root/pcbr/tmp/t2rp2
O=$R/t2r_${s7}_full; RO=$R/t2r_${s7}_full_ro; MK=$R/T2R_FULL_${s7}_DONE; MKR=$R/T2R_FULL_RO_${s7}_DONE
N4=$R/t2r_${s7}_full_r4; RO4=$R/t2r_${s7}_full_r4_ro; MK4=$RO4/T2R_R4_DONE
SETS="pw679_${s7}_${SF}_off pw679_${s7}_${SF}_on pwm36_${s7}_${SF}_off pwm36_${s7}_${SF}_on"
LABEL4="v2, pooled line only; R4: the kept copper (bug fix, director 11-16)"
PFX='^(PCBR_|S5U_|KICAD|JAVA|PYTHON|OMP_|OPENBLAS_|RAYON_|MKL_|CARGO_|RUSTUP_|PATH=)|^[A-Za-z0-9_]*_NUM_THREADS='
rec() {
  {
    echo "== $(date -u +%FT%TZ) launch (t2r_r4.sh, pid $$)"
    echo "argv: $*"
    echo "cwd: $(pwd)"
    for f in "$@"; do [ -f "$f" ] && echo "sha256 $(sha256sum "$f")"; done
    echo "env (design/RUN_RECORDS.md prefixes only):"
    env | grep -E "$PFX" | sort
  } >> $L/RUNARGS.txt
}
note() { echo "$(date -u +%FT%TZ) $*" >> $RO4/ENV.txt; }
n=$(pgrep -fc '[r]un_set.py'); k=$(ps -eo comm | grep -c '^pcbr$'); j=$(pgrep -fc '[j]ava')
f=$(pgrep -fc '[t]2r_pool.py|[t]2r_job.py|[r]ejudge_|[h]15x_|[b]and_driver.py|[p]roof_box.py|[f]1_run.py|[s]5u_run.py|[s]ignoff_retry_box.py|[t]2r_ro\.py|[t]2r_ro_d590027|[g]en_readout.py|[k]icad_watch.sh|[c]argo |[r]ustc ')
{
  echo "== $(date -u +%FT%TZ) t2r_r4.sh start (pid $$; $SELF sha256 $(sha256sum $SELF | cut -c1-64); kit dir $K)"
  echo "quiet check: run_set $n pcbr $k java $j other $f; load $(cut -d' ' -f1-3 /proc/loadavg)"
  echo "memory: $(grep -E '^(MemTotal|MemAvailable):' /proc/meminfo | tr -s ' ' | tr '\n' ' ')"
  echo "argv: $0 $*"
  echo "cwd: $(pwd)"
  echo "env at start, after /root/pcbr/env.sh (design/RUN_RECORDS.md prefixes only):"
  env | grep -E "$PFX" | sort
} > $L/RUNARGS.txt
[ "$n$k$j$f" = "0000" ] || { echo "box not quiet: not started" >> $L/RUNARGS.txt; echo "box not quiet"; exit 4; }
[ -e $N4 ] && { echo "exists $N4" | tee -a $L/RUNARGS.txt; exit 1; }
[ -e $RO4 ] && { echo "exists $RO4" | tee -a $L/RUNARGS.txt; exit 1; }
grep -q '^rc=0 step=done ' $MK 2>/dev/null || { echo "marker $MK does not read rc=0 step=done" | tee -a $L/RUNARGS.txt; exit 4; }
grep -q '^rc=0 step=done ' $MKR 2>/dev/null || { echo "marker $MKR does not read rc=0 step=done" | tee -a $L/RUNARGS.txt; exit 4; }
mkdir -p $RO4
step=start
trap 'rc=$?; echo "rc=$rc step=$step t=$(date -u +%FT%TZ) label: $LABEL4; $(tail -n 1 $RO4/report.log 2>/dev/null)" > $MK4; echo "$(date -u +%FT%TZ) exit rc=$rc step=$step" >> $L/RUNARGS.txt' EXIT
echo "T2R R4 ($LABEL4) start=$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) script sha256 $(sha256sum $SELF | cut -c1-16) kit $K log $L" > $RO4/ENV.txt
step=hashes
# the kit and the frozen scripts (t2r_ro.py d9589f6 = R1's read-out ENV.txt:1; t2r_valid.py = R1's run ENV.txt:2)
cat > $RO4/KIT.sha256 <<EOF
fe99ee853684cfd6b925e00f5007ae88875db28f71ee197dbfd2689d47e04501  $K/rejudge_l0_kept.py
3b4adad649b56acce630302de361b223dc908bf50c1e0e388aa4ed1179c091d8  $K/t2r_r4_ctl.py
1e7035cc78cd5e2c6b2c986c368c605b14586cbba21c7742c496e9a5161f5bf4  $D/t2r_ro.py
f03d49b814b73910c22d42c70b48b257a391f060385ac663f1eecc7baf61b676  $DV/t2r_valid.py
EOF
sha256sum -c $RO4/KIT.sha256 > $RO4/KIT_check.txt 2>&1 || { note "kit or frozen script sha256 differs: $(grep -v ': OK$' $RO4/KIT_check.txt | head -c 400)"; exit 1; }
# R1's inputs, relative to $R, as the checker read them in the pull (x_full of t2r_9c73490_full_ro_pull_1116)
cat > $RO4/R1_INPUTS.sha256 <<'EOF'
a97e99edf0ed42a1fe3b8517db5eea15e064d387c920f77f78e33e68537429b5  t2r_9c73490_full_ro/v7_pw679_9c73490_T2R_off.json
2bd83a85db578a7d0744ae0783dc56b2c5996cfba465419e430f45432602aba7  t2r_9c73490_full_ro/v7_pw679_9c73490_T2R_on.json
dde37963895e3f6a5388b145692aa88dc892d370db346c8cda439264a034c078  t2r_9c73490_full_ro/v7_pwm36_9c73490_T2R_off.json
c9a01ca76dba7536bf776c04ff58aaa07917ab9821685b8a3521394fc310d580  t2r_9c73490_full_ro/v7_pwm36_9c73490_T2R_on.json
18a870595ddc1f0bbccf068127d271bda71bf22857c47f7f83e933285ee4c9ba  t2r_9c73490_full_ro/v2_pw679_9c73490_T2R_off.json
695470bfee7cbb4906323eca4de7f9613783a3c6bfa63df2be160def352b287e  t2r_9c73490_full_ro/v2_pw679_9c73490_T2R_on.json
674bcab9c5826033ddc141b82d28585ea678bd1ad220047eca892347ca70e990  t2r_9c73490_full_ro/v2_pwm36_9c73490_T2R_off.json
67f8428aad02a3473f6763833b45dc6c54a52aca0487828008b42b0ff197b0b5  t2r_9c73490_full_ro/v2_pwm36_9c73490_T2R_on.json
519682c050e134c4c26cabc8650a57430f975f10cb280db1fbfac58142931877  t2r_9c73490_full_ro/GEN_READOUT_pw679_9c73490_T2R_off.txt
89d63cf17781eb0e4180b93e25f924ceba3d29db3195f509a3fb0bd80b0b278d  t2r_9c73490_full_ro/GEN_READOUT_pw679_9c73490_T2R_on.txt
57083aa972fed22f8fbefac0f59782a396770351fc6f74bae7047810829006f8  t2r_9c73490_full_ro/GEN_READOUT_pwm36_9c73490_T2R_off.txt
9ebbd881890fdaf41434bf4924e634572744574053022d0bcb7508cd8e41928a  t2r_9c73490_full_ro/GEN_READOUT_pwm36_9c73490_T2R_on.txt
be41496aa06921cb8932536d91e49efea88a70092bd565fef2a288b825a3b215  t2r_9c73490_full_ro/FLAGS.json
db9e13dc753af1af84794bf24c00ed0419d00eada84ff90a96a1f29d6bc98c48  t2r_9c73490_full_ro/NOTES.txt
c8f414294608b7fa58cb33e5c82e2f462c5a0a38548800d3584a58067cc7b472  t2r_9c73490_full/pool/POOL_DONE.json
de3a1558c01e16daf8a3aa5584a1a2b71526d900bcd648d9f9fefc0fe7836642  t2r_9c73490_full/pool/LEDGER.jsonl
725211315c0988d6181d65fcc1dd530f0d43d695de65ae002e971cd749814100  t2r_9c73490_full/VALID.txt
56a6308fdcccf1f837b13f7f29a2b55c436bce92297872a1587b7edae2737138  t2r_9c73490_full/T2R_PAIR_pw679.md
23dc81ef8669fdeb5a476ef295342c6862661b67667eb2895f69cd1b338a9ffd  t2r_9c73490_full/T2R_PAIR_pwm36.md
0a947a921ba02dbf0962dc7c9d11fa2f043b858a1813d575fde9f2d45bc12732  t2r_9c73490_full/T2R_CREDIT_pw679.md
13f32c7a393ec25095108ee75e7cecea927c6068329e969f2bde9efa3563b963  t2r_9c73490_full/T2R_CREDIT_pwm36.md
82f36ce0f42880b1e3bcc242cb3904e71cf12404c166cabffa91ef3d7f880bf3  t2r_9c73490_full/load.log
70f2e9b083d77e43535f0508416ec993c69bee205780fb37f5423fb9504bf76c  t2r_9c73490_full/ENV.txt
e5cb29158fe1600c2884605fbd86b9f1d7b8d5258c73e207fc12df4f47669d56  pw679_9c73490_T2R_off/rows.jsonl
fe69ff839ecefd7560c30bf4184cf73af42000c31561bb7b8b7841bfeab32209  pw679_9c73490_T2R_on/rows.jsonl
ba4fc4bf6a3a034bf74524e6778854a42765853443c38fd6655e170a2e043afd  pwm36_9c73490_T2R_off/rows.jsonl
d50b2222b48b299f11c7a035c8de7dacbbb9ef22216058b1fa4caa2b24ae60e6  pwm36_9c73490_T2R_on/rows.jsonl
e457f5e4322f9c792effcf69f2036b111d5394bb3134a3cae4be7277a0f3a366  T2R_FULL_9c73490_DONE
74574199cb63a2fc97afe17d6dccd0c8f6d54758ac82fcadc97da64f95aca017  T2R_FULL_RO_9c73490_DONE
ee8074acb0c602f1acf492d0da44720d3160943c1cb4c5dc759a5ab35d068883  T2R_FULL_9c73490_PRESTATE.txt
EOF
( cd $R && sha256sum -c $RO4/R1_INPUTS.sha256 ) > $RO4/R1_INPUTS_check.txt 2>&1 || { note "R1's inputs differ from the pulled files: $(grep -v ': OK$' $RO4/R1_INPUTS_check.txt | head -c 400)"; exit 1; }
{
  echo "== $(date -u +%FT%TZ) files used (sha256; KIT.sha256 and R1_INPUTS.sha256 checked: OK)"
  ( cd $R && sha256sum $(cut -c67- $RO4/R1_INPUTS.sha256) )
  sha256sum $SELF $K/rejudge_l0_kept.py $K/t2r_r4_ctl.py $D/t2r_ro.py $DV/t2r_valid.py $C/box/rejudge_l0.py $PY /root/pcbr/env.sh \
    $L0/router/py/bench.py $L0/router/py/signoff.py $L0/router/py/plat.py $L0/PACKAGE.json $PT/tools/l0_table.py 2>&1
} >> $L/RUNARGS.txt
note "kit + frozen scripts: $(grep -c ': OK$' $RO4/KIT_check.txt) OK; R1 inputs: $(grep -c ': OK$' $RO4/R1_INPUTS_check.txt) OK"
step=v2k
# the env of t2r_full.sh's v2 step (t2r_full.sh:21, :44-45)
unset PCBR_H_RETRY PCBR_HUMAN_REF PCBR_ROLE_HUMAN PCBR_NECKS PCBR_LAMBDA_FREE_MM PCBR_LAMBDA_NM PCBR_ROLES PCBR_LB_PTH
unset PCBR_BGA_MINVIA PCBR_BACKSTOP PCBR_SEED0 PCBR_GENERATORS PCBR_F_TAU0 PCBR_F_BAND2 PCBR_F_BAND2_P
note "PCBR_* in the env of the rejudge: $(env | grep '^PCBR_' | sort | tr '\n' ' ')"
cd /root/pcbr
mkdir -p $N4
for s in $SETS; do
  rec $PY $K/rejudge_l0_kept.py run $R/$s $N4/v2k_$s --code $L0 --jobs 16
  $PY $K/rejudge_l0_kept.py run $R/$s $N4/v2k_$s --code $L0 --jobs 16 > $N4/v2k_$s.log 2>&1; rc=$?
  note "v2k rejudge (R4: the kept copper) $s rc $rc"
  [ $rc = 0 ] || exit 1
  ck=$($PY -I -c 'import json, os, sys
o, s = sys.argv[1], sys.argv[2]
ids = set(json.loads(x)["id"] for x in open(os.path.join(s, "rows.jsonl"), encoding="utf-8") if x.strip())
rc = {}
for x in open(os.path.join(o, "runs.jsonl"), encoding="utf-8"):
    if x.strip():
        e = json.loads(x)
        rc[e["id"]] = e["rc"]
got = set(json.loads(x)["id"] for x in open(os.path.join(o, "rows.jsonl"), encoding="utf-8") if x.strip())
nz = sorted(i for i in ids if rc.get(i) != 0)
print("boards %d, process rc 0 %d, rows %d; not rc 0: %s; rows missing: %s; rows extra: %s" % (
    len(ids), len(ids) - len(nz), len(got), nz[:8], sorted(ids - got)[:8], sorted(got - ids)[:8]))
sys.exit(0 if not nz and got == ids else 1)' $N4/v2k_$s $R/$s 2>&1); rc=$?
  note "v2k $s: $ck"
  [ $rc = 0 ] || exit 1
done
step=valid
VS=""; V2=""
for s in $SETS; do VS="$VS $R/$s"; V2="$V2 $N4/v2k_$s"; done
rec $PY $DV/t2r_valid.py --sets $VS --v2 $V2
$PY $DV/t2r_valid.py --sets $VS --v2 $V2 > $N4/VALID_v2.txt 2>&1; rc=$?
note "t2r_valid with v2 (R4) rc $rc: $(tail -n 1 $N4/VALID_v2.txt)"
{ [ $rc = 0 ] && tail -n 1 $N4/VALID_v2.txt | grep -q '^VALIDITY LINE + GUARDS: PASS$'; } || exit 1
step=verdicts
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
for s in $SETS; do
  rec $PY $D/t2r_ro.py verdicts --code $L0 --tools $PT/tools --set $N4/v2k_$s --out $RO4/v2_$s.json
  $PY $D/t2r_ro.py verdicts --code $L0 --tools $PT/tools --set $N4/v2k_$s --out $RO4/v2_$s.json >> $RO4/ENV.txt 2>&1 || { note "v2 verdicts $s failed"; exit 1; }
done
step=controls
CS=""
for s in $SETS; do CS="$CS --set $s $RO4/v2_$s.json $RO/v2_$s.json $RO/v7_$s.json --rows $s $N4/v2k_$s/rows.jsonl $R/$s"; done
rec $PY -I $K/t2r_r4_ctl.py $CS --require-rows
$PY -I $K/t2r_r4_ctl.py $CS --require-rows > $RO4/R4_CTL.txt 2>&1; rc=$?
note "controls rc $rc: $(tail -n 1 $RO4/R4_CTL.txt | head -c 1200)"
{ [ $rc = 0 ] && tail -n 1 $RO4/R4_CTL.txt | grep -q '^R4_CTL PASS '; } || exit 2
step=notes
cp $RO/NOTES.txt $RO4/NOTES.txt || exit 1
cat >> $RO4/NOTES.txt <<EOF
- R4 (director 11-16; ledger 11-16 11:23 and 11:24): the v2 copy judged again on the copper the run kept. Label:
  "$LABEL4".
- 合并线 v2 数字的两处不同（账本 11-15 22:14，总监）：F 在新树的签核下挑选；v2 只重签保留下来的铜。
- R1 (t2r_9c73490_full_ro; its v2 copy t2r_9c73490_full/v2_<set>) is kept on file as it is, marked
  "测量 bug：v2 判的是基线铜". It is not a verdict.
- 工程文件（总监 11-16）：v2 两臂都用清空排除项的 bare.kicad_pro；9c73490 跑内 v7 对保留候选的板用的是带排除项的原工程文件，见不对称核对。
- v7 自己的线（PW-679 (a) W10 L0）：没复核；排除项不对称未核。
- The one change, in its own commit (c117e82, "看过 v7 数和 v2 FAIL 之后改的；bug 修正，依据账本 11-15 22:12/22:14"):
  box/t2r/rejudge_l0_kept.py is the tag's box/rejudge_l0.py (judge 839caa6, blob 5c37c137) except that, where a
  generator candidate was kept, it signs off boards/<id>/kept.routes, with kept_board.pcbr when that exists (the pair
  the run signed off, as router 9c73490's pipeline._install_kept left them), in place of opt.routes and board.pcbr,
  and records the two files read and their sha256 in row["rejudge"]. Base-kept boards are read as before. L0's pack
  (code/fd79fd0-202611142309, judge 7c86795), the sign-off code and every other script are unchanged; the frozen
  t2r_ro.py (d9589f6) wrote the v2 verdicts and this report. Out: $N4/v2k_<set>; verdicts and report: $RO4.
- The controls (t2r_r4_ctl.py), run before this report on every board: control 1, base-kept boards: the R4 v2 entry
  equals R1's on every field t2r_ro.py verdicts writes; control 2, generator-kept boards: the R4 v2 own vias and WL
  equal the run's kept row's (v7); every board present in both; per board, the routes and board file the sign-off
  read have the sha256 of the pair the run signed off (the kept candidate's cand/<gen>/opt.routes and board.pcbr;
  base-kept boards: opt.routes and board.pcbr). Their lines (KEPT_BOARD: the boards read with kept_board.pcbr):
EOF
grep '^R4_CTL ' $RO4/R4_CTL.txt | sed 's/^/  /' >> $RO4/NOTES.txt
echo "- R4's own records: $RO4/ENV.txt, R4_CTL.txt, KIT.sha256, R1_INPUTS.sha256 (checked OK); $L/RUNARGS.txt; $N4/v2k_<set>.log, VALID_v2.txt." >> $RO4/NOTES.txt
step=report
GEN=""
for s in $SETS; do GEN="$GEN --gen $s $RO/GEN_READOUT_$s.txt"; done
RA=(--pool-done $O/pool/POOL_DONE.json
  --v7 pw679 $RO/v7_pw679_${s7}_${SF}_off.json $RO/v7_pw679_${s7}_${SF}_on.json
  --v7 pwm36 $RO/v7_pwm36_${s7}_${SF}_off.json $RO/v7_pwm36_${s7}_${SF}_on.json
  --v2 pw679 $RO4/v2_pw679_${s7}_${SF}_off.json $RO4/v2_pw679_${s7}_${SF}_on.json
  --v2 pwm36 $RO4/v2_pwm36_${s7}_${SF}_off.json $RO4/v2_pwm36_${s7}_${SF}_on.json
  $GEN --t2-prior 6 1 --valid-txt $O/VALID.txt $N4/VALID_v2.txt --pair-md $O/T2R_PAIR_pw679.md $O/T2R_PAIR_pwm36.md
  --credit-md $O/T2R_CREDIT_pw679.md $O/T2R_CREDIT_pwm36.md
  --load-log $O/load.log --ledger $O/pool/LEDGER.jsonl --flags $RO/FLAGS.json --marker $MK --prestate $R/T2R_FULL_${s7}_PRESTATE.txt
  --notes $RO4/NOTES.txt --env-txt $O/ENV.txt --md $RO4/T2R_READOUT.md --json $RO4/T2R_READOUT.json)
rec $PY $D/t2r_ro.py report "${RA[@]}"
$PY $D/t2r_ro.py report "${RA[@]}" > $RO4/report.log 2>&1 || { tail -n 5 $RO4/report.log >> $RO4/ENV.txt; exit 1; }
note "report: $(tail -n 1 $RO4/report.log | head -c 400)"
step=done
