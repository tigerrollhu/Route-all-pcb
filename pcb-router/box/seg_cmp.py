"""seg_cmp.py A.kicad_pcb B.kicad_pcb: the copper items (segment / arc / via) of two boards as multisets, uuid lines
dropped, order ignored; prints counts and whether the multisets are equal (G, 11-15: 0199's signed-off board)."""
import collections
import re
import sys

BLK = re.compile(r"^\t\((segment|arc|via)\b(.*?)^\t\)", re.S | re.M)
UID = re.compile(r"\(uuid \"[^\"]*\"\)")


def items(p):
    t = open(p, encoding="utf-8", errors="replace").read()
    c = collections.Counter()
    for m in BLK.finditer(t):
        body = " ".join(UID.sub("", m.group(2)).split())
        c[(m.group(1), body)] += 1
    rest = BLK.sub("", t)
    rest = " ".join(UID.sub("", rest).split())
    return c, rest


a, ra = items(sys.argv[1])
b, rb = items(sys.argv[2])
for k in ("segment", "arc", "via"):
    print(k, sum(v for (kk, _), v in a.items() if kk == k), sum(v for (kk, _), v in b.items() if kk == k))
print("copper multiset equal (uuid dropped, order ignored):", a == b, "; only in A:", sum((a - b).values()), "only in B:", sum((b - a).values()))
print("rest of the file equal (uuid dropped):", ra == rb)
