"""Pair-escape read-out (CROSS_PAIR_ESC_A_on_B.md 3.3): M = clean pairs (status clean and open = 0) of an arm, beside
the 312 formerly free pairs and the 164 pairs on kept human escapes by kind K1 / K2 / K3. Kinds and the free / escape
split come from B's census.json (the bridge set, rev_pair_esc_b), report side only, classified as kinds.py does.
  python esc_kinds.py <dir> <tag> [boards=H37,...,H43] [--list K2]
Per board and in total: M, free clean, K1 / K2 / K3 clean and coupled (routed, no A*, no fallback), H38 apart.
--list <kind>: also print the pairs of that kind that are not clean (board, name, status, cfail).
"""
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402

CEN = r"C:\Users\notin\pcb-route-data\runs\rev_pair_esc_b\census.json"
FITS = {("H38", "IC1"), ("H38", "IC5")}


def kind_of(r):
    k = "K1"
    for e in r["ends"]:
        d = min(e["depth_p"], e["depth_n"])
        x = "K1" if d == 0 else ("K2" if (r["board"], e["fp"]) in FITS else "K3")
        k = max(k, x)
    return k


def pair_rows(path):
    out = {}
    for ln in open(path, encoding="utf-8"):
        t = ln.split()
        if t and t[0] == "PAIR":
            kv = dict(x.split("=", 1) for x in t[5:] if "=" in x)
            out[pcbr_io.dec(t[3])] = kv
    return out


args = [a for a in sys.argv[1:]]
lst = None
if "--list" in args:
    i = args.index("--list")
    lst = args[i + 1]
    del args[i:i + 2]
if "--fail" in args:
    args.remove("--fail")
d, tag = args[0], args[1]
boards = args[2].split(",") if len(args) > 2 else ["H37", "H38", "H39", "H40", "H41", "H42", "H43"]
cls = {}
for r in json.load(open(CEN)):
    cls[(r["board"], r["pname"])] = "free" if r["hesc"] <= 0 else kind_of(r)
tot = {"six": defaultdict(int), "H38": defaultdict(int), "all": defaultdict(int)}
listed = []
fmt = "M %d / %d | free %d / %d | K1 clean %d coupled %d / %d | K2 clean %d coupled %d / %d | K3 clean %d coupled %d / %d | escape pairs clean %d / %d"


def line(c):
    return fmt % (c["M"], c["pairs"], c["free clean"], c["free"], c["K1 clean"], c["K1 coupled"], c["K1"], c["K2 clean"], c["K2 coupled"], c["K2"],
                  c["K3 clean"], c["K3 coupled"], c["K3"], c["K1 clean"] + c["K2 clean"] + c["K3 clean"], c["K1"] + c["K2"] + c["K3"])


for h in boards:
    p = os.path.join(d, "%s_%s.txt" % (h, tag))
    if not os.path.exists(p):
        print(h, "missing")
        continue
    c = defaultdict(int)
    miss = 0
    for name, kv in pair_rows(p).items():
        if kv.get("status") == "nothing":
            continue
        g = cls.get((h, name))
        if g is None:
            miss += 1
            g = "free"
        clean = kv.get("status") == "clean" and kv.get("open", "0") == "0"
        coupled = kv.get("routed") == "1" and kv.get("astar") == "0" and kv.get("fallbacks") == "0"
        c["M"] += clean
        c["pairs"] += 1
        c[g] += 1
        c[g + " clean"] += clean
        c[g + " coupled"] += coupled
        if lst == g and not clean:
            listed.append("%s %s %s cfail=%s coupled=%d" % (h, name, kv.get("status"), kv.get("cfail"), coupled))
    for k, v in c.items():
        tot["all"][k] += v
        tot["H38" if h == "H38" else "six"][k] += v
    print("%s: %s%s" % (h, line(c), " | %d names not in census" % miss if miss else ""))
for k in ("six", "H38", "all"):
    print("%-4s: %s" % (k, line(tot[k])))
for x in listed:
    print("  " + x)


def fail_kind(kv):
    """Why a pair is not clean (coordinator 11-15: budget, no-path, pop, emit; PE1's esc:<reason>)."""
    st, cf = kv.get("status", ""), kv.get("cfail", "-")
    if kv.get("routed") == "1":
        if st.startswith("dirty"):
            parts = st.split(":")
            out = [p[:-1] for p in parts[1:] if p.endswith("1")]
            if any(p.startswith("gap") and p != "gap0" for p in parts[1:]):
                out = [o for o in out if o != "gap"] + ["gap"]
            return "+".join("budget" if o == "unc" else o for o in out) or "open"
        return "open"
    if cf.startswith("esc:"):
        return cf
    for k, name in (("pops", "pop"), ("emit", "emit"), ("no-path", "no-path"), ("no-port", "no-port"), ("topology", "topology")):
        if k in cf or k in st:
            return name
    return "unrouted:" + (cf if cf != "-" else st)


if "--fail" in sys.argv:
    # per kind: the failure classes of the pairs that are not clean (routed dirty: budget = uncoupled over its
    # limit, skew, gap; unrouted: the coupled search's reason)
    byk = defaultdict(lambda: defaultdict(int))
    for h in boards:
        p = os.path.join(d, "%s_%s.txt" % (h, tag))
        if not os.path.exists(p):
            continue
        for name, kv in pair_rows(p).items():
            if kv.get("status") == "nothing" or (kv.get("status") == "clean" and kv.get("open", "0") == "0"):
                continue
            g = cls.get((h, name), "free")
            byk[g][fail_kind(kv)] += 1
            # the coupled search's own reason for routed pairs made by a fallback
            if kv.get("routed") == "1" and (kv.get("fallbacks", "0") != "0" or kv.get("astar", "0") != "0"):
                cf = kv.get("cfail", "-")
                why = cf if cf.startswith("esc:") else next((n for k, n in (("pops", "pop"), ("emit", "emit"), ("no-path", "no-path"), ("no-port", "no-port")) if k in cf), cf)
                byk[g]["(fallback; coupled " + why + ")"] += 1
    for g in ("free", "K1", "K2", "K3"):
        print("%s not clean: %s" % (g, ", ".join("%s %d" % (k, v) for k, v in sorted(byk[g].items(), key=lambda x: -x[1]))))
