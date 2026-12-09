"""h07_readout.py (coordinator, 11-16): item 11 step 4's H07 addendum, read with M6's frozen read-out code.
Written and committed before it is run (director 11-16 ~08:20: freeze, commit, then run; any later change is its own
commit marked "changed after seeing the results"). Plan: tools\\m6_h07\\READOUT_PLAN.md.

  venv python -I h07_readout.py --out <new dir> [--root C:\\Users\\notin\\pcb-route-data\\runs\\m6\\s4]

It imports m6_room_band from the frozen step-4 tree (runs\\m6\\s4\\code\\tools\\m6_item11), so groups_first and pcbr_io
come from that tree's router\\py, the code the runs used. Nothing under --root is written. It does four things:
  1. Identity: the H20-H22 read (boards H21,H20,H22, as stored) recomputed with the frozen code against the stored
     room_band_h20_h22.json: totals and every LINE equal, or it says where they differ.
  2. Reruns: m6_room_band.state of H07_s1_off against H07_s1_off_r2 and H07_s1_group against H07_s1_group_r2, on r0 and
     on best. Equal or the groups that differ. (Rule of 11-15: both are reported; if they differ, the r2 copy counts.)
  3. Read A (the runs as they stand) and read B (H07_s1_off / H07_s1_group replaced by their _r2 copies), each over
     H20, H21, H22, H07 x seeds 0-3 x off / group / claim: totals, the LINEs of m6_room_band.lines, CLAIM_STAYS.
  4. The verdict on the eval and kicad_members counts only, on the best round as fixed in 79ff223: GO if the GO line
     holds, KILL if the KILL line holds, else BETWEEN; for H20-H22 alone (step 4 as read) and with H07; and per count
     whether H07 moves it. The lines are step 4's in design\\ITEM11_DECISION.md (acceptance rules v1; not v2 section 7).
     The full-KiCad count (kicad) is listed as clean totals only, with no verdict (director's second ruling of 11-16;
     design\\ITEM11_NEXT_FABLE.md:152). The raw LINE output above still holds m6_room_band.lines() for all three counts.
Outputs: <out>\\h07_readout.json and h07_readout.txt.
"""
import argparse
import json
import os
import sys

FROZEN = r"C:\Users\notin\pcb-route-data\runs\m6\s4\code\tools\m6_item11"
sys.path.insert(0, FROZEN)
import m6_room_band as rb  # noqa: E402  (its own path insert brings the frozen router\py)

ARMS = ("off", "group", "claim")
SEEDS = ("0", "1", "2", "3")
SWAP_B = {"H07_s1_off": "H07_s1_off_r2", "H07_s1_group": "H07_s1_group_r2"}


def read(root, boards, swap):
    runs, missing = {}, []
    for h in boards:
        for s in SEEDS:
            for arm in ARMS:
                name = "%s_s%s_%s" % (h, s, arm)
                gd = os.path.join(root, swap.get(name, name))
                try:
                    runs[(h, s, arm)] = {"r0": rb.state(gd, "r0"), "best": rb.state(gd, "best"), "dir": gd}
                except Exception as e:  # noqa: BLE001  (a missing or unfinished run is reported, not skipped silently)
                    missing.append("%s: %s" % (gd, e))
    res = {"boards": list(boards), "missing": missing, "totals": {}, "lines": {}}
    # the same totals / lines / claim_stays as m6_room_band.main
    for arm in ARMS:
        for which in ("r0", "best"):
            t = {c: sum(r[which]["clean_" + c] for (h, s, x), r in runs.items() if x == arm) for c in rb.COUNTS}
            t["under"] = sum(r[which]["under"] for (h, s, x), r in runs.items() if x == arm)
            res["totals"]["%s_%s" % (arm, which)] = t
    for arm in ARMS:
        if arm == "off":
            continue
        for which in ("best", "r0"):
            for c in rb.COUNTS:
                res["lines"]["%s_%s_%s" % (arm, which, c)] = rb.lines(runs, arm, "off", list(boards), list(SEEDS), which, c)
    res["claim_stays"] = {c: res["totals"]["claim_best"][c] > res["totals"]["group_best"][c] for c in rb.COUNTS}
    return runs, res


def verdict(line):
    if line is None:
        return "INCOMPLETE"
    return "GO" if line["go"] else ("KILL" if line["kill"] else "BETWEEN")


READ_COUNTS = ("eval", "kicad_members")  # director 11-16 ~08:3x (second ruling): the full-KiCad count is not read
NOT_READ = "kicad"  # design\ITEM11_NEXT_FABLE.md:152: listed as a number only, no verdict


def verdicts(res):
    """Per arm and read count, on the best round (79ff223: every line is read on the best round)."""
    return {"%s_%s" % (arm, c): verdict(res["lines"].get("%s_best_%s" % (arm, c))) for arm in ("group", "claim") for c in READ_COUNTS}


