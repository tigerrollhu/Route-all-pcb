"""PCBR_S3_PLANETGT=1 (rung H, design\\H_PLANETGT_DESIGN_20261120.md §9, P9 and §9.5; rs\\src\\detail\\pt.rs). The switch
lives in the router; the pipeline passes the environment on, adds '|s3pt' (and '|ptf0' / '|pts<um>') to S3's signature
and '|s3pt' to S1e's, and S1e's hand-over drops no served ball from S3's ONLY list. Fakes only: no pcbr, no KiCad, no
box, no real board.

  venv python -I wrap.py <harness> test_s3_planetgt.py --tmp <dir> --old <py dir at 8d69242>

T1. switch off (unset / '0' / '' / 'true', with and without PCBR_TIER_HARD, and on the hard tier with S1e run): run_board
    ends without an error, no '|s3pt' anywhere; with --old: every call (argv, timeout, env), stages.json, pipeline.json,
    row.json, the row and every file of the work dir as 8d69242's pipeline.py with the same fakes (S1e's signature and
    run_stage's keywords included); a control run with the switch on differs.
T2. switch on: every `pcbr detail` call has PCBR_S3_PLANETGT=1; sig3 = the off arm's plus one '|s3pt' (right after
    '|s3zp' with ZPARTIAL); '|ptf0' only with PCBR_S3_PT_FIRST=0, '|pts<um>' only with PCBR_S3_PT_SHARE_UM an integer
    >= 0; neither without the switch; apart from those tokens and the env entries the run is the off run's.
T3. S1e (pipeline): with the switch its signature has one '|s3pt' and run_stage gets planetgt=True; off neither.
T4. s1_escape: off, run_escfirst and run_stage on test_s1e_ball's fakes as 8d69242's s1_escape.py (children, files,
    records); on: the served GND balls 5, 6 stay on S3's list (no drop), served_dropped 0 / served_listed 2, record
    planetgt, the served copper still handed over; only_edits drops nothing only with planetgt.
T5. PCBR_S3_ZPOCKET (rung H, design\\H_ZPOCKET_SEED_FABLE.md): sig3 gets '|zpocket1' / '|zpocket2' after PLANETGT's tokens
    only with PCBR_S3_PLANETGT=1 and the value 1 / 2; the env reaches pcbr detail; otherwise the run is unchanged (with
    --old: without PLANETGT, ZPOCKET set to anything leaves every call, file and record as the old pipeline's).
T6. PCBR_S3_LATEKEEP (rung H, design\\H_PTFAST_FLOOD_DIAG.md §3, rs\\src\\detail\\latekeep.rs): sig3 gets '|latekeep' right
    after PLANETGT's tokens only with PCBR_S3_PLANETGT=1 and the value '1' (trimmed), on the plain, the merged-roles hard
    and the S1e arm; the env reaches every pcbr detail call; otherwise the run is unchanged (with --old: LATEKEEP '0' / 'x'
    / '' with PLANETGT, or '1' / '0' / 'x' without it, leaves every call, file and record as the old pipeline's)."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import tempfile
import traceback

ARGS = sys.argv[1:]


def _opt(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else None


TMPBASE, OLD = _opt("--tmp"), _opt("--old")
PY = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PY)
FAIL = []
NCHK = [0]


def check(name, cond, info=None):
    NCHK[0] += 1
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
        if info is not None:
            print("     " + str(info)[:900])
    return cond


if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_s3_planetgt", TMPBASE)
TMP = tempfile.mkdtemp(prefix="s3pt_", dir=TMPBASE)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
import pcbr_io  # noqa: E402
import pipeline as P  # noqa: E402
import signoff as SG  # noqa: E402
import kicad_step  # noqa: E402
import s1_escape as S  # noqa: E402
import test_s1_escape as TE  # noqa: E402
import test_s1e_ball as BL  # noqa: E402

kicad_step.USER_CFG_WIN = False
MM = 1_000_000
FIXED_MT = 4.1e9
SYN = os.path.join(TMP, "synth")
os.makedirs(SYN, exist_ok=True)
BOARD = TE.synth_board(os.path.join(SYN, "board.pcbr"))
ORIG = os.path.join(TMP, "orig.kicad_pcb")
with open(ORIG, "w") as f:
    f.write("(kicad_pcb)")
PT, FIRST, SHARE = "PCBR_S3_PLANETGT", "PCBR_S3_PT_FIRST", "PCBR_S3_PT_SHARE_UM"
PT_ENV = (PT, FIRST, SHARE)


def raw(path):
    with open(path, "rb") as f:
        return f.read()


def fnv(path):
    return pcbr_io.fnv1a64_file(path).lower()


def _write(path, text):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    os.utime(path, (FIXED_MT, FIXED_MT))


def step(cmd):
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    return "pcbr " + str(cmd[1])


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Fake:
    """subprocess.run stand-in (as test_s3_zpartial's): S0 copies the board; `pcbr detail` writes S3 copper of nets 1-9
    and OPEN 9 time (the same bytes whatever the env: the router's switch is not faked); `pcbr opt` writes opt.routes."""

    def __init__(self, sample):
        self.sample, self.calls = sample, []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        s = step(cmd)
        self.calls.append((list(cmd), dict(kw)))
        if s == "strip":
            os.makedirs(cmd[4], exist_ok=True)
            _write(os.path.join(cmd[4], "input.kicad_pcb"), "(kicad_pcb)")
        elif s in ("one", "ref"):
            d_ = cmd[4]
            os.makedirs(d_, exist_ok=True)
            shutil.copyfile(self.sample, os.path.join(d_, "board.pcbr"))
            os.utime(os.path.join(d_, "board.pcbr"), (FIXED_MT, FIXED_MT))
            if s == "one":
                _write(os.path.join(d_, "bare.kicad_pcb"), "(kicad_pcb)")
                _write(os.path.join(d_, "s0_stats.json"), json.dumps({"pads": 1}))
            else:
                _write(os.path.join(d_, "human.routes"), "PCBR-ROUTES 1\n")
                _write(os.path.join(d_, "human_stats.json"), json.dumps({"vias": 1}))
        elif s == "pcbr detail":
            tl = float(cmd[cmd.index("--time-limit") + 1])
            _write(cmd[3], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE detail\n%sOPEN 9 time\nSTAT seconds_work %.3f\n"
                   "STAT open_connections 3\nSTAT open_conn_top GND:3\nEND\n"
                   % (fnv(cmd[2]), "".join("T %d 0 0 100000 - %d %d %d %d\n" % (n, n * MM, 2 * MM, n * MM + MM // 2, 2 * MM)
                                           for n in range(1, 10)), 0.9 * tl))
        elif s == "pcbr opt":
            tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
            _write(cmd[4], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE opt\nSTAT seconds_work %.3f\nOPEN 9 time\nEND\n" % (fnv(cmd[2]), 0.9 * tl))
        else:
            raise RuntimeError("unexpected subprocess %r" % (cmd,))
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


class StageFake:
    """s1_escape.run_stage stand-in for the pipeline runs with S1e: records its keywords, hands nothing over."""

    def __init__(self):
        self.kw = []

    def __call__(self, wd, board_file, pcbr, env, **kw):
        self.kw.append({k: v for k, v in kw.items() if k not in ("pre", "only", "planner_board")})
        return {"ok": True, "s": 0.01, "fallback": None, "kept": 0, "arrays": 1, "tried": 1, "fell_back": 1}


def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    rp = routes_path or os.path.join(wd, "opt.routes")
    return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": 499, "c1_complete": False,
            "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": False,
            "drc_route_errors": 0, "wl_exact_mm": 100.0, "vias": 3, "time_s": round((time_s or 0.0) + 1.0, 2),
            "signed": os.path.basename(rp)}


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run(mod, name, env=None, s1e=False):
    """run_board of pipeline module `mod` with the fakes; s1e: PCBR_S1E=1 with S1e's trigger true and run_stage faked."""
    root = os.path.join(TMP, name)
    wd = os.path.join(root, "boards", "b")
    fake = Fake(BOARD)
    stage = StageFake()
    saved_env = dict(os.environ)
    real = (subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT, S.run_stage, S.triggers)
    os.environ.update(env or {})
    if s1e:
        os.environ["PCBR_S1E"] = "1"
        S.run_stage, S.triggers = stage, (lambda board_file, tier: (True, {"hard": True, "array_regions": 1, "run": True}))
    subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = fake, _nolock, fake_signoff, False
    err, tb, row = None, None, None
    try:
        row = mod.run_board(ORIG, wd, board_id="b", pcbr=os.path.join(TMP, "pcbr_fake"), threads=4, ingest=P.INGEST)
    except Exception as e:  # noqa: BLE001
        err, tb = repr(e), traceback.format_exc()
    finally:
        subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT, S.run_stage, S.triggers = real
        os.environ.clear()
        os.environ.update(saved_env)
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    files = {}
    for dp, _, fns in os.walk(wd):
        for fn in fns:
            q = os.path.join(dp, fn)
            files[os.path.relpath(q, wd)] = raw(q) if fn.endswith((".routes", ".txt")) else None
    return {"row": row, "err": err, "tb": tb, "stages": rd("stages.json"), "pipe": rd("pipeline.json"), "rowfile": rd("row.json"),
            "calls": fake.calls, "stage_kw": stage.kw, "root": root, "wd": wd, "files": files}


def norm(x, tags):
    if isinstance(x, dict):
        return {k: norm(v, tags) for k, v in x.items() if not (k in ("s", "t", "seconds") or k.endswith("_s"))}
    if isinstance(x, (list, tuple)):
        return [norm(v, tags) for v in x]
    if isinstance(x, bytes):
        x = x.decode("ascii", "replace")
    if isinstance(x, str):
        for a, b in tags:
            x = x.replace(a, b)
        x = re.sub(r"[0-9a-f]{32}", "CID", x)
    return x


def view(Rx, drop_env=(), tags=()):
    tg = [(Rx["root"], "ROOT")] + list(tags)
    calls = [[c, {k: v for k, v in kw.items() if k != "env"}, {k: v for k, v in (kw.get("env") or {}).items()
                                                                if k not in drop_env and k != "PCBR_KICAD_STEP_CHILD"}]
             for c, kw in Rx["calls"]]
    v = {k: Rx[k] for k in ("err", "stages", "pipe", "rowfile", "row", "files", "stage_kw")}
    v["calls"] = calls
    return json.loads(json.dumps(norm(v, tg), sort_keys=True, default=str))


def first_diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return "%s/%s: only in %s" % (path, k, "b" if k not in a else "a")
            dd = first_diff(a[k], b[k], "%s/%s" % (path, k))
            if dd:
                return dd
        return None
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            dd = first_diff(x, y, "%s[%d]" % (path, i))
            if dd:
                return dd
        return None if len(a) == len(b) else "%s: lengths %d / %d" % (path, len(a), len(b))
    return None if a == b else "%s: %r / %r" % (path, str(a)[:200], str(b)[:200])


det_calls = lambda Rx: [(c, kw) for c, kw in Rx["calls"] if step(c) == "pcbr detail"]  # noqa: E731
sig_of = lambda Rx, st: ((Rx["stages"] or {}).get(st) or {}).get("sig", "")  # noqa: E731
sig3 = lambda Rx: sig_of(Rx, "S3")  # noqa: E731
TH = {"PCBR_TIER_HARD": "1"}
STRIP = (("|s3pt", ""), ("|ptf0", ""))

# ---------------------------------------------------------------- T1. switch off
ARMS = (("none", {}, False), ("hard", TH, False), ("s1e", TH, True))
offs = {}
bad = []
for nm, env, s1e in ARMS:
    for v in (None, "0", "", "true"):
        Rn = run(P, "off_%s_%s" % (nm, v), env=dict(env, **({} if v is None else {PT: v})), s1e=s1e)
        offs[(nm, v)] = Rn
        if (Rn["err"] or "|s3pt" in json.dumps(Rn["stages"]) or not det_calls(Rn)
                or (s1e and (not Rn["stage_kw"] or any("planetgt" in kw for kw in Rn["stage_kw"])))
                or (v is None and any(PT in (kw.get("env") or {}) for _, kw in Rn["calls"]))):
            bad.append((nm, v, Rn["err"], sig3(Rn), Rn["stage_kw"]))
check("T1. off (unset / '0' / '' / 'true'; plain, hard tier, hard tier with S1e): run_board ends without an error, one "
      "pcbr detail at least, no '|s3pt' in any signature, run_stage without planetgt; unset: no call's env has "
      "PCBR_S3_PLANETGT", not bad, (bad[:3], offs[("none", None)]["tb"]))
check("T1. the S1e arm ran S1e (a signature with '|s1e', run_stage called once)",
      "|s1e" in sig_of(offs[("s1e", None)], "S1e") and len(offs[("s1e", None)]["stage_kw"]) == 1,
      (sig_of(offs[("s1e", None)], "S1e"), offs[("s1e", None)]["stage_kw"]))
if OLD:
    base = load("pipeline_8d69242", os.path.join(OLD, "pipeline.py"))
    base.HERE, base.INGEST, base.HARNESS = P.HERE, P.INGEST, P.HARNESS
    bad1, ctrl = [], None
    for nm, env, s1e in ARMS:
        Rb = run(base, "base_" + nm, env=env, s1e=s1e)
        if nm == "s1e":
            Rc = run(P, "ctrl_s1e", env=dict(TH, **{PT: "1"}), s1e=True)
            ctrl = first_diff(view(Rb), view(Rc, drop_env=PT_ENV))
        for v in (None, "0", "", "true"):
            dd = first_diff(view(Rb), view(offs[(nm, v)], drop_env=PT_ENV))
            if dd or Rb["err"]:
                bad1.append((nm, v, dd, Rb["err"]))
    check("T1. off = 8d69242 (--old): every call (argv, timeout, env), stages.json (S1e's and S3's signatures), "
          "pipeline.json, row.json, the row, every file of the work dir and run_stage's keywords as 8d69242's pipeline.py "
          "with the same fakes", not bad1, bad1[:3])
    check("T1. control: the same comparison with PCBR_S3_PLANETGT=1 on the S1e arm finds a difference (%s)" % str(ctrl)[:100],
          ctrl is not None)

# ---------------------------------------------------------------- T2. switch on: S3's signature
bad2 = []
for nm, env, s1e in ARMS:
    Ron = run(P, "on_" + nm, env=dict(env, **{PT: "1"}), s1e=s1e)
    Roff = offs[(nm, None)]
    dc = det_calls(Ron)
    s_on, s_off = sig3(Ron), sig3(Roff)
    kw_on = [{k: v for k, v in kw.items() if k != "planetgt"} for kw in Ron["stage_kw"]]
    vo, vf = view(dict(Ron, stage_kw=kw_on), drop_env=PT_ENV, tags=STRIP), view(Roff)
    ok = (Ron["err"] is None and dc and all((kw.get("env") or {}).get(PT) == "1" for _, kw in dc)
          and s_on.count("|s3pt") == 1 and s_on.replace("|s3pt", "", 1) == s_off and first_diff(vf, vo) is None)
    if not ok:
        bad2.append((nm, Ron["err"], s_on, s_off, first_diff(vf, vo), Ron["tb"]))
check("T2. on (plain, hard tier, with S1e): every pcbr detail call has PCBR_S3_PLANETGT=1; sig3 = the off arm's plus one "
      "'|s3pt'; without the tokens and the env entries the run is the off run's", not bad2, bad2[:2])
cases = [({PT: "1", FIRST: "0"}, "|s3pt|ptf0"), ({PT: "1", FIRST: "1"}, "|s3pt"), ({PT: "1", SHARE: "1500"}, "|s3pt|pts1500"),
         ({PT: "1", SHARE: "0"}, "|s3pt|pts0"), ({PT: "1", SHARE: "+7"}, "|s3pt|pts7"), ({PT: "1", SHARE: "x"}, "|s3pt"),
         ({PT: "1", SHARE: "-5"}, "|s3pt"), ({PT: "1", SHARE: "1.5"}, "|s3pt"), ({PT: "1", FIRST: "0", SHARE: "300"}, "|s3pt|ptf0|pts300"),
         ({FIRST: "0", SHARE: "1500"}, ""), ({PT: "0", FIRST: "0"}, "")]
bad3 = []
s_ref = sig3(offs[("none", None)])
for env, tok in cases:
    Rx = run(P, "sig_" + "_".join("%s%s" % (k[-5:], v) for k, v in sorted(env.items())), env=env)
    s = sig3(Rx)
    ms = P.MODE_SIG
    want = (s_ref[:len(s_ref) - len(ms)] + tok + ms) if ms and s_ref.endswith(ms) else s_ref + tok
    if Rx["err"] or s != want:
        bad3.append((env, s, want, Rx["err"]))
check("T2. the value tokens: '|ptf0' only with PCBR_S3_PT_FIRST=0, '|pts<um>' only with PCBR_S3_PT_SHARE_UM an integer "
      ">= 0 (as pcbr parses it), both only with the switch, in that order after '|s3pt'", not bad3, bad3[:3])
Rz = run(P, "on_zp", env={PT: "1", "PCBR_S3_ZPARTIAL": "1"})
Rz0 = run(P, "off_zp", env={"PCBR_S3_ZPARTIAL": "1"})
check("T2. with PCBR_S3_ZPARTIAL=1: sig3 = the ZPARTIAL-only arm's with '|s3pt' right after '|s3zp'",
      Rz["err"] is None and sig3(Rz) == sig3(Rz0).replace("|s3zp", "|s3zp|s3pt", 1) and "|s3zp|s3pt" in sig3(Rz),
      (Rz["err"], sig3(Rz), sig3(Rz0)))

# ---------------------------------------------------------------- T3. S1e in the pipeline
Ron = run(P, "on_s1e_sig", env=dict(TH, **{PT: "1"}), s1e=True)
Roff = offs[("s1e", None)]
se_on, se_off = sig_of(Ron, "S1e"), sig_of(Roff, "S1e")
check("T3. S1e with the switch: its signature = the off one plus one '|s3pt'; run_stage gets planetgt=True",
      Ron["err"] is None and se_on.count("|s3pt") == 1 and se_on.replace("|s3pt", "", 1) == se_off
      and Ron["stage_kw"] == [dict(Roff["stage_kw"][0], planetgt=True)], (se_on, se_off, Ron["stage_kw"], Roff["stage_kw"]))
Rb2 = run(P, "on_s1e_ball", env=dict(TH, PCBR_S1E_BALL="1", **{PT: "1"}), s1e=True)
check("T3. with PCBR_S1E_BALL=1 too: '|ball|s3pt' in S1e's signature, run_stage gets ball and planetgt",
      "|ball|s3pt" in sig_of(Rb2, "S1e") and Rb2["stage_kw"] and Rb2["stage_kw"][0].get("ball") is True
      and Rb2["stage_kw"][0].get("planetgt") is True, (sig_of(Rb2, "S1e"), Rb2["stage_kw"]))

# ---------------------------------------------------------------- T4. s1_escape's hand-over


def stage_run(M, wd, cfgs, pre=None, **kw):
    """run_escfirst of module M on test_s1e_ball's fake children; returns (result, calls, files of <wd>\\s1e)."""
    testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
    fake = BL.BallRunner(cfgs)
    real = M.run_child
    M.run_child = fake
    try:
        res = M.run_escfirst(wd, exe="C:\\x\\pcbr.exe", stage_limit_s=60, pre=pre, **kw)
    finally:
        M.run_child = real
    return res, fake.calls, s1e_files(wd)


def s1e_files(wd):
    out = {}
    d = os.path.join(wd, "s1e")
    for dp, _, fns in os.walk(d):
        for fn in fns:
            if fn.endswith(".log"):
                continue   # times
            q = os.path.join(dp, fn)
            b = raw(q)
            out[os.path.relpath(q, d)] = json.loads(b) if fn.endswith(".json") else b.decode("ascii", "replace")
    return out


def sview(x, tags):
    return json.loads(json.dumps(norm(x, tags), sort_keys=True, default=str))


wd, bp, pp = BL.setup(TMP, "pt_s1e")
kept_cfg = {"U1": BL.esc_cfg(failed=(), dangling=())}        # σ 0: kept, GND balls 5, 6 served (stub + via each)
res, calls, files = stage_run(S, wd, kept_cfg, pre=pp)
o = S.read_only(res["only_file"])
check("T4. off: a kept array's served GND balls 5, 6 leave S3's list (as before)",
      res["record"]["kept"] == 1 and 5 not in o[9] and 6 not in o[9] and res["record"]["hand_over"]["served_dropped"] == 2
      and "planetgt" not in res["record"] and "served_listed" not in res["record"]["hand_over"], (o, res["record"]["hand_over"]))
resp, callsp, filesp = stage_run(S, wd, kept_cfg, pre=pp, planetgt=True)
op = S.read_only(resp["only_file"])
ssp = json.load(open(resp["slots"], encoding="utf-8"))
kr = pcbr_io.read_routes(resp["kept_routes"])
check("T4. on: balls 5, 6 stay on S3's list (no drop), the slots replace the escaped balls as off; served_dropped 0, "
      "served_listed 2; record planetgt; slots.json still lists them served and the kept copper has their stubs and vias",
      all(b in op[9] for b in (5, 6, 9, 10, 12, 13)) and resp["only_edits"]["drop"] == []
      and resp["only_edits"]["replace"] == res["only_edits"]["replace"]
      and resp["record"]["hand_over"]["served_dropped"] == 0 and resp["record"]["hand_over"]["served_listed"] == 2
      and resp["record"].get("planetgt") is True and ssp["served"] == [[9, 5], [9, 6]]
      and len([v for v in kr["vias"] if v["net"] == 9]) == 2,
      (op, resp["only_edits"], resp["record"]["hand_over"], ssp.get("served")))
check("T4. on: the same children as off (the switch changes only the list S3 reads)",
      [c[0] for c in callsp] == [c[0] for c in calls], ([c[0][:2] for c in callsp], [c[0][:2] for c in calls]))
ss = {"slot_of": {"0": 100, "3": 101}, "balls": {"0": [1, 0], "3": [4, 3]}, "served": [[9, 5], [9, 6]]}
check("T4. only_edits: drop = the served balls, none with planetgt; replace the same",
      S.only_edits(ss)["drop"] == [[9, 5], [9, 6]] and S.only_edits(ss, planetgt=True) == {"replace": S.only_edits(ss)["replace"], "drop": []})
st = BL.BallRunner(kept_cfg)
real = S.run_child
S.run_child = st
try:
    rs_on = S.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ), pre=pp, planetgt=True)
    rs_off = S.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ), pre=pp)
