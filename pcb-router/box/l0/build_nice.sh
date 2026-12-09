#!/bin/bash
# build_nice.sh <code archive>: sync.ps1 -Action build's two box steps (unpack-data-all, unpack-code -> detached cargo
# build) at nice 19, so a build beside a running job only fills idle cores (G)
nice -n 19 bash /root/pcbr/box.sh unpack-data-all
nice -n 19 bash /root/pcbr/box.sh unpack-code "$1"
