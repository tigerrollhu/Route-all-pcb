#!/bin/bash
# insure.sh (G, 11-16; coordinator / director 11-16, box insurance): read-only records and copies, no job runs.
#   bash insure.sh in   <out dir>   step 1: sha256 manifest of the 679 PW inputs and the 35 HT-35 inputs (in_manifest.py,
#                                    the queues of tag 9c73490-202611151253; also the queue sha256 of the other tags)
#   bash insure.sh du   <out dir>   step 2: du -s of the per-board dirs of the named sets, the platform dirs, runs/box; df -h
#   bash insure.sh pack <out dir>   step 3: /root/pcbr/install and four code trees (bin/ and target/ left out): per-file
#                                    sha256 manifest, then one tar.gz
#   bash insure.sh t2r  <out dir>   the T2R full run's boards/ trees (cand/ inside) of its four sets: manifest, tar.gz
# Writes only under <out dir> (must not exist). Deletes nothing.
set -u
M=${1:?mode}; O=${2:?out dir}
K=$(cd "$(dirname "$0")" && pwd)
[ -e "$O" ] && { echo "exists $O"; exit 1; }
mkdir -p "$O"
export LC_ALL=C
R=/root/pcbr/data/runs/box
C=/root/pcbr/code
TAGS="f8a1aa4-L0-202611150747 9c73490-202611151253 e4262d1-T2-202611151850 5c38418-202611161119"
case $M in
in)
  Q=$C/9c73490-202611151253
  /root/pcbr/venv/bin/python -I $K/in_manifest.py $Q/baseline/q5_pcbworld_679.json $Q/box/q_ht35.json > $O/inputs_manifest.tsv 2> $O/in_err.txt
  echo "in_manifest rc $?"
  for t in fd79fd0-202611142309 $TAGS; do
    for q in baseline/q5_pcbworld_679.json box/q_ht35.json; do
      [ -f $C/$t/$q ] && sha256sum $C/$t/$q || echo "absent $C/$t/$q"
    done
  done > $O/queue_sha256.txt
  wc -l $O/inputs_manifest.tsv
  echo "ABSENT $(grep -c ABSENT $O/inputs_manifest.tsv); NOT_MAPPED $(grep -c NOT_MAPPED $O/inputs_manifest.tsv)"
  cat $O/queue_sha256.txt
  ;;
du)
  cd $R
  for s in pw679_fd79fd0_L0old pw679_fd79fd0_L0new pw679_fd79fd0_L0newn pwm36_fd79fd0_L0old pwm36_fd79fd0_L0new pwm36_fd79fd0_L0newn \
      pw679_e4262d1_T2off pw679_e4262d1_T2on pwm36_e4262d1_T2off pwm36_e4262d1_T2on \
      pw679_9c73490_T2R_off pw679_9c73490_T2R_on pwm36_9c73490_T2R_off pwm36_9c73490_T2R_on \
      pw679_f8a1aa4_P5 pwm36_f8a1aa4_P5; do
    echo "set $(du -s $s/boards 2>&1)"
  done > $O/du_sets.txt
  for d in t2r_9c73490_full t2r_9c73490_full_r4 t2r_9c73490_full_r4_ro ht35_9c73490_RI ht35_9c73490_RM ht35_9c73490_RIfl \
      ht35_9c73490_RMfl h15x_9c73490 s5u_U1 signoff_retry_9c73490-202611151253 r2band_db89d628_res3 r2band_db89d628_v3_res \
      p5_f8a1aa4; do
    echo "dir $(du -s $d 2>&1)"
  done > $O/du_dirs.txt
  for d in /root/pcbr/code /root/pcbr/bin /root/pcbr/build /root/pcbr/install /root/pcbr/venv /root/pcbr/xdg /root/pcbr/tmp \
      /root/pcbr/data/runs/box /root/pcbr/data /root/pcbr; do
    echo "plat $(du -s $d 2>&1)"
  done > $O/du_plat.txt
  df -h / /root /root/pcbr /root/pcbr/data > $O/df.txt 2>&1
  cat $O/du_sets.txt $O/du_dirs.txt $O/du_plat.txt $O/df.txt
  ;;
pack)
  du -s /root/pcbr/install > $O/install_du.txt
  : > $O/left_out.txt
  for t in $TAGS; do [ -d $C/$t ] || { echo "no tag dir $C/$t"; exit 2; }; done
  ( cd /root/pcbr && find install -type f ) > $O/files.txt
  for t in $TAGS; do
    ( cd /root/pcbr && find code/$t -path code/$t/bin -prune -o -type d -name target -prune -o -type f -print ) >> $O/files.txt
    ( cd /root/pcbr && find code/$t -path code/$t/bin -o -type d -name target ) >> $O/left_out.txt
  done
  sort -o $O/files.txt $O/files.txt
  ( cd /root/pcbr && find install $(for t in $TAGS; do echo code/$t; done) ! -type f ! -type d ) > $O/odd.txt
  ( cd /root/pcbr && xargs -a $O/files.txt -d '\n' sha256sum ) > $O/MANIFEST.sha256
  ( cd /root/pcbr && tar -czf $O/box_insurance.tar.gz -T $O/files.txt -C $O MANIFEST.sha256 files.txt left_out.txt odd.txt )
  echo "tar rc $?"
  sha256sum $O/box_insurance.tar.gz $O/MANIFEST.sha256
  echo "files $(wc -l < $O/files.txt); left out (bin/target) $(wc -l < $O/left_out.txt); odd $(wc -l < $O/odd.txt); tar $(stat -c %s $O/box_insurance.tar.gz) B"
  for t in $TAGS; do echo "$t $(grep -c " code/$t/" $O/MANIFEST.sha256) files"; done
  echo "install $(grep -c ' install/' $O/MANIFEST.sha256) files"
  cat $O/left_out.txt
  ;;
t2r)
  # T2R full run's per-board trees (boards/<id>/, cand/ inside), the four sets; copy only
  cd $R
  S4="pw679_9c73490_T2R_off pw679_9c73490_T2R_on pwm36_9c73490_T2R_off pwm36_9c73490_T2R_on"
  for s in $S4; do echo "$(du -s $s/boards)"; done > $O/du.txt
  find $(for s in $S4; do echo $s/boards; done) -type f > $O/files.txt
  sort -o $O/files.txt $O/files.txt
  find $(for s in $S4; do echo $s/boards; done) ! -type f ! -type d > $O/odd.txt
  xargs -a $O/files.txt -d '\n' sha256sum > $O/MANIFEST.sha256
  tar -czf $O/t2r_full_boards.tar.gz $(for s in $S4; do echo $s/boards; done) -C $O MANIFEST.sha256 files.txt du.txt odd.txt
  echo "tar rc $?"
  sha256sum $O/t2r_full_boards.tar.gz $O/MANIFEST.sha256
  echo "files $(wc -l < $O/files.txt); cand files $(grep -c /cand/ $O/files.txt); odd $(wc -l < $O/odd.txt); tar $(stat -c %s $O/t2r_full_boards.tar.gz) B"
  cat $O/du.txt
  ;;
*) echo "mode in | du | pack | t2r"; exit 1 ;;
esac
