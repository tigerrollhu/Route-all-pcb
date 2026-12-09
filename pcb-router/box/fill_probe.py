"""fill_probe.py <off file> <on file>: the FILL lines that differ between two board.pcbr files (owner G): per differing
line pair (in file order), token counts, coordinates differing, the largest |difference| in nm, and the first one."""
import sys

A = open(sys.argv[1], "rb").read().decode("ascii", "replace").split("\n")
B = open(sys.argv[2], "rb").read().decode("ascii", "replace").split("\n")
fa = [ln for ln in A if ln.startswith("FILL ")]
fb = [ln for ln in B if ln.startswith("FILL ")]
print("FILL lines off %d on %d; other lines equal: %s" % (len(fa), len(fb), [l for l in A if not l.startswith("FILL ")] == [l for l in B if not l.startswith("FILL ")]))
for i, (a, b) in enumerate(zip(fa, fb)):
    if a == b:
        continue
    ta, tb = a.split(), b.split()
    if len(ta) != len(tb):
        print("line %d: %s: tokens %d -> %d (vertex count differs)" % (i, " ".join(ta[:5]), len(ta), len(tb)))
        continue
    d = [(k, int(x), int(y)) for k, (x, y) in enumerate(zip(ta, tb)) if x != y]
    m = max(abs(x - y) for _, x, y in d)
    print("line %d: %s: %d coords differ, max |d| = %d nm, first at token %d: %d -> %d" % (i, " ".join(ta[:5]), len(d), m, d[0][0], d[0][1], d[0][2]))
