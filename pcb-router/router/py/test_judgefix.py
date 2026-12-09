"""Judge-fix phase 2, router side: unit tests against test_fixtures/judgefix/expected.json (written before the code).

Ground: the judge repo's pcb-family/judge_freeze/JUDGE_MERGED.md 1.1 / 1.8 (the pin), X5, X7, X14 (kinds), X15 (the
_pipeline names) and MERGED.md Q1 1.3-1.5 (the one project-file function). It runs in a combined tree: this router/py
beside the judge-fix harness/, tools/, box/ (judge repo tools/combo_tree.py), so signoff and pipeline import the new
harness/kpro.py. No KiCad and no pcbr process: the two bench cases run a plain python child (about 6 s).

  venv python -B -I <combo>/router/py/test_judgefix.py
"""
import hashlib
import inspect
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix="jftest_")
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
os.environ.pop("PCB_JENV", None)
import bench  # noqa: E402
import pipeline as P  # noqa: E402
import signoff  # noqa: E402
import evaluate  # noqa: E402
import kpro  # noqa: E402

EXP = json.load(open(os.path.join(HERE, "test_fixtures", "judgefix", "expected.json"), encoding="utf-8"))
RES = []
FAB = ("fab_floor_width", "fab_floor_clearance", "impedance_neck", "pair_neck_mismatch")


def case(name, got, want):
    RES.append((name, got == want, got, want))


