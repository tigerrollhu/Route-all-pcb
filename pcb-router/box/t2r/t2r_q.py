#!/usr/bin/env python3
"""t2r_q.py (G, T2R): write a subset queue: the entries of <queue.json> whose id starts with one of the prefixes,
in the queue's own order, same format. Usage: python3 t2r_q.py <queue.json> <out.json> <prefix> [<prefix> ...]"""
import json, sys
src, out, pre = sys.argv[1], sys.argv[2], sys.argv[3:]
Q = json.load(open(src, encoding="utf-8"))
S = [b for b in Q if any(b["id"].startswith(p) for p in pre)]
if len(S) != len(pre):
    raise SystemExit("prefixes %s matched %d entries: %s" % (pre, len(S), [b["id"] for b in S]))
json.dump(S, open(out, "w", encoding="utf-8"), indent=1)
print(out, [b["id"] for b in S])
