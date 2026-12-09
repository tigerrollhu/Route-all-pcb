"""The class trunk after a constructed escape (coordinator 11-15, item 12 step 2: the trunk's start-port count as a
named reason, a count only). Reads a `pcbr pair` stderr written with PCBR_PAIR_DEBUG=/ and counts, for every escape
segment whose letters hold one of LETTERS (default `s`), the trunk's outcome:
  routed; no start port (route_seg found no port at the escape's terminals, so the trunk never searched); pop cap
  (a search ended with pops over the limit); no path (searched, nothing found); not tried (no end escaped).
  python trunk_tally.py <stderr> [letters] [pop cap]      (pop cap: default 150000, PE1's pass limit in the trace)
"""
import re
import sys
from collections import Counter

path = sys.argv[1]
letters = sys.argv[2] if len(sys.argv) > 2 else "s"
cap = int(sys.argv[3]) if len(sys.argv) > 3 else 150000
c = Counter()
src, searches = None, []
for ln in open(path, encoding="utf-8", errors="replace"):
    if "port rejects (run, P legs, N legs)" in ln:
        src, searches = 0, []
    elif re.match(r"\s+src L\d+ ", ln):
        if src is not None:
            src += 1
    elif "search sigma" in ln:
        m = re.search(r"pops (\d+) found (\w+)", ln)
        if m:
            searches.append((int(m.group(1)), m.group(2)))
    m = re.search(r"esc seg: ends .*letters \[(.*)\], trunk (.*)$", ln)
    if m:
        let = m.group(1)
        if any("'%s'" % x in let for x in letters):
            out = m.group(2).strip()
            if out == "routed":
                c["routed"] += 1
            elif out.startswith("not tried"):
                c["not tried"] += 1
            elif src == 0:
                c["no start port"] += 1
            elif any(p > cap for p, f in searches if f == "no"):
                c["pop cap"] += 1
            else:
                c["no path"] += 1
        src, searches = None, []
print("%s: escape segments with %s: %s" % (path.split("\\")[-1], letters, dict(c)))
