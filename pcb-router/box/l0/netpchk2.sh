#!/bin/bash
# netpchk2.sh: where tune_prep.py takes its HT path, and how tune_m6.py's apply / judge stages reach it (G)
C=/root/pcbr/code/4307add-202611150243/router/py
grep -n 'HT\b\|pcbr_ht\|import plat\|PCBR_DATA\|def ingest_dir\|environ' $C/tune_prep.py | head -n 20
echo "== tune_m6.py"; grep -n 'ingest_dir\|tune_prep\.\|plat\.\|environ\|--stages\|def main' $C/tune_m6.py | head -n 30
echo "== plat"; grep -n 'def map_path\|def data\|PCBR_DATA\|C:' $C/plat.py | head -n 20
