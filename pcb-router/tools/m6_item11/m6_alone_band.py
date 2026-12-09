"""M6 item 11 revision 3 step 1, ALONE: the read-out paired with step 0 (design\\ITEM11_NEXT_FABLE.md step 1, judge
a87e0e7; spec results\\M6\\ITEM11_STEP1_SPEC.md). Lines as written there before any run (CONSTANTS.md rows 41-42).

  venv python m6_alone_band.py [--root R\\alone] [--s0 R\\s0] [--json R\\alone\\alone_band.json]

Cells: arm (S, F) x board x seed (0..3) x group (the 15 real groups; H22 mem03_ca has no member). Run dirs
<root>\\<H>_s<k>_<group>_<arm> (m6_alonejob.ps1). Per cell, beside step 0's value for the same (board, seed, group)
(R\\s0\\<H>_s<k>, the whole stage):
- open members, complete (no member open), eval-clean (GROUPSTAGE clean: no bad entry after S4, no member open),
  T (our longest routed member before S4, mm), nets under the hard minimum (tune_report shortfall > 0.001 mm);
- S3: work-seconds, attempts and iterations summed over the run's levels (s3_<k>.routes STAT), batched (max),
  switched_at (max; "-" when no level prints it), backstop (max);
- guards: STAT backstop 0; batched 0 and no switched_at above 0; 0 `pcbr check` violations on member copper
  (check stage, own_row.json); PCBR_ROLES=interim, PCBR_LONGPORT=1, PCBR_BIG=0 and PCBR_GROUPS_ONLY=<group> in the
  job's environment (seed_arm.json); board_s3.pcbr and pre_s3.routes byte-equal to step 0's same board and seed;
  groups_first.json groups_only.group = the cell's group; the S3 limit = 240 x members / all members (arm S) or 240
  (arm F), to 0.001 s. A cell that fails a guard is printed with the failed guard and counts as not complete in the
  line (it enters no line).
Live cells: every cell except H20 mem00_lane and H07 mem05_ca (a member with no solo plan; made and printed, in no
line). Line, both arms: complete live cells >= 75 % of the board's live cells (H20 6 of 8, H21 9 of 12, H22 9 of 12,
H07 15 of 20). Outcome per board: stays (arm S reaches the line), time-bound (arm S misses, arm F reaches it), folds
(neither). Go: all four stay. Kill: all four fold. Between: otherwise. H21 and H07 are read under interim roles (the
HT-35 gate did not pass; coordinator's ruling 11-15, design\\ITEM11_DECISION.md at judge cb5d7f9). Per board, the S3 need = the sum over its groups of arm F's median work-seconds over the seeds (the
read-out's number for a time-bound board; printed for every board).
"""
import argparse
import glob
import hashlib
import json
import math
import os
import statistics

R = r"C:\Users\notin\pcb-route-data\runs\m6"
BOARDS = ["H20", "H21", "H22", "H07"]
SEEDS = [0, 1, 2, 3]
DEAD = {("H20", "mem00_lane"), ("H07", "mem05_ca")}
LINE = 0.75
STEP0_COMPLETE = {"H20": 1, "H21": 6, "H22": 2, "H07": 2}


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else None


def stat(p):
    out = {}
    for ln in open(p, encoding="ascii", errors="replace"):
        if ln.startswith("STAT "):
            t = ln.split()
            if len(t) >= 3:
                out[t[1]] = t[2]
    return out


def s3_stats(d):
    fs = sorted(p for p in glob.glob(os.path.join(d, "s3_*.routes")) if not os.path.basename(p).startswith("s3_p"))
    st = [stat(p) for p in fs]

    def num(k, f=float):
        return [f(s[k]) for s in st if k in s]
    sw = num("switched_at", int)
    return {"levels": len(st), "work_s": round(sum(num("seconds_work")), 3), "attempts": sum(num("attempts", int)),
            "iterations": sum(num("iterations", int)), "batched": max(num("batched", int) or [0]),
            "switched_at": max(sw) if sw else None, "backstop": max(num("backstop", int) or [0])}


def group_recs(d):
    p = os.path.join(d, "groups_first.json")
    if not os.path.exists(p):
        return None, None
    gf = json.load(open(p, encoding="utf-8"))
    return gf, {g["group"]: g for g in gf.get("groups", [])}


def cell_of(rec):
    sh = [v for v in (rec.get("short_mm") or {}).values() if v > 1e-3]
    return {"open": len(rec["open"]), "open_nets": rec["open"], "complete": not rec["open"], "clean": bool(rec["clean"]),
            "T_mm": rec["T_routed_mm"], "short_n": len(sh)}