finally:
    S.run_child = real
check("T4. run_stage(planetgt=True): ok, kept 1, record planetgt, hand_over served_dropped 0; off: no planetgt key",
      rs_on["ok"] and rs_on["kept"] == 1 and rs_on.get("planetgt") is True and rs_on["hand_over"]["served_dropped"] == 0
      and rs_off["ok"] and "planetgt" not in rs_off and rs_off["hand_over"]["served_dropped"] == 2, (rs_on, rs_off))
if OLD:
    OS = load("s1_escape_8d69242", os.path.join(OLD, "s1_escape.py"))
    tg = [(os.path.abspath(OLD), PY), (wd, "WD")]
    bad4 = []
    for nm, cfg, kw in (("kept", kept_cfg, {}), ("ball", {"U1": BL.esc_cfg()}, {"ball": True}),
                        ("served", {"U1": BL.esc_cfg()}, {"ball": True, "keep_served": True}),
                        ("sigma", {"U1": BL.esc_cfg()}, {})):
        a = stage_run(OS, wd, cfg, pre=pp, **kw)
        b = stage_run(S, wd, cfg, pre=pp, **kw)
        dd = first_diff(sview([a[0], [c[0] for c in a[1]], a[2]], tg), sview([b[0], [c[0] for c in b[1]], b[2]], tg))
        if dd:
            bad4.append((nm, dd))
    for nm, kw in (("stage", {}), ("stage_ball", {"ball": True})):
        out = []
        for M in (OS, S):
            testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
            fk = BL.BallRunner({"U1": BL.esc_cfg()} if kw else kept_cfg)
            r0 = M.run_child
            M.run_child = fk
            try:
                out.append([M.run_stage(wd, bp, "C:\\x\\pcbr.exe", dict(os.environ), pre=pp, **kw),
                            [c[0] for c in fk.calls], s1e_files(wd)])
            finally:
                M.run_child = r0
        dd = first_diff(sview(out[0], tg), sview(out[1], tg))
        if dd:
            bad4.append((nm, dd))
    check("T4. off = 8d69242's s1_escape.py (--old): run_escfirst (kept with served balls, BALL, BALL + SERVED, σ) and "
          "run_stage (kept, BALL): result, record, children and every file of the stage dir", not bad4, bad4[:3])
    a = stage_run(OS, wd, kept_cfg, pre=pp)
    b = stage_run(S, wd, kept_cfg, pre=pp, planetgt=True)
    ctrl4 = first_diff(sview([a[0], [c[0] for c in a[1]], a[2]], tg), sview([b[0], [c[0] for c in b[1]], b[2]], tg))
    check("T4. control: the same comparison against planetgt=True finds a difference (%s)" % str(ctrl4)[:100], ctrl4 is not None)

