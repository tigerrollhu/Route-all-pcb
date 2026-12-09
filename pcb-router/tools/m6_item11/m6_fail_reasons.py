"""M6 item 11: why each group is not clean, counted per step and arm, from M6's read-out files (steps 0, 1, 2, 4).
One count per (board, seed, group) with at least one member; the first reason that applies:
  open        - a member is open (the group cannot be clean);
  eval        - complete, but eval has a bad entry on its rules (nets under the hard minimum or out of skew);
  kicad_mem   - eval clean, KiCad hits a member net;
  kicad_pairs - eval clean, KiCad hits only nets outside the groups file (the absent DQS / CK pairs): clean on members;
  clean       - clean by KiCad.
Groups without members (H22 mem03_ca) are counted apart.

  venv python m6_fail_reasons.py [--root C:\\Users\\notin\\pcb-route-data\\runs\\m6]
"""
import argparse
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import m6_seed_band as sb  # noqa: E402

KEYS = ("open", "eval", "kicad_mem", "kicad_pairs", "clean")


def reason_seed_band(g):
    """A group record of m6_seed_band.one_run (steps 0-2)."""
    if g["open"]:
        return "open"
    if not g.get("clean_eval"):
        return "eval"
    if g.get("clean_kicad"):
        return "clean"
    return "kicad_mem" if g.get("kicad_hit_members") else "kicad_pairs"


def reason_room(g):
    """A group record of m6_room_band.state (step 4)."""
    if not g["complete"]:
        return "open"
    if not g["eval"]:
        return "eval"
    if g["kicad"]:
        return "clean"
    return "kicad_mem" if g["kicad_hit_members"] else "kicad_pairs"


def count(groups, fn, members_of):
    c, empty = Counter(), 0
    for g in groups:
        if members_of(g) == 0:
            empty += 1
            continue
        c[fn(g)] += 1
    return c, empty


def show(tag, c, empty):
    tot = sum(c.values())
    print("%-28s groups %3d: %s; empty groups %d" % (tag, tot, ", ".join("%s %d" % (k, c.get(k, 0)) for k in KEYS), empty))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=r"C:\Users\notin\pcb-route-data\runs\m6")
    a = ap.parse_args()
    s0 = json.load(open(os.path.join(a.root, "s0", "seed_band.json"), encoding="utf-8"))
    runs0 = [r for r in s0["runs"] if r["run"] != "H07_s0_t480"]
    c, e = count([g for r in runs0 for g in r["groups"]], reason_seed_band, lambda g: g["members"])
    show("step 0 off (16 runs)", c, e)
    # step 1: trim_pair.json keeps no per-group open list; m6_seed_band.one_run on each trim-on run dir
    gs = []
    for h in ("H20", "H21", "H22", "H07"):
        for k in range(4):
            gs += sb.one_run(os.path.join(a.root, "s1", "%s_s%d_trim" % (h, k)), h)["groups"]
    c, e = count(gs, reason_seed_band, lambda g: g["members"])
    show("step 1 trim on (16 runs)", c, e)
    s2 = json.load(open(os.path.join(a.root, "s2", "lanes_band.json"), encoding="utf-8"))
    c, e = count([g for r in s2["runs_on"].values() for g in r["groups"]], reason_seed_band, lambda g: g["members"])
    show("step 2 lanes on (16 runs)", c, e)
    for fn in ("room_band.json", "room_band_h20_h22.json"):
        p = os.path.join(a.root, "s4", fn)
        if os.path.exists(p):
            s4 = json.load(open(p, encoding="utf-8"))
            for arm in ("off", "group", "claim"):
                rr = [v for k, v in s4["runs"].items() if k.endswith("_" + arm)]
                c, e = count([g for v in rr for g in v["best"]["groups"].values()], reason_room, lambda g: g["members"])
                show("step 4 %s best (%d runs, %s)" % (arm, len(rr), fn), c, e)
            break


if __name__ == "__main__":
    main()
