#!/bin/bash
# lk_pw2.sh <tag> <label> <arms> [K=V ...]: pipeline leak arms on the sample's PW boards at <tag> (3 workers per arm, 900 s)
. /root/pcbr/env.sh
T=$1 LB=$2 ARMS=$3; shift 3
ev=(); for e in "$@"; do ev+=(--env "$e"); done
R=/root/pcbr/data/leak/$LB; mkdir -p $R
echo "tag=$T label=$LB arms=$ARMS env=$* start=$(date -u +%FT%TZ)" > $R/ENV_pw.txt
cd /root/pcbr/tmp/leakv3 || exit 1
/root/pcbr/venv/bin/python leak_test.py all $R --code /root/pcbr/code/$T --tag $T --label $LB --skip-ht --workers 3 --timeout 900 \
  --arms $ARMS "${ev[@]}" > $R/all.log 2>&1
echo "rc=$? t=$(date -u +%FT%TZ)" > $R/LEAK_PW_DONE