#!/bin/bash
# tagcommits.sh: every code tag on the box with its PACKAGE.json commit and its BUILD.done time (G, read-only)
for d in /root/pcbr/code/*/; do t=$(basename $d); [ "$t" = current ] && continue
  c=$(grep -o '"commit": *"[0-9a-f]*"' $d/PACKAGE.json 2>/dev/null | head -n 1 | grep -o '[0-9a-f]\{40\}')
  b=$(cut -c1-40 $d/BUILD.done 2>/dev/null)
  echo "$t ${c:-nocommit} built:[$b]"; done
echo "current -> $(readlink -f /root/pcbr/code/current)"
