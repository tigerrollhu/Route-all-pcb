"""MERGED.md P6, via half (agent V): router/py/via_lns.py as written, on L0 NEW's stored copper, then S5, then the
judge's sign-off and verdict (bench.evaluate_row, read as tools/l0_table.py reads it). Owner: V.

Fully automatic, interim layer roles: the inputs are our own result (NEW's boards/<id>/board.pcbr and opt.routes);
the move never reads a human file or number.

  python p6_via.py list <runs> --sets OLD NEW NEWN --code <code> --out <dir>
      Verdicts per arm from tools/l0_table.py (same directory; bench.evaluate_row of the run's code package <code>).
      Writes <dir>/via_fail_ids.txt (NEW's rows with criterion 3 failed on the via count, no crash / backstop row: the
      only thing the move gets from the judge), <dir>/P6_VIA_LIST.json (per-board verdicts of the three arms, the c3 /
      (a) / (b) leak sets OLD -> NEW and OLD -> NEW-N) and prints the counts.

  python p6_via.py run <new_set> <out> --ids <ids.txt> --code <code> --pcbr <pcbr> [--workers 12] [--threads 4]
                   [--budget 60] [--s5 60] [--env K=V ...] [--timeout 2400]
      One `one` subprocess per board, W at a time (POSIX: each worker its own KiCad lock and KiCad config dir, as
      box/run_set.py). Resumable: <out>/done.jsonl. Rows: <out>/<arm>/rows.jsonl for arm in id / ctrl / move, each a
      set directory in L0's layout (boards/<id>/ work dir, judge/<id>/ judge dir), so l0_table.rows() reads it.

  python p6_via.py one <new_set> <out> <id> ...  (one board; run calls it)
      Router side, <out>/move/<id>/ (only copies of NEW's board.pcbr and opt.routes are there):
        input check: opt.routes' SOURCE = FNV-1a 64 of NEW's board.pcbr (or board_v.pcbr); via caps; RULE human_*;
          ARC / VFLASH / LOPEN records (via_lns writes T / V / OPEN only when it keeps a move);
        board_free.pcbr = p6_open.free_board(board.pcbr): vcap -1 on every net, no RULE human_*;
        move: via_lns.lns(..., threads, env, budget_s) with its defaults (RMAX 30, TL_ALONE 2, TL_NB 6, MARGINS),
          every router call through ingest.check_router_call;
        S5 after the move: pcbr opt board_free.pcbr lns.routes move.routes --time-limit S5 (work-s), PCBR_LAMBDA_NM
          50 mm (the pipeline's leak-free S5 environment); control: the same S5 on NEW's opt.routes (ctrl.routes).
          When the move kept nothing, lns.routes is a copy of the input and the move arm is the control arm.
      Judge side, per arm (id = NEW's opt.routes as stored; ctrl; move): <out>/<arm>/boards/<id>/ gets NEW's
        board.pcbr and bare.* and the routes; <out>/<arm>/judge/<id>/ a copy of NEW's judge dir (without fab_floor/,
        judge_x/); signoff.signoff, then bench.augment (judge extras, fab floor), as the pipeline and run_set do.

  python p6_via.py report <runs> --sets OLD NEW NEWN --p6 <out> --code <code> --list <dir> --md <file> [--json <file>]
                   [--mode via|open]
      via: P6's outcome lines by F (MERGED.md 2.2: open, our errors, band tau 5 % of NEW's WL (tau0 15 % for a complete
      zero-via result), vias, WL), the code's cost at 50 mm (pipeline._score, leak-free), and the win-back on c3 / (a) /
      (b) against L0 NEW with the leak sets.
      open: boards complete after p6_open's move by our own number (its p6.json: S5 0 open, pcbr check clean), the
      pooled rate with the first run's 3 of 21 (as written, and one row per board), and the win-back on c1 / c3 / (a) /
      (b) the same way.

  --mode open on run / one (the open half's repeat, P6 outcome "3 to 6"): the router side is p6_open.move_board as
  written (its board_free.pcbr, per OPEN net: alone, blockers, rip up to 30, re-route 20 work-s, kept if the open count
  drops and the check is clean, 3 passes, closing S5 60 work-s); the control is the same S5 on the input alone. The list
  is list/open_1_5_ids.txt: NEW rows with 1-5 open connections (KiCad's unconnected count on our output).
"""
import argparse
import collections
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ARMS = ("id", "ctrl", "move")
TAU, TAU0, LAM_MM = 0.05, 0.15, 50.0
L0_ARMS = ("OLD", "NEW", "NEW-N")
NEW_BOARD_FILES = ("board.pcbr", "bare.kicad_pcb", "bare.kicad_pro", "bare.kicad_prl", "bare.kicad_dru", "bare_stats.json")
LABEL = "fully automatic, interim layer roles"
# P6 open half, first run (results\P6_OPEN.md, router b6c1768, stored copper of pw679_2327794p): 3 of these 21 complete
FIRST21 = "0121 0217 0219 0228 0270 0325 0440 0496 0513 0558 0559 0583 0587 0588 0601 0623 0639 0645 0662 0667 0669".split()
FIRST_COMPLETE = ("0219", "0559", "0587")


def setup_code(code):
    for sub in (("harness",), ("router", "py")):
        p = os.path.join(code, *sub)
        if p not in sys.path:
            sys.path.insert(0, p)
    if HERE not in sys.path:
        sys.path.append(HERE)


def fnv64(path):
    h = 0xcbf29ce484222325
    with open(path, "rb") as f:
        for b in f.read():
            h = ((h ^ b) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return "%016x" % h


def read_ids(path):
    with open(path, encoding="utf-8") as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]


