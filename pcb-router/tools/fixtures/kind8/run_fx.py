"""FX-KIND8: arm B's kind 8 run again alone (AUDIT_MERGED M26 U; final v2 F10 (b), (c); coordinator 11-17 after M47),
against expected.json, written before the code. Light: fake KiCad only (the router's test_fixtures/crashretry/
fakekicad.py through the router's kicad_step), no KiCad, no pcbr.

  venv python -B -I tools/fixtures/kind8/run_fx.py --main <tree with router\\py> [--work DIR]

- box/run_set.py: kind8_reruns(root, arm="B", quiet=None, remeasure=None, host=None, sleep=None, pack=None) ->
  {"lines": [...], "had": [...]}; SystemExit when the set has not ended or the arm is not B; `run_set.py kind8 --root R
  --arm B`. pack(cfg) -> problems with the run's code tree (default: pack_problems(cfg, root)); pack_problems(cfg, root,
  code=CODE).
- router kicad_step: run() writes the replay record of a failed step; replay_attempt(); RECORD_PREFIXES.
"""
import copy
import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, "box"))
sys.path.insert(1, os.path.join(ROOT, "tools"))
RESULTS = []
HOST = "fxhost"


def case(name, got, want):
    RESULTS.append((name, got == want if not (isinstance(want, str) and want.startswith("<")) else _pat(want, got),
                    got, want))


def _pat(want, got):
    import re
    if want == "<any>":
        return True
    if want.startswith("<re:"):
        return isinstance(got, str) and re.fullmatch(want[4:-1], got, re.DOTALL) is not None
    return got == want