def wtext(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def raises(fn, *a):
    try:
        fn(*a)
        return False
    except Exception:  # noqa: BLE001
        return True


# ---- bench rows (X14.a): timeout and crash rows from run_one_lockfair
root = os.path.join(TMP, "set")
py = sys.executable.replace("\\", "/")
r = P.run_one_lockfair({"id": "t1", "pcb": "x.kicad_pcb"}, root, '"%s" -c "import time; time.sleep(60)"' % py, 1, 1)
w = EXP["bench_timeout_row"]
case("bench timeout row", {k: r.get(k) for k in w}, w)
r = P.run_one_lockfair({"id": "c1", "pcb": "x.kicad_pcb"}, root, '"%s" -c "import sys; sys.exit(3)"' % py, 1, 60)
w = EXP["bench_crash_row"]
case("bench crash row", {"kinds": r.get("kinds"), "crash": r.get("crash"), "bench_timed_out": r.get("bench_timed_out"),
                         "fail_process": (r.get("fail") or {}).get("process"),
                         "error_prefix": str(r.get("error"))[:len(w["error_prefix"])]}, w)

# ---- row kinds (X14.1)
full = {"unconnected": 0, "vias": 1, "wl_exact_mm": 1.0, "time_s": 1.0, "vias_ref": 2, "wl_ref_trim_mm": 2.0,
        "drc_by_type": {}, "drc_route_by_type": {}, "ref_drc_by_type": {}, "ref_drc_route_by_type": {},
        "fab_floor_by_type": {t: 0 for t in FAB}, "router_contract_violations": 0, "s3_backstop": 0, "s5_backstop": 0,
        "backstop": []}
K = EXP["row_kinds"]
rows = {
    "complete result": dict(full),
    "result lacking the human's routing split, no fail record": dict(full, ref_drc_route_by_type=None),
    "result with an S3 backstop flag": dict(full, s3_backstop=1),
    "result with integrity_ok false": dict(full, integrity_ok=False),
    "result whose fab_floor failed (fail_bench), no fab output": dict(
        {k: v for k, v in full.items() if k != "fab_floor_by_type"}, fab_floor_error="KicadStepError(...)",
        router_contract_violations="not checked", fail_bench={"process": "kicad-cli", "step": "fab_drc", "cause": "exit"}),
    "sign-off failed in KiCad (fail process kicad-python)": {"error": "signoff failed: KicadStepError(...)",
                                                              "fail": {"process": "kicad-python", "step": "apply", "cause": "signal"}},
    "our pipeline raised (fail process pipeline, cause error)": {"error": "repair loop failed: ValueError()",
                                                                 "fail": {"process": "pipeline", "step": "repair_loop", "cause": "error"}},
    "pcbr ended by a signal (fail process pcbr, cause signal)": {"error": "detail failed rc=-11",
                                                                 "fail": {"process": "pcbr", "step": "detail", "cause": "signal"}},
    "kept kinds of the bench row": {"error": "timeout", "kinds": ["timeout"], "bench_timed_out": True},
}
for name, row in rows.items():
    case("row_kinds: " + name, bench.row_kinds(row), K[name])

# ---- X15: the judge writes all4 / c2_drc_clean; the sign-off's stay under _pipeline, never moved
row = {"all4_pipeline": True, "c2_drc_clean_pipeline": True, "all4": "stale"}
e = {"all4": False, "c2": False, "router_contract": 0, "router_contract_checked": True}
bench.set_verdict_fields(row, e)
S = EXP["set_verdict_fields"]
case("set_verdict_fields: all4 is the judge's", row["all4"] is False, S["all4 is the judge's"])
case("set_verdict_fields: all4_pipeline kept", row["all4_pipeline"] is True, S["all4_pipeline kept as the sign-off wrote it"])
case("set_verdict_fields: no value moved", row["all4_pipeline"] is True and row["c2_drc_clean_pipeline"] is True, S["no value moved"])

# ---- X7.d: a missing number ranks last
case("_score: missing numbers rank last",
     P._score({"unconnected": None, "vias": None, "wl_exact_mm": None}) <
     P._score({"unconnected": 50, "vias": 100, "wl_exact_mm": 1000.0, "drc_route_errors": 10}),
     EXP["score_missing_numbers_rank_last"])

# ---- the pin (1.1, 1.8)
PN = EXP["pinned"]
jd = os.path.join(TMP, "judge", "b1")
wtext(os.path.join(jd, "ref", "ref_stats.json"), json.dumps({"vias": 5, "wirelength_mm": 10.0, "pinned": True}))
wtext(os.path.join(jd, "human_trim.routes"), "STAT wl_nm 1000\n")
seal = {"pin_id": "P1", "manifest_sha256": "0" * 64,
        "files": {"ref/ref_stats.json": sha(os.path.join(jd, "ref", "ref_stats.json")),
                  "human_trim.routes": sha(os.path.join(jd, "human_trim.routes"))}}
wtext(os.path.join(jd, "PIN.json"), json.dumps(seal))
s, probs = P._pin_check(jd)
case("pin seal ok", {"ok": s is not None and not probs, "problems": len(probs)}, PN["seal ok"])
real = (evaluate.board_stats, evaluate.run_drc)


def boom(*a, **k):
    raise AssertionError("computed under a pin")


evaluate.board_stats = evaluate.run_drc = boom
try:
    ref, secs = signoff.ref_stats(os.path.join(TMP, "orig", "b1.kicad_pcb"), os.path.join(jd, "ref"))
    case("ref_stats reads the pinned file and computes nothing", ref.get("pinned") is True and secs == 0.0,
         PN["ref_stats reads the pinned file and computes nothing"])
    jd2 = os.path.join(TMP, "judge", "b2")
    wtext(os.path.join(jd2, "PIN.json"), json.dumps(dict(seal, files={})))
    case("ref_stats under a pin with no ref_stats.json refuses",
         raises(signoff.ref_stats, os.path.join(TMP, "orig", "b2.kicad_pcb"), os.path.join(jd2, "ref")),
         PN["ref_stats under a pin with no ref_stats.json refuses"])
finally:
    evaluate.board_stats, evaluate.run_drc = real
wtext(os.path.join(jd, "human_trim.routes"), "STAT wl_nm 999\n")
s, probs = P._pin_check(jd)
case("pin seal tampered", {"ok": s is not None and not probs, "problems": len(probs)}, PN["seal tampered"])
jd3 = os.path.join(TMP, "judge", "b3")
os.makedirs(jd3)
os.environ["PCB_JENV"] = os.path.join(TMP, "JENV.json")
g = P._pin_gate(jd3)
case("PCB_JENV without a seal refuses", bool(g[1]), PN["PCB_JENV without a seal refuses"])
os.environ.pop("PCB_JENV")
case("no PCB_JENV and no seal: not pinned, no refusal", P._pin_gate(jd3) == (None, None), PN["no PCB_JENV and no seal: not pinned, no refusal"])

# ---- the ref cache under Q1 1.3 (not pinned: the pin job's and a dev run's path)
RC = EXP["ref_cache (Q1 1.3)"]
excl = {"board": {"design_settings": {"drc_exclusions": ["a|1|2|x|y", "b|3|4|x|y"], "rules": {}}}, "meta": {"v": 1}}
plain = {"board": {"design_settings": {"drc_exclusions": [], "rules": {}}}}
for name, pro, want_key in (("with", excl, "board with exclusions, cache without the project record: remade"),
                            ("without", plain, "board without exclusions, cache without the record: reused")):
    o = os.path.join(TMP, "orig_" + name, "b.kicad_pcb")
    wtext(o, "(kicad_pcb)\n")
    wtext(o[:-10] + ".kicad_pro", json.dumps(pro, indent=2) + "\n")
    cache = os.path.join(TMP, "cache_" + name)
    wtext(os.path.join(cache, "ref_stats.json"), json.dumps({"vias": 1, "wirelength_mm": 1.0, "old": True}))
    evaluate.board_stats = lambda b, workdir=None, step="stats": {"vias": 9, "wirelength_mm": 9.0}
    evaluate.run_drc = lambda b, refill=True, workdir=None, step="drc": {
        "drc_errors": 0, "unconnected": 0, "by_type": {}, "route_by_type": {}, "capped_types": []}
    try:
        ref, _ = signoff.ref_stats(o, cache)
    finally:
        evaluate.board_stats, evaluate.run_drc = real
    case("ref cache: " + want_key, (ref.get("vias") == 9) == (name == "with"), RC[want_key])
    if name == "with":
        case("ref cache: fresh cache records ref_project_sha256 = the function's file",
             ref.get("ref_project_sha256") == kpro.function_sha256(o[:-10] + ".kicad_pro"),
             RC["fresh cache records ref_project_sha256 = the function's file"])

# ---- copy_project through the function (Q1 1.3-1.5)
CP = EXP["copy_project (Q1 1.3-1.5)"]
o = os.path.join(TMP, "orig_with", "b.kicad_pcb")
dst = os.path.join(TMP, "cp")
wtext(os.path.join(dst, "out.kicad_dru"), "(rules stale)\n")
rec = signoff.copy_project(o, dst, "out")
case("copy_project: exclusions emptied in the copy", rec.get("exclusions_emptied"), CP["exclusions emptied in the copy"])
case("copy_project: stale .kicad_dru removed", not os.path.exists(os.path.join(dst, "out.kicad_dru")),
     CP["stale .kicad_dru removed when the board has none"])
wtext(o[:-10] + ".kicad_dru", "(version 1)\n(rule a (constraint clearance (min 0.2mm)))\n")
signoff.copy_project(o, dst, "out")
case("copy_project: board .kicad_dru byte copy", sha(o[:-10] + ".kicad_dru") == sha(os.path.join(dst, "out.kicad_dru")),
     CP["board .kicad_dru copied byte for byte"])

# ---- no ref_from, no FR_RUNS (1.1)
NR = EXP["no ref_from anywhere"]
case("signoff.signoff params", sorted(inspect.signature(signoff.signoff).parameters), NR["signoff.signoff params"])
case("pipeline has FR_RUNS", hasattr(P, "FR_RUNS"), NR["pipeline has FR_RUNS"])

# ---- X15 names at the source
X = EXP["X15 names at the source"]
src_s = open(signoff.__file__, encoding="utf-8").read()
src_p = open(P.__file__, encoding="utf-8").read()
case("X15 signoff writes all4", bool(re.search(r'\["all4"\]\s*=[^=]', src_s)), X["signoff writes all4"])
case("X15 signoff writes c2_drc_clean", bool(re.search(r'\["c2_drc_clean"\]\s*=[^=]', src_s)), X["signoff writes c2_drc_clean"])
case("X15 signoff writes all4_pipeline", bool(re.search(r'\["all4_pipeline"\]\s*=[^=]', src_s)), X["signoff writes all4_pipeline"])
case("X15 signoff writes c2_drc_clean_pipeline", bool(re.search(r'\["c2_drc_clean_pipeline"\]\s*=[^=]', src_s)),
     X["signoff writes c2_drc_clean_pipeline"])
case("X15 pipeline writes all4", bool(re.search(r'\["all4"\]\s*=[^=]', src_p)), X["pipeline writes all4"])
case("X15 pipeline writes all4_pipeline", bool(re.search(r'\["all4_pipeline"\]\s*=[^=]', src_p)), X["pipeline writes all4_pipeline"])

# ---- the leak guard and REF_ENV_KEYS (1.6, 1.12)
import ingest  # noqa: E402
LG = EXP.get("leak guard (1.12)") or {}


def refused(path):
    try:
        ingest.check_router_call(["pcbr", "detail", path], {})
        return False
    except ingest.LeakError:
        return True


for name, path in (("pin dir", r"C:\data\judge_pins\P1\pw\b1\board.pcbr"),
                   ("pin manifest", r"D:\r\pins\REF_PIN_P1.json"),
                   ("seal", r"C:\x\boards\b1\PIN.json"),
                   ("router file", r"C:\x\boards\b1\opt.routes")):
    case("leak guard: " + name, refused(path), LG.get(name))
case("REF_ENV_KEYS holds the 1.6 list and the Rust side", all(k in getattr(ingest, "REF_ENV_KEYS", ()) for k in (
    "PCBR_A16", "PCBR_S0_FILL1", "PCBR_KICAD_THREADS", "PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN", "PCBR_NECKS", "PCBR_VIP",
    "PCBR_GUIDE_NECK", "PCBR_PAIR_CLASSGAP", "PCBR_ROLES", "PCBR_RGRID", "PCBR_RGRID_N")), LG.get("REF_ENV_KEYS"))

# ---- M15 part c (RUN_RECORDS.md rules 1-2; JM 5.6): run_one_lockfair hands its caller the board process's command,
# argument vector, working dir, env and work dir just before the process starts (the caller writes the run record)
RRX = EXP.get("run_record callback (M15 part c)") or {}
import plat  # noqa: E402
sig = inspect.signature(P.run_one_lockfair).parameters
case("run_record: parameter, default None", "run_record" in sig and sig["run_record"].default is None,
     RRX.get("parameter run_record, default None"))
mark = os.path.join(TMP, "rr_child_ran").replace("\\", "/")
child = '"%s" -c "open(\'%s\', \'w\').close()"' % (py, mark)
seen = []


def rr_cb(**kw):
    seen.append(dict(kw, _child_ran=os.path.exists(mark)))


try:
    P.run_one_lockfair({"id": "rr1", "pcb": "x.kicad_pcb"}, root, child, 1, 60, run_record=rr_cb)
except TypeError:   # before the code: no run_record parameter
    pass
s0 = seen[0] if seen else {}
case("run_record: called once", len(seen) == 1, RRX.get("called once"))
case("run_record: keyword arguments", sorted(k for k in s0 if k != "_child_ran"), RRX.get("keyword arguments"))
case("run_record: called before the process started", s0.get("_child_ran") is False, RRX.get("called before the process started"))
case("run_record: cmd, argv, cwd, wd", bool(s0) and s0.get("cmd") == child and s0.get("argv") == plat.argv(child)
     and s0.get("cwd") == os.getcwd() and s0.get("wd") == os.path.join(root, "boards", "rr1"),
     RRX.get("cmd, argv, cwd and wd are what was run"))
e0 = s0.get("env") or {}
case("run_record: env", e0.get("OMP_NUM_THREADS") == "1" and e0.get("OPENBLAS_NUM_THREADS") == "1",
     RRX.get("env is the process's (OMP_NUM_THREADS and OPENBLAS_NUM_THREADS 1)"))
case("run_record: the process ran after the call", os.path.exists(mark), RRX.get("the process ran after the call"))
case("run_record: the router wrote no RUNARGS.json", not os.path.exists(os.path.join(root, "boards", "rr1", "RUNARGS.json")),
     RRX.get("the router itself wrote no RUNARGS.json"))
mark2 = os.path.join(TMP, "rr_child2_ran").replace("\\", "/")


def rr_bad(**kw):
    raise RuntimeError("cannot write the run record")


try:
    P.run_one_lockfair({"id": "rr2", "pcb": "x.kicad_pcb"}, root, '"%s" -c "open(\'%s\', \'w\').close()"' % (py, mark2),
                       1, 60, run_record=rr_bad)
    raised = False
except RuntimeError:
    raised = True
except TypeError:
    raised = None
case("run_record: a callback that raises stops the job", raised is True and not os.path.exists(mark2),
     RRX.get("a callback that raises: the job raises and its process never starts"))

# ---- PCBR_S0_FILL1 (K; JUDGE_MERGED A2 (a); coordinator: the private directory is a copy of the job's config plus
# kicad_advanced, with its language). ingest.kicad_one_thread runs in a child (it sets KICAD_CONFIG_HOME in its own
# process and removes its directory at exit); the child reports the directory's files before it exits.
FX1 = EXP.get("s0_fill1") or {}
F1C = r'''
import json, os, sys
sys.path.insert(0, sys.argv[1])
import ingest
note = ingest.kicad_one_thread()
d = os.environ.get("KICAD_CONFIG_HOME")
files = {}
if d and os.path.isdir(d):
    for dp, dn, fn in os.walk(d):
        for n in fn:
            p = os.path.join(dp, n)
            with open(p, "rb") as f:
                files[os.path.relpath(p, d).replace(os.sep, "/")] = f.read().decode("utf-8", "replace")
print(json.dumps({"note": note, "home": d, "files": files}))
'''
fjob = os.path.join(TMP, "fill1", "job", "config", "kicad")
wtext(os.path.join(fjob, "9.0", "kicad_common.json"), '{"system": {"language": "zh_CN"}}')
wtext(os.path.join(fjob, "9.0", "pcbnew.json"), "{}")
wtext(os.path.join(fjob, "9.0", "kicad_advanced"), "EnableFoo=1\nMaximumThreads=8\n")


def fjob_listing():
    return sorted((os.path.relpath(os.path.join(dp, n), fjob), sha(os.path.join(dp, n)))
                  for dp, dn, fn in os.walk(fjob) for n in fn)


def fill1_child(extra):
    import subprocess
    env = {k: v for k, v in os.environ.items() if not (k.startswith("PCBR_") and k != "PCBR_DATA") and k not in (
        "KICAD_CONFIG_HOME", "XDG_CONFIG_HOME", "KICAD_CACHE_HOME", "XDG_CACHE_HOME")}
    env.update(extra)
    p = subprocess.run([sys.executable, "-B", "-I", "-c", F1C, HERE], env=env, capture_output=True, text=True, timeout=120)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        return {"error": (p.stderr or p.stdout)[-400:]}


before_l = fjob_listing()
g1 = fill1_child({"PCBR_S0_FILL1": "1", "KICAD_CONFIG_HOME": fjob})
case("s0_fill1 F1: a copy of the job's config plus kicad_advanced", {
    "private dir is not the job's": bool(g1.get("home")) and os.path.normcase(os.path.abspath(g1["home"])) != os.path.normcase(fjob),
    "files": g1.get("files"), "note": g1.get("note"), "job copy unchanged": fjob_listing() == before_l},
    FX1.get("F1 PCBR_S0_FILL1=1, KICAD_CONFIG_HOME the job's copy (language zh_CN, a kicad_advanced with MaximumThreads=8)"))
g2 = fill1_child({"KICAD_CONFIG_HOME": fjob})
case("s0_fill1 F2: switch unset", {"home is the job's": g2.get("home") == fjob, "note": g2.get("note")},
     FX1.get("F2 PCBR_S0_FILL1 unset"))
g3 = fill1_child({"PCBR_S0_FILL1": "1"})
case("s0_fill1 F3: no job config to copy", {"home": g3.get("home"), "note": g3.get("note")},
     FX1.get("F3 PCBR_S0_FILL1=1, KICAD_CONFIG_HOME unset (no job configuration): nothing is copied, KiCad's own"))
g4 = fill1_child({"PCBR_S0_FILL1": "1", "PCBR_KICAD_THREADS": "0", "KICAD_CONFIG_HOME": fjob})
case("s0_fill1 F4: PCBR_KICAD_THREADS=0", {"home is the job's": g4.get("home") == fjob, "note": g4.get("note")},
     FX1.get("F4 PCBR_S0_FILL1=1 with PCBR_KICAD_THREADS=0"))

bad = [x for x in RES if not x[1]]
for name, ok, got, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
print("TEST_JUDGEFIX %s: %d cases, %d failed (tmp %s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), TMP))
sys.exit(1 if bad else 0)
