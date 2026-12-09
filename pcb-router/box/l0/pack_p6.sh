#!/bin/bash
# pack_p6.sh <via|open>: V's P6 outputs for the PC (G). via: list/, run/{RUN.json,done.jsonl,DONE.json,one/,logs/},
# run/{id,ctrl,move}/rows.jsonl, run/move/*/lns.json, P6_VIA_REPORT.md/.json, load.log, run_driver.log, smoke_driver.log,
# list_stdout.txt, ENV.txt, report.log. open: open/{RUN.json,done.jsonl,DONE.json,one/,logs/}, open/{id,ctrl,move}/rows.jsonl,
# P6_OPEN_L0_REPORT.md/.json, open_driver.log, open_report.log, load.log, ENV.txt.
P=/root/pcbr/data/runs/box/p6via_fd79fd0; K=$1; G=/root/pcbr/tmp/p6_$K; rm -rf $G; mkdir -p $G
cd $P || exit 1
if [ "$K" = via ]; then
  L="list run/RUN.json run/done.jsonl run/DONE.json run/one run/logs run/id/rows.jsonl run/ctrl/rows.jsonl run/move/rows.jsonl P6_VIA_REPORT.md P6_VIA_REPORT.json load.log run_driver.log smoke_driver.log smoke_ids.txt list_stdout.txt ENV.txt report.log"
  find run/move -name lns.json -print0 | xargs -0 -r cp --parents -t $G   # board ids may hold spaces
else
  L="open/RUN.json open/done.jsonl open/DONE.json open/one open/logs open/id/rows.jsonl open/ctrl/rows.jsonl open/move/rows.jsonl P6_OPEN_L0_REPORT.md P6_OPEN_L0_REPORT.json open_driver.log open_report.log load.log ENV.txt"
fi
for f in $L; do [ -e "$f" ] && { mkdir -p $G/$(dirname $f); cp -a $f $G/$(dirname $f)/; } || echo "absent $f"; done
du -sh $G; cd /root/pcbr/tmp && tar -cJf p6_$K.tar.xz p6_$K && sha256sum p6_$K.tar.xz && ls -la p6_$K.tar.xz
