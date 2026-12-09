"""Unit tests of the sign-off's KiCad steps through kicad_step and of the board's KiCad records (crash-retry phase A:
judge repo design/CRASH_RETRY_FABLE.md 1.2-1.13 with the director's rulings in its section 7, and the record format of
pcb-family/judge_freeze/JUDGE_MERGED.md section 2, which wins where they differ), on the PC with fake processes:

- signoff(): the apply is the real `signoff.py --kicad-apply` child, run by the venv python with fake KiCad modules
  (test_fixtures/crashretry/fake_kicad_modules/sitecustomize.py on its PYTHONPATH); the judge's functions
  (evaluate.score, ref_stats) and pcbr_io are faked in this process, as in test_signoff_retry.py. Case 1 also runs
  83cada5's signoff.py (git show, into the temp dir) with the same fakes, for the row and file deltas.
- run_board(): S0..S5 on a fake subprocess.run (fake ingest and pcbr, as in test_pass1_retry.py), S6's sign-off
  stubbed (design 4.4 case 6: "a unit test with a stubbed sign-off is enough").
- S0's two retries alone (_run_pass1, _run_fill) on the fake subprocess.run; the helper's plan stand-in (a python -c
  process) runs for real.

Each case's observed output is compared with test_fixtures/crashretry/signoff_kicad_expected.json, committed before
the code (v1 c31fab0, v2 after it).

  venv python -I test_signoff_kicad.py [py dir] [--only case,case] [--observed <out.json>] [--old-git <repo>]
         [--work <dir>]

A3 (RULES_GAPS 11-18 09:27, 09:44; the catalog gives --old-git {router_git} --work {work}): --old-git is the repo whose
git objects give 83cada5's sources (default this file's own folder, which a pack does not hold). PCB_JENV is taken out
(the board cases are fakes, not scored runs). With --work, the board runs (run_board, run_ident) get a private copy of
the KiCad pair this process was given, under <work>\\kpair (private_pair); everything else keeps the given pair. The
user's own kicad_common.json is read before and after; a change fails the run.

About 2 minutes (real 10 s waits). Temp files (small) stay in place.
"""
import copy
import importlib.util
import io
import json
import os
import subprocess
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


def _listing(d):
    """box/kcfg.py listing() (JUDGE_MERGED 3.2): sha256 over the sorted lines "<relative path, / separated> <sha256 of
    the file>" of every regular file under d, each line followed by a newline"""
    import hashlib
    out = []
    for dp, dn, fn in os.walk(d):
        dn.sort()
        for n in fn:
            p = os.path.join(dp, n)
            if os.path.isfile(p) and not os.path.islink(p):
                with open(p, "rb") as f:
                    out.append("%s %s" % (os.path.relpath(p, d).replace(os.sep, "/"), hashlib.sha256(f.read()).hexdigest()))
    return hashlib.sha256("".join(x + "\n" for x in sorted(out)).encode("utf-8")).hexdigest()


def _user_roots():
    """%APPDATA%, %LOCALAPPDATA% and the user's KiCad folders off Windows"""
    home = os.path.expanduser("~")
    out = [os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA"), os.path.join(home, ".config", "kicad"),
           os.path.join(home, ".local", "share", "kicad"), os.path.join(home, ".cache", "kicad")]
    return [os.path.normcase(os.path.abspath(x)) for x in out if x]


def private_pair(dest):
    """RULES_GAPS 11-18 09:44 (coordinator; way (1) on top of option A): A3's run_fixtures gives this runner the job's
    judge-side KiCad pair (<job>\\judge\\config, <job>\\judge\\cache), and the router's leak guard refuses that path for
    a board's router calls (ingest.JUDGE_DIRS, check_router_call). A byte copy of the given pair at `dest` (a new
    folder) for the board runs only, refused (exit 2, before any case) unless: no path component of the copy is judge /
    judge_pins; it is under neither %APPDATA% / %LOCALAPPDATA% nor the user's KiCad folders; its listing hashes (config,
    cache) are the given pair's. -> (the variables for the board runs, a note naming both pairs); ({}, note) when no
    pair is given."""
    import re
    import shutil
    cfg, cache = os.environ.get("KICAD_CONFIG_HOME"), os.environ.get("KICAD_CACHE_HOME")
    if not (cfg and cache):
        return {}, "private pair: none (no KICAD_CONFIG_HOME / KICAD_CACHE_HOME given; the board runs as before)"
    croot, kroot = os.path.dirname(os.path.abspath(cfg)), os.path.dirname(os.path.abspath(cache))
    same = lambda a, b: os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))  # noqa: E731
    probs = ["%s %s is not %s" % (k, g, v) for k, v, g in (("XDG_CONFIG_HOME", croot, os.environ.get("XDG_CONFIG_HOME")),
                                                          ("XDG_CACHE_HOME", kroot, os.environ.get("XDG_CACHE_HOME")))
             if g and not same(g, v)]
    jd = os.environ.get("PCBR_KICAD_JOBDIR")
    if jd and not (same(croot, os.path.join(jd, "config")) and same(kroot, os.path.join(jd, "cache"))):
        probs.append("PCBR_KICAD_JOBDIR %s does not hold the given pair as config and cache" % jd)
    if os.path.exists(dest):
        probs.append("%s exists (a new folder only)" % dest)
    env, hg = {}, None
    if not probs:
        pc, pk = os.path.join(dest, "config"), os.path.join(dest, "cache")
        shutil.copytree(croot, pc, symlinks=True)
        shutil.copytree(kroot, pk, symlinks=True)
        env = {"KICAD_CONFIG_HOME": os.path.join(pc, os.path.basename(os.path.abspath(cfg))),
               "KICAD_CACHE_HOME": os.path.join(pk, os.path.basename(os.path.abspath(cache)))}
        for k, v in (("XDG_CONFIG_HOME", pc), ("XDG_CACHE_HOME", pk), ("PCBR_KICAD_JOBDIR", dest)):
            if os.environ.get(k):
                env[k] = v
        roots = _user_roots()
        for k, v in sorted(env.items()):
            n = os.path.normcase(os.path.abspath(v))
            if {"judge", "judge_pins"} & {x.lower() for x in re.split(r"[\\/]+", n) if x}:
                probs.append("%s %s has a path component judge / judge_pins" % (k, v))
            if any(n == r or n.startswith(r.rstrip("\\/") + os.sep) for r in roots):
                probs.append("%s %s is under the user's folders %s" % (k, v, roots))
        hg, hc = (_listing(croot), _listing(kroot)), (_listing(pc), _listing(pk))
        if hc != hg:
            probs.append("listing sha256 (config, cache) of the copy %s, of the given pair %s" % (hc, hg))
    if probs:
        print("private pair refused (RULES_GAPS 11-18 09:44): %s" % "; ".join(probs))
        sys.exit(2)
    return env, ("private pair for the board runs: %s; the given pair, kept for everything else: %s; listing sha256 "
                 "config %s, cache %s (both pairs)" % (json.dumps(env, sort_keys=True),
                                                       json.dumps({k: os.environ[k] for k in env}, sort_keys=True),
                                                       hg[0], hg[1]))


def user_kicad_common():
    """RULES_GAPS 11-18 09:44 (e): the user's own kicad_common.json, read only: [path, size, sha256] (None, None when
    absent)"""
    import hashlib
    base = os.environ.get("APPDATA") if os.name == "nt" else os.path.join(os.path.expanduser("~"), ".config")
    p = os.path.join(base or "", "kicad", "9.0", "kicad_common.json")
    if not os.path.isfile(p):
        return [p, None, None]
    with open(p, "rb") as f:
        b = f.read()
    return [p, len(b), hashlib.sha256(b).hexdigest()]


ONLY = _opt("--only")
OBSERVED = _opt("--observed")
OLD_GIT = _opt("--old-git")   # RULES_GAPS 11-18 09:27: where _old reads 83cada5 (default HERE_T, as before)
WORK = _opt("--work")   # RULES_GAPS 11-18 09:44: the private pair goes under <work>\kpair
HERE_T = os.path.dirname(os.path.abspath(__file__))
PY = ARGV[0] if ARGV else HERE_T
FX = os.path.join(HERE_T, "test_fixtures", "crashretry")
GIT = os.environ.get("CRASHRETRY_TEST_GIT") or r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe"
OLD_REV = "83cada5"
TMP = tempfile.mkdtemp(prefix="sktest_")
# RULES_GAPS.md 11-16 16:5x reading (iii) (router 2c6c237, signoff.copy_project through harness\kpro.py): a board with
# no .kicad_pro fails closed (kpro.NoOwnProject) unless its judge dir holds the pinned own.kicad_pro. The fake board
# <TMP>\orig.kicad_pcb gets its own project file, as every PCBWorld board has; the sign-off writes bare.kicad_pro and
# out.kicad_pro from it (MERGED.md Q1 1.3, 1.4). 83cada5's code does not read it.
with open(os.path.join(TMP, "orig.kicad_pro"), "w", encoding="utf-8") as _f:
    _f.write("{}\n")
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")   # never the PC's shared lock
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
# RULES_GAPS 11-18 09:27 (option A): A3's run_fixtures starts this runner under the pin's PCB_JENV; the board cases are
# fakes, not scored runs, and pipeline S0 refuses a scored run with no pin seal. PCB_JENV only; the KiCad pair given
# stays for everything but the board runs, which get the private copy (private_pair, RULES_GAPS 11-18 09:44).
os.environ.pop("PCB_JENV", None)
UCC0 = user_kicad_common()
print("user kicad_common.json before: %s" % UCC0)
if WORK:
    os.makedirs(WORK, exist_ok=True)
    BOARD_PAIR, _note = private_pair(os.path.join(WORK, "kpair"))
else:
    BOARD_PAIR, _note = {}, "private pair: none (no --work; the board runs as before)"
print(_note)
sys.path.insert(0, PY)
sys.path.insert(0, FX)
import fxcmp  # noqa: E402
import kicad_step as K  # noqa: E402
import signoff  # noqa: E402
K.USER_CFG_WIN = False   # the check of the user's own KiCad config (JUDGE_MERGED 3.4) is off in the tests: test_kicad_step's case user_config runs it on a fake folder; never the user's own
import pipeline as P  # noqa: E402
import kicad_env  # noqa: E402
import pcbr_io  # noqa: E402
import evaluate  # noqa: E402

HARNESS = os.path.dirname(os.path.abspath(kicad_env.__file__))
EXPD = json.load(open(os.path.join(FX, "signoff_kicad_expected.json"), encoding="utf-8"))
RECS = EXPD["records"]
EXP = {k: v for k, v in EXPD.items() if not k.startswith("_") and k != "records"}
FAIL = []
OBS = {}
T_IN = 5.0


def sub(x):
    """'$NAME' -> a copy of records[NAME] (itself substituted); '$*NAME' in a list -> the items of records[NAME]"""
    if isinstance(x, str) and x.startswith("$") and not x.startswith("$*"):
        return sub(copy.deepcopy(RECS[x[1:]]))
    if isinstance(x, dict):
        return {k: sub(v) for k, v in x.items()}
    if isinstance(x, list):
        out = []
        for v in x:
            if isinstance(v, str) and v.startswith("$*"):
                out.extend(sub(copy.deepcopy(RECS[v[2:]])))
            else:
                out.append(sub(v))
        return out
    return x


def report(name, obs):
    OBS[name] = obs
    diffs = fxcmp.match(sub(EXP[name]), obs)
    print(("ok   " if not diffs else "FAIL ") + name)
    for d in diffs[:12]:
        print("       " + d)
    if diffs:
        FAIL.append(name)


def ls(d):
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def rtext(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


class env_set:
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


# ---- the fake KiCad python: the venv python with the fake modules first on its PYTHONPATH
REAL_ENV, REAL_KPY = kicad_env.kicad_env, kicad_env.KICAD_PY
FAKE_MODS = os.path.join(FX, "fake_kicad_modules")


def fake_env():
    env = REAL_ENV()
    env["PYTHONPATH"] = FAKE_MODS
    env["FAKE_KICAD_PATHS"] = os.pathsep.join([PY, HARNESS])
    return env


kicad_env.kicad_env = fake_env
kicad_env.KICAD_PY = sys.executable


OLDM = {}


def _old(name, modname):
    """83cada5's py/<name> (git show into <TMP>\\old83), loaded once as module `modname`"""
    if modname not in OLDM:
        d = os.path.join(TMP, "old83")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, name)
        src = REAL_RUN([GIT, "-C", OLD_GIT or HERE_T, "show", "%s:py/%s" % (OLD_REV, name)], capture_output=True,
                       check=True).stdout
        with open(p, "wb") as f:
            f.write(src)
        path0 = list(sys.path)
        spec = importlib.util.spec_from_file_location(modname, p)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        sys.path[:] = path0
        OLDM[modname] = m
    return OLDM[modname]


