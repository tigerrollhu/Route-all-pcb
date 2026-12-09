#!/bin/bash
# f1unpack.sh (G): unpack the F1 fixture tar into /root/pcbr/tmp/f1_fixture (must not exist) and check every file's
# sha256 against the PC's list; report CR bytes. Runs nothing from the fixture.
set -u
T=/root/pcbr/inbox/f1_fixture_77e0d9e.tar
S=/root/pcbr/inbox/f1_SHA256SUMS
[ -e /root/pcbr/tmp/f1_fixture ] && { echo "exists: /root/pcbr/tmp/f1_fixture"; exit 1; }
sha256sum $T
tar -xf $T -C /root/pcbr/tmp; echo "tar rc $?"
cd /root/pcbr/tmp && sha256sum -c --quiet $S; echo "sha256sum -c rc $? (quiet: only mismatches print)"
echo "files on box: $(find /root/pcbr/tmp/f1_fixture -type f | wc -l), in list: $(wc -l < $S)"
echo "files with a CR byte: $(grep -rlc $'\r' /root/pcbr/tmp/f1_fixture | wc -l)"
