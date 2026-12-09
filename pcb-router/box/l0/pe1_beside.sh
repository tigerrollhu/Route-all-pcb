#!/bin/bash
# pe1_beside.sh [tag]: PE1's ball wall beside the running sets (coordinator 11-15 ~15:10Z: "use the runs you have going
# beside the sets ... with load sampled every 5 s and recorded. Label them 'box, load <=10/92, beside running sets'";
# every board <= 720 s (0.8 x 900): the <= 900 s verdict is read on these runs; a board in 720-900 s or over is rerun
# alone in the next real idle gap, after P5). pe1_smoke.sh's runs had the load only at each start and end, so this is
# the same command again with the 5 s samples: after PE1_SMOKE_DONE, H38, H37, H40 one at a time, each started when
# load1 <= 10. Command and environment = pe1_wall.sh / pe1_smoke.sh (router bde9bc4, env -i + PCBR_PAIR_ESC=ball + the
# four thread variables = 1, --time-limit 0, no --threads; S0 fc51a6a, classgap_boards_off). Out $R/pe1beside_<s7>/
# (ENV.txt, pe1/<H>_pe1.*, load_<H>.txt, PE1_READOUT.txt), outbox/pe1beside_<s7>.tgz, marker $R/PE1_BESIDE_DONE (G)
. /root/pcbr/env.sh
T=${1:-bde9bc4-202611150755}; s7=${T%%-*}; R=$PCBR_DATA/runs/box; X=/root/pcbr/bin/$T/pcbr
BD=$PCBR_DATA/runs/pair/classgap_boards_off/boards; O=$R/pe1beside_$s7; P=$O/pe1
[ -e $O ] && { echo "exists $O"; exit 1; }; mkdir -p $P
while [ ! -s $R/PE1_SMOKE_DONE ]; do sleep 10; done
OTHER='run_set.py run|rejudge_l0.py|m5c_judge.py|abj_humans.py|ingest.py|tune_m6.py|run_judge.py|pcbr detail|cargo'
{ echo "$(date -u +%FT%TZ) box, load <=10/92, beside running sets; tag $T pcbr sha256 $(sha256sum $X | cut -c1-16)"
  echo "cmd: env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root PCBR_PAIR_ESC=ball OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=1 pcbr pair <board.pcbr> - pe1/<H>_pe1.routes --report pe1/<H>_pe1.txt --time-limit 0"
  echo "inputs: S0 fc51a6a, classgap_boards_off (interim roles)"
  for id in H37_thunderscope-rev-5-3 H38_haasoscope-pro-adc-fpga-board H40_antmicro-jetson-orin-baseboard; do echo "input $id sha256 $(sha256sum $BD/$id/board.pcbr | cut -c1-16)"; done
  echo "run_set drivers now: $(pgrep -fc 'run_set.py run')"; } > $O/ENV.txt
for id in H38_haasoscope-pro-adc-fpga-board H37_thunderscope-rev-5-3 H40_antmicro-jetson-orin-baseboard; do h=${id%%_*}
  while awk '{exit !($1 > 10)}' /proc/loadavg; do sleep 10; done
  echo "$(date -u +%FT%TZ) $h start, load $(cut -d' ' -f1-3 /proc/loadavg), run_set drivers $(pgrep -fc 'run_set.py run')" >> $O/ENV.txt
  ( while :; do echo "$(date -u +%FT%TZ) $(cut -d' ' -f1,4 /proc/loadavg) other $(pgrep -fc "$OTHER") pair $(pgrep -fc 'pcbr pair') drivers $(pgrep -fc 'run_set.py run')" >> $O/load_$h.txt; sleep 5; done ) &
  LP=$!
  t0=$(date +%s.%N)
  env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root PCBR_PAIR_ESC=ball OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=1 \
    $X pair $BD/$id/board.pcbr - $P/${h}_pe1.routes --report $P/${h}_pe1.txt --time-limit 0 > $P/${h}_pe1.out 2> $P/${h}_pe1.err
  rc=$?; t1=$(date +%s.%N); kill $LP; echo $rc > $P/${h}_pe1.exit
  echo "$(date -u +%FT%TZ) $h done rc=$rc wall $(awk "BEGIN {printf \"%.1f\", $t1 - $t0}") s, load $(cut -d' ' -f1-3 /proc/loadavg)" >> $O/ENV.txt
