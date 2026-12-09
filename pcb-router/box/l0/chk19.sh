#!/bin/bash
# chk19.sh: tool dirs and code tags for the hand-over note (G)
for d in /root/pcbr/l1_tools /root/pcbr/p3_tools /root/pcbr/abj/tools; do echo "== $d"; sha256sum $d/* 2>/dev/null | cut -c1-16,65-; done
ls -d /root/pcbr/code/*/ | xargs -n1 basename; for t in /root/pcbr/code/*/; do echo "$(basename $t) $(cat $t/BUILD.done 2>/dev/null | head -c 80)"; done
ls /root/pcbr/tmp | tr '\n' ' '; echo; df -h /root | tail -1; free -g | head -2
