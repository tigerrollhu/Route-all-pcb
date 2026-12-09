#!/bin/bash
# vip_go.sh: A's via-in-pad scan of L0's six stored sets (package vip_A_1115h.tar, sha256 d6a8eeca..., judge 496dd01
# results\S0_LAND\scripts; read before staging: standard-library python, reads rows.jsonl, boards/<id>/out.kicad_pcb and
# board.pcbr, writes only OUT; no KiCad, no router binary). Unpacked to /root/pcbr/tmp/vipA (new), SHA256SUMS checked,
# then `R=$R PY=<venv python> sh vip_box.sh` (nice 19 inside, one process at a time). OUT = $R/vip_A_1115h (marker
# OUT/DONE). Afterwards per set: scanned rows, rows with an error, boards without out.kicad_pcb -> OUT/G_NOTE.txt (G)
R=/root/pcbr/data/runs/box; D=/root/pcbr/tmp/vipA; A=/root/pcbr/inbox/vip_A_1115h.tar; OUT=$R/vip_A_1115h
[ -e $D ] && { echo "exists $D"; exit 1; }; [ -e $OUT ] && { echo "exists $OUT"; exit 1; }
[ "$(sha256sum $A | cut -c1-64)" = d6a8eecafe04b2e4b7ca358faabbecf4db027575900fab7e6a92b029d618b0fc ] || { echo "tar sha256 differs"; exit 1; }
mkdir -p $D && tar -xf $A -C $D --no-same-owner || exit 1
(cd $D && sha256sum -c --quiet SHA256SUMS) || { echo "SHA256SUMS check failed"; exit 1; }
echo "$(date -u +%FT%TZ) SHA256SUMS OK ($(grep -c . $D/SHA256SUMS) files); start"
cd $D && R=$R OUT=$OUT PY=/root/pcbr/venv/bin/python sh vip_box.sh; rc=$?
echo "$(date -u +%FT%TZ) vip_box.sh rc=$rc"
{ echo "G's note $(date -u +%FT%TZ): vip_box.sh rc=$rc; python /root/pcbr/venv/bin/python ($(/root/pcbr/venv/bin/python --version 2>&1))"
  for q in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn; do
    nb=$(ls -d $R/$q/boards/*/ 2>/dev/null | wc -l); nk=$(ls $R/$q/boards/*/out.kicad_pcb 2>/dev/null | wc -l)
    echo "$q: board dirs $nb, with out.kicad_pcb $nk, rows.jsonl $(grep -c . $R/$q/rows.jsonl), scan rows $(grep -c . $OUT/$q.jsonl 2>/dev/null), scan rows with an error $(grep -c '"error"' $OUT/$q.jsonl 2>/dev/null)"
  done; } > $OUT/G_NOTE.txt
cat $OUT/G_NOTE.txt
