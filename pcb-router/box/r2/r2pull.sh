#!/bin/bash
# r2pull.sh (G, 11-16): after R2's DONE, the files to bring back (README "Output to bring back"), packed into the
# outbox; read-only on the results dir. Also the run's logs and the driver's marker.
O=/root/pcbr/data/runs/box/r2band_db89d628_res3; X=/root/pcbr/outbox/r2band_db89d628_res3.tgz
[ -e $X ] && { echo "exists $X"; exit 1; }
mkdir -p /root/pcbr/outbox
cd $O || exit 1
ls -l results.jsonl env.json proof/proof.json DONE band.log proof.log
tar -czf $X results.jsonl env.json proof/proof.json DONE band.log proof.log -C /root/pcbr/data/runs/box R2BAND_db89d628_r3_DONE || exit 1
sha256sum $X results.jsonl env.json proof/proof.json DONE
ls -l $X
