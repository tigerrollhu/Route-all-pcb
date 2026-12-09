"""M5 skew closure (PCBR_PAIR_CLOSE=post): tallies of local `pcbr pair` arms, pcbr's own verdict (no KiCad).

Run files are those of py\\m5_close_run.ps1: <dir>\\<board>_<tag>.{routes,txt,out}, walls in <dir>\\walls.txt.
Clean = PAIR status=clean and open=0 (pair rules met, both nets connected; results\\M5\\TABLE.md).

  ident <dirA> <tagA> <dirB> <tagB>   routes without the STAT seconds line; PAIR lines without seconds=, tunerej=,
                                      close=, closeruns=
  gate  <dir> <tag>                   T-M5-0: the coupled skew-only pairs (status dirty:unc0:skew1:gap0, open=0,
                                      fallbacks=0, astar=0) with their tunerej= counters
  c0    <dir> <offtag> <ontag>        C0: clean off -> on per board, gained / lost, close= reasons, triggers, close=0
                                      lines against the off arm, track widths of changed pairs, seconds and walls
"""
import os
import re
import sys

BOARDS = ["H37", "H38", "H39", "H40", "H41", "H42", "H43"]
VOLATILE = re.compile(r" (seconds|tunerej|close|closeruns)=\S+")


def pair_lines(path):
    """{P net id: (P net name, fields dict, raw line)} of a pair report."""
    out = {}
    with open(path, encoding="utf-8") as f:
        for ln in f:
            if not ln.startswith("PAIR "):
                continue
            parts = ln.split()
            fd = dict(x.split("=", 1) for x in parts[5:] if "=" in x)
            out[parts[1]] = (parts[3], fd, ln.rstrip("\n"))
    return out


def clean(fd):
    return fd.get("status") == "clean" and fd.get("open") == "0"


def routes_body(path):
    with open(path, encoding="utf-8") as f:
        return [ln.rstrip("\n") for ln in f if not ln.startswith("STAT seconds")]


def result_seconds(path):
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r"seconds=([0-9.]+)", f.read())
        return float(m.group(1)) if m else None
    except OSError:
        return None


def walls(d):
    w = {}
    p = os.path.join(d, "walls.txt")
    if os.path.exists(p):
        with open(p, encoding="utf-8-sig") as f:
            for ln in f:
                m = re.match(r"(\S+) (\S+) wall=([0-9.,]+)", ln.strip())
                if m:
                    w[(m.group(1), m.group(2))] = float(m.group(3).replace(",", ""))
    return w


def ident(da, ta, db, tb):
    allsame = True
    for h in BOARDS:
        ra, rb = (os.path.join(d, "%s_%s.routes" % (h, t)) for d, t in ((da, ta), (db, tb)))
        if not (os.path.exists(ra) and os.path.exists(rb)):
            print("%s: missing" % h)
            allsame = False
            continue
        a, b = routes_body(ra), routes_body(rb)
        nr = sum(1 for x, y in zip(a, b) if x != y) + abs(len(a) - len(b))
        pa = pair_lines(os.path.join(da, "%s_%s.txt" % (h, ta)))
        pb = pair_lines(os.path.join(db, "%s_%s.txt" % (h, tb)))
        npl = sum(1 for k in set(pa) | set(pb) if k not in pa or k not in pb or VOLATILE.sub("", pa[k][2]) != VOLATILE.sub("", pb[k][2]))
        allsame &= nr == 0 and npl == 0
        print("%s: routes lines differing %d (of %d), PAIR lines differing %d (of %d)" % (h, nr, len(a), npl, len(pa)))
    print("identical on all boards" if allsame else "NOT identical")


def gate(d, t):
    rows = []
    for h in BOARDS:
        p = os.path.join(d, "%s_%s.txt" % (h, t))
        if not os.path.exists(p):
            print("%s: missing" % h)
            continue
        for pid, (nm, fd, _) in pair_lines(p).items():
            if fd.get("status") != "dirty:unc0:skew1:gap0" or fd.get("open") != "0":
                continue
            coupled = fd.get("fallbacks") == "0" and fd.get("astar") == "0"
            tr = [int(x) for x in fd.get("tunerej", "0/0/0/0").split("/")]
            rows.append((h, nm, coupled, tr, fd))
    print("skew-only pairs: %d, coupled %d" % (len(rows), sum(r[2] for r in rows)))
    print("board pair coupled below_min/couple/legal/measure skew/skew_max unc/unc_max acc bumps")
    for h, nm, c, tr, fd in rows:
        print("%s %s %d %s %s/%s %s/%s %s %s" % (h, nm, c, "/".join(map(str, tr)), fd["skew"], fd["skew_max"], fd["unc"], fd["unc_max"], fd["acc"], fd["bumps"]))
    cp = [r for r in rows if r[2]]
    bm = sum(1 for r in cp if r[3][0] > 0)
    # "ends rej_legal at every site": sites were tested and every refused site was a legality refusal (no site under
    # the floor, none refused by coupling)
    lg = sum(1 for r in cp if r[3][2] > 0 and r[3][0] == 0 and r[3][1] == 0)
    print("coupled skew-only pairs with below_min > 0: %d of %d" % (bm, len(cp)))
    print("coupled skew-only pairs that end rej_legal at every site: %d of %d" % (lg, len(cp)))
    print("gate: build step 3" if bm >= 8 and lg < 8 else ("gate: do NOT build (rej_legal)" if lg >= 8 else "gate: below_min line not met"))


