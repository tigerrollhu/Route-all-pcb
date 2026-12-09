"""pe1_readout.py <beside dir> <smoke dir>: PE1 ball-wall read-out (coordinator 11-15 ~15:10Z) from pe1_beside.sh /
pe1_h40.sh (5 s load samples, load_<H>.txt) and pe1_smoke.sh (load at each start and end only, from its ENV.txt).
Per board: RESULT (seconds=), PROFWALL, the 720 s / 900 s band, RESULT numbers against B's reference, load (G)"""
import os
import re
import sys

o, sm = sys.argv[1], sys.argv[2]
REF = {"H37": "pairs=60 routed=41 clean=25 vias=85", "H38": "pairs=78 routed=50 clean=29 vias=156",
       "H40": "pairs=104 routed=95 clean=84 vias=297"}
PC = {"H37": 204.8, "H38": 111.0, "H40": 626.6}


def lines(t):
    res = prof = ""
    if os.path.exists(t):
        for ln in open(t, encoding="utf-8", errors="replace"):
            if ln.startswith("RESULT "):
                res = ln.strip()
            elif ln.startswith("PROFWALL "):
                prof = ln.strip()
    return res, prof


def band(w):
    if w is None:
        return "-"
    return "<= 720 s: the <= 900 s verdict stands" if w <= 720 else (
        "720-900 s: rerun alone after P5" if w <= 900 else "OVER 900 s: rerun alone after P5")


def smoke_load(h):
    st = en = None
    p = os.path.join(sm, "ENV.txt")
    if os.path.exists(p):
        for ln in open(p):
            m = re.match(r"\S+ %s start load (.+)$" % h, ln.strip())
            if m:
                st = m.group(1)
            m = re.match(r"\S+ %s done rc=\S+ wall \S+ s load (.+)$" % h, ln.strip())
            if m:
                en = m.group(1)
    return st, en


print("PE1 ball wall on the box (router bde9bc4, PCBR_PAIR_ESC=ball, env -i + 4 thread vars = 1, --time-limit 0, no "
      "--threads, one board at a time); S0 fc51a6a, classgap_boards_off. Box: AMD EPYC 7K62, 92 CPUs of cgroup quota.")
print("Rule (coordinator 11-15): every board <= 720 s (0.8 x 900) -> the <= 900 s verdict stands on these runs; "
      "720-900 s or over -> rerun alone in the next real idle gap, after P5.")
print()
for h in ("H37", "H38", "H40"):
    print("%s (B's PC under load %.1f s; reference %s)" % (h, PC[h], REF[h]))
    for lab, d, sampled in (("beside, 5 s load samples", o, True), ("smoke, load at start / end", sm, False)):
        res, prof = lines(os.path.join(d, "pe1", h + "_pe1.txt"))
        if not res:
            print("   %-27s no run" % lab)
            continue
        sec = re.search(r"seconds=([0-9.]+)", res)
        w = float(sec.group(1)) if sec else None
        got = " ".join(x for x in res.split() if x.split("=")[0] in ("pairs", "routed", "clean", "vias"))
        rc = open(os.path.join(d, "pe1", h + "_pe1.exit")).read().strip() if os.path.exists(os.path.join(d, "pe1", h + "_pe1.exit")) else "?"
        if sampled:
            L, drv, other = [], [], 0
            lp = os.path.join(d, "load_%s.txt" % h)
            for ln in (open(lp) if os.path.exists(lp) else []):
                f = ln.split()
                try:
                    L.append(float(f[1])); other = max(other, int(f[4])); drv.append(int(f[8]))
                except (IndexError, ValueError):
                    pass
            ld = ("load1 n=%d min %.2f mean %.2f max %.2f of 92; run_set drivers %d-%d; other heavy processes max %d"
                  % (len(L), min(L), sum(L) / len(L), max(L), min(drv), max(drv), other)) if L else "no samples"
        else:
            st, en = smoke_load(h)
            ld = "loadavg 1/5/15 at start %s, at end %s" % (st, en)
        print("   %-27s seconds=%s rc=%s -> %s; numbers %s reference" % (lab, "-" if w is None else "%.1f" % w, rc, band(w),
                                                                    "equal to" if got == REF[h] else "DIFFER from"))
        print("   %-27s %s" % ("", prof))
        print("   %-27s %s" % ("", ld))
