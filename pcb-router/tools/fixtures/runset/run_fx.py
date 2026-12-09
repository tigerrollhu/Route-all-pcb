"""FX-RUNSET: box/run_set.py's close step (JUDGE_MERGED 5.3), kinds (X14.c), counted line (X5.c), timeout defaults
(X14.3 / X14.f), env record (5.6) and scored-run setup (3.3-3.6, 1.8) against expected.json, written before the code.
No pipeline, pcbr or KiCad process runs.

  venv python -B -I tools/fixtures/runset/run_fx.py [--main D:\\fuether\\pcb-route] [--work DIR]
--main: a tree with router\\py (read only: run_set imports plat, bench and pipeline from there, as on the box).
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
RESULTS = []


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def wjson(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f)


def wjsonl(p, recs):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r) + "\n")


def rjsonl(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def main(argv):
    main_tree = argv[argv.index("--main") + 1] if "--main" in argv else r"D:\fuether\pcb-route"
    work = argv[argv.index("--work") + 1] if "--work" in argv else tempfile.mkdtemp(prefix="fx_runset_")
    sys.path.insert(0, os.path.join(main_tree, "router", "py"))
    sys.path.insert(0, os.path.join(ROOT, "box"))
    import run_set as RS
    # L item 1 (M05, RUN_RECORDS rule 6): the driver samples this machine's CPU before and during each job; the cases
    # below that run a stand-in Driver use a quiet stand-in sampler (run_fx_l.QUIET); run_fx_l tests the sampler itself
    sys.path.insert(0, HERE)
    import run_fx_l
    RS.SAMPLER = run_fx_l.QUIET
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    # close step
    C = exp["close"]
    root = os.path.join(work, "set1")
    q = os.path.join(work, "queue.json")
    wjson(q, [{"id": i, "pcb": os.path.join(work, i + ".kicad_pcb"), "layers": 2} for i in ("b1", "b2", "b3")])
    cfg = {"queue": q, "layers": None, "only": None, "only_file": None, "limit": None, "run_id": "R2"}
    wjson(os.path.join(root, "set.json"), cfg)
    wjsonl(os.path.join(root, "rows.jsonl"), [{"id": "b1", "unconnected": 0, "kinds": []}])
    wjsonl(os.path.join(root, "box_done_R2.jsonl"), [{"id": "b1", "error": None}])
    w1 = RS.close_set(root)
    rows = rjsonl(os.path.join(root, "rows.jsonl"))
    k7 = [r for r in rows if "missing board" in (r.get("kinds") or [])]
    case("close: first close writes kind-7 rows for", sorted(w1), C["first close writes kind-7 rows for"])
    case("close: kind-7 row keys", sorted(k7[0]) if k7 else None, C["kind-7 row keys"])
    case("close: kind-7 kinds", k7[0]["kinds"] if k7 else None, C["kind-7 kinds"])
    case("close: kind-7 crash", k7[0]["crash"] if k7 else None, C["kind-7 crash"])
    case("close: second close writes", RS.close_set(root), C["second close writes"])
    case("close: CLOSED.json written", os.path.exists(os.path.join(root, "CLOSED.json")), C["CLOSED.json written"])
    try:
        RS.refuse_closed(root)
        refused = False
    except SystemExit:
        refused = True
    case("close: start refuses a closed set", refused, C["start refuses a closed set"])
    # kinds
    K = exp["kinds"]
    r = RS.finish_kinds({"id": "x", "unconnected": 0, "backstop": ["S3"]})
    case("kinds: result row with a backstop", {"kinds": r["kinds"], "crash": r["crash"]}, K["result row with a backstop"])
    r = RS.finish_kinds({"id": "x", "error": "timeout", "kinds": ["timeout"], "bench_timed_out": True, "backstop": []})
    case("kinds: timeout row keeps its kind", {"kinds": r["kinds"], "crash": r["crash"]}, K["timeout row keeps its kind"])
    r = RS.finish_kinds({"id": "x", "error": "crash rc=-9 (no fresh row.json)", "crash": True, "kinds": ["crash"], "backstop": []},
                        mem_killed=True, cap=6.0, peak=7.25)
    w = K["memory kill"]
    case("kinds: memory kill", {"kinds": r["kinds"], "crash": r["crash"], "error_prefix": r["error"][:len(w["error_prefix"])],
                                "crash_cause": r.get("crash_cause")}, w)
    r = RS.finish_kinds(RS.driver_error_row("x", RuntimeError("boom"), "tb"))
    w = K["driver exception"]
    case("kinds: driver exception", {"kinds": r["kinds"], "crash": r["crash"], "error_prefix": r["error"][:len(w["error_prefix"])]}, w)
    le = RS.ledger_entry(r, {"mem_killed": False, "timed_out": False})
    case("kinds: ledger entry carries kinds", le.get("kinds") == ["error"], K["ledger entry carries kinds"])
    # counted line (X5.c)
    U = exp["counted"]
    root2 = os.path.join(work, "set2")
    wjsonl(os.path.join(root2, "rows.jsonl"), [
        {"id": "b1", "backstop": ["S3"], "fx_all4": True}, {"id": "b2", "backstop": [], "fx_all4": True},
        {"id": "b3", "backstop": [], "fx_all4": False}])
    with open(os.path.join(root2, "TABLE.md"), "w", encoding="utf-8") as f:
        f.write("# t\n\n| board | all4 |\n|---|---|\n| b1 | yes |\n| b2 | yes |\n| b3 | no |\n")
    res = RS.add_backstop_column(root2, evaluate=lambda bid, row: bool(row.get("fx_all4")))
    case("counted: result", {k: res.get(k) for k in U["result"]}, U["result"])
    md = open(os.path.join(root2, "TABLE.md"), encoding="utf-8").read()
    for s in U["line has"]:
        case("counted: line has %r" % s, s in md, True)
    for s in U["line has not"]:
        case("counted: line has not %r" % s, s in md, False)
    case("timeouts from pipeline.py's constants", list(RS.default_timeouts()), exp["timeouts from pipeline.py's constants"])
    root3 = os.path.join(work, "set3")
    wjson(os.path.join(root3, "set.json"), dict(cfg, run_id="R3"))
    wjsonl(os.path.join(root3, "box_done_R3.jsonl"), [
        {"id": "b1", "error": "x", "kinds": ["crash"]}, {"id": "b2", "error": "y", "kinds": ["timeout"]},
        {"id": "b3", "error": "z", "kinds": ["error"]}])
    case("status counts read kinds", RS.status_dict(root3).get("kinds"), exp["status counts read kinds"])
    E = exp["env_pcbr"]
    case("env_pcbr", RS.pcbr_env(E["in"], E["extra"]), E["out"])
    S = exp["scored"]
    case("scored: workers 2 refused", bool(RS.scored_problems(2, "J.json", "P.json")), S["workers 2 refused"])
    case("scored: workers 1 accepted", RS.scored_problems(1, "J.json", "P.json") == [], S["workers 1 accepted"])
    case("scored: JENV without a pin refused", bool(RS.scored_problems(1, "J.json", None)), S["JENV without a pin refused"])
    t = RS.command_template({"pcbr": "/b/pcbr", "env": {"PCBR_SEED0": "1"}}, "/s", 0,
                            {"PCBR_KICAD_JOBDIR": "/s/kcfg/b1/board", "XDG_CONFIG_HOME": "/s/kcfg/b1/board/config",
                             "XDG_CACHE_HOME": "/s/kcfg/b1/board/cache", "PCB_JENV": "/s/JENV.json"}, is_win=False)
    for s in S["job command carries"]:
        case("scored: job command carries %r" % s, s in t, True)
    case("scored: job command has no per-worker kcfg", "kcfg/w0" not in t.replace("\\", "/"), S["job command has no per-worker kcfg"])
    # M15 (JM:234, J-A-31): start re-measures every 3.2 item against JENV.json (jenv.remeasure, tested in FX-ENV and,
    # through the drivers, FX-REJUDGE); each job's box_meta line records kicad_cli
    import inspect
    case("M15: scored_setup re-measures JENV.json", ".remeasure(" in inspect.getsource(RS.scored_setup),
         S["M15: start's scored setup re-measures JENV.json (jenv.remeasure)"])
    case("M15: start_job records kicad_cli", "kicad_cli_record(" in inspect.getsource(RS.Driver.start_job),
         S["M15: each scored job's box_meta line records kicad_cli (jenv.kicad_cli_record)"])
    # RULES_GAPS 18:18 (the run records the language), coordinator 22:23 (the pin's name, kicad_language)
    rl = getattr(RS, "row_language", None)
    case("scored: row_language", [rl({"kcfg": {"judge": {"kicad_language": "L1"}, "board": {"kicad_language": "L2"}}}),
                                  rl({"kcfg": {"judge": {}}}), rl({})] if rl else None,
         S["row kicad_language: a scored job's judge copy's; a copy with none; an unscored row"])
    # M15 part c (RUN_RECORDS.md rules 1-2; JM 5.6 M15 addition; JM 3.4): every job's run record boards/<id>/RUNARGS.json,
    # written through pipeline.run_one_lockfair's run_record callback before the board's process starts. A stand-in
    # pipeline module calls the callback as the router does; nothing is started.
    RR = exp["run records (M15 part c)"]
    import types
    root4 = os.path.join(work, "set4")
    pcbr4 = os.path.join(work, "bin", "pcbr")
    os.makedirs(os.path.dirname(pcbr4), exist_ok=True)
    with open(pcbr4, "w", encoding="utf-8") as f:
        f.write("pcbr stand-in\n")
    wjson(os.path.join(root4, "set.json"), {"workers": 1, "mem_frac": 0.85, "run_id": "R4", "timeout": 60, "timeout_hard": 60,
                                            "threads": 2, "pcbr": pcbr4, "env": {}, "mem_hard_gb": 6.0, "mem_pw_gb": 2.0,
                                            "mem_action": "kill"})
    calls = []

    def stub_run_one(b, run_root, tmpl, threads, timeout, run_record=None):
        wd = os.path.join(run_root, "boards", b["id"])
        os.makedirs(wd, exist_ok=True)
        cmd = tmpl.format(py=sys.executable, router="R", pcb=b["pcb"], dir=wd, id=b["id"], threads=threads)
        env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        if run_record is not None:
            run_record(cmd=cmd, argv=RS.plat.argv(cmd), cwd=os.getcwd(), env=env, wd=wd)
        calls.append({"cb": run_record is not None, "before": os.path.exists(os.path.join(wd, "RUNARGS.json")), "cmd": cmd})
        return {"id": b["id"], "unconnected": 0, "kinds": [], "backstop": []}
    stub = types.ModuleType("pipeline")
    stub.run_one_lockfair = stub_run_one
    saved_pl = sys.modules.get("pipeline")
    sys.modules["pipeline"] = stub
    try:
        RS.Driver(root4).work({"id": "b1", "pcb": os.path.join(work, "b1.kicad_pcb"), "layers": 2}, 0)
    except Exception as ex:  # noqa: BLE001  (before the code: the driver has no record to write)
        print("note: Driver.work raised %r" % (ex,))
    finally:
        if saved_pl is not None:
            sys.modules["pipeline"] = saved_pl
        else:
            sys.modules.pop("pipeline", None)
    c0 = calls[0] if calls else {}
    rec = {}
    rp4 = os.path.join(root4, "boards", "b1", "RUNARGS.json")
    if os.path.exists(rp4):
        with open(rp4, encoding="utf-8") as f:
            rec = json.load(f)
    case("M15c: the callback was given", c0.get("cb"), RR["the callback was given"])
    case("M15c: RUNARGS.json written before the board's process", c0.get("before"), RR["RUNARGS.json written before the board's process"])
    case("M15c: record keys", sorted(rec), RR["keys"])
    case("M15c: id, slot, timeout_s", [rec.get("id"), rec.get("slot"), rec.get("timeout_s")], RR["id, slot, timeout_s"])
    import hashlib

    def h(p):
        if not os.path.isfile(p):
            return None
        with open(p, "rb") as g:
            return hashlib.sha256(g.read()).hexdigest()
    case("M15c: cmd, exe, script, pcbr", bool(rec) and rec.get("cmd") == c0.get("cmd")
         and rec.get("exe") == {"path": sys.executable, "sha256": h(sys.executable)}
         and rec.get("script") == {"path": RS.PIPELINE, "sha256": h(RS.PIPELINE)}
         and rec.get("pcbr") == {"path": pcbr4, "sha256": h(pcbr4)},
         RR["cmd is the board's command; exe this python; script pipeline.py; pcbr the set's"])
    case("M15c: env OMP_NUM_THREADS", (rec.get("env") or {}).get("OMP_NUM_THREADS"), RR["env: the process's OMP_NUM_THREADS"])
    case("M15c: an unscored job's job_dir, kcfg, environment_id", [rec.get("job_dir"), rec.get("kcfg"), rec.get("environment_id")]
         if rec else None, RR["an unscored job: job_dir, kcfg and environment_id null"])
    rq = getattr(RS, "require_run_record", None)

    def refused_by(fn):
        m = types.ModuleType("pipeline")
        m.run_one_lockfair = fn
        try:
            rq(m)
            return False
        except SystemExit:
            return True
    case("M15c: router check", [refused_by(lambda b, r, t, th, to: None), refused_by(stub_run_one)] if rq else None,
         RR["a router without run_record refused, one with it accepted"])
    case("M15c: Driver.run checks the router", "require_run_record(" in inspect.getsource(RS.Driver.run),
         RR["Driver.run checks the router before any board"])
    src_start = inspect.getsource(RS.cmd_start)
    case("M15c: start writes driver.RUNARGS.jsonl before the driver", "driver.RUNARGS.jsonl" in src_start
         and src_start.find("driver.RUNARGS.jsonl") < src_start.find("subprocess.Popen("),
         RR["start writes driver.RUNARGS.jsonl before launching the driver"])
    # coordinator 23:49 item 2: the router's KicadRunStop (kicad_step.STOP_RC 79) stops the set; stand-in pipeline and
    # kicad_step modules, nothing is started. Driver.run runs in a thread: before the code a stop that escapes work()
    # leaves the board running for ever, so the fixture stops the driver after 20 s and records "hung"
    RS5 = exp["run stop (KicadRunStop)"]
    import threading
    root5 = os.path.join(work, "set5")
    q5 = os.path.join(work, "queue5.json")
    wjson(q5, [{"id": i, "pcb": os.path.join(work, i + ".kicad_pcb"), "layers": 2} for i in ("b1", "b2", "b3")])
    wjson(os.path.join(root5, "set.json"), {"workers": 1, "mem_frac": 0.85, "run_id": "R5", "timeout": 60, "timeout_hard": 60,
                                            "threads": 2, "pcbr": pcbr4, "env": {}, "mem_hard_gb": 6.0, "mem_pw_gb": 2.0,
                                            "mem_action": "kill", "queue": q5, "layers": None, "only": None,
                                            "only_file": None, "limit": None, "redo": False})

    class StubStop(BaseException):
        step_record = None

        def __init__(self, cause, text, step=None, where=None):
            BaseException.__init__(self, text)
            self.cause, self.text, self.step, self.where = cause, text, step, where

        def record(self):
            return {"stop": self.cause, "step": self.step, "where": self.where, "text": self.text}
    started5 = []

    def stub_run5(b, run_root, tmpl, threads, timeout, run_record=None):
        started5.append(b["id"])
        if b["id"] == "b2":
            raise StubStop("env_refused", "KicadEnvRefused: kicad_env refused: the language in force is not JENV.json's",
                           "ref", "S0j")
        os.makedirs(os.path.join(run_root, "boards", b["id"]), exist_ok=True)
        return {"id": b["id"], "unconnected": 0, "kinds": [], "backstop": []}
    pl5 = types.ModuleType("pipeline")
    pl5.run_one_lockfair = stub_run5
    ks5 = types.ModuleType("kicad_step")
    ks5.KicadRunStop, ks5.STOP_RC = StubStop, 79
    saved5 = {k: sys.modules.get(k) for k in ("pipeline", "kicad_step")}
    sys.modules["pipeline"], sys.modules["kicad_step"] = pl5, ks5
    out5 = {}
    try:
        d5 = RS.Driver(root5)

        def go():
            try:
                out5["rc"] = d5.run()
            except BaseException as ex:  # noqa: BLE001
                out5["rc"] = "raised %s" % type(ex).__name__
        # Line 53 (coordinator 11-18 06:2x): the driver runs in this (the main) thread, as on the box, where Driver.run
        # installs SIGHUP / SIGTERM handlers (main thread only); a watchdog thread stops it after 20 s ("hung", as
        # before) and ends the fixture 30 s later if it has not returned; the fixture's handlers are put back after
        import signal
        sigs5 = [s for s in (getattr(signal, "SIGHUP", None), signal.SIGTERM) if s is not None]
        before5 = {s: signal.getsignal(s) for s in sigs5}
        hung5 = []

        def stop5():
            hung5.append(1)
            with d5.lock:
                d5.stop = True
                d5.running.clear()
                d5.cond.notify_all()

        def kill5():
            print("FAIL run stop: the driver did not return 30 s after the watchdog's stop: the fixture ends here", flush=True)
            os._exit(3)
        t5a, t5b = threading.Timer(20, stop5), threading.Timer(50, kill5)
        t5a.daemon = t5b.daemon = True
        t5a.start()
        t5b.start()
        try:
            go()
        finally:
            t5a.cancel()
            t5b.cancel()
            for s, h in before5.items():
                signal.signal(s, h)
        if hung5:
            out5["rc"] = "hung"
    except Exception as ex:  # noqa: BLE001
        out5["rc"] = "raised %r" % (ex,)
    finally:
        for k, v in saved5.items():
            if v is not None:
                sys.modules[k] = v
            else:
                sys.modules.pop(k, None)
    case("run stop: the driver's return code", out5.get("rc"), RS5["the driver's return code"])
    case("run stop: boards started", started5, RS5["boards started"])
    case("run stop: rows.jsonl ids", [r.get("id") for r in rjsonl(os.path.join(root5, "rows.jsonl"))]
         if os.path.exists(os.path.join(root5, "rows.jsonl")) else [], RS5["rows.jsonl ids"])
    led5 = rjsonl(os.path.join(root5, "box_done_R5.jsonl")) if os.path.exists(os.path.join(root5, "box_done_R5.jsonl")) else []
    case("run stop: ledger finished ids", [x["id"] for x in led5 if "id" in x], RS5["ledger: finished ids"])
    sl = [x for x in led5 if "run_stop" in x]
    case("run stop: ledger stop line keys", sorted(sl[0]) if sl else None, RS5["ledger: the stop line's keys"])
    case("run stop: ledger stop", {k: sl[0]["run_stop"].get(k) for k in ("stop", "board", "step", "where")} if sl else None,
         RS5["ledger: the stop"])
    rs5 = os.path.join(root5, "RUN_STOP.json")
    j5 = json.load(open(rs5, encoding="utf-8")) if os.path.exists(rs5) else {}
    case("run stop: RUN_STOP.json", {"run_id": j5.get("run_id"), "rc": j5.get("rc"), "stop": (j5.get("stop") or {}).get("stop"),
                                     "board": (j5.get("stop") or {}).get("board"),
                                     "rows_not_written": j5.get("rows_not_written")} if j5 else None, RS5["RUN_STOP.json"])
    case("run stop: no DONE.json, CLOSED.json, TABLE.md",
         [os.path.exists(os.path.join(root5, n)) for n in ("DONE.json", "CLOSED.json", "TABLE.md")],
         RS5["DONE.json, CLOSED.json, TABLE.md written"])
    case("run stop: status state", RS.status_dict(root5).get("state"), RS5["status state"])
    try:
        crc = RS.cmd_close(types.SimpleNamespace(root=root5, set=None))
    except BaseException as ex:  # noqa: BLE001
        crc = "raised %s" % type(ex).__name__
    case("run stop: close refuses a stopped set", crc == 1 and not os.path.exists(os.path.join(root5, "CLOSED.json")),
         RS5["close refuses a stopped set"])
    plan_cases(RS, exp["plan register (M14)"], work, pcbr4, argv)
    try:
        run_fx_l.l_cases(RS, work, case)   # L item 1: M04, M05, M02 (expected_l.json)
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        case("L item 1 cases ran to the end", repr(ex), None)
    try:
        k_fill1_cases(RS, exp.get("K s0_fill1 (A2 (a))") or {}, work)   # K: PCBR_S0_FILL1, JUDGE_MERGED A2 (a)
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        case("K s0_fill1 cases ran to the end", repr(ex), None)
    bad = [x for x in RESULTS if not x[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-RUNSET %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad), work))
    return 1 if bad else 0


def k_fill1_cases(RS, KF, work):
    """K, PCBR_S0_FILL1 (JUDGE_MERGED A2 (a): "A scored run leaves it unset, unless it is the look's declared switch,
    recorded in set.json. The pin and confirmation jobs run with it unset."). The declaration is the plan's text (the
    table plan or the gate text, committed, its sha256 in set.json) naming PCBR_S0_FILL1=<the value in force>."""
    import hashlib
    import inspect
    d = os.path.join(work, "k_fill1")
    os.makedirs(d)

    def plan(name, text):
        p = os.path.join(d, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        with open(p, "rb") as f:
            return p, hashlib.sha256(f.read()).hexdigest()
    p_no, s_no = plan("plan_no.md", "# look L9\nArms: off / on, PCBR_NECKS=0 on the on arm.\n")
    p_yes, s_yes = plan("plan_yes.md", "# look L9\nDeclared switch: PCBR_S0_FILL1=1 on both arms.\n")
    p_10, s_10 = plan("plan_10.md", "# look L9\nDeclared switch: PCBR_S0_FILL1=10.\n")

    def f(env, p, s, scored):
        try:
            blk, prob = RS.s0_fill1(env, p, s, scored)
            return {"block": blk, "problem": bool(prob)}
        except Exception as ex:  # noqa: BLE001  (before the code: no such function)
            return "raised %r" % (ex,)
    on = {"PCBR_S0_FILL1": "1"}
    case("K1 s0_fill1: an unscored run records the switch, no problem", f(on, p_no, s_no, False),
         KF.get("K1 unscored, PCBR_S0_FILL1=1, the plan does not name it"))
    case("K2 s0_fill1: a scored run with an undeclared PCBR_S0_FILL1 is refused", f(on, p_no, s_no, True),
         KF.get("K2 scored, PCBR_S0_FILL1=1, the plan does not name it"))
    case("K3 s0_fill1: a scored run whose plan declares PCBR_S0_FILL1=1", f(on, p_yes, s_yes, True),
         KF.get("K3 scored, PCBR_S0_FILL1=1, the plan names PCBR_S0_FILL1=1"))
    case("K4 s0_fill1: the plan's bytes are not set.json's (sha256): not declared", f(on, p_yes, s_no, True),
         KF.get("K4 scored, the plan names it but its sha256 is not the recorded one"))
    case("K5 s0_fill1: the value in force is not the declared one", f({"PCBR_S0_FILL1": "0"}, p_yes, s_yes, True),
         KF.get("K5 scored, PCBR_S0_FILL1=0 in force, the plan names PCBR_S0_FILL1=1"))
    case("K6 s0_fill1: PCBR_S0_FILL1=10 in the plan does not declare 1", f(on, p_10, s_10, True),
         KF.get("K6 scored, PCBR_S0_FILL1=1 in force, the plan names PCBR_S0_FILL1=10"))
    case("K7 s0_fill1: not in force", f({"PCBR_NECKS": "0"}, p_no, s_no, True), KF.get("K7 scored, no PCBR_S0_FILL1"))

    def driver(name, p, s):
        r = os.path.join(d, name)
        wjson(os.path.join(r, "set.json"), {"workers": 1, "mem_frac": 0.85, "run_id": "RK", "jenv": "J.json",
                                             "env_pcbr": dict(on), "plan": p, "plan_sha256": s})
        try:
            RS.Driver(r)
            return "built"
        except SystemExit as ex:
            return "refused" + (" (A2)" if "A2" in str(ex) else "")
        except Exception as ex:  # noqa: BLE001
            return "raised %s" % type(ex).__name__
    case("K8 the driver (run_set run, the pool's jobs) refuses a scored set.json with an undeclared PCBR_S0_FILL1",
         {"undeclared": driver("drv_no", p_no, s_no), "declared": driver("drv_yes", p_yes, s_yes)},
         KF.get("K8 Driver(root) on a scored set.json: undeclared, declared"))
    try:
        src = inspect.getsource(RS.cmd_start)
    except Exception:  # noqa: BLE001
        src = ""
    case("K9 start records set.json s0_fill1 and refuses before the set is written",
         {"calls s0_fill1": "s0_fill1(" in src, "records it": 'cfg["s0_fill1"]' in src,
          "before set.json": 0 <= src.find("s0_fill1(") < src.find("jdump(sp, cfg)")},
         KF.get("K9 cmd_start"))
    mp = os.path.join(d, "pins", "REF_PIN_PX.json")
    wjson(mp, {"pin_id": "PX", "set": "fx", "boards": {}, "built": {"pin_id": "PX", "switches": {"PCBR_S0_FILL1": "1"}}})
    mq = os.path.join(d, "pins2", "REF_PIN_PY.json")
    wjson(mq, {"pin_id": "PY", "set": "fx", "boards": {}, "built": {"pin_id": "PY", "switches": {}}})
    wjson(os.path.join(d, "pins2", "REF_PIN_PY.confirm.fx-pack-2.json"),
          {"pin_id": "PY", "where": "confirm", "switches": {"PCBR_S0_FILL1": "1"}, "result": "confirmed"})
    mr = os.path.join(d, "pins3", "REF_PIN_PZ.json")
    wjson(mr, {"pin_id": "PZ", "set": "fx", "boards": {}, "built": {"pin_id": "PZ", "switches": {"PCBR_NECKS": "0"}}})

    def pp(p):
        try:
            return bool(RS.pin_fill1_problems(p, json.load(open(p, encoding="utf-8"))))
        except Exception as ex:  # noqa: BLE001
            return "raised %r" % (ex,)
    try:
        ss = inspect.getsource(RS.scored_setup)
    except Exception:  # noqa: BLE001
        ss = ""
    case("K10 a scored run refuses a pin built, or confirmed, with PCBR_S0_FILL1 (A2 (a): those jobs run with it unset)",
         {"built with it": pp(mp), "a confirmation with it": pp(mq), "another switch": pp(mr),
          "scored_setup checks it": "pin_fill1_problems(" in ss},
         KF.get("K10 pin_fill1_problems and scored_setup"))


def refused(fn):
    """-> (True, text) when fn raises SystemExit, (False, what happened) otherwise."""
    try:
        fn()
        return False, "returned"
    except SystemExit as ex:
        return True, str(ex)
    except Exception as ex:  # noqa: BLE001  (before the code: no such function)
        return False, "raised %r" % (ex,)


def plan_cases(RS, PR, work, pcbr, argv):
    """M14: the plan register (AUDIT_MERGED M14, final JM 5.1; coordinator ~23:33). Stand-ins; no driver is launched:
    the one cmd_start call is a scored start without --plan, refused before anything is checked against the machine."""
    import hashlib
    import inspect
    import subprocess
    import types
    w = os.path.join(work, "plan")
    os.makedirs(w, exist_ok=True)
    q = os.path.join(w, "queue6.json")
    wjson(q, [{"id": i, "pcb": os.path.join(w, i + ".kicad_pcb"), "layers": 2} for i in ("b1", "b2", "b3")])
    for i in ("b1", "b2", "b3"):
        with open(os.path.join(w, i + ".kicad_pcb"), "w", encoding="utf-8") as f:
            f.write("(kicad_pcb)\n")
    ns = types.SimpleNamespace(
        queue=q, set=None, root=os.path.join(w, "s_noplan"), pcbr=pcbr, workers=1, threads=2, layers=None, only=None,
        only_file=None, limit=None, redo=False, from_stage=None, limits=None, timeout=60, timeout_hard=60,
        jenv=os.path.join(w, "J_absent.json"), pin=os.path.join(w, "P_absent.json"), pin_root=None, template=None, fr=None,
        results=None, title=None, mem_hard=6.0, mem_pw=2.0, mem_frac=0.85, mem_action="kill", restart=False, force=False,
        env=[], plan=None, rerun_of=None, rerun_cause=None)
    ok, txt = refused(lambda: RS.cmd_start(ns))
    case("M14: a scored start without --plan is refused", ok and "--plan" in txt,
         PR["a scored start without --plan is refused (cmd_start, before anything is launched)"])
    plan = os.path.join(w, "PLAN_T1.json")
    wjson(plan, {"table": "T1", "sets": ["setA"]})
    pp = getattr(RS, "plan_problems", None)
    case("M14: plan_problems, accepted", [pp("J.json", plan, None, None), pp(None, None, None, None)] if pp else None,
         PR["plan_problems: scored with a plan; unscored without one"])
    vf = os.path.join(w, "valid_fail.json")
    wjson(vf, {"verdict": "FAIL", "checks": {}})
    vp = os.path.join(w, "valid_pass.json")
    wjson(vp, {"verdict": "PASS", "checks": {}})
    case("M14: plan_problems, refused",
         [bool(pp(None, plan, vf, None)), bool(pp(None, os.path.join(w, "absent.json"), None, None)),
          bool(pp(None, None, vf, "cause"))] if pp else None,
         PR["plan_problems: --rerun-of without --rerun-cause; a plan file that does not exist; --rerun-of without --plan"])
    reg = os.path.join(w, "data", "runs", "PLAN_RUNS.jsonl")
    rootA, rootB, rootC = (os.path.join(w, n) for n in ("setA", "setB", "setC"))
    own = getattr(RS, "PLAN_RUNS", "PLAN_RUNS.jsonl")

    def regs(root):
        return [reg, os.path.join(root, own)]
    boards = [{"id": i, "pcb": os.path.join(w, i + ".kicad_pcb"), "layers": 2} for i in ("b1", "b2", "b3")]
    cfgA = {"run_id": "RA1", "commit": "c0ffee", "tag": "tagX", "pcbr_sha256": "pcbr1", "queue_sha256": "queue1",
            "environment_id": "env1", "pin": {"id": "PIN1"}}

    def stand_in_commit(p):
        return "c-stand-in"
    pl = getattr(RS, "plan_line", None)
    pw = getattr(RS, "plan_write", None)

    def line(cfg, root, bl, resume, rerun_of=None, cause=None, registers=None):
        return pl(plan, cfg, root, bl, resume, rerun_of=rerun_of, rerun_cause=cause,
                  registers=regs(root) if registers is None else registers, commit_of=stand_in_commit)
    l1 = None
    try:
        l1 = line(cfgA, rootA, boards, False)
        pw(l1, rootA, reg)
    except BaseException as ex:  # noqa: BLE001
        print("note: plan_line / plan_write raised %r" % (ex,))
    want = PR["first start's line"]
    case("M14: line keys", sorted(l1) if l1 else None, PR["line keys"])
    case("M14: first start's line", {k: l1.get(k) for k in want} if l1 else None, want)
    with open(plan, "rb") as f:
        psha = hashlib.sha256(f.read()).hexdigest()
    isha = hashlib.sha256("".join(i + "\n" for i in ("b1", "b2", "b3")).encode("utf-8")).hexdigest()
    case("M14: plan, plan_sha256, ids_sha256, root",
         bool(l1) and l1.get("plan") == os.path.abspath(plan) and l1.get("plan_sha256") == psha
         and l1.get("ids_sha256") == isha and l1.get("root") == os.path.abspath(rootA),
         PR["plan, plan_sha256, ids_sha256 and root are the plan file's path and sha256, the id list's sha256 and the set root"])

    def lines(p):
        return rjsonl(p) if os.path.exists(p) else []
    case("M14: the line is in both registers, once", bool(l1) and lines(reg) == [l1] and lines(regs(rootA)[1]) == [l1],
         PR["the line is in both registers, once"])
    l2 = None
    try:
        l2 = line(cfgA, rootA, boards, True)
        pw(l2, rootA, reg)
    except BaseException as ex:  # noqa: BLE001
        print("note: a resume raised %r" % (ex,))
    case("M14: a resume", bool(l2) and l2.get("resume") is True and len(lines(reg)) == 2 and len(lines(regs(rootA)[1])) == 2,
         PR["a resume of that set: accepted, resume true, both registers have two lines"])
    ok, txt = refused(lambda: line(dict(cfgA, run_id="RB1"), rootB, boards, False))
    case("M14: a second set root, same plan and boards", ok and "unplanned" in txt,
         PR["a second set root, same plan and boards: refused as unplanned"])
    ok, txt = refused(lambda: line(dict(cfgA, run_id="RA2"), rootA, boards, False))
    case("M14: a --restart of the same set", ok, PR["a --restart of the same set under the same plan: refused"])
    ok, txt = refused(lambda: line(dict(cfgA, run_id="RA3"), rootA, boards, False,
                                   registers=[os.path.join(w, "data2", "PLAN_RUNS.jsonl"), regs(rootA)[1]]))
    case("M14: the set's own register alone refuses it", ok,
         PR["the set's own register alone refuses it (a set pulled back to a machine whose register lacks it)"])
    ok, txt = refused(lambda: line(dict(cfgA, run_id="RC1"), rootC, boards[:1], False))
    case("M14: same plan, another board list", not ok and txt == "returned", PR["same plan, another board list: accepted"])
    ok, txt = refused(lambda: line(dict(cfgA, run_id="RB1"), rootB, boards, False, rerun_of=vp, cause="x"))
    case("M14: --rerun-of a PASS valid.json", ok, PR["--rerun-of a valid.json whose verdict is PASS: refused"])
    ok, txt = refused(lambda: line(cfgA, rootA, boards, True, rerun_of=vf, cause="x"))
    case("M14: --rerun-of on a resume", ok, PR["--rerun-of on a resume: refused"])
    cause = "the box ran out of memory (stand-in)"
    l3 = None
    try:
        l3 = line(dict(cfgA, run_id="RB1"), rootB, boards, False, rerun_of=vf, cause=cause)
    except BaseException as ex:  # noqa: BLE001
        print("note: a rerun raised %r" % (ex,))
    ro = (l3 or {}).get("rerun_of") or {}
    with open(vf, "rb") as f:
        vsha = hashlib.sha256(f.read()).hexdigest()
    case("M14: --rerun-of a FAIL valid.json", {"run_id": ro.get("run_id"), "root is the first run's": ro.get("root") == os.path.abspath(rootA),
                                               "valid_json is the file": ro.get("valid_json") == os.path.abspath(vf),
                                               "valid_sha256 is its sha256": ro.get("valid_sha256") == vsha, "cause": ro.get("cause")} if l3 else None,
         PR["--rerun-of a FAIL valid.json: accepted; rerun_of names the first run"])
    # plan_commit on a scratch repository (git: --git, else PCBR_GIT, else the PC's portable git)
    git = argv[argv.index("--git") + 1] if "--git" in argv else (
        os.environ.get("PCBR_GIT") or r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe")
    os.environ["PCBR_GIT"] = git
    repo = os.path.join(w, "repo")
    os.makedirs(repo, exist_ok=True)
    pc = getattr(RS, "plan_commit", None)
    got = None
    try:
        def g(*args):
            return subprocess.run([git, "-C", repo, "-c", "user.name=fx", "-c", "user.email=fx@fx.invalid"] + list(args),
                                  capture_output=True, text=True, timeout=60, check=True).stdout.strip()
        g("init", "-q")
        p1 = os.path.join(repo, "PLAN_C.json")
        with open(p1, "w", encoding="utf-8", newline="\n") as f:
            f.write('{"table": "C"}\n')
        g("add", "PLAN_C.json")
        g("commit", "-q", "-m", "plan")
        head = g("rev-parse", "HEAD")
        r1 = pc(p1) if pc else "no plan_commit"
        with open(p1, "a", encoding="utf-8", newline="\n") as f:
            f.write(" \n")
        r2 = pc(p1) if pc else "no plan_commit"
        p3 = os.path.join(repo, "PLAN_U.json")
        with open(p3, "w", encoding="utf-8", newline="\n") as f:
            f.write("{}\n")
        r3 = pc(p3) if pc else "no plan_commit"
        r4 = pc(plan) if pc else "no plan_commit"
        got = [r1 == head, r2, r3, r4]
    except Exception as ex:  # noqa: BLE001
        print("note: plan_commit cases raised %r" % (ex,))
    case("M14: plan_commit", got, PR["plan_commit: committed file, changed file, untracked file, file outside a repo"])
    prp = getattr(RS, "plan_register_path", None)
    case("M14: the machine register", bool(prp) and prp() == RS.plat.data("runs", "PLAN_RUNS.jsonl"),
         PR["the machine register is plat.data('runs', 'PLAN_RUNS.jsonl')"])
    case("M14: RUN_KEYS has plan_sha256", "plan_sha256" in RS.RUN_KEYS, PR["RUN_KEYS has plan_sha256 (a resume needs the same plan)"])
    sm = inspect.getsource(RS.main)
    case("M14: start's arguments", all(x in sm for x in ('"--plan"', '"--rerun-of"', '"--rerun-cause"')),
         PR["start takes --plan, --rerun-of, --rerun-cause"])
    ss = inspect.getsource(RS.cmd_start)
    i_pp, i_pl, i_mv, i_pw, i_po = (ss.find(x) for x in ("plan_problems(", "plan_line(", '".prev"', "plan_write(", "subprocess.Popen("))
    case("M14: cmd_start's order", min(i_pp, i_pl, i_mv, i_pw, i_po) >= 0 and i_pp < i_pl < i_mv and i_pw < i_po,
         PR["cmd_start: plan_problems with the other problems, plan_line before any marker moves, plan_write before the launch"])
    arm_cases(RS, PR["one run, several arms (R2-15, R2-16)"], w, boards, cfgA, stand_in_commit, vf, sm, ss)


def arm_cases(RS, AR, w, boards, cfgA, commit_of, vf, sm, ss):
    """R2-15 / R2-16 (coordinator 11-17 01:1x): one run of a plan with several set dirs (arms)."""
    import hashlib
    reg = os.path.join(w, "data", "runs", "PLAN_RUNS.jsonl")
    own = getattr(RS, "PLAN_RUNS", "PLAN_RUNS.jsonl")
    pl, pw = RS.plan_line, RS.plan_write

    def mkplan(name):
        p = os.path.join(w, name)
        wjson(p, {"table": name})
        return p
    p2 = mkplan("PLAN_T2.json")
    A, B, C, D, Z = (os.path.join(w, "arm_" + n) for n in "ABCDZ")

    def line(root, rid, roots, resume=False, rerun_of=None, cause=None, plan=p2, write=True):
        ln = pl(plan, dict(cfgA, run_id=rid), root, boards, resume, rerun_of=rerun_of, rerun_cause=cause,
                registers=[reg, os.path.join(root, own)], commit_of=commit_of, run_roots=roots)
        if write:
            pw(ln, root, reg)
        return ln

    def tried(fn):
        try:
            return fn(), ""
        except SystemExit as ex:
            return None, "refused: %s" % ex
        except Exception as ex:  # noqa: BLE001  (before the code: plan_line takes no run_roots)
            return None, "raised %r" % (ex,)
    la, why = tried(lambda: line(A, "RA", [B, A]))
    if why:
        print("note: arm A: %s" % why)
    want_roots = sorted((os.path.abspath(A), os.path.abspath(B)), key=os.path.normcase)
    case("R2-15: arm A", bool(la) and la.get("plan_run") == "RA" and la.get("arm_of") is None and la.get("run_roots") == want_roots,
         AR["arm A of a two-arm run (run_roots [A, B]): accepted; plan_run = its run_id, arm_of null, run_roots = the two set "
            "roots, absolute, sorted"])
    lb, why = tried(lambda: line(B, "RB", [A, B]))
    if why:
        print("note: arm B: %s" % why)
    case("R2-15: arm B", bool(la) and bool(lb) and lb.get("arm_of") == {"run_id": "RA", "root": la.get("root"), "t": la.get("t")}
         and lb.get("plan_run") == "RA" and lb.get("rerun_of") is None and lb.get("run_roots") == want_roots,
         AR["arm B with the same run_roots: accepted; arm_of = arm A's start (run_id, root, t), plan_run = arm A's, rerun_of = "
            "arm A's (null)"])
    ok, txt = refused(lambda: line(Z, "RZ", [Z], write=False))
    case("R2-15: a root outside the run", ok and "unplanned" in txt,
         AR["a root outside the run's run_roots, same plan and boards: refused as unplanned"])
    ok, txt = refused(lambda: line(B, "RB2", [A, B], write=False))
    case("R2-15: arm B again", ok, AR["arm B again (not a resume) after it started: refused"])
    p3 = mkplan("PLAN_T3.json")
    E, F, G, H = (os.path.join(w, "arm_" + n) for n in "EFGH")
    le, why = tried(lambda: line(E, "RE", [E, F], plan=p3))
    if why:
        print("note: arm E: %s" % why)
    r1 = refused(lambda: line(F, "RF", [F], plan=p3, write=False))[0]
    r2 = refused(lambda: line(F, "RF", [E, F, G], plan=p3, write=False))[0]
    case("R2-15: other run_roots", [bool(le) and r1, bool(le) and r2],
         AR["an arm declaring other run_roots than the run's ([B] alone; [A, B, C]): refused"])
    ok, txt = refused(lambda: line(Z, "RZ", [A, B], write=False))
    case("R2-15: root not in its own run_roots", ok, AR["a start whose root is not in its own run_roots: refused"])
    ok, txt = refused(lambda: line(F, "RF", [E, F], plan=p3, rerun_of=vf, cause="x", write=False))
    case("R2-15: joining with --rerun-of", bool(le) and ok, AR["arm B joining with --rerun-of: refused"])
    lr, why = tried(lambda: line(B, "RB", [A, B], resume=True))
    if why:
        print("note: resume of arm B: %s" % why)
    case("R2-15: a resume of arm B", bool(lr) and bool(lb) and lr.get("resume") is True and lr.get("plan_run") == lb.get("plan_run")
         and lr.get("arm_of") == lb.get("arm_of") and lr.get("run_roots") == lb.get("run_roots"),
         AR["a resume of arm B: accepted; plan_run, arm_of and run_roots are arm B's start's"])
    ok, txt = refused(lambda: line(G, "RG", [G], plan=p3, resume=True, write=False))
    case("R2-15: a resume with no start", ok, AR["a resume of a root with no start under the plan: refused"])
    cause = "arm B's driver died (stand-in)"
    lc, why = tried(lambda: line(C, "RC", [C, D], rerun_of=vf, cause=cause))
    if why:
        print("note: rerun arm C: %s" % why)
    ld, why = tried(lambda: line(D, "RD", [D, C]))
    if why:
        print("note: rerun arm D: %s" % why)
    with open(vf, "rb") as f:
        vsha = hashlib.sha256(f.read()).hexdigest()
    ro = (lc or {}).get("rerun_of") or {}
    case("R2-15: the rerun of a two-arm run",
         bool(lc) and bool(ld) and ro.get("run_id") == "RA" and ro.get("root") == os.path.abspath(A) and ro.get("plan_run") == "RA"
         and ro.get("run_roots") == want_roots and ro.get("valid_json") == os.path.abspath(vf) and ro.get("valid_sha256") == vsha
         and ro.get("cause") == cause and lc.get("plan_run") == "RC" and lc.get("arm_of") is None
         and ld.get("arm_of") == {"run_id": "RC", "root": lc.get("root"), "t": lc.get("t")} and ld.get("plan_run") == "RC"
         and ld.get("rerun_of") == lc.get("rerun_of"),
         AR["the rerun of the two-arm run (valid.json FAIL), run_roots [C, D]: arm C with --rerun-of accepted, rerun_of names the "
            "failed run (its first start's run_id and root, its plan_run and run_roots); arm D joins without --rerun-of and "
            "carries the same rerun_of"])
    lg, why = tried(lambda: line(G, "RG", [G, H], plan=p3, rerun_of=vf, cause=cause))
    if why:
        print("note: rerun arm G: %s" % why)
    ok, txt = refused(lambda: line(F, "RF", [E, F], plan=p3, write=False))
    case("R2-15: the failed run's unstarted arm after a rerun", bool(lg) and ok,
         AR["after a rerun started, the failed run's unstarted arm cannot join the failed run: refused"])
    pp = RS.plan_problems
    try:
        got = bool(pp(None, None, None, None, run_roots=[A])) and not pp("J.json", p2, None, None, run_roots=[A])
    except Exception as ex:  # noqa: BLE001
        got = "raised %r" % (ex,)
    case("R2-15: --run-root without --plan", got, AR["plan_problems: --run-root without --plan is a problem"])
    case("R2-15: run keys and arguments", "run_roots" in RS.RUN_KEYS and '"--run-root"' in sm and "run_roots=" in ss,
         AR["RUN_KEYS has run_roots; start takes --run-root (repeated); cmd_start passes run_roots to plan_line"])
    p4 = mkplan("PLAN_T4.json")
    P, Q = os.path.join(w, "pool_P"), os.path.join(w, "pool_Q")
    prl = getattr(RS, "plan_run_lines", None)
    got = False
    try:
        out = prl(p4, [(dict(cfgA, run_id="RP"), P), (dict(cfgA, run_id="RQ"), Q)], boards, reg, commit_of=commit_of)
        mach = [x for x in rjsonl(reg) if x.get("root") in (os.path.abspath(P), os.path.abspath(Q))]
        got = len(out) == 2 and out[0]["root"] == os.path.abspath(P) and out[0]["arm_of"] is None \
            and out[1]["arm_of"] == {"run_id": "RP", "root": out[0]["root"], "t": out[0]["t"]} \
            and out[1]["plan_run"] == "RP" and mach == out and rjsonl(os.path.join(P, own)) == out[:1] \
            and rjsonl(os.path.join(Q, own)) == out[1:]
    except Exception as ex:  # noqa: BLE001
        print("note: plan_run_lines: %r" % (ex,))
    case("R2-16: plan_run_lines", got,
         AR["plan_run_lines: one call writes both arms' starts in order, arm B an arm of arm A, in the machine register and "
            "each arm's own"])


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-RUNSET FAIL: %r" % (ex,))
        sys.exit(1)
