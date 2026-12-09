#!/bin/bash
# chk17.sh: what the 05a3269 code dir holds (its judge-repo part, for the A/B's head = router 05a3269 + judge a8d2baa) (G)
C=/root/pcbr/code/05a3269-202611150251
ls $C; ls $C/tools | head -40
for f in $C/*.json $C/*.txt $C/BUILD.done; do [ -f "$f" ] && { echo "== $f"; head -c 800 "$f"; echo; }; done
sha256sum $C/tools/fab_floor.py $C/harness/evaluate.py $C/router/py/bench.py $C/router/py/ingest.py | cut -c1-16,65-
ls $C/results 2>/dev/null | head
