#!/bin/bash
# r2unpack.sh (G): unpack the R2 band package into a NEW folder and verify it. Runs nothing from the package.
set -u
T=/root/pcbr/inbox/r2band_db89d628.tar
D=/root/pcbr/data/r2band_db89d628
[ -e $D ] && { echo "exists: $D"; exit 1; }
sha256sum $T
mkdir -p $D && nice -n 19 tar -xf $T -C $D; echo "tar rc $?"
nice -n 19 /root/pcbr/venv/bin/python -I /root/pcbr/tmp/ht35d/r2verify.py $D/r2band
