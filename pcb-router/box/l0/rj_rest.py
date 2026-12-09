"""rj_rest.py <RJCMP json> [n]: the first non-fill difference of out.kicad_pcb per board and pair (G, read-out)"""
import json
import sys

d = json.load(open(sys.argv[1], encoding="utf-8"))
n = int(sys.argv[2]) if len(sys.argv) > 2 else 20
k = 0
for bid, b in d["boards"].items():
    for p, v in b["pairs"].items():
        if v.get("rest") == "differs" and k < n:
            print(bid[:4], p, json.dumps(v.get("rest_first")))
            k += 1
