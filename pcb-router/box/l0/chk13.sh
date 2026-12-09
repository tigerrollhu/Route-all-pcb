#!/bin/bash
# chk13.sh: P8 dir sizes by subdir (what pack_p8.sh would take without boards/ and judge/), and E1 repeat state (G)
O=/root/pcbr/data/runs/box/p8rungs_fd79fd0; date -u +%FT%TZ; cat /proc/loadavg
du -sh $O/* $O/run/* 2>/dev/null
for r in r25 r50 r100 rrel; do [ -d $O/run/$r ] && echo "$r: $(ls $O/run/$r | tr '\n' ' ')"; done
ls $O/run/s5 2>/dev/null | head -2; ls $O/run/s5/$(ls $O/run/s5 2>/dev/null | head -1) 2>/dev/null
du -sh --exclude=boards --exclude=judge $O
ls /root/pcbr/data/runs/box | grep e1h37
