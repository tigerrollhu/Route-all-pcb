#!/bin/bash
# r2v3_prep.sh (G, 11-16): stage pcb-place's v3 supplement of the R2 noise band (MANIFEST_v3.json, Fable E 4 item 3).
# Copies and sha256 only; runs no test; deletes nothing.
#  1. the extracted upload <stage> checked file by file (v3_upload.sha256 = upload_list_v3.tsv's sha256 per destination,
#     plus MANIFEST_v3.json's PC sha256);
#  2. R2's package /root/pcbr/data/r2band_db89d628/r2band (MANIFEST a6b9d712) is only read: a new copy
#     /root/pcbr/data/r2band_db89d628_v3/r2band, with R2's sha256 list before and after the copy (must be equal) and
#     the copy's (must equal R2's);
#  3. the v3 files added to the copy (inputs/v3, box/supp_check.py, jobs_v3.jsonl, MANIFEST_v3.json; none may exist
#     there yet), checked again there, and the copy's full sha256 list.
# Usage: bash r2v3_prep.sh <stage dir> <records dir (new)>
set -u
export LC_ALL=C
S=${1:?stage dir}; L=${2:?records dir}
P0=/root/pcbr/data/r2band_db89d628/r2band
Q=/root/pcbr/data/r2band_db89d628_v3
P=$Q/r2band
[ -f $S/v3_upload.sha256 ] || { echo "no $S/v3_upload.sha256"; exit 1; }
[ -e $Q ] && { echo "exists $Q"; exit 1; }
[ -e $L ] && { echo "exists $L"; exit 1; }
mkdir $L
lst() { ( cd $1 && find . -type f -print0 | sort -z | xargs -0 sha256sum ); }
( cd $S && sha256sum -c v3_upload.sha256 ) > $L/stage_check.txt 2>&1 || { echo "stage sha256 FAIL"; grep -v ': OK$' $L/stage_check.txt | head -n 5; exit 2; }
echo "stage: $(grep -c ': OK$' $L/stage_check.txt) OK of $(wc -l < $S/v3_upload.sha256)"
base=$(sha256sum $P0/MANIFEST.json | cut -c1-64)
[ "$base" = a6b9d712c7197f1640b2057fac72f63ca87b4c4387f4b249b961bb84acb88152 ] || { echo "R2 MANIFEST.json is $base"; exit 2; }
grep -q '"base_manifest_sha256": "a6b9d712c7197f1640b2057fac72f63ca87b4c4387f4b249b961bb84acb88152"' $S/MANIFEST_v3.json || { echo "MANIFEST_v3 base differs"; exit 2; }
lst $P0 > $L/r2pkg_before.sha256
mkdir $Q
cp -a $P0 $P || { echo "cp failed"; exit 2; }
lst $P0 > $L/r2pkg_after.sha256
cmp $L/r2pkg_before.sha256 $L/r2pkg_after.sha256 || { echo "R2 package changed during the copy"; exit 2; }
lst $P > $L/copy_before_v3.sha256
cmp $L/r2pkg_before.sha256 $L/copy_before_v3.sha256 || { echo "copy differs from R2's package"; exit 2; }
for x in inputs/v3 box/supp_check.py jobs_v3.jsonl MANIFEST_v3.json; do [ -e $P/$x ] && { echo "exists in the copy: $x"; exit 2; }; done
cp -a $S/inputs/v3 $P/inputs/v3 && cp -a $S/box/supp_check.py $P/box/supp_check.py && cp -a $S/jobs_v3.jsonl $P/jobs_v3.jsonl \
  && cp -a $S/MANIFEST_v3.json $P/MANIFEST_v3.json || { echo "cp of the v3 files failed"; exit 2; }
( cd $P && sha256sum -c $S/v3_upload.sha256 ) > $L/copy_v3_check.txt 2>&1 || { echo "copy v3 sha256 FAIL"; grep -v ': OK$' $L/copy_v3_check.txt | head -n 5; exit 2; }
lst $P > $L/copy_with_v3.sha256
echo "R2 package: $(wc -l < $L/r2pkg_before.sha256) files, unchanged (before = after = copy before v3)"
echo "copy $P: $(wc -l < $L/copy_with_v3.sha256) files; v3 files $(grep -c ': OK$' $L/copy_v3_check.txt) OK"
echo "sha256 copy_with_v3.sha256 $(sha256sum $L/copy_with_v3.sha256 | cut -c1-64)"
echo PREP_OK