done
/root/pcbr/venv/bin/python - $O $R/pe1smoke_$s7 <<'EOF' > $O/PE1_READOUT.txt
import os, re, sys
o, sm = sys.argv[1], sys.argv[2]
ref = {"H37": "pairs=60 routed=41 clean=25 vias=85", "H38": "pairs=78 routed=50 clean=29 vias=156", "H40": "pairs=104 routed=95 clean=84 vias=297"}
pc = {"H37": 204.8, "H38": 111.0, "H40": 626.6}
def lines(t):
    res = prof = ""
    if os.path.exists(t):
        for ln in open(t, encoding="utf-8", errors="replace"):
            if ln.startswith("RESULT "):
                res = ln.strip()
            elif ln.startswith("PROFWALL "):
                prof = ln.strip()
    return res, prof
print("PE1 ball wall, box, load <=10/92, beside running sets (router bde9bc4, PCBR_PAIR_ESC=ball, --time-limit 0, one board at a time, no --threads); S0 fc51a6a, classgap_boards_off")
print("rule (coordinator 11-15): every board <= 720 s (0.8 x 900) -> the <= 900 s verdict stands on these runs; 720-900 s or over -> that board is rerun alone in the next real idle gap (after P5)")
print()
print(open(os.path.join(o, "ENV.txt")).read())
for h in ("H38", "H37", "H40"):
    res, prof = lines(os.path.join(o, "pe1", h + "_pe1.txt"))
    sres, sprof = lines(os.path.join(sm, "pe1", h + "_pe1.txt"))
    sec = re.search(r"seconds=([0-9.]+)", res); ssec = re.search(r"seconds=([0-9.]+)", sres)
    got = " ".join(x for x in res.split() if x.split("=")[0] in ("pairs", "routed", "clean", "vias"))
    L, other, pairs, drv = [], 0, 0, []
    lp = os.path.join(o, "load_%s.txt" % h)
    if os.path.exists(lp):
        for ln in open(lp):
            f = ln.split()
            try:
                L.append(float(f[1])); other = max(other, int(f[4])); pairs = max(pairs, int(f[6])); drv.append(int(f[8]))
            except (IndexError, ValueError):
                pass
    w = float(sec.group(1)) if sec else None
    band = "-" if w is None else ("<= 720 s: verdict <= 900 s stands" if w <= 720 else ("720-900 s: rerun alone after P5" if w <= 900 else "OVER 900 s: rerun alone after P5"))
    print("%s: %s" % (h, res or "no RESULT line"))
    print("    %s" % (prof or "no PROFWALL line"))
    print("    seconds= %s -> %s; RESULT numbers %s B's reference (%s); B's PC under load %.1f s" % (
        "-" if w is None else "%.1f" % w, band, "equal to" if got == ref[h] else "DIFFER from", ref[h], pc[h]))
    if L:
        print("    load1 (5 s samples, n=%d): min %.2f mean %.2f max %.2f of 92; run_set drivers %d-%d; other heavy processes max %d; pcbr pair processes max %d"
              % (len(L), min(L), sum(L) / len(L), max(L), min(drv), max(drv), other, pairs))
    print("    smoke run (load at start / end only): %s; %s" % ("seconds=%s" % ssec.group(1) if ssec else "-", sprof or "-"))
EOF
mkdir -p /root/pcbr/outbox; tar -czf /root/pcbr/outbox/pe1beside_$s7.tgz -C $R pe1beside_$s7 pe1smoke_$s7
sha256sum /root/pcbr/outbox/pe1beside_$s7.tgz >> $O/ENV.txt
echo "rc=0 t=$(date -u +%FT%TZ)" > $R/PE1_BESIDE_DONE
