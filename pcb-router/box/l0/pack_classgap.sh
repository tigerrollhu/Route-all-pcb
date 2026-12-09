#!/bin/bash
# pack_classgap.sh: the class-gap S0 boards for the PC (coordinator 11-15): both roots' boards/ judge/ logs/ and their
# ENV.txt, rc.txt, ingest_log.jsonl, plus the checks (classgap_cmp/, classgap_grep.txt) and the boards.json used,
# without the per-process KiCad config copies (_xdg). gzip -1 at nice 10 -> /root/pcbr/tmp/classgap_pull.tgz (G)
P=/root/pcbr/data/runs/pair; cd $P || exit 1
cp -a classgap_cmp classgap_grep.txt classgap_ht35_boards.json classgap_cmp.log classgap_boards/ 2>/dev/null
nice -n 10 tar -cf - classgap_boards/boards classgap_boards/judge classgap_boards/logs classgap_boards/ENV.txt \
  classgap_boards/rc.txt classgap_boards/ingest_log.jsonl classgap_boards/classgap_cmp classgap_boards/classgap_grep.txt \
  classgap_boards/classgap_ht35_boards.json classgap_boards/classgap_cmp.log \
  classgap_boards_off/boards classgap_boards_off/judge classgap_boards_off/logs classgap_boards_off/ENV.txt \
  classgap_boards_off/rc.txt classgap_boards_off/ingest_log.jsonl | nice -n 10 gzip -1 > /root/pcbr/tmp/classgap_pull.tgz
ls -la /root/pcbr/tmp/classgap_pull.tgz; sha256sum /root/pcbr/tmp/classgap_pull.tgz
tar -tzf /root/pcbr/tmp/classgap_pull.tgz | wc -l