# ---------------------------------------------------------------- T5. PCBR_S3_ZPOCKET (rung H, the director's ruling 11-21)
# sig3 gets '|zpocket1' / '|zpocket2' right after PLANETGT's tokens, only with PCBR_S3_PLANETGT=1 and the values pcbr reads
# (1, 2 trimmed); the environment reaches every `pcbr detail` call as set; apart from the token and the env entry the run
# is the switch-off run (S3's copper is the router's business, not faked here).
ZP = "PCBR_S3_ZPOCKET"
R_pt = run(P, "zp_ref_pt", env={PT: "1"})
R_ptf = run(P, "zp_ref_ptf", env={PT: "1", FIRST: "0"})
bad5 = []
for i, (env, ref, tok) in enumerate((
        ({PT: "1", ZP: "1"}, R_pt, "|zpocket1"), ({PT: "1", ZP: "2"}, R_pt, "|zpocket2"),
        ({PT: "1", ZP: " 1 "}, R_pt, "|zpocket1"), ({PT: "1", ZP: "0"}, R_pt, ""), ({PT: "1", ZP: ""}, R_pt, ""),
        ({PT: "1", ZP: "true"}, R_pt, ""), ({PT: "1", ZP: "3"}, R_pt, ""), ({PT: "1", ZP: "01"}, R_pt, ""),
        ({PT: "1", FIRST: "0", ZP: "2"}, R_ptf, "|zpocket2"),
        ({ZP: "1"}, offs[("none", None)], ""), ({PT: "0", ZP: "2"}, offs[("none", None)], ""))):
    Rx = run(P, "zp_%d" % i, env=env)
    s, s0 = sig3(Rx), sig3(ref)
    pre = s0.split(P.MODE_SIG)[0] if P.MODE_SIG and s0.endswith(P.MODE_SIG) else s0
    cut = pre.find("|s3pt")
    if cut >= 0:   # right after PLANETGT's tokens: '|s3pt', '|ptf0', '|pts<um>'
        m = re.match(r"\|s3pt(\|ptf0)?(\|pts[0-9]+)?", pre[cut:])
        cut += m.end()
    want = s0 if not tok else s0[:cut] + tok + s0[cut:]
    dc = det_calls(Rx)
    env_ok = dc and all((kw.get("env") or {}).get(ZP) == env[ZP] for _, kw in dc)
    same = first_diff(view(ref, drop_env=PT_ENV + (ZP,)), view(Rx, drop_env=PT_ENV + (ZP,), tags=(("|zpocket1", ""), ("|zpocket2", ""))))
    if Rx["err"] or s != want or s.count("|zpocket") != (1 if tok else 0) or not env_ok or same:
        bad5.append((env, s, want, Rx["err"], env_ok, same))
