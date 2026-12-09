#!/bin/bash
# roles_ro.sh: the ROLES gate's read-out after ROLES_4d75aec_DONE (§4.6): ENV tail, GATE / ROLES per queue, the moved
# boards (route_gate MOVED + verdict changes) with their roles_cmp category, written to roles_4d75aec/moved_<q>.ids;
# a pack of the read-out files -> outbox/roles_4d75aec_ro.tgz (G)
R=/root/pcbr/data/runs/box; O=$R/roles_4d75aec; P=/root/pcbr/outbox/roles_4d75aec_ro.tgz
cat $R/ROLES_4d75aec_DONE || exit 1
tail -n 6 $O/ENV.txt
for q in pw679 pwm36; do
  echo "==== $q GATE"; head -n 14 $O/GATE_${q}_new.txt | cut -c1-400
  echo "==== $q ROLES"; cat $O/ROLES_${q}_new.md 2>/dev/null | head -c 9000 || head -n 40 $O/ROLES_${q}_new.txt
done
/root/pcbr/venv/bin/python - $O <<'EOF'
import json, os, sys
O = sys.argv[1]
for q in ("pw679", "pwm36"):
    g = json.load(open(os.path.join(O, "GATE_%s_new.json" % q)))
    r = json.load(open(os.path.join(O, "ROLES_%s_new.json" % q)))
    cat_of = {}
    for k, v in (r.get("categories") or r.get("cats") or {}).items():
        for b in v:
            cat_of[b] = k
    moved = sorted(set(g["moved"]) | set(g["verdict_changed"]) | set(g.get("backstop") or []))
    with open(os.path.join(O, "moved_%s.ids" % q), "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(b + "\n" for b in moved))
    print("%s: moved %d (route_gate MOVED %d, verdict changed %d, backstop %d)" % (
        q, len(moved), len(g["moved"]), len(g["verdict_changed"]), len(g.get("backstop") or [])))
    for b in moved:
        pb = g["per_board"].get(b, {})
        print("  %s | %s | files %s | verdict %s" % (b[:44], cat_of.get(b, "?"), pb.get("differing_files"), json.dumps(pb.get("verdict_changes"))))
    print("  roles_cmp keys:", sorted(r.keys())[:20])
EOF
[ -e $P ] || { tar -czf $P -C $R roles_4d75aec; sha256sum $P; stat -c %s $P; }
