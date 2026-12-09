#!/bin/bash
# r2swap.sh (G): put D0's fixed proof_box.py and MANIFEST.json into the unpacked R2 pack; the old two are kept beside
# (renamed, not deleted). Checks the inbox copies' sha256 first and the pack's after.
set -u
P=/root/pcbr/data/r2band_db89d628/r2band
I=/root/pcbr/inbox/r2fix
NP=7355a380ed7974c93a8414d83a789b339b3f191c902039938ede4c72f6b26d50
NM=f231b7ec1e3f40e15cc7c4344b83b4efd7c5c8c021d02ca42bc977a8638a6ec6
[ "$(sha256sum $I/proof_box.py | cut -d' ' -f1)" = $NP ] || { echo "inbox proof_box.py sha mismatch"; exit 1; }
[ "$(sha256sum $I/MANIFEST.json | cut -d' ' -f1)" = $NM ] || { echo "inbox MANIFEST.json sha mismatch"; exit 1; }
mv -n $P/box/proof_box.py $P/box/proof_box.py.old_132181fc && cp $I/proof_box.py $P/box/proof_box.py
mv -n $P/MANIFEST.json $P/MANIFEST.json.old_db89d628 && cp $I/MANIFEST.json $P/MANIFEST.json
sha256sum $P/box/proof_box.py $P/MANIFEST.json $P/box/proof_box.py.old_132181fc $P/MANIFEST.json.old_db89d628
/root/pcbr/venv/bin/python -I - $P <<'EOF'
import hashlib, json, os, sys
P = sys.argv[1]
M = json.load(open(os.path.join(P, "MANIFEST.json")))
bad = [e["path"] for e in M["files"] if not os.path.exists(os.path.join(P, e["path"])) or hashlib.sha256(open(os.path.join(P, e["path"]), "rb").read()).hexdigest() != e["sha256"]]
pb = [e for e in M["files"] if e["path"] == "box/proof_box.py"]
print("MANIFEST files", len(M["files"]), "bad", bad[:5], "| proof_box entry", pb[0]["sha256"][:16] if pb else None, "| revisions", json.dumps(M.get("revisions"))[:300])
EOF
