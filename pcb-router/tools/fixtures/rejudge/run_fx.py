"""FX-REJUDGE: box/rejudge_l0.py and box/rejudge_cand.py against expected.json (written before the code).

  venv python -B -I tools/fixtures/rejudge/run_fx.py [--work DIR]

A stub code dir (router/py signoff.py, bench.py, plat.py; harness/kicad_env.py) stands in for a judge pack: the stub
sign-off records what it read (routes and board.pcbr sha256, the judge dir's files, the KiCad config variables) in
<wd>/signoff_call.json. A pin (manifest + files), a config template and JENV.json are written by hand. Everything is
under --work (default a new temp folder). No KiCad, no pcbr; nothing is deleted.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(R, "box"))
import kcfg  # noqa: E402

EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
ARGV = sys.argv[1:]
WORK = ARGV[ARGV.index("--work") + 1] if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_rejudge_")
RES = []
L0 = os.path.join(R, "box", "rejudge_l0.py")
CAND = os.path.join(R, "box", "rejudge_cand.py")


def case(name, got, want):
    RES.append((name, got == want, got, want))


def w(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def rj(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


STUB_SIGNOFF = '''import hashlib, json, os
def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest() if p and os.path.exists(p) else None
def signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    jd = judge_dir or wd
    files = sorted(os.path.relpath(os.path.join(dp, n), jd).replace(os.sep, "/") for dp, _, fn in os.walk(jd) for n in fn)
    rec = {"wd": wd, "routes_sha256": _sha(routes_path), "board_sha256": _sha(os.path.join(wd, "board.pcbr")),
           "judge_dir": jd, "judge_files": files, "ref_stats_sha256": _sha(os.path.join(jd, "ref", "ref_stats.json")),
           "env": {k: os.environ.get(k) for k in ("PCB_JENV", "KICAD_CONFIG_HOME", "XDG_CONFIG_HOME", "PCBR_KICAD_JOBDIR")}}
    lg = os.path.join(os.path.dirname(os.path.dirname(wd)), "logs")   # M15 part c: the run records there while it runs
    rec["runargs_seen"] = sorted(n for n in (os.listdir(lg) if os.path.isdir(lg) else []) if n.endswith(".RUNARGS.json"))
    with open(os.path.join(wd, "signoff_call.json"), "w") as f:
        json.dump(rec, f)
    return {"unconnected": 0, "vias": 3, "wl_exact_mm": 10.0, "t_signoff_s": 1.0, "all4_pipeline": True}
'''
STUB_BENCH = '''import contextlib, json, os
def read_json(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return None
@contextlib.contextmanager
def _kicad_lock():
    yield
def augment(row, wd):
    row["augmented"] = True
def evaluate_row(row, human=None):
    return {"c1": True, "c2": True, "c3": True, "c5": True, "all4": True, "excess": 0, "unconnected": 0}
def human_stats(wd):
    return {}
def no_result(r):
    return bool(r.get("error")) or r.get("unconnected") is None
'''
STUB_PLAT = '''import os
IS_WIN = os.name == "nt"
def data(*a):
    return os.path.join(os.environ["FX_DATA"], *a)
def map_path(p):
    return p
'''
STUB_KENV = '''import os
def language_now(env=None, is_win=None):
    return {"fx": "language"}
def kicad_env():
    return dict(os.environ)
def private_config(env, **kw):   # 11-17 line 25: jenv.kicad_cli_record routes a job env through it (a pair passes)
    return dict(env)
'''

# A pack's router kicad_step: jenv starts KiCad (here the stand-ins) only through kicad_step.run (JUDGE_MERGED 2.1;
# coordinator 11-17 12:5x on J's line 34, N13; test change of J's item 44: before, jenv ran them with subprocess.run).
# Its run() starts the program as the real one does (coordinator 11-18 16:3x; router py/kicad_step.py launch_scope
# :1253-1260, child_env :1263-1267, :1391): inside the launch guard's allow() when the process has the guard
# (sys.pcb_kicad_guard), with the child mark PCBR_KICAD_STEP_CHILD in the program's environment. Without this, with the
# guard installed (the box since 11-18 15:03), the guard refused the stand-in kicad-cli and M15's measurement failed.
STUB_KSTEP = '''import os
import subprocess
import sys
import uuid
GUARD_CHILD_ENV = "PCBR_KICAD_STEP_CHILD"
class _NoScope:
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        return False
def launch_scope():
    g = getattr(sys, "pcb_kicad_guard", None)
    return g.allow() if g is not None else _NoScope()
def child_env(env):
    env = dict(os.environ if env is None else env)
    env[GUARD_CHILD_ENV] = uuid.uuid4().hex
    return env
class KicadStepError(RuntimeError):
    def __init__(self, msg, record=None):
        RuntimeError.__init__(self, msg)
        self.record = record or {}
class context:
    def __init__(self, where, log=None, entries=None):
        self.steps = []
    def __enter__(self):
        return self.steps
    def __exit__(self, *exc):
        return False
def run(step, argv, reports, timeout=None, env=None, **kw):
    with launch_scope():
        p = subprocess.run(argv, capture_output=True, text=True, env=child_env(env), timeout=timeout)
    if p.returncode != 0:
        raise KicadStepError("%s rc %s" % (step, p.returncode), {"tries": [{"rc": p.returncode}]})
    return p.stdout, p.stderr
'''

CODE = os.path.join(WORK, "code")
w(os.path.join(CODE, "router", "py", "kicad_step.py"), STUB_KSTEP)
w(os.path.join(CODE, "router", "py", "signoff.py"), STUB_SIGNOFF)
w(os.path.join(CODE, "router", "py", "bench.py"), STUB_BENCH)
w(os.path.join(CODE, "router", "py", "plat.py"), STUB_PLAT)
w(os.path.join(CODE, "harness", "kicad_env.py"), STUB_KENV)
TPL = os.path.join(WORK, "tpl")
w(os.path.join(TPL, "kicad", "9.0", "kicad_common.json"),   # RULES_GAPS 18:18: a PC template names its language
  json.dumps({"system": {"language": "简体中文"}}) + "\n")
TH = kcfg.listing(TPL)["listing_sha256"]
DATA = os.path.join(WORK, "data")
os.makedirs(DATA, exist_ok=True)
ENV = dict(os.environ, FX_DATA=DATA)
# M15 (JM:234, J-A-31): the driver measures every 3.2 item again at the set's start, so JENV.json is what jenv.collect
# measures in the driver's own setting (the stub harness first on sys.path, as rejudge_l0 / rejudge_cand set it up),
# with stand-in KiCad programs that print a fixed version line
BIN = os.path.join(WORK, "bin")
if os.name == "nt":
    FAKE_CLI, FAKE_PY = os.path.join(BIN, "kicad-cli.cmd"), os.path.join(BIN, "kicad-py.cmd")
    w(FAKE_CLI, "@echo 9.0.8 (stand-in)\n")
    w(FAKE_PY, "@echo (9.0.8 stand-in)\n")
else:
    FAKE_CLI, FAKE_PY = os.path.join(BIN, "kicad-cli"), os.path.join(BIN, "kicad-py")
    w(FAKE_CLI, "#!/bin/sh\necho '9.0.8 (stand-in)'\n")
    w(FAKE_PY, "#!/bin/sh\necho '(9.0.8 stand-in)'\n")
    os.chmod(FAKE_CLI, 0o755)
    os.chmod(FAKE_PY, 0o755)
JENV = os.path.join(WORK, "JENV.json")
GEN = os.path.join(WORK, "gen_jenv.py")
w(GEN, "import sys\nsys.path[:0] = [%r, %r, %r]\nimport kicad_env  # noqa: F401  (the stub, as the driver sees it)\n"
       "import jenv\nprint(jenv.write(sys.argv[1], jenv.collect(%r, 'fx', %r, %r)))\n"
       % (os.path.join(WORK, "code", "harness"), os.path.join(WORK, "code", "router", "py"), os.path.join(R, "box"),
          TPL, FAKE_CLI, FAKE_PY))

PIN_FILES = {"ref_stats.json": '{"vias": 4}', "board.pcbr": "JUDGE BOARD", "human.routes": "H", "human_trim.routes": "STAT wl_nm 1\n",
             "human_stats.json": '{"vias": 4}', "ingest_report.json": '{"fab_rule": {}}'}


def make_pin(root, ids):
    man = {"pin_id": "P1", "boards": {}}
    for bid in ids:
        d = os.path.join(root, "fx", bid)
        for n, s in PIN_FILES.items():
            w(os.path.join(d, n), s + bid)
        man["boards"][bid] = {"set": "fx", "files": {n: sha(os.path.join(d, n)) for n in PIN_FILES},
                              "board_files": {".kicad_pcb": sha(ORIG[bid]), ".kicad_pro": None, ".kicad_dru": None},
                              # AUDIT_MERGED M44 D: the board file's via-in-pad declaration, in every pinned board
                              # (pinseed refuses a board without it; FX-VIPDECL)
                              "report_blocks": {"via_in_pad_decl": {"fp_field": [], "board_setup": {
                                  "filling": False, "capping": False, "filled_capped": False}, "fab_bga_regions": []}}}
    return man


ORIG = {}
for bid in ("b1", "b2"):
    ORIG[bid] = os.path.join(WORK, "orig", bid + ".kicad_pcb")
    w(ORIG[bid], "(kicad_pcb %s)\n" % bid)
ROOT = os.path.join(WORK, "judge_pins_fx", "P1")
MAN = make_pin(ROOT, ("b1", "b2"))
MP = os.path.join(WORK, "REF_PIN_P1.json")
w(MP, json.dumps(MAN, indent=1, sort_keys=True) + "\n")

gp = subprocess.run([sys.executable, "-B", GEN, JENV], capture_output=True, text=True, env=ENV)
if gp.returncode != 0 or not os.path.exists(JENV):   # before M15's code: collect has no kicad programs to run here
    w(JENV, json.dumps({"kicad_config_template": {"path": TPL, "listing_sha256": TH}, "language": {"fx": "language"},
                        "platform": "fx"}, sort_keys=True))
JENV_BAD = os.path.join(WORK, "JENV_other_cpus.json")   # one 3.2 item that this machine does not measure
jb_ = json.loads(open(JENV, encoding="utf-8").read())
jb_["online_cpus"] = -1
w(JENV_BAD, json.dumps(jb_, indent=1, sort_keys=True) + "\n")

S = os.path.join(WORK, "set")
rows = []
for bid, kept in (("b1", None), ("b2", "G_R25")):
    bd = os.path.join(S, "boards", bid)
    r = {"id": bid, "orig": ORIG[bid], "time_s": 20.0, "t_signoff_s": 5.0, "unconnected": 0, "kept_gen": kept}
    w(os.path.join(bd, "row.json"), json.dumps(r))
    w(os.path.join(bd, "opt.routes"), "OPT " + bid)
    w(os.path.join(bd, "board.pcbr"), "BOARD " + bid)
    w(os.path.join(bd, "bare.kicad_pcb"), "(bare)")
    if kept:
        w(os.path.join(bd, "kept.routes"), "KEPT " + bid)
        w(os.path.join(bd, "kept_board.pcbr"), "KEPT BOARD " + bid)
    w(os.path.join(S, "judge", bid, "human_stats.json"), '{"vias": 99}')
    w(os.path.join(S, "judge", bid, "ref", "ref_stats.json"), '{"set": "ref cache, never read"}')
    rows.append(r)
w(os.path.join(S, "rows.jsonl"), "".join(json.dumps(r) + "\n" for r in rows))


def run(args):
    p = subprocess.run([sys.executable, "-B"] + args, capture_output=True, text=True, env=ENV)
    return p.returncode, p.stdout, p.stderr


def which(bd, call):
    names = {sha(os.path.join(bd, n)): n for n in ("opt.routes", "board.pcbr", "kept.routes", "kept_board.pcbr")
             if os.path.exists(os.path.join(bd, n))}
    return {"routes": names.get(call.get("routes_sha256")), "board": names.get(call.get("board_sha256"))}


def cfg_ok(call):
    e = call.get("env") or {}
    d = os.path.dirname(e["KICAD_CONFIG_HOME"]) if e.get("KICAD_CONFIG_HOME") else e.get("XDG_CONFIG_HOME")
    return e.get("PCB_JENV") == JENV and bool(d) and os.path.isdir(d) and kcfg.listing(d)["listing_sha256"] == TH, d


E = EXP["rejudge_l0 run"]
rc0, _, _ = run([L0, "run", S, os.path.join(WORK, "out0"), "--code", CODE, "--jobs", "1"])
case("l0: refused without pin/jenv", rc0 != 0 and not os.path.exists(os.path.join(WORK, "out0", "boards")),
     E["refused without --pin and --jenv"])
OUT = os.path.join(WORK, "out1")
rc, so, se = run([L0, "run", S, OUT, "--code", CODE, "--jobs", "1", "--jenv", JENV, "--pin", MP, "--pin-root", ROOT])
run_json = rj(os.path.join(OUT, "RUN.json")) or {}
sc = run_json.get("scored") or {}
case("l0: RUN.json scored", sc.get("environment_id") == sha(JENV) and (sc.get("pin") or {}).get("id") == "P1"
     and (sc.get("pin") or {}).get("manifest_sha256") == sha(MP), E["RUN.json scored: environment id, pin id, manifest sha256"])
calls = {bid: rj(os.path.join(OUT, "boards", bid, "signoff_call.json")) or {} for bid in ("b1", "b2")}
case("l0: b1 copper", which(os.path.join(S, "boards", "b1"), calls["b1"]), E["b1: the sign-off read the base copper"])
case("l0: b2 copper", which(os.path.join(S, "boards", "b2"), calls["b2"]), E["b2: the sign-off read the kept candidate's copper (5.7)"])
# the pin's files: its seal, the pinned copies and (AUDIT_MERGED M44 D) the manifest's via-in-pad declaration that
# pinseed writes as via_in_pad_decl.json (changed after it failed on M44's code, 11-17 00:56: the file is the pin's)
case("l0: judge dir = pin", all(c.get("ref_stats_sha256") == MAN["boards"][b]["files"]["ref_stats.json"] and "PIN.json" in c.get("judge_files", [])
                                and "via_in_pad_decl.json" in c.get("judge_files", [])
                                and sorted(set(c.get("judge_files", [])) - {"PIN.json", "ref/ref_stats.json", "via_in_pad_decl.json"})
                                == sorted(set(PIN_FILES) - {"ref_stats.json"})
                                for b, c in calls.items()),
     E["the judge dir holds the pin's seal and the pinned files, not the set's ref cache"])
case("l0: judge_dir arg", all(c and os.path.normcase(c.get("judge_dir", "")) == os.path.normcase(os.path.join(OUT, "judge", b))
                              for b, c in calls.items()), E["signoff got judge_dir = the seeded dir and no ref_cache / ref_from"])
oks = [cfg_ok(c) for c in calls.values()]
case("l0: job env", all(o for o, _ in oks) and len(set(d for _, d in oks)) == 2,
     E["each job had PCB_JENV and its own fresh config copy with the template's hash"])
rr = []
if os.path.exists(os.path.join(OUT, "rows.jsonl")):
    rr = [json.loads(x) for x in open(os.path.join(OUT, "rows.jsonl"), encoding="utf-8") if x.strip()]
case("l0: rows", len(rr) == 2 and os.path.exists(os.path.join(OUT, "DONE.json"))
     and all((r.get("pin_check") or {}).get("ok") is True for r in rr), E["rows.jsonl and DONE.json written, every row with pin_check ok"])
# RULES_GAPS 18:18 (the run records the language) and coordinator 22:23 (one name with the pin: kicad_language): on the
# PC the language the job's config copy names, off the PC null
LANG_WANT = "简体中文" if os.name == "nt" else None
case("l0: rows record kicad_language", len(rr) == 2 and all("kicad_language" in r and r["kicad_language"] == LANG_WANT for r in rr),
     E["every row records kicad_language: the job copy's language on the PC, null elsewhere"])
EM = EXP["M15 (JM:234, J-A-31)"]
case("M15: JENV.json measured in the driver's setting", gp.returncode == 0, EM["jenv.collect runs in the driver's setting (stand-in KiCad programs)"])
OUTB = os.path.join(WORK, "out_bad_jenv")
rcb, _, seb = run([L0, "run", S, OUTB, "--code", CODE, "--jobs", "1", "--jenv", JENV_BAD, "--pin", MP, "--pin-root", ROOT])
case("M15: l0 refuses a JENV.json the machine does not measure", rcb != 0 and not os.path.exists(os.path.join(OUTB, "boards"))
     and "online_cpus" in (seb or ""), EM["a JENV.json with one item this machine does not measure: refused before any board, the item named"])


def runs_of(d):
    p = os.path.join(d, "runs.jsonl")
    return [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()] if os.path.exists(p) else []


def cli_ok(rs):
    return bool(rs) and all((r.get("kicad_cli") or {}) == {"path": FAKE_CLI, "sha256": sha(FAKE_CLI), "version": "9.0.8 (stand-in)"}
                            for r in rs)


case("M15: l0 jobs record kicad-cli", cli_ok(runs_of(OUT)) and len(runs_of(OUT)) == 2,
     EM["each job's ledger line records kicad_cli {path, sha256, version}"])

F = EXP["rejudge_l0 refusals"]
ROOT2 = os.path.join(WORK, "judge_pins_bad", "P1")
make_pin(ROOT2, ("b1", "b2"))
w(os.path.join(ROOT2, "fx", "b1", "human_stats.json"), '{"vias": 5}')
rc2, _, _ = run([L0, "run", S, os.path.join(WORK, "out2"), "--code", CODE, "--jobs", "1", "--jenv", JENV, "--pin", MP, "--pin-root", ROOT2])
case("l0: preflight stops", rc2 != 0 and not os.path.exists(os.path.join(WORK, "out2", "boards")),
     F["run stops before any board when the pin's preflight fails"])
OUT3 = os.path.join(WORK, "out3")
bad = dict(run_json, scored=dict(sc, pin=dict(sc.get("pin") or {}, root=ROOT2)))
w(os.path.join(OUT3, "RUN.json"), json.dumps(bad))
run([L0, "one", S, OUT3, "--code", CODE, "--id", "b1"])
r3 = rj(os.path.join(OUT3, "boards", "b1", "row.json")) or {}
case("l0: one on a bad pin", bool(r3.get("rejudge_skip")) and (r3.get("pin_check") or {}).get("ok") is False
     and not os.path.exists(os.path.join(OUT3, "boards", "b1", "signoff_call.json")),
     F["one on a pinned file that does not match: a skipped row with pin_check ok false and no sign-off"])

C = EXP["rejudge_cand run"]
cd = os.path.join(S, "boards", "b1", "cand", "G_R25")
w(os.path.join(cd, "row.json"), json.dumps({"id": "b1", "orig": ORIG["b1"], "time_s": 30.0, "t_signoff_s": 5.0, "unconnected": 0}))
w(os.path.join(cd, "board.pcbr"), "CAND BOARD")
w(os.path.join(cd, "opt.routes"), "CAND OPT")
for n in ("s0_stats.json", "bare_stats.json", "pipeline.json"):
    w(os.path.join(S, "boards", "b1", n), "{}")
PICKS = os.path.join(WORK, "picks.txt")
w(PICKS, "b1\tG_R25\n")
rcc0, _, _ = run([CAND, "run", S, os.path.join(WORK, "outc0"), "--code", CODE, "--picks", PICKS, "--jobs", "1"])
case("cand: refused without pin/jenv", rcc0 != 0 and not os.path.exists(os.path.join(WORK, "outc0", "boards")),
     C["refused without --pin and --jenv"])
OUTC = os.path.join(WORK, "outc")
run([CAND, "run", S, OUTC, "--code", CODE, "--picks", PICKS, "--jobs", "1", "--jenv", JENV, "--pin", MP, "--pin-root", ROOT])
cc = rj(os.path.join(OUTC, "boards", "b1", "signoff_call.json")) or {}
case("cand: copper", cc.get("routes_sha256") == sha(os.path.join(cd, "opt.routes")) and cc.get("board_sha256") == sha(os.path.join(cd, "board.pcbr")),
     C["the sign-off read the candidate's opt.routes and board.pcbr"])
case("cand: judge dir = pin", cc.get("ref_stats_sha256") == MAN["boards"]["b1"]["files"]["ref_stats.json"] and "PIN.json" in cc.get("judge_files", []),
     C["the judge dir seeded from the pin, not the set's judge dir"])
case("cand: job env", bool(cc) and cfg_ok(cc)[0], C["the job had PCB_JENV and a fresh config copy with the template's hash"])
rc_ = rj(os.path.join(OUTC, "boards", "b1", "row.json")) or {}
case("cand: row records kicad_language", "kicad_language" in rc_ and rc_["kicad_language"] == LANG_WANT,
     C["the row records kicad_language: the job copy's language on the PC, null elsewhere"])
case("M15: cand job records kicad-cli", cli_ok(runs_of(OUTC)), EM["each job's ledger line records kicad_cli {path, sha256, version}"])
OUTCB = os.path.join(WORK, "outc_bad_jenv")
rccb, _, secb = run([CAND, "run", S, OUTCB, "--code", CODE, "--picks", PICKS, "--jobs", "1", "--jenv", JENV_BAD, "--pin", MP, "--pin-root", ROOT])
case("M15: cand refuses a JENV.json the machine does not measure", rccb != 0 and not os.path.exists(os.path.join(OUTCB, "boards"))
     and "online_cpus" in (secb or ""), EM["a JENV.json with one item this machine does not measure: refused before any board, the item named"])

# M15 part c (RUN_RECORDS.md rules 1-2; JM 5.6 M15 addition; JM 3.4): each job's run record, next to its log
# (logs/<id>.RUNARGS.json; rejudge_cand: logs/<id>_<gen>.RUNARGS.json), written before its process starts
RC = EXP["M15 part c: run records"]


def rec_ok(out, name, argv, job, log, script, extra=None):
    """-> (the record exists and was there when the job's sign-off ran, its fields are the job's)."""
    p = os.path.join(out, "logs", name)
    r = rj(p)
    calls_ = rj(os.path.join(out, "boards", job, "signoff_call.json")) or {}
    runs_ = [x for x in runs_of(out) if x.get("id") == job]
    seen = r is not None and name in (calls_.get("runargs_seen") or [])
    if r is None:
        return seen, False
    ce = calls_.get("env") or {}
    cfg_var = "KICAD_CONFIG_HOME" if os.name == "nt" else "XDG_CONFIG_HOME"
    good = (r.get("argv") == argv and r.get("exe") == {"path": sys.executable, "sha256": sha(sys.executable)}
            and r.get("script") == {"path": script, "sha256": sha(script)}
            and (r.get("env") or {}).get(cfg_var) == ce.get(cfg_var) and bool(ce.get(cfg_var))
            and str((r.get("env") or {}).get("PCBR_KICAD_LOCK", "")).endswith("j0.lock")
            and bool(runs_) and r.get("kcfg") == runs_[0].get("kcfg") and r.get("job_dir") == runs_[0].get("job_dir")
            and r.get("environment_id") == sha(JENV) and r.get("id") == job and r.get("log") == log
            and r.get("timeout_s") == 1800 and all(r.get(k) == v for k, v in (extra or {}).items()))
    return seen, good


got = [rec_ok(OUT, b + ".RUNARGS.json", [sys.executable, L0, "one", S, OUT, "--code", CODE, "--id", b], b,
              os.path.join(OUT, "logs", b + ".log"), L0) for b in ("b1", "b2")]
case("M15c: l0 records before the process", all(s for s, _ in got), RC["l0: each job's run record logs/<id>.RUNARGS.json, written before its process started"])
case("M15c: l0 record fields", all(g for _, g in got), RC["l0: the record's argv, exe, script, config variable, lock, copy, job dir, environment id, id, log and timeout"])
sc_, gc_ = rec_ok(OUTC, "b1_G_R25.RUNARGS.json", [sys.executable, CAND, "one", S, OUTC, "--code", CODE, "--id", "b1", "--gen", "G_R25"],
                  "b1", os.path.join(OUTC, "logs", "b1_G_R25.log"), CAND, {"gen": "G_R25"})
case("M15c: cand record before the process", sc_, RC["cand: the job's run record logs/<id>_<gen>.RUNARGS.json, written before its process started"])
case("M15c: cand record fields", gc_, RC["cand: the record's fields as l0's, and gen"])

badl =[x for x in RES if not x[1]]
for name, ok, got, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
print("FX-REJUDGE %s: %d cases, %d failed (work %s)" % ("PASS" if not badl else "FAIL", len(RES), len(badl), WORK))
sys.exit(1 if badl else 0)