def wtext(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def sha_file(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def tree(d):
    out = {}
    for r, ds, fs in os.walk(d):
        for x in fs:
            out[os.path.relpath(os.path.join(r, x), d)] = sha_file(os.path.join(r, x))
    return out


class Env:
    def __init__(self, **kv):
        self.kv = kv

    def __enter__(self):
        self.saved = {k: os.environ.get(k) for k in self.kv}
        os.environ.update(self.kv)

    def __exit__(self, *a):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return False


class SetB:
    """an ended scored set of arm B: set.json, JENV.json, DONE.json, queue.json, rows.jsonl, boards/<id>/, KEEP.json,
    store/<sha256>"""

    def __init__(self, K, fake, d, ids, code=None):
        self.K, self.fake, self.d = K, fake, d
        os.makedirs(os.path.join(d, "boards"))
        jb = b'{"fx": "JENV"}\n'
        with open(os.path.join(d, "JENV.json"), "wb") as f:
            f.write(jb)
        q = os.path.join(d, "queue.json")
        with open(q, "w", encoding="utf-8") as f:
            json.dump([{"id": i, "pcb": os.path.join(d, "src", i + ".kicad_pcb")} for i in ids], f)
        self.cfg = {"run_id": "fx", "host": HOST, "environment_id": hashlib.sha256(jb).hexdigest(),
                    "jenv": os.path.join(d, "JENV.json"), "template": None, "template_sha256": None, "queue": q,
                    "pin": None, "env": None, "code": code, "commit": "fxcommit", "tag": "fxtag"}
        with open(os.path.join(d, "set.json"), "w", encoding="utf-8") as f:
            json.dump(self.cfg, f)
        self.rows = []

    def done(self):
        wtext(os.path.join(self.d, "DONE.json"), "{}")

    def board(self, bid, plan, shared=False, keep=True, fake=None, extra=()):
        """run the step `apply` of board bid once (3 attempts at most) with the fake's plan -> its row"""
        K = self.K
        wd = os.path.join(self.d, "boards", bid)
        st = os.path.join(self.d, "_state_run", bid + "_%d" % len(self.rows))
        os.makedirs(st)
        for n, t in (("bare.kicad_pcb", "(kicad_pcb %s)\n" % bid), ("bare.kicad_pro", "PRO"), ("apply.json", "{}")) + tuple(extra):
            if not os.path.exists(os.path.join(wd, n)):
                wtext(os.path.join(wd, n), t)
        pl = json.loads(json.dumps(plan).replace("@WD@", wd.replace("\\", "\\\\")))
        with open(os.path.join(st, "plan.json"), "w", encoding="utf-8") as f:
            json.dump(pl, f)
        reports = [os.path.join(wd, "out.kicad_pcb"), os.path.join(wd, "out_stats.json")]
        argv = [sys.executable, fake or self.fake, os.path.join(wd, "bare.kicad_pcb"), os.path.join(wd, "apply.json"),
                "--out"] + reports
        row = {"id": bid, "kinds": [], "crash": False}
        with K.context("S6", log=os.path.join(wd, "kicad_steps.jsonl"), entries=[]) as got:
            try:
                K.run("apply", argv, reports, watch=(wd,), env=dict(os.environ, FAKEKICAD_STATE=st), timeout=60)
            except K.KicadStepError as e:
                row["fail"] = e.fail
        row["kicad_steps"] = [dict(s, shared=True) if shared else s for s in got]
        self.rows.append(row)
        return row

    def keep(self, bid):
        """the job's keep manifest as the run writes it at the job's end (run_set.keep_job, M36: every file of the job
        and every replay input, sha256 and stat; store blobs). Without keep_job (code before M36): boards/<id>/KEEP.json
        lists the replay records under the job with their blobs (JM 5.1 :322)"""
        try:
            import run_set
            if hasattr(run_set, "keep_job"):
                run_set.keep_job(self.d, bid)
                return
        except ImportError:
            pass
        bd = os.path.join(self.d, "boards", bid)
        files = []
        for r, ds, fs in os.walk(bd):
            for x in fs:
                if x.endswith(".json") and "_replay" in x and os.path.basename(r) == "kicad_fail":
                    p = os.path.join(r, x)
                    h = sha_file(p)
                    os.makedirs(os.path.join(self.d, "store"), exist_ok=True)
                    shutil.copyfile(p, os.path.join(self.d, "store", h))
                    files.append({"path": os.path.relpath(p, bd).replace("\\", "/"), "sha256": h, "size": os.path.getsize(p)})
        with open(os.path.join(bd, "KEEP.json"), "w", encoding="utf-8") as f:
            json.dump({"job": bid, "files": files}, f)

    def write_rows(self):
        with open(os.path.join(self.d, "rows.jsonl"), "w", encoding="utf-8") as f:
            for r in self.rows:
                f.write(json.dumps(r) + "\n")


FAIL3 = [{"rc": 1}]
NOPACK = lambda cfg: []   # noqa: E731  (the run's code tree checked apart, in "pack" below; the combo tree has no PACKAGE.json)
PARTS = (("router", "py"), ("harness",), ("tools",), ("constraints",))


def py_hash(code):
    """code_py_hash as run_set.code_info writes it in rows and DONE.json (codecopy parts; 12 hex), computed here apart"""
    parts = {}
    for part in PARTS:
        d = os.path.join(code, *part)
        h = hashlib.sha256()
        if os.path.isdir(d):
            for n in sorted(os.listdir(d)):
                p = os.path.join(d, n)
                if os.path.isfile(p) and not n.endswith(".pyc"):
                    h.update(n.encode("utf-8") + b"\0")
                    with open(p, "rb") as f:
                        h.update(f.read())
                    h.update(b"\0")
        parts["/".join(part)] = h.hexdigest()
    return hashlib.sha256("".join("%s:%s\n" % kv for kv in sorted(parts.items())).encode()).hexdigest()[:12]


def pack_tree(d):
    """a stub code package: a few files and PACKAGE.json {tag, commit, files {path: sha256}} as box/pack_commit.py"""
    files = {}
    for rel, t in (("router/py/kicad_step.py", "# step\n"), ("router/py/fakekicad.py", "# fake\n"), ("box/run_set.py", "# rs\n"),
                   ("tools/readout.py", "# ro\n"), ("harness/kicad_env.py", "# ke\n")):
        wtext(os.path.join(d, *rel.split("/")), t)
        files[rel] = sha_file(os.path.join(d, *rel.split("/")))
    with open(os.path.join(d, "PACKAGE.json"), "w", encoding="utf-8") as f:
        json.dump({"tag": "fxtag", "commit": "fxcommit", "judge_git": "fxjudge", "judge_dirty_files": [], "files": files}, f)


def main(argv):
    work = argv[argv.index("--work") + 1] if "--work" in argv else tempfile.mkdtemp(prefix="fx_kind8_")
    main_tree = argv[argv.index("--main") + 1] if "--main" in argv else r"D:\fuether\pcb-route"
    rpy = os.path.join(main_tree, "router", "py")
    sys.path.insert(1, rpy)
    fake = os.path.join(rpy, "test_fixtures", "crashretry", "fakekicad.py")
    os.makedirs(work, exist_ok=True)
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    import kicad_step as K
    K.USER_CFG_WIN = False
    K.RETRY_WAIT_S = 0
    import readout as RO
    import jenv as JV
    try:
        import run_set as RS
        fn = RS.kind8_reruns
    except Exception as ex:  # noqa: BLE001
        fn = None
        print("note: run_set.kind8_reruns: %r" % (ex,))

    case("record prefixes are jenv.RUN_RECORD_PREFIXES",
         tuple(getattr(K, "RECORD_PREFIXES", ())) == tuple(JV.RUN_RECORD_PREFIXES),
         exp["record prefixes are jenv.RUN_RECORD_PREFIXES"])

    ids = ["b%d" % i for i in range(1, 17)]
    S = SetB(K, fake, os.path.join(work, "set_b"), ids, code=main_tree)
    for bid in ("b1", "b2", "b3", "b4", "b5", "b8"):
        S.board(bid, FAIL3)
    S.board("b6", [{}])
    S.board("b7", [{"modify": {"@WD@/apply.json": '{"changed": 1}'}, "rc": 1}])   # "/": on Linux too (Line 53)
    S.board("b9", [{}])
    S.board("b9", FAIL3)
    S.board("b10", FAIL3)
    S.board("b10", [{}])
    S.board("b11", FAIL3, shared=True)
    outside = os.path.join(work, "outside_code", "fakekicad.py")   # a program outside the run's code tree
    os.makedirs(os.path.dirname(outside))
    shutil.copyfile(fake, outside)
    S.board("b12", FAIL3, fake=outside)
    S.board("b13", FAIL3, extra=(("fp-lib-table", "(fp_lib_table)"),))
    S.board("b14", FAIL3)
    S.board("b15", FAIL3)
    # b16: the board folder's fp-lib-table names a library that does not exist (router: inputs_unresolved)
    S.board("b16", FAIL3, extra=(("fp-lib-table", '(fp_lib_table\n  (lib (name "m")(type "KiCad")(uri "${KIPRJMOD}/missing.pretty")'
                                                   '(options "")(descr ""))\n)\n'),))
    # b14: an input written after the step's last attempt and before the job's end (KEEP.json then holds other bytes
    # than the step read: its stat is not the record's stat after the step)
    wtext(os.path.join(S.d, "boards", "b14", "apply.json"), '{"written": "after the step"}')
    for bid in ids:
        S.keep(bid)
    # b15: a replay input the job's keep manifest does not list
    k15 = os.path.join(S.d, "boards", "b15", "KEEP.json")
    m15 = json.load(open(k15, encoding="utf-8"))
    m15["files"] = [e for e in m15.get("files") or [] if not str(e.get("path")).endswith("bare.kicad_pcb")]
    with open(k15, "w", encoding="utf-8") as f:
        json.dump(m15, f)
    # after the run: b4's record gone, b5's input changed, b8's record changed, b13's library table (opened by
    # convention, in the board's folder) changed
    wtext(os.path.join(S.d, "boards", "b13", "fp-lib-table"), "(fp_lib_table edited)")
    for n in os.listdir(os.path.join(S.d, "boards", "b4", "kicad_fail")):
        if n.endswith(".json"):
            os.replace(os.path.join(S.d, "boards", "b4", "kicad_fail", n), os.path.join(S.d, "_b4_" + n))
    wtext(os.path.join(S.d, "boards", "b5", "bare.kicad_pcb"), "(kicad_pcb b5 edited)\n")
    p8 = os.path.join(S.d, "boards", "b8", "kicad_fail", "apply_replay.json")
    if os.path.exists(p8):
        with open(p8, "a", encoding="utf-8") as f:
            f.write(" ")
    # rows in queue order of their first appearance; b9's and b10's later rows after every first row
    firsts = [r for r in S.rows if r["id"] not in ("b9", "b10")]
    b9, b10 = [r for r in S.rows if r["id"] == "b9"], [r for r in S.rows if r["id"] == "b10"]
    S.rows = firsts[:8] + [b9[0], b10[0]] + firsts[8:] + [b9[1], b10[1]]   # b11 to b16 among firsts[8:]
    S.write_rows()
    S.done()
    rows_before = sha_file(os.path.join(S.d, "rows.jsonl"))
    jobs_before = tree(os.path.join(S.d, "boards"))

    k8st = os.path.join(work, "state_k8")
    os.makedirs(k8st)
    with open(os.path.join(k8st, "plan.json"), "w", encoding="utf-8") as f:
        json.dump([{}, {"rc": 1}, {"rc": 1}, {"rc": 1}, {}, {}], f)
    qn = {"n": 0}

    def quiet():
        qn["n"] += 1
        return {"ok": qn["n"] > 2, "sample": "fx %d" % qn["n"]}

    def runs():
        p = os.path.join(k8st, "n.txt")
        return int(open(p).read()) if os.path.exists(p) else 0

    res = None
    with Env(FAKEKICAD_STATE=k8st):
        try:
            res = fn(S.d, arm="B", quiet=quiet, remeasure=lambda cfg: [], host=HOST, sleep=lambda s: None, pack=NOPACK) if fn else None
        except BaseException as ex:  # noqa: BLE001
            print("note: kind8_reruns: %r" % (ex,))
    lp = os.path.join(S.d, "kind8_reruns.jsonl")
    lines = [json.loads(x) for x in open(lp, encoding="utf-8") if x.strip()] if os.path.exists(lp) else []
    by = {}
    for ln in lines:
        by.setdefault(ln.get("id"), ln)
    for name, want in exp["lines"].items():
        ln = by.get(name.split(" ")[0])
        got = None if ln is None else {"ok": ln.get("ok"), "tries": len(ln.get("tries") or []),
                                       "causes": [t.get("cause") for t in ln.get("tries") or []], "cause": ln.get("cause")}
        if got is not None and isinstance(want.get("cause"), str) and want["cause"].startswith("<"):
            got["cause"] = want["cause"] if _pat(want["cause"], ln.get("cause")) else ln.get("cause")
        case("line " + name, got, want)
    for name, want in exp["no line"].items():
        case("no line " + name, name.split(" ")[0] not in by, want)
    case("order", [ln.get("id") for ln in lines], exp["order"])
    kp = {}
    for bid in ids:
        try:
            k = json.load(open(os.path.join(S.d, "boards", bid, "KEEP.json"), encoding="utf-8"))
            kp[bid] = {e["path"]: e["sha256"] for e in k["files"]}
        except (OSError, ValueError, KeyError):
            kp[bid] = {}
    l1 = by.get("b1") or {}
    rp = (l1.get("replay") or {}).get("path") or ""
    b1row = [r for r in S.rows if r["id"] == "b1"][0]
    case("line fields", {
        "arm": l1.get("arm"), "step": l1.get("step"), "where": l1.get("where"),
        "call_id_is_the_fail_record's": l1.get("call_id") == b1row["kicad_steps"][-1].get("call_id"),
        "host_is_the_run's": l1.get("host") == HOST, "environment_id_is_the_run's": l1.get("environment_id") == S.cfg["environment_id"],
        "replay_sha256_is_the_keep_manifest's": (l1.get("replay") or {}).get("sha256") in kp["b1"].values() and bool(kp["b1"]),
        "replay_path_under_the_job": rp.replace("\\", "/").startswith("boards/b1/kicad_fail/")}, exp["line fields"])
    case("fake runs", runs(), exp["fake runs"])
    r1 = os.path.join(k8st, "run1.json")
    a1 = json.load(open(r1, encoding="utf-8"))["argv"] if os.path.exists(r1) else []
    case("replay argv in the copy", bool(a1) and all(os.path.normcase(x).startswith(os.path.normcase(os.path.join(S.d, "kind8", "b1")))
                                                     for x in a1 if x != "--out"), exp["replay argv in the copy"])
    case("rows.jsonl unchanged", sha_file(os.path.join(S.d, "rows.jsonl")) == rows_before, exp["rows.jsonl unchanged"])
    case("job folders unchanged", tree(os.path.join(S.d, "boards")) == jobs_before, exp["job folders unchanged"])
    qb1, qb2 = (by.get("b1") or {}).get("quiet") or [], (by.get("b2") or {}).get("quiet") or []
    case("quiet", {"b1 samples": [bool(q.get("ok")) for q in qb1], "b1 tries": len((by.get("b1") or {}).get("tries") or []),
                   "b2 samples": [bool(q.get("ok")) for q in qb2]}, exp["quiet"])
    n0, l0 = runs(), len(lines)
    with Env(FAKEKICAD_STATE=k8st):
        try:
            fn(S.d, arm="B", quiet=lambda: {"ok": True}, remeasure=lambda cfg: [], host=HOST, sleep=lambda s: None, pack=NOPACK) if fn else None
        except BaseException as ex:  # noqa: BLE001
            print("note: second kind8_reruns: %r" % (ex,))
    l2 = [x for x in open(lp, encoding="utf-8") if x.strip()] if os.path.exists(lp) else []
    case("second call", {"new lines": len(l2) - l0, "fake runs added": runs() - n0}, exp["second call"])
    kb = ["b1", "b2", "b3", "b4", "b5", "b7", "b8", "b10"]
    case("random_kind8 over the file", RO.random_kind8(lines, kb), exp["random_kind8 over the file"])

    # refused
    def small(name, done=True, code=main_tree):
        T = SetB(K, fake, os.path.join(work, name), ["c1"], code=code)
        T.board("c1", FAIL3)
        T.keep("c1")
        T.write_rows()
        if done:
            T.done()
        return T
    T = small("not_done", done=False)
    got = {}
    for label, kw in (("the set has not ended (no DONE.json, no CLOSED.json)", {"arm": "B"}),):
        try:
            fn(T.d, quiet=lambda: {"ok": True}, remeasure=lambda cfg: [], host=HOST, sleep=lambda s: None, pack=NOPACK, **kw) if fn else None
            got[label] = False
        except SystemExit:
            got[label] = True
        except BaseException as ex:  # noqa: BLE001
            got[label] = "error %r" % (ex,)
    T2 = small("arm_a")
    try:
        fn(T2.d, arm="A", quiet=lambda: {"ok": True}, remeasure=lambda cfg: [], host=HOST, sleep=lambda s: None, pack=NOPACK) if fn else None
        got["an arm other than B"] = False
    except SystemExit:
        got["an arm other than B"] = True
    except BaseException as ex:  # noqa: BLE001
        got["an arm other than B"] = "error %r" % (ex,)
    got["nothing written when refused"] = all(not os.path.exists(os.path.join(x.d, "kind8_reruns.jsonl")) and
                                             not os.path.exists(os.path.join(x.d, "kind8")) for x in (T, T2))
    case("refused", got, exp["refused"])

    # other machine
    om = {}
    for label, kw, edit in (("host differs", {"host": "otherhost", "remeasure": lambda cfg: []}, None),
                            ("the remeasure differs", {"host": HOST, "remeasure": lambda cfg: ["kicad.kicad_cli.version"]}, None),
                            ("JENV.json is not the run's environment id", {"host": HOST, "remeasure": lambda cfg: []}, "jenv")):
        U = small("om_" + label.split(" ")[0].lower().replace(".", ""))
        if edit:
            with open(os.path.join(U.d, "JENV.json"), "ab") as f:
                f.write(b" ")
        st = os.path.join(U.d, "_k8state")
        os.makedirs(st)
        with open(os.path.join(st, "plan.json"), "w", encoding="utf-8") as f:
            json.dump([{}], f)
        with Env(FAKEKICAD_STATE=st):
            try:
                fn(U.d, arm="B", quiet=lambda: {"ok": True}, sleep=lambda s: None, pack=NOPACK, **kw) if fn else None
            except BaseException as ex:  # noqa: BLE001
                print("note: %s: %r" % (label, ex))
        up = os.path.join(U.d, "kind8_reruns.jsonl")
        ul = [json.loads(x) for x in open(up, encoding="utf-8") if x.strip()] if os.path.exists(up) else []
        w = exp["other machine"][label]
        c = ul[0].get("cause") if ul else None
        om[label] = {"ok": [x.get("ok") for x in ul], "cause": w["cause"] if _pat(w["cause"], c) else c,
                     "fake runs added": int(open(os.path.join(st, "n.txt")).read()) if os.path.exists(os.path.join(st, "n.txt")) else 0}
    case("other machine", om, exp["other machine"])

    # the code tree the reruns run is the run's package (coordinator 11-17, item 3 extended): else ok false, no run
    pk = {}
    for label, code, kw in (("the run's package differs (the check given)", main_tree,
                             {"pack": lambda cfg: ["fx: router/py/kicad_step.py differs from PACKAGE.json"]}),
                            ("the default check: this driver's code tree is not the run's", os.path.join(work, "pk_other_code"), {})):
        if not kw:
            pack_tree(code)
        U = small("pk_" + ("given" if kw else "default"), code=code)
        st = os.path.join(U.d, "_k8state")
        os.makedirs(st)
        with open(os.path.join(st, "plan.json"), "w", encoding="utf-8") as f:
            json.dump([{}], f)
        with Env(FAKEKICAD_STATE=st):
            try:
                fn(U.d, arm="B", quiet=lambda: {"ok": True}, remeasure=lambda cfg: [], host=HOST, sleep=lambda s: None, **kw) if fn else None
            except BaseException as ex:  # noqa: BLE001
                print("note: %s: %r" % (label, ex))
        up = os.path.join(U.d, "kind8_reruns.jsonl")
        ul = [json.loads(x) for x in open(up, encoding="utf-8") if x.strip()] if os.path.exists(up) else []
        w = exp["pack"][label]
        c = ul[0].get("cause") if ul else None
        pk[label] = {"ok": [x.get("ok") for x in ul], "cause": w["cause"] if _pat(w["cause"], c) else c,
                     "fake runs added": int(open(os.path.join(st, "n.txt")).read()) if os.path.exists(os.path.join(st, "n.txt")) else 0}
    case("pack", pk, exp["pack"])

    # run_set.pack_problems(cfg, root, code): the package's files, its commit and tag, no .py it does not list, this
    # driver's tree, DONE.json's and the rows' code_py_hash
    pu = {}
    pf = getattr(RS, "pack_problems", None) if fn else None

    def unit(name, edit):
        d = os.path.join(work, "pk_units", name.split(":")[0])
        code, root = os.path.join(d, "code"), os.path.join(d, "set")
        pack_tree(code)
        os.makedirs(root)
        h = py_hash(code)
        wtext(os.path.join(root, "DONE.json"), json.dumps({"code_py_hash": h}))
        wtext(os.path.join(root, "rows.jsonl"), json.dumps({"id": "c1", "code_py_hash": h, "code_git": "fxcommit"}) + "\n")
        cfg = {"code": code, "commit": "fxcommit", "tag": "fxtag"}
        drv = edit(code, root, cfg) or code
        try:
            p = pf(cfg, root, code=drv) if pf else None
        except BaseException as ex:  # noqa: BLE001
            p = "error %r" % (ex,)
        return p
    for name, needle, edit in (
            ("u1: the run's package", None, lambda c, r, g: None),
            ("u2: a packed file changed", "router/py/kicad_step.py",
             lambda c, r, g: wtext(os.path.join(c, "router", "py", "kicad_step.py"), "# step edited\n")),
            ("u3: a packed file missing", "tools/readout.py", lambda c, r, g: os.remove(os.path.join(c, "tools", "readout.py"))),
            ("u4: a .py in the tree the package does not list", "box/planted.py",
             lambda c, r, g: wtext(os.path.join(c, "box", "planted.py"), "# planted\n")),
            ("u5: the commit differs", "commit", lambda c, r, g: g.update(commit="othercommit")),
            ("u6: the tag differs", "tag", lambda c, r, g: g.update(tag="othertag")),
            ("u7: no PACKAGE.json", "PACKAGE.json", lambda c, r, g: os.remove(os.path.join(c, "PACKAGE.json"))),
            ("u8: this driver's code is another tree", "driver",
             lambda c, r, g: (shutil.copytree(c, c + "_driver"), c + "_driver")[1]),
            ("u9: DONE.json's code_py_hash differs", "DONE.json",
             lambda c, r, g: wtext(os.path.join(r, "DONE.json"), json.dumps({"code_py_hash": "0" * 12}))),
            ("u10: a row's code_py_hash differs", "c1",
             lambda c, r, g: wtext(os.path.join(r, "rows.jsonl"), json.dumps({"id": "c1", "code_py_hash": "0" * 12, "code_git": "fxcommit"}) + "\n")),
            ("u11: a row's code_git differs", "c1",
             lambda c, r, g: wtext(os.path.join(r, "rows.jsonl"), json.dumps({"id": "c1", "code_py_hash": py_hash(c), "code_git": "other"}) + "\n")),
            ("u12: set.json names no code tree", None, lambda c, r, g: g.update(code=None))):
        p = unit(name, edit)
        pu[name] = p if not isinstance(p, list) else {"any": bool(p), "mentions": None if needle is None else needle in " ".join(p)}
    case("pack_problems", pu, exp["pack_problems"])

    try:
        RS.main(["kind8", "--root", T.d, "--arm", "A"])
        cli = False
    except SystemExit as ex:
        cli = ex.code not in (0, None)
    except BaseException as ex:  # noqa: BLE001
        cli = "error %r" % (ex,)
    case("cli kind8 refuses --arm A", cli, exp["cli kind8 refuses --arm A"])

    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-KIND8 %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad), work))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
