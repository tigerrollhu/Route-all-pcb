"""MERGED.md P8, S5 price rungs (agent V): S5 alone from the stored S3 routes of L0's baseline arm (NEW) at 25 mm,
50 mm, 100 mm and the relative price clamp(0.06 x the S3 result's WL, 5, 50) mm, each signed off and judged in L0's
set layout; F (router py/score.py, P4) keeps one per board, anchor = the 50 mm result. Owner: V.

Fully automatic, interim layer roles. The router side reads only NEW's own files of the board (board.pcbr /
board_v.pcbr, detail.routes, detail_strict.routes, stages.json, opt.routes / opt_s5.routes for the control); no human
file or number. NEW's row.json is read only on the judge side, after S5.

  python p8_rungs.py run <new_set> <out> --code <code> --pcbr <pcbr> [--ids <file>] [--workers 24] [--env K=V ...]
                     [--timeout 3600]
      One `one` subprocess per board (ids: every directory of <new_set>/boards unless --ids), W at a time; POSIX:
      each worker its own KiCad lock and config dir (as box/run_set.py). Resumable (<out>/done.jsonl). Rows:
      <out>/<arm>/rows.jsonl for arm in r25 / r50 / r100 / rrel, each a set in L0's layout.

  python p8_rungs.py one <new_set> <out> <id> --code <code> --pcbr <pcbr> [--env K=V ...]
      Router side (<out>/s5/<id>/):
        S5's board and budget as pipeline.py at fd79fd0 set them (run_board): board = stages.json S3 board_file
        (board_v.pcbr after the zero-via rerun) else board.pcbr; tier medium if > 2 layers or > 600 pads;
        t_det = S0_NOM + S3's work-s / K3 (+ detail_strict.routes' when S3 reran with vcap); S5 limit: small
        min(S5_CAP_SMALL 30, max(15, 52 - t_det)); medium 120, or min(400, max(120, 600 - t_det - 90)) when S3 left
        nets open; --time-limit = limit x 0.8 x K5 (work-s). Checked against stages.json's S5 signature (S5=, K5=).
        Input check: detail.routes' SOURCE = FNV-1a 64 of that board file; via caps counted.
        Per rung: pcbr opt <board> detail.routes r<rung>.routes --time-limit <tl>, env as pipeline._opt_env leak-free
        (OPENBLAS / OMP 1, no judge variable, no PCBR_HUMAN_REF) with PCBR_LAMBDA_NM = the rung's price in nm; every
        call through ingest.check_router_call. The relative rung reuses a fixed rung's result when its price equals it.
        Control: r50's tracks / vias / open records against NEW's S5 output (opt_s5.routes when the S6 repair loop
        replaced opt.routes, else opt.routes), STAT lines aside.
      Judge side: p6_via.judge_side per rung (sign-off + bench.augment), time_s = NEW's.

  python p8_rungs.py report <runs> --sets OLD NEW NEWN --p8 <out> --code <code> --list <p6 list dir> --score <dir>
                     --md <file> [--json <file>]
      <dir> holds P4's score.py (router d-p4). Read-outs: per board vias / WL per rung; F's kept rung (generator
      order r50 = anchor, r25, r100, rrel) and each rung against r50 alone; kept counts as in 2.9 (counted only when
      better above the WL step); the 50 mm control against NEW's row; per rung and for F's pick, the win-back on c3 /
      (a) / (b) against L0 NEW and in the c3 leak sets; every board that loses c1 or c2.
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
sys.path.insert(0, HERE)
import p6_via  # noqa: E402

RUNGS = (("r50", 50.0), ("r25", 25.0), ("r100", 100.0))     # generator order: the baseline rung first (MERGED 2.5)
ARMS = ("r50", "r25", "r100", "rrel")
REL = (0.06, 5.0, 50.0)                                     # clamp(0.06 x WL_S3, 5, 50) mm (MERGED 2.5, B's prior)
# pipeline.py at fd79fd0 (lines 72-155): the S5 budget's constants
LIMITS_S5_SMALL, LIMITS_M_S5, BOARD_BUDGET_M, S6_RESERVE, S5_CAP_SMALL = 15.0, 120.0, 600.0, 90.0, 30.0
S0_NOM = {"small": 1.5, "medium": 3.0}
K = {"small": {"S3": 2.2, "S5": 2.6}, "medium": {"S3": 1.0, "S5": 1.0}}
S5_BACKSTOP = 4.0
LABEL = p6_via.LABEL


def stats(path):
    st = {}
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split()
            if len(t) >= 3 and t[0] == "STAT":
                st[t[1]] = t[2]
    return st


def copper(path):
    """Every record but STAT / STAGE / END: the routes' content for the control comparison."""
    out = []
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split()
            if t and t[0] not in ("STAT", "STAGE", "END", "PCBR-ROUTES"):
                out.append(ln.rstrip("\n"))
    return out