def routes_by_net(path):
    """{net: [T / V record lines in file order]}."""
    out = {}
    with open(path, encoding="utf-8") as f:
        for ln in f:
            if ln.startswith(("T ", "V ")):
                out.setdefault(ln.split()[1], []).append(ln.rstrip("\n"))
    return out


def track_widths(path, nets):
    """{net: {(layer, width)}} of the routes' tracks of `nets`."""
    out = {n: set() for n in nets}
    with open(path, encoding="utf-8") as f:
        for ln in f:
            if ln.startswith("T "):
                x = ln.split()
                if x[1] in out:
                    out[x[1]].add((x[2], x[4]))
    return out


def c0(d, toff, ton):
    tot_off = tot_on = 0
    gained, lost, reasons, tried = [], [], {}, []
    wall = walls(d)
    print("board clean off -> on | lost gained | close=0 lines differing | pairs tried kept | RESULT s off -> on | wall s off -> on")
    for h in BOARDS:
        po, pn = (os.path.join(d, "%s_%s.txt" % (h, t)) for t in (toff, ton))
        if not (os.path.exists(po) and os.path.exists(pn)):
            print("%s: missing" % h)
            continue
        a, b = pair_lines(po), pair_lines(pn)
        co = {k for k, v in a.items() if clean(v[1])}
        cn = {k for k, v in b.items() if clean(v[1])}
        tot_off += len(co)
        tot_on += len(cn)
        lo = sorted(co - cn)
        ga = sorted(cn - co)
        lost += [(h, a[k][0]) for k in lo]
        gained += [(h, b[k][0], b[k][1].get("close")) for k in ga]
        ndiff = 0
        for k, (nm, fd, ln) in b.items():
            cl = fd.get("close", "0/0/0/0/-").split("/")
            if cl[0] == "0":
                if k not in a or VOLATILE.sub("", a[k][2]) != VOLATILE.sub("", ln):
                    ndiff += 1
            if fd.get("closeruns", "-") != "-":
                tried.append((h, nm, fd))
                r = "/".join(cl[4:]) if cl[0] == "0" else "kept"
                reasons[r] = reasons.get(r, 0) + 1
        ntry = sum(1 for x in tried if x[0] == h)
        nkept = sum(1 for x in tried if x[0] == h and x[2]["close"].startswith("1/"))
        so, sn = result_seconds(os.path.join(d, "%s_%s.out" % (h, toff))), result_seconds(os.path.join(d, "%s_%s.out" % (h, ton)))
        print("%s %d -> %d | %d %d | %d | %d %d | %s -> %s | %s -> %s" % (h, len(co), len(cn), len(lo), len(ga), ndiff, ntry, nkept, so, sn, wall.get((h, toff)), wall.get((h, ton))))
        # widths: tracks of the pairs the closure kept, against the off arm's
        ch = [k for k, (nm, fd, ln) in b.items() if fd.get("close", "").startswith("1/")]
        nets = set()
        for k in ch:
            p = b[k][2].split()
            nets |= {p[1], p[2]}
        # every other net's track and via records, in order, against the off arm's
        ro, rn = (routes_by_net(os.path.join(d, "%s_%s.routes" % (h, t))) for t in (toff, ton))
        other = sum(1 for n in set(ro) | set(rn) if n not in nets and ro.get(n) != rn.get(n))
        print("   nets outside the kept pairs whose records differ from the off arm's: %d" % other)
        if ch:
            wo = track_widths(os.path.join(d, "%s_%s.routes" % (h, toff)), nets)
            wn = track_widths(os.path.join(d, "%s_%s.routes" % (h, ton)), nets)
            new = sum(len(wn[n] - wo[n]) for n in nets)
            print("   changed pairs %d: (layer, width) pairs new against off: %d" % (len(ch), new))
    print("TOTAL clean %d -> %d (%+d); lost %d, gained %d" % (tot_off, tot_on, tot_on - tot_off, len(lost), len(gained)))
    print("gained:", "; ".join("%s %s close=%s" % g for g in gained))
    print("lost:", "; ".join("%s %s" % g for g in lost))
    print("pairs tried %d; close= reasons: %s" % (len(tried), ", ".join("%s %d" % kv for kv in sorted(reasons.items()))))
    nos = sum(v for k, v in reasons.items() if k.startswith("nosite"))
    print("triggers: nosite %d (>= 6: band in P3), budget %d, tried pairs with closeruns=0 %d" % (nos, reasons.get("budget", 0), sum(1 for x in tried if x[2]["closeruns"] == "0")))
    for h, nm, fd in tried:
        print("   %s %s skew=%s/%s unc=%s/%s close=%s closeruns=%s tunerej=%s status=%s" % (h, nm, fd["skew"], fd["skew_max"], fd["unc"], fd["unc_max"], fd["close"], fd["closeruns"], fd.get("tunerej"), fd["status"]))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "ident" and len(a) == 5:
        ident(*a[1:])
    elif a and a[0] == "gate" and len(a) == 3:
        gate(*a[1:])
    elif a and a[0] == "c0" and len(a) == 4:
        c0(*a[1:])
    else:
        print(__doc__)
        sys.exit(2)
