"""PCBR_S3_ZPARTIAL=1 (rung H, the director 11-20 after the H1 read-out; rs\\src\\detail.rs zp_keep_time / zp_keep_strict).
The switch lives in the router; the pipeline passes the environment on and adds '|s3zp' to S3's signature. Fakes only:
no pcbr, no KiCad, no box, no real board.

  venv python -I wrap.py <harness> test_s3_zpartial.py --tmp <dir> [--old <pipeline.py at b4776a4>]

Z1. switch off (unset / '0' / '' / 'true', with and without PCBR_TIER_HARD): run_board ends without an error, sig3
    without '|s3zp'; with --old: every call (argv, timeout, env), stages.json, pipeline.json, row.json, the row and every
    file of the work dir as b4776a4's pipeline.py with the same fakes; a control run with the switch on differs.
Z2. switch on: every `pcbr detail` call has PCBR_S3_ZPARTIAL=1 in its env; sig3 = the off arm's with '|s3zp' after the
    S1 parts (right after '|s3wall' when WALL is on); apart from that token and the env entry, the run is the off
    run's."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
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
TMP = tempfile.mkdtemp(prefix="s3zp_", dir=TMPBASE)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
import pcbr_io  # noqa: E402
import pipeline as P  # noqa: E402
import signoff as SG  # noqa: E402
import kicad_step  # noqa: E402
import test_s1_escape as TE  # noqa: E402

kicad_step.USER_CFG_WIN = False
MM = 1_000_000
FIXED_MT = 4.1e9
SYN = os.path.join(TMP, "synth")
os.makedirs(SYN, exist_ok=True)
BOARD = TE.synth_board(os.path.join(SYN, "board.pcbr"))
ORIG = os.path.join(TMP, "orig.kicad_pcb")
with open(ORIG, "w") as f:
    f.write("(kicad_pcb)")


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
    """subprocess.run stand-in: S0 copies the board; `pcbr detail` writes S3 copper of nets 1-9 and OPEN 9 time (the
    same bytes whatever the env: the router's switch is not faked); `pcbr opt` writes opt.routes."""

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


def run(mod, name, env=None):
    root = os.path.join(TMP, name)
    wd = os.path.join(root, "boards", "b")
    fake = Fake(BOARD)
    saved_env = dict(os.environ)
    real = (subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT)
    os.environ.update(env or {})
    subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = fake, _nolock, fake_signoff, False
    err, tb, row = None, None, None
    try:
        row = mod.run_board(ORIG, wd, board_id="b", pcbr=os.path.join(TMP, "pcbr_fake"), threads=4, ingest=P.INGEST)
    except Exception as e:  # noqa: BLE001
        err, tb = repr(e), traceback.format_exc()
    finally:
        subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = real
        os.environ.clear()
        os.environ.update(saved_env)
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    files = {}
    for dp, _, fns in os.walk(wd):
        for fn in fns:
            q = os.path.join(dp, fn)
            files[os.path.relpath(q, wd)] = raw(q) if fn.endswith((".routes", ".txt")) else None
    return {"row": row, "err": err, "tb": tb, "stages": rd("stages.json"), "pipe": rd("pipeline.json"), "rowfile": rd("row.json"),
            "calls": fake.calls, "root": root, "wd": wd, "files": files}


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
    v = {k: Rx[k] for k in ("err", "stages", "pipe", "rowfile", "row", "files")}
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
sig3 = lambda Rx: ((Rx["stages"] or {}).get("S3") or {}).get("sig", "")  # noqa: E731
TH = {"PCBR_TIER_HARD": "1"}
ZP = "PCBR_S3_ZPARTIAL"

# ---------------------------------------------------------------- Z1. switch off
offs = {}
bad = []
for nm, env in (("none", {}), ("hard", TH)):
    for v in (None, "0", "", "true"):
        Rn = run(P, "off_%s_%s" % (nm, v), env=dict(env, **({} if v is None else {ZP: v})))
        offs[(nm, v)] = Rn
        if Rn["err"] or "|s3zp" in sig3(Rn) or not det_calls(Rn) or (v is None and any(ZP in (kw.get("env") or {}) for _, kw in Rn["calls"])):
            bad.append((nm, v, Rn["err"], sig3(Rn)))
check("Z1. off (unset / '0' / '' / 'true', with and without the hard tier): run_board ends without an error, one pcbr "
      "detail at least, sig3 without '|s3zp'; unset: no call's env has PCBR_S3_ZPARTIAL", not bad, (bad[:3], offs[("none", None)]["tb"]))
if OLD:
    base = load("pipeline_b4776a4", OLD)
    base.HERE, base.INGEST, base.HARNESS = P.HERE, P.INGEST, P.HARNESS
    bad1, ctrl = [], None
    for nm, env in (("none", {}), ("hard", TH)):
        Rb = run(base, "base_" + nm, env=env)
        if nm == "hard":
            Rc = run(P, "ctrl_hard", env=dict(TH, **{ZP: "1"}))
            ctrl = first_diff(view(Rb), view(Rc, drop_env=(ZP,)))
        for v in (None, "0", "", "true"):
            dd = first_diff(view(Rb), view(offs[(nm, v)], drop_env=(ZP,)))
            if dd or Rb["err"]:
                bad1.append((nm, v, dd, Rb["err"]))
    check("Z1. off = b4776a4 (--old): every call (argv, timeout, env), stages.json, pipeline.json, row.json, the row and "
          "every file of the work dir as b4776a4's pipeline.py with the same fakes", not bad1, bad1[:3])
    check("Z1. control: the same comparison with PCBR_S3_ZPARTIAL=1 on the hard tier finds a difference (%s)" % str(ctrl)[:100],
          ctrl is not None)

# ---------------------------------------------------------------- Z2. switch on
bad2 = []
for nm, env in (("none", {}), ("hard", TH)):
    Ron = run(P, "on_" + nm, env=dict(env, **{ZP: "1"}))
    Roff = offs[(nm, None)]
    dc = det_calls(Ron)
    s_on, s_off = sig3(Ron), sig3(Roff)
    ok = (Ron["err"] is None and dc and all((kw.get("env") or {}).get(ZP) == "1" for _, kw in dc)
          and s_on.count("|s3zp") == 1 and s_on.replace("|s3zp", "", 1) == s_off
          and first_diff(view(Roff), view(Ron, drop_env=(ZP,), tags=(("|s3zp", ""),))) is None)
    if not ok:
        bad2.append((nm, Ron["err"], s_on, s_off, first_diff(view(Roff), view(Ron, drop_env=(ZP,), tags=(("|s3zp", ""),))), Ron["tb"]))
check("Z2. on (with and without the hard tier): every pcbr detail call has PCBR_S3_ZPARTIAL=1; sig3 = the off arm's plus "
      "one '|s3zp'; without that token and the env entry the run is the off run's", not bad2, bad2[:2])
Rw = run(P, "on_wall", env=dict(TH, PCBR_S3_WALL="1", **{ZP: "1"}))
Rw0 = run(P, "off_wall", env=dict(TH, PCBR_S3_WALL="1"))
check("Z2. with PCBR_S3_WALL=1: sig3 = the WALL-only arm's with '|s3zp' right after '|s3wall'",
      Rw["err"] is None and sig3(Rw) == sig3(Rw0).replace("|s3wall", "|s3wall|s3zp", 1) and "|s3wall|s3zp" in sig3(Rw),
      (Rw["err"], sig3(Rw), sig3(Rw0), Rw["tb"]))

print("%d checks, %d failed%s" % (NCHK[0], len(FAIL), "" if not FAIL else ": " + "; ".join(FAIL)))
print("ZPARTIAL-TEST %s" % ("PASS" if not FAIL else "FAIL"))
sys.exit(1 if FAIL else 0)