check("T5. PCBR_S3_ZPOCKET: '|zpocket1' / '|zpocket2' right after PLANETGT's tokens for the values 1 / 2 (trimmed) with "
      "PCBR_S3_PLANETGT=1 only; '0', '', 'true', '3', '01' or no PLANETGT: no token; every pcbr detail call gets the env "
      "entry as set; without the token and the env entries the run is the reference run", not bad5, bad5[:3])
if OLD:
    bad6 = []
    for nm, env, s1e in ARMS:
        Rb = run(base, "base_zp_" + nm, env=env, s1e=s1e)
        for v in ("1", "2", "0", "x"):
            Rx = run(P, "zp_off_%s_%s" % (nm, v), env=dict(env, **{ZP: v}), s1e=s1e)
            dd = first_diff(view(Rb), view(Rx, drop_env=PT_ENV + (ZP,)))
            if dd or Rb["err"] or "|zpocket" in json.dumps(Rx["stages"]):
                bad6.append((nm, v, dd, Rb["err"]))
    check("T5. without PCBR_S3_PLANETGT, PCBR_S3_ZPOCKET=1 / 2 / 0 / x leaves the run as --old's pipeline.py with the same "
          "fakes (every call apart from the env entry, stages.json, pipeline.json, row.json, the work dir, run_stage)",
          not bad6, bad6[:3])

