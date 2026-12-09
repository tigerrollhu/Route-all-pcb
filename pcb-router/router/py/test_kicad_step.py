"""Unit tests of the KiCad step helper, py/kicad_step.py (crash-retry phase A: judge repo design/CRASH_RETRY_FABLE.md
1.1-1.12 with the director's rulings in its section 7, and the record format of pcb-family/judge_freeze/JUDGE_MERGED.md
section 2, which wins where they differ). Fake KiCad processes only: test_fixtures/crashretry/fakekicad.py and the
helper's own PCBR_TEST_KICAD_PLAN stand-in; no KiCad starts. Each case's observed output is compared with
test_fixtures/crashretry/kicad_step_expected.json, committed before the code it tests (v1 c31fab0, v2 after it).

  venv python -I test_kicad_step.py [py dir] [--only case,case] [--observed <out.json>] [--tmp <dir>]

About 3 minutes: the cases with a failed attempt wait RETRY_WAIT_S = 10 s for real. Temp files (small) stay in place,
in a kstest_* folder under --tmp (default: the system temp folder; PCBR_TEST_KEEP=1 needs a --tmp on D:).
"""
import io
import json
import os
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import tempfile
import threading
import time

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
TMPBASE = _opt("--tmp")
HERE_T = os.path.dirname(os.path.abspath(__file__))
PY = ARGV[0] if ARGV else HERE_T
FX = os.path.join(HERE_T, "test_fixtures", "crashretry")
for k in [k for k in os.environ if (k.startswith("PCBR_TEST_") and not (testkeep.KEEP and k == testkeep.ENV))
          or k == "PCBR_KICAD_JOBDIR"]:   # under PCBR_TEST_KEEP=1 the fake KiCad children inherit the switch
    os.environ.pop(k)
sys.path.insert(0, PY)
sys.path.insert(0, FX)
import fxcmp  # noqa: E402
import kicad_step as K  # noqa: E402
import plat  # noqa: E402

K.USER_CFG_WIN = False   # the check of the user's own KiCad config (JUDGE_MERGED 3.4) is off in the tests: test_kicad_step's case user_config runs it on a fake folder; never the user's own

FAKE = os.path.join(FX, "fakekicad.py")
testkeep.start("test_kicad_step", TMPBASE)
TMP = tempfile.mkdtemp(prefix="kstest_", dir=TMPBASE)
EXP = fxcmp.load(os.path.join(FX, "kicad_step_expected.json"))
FAIL = []
OBS = {}