def read_run(d, gid, want_t, s0d):
    """One run dir's cell values and guards, or None when it has no result for the group."""
    gf, gr = group_recs(d)
    if gf is None or gid not in gr:
        return None
    c = cell_of(gr[gid])
    c["s3"] = s3_stats(d)
    sa = json.load(open(os.path.join(d, "seed_arm.json"), encoding="utf-8-sig"))
    env = sa.get("env", {})
    own_p = os.path.join(d, "own_row.json")
    own = json.load(open(own_p, encoding="utf-8")) if os.path.exists(own_p) else {}
    viol = (own.get("pcbr_check") or {}).get("member_total")
    ov_p = os.path.join(d, "overlap.txt")
    ovl = open(ov_p, encoding="utf-8-sig").read().strip().splitlines() if os.path.exists(ov_p) else []
    c["overlap"] = next((x for x in reversed(ovl) if x.startswith(("ALONE", "OVERLAP"))), "watcher not ended" if ovl else None)
    c["memory"] = next((x for x in reversed(ovl) if x.startswith("MEMORY")), None)
    sm = sa.get("start_memory") or {}
    c["start_free_gb"], c["start_headroom_gb"] = sm.get("free_gb"), sm.get("commit_headroom_gb")
    c["started_below_8gb"] = sm.get("free_gb") is not None and sm["free_gb"] < 8.0
    g = {"backstop0": c["s3"]["backstop"] == 0,
         "m2_off": c["s3"]["batched"] == 0 and not (c["s3"]["switched_at"] or 0) > 0,
         "check0": viol == 0,
         "env": env.get("PCBR_ROLES") == "interim" and env.get("PCBR_LONGPORT") == "1" and env.get("PCBR_BIG") == "0"
         and env.get("PCBR_GROUPS_ONLY") == gid and not env.get("PCBR_NECK_FIXED"),
         "s3_board_same": sha(os.path.join(d, "board_s3.pcbr")) == sha(os.path.join(s0d, "board_s3.pcbr")),
         "pre_same": sha(os.path.join(d, "pre_s3.routes")) == sha(os.path.join(s0d, "pre_s3.routes")),
         "only_group": (gf.get("groups_only") or {}).get("group") == gid,
         "s3_limit": abs(float(gf.get("s3_time", 0)) - want_t) <= 0.0015}
    c["guards_failed"] = [k for k, v in g.items() if not v]
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join(R, "alone"))
    ap.add_argument("--s0", default=os.path.join(R, "s0"))
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    cells, boards = [], {}
    labels = {}
    orr = os.path.join(a.root, "overlap_reruns.json")
    if os.path.exists(orr):
        for x in json.load(open(orr, encoding="utf-8")).get("labelled", []):
            labels[os.path.normcase(x["out"])] = x["label"]
    print("NOTE free >= 4 GB, lowered from 8 GB for this block; approved by the director 11-15 ~22:25 (commit headroom >= 6 GB; "
          "stop rule: free < 2 GB or headroom < 3 GB starts no new job). Cells started below 8 GB free are marked.")
    for h in BOARDS:
        gids = []
        for s in SEEDS:
            s0d = os.path.join(a.s0, "%s_s%d" % (h, s))
            gf0, g0 = group_recs(s0d)
            if gf0 is None:
                print("MISSING step 0 %s" % s0d)
                continue
            n_all = gf0["members"]
            s0s3 = s3_stats(s0d)
            for gid, rec0 in g0.items():
                if rec0["members"] == 0:
                    continue
                if gid not in gids:
                    gids.append(gid)
                for arm in ("S", "F"):
                    d = os.path.join(a.root, "%s_s%d_%s_%s" % (h, s, gid, arm))
                    c = {"arm": arm, "board": h, "seed": s, "group": gid, "live": (h, gid) not in DEAD, "run": d,
                         "step0": dict(cell_of(rec0), s3_stage=s0s3)}
                    want_t = 240.0 * rec0["members"] / n_all if arm == "S" else 240.0
                    r1 = read_run(d, gid, want_t, s0d)
                    if r1 is None:
                        c["missing"] = True
                        cells.append(c)
                        print("MISSING %s" % d)
                        continue
                    c.update(r1)
                    c["overlap_label"] = labels.get(os.path.normcase(d))
                    # the overlap rerun rule (spec, coordinator 11-15 ~22:52): both runs reported; if they differ, the
                    # rerun's row is the one read
                    r2 = read_run(d + "_r2", gid, want_t, s0d) if os.path.isdir(d + "_r2") else None
                    if r2 is not None:
                        keys = ("open_nets", "complete", "clean", "T_mm", "short_n")
                        c["r2"] = {k: r2[k] for k in keys + ("s3", "guards_failed", "overlap")}
                        c["r1"] = {k: r1[k] for k in keys + ("s3", "guards_failed", "overlap")}
                        c["r2_differs"] = any(r1[k] != r2[k] for k in keys) or r1["s3"] != r2["s3"]
                        if c["r2_differs"]:
                            c.update(r2)
                            c["read_from"] = "r2"
                    c["counts_complete"] = c["complete"] and not c["guards_failed"]
                    cells.append(c)
                    ov = c["overlap"]
                    print("%s %s s%d %-11s live=%d open=%d complete=%d clean=%d T=%.3f short=%d | s3 work=%.1f att=%d it=%d batched=%d "
                          "switched_at=%s backstop=%d | step0 open=%d complete=%d clean=%d T=%.3f short=%d | guards_failed=%s overlap=%s "
                          "start_free=%sGB%s" % (
                              arm, h, s, gid, c["live"], c["open"], c["complete"], c["clean"], c["T_mm"], c["short_n"], c["s3"]["work_s"],
                              c["s3"]["attempts"], c["s3"]["iterations"], c["s3"]["batched"], c["s3"]["switched_at"], c["s3"]["backstop"],
                              c["step0"]["open"], c["step0"]["complete"], c["step0"]["clean"], c["step0"]["T_mm"], c["step0"]["short_n"],
                              c["guards_failed"] or "none", ov, c["start_free_gb"], " (started below 8 GB free)" if c["started_below_8gb"] else ""))
                    if c.get("overlap_label"):
                        print("   label: %s" % c["overlap_label"])
                    if "r2" in c:
                        print("   rerun r2: differs=%s read=%s | r1 open=%s T=%.3f short=%d work=%.1f | r2 open=%s T=%.3f short=%d work=%.1f" % (
                            c["r2_differs"], c.get("read_from", "r1 (equal)"), c["r1"]["open_nets"], c["r1"]["T_mm"], c["r1"]["short_n"],
                            c["r1"]["s3"]["work_s"], c["r2"]["open_nets"], c["r2"]["T_mm"], c["r2"]["short_n"], c["r2"]["s3"]["work_s"]))
        bc = [c for c in cells if c["board"] == h]
        live = [c for c in bc if c["live"] and c["arm"] == "S"]
        need = math.ceil(LINE * len(live) - 1e-9)
        b = {"groups": gids, "live_cells": len(live), "line": need,
             "step0_complete_live": sum(1 for c in live if c["step0"]["complete"]), "step0_clean_live": sum(1 for c in live if c["step0"]["clean"]),
             "step0_complete_all": sum(1 for c in bc if c["arm"] == "S" and c["step0"]["complete"]),
             "step0_clean_all": sum(1 for c in bc if c["arm"] == "S" and c["step0"]["clean"]), "step0_complete_quoted": STEP0_COMPLETE.get(h)}
        for arm in ("S", "F"):
            ac = [c for c in bc if c["arm"] == arm and c["live"]]
            b["complete_" + arm] = sum(1 for c in ac if c.get("counts_complete"))
            b["clean_" + arm] = sum(1 for c in ac if c.get("clean") and not c.get("guards_failed"))
            b["missing_" + arm] = sum(1 for c in ac if c.get("missing"))
            b["guard_fail_" + arm] = sum(1 for c in ac if c.get("guards_failed"))
            b["reaches_" + arm] = b["complete_" + arm] >= need
        b["outcome"] = "stays" if b["reaches_S"] else ("time-bound" if b["reaches_F"] else "folds")
        if b["missing_S"] or b["missing_F"]:
            b["outcome"] = "not read (%d + %d cells missing)" % (b["missing_S"], b["missing_F"])
        if h in ("H21", "H07"):
            b["outcome"] += " (interim roles: the HT-35 gate did not pass, ruling 11-15)"
        fw = {}
        for gid in gids:
            v = [c["s3"]["work_s"] for c in bc if c["arm"] == "F" and c["group"] == gid and not c.get("missing")]
            fw[gid] = statistics.median(v) if v else None
        b["armF_median_work_s"] = fw
        b["s3_need_s"] = round(sum(v for v in fw.values() if v is not None), 1)
        boards[h] = b
        print("BOARD %s %s" % (h, json.dumps(b)))
    oc = [boards[h]["outcome"].split(" ")[0] for h in BOARDS if h in boards]
    verdict = "go" if oc and all(o == "stays" for o in oc) else ("kill" if oc and all(o == "folds" for o in oc) else "between")
    if any(o == "not" for o in oc) or len(oc) < len(BOARDS):
        verdict = "not read (cells missing)"
    tot = {"verdict": verdict, "complete_S": sum(b["complete_S"] for b in boards.values()), "complete_F": sum(b["complete_F"] for b in boards.values()),
           "clean_S": sum(b["clean_S"] for b in boards.values()), "clean_F": sum(b["clean_F"] for b in boards.values()),
           "step0_complete_all": sum(b["step0_complete_all"] for b in boards.values()), "step0_clean_all": sum(b["step0_clean_all"] for b in boards.values()),
           "step0_quoted": "complete 11, eval-clean 3",
           "started_below_8gb": sum(1 for c in cells if c.get("started_below_8gb")),
           "overlap_cells": sum(1 for c in cells if (c.get("overlap") or "").startswith("OVERLAP")),
           "quiet_rule": "free >= 4 GB, lowered from 8 GB for this block; approved by the director 11-15 ~22:25"}
    print("TOTAL %s" % json.dumps(tot))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"boards": boards, "total": tot, "cells": cells}, f, indent=1)
    return 0


if __name__ == "__main__":
    main()