def old_module():
    return _old("signoff.py", "signoff_old83")


def old_pipeline():
    """83cada5's pipeline.py, with this branch's file locations (its own sit in <TMP>\\old83): the same stage
    signatures' files, ingest and harness as the new run's"""
    m = _old("pipeline.py", "pipeline_old83")
    for k in ("HERE", "ROUTER", "HARNESS", "INGEST", "PCBR_DEFAULT", "KICAD_LOCK"):
        setattr(m, k, getattr(P, k))
    return m


def fake_world(mod, d, score_raises=False):
    saved = [(pcbr_io, n, getattr(pcbr_io, n)) for n in ("read_board", "read_routes", "routes_to_apply_json",
                                                          "routes_wl_metrics")]
    saved += [(evaluate, "score", evaluate.score), (mod, "ref_stats", mod.ref_stats)]
    pcbr_io.read_board = lambda p: {"nets": []}
    pcbr_io.read_routes = lambda p: {"tracks": [[1, 2]], "vias": []}
    pcbr_io.routes_to_apply_json = lambda r, b: {"tracks": [{"net": "N1", "layer": "F.Cu", "width": 200000,
                                                             "pts": [[0, 0], [1000, 0]]}], "vias": []}
    pcbr_io.routes_wl_metrics = lambda b, r: {"wl_center": 1000}

    def score(out_pcb, ref, bare_st, refill=True, time_s=None, workdir=None):
        if score_raises:
            raise RuntimeError("DRC failed: fake")
        return {"board": out_pcb, "completion": 1.0, "unconnected": 0, "connections": bare_st["unconnected"],
                "drc_errors": 0, "drc_by_type": {}, "drc_route_by_type": {}, "vias": 3, "vias_ref": 4, "wl_mm": 99.0,
                "wl_ref_mm": 120.0, "time_s": time_s}
    evaluate.score = score
    mod.ref_stats = lambda orig, cache, ref_from=None: ({"vias": 4, "wirelength_mm": 120.0, "drc_by_type": {},
                                                         "drc_route_by_type": {}, "copper_layers": 4, "pads": 10}, 0.0)
    os.makedirs(d)
    with open(os.path.join(d, "opt.routes"), "w", encoding="ascii") as fh:
        fh.write("STAT wl_nm 99000000\nSTAT vias 3\n")
    with open(os.path.join(d, "bare.kicad_pcb"), "w", encoding="utf-8") as fh:
        fh.write("(kicad_pcb bare)\n")
    open(os.path.join(d, "bare.kicad_pro"), "w").close()
    return saved


def run_signoff(mod, name, env=None, where=None, score_raises=False):
    """mod.signoff on <TMP>/<name> -> (row or None, exception or None, the dump dir, wd)"""
    d = os.path.join(TMP, name)
    dump = os.path.join(TMP, name + "_dump")
    saved = fake_world(mod, d, score_raises)
    cap, real = io.StringIO(), sys.stderr
    sys.stderr = cap
    row = err = None
    kv = dict(env or {}, FAKE_KICAD_DUMP=dump)
    try:
        with env_set(kv):
            kw = {} if where is None else {"where": where}
            row = mod.signoff(d, os.path.join(TMP, "orig.kicad_pcb"), out=os.path.join(d, "row.json"), time_s=T_IN, **kw)
    except Exception as e:  # noqa: BLE001
        err = e
    finally:
        sys.stderr = real
        for m, n, v in saved:
            setattr(m, n, v)
    return row, err, dump, d


TIMING = ("t_signoff_s", "t_apply_s", "t_drc_s", "t_ref_judge_s", "time_s")
NEWK = ("kicad_steps", "kicad_retried", "t_signoff_failed_s")
GONEK = ("apply_tries", "apply_rcs", "apply_attempts")


def rest(r):
    return {k: v for k, v in r.items() if k not in TIMING + NEWK + GONEK and k != "board"}


# judgefix (judge JUDGE_MERGED.md, frozen): what the sign-off row changes against 83cada5's, each by its item; used by
# signoff_pass's comparison with 83cada5 only (the other cases compare this branch's rows with each other)
JF_NEW = ("all4_pipeline", "c2_drc_clean_pipeline",                    # X15.2: the sign-off's own verdict names
          "ref_pin",                                                    # 1.1 / 1.8: the reference's pin (None unpinned)
          "signoff_routes_sha256", "signoff_board_pcbr_sha256",         # 5.7: the files this sign-off read
          "excess_not_comparable", "excess_split_missing", "ref_drc_capped_types",   # X1 (X1.4, X1.5, X1.7)
          "drc_exclusions_emptied")                                     # MERGED.md Q1 1.8
JF_GONE = ("all4", "c2_drc_clean")                                      # X15.2: written by bench.augment only
JF_CHANGED = ("wl_ref_trim_mm", "wl_ref_trim_src", "c3_wl", "c3_vias_wl")   # X2.1, X2.3, X2.4: no fallback source


def rest_jf(r):
    return {k: v for k, v in rest(r).items() if k not in JF_NEW + JF_GONE + JF_CHANGED}


ROWS = {}


def pass_row():
    """the new signoff()'s row with nothing failing (made once)"""
    if "pass" not in ROWS:
        r, e, _, _ = run_signoff(signoff, "new_pass_ref")
        if e:
            raise e
        ROWS["pass"] = r
    return ROWS["pass"]


def case_signoff_pass():
    calls = []
    real_run = K.run

    def spy(step, argv, reports, watch=(), **kw):
        calls.append((step, list(argv), list(reports), list(watch), dict(kw)))
        return real_run(step, argv, reports, watch=watch, **kw)
    K.run = spy
    try:
        rn, en, dn, wn = run_signoff(signoff, "new_pass")
    finally:
        K.run = real_run
    if en:
        raise en
    ROWS["pass"] = rn
    old = old_module()
    ro, eo, do_, wo = run_signoff(old, "old_pass")
    if eo:
        raise eo
    norm = lambda s, w, so: s.replace(so, "SIGNOFF").replace(w, "WD").replace("\\", "/")  # noqa: E731
    jn, jo = json.load(open(os.path.join(dn, "run1.json"), encoding="utf-8")), json.load(open(os.path.join(do_, "run1.json"), encoding="utf-8"))
    so_new, so_old = os.path.abspath(signoff.__file__), os.path.abspath(old.__file__)
    # check B 丙 N8 (11-16 22:5x): the child's env as kicad_children compares it, every key kept and none upper-cased,
    # the two runs' paths named by tags (before: FAKE_KICAD_DUMP dropped and the keys upper-cased)
    # kicad_step's mark for its program (PCBR_KICAD_STEP_CHILD, JUDGE_MERGED 2.1; coordinator 11-17 12:5x on J's line
    # 34; J's item 44) is taken out of the compare and checked apart (child_mark: [old has it, new has a 32-hex one])
    eo_, en_ = dict(jo["env"]), dict(jn["env"])
    mo_, mn_ = eo_.pop(MARK, None), en_.pop(MARK, None)
    env_diff = child_env_diff(eo_, en_, [(wn, "WD"), (wo, "WD"), (dn, "DUMP"), (do_, "DUMP"),
                                         (so_new, "SIGNOFF"), (so_old, "SIGNOFF")])

    def stats(w):
        x = json.load(open(os.path.join(w, "out_stats.json"), encoding="utf-8"))
        x.pop("apply_s", None)
        return x
    step, argv, reps, watch, kw = calls[0] if calls else (None, [], [], [], {})
    kpy = sys.executable
    na = lambda s: ("KPY" if s == kpy else norm(s, wn, so_new))  # noqa: E731
    jl = [json.loads(x) for x in open(os.path.join(wn, "kicad_steps.jsonl"), encoding="utf-8") if x.strip()]
    return {
        "kicad_steps": rn.get("kicad_steps"), "kicad_retried": rn.get("kicad_retried"),
        "t_signoff_failed_s": rn.get("t_signoff_failed_s"),
        "new_keys": sorted(set(rn) - set(ro)), "gone_keys": sorted(set(ro) - set(rn)),
        "rest_equal": json.dumps(rest_jf(rn), sort_keys=True) == json.dumps(rest_jf(ro), sort_keys=True),
        "key_order_equal": [k for k in rn if k not in NEWK + JF_NEW] == [k for k in ro if k not in GONEK + JF_GONE],
        "jf_changed": {k: [ro.get(k), rn.get(k)] for k in JF_CHANGED},
        "wd_new": sorted(set(ls(wn)) - set(ls(wo))), "wd_gone": sorted(set(ls(wo)) - set(ls(wn))),
        "files_equal": {"apply.json": open(os.path.join(wn, "apply.json"), "rb").read() == open(os.path.join(wo, "apply.json"), "rb").read(),
                        "out.kicad_pcb": open(os.path.join(wn, "out.kicad_pcb"), "rb").read() == open(os.path.join(wo, "out.kicad_pcb"), "rb").read(),
                        "out_stats.json": stats(wn) == stats(wo)},
        "child_argv_same": [norm(x, wn, so_new) for x in jn["argv"]] == [norm(x, wo, so_old) for x in jo["argv"]],
        "child_env_same": env_diff == {"added": [], "gone": [], "changed": []},
        "child_env_diff": env_diff,
        "child_mark": [mo_ is not None, is_mark(mn_)],
        "run_kwargs": {"step": step, "argv": [na(x) for x in argv], "reports": [norm(x, wn, so_new) for x in reps],
                       "watch": [norm(x, wn, so_new) for x in watch], "timeout": kw.get("timeout"),
                       "other": sorted(k for k in kw if k != "timeout")},
        "jsonl": jl,
    }


def evidence(w):
    kf = os.path.join(w, "kicad_fail")
    return {n: ls(os.path.join(kf, n)) for n in ls(kf)}


def tree(d):
    out = {}
    for root, ds, fs in os.walk(d):
        for x in fs:
            out[os.path.relpath(os.path.join(root, x), d)] = open(os.path.join(root, x), "rb").read()
        for x in ds:
            out[os.path.relpath(os.path.join(root, x), d) + os.sep] = None
    return out


def case_signoff_apply_segv_hook():
    mk = os.path.join(TMP, "markers_segv")
    os.makedirs(mk)
    job = os.path.join(TMP, "job_segv")
    os.makedirs(os.path.join(job, "config"))
    os.makedirs(os.path.join(job, "cache"))
    with open(os.path.join(job, "config", "kicad_common.json"), "w") as f:
        f.write('{"x": 1}')
    before = tree(job)
    r, e, dump, w = run_signoff(signoff, "segv", env={"PCBR_TEST_APPLY_SEGV": os.path.join(mk, "segv"),
                                                      "PCBR_KICAD_JOBDIR": job})
    if e:
        raise e
    ks = r["kicad_steps"]
    fs = ks[0]["failed_s"]
    t2 = ks[0]["tries"][-1]["s"]
    return {"kicad_steps": ks, "kicad_retried": r["kicad_retried"], "t_signoff_failed_s": r["t_signoff_failed_s"],
            "time_rule": {"t_signoff_holds_failed": r["t_signoff_s"] + 0.05 >= fs + t2,
                          "t_apply_holds_failed": r["t_apply_s"] + 0.05 >= fs + t2,
                          "time_s_is_in_plus_signoff": r["time_s"] == round(T_IN + r["t_signoff_s"], 2),
                          "failed_equals_step": r["t_signoff_failed_s"] == round(fs, 2)},
            "marker": os.path.exists(os.path.join(mk, "segv")), "evidence": evidence(w),
            "rest_equal_to_pass": json.dumps(rest(r), sort_keys=True) == json.dumps(rest(pass_row()), sort_keys=True),
            "job_unchanged": tree(job) == before}


