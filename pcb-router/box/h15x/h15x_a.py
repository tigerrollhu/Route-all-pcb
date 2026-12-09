"""h15x_a.py (G, 11-16): H15X step A (design/ROLES_HT35_FABLE.md 1.3; director's rulings 11-15 ~22:30, ruling 1: on the
box, reading the gate's files where they lie, after R2's DONE). No run; read-only on the gate's sets.
Label: "merged layer roles, H15 diagnostic; not a gate row" (S5 diagnostic on stored gate files; not a reading of any
arm). Not reported outward; enters no table.

  python3 h15x_a.py --code <HT-35 tag dir> --sets-root <runs/box> --out <dir>

Reads, under <sets-root>/ht35_9c73490_{RM,RMfl,RIfl,RI}/: each set's rows.jsonl and set.json, every board's
pipeline.json, and in boards/H15_olimex-imx8mp-som-rev-b/: pipeline.json, stages.json, row.json, opt.routes,
detail.routes, board.pcbr. Helpers from the tag's box/roles_ht35_ro.py (the gate driver at judge 839caa6, imported,
not edited): board_facts, inner_routable, board_diff_roles_only, norm_routes (route_gate's `same` filter).

  1. H15, the S5 runs (RM, RMfl, RIfl; RI if it has one): r = STAT seconds / --time-limit (backstop is r > 4),
     seconds_work, the six work counters, clock, backstop, fell_back, guard_split_nets, every log line with its t=
     (the phase that took the wall), the S5 command (board file, --time-limit, wall s, rc, RESULT), limits.S5,
     lambda_nm, stages S5 / S3.open; wall per call against the clock's weights (seg 1.02 us, via 1.62 us, A* pop
     2e-8 s: opt/topo.rs, as the Fable quotes them).
  2. RM's and RMfl's detail.routes under the `same` filter (the set dir -> <SET>). Different: stop and report.
  3. Every board of the four sets: r, seconds, seconds_work, backstop of its baseline S5, sorted by r; the boards whose
     arm M router-side board.pcbr routes an inner layer arm I's does not ("opened") apart from the rest; the scope
     count (opened boards with r(M) >= 1.5 x r(I); first runs, else the rerun).
  4. board_diff_roles_only on the two H15 board files that S5 read (RIfl, RMfl).
Decision (the Fable's lines, fixed): STOP (missing input, S3 differs in M's two runs, or the board files differ in more
than roles), SKIP_B (r(RIfl) >= 3.0: not specific to merged; an S5 clock item), else RUN_B.
Out: <out>/A.json, <out>/A.md; last stdout line "H15X_A_DECISION <decision>".
"""
import argparse
import json
import os
import sys

LABEL = "merged layer roles, H15 diagnostic; not a gate row"
LABEL_A = "S5 diagnostic on stored gate files; not a reading of any arm"
SETS = (("RM", "ht35_9c73490_RM"), ("RMfl", "ht35_9c73490_RMfl"), ("RIfl", "ht35_9c73490_RIfl"), ("RI", "ht35_9c73490_RI"))
H15 = "H15_olimex-imx8mp-som-rev-b"
COUNTERS = ("work_seg_checks", "work_via_checks", "work_astar_pops", "work_topo_items", "work_edits", "work_scan_items")
WEIGHT = {"work_seg_checks": 1.02e-6, "work_via_checks": 1.62e-6, "work_astar_pops": 2e-8}
R_SKIP = 3.0
SCOPE = 1.5


