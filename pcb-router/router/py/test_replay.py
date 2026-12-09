"""Unit tests of the replay record and the replay attempt, py/kicad_step.py (K, 11-17; AUDIT_MERGED M26 U, final v2
F10 (b); coordinator 11-17 after M47). Fake KiCad processes only (test_fixtures/crashretry/fakekicad.py); no KiCad
starts. Each case's observed output is compared with test_fixtures/replay/expected.json, committed before the code.

  venv python -B -I test_replay.py [py dir] [--only K1,K7] [--observed <out.json>]

Under a minute: RETRY_WAIT_S is 0 here (the waits are not what these cases test). Temp files stay in place.
"""
import base64
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile

ARGV = sys.argv[1:]


def _opt(name):
    if name in ARGV:
        i = ARGV.index(name)
        v = ARGV[i + 1]
        del ARGV[i:i + 2]
        return v
    return None


ONLY = _opt("--only")
OBSERVED = _opt("--observed")
HERE_T = os.path.dirname(os.path.abspath(__file__))
PY = ARGV[0] if ARGV else HERE_T
CR = os.path.join(HERE_T, "test_fixtures", "crashretry")
for k in [k for k in os.environ if k.startswith("PCBR_TEST_") or k == "PCBR_KICAD_JOBDIR"]:
    os.environ.pop(k)
sys.path.insert(0, PY)
sys.path.insert(0, CR)
import fxcmp  # noqa: E402
import kicad_step as K  # noqa: E402

K.USER_CFG_WIN = False   # never the user's own KiCad config in a test
K.RETRY_WAIT_S = 0
FAKE = os.path.join(CR, "fakekicad.py")
TMP = tempfile.mkdtemp(prefix="replaytest_")
EXP = fxcmp.load(os.path.join(HERE_T, "test_fixtures", "replay", "expected.json"))
FAIL, OBS = [], {}