def s5_budget(src):
    """S5's board file and --time-limit as pipeline.run_board at fd79fd0 computed them, from our own files only."""
    with open(os.path.join(src, "stages.json"), encoding="utf-8") as f:
        stg = json.load(f)
    s3 = stg.get("S3") or {}
    bname = os.path.basename(s3.get("board_file") or "board.pcbr")
    board = os.path.join(src, bname)
    n_pads = n_layers = 0
    with open(os.path.join(src, "board.pcbr"), encoding="ascii", errors="replace") as f:
        for ln in f:
            if ln.startswith("PAD "):
                n_pads += 1
            elif ln.startswith("LAYER "):
                n_layers += 1
    tier = "medium" if (n_layers > 2 or n_pads > 600) else "small"
    k3, k5 = K[tier]["S3"], K[tier]["S5"]

    def ref_s(path, default):
        if not os.path.exists(path):
            return default
        st = stats(path)
        if "seconds_work" in st:
            return float(st["seconds_work"]) / k3
        return float(st.get("seconds", default))
    t_det = S0_NOM[tier]
    if "t_det_s" in s3:
        t_det += float(s3["t_det_s"])
    else:
        t_det += ref_s(os.path.join(src, "detail.routes"), float(s3.get("s") or 0.0))
        if s3.get("vcap_opened"):
            t_det += ref_s(os.path.join(src, "detail_strict.routes"), 0.0)
    if tier == "small":
        lim = min(S5_CAP_SMALL, max(15.0, 52.0 - t_det))
    elif s3.get("open"):
        lim = min(400.0, max(LIMITS_M_S5, BOARD_BUDGET_M - t_det - S6_RESERVE))
    else:
        lim = LIMITS_M_S5
    tl = lim * 0.8 * k5
    sig = str((stg.get("S5") or {}).get("sig") or "")
    sig_ok = ("|S5=%d|K5=%.2f" % (round(lim), k5)) in sig
    return {"board": board, "board_name": bname, "tier": tier, "pads": n_pads, "layers": n_layers, "t_det": round(t_det, 4),
            "lim_s5": round(lim, 4), "tl": tl, "k5": k5, "sig_s5": sig.split("|", 1)[-1] if sig else None, "sig_ok": sig_ok,
            "s3_vcap_opened": s3.get("vcap_opened"), "s3_open": s3.get("open")}