def jl(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def rows(d):
    out = {}
    p = os.path.join(d, "rows.jsonl")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    out.setdefault(r["id"], []).append(r)
    return out


def stat_block(p):
    """STAT key -> value (rest of the line) and the log lines in file order."""
    st, logs = {}, []
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for ln in f:
                if ln.startswith("STAT "):
                    t = ln.rstrip("\n").split(" ", 2)
                    k, v = t[1], (t[2] if len(t) > 2 else "")
                    if k.startswith("log"):
                        logs.append("%s %s" % (k, v))
                    else:
                        st[k] = v
    except OSError:
        return None, None
    return st, logs


def fnum(x):
    try:
        return float(str(x).split()[0])
    except (TypeError, ValueError, IndexError):
        return None


def s5_entry(pj, wd):
    """The baseline S5 call in pipeline.json's log: `pcbr opt <board> <wd>/detail.routes <wd>/opt.routes --time-limit x`."""
    hit = None
    bid = os.path.basename(os.path.normpath(wd))
    for e in (pj or {}).get("log") or []:
        c = e.get("cmd") or []
        # the board's own dir (not cand/<gen>, not a repair loop's rep<k>): <..>/boards/<id>/{detail,opt}.routes
        if (len(c) >= 5 and c[1] == "opt" and os.path.basename(c[3]) == "detail.routes" and os.path.basename(c[4]) == "opt.routes"
                and os.path.dirname(c[3]) == os.path.dirname(c[4]) and os.path.basename(os.path.dirname(c[4])) == bid
                and os.path.basename(os.path.dirname(os.path.dirname(c[4]))) == "boards"):
            hit = e
    if not hit:
        return None
    c = hit["cmd"]
    tl = c[c.index("--time-limit") + 1] if "--time-limit" in c else None
    return {"cmd": c, "board_file": c[2], "time_limit": tl, "s": hit.get("s"), "rc": hit.get("rc"),
            "result": hit.get("result"), "stderr_tail": (hit.get("stderr") or "")[-400:]}


def s5_of(set_dir, bid):
    wd = os.path.join(set_dir, "boards", bid)
    pj = jl(os.path.join(wd, "pipeline.json"))
    e = s5_entry(pj, wd)
    st, logs = stat_block(os.path.join(wd, "opt.routes"))
    out = {"wd": wd, "pipeline_json": pj is not None, "s5_cmd": e, "opt_routes": st is not None}
    if e and st is not None:
        tl = fnum(e["time_limit"])
        sec = fnum(st.get("seconds"))
        out.update({"time_limit": tl, "seconds": sec, "seconds_work": fnum(st.get("seconds_work")),
                    "backstop": st.get("backstop"), "r": (sec / tl) if (sec is not None and tl) else None})
    return out, pj, st, logs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", required=True)
    ap.add_argument("--sets-root", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    sys.path.insert(0, os.path.join(a.code, "box"))
    import roles_ht35_ro as ro  # the gate driver's helpers (judge 839caa6, in the tag), not edited
    os.makedirs(a.out, exist_ok=True)
    S = {k: os.path.join(a.sets_root, v) for k, v in SETS}
    res = {"label": LABEL, "label_step": LABEL_A, "sets": S, "roles_ht35_ro": os.path.realpath(ro.__file__)}
    stop = []
    md = ["# H15X step A: %s" % LABEL, "", "(%s; read in place on the box, no run)" % LABEL_A, ""]

    # rows.jsonl and set.json of each set
    res["set_env"], res["h15_rows"] = {}, {}
    for k, d in S.items():
        sj = jl(os.path.join(d, "set.json")) or {}
        res["set_env"][k] = {"env": sj.get("env"), "pcbr": sj.get("pcbr"), "pcbr_sha256": sj.get("pcbr_sha256"),
                             "code": sj.get("code"), "workers": sj.get("workers"), "threads": sj.get("threads")}
        rr = rows(d).get(H15, [])
        res["h15_rows"][k] = [{f: r.get(f) for f in ("error", "crash", "s5_backstop", "s3_backstop", "backstop", "time_s",
                                                       "unconnected", "vias", "wl_mm", "t_det_s", "kept_gen")} for r in rr]
    md += ["## Sets", ""] + ["- %s: %s; env %s; rows for H15: %s" % (k, S[k], json.dumps(res["set_env"][k]["env"]),
                                                                      json.dumps(res["h15_rows"][k])[:600]) for k in S] + [""]

    # 1. H15's S5 runs
    res["h15_s5"] = {}
    md += ["## 1. H15's S5 runs", ""]
    for k in ("RM", "RMfl", "RIfl", "RI"):
        o, pj, st, logs = s5_of(S[k], H15)
        sj = jl(os.path.join(o["wd"], "stages.json"))
        stages = (pj or {}).get("stages") or sj or {}
        stages = stages if isinstance(stages, dict) else {}
        o.update({"limits": (pj or {}).get("limits"), "lambda_nm": (pj or {}).get("lambda_nm"),
                  "stages_S5": stages.get("S5"), "stages_S3_open": (stages.get("S3") or {}).get("open"),
                  "stat": st, "log_lines": logs, "files": sorted(os.listdir(o["wd"])) if os.path.isdir(o["wd"]) else None})
        if st:
            sec = fnum(st.get("seconds"))
            o["counters"] = {c: fnum(st.get(c)) for c in COUNTERS}
            o["charged_s"] = {c: (o["counters"][c] or 0) * w for c, w in WEIGHT.items()}
            o["wall_per_call_us"] = {c: (sec / o["counters"][c] * 1e6) if (sec and o["counters"].get(c)) else None for c in WEIGHT}
        res["h15_s5"][k] = o
        md.append("### %s%s" % (k, "" if o.get("s5_cmd") else " (no S5 call in pipeline.json)"))
        if o.get("s5_cmd"):
            e = o["s5_cmd"]
            md.append("- S5 call: board %s, --time-limit %s, wall %s s, rc %s, %s" % (os.path.basename(e["board_file"]), e["time_limit"],
                                                                                    e["s"], e["rc"], e["result"]))
        md.append("- r = %s (seconds %s / limit %s); seconds_work %s; backstop %s; limits.S5 %s; lambda_nm %s; stages.S5 %s; S3 open %s"
                  % (o.get("r"), o.get("seconds"), o.get("time_limit"), o.get("seconds_work"), o.get("backstop"),
                     (o.get("limits") or {}).get("S5"), o.get("lambda_nm"), json.dumps(o.get("stages_S5")), o.get("stages_S3_open")))
        if st:
            md.append("- STAT: " + ", ".join("%s %s" % (x, st.get(x)) for x in ("clock", "fell_back", "guard_split_nets") + COUNTERS))
            md.append("- charged s (counter x weight): %s; wall per call (us): %s" % (
                json.dumps({c: round(v, 2) for c, v in o["charged_s"].items()}),
                json.dumps({c: (round(v, 3) if v else v) for c, v in o["wall_per_call_us"].items()})))
            md.append("- log lines (wall clock at each phase):")
            md += ["    " + x[:300] for x in logs]
        md.append("")
    if not res["h15_s5"]["RIfl"].get("r"):
        stop.append("RIfl's H15 S5 (call or opt.routes) not found")
    for k in ("RM", "RMfl"):
        if not res["h15_s5"][k].get("r"):
            stop.append("%s's H15 S5 (call or opt.routes) not found" % k)

    # 2. S3 in M's two runs
    pa, pb = (os.path.join(S[k], "boards", H15, "detail.routes") for k in ("RM", "RMfl"))
    same2 = None
    if os.path.exists(pa) and os.path.exists(pb):
        same2 = ro.norm_routes(pa, [(S["RM"], "<SET>")]) == ro.norm_routes(pb, [(S["RMfl"], "<SET>")])
    qa, qb = (os.path.join(S[k], "boards", H15, "opt.routes") for k in ("RM", "RMfl"))
    same2o = (ro.norm_routes(qa, [(S["RM"], "<SET>")]) == ro.norm_routes(qb, [(S["RMfl"], "<SET>")])
              if os.path.exists(qa) and os.path.exists(qb) else None)
    res["m_detail_same"], res["m_opt_same_info"] = same2, same2o
    md += ["## 2. S3 in M's two runs", "", "- RM vs RMfl detail.routes under the `same` filter: %s" % same2,
           "- (information only) RM vs RMfl opt.routes under the same filter: %s" % same2o, ""]
    if same2 is None:
        stop.append("RM or RMfl detail.routes missing")
    elif not same2:
        stop.append("S3 differs between M's two runs (RM vs RMfl detail.routes): S5's input depends on the run")

    # 3. every board
    allb = {}
    for k in S:
        for bid in sorted(os.listdir(os.path.join(S[k], "boards"))) if os.path.isdir(os.path.join(S[k], "boards")) else []:
            o, _, _, _ = s5_of(S[k], bid)
            allb.setdefault(bid, {})[k] = {x: o.get(x) for x in ("r", "seconds", "seconds_work", "time_limit", "backstop")}
    opened, per = {}, []
    for bid, d in sorted(allb.items()):
        fI = ro.board_facts(os.path.join(S["RI"], "boards", bid, "board.pcbr")) or ro.board_facts(os.path.join(S["RIfl"], "boards", bid, "board.pcbr"))
        fM = ro.board_facts(os.path.join(S["RM"], "boards", bid, "board.pcbr")) or ro.board_facts(os.path.join(S["RMfl"], "boards", bid, "board.pcbr"))
        op = sorted(set(ro.inner_routable(fM)) - set(ro.inner_routable(fI))) if (fI and fM) else None
        opened[bid] = op
        rI = d.get("RI", {}).get("r") or d.get("RIfl", {}).get("r")
        rM = d.get("RM", {}).get("r") or d.get("RMfl", {}).get("r")
        srcI = "RI" if d.get("RI", {}).get("r") else ("RIfl" if d.get("RIfl", {}).get("r") else None)
        srcM = "RM" if d.get("RM", {}).get("r") else ("RMfl" if d.get("RMfl", {}).get("r") else None)
        per.append({"id": bid, "opened_layers": op, "r_I": rI, "src_I": srcI, "r_M": rM, "src_M": srcM,
                    "ratio_M_I": (rM / rI) if (rI and rM) else None, "sets": d})
    res["boards"] = per
    op_ids = [p["id"] for p in per if p["opened_layers"]]
    scope = [p["id"] for p in per if p["opened_layers"] and p["ratio_M_I"] is not None and p["ratio_M_I"] >= SCOPE]
    res["opened_boards"], res["scope_ids"] = op_ids, scope
    md += ["## 3. All boards: S5 r = seconds / --time-limit (first run, else rerun)", "",
           "Opened (arm M's board.pcbr routes an inner layer arm I's does not): %d boards; the rest: %d." % (
               len(op_ids), len(per) - len(op_ids)),
           "Scope (reported, not a line): opened boards with r(M) >= %.1f x r(I): %d %s." % (SCOPE, len(scope), scope), ""]
    for title, sel in (("opened", lambda p: bool(p["opened_layers"])), ("not opened", lambda p: not p["opened_layers"])):
        md += ["### %s, sorted by r(M)" % title, "", "| board | opened | r I (src) | r M (src) | M / I | s I | s M | work I | work M | backstop I / M |",
               "|---|---|---|---|---|---|---|---|---|---|"]
        for p in sorted([p for p in per if sel(p)], key=lambda p: -(p["r_M"] or 0)):
            dI = p["sets"].get(p["src_I"] or "RI", {})
            dM = p["sets"].get(p["src_M"] or "RM", {})
            md.append("| %s | %s | %s (%s) | %s (%s) | %s | %s | %s | %s | %s | %s / %s |" % (
                p["id"][:28], p["opened_layers"], "%.3f" % p["r_I"] if p["r_I"] else "-", p["src_I"],
                "%.3f" % p["r_M"] if p["r_M"] else "-", p["src_M"], "%.2f" % p["ratio_M_I"] if p["ratio_M_I"] else "-",
                dI.get("seconds"), dM.get("seconds"), dI.get("seconds_work"), dM.get("seconds_work"), dI.get("backstop"), dM.get("backstop")))
        md.append("")

    # 4. the two H15 board files S5 read
    bI = (res["h15_s5"]["RIfl"].get("s5_cmd") or {}).get("board_file")
    bM = (res["h15_s5"]["RMfl"].get("s5_cmd") or {}).get("board_file")
    diff4 = ro.board_diff_roles_only(bI, bM) if (bI and bM) else "board file of an S5 call not found"
    res["board_files"] = {"RIfl": bI, "RMfl": bM}
    res["board_diff_roles_only"] = diff4
    md += ["## 4. The two H15 board files S5 read", "", "- RIfl %s, RMfl %s" % (bI, bM),
           "- board_diff_roles_only: %s" % ("none (only LAYER role tokens and the merged records differ)" if diff4 is None else diff4), ""]
    if diff4 is not None:
        stop.append("H15 board files differ in more than roles: %s" % diff4)
    for k, b in (("RIfl", bI), ("RMfl", bM)):
        if b and os.path.basename(b) != "board.pcbr":
            md.append("- note: %s's S5 read %s, not board.pcbr" % (k, os.path.basename(b)))

    rI = res["h15_s5"]["RIfl"].get("r")
    if stop:
        dec = "STOP"
    elif rI is not None and rI >= R_SKIP:
        dec = "SKIP_B"
    else:
        dec = "RUN_B"
    res["stop_reasons"], res["decision"] = stop, dec
    res["line"] = "r(RIfl) = %s against %.1f: %s" % (rI, R_SKIP, {"SKIP_B": "3.0 or more: not specific to merged; an S5 clock "
                                                                   "item on its own line; step B not run",
                                                                   "RUN_B": "under 3.0: step B runs", "STOP": "stopped"}[dec])
    md = md[:4] + ["**Decision: %s.** %s%s" % (dec, res["line"], ("; stop: " + "; ".join(stop)) if stop else ""), ""] + md[4:]
    with open(os.path.join(a.out, "A.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(a.out, "A.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:60]))
    print("H15X_A_DECISION " + dec)
    return 0


if __name__ == "__main__":
    sys.exit(main())
