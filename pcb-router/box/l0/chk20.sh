#!/bin/bash
# chk20.sh: which code tag and pcbr each live set runs (its run_set.py start record) (G)
R=/root/pcbr/data/runs/box
ls $R/pw679_4307add_G2new | head -20
for s in $R/pw679_4307add_G2* $R/pw679_fd79fd0_P3* $R/pwm36_fd79fd0_P3*; do
  f=$(ls $s/SET.json $s/set.json $s/config.json $s/START.json 2>/dev/null | head -1)
  echo "$(basename $s): $f $(grep -o '/root/pcbr/[a-z]*/[^/\"]*' $f 2>/dev/null | sort -u | tr '\n' ' ')"
done
