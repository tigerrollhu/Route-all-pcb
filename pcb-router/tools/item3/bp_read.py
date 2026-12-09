"""T-BP1 read-out (BUSPLAN's look 1; design\\ITEM3_HARD_FABLE.md §4; CONSTANTS row 43). Frozen before the first row;
not run in phase A.

  venv python -I bp_read.py --runs <dir with H20, H21, H22, H07 planner run dirs> --tbp0 <TBP0.json> [--look 1|2]
        [--out <dir>]

Per board <runs>\\<H> (a bus_plan.py out dir started by bp_job.ps1): its EXIT.txt (bp_job.ps1: rc, timeout) and
bus_plan.json / bus_check.json (the kept round, K1-K5 with the S3 set-up lines). Row kind, from the exit status and the
log of the process that ended the run, never set by hand: "result"; "own failure: crash or error" (rc != 0, or a file
the read needs is missing: a missing measure); "own failure: bench timeout" (EXIT.txt timeout 1, 30 min); a result
whose S1 pass or S3 call ended on its wall backstop is kind 4, "backstop", scored like any result and marked. An own
failure counts as not fully planned and as no gain (lost on both counts); it is never dropped or rerun for counting.
Counts (boards): B = fully planned (every real group valid), N = at least one more valid group than T-BP0's V0.
Look 1 (v2): Kill N = 0 (read first); Go B >= 2; else band. Look 2, the rerun after one fix (v1 counts): Go B >= 3;
Kill N <= 1; else band (the switch stays an off-by-default arm). Reported, not judged: G of 15 beside arm F's 6 (every
seed) and 11 (any seed) and arm S's 4; how many of the four never-complete groups are valid; need against have per
array pair; via objects; the family count (3: LANES, ESC_MEMBERS, BUSPLAN).
Label on every row: "plan test: members only, own escapes; pairs absent; interim layer roles; S0 762180c; no routing".
"""
import argparse
import json
import os
import sys

BOARDS = ["H20", "H21", "H22", "H07"]
LABEL = "plan test: members only, own escapes; pairs absent; interim layer roles; S0 762180c; no routing"


def exit_rec(d):
    p = os.path.join(d, "EXIT.txt")
    if not os.path.exists(p):
        return None
    t = open(p, encoding="utf-8-sig").read().split()
    kv = {t[i]: t[i + 1] for i in range(0, len(t) - 1, 2)}
    return kv