# ---------------------------------------------------------------- T6. PCBR_S3_LATEKEEP (rung H, the director's ruling 11-21)
# sig3 gets '|latekeep' right after PLANETGT's tokens, only with PCBR_S3_PLANETGT=1 and the value pcbr reads ('1' trimmed);
# the environment reaches every `pcbr detail` call as set; apart from the token and the env entry the run is the
# switch-off run (S3's copper is the router's business, not faked here).
LK = "PCBR_S3_LATEKEEP"
MR = dict(TH, PCBR_ROLES="merged")
R_pt = run(P, "lk_ref_pt", env={PT: "1"})
R_ptv = run(P, "lk_ref_ptv", env={PT: "1", FIRST: "0", SHARE: "300"})
R_ptm = run(P, "lk_ref_ptm", env=dict(MR, **{PT: "1"}))
R_pts = run(P, "lk_ref_pts", env=dict(TH, **{PT: "1"}), s1e=True)
bad6 = []
for i, (env, ref, tok, s1e) in enumerate((
        ({PT: "1", LK: "1"}, R_pt, "|latekeep", False), ({PT: "1", LK: " 1 "}, R_pt, "|latekeep", False),
        ({PT: "1", LK: "0"}, R_pt, "", False), ({PT: "1", LK: ""}, R_pt, "", False), ({PT: "1", LK: "true"}, R_pt, "", False),
        ({PT: "1", LK: "2"}, R_pt, "", False), ({PT: "1", LK: "01"}, R_pt, "", False),
        ({PT: "1", FIRST: "0", SHARE: "300", LK: "1"}, R_ptv, "|latekeep", False),
        (dict(MR, **{PT: "1", LK: "1"}), R_ptm, "|latekeep", False), (dict(MR, **{PT: "1", LK: "0"}), R_ptm, "", False),
        (dict(TH, **{PT: "1", LK: "1"}), R_pts, "|latekeep", True),
        ({LK: "1"}, offs[("none", None)], "", False), ({PT: "0", LK: "1"}, offs[("none", None)], "", False),
        (dict(TH, **{LK: "1"}), offs[("s1e", None)], "", True))):
    Rx = run(P, "lk_%d" % i, env=env, s1e=s1e)
    s, s0 = sig3(Rx), sig3(ref)
    pre = s0.split(P.MODE_SIG)[0] if P.MODE_SIG and s0.endswith(P.MODE_SIG) else s0
    cut = pre.find("|s3pt")
    if cut >= 0:   # right after PLANETGT's tokens: '|s3pt', '|ptf0', '|pts<um>'
        m = re.match(r"\|s3pt(\|ptf0)?(\|pts[0-9]+)?", pre[cut:])
        cut += m.end()
    want = s0 if not tok else s0[:cut] + tok + s0[cut:]
    dc = det_calls(Rx)
    env_ok = dc and all((kw.get("env") or {}).get(LK) == env[LK] for _, kw in dc)
    same = first_diff(view(ref, drop_env=PT_ENV + (LK,)), view(Rx, drop_env=PT_ENV + (LK,), tags=(("|latekeep", ""),)))
    if Rx["err"] or s != want or s.count("|latekeep") != (1 if tok else 0) or not env_ok or same:
        bad6.append((env, s, want, Rx["err"], env_ok, same))
