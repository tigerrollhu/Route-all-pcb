#!/bin/bash
# vip_go2.sh: A's via-in-pad scan rerun with the fixed reader, package vip_A_1115i.tar (sha256 df54edfe..., top dir
# vipA_1115i/, 52 files in SHA256SUMS; code/ byte-equal to 1115h's; changed kpcb_lite.py, vip_kind.py, lk_vip_kpcb.py,
# vip_box.sh; read before staging: standard-library python, reads only, appends only to OUT). Unpacked to
# /root/pcbr/tmp/vipA_i (new), SHA256SUMS checked, then `R=$R OUT=$R/vip_A_1115i PY=<venv python> sh vip_box.sh`.
# The 1115h output stays where it is. Afterwards OUT/G_NOTE.txt as vip_go.sh; outbox/vip_A_1115i.tgz (G)
R=/root/pcbr/data/runs/box; D=/root/pcbr/tmp/vipA_i; A=/root/pcbr/inbox/vip_A_1115i.tar; OUT=$R/vip_A_1115i
[ -e $D ] && { echo "exists $D"; exit 1; }; [ -e $OUT ] && { echo "exists $OUT"; exit 1; }
[ "$(sha256sum $A | cut -c1-64)" = df54edfe341bfcc8d52ad228c2ee864dced00989f2ee09a00cfc770b46053632 ] || { echo "tar sha256 differs"; exit 1; }
mkdir -p $D && tar -xf $A -C $D --no-same-owner || exit 1
(cd $D/vipA_1115i && sha256sum -c --quiet SHA256SUMS) || { echo "SHA256SUMS check failed"; exit 1; }
echo "$(date -u +%FT%TZ) SHA256SUMS OK ($(grep -c . $D/vipA_1115i/SHA256SUMS) files); start"
cd $D/vipA_1115i && R=$R OUT=$OUT PY=/root/pcbr/venv/bin/python sh vip_box.sh; rc=$?
echo "$(date -u +%FT%TZ) vip_box.sh rc=$rc"
{ echo "G's note $(date -u +%FT%TZ): vip_box.sh rc=$rc; python /root/pcbr/venv/bin/python ($(/root/pcbr/venv/bin/python --version 2>&1))"
  for q in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn; do
    nb=$(ls -d $R/$q/boards/*/ 2>/dev/null | wc -l); nk=$(ls $R/$q/boards/*/out.kicad_pcb 2>/dev/null | wc -l)
    echo "$q: board dirs $nb, with out.kicad_pcb $nk, rows.jsonl $(grep -c . $R/$q/rows.jsonl), scan rows $(grep -c . $OUT/$q.jsonl 2>/dev/null), scan rows with an error $(grep -c '"error"' $OUT/$q.jsonl 2>/dev/null)"
  done; } > $OUT/G_NOTE.txt
cat $OUT/G_NOTE.txt
mkdir -p /root/pcbr/outbox; tar -czf /root/pcbr/outbox/vip_A_1115i.tgz -C $R vip_A_1115i
sha256sum /root/pcbr/outbox/vip_A_1115i.tgz; stat -c %s /root/pcbr/outbox/vip_A_1115i.tgz
