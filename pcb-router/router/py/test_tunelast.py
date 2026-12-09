"""TUNELAST fixtures (PCBR_S5T=1, off by default; py\\s5_tune.py, py\\c4spec.py; design\\NEXT_RUNGS_PAIRS_TUNE_FABLE.md §3.0, §4
and the director's rulings 11-18 14:3x / 14:4x; build log design\\TUNELAST_BUILD_LOG.md). Pure Python: no KiCad, no box;
pcbr is faked (subprocess.run and the stage runner replaced), signoff.signoff too.

  venv python -I test_tunelast.py [py dir] [--old <pipeline.py at 5770828>] [--k9 <judge pack root>] [--tmp <dir>]
                                  [--quick] [--out <summary.json>]

Look tag 2 (looktag2_1120 = look tag c901d20 + pairfirst 68fe02d): --base c901d20 --old <c901d20's pipeline.py> --src
<783b8df's pipeline.py moved onto c901d20>. The fakes follow router 1b94070 as test_ladder's at c901d20: fake_signoff
takes signoff.signoff's parameters (where=) and returns c2_drc_clean_pipeline / all4_pipeline; the fakes' fixed mtime
is 4.1e9 (S0's reports read as written by the attempt: no rerun, no 10 s wait); call_ids are named CID1, CID2, ...

1. Off identity, static (--old; default: `git show 5770828:py/pipeline.py`): run_board of the hardtier head and of this
   file with PCBR_S5T unset (and "0", "true", "", "2"), on the stored S0 outputs (HT-35, PWM-36, PW-679's array boards and
   every 25th other): the same subprocess calls (argv, timeouts, env), stages.json, pipeline.json, row.json, the same
   files; s5_tune is never imported. Also with PCBR_TIER_HARD=1 on HT-35 (the hard tier, switch unset).
2. c4spec: the pack equals a fresh build; membership = the judge's hard.kicad_dru section 2 (names and conditions, the
   windows aside); every spec value inside the judged one; section 0 = the own rule file; refusals (K9, constraints);
   the leak test (all boards; --quick: five).
3. The stage's parts: the groups file (own mode, fromTo terms, missing nets, NETP), the glue (OPEN / STAT / LOPEN
   copied, M -> F), the keep rule (new check item -> not kept; inherited item on the base line -> kept; reindexed item
   -> kept; lost connection -> not kept; vias changed, no change, tuner rc 3, tuner killed -> not kept), env stripping,
   the trigger (no key, not hard, no spec file, no length group, refused key), the path guard (RA (c)).
4. run_board end to end with the switch on (fake pcbr tune / check): kept file signed, opt_s5pre.routes = S5's file,
   seconds in the board time, |s5t tokens, resume (no second tune), resume across the switch (S5 runs again), no key,
   not hard, no length group, a refused key ends the board, and nothing under a constraints folder is opened.
5. Source: pipeline.py = 5770828 plus exactly the helper, the block, the two signature tokens and the docstring; s5_tune
   imports no tune_prep / groups_first; no rs\\ file and no judge / bench / sign-off file changed (git)."""
import ast
import builtins
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import tempfile
import time

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]


def _opt(name):
    if name in sys.argv:
        v = sys.argv[sys.argv.index(name) + 1]
        if v in ARGS:
            ARGS.remove(v)
        return v
    return None


OLD = _opt("--old")
K9 = _opt("--k9") or r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
PACK = _opt("--pack") or r"C:\Users\notin\pcb-route-data\c4spec\hardtier_k9"
TMPBASE = _opt("--tmp")
OUT = _opt("--out")
QUICK = "--quick" in sys.argv
PY = ARGS[0] if ARGS else os.path.dirname(os.path.abspath(__file__))
GIT = r"D:\Codex-Managed\03_Runtimes\PortableGit\cmd\git.exe"
BASE = _opt("--base") or "5770828"   # branch pairfirst: --base a1454a9 --old <its pipeline.py> (TUNELAST Q7, 16:3x)
if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_tunelast", TMPBASE)
TMP = tempfile.mkdtemp(prefix="tl_", dir=TMPBASE)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")   # never the PC's shared lock
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"
sys.path.insert(0, PY)
import pipeline as P  # noqa: E402
import signoff as SG  # noqa: E402
import kicad_step  # noqa: E402

kicad_step.USER_CFG_WIN = False   # as in the router's own tests (test_pass1_retry, test_signoff_kicad): the check of the user's own KiCad config (JUDGE_MERGED 3.4) is off in the tests; never the user's own
if not os.path.isdir(P.HARNESS):
    sys.path.append(os.path.join(P.plat.WIN_ROOT, "harness"))

SW, KEY, TH = "PCBR_S5T", "PCBR_C4SPEC_DIR", "PCBR_TIER_HARD"
DATA = r"C:\Users\notin\pcb-route-data\runs"
FAIL = []
T0 = time.time()
summary = {}


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
    return cond


def git(*a):
    if not os.path.exists(GIT):
        return None
    p = subprocess.run([GIT, "-C", PY] + list(a), capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.stdout if p.returncode == 0 else None


if not OLD:
    src = git("show", "%s:py/pipeline.py" % BASE)
    if src:
        OLD = os.path.join(TMP, "pipeline_old.py")
        with open(OLD, "w", encoding="utf-8", newline="") as f:
            f.write(src)
old = None
if OLD:
    import importlib.util
    spec_ = importlib.util.spec_from_file_location("pipeline_old", OLD)
    old = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(old)
    old.HERE, old.INGEST, old.HARNESS = P.HERE, P.INGEST, P.HARNESS


# ---------------------------------------------------------------- fakes (as test_hardtier.py 5 / 6)
PCBR_FAKE = os.path.join(TMP, "pcbr_fake")
ORIG = os.path.join(TMP, "orig.kicad_pcb")
with open(ORIG, "w") as f:
    f.write("(kicad_pcb)")


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def step(cmd):
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    if len(cmd) > 2 and str(cmd[1]) == "tune":
        return "pcbr tune " + str(cmd[2])
    return "pcbr " + str(cmd[1])


FIXED_MT = 4.1e9   # 2099: the fakes' outputs' mtime, as test_pass1_retry / test_signoff_kicad (router 1b94070)


def _fix(path):
    # one fixed mtime: stage signatures (_sig: size, whole-second mtime) repeat; after every attempt's start, so 1b94070's
    # S0 / S0j step records read a report as written by its attempt (look tag 2, as test_ladder at c901d20; before, 1.7e9:
    # every S0 step read "no_report" and ran 3 times with RETRY_WAIT_S = 10 s waits)
    os.utime(path, (FIXED_MT, FIXED_MT))


def _write(path, text):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    _fix(path)


def board_nets(path):
    out = {}
    import pcbr_io
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            if line.startswith("NET "):
                t = line.split()
                out[pcbr_io.dec(t[2])] = int(t[1])
    return out


MEANDER = [((0, 0), (2000000, 0)), ((2000000, 0), (2000000, 1000000)), ((2000000, 1000000), (4000000, 1000000)),
           ((4000000, 1000000), (4000000, 0)), ((4000000, 0), (10000000, 0))]


class Fake:
    """subprocess.run stand-in (test_hardtier.py's, plus `pcbr tune tune` and `pcbr check`). S0 copies the sample's stored
    board.pcbr; `pcbr detail` writes STAT + two time OPENs; `pcbr opt` writes STAT + one OPEN, and with `members` given,
    one straight track per member net and an LOPEN; `pcbr tune tune` replaces the first track by a meander (flag M) and
    writes no OPEN / STAT / LOPEN, as tune.rs does; `pcbr check` writes no VIOL."""

    def __init__(self, sample, members=None):
        self.sample, self.members, self.calls = sample, members or [], []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        s = step(cmd)
        self.calls.append((list(cmd), dict(kw)))
        if s == "strip":
            os.makedirs(cmd[4], exist_ok=True)
            _write(os.path.join(cmd[4], "input.kicad_pcb"), "(kicad_pcb)")
        elif s in ("one", "ref"):
            d = cmd[4]
            os.makedirs(d, exist_ok=True)
            shutil.copyfile(self.sample, os.path.join(d, "board.pcbr"))
            _fix(os.path.join(d, "board.pcbr"))
            if s == "one":
                _write(os.path.join(d, "bare.kicad_pcb"), "(kicad_pcb)")
                _write(os.path.join(d, "s0_stats.json"), json.dumps({"pads": 1}))
            else:
                _write(os.path.join(d, "human.routes"), "PCBR-ROUTES 1\n")
                _write(os.path.join(d, "human_stats.json"), json.dumps({"vias": 1}))
        elif s == "pcbr detail":
            tl = float(cmd[cmd.index("--time-limit") + 1])
            _write(cmd[3], "PCBR-ROUTES 1\nSTAT seconds_work %.3f\nSTAT open_connections 2\nOPEN 1 time\nOPEN 2 time\n" % (0.9 * tl))
        elif s == "pcbr opt":
            tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
            body = "".join("T %d 0 0 100000 - 0 %d 10000000 %d\n" % (n, 2000000 * i, 2000000 * i) for i, n in enumerate(self.members))
            seed = (kw.get("env") or {}).get("PCBR_SEED0")   # another arm env: another S5 file
            _write(cmd[4], "PCBR-ROUTES 1\nSOURCE 00000000000000ab\nSTAGE opt\n%s%sOPEN 1 open\nSTAT seconds_work %.3f\n%sEND\n" % (
                body, "LOPEN 1 0,0,5,5\n" if self.members else "", 0.9 * tl, ("STAT seed %s\n" % seed) if (seed and self.members) else ""))
        elif s == "pcbr tune tune":
            lines = open(cmd[4], encoding="ascii").read().split("\n")
            ts = [l for l in lines if l.startswith("T ")]
            out = ["PCBR-ROUTES 1", "SOURCE 00000000000000ab", "STAGE tune"] + ts[1:]
            if ts:
                n = int(ts[0].split()[1])
                out += ["T %d 0 0 100000 M %d %d %d %d" % (n, a[0], a[1], b[0], b[1]) for a, b in MEANDER]
            _write(cmd[6], "\n".join(out + ["END", ""]))
            _write(cmd[cmd.index("--report") + 1], "TUNE %d n status=tuned before=10000000 after=12000000 bumps=1 segments=1\n" % (
                int(ts[0].split()[1]) if ts else 0))
        elif s == "pcbr check":
            _write(cmd[cmd.index("--report") + 1], "RESULT stage=check violations=0\n")
        else:
            raise RuntimeError("unexpected subprocess %r" % (cmd,))
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


SIGN = {"n": 0, "unc": 499, "seen": []}


def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    """signoff.signoff's parameters as at router 1b94070 (where=, no ref_cache / ref_from; checked in 4) and its own
    verdict names (X15.2: c2_drc_clean_pipeline, all4_pipeline, which repair_loop reads), as test_ladder at c901d20"""
    k = SIGN["n"]
    SIGN["n"] += 1
    rp = routes_path or os.path.join(wd, "opt.routes")
    SIGN["seen"].append((os.path.basename(rp), open(rp, encoding="ascii").read() if os.path.exists(rp) else None))
    unc = max(0, SIGN["unc"] - 5 * k)
    return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": unc, "c1_complete": unc == 0,
            "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": unc == 0,
            "drc_route_errors": 0, "wl_exact_mm": 100.0 + k, "vias": 3, "time_s": round((time_s or 0.0) + 1.0, 2),
            "signed": os.path.basename(rp)}


