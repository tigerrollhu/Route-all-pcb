"""Branch `ladder` (hardtier 5770828 + planefirst (bd60443, b53a77e, 76c29f7) + escfirst f61cb10, ESCFIRST integrated in pipeline.py as stage
S1e). Pure Python: no KiCad, no pcbr, no box. subprocess.run, signoff.signoff and s1_escape.run_child are replaced by
fakes that write one shared, ordered call log, so run_board runs end to end without starting a process.

  venv python -I wrap.py <harness> test_ladder.py --tmp <dir> [--old83 <pipeline.py at the switch-off base, 1b94070>]
        [--oldht <pipeline.py of hardtier 5770828 on that base>] [--oldpf <dir: pipeline.py of the merged planefirst head
        76c29f7 on that base + s1_chain.py at 76c29f7>] [--ht <ht35 S0 boards root>]

Look tag (looktag_1118, director 11-18 21:1x): the ladder is merged onto router 1b94070, so the switch-off base is
1b94070's pipeline.py (before: 83cada5's), and --oldht / --oldpf are hardtier's / planefirst's pipeline.py moved onto it
(`git merge-file <theirs> <83cada5's> <1b94070's>`, both clean). The fakes follow 1b94070: fake_signoff takes
signoff.signoff's parameters (where=, no ref_cache / ref_from) and returns its verdict names (c2_drc_clean_pipeline,
all4_pipeline); the fake S0 writes its reports with a fixed mtime after every attempt's start, so kicad_step reads them as
written by the attempt (no rerun, no 10 s wait); each run's call_ids (kicad_step: a uuid4 per KiCad step, on its record
and as PCBR_KICAD_STEP_CHILD in its program's env) are named CID1, CID2, ... before two runs are compared.

1. All three on (PCBR_TIER_HARD=1, PCBR_S1P=1, PCBR_S1E=1) on a synthetic 4-layer board (4x4 BGA U1 in array:U1, zone
   net GND): order S0h -> S1p -> S1e -> S3 -> S5; S3's --pre file = plane copper + kept escapes; S3's ONLY list = S1p's
   rules (1)-(4) list with the slot edits; S3 reads the copy, its output's SOURCE is restored to the real board; S5 and
   the sign-off get the real board and its hash; the S1e record in stages.json, pipeline.json and the row.
2. The vcap rerun (two vcap-0 nets left open): its copy is made from board_v.pcbr and restored to board_v's hash; S5
   reads board_v.pcbr.
3. Fallbacks: nothing kept (sigma > 0), a stage error (leak guard) -> S3 as without the switch; an S3 copy or a SOURCE
   restore error -> S3 not ok, no S5 / sign-off on routes of the wrong board.
4. Resume and switch flips in one work dir.
5. Each switch alone: HARDTIER vs hardtier's pipeline.py (identical); PLANEFIRST (with the hard tier, its trigger) vs
   planefirst's pipeline.py + s1_chain.py (the S1p stage, its files and S3's arguments identical; the tier differs by
   design); ESCFIRST vs the stand-alone module (run_escfirst on the same board, same fake children: the same files).
6. Off: the three switches unset, PCBR_S1E '0' / 'true' / '' -> run_board = 1b94070's (calls, env, stages, pipeline.json,
   row, files); s1_escape and s1_chain never imported; PCBR_S1E=1 without the hard tier -> the same, env and meta['s1e']
   aside; PCBR_S1E=1 on the hard tier with no array escaped -> as HARDTIER alone, the S1e stage aside.
7. Source: the ladder's pipeline.py = planefirst's + hardtier's own diff + ESCFIRST lines only; STAGES unchanged;
   s1_escape.py imports nothing from groups_first.py; one hard-tier definition (s1_chain.is_hard_tier).
8. ADAPT's block (audit check 3, C3-4): 83cada5's text (its sha256 here) = the base's; no adaptive run with S1p / S1e
   on a hard board.
9. LADDER diff check 丙-D6 / 丙-F1: S1e's invariant through the pipeline: the violating zone net (GND) gets S1p's line
   back, U1 stays kept and S3 runs on the copy with S1e's list (the whole-board fallback is TE's). 乙-E1's ADAPT pin
   (no router guard): S3_CAP_REF is 0 on every tier where S1p / S1e trigger, read without patching, and their guarded
   blocks name neither S3_ADAPT nor S3_CAP_REF; on failure: "ADAPT could run on a tier where S1p/S1e trigger; do not
   cut the look tag"."""
import difflib
import glob
import hashlib
import importlib.util
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import tempfile
import time
import traceback
from collections import Counter

ARGS = sys.argv[1:]


def _opt(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else None


TMPBASE = _opt("--tmp")
OLD83, OLDHT, OLDPF, HTROOT = _opt("--old83"), _opt("--oldht"), _opt("--oldpf"), _opt("--ht")
# branch pairfirst (ladder a1454a9 + tunelast 9ba301f + PAIRFIRST): section 7 also allows TUNELAST's own diff (--oldtl =
# pipeline.py at tunelast 9ba301f, against hardtier 5770828) and PAIRFIRST's own diff (--oldpd = pipeline.py of a1454a9 +
# 9ba301f, git merge-tree 783b8df; test_pairfirst.py checks that diff holds S1d's lines only); design\PAIRFIRST_BUILD_LOG.md
OLDTL, OLDPD = _opt("--oldtl"), _opt("--oldpd")
PY = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PY)
FAIL, NOTES = [], []
T0 = time.time()


def check(name, cond, info=None):
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
        if info is not None:
            print("     " + str(info)[:900])
    return cond


if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_ladder", TMPBASE)
TMP = tempfile.mkdtemp(prefix="lad_", dir=TMPBASE)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")   # never the PC's shared lock
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
import pcbr_io  # noqa: E402
import pipeline as P  # noqa: E402
import signoff as SG  # noqa: E402
import kicad_step  # noqa: E402

kicad_step.USER_CFG_WIN = False   # as in the router's own tests (test_pass1_retry, test_signoff_kicad): the check of the user's own KiCad config (JUDGE_MERGED 3.4) is off in the tests; never the user's own
if not os.path.isdir(P.HARNESS):
    sys.path.append(os.path.join(P.plat.WIN_ROOT, "harness"))
import s1_chain as S1  # noqa: E402
import s1_escape as S  # noqa: E402
import test_s1_escape as TE  # noqa: E402  (synthetic board, hand-over and fake child runner)

TH, SP, SE = "PCBR_TIER_HARD", "PCBR_S1P", "PCBR_S1E"
ALL = {TH: "1", SP: "1", SE: "1"}
MM = TE.MM
LOG = []   # the shared call log of one run: (step, argv, kw)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


FIXED_MT = 4.1e9   # 2099: the fakes' outputs' mtime, as test_pass1_retry / test_signoff_kicad (router 1b94070)


def _fix(path):
    # one fixed mtime: stage signatures (_sig: size, whole-second mtime) repeat across runs; after every attempt's start,
    # so 1b94070's S0 / S0j step records read a report as written by its attempt (kicad_step._written; before, 1.7e9:
    # every S0 step read "no_report" and ran 3 times with RETRY_WAIT_S = 10 s waits)
    os.utime(path, (FIXED_MT, FIXED_MT))


def _write(path, text):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    _fix(path)


def source_of(path):
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            if ln.startswith("SOURCE "):
                return ln.split()[1].lower()
    return None


def fnv(path):
    return pcbr_io.fnv1a64_file(path).lower()


