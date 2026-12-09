"""PCBR_DRCFIX=1 (rung H, the KiCad DRC rows of the BALL ladder: holes_co_located, too_many_vias, solder_mask_bridge,
track_dangling). The router side lives in rs (check.rs, detail.rs, opt) and ingest.py `one`; the pipeline passes the
environment on, keeps rule-capped nets closed in the vcap rerun and adds '|drcfix' to the signatures of the stages it
can change. Fakes only: no pcbr, no KiCad, no box, no real board.

  venv python -I wrap.py <harness> test_drcfix.py --tmp <dir> [--old <pipeline.py at b4776a4>]

D1. switch off (unset / '0' / '' / 'true', with and without PCBR_TIER_HARD): run_board ends without an error, no
    signature has '|drcfix', unset: no call's env has PCBR_DRCFIX; with --old: every call (argv, timeout, env),
    stages.json, pipeline.json, row.json, the row and every file of the work dir as b4776a4's pipeline.py with the same
    fakes; a control run with the switch on differs.
D2. switch on: every router call (`pcbr detail`, `pcbr opt`) and S0's `ingest one` have PCBR_DRCFIX=1, the judge's
    S0h `pcbr opt` and S0j `ingest ref` do not see it... S0h's env never has it; S0, S3, S5, S6 signatures = the off
    arm's plus one '|drcfix', S0j's and S0h's as off; apart from that token and the env entry, the run is the off run's.
D3. _rule_vcap0_nets / _rewrite_vcap: a net whose vcap 0 is a via_count rule with max 0 (its class, kind via, B part
    * *) stays closed under the switch; one without such a rule (or whose rule a later one with max 2 overrides, or
    whose term needs a region / another kind) is opened as before; off: every open vcap-0 net opened.
D4. run_board's vcap rerun: S3 leaves nets 1 (rule-capped) and 2 (vcap 0, no rule) open. Off: both opened, one rerun;
    on: only net 2 opened (board_v keeps NET 1 at vcap 0); only net 1 open: on = no rerun, off = rerun.
D5. pcbr_io: a GMASK record with the item field reads its item; without it the record reads as before.
D6. PCBR_FILL_HOLEKO (rung H, the zone-fill model's hole knockout; check.rs holeko_env): '|holeko1' / '|holeko2' after
    DRCFIX's token in the signatures of the stages whose pcbr calls build a Checker, only for the values pcbr reads; the
    env reaches every router call; otherwise the reference run."""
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
TMP = tempfile.mkdtemp(prefix="drcfix_", dir=TMPBASE)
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
DF = "PCBR_DRCFIX"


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
    """subprocess.run stand-in: S0 copies the board; `pcbr detail` writes S3 copper of nets 1-9 and the OPEN records
    `opens` (the same bytes whatever the env: the router's switch is not faked); `pcbr opt` writes opt.routes."""

    def __init__(self, sample, opens=(9,)):
        self.sample, self.opens, self.calls = sample, opens, []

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
            _write(cmd[3], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE detail\n%s%sSTAT seconds_work %.3f\n"
                   "STAT open_connections 3\nSTAT open_conn_top GND:3\nEND\n"
                   % (fnv(cmd[2]), "".join("T %d 0 0 100000 - %d %d %d %d\n" % (n, n * MM, 2 * MM, n * MM + MM // 2, 2 * MM)
                                           for n in range(1, 10)), "".join("OPEN %d time\n" % n for n in self.opens), 0.9 * tl))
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


def run(mod, name, env=None, sample=BOARD, opens=(9,)):
    root = os.path.join(TMP, name)
    wd = os.path.join(root, "boards", "b")
    fake = Fake(sample, opens)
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
            files[os.path.relpath(q, wd)] = raw(q) if fn.endswith((".routes", ".txt", ".pcbr")) else None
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


sigs = lambda Rx: {k: (v or {}).get("sig", "") for k, v in (Rx["stages"] or {}).items()}  # noqa: E731
calls_of = lambda Rx, s: [(c, kw) for c, kw in Rx["calls"] if step(c) == s]  # noqa: E731
TH = {"PCBR_TIER_HARD": "1"}

# ---------------------------------------------------------------- D1. switch off
offs = {}
bad = []
for nm, env in (("none", {}), ("hard", TH)):
    for v in (None, "0", "", "true"):
        Rn = run(P, "off_%s_%s" % (nm, v), env=dict(env, **({} if v is None else {DF: v})))
        offs[(nm, v)] = Rn
        if Rn["err"] or any("|drcfix" in s for s in sigs(Rn).values()) or not calls_of(Rn, "pcbr detail") \
                or (v is None and any(DF in (kw.get("env") or {}) for _, kw in Rn["calls"])):
            bad.append((nm, v, Rn["err"], sigs(Rn)))
check("D1. off (unset / '0' / '' / 'true', with and without the hard tier): run_board ends without an error, no "
      "signature has '|drcfix'; unset: no call's env has PCBR_DRCFIX", not bad, (bad[:2], offs[("none", None)]["tb"]))
if OLD:
    base = load("pipeline_b4776a4", OLD)
    base.HERE, base.INGEST, base.HARNESS = P.HERE, P.INGEST, P.HARNESS
    bad1, ctrl = [], None
    for nm, env in (("none", {}), ("hard", TH)):
        Rb = run(base, "base_" + nm, env=env)
        if nm == "hard":
            Rc = run(P, "ctrl_hard", env=dict(TH, **{DF: "1"}))
            ctrl = first_diff(view(Rb), view(Rc, drop_env=(DF,)))
        for v in (None, "0", "", "true"):
            dd = first_diff(view(Rb), view(offs[(nm, v)], drop_env=(DF,)))
            if dd or Rb["err"]:
                bad1.append((nm, v, dd, Rb["err"]))
    check("D1. off = b4776a4 (--old): every call (argv, timeout, env), stages.json, pipeline.json, row.json, the row and "
          "every file of the work dir as b4776a4's pipeline.py with the same fakes", not bad1, bad1[:3])
    check("D1. control: the same comparison with PCBR_DRCFIX=1 on the hard tier finds a difference (%s)" % str(ctrl)[:100],
          ctrl is not None)

# ---------------------------------------------------------------- D2. switch on
bad2 = []
for nm, env in (("none", {}), ("hard", TH)):
    Ron = run(P, "on_" + nm, env=dict(env, **{DF: "1"}))
    Roff = offs[(nm, None)]
    so, sf = sigs(Ron), sigs(Roff)
    router = calls_of(Ron, "pcbr detail") + [(c, kw) for c, kw in calls_of(Ron, "pcbr opt") if os.path.basename(str(c[3])) != "human.routes"]
    judge_opt = [(c, kw) for c, kw in calls_of(Ron, "pcbr opt") if os.path.basename(str(c[3])) == "human.routes"]
    one = calls_of(Ron, "one")
    ok = (Ron["err"] is None and router and all((kw.get("env") or {}).get(DF) == "1" for _, kw in router)
          and one and all((kw.get("env") or {}).get(DF) == "1" for _, kw in one)
          and all(DF not in (kw.get("env") or {}) for _, kw in judge_opt)
          and all(so.get(k, "").count("|drcfix") == 1 and so[k].replace("|drcfix", "", 1) == sf.get(k) for k in ("S0", "S3", "S5", "S6"))
          and all(so.get(k) == sf.get(k) for k in ("S0j", "S0h") if k in sf)
          and first_diff(view(Roff, drop_env=(DF,)), view(Ron, drop_env=(DF,), tags=(("|drcfix", ""),))) is None)
    if not ok:
        bad2.append((nm, Ron["err"], {k: (so.get(k), sf.get(k)) for k in ("S0", "S0j", "S0h", "S3", "S5", "S6")},
                     len(router), len(judge_opt), first_diff(view(Roff, drop_env=(DF,)), view(Ron, drop_env=(DF,), tags=(("|drcfix", ""),))), Ron["tb"]))
check("D2. on (with and without the hard tier): pcbr detail / opt and ingest one get PCBR_DRCFIX=1, the judge's S0h "
      "opt never; S0 S3 S5 S6 signatures = off + one '|drcfix', S0j S0h as off; otherwise the off run", not bad2, bad2[:2])


# ---------------------------------------------------------------- D3. _rule_vcap0_nets / _rewrite_vcap
def vboard(path, extra_rules, nets):
    L = ["PCBR 1", "BOARD v", "CLASS 0 Default", "CLASS 1 DIFF"] + extra_rules + ["NET 0 % 0 0 X"] + nets + ["END"]
    _write(path, "\n".join(L) + "\n")
    return path


def vcaps(path):
    return {int(t[1]): t[4] for t in (ln.split() for ln in open(path, encoding="ascii"))
            if t and t[0] == "NET" and len(t) >= 6 and int(t[1]) != 0}


VN = ["NET 1 A 1 0 S", "NET 2 B 0 0 S", "NET 3 C 1 -1 S", "NET 4 D 0 0 S"]
cases = [
    # (rules, rule-capped nets)
    (["CRULE 0 via_count * 0 0 0 vc0", "CTERM 0 1 * * *"], {1}),
    (["CRULE 0 via_count * 0 0 0 vc0", "CTERM 0 1 * * *", "CRULE 1 via_count * - - 2 vc2", "CTERM 1 1 * * *"], set()),
    (["CRULE 0 via_count * 0 0 0 vc0", "CTERM 0 1 R0 * *"], set()),
    (["CRULE 0 via_count * 0 0 0 vc0", "CTERM 0 1 !Kvia * *"], set()),
    (["CRULE 0 via_count * 0 0 0 vc0", "CTERM 0 * Kvia,!R3 * *"], {1, 2, 4}),
    (["CRULE 0 via_count * 0 0 0 vc0"], {1, 2, 4}),
    (["CRULE 0 via_count * 0 0 0 vc0", "CTERM 0 1 * 0 *"], set()),
    (["CRULE 0 clearance * 0 0 0 cl"], set()),
]
bad3 = []
for i, (rules, capped) in enumerate(cases):
    src = vboard(os.path.join(TMP, "v%d.pcbr" % i), rules, VN)
    lines = open(src, encoding="ascii").read().split("\n")
    got = P._rule_vcap0_nets(lines)
    res = {}
    for mode in ("off", "on"):
        saved = os.environ.get(DF)
        if mode == "on":
            os.environ[DF] = "1"
        else:
            os.environ.pop(DF, None)
        dst = os.path.join(TMP, "v%d_%s.pcbr" % (i, mode))
        n = P._rewrite_vcap(src, dst, [1, 2, 3, 4])
        res[mode] = (n, vcaps(dst))
        os.environ.pop(DF, None)
        if saved is not None:
            os.environ[DF] = saved
    want_on = {k: ("0" if k in capped else ("-1" if k in (1, 2, 4) else "-1")) for k in (1, 2, 3, 4)}
    want_off = {1: "-1", 2: "-1", 3: "-1", 4: "-1"}
    if got != capped or res["off"] != (3, want_off) or res["on"] != (3 - len(capped), want_on):
        bad3.append((i, rules, got, capped, res))
check("D3. _rule_vcap0_nets mirrors ingest's via_count resolution (highest k with a max; class, kind via, no region, B "
      "* *); _rewrite_vcap off opens every open vcap-0 net, on keeps the rule-capped ones closed", not bad3, bad3[:2])

# ---------------------------------------------------------------- D4. the vcap rerun inside run_board
VB = os.path.join(SYN, "board_vcap.pcbr")
with open(BOARD, encoding="ascii") as f_:
    txt = f_.read()
txt = txt.replace("CLASS 0 Default", "CLASS 0 Default\nCLASS 1 DIFF").replace("NET 0 % 0 0 X", "CRULE 0 via_count * 0 0 0 vc0\nCTERM 0 1 * * *\nNET 0 % 0 0 X")
txt = txt.replace("NET 1 S1 0 -1 S", "NET 1 S1 1 0 S").replace("NET 2 S2 0 -1 S", "NET 2 S2 0 0 S")
_write(VB, txt)
bad4 = []
for opens, want_off, want_on in (((1, 2, 9), 2, 1), ((1, 9), 1, 0)):
    out = {}
    for mode in ("off", "on"):
        Rx = run(P, "vcap_%s_%s" % (mode, "".join(map(str, opens))), env={DF: "1"} if mode == "on" else {}, sample=VB, opens=opens)
        det = calls_of(Rx, "pcbr detail")
        bv = os.path.join(Rx["wd"], "board_v.pcbr")
        caps = vcaps(bv) if os.path.exists(bv) else {}
        out[mode] = (Rx["err"], len(det), ((Rx["stages"] or {}).get("S3") or {}).get("vcap_opened"), caps.get(1), caps.get(2))
    ok = (out["off"][0] is None and out["on"][0] is None
          and out["off"][1:3] == (2, want_off) and out["off"][3] == "-1"
          and out["on"][1:3] == ((2, want_on) if want_on else (1, None)) and out["on"][3] == "0")
    if not ok:
        bad4.append((opens, out))
check("D4. vcap rerun: S3 leaves rule-capped net 1 (and net 2) open: off opens both and reruns; on keeps net 1 at vcap 0 "
      "(board_v), reruns only for net 2, and not at all when net 1 is the only one", not bad4, bad4[:2])

# ---------------------------------------------------------------- D5. pcbr_io GMASK item field
gb = os.path.join(TMP, "gm.pcbr")
with open(BOARD, encoding="ascii") as f_:
    txt = f_.read()
rec0 = "GMASK -1 0 P 0 4 1000000 1000000 2000000 1000000 2000000 2000000 1000000 2000000"
_write(gb, txt.replace("ZONE 0", rec0 + " 7\n" + rec0 + "\nZONE 0", 1))
m = pcbr_io.read_board(gb)
ok5 = [g.get("item") for g in m.get("gmasks", [])] == [7, None]
wrote = None
if ok5:
    # the writer on a model of the same shape (ingest's model: oid, layer, shape[, item])
    w_ = os.path.join(TMP, "gm_w.pcbr")
    try:
        pcbr_io.write_board(w_, m)
        wrote = [ln for ln in open(w_, encoding="ascii").read().split("\n") if ln.startswith("GMASK ")]
    except Exception as e:  # noqa: BLE001  (read_board's dict need not be a full write model)
        wrote = repr(e)
    if isinstance(wrote, list):
        ok5 = wrote == [rec0 + " 7", rec0]
check("D5. pcbr_io: a GMASK record with the item field reads 'item'; one without reads as before (the writer round trip "
      "is checked only when read_board's dict is a full write model)", ok5, (m.get("gmasks"), wrote))
print("     (writer round trip: %s)" % ("checked" if isinstance(wrote, list) else "not run: %s" % str(wrote)[:120]))

# ---------------------------------------------------------------- D6. PCBR_FILL_HOLEKO (rung H, design\H_FILL_CALIBRATION.md)
# A router-side checker switch like DRCFIX: '|holeko1' / '|holeko2' right after DRCFIX's token in the signatures of the
# stages whose pcbr calls build a Checker (run here: S3, S5; S1p, S1d, S1e, S5t by their source), only for the values
# pcbr reads (1, 2 stripped); S0, S6 and the judge's S0j / S0h as off; the environment reaches every router call as set;
# apart from the token and the env entry the run is the reference run (off, or DRCFIX on).
HK = "PCBR_FILL_HOLEKO"
R_df = run(P, "hk_ref_df", env={DF: "1"})


def _hk_want(s0, tok):
    if not tok or not s0:
        return s0
    return s0[:-len(P.MODE_SIG)] + tok + P.MODE_SIG if P.MODE_SIG and s0.endswith(P.MODE_SIG) else s0 + tok


bad6 = []
for i, (env, ref, tok) in enumerate((
        ({HK: "1"}, offs[("none", None)], "|holeko1"), ({HK: "2"}, offs[("none", None)], "|holeko2"),
        ({HK: " 1 "}, offs[("none", None)], "|holeko1"), ({HK: "0"}, offs[("none", None)], ""), ({HK: ""}, offs[("none", None)], ""),
        ({HK: "true"}, offs[("none", None)], ""), ({HK: "3"}, offs[("none", None)], ""), ({HK: "01"}, offs[("none", None)], ""),
        (dict(TH, **{HK: "2"}), offs[("hard", None)], "|holeko2"), ({DF: "1", HK: "1"}, R_df, "|holeko1"))):
    Rx = run(P, "hk_%d" % i, env=env)
    so, sr = sigs(Rx), sigs(ref)
    router = calls_of(Rx, "pcbr detail") + [(c, kw) for c, kw in calls_of(Rx, "pcbr opt") if os.path.basename(str(c[3])) != "human.routes"]
    env_ok = bool(router) and all((kw.get("env") or {}).get(HK) == env[HK] for _, kw in router)
    sig_ok = (all(so.get(k) == _hk_want(sr.get(k), tok) and so.get(k, "").count("|holeko") == (1 if tok else 0) for k in ("S3", "S5"))
              and all(so.get(k) == sr.get(k) for k in ("S0", "S6", "S0j", "S0h") if k in sr or k in so))
    same = first_diff(view(ref, drop_env=(HK,)), view(Rx, drop_env=(HK,), tags=((tok, ""),) if tok else ()))
    if Rx["err"] or not env_ok or not sig_ok or same:
        bad6.append((env, Rx["err"], env_ok, {k: (so.get(k), sr.get(k)) for k in ("S0", "S3", "S5", "S6")}, same))
check("D6. PCBR_FILL_HOLEKO: '|holeko1' / '|holeko2' right after DRCFIX's token in S3's and S5's signatures for the values "
      "1 / 2 (stripped; with and without the hard tier, with DRCFIX on); '0', '', 'true', '3', '01': no token; S0, S6, S0j, "
      "S0h as the reference; every router call gets the env entry as set; otherwise the reference run", not bad6, bad6[:2])
src6 = open(os.path.join(PY, "pipeline.py"), encoding="utf-8").read()
flat6 = " ".join(src6.split())
blocks = {k: flat6[flat6.index(a):flat6.index(a) + 1400] for k, a in (("S1p", "sig1 = _sig("), ("S1d", "sigd = (_sig("), ("S1e", "sige = (_sig("),
                                                                      ("S3", "sig3 = (_sig("), ("S5", "sig5 = (_sig("), ("S5t", "sig5t = (_sig("),
                                                                      ("S0", "sig0 = (_sig("), ("S6", "sig6 = _sig("))}
cut = {k: b[:b.index("MODE_SIG")] for k, b in blocks.items()}
check("D6. source: S1p, S1d, S1e, S3, S5, S5t signatures carry '_drcfix_sig() + _holeko_sig()', S0 and S6 do not, and "
      "_holeko_sig is called nowhere else",
      all("_drcfix_sig() + _holeko_sig()" in cut[k] for k in ("S1p", "S1d", "S1e", "S3", "S5", "S5t"))
      and all("_holeko_sig" not in cut[k] for k in ("S0", "S6")) and src6.count("_holeko_sig()") == 7,
      {k: v[-160:] for k, v in cut.items()})

print("%d checks, %d failed%s" % (NCHK[0], len(FAIL), "" if not FAIL else ": " + "; ".join(FAIL)))
print("DRCFIX-TEST %s" % ("PASS" if not FAIL else "FAIL"))
sys.exit(1 if FAIL else 0)
