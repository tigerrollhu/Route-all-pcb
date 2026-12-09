"""T-BP0: the BUSPLAN checker on the stored escapes of the four test boards (design\\ITEM3_HARD_FABLE.md 2.4; a control,
not a look: ruling 5). No planner runs. CONSTANTS rows 44, 47, 49.

  venv python -I bp_c0.py --code <frozen router py dir> --out <dir> [--h21 <s3_1.log>] [--h22 <s3_1.log>]

Inputs (read only):
- board: <M6>\\router_dirs\\<H>*\\board.pcbr (S0 762180c); groups: R\\s0\\<H>_s0\\tune_groups.txt (tune_prep --own
  --drop-pairs, members only); stored escapes and their check: <M6>\\rows\\<H>\\escape.routes, escape_check.txt (also the
  K3 reference: compared with themselves);
- solo plans at neck level 2 (K4; the T floor): R\\solo\\H20_n2, R\\solo\\H07_n2 (the SOLO probe), and the two calls this
  step makes for H21, H22 (bp_jobs.py tbp0_s3, the probe's call) given by --h21 / --h22;
- stored opens: step 0 R\\s0\\<H>_s<k>\\groups_first.json members_open (16 runs); arm S / F
  R\\alone\\<H>_s<k>_<group>_<S|F>\\groups_first.json (120 runs; a <run>_r2 copy counts when it exists, the rerun rule of
  tools\\m6_item11\\RUNS.txt); a cell is complete when its read-out of record (R\\alone\\alone_band.json counts_complete)
  says so, and the opens of a cell are its run's members_open; the two readings are compared and printed.
Prints and writes (<out>\\TBP0.txt, TBP0.json): per group the members by class (V valid, M layers differ, X in R,
U an end with no slot, P no solo plan), the T floor, valid or not, V0 per board; the open rate by class over step 0's
16 runs and over arm F's 60 runs; per group the not-valid share with crossings counted inside the group only, beside
its complete cells in arm S and arm F; the stop line (row 49): both (i) at least 20 class-V members and their step-0
open rate >= the other members', and (ii) the median not-valid share of the groups complete in 4 of 4 arm-F seeds >=
that of the groups complete in no cell of either arm. If both hold, T-BP1 is not run and the table goes to a Fable.
Label: "plan test: members only, own escapes; pairs absent; interim layer roles; S0 762180c; no routing; T-BP0 control".
"""
import argparse
import json
import os
import statistics
import sys

M6 = r"C:\Users\notin\pcb-route-data\runs\e1_m6_762180c\e1_m6_762180c\m6"
R = r"C:\Users\notin\pcb-route-data\runs\m6"
BOARDS = ["H20", "H21", "H22", "H07"]
SEEDS = [0, 1, 2, 3]
LABEL = "plan test: members only, own escapes; pairs absent; interim layer roles; S0 762180c; no routing; T-BP0 control"
STOP_MIN_V = 20


def rdir(h):
    return next(os.path.join(M6, "router_dirs", d) for d in os.listdir(os.path.join(M6, "router_dirs")) if d.startswith(h + "_"))


def opens(run_dir):
    p = os.path.join(run_dir, "groups_first.json")
    if not os.path.exists(p):
        return None
    return list(json.load(open(p, encoding="utf-8")).get("members_open", []))


