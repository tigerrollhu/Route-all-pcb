"""X1 alone test (REVIEW_PAIR_ESC_B.md section 5): every K2 pair that the X1 arm leaves not clean is routed alone
(PCBR_PAIR_ONLY = its exact P name) with the same exe, PCBR_PAIR_ESC=ball and the empty routes file; one process at a
time at below-normal priority. Line: at least 60 % couple alone => order and capacity (PE5 trigger); failing alone on
unc or skew => budget.
  python x1_alone.py <x1 dir> <tag> <exe> <empty.routes> [kind=K2]
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402

# X1A_BOARDS: another board set's boards\ dir (the new S0 set, coordinator 11-15); X1A_MODE: the PCBR_PAIR_ESC value
# (`x1` with a build that has PE1, where `ball` is PE1)
HT = os.environ.get("X1A_BOARDS", r"C:\Users\notin\pcb-route-data\runs\pcbr_ht\boards")
MODE = os.environ.get("X1A_MODE", "ball")
CEN = r"C:\Users\notin\pcb-route-data\runs\rev_pair_esc_b\census.json"
FITS = {("H38", "IC1"), ("H38", "IC5")}
d, tag, exe, empty = sys.argv[1:5]
want = sys.argv[5] if len(sys.argv) > 5 else "K2"


def kind_of(r):
    k = "K1"
    for e in r["ends"]:
        dd = min(e["depth_p"], e["depth_n"])
        x = "K1" if dd == 0 else ("K2" if (r["board"], e["fp"]) in FITS else "K3")
        k = max(k, x)
    return k


def rows(path):
    out = {}
    for ln in open(path, encoding="utf-8"):
        t = ln.split()
        if t and t[0] == "PAIR":
            out[pcbr_io.dec(t[3])] = dict(x.split("=", 1) for x in t[5:] if "=" in x)
    return out


targets = [(r["board"], r["pname"]) for r in json.load(open(CEN)) if r["hesc"] > 0 and kind_of(r) == want]
tmp = os.path.join(d, "alone_tmp")
os.makedirs(tmp, exist_ok=True)
lines = []
tot = {"failing": 0, "coupled_alone": 0, "clean_alone": 0}
full = {}
for h, name in targets:
    if h not in full:
        full[h] = rows(os.path.join(d, "%s_%s.txt" % (h, tag)))
    kv = full[h].get(name)
    if kv is None or (kv.get("status") == "clean" and kv.get("open", "0") == "0"):
        continue
    bd = os.path.join(HT, [x for x in os.listdir(HT) if x.startswith(h + "_")][0])
    # one report and routes file per pair run, nothing deleted (coordinator 11-15: delete nothing)
    stem = os.path.join(tmp, "%s_%s_%d" % (tag, h, tot["failing"]))
    rep = stem + ".txt"
    if os.path.exists(rep):
        sys.exit("x1_alone: %s exists; use another tag or dir" % rep)
    env = dict(os.environ, PCBR_PAIR_ONLY="=" + name, PCBR_PAIR_ESC=MODE, OMP_NUM_THREADS="1")
    subprocess.run([exe, "pair", os.path.join(bd, "board.pcbr"), empty, stem + ".routes", "--report", rep, "--time-limit", "300"],
                   capture_output=True, text=True, env=env, creationflags=0x00004000)
    a = rows(rep).get(name, {}) if os.path.exists(rep) else {}
    cpl = a.get("routed") == "1" and a.get("astar") == "0" and a.get("fallbacks") == "0"
    cln = a.get("status") == "clean" and a.get("open", "0") == "0"
    tot["failing"] += 1
    tot["coupled_alone"] += cpl
    tot["clean_alone"] += cln
    lines.append("%s %-34s full: %-26s cfail=%-24s | alone: %-26s coupled=%d cfail=%s" % (
        h, name[-34:], kv.get("status"), kv.get("cfail"), a.get("status", "-"), cpl, a.get("cfail")))
lines.append("TOTAL %s" % " ".join("%s %d" % x for x in tot.items()))
open(os.path.join(d, "alone_%s_%s.txt" % (want, tag)), "w", encoding="utf-8").write("\n".join(lines) + "\n")
print("\n".join(lines))