def same(a, b):
    return bool(a) and bool(b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def items(path):
    r = pcbr_io.read_routes(path)
    return Counter([S._tkey(t) for t in r["tracks"]] + [S._vkey(v) for v in r["vias"]])


def step(cmd):
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    if len(cmd) > 1 and os.path.basename(str(cmd[1])) == "plan_planes.py":
        return "planner"
    return "pcbr " + str(cmd[1])


# ------------------------------------------------------------------------------------------------ boards
SYN = os.path.join(TMP, "synth")
os.makedirs(SYN, exist_ok=True)
BOARD = TE.synth_board(os.path.join(SYN, "board.pcbr"))
with open(BOARD, encoding="ascii") as f:
    _b = f.read()
BOARD_V0 = os.path.join(SYN, "vcap", "board.pcbr")   # nets 3 and 4 with vcap 0 (S3's vcap rerun opens them)
os.makedirs(os.path.dirname(BOARD_V0), exist_ok=True)
with open(BOARD_V0, "w", encoding="ascii", newline="\n") as f:
    f.write(_b.replace("NET 3 S3 0 -1 S", "NET 3 S3 0 0 S").replace("NET 4 S4 0 -1 S", "NET 4 S4 0 0 S"))
HT = sorted(glob.glob(os.path.join(HTROOT, "*", "board.pcbr"))) if HTROOT else []
PCBR_FAKE = os.path.join(TMP, "pcbr_fake")
ORIG = os.path.join(TMP, "orig.kicad_pcb")
with open(ORIG, "w") as f:
    f.write("(kicad_pcb)")


def esc_cfg(sigma=0, wall=0):
    k = TE.synth_handover()[0]
    return {"U1": {"slots": k["slots"], "served": k["served"], "sigma_real": sigma, "wall": wall}}


PLANES_RESID = []   # pad names fake_planes puts in the residual list (section 9, 丙-D6); empty: no residual line


def fake_planes(wd):
    """planes.routes / planes.only.txt / planes.json of the plane planner on the synthetic board: every zone pad outside
    U1 joined ('root') by one fixed track; no residual line (PLANES_RESID: those pads left unconnected)."""
    b = pcbr_io.read_board(os.path.join(wd, "board.pcbr"))
    zone = {n for n in range(1, len(b["nets"])) if b["nets"][n]["kind"] == "Z"}
    st, tracks = {}, []
    for i, p in enumerate(b["pads"]):
        if p["net"] in zone:
            if b["fps"][p["fp"]]["ref"] == "U1":
                continue
            st[S1._pad_key(b, i)] = "root"
            tracks.append({"net": p["net"], "layer": 0, "pid": 0, "width": 100000, "flags": "F",
                           "a": (p["x"], p["y"]), "b": (p["x"] + MM, p["y"])})
    _write(os.path.join(wd, "planes.only.txt"), "")
    res = [{"net": "GND", "pads": list(PLANES_RESID)}] if PLANES_RESID else []
    _write(os.path.join(wd, "planes.json"), json.dumps({"board": b["name"], "human": None, "pad_status": st,
                                                        "residual": {"nets": len(res), "list": res}, "ours": {"via_objects": 0},
                                                        "arrays": [], "balls": []}))
    pcbr_io.write_routes(os.path.join(wd, "planes.routes"),
                         {"stage": "planes", "tracks": tracks, "vias": [], "open": [], "stats": {}}, b["hash"])
    _fix(os.path.join(wd, "planes.routes"))


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Fake:
    """subprocess.run stand-in. S0 `strip` / `one` / `ref` copy the sample board; the plane planner writes fake_planes;
    `pcbr detail` writes SOURCE = the hash of the board file it read, STATs and OPEN records (`open_nets`); `pcbr opt`
    writes SOURCE = its board's hash and OPEN records (`opt_open`). Each detail / opt call notes what it read."""

    def __init__(self, sample, open_nets=(1, 2), opt_open=(1,)):
        self.sample, self.open_nets, self.opt_open = sample, open_nets, opt_open
        self.calls, self.detail, self.opt = [], [], []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        s = step(cmd)
        self.calls.append((list(cmd), dict(kw)))
        LOG.append((s, list(cmd), dict(kw)))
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
        elif s == "planner":
            fake_planes(cmd[2])
        elif s == "pcbr detail":
            tl = float(cmd[cmd.index("--time-limit") + 1])
            pre = cmd[cmd.index("--pre") + 1] if "--pre" in cmd else None
            with open(cmd[2], "rb") as f:
                tag = S._copy_tag(f.read())
            self.detail.append({"board": cmd[2], "tag": tag, "hash": fnv(cmd[2]), "pre": pre,
                                "pre_items": items(pre) if pre else None, "only": (kw.get("env") or {}).get("PCBR_ONLY"),
                                "out": cmd[3]})
            _write(cmd[3], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE detail\nSTAT seconds_work %.3f\nSTAT open_connections %d\n%sEND\n"
                   % (fnv(cmd[2]), 0.9 * tl, max(1, 60 - int(tl // 10)), "".join("OPEN %d time\n" % n for n in self.open_nets)))
        elif s == "pcbr opt":
            tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
            if os.path.exists(cmd[3]):
                self.opt.append({"board": cmd[2], "hash": fnv(cmd[2]), "in": cmd[3], "in_source": source_of(cmd[3]),
                                 "out": cmd[4]})
            _write(cmd[4], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE opt\nSTAT seconds_work %.3f\n%sEND\n"
                   % (fnv(cmd[2]), 0.9 * tl, "".join("OPEN %d open\n" % n for n in self.opt_open)))
        else:
            raise RuntimeError("unexpected subprocess %r" % (cmd,))
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


class Esc(TE.FakeRunner):
    """s1_escape.run_child stand-in (test_s1_escape's FakeRunner) writing to the shared log. mode 'none': the planner
    finds no array (rows []); 'leak': every child is refused (LeakError)."""

    def __init__(self, cfg=None, mode=None):
        TE.FakeRunner.__init__(self, cfg or {})
        self.mode = mode

    def __call__(self, cmd, env, timeout, log_path):
        names = [os.path.basename(str(c)).lower() for c in cmd]
        kind = "plan" if "plan_escape.py" in names else str(cmd[1])
        LOG.append(("s1e " + kind, list(cmd), {"env": dict(env), "timeout": timeout}))
        if self.mode == "leak":
            raise S.LeakError("test: refused")
        if self.mode == "none" and kind == "plan":
            S.leak_guard(cmd, env)
            with open(os.path.join(cmd[names.index("plan_escape.py") + 3], "rows.json"), "w") as f:
                json.dump({"summary": {}, "rows": []}, f)
            return 0, 0.01, False
        return TE.FakeRunner.__call__(self, cmd, env, timeout, log_path)


SIGN = {"n": 0, "unc": 499, "calls": []}


def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    """signoff.signoff's parameters as at router 1b94070 (where=, no ref_cache / ref_from; checked below) and its own
    verdict names (X15.2: c2_drc_clean_pipeline, all4_pipeline; the row's c2_drc_clean / all4 are bench's)"""
    k = SIGN["n"]
    SIGN["n"] += 1
    rp = routes_path or os.path.join(wd, "opt.routes")
    SIGN["calls"].append({"routes": rp, "source": source_of(rp) if os.path.exists(rp) else None, "where": where})
    LOG.append(("signoff", [rp], {}))
    unc = max(0, SIGN["unc"] - 5 * k)
    return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": unc, "c1_complete": unc == 0,
            "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": unc == 0,
            "drc_route_errors": 0, "wl_exact_mm": 100.0 + k, "vias": 3, "time_s": round((time_s or 0.0) + 1.0, 2),
            "signed": os.path.basename(rp)}


MODS = ("s1_chain", "s1_escape")


def run(mod, name, sample, env=None, unc=499, open_nets=(1, 2), opt_open=(1,), esc=None, wd_reuse=None, mods=None,
        patch=None, adapt=False):
    """run_board of `mod` with the fakes. mods: {module name: module or None (not imported before the run)}; default the
    ladder's s1_chain / s1_escape (so the patched run_child is the one used). patch: {(object, attr): value} for the run."""
    root = wd_reuse or os.path.join(TMP, name)
    wd = os.path.join(root, "boards", "b")
    fake = Fake(sample, open_nets, opt_open)
    LOG.clear()
    saved_env = dict(os.environ)
    saved_mods = {k: sys.modules.get(k) for k in MODS}
    real = (subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT, S.run_child)
    patch = dict(patch or {})
    saved_patch = {k: getattr(k[0], k[1]) for k in patch}
    for k in (TH, SP, SE):
        os.environ.pop(k, None)
    os.environ.update(env or {})
    use = {"s1_chain": S1, "s1_escape": S}
    use.update(mods or {})
    for k, m in use.items():
        if m is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = m
    subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = fake, _nolock, fake_signoff, adapt
    S.run_child = esc or Esc(esc_cfg())
    for (o, a), v in patch.items():
        setattr(o, a, v)
    SIGN.update(n=0, unc=unc, calls=[])
    err, tb, row = None, None, None
    try:
        row = mod.run_board(ORIG, wd, board_id="b", pcbr=PCBR_FAKE, threads=4, ingest=P.INGEST)
    except Exception as e:  # noqa: BLE001
        err, tb = repr(e), traceback.format_exc()
    finally:
        imported = {k: (k in sys.modules and sys.modules[k] is not use.get(k)) or (use.get(k) is None and k in sys.modules)
                    for k in MODS}
        subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT, S.run_child = real
        for (o, a), v in saved_patch.items():
            setattr(o, a, v)
        for k, m in saved_mods.items():
            if m is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = m
        os.environ.clear()
        os.environ.update(saved_env)
    jd = os.path.join(root, "judge", "b")
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    ls = lambda d: sorted(os.listdir(d)) if os.path.isdir(d) else None  # noqa: E731
    return {"row": row, "err": err, "tb": tb, "stages": rd("stages.json"), "pipe": rd("pipeline.json"),
            "rowfile": rd("row.json"), "calls": fake.calls, "detail": fake.detail, "opt": fake.opt, "log": list(LOG),
            "sign": list(SIGN["calls"]), "imported": imported, "root": root, "wd": wd, "jd": jd, "ls_wd": ls(wd),
            "ls_jd": ls(jd)}


def _sig_suffix(v):
    """a stage signature's suffix, the file signatures inside it (|s1p=<16 hex>, |s1e=...) as '*': the stage outputs
    they hash are written with the run's own mtimes"""
    return re.sub(r"=[0-9a-f]{16}", "=*", ("|" + v.split("|", 1)[1]) if "|" in v else "")


def norm(x, tags):
    """wall timings dropped ("s", "t", "seconds", *_s), run dirs replaced by a tag; a stage signature keeps its suffix"""
    if isinstance(x, dict):
        return {k: _sig_suffix(v) if (k == "sig" and isinstance(v, str)) else norm(v, tags)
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


CID_KEYS = ("call_id", "PCBR_KICAD_STEP_CHILD")
_HEX32 = re.compile(r"[0-9a-f]{32}")


def cid_tags(R):
    """Router 1b94070: every S0 / S0j KiCad step has a fresh call_id (kicad_step.new_call_id, a uuid4: 32 hex digits) on
    its record (stages / pipeline.json / row kicad_steps) and, as kicad_step's mark PCBR_KICAD_STEP_CHILD, in its
    program's env. A run's ids are named CID1, CID2, ... in order of first appearance (the calls' env, then stages.json,
    pipeline.json, row.json, the row), so two runs compare equal only when the same calls and records share an id; a
    value that is not 32 hex digits keeps its own text."""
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


def diffs(Ra, Rb, drop_env=(), drop_meta=(), drop_calls=(), drop_stages=(), drop_files=(), drop_row=()):
    tags = [(Ra["root"], "ROOT"), (Rb["root"], "ROOT")]
    out = []
    Ra, Rb = dict(Ra), dict(Rb)
    for R in (Ra, Rb):
        R["pipe"] = {k: v for k, v in (R["pipe"] or {}).items() if k not in drop_meta}
        if R["pipe"].get("stages"):
            R["pipe"]["stages"] = {k: v for k, v in R["pipe"]["stages"].items() if k not in drop_stages}
        if R["pipe"].get("log"):
            R["pipe"]["log"] = [e for e in R["pipe"]["log"] if not (isinstance(e, dict) and step(e.get("cmd") or ["", ""]) in drop_calls)]
        R["stages"] = {k: v for k, v in (R["stages"] or {}).items() if k not in drop_stages}
        for key in ("rowfile", "row"):
            if R[key]:
                R[key] = {k: v for k, v in R[key].items() if k not in drop_row}
                for f in ("pipeline", "stage_s"):
                    if isinstance(R[key].get(f), dict):
                        R[key][f] = {k: v for k, v in R[key][f].items() if k not in drop_stages}
        R["calls"] = [(c, kw) for c, kw in R["calls"] if step(c) not in drop_calls]
        R["ls_wd"] = [f for f in (R["ls_wd"] or []) if f not in drop_files]
    tags += cid_tags(Ra) + cid_tags(Rb)   # router 1b94070's call_ids, named per run (uuid4s: no clash between runs)
    ca = norm([[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in Ra["calls"]], tags)
    cb = norm([[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in Rb["calls"]], tags)
    if ca != cb:
        out.append("calls %s" % first_diff(ca, cb))
    ea = norm([{k: v for k, v in (kw.get("env") or {}).items() if k not in drop_env} for _, kw in Ra["calls"]], tags)
    eb = norm([{k: v for k, v in (kw.get("env") or {}).items() if k not in drop_env} for _, kw in Rb["calls"]], tags)
    if ea != eb:
        out.append("env %s" % first_diff(ea, eb))
    for k in ("err", "stages", "pipe", "rowfile", "row", "ls_wd", "ls_jd"):
        a_, b_ = json.loads(json.dumps(norm(Ra[k], tags))), json.loads(json.dumps(norm(Rb[k], tags)))
        if json.dumps(a_, sort_keys=True) != json.dumps(b_, sort_keys=True):
            out.append("%s %s" % (k, first_diff(a_, b_)))
    for k in ("t_det_s", "t_repair_det_s"):
        if (Ra["rowfile"] or {}).get(k) != (Rb["rowfile"] or {}).get(k):
            out.append("row." + k)
    return out


def drop(*Rs):
    for R in Rs:
        testkeep.rmtree(R["root"], ignore_errors=True)


calls_of = lambda R, verb: [(c, kw) for c, kw in R["calls"] if step(c) == verb]  # noqa: E731


def first(steps, pred):
    return next((i for i, s in enumerate(steps) if pred(s)), None)


def last(steps, pred):
    return max((i for i, s in enumerate(steps) if pred(s)), default=None)


old83 = oldht = oldpf = old_s1 = None
if OLD83:
    old83 = load("pipeline_83", OLD83)
    old83.HERE, old83.INGEST, old83.HARNESS = P.HERE, P.INGEST, P.HARNESS
if OLDHT:
    oldht = load("pipeline_ht", OLDHT)
    oldht.HERE, oldht.INGEST, oldht.HARNESS = P.HERE, P.INGEST, P.HARNESS
if OLDPF:
    old_s1 = load("s1_chain_pf", os.path.join(OLDPF, "s1_chain.py"))
    old_s1.HERE, old_s1.PLANNER = S1.HERE, S1.PLANNER
    oldpf = load("pipeline_pf", os.path.join(OLDPF, "pipeline.py"))
    oldpf.HERE, oldpf.INGEST, oldpf.HARNESS = P.HERE, P.INGEST, P.HARNESS

# ================================================================ 1. all three on
R = run(P, "on", BOARD, env=ALL)
wd = R["wd"]
real = os.path.join(wd, "board.pcbr")
h_real = fnv(real) if os.path.exists(real) else None
check("1. all on: run_board ends without an error", R["err"] is None and not (R["rowfile"] or {}).get("error"),
      (R["tb"] or (R["rowfile"] or {}).get("error")))
# the fakes as router 1b94070 has it (look tag 11-18): the sign-off's parameters, and S0's reports read as fresh
ks1 = (R["rowfile"] or {}).get("kicad_steps") or []
check("1. fakes (router 1b94070): fake_signoff takes signoff.signoff's parameters (where=, no ref_cache / ref_from); "
      "every S0 / S0j KiCad step (strip, pass1 / S0, ref / S0j) ran once, ok, its report written by that attempt; no "
      "retry in the log; each step its own 32-hex call_id",
      inspect.signature(fake_signoff) == inspect.signature(SG.signoff)
      and [(x["step"], x["where"], len(x["tries"]), x["ok"], all(t["report"] for t in x["tries"])) for x in ks1]
      == [("strip", "S0", 1, True, True), ("pass1", "S0", 1, True, True), ("ref", "S0j", 1, True, True)]
      and not any("retry" in e for e in (R["pipe"] or {}).get("log") or [] if isinstance(e, dict))
      and all(_HEX32.fullmatch(str(x.get("call_id"))) for x in ks1) and len({x.get("call_id") for x in ks1}) == len(ks1)
      and [s.get("where") for s in R["sign"]][:1] == ["S6"],
      ([(x.get("step"), x.get("where"), len(x.get("tries") or [])) for x in ks1], R["sign"][:1]))
steps = [s for s, _, _ in R["log"]]
i_s0h = first(steps, lambda s: s == "pcbr opt")   # the judge's trim is the first pcbr opt (judge dir)
s0h_ok = i_s0h is not None and same(os.path.dirname(R["log"][i_s0h][1][2]), R["jd"])
i_pl, i_e0, i_e1 = first(steps, lambda s: s == "planner"), first(steps, lambda s: s.startswith("s1e ")), last(steps, lambda s: s.startswith("s1e "))
i_d0 = first(steps, lambda s: s == "pcbr detail")
i_s5 = first([s if (s != "pcbr opt" or same(os.path.dirname(R["log"][k][1][2]), wd)) else "-" for k, s in enumerate(steps)],
             lambda s: s == "pcbr opt")
check("1. order: S0h -> S1p (planner) -> S1e (plan, realise, check-base, check) -> S3 (pcbr detail) -> S5 (pcbr opt)",
      None not in (i_s0h, i_pl, i_e0, i_d0, i_s5) and s0h_ok and i_s0h < i_pl < i_e0 <= i_e1 < i_d0 < i_s5
      and [s for s in steps if s.startswith("s1e ")] == ["s1e plan", "s1e escape", "s1e check", "s1e check"], steps)
st = R["stages"] or {}
se = st.get("S1e") or {}
ej = json.load(open(os.path.join(wd, "s1e", "escfirst.json"), encoding="utf-8")) if os.path.exists(os.path.join(wd, "s1e", "escfirst.json")) else {}
files = ej.get("files") or {}
check("1. S1e stage: ok, U1 kept, 0 time cuts; sig |s1e|s1p=...|L0; record in stages.json, pipeline.json and the row",
      se.get("ok") is True and se.get("kept") == 1 and se.get("arrays") == 1 and se.get("time_cuts") == 0
      and re.search(r"\|s1e\|s1p=[0-9a-f]+\|L0$", str(se.get("sig"))) is not None
      and "S1e" in ((R["pipe"] or {}).get("stages") or {}) and "S1e" in ((R["rowfile"] or {}).get("pipeline") or {})
      and "S1e" in ((R["rowfile"] or {}).get("stage_s") or {}), {k: se.get(k) for k in ("ok", "kept", "time_cuts", "sig", "fallback")})
check("1. pipeline.json meta['s1e'] = {hard: true, array_regions: 1, run: true}",
      (R["pipe"] or {}).get("s1e") == {"hard": True, "array_regions": 1, "run": True}, (R["pipe"] or {}).get("s1e"))
d3 = R["detail"]
pre_s3 = files.get("pre_s3")
ok_pre = False
if pre_s3 and os.path.exists(pre_s3):
    ok_pre = items(pre_s3) == items(os.path.join(wd, "planes.routes")) + items(files["kept_routes"]) \
        and sum(items(files["kept_routes"]).values()) == 8 and sum(items(os.path.join(wd, "planes.routes")).values()) == 2
check("1. pre_s3.routes = planes.routes (2 plane tracks) + escapes_kept.routes (8 escape tracks), as multisets", ok_pre)
only_s1p = S.read_only(os.path.join(wd, "s3.only.txt")) if os.path.exists(os.path.join(wd, "s3.only.txt")) else None
only_s3 = S.read_only(files["only_file"]) if files.get("only_file") else None
want_only = S.apply_only_edits(only_s1p, ej.get("only_edits"))[0] if only_s1p is not None and ej.get("only_edits") else None
ss = json.load(open(files["slots"], encoding="utf-8")) if files.get("slots") else {"slot_of": {}, "served": []}
s1p_rec = (st.get("S1p") or {}).get("only") or {}
check("1. S3's ONLY list = S1p's s3.only.txt (rules (1)-(4): %s lines) with the slot edits applied: each escaped ball "
      "replaced by its slot, the plane-served balls dropped" % (s1p_rec.get("lines"),),
      only_s3 is not None and only_s3 == want_only and all(int(s) in only_s3[TE.BALL_NETS[int(b)]] for b, s in ss["slot_of"].items())
      and not any(int(b) in v for v in only_s3.values() for b in ss["slot_of"]) and len(ss["slot_of"]) == 8
      and not any(ball in only_s3.get(net, []) for net, ball in ss["served"]) and s1p_rec.get("lines", {}).get("1") == 8,
      (only_s3, want_only))
check("1. one S3 run: on the copy s1e/board_s3.pcbr (tag base = board.pcbr's hash), --pre pre_s3.routes, PCBR_ONLY = "
      "s1e/s3.only.txt",
      len(d3) == 1 and same(d3[0]["board"], files.get("s3_board"))
      and (d3[0]["tag"] or {}).get("base") == h_real and same(d3[0]["pre"], pre_s3) and same(d3[0]["only"], files.get("only_file")),
      d3)
rs = (R["pipe"] or {}).get("s1e_restore") or []
check("1. restore_source after S3: detail.routes SOURCE = board.pcbr's hash (meta s1e_restore: one, changed)",
      os.path.exists(os.path.join(wd, "detail.routes")) and source_of(os.path.join(wd, "detail.routes")) == h_real
      and len(rs) == 1 and rs[0]["changed"] and rs[0]["routes"] == "detail.routes" and rs[0]["board"] == "board.pcbr", rs)
o5 = [o for o in R["opt"] if same(os.path.dirname(o["board"]), wd)]
check("1. S5 reads the real board.pcbr, and the detail.routes it gets carries the real board's hash",
      len(o5) >= 1 and same(o5[0]["board"], real) and o5[0]["in_source"] == h_real == o5[0]["hash"], o5)
check("1. no pcbr opt and no sign-off ever sees the copy; every signed routes file carries the real board's hash",
      all(not os.path.basename(o["board"]).endswith("_s3.pcbr") for o in R["opt"]) and R["sign"]
      and all(s["source"] == h_real for s in R["sign"]), R["sign"])
rf = R["rowfile"] or {}
tb = sum(((st.get(k) or {}).get("s") or 0.0) for k in ("S0", "S1p", "S1e", "S3", "S5"))
check("1. the row: s1e_open_slot_nets {s3: [1, 2], s5: [1]} (OPEN nets carrying kept escape copper); time_s includes S1e",
      rf.get("s1e_open_slot_nets") == {"s3": [1, 2], "s5": [1]} and abs((rf.get("time_s") or 0) - round(tb + 1.0, 2)) <= 0.02,
      (rf.get("s1e_open_slot_nets"), rf.get("time_s"), tb))
check("1. S3's signature carries |s1p=... then |s1e=... before |L0; S3 stage ok", re.search(
    r"\|hard\|s1p=[0-9a-f]+\|s1e=[0-9a-f]+\|L0$", str((st.get("S3") or {}).get("sig"))) is not None and (st.get("S3") or {}).get("ok"),
    (st.get("S3") or {}).get("sig"))
kids = (st.get("S1e") or {}).get("children") or []
check("1. P14: the S1e record lists each child (plan, escape, check-base, check) with its argv and env key names only; "
      "wall_stops 0, time_cuts 0",
      [x["step"] for x in kids] == ["plan", "realise", "check-base", "check"]
      and all(set(x) == {"ref", "step", "argv", "env_keys"} for x in kids)
      and [x["argv"] for x in kids] == [[str(a) for a in x[1]] for x in R["log"] if x[0].startswith("s1e ")]
      and (st.get("S1e") or {}).get("wall_stops") == 0, [x.get("step") for x in kids])
R_on = R
# 乙-3: the leak check with the keys really set in the parent environment (pipeline: _env_rust -> run_stage -> child_env)
LEAKS = {"PCBR_HUMAN_REF": "1", "PCBR_ESC_A17": "1", "PCBR_TARGETS": "x", "PCBR_JUDGE_EXTRAS": "1",
         "PCBR_ROLE_HUMAN": "1", "MY_VERDICT": "1"}


def leak_keys(keys):
    return sorted(k for k in keys if k.upper() in LEAKS or any(w in k.upper() for w in
                                                               ("HUMAN", "JUDGE", "EXCESS", "ALL4", "VERDICT", "TARGETS", "ESC_A17")))


RL = run(P, "leak", BOARD, env=dict(ALL, **LEAKS))
sel = (RL["stages"] or {}).get("S1e") or {}
ecl = [x for x in RL["log"] if x[0].startswith("s1e ")]
pl = calls_of(RL, "planner")
bad_env = [(x[0], leak_keys(x[2]["env"])) for x in ecl if leak_keys(x[2]["env"])]
bad_rec = [(x["step"], leak_keys(x["env_keys"])) for x in (sel.get("children") or []) if leak_keys(x["env_keys"])]
check("1. leak (乙-3): PCBR_HUMAN_REF, PCBR_ESC_A17, PCBR_TARGETS, PCBR_JUDGE_EXTRAS, PCBR_ROLE_HUMAN and MY_VERDICT set in "
      "the parent env: the stage runs (no LeakError, U1 kept), no S1e child gets any of them (the children's env and the "
      "record's env_keys), every planner step is `run`, no --judge-dir; the S1p planner gets neither PCBR_HUMAN_REF nor "
      "PCBR_ESC_A17",
      RL["err"] is None and sel.get("ok") is True and sel.get("kept") == 1 and len(ecl) == 4 and not bad_env and not bad_rec
      and len(sel.get("children") or []) == 4 and all(x[1][3] == "run" for x in ecl if x[0] == "s1e plan")
      and not any("--judge-dir" in x[1] for x in ecl) and len(pl) == 1
      and not ({"PCBR_HUMAN_REF", "PCBR_ESC_A17"} & {k.upper() for k in pl[0][1]["env"]}),
      (RL["tb"], sel.get("fallback"), bad_env[:2], bad_rec[:2]))
drop(RL)

# ================================================================ 2. vcap rerun
R = run(P, "vcap", BOARD_V0, env=ALL, open_nets=(3, 4))
wd = R["wd"]
bv = os.path.join(wd, "board_v.pcbr")
d3 = R["detail"]
rs = (R["pipe"] or {}).get("s1e_restore") or []
o5 = [o for o in R["opt"] if same(os.path.dirname(o["board"]), wd)]
ok2 = (R["err"] is None and len(d3) == 2 and os.path.basename(d3[0]["board"]) == "board_s3.pcbr"
       and os.path.basename(d3[1]["board"]) == "board_v_s3.pcbr" and os.path.exists(bv)
       and (d3[1]["tag"] or {}).get("base") == fnv(bv) != fnv(os.path.join(wd, "board.pcbr"))
       and d3[1]["pre"] == d3[0]["pre"] and d3[1]["only"] == d3[0]["only"]
       and S.strip_copy(open(d3[1]["board"], "rb").read()) == open(bv, "rb").read())
check("2. vcap rerun: its copy board_v_s3.pcbr is made from board_v.pcbr (tag base = board_v's hash, strips to it), "
      "same --pre and PCBR_ONLY", ok2, (R["tb"], d3))
check("2. vcap rerun: detail_strict.routes restored to board.pcbr, detail.routes to board_v.pcbr; S5 reads board_v.pcbr "
      "and gets routes of its hash; the sign-off too",
      len(rs) == 2 and [x["board"] for x in rs] == ["board.pcbr", "board_v.pcbr"]
      and source_of(os.path.join(wd, "detail_strict.routes")) == fnv(os.path.join(wd, "board.pcbr"))
      and source_of(os.path.join(wd, "detail.routes")) == fnv(bv) and o5 and os.path.basename(o5[0]["board"]) == "board_v.pcbr"
      and o5[0]["in_source"] == fnv(bv) and all(s["source"] == fnv(bv) for s in R["sign"])
      and (R["stages"]["S3"].get("board_file") or "").endswith("board_v.pcbr"), (rs, o5, R["sign"]))
drop(R)

# ================================================================ 3. fallbacks
R_ref = run(P, "ref_pf", BOARD, env={TH: "1", SP: "1"})   # the switch-off arm of S1e (HARDTIER + PLANEFIRST)
check("3. reference run (HARDTIER + PLANEFIRST, S1e off) ends without an error", R_ref["err"] is None, R_ref["tb"])
DROP_E = dict(drop_env=(SE,), drop_meta=("s1e",), drop_stages=("S1e",), drop_files=("s1e",))
for nm, kw, want in (("sigma", {"esc": Esc(esc_cfg(sigma=1))}, ("kept", 0)),
                     ("leak", {"esc": Esc(esc_cfg(), mode="leak")}, ("fallback", "stage error"))):
    R = run(P, "fb_" + nm, BOARD, env=ALL, **kw)
    se = (R["stages"] or {}).get("S1e") or {}
    d = diffs(R_ref, R, **DROP_E)
    k_, v_ = want
    cond = (se.get(k_) == v_) if k_ == "kept" else str(se.get(k_) or "").startswith(v_)
    check("3. S1e %s: stage %s (%s); every call, argv, env, stage, row and file as the switch-off arm" % (
        nm, "ok, nothing kept" if nm == "sigma" else "not ok", "%s=%s" % (k_, se.get(k_))),
        not d and cond and "s1e_open_slot_nets" not in (R["rowfile"] or {}), (d, se))
    drop(R)
# 甲-1 through the pipeline: a wall stop in the stage's realisation marks U1 (time cut "wall"), the keep stands
R = run(P, "fb_wall", BOARD, env=ALL, esc=Esc(esc_cfg(wall=1)))
se = (R["stages"] or {}).get("S1e") or {}
pa = (se.get("per_array") or [{}])[0]
check("3. S1e wall stop (甲-1): U1 kept as before and marked (reasons [wall], time_cut); stages.json S1e time_cuts 1, "
      "time_cut_arrays [U1], wall_stops 1; S3 still reads the copy with pre_s3.routes",
      R["err"] is None and se.get("kept") == 1 and se.get("time_cuts") == 1 and se.get("time_cut_arrays") == ["U1"]
      and se.get("wall_stops") == 1 and pa.get("reasons") == ["wall"] and pa.get("wall_realise") == 1 and pa.get("time_cut")
      and len(R["detail"]) == 1 and os.path.basename(R["detail"][0]["board"]) == "board_s3.pcbr", (se, R["tb"]))
drop(R)
for nm, attr, msg in (("copy", "copy_for", "S1e: no S3 copy"), ("restore", "restore_source", "S1e: detail.routes not restored")):
    def boom(*a, **k):
        raise S.SourceError("test")
    R = run(P, "fb_" + nm, BOARD, env=ALL, patch={(S, attr): boom})
    s3 = (R["stages"] or {}).get("S3") or {}
    rf = R["rowfile"] or {}
    o5 = [o for o in R["opt"] if same(os.path.dirname(o["board"]), R["wd"])]
    check("3. S3 %s error: S3 not ok (s1e_error), the row's error names it; no S5, no sign-off" % nm,
          s3.get("ok") is False and str(s3.get("s1e_error", "")).startswith(msg) and msg in str(rf.get("error"))
          and not o5 and not R["sign"], (s3, rf.get("error"), R["tb"]))
    drop(R)

# ================================================================ 4. resume and switch flips
R1 = run(P, "res", BOARD, env=ALL)
R2 = run(P, "res", BOARD, env=ALL, wd_reuse=R1["root"])
tg = [(R1["root"], "ROOT")]
check("4. resume (all on, same work dir): no subprocess call and no S1e child at all; the same stages and row",
      not [s for s, _, _ in R2["log"] if s != "signoff"] and R2["stages"] == R1["stages"]
      and json.dumps(norm(R2["rowfile"], tg), sort_keys=True) == json.dumps(norm(R1["rowfile"], tg), sort_keys=True),
      [s for s, _, _ in R2["log"]])
R3 = run(P, "res", BOARD, env={TH: "1", SP: "1"}, wd_reuse=R1["root"], mods={"s1_escape": None})
d3 = R3["detail"]
check("4. S1e flipped off in that work dir: S3 runs again on board.pcbr with planes.routes / s3.only.txt; no S1e child",
      len(d3) == 1 and os.path.basename(d3[0]["board"]) == "board.pcbr" and os.path.basename(d3[0]["pre"]) == "planes.routes"
      and os.path.basename(d3[0]["only"]) == "s3.only.txt" and same(os.path.dirname(d3[0]["only"]), R3["wd"])
      and not any(s.startswith("s1e") for s, _, _ in R3["log"]), d3)
rf3 = R3["rowfile"] or {}
check("4. and its row (乙-2): no s1e_open_slot_nets, no pipeline.S1e, no stage_s.S1e (the stale stages.json record is not "
      "this row's); s1_escape not imported",
      R3["err"] is None and "s1e_open_slot_nets" not in rf3 and "S1e" not in (rf3.get("pipeline") or {})
      and "S1e" not in (rf3.get("stage_s") or {}) and "S1e" in (R3["stages"] or {}) and not R3["imported"]["s1_escape"],
      (sorted(rf3.get("pipeline") or {}), rf3.get("s1e_open_slot_nets"), R3["imported"]))
R4 = run(P, "res", BOARD, env=ALL, wd_reuse=R1["root"])
d4 = R4["detail"]
rf4 = R4["rowfile"] or {}
check("4. and on again: S1e fresh (no child), S3 runs again on the copy with pre_s3.routes; the row carries S1e and "
      "s1e_open_slot_nets again",
      not any(s.startswith("s1e") for s, _, _ in R4["log"]) and len(d4) == 1
      and os.path.basename(d4[0]["board"]) == "board_s3.pcbr" and os.path.basename(d4[0]["pre"]) == "pre_s3.routes"
      and source_of(os.path.join(R4["wd"], "detail.routes")) == fnv(os.path.join(R4["wd"], "board.pcbr"))
      and "S1e" in (rf4.get("pipeline") or {}) and rf4.get("s1e_open_slot_nets") == {"s3": [1, 2], "s5": [1]}, d4)
drop(R1)

# ================================================================ 5. each switch alone
# HARDTIER alone vs hardtier's own pipeline.py
if oldht is not None:
    bad = []
    for nm, smp, kw in [("syn", BOARD, {}), ("syn_v", BOARD_V0, {"open_nets": (3, 4)}), ("syn_rep", BOARD, {"unc": 12})] + \
            [("ht%d" % i, p_, {}) for i, p_ in enumerate(HT[::12])]:
        Ro = run(oldht, "hto_" + nm, smp, env={TH: "1"}, mods={"s1_chain": None, "s1_escape": None})
        Rn = run(P, "htn_" + nm, smp, env={TH: "1"}, mods={"s1_chain": None, "s1_escape": None})
        d = diffs(Ro, Rn)
        if d or Ro["err"] or any(Rn["imported"].values()) or (Rn["pipe"] or {}).get("tier") != "hard":
            bad.append((nm, d, Ro["err"], Rn["imported"], (Rn["pipe"] or {}).get("tier")))
        drop(Ro, Rn)
    check("5. HARDTIER alone (PCBR_TIER_HARD=1): run_board = hardtier 5770828's (on 1b94070, --oldht) on the synthetic "
          "board (strict, vcap rerun, repair loop) and %d HT boards; tier hard; s1_chain / s1_escape not imported"
          % len(HT[::12]), not bad, bad[:3])
# PLANEFIRST alone (it needs the hard tier) vs planefirst's pipeline.py + s1_chain.py
if oldpf is not None:
    env_pf = {TH: "1", SP: "1"}
    Ro = run(oldpf, "pfo", BOARD, env=env_pf, mods={"s1_chain": old_s1, "s1_escape": None})
    Rn = run(P, "pfn", BOARD, env=env_pf, mods={"s1_escape": None})
    tg = [(Ro["root"], "ROOT"), (Rn["root"], "ROOT")]
    why = []
    if Ro["err"] or Rn["err"]:
        why.append(("err", Ro["err"], Rn["err"]))
    s1o, s1n = norm((Ro["stages"] or {}).get("S1p"), tg), norm((Rn["stages"] or {}).get("S1p"), tg)
    if s1o != s1n or not s1n:
        why.append(("S1p", first_diff(s1o, s1n)))
    if norm(calls_of(Ro, "planner"), tg) != norm(calls_of(Rn, "planner"), tg):
        why.append("planner call")
    rb_ = lambda p_: open(p_, "rb").read() if os.path.exists(p_) else None  # noqa: E731
    for f_ in ("planes.routes", "planes.only.txt", "planes.json", "s3.only.txt"):
        if rb_(os.path.join(Ro["wd"], f_)) is None or rb_(os.path.join(Ro["wd"], f_)) != rb_(os.path.join(Rn["wd"], f_)):
            why.append(f_)
    tail = lambda R_: [norm([c[c.index("--time-limit") + 2:], kw["env"].get("PCBR_ONLY")], [(R_["root"], "ROOT")])  # noqa: E731
                       for c, kw in calls_of(R_, "pcbr detail")]
    if tail(Ro) != tail(Rn) or not tail(Rn):
        why.append(("detail args", tail(Ro), tail(Rn)))
    if Rn["imported"]["s1_escape"]:
        why.append("s1_escape imported")
    rest = diffs(Ro, Rn)
    check("5. PLANEFIRST alone (PCBR_S1P=1 with PCBR_TIER_HARD=1, its trigger): the S1p stage record, the planner call, "
          "planes.routes / planes.only.txt / planes.json / s3.only.txt and every pcbr detail's --pre / PCBR_ONLY = "
          "the merged planefirst head's (76c29f7 on 1b94070, --oldpf); s1_escape not imported", not why, why)
    NOTES.append("5. PLANEFIRST alone vs the merged planefirst head (--oldpf), the remaining differences are the tier's (by design: the "
                 "ladder's tier is 'hard', planefirst's 'medium'): tier %s / %s; first: %s" % (
                     (Ro["pipe"] or {}).get("tier"), (Rn["pipe"] or {}).get("tier"), rest[:2]))
    drop(Ro, Rn)
# ESCFIRST alone (with the hard tier, its trigger) vs the stand-alone module
R = run(P, "e_alone", BOARD, env={TH: "1", SE: "1"}, mods={"s1_chain": None})
wd = R["wd"]
ej = json.load(open(os.path.join(wd, "s1e", "escfirst.json"), encoding="utf-8")) if os.path.exists(os.path.join(wd, "s1e", "escfirst.json")) else {}
w2 = os.path.join(TMP, "e_mod", "b")
os.makedirs(w2, exist_ok=True)
shutil.copyfile(os.path.join(wd, "board.pcbr"), os.path.join(w2, "board.pcbr"))
saved_rc = S.run_child
S.run_child = Esc(esc_cfg())
try:
    res = S.run_escfirst(w2, pre=None, only=None, exe=PCBR_FAKE, out_dir=os.path.join(w2, "s1e"), env=P._env_rust())
finally:
    S.run_child = saved_rc
eqf = []
for f_ in ("escapes_kept.routes", "board_s3.pcbr", "s3.only.txt", "slots.json"):
    a_, b_ = os.path.join(wd, "s1e", f_), os.path.join(w2, "s1e", f_)
    eqf.append(os.path.exists(a_) and os.path.exists(b_) and open(a_, "rb").read() == open(b_, "rb").read())
ra, rb = ej.get("record") or {}, res["record"]
keyf = lambda r: [(a["ref"], a["kept"], a["reasons"], a["sigma"], a["new_viol"], a["slots"], a["served"]) for a in r.get("per_array", [])]  # noqa: E731
d3 = R["detail"]
check("5. ESCFIRST alone (PCBR_S1E=1 with PCBR_TIER_HARD=1): S1e = the stand-alone run_escfirst on the same board and "
      "fake children (escapes_kept.routes, board_s3.pcbr, s3.only.txt, slots.json byte for byte; per-array rows); S3 on "
      "the copy with --pre pre_s3.routes = the kept escapes only and PCBR_ONLY = s1e/s3.only.txt (the full list with the "
      "edits); s1_chain not imported",
      R["err"] is None and all(eqf) and keyf(ra) == keyf(rb) and ra.get("kept") == 1 and len(d3) == 1
      and os.path.basename(d3[0]["board"]) == "board_s3.pcbr"
      and d3[0]["pre_items"] == items(os.path.join(wd, "s1e", "escapes_kept.routes"))
      and same(d3[0]["only"], os.path.join(wd, "s1e", "s3.only.txt"))
      and S.read_only(d3[0]["only"]) == S.apply_only_edits(S.only_full(S.scan_board(os.path.join(wd, "board.pcbr"))), ej["only_edits"])[0]
      and not R["imported"]["s1_chain"], (R["tb"], eqf, keyf(ra), keyf(rb), d3))
drop(R)

# ================================================================ 6. off
if old83 is not None:
    samples = [("syn", BOARD), ("syn_v", BOARD_V0)] + [(os.path.basename(os.path.dirname(p_)), p_) for p_ in HT[::5]]
    bad6, bad6b, bad6c, bad6d, imp = [], [], [], [], []
    print("     6. off identity on %d boards (synthetic 2, HT %d)" % (len(samples), len(samples) - 2), flush=True)
    for nm, smp in samples:
        kw = {"open_nets": (3, 4)} if nm == "syn_v" else {}
        none = {"s1_chain": None, "s1_escape": None}
        Ro = run(old83, "o_" + nm, smp, mods=none, **kw)
        Rn = run(P, "n_" + nm, smp, mods=none, **kw)
        d = diffs(Ro, Rn)
        if d or Ro["err"]:
            bad6.append((nm, d, Ro["err"]))
        if any(Rn["imported"].values()):
            imp.append((nm, Rn["imported"]))
        for v in ("0", "true", ""):
            Rv = run(P, "v_" + nm, smp, env={SE: v, SP: v}, mods=none, **kw)
            d = diffs(Ro, Rv, drop_env=(SE, SP))
            if d or any(Rv["imported"].values()):
                bad6b.append((nm, v, d, Rv["imported"]))
            drop(Rv)
        Rw = run(P, "w_" + nm, smp, env={SE: "1"}, **kw)   # on, but no hard tier: trigger false
        d = diffs(Ro, Rw, drop_env=(SE,), drop_meta=("s1e",))
        if (Rw["pipe"] or {}).get("s1e") != {"hard": False, "array_regions": None, "run": False}:
            d.append("meta s1e %s" % (Rw["pipe"] or {}).get("s1e"))
        if d:
            bad6c.append((nm, d))
        drop(Rw)
        if nm != "syn_v":   # on the hard tier, no array escaped (the planner finds none): as HARDTIER alone
            Rh = run(P, "h_" + nm, smp, env={TH: "1"}, mods=none, **kw)
            Re = run(P, "e_" + nm, smp, env={TH: "1", SE: "1"}, esc=Esc(mode="none"), **kw)
            se = (Re["stages"] or {}).get("S1e") or {}
            d = diffs(Rh, Re, **DROP_E)
            narr = len(S.array_units(S.scan_board(os.path.join(Re["wd"], "board.pcbr")))) if os.path.exists(os.path.join(Re["wd"], "board.pcbr")) else -1
            if not (se.get("ok") and se.get("kept") == 0 and se.get("arrays") == narr > 0 and se.get("time_cuts") == 0
                    and [s for s, _, _ in Re["log"] if s.startswith("s1e")] == ["s1e plan"] * narr):
                d.append("stage %s" % {k: se.get(k) for k in ("ok", "kept", "arrays", "time_cuts", "fallback")})
            if d:
                bad6d.append((nm, d))
            drop(Rh, Re)
        drop(Ro, Rn)
    check("6. off (PCBR_TIER_HARD, PCBR_S1P, PCBR_S1E unset): run_board = 1b94070's on %d boards (synthetic, its vcap "
          "rerun, HT): argv, timeouts, env of every call, stages.json, pipeline.json, row.json, files" % len(samples), not bad6, bad6[:3])
    check("6. off: s1_chain and s1_escape never imported", not imp, imp)
    check("6. PCBR_S1E / PCBR_S1P '0', 'true', '': the same, env aside; nothing imported", not bad6b, bad6b[:3])
    check("6. PCBR_S1E=1 without the hard tier: as 1b94070, env and meta['s1e'] = {hard: false, run: false} aside", not bad6c, bad6c[:3])
    check("6. PCBR_S1E=1 on the hard tier, no array escaped: S1e ok, 0 kept, one planner call per array; every other call, "
          "env, stage, row and file as HARDTIER alone", not bad6d, bad6d[:3])

# ================================================================ 7. source
src = open(os.path.join(PY, "pipeline.py"), encoding="utf-8").read()
if old83 is not None:
    check("7. STAGES unchanged (S1p / S1e are records, not STAGES entries)", P.STAGES == old83.STAGES == ["S0", "S0j", "S0h", "S3", "S5", "S6"])
if OLD83 and OLDHT and OLDPF:
    a83 = open(OLD83, encoding="utf-8").read().splitlines()
    aht = open(OLDHT, encoding="utf-8").read().splitlines()
    apf = open(os.path.join(OLDPF, "pipeline.py"), encoding="utf-8").read().splitlines()
    bl = src.splitlines()

    def plusminus(a, b):
        add, rem = Counter(), Counter()
        for ln in difflib.unified_diff(a, b, lineterm="", n=0):
            if ln.startswith("+++") or ln.startswith("---") or ln.startswith("@@"):
                continue
            (add if ln.startswith("+") else rem)[ln[1:]] += 1
        return add, rem
    ht_add, ht_rem = plusminus(a83, aht)
    pf_add, pf_rem = plusminus(a83, apf)
    tl_add, tl_rem = plusminus(aht, open(OLDTL, encoding="utf-8").read().splitlines()) if OLDTL else (Counter(), Counter())
    add, rem = plusminus(apf, bl)
    add, rem = add - tl_add, rem - tl_rem   # pairfirst branch: TUNELAST's own lines (tunelast 9ba301f vs hardtier 5770828)
    if OLDPD:   # pairfirst branch: PAIRFIRST's own lines (vs a1454a9 + 9ba301f; test_pairfirst checks they are S1d's only)
        pd_add, pd_rem = plusminus(open(OLDPD, encoding="utf-8").read().splitlines(), bl)
        add, rem = add - pd_add, rem - pd_rem
    i0 = next(k for k, x in enumerate(bl) if "# ---- S1e ESCFIRST" in x)
    i1 = next(k for k, x in enumerate(bl) if "# ---- S3 detail" in x)
    eblock = Counter(bl[i0:i1])
    ESC = ("s1e", "S1e", "s1_escape", "ESCFIRST", "s3_argv", "s3_env", "_s3_board", "_s3_source", '"detail", b3,',
           '"detail", bv3,')
    left_add = Counter({x: n for x, n in (add - ht_add - eblock).items() if not any(t in x for t in ESC)})
    # sig3: hardtier's and planefirst's edits of one line (the only conflict), and `elif not ok:` after ESCFIRST's `bad`
    left_add -= Counter({'        sig3 = (_sig([pcbr, board_file]) + ("|adapt" if S3_ADAPT and S3_CAP_REF.get(tier) else "") + ("|hard" if tier == "hard" else "")': 1,
                         "            elif not ok:": 1, "        # open repair skips nets with fixed copper, opt\\mod.rs:241-244)": 1})
    # ADAPT's adaptive call back to its 83cada5 text (LADDER C3-4): planefirst's two plumbed lines out, 83cada5's two in
    i_a0 = next(k for k, x in enumerate(a83) if "if ok and S3_ADAPT and S3_CAP_REF.get(tier) and _open_time" in x)
    i_a1 = next(k for k, x in enumerate(a83) if k > i_a0 and x.strip() == "if bs3:")
    left_add -= Counter(a83[i_a0:i_a1])
    # and S1p's comment says so (C3-4): planefirst's one line on "every `pcbr detail` run" -> the strict and vcap runs + ADAPT
    left_add -= Counter({"    # S3's strict run and its vcap rerun then get that copper (--pre planes.routes, flag F) and PCBR_ONLY=s3.only.txt.": 1,
                         '    # (ADAPT\'s adaptive runs stay as at 83cada5: they never run on the hard tier, S3_CAP_REF["hard"] = 0; LADDER C3-4.)': 1})
    left_rem = Counter({x: n for x, n in (rem - ht_rem).items()
                        if not ((x in pf_add and ('"detail"' in x or "_run_router(" in x or "s1p" in x or "sig3 =" in x))
                                or 'cmd = [pcbr, "detail", ' in x)})   # the S3 calls ESCFIRST re-plumbed
    left_rem -= Counter({"            if not ok:": 1,
                         "    # Every `pcbr detail` run of the board then gets that copper (--pre planes.routes, flag F) and PCBR_ONLY=s3.only.txt.": 1})
    check("7. pipeline.py = planefirst's (bd60443 = b53a77e = 76c29f7 for this file; on 1b94070) + hardtier's own diff (vs 1b94070) + ESCFIRST's lines (the S1e block, the "
          "S3 calls' plumbing, the S3 error lines, the row's s1e_open_slot_nets) + the merged sig3 + ADAPT's block at 83cada5 (= 1b94070's) "
          "and S1p's comment on it (C3-4); nothing else "
          "(%d lines added, %d removed vs planefirst)" % (sum(add.values()), sum(rem.values())),
          not +left_add and not +left_rem, (list((+left_add).items())[:5], list((+left_rem).items())[:5]))
    hb = [x for x in bl if "def _board_tier" in x]
    check("7. one hard-tier definition: pipeline._board_tier (hardtier's); s1_chain.is_hard_tier returns tier == 'hard', no "
          "copy of the 1656-pad rule in s1_chain.py; s1_escape.triggers reads the same tier",
          len(hb) == 1 and "HARD_PADS" not in open(os.path.join(PY, "s1_chain.py"), encoding="utf-8").read()
          and S1.is_hard_tier(None, 99999, 8, "medium") is False and S1.is_hard_tier(None, 0, 0, "hard") is True
          and S.triggers(BOARD, "medium") == (False, {"hard": False, "array_regions": None, "run": False}))
esrc = open(os.path.join(PY, "s1_escape.py"), encoding="utf-8").read()
check("7. s1_escape.py imports nothing from groups_first.py",
      not re.search(r"^\s*(import|from)\s+groups_first", esrc, re.M) and "groups_first." not in esrc.replace("groups_first.py", ""))
i_p, i_e, i_3 = src.find("# ---- S1p PLANEFIRST"), src.find("# ---- S1e ESCFIRST"), src.find("# ---- S3 detail")
check("7. one guarded S1e block, after S1p and before S3; the strict and the vcap pcbr detail call read _s3_board(...) "
      "and are followed by _s3_source(...); ADAPT's adaptive call has neither (C3-4); S5's pcbr opt reads board_file",
      0 < i_p < i_e < i_3 and src.count('os.environ.get("PCBR_S1E", "").strip() == "1"') == 1
      and src.count('"detail", b3,') == 1 and src.count('"detail", bv3,') == 1 and "bx3" not in src
      and src.count("_s3_source(") == 3 and src.count("_s3_board(") == 3
      and 'cmd = [pcbr, "opt", board_file, p("detail.routes"), p("opt.routes")' in src)

# ================================================================ 8. ADAPT's block (audit check 3, C3-4)
if OLD83:
    s83 = open(OLD83, encoding="utf-8").read()

    def adapt_block(s):
        i = s.index("            if ok and S3_ADAPT and S3_CAP_REF.get(tier) and _open_time")
        return s[i:s.index("            if bs3:", i)]
    # look tag: --old83 is the base 1b94070 now; 83cada5's block is pinned by its sha256 (2558 characters, taken from
    # 83cada5's pipeline.py), so the check still says 83cada5's text, and the base's block must be the same
    ADAPT_83CADA5_SHA256 = "158db818c6bdc74030bcf93073fc10f9b4234a686f6f8fb416e51a8bfb2af7c1"
    check("8. ADAPT's guarded block (`if ok and S3_ADAPT and S3_CAP_REF.get(tier) ...` up to `if bs3:`) is 83cada5's "
          "byte for byte (sha256) and the base's (1b94070, --old83); nothing of S1p or S1e is routed into it",
          hashlib.sha256(adapt_block(src).encode("utf-8")).hexdigest() == ADAPT_83CADA5_SHA256
          and adapt_block(src) == adapt_block(s83)
          and not any(t in adapt_block(src) for t in ("s1p", "s1e", "s3_argv", "s3_env", "_s3_board", "_s3_source")))
# (1) with S1p / S1e on, the adaptive block never runs: they trigger only on hard boards, where S3_CAP_REF["hard"] = 0
bad8 = []
for nm, env in (("all", ALL), ("s1p", {TH: "1", SP: "1"}), ("s1e", {TH: "1", SE: "1"})):
    R = run(P, "ad_" + nm, BOARD, env=env, adapt=True)
    s3 = (R["stages"] or {}).get("S3") or {}
    xs = [c for c, _ in calls_of(R, "pcbr detail") if "detail_x" in os.path.basename(str(c[3]))]
    if R["err"] or xs or "s3_adapt" in s3 or "|adapt" in str(s3.get("sig")) or (R["pipe"] or {}).get("tier") != "hard" \
            or not (((R["stages"] or {}).get("S1p") or {}).get("ok") or ((R["stages"] or {}).get("S1e") or {}).get("ok")):
        bad8.append((nm, R["err"], len(xs), s3.get("sig")))
    drop(R)
check("8. PCBR_S3_ADAPT on, with S1p and S1e / S1p / S1e on a hard board (S1p / S1e ran): no adaptive run, no s3_adapt, "
      "no |adapt in sig3", not bad8, bad8)
# and on a small board (where ADAPT runs) the switches change nothing: S1p / S1e do not trigger, the adaptive runs are
# the base's (1b94070's) call for call
PW = sorted(glob.glob(os.path.join(r"C:\Users\notin\pcb-route-data\runs", "t2r_full_boards_pull_1116", "x",
                                   "pw679_9c73490_T2R_off", "boards", "*", "board.pcbr")))
small = [p_ for p_ in PW[:40] if P._board_tier(p_, *P._count_pads(p_)) == "small"][:2]
if old83 is not None and small:
    bad8b, nx = [], 0
    for i, smp in enumerate(small):
        Ro = run(old83, "ado%d" % i, smp, adapt=True, mods={"s1_chain": None, "s1_escape": None})
        Rn = run(P, "adn%d" % i, smp, env=ALL, adapt=True)
        d = diffs(Ro, Rn, drop_env=(TH, SP, SE), drop_meta=("s1p", "s1e", "hard_tier"))
        xs = [c for c, _ in calls_of(Rn, "pcbr detail") if "detail_x" in os.path.basename(str(c[3]))]
        nx += len(xs)
        if d or Ro["err"] or any("--pre" in c for c in xs):
            bad8b.append((i, d, Ro["err"]))
        drop(Ro, Rn)
    check("8. small boards (%d), PCBR_S3_ADAPT and all three switches on: S1p / S1e do not trigger and every call "
          "(%d adaptive runs) is 1b94070's; no adaptive run gets --pre" % (len(small), nx), not bad8b and nx > 0, bad8b[:2])

# ================================================================ 9. D6 / F1 (LADDER diff check 丙-D6, 丙-F1; director 11-18 18:3x / 19:4x)
# 丙-D6 / 丙-F1 through the pipeline: the planner leaves J1.9 and R1.1 unconnected, so S1p lists GND whole (no
# anchor); S1e's served drops would leave GND as J1.9 + R1.1 with no verified pad. 丙-F1: GND alone gets S1p's line
# back (its 6 drops reverted, the served balls' escape copper stays in pre); U1 stays kept, the signal slots and the
# whole hand-over stay: S3 on the copy with pre_s3 and S1e's list (signal nets slotted, GND = S1p's whole line)
PLANES_RESID[:] = ["J1.9", "R1.1"]
try:
    R9 = run(P, "d6", BOARD, env=ALL)
    R9p = run(P, "d6p", BOARD, env={TH: "1", SP: "1"})
finally:
    PLANES_RESID[:] = []
se9 = (R9["stages"] or {}).get("S1e") or {}
d9 = R9["detail"]
w9 = R9["wd"]
b9 = pcbr_io.read_board(os.path.join(w9, "board.pcbr"))
only9 = S.read_only(os.path.join(w9, "s3.only.txt"))
gnd9 = [i for i, p in enumerate(b9["pads"]) if p["net"] == 9]
u1gnd9 = [i for i in gnd9 if b9["fps"][b9["pads"][i]["fp"]]["ref"] == "U1"]
p_ej9 = os.path.join(w9, "s1e", "escfirst.json")
ej9 = json.load(open(p_ej9, encoding="utf-8")) if os.path.exists(p_ej9) else {}
f9 = ej9.get("files") or {}
s3_9 = S.read_only(f9["only_file"]) if f9.get("only_file") else None
want9 = S.apply_only_edits(only9, ej9["only_edits"])[0] if ej9.get("only_edits") else None
rev9 = ej9.get("only_edits_reverted") or {}
check("9. 丙-D6 / 丙-F1 in the pipeline: S1p lists GND whole (J1.9, R1.1 in the residual list), = PLANEFIRST alone's "
      "list; the served drops would leave GND with no verified anchor, so GND alone is restored: S1e ok, kept 1, no "
      "fallback, restored [GND anchor, U1's 6 GND balls], invariant_restored 1 (stages.json and the row)",
      R9["err"] is None and only9.get(9) == gnd9 and only9 == S.read_only(os.path.join(R9p["wd"], "s3.only.txt"))
      and se9.get("ok") and se9.get("kept") == 1 and se9.get("fallback") is None and "fallback_reason" not in se9
      and se9.get("restored") == [{"net": 9, "name": "GND", "case": "anchor", "balls": u1gnd9}]
      and se9.get("invariant_restored") == 1
      and (R9["row"] or {}).get("pipeline", {}).get("S1e", {}).get("invariant_restored") == 1,
      (R9["tb"], {k: se9.get(k) for k in ("ok", "kept", "fallback", "restored", "invariant_restored")}))
check("9. 丙-F1 / 丙-F3: S3 runs once on the copy s1e/board_s3.pcbr with --pre s1e/pre_s3.routes and PCBR_ONLY = "
      "s1e/s3.only.txt = S1p's list with only_edits applied (8 slots, no GND edit): GND = S1p's whole line; the 6 GND "
      "drops under only_edits_reverted; the row has s1e_open_slot_nets",
      len(d9) == 1 and same(d9[0]["board"], f9.get("s3_board")) and same(d9[0]["pre"], f9.get("pre_s3"))
      and same(d9[0]["only"], f9.get("only_file")) and os.path.basename(str(f9.get("only_file"))) == "s3.only.txt"
      and s3_9 is not None and s3_9 == want9 and s3_9.get(9) == gnd9
      and len(ej9["only_edits"]["replace"]) == 8 and ej9["only_edits"]["drop"] == []
      and not any(e[0] == 9 for e in ej9["only_edits"]["replace"])
      and sorted(e[1] for e in rev9.get("drop") or []) == u1gnd9 and rev9.get("replace") == []
      and "s1e_open_slot_nets" in (R9["row"] or {}), (d9, f9, s3_9, want9, rev9))
drop(R9, R9p)
# The ADAPT pin (乙-E1, director 11-18 19:1x; replaces D7's router guard, which is removed): ADAPT's adaptive S3 gets
# nothing of S1p / S1e (its block is 83cada5's), and it never runs where they trigger because S3_CAP_REF is 0 on those
# tiers. Pinned here, in a test, not in router code: read without patching, and the S1p / S1e guarded blocks never name
# ADAPT's switch or table.
PIN_MSG = "ADAPT could run on a tier where S1p/S1e trigger; do not cut the look tag"


def guarded_block(lines, switch):
    """the lines of pipeline.py's `if not bad and os.environ.get(<switch>, ...) == "1":` and its indented body"""
    i = next(k for k, x in enumerate(lines) if x.strip() == 'if not bad and os.environ.get("%s", "").strip() == "1":' % switch)
    ind = len(lines[i]) - len(lines[i].lstrip())
    j = i + 1
    while j < len(lines) and (not lines[j].strip() or len(lines[j]) - len(lines[j].lstrip()) > ind):
        j += 1
    return lines[i:j]


bp9 = pcbr_io.read_board(BOARD)
tiers9 = sorted(set(P.S3_CAP_REF) | set(P.BOARD_BUDGET) | set(P.S0_NOM) | {"small", "medium", "hard"})
go9 = [t for t in tiers9 if S1.triggers(BOARD, len(bp9["pads"]), len(bp9["layers"]), t)[0] or S.triggers(BOARD, t)[0]]
cap9 = {t: P.S3_CAP_REF.get(t, 0) for t in go9}
ok_cap = bool(go9) and all(v == 0 for v in cap9.values())
if not ok_cap:
    print("     " + PIN_MSG)
check("9. ADAPT pin (乙-E1): on every tier where s1_chain.triggers or s1_escape.triggers can return go (%s, on the "
      "synthetic board with a zone net and an array: REGION), pipeline.S3_CAP_REF.get(tier, 0) is 0, read without "
      "patching: %s" % (go9, cap9), ok_cap, PIN_MSG)
src_lines = open(os.path.join(PY, "pipeline.py"), encoding="utf-8").read().splitlines()
blk9 = {sw: guarded_block(src_lines, sw) for sw in ("PCBR_S1P", "PCBR_S1E")}
named9 = {sw: [x.strip()[:60] for x in b_ if "S3_ADAPT" in x or "S3_CAP_REF" in x] for sw, b_ in blk9.items()}
ok_src = all(len(b_) > 5 for b_ in blk9.values()) and not any(named9.values())
if not ok_src:
    print("     " + PIN_MSG)
check("9. ADAPT pin (乙-E1): pipeline.py's S1p and S1e guarded blocks (%d and %d lines) name neither S3_ADAPT nor "
      "S3_CAP_REF" % tuple(len(b_) for b_ in blk9.values()), ok_src, (PIN_MSG, named9))

drop(R_on, R_ref)
# ---------------------------------------------------------------- summary
print("\n%s: %d failed; %.0f s" % ("ALL OK" if not FAIL else "FAILED", len(FAIL), time.time() - T0))
for n in NOTES:
    print("note: " + n)
testkeep.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAIL else 0)
