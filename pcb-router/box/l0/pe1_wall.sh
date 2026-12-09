#!/bin/bash
# pe1_wall.sh [tag]: PE1's ball wall on a quiet box (coordinator 11-15, B's command list): router master bde9bc4 (B's
# PE1, PCBR_PAIR_ESC=ball runs it; off by default), `pcbr pair <board.pcbr> - <out>/<H>_pe1.routes --report
# <out>/<H>_pe1.txt --time-limit 0`, no --threads, one board at a time: H37, H38, H40. Environment: env -i PATH HOME plus
# PCBR_PAIR_ESC=ball and OMP / OPENBLAS / MKL / RAYON_NUM_THREADS=1, so PCBR_HUMAN_REF and every other PCBR_* (all
# PCBR_PAIR_* included) are unset. Inputs: S0 fc51a6a, interim roles, $PCBR_DATA/runs/pair/classgap_boards_off/
# boards/<id>/board.pcbr, sha256 first 16 hex checked against B's list. Decides whether ball mode may become the
# default: each board <= 900 s on a quiet box; the wall is seconds= of the RESULT line, plus PROFWALL's pass0_s /
# pass1_s / retry_s / esc_s.
# Quiet = no run_set driver, rejudge / judge / ingest / tune / pair / detail / cargo process (as t4_d1.sh's busy, so
# no KiCad judging) and load1 <= 10 of 92, on 3 samples a minute apart; C's T4 (t4_d1.sh, also waiting for an idle
# box) goes first: while t4_d1.sh waits without T4_D1_DONE, PE1 gives it the first 10 quiet minutes. Before each board
# the box is checked quiet again (else it waits). Load sampled every 5 s over each run (load1, and the count of other
# heavy processes). Writes $R/QSLOT_WANT when queued (l1.sh holds L1's start for the slot while it exists, at most
# 90 min) and $R/PE1_WALL_DONE at the end. Out $R/pe1wall_<s7>/ (ENV.txt, pe1/<H>_pe1.*, load_<H>.txt,
# PE1_READOUT.txt) and outbox/pe1wall_<s7>.tgz. Rows carry "S0 fc51a6a, classgap_boards_off" (G)
. /root/pcbr/env.sh
T=${1:-bde9bc4-202611150755}; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/bin/$T/pcbr
BD=$PCBR_DATA/runs/pair/classgap_boards_off/boards; O=$R/pe1wall_$s7; P=$O/pe1
[ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $P
echo "$(date -u +%FT%TZ) queued; tag $T" > $O/ENV.txt
echo "pe1_wall.sh queued $(date -u +%FT%TZ) (tag $T): l1.sh holds L1 for the quiet slot (T4, then PE1's ball wall), at most 90 min" > $R/QSLOT_WANT
while [ ! -f /root/pcbr/code/$T/BUILD.done ]; do sleep 20; done
grep -q 'rc=0' /root/pcbr/code/$T/BUILD.done || { echo "build of $T: $(cat /root/pcbr/code/$T/BUILD.done)" >> $O/ENV.txt; mv $R/QSLOT_WANT $R/QSLOT_WANT.build_failed; exit 1; }
B="H37_thunderscope-rev-5-3:0c91f43bf88c410d H38_haasoscope-pro-adc-fpga-board:148ed9f54a448c37 H40_antmicro-jetson-orin-baseboard:1644619486f1b64e"
for e in $B; do id=${e%%:*}; want=${e##*:}; got=$(sha256sum $BD/$id/board.pcbr | cut -c1-16)
  echo "input $id board.pcbr sha256 $got (B: $want)" >> $O/ENV.txt
  [ "$got" = "$want" ] || { echo "input $id differs from B's" >> $O/ENV.txt; mv $R/QSLOT_WANT $R/QSLOT_WANT.input_differs; exit 1; }; done
{ echo "pcbr $X sha256 $(sha256sum $X | cut -c1-64)"
  echo "cpu: $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2-) x $(nproc)"
  echo "cmd: env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root PCBR_PAIR_ESC=ball OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=1 pcbr pair <board.pcbr> - pe1/<H>_pe1.routes --report pe1/<H>_pe1.txt --time-limit 0"
  echo "inputs: S0 fc51a6a, classgap_boards_off (interim roles)"; } >> $O/ENV.txt
OTHER='run_set.py run|rejudge_l0.py|m5c_judge.py|abj_humans.py|ingest.py|tune_m6.py|run_judge.py|pcbr detail|cargo'
busy() { [ "$(pgrep -fc "$OTHER|pcbr pair")" -gt 0 ]; }
quiet_now() { ! busy && awk '{exit !($1 <= 10)}' /proc/loadavg; }
q=0; t4w=0; echo "$(date -u +%FT%TZ) waiting for a quiet box (load1 <= 10, no run_set / judge / pair / detail / cargo process, 3 samples a minute apart)" >> $O/ENV.txt
while :; do
  if quiet_now; then q=$((q + 1)); else q=0; t4w=0; fi
  if [ $q -ge 3 ]; then
    if [ ! -e $R/T4_D1_DONE ] && pgrep -f '^bash /root/pcbr/tmp/t4_d1.sh' > /dev/null && [ $t4w -lt 10 ]; then t4w=$((t4w + 1))
    else break; fi
  fi
  sleep 60
done
echo "$(date -u +%FT%TZ) quiet (T4 $( [ -e $R/T4_D1_DONE ] && echo done || echo 'not done') ; T4 wait $t4w min); load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
for e in $B; do id=${e%%:*}; h=${id%%_*}
  while ! quiet_now; do sleep 30; done
  echo "$(date -u +%FT%TZ) $h start, load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
  ( while :; do echo "$(date -u +%FT%TZ) $(cut -d' ' -f1,4 /proc/loadavg) other $(pgrep -fc "$OTHER") pair $(pgrep -fc 'pcbr pair')" >> $O/load_$h.txt; sleep 5; done ) &
  LP=$!
  t0=$(date +%s.%N)
  env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root PCBR_PAIR_ESC=ball OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=1 \
    $X pair $BD/$id/board.pcbr - $P/${h}_pe1.routes --report $P/${h}_pe1.txt --time-limit 0 > $P/${h}_pe1.out 2> $P/${h}_pe1.err
  rc=$?; t1=$(date +%s.%N); kill $LP; echo $rc > $P/${h}_pe1.exit
  echo "$(date -u +%FT%TZ) $h done rc=$rc wall $(awk "BEGIN {printf \"%.1f\", $t1 - $t0}") s, load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
done
/root/pcbr/venv/bin/python - $O <<'EOF' > $O/PE1_READOUT.txt
import os, re, sys
o = sys.argv[1]
ref = {"H37": "pairs=60 routed=41 clean=25 vias=85", "H38": "pairs=78 routed=50 clean=29 vias=156", "H40": "pairs=104 routed=95 clean=84 vias=297"}
print("PE1 ball wall (router bde9bc4, PCBR_PAIR_ESC=ball, --time-limit 0, one board at a time, no --threads); S0 fc51a6a, classgap_boards_off")
print(open(os.path.join(o, "ENV.txt")).read())
for h in ("H37", "H38", "H40"):
    t = os.path.join(o, "pe1", h + "_pe1.txt")
    res = prof = ""
    if os.path.exists(t):
        for ln in open(t, encoding="utf-8", errors="replace"):
            if ln.startswith("RESULT "):
                res = ln.strip()
            elif ln.startswith("PROFWALL "):
                prof = ln.strip()
    sec = re.search(r"seconds=([0-9.]+)", res)
    got = " ".join(x for x in res.split() if x.split("=")[0] in ("pairs", "routed", "clean", "vias"))
    L, other, pairs = [], 0, 0
    lp = os.path.join(o, "load_%s.txt" % h)
    if os.path.exists(lp):
        for ln in open(lp):
            f = ln.split()
            try:
                L.append(float(f[1])); other = max(other, int(f[4])); pairs = max(pairs, int(f[6]))
            except (IndexError, ValueError):
                pass
    wall = float(sec.group(1)) if sec else None
    print("%s: %s" % (h, res or "no RESULT line"))
    print("    %s" % (prof or "no PROFWALL line"))
    print("    wall seconds= %s -> %s 900 s; RESULT numbers %s B's reference (%s)" % (
        "-" if wall is None else "%.1f" % wall, "-" if wall is None else ("<=" if wall <= 900 else "OVER"),
        "equal to" if got == ref[h] else "DIFFER from", ref[h]))
    if L:
        print("    load1 over the run (%d samples, 5 s): min %.2f mean %.2f max %.2f of 92; other heavy processes max %d; pcbr pair processes max %d"
              % (len(L), min(L), sum(L) / len(L), max(L), other, pairs))
EOF
mkdir -p /root/pcbr/outbox; tar -czf /root/pcbr/outbox/pe1wall_$s7.tgz -C $R pe1wall_$s7
sha256sum /root/pcbr/outbox/pe1wall_$s7.tgz >> $O/ENV.txt
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/PE1_WALL_DONE
