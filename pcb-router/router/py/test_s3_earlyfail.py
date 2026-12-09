"""PCBR_S3_EARLYFAIL (rung H EARLYFAIL; design\\H_S3_EARLYFAIL_FABLE.md; rs\\src\\detail\\ef.rs). The switch lives in the
router; the pipeline passes the environment on and adds its token to S3's signature, so a resumed work dir never mixes
modes. Fakes only: no pcbr, no KiCad, no box, no real board. Nothing is deleted by this suite.

  venv python -I test_s3_earlyfail.py --tmp <dir on D:> [--old <pipeline.py at b8b26a0>]

E1. off (unset / '0' / '' / 'true' / 'on' / 'Shadow', with and without PCBR_TIER_HARD): run_board ends without an error,
    sig3 has no '|s3ef' token; with --old: every call (argv, timeout, env), stages.json, pipeline.json, row.json, the row
    and every file of the work dir as b8b26a0's pipeline.py with the same fakes; a control run with the switch on differs.
E2. on ('1', ' 1 '), shadow ('shadow'), verify ('verify'): every `pcbr detail` call has the value in its env; sig3 = the
    off arm's plus one token ('|s3ef' / '|s3efsh' / '|s3efv') right after the PLANETGT part; apart from that token and the
    env entry the run is the off run's. S3r's signature is sig3 + '|r' (checked with PCBR_S3R=1).
E3. resume: a work dir run with one mode and resumed with the same mode reuses S3 (no `pcbr detail` call); resumed with
    another mode (1 -> shadow, shadow -> unset, unset -> 1) it runs S3 again."""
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
import testkeep  # noqa: E402  (PCBR_TEST_KEEP is read before PCBR_* is cleared below)