def run(mod, name, sample, env=None, members=None, wd=None, board_id="b", keep_env=False, unc=499, **rb_kw):
    root = os.path.join(TMP, name)
    wd = wd or os.path.join(root, "boards", "b")
    fake = Fake(sample, members)
    saved_env = dict(os.environ)
    real = (subprocess.run, mod.kicad_lock, SG.signoff)
    for k in (SW, KEY, TH):
        os.environ.pop(k, None)
    os.environ.update(env or {})
    subprocess.run, mod.kicad_lock, SG.signoff = fake, _nolock, fake_signoff
    SIGN.update(n=0, unc=unc, seen=[])
    err, row = None, None
    try:
        row = mod.run_board(ORIG, wd, board_id=board_id, pcbr=PCBR_FAKE, threads=4, ingest=P.INGEST, **rb_kw)
    except Exception as e:  # noqa: BLE001
        import traceback
        err = repr(e) + traceback.format_exc()[-600:]
    finally:
        subprocess.run, mod.kicad_lock, SG.signoff = real
        os.environ.clear()
        os.environ.update(saved_env)
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    ls = lambda d: sorted(os.listdir(d)) if os.path.isdir(d) else None  # noqa: E731
    jd = os.path.join(os.path.dirname(os.path.dirname(wd)), "judge", os.path.basename(wd))
    return {"row": row, "err": err, "stages": rd("stages.json"), "pipe": rd("pipeline.json"), "rowfile": rd("row.json"),
            "calls": fake.calls, "root": root, "wd": wd, "jd": jd, "ls_wd": ls(wd), "ls_jd": ls(jd), "signed": list(SIGN["seen"])}


CID_KEYS = ("call_id", "PCBR_KICAD_STEP_CHILD")
_HEX32 = re.compile(r"[0-9a-f]{32}")


def cid_tags(R):
    """Router 1b94070: every S0 / S0j KiCad step has a fresh call_id (kicad_step.new_call_id, a uuid4: 32 hex digits) on
    its record and, as PCBR_KICAD_STEP_CHILD, in its program's env. A run's ids are named CID1, CID2, ... in order of
    first appearance (the calls' env, then stages.json, pipeline.json, row.json, the row), as test_ladder at c901d20."""
    seen = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in CID_KEYS and isinstance(v, str) and _HEX32.fullmatch(v):
                    if v not in seen:
                        seen.append(v)
                else:
                    walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    walk([kw.get("env") or {} for _, kw in R["calls"]])
    for k in ("stages", "pipe", "rowfile", "row"):
        walk(R.get(k))
    return [(v, "CID%d" % (i + 1)) for i, v in enumerate(seen)]


def norm(x, tags):
    if isinstance(x, dict):
        return {k: (("|" + v.split("|", 1)[1]) if "|" in v else "") if (k == "sig" and isinstance(v, str)) else norm(v, tags)
                for k, v in x.items() if not (k in ("s", "t", "seconds") or k.endswith("_s"))}
    if isinstance(x, (list, tuple)):
        return [norm(v, tags) for v in x]
    if isinstance(x, str):
        for a, b in tags:
            x = x.replace(a, b)
    return x


def first_diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return "%s/%s: only in %s" % (path, k, "b" if k not in a else "a")
            d = first_diff(a[k], b[k], "%s/%s" % (path, k))
            if d:
                return d
        return None
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_diff(x, y, "%s[%d]" % (path, i))
            if d:
                return d
        return None if len(a) == len(b) else "%s: lengths %d / %d" % (path, len(a), len(b))
    return None if a == b else "%s: %r / %r" % (path, a, b)


RECORDS_FILE = "kicad_records.jsonl"