def state_diff(a, b):
    out = []
    for k in sorted(set(a) | set(b)):
        if k == "groups":
            for g in sorted(set(a["groups"]) | set(b["groups"])):
                if a["groups"].get(g) != b["groups"].get(g):
                    out.append("group %s: %s -> %s" % (g, a["groups"].get(g), b["groups"].get(g)))
        elif a.get(k) != b.get(k):
            out.append("%s: %s -> %s" % (k, a.get(k), b.get(k)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=r"C:\Users\notin\pcb-route-data\runs\m6\s4")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out)  # a new dir only
    lines_txt = []

    def say(s):
        print(s, flush=True)
        lines_txt.append(s)

    rep = {"frozen_code": FROZEN, "root": a.root}
    # 1. identity against the stored H20-H22 read
    _, r3 = read(a.root, ("H21", "H20", "H22"), {})
    stored = json.load(open(os.path.join(a.root, "room_band_h20_h22.json"), encoding="utf-8"))
    d_tot = {k: (stored["totals"].get(k), v) for k, v in r3["totals"].items() if stored["totals"].get(k) != v}
    d_lin = {k: (stored["lines"].get(k), v) for k, v in r3["lines"].items() if stored["lines"].get(k) != v}
    rep["identity_h20_h22"] = {"missing": r3["missing"], "totals_differ": d_tot, "lines_differ": d_lin,
                               "equal": not (r3["missing"] or d_tot or d_lin)}
    say("IDENTITY_H20_H22 %s (missing %d, totals differing %d, lines differing %d)" % (
        "EQUAL" if rep["identity_h20_h22"]["equal"] else "DIFFERS", len(r3["missing"]), len(d_tot), len(d_lin)))
    # 2. the two reruns against their originals
    rep["reruns"] = {}
    for orig, r2 in SWAP_B.items():
        e = {}
        for which in ("r0", "best"):
            try:
                sa = rb.state(os.path.join(a.root, orig), which)
                sb = rb.state(os.path.join(a.root, r2), which)
                e[which] = state_diff(sa, sb)
            except Exception as ex:  # noqa: BLE001
                e[which] = ["error: %r" % (ex,)]
        rep["reruns"][orig] = e
        say("RERUN %s vs %s: r0 %s; best %s" % (orig, r2, "EQUAL" if not e["r0"] else "DIFFERS %s" % e["r0"],
                                               "EQUAL" if not e["best"] else "DIFFERS %s" % e["best"]))
    # 3. reads A and B over the 4 boards
    boards4 = ("H20", "H21", "H22", "H07")
    runs_a, ra = read(a.root, boards4, {})
    runs_b, rbb = read(a.root, boards4, SWAP_B)
    rep["read_a"], rep["read_b"] = ra, rbb
    for tag, r in (("A", ra), ("B", rbb)):
        say("READ %s missing %d: %s" % (tag, len(r["missing"]), r["missing"]))
        say("READ %s totals %s" % (tag, json.dumps(r["totals"], sort_keys=True)))
        for k in sorted(r["lines"]):
            say("READ %s LINE %s %s" % (tag, k, json.dumps(r["lines"][k], sort_keys=True)))
        say("READ %s CLAIM_STAYS %s" % (tag, json.dumps(r["claim_stays"], sort_keys=True)))
    # H07's own rows (best round), as m6_room_band prints them
    for h in ("H07",):
        for arm in ARMS:
            row = []
            for s in SEEDS:
                r = runs_a.get((h, s, arm))
                if r is None:
                    row.append("-")
                    continue
                b = r["best"]
                row.append("s%s r%d eval/kicad/mem %d/%d/%d under %d short %.1f (r0 %d/%d/%d under %d)" % (
                    s, b["round"], b["clean_eval"], b["clean_kicad"], b["clean_kicad_members"], b["under"], b["short_mm"],
                    r["r0"]["clean_eval"], r["r0"]["clean_kicad"], r["r0"]["clean_kicad_members"], r["r0"]["under"]))
            say("ROW A %s %-5s | %s" % (h, arm, " | ".join(row)))
    # 4. verdicts: step 4 as read (H20-H22) against with H07
    v3, va, vb = verdicts(r3), verdicts(ra), verdicts(rbb)
    rep["verdicts"] = {"h20_h22": v3, "with_h07_A": va, "with_h07_B": vb}
    for k in sorted(v3):
        say("VERDICT %s: H20-H22 %s; with H07 A %s, B %s; moved %s" % (
            k, v3[k], va[k], vb[k], "no" if v3[k] == va[k] == vb[k] else "yes (A %s, B %s)" % (va[k], vb[k])))
    # the full-KiCad count: clean totals only, no verdict (ITEM11_NEXT_FABLE.md:152)
    kc = {tag: {key: r["totals"][key][NOT_READ] for key in sorted(r["totals"]) if key.endswith("_best")}
          for tag, r in (("h20_h22", r3), ("with_h07_A", ra), ("with_h07_B", rbb))}
    rep["kicad_full_count_not_read"] = kc
    say("KICAD_FULL_COUNT (clean totals on the best round; not read, ITEM11_NEXT_FABLE.md:152): %s" % json.dumps(kc, sort_keys=True))
    say("CLAIM_STAYS on the read counts: A %s; B %s" % (
        json.dumps({c: ra["claim_stays"][c] for c in READ_COUNTS}, sort_keys=True),
        json.dumps({c: rbb["claim_stays"][c] for c in READ_COUNTS}, sort_keys=True)))
    with open(os.path.join(a.out, "h07_readout.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1, sort_keys=True)
    with open(os.path.join(a.out, "h07_readout.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines_txt) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
