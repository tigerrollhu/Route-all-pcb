#!/usr/bin/env python3
# proofread.py (G): read-only summary of an R2 proof.json
import json, sys
j = json.load(open(sys.argv[1]))
print("summary:", json.dumps(j.get("summary")))
for k, v in j.items():
    if k == "summary":
        continue
    if isinstance(v, list):
        bad = [x for x in v if isinstance(x, dict) and (x.get("identical") is False or x.get("ok") is False or x.get("dsn_in_file_order") is False
                                                       or x.get("permutation") is False or x.get("p3") is False or x.get("same_signature") is False or x.get("same_drc") is False)]
        print(k, "entries", len(v), "flagged", len(bad))
        for x in bad[:6]:
            print("   ", json.dumps(x)[:400])
    elif isinstance(v, dict):
        print(k, json.dumps(v)[:400])