def records_view(path, root):
    """Router 1b94070's <wd>\\kicad_records.jsonl (kicad_step's records file: a line per attempt start / end and per step
    record, the same S0 / S0j steps the row's kicad_steps carry) as compared: every line as JSON, its call_ids named CID1,
    CID2, ... in order of first appearance in the file, the run's root named ROOT, wall times out (norm). Look tag 2."""
    lines = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    seen = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in CID_KEYS and isinstance(v, str) and _HEX32.fullmatch(v):
                    if v not in seen:
                        seen.append(v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(lines)
    tags = [(root, "ROOT")] + [(v, "CID%d" % (i + 1)) for i, v in enumerate(seen)]
    return json.dumps(norm(lines, tags), sort_keys=True).encode("utf-8")


def file_bytes(wd):
    out = {}
    root = os.path.dirname(os.path.dirname(os.path.abspath(wd)))
    for dp, _, fs in os.walk(wd):
        for f in fs:
            if f in ("stages.json", "pipeline.json", "row.json", "row_base.json", "lock_wait.json"):
                continue   # compared as JSON (timings aside)
            fp = os.path.join(dp, f)
            out[os.path.relpath(fp, wd)] = records_view(fp, root) if f == RECORDS_FILE else open(fp, "rb").read()
    return out


def diffs(Ra, Rb, drop_env=()):
    tags = [(Ra["root"], "ROOT"), (Rb["root"], "ROOT")]
    tags += cid_tags(Ra) + cid_tags(Rb)   # router 1b94070's call_ids, named per run (uuid4s: no clash between runs)
    out = []
    ca = norm([[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in Ra["calls"]], tags)
    cb = norm([[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in Rb["calls"]], tags)
    if ca != cb:
        out.append("calls %s" % first_diff(ca, cb))
    ea = norm([{k: v for k, v in (kw.get("env") or {}).items() if k not in drop_env} for _, kw in Ra["calls"]], tags)
    eb = norm([{k: v for k, v in (kw.get("env") or {}).items() if k not in drop_env} for _, kw in Rb["calls"]], tags)
    if ea != eb:
        out.append("env")
    for k in ("err", "stages", "pipe", "rowfile", "row", "ls_wd", "ls_jd"):
        a_, b_ = json.loads(json.dumps(norm(Ra[k], tags))), json.loads(json.dumps(norm(Rb[k], tags)))
        if json.dumps(a_, sort_keys=True) != json.dumps(b_, sort_keys=True):
            out.append("%s %s" % (k, first_diff(a_, b_)))
    for k in ("t_det_s", "t_repair_det_s"):
        if (Ra["rowfile"] or {}).get(k) != (Rb["rowfile"] or {}).get(k):
            out.append("row." + k)
    fa, fb = file_bytes(Ra["wd"]), file_bytes(Rb["wd"])
    if fa != fb:
        out.append("work-dir bytes %s" % sorted(k for k in set(fa) | set(fb) if fa.get(k) != fb.get(k))[:4])
    # the stage signatures in full (hash part included: same inputs, same fixed mtimes)
    sa = {k: v.get("sig") for k, v in (Ra["stages"] or {}).items()}
    sb = {k: v.get("sig") for k, v in (Rb["stages"] or {}).items()}
    if sa != sb:
        out.append("sigs %s" % first_diff(sa, sb))
    return out


def drop(*Rs):
    for R in Rs:
        testkeep.rmtree(R["root"], ignore_errors=True)


calls_of = lambda R, verb: [(c, kw) for c, kw in R["calls"] if step(c) == verb]  # noqa: E731

SETS = {
    "HT35": os.path.join(DATA, "ht35_s0_e8afcb3", "boards", "*", "board.pcbr"),
    "PWM36": os.path.join(DATA, "t2r_full_boards_pull_1116", "x", "pwm36_9c73490_T2R_off", "boards", "*", "board.pcbr"),
    "PW679": os.path.join(DATA, "t2r_full_boards_pull_1116", "x", "pw679_9c73490_T2R_off", "boards", "*", "board.pcbr"),
}
samples = [{"set": s, "id": os.path.basename(os.path.dirname(p)), "path": p} for s, pat in SETS.items() for p in sorted(glob.glob(pat))]
for r in samples:
    r["pads"], r["layers"] = P._count_pads(r["path"])
    r["arrays"] = P._array_regions(r["path"])


def pick(set_name, ids=None):
    rs = [r for r in samples if r["set"] == set_name]
    if ids is not None:
        rs = [r for r in rs if any(r["id"].startswith(i) for i in ids)]
    return rs


# ---------------------------------------------------------------- 1. off identity
if old is not None and samples:
    pw_arr = [r for r in pick("PW679") if r["arrays"] or r["pads"] > 1656]
    pw_rest = [r for r in pick("PW679") if not (r["arrays"] or r["pads"] > 1656)]
    sel = pick("HT35") + pick("PWM36") + pw_arr + pw_rest[::25]
    if QUICK:
        sel = pick("HT35", ids=("H24", "H37", "H40")) + pick("PWM36")[:2] + pw_arr[:2] + pw_rest[:2]
    print("     1. run_board %s vs this file on %d boards (HT35 %d, PWM36 %d, PW679 %d)" % (
        BASE, len(sel), sum(r["set"] == "HT35" for r in sel), sum(r["set"] == "PWM36" for r in sel),
        sum(r["set"] == "PW679" for r in sel)), flush=True)
    bad1, bad1b, bad1c, n1c = [], [], [], 0
    for i, r in enumerate(sel):
        Ro = run(old, "o%03d" % i, r["path"])
        Rn = run(P, "n%03d" % i, r["path"])
        d = diffs(Ro, Rn)
        if d or Ro["err"]:
            bad1.append((r["set"], r["id"], d, Ro["err"]))
        if i % 3 == 0:
            for v in ("0", "true", "", "2"):
                Rv = run(P, "v%03d" % i, r["path"], env={SW: v})
                d = diffs(Ro, Rv, drop_env=(SW,))
                if d:
                    bad1b.append((r["set"], r["id"], v, d))
                drop(Rv)
        if r["set"] == "HT35" and (i % 2 == 0 or QUICK):   # the hard tier with the switch unset
            Rh0 = run(old, "ho%03d" % i, r["path"], env={TH: "1"})
            Rh1 = run(P, "hn%03d" % i, r["path"], env={TH: "1", KEY: PACK})
            d = diffs(Rh0, Rh1, drop_env=(KEY,))
            if d or Rh0["err"]:
                bad1c.append((r["id"], d, Rh0["err"]))
            n1c += 1
            drop(Rh0, Rh1)
        drop(Ro, Rn)
        if (i + 1) % 20 == 0:
            print("     ... %d boards, %.0f s" % (i + 1, time.time() - T0), flush=True)
    check("1. off (unset): run_board of %s = this file on %d boards (calls, env, stages + signatures, pipeline.json, "
          "row.json, work-dir bytes)" % (BASE, len(sel)), not bad1)
    if bad1:
        print("     ", bad1[:3])
    check("1. off ('0', 'true', '', '2'): the same, env aside (%d boards x 4)" % len(range(0, len(sel), 3)), not bad1b)
    if bad1b:
        print("     ", bad1b[:3])
    check("1. off with PCBR_TIER_HARD=1 (and the key set) on %d HT boards: = %s" % (n1c, BASE), not bad1c)
    if bad1c:
        print("     ", bad1c[:3])
    check("1. s5_tune never imported with the switch off", "s5_tune" not in sys.modules)
    summary["off_identity"] = {"boards": len(sel), "bad": len(bad1), "bad_values": len(bad1b), "hard_boards": n1c, "bad_hard": len(bad1c)}
else:
    check("1. off identity: the base pipeline.py (%s) and the stored boards are available" % BASE, False)

import s5_tune as S  # noqa: E402
import c4spec as C  # noqa: E402

# ---------------------------------------------------------------- 2. c4spec
import re  # noqa: E402
CONS_RE = re.compile(r"\(constraint (\w+)((?: \((?:min|opt|max) [-\d.]+mm\))*)((?: \(\w+\))*)\)")
COND_RE = re.compile(r'\(condition "((?:[^"\\]|\\.)*)"\)')


def rule_texts(text):
    """every top-level (rule ...) of a .kicad_dru, by balanced parentheses (quoted strings and # comment lines aside)"""
    text = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    out, i, n = [], 0, len(text)
    while True:
        i = text.find("(rule ", i)
        if i < 0:
            return out
        depth, j, q = 0, i, False
        while j < n:
            ch = text[j]
            if q:
                if ch == "\\":
                    j += 1
                elif ch == '"':
                    q = False
            elif ch == '"':
                q = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append(text[i:j + 1])
        i = j + 1


def rules_of(text):
    out = {}
    for r in rule_texts(text):
        name = re.match(r'\(rule\s+"((?:[^"\\]|\\.)*)"', r)
        if not name:
            continue
        cm = COND_RE.search(r)
        cons = {}
        for c in CONS_RE.finditer(r):
            cons[c.group(1)] = dict((k, float(v)) for k, v in re.findall(r"\((min|opt|max) ([-\d.]+)mm\)", c.group(2)))
        out[name.group(1)] = (cm.group(1) if cm else None, cons)
    return out


if os.path.isdir(K9):
    slugs = C.slugs_of(K9)
    fresh_dir = os.path.join(TMP, "c4fresh")
    C.build(K9, fresh_dir, quiet=True)
    same_pack = os.path.isdir(PACK) and all(open(os.path.join(PACK, s, n), "rb").read() == open(os.path.join(fresh_dir, s, n), "rb").read()
                                            for s in slugs for n in C.OUTPUTS)
    check("2. the spec pack %s equals a fresh build (%d boards, both files)" % (PACK, len(slugs)), same_pack)
    _, badv = C.verify(PACK) if os.path.isdir(PACK) else (None, ["missing"])
    check("2. the pack's manifest sha256 match its files", not badv)
    bad_m, bad_v, bad_0, n_rules = [], [], [], 0
    for s in slugs:
        hard = rules_of(open(os.path.join(K9, s, "constraints", "hard.kicad_dru"), encoding="utf-8").read())
        spec_text = open(os.path.join(fresh_dir, s, "spec.kicad_dru"), encoding="utf-8").read()
        sp = rules_of(spec_text)
        rep = json.load(open(os.path.join(K9, s, "constraints", "report.json"), encoding="utf-8"))
        windows = {"HT_" + g["id"] for g in rep.get("len_rules") or []}
        own_names = set(rules_of(open(C.own_rules_file(os.path.join(K9, s)), encoding="utf-8").read())) if C.own_rules_file(os.path.join(K9, s)) else set()
        h_ht = {k: v for k, v in hard.items() if k.startswith("HT_") and k not in windows}
        s_ht = {k: v for k, v in sp.items() if k.startswith("HT_")}
        n_rules += len(s_ht)
        if set(h_ht) != set(s_ht) or any(h_ht[k][0] != s_ht[k][0] for k in s_ht):
            bad_m.append(s)
        for k, (cond, cons) in s_ht.items():
            for typ, vals in cons.items():
                hv = h_ht.get(k, ("", {}))[1].get(typ, {})
                if typ in ("skew", "diff_pair_uncoupled") and not vals.get("max", 0) <= hv.get("max", -1) + 1e-9:
                    bad_v.append((s, k, typ, vals, hv))
                if typ == "diff_pair_gap" and not (hv.get("min", 9) <= vals.get("min", -9) + 1e-9 and vals.get("max", 9) <= hv.get("max", -9) + 1e-9):
                    bad_v.append((s, k, typ, vals, hv))
        own = C.own_rules_file(os.path.join(K9, s))
        if own:
            body = "\n".join(l for l in open(own, encoding="utf-8").read().splitlines() if not l.strip().startswith("(version"))
            if body not in spec_text or set(sp) - set(s_ht) != own_names:
                bad_0.append(s)
        elif set(sp) - set(s_ht):
            bad_0.append(s)
    check("2. membership: the spec rules are the judge's HT_ rules (windows aside) with the same names and conditions, "
          "%d boards, %d rules" % (len(slugs), n_rules), not bad_m)
    if bad_m:
        print("     ", bad_m[:5])
    check("2. every spec value inside the judged one (skew and uncoupled max <=, gap window inside)", not bad_v)
    if bad_v:
        print("     ", bad_v[:3])
    check("2. section 0 = the board's own rule file verbatim (and nothing else besides HT_ rules)", not bad_0)
    g24 = json.load(open(os.path.join(fresh_dir, "24_tinyfpga-ex", "spec_groups.json"), encoding="utf-8"))
    dp0 = [g for g in g24["pair_groups"] if g["id"] == "dp00_usb2"]
    check("2. H24 dp00_usb2: spec window 0.09-0.11 and the default U (5 mm, with its source)", bool(dp0) and dp0[0]["gap_min_mm"] == 0.09
          and dp0[0]["gap_max_mm"] == 0.11 and dp0[0]["uncoupled_max_mm"] == 5.0 and "vme-wren" in g24["uncoupled_max_source"])
    refusals = []
    for target in (os.path.join(K9, "spec_out"), os.path.join(TMP, "constraints", "spec")):
        try:
            C.build(K9, target, only={"24_tinyfpga-ex"}, quiet=True)
            refusals.append(False)
        except C.Refused:
            refusals.append(not os.path.exists(target))
    check("2. RA (b): build refuses the K9 root and a constraints folder, and writes nothing there", refusals == [True, True])
    leak_slugs = None if not QUICK else {"01_cern-vme-wren", "20_ulx4m-ld-ecp5-ddr3-module", "24_tinyfpga-ex", "37_thunderscope-rev-5-3", "40_antmicro-jetson-orin-baseboard"}
    k9_before = {p: os.path.getmtime(p) for s in slugs for p in glob.glob(os.path.join(K9, s, "constraints", "*.json")) + glob.glob(os.path.join(K9, s, "constraints", "*.kicad_dru"))}
    ok_leak, leak_summary = C.leak(K9, os.path.join(TMP, "leak"), only=leak_slugs, quiet=True)
    summary["leak"] = leak_summary
    check("2. leak test (RA, RA (a)): %s" % json.dumps(leak_summary), ok_leak)
    k9_after = {p: os.path.getmtime(p) for p in k9_before}
    check("2. the judge pack's constraint files untouched by build and leak (%d files)" % len(k9_before), k9_before == k9_after)
else:
    check("2. the judge pack %s exists" % K9, False)


# ---------------------------------------------------------------- 3. the stage's parts
UB = os.path.join(TMP, "unit")
os.makedirs(UB, exist_ok=True)
BOARD_TXT = ("PCBR 1\nBOARD unit\nLAYER 0 0 F.Cu signal S\nLAYER 1 31 B.Cu signal S\nSPAN 0 0 1 through\nNET 0 % 0 0 X\n"
             "NET 1 RAM_DQ0 0 -1 S\nNET 2 RAM_DQ1 0 -1 S\nNET 3 RAM_CK+ 0 -1 S\nNET 7 OTHER 0 -1 S\n"
             "PAD 0 0 1 1 0 0 smd 0\nPAD 1 0 2 1 10000000 0 smd 0\nPAD 2 0 3 2 0 2000000 smd 0\nPAD 3 0 4 2 10000000 2000000 smd 0\n"
             "PAD 4 0 5 3 0 4000000 smd 0\nPAD 5 0 6 3 10000000 4000000 smd 0\nPAD 6 0 7 3 13000000 4000000 smd 0\nEND\n")
SPEC = {"length_groups": [{"rule": "HT_g0", "id": "g0", "kind": "lane", "nets": ["RAM_DQ0", "RAM_DQ1", "RAM_CK+", "MISSING"],
                           "fromto": {"RAM_CK+": ["U1", "U2"]}, "tol_mm": 2.5}]}
OPT_TXT = ("PCBR-ROUTES 1\nSOURCE 00000000000000ab\nSTAGE opt\n"
           "T 1 0 0 100000 - 0 0 10000000 0\n"
           "T 2 0 0 100000 - 0 2000000 10000000 2000000\n"
           "T 3 0 0 100000 F 0 4000000 10000000 4000000\n"
           "V 1 0 10000000 0 400000 200000 -\n"
           "LOPEN 1 0,0,5,5\nOPEN 7 time\nSTAT wl_nm 30000000\nSTAT vias 1\nEND\n")


def unit_dirs(name, spec=SPEC, under=None):
    base = os.path.join(UB, under, name) if under else os.path.join(UB, name)
    wd = os.path.join(base, "wd")
    os.makedirs(wd, exist_ok=True)
    _write(os.path.join(wd, "board.pcbr"), BOARD_TXT)
    _write(os.path.join(wd, "opt.routes"), OPT_TXT)
    key = os.path.join(base, "pack")
    os.makedirs(os.path.join(key, "99_unit"), exist_ok=True)
    with open(os.path.join(key, "99_unit", "spec_groups.json"), "w", encoding="utf-8") as f:
        json.dump(spec, f)
    return wd, key


def fake_runner(scn, calls):
    """the stage's runner: `pcbr tune tune` and `pcbr check` per scenario"""
    def r(cmd, timeout, env):
        calls.append((list(cmd), timeout, dict(env)))
        verb = step(cmd)
        if verb == "pcbr tune tune":
            if scn.get("leak"):   # the pipeline's own leak guard, as _run_router raises it
                import ingest
                raise ingest.LeakError("argv names a judge file or directory: x")
            if scn.get("tune_rc") is not None:
                return scn["tune_rc"], "", "tune: bad input", 0.1
            if scn.get("timeout"):
                return -9, "", "timeout", timeout
            if scn.get("badreport"):   # a malformed TUNE line: the parser raises (丙-9)
                _write(cmd[6], "PCBR-ROUTES 1\nEND\n")
                _write(cmd[cmd.index("--report") + 1], "TUNE x RAM_DQ0 status=tuned before=1 after=2\n")
                return 0, "RESULT stage=tune\n", "", 0.5
            lines = open(cmd[4], encoding="ascii").read().split("\n")
            ts = [l for l in lines if l.startswith("T ")]
            vs = [l for l in lines if l.startswith("V ")]
            if scn.get("nochange"):
                body = ts + vs
            else:
                piece = scn.get("meander", MEANDER)
                body = ts[1:] + ["T 1 0 0 100000 %s %d %d %d %d" % (scn.get("flag", "M"), a[0], a[1], b[0], b[1]) for a, b in piece] \
                    + (vs if not scn.get("dropvia") else [])
            _write(cmd[6], "\n".join(["PCBR-ROUTES 1", "SOURCE 00000000000000ab", "STAGE tune"] + body + ["END", ""]))
            _write(cmd[cmd.index("--report") + 1], "\n".join([
                "TUNE 1 RAM_DQ0 status=%s before=10000000 after=12000000 bumps=1 segments=1" % scn.get("status1", "tuned"),
                "TUNE 2 RAM_DQ1 status=no_room before=10000000 after=10000000 bumps=0 segments=0",
                "TUNE 3 RAM_CK+ status=ok_untouched before=10000000 after=10000000 bumps=0 segments=0",
                "Q S 0 HT_g0 1 RAM_DQ0 12000000 - 2500000", "Q S 0 HT_g0 2 RAM_DQ1 9000000 - 2500000",
                "Q S 0 HT_g0 3 RAM_CK+ 11000000 - 2500000", "VERDICT S 0 HT_g0 nets=3 bad=1 spread=3000000 max=2500000", ""]))
            return 1, "RESULT stage=tune nets=3\n", "", scn.get("tune_dt", 0.5)
        if verb == "pcbr check":
            rep = cmd[cmd.index("--report") + 1]
            if scn.get("check_timeout") and os.path.basename(cmd[3]) == S.GLUED:
                return -9, "", "timeout", timeout
            v = scn.get("viol_new" if os.path.basename(cmd[3]) == S.GLUED else "viol_pre", [])
            _write(rep, "".join("VIOL %s %s %s %s\n" % x for x in v) + "RESULT stage=check\n")
            return (1 if v else 0), "RESULT stage=check\n", "", 0.2
        raise RuntimeError("unexpected %r" % (cmd,))
    return r


OPT_SHA1 = hashlib.sha1(OPT_TXT.encode("ascii")).hexdigest()   # S5's output as S5 records it (out_sha1)


def stage(name, scn=None, spec=SPEC, under=None, board=None, env_extra=None, s5sha=OPT_SHA1, before=None):
    wd, key = unit_dirs(name, spec, under)
    if before:
        before(wd)
    calls = []
    env = dict(os.environ, PCBR_HUMAN_REF="1", PCBR_TUNE_PAIRS="1", PCBR_C4SPEC_DIR=key, PCBR_KEEP_ME="x", **(env_extra or {}))
    trig = {"switch": "1", "key": key, "slug": "99_unit", "spec": os.path.join(key, "99_unit", "spec_groups.json")}
    trig["spec_sha256"] = S.sha_file(trig["spec"]) if not under else "-"
    rec = S.run_stage(wd, board or os.path.join(wd, "board.pcbr"), PCBR_FAKE, env, fake_runner(scn or {}, calls), trig, s5sha)
    return rec, wd, calls


# groups file
b = S.read_board_light(os.path.join(unit_dirs("gf")[0], "board.pcbr"))
gt, info, mem = S.groups_text(SPEC, b, "00000000000000ab", "abc")
want = ["TUNEGROUPS 1", "SOURCE own", "SPEC c4spec abc", "BOARD unit 00000000000000ab",
        "RULE 0 S HT_g0 - 2500000 * - - 2 1 2", "RULE 0 S HT_g0 - 2500000 * U1-* U2-* 1 3",
        "GROUP 0 g0 lane 2500000 3 1 2 3", "NETP 1 -1 -1 -1 10000000", "NETP 2 -1 -1 -1 10000000", "NETP 3 -1 -1 -1 13000000", "END"]
check("3. groups file: own mode (RULE per fromTo term at spec tol, GROUP, NETP -1 -1 -1 pad_mst, no DIE), missing nets reported",
      gt.split("\n")[:-1] == want and info[0]["missing"] == ["MISSING"] and "DIE" not in gt)
if gt.split("\n")[:-1] != want:
    print("     ", gt.split("\n"))

# glue
gl, gc = S.glue(OPT_TXT.split("\n"), ("PCBR-ROUTES 1\nSOURCE 00000000000000ab\nSTAGE tune\nT 2 0 0 100000 - 0 2000000 10000000 2000000\n"
                                      "T 1 0 0 100000 M 0 0 1 0\nT 1 0 0 100000 HM 1 0 2 0\nT 3 0 0 100000 F 0 4000000 10000000 4000000\n"
                                      "V 1 0 10000000 0 400000 200000 -\nEND\n").split("\n"))
check("3. glue: OPEN, STAT and LOPEN of opt.routes copied in order before END; M -> F (HM -> HF); others untouched",
      gl == ["PCBR-ROUTES 1", "SOURCE 00000000000000ab", "STAGE tune", "T 2 0 0 100000 - 0 2000000 10000000 2000000",
             "T 1 0 0 100000 F 0 0 1 0", "T 1 0 0 100000 HF 1 0 2 0", "T 3 0 0 100000 F 0 4000000 10000000 4000000",
             "V 1 0 10000000 0 400000 200000 -", "LOPEN 1 0,0,5,5", "OPEN 7 time", "STAT wl_nm 30000000", "STAT vias 1", "END"]
      and gc["reflagged"] == 2 and gc["copied"] == {"LOPEN": 1, "OPEN": 1, "STAT": 2})

# keep rule
opt0 = OPT_TXT
rec, wd, calls = stage("clean")
glued = open(os.path.join(wd, S.GLUED), encoding="ascii").read()
check("3. keep: clean tuned file kept: opt.routes = the glued file, opt_s5pre.routes = S5's file, record complete",
      rec["kept"] and rec["ok"] and open(os.path.join(wd, "opt.routes"), encoding="ascii").read() == glued
      and open(os.path.join(wd, S.PRE), encoding="ascii").read() == opt0 and rec["why"] == "kept"
      and rec["groups"][0]["T_mm"] == 12.0 and rec["groups"][0]["short"] == 1 and rec["members_short"] == 1
      and rec["status"] == {"tuned": 1, "no_room": 1, "ok_untouched": 1} and "s" in rec and rec["lost_connections"] == 0)
check("3. keep: the kept file holds the meander as F and opt.routes' OPEN / STAT / LOPEN",
      "T 1 0 0 100000 F 2000000 0 2000000 1000000" in glued and "OPEN 7 time" in glued and "STAT vias 1" in glued
      and "LOPEN 1 0,0,5,5" in glued and " M " not in glued)
tune_calls = [c for c in calls if step(c[0]) == "pcbr tune tune"]
check("3. the tuner's argv: tune tune board opt.routes groups tuned.routes --report tune.txt --time-limit 120",
      len(tune_calls) == 1 and tune_calls[0][0][1:4] == ["tune", "tune", os.path.join(wd, "board.pcbr")]
      and tune_calls[0][0][4] == os.path.join(wd, "opt.routes") and tune_calls[0][0][-2:] == ["--time-limit", "120"]
      and tune_calls[0][1] == S.TUNE_WALL_S)
envs = [c[2] for c in calls]
check("3. env: PCBR_HUMAN_REF, PCBR_TUNE_PAIRS and the key removed from the tuner's and the checker's env; the rest kept",
      all("PCBR_HUMAN_REF" not in e and "PCBR_TUNE_PAIRS" not in e and KEY not in e and e.get("PCBR_KEEP_ME") == "x" for e in envs)
      and rec["env_dropped"] == sorted(S.ENV_DROP))
rec, wd, _ = stage("newitem", {"viol_new": [("clearance", "T3", "PAD5", "0")]})
check("3. keep: a new check item (a meander piece against a pad) -> not kept, opt.routes = S5's file",
      not rec["kept"] and rec["new_items"] == 1 and open(os.path.join(wd, "opt.routes"), encoding="ascii").read() == opt0)
rec, wd, _ = stage("inherit", {"viol_pre": [("clearance", "T0", "PAD5", "0")], "viol_new": [("clearance", "T2", "PAD5", "0")]})
check("3. keep: an item the base track had, now on a piece on its line -> kept", rec["kept"] and rec["new_items"] == 0)
rec, wd, _ = stage("inherit_off", {"viol_pre": [("clearance", "T0", "PAD5", "0")], "viol_new": [("clearance", "T3", "PAD5", "0")]})
check("3. keep: the same item on a piece off the base line -> not kept", not rec["kept"] and rec["new_items"] == 1)
rec, wd, _ = stage("reindex", {"viol_pre": [("clearance", "T1", "T2", "0")], "viol_new": [("clearance", "T1", "T0", "0")]})
check("3. keep: an old item under new track indices -> kept (geometry keys)", rec["kept"] and rec["new_items"] == 0)
gap = [((0, 0), (2000000, 0)), ((2000000, 0), (2000000, 1000000)), ((4000000, 0), (10000000, 0))]
rec, wd, calls = stage("lost", {"meander": gap})
check("3. keep: a lost connection (a gap in the meander) -> not kept, no check run",
      not rec["kept"] and rec["lost_connections"] == 1 and not [c for c in calls if step(c[0]) == "pcbr check"]
      and open(os.path.join(wd, "opt.routes"), encoding="ascii").read() == opt0)
rec, wd, _ = stage("via", {"dropvia": True})
check("3. keep: vias changed -> not kept", not rec["kept"] and "vias" in rec["why"])
rec, wd, _ = stage("nochange", {"nochange": True})
check("3. keep: the tuner changed no copper -> not kept, ok", not rec["kept"] and rec["ok"] and "no copper" in rec["why"])
rec, wd, _ = stage("rc3", {"tune_rc": 3})
check("3. keep: tuner rc 3 -> stage not ok, not kept, opt.routes = S5's file",
      not rec["kept"] and not rec["ok"] and open(os.path.join(wd, "opt.routes"), encoding="ascii").read() == opt0)
rec, wd, _ = stage("killed", {"timeout": True})
check("3. keep: tuner killed at the wall -> not kept", not rec["kept"] and "killed" in rec["why"])
rec, wd, _ = stage("hm", {"flag": "HM"})
check("3. keep: an HM meander is kept as HF", rec["kept"] and " HF " in open(os.path.join(wd, "opt.routes"), encoding="ascii").read())

# check fix round (19:4x): 甲-2 multiset, 甲-1 clock, 丙-9 errors, 乙-2 pairs, 乙-1 S5's own file
rec, wd, _ = stage("inherit2", {"viol_pre": [("clearance", "T0", "PAD5", "0")],
                                "viol_new": [("clearance", "T2", "PAD5", "0"), ("clearance", "T6", "PAD5", "0")]})
check("3. 甲-2: two on-line pieces carrying one inherited item (1 VIOL -> 2) -> not kept, opt.routes = S5's file",
      not rec["kept"] and rec["new_items"] == 1 and rec["new_keys"] == 1 and rec["check_items_new"] == 2
      and open(os.path.join(wd, "opt.routes"), encoding="ascii").read() == opt0)
rec_c, _, _ = stage("clock_none")
rec_t, _, _ = stage("clock_time", {"status1": "time"})
rec_l, _, _ = stage("clock_long", {"tune_dt": 120.0})
rec_k, _, _ = stage("clock_kill", {"timeout": True})
rec_ck, wd_ck, _ = stage("clock_check", {"check_timeout": True})
check("3. 甲-1: an unhurried run has no time cut (limit_bit / clock false, time_cuts 0)",
      rec_c["kept"] and rec_c["limit_bit"] is False and rec_c["clock"] is False and rec_c["time_cuts"] == 0)
check("3. 甲-1: a TUNE status `time` -> limit_bit, clock, time_cuts 1 (a clean file is still kept, marked)",
      rec_t["limit_bit"] and rec_t["clock"] and rec_t["time_cuts"] == 1 and rec_t["kept"])
check("3. 甲-1: a run of >= 120 s with no `time` status (later passes skipped silently) -> limit_bit, clock",
      rec_l["limit_bit"] and rec_l["clock"] and rec_l["time_cuts"] == 1 and rec_l["status"].get("time") is None)
check("3. 甲-1: the tuner's 300 s wall kill -> wall_kill_tune, limit_bit, clock, time_cuts 2, not kept",
      rec_k["wall_kill_tune"] and rec_k["limit_bit"] and rec_k["clock"] and rec_k["time_cuts"] == 2 and not rec_k["kept"])
check("3. 甲-1: a check's 300 s wall kill -> wall_kill_checks 1, clock, not kept, opt.routes = S5's file",
      rec_ck["wall_kill_checks"] == 1 and rec_ck["clock"] and rec_ck["time_cuts"] == 1 and not rec_ck["kept"]
      and "check killed" in rec_ck["why"] and open(os.path.join(wd_ck, "opt.routes"), encoding="ascii").read() == opt0)
rec, wd, _ = stage("error", {"badreport": True})
check("3. 丙-9: an error other than a refused path (a malformed tune.txt) -> not kept (ok False, error recorded), "
      "opt.routes = S5's file, no exception",
      not rec["kept"] and not rec["ok"] and "ValueError" in rec.get("error", "") and not rec.get("refused")
      and open(os.path.join(wd, "opt.routes"), encoding="ascii").read() == opt0)
import ingest as IG  # noqa: E402
leak_raised, leak_wd = False, None
try:
    stage("leakerr", {"leak": True})
except IG.LeakError:
    leak_raised = True
check("3. 丙-b: the pipeline's own leak guard (ingest.LeakError) is not caught by the stage's fallback: it propagates (a "
      "failure, never 'not kept'), and S5's file is untouched",
      leak_raised and open(os.path.join(UB, "leakerr", "wd", "opt.routes"), encoding="ascii").read() == opt0)
SPEC_P = dict(SPEC, pair_groups=[{"id": "dp0", "pairs": [["RAM_CK+", "RAM_CK-"]]}])
gtp, infop, memp = S.groups_text(SPEC_P, b, "00000000000000ab", "abc", S.parse_routes(OPT_TXT.split("\n"))[0])
check("3. 乙-2: a pair group's net (RAM_CK+) left out of the members, its fromTo term and NETP gone; the record says how "
      "many, and that T comes from the remaining members",
      memp == [1, 2] and "GROUP 0 g0 lane 2500000 2 1 2" in gtp and "U1-*" not in gtp and "NETP 3 " not in gtp
      and infop[0]["pair_nets_removed"] == 1 and infop[0]["pair_nets_removed_names"] == ["RAM_CK+"]
      and "remaining members" in infop[0]["T_from"] and "longest_was_pair_by_track_len" in infop[0]
      and "shortest_was_pair_by_track_len" in infop[0])
SPEC_I = dict(SPEC, intra_skew_groups=[{"id": "s0", "pairs": [["RAM_DQ0", "RAM_DQ1"]]}])
rec, wd, calls = stage("pairs_only", spec=SPEC_I)
check("3. 乙-2: intra-pair skew nets left out too; a group left with fewer than two members is not written, and with no "
      "group left the tuner does not run (opt.routes = S5's file)",
      rec["ok"] and not rec["kept"] and rec["ran"] is False and rec["pair_nets_removed"] == 2 and rec["groups_skipped"] == 1
      and not [c for c in calls if step(c[0]) == "pcbr tune tune"]
      and open(os.path.join(wd, "opt.routes"), encoding="ascii").read() == opt0)
rec, wd, calls = stage("pairs_tuned", spec=SPEC_P)
check("3. 乙-2: with a pair net left out the stage still runs on the rest, and the record carries the count",
      rec["kept"] and rec["pair_nets_removed"] == 1 and rec["members"] == 2)


def _other_opt(wd):
    _write(os.path.join(wd, "opt.routes"), OPT_TXT.replace("STAT vias 1", "STAT vias 2"))   # not S5's file (S6's, say)


def _pre_and_other(wd):
    _write(os.path.join(wd, S.PRE), OPT_TXT)
    _other_opt(wd)


rec, wd, calls = stage("s5file_missing", before=_other_opt)
other = open(os.path.join(wd, "opt.routes"), encoding="ascii").read()
check("3. 乙-1: opt.routes is not S5's file and no opt_s5pre.routes holds it -> not run, nothing written or tuned",
      rec["ok"] and rec["ran"] is False and "neither" in rec["why"] and not calls and "STAT vias 2" in other
      and not os.path.exists(os.path.join(wd, S.PRE)))
rec, wd, calls = stage("s5file_back", before=_pre_and_other)
check("3. 乙-1: S5's file found by its sha1 in opt_s5pre.routes -> put back, tuned from it, opt_s5pre.routes unchanged",
      rec["kept"] and rec.get("s5_file_restored") is True and rec["s5_sha1"] == OPT_SHA1
      and open(os.path.join(wd, S.PRE), encoding="ascii").read() == opt0)
rec, wd, calls = stage("s5file_nosha", s5sha=None)
check("3. 乙-1: S5's record without out_sha1 -> not run (the stage tunes only S5's own file)",
      rec["ok"] and rec["ran"] is False and "no output sha1" in rec["why"] and not calls)
okj = []
for pth in (os.path.join(UB, "b.judge", "opt.routes"), os.path.join(UB, "B.JUDGE", "x", "board.pcbr")):
    try:
        S.guard(pth)
        okj.append(False)
    except S.Refused:
        okj.append(True)
check("3. 丙-1: the guard refuses a `<name>.judge` folder (the pipeline's judge side of a work dir)", all(okj))

# RA (a): a positive case on a synthetic report (HT-35 has no such pair)
rep_a = {"skew_groups": [], "dp_rules": [{"id": "o1", "iface": "other", "pairs": [["A+", "A-"], ["B+", "B-"]],
                                          "spec_lo": 0.1, "spec_hi": 0.2, "noms": [0.15]}],
         "dps_rules": [{"id": "o1", "iface": "other", "pairs": [["A+", "A-"], ["B+", "B-"], ["C+", "C-"]], "spec": 0.1}]}
ncl = {"A+": "Default", "A-": "Default", "B+": "HS_DIFF", "B-": "HS_DIFF", "C+": "Default", "C-": "Default"}
_lg, pg_a, sg_a, dr_a = C.spec_view(rep_a, ncl)
check("3. RA (a) positive case: a Default-class 'other' pair (marked only by a tuning pattern) dropped from dp and dps; a "
      "pair with a class kept; a dps pair outside its dp group (an own rule) kept",
      [p for g in pg_a for p in g["pairs"]] == [["B+", "B-"]] and [p for g in sg_a for p in g["pairs"]] == [["B+", "B-"], ["C+", "C-"]]
      and sorted((d[0], tuple(d[2])) for d in dr_a) == [("dp", ("A+", "A-")), ("dps", ("A+", "A-"))])
nj_ok = True
try:
    C.read_netclass(os.path.join(UB, "no_such", "nets.json"), rep_a)
    nj_ok = False
except C.Refused:
    pass
check("3. 丙-6: c4spec refuses a missing nets.json when 'other' pairs need their classes (no silent drop of every pair); "
      "none needed -> nothing read",
      nj_ok and C.read_netclass(os.path.join(UB, "no_such", "nets.json"), {"dp_rules": []}) == {})

# trigger
os.environ.pop(KEY, None)
g0, r0 = S.triggers("hard", "H99_unit", ORIG)
_, key1 = unit_dirs("trig")
os.environ[KEY] = key1
g1, r1 = S.triggers("medium", "H99_unit", ORIG)
g2, r2 = S.triggers("hard", "H98_other", ORIG)
g3, r3 = S.triggers("hard", "H99_unit", ORIG)
_, key4 = unit_dirs("trig_nolg", spec={"length_groups": [], "pair_groups": [{"id": "dp"}]})
os.environ[KEY] = key4
g4, r4 = S.triggers("hard", "H99_unit", ORIG)
os.environ.pop(KEY, None)
check("3. trigger: no key / not hard / no spec file / no length group -> not run, each with its why; all three -> run",
      (g0, g1, g2, g4, g3) == (False, False, False, False, True) and "no key" in r0["why"] and "not hard" in r1["why"]
      and "no spec_groups.json" in r2["why"] and "no length group" in r4["why"] and r3["length_groups"] == 1
      and r3["slug"] == "99_unit" and len(r3["spec_sha256"]) == 64)
check("3. trigger: the switch is '1' stripped only", [S.on() for _ in [0]] == [False] and all(
    (os.environ.__setitem__(SW, v) or S.on()) == want_ for v, want_ in (("1", True), (" 1 ", True), ("0", False), ("true", False), ("", False))))
os.environ.pop(SW, None)
check("3. slug candidates: H24_tinyfpga-ex -> 24_tinyfpga-ex, the id, the original's folder",
      S.slug_candidates("H24_tinyfpga-ex", r"C:\x\24_tinyfpga-ex\ref_refill.kicad_pcb") == ["24_tinyfpga-ex", "H24_tinyfpga-ex"])

# path guard (RA (c))
opened = []
real_open, real_exists = builtins.open, os.path.exists


def rec_open(path, *a, **k):
    opened.append(str(path))
    return real_open(path, *a, **k)


def rec_exists(path):
    opened.append(str(path))
    return real_exists(path)


_, keyc = unit_dirs("guard", under="constraints")
os.environ[KEY] = keyc
builtins.open, os.path.exists = rec_open, rec_exists
try:
    gc_, rc_ = S.triggers("hard", "H99_unit", ORIG)
finally:
    builtins.open, os.path.exists = real_open, real_exists
os.environ.pop(KEY, None)
check("3. RA (c): a key under a constraints folder -> refused, nothing under it opened or tested",
      gc_ is False and rc_.get("refused") and not any("constraints" in p.lower() for p in opened))
rec, wd, calls = stage("guard_board", board=os.path.join(UB, "constraints", "board.pcbr"))
check("3. RA (c): a board file under a constraints folder -> the stage fails (refused, ok False), no process, opt.routes untouched",
      rec.get("refused") and not rec["ok"] and not calls and open(os.path.join(wd, "opt.routes"), encoding="ascii").read() == opt0)
rec, wd, calls = stage("guard_wd", under="judge")
check("3. RA (c): a work dir under a judge folder -> refused, no process", rec.get("refused") and not calls)
k9_ok = True
try:
    S.guard(os.path.join(K9, "24_tinyfpga-ex", "constraints", "report.json"))
    k9_ok = False
except S.Refused:
    pass
try:
    S.guard(os.path.join(K9, "24_tinyfpga-ex", "ref_refill.kicad_pcb"))
    k9_ok = False
except S.Refused:
    pass
check("3. RA (c): any path in the K9 judge pack is refused", k9_ok)


# ---------------------------------------------------------------- 4. run_board, switch on
h24 = pick("HT35", ids=("H24",))
h40 = pick("HT35", ids=("H40",))
if h24 and os.path.isdir(os.path.join(PACK, "24_tinyfpga-ex")):
    s24 = h24[0]
    spec24 = json.load(open(os.path.join(PACK, "24_tinyfpga-ex", "spec_groups.json"), encoding="utf-8"))
    nid24 = board_nets(s24["path"])
    mem24 = [nid24[n] for n in spec24["length_groups"][0]["nets"][:3]]
    ON = {SW: "1", TH: "1", KEY: PACK, "PCBR_HUMAN_REF": "1", "PCBR_TUNE_PAIRS": "1"}   # (HUMAN_REF read at import: env only)
    wd_on = os.path.join(TMP, "on", "boards", "H24_tinyfpga-ex")
    opened.clear()
    builtins.open, os.path.exists = rec_open, rec_exists
    try:
        R1 = run(P, "on", s24["path"], env=ON, members=mem24, wd=wd_on, board_id="H24_tinyfpga-ex")
    finally:
        builtins.open, os.path.exists = real_open, real_exists
    st = (R1["stages"] or {}).get("S5t") or {}
    pre = open(os.path.join(wd_on, S.PRE), encoding="ascii").read() if os.path.exists(os.path.join(wd_on, S.PRE)) else ""
    optf = open(os.path.join(wd_on, "opt.routes"), encoding="ascii").read()
    check("4. on (H24, fake tuner): S5t ran and kept; the sign-off signed the kept file (F meander, S5's OPEN / STAT / LOPEN)",
          not R1["err"] and st.get("kept") and R1["signed"] and R1["signed"][0][0] == "opt.routes"
          and R1["signed"][0][1] == optf == open(os.path.join(wd_on, S.GLUED), encoding="ascii").read()
          and " F 2000000 0 2000000 1000000" in optf and "LOPEN 1 0,0,5,5" in optf and "OPEN 1 open" in optf)
    if R1["err"]:
        print("     ", R1["err"])
    check("4. on: opt_s5pre.routes = S5's output (straight tracks, no F)", "STAGE opt" in pre and " F " not in pre and " M " not in pre)
    t_stage = sum((R1["stages"].get(k) or {}).get("s", 0) for k in ("S0", "S3", "S5", "S5t"))
    check("4. on: the stage's seconds count in the board time (row time_s = S0 + S3 + S5 + S5t + the sign-off)",
          st.get("s", 0) > 0 and abs((R1["rowfile"]["time_s"] - 1.0) - t_stage) < 0.02)
    check("4. on: signatures: S5 |s5t, S5t |s5t, S6 |s5t=kept; row.pipeline.S5t holds the record",
          R1["stages"]["S5"]["sig"].endswith("|hard|s5t|L0") and st.get("sig", "").endswith("|s5t|L0")
          and R1["stages"]["S6"]["sig"].endswith("|s5t=kept|L0") and (R1["rowfile"].get("pipeline") or {}).get("S5t", {}).get("kept"))
    tc = calls_of(R1, "pcbr tune tune")
    s3c = calls_of(R1, "pcbr detail")
    check("4. on: one tuner run; its env (and the checks') without PCBR_HUMAN_REF, PCBR_TUNE_PAIRS and the key, which S3's env "
          "still has; BLAS threads 1",
          len(tc) == 1 and all(k not in c[1]["env"] for c in tc + calls_of(R1, "pcbr check") for k in S.ENV_DROP)
          and tc[0][1]["env"].get("OPENBLAS_NUM_THREADS") == "1" and s3c and s3c[0][1]["env"].get("PCBR_HUMAN_REF") == "1"
          and s3c[0][1]["env"].get(KEY) == PACK)
    check("4. on: no file under any constraints folder opened or tested by the run (RA (c))",
          not [p for p in opened if "\\constraints\\" in p.lower() or "/constraints/" in p.lower()])
    check("4. on: tune_prep and groups_first not imported", "tune_prep" not in sys.modules and "groups_first" not in sys.modules)
    # resume: the stage is fresh, the kept file stays, no tuner run
    R2 = run(P, "on", s24["path"], env=ON, members=mem24, wd=wd_on, board_id="H24_tinyfpga-ex")
    check("4. resume (switch on): no stage re-runs (no tuner, no S5), opt.routes still the kept file",
          not R2["err"] and not calls_of(R2, "pcbr tune tune") and not calls_of(R2, "pcbr opt")
          and open(os.path.join(wd_on, "opt.routes"), encoding="ascii").read() == optf)
    # S5 re-run under the switch: the stage starts from S5's new file
    R2b = run(P, "on", s24["path"], env=dict(ON, PCBR_SEED0="3"), members=mem24, wd=wd_on, board_id="H24_tinyfpga-ex")
    check("4. S5 re-run (another arm env): the stage tunes S5's new output once",
          not R2b["err"] and len(calls_of(R2b, "pcbr opt")) >= 1 and len(calls_of(R2b, "pcbr tune tune")) == 1
          and (R2b["stages"]["S5t"] or {}).get("kept"))
    # resume across the switch: S5 runs again, nothing of the stage is signed
    R3 = run(P, "on", s24["path"], env={TH: "1"}, members=mem24, wd=wd_on, board_id="H24_tinyfpga-ex")
    sig3 = R3["signed"][0][1] if R3["signed"] else ""
    check("4. resume with the switch off: S5 runs again (|s5t not in its signature), the signed file is S5's (no F, no tuner)",
          not R3["err"] and len(calls_of(R3, "pcbr opt")) >= 1 and not calls_of(R3, "pcbr tune tune")
          and " F " not in sig3 and not R3["stages"]["S5"]["sig"].endswith("|s5t|L0"))
    drop(R1)
    # 乙-1: the repair loop reached (fake sign-off below REPAIR_MAX_UNC), then resumes
    wd_rp = os.path.join(TMP, "rep", "boards", "H24_tinyfpga-ex")
    RP1 = run(P, "rep", s24["path"], env=ON, members=mem24, wd=wd_rp, board_id="H24_tinyfpga-ex", unc=20)
    rd_ = lambda n: open(os.path.join(wd_rp, n), encoding="ascii").read() if os.path.exists(os.path.join(wd_rp, n)) else None  # noqa: E731
    st1 = (RP1["stages"] or {}).get("S5t") or {}
    pre1, glued1, opt1 = rd_(S.PRE), rd_(S.GLUED), rd_("opt.routes")
    pre1_m = os.path.getmtime(os.path.join(wd_rp, S.PRE)) if pre1 else None
    check("4. 乙-1: repair loop reached: S5t kept, then S6's repair replaced opt.routes (opt_s5.routes = the kept file); "
          "S5 recorded out_sha1 = the sha1 of opt_s5pre.routes",
          not RP1["err"] and st1.get("kept") and rd_("opt_s5.routes") == glued1 and opt1 != glued1
          and len(RP1["signed"]) >= 2 and RP1["stages"]["S5"].get("out_sha1") == hashlib.sha1(pre1.encode("ascii")).hexdigest()
          and st1.get("s5_sha1") == RP1["stages"]["S5"]["out_sha1"])
    if RP1["err"]:
        print("     ", RP1["err"])
    RP2 = run(P, "rep", s24["path"], env=ON, members=mem24, wd=wd_rp, board_id="H24_tinyfpga-ex", unc=20)
    check("4. 乙-1: resume after the repair: no tuner run on S6's copper, opt_s5pre.routes neither rewritten nor touched, "
          "the S5t record unchanged, S5 not rerun",
          not RP2["err"] and not calls_of(RP2, "pcbr tune tune")
          and not [c for c in calls_of(RP2, "pcbr opt") if os.path.basename(c[0][3]) == "detail.routes"]
          and rd_(S.PRE) == pre1 and os.path.getmtime(os.path.join(wd_rp, S.PRE)) == pre1_m
          and (RP2["stages"]["S5t"] or {}).get("sig") == st1.get("sig") and RP2["signed"] and " M " not in RP2["signed"][0][1])
    RP3 = run(P, "rep", s24["path"], env=ON, members=mem24, wd=wd_rp, board_id="H24_tinyfpga-ex", unc=20, from_stage="S6")
    check("4. 乙-1: --from-stage S6 with the switch on: S5 kept, the stage resumed (no tuner), opt_s5pre.routes untouched",
          not RP3["err"] and not calls_of(RP3, "pcbr tune tune") and rd_(S.PRE) == pre1
          and os.path.getmtime(os.path.join(wd_rp, S.PRE)) == pre1_m)
    RP4 = run(P, "rep", s24["path"], env={TH: "1"}, members=mem24, wd=wd_rp, board_id="H24_tinyfpga-ex", unc=20, from_stage="S6")
    s5c = [c for c in calls_of(RP4, "pcbr opt") if os.path.basename(c[0][3]) == "detail.routes"]
    check("4. 乙-1: an off run in an on work dir with --from-stage S6: S5 is not kept across the switch, it runs again, and the "
          "file signed first is S5's (no F, no tuner)",
          not RP4["err"] and len(s5c) == 1 and not calls_of(RP4, "pcbr tune tune") and RP4["signed"]
          and RP4["signed"][0][0] == "opt.routes" and " F " not in RP4["signed"][0][1]
          and "s5t" not in RP4["stages"]["S5"]["sig"].split("|"))
    if RP4["err"]:
        print("     ", RP4["err"])
    RP5 = run(P, "rep", s24["path"], env=ON, members=mem24, wd=wd_rp, board_id="H24_tinyfpga-ex", unc=20, from_stage="S6")
    check("4. 乙-1: back on with --from-stage S6 on that work dir: S5 runs again (its record is an off one); its output has "
          "the sha1 the stage ran on, so the stage is resumed (no tuner) and its kept file is put back over S5's file and signed",
          not RP5["err"] and len([c for c in calls_of(RP5, "pcbr opt") if os.path.basename(c[0][3]) == "detail.routes"]) == 1
          and not calls_of(RP5, "pcbr tune tune") and (RP5["stages"]["S5t"] or {}).get("kept")
          and RP5["signed"] and RP5["signed"][0][1] == glued1 and rd_(S.PRE) == pre1)
    if RP5["err"]:
        print("     ", RP5["err"])
    drop(RP1)
    # no key / not hard / no length group / refused key
    Rk = run(P, "nokey", s24["path"], env={SW: "1", TH: "1"}, members=mem24, board_id="H24_tinyfpga-ex")
    Rh = run(P, "nohard", s24["path"], env={SW: "1", KEY: PACK}, members=mem24, board_id="H24_tinyfpga-ex")
    okk = [not R["err"] and not calls_of(R, "pcbr tune tune") and (R["stages"].get("S5t") or {}).get("ran") is False
           and R["stages"]["S6"]["sig"].endswith("|s5t=base|L0") for R in (Rk, Rh)]
    check("4. on without the key / not in the hard tier: S5t records why (%s / %s), nothing run, S6 signs S5's file" % (
        (Rk["stages"].get("S5t") or {}).get("why"), (Rh["stages"].get("S5t") or {}).get("why")), all(okk))
    if h40:
        Rl = run(P, "nolg", h40[0]["path"], env={SW: "1", TH: "1", KEY: PACK}, board_id=h40[0]["id"])
        check("4. on, H40 (no length group in its spec file): not run, why recorded",
              not Rl["err"] and not calls_of(Rl, "pcbr tune tune") and "no length group" in ((Rl["stages"].get("S5t") or {}).get("why") or ""))
        drop(Rl)
    bad_key = os.path.join(TMP, "x", "constraints", "pack")
    shutil.copytree(os.path.join(PACK, "24_tinyfpga-ex"), os.path.join(bad_key, "24_tinyfpga-ex"))
    Rr = run(P, "refused", s24["path"], env={SW: "1", TH: "1", KEY: bad_key}, members=mem24, board_id="H24_tinyfpga-ex")
    check("4. RA (c): a key under a constraints folder ends the board (row error 'S5t refused'), no sign-off, no tuner",
          not Rr["err"] and "S5t refused" in (Rr["rowfile"] or {}).get("error", "") and not Rr["signed"]
          and not calls_of(Rr, "pcbr tune tune"))
    drop(Rk, Rh, Rr)
else:
    check("4. on: the stored H24 S0 output and the spec pack exist", False)


# ---------------------------------------------------------------- 5. source
SRC = _opt("--src")   # branch pairfirst: pipeline.py of ladder a1454a9 + tunelast 9ba301f (git merge-tree 783b8df);
#                       test_pairfirst.py checks that the branch head's pipeline.py is that file plus S1d's lines only
if OLD:
    so = open(OLD, encoding="utf-8").read().replace("\r\n", "\n")
    sn = open(SRC or P.__file__, encoding="utf-8").read().replace("\r\n", "\n")
    i = sn.index("    # ---- S5t TUNELAST")
    j = sn.index("    # ---- S6 sign-off")
    block = sn[i:j]
    h0 = sn.index("def _s5t_on():")
    h1 = sn.index("def _array_regions(")
    d0 = sn.index("\nTUNELAST (PCBR_S5T=1")
    d1 = sn.index('"""', d0)
    rest = (sn[:d0] + sn[d1:]).replace(sn[h0:h1], "").replace(block, "")
    rest = rest.replace(' + ("|s5t" if _s5t_on() else "")', "").replace(" + s5t_sig + _arm_sig()", " + _arm_sig()")
    g_fresh = ('            if stage == "S5" and ("s5t" in str((e or {}).get("sig") or "").split("|")) != _s5t_on():\n'
               '                same_mode = False   # TUNELAST: S5 is never kept across the switch, --from-stage included\n')
    g_sha = ('            if _s5t_on():   # TUNELAST: S5\'s own output by content; S5t tunes only this file\n'
             '                with open(p("opt.routes"), "rb") as f5:\n'
             '                    extra5["out_sha1"] = hashlib.sha1(f5.read()).hexdigest()\n')
    guards_once = rest.count(g_fresh) == 1 and rest.count(g_sha) == 1
    rest = rest.replace(g_fresh, "").replace(g_sha, "")
    check("5. pipeline.py = %s plus exactly: the docstring paragraph, _s5t_on, the S5t block, |s5t on sig5, s5t_sig on sig6, "
          "S5's out_sha1 (guarded by _s5t_on(): switch on only), and the fresh() line that keeps no S5 across the switch "
          "(NOT guarded: it runs with every switch off under --from-stage with S5 kept; listed apart, RULES_GAPS 17:04 (a))"
          % BASE, guards_once and rest == so)
    check("5. the S5t block is guarded by _s5t_on() and imports s5_tune inside the guard only",
          block.count("import s5_tune") == 1 and "    if not bad and _s5t_on():\n        import s5_tune" in block
          and sn.count("import s5_tune") == 1)
tree = ast.parse(open(S.__file__, encoding="utf-8").read())
mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {
    n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
check("5. s5_tune imports no tune_prep / groups_first / tune_m6 / pair_m5 (imports: %s)" % sorted(mods),
      not mods & {"tune_prep", "groups_first", "tune_m6", "pair_m5"})
names = git("diff", "--name-only", BASE)
untracked = git("ls-files", "--others", "--exclude-standard", "--full-name")
if names is not None:
    changed = sorted(set(names.split()) | set((untracked or "").split()))
    # branch pairfirst: PAIRFIRST's files (new s1_pairs.py / test_pairfirst.py, s1_escape.py's planner_board input, which
    # test_pairfirst.py section 10 checks line by line) and the adapted test_ladder.py are allowed too
    # (design\PAIRFIRST_BUILD_LOG.md)
    check("5. files changed against %s: only py/pipeline.py and new py files (%s); no rs\\ file, no judge / bench / sign-off file"
          % (BASE, ", ".join(changed)), all(c in ("py/pipeline.py", "py/c4spec.py", "py/s5_tune.py", "py/test_tunelast.py",
                                                  "py/s1_pairs.py", "py/test_pairfirst.py", "py/test_ladder.py",
                                                  "py/s1_escape.py") for c in changed))

summary.update(fail=FAIL, seconds=round(time.time() - T0, 1))
if OUT:
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
testkeep.rmtree(TMP, ignore_errors=True)
print("%.0f s" % (time.time() - T0))
print("FAILED (%d): %s" % (len(FAIL), FAIL) if FAIL else "all ok")
sys.exit(1 if FAIL else 0)