def marker_json(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as ex:
        return "unreadable: %r" % (ex,)


def case_signoff_plan_exit_1():
    mk = os.path.join(TMP, "mk_exit1")
    r, e, dump, w = run_signoff(signoff, "plan_exit_1", env={"PCBR_TEST_KICAD_FAIL": mk, "PCBR_TEST_KICAD_PLAN": "apply:exit:1"})
    if e:
        raise e
    return {"kicad_steps": r["kicad_steps"], "kicad_retried": r["kicad_retried"], "t_signoff_failed_s": r["t_signoff_failed_s"],
            "evidence": evidence(w),
            "rest_equal_to_pass": json.dumps(rest(r), sort_keys=True) == json.dumps(rest(pass_row()), sort_keys=True),
            "markers": ls(mk), "marker_json": marker_json(os.path.join(mk, "apply.try1"))}


def case_signoff_plan_signal_3():
    r, e, dump, w = run_signoff(signoff, "plan_signal_3", env={"PCBR_TEST_KICAD_FAIL": os.path.join(TMP, "mk_sig3"),
                                                               "PCBR_TEST_KICAD_PLAN": "apply:signal:3"})
    steps = getattr(e, "kicad_steps", None)
    rec = getattr(e, "record", None)
    return {"error_type": type(e).__name__ if e else None, "error": str(e) if e else None,
            "steps_is_record": bool(steps) and len(steps) == 1 and steps[0] is rec,
            "signoff_where": getattr(e, "signoff_where", None), "record": rec, "fail": getattr(e, "fail", "missing"),
            "wd_has_outputs": any(os.path.exists(os.path.join(w, n)) for n in ("out.kicad_pcb", "out_stats.json")),
            "evidence": evidence(w), "row_json": os.path.exists(os.path.join(w, "row.json"))}


def case_signoff_where():
    r, e, dump, w = run_signoff(signoff, "where", where="S6 repair 2")
    if e:
        raise e
    jl = [json.loads(x) for x in open(os.path.join(w, "kicad_steps.jsonl"), encoding="utf-8") if x.strip()]
    return {"wheres": [x["where"] for x in r["kicad_steps"]], "jsonl_wheres": [x["where"] for x in jl]}


def case_signoff_later_failure():
    r, e, dump, w = run_signoff(signoff, "later", env={"PCBR_TEST_KICAD_FAIL": os.path.join(TMP, "mk_later"),
                                                       "PCBR_TEST_KICAD_PLAN": "apply:exit:1"}, score_raises=True)
    return {"error_type": type(e).__name__ if e else None, "error": str(e) if e else None,
            "signoff_where": getattr(e, "signoff_where", None), "steps": getattr(e, "kicad_steps", None)}


# ---- run_board with a fake subprocess.run (S0..S5) and a stubbed sign-off (S6)
ROUTES = "PCBR-ROUTES 1\nOPEN 1 s3\nSTAT seconds 0.1\nEND\n"


def pstep(cmd):
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    return "pcbr " + str(cmd[1])


REAL_RUN = subprocess.run
FIXED_MT = 4.1e9   # 2099: the fake's outputs' mtime


class Fake:
    """subprocess.run stand-in for S0..S5: script {step: [rc, ...]} (default 0; an exception instance is raised); rc 0
    writes the step's outputs (model: `one` / `ref` leave model.json too, as on a board with custom rules). on: {step:
    [fn(cmd) or None, ...]} called at that step's n-th call before it returns. A `python -c` command (kicad_step's plan
    stand-in) and signoff.py's own KiCad children (`--kicad-...`, 83cada5's apply) run for real and are not counted.
    full: every counted call's (argv, keywords)."""

    def __init__(self, script=None, model=False, on=None):
        self.script = {k: list(v) for k, v in (script or {}).items()}
        self.on = {k: list(v) for k, v in (on or {}).items()}
        self.model = model
        self.calls = []
        self.full = []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if len(cmd) > 1 and cmd[1] == "-c" or len(cmd) > 2 and str(cmd[2]).startswith("--kicad-"):
            return REAL_RUN(cmd, **kw)
        s = pstep(cmd)
        self.calls.append(s)
        self.full.append((list(cmd), dict(kw)))
        q = self.script.get(s)
        r = q.pop(0) if q else 0
        fq = self.on.get(s)
        fn = fq.pop(0) if fq else None
        if fn:
            fn(cmd)
        if isinstance(r, BaseException):
            raise r
        if r != 0:
            return subprocess.CompletedProcess(cmd, r, stdout="", stderr="ERR-%s" % r)
        made = []

        def w(p, t):
            with open(p, "w") as fh:
                fh.write(t)
            made.append(p)
        if s == "strip":
            os.makedirs(cmd[4], exist_ok=True)
            w(os.path.join(cmd[4], "input.kicad_pcb"), "(kicad_pcb)")
        elif s in ("one", "ref", "fill"):
            d = cmd[4] if s != "fill" else cmd[3]
            os.makedirs(d, exist_ok=True)
            w(os.path.join(d, "board.pcbr"), "LAYER 0 F.Cu\nLAYER 1 B.Cu\nPAD 1\nPAD 2\n")   # the fill rewrites it
            if s == "one":
                w(os.path.join(d, "bare.kicad_pcb"), "(kicad_pcb)")
                w(os.path.join(d, "s0_stats.json"), json.dumps({"pads": 2}))
            if s == "ref":
                w(os.path.join(d, "human.routes"), "PCBR-ROUTES 1\n")
                w(os.path.join(d, "human_stats.json"), json.dumps({"vias": 1}))
            if self.model and s in ("one", "ref"):
                w(os.path.join(d, "model.json"), json.dumps({"m": 1}))
        elif s == "pcbr opt":
            w(cmd[4], ROUTES)
        elif s == "pcbr detail":
            w(cmd[3], ROUTES)
        for p in made:   # one fixed mtime, after any attempt's start: stage signatures (_sig: size, whole-second mtime)
            os.utime(p, (FIXED_MT, FIXED_MT))   # repeat between runs, and a report reads as written by its attempt
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


STUB = {"calls": [], "beh": {}}


def stub_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):   # 1.1: no ref_cache / ref_from
    """signoff.signoff's stand-in: its step records as the helper makes them (where = the call's; kept with
    kicad_step.keep and their failed seconds added to kicad_step.FAILED, as kicad_step.run does)"""
    STUB["calls"].append({"where": where, "time_s": time_s})
    b = STUB["beh"].get(where, "clean")
    if b == "env_refused":   # harness kicad_env() refuses the sign-off's first KiCad step (KicadEnvRefused fixes)
        real_env = kicad_env.kicad_env
        kicad_env.kicad_env = refusing_env
        try:
            with K.context(where):
                K.run("apply", [sys.executable, "-c", "pass"], [os.path.join(wd, "never.json")])
        finally:
            kicad_env.kicad_env = real_env
    rec = copy.deepcopy(RECS[{"fail": "FAIL_S6", "clean_retried": "RETRIED_R1"}.get(b, "OK_S6")])
    rec["where"] = where
    K.keep(rec)
    K.add_failed(rec["failed_s"])
    if b == "fail":
        e = K.KicadStepError("KiCad step apply (%s) failed after 3 attempt(s): rcs [-11, -11, -11], causes ['signal', "
                             "'signal', 'signal']: x y" % where, rec)
        e.kicad_steps = [rec]
        e.signoff_where = where
        raise e
    steps = [rec]
    clean = b in ("clean", "clean_retried")
    os.makedirs(os.path.join(wd, "drc"), exist_ok=True)
    with open(os.path.join(wd, "drc", "drc.json"), "w", encoding="utf-8") as f:
        json.dump({"unconnected_items": [] if clean else [{"items": [{"description": "Pad 1 of U1 [N1]"}]}],
                   "violations": []}, f)
    with open(os.path.join(wd, "out.kicad_pcb"), "w") as f:
        f.write("(kicad_pcb stub)")
    row = {"board": os.path.join(wd, "out.kicad_pcb"), "completion": 1.0 if clean else 0.9, "unconnected": 0 if clean else 1,
           "drc_errors": 0, "drc_by_type": {}, "drc_route_errors": 0, "drc_route_by_type": {}, "vias": 3, "wl_mm": 99.0,
           "wl_exact_mm": 99.0, "excess_drc": 0, "c1_complete": clean, "c2_drc_clean_pipeline": True, "c3_vias_wl": True,
           "kicad_steps": steps, "kicad_retried": any(len(x["tries"]) > 1 for x in steps),
           "t_signoff_failed_s": round(sum(x["failed_s"] for x in steps), 2), "t_signoff_s": 1.0, "t_ref_judge_s": 0.0,
           "time_s": round((time_s or 0) + 1.0, 2)}
    row["c5_time"] = row["time_s"] <= 3600
    row["all4_pipeline"] = bool(clean)   # X15.2: the sign-off's own verdict names (all4 is bench.augment's)
    return row


def refusing_env():
    """harness kicad_env() refusing, as its private_config does (KicadEnvRefused's text)"""
    raise RuntimeError("kicad_env refused: on the PC every KiCad process needs a private KICAD_CONFIG_HOME and "
                       "KICAD_CACHE_HOME (test)")


def env_stop_obs(R):
    e = R["raised"]
    return {"raised": type(e).__name__ if e else None, "cause": getattr(e, "cause", None),
            "where": getattr(e, "where", None), "row": R["row"] is not None,
            "row_json": os.path.exists(os.path.join(R["wd"], "row.json")), "fail": (R["row"] or {}).get("fail")}


def case_board_env_refused():
    """KicadEnvRefused (director 18:3x; JUDGE_MERGED 3.6-3.8, A8; v2 F9): harness kicad_env() refusing the sign-off's
    KiCad step (s6) or S0's (s0) stops the run: run_board raises KicadRunStop("env_refused") and writes no row
    (before: S6's refusal became a failure row with fail.process "pipeline", S0's left as a RuntimeError)"""
    out = {"s6": env_stop_obs(run_board("board_env_refused_s6", beh={"S6": "env_refused"}))}
    real_env = kicad_env.kicad_env
    kicad_env.kicad_env = refusing_env
    try:
        R = run_board("board_env_refused_s0")
    finally:
        kicad_env.kicad_env = real_env
    out["s0"] = env_stop_obs(R)
    return out


STOPREC = {"stop": "env_refused", "step": "apply", "where": "S6", "text": "RuntimeError: kicad_env refused: test",
           "t": 0, "pid": 0}


def case_bench_stop():
    """KicadEnvRefused: a board process that ends with STOP_RC 79 after writing its stop record (kicad_run_stop.json):
    bench.run_one and run_one_lockfair raise KicadRunStop with the record's cause / step / where and make no row (no
    dead row); status 79 without the record is a crash as before (a dead row)"""
    import bench
    real_aug = bench.augment
    bench.augment = lambda row, wd: None
    out = {}
    try:
        for nm, plan in (("stop", {"lines": [], "files": {"kicad_run_stop.json": STOPREC}, "exit": 79}),
                         ("rc79_no_file", {"lines": [], "exit": 79})):
            for runner in ("run_one", "lockfair"):
                root = os.path.join(TMP, "stop_%s_%s" % (nm, runner))
                os.makedirs(os.path.join(root, "boards", "b1"))
                pp = os.path.join(root, "plan.json")
                with open(pp, "w", encoding="utf-8") as f:
                    json.dump(plan, f)
                tmpl = '"{py}" "%s" "%s" "{dir}"' % (FAKEBOARD, pp)
                board = {"id": "b1", "pcb": "x.kicad_pcb", "tier": "small"}
                row = e = None
                try:
                    row = (bench.run_one(board, root, tmpl, 1, 60) if runner == "run_one"
                           else P.run_one_lockfair(board, root, tmpl, 1, 60))
                except BaseException as x:  # noqa: BLE001
                    e = x
                out["%s_%s" % (nm, runner)] = {
                    "raised": type(e).__name__ if e else None, "cause": getattr(e, "cause", None),
                    "step": getattr(e, "step", None), "where": getattr(e, "where", None),
                    "row": None if row is None else {"error": row.get("error"), "bench_rc": row.get("bench_rc"),
                                                     "fail_process": (row.get("fail") or {}).get("process")}}
    finally:
        bench.augment = real_aug
    return out


def _run_stop_obs(root, rv, calls, tables, stdout):
    sp = os.path.join(root, "RUN_STOP.json")
    rp = os.path.join(root, "rows.jsonl")
    rows = []
    if os.path.exists(rp):
        with open(rp, encoding="utf-8") as f:
            rows = [json.loads(x)["id"] for x in f if x.strip()]
    return {"rv": rv, "run_stop": json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else None,
            "rows": sorted(rows), "calls": sorted(calls), "tables": len(tables),
            "stdout_run_stop": any(x.startswith('{"run_stop"') for x in stdout.splitlines())}


BOARDS3 = [{"id": "b1", "pcb": "b1.kicad_pcb", "tier": "small"}, {"id": "b2", "pcb": "b2.kicad_pcb", "tier": "small"},
           {"id": "b3", "pcb": "b3.kicad_pcb", "tier": "small"}]


