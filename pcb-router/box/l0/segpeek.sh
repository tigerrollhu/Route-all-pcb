#!/bin/bash
# segpeek.sh: the segfault lines (with 3 lines of context) of the ingest.stderr.txt files the fill scan named, and
# what ingest did after them (G)
P=/root/pcbr/data/runs
for f in $P/ht35_e1_762180c/int/boards/H06_antmicro-polarfire-soc-som/ingest.stderr.txt \
         $P/ht35_e1_762180c/int/boards/H07_antmicro-osm-l-bmc-som/ingest.stderr.txt \
         $P/ht35_e1_762180c/int/judge/H40_antmicro-jetson-orin-baseboard/ingest.stderr.txt \
         $P/ht35_e1_762180c/mrg/boards/H03_antmicro-rdimm-ddr4-tester/ingest.stderr.txt \
         $P/ht35_e1_762180c/mrg/boards/H12_antmicro-stm32h7-hdmi-board/ingest.stderr.txt \
         $P/ht35_e1_762180c/mrg/boards/H37_thunderscope-rev-5-3/ingest.stderr.txt \
         $P/pair/classgap_boards/judge/H37_thunderscope-rev-5-3/ingest.stderr.txt \
         $P/pair/classgap_boards/judge/H42_antmicro-thunderbolt-10gbe-adapter/ingest.stderr.txt \
         $P/pair/classgap_boards_off/judge/H42_antmicro-thunderbolt-10gbe-adapter/ingest.stderr.txt \
         $P/pair/minvia_boards/judge/H40_antmicro-jetson-orin-baseboard/ingest.stderr.txt; do
  echo "=== $f ($(wc -l < $f) lines)"
  grep -n -i -E -B 3 -A 3 'segmentation fault|sigsegv|core dumped|signal 11|rc=-11|returncode -11' $f | cut -c1-300 | head -24
done
echo "=== ingest.py: how a fill subprocess rc is handled"
grep -n -E 'returncode|retry|-11|SIGSEGV|segfault|def .*fill' /root/pcbr/code/fc51a6a-202611150500/router/py/ingest.py | head -40
