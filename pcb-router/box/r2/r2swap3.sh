#!/bin/bash
# r2swap3.sh (G): put the C6/6b fix into the unpacked R2 pack (proof_box.py 44b06470, dsn_canon.py bed8836d new,
# README.md ce487d6a, MANIFEST.json a6b9d712). Old files kept beside, renamed with their sha prefix. Nothing deleted.
set -u
P=/root/pcbr/data/r2band_db89d628/r2band
I=/root/pcbr/inbox/r2fix3
declare -A W=( [box/proof_box.py]=44b064706d1d632bc82aa2a1db1b9489df611c8daefb5cbc37b6734d3ff5f2fe
               [box/dsn_canon.py]=bed8836d9cf4cd6f8501215338596e47e55c4d97cfeee8d47ac87f96311ba9f0
               [README.md]=ce487d6ae0bdacbadea070015dabd9f522dad01f570d5cbd4df60b8a49cb7e1b
               [MANIFEST.json]=a6b9d712c7197f1640b2057fac72f63ca87b4c4387f4b249b961bb84acb88152 )
for f in "${!W[@]}"; do
  [ "$(sha256sum $I/$f | cut -d' ' -f1)" = "${W[$f]}" ] || { echo "inbox $f sha mismatch"; exit 1; }
done
echo "inbox: all 4 sha256 ok"
for f in "${!W[@]}"; do
  if [ -e $P/$f ]; then old=$(sha256sum $P/$f | cut -c1-8); mv -n $P/$f $P/$f.old_$old || exit 1; echo "kept $f.old_$old"; fi
  cp $I/$f $P/$f || exit 1
done
for f in "${!W[@]}"; do echo "$f $(sha256sum $P/$f | cut -c1-16) want ${W[$f]:0:16}"; done
/root/pcbr/venv/bin/python -I - $P <<'EOF'
import hashlib, json, os, sys
P = sys.argv[1]
M = json.load(open(os.path.join(P, "MANIFEST.json")))
bad = [e["path"] for e in M["files"] if not os.path.exists(os.path.join(P, e["path"])) or hashlib.sha256(open(os.path.join(P, e["path"]), "rb").read()).hexdigest() != e["sha256"]]
ent = {e["path"]: e["sha256"][:16] for e in M["files"] if e["path"] in ("box/proof_box.py", "box/dsn_canon.py", "README.md")}
print("MANIFEST files", len(M["files"]), "bad", bad[:5], "| entries", ent)
EOF
