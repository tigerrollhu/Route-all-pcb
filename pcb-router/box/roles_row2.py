"""roles_row2.py <ref set> <new set> [--pwm]: the ROLES gate's row check again, without the code-identity fields (G, 11-15).
roles_cmp.py (2cbccb4b) strips time fields and set / code-tag paths but keeps code_git, code_parts, code_py_hash,
code_tag, judge_git and pcbr_sha256, which differ between any two tags, so every row read "differs" and every board
UNEXPECTED. Here: per board, the stripped rows (roles_cmp.strip_row) compared field by field, recursively, as
dotted paths; the code-identity fields listed apart; every other differing path counted and shown with an example."""
import collections
import json
import os
import sys

sys.path.insert(0, "/root/pcbr/tmp")
import roles_cmp as RC  # noqa: E402
import route_gate as G  # noqa: E402

IDENT = {"code_git", "code_parts", "code_py_hash", "code_tag", "judge_git", "pcbr_sha256"}


def diffs(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            out += diffs(a.get(k, "<absent>"), b.get(k, "<absent>"), path + ("." if path else "") + str(k))
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += diffs(x, y, "%s[%d]" % (path, i))
        return out
    return [] if a == b else [(path, a, b)]


ref, new = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
subs = [(ref, "<SET>"), (new, "<SET>")]
RA, RB = G.rows(ref), G.rows(new)
ident_only, other, ex = 0, {}, {}
paths = collections.Counter()
for bid in sorted(set(RA) & set(RB)):
    xa, xb = RC.strip_row(RA[bid], subs), RC.strip_row(RB[bid], subs)
    d = [x for x in diffs(xa, xb) if x[0].split(".")[0].split("[")[0] not in IDENT]
    if not d:
        ident_only += 1
        continue
    other[bid] = [p for p, _, _ in d]
    for p, va, vb in d:
        paths[p] += 1
        ex.setdefault(p, (bid, json.dumps(va)[:160], json.dumps(vb)[:160]))
print("boards %d (both sides); rows equal apart from the code-identity fields %s: %d; other differences on %d" % (
    len(set(RA) & set(RB)), sorted(IDENT), ident_only, len(other)))
for p, n in paths.most_common(30):
    b, va, vb = ex[p]
    print("  %-60s %4d boards  e.g. %s: %s -> %s" % (p[:60], n, b[:24], va, vb))
for bid, ps in list(other.items())[:10]:
    print("  board %s: %s" % (bid[:40], ps[:8]))