check("T6. PCBR_S3_LATEKEEP: '|latekeep' right after PLANETGT's tokens for the value 1 (trimmed) with PCBR_S3_PLANETGT=1 "
      "only (plain, with the PT value switches, merged roles on the hard tier, S1e); '0', '', 'true', '2', '01' or no "
      "PLANETGT: no token; every pcbr detail call gets the env entry as set; without the token and the env entries the run "
      "is the reference run", not bad6, bad6[:3])
check("T6. the merged-roles arm's sig3 has '|s3pt|latekeep' and its pcbr detail calls get PCBR_ROLES=merged",
      "|s3pt|latekeep" in sig3(run(P, "lk_mr_on", env=dict(MR, **{PT: "1", LK: "1"})))
      and all((kw.get("env") or {}).get("PCBR_ROLES") == "merged" for _, kw in det_calls(R_ptm)))
if OLD:
    bad7, ctrl7 = [], []
    for nm, env, s1e in ARMS + (("merged", MR, False),):
        for pt in (None, "1"):
            e0 = dict(env, **({PT: pt} if pt else {}))
            Rb = run(base, "base_lk_%s_%s" % (nm, pt), env=e0, s1e=s1e)
            for v in (("0", "x", "") if pt else ("1", "0", "x")):
                Rx = run(P, "lk_off_%s_%s_%s" % (nm, pt, v), env=dict(e0, **{LK: v}), s1e=s1e)
                dd = first_diff(view(Rb), view(Rx, drop_env=(LK,)))
                if dd or Rb["err"] or "|latekeep" in json.dumps(Rx["stages"]):
                    bad7.append((nm, pt, v, dd, Rb["err"]))
            if pt:
                Rc = run(P, "lk_ctrl_%s" % nm, env=dict(e0, **{LK: "1"}), s1e=s1e)
                ctrl7.append(first_diff(view(Rb), view(Rc, drop_env=(LK,))))
    check("T6. off = the old pipeline.py (--old): LATEKEEP '0' / 'x' / '' with PCBR_S3_PLANETGT=1, '1' / '0' / 'x' without "
          "it (plain, hard tier, hard tier with S1e, merged roles): every call apart from the env entry, stages.json, "
          "pipeline.json, row.json, the work dir, run_stage", not bad7, bad7[:3])
    check("T6. control: PLANETGT=1 with LATEKEEP=1 differs from the old pipeline on every arm (%s)" % str(ctrl7[:1])[:100],
          all(c is not None for c in ctrl7))

print("%d checks, %d failed%s" % (NCHK[0], len(FAIL), "" if not FAIL else ": " + "; ".join(FAIL)))
print("PLANETGT-TEST %s" % ("PASS" if not FAIL else "FAIL"))
sys.exit(1 if FAIL else 0)
