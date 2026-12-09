"""roles_chk2.py <roles out dir>: from ROLES_<q>_new.json: boards with / without an inner layer against board.pcbr identity,
ZONE records on the inner boards, route diffs, and the changed record types (G, 11-15)."""
import collections
import json
import os
import sys

O = sys.argv[1]
for q in ("pw679", "pwm36"):
    J = json.load(open(os.path.join(O, "ROLES_%s_new.json" % q)))
    P = J["per_board"]
    c = collections.Counter()
    zones = collections.Counter()
    rec = collections.Counter()
    for b, e in P.items():
        c[("inner" if e["inner"] else "no inner", "board.pcbr same" if e["board_pcbr_identical"] else "board.pcbr differs",
           "routes same" if not e["route_diffs"] else "routes differ")] += 1
        if e["inner"]:
            zones[str(e["zones"])] += 1
            for t, r in (e["board_pcbr_records_changed"] or {}).items():
                rec["%s -%d +%d" % (t, r["ref"], r["new"])] += 1
    print(q, "boards", len(P), dict(c))
    print("  inner boards' ZONE records [ref, new]:", dict(zones))
    print("  inner boards' changed records:", dict(rec))