def case_batch_run_stop():
    """KicadEnvRefused / user-config stop (coordinator 23:49 item 2): pipeline.batch_main with two jobs; board b2's
    process stops for its environment (run_one_lockfair raises KicadRunStop, here user_config_changed) while b1 is
    still running: no further board starts (b3 never runs), b1's row, which ends after the stop, is not written to
    rows.jsonl (rows_not_written), no tables; RUN_STOP.json holds the stop's record with its board; the return value
    is STOP_RC 79 and stdout has the run_stop line. Without a stop: every row, the tables, 0. run_one_lockfair, the
    board list, codecopy and the tables are stand-ins"""
    import threading
    import time
    import bench
    import codecopy
    out = {}
    for nm in ("stop", "no_stop"):
        root = os.path.join(TMP, "batch_" + nm)
        calls, tables = [], []
        ev = threading.Event()

        def fake_one(board, run_root, tmpl, threads, timeout, nm=nm, calls=calls, ev=ev):
            calls.append(board["id"])
            if nm == "stop" and board["id"] == "b1":
                ev.wait(20)
                time.sleep(0.5)   # b2's stop is on record by now
            if nm == "stop" and board["id"] == "b2":
                ev.set()
                raise K.KicadRunStop("user_config_changed", "the user's own KiCad config changed during S0 pass1 try 1: "
                                     "pcbnew.json (test)", "pass1", "S0")
            return {"id": board["id"], "time_s": 1.0}
        saved = [(P, "run_one_lockfair", P.run_one_lockfair), (bench, "load_boards", bench.load_boards),
                 (bench, "load_rows", bench.load_rows), (bench, "write_tables", bench.write_tables),
                 (codecopy, "is_frozen", codecopy.is_frozen), (codecopy, "info", codecopy.info)]
        P.run_one_lockfair = fake_one
        bench.load_boards = lambda *a, **k: [dict(b) for b in BOARDS3]
        bench.load_rows = lambda p: ({}, [])
        bench.write_tables = lambda *a, **k: tables.append(1)
        codecopy.is_frozen = lambda h: True
        codecopy.info = lambda h: {"git": "test", "dirty": False, "hash": "0" * 40, "py_dir": "test"}
        cap, real_out = io.StringIO(), sys.stdout
        sys.stdout = cap
        rv = None
        try:
            rv = P.batch_main(["boards.txt", root, "--jobs", "2", "--threads", "1", "--pcbr", os.path.join(TMP, "pcbr_fake"),
                               "--timeout", "60"])
        finally:
            sys.stdout = real_out
            for m, n, v in saved:
                setattr(m, n, v)
        out[nm] = _run_stop_obs(root, rv, calls, tables, cap.getvalue())
    return out


def case_bench_run_stop():
    """KicadEnvRefused (coordinator 23:49 item 2): bench.py run (boards one after another); board b2's process stops
    for its environment (bench.run_one raises KicadRunStop, here env_refused): the rows written before stay (b1), no
    further board starts (b3), no tables; RUN_STOP.json holds the stop's record and rows_not_written [] (one board at a
    time: none ends after the stop); bench.main returns STOP_RC 79 and stdout has the run_stop line. Without a stop:
    every row, the tables, 0. run_one, the board list, evaluate_row and the tables are stand-ins"""
    import bench
    out = {}
    for nm in ("stop", "no_stop"):
        root = os.path.join(TMP, "benchrun_" + nm)
        calls, tables = [], []

        def fake_one(board, run_root, cmd_tmpl, threads, timeout, nm=nm, calls=calls):
            calls.append(board["id"])
            if nm == "stop" and board["id"] == "b2":
                raise K.KicadRunStop("env_refused", "RuntimeError: kicad_env refused: test", "apply", "S6")
            return {"id": board["id"], "time_s": 1.0}
        saved = [(bench, n, getattr(bench, n)) for n in ("run_one", "load_boards", "load_rows", "write_tables", "evaluate_row")]
        bench.run_one = fake_one
        bench.load_boards = lambda *a, **k: [dict(b) for b in BOARDS3]
        bench.load_rows = lambda p: ({}, [])
        bench.write_tables = lambda *a, **k: tables.append(1)
        bench.evaluate_row = lambda row, hs_dir=None: {"all4": False, "c1": False, "excess": 0, "vias_ref": None,
                                                       "wl_ref_ll": None, "cause": None}
        cap, real_out = io.StringIO(), sys.stdout
        sys.stdout = cap
        rv = None
        try:
            rv = bench.main(["bench.py", "run", "boards.txt", root, "--threads", "1", "--timeout", "60"])
        finally:
            sys.stdout = real_out
            for m, n, v in saved:
                setattr(m, n, v)
        out[nm] = _run_stop_obs(root, rv, calls, tables, cap.getvalue())
    return out


def case_main_stop():
    """KicadEnvRefused: pipeline.py's main, when run_board raises KicadRunStop: writes <workdir>\\kicad_run_stop.json
    (the stop's cause, step, where, text) and exits STOP_RC 79, no row.json"""
    d = os.path.join(TMP, "main_stop")
    wd = os.path.join(d, "wd")
    os.makedirs(wd)
    real_rb, real_argv, real_err = P.run_board, sys.argv, sys.stderr

    def rb(*a, **k):
        raise K.KicadRunStop("env_refused", "RuntimeError: kicad_env refused: test", "apply", "S6")
    P.run_board = rb
    sys.argv = ["pipeline.py", os.path.join(d, "orig.kicad_pcb"), wd, "--id", "b"]
    sys.stderr = io.StringIO()
    code = raised = None
    try:
        P.main()
    except SystemExit as e:
        code = e.code
    except BaseException as e:  # noqa: BLE001
        raised = type(e).__name__
    finally:
        P.run_board, sys.argv, sys.stderr = real_rb, real_argv, real_err
    sf = os.path.join(wd, "kicad_run_stop.json")
    rec = json.load(open(sf, encoding="utf-8")) if os.path.exists(sf) else None
    return {"exit": code, "raised": raised, "row_json": os.path.exists(os.path.join(wd, "row.json")),
            "stop_file": None if rec is None else {k: rec.get(k) for k in ("stop", "step", "where", "text")}}


def run_board(name, beh=None, script=None, patch=None):
    root = os.path.join(TMP, name)
    wd = os.path.join(root, "boards", "b")
    orig = os.path.join(TMP, "orig.kicad_pcb")
    if not os.path.exists(orig):
        open(orig, "w").write("(kicad_pcb)")
    STUB.update(calls=[], beh=beh or {})
    fake = Fake(script)
    real = (subprocess.run, P.kicad_lock, signoff.signoff)
    saved_p = {k: getattr(P, k) for k in (patch or {})}
    subprocess.run, P.kicad_lock, signoff.signoff = fake, _nolock, stub_signoff
    for k, v in (patch or {}).items():
        setattr(P, k, v)
    row = raised = None
    try:
        with env_set(BOARD_PAIR):   # RULES_GAPS 11-18 09:44: the board run's private pair ({}: as given)
            row = P.run_board(orig, wd, board_id="b", pcbr=os.path.join(TMP, "pcbr_fake"), threads=1, ingest=P.INGEST)
    except BaseException as e:  # noqa: BLE001  (an environment stop is a BaseException since the KicadEnvRefused fixes)
        raised = e
    finally:
        subprocess.run, P.kicad_lock, signoff.signoff = real
        for k, v in saved_p.items():
            setattr(P, k, v)
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    return {"row": row, "raised": raised, "stages": rd("stages.json"), "pipe": rd("pipeline.json"), "wd": wd,
            "kfj": rd("kicad_failed.json"), "steps": fake.calls}


def has_apply_keys(x):
    if isinstance(x, dict):
        return any(k.startswith("apply_") and k != "apply_missing_nets" or has_apply_keys(v) for k, v in x.items())
    if isinstance(x, list):
        return any(has_apply_keys(v) for v in x)
    return False


def row_kicad(row, keys):
    return {k: row.get(k) for k in keys}


ROW_KEYS = ("kicad_steps", "kicad_retried", "t_kicad_failed_s", "t_signoff_failed_s")   # on every row (JUDGE_MERGED 2.5)


def board_ok(R):
    if R["raised"]:
        raise R["raised"]
    return R["row"]


def case_board_pass():
    R = run_board("board_pass")
    r = board_ok(R)
    return {"row_kicad": row_kicad(r, ("kicad_steps", "kicad_retried", "t_signoff_failed_s", "t_kicad_failed_s")),
            "keys_present": all(k in r for k in ROW_KEYS), "has_fail": "fail" in r,
            "no_apply_keys": not has_apply_keys(r) and not has_apply_keys(R["pipe"]),
            "pipe_kicad_steps": R["pipe"].get("kicad_steps"),
            "pipe_log_steps": [e["step"] for e in R["pipe"]["log"] if "step" in e],
            "wheres": [c["where"] for c in STUB["calls"]],
            "s6_ok": R["stages"]["S6"]["ok"], "kicad_failed_json": (R["kfj"] or {}).get("kicad_failed_s"),
            "kicad_failed_json_exists": os.path.exists(os.path.join(R["wd"], "kicad_failed.json")),
            "records_file": records_file(R["wd"], r)}


def records_file(wd, row):
    """<wd>\\kicad_records.jsonl as run_board's process left it (乙-1): its records = the row's, the attempt starts"""
    p = os.path.join(wd, "kicad_records.jsonl")
    if not os.path.exists(p):
        return None
    recs, running = K.read_records(p)
    lines = [json.loads(y) for y in open(p, encoding="utf-8") if y.strip()]
    starts = [[x["start"], x["where"], x["try"]] for x in lines if "start" in x]
    # check B 乙 N1: every attempt's end is a line too (its attempt record, as the step record has it)
    ends = [[x["end"], x["where"], x["try"], x["attempt"]["cause"]] for x in lines if "end" in x]
    return {"records_equal_row": recs == row.get("kicad_steps"), "running": running, "starts": starts, "ends": ends}


def case_board_s6_fail():
    R = run_board("board_s6_fail", beh={"S6": "fail"})
    r = board_ok(R)
    return {"row_kicad": row_kicad(r, ("kicad_steps", "kicad_retried", "fail", "t_kicad_failed_s", "t_signoff_failed_s")),
            "error": r.get("error"), "row_keys_head": list(r)[:4], "keys_present": all(k in r for k in ROW_KEYS),
            "no_apply_keys": not has_apply_keys(r) and not has_apply_keys(R["pipe"]),
            "pipe_kicad_steps": R["pipe"].get("kicad_steps"), "wheres": [c["where"] for c in STUB["calls"]],
            "s6_ok": R["stages"]["S6"]["ok"], "kicad_failed_json": (R["kfj"] or {}).get("kicad_failed_s")}


def case_board_repair_fail():
    R = run_board("board_repair_fail", beh={"S6": "unclean", "S6 repair 1": "fail"})
    r = board_ok(R)
    return {"row_kicad": row_kicad(r, ("kicad_steps", "kicad_retried", "fail", "t_kicad_failed_s", "t_signoff_failed_s")),
            "error": r.get("error"),
            "pipe_kicad_steps": R["pipe"].get("kicad_steps"), "wheres": [c["where"] for c in STUB["calls"]],
            "s6_ok": R["stages"]["S6"]["ok"], "s6_repair_stage": R["stages"]["S6"].get("repair"),
            "row_json": os.path.exists(os.path.join(R["wd"], "row.json")),
            "no_apply_keys": not has_apply_keys(r) and not has_apply_keys(R["pipe"])}


def case_board_repair_retried():
    R = run_board("board_repair_retried", beh={"S6": "unclean", "S6 repair 1": "clean_retried"})
    r = board_ok(R)
    return {"row_kicad": row_kicad(r, ("kicad_steps", "kicad_retried", "t_signoff_failed_s", "t_kicad_failed_s")),
            "s6_repair": r.get("s6_repair"), "pipe_kicad_steps": R["pipe"].get("kicad_steps"),
            "wheres": [c["where"] for c in STUB["calls"]], "s6_ok": R["stages"]["S6"]["ok"],
            "no_apply_keys": not has_apply_keys(r) and not has_apply_keys(R["pipe"])}


def case_board_repair_other_exception():
    def boom(*a, **k):
        raise ValueError("boom")
    R = run_board("board_repair_other", beh={"S6": "unclean"}, patch={"_strip_nets": boom})
    r = R["row"] or {}
    return {"raised": repr(R["raised"]) if R["raised"] else None,
            "row_json": os.path.exists(os.path.join(R["wd"], "row.json")), "error": r.get("error"), "fail": r.get("fail"),
            "kicad_steps": r.get("kicad_steps")}


def case_board_s0_fail():
    R = run_board("board_s0_fail", script={"one": [1, 1, 1]})   # M52: rc 1 is run again; it fails on all 3
    r = board_ok(R)
    return {"error": r.get("error"), "fail": r.get("fail"), "kicad_steps": r.get("kicad_steps"),
            "row_keys_head": list(r)[:4], "keys_present": all(k in r for k in ROW_KEYS),
            "kicad_retried": r.get("kicad_retried"), "t_kicad_failed_s": r.get("t_kicad_failed_s"),
            "t_signoff_failed_s": r.get("t_signoff_failed_s"), "pipe_equal": R["pipe"].get("kicad_steps") == r.get("kicad_steps"),
            "pass1_attempts": [t["rc"] for t in R["pipe"].get("pass1_attempts", {}).get("S0", [])]}