def rate(o, n):
    return None if n == 0 else o / float(n)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--h21", default=r"C:\Users\notin\pcb-route-data\runs\busplan\tbp0\solo\H21_n2\s3_1.log")
    ap.add_argument("--h22", default=r"C:\Users\notin\pcb-route-data\runs\busplan\tbp0\solo\H22_n2\s3_1.log")
    a = ap.parse_args(argv)
    sys.path.insert(0, a.code)
    import bus_check
    setup = {"H20": os.path.join(R, "solo", "H20_n2", "s3_1.log"), "H07": os.path.join(R, "solo", "H07_n2", "s3_1.log"),
             "H21": a.h21, "H22": a.h22}
    band = json.load(open(os.path.join(R, "alone", "alone_band.json"), encoding="utf-8"))
    rec = {(c["arm"], c["board"], c["seed"], c["group"]): c for c in band["cells"]}
    out = {"label": LABEL, "code": a.code, "bus_check": os.path.join(a.code, "bus_check.py"), "boards": {}, "groups": [],
           "inputs": {}}
    L = ["T-BP0 (%s)" % LABEL, "checker %s" % os.path.join(a.code, "bus_check.py"), ""]
    cls_of = {}                                    # (board, net name) -> class
    gtab = []
    controls = []
    for h in BOARDS:
        bd = rdir(h)
        esc = os.path.join(M6, "rows", h, "escape.routes")
        chk = os.path.join(M6, "rows", h, "escape_check.txt")
        grp = os.path.join(R, "s0", "%s_s0" % h, "tune_groups.txt")
        res = bus_check.check_files(os.path.join(bd, "board.pcbr"), grp, esc, esc, setup[h], setup[h], chk, chk, None, "all",
                                    LABEL)
        resg = bus_check.check_files(os.path.join(bd, "board.pcbr"), grp, esc, esc, setup[h], setup[h], chk, chk, None,
                                     "group", LABEL)
        os.makedirs(a.out, exist_ok=True)
        for tag, r in (("", res), ("_group", resg)):
            with open(os.path.join(a.out, "%s_bus_check%s.json" % (h, tag)), "w", encoding="utf-8") as f:
                json.dump(r, f, indent=1, sort_keys=True, default=str)
            with open(os.path.join(a.out, "%s_bus_check%s.txt" % (h, tag)), "w", encoding="utf-8") as f:
                f.write(bus_check.table(r))
        out["inputs"][h] = res["inputs"]
        out["inputs"][h]["setup_read"] = res["setup_read"]
        names = {int(n): m["name"] for n, m in res["members"].items()}
        for n, m in res["members"].items():
            cls_of[(h, m["name"])] = m["class"]
        gshare = {g["id"]: g["not_valid_share"] for g in resg["groups"]}
        v0 = res["board"]["valid_groups"]
        out["boards"][h] = {"V0": v0, "groups": res["board"]["groups"], "k3": res["board"]["k3"],
                            "classes": res["board"]["classes"], "anomalies": res.get("anomalies", {})}
        for g in res["groups"]:
            gid = g["id"]
            cells = {}
            for arm in ("S", "F"):
                n_c = 0
                for s in SEEDS:
                    c = rec.get((arm, h, s, gid))
                    if c and c.get("counts_complete"):
                        n_c += 1
                    run = os.path.join(R, "alone", "%s_s%d_%s_%s" % (h, s, gid, arm))
                    if os.path.isdir(run + "_r2"):
                        run = run + "_r2"
                    op = opens(run)
                    mine = op is not None and len(op) == 0
                    if c is not None and bool(c.get("complete")) != mine:
                        controls.append("cell %s %s s%d %s: members_open empty=%s, read-out complete=%s" % (
                            arm, h, s, gid, mine, c.get("complete")))
                cells[arm] = n_c
            row = {"board": h, "group": gid, "members": g["members"], "classes": g["classes"], "valid": g["valid"],
                   "first_fail": g["first_fail"], "t_floor_mm": None if g["t_floor_nm"] is None else round(g["t_floor_nm"] / 1e6, 3),
                   "not_valid_share_all": g["not_valid_share"], "not_valid_share_group": gshare.get(gid),
                   "complete_S": cells["S"], "complete_F": cells["F"]}
            gtab.append(row)
    out["groups"] = gtab
    # open rates by class: step 0 (16 runs, all members) and arm F (60 runs, each group alone)
    def tally(runs):
        t = {}
        for h, members_names, op in runs:
            ops = set(op)
            for nm in members_names:
                c = cls_of.get((h, nm), "?")
                e = t.setdefault(c, [0, 0])
                e[0] += 1
                e[1] += 1 if nm in ops else 0
        return t
    s0_runs, f_runs, missing = [], [], []
    for h in BOARDS:
        allm = [nm for (hh, nm) in cls_of if hh == h]
        for s in SEEDS:
            op = opens(os.path.join(R, "s0", "%s_s%d" % (h, s)))
            if op is None:
                missing.append("s0 %s s%d" % (h, s))
                continue
            s0_runs.append((h, allm, op))
        for g in [x for x in gtab if x["board"] == h]:
            res_members = json.load(open(os.path.join(a.out, "%s_bus_check.json" % h), encoding="utf-8"))["members"]
            gm = [m["name"] for m in res_members.values() if m["group"] == g["group"]]
            for s in SEEDS:
                run = os.path.join(R, "alone", "%s_s%d_%s_F" % (h, s, g["group"]))
                if os.path.isdir(run + "_r2"):
                    run = run + "_r2"
                op = opens(run)
                if op is None:
                    missing.append("F %s s%d %s" % (h, s, g["group"]))
                    continue
                f_runs.append((h, gm, op))
    t0, tf = tally(s0_runs), tally(f_runs)
    out["open_rates"] = {"step0": {c: {"member_runs": v[0], "opens": v[1], "rate": rate(v[1], v[0])} for c, v in sorted(t0.items())},
                         "armF": {c: {"member_runs": v[0], "opens": v[1], "rate": rate(v[1], v[0])} for c, v in sorted(tf.items())},
                         "runs": {"step0": len(s0_runs), "armF": len(f_runs)}, "missing": missing}
    # stop line (row 49)
    nV = sum(1 for c in cls_of.values() if c == "V")
    v_runs = t0.get("V", [0, 0])
    o_runs = [sum(v[0] for c, v in t0.items() if c != "V"), sum(v[1] for c, v in t0.items() if c != "V")]
    rV, rO = rate(v_runs[1], v_runs[0]), rate(o_runs[1], o_runs[0])
    cond1 = nV >= STOP_MIN_V and rV is not None and rO is not None and rV >= rO
    full = [g for g in gtab if g["complete_F"] == 4]
    never = [g for g in gtab if g["complete_F"] == 0 and g["complete_S"] == 0]
    mf = statistics.median([g["not_valid_share_group"] for g in full]) if full else None
    mn = statistics.median([g["not_valid_share_group"] for g in never]) if never else None
    cond2 = mf is not None and mn is not None and mf >= mn
    fires = cond1 and cond2
    out["stop_line"] = {"class_V_members": nV, "min_V": STOP_MIN_V, "step0_rate_V": rV, "step0_rate_other": rO,
                        "step0_V_member_runs": v_runs[0], "step0_V_opens": v_runs[1], "step0_other_member_runs": o_runs[0],
                        "step0_other_opens": o_runs[1], "cond_i": cond1,
                        "groups_complete_4of4_F": ["%s %s" % (g["board"], g["group"]) for g in full],
                        "groups_complete_no_cell": ["%s %s" % (g["board"], g["group"]) for g in never],
                        "median_share_4of4": mf, "median_share_none": mn, "cond_ii": cond2, "fires": fires,
                        "reading": ("fires: the predicate points the wrong way; T-BP1 is not run, the table goes to a Fable"
                                    if fires else "does not fire: T-BP1 runs (after the read-only kit check, not in phase A)")}
    out["controls"] = controls
    # text
    L.append("| board | group | members | V | M | X | U | P | T floor mm | valid | first failure | not-valid share (all) | not-valid share (in group) | complete S / 4 | complete F / 4 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for g in gtab:
        c = g["classes"]
        L.append("| %s | %s | %d | %d | %d | %d | %d | %d | %s | %s | %s | %.3f | %.3f | %d | %d |" % (
            g["board"], g["group"], g["members"], c["V"], c["M"], c["X"], c["U"], c["P"],
            "-" if g["t_floor_mm"] is None else "%.3f" % g["t_floor_mm"], "yes" if g["valid"] else "no",
            g["first_fail"] or "-", g["not_valid_share_all"], g["not_valid_share_group"], g["complete_S"], g["complete_F"]))
    L.append("")
    L.append("V0 per board: " + ", ".join("%s %d of %d" % (h, out["boards"][h]["V0"], out["boards"][h]["groups"]) for h in BOARDS)
             + "; G0 = %d of %d" % (sum(out["boards"][h]["V0"] for h in BOARDS), len(gtab)))
    L.append("K3 on the stored escapes (compared with themselves): " + ", ".join("%s %s" % (h, out["boards"][h]["k3"]) for h in BOARDS))
    L.append("members by class: " + ", ".join("%s %s" % (h, json.dumps(out["boards"][h]["classes"], sort_keys=True)) for h in BOARDS))
    L.append("")
    for k in ("step0", "armF"):
        L.append("open rate by class, %s (%d runs): %s" % (k, out["open_rates"]["runs"][k], "; ".join(
            "%s %d / %d = %s" % (c, v["opens"], v["member_runs"], "-" if v["rate"] is None else "%.3f" % v["rate"])
            for c, v in out["open_rates"][k].items())))
    if missing:
        L.append("missing runs: %s" % ", ".join(missing))
    L.append("")
    sl = out["stop_line"]
    L.append("STOP LINE (CONSTANTS row 49)")
    L.append("  (i) class-V members %d (needs >= %d); step-0 open rate V %s (%d / %d) vs other %s (%d / %d) -> %s" % (
        nV, STOP_MIN_V, "-" if rV is None else "%.4f" % rV, v_runs[1], v_runs[0], "-" if rO is None else "%.4f" % rO,
        o_runs[1], o_runs[0], cond1))
    L.append("  (ii) groups complete in 4 of 4 arm-F seeds: %s; median not-valid share (in group) %s" % (
        ", ".join(sl["groups_complete_4of4_F"]) or "-", "-" if mf is None else "%.4f" % mf))
    L.append("       groups complete in no cell of either arm: %s; median %s -> %s" % (
        ", ".join(sl["groups_complete_no_cell"]) or "-", "-" if mn is None else "%.4f" % mn, cond2))
    L.append("  -> %s" % sl["reading"])
    if controls:
        L.append("")
        L.append("controls (members_open of the counted run against the read-out of record):")
        L += ["  " + c for c in controls]
    txt = "\n".join(L) + "\n"
    with open(os.path.join(a.out, "TBP0.txt"), "w", encoding="utf-8") as f:
        f.write(txt)
    with open(os.path.join(a.out, "TBP0.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, default=str)
    print(txt)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
