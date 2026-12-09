#!/bin/bash
# envrec_test.sh: m5_close_box.sh's env-record line on its own, for the dflt off run and the ball on run (G)
T=/root/pcbr/tmp/envrec_test; mkdir -p $T
rec() { local tag=$1; shift; env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/root OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  RAYON_NUM_THREADS=1 "$@" /usr/bin/env | grep '^PCBR_' | sort > $T/$tag.env; echo "$tag: [$(cat $T/$tag.env | tr '\n' ' ')] bytes $(stat -c %s $T/$tag.env)"; }
rec dflt_off
rec ball_on PCBR_PAIR_ESC=ball PCBR_PAIR_CLOSE=post
