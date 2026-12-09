"""Per-board table of a pcbr pair arm (coordinator 11-15, item 12): clean pairs (M), free and K1 / K2 / K3 clean of
their count (B's census.json, as esc_kinds.py), vias, WL (mm, sum of track lengths), escapes made / array ends (PE1's
STATs), the walls (seconds= of the RESULT line), and, when given, two count files per board: <H>_<tag>.check (pcbr
check output: VIOL lines) and <H>_<tag>.vc (via_contract.py output: violations). Last line: T1's read (ITEM12_DECISION.md
step 2), the array-end pairs (K1 + K2 + K3) clean on the boards other than H38, and K1 alone.
  python arm_table.py <dir> <tag> [boards]
"""
import json
import math
import os
import re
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


d, tag = sys.argv[1], sys.argv[2]
boards = sys.argv[3].split(",") if len(sys.argv) > 3 else ["H37", "H38", "H39", "H40", "H41", "H42", "H43"]
cls = {}
for r in json.load(open(CEN)):
    cls[(r["board"], r["pname"])] = "free" if r["hesc"] <= 0 else kind_of(r)
hdr = "| board | M | free | K1 | K2 | K3 | vias | WL mm | esc made / ends | pcbr check VIOL | via_contract violations | wall s (under load) |"
print(hdr)
print("|" + "---|" * (hdr.count("|") - 1))
tot = defaultdict(float)
t1 = defaultdict(int)  # T1's read (ITEM12_DECISION.md step 2): the boards other than H38
for h in boards:
    txt = os.path.join(d, "%s_%s.txt" % (h, tag))
    rts = os.path.join(d, "%s_%s.routes" % (h, tag))
    if not os.path.exists(txt):
        print("| %s | missing |" % h)
        continue
    c = defaultdict(int)
    for ln in open(txt, encoding="utf-8"):
        t = ln.split()
        if not t or t[0] != "PAIR":
            continue
        kv = dict(x.split("=", 1) for x in t[5:] if "=" in x)
        if kv.get("status") == "nothing":
            continue
        g = cls.get((h, pcbr_io.dec(t[3])), "free")
        ok = kv.get("status") == "clean" and kv.get("open", "0") == "0"
        c["M"] += ok
        c["n"] += 1
        c[g] += 1
        c[g + "c"] += ok
    nv, wl, st = 0, 0.0, {}
    for ln in open(rts, encoding="utf-8"):
        t = ln.split()
        if not t:
            continue
        if t[0] == "V":
            nv += 1
        elif t[0] == "T":
            wl += math.dist((int(t[6]), int(t[7])), (int(t[8]), int(t[9])))
        elif t[0] == "STAT" and len(t) >= 3:
            st[t[1]] = t[2]
    out = open(os.path.join(d, "%s_%s.out" % (h, tag)), encoding="utf-8").read()
    m = re.search(r"seconds=(\S+)", out)
    wall = float(m.group(1)) if m else float("nan")

    def cnt(ext, pat):
        p = os.path.join(d, "%s_%s.%s" % (h, tag, ext))
        if not os.path.exists(p):
            return "-"
        s = open(p, encoding="utf-8", errors="replace").read()
        if pat == "VIOL":
            return str(sum(1 for ln in s.splitlines() if ln.startswith("VIOL ")))
        m2 = re.search(r"violations (\d+)", s)
        return m2.group(1) if m2 else "?"

    esc = "%s / %s" % (st.get("pair_esc_made", "-"), st.get("pair_esc_ends", "-"))
    print("| %s | %d / %d | %d / %d | %d / %d | %d / %d | %d / %d | %d | %.1f | %s | %s | %s | %.0f |" % (
        h, c["M"], c["n"], c["freec"], c["free"], c["K1c"], c["K1"], c["K2c"], c["K2"], c["K3c"], c["K3"], nv, wl / 1e6, esc,
        cnt("check", "VIOL"), cnt("vc", "vc"), wall))
    for k in ("M", "n", "freec", "free", "K1c", "K1", "K2c", "K2", "K3c", "K3"):
        tot[k] += c[k]
        if h != "H38":
            t1[k] += c[k]
    tot["nv"] += nv
    tot["wl"] += wl
print("| all | %d / %d | %d / %d | %d / %d | %d / %d | %d / %d | %d | %.1f | | | | |" % (
    tot["M"], tot["n"], tot["freec"], tot["free"], tot["K1c"], tot["K1"], tot["K2c"], tot["K2"], tot["K3c"], tot["K3"], tot["nv"], tot["wl"] / 1e6))
print("T1 read, boards other than H38: array-end pairs clean %d / %d, K1 %d / %d" % (
    t1["K1c"] + t1["K2c"] + t1["K3c"], t1["K1"] + t1["K2"] + t1["K3"], t1["K1c"], t1["K1"]))
