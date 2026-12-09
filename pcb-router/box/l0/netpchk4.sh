#!/bin/bash
# netpchk4.sh: chain5 / chain6b text, what m6_netp.sh's judge-start did, and box.sh judge-start's path handling (G)
R=/root/pcbr/data/runs/box
for f in /root/chain5.sh /root/chain6b.sh /root/pcbr/tmp/chain5.sh /root/pcbr/tmp/chain6b.sh; do [ -f $f ] && { echo "==== $f"; cat $f; }; done
echo "==== m6_netp.sh state"; ps -o pid,ppid,stat,etime,args -p 389063 | cut -c1-140; pgrep -P 389063 -a
echo "==== m6_netp1 ENV / runs"; cat $R/m6_netp1/ENV.txt; ls $R/m6_netp1/H01
echo "==== H01 stdout tail"; tail -n 6 $R/m6_netp1/H01/box_stdout.txt
echo "==== requests m6_netp1_ja"; ls -la /root/pcbr/data/box_sync/requests/m6_netp1_ja; ls -la $R/m6_netp1_ja 2>&1 | head
echo "==== box.sh judge-start"; grep -n 'judge-start' -A 25 /root/pcbr/box.sh | head -n 45