def wtext(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def rtext(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def ls(d):
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def tree(d):
    out = {}
    for root, ds, fs in os.walk(d):
        for x in fs:
            out[os.path.relpath(os.path.join(root, x), d).replace("\\", "/")] = sha(os.path.join(root, x))
    return out


class env_set:
    def __init__(self, kv):
        self.kv = kv

    def __enter__(self):
        self.saved = {k: os.environ.get(k) for k in self.kv}
        for k, v in self.kv.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def __exit__(self, *a):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return False


def setup(name, plan, folder_arg=False):
    C = os.path.join(TMP, name)
    wd, st = os.path.join(C, "wd"), os.path.join(C, "state")
    os.makedirs(wd)
    os.makedirs(st)
    wtext(os.path.join(wd, "bare.kicad_pcb"), "(kicad_pcb bare)\n")
    wtext(os.path.join(wd, "bare.kicad_pro"), "PRO-ORIG")
    wtext(os.path.join(wd, "apply.json"), '{"tracks": []}')
    with open(os.path.join(st, "plan.json"), "w", encoding="utf-8") as f:
        json.dump(plan, f)
    env = dict(os.environ, FAKEKICAD_STATE=st, K_SECRET_TOKEN="do-not-record", PCBR_K_PLANTED="1")
    reports = [os.path.join(wd, "out.kicad_pcb"), os.path.join(wd, "out_stats.json")]
    ins = [wd] if folder_arg else [os.path.join(wd, "bare.kicad_pcb"), os.path.join(wd, "apply.json")]
    argv = [sys.executable, FAKE] + ins + ["--out"] + reports
    return {"C": C, "wd": wd, "st": st, "env": env, "argv": argv, "reports": reports}


def runs(S):
    p = os.path.join(S["st"], "n.txt")
    return int(rtext(p)) if os.path.exists(p) else 0


def run_step(S, kw=None, where="S6", env_extra=None):
    """kicad_step.run("apply", ...) in a context -> (the step record, KicadStepError or None)"""
    cap, real = io.StringIO(), sys.stderr
    sys.stderr = cap
    K.FAILED["s"], K.FAILED["path"] = 0.0, os.path.join(S["wd"], "kicad_failed.json")
    err = None
    try:
        with env_set(env_extra or {}):
            with K.context(where, log=os.path.join(S["wd"], "kicad_steps.jsonl"), entries=[]) as got:
                try:
                    K.run("apply", S["argv"], S["reports"], watch=(S["wd"],), env=S["env"], **(kw or {}))
                except K.KicadStepError as e:
                    err = e
            steps = list(got)
    finally:
        sys.stderr = real
    return (steps[-1] if steps else None), err


def record(S, name="apply_replay.json"):
    p = os.path.join(S["wd"], "kicad_fail", name)
    return json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else None


def by_base(d):
    return sorted(os.path.basename(p) for p in (d or {}))


def report(name, obs):
    OBS[name] = obs
    diffs = fxcmp.match(EXP[name], obs)
    print(("ok   " if not diffs else "FAIL ") + name)
    for d in diffs[:12]:
        print("       " + d)
    if diffs:
        FAIL.append(name)


PREFIX_OK = ("PCBR_", "S5U_", "KICAD", "JAVA", "PYTHON", "OMP_", "OPENBLAS_", "RAYON_", "MKL_", "CARGO_", "RUSTUP_",
             "PCB_KICAD", "PCB_JAVA", "XDG_", "LC_", "LANG", "LD_", "DISPLAY", "PLACE_", "_JAVA", "JDK_", "TZ", "TMP",
             "TEMP", "TMPDIR", "APPDATA", "USERPROFILE")


def fstat(p):
    """a file's stat as the record keeps it (K-L20 as changed, coordinator 11-17): no content read"""
    s = os.stat(p)
    return {"size": s.st_size, "mtime_ns": s.st_mtime_ns, "ctime_ns": s.st_ctime_ns, "ino": s.st_ino, "dev": s.st_dev}


def k1():
    S = setup("k1", [{"rc": 1}])
    rec, err = run_step(S, {"timeout": 120})
    r = record(S) or {}
    env = r.get("env") or {}
    ib = r.get("inputs_before") or {}
    want_st = {os.path.join(S["wd"], n): fstat(os.path.join(S["wd"], n)) for n in ("apply.json", "bare.kicad_pcb", "bare.kicad_pro")}
    want_st[FAKE] = fstat(FAKE)   # the program's script is a file it loads, named on its command line
    return {"kicad_fail": ls(os.path.join(S["wd"], "kicad_fail")), "record": {
        "format": r.get("format"), "step": r.get("step"), "where": r.get("where"),
        "call_id_is_the_step's": bool(rec) and r.get("call_id") == rec.get("call_id"), "process": r.get("process"),
        "argv_is_the_call's": r.get("argv") == S["argv"], "reports_are_the_call's": r.get("reports") == S["reports"],
        "watch_is_the_call's": r.get("watch") == [S["wd"]], "timeout": r.get("timeout"), "no_rerun": r.get("no_rerun"),
        "ok_rcs": r.get("ok_rcs"), "inner": r.get("inner"), "tries": r.get("tries"), "inputs_before": by_base(ib),
        "inputs_before_are_the_files'_stat": {os.path.normcase(p): v for p, v in ib.items()} ==
        {os.path.normcase(p): v for p, v in want_st.items()},
        "inputs_after_equal_before": r.get("inputs_after") == ib, "inputs_same": r.get("inputs_same"), "job": r.get("job"),
        "env_keys_all_by_prefix": bool(env) and all(k.upper().startswith(PREFIX_OK) or k.upper().endswith("_NUM_THREADS")
                                                    or k.upper() == "PATH" for k in env),
        "env_PATH": any(k.upper() == "PATH" for k in env), "env_K_SECRET_TOKEN": "K_SECRET_TOKEN" in env,
        "env_FAKEKICAD_STATE": "FAKEKICAD_STATE" in env, "env_PCBR_K_PLANTED": env.get("PCBR_K_PLANTED"),
        "t": r.get("t")}}


def k2():
    S = setup("k2", [{"rc": 1}, {}])
    run_step(S)
    return {"kicad_fail": ls(os.path.join(S["wd"], "kicad_fail"))}


def k3():
    S = setup("k3", [{}])
    run_step(S)
    return {"kicad_fail": ls(os.path.join(S["wd"], "kicad_fail"))}


def k4():
    S = setup("k4", [])
    ap = os.path.join(S["wd"], "apply.json")
    first = fstat(ap)
    with open(os.path.join(S["st"], "plan.json"), "w", encoding="utf-8") as f:
        json.dump([{"modify": {ap: '{"tracks": [1]}'}, "rc": 1}], f)
    rec, err = run_step(S)
    r = record(S) or {}
    ib, ia = r.get("inputs_before") or {}, r.get("inputs_after") or {}
    differ = sorted(os.path.basename(p) for p in set(ib) | set(ia) if ib.get(p) != ia.get(p))
    last = (rec or {}).get("tries") or [{}]
    return {"stop_cause": last[-1].get("stop_cause"), "inputs_same": r.get("inputs_same"), "differ": differ,
            "before_is_the_first_stat": any(os.path.basename(p) == "apply.json" and v == first for p, v in ib.items())}


def make_job(C):
    job = os.path.join(C, "job")
    wtext(os.path.join(job, "config", "kicad_common.json"), "CFG")
    wtext(os.path.join(job, "config", "9.0", "pcbnew.json"), "PCB")
    os.makedirs(os.path.join(job, "cache"))
    return job


def dec(files):
    return {rel: base64.b64decode(b).decode("utf-8") for rel, b in (files or {}).items()}


def k5():
    S = setup("k5", [])
    job = make_job(S["C"])
    before = tree(job)
    with open(os.path.join(S["st"], "plan.json"), "w", encoding="utf-8") as f:
        json.dump([{"modify": {os.path.join(job, "config", "kicad_common.json"): "CHANGED"}, "rc": 1}], f)
    run_step(S, env_extra={"PCBR_KICAD_JOBDIR": job})
    r = record(S) or {}
    j = r.get("job") or {}
    return {"job_root_is_the_jobdir": os.path.normcase(str(j.get("root"))) == os.path.normcase(job),
            "config": dec((j.get("config") or {}).get("files")), "cache": dec((j.get("cache") or {}).get("files")),
            "the_job_folder_put_back": tree(job) == before}


def k6():
    S = setup("k6", [{"rc": 1}], folder_arg=True)
    wtext(os.path.join(S["wd"], "kicad_steps.jsonl"), "")   # a step log of an earlier step in the folder
    run_step(S)
    r = record(S) or {}
    return {"inputs_before": by_base(r.get("inputs_before"))}


K7 = {}


def k7():
    S = setup("k7", [{"rc": 1}, {"rc": 1}, {"rc": 1}, {}, {"rc": 1}])
    run_step(S, {"timeout": 120})
    r = record(S) or {}
    w2 = os.path.join(S["C"], "copy", "wd")
    shutil.copytree(S["wd"], w2)
    before = tree(S["wd"])
    n0 = runs(S)
    ev = os.path.join(S["C"], "copy", "try1")
    os.makedirs(ev)
    try:
        att = K.replay_attempt(r, 1, remap={S["wd"]: w2}, env=dict(os.environ, FAKEKICAD_STATE=S["st"]), evidence=ev)
    except Exception as ex:  # noqa: BLE001  (before the code)
        att = "error %r" % (ex,)
    rj = os.path.join(S["st"], "run%d.json" % (n0 + 1))
    child = json.load(open(rj, encoding="utf-8"))["argv"] if os.path.exists(rj) else None
    want = [os.path.join(w2, "bare.kicad_pcb"), os.path.join(w2, "apply.json"), "--out", os.path.join(w2, "out.kicad_pcb"),
            os.path.join(w2, "out_stats.json")]
    K7.update(S=S, r=r, w2=w2)
    return {"attempt": att, "runs_added": runs(S) - n0, "argv_in_the_copy": child == want,
            "original_unchanged": tree(S["wd"]) == before,
            "reports_in_the_copy": all(os.path.isfile(os.path.join(w2, n)) for n in ("out.kicad_pcb", "out_stats.json")),
            "evidence": ls(ev)}


def k8():
    S, r, w2 = K7.get("S"), K7.get("r"), K7.get("w2")
    if not S:
        return "k7 did not run"
    n0 = runs(S)
    try:
        att = K.replay_attempt(r, 2, remap={S["wd"]: w2}, env=dict(os.environ, FAKEKICAD_STATE=S["st"]))
    except Exception as ex:  # noqa: BLE001
        att = "error %r" % (ex,)
    return {"attempt": att, "runs_added": runs(S) - n0}


def k9():
    S = setup("k9", [])
    job = make_job(S["C"])
    S["env"] = dict(S["env"], PCBR_KICAD_JOBDIR=job, KICAD_CONFIG_HOME=os.path.join(job, "config", "kicad"))
    job2 = os.path.join(S["C"], "job_replay")
    with open(os.path.join(S["st"], "plan.json"), "w", encoding="utf-8") as f:
        json.dump([{"rc": 1}, {"rc": 1}, {"rc": 1}, {"read": [os.path.join(job2, "config")]}], f)
    run_step(S, env_extra={"PCBR_KICAD_JOBDIR": job})
    r = record(S) or {}
    wtext(os.path.join(job, "config", "kicad_common.json"), "LATER")   # a later step of the job changed it
    later = tree(job)
    n0 = runs(S)
    try:
        att = K.replay_attempt(r, 1, remap={}, env=dict(os.environ, FAKEKICAD_STATE=S["st"]), jobdir=job2)
    except Exception as ex:  # noqa: BLE001
        att = {"cause": "error %r" % (ex,)}
    rj = os.path.join(S["st"], "run%d.json" % (n0 + 1))
    cenv = json.load(open(rj, encoding="utf-8"))["env"] if os.path.exists(rj) else {}
    cenv = {k.upper(): v for k, v in cenv.items()}
    rd = os.path.join(S["st"], "read%d.json" % (n0 + 1))
    p = os.path.join(job2, "config", "kicad_common.json")
    return {"attempt_cause": att.get("cause") if isinstance(att, dict) else att,
            "child_PCBR_KICAD_JOBDIR_is_the_new_folder": os.path.normcase(str(cenv.get("PCBR_KICAD_JOBDIR"))) == os.path.normcase(job2),
            "child_KICAD_CONFIG_HOME_in_the_new_folder": os.path.normcase(str(cenv.get("KICAD_CONFIG_HOME"))) ==
            os.path.normcase(os.path.join(job2, "config", "kicad")),
            "child_read_config": json.load(open(rd, encoding="utf-8")) if os.path.exists(rd) else None,
            "new_config_text": rtext(p) if os.path.exists(p) else None, "the_run's_job_folder_unchanged": tree(job) == later}


def k10():
    S = setup("k10", [{"rc": 1}, {"rc": 1}, {"rc": 1}, {"sleep": 60}])
    run_step(S, {"timeout": 3})
    r = record(S) or {}
    try:
        att = K.replay_attempt(r, 1, remap={}, env=dict(os.environ, FAKEKICAD_STATE=S["st"]))
    except Exception as ex:  # noqa: BLE001
        att = {"cause": "error %r" % (ex,)}
    return {k: att.get(k) for k in ("cause", "timeout", "rc", "s")}


def k11():
    C = os.path.join(TMP, "k11")
    d, st = os.path.join(C, "s0"), os.path.join(C, "state")
    os.makedirs(st)
    wtext(os.path.join(d, "in.kicad_pcb"), "(kicad_pcb in)\n")
    with open(os.path.join(st, "plan.json"), "w", encoding="utf-8") as f:
        json.dump([{"rc": 1}], f)
    rep = os.path.join(d, "s0_stats.json")
    sys.path.insert(0, PY)
    import pipeline
    cap, real = io.StringIO(), sys.stderr
    sys.stderr = cap
    try:
        with K.context("S0", log=os.path.join(d, "kicad_steps.jsonl")) as got:
            pipeline._run_once([sys.executable, FAKE, os.path.join(d, "in.kicad_pcb"), "--out", rep], 60,
                               dict(os.environ, FAKEKICAD_STATE=st), [], "strip", "S0", (rep,))
        steps = list(got)
    finally:
        sys.stderr = real
    p = os.path.join(d, "kicad_fail", "strip_replay.json")
    r = json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else {}
    return {"kicad_fail": ls(os.path.join(d, "kicad_fail")), "replay_file": os.path.isfile(p),
            "record": {"step": r.get("step"), "where": r.get("where"), "process": r.get("process"), "tries": r.get("tries"),
                       "inputs_before": by_base(r.get("inputs_before")), "inputs_same": r.get("inputs_same"),
                       "timeout": r.get("timeout"), "ok_rcs": r.get("ok_rcs"),
                       "call_id_is_the_step's": bool(steps) and r.get("call_id") == steps[-1].get("call_id")}}


def k12():
    S = setup("k12", [{"rc": 1}])
    run_step(S)
    run_step(S)
    a, b = record(S), record(S, "apply_replay_2.json")
    return {"kicad_fail": ls(os.path.join(S["wd"], "kicad_fail")),
            "call_ids_differ": bool(a and b) and a.get("call_id") != b.get("call_id")}


def k13():
    S = setup("k13", [])
    wd = S["wd"]
    for n, t in (("fp-lib-table", "(fp_lib_table)"), ("sym-lib-table", "(sym_lib_table)"), ("notes.txt", "n"),
                 ("bench.log", "log"), ("kicad_steps.jsonl", ""), ("kicad_records.jsonl", ""), ("pipeline.json", "{}"),
                 ("RUNARGS.json", "{}"), ("KEEP.json", "{}"), ("ingest.stderr.txt", ""), ("ingest.stdout.txt", "")):
        wtext(os.path.join(wd, n), t)
    wtext(os.path.join(wd, "lib.pretty", "a.kicad_mod"), "(footprint a)")   # a sub-folder: an input since K16's rule
    fp = os.path.join(wd, "fp-lib-table")
    with open(os.path.join(S["st"], "plan.json"), "w", encoding="utf-8") as f:
        json.dump([{"rc": 1, "modify": {os.path.join(wd, "bench.log"): "log grows"}},
                   {"rc": 1, "modify": {fp: "(fp_lib_table changed)"}}], f)
    run_step(S)
    r = record(S) or {}
    ib, ia = r.get("inputs_before") or {}, r.get("inputs_after") or {}
    return {"inputs_before": by_base(ib),
            "a_changed_library_table_is_seen": r.get("inputs_same") is False and any(
                os.path.basename(p) == "fp-lib-table" and ib.get(p) != ia.get(p) for p in ib)}


def k14():
    """S0's record (pipeline._run_once, which marks its program in _s0_try and records the env without the mark), run
    again by replay_attempt from a driver whose own env carries some other mark"""
    mark = getattr(K, "GUARD_CHILD_ENV", "PCBR_KICAD_STEP_CHILD")
    C = os.path.join(TMP, "k14")
    d, st = os.path.join(C, "s0"), os.path.join(C, "state")
    os.makedirs(st)
    wtext(os.path.join(d, "in.kicad_pcb"), "(kicad_pcb in)\n")
    with open(os.path.join(st, "plan.json"), "w", encoding="utf-8") as f:
        json.dump([{"rc": 1}, {"rc": 1}, {"rc": 1}, {}], f)
    rep = os.path.join(d, "s0_stats.json")
    sys.path.insert(0, PY)
    import pipeline
    cap, real = io.StringIO(), sys.stderr
    sys.stderr = cap
    try:
        with K.context("S0", log=os.path.join(d, "kicad_steps.jsonl")) as got:
            pipeline._run_once([sys.executable, FAKE, os.path.join(d, "in.kicad_pcb"), "--out", rep], 60,
                               dict(os.environ, FAKEKICAD_STATE=st), [], "strip", "S0", (rep,))
        steps = list(got)
    finally:
        sys.stderr = real
    p = os.path.join(d, "kicad_fail", "strip_replay.json")
    r = json.load(open(p, encoding="utf-8")) if os.path.isfile(p) else {}
    cid = r.get("call_id")

    def child_env_of(n):
        rj = os.path.join(st, "run%d.json" % n)
        e = json.load(open(rj, encoding="utf-8"))["env"] if os.path.exists(rj) else {}
        return {k.upper(): v for k, v in e.items()}
    n0 = runs({"st": st})
    try:
        att = K.replay_attempt(r, 1, remap={}, env=dict(os.environ, FAKEKICAD_STATE=st, **{mark: "a-mark-of-the-driver"}))
    except Exception as ex:  # noqa: BLE001
        att = {"cause": "error %r" % (ex,)}
    return {"attempt_cause": att.get("cause") if isinstance(att, dict) else att, "runs_added": runs({"st": st}) - n0,
            "call_id_is_the_step's": bool(steps) and bool(cid) and cid == steps[-1].get("call_id"),
            "S0's_own_attempts_marked_with_the_call_id": n0 == 3 and all(child_env_of(k).get(mark) == cid for k in (1, 2, 3)),
            "replay_child_mark_is_the_record's_call_id": bool(cid) and child_env_of(n0 + 1).get(mark) == cid}


def k15():
    """K-L20 as changed (coordinator 11-17): no sha256 of any input in run(), passing or failing (no PCBR_KICAD_JOBDIR:
    the job's put-back, which hashes its listings, is not in play); the record keeps each input's stat"""
    class Count:
        def __init__(self, real):
            self.real, self.n = real, 0

        def sha256(self, *a, **kw):
            self.n += 1
            return self.real.sha256(*a, **kw)

        def __getattr__(self, k):
            return getattr(self.real, k)
    real = K.hashlib
    c = Count(real)
    K.hashlib = c
    try:
        S = setup("k15p", [{}])
        run_step(S)
        n_pass = c.n
        S2 = setup("k15f", [{"rc": 1}])
        run_step(S2)
        n_fail = c.n - n_pass
    finally:
        K.hashlib = real
    r = record(S2) or {}
    ib = r.get("inputs_before") or {}
    return {"sha256_in_a_passing_step": n_pass, "sha256_in_a_failing_step": n_fail, "record_written": bool(r),
            "inputs_are_stat": bool(ib) and all(set(v or {}) == {"size", "mtime_ns", "ctime_ns", "ino", "dev"} for v in ib.values()),
            "inputs_after_are_stat": bool(r.get("inputs_after")) and r.get("inputs_after") == ib}


def rel_inputs(S, r):
    """the record's inputs_before inside the case folder, as paths from it with "/" (the program's script, outside it,
    is left out here: K1 checks it)"""
    out = []
    for p in (r.get("inputs_before") or {}):
        q = os.path.relpath(p, S["C"]).replace("\\", "/")
        if not q.startswith(".."):
            out.append(q)
    return sorted(out)


def k16():
    """sub-folders of a board's folder, recursively, but not our own output folders (coordinator 11-17, the rest of
    K-L19); the folder is a work folder of ours (bench.log, as run_one_lockfair writes it before the board's process);
    input/ (S0's strip output, pass 1's input) is an input (coordinator 11-17 question 3)"""
    S = setup("k16", [{"rc": 1}])
    wd = S["wd"]
    wtext(os.path.join(wd, "bench.log"), "cmd: x\n")
    for rel in ("lib.pretty/a.kicad_mod", "models/sub/b.step", "drc/out.rpt", "cand/base/out.kicad_pcb", "ref/ref.kicad_pcb",
                "refdrc/x.json", "fab_floor/f.json", "fab_floor_build2/f2.json", "s6_best/out.kicad_pcb", "judge_x/j.json",
                "input/input.kicad_pcb", "input/input.kicad_pro", "input/input.kicad_dru"):
        wtext(os.path.join(wd, *rel.split("/")), rel)
    run_step(S)
    r = record(S) or {}
    return {"inputs": rel_inputs(S, r), "unresolved": r.get("inputs_unresolved")}


def k19():
    """a board folder that is not ours (a source project: no record of our run in it or its nearest parents): every
    sub-folder is an input, those named like our output folders too (coordinator 11-17 question 3)"""
    S = setup("k19", [{"rc": 1}])
    src = os.path.join(S["C"], "src")
    for rel, t in (("board.kicad_pcb", "(kicad_pcb src)\n"), ("board.kicad_pro", "PRO"), ("ref/ref.kicad_sch", "sch"),
                   ("cand/c.kicad_mod", "c"), ("drc/rules.txt", "d"), ("s6_best/s.kicad_mod", "s"), ("input/i.kicad_mod", "i"),
                   ("fab_floor/f.txt", "f"), ("judge_x/j.txt", "j"), ("refdrc/r.txt", "r"), ("kicad_fail/k.txt", "k")):
        wtext(os.path.join(src, *rel.split("/")), t)
    S["argv"] = [sys.executable, FAKE, os.path.join(src, "board.kicad_pcb"), "--out"] + S["reports"]
    run_step(S)
    r = record(S) or {}
    return {"inputs": rel_inputs(S, r), "unresolved": r.get("inputs_unresolved")}


def k20():
    """the judge folder <root>/judge/<id> of a work folder <root>/boards/<id> of ours (bench.log) and a folder inside
    it: our output folders there are left out, any other sub-folder is an input"""
    S = setup("k20", [{"rc": 1}])
    wtext(os.path.join(S["C"], "boards", "b1", "bench.log"), "cmd: x\n")
    jd = os.path.join(S["C"], "judge", "b1")
    for rel in ("ref.kicad_pcb", "ref.kicad_pro", "lib.pretty/w.kicad_mod", "ref/ref.kicad_pcb", "ref/ref.kicad_pro",
                "ref/refdrc/drc.json", "fab_floor/f.json", "fab_floor_build2/f2.json", "judge_x/j.json"):
        wtext(os.path.join(jd, *rel.split("/")), rel)
    S["argv"] = [sys.executable, FAKE, os.path.join(jd, "ref.kicad_pcb"), os.path.join(jd, "ref", "ref.kicad_pcb"),
                 "--out"] + S["reports"]
    run_step(S)
    r = record(S) or {}
    return {"inputs": rel_inputs(S, r), "unresolved": r.get("inputs_unresolved")}


def k17():
    """the libraries a board folder's fp-lib-table / sym-lib-table names: ${KIPRJMOD} resolved, a .pretty folder
    recursively, a symbol library file, a library outside the board's folder"""
    S = setup("k17", [{"rc": 1}])
    wd = S["wd"]
    wtext(os.path.join(S["C"], "libs", "out.pretty", "c.kicad_mod"), "(footprint c)")
    wtext(os.path.join(S["C"], "libs", "out.pretty", "deep", "d.kicad_mod"), "(footprint d)")
    wtext(os.path.join(S["C"], "libs", "sym.kicad_sym"), "(kicad_symbol_lib)")
    wtext(os.path.join(S["C"], "libs", "unnamed.kicad_sym"), "(kicad_symbol_lib)")   # in no table: not an input
    wtext(os.path.join(wd, "fp-lib-table"),
          '(fp_lib_table\n  (version 7)\n  (lib (name "out")(type "KiCad")(uri "${KIPRJMOD}/../libs/out.pretty")(options "")(descr ""))\n)\n')
    wtext(os.path.join(wd, "sym-lib-table"),
          '(sym_lib_table\n  (version 7)\n  (lib (name "sym")(type "KiCad")(uri "%s")(options "")(descr ""))\n)\n'
          % os.path.join(S["C"], "libs", "sym.kicad_sym").replace("\\", "/"))
    run_step(S)
    r = record(S) or {}
    return {"inputs": rel_inputs(S, r), "unresolved": r.get("inputs_unresolved")}


def k18():
    """a library a table names that cannot be resolved (a variable not set, a folder that does not exist, a relative
    path): the record lists it in inputs_unresolved (kind8: ok false)"""
    S = setup("k18", [{"rc": 1}])
    wd = S["wd"]
    os.environ.pop("K_REPLAY_UNSET_LIB", None)
    wtext(os.path.join(wd, "fp-lib-table"),
          '(fp_lib_table\n  (lib (name "a")(type "KiCad")(uri "${K_REPLAY_UNSET_LIB}/a.pretty")(options "")(descr ""))\n'
          '  (lib (name "b")(type "KiCad")(uri "${KIPRJMOD}/missing.pretty")(options "")(descr ""))\n'
          '  (lib (name "c")(type "KiCad")(uri "rel/c.pretty")(options "")(descr ""))\n)\n')
    run_step(S)
    r = record(S) or {}
    return {"unresolved": sorted(r.get("inputs_unresolved") or []) if r else None, "record_written": bool(r)}


CASES = [("K1", k1), ("K2", k2), ("K3", k3), ("K4", k4), ("K5", k5), ("K6", k6), ("K7", k7), ("K8", k8), ("K9", k9),
         ("K10", k10), ("K11", k11), ("K12", k12), ("K13", k13), ("K14", k14), ("K15", k15), ("K16", k16), ("K17", k17),
         ("K18", k18), ("K19", k19), ("K20", k20)]


def main():
    names = {n.split(" ")[0]: n for n in EXP if not n.startswith("_")}
    only = set(ONLY.split(",")) if ONLY else None
    for key, fn in CASES:
        if only and key not in only:
            continue
        try:
            obs = fn()
        except Exception as ex:  # noqa: BLE001
            obs = "error %r" % (ex,)
        report(names[key], obs)
    if OBSERVED:
        with open(OBSERVED, "w", encoding="utf-8") as f:
            json.dump(OBS, f, indent=1, default=str)
    print("test_replay %s: %d cases, %d failed (tmp %s)" % ("PASS" if not FAIL else "FAIL", len(OBS), len(FAIL), TMP))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
