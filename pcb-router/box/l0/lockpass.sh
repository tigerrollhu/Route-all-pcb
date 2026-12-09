#!/bin/bash
# lockpass.sh: write R/LOCK_PERSET_PASS with the coordinator's text (the independent lock check passed, 11-15), only
# if it does not exist; then the state the gated scripts will read: G2_4307add_DONE (absent = gate2 still running),
# and the shared XDG data / state dirs (files, any kind) (G)
R=/root/pcbr/data/runs/box; M=$R/LOCK_PERSET_PASS
[ -e $M ] && { echo "exists $M: $(cat $M)"; exit 1; }
[ -e $R/G2_4307add_DONE ] && echo "NOTE: G2_4307add_DONE already exists ($(cat $R/G2_4307add_DONE)): l1.sh will use the shared lock"
cat > $M <<'EOF'
lockid checker, fresh Opus xhigh; 11-15 07:00 PT; PASS; judge ba400ad results/LOCKID_CHECK/LOCKID_CHECK.md; own 30/30 and shared 3/3 equal on every row key, the verdict fields, bench.evaluate_row and fab_floor.json (byte-identical 33/33); time keys ignored; scope: bench.augment's 18 keys, other row fields copied from stored rows.
EOF
date -u +%FT%TZ; ls -la --time-style=full-iso $M; cat $M
ls -la --time-style=full-iso $R/G2_4307add_DONE 2>/dev/null || echo "G2_4307add_DONE: absent (gate2 running)"
for d in /root/pcbr/xdg/data /root/pcbr/xdg/state /root/pcbr/xdg/cache; do echo "$d: $(find $d -mindepth 1 | wc -l) entries"; find $d -mindepth 1 | head -5; done
