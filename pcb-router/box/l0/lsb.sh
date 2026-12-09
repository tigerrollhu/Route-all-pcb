#!/bin/bash
# lsb.sh: file lists of one board of each L0 arm (G, rejudge layout check)
R=/root/pcbr/data/runs/box
for s in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pwm36_fd79fd0_L0old; do
  b=$(ls $R/$s/boards | head -1)
  echo "== $s $b"; ls $R/$s/boards/$b | tr '\n' ' '; echo
  echo "-- judge"; ls $R/$s/judge/$b 2>/dev/null | tr '\n' ' '; echo
  [ -f $R/$s/boards/$b/pipeline.json ] && head -c 600 $R/$s/boards/$b/pipeline.json; echo
  ls $R/$s/judge/$b/ref 2>/dev/null | tr '\n' ' '; echo
done
ls /root/pcbr/data/runs/fr_pcbworld | head -3; ls /root/pcbr/data/runs/fr_pcbworld | wc -l
b=$(ls /root/pcbr/data/runs/fr_pcbworld | head -1); ls /root/pcbr/data/runs/fr_pcbworld/$b | tr '\n' ' '; echo
cat /root/pcbr/code/fd79fd0-202611142309/CODE.json 2>/dev/null | head -c 800; echo
ls /root/pcbr/code/fd79fd0-202611142309/
