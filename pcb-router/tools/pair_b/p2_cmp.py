"""P2 local check: PAIR lines of <dir>/<H>_<a>.txt against <H>_<b>.txt (pcbr's verdict, pair rules; open= beside).
  python p2_cmp.py <dir> H39,H42 [a=off] [b=on]
Per board: clean, coupled, coupled-not-clean (all / human-copper-free: hesc = 0), clean-and-connected; the pairs
whose status changes; the p2= fields of the b arm.
"""
import os
import sys


def rows(p):
    out = {}
    for ln in open(p, encoding="utf-8"):
        t = ln.split()
        if t and t[0] == "PAIR":
            kv = dict(x.split("=", 1) for x in t[5:] if "=" in x)
            if kv.get("status") != "nothing":
                out[t[3]] = kv
    return out


def stats(r):
    cl = sum(1 for kv in r.values() if kv["status"] == "clean")
    cc = sum(1 for kv in r.values() if kv["status"] == "clean" and kv.get("open", "0") == "0")
    cp = [k for k, kv in r.items() if kv["routed"] == "1" and kv.get("astar") == "0" and kv.get("fallbacks") == "0"]
    cnc = [k for k in cp if r[k]["status"] != "clean"]
    cnc_f = [k for k in cnc if r[k].get("hesc", "0") == "0"]
    return cl, cc, len(cp), len(cnc), len(cnc_f)


d = sys.argv[1]
a = sys.argv[3] if len(sys.argv) > 3 else "off"
b = sys.argv[4] if len(sys.argv) > 4 else "on"
tot = [[0] * 5, [0] * 5]
for h in sys.argv[2].split(","):
    pa, pb = (os.path.join(d, "%s_%s.txt" % (h, x)) for x in (a, b))
    if not (os.path.exists(pa) and os.path.exists(pb)):
        print(h, "missing")
        continue
    ra, rb = rows(pa), rows(pb)
    sa, sb = stats(ra), stats(rb)
    for i in range(5):
        tot[0][i] += sa[i]
        tot[1][i] += sb[i]
    secs = [sum(float(kv.get("seconds", 0)) for kv in r.values()) for r in (ra, rb)]
    p2 = [0, 0, 0, 0]
    for kv in rb.values():
        if "p2" in kv:
            for i, x in enumerate(kv["p2"].split("/")):
                p2[i] += int(x) if i < 3 else (int(x) > 0)
    gap_kept = sum(1 for kv in rb.values() if kv.get("p2", "0/0/0/0").split("/")[-1] == "2")
    print("%s: clean %d -> %d, clean+connected %d -> %d, coupled %d -> %d, coupled-not-clean %d -> %d (human-copper-free %d -> %d); "
          "pair seconds %.0f -> %.0f; p2 refusals acted %d, ended refused %d, alt legs %d, gap re-search tried %d kept %d"
          % (h, sa[0], sb[0], sa[1], sb[1], sa[2], sb[2], sa[3], sb[3], sa[4], sb[4], secs[0], secs[1], p2[0], p2[1], p2[2], p2[3], gap_kept))
    for k in ra:
        s0, s1 = ra[k]["status"], rb.get(k, {}).get("status")
        if s0 != s1:
            print("   %-42s %-30s -> %-30s hesc=%s p2=%s" % (k[-42:], s0, s1, ra[k].get("hesc"), rb.get(k, {}).get("p2")))
print("total: clean %d -> %d, clean+connected %d -> %d, coupled %d -> %d, coupled-not-clean %d -> %d (human-copper-free %d -> %d)"
      % (tot[0][0], tot[1][0], tot[0][1], tot[1][1], tot[0][2], tot[1][2], tot[0][3], tot[1][3], tot[0][4], tot[1][4]))