def router_side(src, sd, pcbr, extra_env):
    import ingest
    import via_lns
    if os.path.isdir(sd):
        shutil.rmtree(sd)
    os.makedirs(sd)
    p = lambda n: os.path.join(sd, n)  # noqa: E731
    bud = s5_budget(src)
    # input check: the S3 routes belong to S5's board file
    srcs = [ln.split()[1] for ln in open(os.path.join(src, "detail.routes"), encoding="ascii", errors="replace") if ln.startswith("SOURCE ")]
    ck = {"source": srcs[0] if srcs else None, "board_hash": p6_via.fnv64(bud["board"])}
    ck["source_matches"] = ck["source"] == ck["board_hash"]
    caps, rules = collections.Counter(), 0
    with open(bud["board"], encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split()
            if t and t[0] == "NET" and len(t) >= 6 and t[1] != "0":
                caps[t[4]] += 1
            elif t and t[0] == "RULE" and len(t) >= 2 and t[1].startswith("human"):
                rules += 1
    ck.update({"vcap_counts_nets_1_up": dict(caps), "vcap_not_minus1": sum(v for k, v in caps.items() if k != "-1"),
               "rule_human_lines": rules})
    res = {"budget": bud, "check": ck}
    if not ck["source_matches"]:
        res["skip"] = "detail.routes SOURCE does not match S5's board file"
        return res
    shutil.copyfile(bud["board"], p("board_s5.pcbr"))
    shutil.copyfile(os.path.join(src, "detail.routes"), p("detail.routes"))
    wl3 = stats(p("detail.routes")).get("wl_nm")
    rel = None
    if wl3 is not None:
        rel = min(REL[2], max(REL[1], REL[0] * float(wl3) * 1e-6))
    res["wl_s3_mm"] = float(wl3) * 1e-6 if wl3 is not None else None
    res["rel_mm"] = rel
    env = p6_via.scrub_env(dict(os.environ))
    env.update({"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})
    env.update(extra_env)
    env = p6_via.scrub_env(env)
    runs = {}
    prices = list(RUNGS) + ([("rrel", rel)] if rel is not None else [])
    for arm, mm in prices:
        same = next((a for a, m in prices if a != arm and a in runs and abs(m - mm) < 1e-9), None) if arm == "rrel" else None
        if same:
            shutil.copyfile(p(same + ".routes"), p(arm + ".routes"))
            runs[arm] = dict(runs[same], same_as=same, price_mm=mm)
            continue
        e = dict(env, PCBR_LAMBDA_NM="%.0f" % (mm * 1e6))
        cmd = [pcbr, "opt", p("board_s5.pcbr"), p("detail.routes"), p(arm + ".routes"), "--time-limit", "%.1f" % bud["tl"]]
        ingest.check_router_call(cmd[1:], e)
        t0 = time.time()
        rc, out, _ = via_lns._run(cmd, e, bud["tl"] * S5_BACKSTOP + 60)
        ok = rc in (0, 1) and os.path.exists(p(arm + ".routes"))
        if not ok:   # as the pipeline: S5 is an improvement stage, the S3 routes are signed off instead
            shutil.copyfile(p("detail.routes"), p(arm + ".routes"))
        st = stats(p(arm + ".routes")) if ok else {}
        runs[arm] = {"price_mm": mm, "rc": rc, "ok": ok, "s": round(time.time() - t0, 2), "work_s": float(st.get("seconds_work", 0) or 0),
                     "backstop": 1 if (float(st.get("backstop", 0) or 0) >= 1 or rc == -9) else 0,
                     "vias": st.get("vias"), "wl_nm": st.get("wl_nm"), "lambda_v_nm": st.get("lambda_v_nm")}
    res["runs"] = runs
    # control: r50 against NEW's own S5 output
    ref = os.path.join(src, "opt_s5.routes") if os.path.exists(os.path.join(src, "opt_s5.routes")) else os.path.join(src, "opt.routes")
    res["control"] = {"new_file": os.path.basename(ref), "r50_equals_new_s5": copper(p("r50.routes")) == copper(ref),
                      "new_opt_replaced_by_repair": os.path.exists(os.path.join(src, "opt_s5.routes"))}
    return res


def cmd_one(a):
    p6_via.setup_code(a.code)
    p6_via.scrub_env(os.environ)
    import bench
    bid, out = a.id, os.path.abspath(a.out)
    extra = dict(x.split("=", 1) for x in a.env)
    t0 = time.time()
    src = os.path.join(a.new_set, "boards", bid)
    res = {"id": bid, "label": LABEL}
    try:
        rs = router_side(src, os.path.join(out, "s5", bid), os.path.abspath(a.pcbr), extra)
    except Exception as ex:  # noqa: BLE001
        rs = {"skip": "router side: %r" % (ex,)}
    res["router_side"] = rs
    rows = {}
    new_row = bench.read_json(os.path.join(src, "row.json"))   # judge side from here on
    if new_row is None:
        res["error"] = "no NEW row.json"
    elif "skip" not in rs:
        sd = os.path.join(out, "s5", bid)
        for arm in ARMS:
            run = rs["runs"].get(arm)
            if run is None:
                continue
            info = {"arm": arm, "price_mm": run["price_mm"], "s5": run, "budget": rs["budget"], "check": rs["check"],
                    "control": rs["control"] if arm == "r50" else None}
            if run.get("same_as") and run["same_as"] in rows:
                row = dict(rows[run["same_as"]], p6_via=info)
                rows[arm] = row
                continue
            try:
                row, e = p6_via.judge_side(a.new_set, bid, os.path.join(out, arm), os.path.join(sd, arm + ".routes"), 0.0,
                                           run["backstop"], new_row, info)
                rows[arm] = row
                res[arm] = {"c1": e.get("c1"), "c2": e.get("c2"), "c3": e.get("c3"), "vias": row.get("vias"), "wl": e.get("wl")}
            except Exception as ex:  # noqa: BLE001
                res.setdefault("judge_errors", {})[arm] = repr(ex)[:600]
    res["seconds"] = round(time.time() - t0, 1)
    os.makedirs(os.path.join(out, "one"), exist_ok=True)
    with open(os.path.join(out, "one", bid + ".json"), "w", encoding="utf-8") as f:
        json.dump({"res": res, "rows": rows}, f)
    print(json.dumps({"id": bid, "arms": {k: res.get(k) for k in ARMS}, "seconds": res["seconds"], "skip": rs.get("skip"),
                      "judge_errors": res.get("judge_errors"), "control": rs.get("control")}), flush=True)
    return 0


def cmd_run(a):
    p6_via.setup_code(a.code)
    import plat
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    ids = p6_via.read_ids(a.ids) if a.ids else sorted(os.listdir(os.path.join(a.new_set, "boards")))
    done_p = os.path.join(out, "done.jsonl")
    done = {r["id"] for r in p6_via.read_jsonl(done_p)}
    todo = [i for i in ids if i not in done]
    with open(os.path.join(out, "RUN.json"), "w", encoding="utf-8") as f:
        json.dump({"argv": sys.argv, "new_set": a.new_set, "n": len(ids), "todo": len(todo), "code": a.code, "pcbr": a.pcbr,
                   "pcbr_fnv": p6_via.fnv64(a.pcbr), "workers": a.workers, "env": a.env, "rungs": [list(r) for r in RUNGS],
                   "rel": REL, "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "label": LABEL}, f, indent=1)
    slots = {k: {} for k in range(a.workers)}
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
    free, running = list(range(a.workers)), {}
    os.makedirs(os.path.join(out, "logs"), exist_ok=True)
    q = list(todo)
    while q or running:
        while q and free:
            bid, k = q.pop(0), free.pop(0)
            cmd = [sys.executable, os.path.abspath(__file__), "one", a.new_set, out, bid, "--code", a.code, "--pcbr", a.pcbr] + \
                sum([["--env", x] for x in a.env], [])
            log = open(os.path.join(out, "logs", bid + ".log"), "w", encoding="utf-8", errors="replace")
            pr = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT,
                                  env=dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", **slots[k]))
            running[bid] = (pr, k, time.time(), log)
        time.sleep(2)
        for bid in list(running):
            pr, k, t0, log = running[bid]
            rc, timed_out = pr.poll(), False
            if rc is None and time.time() - t0 > a.timeout:
                plat.kill_tree(pr.pid)
                try:
                    rc = pr.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    rc = -9
                timed_out = True
            if rc is None:
                continue
            running.pop(bid)
            log.close()
            free.append(k)
            rec = {"id": bid, "rc": rc, "timed_out": timed_out, "wall_s": round(time.time() - t0, 1)}
            one = os.path.join(out, "one", bid + ".json")
            rows = {}
            if os.path.exists(one) and os.path.getmtime(one) >= t0 - 1:
                with open(one, encoding="utf-8") as f:
                    d = json.load(f)
                rows, rec["res"] = d.get("rows") or {}, d.get("res")
            for arm in ARMS:
                r = rows.get(arm) or {"id": bid, "error": "timeout" if timed_out else "no row (rc=%s)" % rc, "crash": True}
                os.makedirs(os.path.join(out, arm), exist_ok=True)
                with open(os.path.join(out, arm, "rows.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(r) + "\n")
            with open(done_p, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
            print(time.strftime("%H:%M:%S"), json.dumps({k2: rec.get(k2) for k2 in ("id", "rc", "timed_out", "wall_s")}), flush=True)
    with open(os.path.join(out, "DONE.json"), "w", encoding="utf-8") as f:
        json.dump({"done": len(p6_via.read_jsonl(done_p)), "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, f)
    return 0


# ------------------------------------------------------------------------------------------------ report

def cmd_report(a):
    l0, R = p6_via.load_l0(a.runs, a.sets, a.code)
    sys.path.insert(0, a.score)
    import score
    P = {arm: l0.rows(os.path.join(a.p8, arm)) for arm in ARMS}
    with open(os.path.join(a.list, "P6_VIA_LIST.json"), encoding="utf-8") as f:
        lst = json.load(f)
    leak = lst["sets"]
    wl_only = {k: set(i for i in leak[k] if not lst["per_board"][i][k.split("->")[1]]["c3_wl"] and lst["per_board"][i][k.split("->")[1]]["c3_vias"])
               for k in ("c3 leak OLD->NEW", "c3 leak OLD->NEW-N")}
    done = {r["id"]: r for r in p6_via.read_jsonl(os.path.join(a.p8, "done.jsonl"))}
    N = R["NEW"]
    ids = sorted(done)
    per = []
    for i in ids:
        b = N.get(i)
        rs = ((done[i].get("res") or {}).get("router_side") or {})
        x = {"board": i, "skip": rs.get("skip"), "budget": rs.get("budget"), "check": rs.get("check"), "control": rs.get("control"),
             "rel_mm": rs.get("rel_mm"), "new": {"vias": b.get("vias"), "wl": p6_via._wl(b), "open": b.get("unconnected"),
                                                 "errs": p6_via._route_errs(b), "repair": bool(((b.get("pipeline") or {}).get("S6") or {}).get("repair"))}}
        x["base"] = {c: (l0.crit(b, c) if c in ("c1", "c2", "c3") else (l0.ok(b) if c == "a" else l0.beats(b))) for c in ("c1", "c2", "c3", "a", "b")}
        owns = []
        for arm in ARMS:
            r = P[arm].get(i)
            if not p6_via.usable(r):
                x[arm] = None
                owns.append(None)
                continue
            o = score.own(r)
            owns.append(o)
            x[arm] = {"vias": r.get("vias"), "wl": p6_via._wl(r), "open": r.get("unconnected"), "errs": p6_via._route_errs(r),
                      "c1": l0.crit(r, "c1"), "c2": l0.crit(r, "c2"), "c3": l0.crit(r, "c3"), "a": l0.ok(r), "b": l0.beats(r)}
        # F over the four, generator order r50 (anchor), r25, r100, rrel; and each rung against r50 alone
        L = score.Ledger()
        for j, o in enumerate(owns):
            L.add(ARMS[j], o)
        x["kept"] = ARMS[L.kept] if L.kept is not None else None
        rec = L.record()

        def above_wl(ci, ai):
            k1, k0 = rec["cands"][ci]["key"], rec["cands"][ai]["key"]
            return k1 is not None and k0 is not None and k1[:5] < k0[:5]
        x["kept_counts"] = bool(L.kept not in (None, 0) and above_wl(L.kept, 0))
        x["pair"] = {}
        for j in (1, 2, 3):
            if owns[0] is None or owns[j] is None:
                x["pair"][ARMS[j]] = None
                continue
            L2 = score.Ledger()
            L2.add("r50", owns[0])
            L2.add(ARMS[j], owns[j])
            r2 = L2.record()
            x["pair"][ARMS[j]] = {"kept": L2.kept == 1, "counts": L2.kept == 1 and r2["cands"][1]["key"][:5] < r2["cands"][0]["key"][:5]}
        x["r50_same_as_new_row"] = bool(x.get("r50")) and all(x["r50"][k] == x["new"][k] for k in ("vias", "open", "errs")) and \
            abs(x["r50"]["wl"] - x["new"]["wl"]) < 1e-3
        per.append(x)

    def wins(get):
        out = {}
        for c in ("c3", "a", "b"):
            won = [x["board"] for x in per if get(x) and not x["base"][c] and get(x)[c]]
            lost = [x["board"] for x in per if get(x) and x["base"][c] and not get(x)[c]]
            d = {"won": len(won), "lost": len(lost), "won_ids": won, "lost_ids": lost}
            for k in ("c3 leak OLD->NEW", "c3 leak OLD->NEW-N"):
                d["won in " + k] = len(set(won) & set(leak[k]))
                d["won in " + k + " (WL only there)"] = len(set(won) & wl_only[k])
            out[c] = d
        out["c1 lost"] = [x["board"] for x in per if get(x) and x["base"]["c1"] and not get(x)["c1"]]
        out["c2 lost"] = [x["board"] for x in per if get(x) and x["base"]["c2"] and not get(x)["c2"]]
        out["c1 lost, NEW used the S6 repair loop"] = [i for i in out["c1 lost"] if next(x for x in per if x["board"] == i)["new"]["repair"]]
        return out
    res = {"label": LABEL, "boards": len(per), "skipped": [x["board"] for x in per if x["skip"]],
           "budget_sig_mismatch": [x["board"] for x in per if x["budget"] and not x["budget"].get("sig_ok")],
           "vcap_not_minus1": [x["board"] for x in per if x["check"] and x["check"].get("vcap_not_minus1")],
           "control: r50 routes equal NEW's S5 output": sum(1 for x in per if (x["control"] or {}).get("r50_equals_new_s5")),
           "control: r50 routes differ": [x["board"] for x in per if x["control"] and not x["control"]["r50_equals_new_s5"]],
           "control: r50 row equals NEW's row": sum(1 for x in per if x["r50_same_as_new_row"]),
           "control: r50 row differs, NEW used the S6 repair loop": [x["board"] for x in per if x.get("r50") and not x["r50_same_as_new_row"] and x["new"]["repair"]],
           "control: r50 row differs, no repair loop": [x["board"] for x in per if x.get("r50") and not x["r50_same_as_new_row"] and not x["new"]["repair"]],
           "F kept (4 rungs, anchor r50)": dict(collections.Counter(x["kept"] for x in per)),
           "F kept and counted as in 2.9 (better above the WL step)": dict(collections.Counter(x["kept"] for x in per if x["kept_counts"])),
           "each rung against r50 alone: kept / counted": {arm: {"kept": sum(1 for x in per if (x["pair"].get(arm) or {}).get("kept")),
                                                                  "counted": sum(1 for x in per if (x["pair"].get(arm) or {}).get("counts"))}
                                                            for arm in ARMS[1:]},
           "rel price mm (min / median / max, boards at 50)": None}
    rel = sorted(x["rel_mm"] for x in per if x["rel_mm"] is not None)
    if rel:
        res["rel price mm (min / median / max, boards at 50)"] = [round(rel[0], 2), round(rel[len(rel) // 2], 2), round(rel[-1], 2),
                                                                  sum(1 for v in rel if v >= 50.0)]
    res["2.9: a rung stays (counted on 3 or more boards of PW-679, alone against r50)"] = {
        arm: res["each rung against r50 alone: kept / counted"][arm]["counted"] >= 3 for arm in ARMS[1:]}
    res["win_back vs L0 NEW"] = {arm: wins(lambda x, arm=arm: x.get(arm)) for arm in ARMS}
    res["win_back vs L0 NEW"]["F's pick"] = wins(lambda x: x.get(x["kept"]) if x["kept"] else None)
    s5s = collections.defaultdict(float)
    for i in ids:
        for arm, run in ((((done[i].get("res") or {}).get("router_side") or {}).get("runs")) or {}).items():
            if not run.get("same_as"):
                s5s[arm] += run.get("s") or 0.0
    res["S5 wall seconds per rung (sum over boards)"] = {k: round(v, 1) for k, v in s5s.items()}
    res["NEW board time, sum of time_s"] = round(sum(float((N.get(i) or {}).get("time_s") or 0) for i in ids), 1)
    res["per_board"] = per
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
    md = ["# P8 S5 price rungs, report (%s)" % LABEL, "",
          "Boards %d; skipped %d; S5 budget recomputed = stages.json signature on %d; r50 routes = NEW's S5 output on %d; r50 row = NEW's row on %d." % (
              len(per), len(res["skipped"]), len(per) - len(res["budget_sig_mismatch"]), res["control: r50 routes equal NEW's S5 output"],
              res["control: r50 row equals NEW's row"]), "",
          "r50 row differs: %d boards where NEW used the S6 repair loop, %d without it %s." % (
              len(res["control: r50 row differs, NEW used the S6 repair loop"]), len(res["control: r50 row differs, no repair loop"]),
              res["control: r50 row differs, no repair loop"][:20]), "",
          "| rung | F kept (4 rungs) | counted (2.9) | alone vs r50: kept | counted | stays (2.9) |", "|---|---|---|---|---|---|"]
    for arm in ARMS:
        pr = res["each rung against r50 alone: kept / counted"].get(arm) or {}
        md.append("| %s | %d | %d | %s | %s | %s |" % (arm, res["F kept (4 rungs, anchor r50)"].get(arm, 0),
                                                    res["F kept and counted as in 2.9 (better above the WL step)"].get(arm, 0),
                                                    pr.get("kept", "-"), pr.get("counted", "-"),
                                                    res["2.9: a rung stays (counted on 3 or more boards of PW-679, alone against r50)"].get(arm, "anchor")))
    md += ["", "| result vs L0 NEW | c3 won / lost | in c3 leak OLD->NEW (WL only) | in c3 leak OLD->NEW-N (WL only) | (a) won / lost | (b) won / lost | c1 lost | c2 lost |",
           "|---|---|---|---|---|---|---|---|"]
    for k, w in res["win_back vs L0 NEW"].items():
        md.append("| %s | %d / %d | %d (%d) | %d (%d) | %d / %d | %d / %d | %d | %d |" % (
            k, w["c3"]["won"], w["c3"]["lost"], w["c3"]["won in c3 leak OLD->NEW"], w["c3"]["won in c3 leak OLD->NEW (WL only there)"],
            w["c3"]["won in c3 leak OLD->NEW-N"], w["c3"]["won in c3 leak OLD->NEW-N (WL only there)"],
            w["a"]["won"], w["a"]["lost"], w["b"]["won"], w["b"]["lost"], len(w["c1 lost"]), len(w["c2 lost"])))
    md += ["", "c1 / c2 losers per result: %s" % json.dumps({k: {"c1": w["c1 lost"], "c1 with NEW repair": w["c1 lost, NEW used the S6 repair loop"],
                                                                  "c2": w["c2 lost"]} for k, w in res["win_back vs L0 NEW"].items()}), "",
           "S5 wall seconds per rung: %s; NEW board time sum %s s." % (json.dumps(res["S5 wall seconds per rung (sum over boards)"]),
                                                                    res["NEW board time, sum of time_s"]),
           "Relative price (mm): %s." % res["rel price mm (min / median / max, boards at 50)"], "",
           "| board | NEW vias / WL | r50 | r25 | r100 | rrel (mm) | F kept |", "|---|---|---|---|---|---|---|"]
    for x in per:
        def vw(arm):
            v = x.get(arm)
            return "%s / %.1f" % (v["vias"], v["wl"]) if v else "-"
        md.append("| %s | %s / %.1f | %s | %s | %s | %s (%s) | %s |" % (x["board"][:4], x["new"]["vias"], x["new"]["wl"], vw("r50"), vw("r25"),
                                                                    vw("r100"), vw("rrel"), "%.1f" % x["rel_mm"] if x["rel_mm"] else "-", x["kept"]))
    with open(a.md, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:30]))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="p8_rungs.py")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "one"):
        s = sp.add_parser(name)
        s.add_argument("new_set")
        s.add_argument("out")
        if name == "one":
            s.add_argument("id")
        else:
            s.add_argument("--ids")
            s.add_argument("--workers", type=int, default=24)
            s.add_argument("--timeout", type=float, default=3600.0)
        s.add_argument("--code", required=True)
        s.add_argument("--pcbr", required=True)
        s.add_argument("--env", action="append", default=[])
    s = sp.add_parser("report")
    s.add_argument("runs")
    s.add_argument("--sets", nargs=3, required=True)
    s.add_argument("--p8", required=True)
    s.add_argument("--code", required=True)
    s.add_argument("--list", required=True)
    s.add_argument("--score", required=True, help="directory holding P4's score.py")
    s.add_argument("--md", required=True)
    s.add_argument("--json")
    a = ap.parse_args(argv)
    return {"run": cmd_run, "one": cmd_one, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
