#!/bin/bash
# vip7_go.sh: A's KiCad via-in-pad listing vip7_A_1115j (tar sha256 cc40713c..., top dir vip7A_1115j/, 125 files in
# SHA256SUMS; router cfae244 py/ + judge be03e3f tools/ harness/; read before staging: lk_vip_v7_list.py loads each
# board read only (pcbnew.LoadBoard, no save) and appends to its out.jsonl; the fab_floor functions it calls
# (pad_kind_lookup, via_in_pad) write nothing). KPY = /usr/bin/python3 (pcbnew 9.0.8, harness/kicad_env.py's default).
# KiCad gets its own config: XDG_CONFIG_HOME = a byte copy of /root/pcbr/xdg/config (retaken until equal, as
# start_lock.sh) and an empty XDG_CACHE_HOME under R/judgecfg/vip7_A_1115j, so the shared config the per-set judge
# locks copy from is never written; no LOCK needed. One KiCad python process at a time, nice 19 (inside vip7_box.sh).
# OUT = R/vip7_A_1115j; then sha256 of every OUT file -> OUT_SHA256.txt (outside OUT), outbox/vip7_A_1115j.tgz (G)
. /root/pcbr/env.sh
R=/root/pcbr/data/runs/box; D=/root/pcbr/tmp/vip7A; A=/root/pcbr/inbox/vip7_A_1115j.tar; OUT=$R/vip7_A_1115j; JC=$R/judgecfg/vip7_A_1115j
for x in $D $OUT $JC; do [ -e $x ] && { echo "exists $x"; exit 1; }; done
[ "$(sha256sum $A | cut -c1-64)" = cc40713c3d70e86b6f781dc2e9d8b883b339df6c283e1472b42834b54e697eb2 ] || { echo "tar sha256 differs"; exit 1; }
mkdir -p $D && tar -xf $A -C $D --no-same-owner || exit 1
(cd $D/vip7A_1115j && sha256sum -c --quiet SHA256SUMS) || { echo "SHA256SUMS check failed"; exit 1; }
echo "$(date -u +%FT%TZ) SHA256SUMS OK ($(grep -c . $D/vip7A_1115j/SHA256SUMS) files)"
listing() { (cd $1 && find . -type f | sort | while read f; do echo "$(sha256sum "$f" | cut -c1-64) $(stat -c %s "$f") $f"; done); }
mkdir -p $JC/cache; ok=0
for try in 1 2 3 4 5 6 7 8 9 10; do
  cp -a /root/pcbr/xdg/config $JC/config.try$try || exit 1
  [ "$(listing $JC/config.try$try)" = "$(listing /root/pcbr/xdg/config)" ] && { mv $JC/config.try$try $JC/config; ok=1; break; }
  sleep 2
done
[ $ok = 1 ] || { echo "config copy never equal"; exit 1; }
echo "$(date -u +%FT%TZ) KiCad config copy $(listing $JC/config | sha256sum | cut -c1-16) (try $try) in $JC"
export XDG_CONFIG_HOME=$JC/config XDG_CACHE_HOME=$JC/cache
cd $D/vip7A_1115j && R=$R OUT=$OUT KPY=/usr/bin/python3 PY=/root/pcbr/venv/bin/python sh vip7_box.sh; rc=$?
echo "$(date -u +%FT%TZ) vip7_box.sh rc=$rc"
(cd $OUT && sha256sum * > $R/vip7_A_1115j_SHA256.txt)
cat $OUT/SUMMARY.txt 2>/dev/null; cat $OUT/RUNLOG.txt 2>/dev/null
mkdir -p /root/pcbr/outbox; tar -czf /root/pcbr/outbox/vip7_A_1115j.tgz -C $R vip7_A_1115j vip7_A_1115j_SHA256.txt
sha256sum /root/pcbr/outbox/vip7_A_1115j.tgz; stat -c %s /root/pcbr/outbox/vip7_A_1115j.tgz