def case_board_s3_fail():
    R = run_board("board_s3_fail", script={"pcbr detail": [2]})
    r = board_ok(R)
    return {"error": r.get("error"), "fail": r.get("fail"), "kicad_steps": r.get("kicad_steps")}


def alone(fn, args, fake, **kw):
    real = subprocess.run
    subprocess.run = fake
    try:
        return fn(*args, **kw)
    finally:
        subprocess.run = real


def case_s0_pass1_wait():
    import time
    K.FAILED["path"] = None
    out = {}
    for nm, rcs in (("crash_then_ok", [-11, 0]), ("plain_error", [1]), ("three_crashes", [-11, -11, -11]), ("no_crash", [0])):
        d = os.path.join(TMP, "p1_" + nm)
        os.makedirs(d)
        meta, log = {}, []
        f0, t0, n0 = K.FAILED["s"], time.time(), len(K.STEPS)
        rc, o_, e_, dt = alone(P._run_pass1, (["kpy", "ingest.py", "one", os.path.join(d, "in"), d], 120, {}, log, meta, "S0"),
                               Fake({"one": rcs}), reports=(os.path.join(d, "s0_stats.json"),))
        wall, fd = time.time() - t0, K.FAILED["s"] - f0
        got = [t["rc"] for t in meta.get("pass1_attempts", {}).get("S0", [])]
        recs = K.STEPS[n0:]
        rec = recs[-1] if len(recs) == 1 else {"n_records": len(recs)}
        same = len(recs) == 1 and abs(fd - rec["failed_s"]) <= 0.05
        if nm == "crash_then_ok":
            out[nm] = {"rcs": got, "dt": round(dt, 2), "dt_lt_11": dt < 11, "failed_delta": round(fd, 2), "delta_lt_11": fd < 11,
                       "wall": round(wall, 2), "record": rec, "failed_equals_record": same,
                       "retry_entries": sum("retry" in e for e in log), "log_steps": [e.get("step") for e in log]}
        elif nm == "three_crashes":
            out[nm] = {"rcs": got, "dt": round(dt, 2), "failed_delta": round(fd, 2), "record_ok": rec.get("ok"),
                       "record_causes": [t["cause"] for t in rec.get("tries", [])], "failed_equals_record": same}
        else:
            out[nm] = {"rcs": got, "dt_lt_1": dt < 1, "failed_delta": round(fd, 2), "record": rec, "failed_equals_record": same}
    return out


def case_s0_plan_hook():
    out = {}
    for nm, plan in (("signal", "pass1:signal:1"), ("exit", "pass1:exit:1")):
        d = os.path.join(TMP, "p1plan_" + nm)
        mk = os.path.join(TMP, "p1plan_markers_" + nm)
        os.makedirs(d)
        meta, log = {}, []
        n0 = len(K.STEPS)
        f = Fake()
        with env_set({"PCBR_TEST_KICAD_FAIL": mk, "PCBR_TEST_KICAD_PLAN": plan}):
            t0 = __import__("time").time()
            alone(P._run_pass1, (["kpy", "ingest.py", "one", os.path.join(d, "in"), d], 120, {}, log, meta, "S0"), f,
                  reports=(os.path.join(d, "s0_stats.json"),))
            dt = __import__("time").time() - t0
        recs = K.STEPS[n0:]
        rec = recs[-1] if recs else {}
        o = {"rcs": [t["rc"] for t in meta.get("pass1_attempts", {}).get("S0", [])],
             "record_causes": [t["cause"] for t in rec.get("tries", [])], "markers": ls(mk), "fake_calls": list(f.calls)}
        if nm == "signal":
            o.update(dt=round(dt, 2), marker_json=marker_json(os.path.join(mk, "pass1.try1")))
        else:
            o["record_ok"] = rec.get("ok")
        out[nm] = o
    return out


def case_s0_fill_wait():
    K.FAILED["path"] = None
    d = os.path.join(TMP, "fill1")
    os.makedirs(d)
    meta, log = {}, []
    f0, n0 = K.FAILED["s"], len(K.STEPS)
    rc, o_, e_, dt = alone(P._run_fill, ("ingest.py", d, 120, {}, log, meta, "S0"), Fake({"fill": [-11, 0]}))
    fd = K.FAILED["s"] - f0
    rec = K.STEPS[-1] if len(K.STEPS) == n0 + 1 else {"n_records": len(K.STEPS) - n0}
    dj = os.path.join(TMP, "fill_j")
    os.makedirs(dj)
    mj = {}
    alone(P._run_fill, ("ingest.py", dj, 120, {}, [], mj, "S0j"), Fake())
    return {"rcs": [x["rc"] for x in log], "dt": round(dt, 2), "failed_delta": round(fd, 2),
            "fill_attempts": [t["rc"] for t in meta.get("fill_attempts", {}).get("S0", [])], "record": rec,
            "s0j_record": K.STEPS[-1], "s0j_fill_attempts": [t["rc"] for t in mj.get("fill_attempts", {}).get("S0j", [])]}


def case_board_s0_failed_in_row():
    R = run_board("board_s0_crash", script={"one": [-11, 0]})
    r = board_ok(R)
    t_in = STUB["calls"][0]["time_s"] if STUB["calls"] else None
    p1 = [x for x in r.get("kicad_steps") or [] if x["step"] == "pass1"]
    return {"t_kicad_failed_s": r.get("t_kicad_failed_s"), "s0_s": R["stages"]["S0"]["s"],
            "stub_time_s_in": t_in, "row_time_s": r.get("time_s"),
            "time_s_is_in_plus_signoff": t_in is not None and r.get("time_s") == round(t_in + 1.0, 2),
            "pass1_attempts": [t["rc"] for t in R["pipe"].get("pass1_attempts", {}).get("S0", [])],
            "pass1_record_rcs": [t["rc"] for t in p1[0]["tries"]] if len(p1) == 1 else p1,
            "kicad_retried": r.get("kicad_retried")}


# ---- 乙-5 (director 11-16: JUDGE_MERGED 3.4 applies to S0 / S0j's own reruns): before each rerun the config and
# cache are put back to the note taken before the step's first attempt and their listing hashes checked; which causes
# rerun, how many attempts, the wait and the time rule are unchanged; with no failure nothing changes
def tree_text(d):
    out = {}
    for root, ds, fs in os.walk(d):
        for x in fs:
            out[os.path.relpath(os.path.join(root, x), d).replace("\\", "/")] = rtext(os.path.join(root, x))
    return out