def wtext(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def rtext(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def ls(d):
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def tree_text(d):
    """{relative path with "/": text} of every file under d, and the sorted folders"""
    files, dirs = {}, []
    for root, ds, fs in os.walk(d):
        for x in ds:
            dirs.append(os.path.relpath(os.path.join(root, x), d).replace("\\", "/"))
        for x in fs:
            files[os.path.relpath(os.path.join(root, x), d).replace("\\", "/")] = rtext(os.path.join(root, x))
    return files, sorted(dirs)


def setup(name, plan):
    C = os.path.join(TMP, name)
    wd, st = os.path.join(C, "wd"), os.path.join(C, "state")
    os.makedirs(wd)
    os.makedirs(st)
    wtext(os.path.join(wd, "bare.kicad_pcb"), "(kicad_pcb bare)\n")
    wtext(os.path.join(wd, "bare.kicad_pro"), "PRO-ORIG")
    wtext(os.path.join(wd, "apply.json"), '{"tracks": []}')
    with open(os.path.join(st, "plan.json"), "w", encoding="utf-8") as f:
        json.dump(plan, f)
    env = dict(os.environ, FAKEKICAD_STATE=st)
    reports = (os.path.join(wd, "out.kicad_pcb"), os.path.join(wd, "out_stats.json"))
    argv = [sys.executable, FAKE, os.path.join(wd, "bare.kicad_pcb"), os.path.join(wd, "apply.json"), "--out"] + list(reports)
    return {"C": C, "wd": wd, "st": st, "env": env, "argv": argv, "reports": reports}


def runs(S):
    p = os.path.join(S["st"], "n.txt")
    return int(rtext(p)) if os.path.exists(p) else 0


class env_set:
    """os.environ with `kv` set (a None value: unset) for the length of the block"""

    def __init__(self, kv):
        self.kv = kv or {}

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


def run_case(S, calls=None, where="S6", ctx=True):
    """kicad_step.run("apply", ...) once per call ({"env": {...}, "kw": {...}}), in one context (with a pipeline.json
    log list `entries`) unless ctx is False.
    -> (steps, returned of the last call, KicadStepError of the last call or None, captured stderr, entries)"""
    K.FAILED["s"] = 0.0
    K.FAILED["path"] = os.path.join(S["wd"], "kicad_failed.json")
    cap, real = io.StringIO(), sys.stderr
    sys.stderr = cap
    returned = err = None
    steps, entries = [], []
    try:
        def one(c):
            with env_set(c.get("env")):
                try:
                    return list(K.run("apply", S["argv"], S["reports"], watch=(S["wd"],), env=S["env"], **(c.get("kw") or {}))), None
                except K.KicadStepError as e:
                    return None, e
        if ctx:
            with K.context(where, log=os.path.join(S["wd"], "kicad_steps.jsonl"), entries=entries) as got:
                for c in calls or [{}]:
                    returned, err = one(c)
            steps = list(got)
        else:
            for c in calls or [{}]:
                returned, err = one(c)
    finally:
        sys.stderr = real
    return steps, returned, err, cap.getvalue(), entries


def observe(S, steps, returned, err, errtext, entries=()):
    wd = S["wd"]
    kf = os.path.join(wd, "kicad_fail")
    jl = os.path.join(wd, "kicad_steps.jsonl")
    kfj = os.path.join(wd, "kicad_failed.json")
    if os.path.exists(kfj):
        with open(kfj, encoding="utf-8") as f:
            v = json.load(f).get("kicad_failed_s")
        kfs = "matches" if abs(v - K.FAILED["s"]) <= 0.05 else "differs"
    else:
        kfs = "absent"
    lines = []
    if os.path.exists(jl):
        with open(jl, encoding="utf-8") as f:
            lines = [json.loads(x) for x in f if x.strip()]
    return {
        "steps": steps, "returned": returned, "error": str(err) if err else None,
        "error_is_step_record": (err.record is steps[-1]) if (err and steps) else (False if err else None),
        "error_fail": getattr(err, "fail", "missing") if err else None, "entries": list(entries),
        "wd": ls(wd), "evidence": {n: ls(os.path.join(kf, n)) for n in ls(kf)}, "jsonl": lines,
        "markers": ls(os.path.join(S["C"], "markers")), "failed_total": round(K.FAILED["s"], 2),
        "failed_matches": abs(K.FAILED["s"] - sum(r["failed_s"] for r in steps)) <= 0.05, "kicad_failed_json": kfs,
        "stderr_lines": [x.rstrip() for x in errtext.splitlines() if x.startswith("kicad_step:")],
    }


def plan_env(S, plan, folder=None):
    return {"PCBR_TEST_KICAD_FAIL": folder or os.path.join(S["C"], "markers"), "PCBR_TEST_KICAD_PLAN": plan}


def report(name, obs):
    OBS[name] = obs
    diffs = fxcmp.match(EXP[name], obs)
    print(("ok   " if not diffs else "FAIL ") + name)
    for d in diffs[:12]:
        print("       " + d)
    if diffs:
        FAIL.append(name)


def case_pass():
    S = setup("pass", [{}])
    o = observe(S, *run_case(S))
    with open(os.path.join(S["st"], "run1.json"), encoding="utf-8") as f:
        d = json.load(f)
    up = lambda e: {k.upper(): v for k, v in e.items()}  # noqa: E731
    ent = o["entries"]
    ce = up(d["env"])
    # kicad_step's mark for its program, the call's call_id (JUDGE_MERGED 2.1; coordinator 11-17 12:5x on J's line 34;
    # J's item 44): the only key the child has beyond the env given
    mark = ce.pop("PCBR_KICAD_STEP_CHILD", None)
    o["extra"] = {"child_argv_equal": d["argv"] == S["argv"][2:], "child_env_equal": ce == up(S["env"]),
                  "child_mark_is_call_id": bool(o["steps"]) and mark is not None and mark == o["steps"][0].get("call_id"),
                  "runs": runs(S),
                  "entry_cmd_tail_equal": bool(ent) and ent[0]["cmd"][1:] == S["argv"][1:]
                  and ent[0]["cmd"][0] == os.path.basename(S["argv"][0])}
    return o


def case_plan_exit_1():
    S = setup("plan_exit_1", [{}])
    job = os.path.join(S["C"], "job")
    wtext(os.path.join(job, "config", "kicad_common.json"), "CFG")
    os.makedirs(os.path.join(job, "cache"))
    before = tree_text(job)
    e = plan_env(S, "apply:exit:1")
    e["PCBR_KICAD_JOBDIR"] = job
    o = observe(S, *run_case(S, [{"env": e}]))
    ev = os.path.join(S["wd"], "kicad_fail", "apply_try1")
    with open(S["reports"][1], encoding="utf-8") as f:
        st_now = json.load(f)
    mk = os.path.join(S["C"], "markers", "apply.try1")
    try:
        with open(mk, encoding="utf-8") as f:
            mj = json.load(f)
    except (OSError, ValueError) as ex:
        mj = "unreadable: %r" % (ex,)
    o["extra"] = {"evidence_text": {n: rtext(os.path.join(ev, n)) for n in ("out.kicad_pcb", "out_stats.json")},
                  "job_unchanged": tree_text(job) == before, "reports_now": [rtext(S["reports"][0]), st_now],
                  "runs": runs(S), "marker_json": mj}
    return o


def case_plan_signal_1():
    S = setup("plan_signal_1", [{}])
    o = observe(S, *run_case(S, [{"env": plan_env(S, "apply:signal:1")}]))
    o["extra"] = {"runs": runs(S)}
    return o


def case_plan_no_report_1():
    S = setup("plan_no_report_1", [{}])
    o = observe(S, *run_case(S, [{"env": plan_env(S, "apply:no_report:1")}]))
    o["extra"] = {"runs": runs(S)}
    return o


def case_bad_json_report():
    S = setup("bad_json_report", [{"write": "partial", "rc": 0}, {}])
    o = observe(S, *run_case(S))
    ev = os.path.join(S["wd"], "kicad_fail", "apply_try1")
    with open(S["reports"][1], encoding="utf-8") as f:
        st_now = json.load(f)
    o["extra"] = {"evidence_text": {n: rtext(os.path.join(ev, n)) for n in ls(ev)},
                  "reports_now": [rtext(S["reports"][0]), st_now], "runs": runs(S)}
    return o


def case_timeout_3():
    S = setup("timeout_3", [{"sleep": 60, "child_sleep": 60}])
    o = observe(S, *run_case(S, [{"kw": {"timeout": 3}}]))
    alive = []
    for k in (1, 2, 3):
        p = os.path.join(S["st"], "child%d.pid" % k)
        alive.append(plat.pid_alive(int(rtext(p))) if os.path.exists(p) else None)
    ev = os.path.join(S["wd"], "kicad_fail", "apply_try1")
    o["extra"] = {"children_alive": alive, "evidence_text": {"stdout.txt": rtext(os.path.join(ev, "stdout.txt"))},
                  "runs": runs(S)}
    return o


def case_plan_exit_3():
    S = setup("plan_exit_3", [{}])
    o = observe(S, *run_case(S, [{"env": plan_env(S, "apply:exit:3")}]))
    o["extra"] = {"runs": runs(S)}
    return o


def case_mixed_kind():
    S = setup("mixed_kind", [{}])
    o = observe(S, *run_case(S, [{"env": plan_env(S, "apply:signal:1,apply:exit:3")}]))
    o["extra"] = {"runs": runs(S)}
    return o


def case_no_rerun():
    S = setup("no_rerun", [{"rc": 76, "write": "none"}])
    o = observe(S, *run_case(S, [{"kw": {"no_rerun": (3, 76)}}]))
    o["extra"] = {"runs": runs(S)}
    return o


def case_inner_record_kept():
    S = setup("inner_record_kept", [])
    rec = os.path.join(S["wd"], "out_stats.json.kicad_fail.json")
    with open(os.path.join(S["st"], "plan.json"), "w", encoding="utf-8") as f:
        json.dump([{"modify": {rec: '{"step": "fab_drc"}'}, "rc": 76, "write": "none"}], f)
    o = observe(S, *run_case(S, [{"kw": {"no_rerun": (3, 76)}}]))
    o["extra"] = {"record_text": rtext(rec) if os.path.exists(rec) else None, "runs": runs(S)}
    return o


def case_input_changed():
    S = setup("input_changed", [])
    with open(os.path.join(S["st"], "plan.json"), "w", encoding="utf-8") as f:
        json.dump([{"modify": {os.path.join(S["wd"], "apply.json"): '{"tracks": [1]}'}, "rc": 1, "write": "none"}], f)
    o = observe(S, *run_case(S))
    o["extra"] = {"runs": runs(S)}
    return o


def case_project_files():
    S = setup("project_files", [])
    wd = S["wd"]
    wd2 = os.path.join(S["C"], "wd2")
    wtext(os.path.join(wd, "bare.kicad_dru"), "DRU-ORIG")
    wtext(os.path.join(wd2, "ref.kicad_pcb"), "(kicad_pcb ref)\n")
    wtext(os.path.join(wd2, "ref.kicad_pro"), "REFPRO")
    S["argv"] = S["argv"][:4] + [os.path.join(wd2, "ref.kicad_pcb")] + S["argv"][4:]
    j = lambda *p: os.path.join(*p)  # noqa: E731
    plan = [{"modify": {j(wd, "bare.kicad_pro"): "PRO-CHANGED", j(wd, "bare.kicad_prl"): "PRL-NEW",
                        j(wd, "~bare.kicad_pcb.lck"): "LCK", j(wd2, "ref.kicad_pro"): "REFPRO-CHANGED"},
             "remove": [j(wd, "bare.kicad_dru")], "rc": 1, "write": "none"},
            {"read": [j(wd, "bare.kicad_pro"), j(wd, "bare.kicad_dru"), j(wd2, "ref.kicad_pro")]}]
    with open(j(S["st"], "plan.json"), "w", encoding="utf-8") as f:
        json.dump(plan, f)
    o = observe(S, *run_case(S))
    rs = j(wd, "kicad_fail", "apply_try1", "restored")
    with open(j(S["st"], "read2.json"), encoding="utf-8") as f:
        rd = json.load(f)
    o["extra"] = {"read_by_rerun": rd, "restored_dir": ls(rs),
                  "restored_text": rtext(j(rs, "bare.kicad_pro")) if os.path.exists(j(rs, "bare.kicad_pro")) else None,
                  "wd2": ls(wd2), "runs": runs(S)}
    return o


def case_jobdir():
    S = setup("jobdir", [])
    job = os.path.join(S["C"], "job")
    j = lambda *p: os.path.join(*p)  # noqa: E731
    wtext(j(job, "config", "kicad_common.json"), "CFG-ORIG")
    wtext(j(job, "config", "9.0", "pcbnew.json"), "PCB-ORIG")
    os.makedirs(j(job, "cache"))
    plan = [{"modify": {j(job, "config", "kicad_common.json"): "CFG-CHANGED", j(job, "config", "9.0", "new.json"): "NEW",
                        j(job, "cache", "x", "c.bin"): "C"},
             "remove": [j(job, "config", "9.0", "pcbnew.json")], "rc": 1, "write": "none"},
            {"read": [j(job, "config", "kicad_common.json"), j(job, "config", "9.0", "pcbnew.json"), j(job, "cache")]}]
    with open(j(S["st"], "plan.json"), "w", encoding="utf-8") as f:
        json.dump(plan, f)
    o = observe(S, *run_case(S, [{"env": {"PCBR_KICAD_JOBDIR": job}}]))
    with open(j(S["st"], "read2.json"), encoding="utf-8") as f:
        rd = json.load(f)
    cf, cd = tree_text(j(job, "config"))
    kf, kd = tree_text(j(job, "cache"))
    ev = j(S["wd"], "kicad_fail", "apply_try1")
    o["extra"] = {"read_by_rerun": rd, "job_after": {"config": cf, "config_dirs": cd, "cache": kf, "cache_dirs": kd},
                  "evidence_job": {"jobdir_config": tree_text(j(ev, "jobdir_config"))[0],
                                   "jobdir_cache": tree_text(j(ev, "jobdir_cache"))[0]},
                  "runs": runs(S)}
    return o


# ---- JOBDIR layout (coordinator 18:34, director 18:3x; results\PLACE_S0J_ANSWER\ANSWER2.md :192): kcfg keeps a job's
# copies in <job>\board|judge\config|cache. A PCBR_KICAD_JOBDIR without its config or cache folder is a named error
# before any attempt, never "same"; under the layout with JOBDIR = the side's own folder the put-back really happens
def case_jobdir_missing():
    out = {}
    for nm, subs in (("no_cache", ["config"]), ("no_config", ["cache"]), ("kcfg_job_root", None)):
        S = setup("jobdir_missing_" + nm, [{}])
        job = os.path.join(S["C"], "job")
        if subs is None:   # JOBDIR = <job> under kcfg's layout: neither <job>\config nor <job>\cache exists
            for side in ("board", "judge"):
                wtext(os.path.join(job, side, "config", "kicad_common.json"), "CFG-" + side)
                os.makedirs(os.path.join(job, side, "cache"))
        else:
            for sub in subs:
                wtext(os.path.join(job, sub, "x.json"), "X")
        before = tree_text(job)
        res = {}
        got = []
        with env_set({"PCBR_KICAD_JOBDIR": job}):
            try:
                with K.context("S6") as got:
                    K.run("apply", S["argv"], S["reports"], watch=(S["wd"],), env=S["env"])
                res["run"] = "returned"
            except BaseException as e:  # noqa: BLE001  (the stop is a BaseException since the KicadEnvRefused fixes)
                res["run"] = [type(e).__name__, str(e).replace(job, "JOB")]
                res["run_stop"] = [isinstance(e, getattr(K, "KicadRunStop", ())), getattr(e, "cause", None)]
            try:
                K.job_snapshot()
                res["snapshot"] = "returned"
            except BaseException as e:  # noqa: BLE001
                res["snapshot"] = [type(e).__name__, str(e).replace(job, "JOB")]
                res["snapshot_stop"] = isinstance(e, getattr(K, "KicadRunStop", ()))
        res.update({"steps": list(got), "runs": runs(S), "job_unchanged": tree_text(job) == before,
                    "wd": ls(S["wd"])})
        out[nm] = res
    return out


def case_env_refusal():
    """KicadEnvRefused (director 18:3x; JUDGE_MERGED 3.6-3.8, A8; v2 F9): a refusal of harness kicad_env() (its
    KicadEnvRefused, or check_jenv's RuntimeError "kicad_env refused: ..." for the language of 3.6) is a stop of the
    run, KicadRunStop("env_refused"), a BaseException so no stage turns it into an arm's failure row; no attempt, no
    record. Any other error of kicad_env() stays as it is. The board process's stop record (STOP_FILE, STOP_RC 79)
    round-trips; one older than the run is not read"""
    import types
    out = {}

    class KicadEnvRefused(RuntimeError):
        pass
    for nm, exc in (("named", KicadEnvRefused("kicad_env refused: the private KiCad config C:\\cfg names no language")),
                    ("language", RuntimeError("kicad_env refused: the language in force 'en' is not JENV.json's 'zh' "
                                              "(JENV.json; JUDGE_MERGED 3.6)")),
                    ("other", RuntimeError("boom"))):
        S = setup("env_refusal_" + nm, [{}])
        fake = types.ModuleType("kicad_env")

        def refuse(exc=exc):
            raise exc
        fake.kicad_env = refuse
        real = sys.modules.get("kicad_env")
        sys.modules["kicad_env"] = fake
        got, e = [], None
        try:
            with K.context("S6") as got:
                K.run("apply", S["argv"], S["reports"], watch=(S["wd"],))
        except BaseException as x:  # noqa: BLE001
            e = x
        finally:
            if real is None:
                sys.modules.pop("kicad_env", None)
            else:
                sys.modules["kicad_env"] = real
        out[nm] = {"type": type(e).__name__ if e else None, "cause": getattr(e, "cause", None),
                   "text": getattr(e, "text", None) or (str(e) if e else None), "step": getattr(e, "step", None),
                   "where": getattr(e, "where", None), "base_only": e is not None and not isinstance(e, Exception),
                   "records": list(got), "runs": runs(S)}
    d = os.path.join(TMP, "stop_file")
    os.makedirs(d)
    t0 = time.time()
    try:
        K.write_stop(d, K.KicadRunStop("env_refused", "x", "apply", "S6"))
        rt = K.read_stop(d, t0)
        out["roundtrip"] = {k: rt.get(k) for k in ("stop", "step", "where", "text")}
        out["file"] = ls(d)
        out["stale_ignored"] = K.read_stop(d, time.time() + 100) is None
        out["none_without_file"] = K.read_stop(os.path.join(TMP, "no_such_dir"), t0) is None
    except Exception as x:  # noqa: BLE001
        out["roundtrip"] = repr(x)
    out["stop_rc"] = getattr(K, "STOP_RC", None)
    out["jobdir_error_is_stop"] = issubclass(K.KicadJobDirError, getattr(K, "KicadRunStop", ()))
    return out


def case_jobdir_kcfg_layout():
    """kcfg's layout as J's half writes it (judge link1 a482d94 / b5ccdac, box/kcfg.job_env / env_for; coordinator
    22:23): <job>\\board|judge\\config holding kicad\\9.0\\kicad_common.json (the bytes of judge 74707e9's dev template
    box/kcfg_templates/pc_dev_not_pinned, which names its language) and an empty <job>\\board|judge\\cache; the run's
    env as env_for gives it on the PC: KICAD_CONFIG_HOME = <side>\\config\\kicad, KICAD_CACHE_HOME = <side>\\cache\\kicad,
    PCBR_KICAD_JOBDIR = <side> (= <job>\\board). The planted failure: attempt 1 changes the language in
    board\\config\\kicad\\9.0\\kicad_common.json and fails; the put-back restores it (the folder's listing hash equals
    the note's), the rerun reads the template's bytes, <job>\\judge is untouched; S0's own put-back (job_snapshot /
    job_restore) the same"""
    S = setup("jobdir_kcfg_layout", [])
    j = lambda *p: os.path.join(*p)  # noqa: E731
    job = j(S["C"], "job")
    for side in ("board", "judge"):
        p = j(job, side, "config", "kicad", "9.0", "kicad_common.json")
        os.makedirs(os.path.dirname(p))
        with open(p, "wb") as f:
            f.write(DEV_TEMPLATE)
        os.makedirs(j(job, side, "cache"))
    side_dir = j(job, "board")
    common = j(side_dir, "config", "kicad", "9.0", "kicad_common.json")
    plan = [{"modify": {common: DEV_TEMPLATE.decode("utf-8").replace("\u7b80\u4f53\u4e2d\u6587", "English")}, "rc": 1,
             "write": "none"},
            {"read": [common, j(side_dir, "cache")]}]
    with open(j(S["st"], "plan.json"), "w", encoding="utf-8") as f:
        json.dump(plan, f)
    before = {side: tree_text(j(job, side)) for side in ("board", "judge")}
    noted = K.listing_hash(K._snap_tree(j(side_dir, "config")))
    kenv = {"KICAD_CONFIG_HOME": j(side_dir, "config", "kicad"), "KICAD_CACHE_HOME": j(side_dir, "cache", "kicad"),
            "PCBR_KICAD_JOBDIR": side_dir}
    o = observe(S, *run_case(S, [{"env": kenv}]))
    with open(j(S["st"], "read2.json"), encoding="utf-8") as f:
        rd = json.load(f)
    o["extra"] = {"read_by_rerun": rd, "rerun_read_template": rd.get("kicad_common.json") == DEV_TEMPLATE.decode("utf-8"),
                  "board_back": tree_text(j(job, "board")) == before["board"],
                  "config_bytes_back": open(common, "rb").read() == DEV_TEMPLATE,
                  "config_hash_equal": K.listing_hash(K._snap_tree(j(side_dir, "config"))) == noted,
                  "judge_untouched": tree_text(j(job, "judge")) == before["judge"], "runs": runs(S)}
    with env_set(kenv):
        snap = K.job_snapshot()
    wtext(common, "CHANGED BY S0")
    o["s0_restore"] = list(K.job_restore(snap, j(S["wd"], "kicad_fail"), "pass1_try1"))
    o["s0_hash_equal"] = K.listing_hash(K._snap_tree(j(side_dir, "config"))) == noted
    o["s0_bytes_back"] = open(common, "rb").read() == DEV_TEMPLATE
    o["s0_judge_untouched"] = tree_text(j(job, "judge")) == before["judge"]
    return o


# judge 74707e9:box/kcfg_templates/pc_dev_not_pinned/kicad/9.0/kicad_common.json, byte for byte (53 bytes, LF)
DEV_TEMPLATE = b'{\n  "system": {\n    "language": "\xe7\xae\x80\xe4\xbd\x93\xe4\xb8\xad\xe6\x96\x87"\n  }\n}\n'


def case_evidence_name_taken():
    S = setup("evidence_name_taken", [{}])
    steps, ret, err, et, ent = run_case(S, [{"env": plan_env(S, "apply:exit:1", os.path.join(S["C"], "m1"))},
                                            {"env": plan_env(S, "apply:exit:1", os.path.join(S["C"], "m2"))}])
    o = observe(S, steps, ret, err, et, ent)
    o["extra"] = {"n_steps": len(steps), "tries": [[t["try"] for t in r["tries"]] for r in steps], "runs": runs(S)}
    return o


def case_ok_rcs():
    S = setup("ok_rcs", [{"rc": 5}])
    o = observe(S, *run_case(S, [{"kw": {"ok_rcs": (0, 5)}}]))
    o["extra"] = {"runs": runs(S)}
    return o


def case_rc5_default():
    S = setup("rc5_default", [{"rc": 5}, {}])
    o = observe(S, *run_case(S))
    o["extra"] = {"runs": runs(S)}
    return o


def case_hooks_inert():
    S = setup("hooks_inert", [{}])
    m = os.path.join(S["C"], "markers")
    steps, ret, err, et, ent = run_case(S, [{"env": {"PCBR_TEST_KICAD_FAIL": m, "PCBR_TEST_KICAD_PLAN": None}},
                                            {"env": {"PCBR_TEST_KICAD_FAIL": m, "PCBR_TEST_KICAD_PLAN": "drc:signal:1"}},
                                            {"env": {"PCBR_TEST_KICAD_FAIL": None, "PCBR_TEST_KICAD_PLAN": "apply:signal:1"}}])
    o = observe(S, steps, ret, err, et, ent)
    o["extra"] = {"tries": [[[t["try"], t["rc"], t["cause"]] for t in r["tries"]] for r in steps], "runs": runs(S)}
    return o


def case_threads():
    SA, SB = setup("threads_A", [{}]), setup("threads_B", [{}])
    K.FAILED["s"] = 0.0
    K.FAILED["path"] = None
    n0 = len(K.STEPS)
    out = {}
    barrier = threading.Barrier(2)

    def worker(S, w):
        with K.context(w, log=os.path.join(S["wd"], "kicad_steps.jsonl")) as got:
            barrier.wait()
            K.run("apply", S["argv"], S["reports"], watch=(S["wd"],), env=S["env"])
        out[w] = [[r["step"], r["where"], len(r["tries"])] for r in got]

    ts = [threading.Thread(target=worker, args=(SA, "A")), threading.Thread(target=worker, args=(SB, "B"))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    o = observe(SA, [], None, None, "")
    o["jsonl"] = "see extra"
    jl = lambda S: [json.loads(x) for x in open(os.path.join(S["wd"], "kicad_steps.jsonl"), encoding="utf-8") if x.strip()]  # noqa: E731
    o["extra"] = {"A": out.get("A"), "B": out.get("B"), "steps_added": len(K.STEPS) - n0, "jsonl_A": jl(SA), "jsonl_B": jl(SB)}
    return o


def case_no_context():
    S = setup("no_context", [{}])
    o = observe(S, *run_case(S, ctx=False))
    o["extra"] = {"last_record": K.STEPS[-1] if K.STEPS else None, "runs": runs(S)}
    return o


def case_rerun_wait():
    S = setup("rerun_wait", [{}])
    K.FAILED["s"] = 0.0
    K.FAILED["path"] = os.path.join(S["wd"], "kicad_failed.json")
    w = K.rerun_wait()
    K.add_failed(2.5)
    o = observe(S, [], None, None, "")
    o["extra"] = {"waited": w, "waited_lt": w < 11, "constants": [K.KICAD_TRIES, K.RETRY_WAIT_S]}
    return o


def case_attempt_record():
    """the record builders S0 / S0j use around their own runs (no process started)"""
    d = os.path.join(TMP, "attempt_record")
    os.makedirs(d)
    a, b = os.path.join(d, "a.json"), os.path.join(d, "b.kicad_pcb")
    old = os.path.join(d, "old.json")
    wtext(old, '{"old": 1}')
    t_old = time.time() - 30
    os.utime(old, (t_old, t_old))
    since = time.time()
    wtext(a, '{"ok": 1}')
    wtext(b, "(kicad_pcb x)\n")
    r1 = K.attempt_record(1, 0, False, 1.234, [a, b], since, "")
    r2 = K.attempt_record(2, 0, False, 1.0, [a, old], since, "E")
    r3 = K.attempt_record(3, -9, True, 5.0, [os.path.join(d, "none.json")], since, "x" * 400)
    r4 = K.attempt_record(1, -11, False, 0.5, [os.path.join(d, "none.json")], since, "")
    r5 = K.attempt_record(1, 75, False, 0.5, [a], since, "x")
    r6 = K.attempt_record(1, 0, False, 0.5, [], since, "")
    rec = {"step": "pass1", "where": "S0", "ok": False, "tries": [r4, dict(r2, **{"try": 2})], "failed_s": 2.0}
    o = {"records": [r1, r2, r3, r4, r5, r6], "fail": K.fail_record(rec, "kicad-python"),
         "process_names": [K.process_name(sys.executable), K.process_name(r"C:\KiCad9\bin\kicad-cli.exe"),
                           K.process_name("/usr/bin/kicad-cli")]}
    return o


# ---- fixes after the independent check (results/CRASHRETRY_A_CHECK/CHECK.md), fixtures v3: inner steps (乙-3, 乙-4),
# start order (丙-12), the process's records file and the bench's crash / timeout rows (乙-1), the combined failure
# record (乙-2), and the config / cache put back before S0's reruns (乙-5, director 11-16)
OUTER = os.path.join(FX, "fakeouter.py")


def jsonl(p):
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def setup_outer(name, plan, timeout=None):
    C = os.path.join(TMP, name)
    wd, st = os.path.join(C, "wd"), os.path.join(C, "state")
    os.makedirs(wd)
    os.makedirs(st)
    with open(os.path.join(st, "plan.json"), "w", encoding="utf-8") as f:
        json.dump(plan, f)
    out = os.path.join(wd, "fab_floor.json")
    return {"C": C, "wd": wd, "st": st, "out": out, "argv": [sys.executable, OUTER, PY, st, out], "env": dict(os.environ),
            "timeout": timeout}


def run_outer(S):
    """kicad_step.run("fab_floor", fakeouter.py ..., inner=True) in a context "bench", as patch 01's fab_floor_check
    calls it -> what the caller and the files show"""
    K.FAILED["s"] = 0.0
    K.FAILED["path"] = None
    n0 = len(K.STEPS)
    cap, real = io.StringIO(), sys.stderr
    sys.stderr = cap
    err = None
    try:
        with K.context("bench", log=os.path.join(S["wd"], "kicad_steps.jsonl")) as got:
            try:
                K.run("fab_floor", S["argv"], (S["out"],), watch=(S["wd"],), timeout=S.get("timeout"), no_rerun=(3, 76),
                      env=S["env"], inner=True)
            except K.KicadStepError as e:
                err = e
    finally:
        sys.stderr = real
    steps = list(got)
    share = S["out"] + ".kicad_records.jsonl"
    lines = jsonl(share)
    shape = None if lines is None else [["start", x["start"], x["try"]] if "start" in x else
                                        ["end", x["end"], x["try"], x["attempt"]["cause"]] if "end" in x else
                                        ["outer", x["outer"], x["try"]] if "outer" in x else
                                        ["record", x["record"]["step"], len(x["record"]["tries"])] for x in lines]
    n_outer = int(rtext(os.path.join(S["st"], "outer_n.txt")))
    inner_dirs = [os.path.join(S["st"], "inner%d" % k) for k in range(1, n_outer + 1)]
    starts = [int(rtext(os.path.join(d, "n.txt"))) if os.path.exists(os.path.join(d, "n.txt")) else 0 for d in inner_dirs]
    up = lambda e: {k.upper(): v for k, v in e.items()}  # noqa: E731
    outer_share = [up(json.load(open(os.path.join(S["st"], "outer%d.json" % k), encoding="utf-8"))["env"]).get(K.SHARE_ENV) == share
                   for k in range(1, n_outer + 1)]
    inner_share = []
    for d in inner_dirs:
        for k in range(1, 4):
            p = os.path.join(d, "run%d.json" % k)
            if os.path.exists(p):
                inner_share.append(K.SHARE_ENV in up(json.load(open(p, encoding="utf-8"))["env"]))
    kf = os.path.join(S["wd"], "kicad_fail")
    kfj = S["out"] + ".kicad_fail.json"
    kfj_rec = json.load(open(kfj, encoding="utf-8")) if os.path.exists(kfj) else None
    # check B 丙 N4: the row's cause after fab_floor's 76 is the first failed attempt's over fab_floor and its inner
    # runs in time order (JUDGE_MERGED 2.4): err.first_cause, and inner_fail as patch 01 raises it
    first = getattr(err, "first_cause", "missing") if err else None
    ifail = ((K.inner_fail(err, kfj_rec, "kicad-cli") if hasattr(K, "inner_fail") else "missing")
             if err and kfj_rec is not None else None)
    return {"first_cause": first, "inner_fail": ifail, "steps": steps, "process_tail": [[r["step"], r["where"]] for r in K.STEPS[n0:]],
            "error": str(err) if err else None, "error_record_is_outer": (err.record is steps[0]) if err else None,
            "error_inner": getattr(err, "inner", "missing") if err else None,
            "error_inner_kept": all(any(x is y for y in steps) for x in err.inner) if err else None,
            "fail_records": K.fail_records([r for r in err.inner if r["step"] == "fab_drc"], "kicad-cli") if err else None,
            "share_lines": shape, "wd": ls(S["wd"]), "evidence": {n: ls(os.path.join(kf, n)) for n in ls(kf)},
            "outer_runs": n_outer, "inner_starts": starts, "outer_env_share": outer_share, "inner_env_share": inner_share,
            "kicad_fail_json": json.load(open(kfj, encoding="utf-8")) if os.path.exists(kfj) else None,
            "stderr_lines": [x.rstrip() for x in cap.getvalue().splitlines() if x.startswith("kicad_step:")]}


def case_inner_pass():
    return run_outer(setup_outer("inner_pass", [{"inner": [{}]}]))


def case_inner_outer_rerun():
    return run_outer(setup_outer("inner_outer_rerun", [{"inner": [{}], "rc": 1}, {"inner": [{}]}]))


def case_inner_budget():
    return run_outer(setup_outer("inner_budget", [{"inner": [{"rc": 1, "write": "none"}, {"rc": 1, "write": "none"}, {}], "rc": 1},
                                                  {"inner": [{}]}]))


def case_inner_budget_mid():
    return run_outer(setup_outer("inner_budget_mid", [{"inner": [{"rc": 1, "write": "none"}, {}], "rc": 1},
                                                      {"inner": [{"rc": 1, "write": "none"}, {}]}]))


# ---- check B 乙 N2: an inner step cut off when its outer step's attempt is timed out or crashes
def case_inner_cut_timeout():
    """the outer attempt 1 is timed out (5 s) while its inner step's attempt 1 runs (sleep 20); attempt 2 passes"""
    return run_outer(setup_outer("inner_cut_timeout", [{"inner": [{"sleep": 20}]}, {"inner": [{}]}], timeout=5))


def case_inner_cut_after_fail():
    """the inner step's attempt 1 fails (exit), its attempt 2 runs (sleep 20) when the outer attempt 1 is timed out
    (14 s); the outer attempt 2 passes"""
    return run_outer(setup_outer("inner_cut_after_fail", [{"inner": [{"rc": 1, "write": "none"}, {"sleep": 20}]},
                                                          {"inner": [{}]}], timeout=14))


def case_inner_first_cause():
    """check B 丙 N4: fab_floor's attempt 1 fails (exit 1) after its fab_drc passed; in attempt 2 fab_drc fails twice
    (no report: the 2nd and 3rd start in the row), has no start left, and fab_floor ends 76. The first failed attempt
    of the row is fab_floor's (exit), not fab_drc's (no_report)"""
    return run_outer(setup_outer("inner_first_cause", [{"inner": [{}], "rc": 1},
                                                       {"inner": [{"write": "none"}, {"write": "none"}]}]))


def case_inner_cut_crash():
    """the outer attempt 1 ends with a Windows fault 2 s in, its inner step's attempt 1 still running (sleep 8); the
    outer attempt 2 passes"""
    return run_outer(setup_outer("inner_cut_crash", [{"inner": [{"sleep": 8}], "die_after": 2}, {"inner": [{}]}]))


def case_records_file():
    S = setup("records_file", [{}])
    rf = os.path.join(S["wd"], "kicad_records.jsonl")
    wtext(rf, "")
    K.RECORDS["path"] = rf
    try:
        steps, ret, err, et, ent = run_case(S, [{}, {"env": plan_env(S, "apply:exit:1")}])
        man = {"step": "pass1", "where": "S0", "ok": True, "tries": [{"try": 1, "rc": 0, "timeout": False, "s": 0.1,
                                                                      "report": True, "cause": None}], "failed_s": 0}
        with K.context("S0") as got0:
            K.keep(man)
        K.started("ref", 1, "S0j")
    finally:
        K.RECORDS["path"] = None
    lines = jsonl(rf)
    recs, running = K.read_records(rf)
    K.keep(dict(man, step="after_unset"))
    K.started("after_unset", 1, None)
    return {"lines": [["start", x["start"], x["where"], x["try"]] if "start" in x else
                      ["end", x["end"], x["where"], x["try"], x["attempt"]["cause"]] if "end" in x else
                      ["record", x["record"]["step"], x["record"]["where"], len(x["record"]["tries"])] for x in lines],
            "records_equal": recs == steps + [man], "kept_in_context": got0 == [man], "running": running,
            "unset_writes_nothing": jsonl(rf) == lines,
            # check B 乙 N1: every start line has its time, every end line the attempt's record as the step record has it
            "start_times": all(isinstance(x.get("t"), (int, float)) for x in lines if "start" in x),
            "end_attempts_equal": [x["attempt"] for x in lines if "end" in x] == [t for r in steps for t in r["tries"]]}


def case_fail_records():
    A = {"step": "fab_drc", "where": "bench", "ok": True, "tries": [{"try": 1, "rc": 1, "cause": "exit"},
                                                                    {"try": 2, "rc": 0, "cause": None}], "failed_s": 10.2}
    B = {"step": "fab_drc", "where": "bench", "ok": False, "tries": [{"try": 1, "rc": -11, "cause": "signal"}], "failed_s": 0.3}
    return {"two": K.fail_records([A, B], "kicad-cli"), "none": K.fail_records([], "kicad-cli"),
            "one_is_fail_record": K.fail_records([B], "kicad-cli") == K.fail_record(B, "kicad-cli")}


JUDGE_REPO = os.environ.get("CRASHRETRY_JUDGE_REPO") or r"D:\fuether\pcb-route"
JUDGE_NAMES_REV = os.environ.get("CRASHRETRY_JUDGE_NAMES_REV") or "62b4756"   # judgefix, patch 05 applied


def judge_step_names():
    """KICAD_STEP_NAMES of tools/judge_hard.py at JUDGE_NAMES_REV (read from git, literal_eval); None when unreadable"""
    import ast
    import subprocess
    git = os.environ.get("CRASHRETRY_TEST_GIT") or r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe"
    p = subprocess.run([git, "-C", JUDGE_REPO, "show", JUDGE_NAMES_REV + ":tools/judge_hard.py"], capture_output=True)
    if p.returncode:
        return None
    for s in ast.parse(p.stdout.decode("utf-8")).body:
        if isinstance(s, ast.Assign) and any(getattr(t, "id", None) == "KICAD_STEP_NAMES" for t in s.targets):
            return ast.literal_eval(s.value)
    return None


def case_judge_side_hard():
    """JUDGE_MERGED 2.7 (coordinator 18:05, check B's note on M3): the hard-tier judge's records (`where` =
    judge_hard.KICAD_STEP_NAMES["where"], "hard") stay outside the board's failed seconds, like S0j's and the
    reference's. They are told by `where`: their step names (side, ref_side, side_ref, drc, ref_drc) overlap the
    sign-off's own `drc`. M3's own steps (where "M3") are the board's. The router's copy of the label equals the judge's
    constant (judgefix 62b4756, read from git)"""
    def rec(step, where, failed):
        return {"step": step, "where": where, "ok": True, "tries": [{"try": 1}], "failed_s": failed}
    recs = [rec("pass1", "S0", 10.0), rec("ref", "S0j", 1.0), rec("apply", "S6", 2.0), rec("drc", "S6", 7.0),
            rec("ref_drc", "S6", 3.0), rec("apply_nofill", "M3", 4.0), rec("ref_side", "hard", 20.0),
            rec("drc", "hard", 5.0), rec("side", "hard", 6.0), rec("side_ref", "hard", 8.0)]
    row = {}
    K.row_fields(row, recs)
    names = judge_step_names()
    return {"t_kicad_failed_s": row["t_kicad_failed_s"],
            "judge_side": ["%s@%s" % (r["step"], r["where"]) for r in recs if K.judge_side(r)],
            "wheres": list(K.JUDGE_SIDE_WHERES),
            "hard_where_is_judges": (names.get("where") in K.JUDGE_SIDE_WHERES) if names else "judge constant not read"}


def case_stop_cause():
    """J2's R2-14 (coordinator 11-17 00:1x): the attempt after which a step that did not pass ran no further attempt
    names why, `stop_cause`: input_changed, no_rerun, tries_used, row_starts_used, user_config_changed (S0 / S0j's own
    runs also put_back_failed; a step its process's end cut off: process_ended). after.inputs lists a changed project
    file outside every watch folder ("changed: ..."), which does not stop the step, so it cannot say why the step
    stopped: here a step stopped by a no_rerun status with such a file changed says no_rerun (proj_no_rerun); the same
    change with a status that is rerun runs again and passes (proj_rerun, no stop_cause); a changed command-line file
    says input_changed (input). Watch folders: none"""
    out = {}
    for nm, kw in (("proj_no_rerun", {"no_rerun": (3,)}), ("proj_rerun", {}), ("input", {})):
        S = setup("stop_cause_" + nm, [])
        pro, apply_json = os.path.join(S["wd"], "bare.kicad_pro"), os.path.join(S["wd"], "apply.json")
        plan = {"proj_no_rerun": [{"modify": {pro: "PRO-CHANGED"}, "rc": 3}],
                "proj_rerun": [{"modify": {pro: "PRO-CHANGED"}, "rc": 1}, {}],
                "input": [{"modify": {apply_json: '{"tracks": [1]}'}, "rc": 1}]}[nm]
        with open(os.path.join(S["st"], "plan.json"), "w", encoding="utf-8") as f:
            json.dump(plan, f)
        K.FAILED["path"] = None
        cap, real = io.StringIO(), sys.stderr
        sys.stderr = cap
        try:
            with K.context("S6") as got:
                try:
                    K.run("apply", S["argv"], S["reports"], watch=(), env=S["env"], **kw)
                except K.KicadStepError:
                    pass
        finally:
            sys.stderr = real
        rec = list(got)[-1]
        out[nm] = {"ok": rec["ok"], "stop_cause": [t.get("stop_cause") for t in rec["tries"]],
                   "inputs": [(t.get("after") or {}).get("inputs") for t in rec["tries"]], "runs": runs(S)}
    return out


USER_CFG_REV = os.environ.get("CRASHRETRY_USER_CFG_REV") or "6b90f29"   # judgefix: user_config_state / _changes


def user_cfg_module(folder, with_fns=True):
    """a stand-in harness kicad_env for case user_config: user_config_state and user_config_changes as judgefix
    USER_CFG_REV has them in harness/kicad_env.py (read from git, their source run here) on the fake user folder
    `folder`; with_fns False: a harness without them (judge master). None when the source cannot be read"""
    import ast
    import subprocess
    import types
    m = types.ModuleType("kicad_env")
    m.kicad_env = lambda: dict(os.environ)   # not reached: the case passes env
    if not with_fns:
        return m
    git = os.environ.get("CRASHRETRY_TEST_GIT") or r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe"
    p = subprocess.run([git, "-C", JUDGE_REPO, "show", USER_CFG_REV + ":harness/kicad_env.py"], capture_output=True)
    if p.returncode:
        return None
    ns = {"os": os, "USER_CONFIG_DIR": folder}
    for s in ast.parse(p.stdout.decode("utf-8")).body:
        if isinstance(s, ast.FunctionDef) and s.name in ("user_config_state", "user_config_changes"):
            exec(compile(ast.Module([s], []), "kicad_env@" + USER_CFG_REV, "exec"), ns)  # noqa: S102
    if "user_config_state" not in ns or "user_config_changes" not in ns:
        return None
    m.user_config_state, m.user_config_changes = ns["user_config_state"], ns["user_config_changes"]
    return m


def case_user_config():
    """The user's own KiCad config (JUDGE_MERGED 3.4: our KiCad processes never read or write the user's KiCad folders;
    after each run their files are compared, and a difference stops further KiCad starts until the director clears it;
    the director's 11-16 17:2x PC rule; coordinator 17:58). On Windows run() takes harness
    kicad_env.user_config_state() before each attempt and user_config_changes(before, user_config_state()) after it.
    A non-empty list: no further attempt; the attempt record keeps its 2.2 fields and cause and lists the files in
    `user_config`; the step's record is not ok; the step ends with KicadRunStop("user_config_changed") (a stop, no
    KicadStepError, so no failure row), its record as .step_record; every later run() of the process is refused
    before any attempt (USER_CFG_STOP; cleared only by hand). No change: as before (no `user_config` key). Not
    Windows (USER_CFG_WIN False): no check. A harness without the two functions (judge master): no check, one stderr
    note per process. The folder is a fake one under TMP; the two functions are judgefix 6b90f29's, read from git"""
    U = os.path.join(TMP, "user_cfg", "kicad", "9.0")
    wtext(os.path.join(U, "kicad_common.json"), '{"system": {"language": "English"}}')
    wtext(os.path.join(U, "pcbnew.json"), "{}")
    variants = (
        ("pass_changed", [{"modify": {os.path.join(U, "pcbnew.json"): '{"changed": 1}'}}], True, True, 2),
        ("fail_added", [{"rc": 1, "modify": {os.path.join(U, "new.json"): "x"}}], True, True, 1),
        ("second_try", [{"rc": 1}, {"modify": {os.path.join(U, "kicad_common.json"): "y"}}], True, True, 1),
        ("unchanged", [{}], True, True, 1),
        ("not_windows", [{"modify": {os.path.join(U, "pcbnew.json"): "z"}}], False, True, 1),
        ("no_functions", [{"modify": {os.path.join(U, "pcbnew.json"): "w"}}], True, False, 2),
        ("between", [{}], True, True, 2))
    # between: the first call changes nothing; the folder changes before the second call (no KiCad attempt running);
    # the second call's attempt changes nothing itself, and the change is seen against the first state the process
    # took (JUDGE_MERGED 3.4: "compared with the recorded sha256")
    mid = {"between": lambda: wtext(os.path.join(U, "between.json"), "b")}
    out = {}
    real_mod = sys.modules.get("kicad_env")
    try:
        for nm, plan, win, fns, n in variants:
            S = setup("user_config_" + nm, plan)
            mod = user_cfg_module(U, fns)
            if mod is None:
                out[nm] = "judge functions not read"
                continue
            sys.modules["kicad_env"] = mod
            K.USER_CFG_WIN = win
            for a in ("USER_CFG_STOP", "USER_CFG_NOTED", "USER_CFG_BASE"):   # the director's clearing, and the note
                if hasattr(K, a):
                    getattr(K, a).clear()
            cap, real = io.StringIO(), sys.stderr
            sys.stderr = cap
            calls = []
            try:
                with K.context("S6") as got:
                    for i in range(n):
                        if i == 1 and nm in mid:
                            mid[nm]()
                        try:
                            K.run("apply", S["argv"], S["reports"], watch=(S["wd"],), env=S["env"])
                            calls.append({"type": None})
                        except BaseException as e:  # noqa: BLE001
                            sr = getattr(e, "step_record", "missing")
                            calls.append({"type": type(e).__name__, "cause": getattr(e, "cause", None),
                                          "step": getattr(e, "step", None), "where": getattr(e, "where", None),
                                          "text": getattr(e, "text", None) or str(e),
                                          "step_record": ("this step" if got and sr is got[-1] and len(got) == len(calls) + 1
                                                          else sr if sr in (None, "missing") else "another")})
            finally:
                sys.stderr = real
            out[nm] = {"calls": calls, "records": list(got), "runs": runs(S),
                       "stopped": bool(getattr(K, "USER_CFG_STOP", None)),
                       "stderr_lines": [x.rstrip() for x in cap.getvalue().splitlines() if x.startswith("kicad_step:")]}
    finally:
        K.USER_CFG_WIN = False
        for a in ("USER_CFG_STOP", "USER_CFG_BASE"):
            if hasattr(K, a):
                getattr(K, a).clear()
        if real_mod is None:
            sys.modules.pop("kicad_env", None)
        else:
            sys.modules["kicad_env"] = real_mod
    return out


DEAD_STRIP = {"step": "strip", "where": "S0", "ok": True, "tries": [{"try": 1, "rc": 0, "timeout": False, "s": 0.2, "report": True, "cause": None}], "failed_s": 0}
DEAD_PASS1 = {"step": "pass1", "where": "S0", "ok": True, "tries": [{"try": 1, "rc": -11, "timeout": False, "s": 0.4, "report": False, "cause": "signal", "err": "E"},
                                                                    {"try": 2, "rc": 0, "timeout": False, "s": 0.5, "report": True, "cause": None}], "failed_s": 10.5}
DEAD_REF = {"step": "ref", "where": "S0j", "ok": True, "tries": [{"try": 1, "rc": 75, "timeout": False, "s": 1.0, "report": False, "cause": "exit", "err": ""},
                                                                 {"try": 2, "rc": 0, "timeout": False, "s": 1.0, "report": True, "cause": None}], "failed_s": 12.0}
DEAD_AFTER = {"moved": [], "inputs": "same", "config": "not checked", "cache": "not checked", "wait_s": 10}


def dead_lines(now):
    """a board process's records file as the helper writes it since check B's 乙 N1: per attempt a start line with its
    time and an end line with its attempt record, per step its record at its end; S0's strip, pass1 (crash, rerun) and
    S0j's ref (exit 75, rerun) ended; S6's apply started 20 s before `now` and still running"""
    def run(rec, ago):
        out = []
        for i, a in enumerate(rec["tries"]):
            out.append({"start": rec["step"], "where": rec["where"], "try": a["try"], "t": now - ago + 12 * i})
            out.append({"end": rec["step"], "where": rec["where"], "try": a["try"], "attempt": a})
        return out + [{"record": rec}]
    return (run(DEAD_STRIP, 90) + run(DEAD_PASS1, 80) + run(DEAD_REF, 50) +
            [{"start": "apply", "where": "S6", "try": 1, "t": now - 20}])


def case_dead_row():
    d = os.path.join(TMP, "dead_row")
    os.makedirs(d)
    rf = os.path.join(d, "kicad_records.jsonl")

    def put(lines, age=0):
        with open(rf, "w", encoding="utf-8") as f:
            for x in lines:
                f.write(json.dumps(x) + "\n")
        if age:
            t = time.time() - age
            os.utime(rf, (t, t))

    def dead(rc, timed_out, t0=None):
        row = {"error": "timeout" if timed_out else "crash rc=%s (no fresh row.json)" % rc, "tail": "", "crash": True}
        K.dead_row(row, d, time.time() - 5 if t0 is None else t0, rc, timed_out)
        return row
    out = {}
    lines = dead_lines(time.time())
    put(lines)
    out["crash"] = dead(3, False)
    out["keys"] = list(out["crash"])
    out["timeout"] = dead(1, True)
    out["fault"] = dead(0xC0000005, False)
    out["posix_signal"] = dead(-11, False)
    out["exit0"] = dead(0, False)
    # check B 乙 N1: apply's attempt 1 crashed, its rerun was running when the bench's time limit ended the run
    a1 = {"try": 1, "rc": 0xC0000005, "timeout": False, "s": 0.3, "report": False, "cause": "signal", "err": "", "after": DEAD_AFTER}
    now = time.time()
    put(lines[:-1] + [{"start": "apply", "where": "S6", "try": 1, "t": now - 20},
                      {"end": "apply", "where": "S6", "try": 1, "attempt": a1},
                      {"start": "apply", "where": "S6", "try": 2, "t": now - 5}])
    out["running_retried"] = dead(1, True)
    # apply's attempt 1 failed and the process died in the checks or the wait before attempt 2
    a1x = {"try": 1, "rc": 1, "timeout": False, "s": 0.3, "report": False, "cause": "exit", "err": "E", "after": DEAD_AFTER}
    put(lines[:-1] + [{"start": "apply", "where": "S6", "try": 1, "t": now - 20},
                      {"end": "apply", "where": "S6", "try": 1, "attempt": a1x}])
    out["in_wait"] = dead(3, False)
    put(lines[:-1])
    out["between_steps"] = dead(3, False)
    out["timeout_between"] = dead(1, True)   # check B 丙 N3: the bench's time limit, no KiCad step running
    put(lines, age=100)
    out["stale"] = dead(3, False)
    os.replace(rf, rf + ".moved")
    out["no_file"] = dead(3, False)
    return out


def case_job_restore():
    d = os.path.join(TMP, "job_restore")
    job, fails = os.path.join(d, "job"), os.path.join(d, "wd", "kicad_fail")
    j = lambda *p: os.path.join(*p)  # noqa: E731
    out = {}
    with env_set({"PCBR_KICAD_JOBDIR": None}):
        out["unset"] = [K.job_snapshot(), list(K.job_restore(None, fails, "pass1_try1"))]
    wtext(j(job, "config", "kicad_common.json"), "CFG")
    wtext(j(job, "config", "9.0", "pcbnew.json"), "PCB")
    os.makedirs(j(job, "cache"))
    before = tree_text(job)
    with env_set({"PCBR_KICAD_JOBDIR": job}):
        snap = K.job_snapshot()
    wtext(j(job, "config", "kicad_common.json"), "CHANGED")
    wtext(j(job, "config", "new.json"), "N")
    wtext(j(job, "cache", "c.bin"), "C")
    testkeep.remove(j(job, "config", "9.0", "pcbnew.json"), away=True)   # away: job_restore reads this folder
    out["changed"] = list(K.job_restore(snap, fails, "pass1_try1"))
    out["changed_back"] = tree_text(job) == before
    ev = j(fails, "pass1_try1")
    out["changed_evidence"] = {"jobdir_config": tree_text(j(ev, "jobdir_config"))[0], "jobdir_cache": tree_text(j(ev, "jobdir_cache"))[0]}
    out["same"] = list(K.job_restore(snap, fails, "pass1_try2"))
    out["fails_dir"] = ls(fails)
    wtext(j(job, "config", "kicad_common.json"), "CHANGED AGAIN")
    real = K._restore_tree
    K._restore_tree = lambda root, noted, ev_dir: []   # a put-back that does not take: the check must see it
    try:
        out["check_fails"] = list(K.job_restore(snap, fails, "pass1_try3"))
    finally:
        K._restore_tree = real
    import hashlib
    out["listing_hash_form"] = K.listing_hash({"files": {"a/b.json": b"x"}, "dirs": {"a"}}) == hashlib.sha256(
        ("a/b.json, " + hashlib.sha256(b"x").hexdigest()).encode("utf-8")).hexdigest()
    return out


USER_CFG_REV_LINUX = os.environ.get("CRASHRETRY_USER_CFG_REV_LINUX") or "852641e"   # judge link 1: the Linux half
LINUX_CHILD = r"""
import ast, functools, hashlib, json, os, shutil, subprocess, sys, threading, time, types   # the stdlib first, as it is
a = json.loads(sys.argv[1])
os.name = "posix"   # then the box, as kicad_step sees it at import (its gate was USER_CFG_WIN = os.name == "nt")
sys.path.insert(0, a["py"])
ns = {"os": os, "_IS_WIN": False}
for s in ast.parse(open(a["src"], encoding="utf-8").read()).body:
    if isinstance(s, ast.FunctionDef) and s.name in ("user_config_dirs", "_file_entry", "user_config_state",
                                                       "user_config_changes"):
        exec(compile(ast.Module([s], []), "kicad_env@" + a["rev"], "exec"), ns)
m = types.ModuleType("kicad_env")
m.user_config_state = functools.partial(ns["user_config_state"], env={"HOME": a["home"]}, is_win=False)
m.user_config_changes = ns["user_config_changes"]
sys.modules["kicad_env"] = m
import kicad_step as K
H = a["home"].replace("\\", "/").rstrip("/") + "/"
rel = lambda ks: sorted(k[len(H):] if k.startswith(H) else k for k in ks)
def refused():
    try:
        K.user_cfg_refuse("apply", "S6")
        return None
    except K.KicadRunStop as e:
        return e.cause
fns = K.user_cfg_fns()
out = {"check_on": fns is not None}
if fns:
    b = K.user_cfg_take(fns)
    out["scope"] = {k[len(H):]: v for k, v in b.items() if k[len(H):] in (".config/kicad/", ".cache/kicad/", ".local/share/kicad/")}
    with open(os.path.join(a["home"], ".local", "share", "kicad", "9.0", "new.json"), "w") as f:
        f.write("x")
    att = {}
    out["changed_1"] = rel(K.user_cfg_check(fns, b, att, "apply", "S6", 1))
    out["attempt_user_config_1"] = rel(att.get("user_config") or [])
    out["refused_1"] = refused()
    K.user_cfg_clear()
    b2 = K.user_cfg_take(fns)
    os.makedirs(os.path.join(a["home"], ".cache", "kicad"))
    out["changed_2"] = rel(K.user_cfg_check(fns, b2, {}, "apply", "S6", 1))
    out["refused_2"] = refused()
print("OUT " + json.dumps(out))
"""


def case_user_config_linux():
    """JM 3.4 bullet 5 ("On every platform ... after each run their files are compared ..., and a difference stops
    further KiCad starts"; coordinator 11-17 01:58 on J's line 23): on the box (Linux) run()'s check of the user's own
    KiCad config runs too, over root's ~/.config/kicad, ~/.cache/kicad and ~/.local/share/kicad (the judge's
    user_config_state, its Linux half: judge link 1 852641e, USER_CFG_REV_LINUX). Simulated on the PC: a child python
    sets os.name = "posix" before it imports kicad_step, with a stand-in harness kicad_env whose user_config_state reads
    a fake HOME as Linux. A file written under ~/.local/share/kicad after the state is taken, then (after the director's
    clearing) a ~/.cache/kicad folder that appears: each is listed, the attempt keeps it in `user_config`, and the next
    KiCad start is refused (KicadRunStop user_config_changed). Before this (USER_CFG_WIN = os.name == "nt"): no check
    off Windows"""
    import subprocess
    H = os.path.join(TMP, "user_cfg_linux", "home")
    wtext(os.path.join(H, ".config", "kicad", "9.0", "kicad.json"), "{}")
    os.makedirs(os.path.join(H, ".local", "share", "kicad", "9.0"), exist_ok=True)
    git = os.environ.get("CRASHRETRY_TEST_GIT") or r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe"
    p = subprocess.run([git, "-C", JUDGE_REPO, "show", USER_CFG_REV_LINUX + ":harness/kicad_env.py"], capture_output=True)
    if p.returncode:
        return "judge functions not read"
    src = os.path.join(TMP, "user_cfg_linux", "kicad_env_%s.py" % USER_CFG_REV_LINUX)
    with open(src, "wb") as f:
        f.write(p.stdout)
    arg = json.dumps({"py": PY, "src": src, "rev": USER_CFG_REV_LINUX, "home": H})
    c = subprocess.run([sys.executable, "-I", "-B", "-c", LINUX_CHILD, arg], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300)
    got = [x[4:] for x in c.stdout.splitlines() if x.startswith("OUT ")]
    out = json.loads(got[-1]) if got else {"stderr": c.stderr[-600:]}
    out["child_rc"] = c.returncode
    return out


def case_call_id():
    """Every kicad_step.run call has a `call_id` (coordinator 11-17 02:2x; JUDGE_MERGED 2.4 "per step per row", 2.5,
    5.9: two calls that write the same (step, where) in one row, e.g. the bench's strict_drc on our board and on the
    human's (harness evaluate.py:430, :432), or the hard tier's two (drc, hard), must be told apart). A string, not
    repeated in any process of the row; on every step record and on the records file's start and end lines. An inner
    step (fab_floor's fab_drc) carries the call_id of the outer call it runs in, over all the outer call's attempts.
    S0 / S0j's own runs pass theirs to started / ended. A cut record (dead_row) keeps its start lines' call_id.
    bench: strict_drc twice in the context "bench", the first with a failed attempt and a rerun. inner: fab_floor
    (fakeouter.py) with 3 attempts, the first two ending 1, each running fab_drc once. Before: no call_id anywhere.
    Line 32, ruled 11-17 11:10: every kicad_steps.jsonl line carries its call's call_id too (an inner step's lines the
    outer call's); before that ruling's code, those lines had none"""
    import re
    ce = getattr(K, "CALL_ENV", "PCBR_KICAD_CALL_ID")
    is_id = lambda x: isinstance(x, str) and re.fullmatch(r"[0-9a-f]{32}", x) is not None  # noqa: E731
    out = {}
    # bench: two calls of one (step, where)
    S = setup("call_id_bench", [{"rc": 1}, {}, {}])
    rf = os.path.join(S["wd"], "kicad_records.jsonl")
    wtext(rf, "")
    K.RECORDS["path"] = rf
    K.FAILED["path"] = None
    cap, real = io.StringIO(), sys.stderr
    sys.stderr = cap
    try:
        with K.context("bench") as got:
            for _ in range(2):
                K.run("strict_drc", S["argv"], S["reports"], watch=(S["wd"],), env=S["env"])
    finally:
        sys.stderr = real
        K.RECORDS["path"] = None
    recs = list(got)
    ids = [r.get("call_id") for r in recs]
    idx = lambda c: ids.index(c) if c is not None and c in ids else None  # noqa: E731
    out["bench"] = {
        "records": [[r["step"], r["where"], len(r["tries"])] for r in recs], "ids_form": [is_id(x) for x in ids],
        "distinct": None not in ids and len(set(ids)) == len(ids),
        "lines": [["start", x["start"], x["try"], idx(x.get("call_id"))] if "start" in x else
                  ["end", x["end"], x["try"], idx(x.get("call_id"))] if "end" in x else
                  ["record", x["record"]["step"], len(x["record"]["tries"]), idx(x["record"].get("call_id"))]
                  for x in jsonl(rf)],
        # Line 32, ruled 11-17 11:10: the log kicad_steps.jsonl (no context log: next to the first report) carries it too
        "jsonl": [["end" if "rc" in x else "start", x["step"], x["try"], idx(x.get("call_id"))]
                  for x in jsonl(os.path.join(S["wd"], "kicad_steps.jsonl")) or []]}
    # inner: one outer call, its 3 attempts, fab_drc in each
    S2 = setup_outer("call_id_inner", [{"inner": [{}], "rc": 1}, {"inner": [{}], "rc": 1}, {"inner": [{}]}])
    o = run_outer(S2)
    steps = o["steps"]
    oid = steps[0].get("call_id") if steps else None
    up = lambda e: {k.upper(): v for k, v in e.items()}  # noqa: E731
    share = jsonl(S2["out"] + ".kicad_records.jsonl") or []
    child_env = []
    for k in range(1, o["outer_runs"] + 1):
        p = os.path.join(S2["st"], "inner%d" % k, "run1.json")
        if os.path.exists(p):
            child_env.append(ce in up(json.load(open(p, encoding="utf-8"))["env"]))
    out["inner"] = {
        "records": [[r["step"], r["where"], len(r["tries"])] for r in steps], "outer_id_form": is_id(oid),
        "inner_ids_are_outer": [oid is not None and r.get("call_id") == oid for r in steps[1:]],
        "share_lines_id_is_outer": [["start" if "start" in x else "end" if "end" in x else "record",
                                     oid is not None and (x.get("call_id") if "record" not in x else x["record"].get("call_id")) == oid]
                                    for x in share if "outer" not in x],
        "outer_program_env": [up(json.load(open(os.path.join(S2["st"], "outer%d.json" % k), encoding="utf-8"))["env"]).get(ce) == oid
                              and oid is not None for k in range(1, o["outer_runs"] + 1)],
        "inner_child_env_has_it": child_env, "inner_starts": o["inner_starts"],
        "kicad_fail_json": o["kicad_fail_json"],
        # Line 32, ruled 11-17 11:10: the outer call's log lines and the inner program's own log lines (next to its
        # report, <state>\inner<k>\kicad_steps.jsonl) carry the outer call's call_id
        "outer_jsonl_id_is_outer": [["end" if "rc" in x else "start", oid is not None and x.get("call_id") == oid]
                                    for x in jsonl(os.path.join(S2["wd"], "kicad_steps.jsonl")) or []],
        "inner_jsonl_id_is_outer": [["end" if "rc" in x else "start", oid is not None and x.get("call_id") == oid]
                                    for k in range(1, o["outer_runs"] + 1)
                                    for x in jsonl(os.path.join(S2["st"], "inner%d" % k, "kicad_steps.jsonl")) or []]}
    # S0 / S0j's own runs: started / ended take the call_id; a cut record keeps it
    d = os.path.join(TMP, "call_id_s0")
    os.makedirs(d)
    rf2 = os.path.join(d, "kicad_records.jsonl")
    wtext(rf2, "")
    K.RECORDS["path"] = rf2
    cid = "0123456789abcdef0123456789abcdef"
    att = {"try": 1, "rc": 1, "timeout": False, "s": 0.3, "report": False, "cause": "exit", "err": ""}
    try:
        K.started("pass1", 1, "S0", cid)
        K.ended("pass1", 1, "S0", att, cid)
        K.started("pass1", 2, "S0", cid)
        api = "ok"
    except TypeError as e:
        api = "TypeError: %s" % e
    finally:
        K.RECORDS["path"] = None
    row = {"error": "crash", "tail": "", "crash": True}
    K.dead_row(row, d, time.time() - 5, 3, False)
    out["s0"] = {"api": api, "lines": [[x.get("start") or x.get("end"), x.get("call_id")] for x in jsonl(rf2)],
                 "cut_record_call_id": [r.get("call_id") for r in row["kicad_steps"]]}
    return out


CASES = [("pass", case_pass), ("plan_exit_1", case_plan_exit_1), ("plan_signal_1", case_plan_signal_1),
         ("plan_no_report_1", case_plan_no_report_1), ("bad_json_report", case_bad_json_report),
         ("timeout_3", case_timeout_3), ("plan_exit_3", case_plan_exit_3), ("mixed_kind", case_mixed_kind),
         ("no_rerun", case_no_rerun), ("inner_record_kept", case_inner_record_kept), ("input_changed", case_input_changed), ("project_files", case_project_files),
         ("jobdir", case_jobdir), ("jobdir_missing", case_jobdir_missing), ("jobdir_kcfg_layout", case_jobdir_kcfg_layout),
         ("evidence_name_taken", case_evidence_name_taken), ("ok_rcs", case_ok_rcs),
         ("rc5_default", case_rc5_default), ("hooks_inert", case_hooks_inert), ("threads", case_threads),
         ("no_context", case_no_context), ("rerun_wait", case_rerun_wait), ("attempt_record", case_attempt_record),
         ("inner_pass", case_inner_pass), ("inner_outer_rerun", case_inner_outer_rerun), ("inner_budget", case_inner_budget),
         ("inner_budget_mid", case_inner_budget_mid), ("inner_cut_timeout", case_inner_cut_timeout),
         ("inner_cut_after_fail", case_inner_cut_after_fail), ("inner_cut_crash", case_inner_cut_crash),
         ("inner_first_cause", case_inner_first_cause),
         ("records_file", case_records_file), ("fail_records", case_fail_records),
         ("dead_row", case_dead_row), ("job_restore", case_job_restore), ("judge_side_hard", case_judge_side_hard),
         ("env_refusal", case_env_refusal), ("user_config", case_user_config), ("stop_cause", case_stop_cause),
         ("user_config_linux", case_user_config_linux), ("call_id", case_call_id)]
missing = sorted(set(EXP) - {n for n, _ in CASES})
if missing:
    print("FAIL fixture cases without a test: %s" % missing)
    FAIL.append("fixtures")
for name, fn in CASES:
    if ONLY and name not in ONLY.split(","):
        continue
    try:
        report(name, fn())
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FAIL %s: raised %r" % (name, ex))
        FAIL.append(name)
if OBSERVED:
    with open(OBSERVED, "w", encoding="utf-8") as f:
        json.dump(OBS, f, indent=1)
print("temp files (small, left in place): %s" % TMP)
print("FAILED: %s" % FAIL if FAIL else "all ok")
sys.exit(1 if FAIL else 0)