testkeep.start("test_s3_earlyfail.py", TMPBASE)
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
TMP = tempfile.mkdtemp(prefix="s3ef_", dir=TMPBASE)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK", "PCBR_TEST_KEEP")]:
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
    """subprocess.run stand-in (as test_s3_zpartial.py's): S0 copies the board; `pcbr detail` writes S3 copper of nets 1-9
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
    """run_board on <TMP>\\<name>\\boards\\b (the same name: the same work dir, resumed)."""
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
        # 12-06 port: each KiCad step's own config folder (kcfg_auto/k_<random>, KICAD_CACHE_HOME etc.) is per run
        x = re.sub(r"kcfg_auto([\\/]+)k_[A-Za-z0-9_]+", r"kcfg_auto\1K", x)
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
        return None
    return None if a == b else "%s: %r / %r" % (path, str(a)[:200], str(b)[:200])


det_calls = lambda Rx: [(c, kw) for c, kw in Rx["calls"] if step(c) == "pcbr detail"]  # noqa: E731
sig_of = lambda Rx, st: ((Rx["stages"] or {}).get(st) or {}).get("sig", "")  # noqa: E731
sig3 = lambda Rx: sig_of(Rx, "S3")  # noqa: E731
TH = {"PCBR_TIER_HARD": "1"}
EF = "PCBR_S3_EARLYFAIL"
TOK = re.compile(r"\|s3ef")

check("E0. pipeline._ef_sig: '1' / ' 1 ' / 'shadow' / 'verify' -> '|s3ef' / '|s3ef' / '|s3efsh' / '|s3efv'; unset / '' / "
      "'0' / 'true' / 'on' / 'Shadow' / '2' -> ''",
      all((os.environ.update({EF: v}) or True) and P._ef_sig() == t
          for v, t in (("1", "|s3ef"), (" 1 ", "|s3ef"), ("shadow", "|s3efsh"), ("verify", "|s3efv"), ("", ""), ("0", ""),
                       ("true", ""), ("on", ""), ("Shadow", ""), ("2", "")))
      and (os.environ.pop(EF, None) or True) and P._ef_sig() == "")

# ---------------------------------------------------------------- E1. switch off
offs = {}
bad = []
for nm, env in (("none", {}), ("hard", TH)):
    for v in (None, "0", "", "true", "on", "Shadow"):
        Rn = run(P, "off_%s_%s" % (nm, v), env=dict(env, **({} if v is None else {EF: v})))
        offs[(nm, v)] = Rn
        if Rn["err"] or TOK.search(sig3(Rn)) or not det_calls(Rn) or (v is None and any(EF in (kw.get("env") or {}) for _, kw in Rn["calls"])):
            bad.append((nm, v, Rn["err"], sig3(Rn)))
check("E1. off (unset / '0' / '' / 'true' / 'on' / 'Shadow', with and without the hard tier): run_board ends without an "
      "error, one pcbr detail at least, sig3 without '|s3ef'; unset: no call's env has PCBR_S3_EARLYFAIL", not bad,
      (bad[:3], offs[("none", None)]["tb"]))
if OLD:
    base = load("pipeline_b8b26a0", OLD)
    base.HERE, base.INGEST, base.HARNESS = P.HERE, P.INGEST, P.HARNESS
    bad1, ctrl = [], None
    for nm, env in (("none", {}), ("hard", TH)):
        Rb = run(base, "base_" + nm, env=env)
        if nm == "hard":
            Rc = run(P, "ctrl_hard", env=dict(TH, **{EF: "1"}))
            ctrl = first_diff(view(Rb), view(Rc, drop_env=(EF,)))
        for v in (None, "0", "", "true", "on", "Shadow"):
            dd = first_diff(view(Rb), view(offs[(nm, v)], drop_env=(EF,)))
            if dd or Rb["err"]:
                bad1.append((nm, v, dd, Rb["err"]))
    check("E1. off = b8b26a0 (--old): every call (argv, timeout, env), stages.json, pipeline.json, row.json, the row and "
          "every file of the work dir as b8b26a0's pipeline.py with the same fakes", not bad1, bad1[:3])
    check("E1. control: the same comparison with PCBR_S3_EARLYFAIL=1 on the hard tier finds a difference (%s)" % str(ctrl)[:100],
          ctrl is not None)

# ---------------------------------------------------------------- E2. on / shadow / verify
bad2 = []
for val, tok in (("1", "|s3ef"), (" 1 ", "|s3ef"), ("shadow", "|s3efsh"), ("verify", "|s3efv")):
    for nm, env in (("none", {}), ("hard", TH)):
        Ron = run(P, "on_%s_%s" % (nm, val.replace(" ", "_")), env=dict(env, **{EF: val}))
        Roff = offs[(nm, None)]
        dc = det_calls(Ron)
        s_on, s_off = sig3(Ron), sig3(Roff)
        dd = first_diff(view(Roff), view(Ron, drop_env=(EF,), tags=((tok, ""),)))
        ok = (Ron["err"] is None and dc and all((kw.get("env") or {}).get(EF) == val for _, kw in dc)
              and len(TOK.findall(s_on)) == 1 and tok + "|" in s_on + "|" and s_on.replace(tok, "", 1) == s_off and dd is None)
        if not ok:
            bad2.append((val, nm, Ron["err"], s_on, s_off, dd, Ron["tb"]))
check("E2. on ('1', ' 1 '), shadow, verify (with and without the hard tier): every pcbr detail call has the value; sig3 = "
      "the off arm's plus one token; without that token and the env entry the run is the off run's", not bad2, bad2[:2])
Rp = run(P, "on_pt", env=dict(TH, PCBR_S3_PLANETGT="1", **{EF: "1"}))
Rp0 = run(P, "off_pt", env=dict(TH, PCBR_S3_PLANETGT="1"))
check("E2. with PCBR_S3_PLANETGT=1: sig3 = the PLANETGT-only arm's with '|s3ef' right after '|s3pt'",
      Rp["err"] is None and sig3(Rp) == sig3(Rp0).replace("|s3pt", "|s3pt|s3ef", 1) and "|s3pt|s3ef" in sig3(Rp),
      (Rp["err"], sig3(Rp), sig3(Rp0), Rp["tb"]))
Rr = run(P, "on_s3r", env=dict(TH, PCBR_S3R="1", **{EF: "shadow"}))
s3r = sig_of(Rr, "S3r")
check("E2. with PCBR_S3R=1: S3r's signature is sig3 + '|r' and so carries '|s3efsh' (%s)" % s3r[-40:],
      Rr["err"] is None and "|s3efsh" in sig3(Rr) and (not s3r or s3r == sig3(Rr) + "|r"), (Rr["err"], sig3(Rr), s3r, Rr["tb"]))

# ---------------------------------------------------------------- E3. resume
bad3 = []
for a, b in (("1", "1"), ("shadow", "shadow"), (None, None), ("1", "shadow"), ("shadow", None), (None, "1"), ("verify", "1")):
    nm = "res_%s_%s" % (a, b)
    Ra = run(P, nm, env=dict(TH, **({} if a is None else {EF: a})))
    Rb_ = run(P, nm, env=dict(TH, **({} if b is None else {EF: b})))
    same = (a == b)
    reran = bool(det_calls(Rb_))
    if Ra["err"] or Rb_["err"] or not det_calls(Ra) or reran == same:
        bad3.append((a, b, Ra["err"], Rb_["err"], len(det_calls(Ra)), len(det_calls(Rb_)), sig3(Ra), sig3(Rb_)))
check("E3. resume: the same mode reuses S3 (no pcbr detail call); a different mode (1 -> shadow, shadow -> unset, unset -> "
      "1, verify -> 1) runs S3 again", not bad3, bad3[:3])

print("%d checks, %d failed%s" % (NCHK[0], len(FAIL), "" if not FAIL else ": " + "; ".join(FAIL)))
print("EARLYFAIL-TEST %s" % ("PASS" if not FAIL else "FAIL"))
sys.exit(1 if FAIL else 0)
