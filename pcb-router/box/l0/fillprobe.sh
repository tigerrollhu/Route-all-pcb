#!/bin/bash
# fillprobe.sh: layout for the fill-less scan: one L0 board's files (work dir and judge dir), where ingest's rc and
# stderr are kept, the run dirs named e1 / m6 / 762180c, how many board*.pcbr each scanned group holds (G)
R=/root/pcbr/data/runs/box
B=$R/pw679_fd79fd0_L0new/boards/0021_RPi-PWM-Fan-interface_RPi\ PWM\ Fan\ interface
echo "== work dir"; ls -la "$B" | head -40
J=$R/pw679_fd79fd0_L0new/judge/0021_RPi-PWM-Fan-interface_RPi\ PWM\ Fan\ interface
echo "== judge dir"; find "$J" -maxdepth 3 | head -60
echo "== ingest files"; find "$B" "$J" -maxdepth 3 \( -iname '*ingest*' -o -iname '*stderr*' -o -iname 'pipeline.json' -o -iname '*s0*' \) | head -30
for f in "$B/pipeline.json" "$J/ingest_report.json"; do [ -f "$f" ] && { echo "== $f keys"; /root/pcbr/venv/bin/python -I -c "import json,sys; d=json.load(open(sys.argv[1])); print(sorted(d) if isinstance(d,dict) else type(d)); print({k: d[k] for k in d if any(w in k.lower() for w in ('rc','err','stage','fill','zone','time','sec'))} if isinstance(d,dict) else '')" "$f" | cut -c1-2500; }; done
echo "== dirs e1 / m6 / 762180c"; ls $R | grep -iE 'e1|m6|762180c' | head -40
ls /root/pcbr/code | grep 762180c
echo "== counts"; for s in $(ls $R | grep -E '_L0(old|new|newn)$|_G2(old|new|newn)$|_P3'); do echo "$s $(find $R/$s -name 'board*.pcbr' | wc -l) done=$([ -s $R/$s/DONE.json ] && echo y || echo n) rows=$(grep -c . $R/$s/rows.jsonl 2>/dev/null)"; done
echo "== names"; find $R/pw679_fd79fd0_L0new -name 'board*.pcbr' | sed 's|.*/boards/[^/]*/||; s|.*/judge/[^/]*/|judge:|' | sort | uniq -c
