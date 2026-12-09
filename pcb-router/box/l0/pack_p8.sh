#!/bin/bash
# pack_p8.sh: P8's read-outs for the PC (coordinator: everything except boards/ and judge/, plus the reports):
# p8rungs_fd79fd0 without any boards/ or judge/ directory -> /root/pcbr/tmp/p8.tar.xz (G)
R=/root/pcbr/data/runs/box; O=p8rungs_fd79fd0
du -sh $R/$O; ls $R/$O $R/$O/run | head -40
cd $R && tar -cJf /root/pcbr/tmp/p8.tar.xz --exclude=boards --exclude=judge $O && sha256sum /root/pcbr/tmp/p8.tar.xz && ls -la /root/pcbr/tmp/p8.tar.xz
tar -tJf /root/pcbr/tmp/p8.tar.xz | wc -l
