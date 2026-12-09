#!/bin/bash
# xdgprobe.sh: the KiCad config the runners' shared-lock judge uses today (coordinator 11-15, judge-lock identity
# test): env.sh, one driver's XDG / lock environment, and every file under /root/pcbr/xdg with size, mtime and sha256 (G)
cat /root/pcbr/env.sh
echo "== box.sh resolve_queue"; grep -n -A6 '^resolve_queue' /root/pcbr/box.sh
for s in pw679_4307add_G2new pw679_fd79fd0_P3s1; do
  P=$(pgrep -f "run_set.py run --root .*/$s\$" | head -n 1)
  echo "== driver $s pid $P"; tr '\0' '\n' < /proc/$P/environ | grep -E '^(XDG_|PCBR_KICAD|HOME=|KICAD)' | sort
done
echo "== /root/pcbr/xdg"; du -sh /root/pcbr/xdg/* 2>/dev/null
find /root/pcbr/xdg -type f -printf '%s %TY-%Tm-%TdT%TH:%TM:%TS %p\n' | sort -k3 | while read sz mt p; do
  echo "$(sha256sum "$p" | cut -c1-16) $sz $mt $p"; done
echo "== kicad processes and their XDG"; for p in $(pgrep -f kicad-cli); do echo "$p $(tr '\0' '\n' < /proc/$p/environ | grep -E '^XDG_CONFIG_HOME' )"; done