def backstop(d, summ):
    """a wall backstop in any S1 pass (escape report ARRAY wall_stop=1) or in the S3 set-up call (STAT backstop 1)"""
    hit = []
    for r in summ.get("rounds", []):
        rep = os.path.join(d, "r%d" % r["round"], "s1", "escape_report.txt")
        if os.path.exists(rep) and "wall_stop=1" in open(rep, encoding="ascii", errors="replace").read():
            hit.append("S1 r%d" % r["round"])
    s3 = os.path.join(d, "s3", "s3_1.routes")
    if os.path.exists(s3):
        for ln in open(s3, encoding="ascii", errors="replace"):
            t = ln.split()
            if len(t) >= 3 and t[0] == "STAT" and t[1] == "backstop" and t[2] not in ("0", "0.0"):
                hit.append("S3")
    return hit


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--tbp0", required=True)
    ap.add_argument("--look", type=int, default=1, choices=(1, 2))
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    t0 = json.load(open(a.tbp0, encoding="utf-8"))
    never = set(t0["stop_line"]["groups_complete_no_cell"])
    rows = []
    for h in BOARDS:
        d = os.path.join(a.runs, h)
        ex = exit_rec(d)
        row = {"board": h, "dir": d, "V0": t0["boards"][h]["V0"], "label": LABEL}
        js, bc = os.path.join(d, "bus_plan.json"), os.path.join(d, "bus_check.json")
        if ex is None or not os.path.exists(js) or not os.path.exists(bc):
            row.update(kind="own failure: crash or error (missing %s)" % ("EXIT.txt" if ex is None else "bus_plan.json / bus_check.json"),
                       fully_planned=False, gain=False, valid_groups=0)
            rows.append(row)
            continue
        summ = json.load(open(js, encoding="utf-8"))
        res = json.load(open(bc, encoding="utf-8"))
        if ex.get("timeout") == "1":
            kind = "own failure: bench timeout"
        elif ex.get("rc") != "0" or summ.get("rc") != 0 or not res.get("setup_read"):
            kind = "own failure: crash or error (rc %s%s)" % (ex.get("rc"), "" if res.get("setup_read") else ", no set-up lines")
        else:
            bs = backstop(d, summ)
            kind = "backstop (kind 4: %s)" % ", ".join(bs) if bs else "result"
        own = kind.startswith("own failure")
        vg = 0 if own else res["board"]["valid_groups"]
        row.update(kind=kind, valid_groups=vg, groups=res["board"]["groups"], k3=res["board"]["k3"],
                   fully_planned=(not own) and res["board"]["fully_planned"], gain=(not own) and vg >= row["V0"] + 1,
                   kept_round=summ.get("kept_round"), rounds=len(summ.get("rounds", [])),
                   pairs=summ["rounds"][summ["kept_round"] - 1]["pairs"] if summ.get("kept_round") else [],
                   via_objects=summ["rounds"][summ["kept_round"] - 1].get("via_objects") if summ.get("kept_round") else None,
                   groups_valid=[g["id"] for g in res["groups"] if g["valid"] and not own],
                   never_valid=["%s %s" % (h, g["id"]) for g in res["groups"] if g["valid"] and not own
                                and "%s %s" % (h, g["id"]) in never])
        rows.append(row)
    B = sum(1 for r in rows if r["fully_planned"])
    N = sum(1 for r in rows if r["gain"])
    G = sum(r["valid_groups"] for r in rows)
    if a.look == 1:
        verdict = "KILL" if N == 0 else ("GO" if B >= 2 else "BAND")
        lines = "look 1 (v2): Kill N = 0 (read first); Go B >= 2; else band"
    else:
        verdict = "KILL" if N <= 1 else ("GO" if B >= 3 else "BAND")
        lines = "look 2 (v1 counts): Kill N <= 1 (read first); Go B >= 3; else band"
    out = {"label": LABEL, "look": a.look, "lines": lines, "B": B, "N": N, "G": G, "verdict": verdict, "rows": rows,
           "reported": {"G_of_15": G, "armF_every_seed": 6, "armF_any_seed": 11, "armS_every_seed": 4,
                        "never_complete_valid": sum(len(r.get("never_valid", [])) for r in rows), "family_count": 3}}
    L = ["BUSPLAN look %d read-out (%s)" % (a.look, LABEL), lines, ""]
    L.append("| board | kind | V0 | valid groups | fully planned | gain | K3 | kept round |")
    L.append("|---|---|---|---|---|---|---|---|")
    for r in rows:
        L.append("| %s | %s | %d | %s | %s | %s | %s | %s |" % (r["board"], r["kind"], r["V0"], r.get("valid_groups"),
                                                            r["fully_planned"], r["gain"], r.get("k3"), r.get("kept_round")))
    L.append("")
    L.append("B = %d, N = %d -> %s" % (B, N, verdict))
    L.append("reported, not judged: G = %d of 15 (arm F every seed 6, any seed 11; arm S every seed 4); never-complete groups "
             "valid %d of 4; family count 3 (LANES, ESC_MEMBERS, BUSPLAN)" % (G, out["reported"]["never_complete_valid"]))
    for r in rows:
        for p in r.get("pairs", []):
            L.append("  %s pair %s-%s: need %s, have %s, members %s" % (r["board"], p["a"], p["b"], p["need"], p["have"], p["members"]))
    txt = "\n".join(L) + "\n"
    print(txt)
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "BP_READ_look%d.txt" % a.look), "w", encoding="utf-8") as f:
            f.write(txt)
        with open(os.path.join(a.out, "BP_READ_look%d.json" % a.look), "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1, default=str)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