def read_jsonl(path):
    out = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    out.append(json.loads(ln))
    return out


# ------------------------------------------------------------------------------------------------ list

def _verdicts(l0, r):
    e = (r or {}).get("_e") or {}
    return {"row": bool(r), "crash": bool(r and r.get("crash")), "backstop": l0.bs_stages(r),
            "c1": l0.crit(r, "c1"), "c2": l0.crit(r, "c2"), "c3": l0.crit(r, "c3"), "c5": l0.crit(r, "c5"),
            "c3_vias": bool(e.get("c3_vias")), "c3_wl": bool(e.get("c3_wl")), "a": l0.ok(r), "b": l0.beats(r),
            "vias": (r or {}).get("vias"), "vias_ref": e.get("vias_ref"), "wl": e.get("wl"), "wl_ref_ll": e.get("wl_ref_ll"),
            "unconnected": e.get("unconnected"), "excess": e.get("excess")}


def load_l0(runs, sets, code):
    setup_code(code)
    import bench
    import l0_table
    l0_table.BENCH = bench
    return l0_table, {k: l0_table.rows(os.path.join(runs, s)) for k, s in zip(L0_ARMS, sets)}


def cmd_list(a):
    l0, R = load_l0(a.runs, a.sets, a.code)
    ids = sorted(set().union(*[set(v) for v in R.values()]))
    per = {i: {k: _verdicts(l0, R[k].get(i)) for k in L0_ARMS} for i in ids}
    N = {i: per[i]["NEW"] for i in ids}
    excluded = sorted(i for i in ids if not N[i]["row"] or N[i]["crash"] or N[i]["backstop"])
    via_fail = sorted(i for i in ids if i not in excluded and not N[i]["c3_vias"])
    wl_only = sorted(i for i in ids if i not in excluded and N[i]["c3_vias"] and not N[i]["c3_wl"])
    # the open half's repeat (P6, outcome "3 to 6"): NEW's boards with 1-5 open connections, our own number (KiCad's
    # unconnected count on our output, criterion 1's number)
    open15 = sorted(i for i in ids if i not in excluded and N[i]["unconnected"] is not None and 1 <= N[i]["unconnected"] <= 5)
    sets = {}
    for crit_ in ("c1", "c3", "a", "b"):
        for arm in ("NEW", "NEW-N"):
            sets["%s leak OLD->%s" % (crit_, arm)] = sorted(i for i in ids if per[i]["OLD"][crit_] and not per[i][arm][crit_])
    counts = {k: {c: sum(per[i][k][c] for i in ids) for c in ("c1", "c2", "c3", "c5", "a", "b")} for k in L0_ARMS}

    def cause(v):   # criterion 3's part that fails in an arm's row (vias first, as bench.census_cause)
        return "c3 pass" if v["c3"] else ("vias" if not v["c3_vias"] else "WL only")
    breakdown = {}
    for name, members in sets.items():
        if name.startswith("c1"):
            continue
        arm = name.split("->")[1]
        breakdown[name] = dict(collections.Counter(cause(per[i][arm]) for i in members))
    # the move's own list: how far over the human's via count (vias - human vias), and its c1 / c2 state in NEW
    over = collections.Counter()
    for i in via_fail:
        d = (N[i]["vias"] or 0) - (N[i]["vias_ref"] or 0)
        over["1" if d == 1 else "2" if d == 2 else "3-5" if d <= 5 else "6-10" if d <= 10 else ">10"] += 1
    vf_state = dict(collections.Counter("c1 %s, c2 %s, c3_wl %s" % ("y" if N[i]["c1"] else "n", "y" if N[i]["c2"] else "n",
                                                                     "y" if N[i]["c3_wl"] else "n") for i in via_fail))
    res = {"label": LABEL, "provenance": {"runs": a.runs, "sets": dict(zip(L0_ARMS, a.sets)), "code": a.code,
                                          "verdicts": "tools/l0_table.py rows() / crit() / ok() / beats() (bench.evaluate_row)"},
           "boards": len(ids), "counts": counts, "excluded_from_move (no row / crash / backstop in NEW)": excluded,
           "via_fail": via_fail, "c3_fail_wl_only": wl_only, "sets": sets,
           "via_fail_in_sets": {k: sorted(set(v) & set(via_fail)) for k, v in sets.items()},
           "leak_sets_by_c3_cause_in_the_losing_arm": breakdown, "via_fail_vias_over_human": dict(over),
           "via_fail_state_in_NEW": vf_state,
           "open_1_5": open15, "open_1_5_in_first_run_21": sorted(i for i in open15 if i[:4] in FIRST21),
           "open_1_5_in_sets": {k: sorted(set(v) & set(open15)) for k, v in sets.items()}, "per_board": per}
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "via_fail_ids.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(i + "\n" for i in via_fail))
    with open(os.path.join(a.out, "open_1_5_ids.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(i + "\n" for i in open15))
    with open(os.path.join(a.out, "P6_VIA_LIST.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({"boards": len(ids), "counts": counts, "excluded": len(excluded), "via_fail": len(via_fail),
                      "c3_fail_wl_only": len(wl_only), "sets": {k: len(v) for k, v in sets.items()},
                      "via_fail_in_sets": {k: len(v) for k, v in res["via_fail_in_sets"].items()},
                      "leak_sets_by_c3_cause_in_the_losing_arm": breakdown, "via_fail_vias_over_human": dict(over),
                      "via_fail_state_in_NEW": vf_state, "open_1_5": len(open15),
                      "open_1_5_in_first_run_21": len(res["open_1_5_in_first_run_21"]),
                      "open_1_5_in_sets": {k: len(v) for k, v in res["open_1_5_in_sets"].items()}}, indent=1))
    return 0


# ------------------------------------------------------------------------------------------------ one board

def scrub_env(env):
    """Leak-free process environment: no human-reference switch, no judge variable (ingest.JUDGE_ENV / WORDS)."""
    import ingest
    for k in list(env):
        ku = k.upper()
        if ku in ("PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN") or ku in ingest.JUDGE_ENV or any(w in ku for w in ingest.JUDGE_ENV_WORDS):
            del env[k]
    return env


def input_check(src):
    """Our own input: SOURCE of opt.routes against the board files, via caps, human rules, record kinds."""
    rp, bp, bv = (os.path.join(src, n) for n in ("opt.routes", "board.pcbr", "board_v.pcbr"))
    ck = {"source": None, "board_hash": fnv64(bp), "board_v_hash": fnv64(bv) if os.path.exists(bv) else None}
    kinds = collections.Counter()
    with open(rp, encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split()
            if not t:
                continue
            if t[0] == "SOURCE" and len(t) > 1:
                ck["source"] = t[1]
            if t[0] in ("T", "V", "OPEN", "ARC", "VFLASH", "LOPEN"):
                kinds[t[0]] += 1
    ck["records"] = dict(kinds)
    ck["source_matches"] = ("board.pcbr" if ck["source"] == ck["board_hash"] else
                            "board_v.pcbr" if ck["board_v_hash"] and ck["source"] == ck["board_v_hash"] else None)
    caps, net0, rules = collections.Counter(), None, 0
    with open(bp, encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split()
            if t and t[0] == "NET" and len(t) >= 6:
                if t[1] == "0":
                    net0 = t[4]
                else:
                    caps[t[4]] += 1
            elif t and t[0] == "RULE" and len(t) >= 2 and t[1].startswith("human"):
                rules += 1
    ck["vcap_counts_nets_1_up"] = dict(caps)
    ck["vcap_not_minus1"] = sum(v for k, v in caps.items() if k != "-1")
    ck["net0_vcap"] = net0
    ck["rule_human_lines"] = rules
    return ck


def _opt(pcbr, board, rin, rout, tl, env):
    import via_lns
    t0 = time.time()
    rc, out, _ = via_lns._run([pcbr, "opt", board, rin, rout, "--time-limit", "%.1f" % tl], env, tl * 4 + 60)
    ok = rc in (0, 1) and os.path.exists(rout)
    st = {}
    if ok:
        import planar_bus
        st = planar_bus.read_routes(rout)[4]
    else:
        shutil.copyfile(rin, rout)
    res = None
    for ln in (out or "").splitlines():
        if ln.startswith("RESULT"):
            res = ln
    return {"rc": rc, "ok": ok, "s": round(time.time() - t0, 2), "work_s": float(st.get("seconds_work", 0) or 0),
            "backstop": 1 if (float(st.get("backstop", 0) or 0) >= 1 or rc == -9) else 0, "result": res}


def move_side(src, mwd, pcbr, threads, budget, s5, extra_env):
    """Router side. Sees copies of our board.pcbr and opt.routes only."""
    import ingest
    import p6_open
    import via_lns
    if os.path.isdir(mwd):
        shutil.rmtree(mwd)
    os.makedirs(mwd)
    p = lambda n: os.path.join(mwd, n)  # noqa: E731
    ck = input_check(src)
    if ck["source_matches"] is None:
        return {"check": ck, "skip": "opt.routes SOURCE matches neither board.pcbr nor board_v.pcbr"}
    shutil.copyfile(os.path.join(src, "opt.routes"), p("in.routes"))
    shutil.copyfile(os.path.join(src, "board.pcbr"), p("board_new.pcbr"))
    free = p6_open.free_board(p("board_new.pcbr"), p("board_free.pcbr"))
    env = scrub_env(dict(os.environ))
    env.update({"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})
    env.update(extra_env)
    env = scrub_env(env)
    run0 = via_lns._run

    def guarded(cmd, e, timeout):
        ingest.check_router_call(cmd[1:], e if e is not None else os.environ)
        return run0(cmd, e, timeout)
    via_lns._run = guarded
    try:
        t0 = time.time()
        info = via_lns.lns(mwd, p("board_free.pcbr"), p("in.routes"), p("lns.routes"), pcbr, threads, env, budget_s=budget)
        t_move = time.time() - t0
        env5 = dict(env, PCBR_LAMBDA_NM="%.0f" % (LAM_MM * 1e6))
        ctrl = _opt(pcbr, p("board_free.pcbr"), p("in.routes"), p("ctrl.routes"), s5, env5)
        if info.get("kept"):
            mv = _opt(pcbr, p("board_free.pcbr"), p("lns.routes"), p("move.routes"), s5, env5)
            same = False
        else:
            shutil.copyfile(p("ctrl.routes"), p("move.routes"))
            mv, same = dict(ctrl), True
    finally:
        via_lns._run = run0
    return {"check": ck, "free": free, "lns": info, "t_move_s": round(t_move, 2), "s5_ctrl": ctrl, "s5_move": mv,
            "move_is_ctrl": same, "budget_s": budget, "s5_work_s": s5, "threads": threads,
            "env_extra": extra_env, "via_lns": {"RMAX": via_lns.RMAX, "TL_ALONE": via_lns.TL_ALONE, "TL_NB": via_lns.TL_NB,
                                                "MARGINS": list(via_lns.MARGINS)}}


def open_side(src, mwd, pcbr, threads, s5, extra_env):
    """Router side of the open half's repeat: p6_open.move_board as written (its own board_free.pcbr, the move per
    OPEN net, its closing S5 of TL_S5 work-s -> final.routes), and the control S5 on the input alone (same board, same
    environment as move_board's S5). Sees copies of our board.pcbr and opt.routes only."""
    import ingest
    import p6_open
    import via_lns
    if os.path.isdir(mwd):
        shutil.rmtree(mwd)
    os.makedirs(mwd)
    p = lambda n: os.path.join(mwd, n)  # noqa: E731
    ck = input_check(src)
    if ck["source_matches"] is None:
        return {"check": ck, "skip": "opt.routes SOURCE matches neither board.pcbr nor board_v.pcbr"}
    shutil.copyfile(os.path.join(src, "opt.routes"), p("in.routes"))
    shutil.copyfile(os.path.join(src, "board.pcbr"), p("board_new.pcbr"))
    env = scrub_env(dict(os.environ))
    env.update({"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})
    env.update(extra_env)
    env = scrub_env(env)
    run0, run1 = via_lns._run, p6_open._run

    def guarded(cmd, e, timeout):
        ingest.check_router_call(cmd[1:], e if e is not None else os.environ)
        return run0(cmd, e, timeout)
    via_lns._run = p6_open._run = guarded
    try:
        t0 = time.time()
        info = p6_open.move_board(mwd, p("board_new.pcbr"), p("in.routes"), pcbr, threads, env)
        t_move = time.time() - t0
        shutil.copyfile(p("final.routes"), p("move.routes"))
        ctrl = _opt(pcbr, p("board_free.pcbr"), p("in.routes"), p("ctrl.routes"), s5, env)
    finally:
        via_lns._run, p6_open._run = run0, run1
    st = planar_bus_stats(p("move.routes"))
    return {"check": ck, "p6_open": info, "t_move_s": round(t_move, 2), "s5_ctrl": ctrl,
            "s5_move": {"s": 0.0, "backstop": 1 if float(st.get("backstop", 0) or 0) >= 1 else 0, "in_move": True},
            "move_is_ctrl": False, "s5_work_s": s5, "threads": threads, "env_extra": extra_env,
            "p6_open_constants": {"RMAX": p6_open.RMAX, "TL_ALONE": p6_open.TL_ALONE, "TL_NB": p6_open.TL_NB,
                                  "TL_S5": p6_open.TL_S5, "PASSES": p6_open.PASSES}}


def planar_bus_stats(path):
    import planar_bus
    return planar_bus.read_routes(path)[4]


def judge_side(new_set, bid, arm_root, routes, extra_s, s5_bs, new_row, info):
    """Judge side of one arm: sign-off and augment in L0's layout under arm_root."""
    import bench
    import plat
    import signoff
    wd = os.path.join(arm_root, "boards", bid)
    jd = os.path.join(arm_root, "judge", bid)
    for d in (wd, jd):
        if os.path.isdir(d):
            shutil.rmtree(d)
    os.makedirs(wd)
    src = os.path.join(new_set, "boards", bid)
    for n in NEW_BOARD_FILES:
        if os.path.exists(os.path.join(src, n)):
            shutil.copy2(os.path.join(src, n), os.path.join(wd, n))
    shutil.copytree(os.path.join(new_set, "judge", bid), jd, ignore=shutil.ignore_patterns("fab_floor", "judge_x"))
    shutil.copyfile(routes, os.path.join(wd, "opt.routes"))
    orig = plat.map_path(new_row["orig"])
    fr = plat.data("runs", "fr_pcbworld", bid)
    ref_from = fr if os.path.exists(os.path.join(fr, "ref_stats.json")) else None
    t_new = float(new_row.get("time_s") or 0.0)
    with bench._kicad_lock():
        row = signoff.signoff(wd, orig, os.path.join(wd, "opt.routes"), ref_cache=os.path.join(jd, "ref"), ref_from=ref_from,
                              time_s=t_new + extra_s, out=None, judge_dir=jd)
    row["id"] = bid
    row["orig"] = new_row["orig"]
    row["human_ref"] = False
    for k in ("tier", "split", "layers"):
        if k not in row and k in new_row:
            row[k] = new_row[k]
    row["s3_backstop"] = 1 if new_row.get("s3_backstop") else 0
    row["s5_backstop"] = 1 if (new_row.get("s5_backstop") or s5_bs) else 0
    row["backstop"] = sorted(set(new_row.get("backstop") or []) | ({"S5"} if s5_bs else set()))
    row["p6_via"] = info
    bench.augment(row, wd)
    e = bench.evaluate_row(row, human=bench.human_stats(wd) or {})
    with open(os.path.join(wd, "row.json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    return row, e


def cmd_one(a):
    setup_code(a.code)
    scrub_env(os.environ)
    import bench
    bid = a.id
    out = os.path.abspath(a.out)
    extra = dict(x.split("=", 1) for x in a.env)
    t0 = time.time()
    res = {"id": bid, "label": LABEL}
    src = os.path.join(a.new_set, "boards", bid)
    res["mode"] = a.mode
    if a.mode == "open":
        mv = open_side(src, os.path.join(out, "move", bid), os.path.abspath(a.pcbr), a.threads, a.s5, extra)
    else:
        mv = move_side(src, os.path.join(out, "move", bid), os.path.abspath(a.pcbr), a.threads, a.budget, a.s5, extra)
    res["router_side"] = mv
    # judge side (NEW's row is read only here, after the move)
    new_row = bench.read_json(os.path.join(src, "row.json"))
    rows = {}
    if new_row is None:
        res["error"] = "no NEW row.json"
    elif "skip" not in mv:
        m = os.path.join(out, "move", bid)
        lns = mv.get("lns") or {}
        po = mv.get("p6_open") or {}
        for arm, routes, extra_s, bs in (
                ("id", os.path.join(m, "in.routes"), 0.0, 0),
                ("ctrl", os.path.join(m, "ctrl.routes"), mv["s5_ctrl"]["s"], mv["s5_ctrl"]["backstop"]),
                ("move", os.path.join(m, "move.routes"), mv["t_move_s"] + mv["s5_move"]["s"], mv["s5_move"]["backstop"])):
            info = {"arm": arm, "mode": a.mode, "move_is_ctrl": mv["move_is_ctrl"], "check": mv["check"],
                    "s5": mv["s5_ctrl"] if arm == "ctrl" else (mv["s5_move"] if arm == "move" else None)}
            if a.mode == "open":
                info.update({k: po.get(k) for k in ("open_in", "open_in_s5", "viol_in", "kept", "open_moved", "open_final",
                                                     "viol_final", "vias_final", "complete", "work_s")})
            else:
                info.update({"kept_nets": lns.get("kept"), "tried": len(lns.get("tried") or []), "vias_in": lns.get("vias_in"),
                             "vias_lns": lns.get("vias_out"), "viol_in": lns.get("viol_in"), "viol_lns": lns.get("viol_out")})
            try:
                row, e = judge_side(a.new_set, bid, os.path.join(out, arm), routes, extra_s, bs, new_row, info)
                rows[arm] = row
                res[arm] = {k: e.get(k) for k in ("c1", "c2", "c3", "c3_vias", "c3_wl", "all4", "excess", "unconnected")}
                res[arm].update({"vias": row.get("vias"), "wl": e.get("wl")})
            except Exception as ex:  # noqa: BLE001
                res.setdefault("judge_errors", {})[arm] = repr(ex)[:600]
    res["seconds"] = round(time.time() - t0, 1)
    os.makedirs(os.path.join(out, "one"), exist_ok=True)
    with open(os.path.join(out, "one", bid + ".json"), "w", encoding="utf-8") as f:
        json.dump({"res": res, "rows": rows}, f)
    print(json.dumps({"id": bid, "arms": {k: res.get(k) for k in ARMS}, "seconds": res["seconds"], "error": res.get("error"),
                      "judge_errors": res.get("judge_errors"), "skip": mv.get("skip")}), flush=True)
    return 0


# ------------------------------------------------------------------------------------------------ run (fan-out)

def cmd_run(a):
    setup_code(a.code)
    import plat
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    ids = read_ids(a.ids)
    done_p = os.path.join(out, "done.jsonl")
    done = {r["id"] for r in read_jsonl(done_p)}
    todo = [i for i in ids if i not in done]
    with open(os.path.join(out, "RUN.json"), "w", encoding="utf-8") as f:
        json.dump({"argv": sys.argv, "new_set": a.new_set, "ids": a.ids, "n": len(ids), "todo": len(todo), "code": a.code,
                   "pcbr": a.pcbr, "pcbr_fnv": fnv64(a.pcbr), "mode": a.mode, "workers": a.workers, "threads": a.threads, "budget": a.budget,
                   "s5": a.s5, "env": a.env, "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "label": LABEL}, f, indent=1)
    slots = {}
    if not plat.IS_WIN:
        src = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "kicad")
        os.makedirs(os.path.join(out, "locks"), exist_ok=True)
        for k in range(a.workers):
            kc = os.path.join(out, "kcfg", "w%d" % k)
            dst = os.path.join(kc, "config", "kicad")
            os.makedirs(os.path.join(kc, "cache"), exist_ok=True)
            if os.path.isdir(src) and not os.path.isdir(dst):
                shutil.copytree(src, dst)
            else:
                os.makedirs(dst, exist_ok=True)
            slots[k] = {"PCBR_KICAD_LOCK": os.path.join(out, "locks", "w%d.lock" % k),
                        "XDG_CONFIG_HOME": os.path.join(kc, "config"), "XDG_CACHE_HOME": os.path.join(kc, "cache")}
    else:
        slots = {k: {} for k in range(a.workers)}
    free = list(range(a.workers))
    running = {}
    os.makedirs(os.path.join(out, "logs"), exist_ok=True)

    def launch(bid, k):
        cmd = [sys.executable, os.path.abspath(__file__), "one", a.new_set, out, bid, "--code", a.code, "--pcbr", a.pcbr,
               "--threads", str(a.threads), "--budget", str(a.budget), "--s5", str(a.s5), "--mode", a.mode] + sum([["--env", x] for x in a.env], [])
        env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", **slots[k])
        log = open(os.path.join(out, "logs", bid + ".log"), "w", encoding="utf-8", errors="replace")
        pr = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)
        running[bid] = (pr, k, time.time(), log)

    def finish(bid, rc, timed_out):
        pr, k, t0, log = running.pop(bid)
        log.close()
        free.append(k)
        rec = {"id": bid, "rc": rc, "timed_out": timed_out, "wall_s": round(time.time() - t0, 1)}
        one = os.path.join(out, "one", bid + ".json")
        rows = {}
        if os.path.exists(one) and os.path.getmtime(one) >= t0 - 1:
            with open(one, encoding="utf-8") as f:
                d = json.load(f)
            rows = d.get("rows") or {}
            rec["res"] = d.get("res")
        for arm in ARMS:
            r = rows.get(arm) or {"id": bid, "error": "timeout" if timed_out else "no row (rc=%s)" % rc, "crash": True}
            os.makedirs(os.path.join(out, arm), exist_ok=True)
            with open(os.path.join(out, arm, "rows.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(r) + "\n")
        with open(done_p, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        print(time.strftime("%H:%M:%S"), json.dumps({k: rec.get(k) for k in ("id", "rc", "timed_out", "wall_s")}), flush=True)

    q = list(todo)
    while q or running:
        while q and free:
            launch(q.pop(0), free.pop(0))
        time.sleep(2)
        for bid in list(running):
            pr, k, t0, log = running[bid]
            rc = pr.poll()
            if rc is not None:
                finish(bid, rc, False)
            elif time.time() - t0 > a.timeout:
                plat.kill_tree(pr.pid)
                try:
                    rc = pr.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    rc = -9
                finish(bid, rc, True)
    with open(os.path.join(out, "DONE.json"), "w", encoding="utf-8") as f:
        json.dump({"done": len(read_jsonl(done_p)), "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, f)
    return 0


# ------------------------------------------------------------------------------------------------ report

def _route_errs(r):
    v = r.get("drc_route_errors")
    if v is None:
        v = sum((r.get("drc_route_by_type") or {}).values())
    return int(v or 0)


def _wl(r):
    w = r.get("wl_exact_mm")
    return float(w if w is not None else (r.get("wl_mm") or 0.0))


def F(r, base_wl):
    """MERGED.md 2.2's key on our own sign-off numbers, as P4's router py/score.py (d-p4 11b33ba) computes it: step 2 =
    KiCad error items holding our copper (drc_route_errors); step 3 (ignored checks) is off (2.12)."""
    op = int(r.get("unconnected") or 0)
    errs = _route_errs(r)
    v = int(r.get("vias") or 0)
    wl = _wl(r)
    tau = TAU0 if (v == 0 and op == 0) else TAU
    band = 0 if wl <= (1 + tau) * base_wl + 1e-9 else 1
    return (op, errs, band, v, wl)


def cost_key(r):
    """pipeline._score, leak-free, at 50 mm (higher is better)."""
    return (-(r.get("unconnected") or 0), -_route_errs(r), -(_wl(r) + LAM_MM * (r.get("vias") or 0)))


def usable(r):
    return bool(r) and not r.get("crash") and r.get("vias") is not None and r.get("unconnected") is not None


def _result_open(res_line):
    for tok in (res_line or "").split():
        if tok.startswith("open="):
            try:
                return int(tok.split("=")[1])
            except ValueError:
                return None
    return None


def cmd_report(a):
    l0, R = load_l0(a.runs, a.sets, a.code)
    P = {arm: l0.rows(os.path.join(a.p6, arm)) for arm in ARMS}
    with open(os.path.join(a.list, "P6_VIA_LIST.json"), encoding="utf-8") as f:
        lst = json.load(f)
    mode = a.mode
    ids = lst["via_fail"] if mode == "via" else lst["open_1_5"]
    crits = ("c3", "a", "b") if mode == "via" else ("c1", "c3", "a", "b")
    leak = lst["sets"]
    done = {r["id"]: r for r in read_jsonl(os.path.join(a.p6, "done.jsonl"))}
    N = R["NEW"]
    per = []
    for i in ids:
        b = N.get(i)
        x = {"board": i, "new": {"vias": b.get("vias"), "wl": round(_wl(b), 3), "open": b.get("unconnected"), "errs": _route_errs(b)}}
        res = (done.get(i) or {}).get("res") or {}
        rs = res.get("router_side") or {}
        x["check"] = {k: (rs.get("check") or {}).get(k) for k in ("source_matches", "vcap_not_minus1", "net0_vcap", "rule_human_lines", "records")}
        x["skip"] = rs.get("skip")
        if mode == "via":
            lns = rs.get("lns") or {}
            x["mv"] = {"tried": len(lns.get("tried") or []), "kept": lns.get("kept") or [], "vias_in": lns.get("vias_in"),
                       "vias_out": lns.get("vias_out"), "viol_in": lns.get("viol_in"), "viol_out": lns.get("viol_out"),
                       "seconds": lns.get("seconds"), "t_move_s": rs.get("t_move_s")}
        else:
            po = rs.get("p6_open") or {}
            x["mv"] = {k: po.get(k) for k in ("open_in", "open_in_s5", "viol_in", "kept", "open_moved", "open_final", "viol_final",
                                              "vias_final", "complete", "seconds")}
            x["mv"]["kept"] = x["mv"]["kept"] or []
            x["mv"]["ctrl_s5_open"] = _result_open((rs.get("s5_ctrl") or {}).get("result"))
        bw = _wl(b)
        fb = F(b, bw)
        for arm in ARMS:
            r = P[arm].get(i)
            if not usable(r):
                x[arm] = None
                continue
            fr = F(r, bw)
            x[arm] = {"vias": r.get("vias"), "wl": round(_wl(r), 3), "open": r.get("unconnected"), "errs": _route_errs(r),
                      "F_better": fr < fb, "F_equal": fr == fb, "via_side": fr < fb and fr[3] < fb[3] and fr[2] == 0,
                      "in_band": fr[2] == 0, "cost_kept": cost_key(r) > cost_key(b),
                      "c1": l0.crit(r, "c1"), "c2": l0.crit(r, "c2"), "c3": l0.crit(r, "c3"), "a": l0.ok(r), "b": l0.beats(r),
                      "c3_vias": bool((r.get("_e") or {}).get("c3_vias")), "c3_wl": bool((r.get("_e") or {}).get("c3_wl"))}
        mv = x.get("move")
        x["id_same"] = bool(x.get("id")) and all(x["id"][k] == x["new"][k] for k in ("vias", "open", "errs")) and abs(x["id"]["wl"] - x["new"]["wl"]) < 1e-3
        x["base"] = {"c1": l0.crit(b, "c1"), "c2": l0.crit(b, "c2"), "c3": l0.crit(b, "c3"), "a": l0.ok(b), "b": l0.beats(b)}
        # the board's result after the move: the move's whole-board candidate when the code's cost at 50 mm keeps it
        x["kept"] = dict(mv) if (mv and mv["cost_kept"]) else dict(x["base"], vias=b.get("vias"), wl=round(bw, 3))
        x["kept_is_move"] = bool(mv and mv["cost_kept"])
        per.append(x)
    n = len(ids)
    ran = [x for x in per if x.get("move")]

    def cnt(f, xs=None):
        return sum(1 for x in (per if xs is None else xs) if f(x))
    out = {"label": LABEL, "mode": mode, "boards": n, "ran": len(ran), "skipped (input check)": [x["board"] for x in per if x["skip"]],
           "id_same_as_new": cnt(lambda x: x["id_same"]), "id_differs": [x["board"] for x in per if x.get("id") and not x["id_same"]],
           "move kept a net": cnt(lambda x: bool(x["mv"]["kept"])), "third": n / 3.0,
           "move kept by the code's cost at 50 mm": cnt(lambda x: x["kept_is_move"])}
    if mode == "via":
        out["via_side_move (F better, vias fewer, WL in band)"] = cnt(lambda x: bool(x.get("move") and x["move"]["via_side"]))
        out["via_side_ctrl (S5 alone)"] = cnt(lambda x: bool(x.get("ctrl") and x["ctrl"]["via_side"]))
        out["via_side_move_not_ctrl"] = cnt(lambda x: bool(x.get("move") and x["move"]["via_side"] and not (x.get("ctrl") and x["ctrl"]["via_side"])))
        out["beside: move reaches human vias and WL (c3 on the move result)"] = cnt(lambda x: bool(x.get("move") and x["move"]["c3"]))
        k = out["via_side_move (F better, vias fewer, WL in band)"]
        out["P6 line"] = ("a third or more: the engine gets its via side" if k >= n / 3.0
                          else "fewer than a third: the via class goes to planning before routing (bus order, MERGED 2.14)")
        keys = ("via_side_move (F better, vias fewer, WL in band)", "via_side_ctrl (S5 alone)", "via_side_move_not_ctrl",
                "move kept a net", "move kept by the code's cost at 50 mm", "beside: move reaches human vias and WL (c3 on the move result)")
    else:
        k = cnt(lambda x: bool(x["mv"].get("complete")))
        out["complete after the move (our own number: S5 0 open, pcbr check clean)"] = k
        out["move complete, judge c1 too"] = cnt(lambda x: bool(x["mv"].get("complete") and x.get("move") and x["move"]["c1"]))
        out["ctrl (S5 alone) complete by the judge's c1"] = cnt(lambda x: bool(x.get("ctrl") and x["ctrl"]["c1"]))
        out["ctrl S5 reports 0 open"] = cnt(lambda x: x["mv"].get("ctrl_s5_open") == 0)
        out["move complete and ctrl not (judge c1)"] = cnt(lambda x: bool(x["mv"].get("complete") and not (x.get("ctrl") and x["ctrl"]["c1"])))
        ov = set(i[:4] for i in ids) & set(FIRST21)
        k1 = len(FIRST_COMPLETE)
        pooled = (k1 + k) / float(len(FIRST21) + n) if n else 0.0
        k1d = len([c for c in FIRST_COMPLETE if c not in ov])
        nd = len(FIRST21) - len(ov) + n
        pooled_d = (k1d + k) / float(nd) if nd else 0.0
        out["pooled (as written: 3 of 21 + this run)"] = {"complete": k1 + k, "boards": len(FIRST21) + n, "rate": round(pooled, 4)}
        out["pooled, one row per board (this run replaces the first run on %d boards)" % len(ov)] = {
            "complete": k1d + k, "boards": nd, "rate": round(pooled_d, 4), "overlap": sorted(ov)}
        out["P6 line"] = ("a third or more (pooled): build the engine in Rust on S3's negotiation, opens first" if pooled >= 1 / 3.0
                          else "less than a third (pooled): the pad-commensurate local-lattice test")
        keys = ("complete after the move (our own number: S5 0 open, pcbr check clean)", "move complete, judge c1 too",
                "ctrl (S5 alone) complete by the judge's c1", "ctrl S5 reports 0 open", "move complete and ctrl not (judge c1)",
                "move kept a net", "move kept by the code's cost at 50 mm")
    wb = {}
    for c in crits:
        won = [x["board"] for x in per if not x["base"][c] and x["kept"][c]]
        lost = [x["board"] for x in per if x["base"][c] and not x["kept"][c]]
        wb[c] = {"won": won, "lost": lost}
        for arm in ("NEW", "NEW-N"):
            nm = "%s leak OLD->%s" % (c, arm)
            if nm in leak:
                wb[c]["won_in_" + nm] = sorted(set(won) & set(leak[nm]))
        if c != "c3":
            wb[c]["won_in_c3 leak OLD->NEW"] = sorted(set(won) & set(leak["c3 leak OLD->NEW"]))
    out["win_back (kept result vs L0 NEW)"] = wb
    out["c1/c2 made worse (kept vs NEW)"] = {
        "c1 lost": [x["board"] for x in per if x["base"]["c1"] and not x["kept"]["c1"]],
        "c2 lost": [x["board"] for x in per if x["base"]["c2"] and not x["kept"]["c2"]],
        "open up": [x["board"] for x in per if x["kept_is_move"] and (x["move"]["open"] or 0) > (x["new"]["open"] or 0)],
        "route errs up": [x["board"] for x in per if x["kept_is_move"] and x["move"]["errs"] > x["new"]["errs"]]}
    tot = lst["counts"]["NEW"]
    out["L0 NEW totals and after"] = {c: {"NEW": tot[c], "after": tot[c] + len(wb[c]["won"]) - len(wb[c]["lost"])} for c in crits}
    out["per_board"] = per
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1)
    md = ["# P6 %s, report (%s)" % ("via half" if mode == "via" else "open half, repeat on L0 NEW", LABEL), "",
          "Boards: %d (%s); ran %d; skipped by the input check %d; the move kept a net on %d; sign-off of NEW's own copper "
          "reproduces NEW's row on %d." % (n, "NEW via-failing" if mode == "via" else "NEW with 1-5 open connections", len(ran),
                                          len(out["skipped (input check)"]), out["move kept a net"], out["id_same_as_new"]), "",
          "| count | boards |", "|---|---|"]
    for kk in keys:
        md.append("| %s | %d |" % (kk, out[kk]))
    if mode == "open":
        for kk in [x for x in out if x.startswith("pooled")]:
            md.append("| %s | %d of %d = %.3f |" % (kk, out[kk]["complete"], out[kk]["boards"], out[kk]["rate"]))
    md += ["", ("P6 line (a third of %d = %.1f): %s" % (n, n / 3.0, out["P6 line"])) if mode == "via" else
           ("P6 line (the pooled rate as written against 1/3): %s" % out["P6 line"]), "",
           "| win-back vs L0 NEW (kept result) | won | lost | won in leak OLD->NEW | won in leak OLD->NEW-N | NEW -> after |",
           "|---|---|---|---|---|---|"]
    for c in crits:
        w = wb[c]
        md.append("| %s | %d | %d | %s | %s | %d -> %d |" % (c, len(w["won"]), len(w["lost"]), len(w.get("won_in_%s leak OLD->NEW" % c, [])),
                                                          len(w.get("won_in_%s leak OLD->NEW-N" % c, [])), tot[c], out["L0 NEW totals and after"][c]["after"]))
    md += ["", "c1 / c2 made worse: %s" % json.dumps(out["c1/c2 made worse (kept vs NEW)"]), ""]
    if mode == "via":
        md += ["| board | NEW vias / WL | lns tried / kept | ctrl vias / WL | move vias / WL | move via side | kept by cost | c3 NEW -> kept | (a) | (b) |",
               "|---|---|---|---|---|---|---|---|---|---|"]
    else:
        md += ["| board | NEW open / vias | open nets in | moves kept | complete (own) | ctrl open / vias | move open / vias | kept by cost | c1 NEW -> kept | (a) | (b) |",
               "|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in per:
        c, m = x.get("ctrl"), x.get("move")
        tail = (x["kept_is_move"] and "yes" or "-",) + tuple("y" if v else "-" for v in (
            x["base"]["c3" if mode == "via" else "c1"], x["kept"]["c3" if mode == "via" else "c1"],
            x["base"]["a"], x["kept"]["a"], x["base"]["b"], x["kept"]["b"]))
        if mode == "via":
            md.append("| %s | %s / %.1f | %s / %s | %s | %s | %s | %s | %s -> %s | %s -> %s | %s -> %s |" % ((
                x["board"][:4], x["new"]["vias"], x["new"]["wl"], x["mv"]["tried"], len(x["mv"]["kept"]),
                "%s / %.1f" % (c["vias"], c["wl"]) if c else "-", "%s / %.1f" % (m["vias"], m["wl"]) if m else "-",
                "yes" if (m and m["via_side"]) else "-") + tail))
        else:
            md.append("| %s | %s / %s | %s | %s | %s | %s | %s | %s | %s -> %s | %s -> %s | %s -> %s |" % ((
                x["board"][:4], x["new"]["open"], x["new"]["vias"], len(x["mv"].get("open_in") or []), len(x["mv"]["kept"]),
                "yes" if x["mv"].get("complete") else "-", "%s / %s" % (c["open"], c["vias"]) if c else "-",
                "%s / %s" % (m["open"], m["vias"]) if m else "-") + tail))
    with open(a.md, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:24]))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="p6_via.py")
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("list")
    s.add_argument("runs")
    s.add_argument("--sets", nargs=3, required=True, metavar=("OLD", "NEW", "NEWN"))
    s.add_argument("--code", required=True)
    s.add_argument("--out", required=True)
    for name in ("run", "one"):
        s = sp.add_parser(name)
        s.add_argument("new_set")
        s.add_argument("out")
        if name == "one":
            s.add_argument("id")
        else:
            s.add_argument("--ids", required=True)
            s.add_argument("--workers", type=int, default=12)
            s.add_argument("--timeout", type=float, default=2400.0)
        s.add_argument("--code", required=True)
        s.add_argument("--pcbr", required=True)
        s.add_argument("--threads", type=int, default=4)
        s.add_argument("--budget", type=float, default=60.0, help="via_lns budget_s (its default, wall seconds)")
        s.add_argument("--s5", type=float, default=60.0, help="S5 --time-limit, work seconds (p6_open.TL_S5)")
        s.add_argument("--env", action="append", default=[], help="K=V for every router process (e.g. L0's PCBR_A16=0)")
        s.add_argument("--mode", choices=("via", "open"), default="via",
                       help="via: via_lns.lns (P6 via half); open: p6_open.move_board (P6 open half, repeat on L0)")
    s = sp.add_parser("report")
    s.add_argument("runs")
    s.add_argument("--sets", nargs=3, required=True, metavar=("OLD", "NEW", "NEWN"))
    s.add_argument("--p6", required=True)
    s.add_argument("--code", required=True)
    s.add_argument("--list", required=True)
    s.add_argument("--md", required=True)
    s.add_argument("--json")
    s.add_argument("--mode", choices=("via", "open"), default="via")
    a = ap.parse_args(argv)
    return {"list": cmd_list, "run": cmd_run, "one": cmd_one, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