def make_job(name):
    job = os.path.join(TMP, name)
    for rel, t in (("config/kicad_common.json", "CFG-ORIG"), ("config/9.0/pcbnew.json", "PCB-ORIG")):
        p = os.path.join(job, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(t)
    os.makedirs(os.path.join(job, "cache"))
    return job


def s0_step(fn, step, name, script, on, job, patch_restore=False):
    """_run_pass1 / _run_fill alone in <TMP>\\<name> with PCBR_KICAD_JOBDIR=job (None: unset) -> what it shows"""
    d = os.path.join(TMP, name)
    os.makedirs(d)
    meta, log = {}, []
    n0 = len(K.STEPS)
    f = Fake(script, on=on)
    real = K._restore_tree
    if patch_restore:
        K._restore_tree = lambda root, noted, ev_dir: []   # a put-back that does not take
    t0 = __import__("time").time()
    try:
        with env_set({"PCBR_KICAD_JOBDIR": job}):
            if fn == "pass1":
                alone(P._run_pass1, (["kpy", "ingest.py", "one", os.path.join(d, "in"), d], 120, {}, log, meta, "S0"), f,
                      reports=(os.path.join(d, "s0_stats.json"),))
            else:
                alone(P._run_fill, ("ingest.py", d, 120, {}, log, meta, "S0"), f)
    finally:
        K._restore_tree = real
    dt = __import__("time").time() - t0
    recs = K.STEPS[n0:]
    att = meta.get("pass1_attempts" if fn == "pass1" else "fill_attempts", {}).get("S0", [])
    kf = os.path.join(d, "kicad_fail")
    return {"rcs": [t["rc"] for t in att], "record": recs[-1] if len(recs) == 1 else {"n_records": len(recs)},
            "fake_calls": list(f.calls), "dt_lt_1": dt < 1, "retry_log": [e.get("retry") for e in log if "retry" in e],
            "evidence": {n: ls(os.path.join(kf, n)) for n in ls(kf)},
            "evidence_text": {n: {s: tree_text(os.path.join(kf, n, s)) for s in ls(os.path.join(kf, n))} for n in ls(kf)}}


def job_writer(job):
    def first(cmd):   # the first attempt writes into the job's config and cache
        for rel, t in (("config/kicad_common.json", "CFG-CHANGED"), ("config/new.json", "NEW"), ("cache/x.bin", "C")):
            with open(os.path.join(job, *rel.split("/")), "w", encoding="utf-8") as f:
                f.write(t)
    return first


def job_reader(job, seen):
    def second(cmd):   # what the rerun finds
        seen.append({"config": tree_text(os.path.join(job, "config")), "cache": tree_text(os.path.join(job, "cache"))})
    return second


def case_s0_jobdir_restore():
    out = {}
    for fn, step in (("pass1", "one"), ("fill", "fill")):
        job = make_job("job_restore_" + fn)
        before = tree_text(job)
        seen = []
        o = s0_step(fn, step, "s0job_restore_" + fn, {step: [-11, 0]}, {step: [job_writer(job), job_reader(job, seen)]}, job)
        o["read_by_rerun"] = seen
        o["job_after_equal"] = tree_text(job) == before
        out[fn] = o
    return out


def case_s0_jobdir_check_fails():
    job = make_job("job_check")
    o = s0_step("pass1", "one", "s0job_check", {"one": [-11, 0]}, {"one": [job_writer(job)]}, job, patch_restore=True)
    return o


def case_s0_call_id():
    """S0 / S0j's own KiCad runs have a call_id too (coordinator 11-17 02:2x, 10:1x; J2: their records are made by
    pipeline._s0_keep, their start / end lines by _s0_try, not by kicad_step.run; JUDGE_MERGED 2.4, 2.5, 5.9): each
    step's chain of attempts has one call_id (32 hex digits), on its record and on every start / end line of its
    attempts in the records file; another step, or the same step run again, has another. Here: pass1 (a crash, then a
    pass), fill (a pass), strip (a pass) and pass1 once more (a pass), one records file. Before: no call_id"""
    import re
    K.FAILED["path"] = None
    d = os.path.join(TMP, "s0_call_id")
    os.makedirs(d)
    rf = os.path.join(d, "kicad_records.jsonl")
    with open(rf, "w", encoding="utf-8"):
        pass
    n0 = len(K.STEPS)
    K.RECORDS["path"] = rf
    try:
        for i, (fn, script) in enumerate((("pass1", {"one": [-11, 0]}), ("fill", None), ("strip", None), ("pass1", None))):
            w = os.path.join(d, "w%d" % i)
            os.makedirs(w)
            meta, log = {}, []
            if fn == "pass1":
                alone(P._run_pass1, (["kpy", "ingest.py", "one", os.path.join(w, "in"), w], 120, {}, log, meta, "S0"),
                      Fake(script), reports=(os.path.join(w, "s0_stats.json"),))
            elif fn == "fill":
                alone(P._run_fill, ("ingest.py", w, 120, {}, log, meta, "S0"), Fake(script))
            else:
                inp = os.path.join(w, "input")
                alone(P._run_once, (["kpy", "ingest.py", "strip", os.path.join(w, "orig.kicad_pcb"), inp], 120, {}, log,
                                    "strip", "S0", (os.path.join(inp, "input.kicad_pcb"),)), Fake(script))
    finally:
        K.RECORDS["path"] = None
    recs = K.STEPS[n0:]
    ids = [r.get("call_id") for r in recs]
    idx = lambda c: ids.index(c) if c is not None and c in ids else None  # noqa: E731
    lines = []
    with open(rf, encoding="utf-8") as f:
        for x in f:
            x = json.loads(x)
            if "start" in x:
                lines.append(["start", x["start"], x["try"], idx(x.get("call_id"))])
            elif "end" in x:
                lines.append(["end", x["end"], x["try"], idx(x.get("call_id"))])
            else:
                lines.append(["record", x["record"]["step"], len(x["record"]["tries"]), idx(x["record"].get("call_id"))])
    return {"records": [[r["step"], r["where"], len(r["tries"])] for r in recs],
            "ids_form": [isinstance(x, str) and re.fullmatch(r"[0-9a-f]{32}", x) is not None for x in ids],
            "distinct": None not in ids and len(set(ids)) == len(ids), "lines": lines}


def case_s0_jobdir_no_failure():
    out = {}
    for fn, step in (("pass1", "one"), ("fill", "fill")):
        job = make_job("job_nofail_" + fn)
        before = tree_text(job)
        with_job = s0_step(fn, step, "s0job_nofail_" + fn, None, None, job)
        without = s0_step(fn, step, "s0job_nofail_nojob_" + fn, None, None, None)
        # the seconds of each attempt, and the step's call_id (a new one per step: coordinator 11-17 02:2x / 10:1x), differ
        strip_s = lambda r: {k: ([{kk: vv for kk, vv in t.items() if kk != "s"} for t in v] if k == "tries" else v)  # noqa: E731
                             for k, v in r.items() if k != "call_id"}
        out[fn] = {"with_jobdir": with_job, "job_unchanged": tree_text(job) == before,
                   "same_as_without_jobdir": strip_s(with_job["record"]) == strip_s(without["record"])
                   and with_job["fake_calls"] == without["fake_calls"] and with_job["rcs"] == without["rcs"]}
    return out


# ---- the user's own KiCad config in S0 / S0j's own runs (coordinator 23:49 item 1; JUDGE_MERGED 3.4; the director's
# 11-16 17:2x PC rule): _run_pass1, _run_fill and strip's _run_once do not go through kicad_step.run, so they take the
# same check themselves, attempt by attempt
UCFG_REPO = os.environ.get("CRASHRETRY_JUDGE_REPO") or r"D:\fuether\pcb-route"
UCFG_REV = os.environ.get("CRASHRETRY_USER_CFG_REV") or "6b90f29"   # judgefix: user_config_state / _changes


def ucfg_module(folder):
    """a stand-in harness kicad_env: user_config_state and user_config_changes as judgefix UCFG_REV has them in
    harness/kicad_env.py (read from git, their source run here) on the fake user folder `folder`; None when the
    source cannot be read"""
    import ast
    import types
    p = REAL_RUN([GIT, "-C", UCFG_REPO, "show", UCFG_REV + ":harness/kicad_env.py"], capture_output=True)
    if p.returncode:
        return None
    ns = {"os": os, "USER_CONFIG_DIR": folder}
    for s in ast.parse(p.stdout.decode("utf-8")).body:
        if isinstance(s, ast.FunctionDef) and s.name in ("user_config_state", "user_config_changes"):
            exec(compile(ast.Module([s], []), "kicad_env@" + UCFG_REV, "exec"), ns)  # noqa: S102
    if "user_config_state" not in ns or "user_config_changes" not in ns:
        return None
    m = types.ModuleType("kicad_env")
    # every other name as the harness in use has it (pipeline._kicad_py reads KICAD_PY from it)
    m.__dict__.update({k: v for k, v in kicad_env.__dict__.items() if not k.startswith("__")})
    m.user_config_state, m.user_config_changes = ns["user_config_state"], ns["user_config_changes"]
    return m


def case_s0_user_config():
    """S0 / S0j's own KiCad runs take the check of kicad_step.run (test_kicad_step case user_config): on Windows the
    user's own KiCad config before and after each attempt; a change: no further attempt, the attempt record lists the
    files in `user_config` (its 2.2 cause kept), the step record is not ok, KicadRunStop("user_config_changed") with the
    kept record as .step_record, one stderr line; a later S0 run in the process is refused before any start. Steps:
    pass1 (attempt 1 passes, or crashes, or attempt 2 changes it after a rerun), fill, strip, ref (S0j), ref_fill
    (S0j), then pass1 again with the stop not cleared. judgefix 6b90f29's two functions on a fake folder under TMP"""
    import time
    U = os.path.join(TMP, "user_cfg", "kicad", "9.0")
    os.makedirs(U)
    for n, t in (("kicad_common.json", '{"system": {"language": "English"}}'), ("pcbnew.json", "{}")):
        with open(os.path.join(U, n), "w", encoding="utf-8") as f:
            f.write(t)
    mod = ucfg_module(U)
    if mod is None:
        return {"error": "judge functions not read"}

    def put(name, text="x"):
        def fn(cmd):
            with open(os.path.join(U, name), "w", encoding="utf-8") as f:
                f.write(text)
        return fn
    variants = (("pass1_ok", "pass1", {"one": [0]}, {"one": [put("pcbnew.json", '{"c": 1}')]}),
                ("pass1_signal", "pass1", {"one": [-11, 0]}, {"one": [put("p1.json")]}),
                ("pass1_second_try", "pass1", {"one": [-11, 0]}, {"one": [None, put("kicad_common.json", "y")]}),
                ("fill", "fill", {"fill": [0]}, {"fill": [put("fill.json")]}),
                ("strip", "strip", {"strip": [0]}, {"strip": [put("strip.json")]}),
                ("ref", "ref", {"ref": [0]}, {"ref": [put("ref.json")]}),
                ("ref_fill", "ref_fill", {"fill": [0]}, {"fill": [put("ref_fill.json")]}),
                ("latched", "pass1", None, None))
    K.FAILED["path"] = None
    real_mod = sys.modules.get("kicad_env")
    sys.modules["kicad_env"] = mod
    K.USER_CFG_WIN = True
    out = {}
    try:
        for nm, fn, script, on in variants:
            if nm != "latched":   # the director's clearing: the stop and the process's first state
                for a in ("USER_CFG_STOP", "USER_CFG_BASE"):
                    if hasattr(K, a):
                        getattr(K, a).clear()
            d = os.path.join(TMP, "s0ucfg_" + nm)
            os.makedirs(d)
            meta, log = {}, []
            n0 = len(K.STEPS)
            f = Fake(script, on=on)
            cap, real_err = io.StringIO(), sys.stderr
            sys.stderr = cap
            e = None
            t0 = time.time()
            try:
                if fn == "pass1":
                    alone(P._run_pass1, (["kpy", "ingest.py", "one", os.path.join(d, "in"), d], 120, {}, log, meta, "S0"),
                          f, reports=(os.path.join(d, "s0_stats.json"),))
                elif fn == "ref":
                    alone(P._run_pass1, (["kpy", "ingest.py", "ref", os.path.join(d, "orig.kicad_pcb"), d], 120, {}, log,
                                         meta, "S0j"), f, reports=(os.path.join(d, "human_stats.json"),))
                elif fn in ("fill", "ref_fill"):
                    alone(P._run_fill, ("ingest.py", d, 120, {}, log, meta, "S0" if fn == "fill" else "S0j"), f)
                else:
                    inp = os.path.join(d, "input")
                    alone(P._run_once, (["kpy", "ingest.py", "strip", os.path.join(d, "orig.kicad_pcb"), inp], 120, {},
                                        log, "strip", "S0", (os.path.join(inp, "input.kicad_pcb"),)), f)
            except BaseException as x:  # noqa: BLE001
                e = x
            finally:
                sys.stderr = real_err
            dt = time.time() - t0
            recs = K.STEPS[n0:]
            sr = getattr(e, "step_record", "missing") if e is not None else "no stop"
            out[nm] = {"raised": type(e).__name__ if e else None, "cause": getattr(e, "cause", None),
                       "step": getattr(e, "step", None), "where": getattr(e, "where", None),
                       "text": getattr(e, "text", None) or (str(e) if e else None),
                       "step_record": ("kept" if recs and sr is recs[-1] else sr if isinstance(sr, str) or sr is None
                                       else "another"),
                       "records": recs, "fake_calls": list(f.calls),
                       "attempts": [t["rc"] for v in meta.values() for lst in v.values() for t in lst],
                       "dt_lt_1": dt < 1,
                       "stderr_lines": [x.rstrip() for x in cap.getvalue().splitlines() if x.startswith("pipeline:")]}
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


# ---- 乙-1: the bench's crash and timeout rows (bench.run_one, pipeline.run_one_lockfair) carry the KiCad record fields
# and `fail`, from the records file the board's process left (fakeboard.py stands in for it)
FAKEBOARD = os.path.join(FX, "fakeboard.py")
BOARD_STRIP = {"step": "strip", "where": "S0", "ok": True, "tries": [{"try": 1, "rc": 0, "timeout": False, "s": 0.2, "report": True, "cause": None}], "failed_s": 0}
BOARD_PASS1 = {"step": "pass1", "where": "S0", "ok": True, "tries": [{"try": 1, "rc": -11, "timeout": False, "s": 0.4, "report": False, "cause": "signal", "err": "E"},
                                                                     {"try": 2, "rc": 0, "timeout": False, "s": 0.5, "report": True, "cause": None}], "failed_s": 10.5}


def board_lines(now, running=True):
    """the records file as the helper writes it since check B's 乙 N1: per attempt a start line with its time and an
    end line with its attempt record, per step its record at its end; S0's strip and pass1 ended; with `running`,
    S6's apply started 20 s before `now` and is still running"""
    out = []
    for rec, ago in ((BOARD_STRIP, 90), (BOARD_PASS1, 80)):
        for i, a in enumerate(rec["tries"]):
            out.append({"start": rec["step"], "where": rec["where"], "try": a["try"], "t": now - ago + 12 * i})
            out.append({"end": rec["step"], "where": rec["where"], "try": a["try"], "attempt": a})
        out.append({"record": rec})
    return out + ([{"start": "apply", "where": "S6", "try": 1, "t": now - 20}] if running else [])


def case_bench_dead_rows():
    import bench
    real_aug = bench.augment
    bench.augment = lambda row, wd: None   # the judge's part of the row (patch 03) is not under test here
    out = {}
    try:
        for nm, plan, timeout in (("crash", {"lines": "running", "exit": 3}, 60),
                                  ("timeout", {"lines": "running", "sleep": 60}, 3),
                                  ("fault", {"lines": "ended", "fault": True}, 60),
                                  ("exit0", {"lines": [], "exit": 0}, 60),
                                  ("stale", {"lines": None, "exit": 1}, 60)):
            for runner in ("run_one", "lockfair"):
                root = os.path.join(TMP, "dead_%s_%s" % (nm, runner))
                wd = os.path.join(root, "boards", "b1")
                os.makedirs(wd)
                pl = plan if not isinstance(plan["lines"], str) else \
                    dict(plan, lines=board_lines(__import__("time").time(), plan["lines"] == "running"))   # start times: from now
                if nm == "stale":   # an earlier run's file: not this run's records
                    with open(os.path.join(wd, "kicad_records.jsonl"), "w", encoding="utf-8") as f:
                        f.write(json.dumps({"record": BOARD_STRIP}) + "\n")
                    t = __import__("time").time() - 100
                    os.utime(os.path.join(wd, "kicad_records.jsonl"), (t, t))
                pp = os.path.join(root, "plan.json")
                with open(pp, "w", encoding="utf-8") as f:
                    json.dump(pl, f)
                tmpl = '"{py}" "%s" "%s" "{dir}"' % (FAKEBOARD, pp)
                board = {"id": "b1", "pcb": "x.kicad_pcb", "tier": "small"}
                if runner == "run_one":
                    row = bench.run_one(board, root, tmpl, 1, timeout)
                else:
                    row = P.run_one_lockfair(board, root, tmpl, 1, timeout)
                out["%s_%s" % (nm, runner)] = row
    finally:
        bench.augment = real_aug
    return out


# ---- check item 8 (丙-1): with no failure, run_board is 83cada5's but for the listed new keys and files. 83cada5's
# pipeline.py and signoff.py (git show) against this branch's, with the same fakes: S0..S5 on the fake subprocess.run,
# S6 the real signoff() with its real --kicad-apply child on the fake KiCad modules; the judge's functions
# (evaluate.score, ref_stats) and pcbr_io faked in this process as fake_world fakes them. Every path whose value differs
# is reported unless it is a wall-clock key (IDENT_WALL); added / gone paths are reported in full.
IDENT_WALL = ("*.s", "*.lock_wait_s", "stages.*.s", "stages.*.lock_wait_s", "log[*].s", "time_s", "t_signoff_s",
              "t_apply_s", "t_drc_s", "t_ref_judge_s", "lock_wait_s", "stage_s.*", "pipeline.*.s",
              "pipeline.*.lock_wait_s", "bench_wall_s", "cands[*].time_s")
# (cands[*].time_s, a candidate's wall-clock seconds, was missing from the first list: the first run, 16:09 11-16,
# showed cands[0].time_s 0.2 against 0.16. cands[*].t_det_s stays compared: it is the deterministic time)


S0_LOG_STEPS = ("strip", "pass1", "fill", "ref", "ref_fill")


def split_inserted(pipe):
    """this branch's pipeline.json without the log entries 83cada5's never writes: the sign-off apply's (the helper's
    entry, step "apply", JUDGE_MERGED 2.5), and since M52 the reruns of an S0 / S0j step (an entry of S0_LOG_STEPS
    right after an entry of the same step; added 11-16 22:4x after the first run of 2b8c0ee, where the two reruns
    set the old arm's S6 ledger entry against a rerun). They come before S6's ledger entry, so an index compare would
    set every later entry against the wrong one (the first run, 16:09 11-16); they are taken out and listed as
    [index, step, keys], and the entries after them are compared with their own. Returns (pipe, inserted)."""
    if not isinstance(pipe, dict) or not isinstance(pipe.get("log"), list):
        return pipe, []
    keep, ins = [], []
    log = pipe["log"]
    for i, e in enumerate(log):
        if isinstance(e, dict) and e.get("step") == "apply":
            ins.append([i, e["step"], sorted(e)])
        elif (isinstance(e, dict) and e.get("step") in S0_LOG_STEPS and i and isinstance(log[i - 1], dict)
              and log[i - 1].get("step") == e["step"]):
            ins.append([i, e["step"], sorted(e)])   # M52: a rerun of the S0 / S0j step of the entry before it
        else:
            keep.append(e)
    return dict(pipe, log=keep), ins


MARK = "PCBR_KICAD_STEP_CHILD"   # kicad_step's mark for its program (JUDGE_MERGED 2.1; J's item 44)


def is_mark(v):
    """a 32-hex call_id, kicad_step's mark"""
    return isinstance(v, str) and len(v) == 32 and all(ch in "0123456789abcdef" for ch in v)


def _unmarked(env):
    return None if env is None else {k: v for k, v in env.items() if k != MARK}


def call_envs(R, tags):
    """each counted call's environment, its paths named by the same tags as every other compared value (ROOT,
    SIGNOFF, DUMP). The first run (16:09 11-16) compared the raw dicts: FAKE_KICAD_DUMP, the test's own dump folder
    (id_old_<v>_dump against id_new_<v>_dump, set by run_ident), was the only key that differed. Nothing is left out
    but kicad_step's mark (MARK, J's item 44), which calls_mark checks apart."""
    s = json.dumps([_unmarked(kw.get("env")) for _, kw in R["calls"]])
    for a, b in tags:
        s = s.replace(json.dumps(a)[1:-1], b)
    return json.loads(s)


def child_env_diff(env_old, env_new, tags):
    """two KiCad children's env as each wrote it, every key kept and none upper-cased, compared by ident_diff with the
    runs' paths named by the tags (longest path first, so a dump folder <run>_dump is not named as <run>); check B 丙 N8,
    signoff_pass the same way as kicad_children; signoff_env_selftest checks it"""
    return ident_diff(env_old, env_new, sorted(tags, key=lambda t: -len(t[0])))


def case_signoff_env_selftest():
    """signoff_pass's env compare (child_env_diff) on made-up envs of an old and a new run: the same envs and envs that
    differ only by the run's own folders compare equal; a content difference under the same tag, a key whose case
    differs, a key only one side has and an upper-case-only difference are reported"""
    wo, wn = os.path.join(TMP, "st_old_pass"), os.path.join(TMP, "st_new_pass")
    tags = [(wo, "WD"), (wn, "WD"), (wo + "_dump", "DUMP"), (wn + "_dump", "DUMP")]

    def env(w, **kv):
        e = {"PATH": "C:\\x", "PCBR_X": "1", "FAKE_KICAD_DUMP": w + "_dump", "BOARD": os.path.join(w, "out.kicad_pcb")}
        e.update(kv)
        return {k: v for k, v in e.items() if v is not None}
    pairs = {
        "same": (env(wo), env(wn)),
        "dump_content": (env(wo), env(wn, FAKE_KICAD_DUMP=os.path.join(wn + "_dump", "b"))),
        "wd_content": (env(wo), env(wn, BOARD=os.path.join(wn, "other.kicad_pcb"))),
        "other_key": (env(wo), env(wn, PCBR_X="2")),
        "key_case": (env(wo), env(wn, PATH=None, Path="C:\\x")),
        "key_only_new": (env(wo), env(wn, PCBR_Y="1")),
    }
    return {name: child_env_diff(a, b, tags) for name, (a, b) in pairs.items()}


def kid_env(R):
    """the KiCad children's dumps as compared: argv and env exactly as each child wrote them, every key kept and none
    upper-cased; ident_diff names their paths by the tags like every other value. (Before 11-16 17:1x FAKE_KICAD_DUMP,
    the test's own dump folder, was dropped and the keys upper-cased; the coordinator's go, on the director's condition
    that only the way of comparing changes; kid_compare_selftest checks it.) kicad_step's mark (MARK, J's item 44)
    is left out here and checked apart (kicad_children_mark)."""
    return [{"argv": k["argv"], "env": _unmarked(k["env"])} for k in R["kids"]]


def _tagged(x, tags):
    """x with the tags' paths named, as ident_diff names them"""
    s = json.dumps(x)
    for a, b in tags:
        s = s.replace(json.dumps(a)[1:-1], b)
    return json.loads(s)


def judge_fakes(mod):
    saved = [(pcbr_io, n, getattr(pcbr_io, n)) for n in ("read_board", "read_routes", "routes_to_apply_json",
                                                          "routes_wl_metrics")]
    saved += [(evaluate, "score", evaluate.score), (mod, "ref_stats", mod.ref_stats)]
    pcbr_io.read_board = lambda p: {"nets": []}
    pcbr_io.read_routes = lambda p: {"tracks": [[1, 2]], "vias": []}
    pcbr_io.routes_to_apply_json = lambda r, b: {"tracks": [{"net": "N1", "layer": "F.Cu", "width": 200000,
                                                             "pts": [[0, 0], [1000, 0]]}], "vias": []}
    pcbr_io.routes_wl_metrics = lambda b, r: {"wl_center": 1000}

    def score(out_pcb, ref, bare_st, refill=True, time_s=None, workdir=None):
        return {"board": out_pcb, "completion": 1.0, "unconnected": 0, "connections": bare_st["unconnected"],
                "drc_errors": 0, "drc_by_type": {}, "drc_route_by_type": {}, "vias": 3, "vias_ref": 4, "wl_mm": 99.0,
                "wl_ref_mm": 120.0, "time_s": time_s}
    evaluate.score = score
    mod.ref_stats = lambda orig, cache, ref_from=None: ({"vias": 4, "wirelength_mm": 120.0, "drc_by_type": {},
                                                         "drc_route_by_type": {}, "copper_layers": 4, "pads": 10}, 0.0)
    return saved


def run_ident(pmod, smod, name, script=None, model=False):
    root = os.path.join(TMP, name)
    wd = os.path.join(root, "boards", "b")
    orig = os.path.join(TMP, "orig.kicad_pcb")
    if not os.path.exists(orig):
        open(orig, "w").write("(kicad_pcb)")
    fake = Fake(script, model=model)
    dump = os.path.join(TMP, name + "_dump")
    saved = judge_fakes(smod)
    real = (subprocess.run, pmod.kicad_lock, sys.modules["signoff"])
    subprocess.run, pmod.kicad_lock, sys.modules["signoff"] = fake, _nolock, smod
    cap, real_err = io.StringIO(), sys.stderr
    sys.stderr = cap
    row = raised = None
    try:
        with env_set(dict(BOARD_PAIR, FAKE_KICAD_DUMP=dump)):   # RULES_GAPS 11-18 09:44: the private pair
            row = pmod.run_board(orig, wd, board_id="b", pcbr=os.path.join(TMP, "pcbr_fake"), threads=1, ingest=P.INGEST)
    except Exception as e:  # noqa: BLE001
        raised = e
    finally:
        subprocess.run, pmod.kicad_lock, sys.modules["signoff"] = real
        sys.stderr = real_err
        for m, n, v in saved:
            setattr(m, n, v)
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    import ingest as ING
    jd = ING.judge_dir_for(wd)
    kids = []
    for k in range(1, 9):
        p = os.path.join(dump, "run%d.json" % k)
        if os.path.exists(p):
            kids.append(json.load(open(p, encoding="utf-8")))
    return {"row": row, "raised": raised, "stages": rd("stages.json"), "pipe": rd("pipeline.json"), "wd": wd, "jd": jd,
            "root": root, "calls": fake.full, "kids": kids}


def _flat(x, pre=""):
    out = {}
    if isinstance(x, dict):
        if not x:
            out[pre] = {}
        for k, v in x.items():
            out.update(_flat(v, "%s.%s" % (pre, k) if pre else k))
    elif isinstance(x, list):
        if not x:
            out[pre] = []
        for i, v in enumerate(x):
            out.update(_flat(v, "%s[%d]" % (pre, i)))
    else:
        out[pre] = x
    return out


def _prefixes(path):
    import re
    cuts = [m.start() for m in re.finditer(r"[.\[]", path)] + [len(path)]
    return [path[:c] for c in cuts if c]


def _top(paths, other):
    """each path of `paths` cut to its shortest prefix that no path of `other` has"""
    have = set()
    for q in other:
        have.update(_prefixes(q))
    out = set()
    for p in paths:
        out.add(next(c for c in _prefixes(p) if c not in have))
    return sorted(out)


def _wall(path):
    import re
    for pat in IDENT_WALL:
        rx = re.escape(pat).replace(r"\[\*\]", r"\[\d+\]").replace(r"\*", r"[^.\[]+")
        if re.fullmatch(rx, path):
            return True
    return False


def ident_diff(old, new, tags):
    def norm(x):
        s = json.dumps(x)
        for a, b in tags:
            s = s.replace(json.dumps(a)[1:-1], b)
        return json.loads(s)
    fo, fn = _flat(norm(old)), _flat(norm(new))
    changed = sorted(p for p in set(fo) & set(fn) if fo[p] != fn[p] and not _wall(p))
    return {"added": _top(set(fn) - set(fo), fo), "gone": _top(set(fo) - set(fn), fn), "changed": changed}


def files_of(d):
    return sorted(os.listdir(d)) if d and os.path.isdir(d) else None


def reruns(R):
    """indices of the counted calls that rerun the S0 / S0j step right before them (M52)"""
    st = [pstep(c) for c, _ in R["calls"]]
    return [i for i in range(1, len(st)) if st[i] == st[i - 1] and st[i] in ("strip", "one", "fill", "ref")]


def case_identity_83cada5():
    pold, sold = old_pipeline(), old_module()
    out = {"wall_clock_keys": list(IDENT_WALL)}
    # M52 (owner 17:46; fixture first 11-16 22:2x): S0's failures are run again now, so the failure variants fail on
    # all 3 attempts (before: one run, not rerun); the reruns are the expected differences
    for nm, sc, mdl in (("plain", None, False), ("model", None, True), ("one_rc1", {"one": [1, 1, 1]}, False),
                        ("ref_rc1", {"ref": [1, 1, 1]}, True),
                        ("one_timeout", {"one": [subprocess.TimeoutExpired("x", 1)] * 3}, False)):
        Ro = run_ident(pold, sold, "id_old_" + nm, copy.deepcopy(sc), mdl)
        Rn = run_ident(P, signoff, "id_new_" + nm, copy.deepcopy(sc), mdl)
        if Ro["raised"] or Rn["raised"]:
            out[nm] = {"raised": [repr(Ro["raised"]), repr(Rn["raised"])]}
            continue
        so_old, so_new = os.path.abspath(sold.__file__), os.path.abspath(signoff.__file__)
        tags = [(Ro["root"], "ROOT"), (Rn["root"], "ROOT"), (so_old, "SIGNOFF"), (so_new, "SIGNOFF"),
                (os.path.join(TMP, "id_old_%s_dump" % nm), "DUMP"), (os.path.join(TMP, "id_new_%s_dump" % nm), "DUMP")]
        calls = lambda R: [[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in R["calls"]]  # noqa: E731
        pipe_n, inserted = split_inserted(Rn["pipe"])
        out[nm] = {
            "calls": ident_diff(calls(Ro), calls(Rn), tags),
            "calls_env_equal": call_envs(Ro, tags) == call_envs(Rn, tags),
            # M52: the new arm's reruns (a call of the same S0 step right after it) taken out, the envs equal the old
            # arm's; every rerun's env equals the env of the call it repeats
            "calls_env_equal_without_reruns": call_envs(Ro, tags) == [e for i, e in enumerate(call_envs(Rn, tags))
                                                                      if i not in reruns(Rn)],
            "rerun_envs_same": all(call_envs(Rn, tags)[i] == call_envs(Rn, tags)[i - 1] for i in reruns(Rn)),
            "reruns": reruns(Rn),
            "kicad_children": ident_diff(kid_env(Ro), kid_env(Rn), tags),
            # kicad_step's mark (J's item 44): [the old arm marks nothing, the new arm marks every S0 / S0j call
            # (ingest.py) and no pcbr call]; [no old KiCad child is marked, every new one is]. The failure variants
            # start no KiCad child (kicad_children_dump []), so there "every new one" holds with none; plain and model
            # have children (kicad_children_dump ["ROOT_dump"]). Before 11-17 14:4x it also asked for at least one
            # new child, and failed on the three failure variants (J's test, changed after it failed).
            "calls_mark": [not any(MARK in (kw.get("env") or {}) for _, kw in Ro["calls"]),
                           bool(Rn["calls"]) and all(is_mark((kw.get("env") or {}).get(MARK)) == (not pstep(c).startswith("pcbr "))
                                                     for c, kw in Rn["calls"])],
            "kicad_children_mark": [not any(MARK in (k["env"] or {}) for k in Ro["kids"]),
                                    all(is_mark((k["env"] or {}).get(MARK)) for k in Rn["kids"])],
            "kicad_children_dump": sorted({_tagged(k["env"].get("FAKE_KICAD_DUMP"), tags)
                                           for R in (Ro, Rn) for k in R["kids"]}),
            "row": ident_diff(Ro["row"], Rn["row"], tags),
            "pipeline_json": ident_diff(Ro["pipe"], pipe_n, tags),
            "pipeline_log_inserted": inserted,
            "stages_json": ident_diff(Ro["stages"], Rn["stages"], tags),
            "wd_added": sorted(set(files_of(Rn["wd"]) or []) - set(files_of(Ro["wd"]) or [])),
            "wd_gone": sorted(set(files_of(Ro["wd"]) or []) - set(files_of(Rn["wd"]) or [])),
            "jd_added": sorted(set(files_of(Rn["jd"]) or []) - set(files_of(Ro["jd"]) or [])),
            "jd_gone": sorted(set(files_of(Ro["jd"]) or []) - set(files_of(Rn["jd"]) or [])),
            "error": [(Ro["row"] or {}).get("error"), (Rn["row"] or {}).get("error")]}
    return out


def case_kid_compare_selftest():
    """identity_83cada5's compare of the KiCad children (kid_env, ident_diff, tags made as there) on made-up children
    of an old and a new run root: a content difference under the same tags is reported, a root-only one is not"""
    nm = "st"
    ro, rn = os.path.join(TMP, "id_old_" + nm), os.path.join(TMP, "id_new_" + nm)
    tags = [(ro, "ROOT"), (rn, "ROOT"), (os.path.join(TMP, "id_old_%s_dump" % nm), "DUMP"),
            (os.path.join(TMP, "id_new_%s_dump" % nm), "DUMP")]

    def kid(root, dump=None, argv_file="bare.kicad_pcb", env=None):
        e = {"PATH": "C:\\x", "PCBR_X": "1", "FAKE_KICAD_DUMP": dump if dump is not None else root + "_dump"}
        e.update(env or {})
        return {"argv": ["kpy", os.path.join(root, "boards", "b", argv_file)], "env": e}

    def env_without(k, key):
        k["env"].pop(key)
        return k

    pairs = {
        "same": (kid(ro), kid(rn)),
        "root_only": (kid(ro, dump=ro + "_dump"), kid(rn, dump=rn + "_dump")),
        "dump_content": (kid(ro, dump=os.path.join(ro + "_dump", "a")), kid(rn, dump=os.path.join(rn + "_dump", "b"))),
        "argv_content": (kid(ro), kid(rn, argv_file="out.kicad_pcb")),
        "other_key": (kid(ro), kid(rn, env={"PCBR_X": "2"})),
        "key_case": (kid(ro), env_without(kid(rn, env={"Path": "C:\\x"}), "PATH")),
    }
    return {name: ident_diff(kid_env({"kids": [a]}), kid_env({"kids": [b]}), tags) for name, (a, b) in pairs.items()}


def case_signoff_failed_s_hard():
    """JUDGE_MERGED 2.7 (coordinator 18:05): t_signoff_failed_s leaves out the reference's steps (REF_STEPS) and the
    hard-tier judge's records (where "hard", told by where: its `drc` is the sign-off's own name too)"""
    def rec(step, where, failed):
        return {"step": step, "where": where, "ok": True, "tries": [{"try": 1}], "failed_s": failed}
    recs = [rec("apply", "S6", 2.0), rec("drc", "S6", 7.0), rec("ref_stats", "S6", 1.0), rec("ref_drc", "S6", 3.0),
            rec("side", "hard", 6.0), rec("drc", "hard", 5.0)]
    return {"t_signoff_failed_s": signoff.signoff_failed_s(recs)}


def case_m3_context():
    """coordinator 17:48 item 2 (RULES_GAPS 17:10: `M3` for signoff.power_signoff's own steps once the router opens that
    context): power_signoff runs inside kicad_step.context(judge_hard.KICAD_STEP_NAMES["m3"]), so its own steps
    (apply_nofill, zone_export) carry where "M3" and the judge's keep its own "hard"; the label comes from the judge's
    constant only: a judge_hard without KICAD_STEP_NAMES (no patch 05) stops power_signoff before any KiCad step.
    judge_hard, pcbr_io and kicad_step.run are stand-ins; the run is cut at the first zone_export"""
    import types

    class Stop(Exception):
        pass
    out = {}
    for variant in ("names", "no_names"):
        d = os.path.join(TMP, "m3ctx_" + variant)
        wd, od = os.path.join(d, "wd"), os.path.join(d, "out")
        os.makedirs(wd)
        planes = os.path.join(d, "planes.json")
        with open(planes, "w", encoding="utf-8") as f:
            json.dump({"balls": [], "arrays": [], "ours": {}, "human": {}}, f)
        calls = []
        jh = types.ModuleType("judge_hard")
        jh.K9 = os.path.join(d, "k9")
        jh.resolve_slug = lambda slug, k9=None: "35_fake-board"
        jh.stamp = lambda paths: []
        if variant == "names":
            jh.KICAD_STEP_NAMES = {"side": "side", "where": "hard", "m3": "M3"}

        def judge(out_pcb, slug, jdir, **kw):
            with K.context("hard"):
                K.run("side", ["kpy", "side"], [os.path.join(jdir, "side.json")])
            return {"drc": {"ours_by_type": {}, "human_by_type": {}}, "c2_detail": {"excess_by_type": {}}}
        jh.judge = judge

        def spy(step, argv, reports, watch=(), **kw):
            calls.append([step, K.current_where()])
            if step == "zone_export":
                raise Stop()
        saved = [(K, "run", K.run)] + [(pcbr_io, n, getattr(pcbr_io, n))
                                        for n in ("read_board", "read_routes", "routes_to_apply_json")]
        real_jh = sys.modules.get("judge_hard")
        sys.modules["judge_hard"] = jh
        K.run = spy
        pcbr_io.read_board = lambda p: {"nets": [], "zones": []}
        pcbr_io.read_routes = lambda p: {"tracks": [], "vias": []}
        pcbr_io.routes_to_apply_json = lambda r, b: {"tracks": [], "vias": []}
        raised = None
        try:
            signoff.power_signoff(wd, os.path.join(d, "planes.routes"), planes, od, slug="35_fake-board")
        except Stop:
            pass
        except Exception as e:  # noqa: BLE001
            raised = type(e).__name__
        finally:
            for m, n, v in saved:
                setattr(m, n, v)
            if real_jh is None:
                sys.modules.pop("judge_hard", None)
            else:
                sys.modules["judge_hard"] = real_jh
        out[variant] = {"calls": calls, "raised": raised, "where_after": K.current_where()}
    return out


def case_m3_zone_export():
    calls = []
    real_run = K.run

    class Stop(Exception):
        pass

    def spy(step, argv, reports, watch=(), **kw):
        calls.append((step, list(argv), list(reports), list(watch), dict(kw)))
        raise Stop()
    K.run = spy
    d = os.path.join(TMP, "m3")
    os.makedirs(d)
    out = os.path.join(d, "zc.json")
    try:
        signoff.zoneconn(os.path.join(d, "b.kicad_pcb"), {"zone_nets": []}, out)
    except Stop:
        pass
    finally:
        K.run = real_run
    if len(calls) != 1:
        return {"calls": len(calls)}
    step, argv, reps, watch, kw = calls[0]
    so = os.path.abspath(signoff.__file__)
    na = lambda s: ("KPY" if s == sys.executable else "SIGNOFF" if s == so else  # noqa: E731
                    s.replace(os.path.join(d, "b.kicad_pcb"), "B").replace(out, "OUT").replace("\\", "/"))
    return {"step": step, "argv": [na(x) for x in argv], "reports": [na(x) for x in reps], "watch": [na(x) for x in watch],
            "timeout": kw.get("timeout"), "other": sorted(k for k in kw if k != "timeout")}


def case_sources():
    import re
    ps = open(P.__file__, encoding="utf-8").read()
    ss = open(signoff.__file__, encoding="utf-8").read()
    i = ps.find("sig6 = _sig(")
    sig6 = ps[i:ps.find("\n", ps.find("human_trim.routes", i))]
    names = ("apply_tries", "apply_rcs", "apply_attempts", "_kpy_apply", "APPLY_TRIES", "_apply_retried", "_note_apply",
             "_note_kicad", "kicad_fail\"")
    with_where = 0
    for m in re.finditer(r"signoff\.signoff\(", ps):
        j, depth = m.end(), 1
        while depth and j < len(ps):
            depth += {"(": 1, ")": -1}.get(ps[j], 0)
            j += 1
        with_where += "where=" in ps[m.end():j]
    steps = re.findall(r'kicad_step\.run\("(\w+)"', ss)
    return {"sig6_has_kicad_step": i >= 0 and '"kicad_step.py"' in sig6,
            "signoff_calls_with_where": with_where if ps.count("signoff.signoff(") == 3 else -1,
            "no_apply_names": not any(n in ps or n in ss for n in names),
            "signoff_kicad_steps": steps, "no_kpy": "_kpy(" not in ss and "_kpy_run(" not in ss,
            "retry_comments_point_at_v2": "v2 3.4" in ps and "v2 3.4" in ss
            and "The sign-off apply (signoff.APPLY_TRIES" not in ps and "retried on rc < 0" not in ss,
            "lockwait_lines_unchanged": "if time.time() - t0 - waited() > timeout:" in ps
            and 'row["time_s"] = round(wall - row["lock_wait_s"], 2)' in ps}


CASES = [("signoff_pass", case_signoff_pass), ("signoff_apply_segv_hook", case_signoff_apply_segv_hook),
         ("signoff_plan_exit_1", case_signoff_plan_exit_1), ("signoff_plan_signal_3", case_signoff_plan_signal_3),
         ("signoff_where", case_signoff_where), ("signoff_later_failure", case_signoff_later_failure),
         ("m3_zone_export", case_m3_zone_export),
         ("board_pass", case_board_pass), ("board_s6_fail", case_board_s6_fail), ("board_repair_fail", case_board_repair_fail),
         ("board_repair_retried", case_board_repair_retried), ("board_repair_other_exception", case_board_repair_other_exception),
         ("board_s0_fail", case_board_s0_fail), ("board_s3_fail", case_board_s3_fail),
         ("signoff_env_selftest", case_signoff_env_selftest), ("signoff_failed_s_hard", case_signoff_failed_s_hard), ("m3_context", case_m3_context), ("board_env_refused", case_board_env_refused),
         ("bench_stop", case_bench_stop), ("main_stop", case_main_stop), ("batch_run_stop", case_batch_run_stop), ("bench_run_stop", case_bench_run_stop), ("s0_pass1_wait", case_s0_pass1_wait), ("s0_plan_hook", case_s0_plan_hook), ("s0_fill_wait", case_s0_fill_wait),
         ("board_s0_failed_in_row", case_board_s0_failed_in_row), ("sources", case_sources),
         ("s0_jobdir_restore", case_s0_jobdir_restore), ("s0_jobdir_check_fails", case_s0_jobdir_check_fails),
         ("s0_jobdir_no_failure", case_s0_jobdir_no_failure), ("s0_user_config", case_s0_user_config), ("bench_dead_rows", case_bench_dead_rows),
         ("identity_83cada5", case_identity_83cada5), ("kid_compare_selftest", case_kid_compare_selftest),
         ("s0_call_id", case_s0_call_id)]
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
        json.dump(OBS, f, indent=1, default=repr)
UCC1 = user_kicad_common()
print("user kicad_common.json after: %s%s" % (UCC1, "" if UCC1 == UCC0 else " CHANGED (RULES_GAPS 11-18 09:44 (e))"))
if UCC1 != UCC0:
    FAIL.append("user_kicad_common_json")
print("temp files (small, left in place): %s" % TMP)
print("FAILED: %s" % FAIL if FAIL else "all ok")
sys.exit(1 if FAIL else 0)
