"""g2canon.py: canonical out.kicad_pcb hashes for gate2's re-check (G). out.kicad_pcb is not byte-reproducible between
two runs of the same routes: KiCad gives every new track / via / arc a fresh uuid and the copper records come out in
another order (checked on 0003, 0199, 0390: only uuid lines and the order of copper records differ; direction is kept
by the canon below, and every board compares equal with it). This
writes, per board of L0's and gate2's six sets, the sha256 of
  copper = the sorted list of top-level (segment / via / arc) records with their uuid line dropped; inside a segment
           the (end ...) line always comes before the (start ...) line (the two lines are sorted on their keyword),
           and both are renamed (pt ...), so the segment's direction is kept, not normalised [docstring corrected
           11-15; it said "a segment's two ends put in sorted order"; the code is unchanged],
  rest   = every other line, in file order, with uuid lines dropped,
and the counts, so the two sides' boards can be compared without the files.

  python3 -I g2canon.py <runs root> <out tsv>"""
import hashlib
import os
import sys

R, OUT = sys.argv[1:3]
SETS = ["%s_%s" % (q, s) for q in ("pw679", "pwm36") for s in
        ("fd79fd0_L0old", "fd79fd0_L0new", "fd79fd0_L0newn", "4307add_G2old", "4307add_G2new", "4307add_G2newn")]
HEAD = ("\t(segment", "\t(via", "\t(arc")


def canon(p):
    copper, rest, cur = [], [], None
    with open(p, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.rstrip("\n")
            if cur is not None:
                if ln == "\t)":
                    if cur[0].startswith("\t(segment"):
                        se = sorted(x for x in cur if x.strip().startswith(("(start ", "(end ")))
                        cur = [cur[0]] + [x.strip().replace("(start ", "(pt ").replace("(end ", "(pt ") for x in se] + \
                              [x for x in cur[1:] if not x.strip().startswith(("(start ", "(end "))]
                    copper.append("\n".join(cur))
                    cur = None
                elif not ln.strip().startswith("(uuid "):
                    cur.append(ln)
                continue
            if ln.startswith(HEAD) and not ln.rstrip().endswith(")"):
                cur = [ln]
                continue
            if not ln.strip().startswith("(uuid "):
                rest.append(ln)
    copper.sort()
    h1 = hashlib.sha256("\n\n".join(copper).encode("utf-8")).hexdigest()
    h2 = hashlib.sha256("\n".join(rest).encode("utf-8")).hexdigest()
    return h1, h2, len(copper), len(rest)


lines = ["set\tboard\tcopper_sha256\tcopper_records\trest_sha256\trest_lines"]
for s in SETS:
    bd = os.path.join(R, s, "boards")
    for b in sorted(os.listdir(bd)):
        p = os.path.join(bd, b, "out.kicad_pcb")
        if os.path.exists(p):
            h1, h2, n1, n2 = canon(p)
            lines.append("\t".join((s, b, h1, str(n1), h2, str(n2))))
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
# the same comparison the checker would make
rows = {}
for ln in lines[1:]:
    s, b, h1, n1, h2, n2 = ln.split("\t")
    rows[(s, b)] = (h1, h2)
for q in ("pw679", "pwm36"):
    for a in ("old", "new", "newn"):
        L, G = "%s_fd79fd0_L0%s" % (q, a), "%s_4307add_G2%s" % (q, a)
        ids = sorted({b for (s, b) in rows if s in (L, G)})
        eq = sum(1 for b in ids if rows.get((L, b)) and rows.get((L, b)) == rows.get((G, b)))
        ce = sum(1 for b in ids if rows.get((L, b)) and rows.get((G, b)) and rows[(L, b)][0] == rows[(G, b)][0])
        print("%s %s: boards %d, copper equal %d, copper + rest equal %d" % (q, a, len(ids), ce, eq))
