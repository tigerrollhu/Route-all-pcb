"""HARDTIER fixtures (PCBR_TIER_HARD=1, off by default; constants and rules: design\\NEXT_DIRECTION_MERGED_FABLE.md §3.1
and the director's rulings of 11-18; build log design\\HARDTIER_BUILD_LOG.md). Pure Python: no KiCad, no pcbr, no box.
subprocess.run and signoff.signoff are replaced by fakes, so run_board runs end to end (S0, S0j, S0h, S3 with the vcap
rerun, S5, S6 with the repair loop, the ledger) on stored S0 outputs without starting a process.

  venv python -I test_hardtier.py [py dir] [--old <pipeline.py at the switch-off base, 1b94070>] [--samples <survey_s0.json>]
                                  [--quick] [--tmp <dir>] [--out <summary.json>]

Look tag (looktag_1118, director 11-18 21:1x): the ladder is merged onto router 1b94070, so --old (the switch-off base,
"the base" below) is 1b94070's pipeline.py (before: 83cada5's). The fakes follow 1b94070: fake_signoff takes
signoff.signoff's parameters (where=, no ref_cache / ref_from) and returns its verdict names (c2_drc_clean_pipeline,
all4_pipeline, which repair_loop reads); the fake S0 writes its reports with a fixed mtime after every attempt's start,
so kicad_step reads them as written by the attempt (no rerun, no 10 s wait); each run's call_ids (kicad_step: a uuid4 per
KiCad step, on its record and as PCBR_KICAD_STEP_CHILD in its program's env) are named CID1, CID2, ... before two runs
are compared.

1. The table: HARD_TIER and the "hard" entries it feeds (the merged values); small / medium as at the base (--old).
2. Time: the merger's replay (m6_calib.py's model, re-implemented here on the stored 9c73490 box rows) with this table's
   constants: H37's predicted bench seconds, expected and with S5 at its kill, stay under 3600 s (and every other board);
   no wall cap (_s3_kill, S3_BACKSTOP, S5_BACKSTOP as at the base).
3. Tier choice on synthetic boards: unset / any other value = today's tier; "1" = hard exactly when today's rule gives
   medium and the board has an `array:` REGION or more than 1656 pads.
4. Tier choice on stored S0 outputs (--samples, the survey's JSON): unset = today's tier on every sample; set = hard
   exactly when the trigger holds (this test's own scan of the file); small boards never change.
5. Off identity, static (--old): run_board of the base and of this file with the switch unset (and "0", "true"), on the
   sample boards: the same subprocess calls (argv, timeouts, env), stages.json, pipeline.json, row.json (wall timings
   aside), the same files; and on boards without the trigger with the switch on (env aside, plus the hard_tier record).
6. On: the hard tier's limits, argv and timeouts on all 35 HT boards (the vcap rerun on H37 at the same limit); S0h
   (judge side) as before; S5 300 / 120 by S3's opens; no adaptive rerun; the repair loop's budget; --limits overrides;
   S3 / S5 signatures.
7. Source (--old): the adaptive-S3 block, REPAIR_MAX_UNC, _s3_kill and the S3 calls, repair_loop, the ledger and the
   judge-side blocks (S0 + S0j, S0h, S6) unchanged; the S5 block changed only by the one branch and sig5's token."""
import difflib
import glob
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

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]


def _opt(name):
    if name in sys.argv:
        v = sys.argv[sys.argv.index(name) + 1]
        if v in ARGS:
            ARGS.remove(v)
        return v
    return None


OLD = _opt("--old")
SAMPLES = _opt("--samples")
TMPBASE = _opt("--tmp")
OUT = _opt("--out")
QUICK = "--quick" in sys.argv
PY = ARGS[0] if ARGS else os.path.dirname(os.path.abspath(__file__))
if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_hardtier", TMPBASE)
TMP = tempfile.mkdtemp(prefix="ht_", dir=TMPBASE)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")   # never the PC's shared lock
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
sys.path.insert(0, PY)
import pipeline as P  # noqa: E402
import signoff as SG  # noqa: E402
import kicad_step  # noqa: E402

kicad_step.USER_CFG_WIN = False   # as in the router's own tests (test_pass1_retry, test_signoff_kicad): the check of the user's own KiCad config (JUDGE_MERGED 3.4) is off in the tests; never the user's own
if not os.path.isdir(P.HARNESS):   # a worktree outside the campaign tree: the campaign's harness (kicad_env: paths only)
    sys.path.append(os.path.join(P.plat.WIN_ROOT, "harness"))

BASE = "1b94070"   # the switch-off base --old names (look tag 11-18; before: 83cada5)
SW = "PCBR_TIER_HARD"
DATA = r"C:\Users\notin\pcb-route-data\runs"
FAIL, NOTES = [], []
T0 = time.time()
summary = {}


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
    return cond


def today(n_pads, n_layers):
    """the tier expression of 83cada5 (pipeline.py:1632)"""
    return "medium" if (n_layers > 2 or n_pads > P.LARGE_2L_PADS) else "small"


def arrays_of(path):
    """this test's own scan: REGION records whose name starts with "array:" (FORMAT.md 1.5)"""
    n = 0
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            if line.startswith("REGION "):
                t = line.split()
                if len(t) >= 5 and t[4].startswith("array:"):
                    n += 1
    return n


def trigger(n_pads, n_layers, n_arr):
    """the merged trigger (A's, ruling R8): today's rule gives medium, and an array: REGION or more than 1656 pads"""
    return today(n_pads, n_layers) == "medium" and (n_arr > 0 or n_pads > 1656)


class _env:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        self.old = os.environ.get(SW)
        if self.value is None:
            os.environ.pop(SW, None)
        else:
            os.environ[SW] = self.value

    def __exit__(self, *a):
        if self.old is None:
            os.environ.pop(SW, None)
        else:
            os.environ[SW] = self.old
        return False


old = None
if OLD:
    import importlib.util
    spec = importlib.util.spec_from_file_location("pipeline_old", OLD)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    old.HERE, old.INGEST, old.HARNESS = P.HERE, P.INGEST, P.HARNESS   # same signatures and code info as the new file

# ---------------------------------------------------------------- 1. the table
H = getattr(P, "HARD_TIER", None)
if check("1. HARD_TIER table exists", isinstance(H, dict)):
    print("     HARD_TIER = %s" % json.dumps(H, sort_keys=True))
    check("1. LIMITS_H = the table's limits; same stages as LIMITS_M; S0 and S0h = LIMITS_M's (S0 runs before the tier; "
          "S0h is the judge's)", P.LIMITS_H == H["limits"] and set(P.LIMITS_H) == set(P.LIMITS_M)
          and P.LIMITS_H["S0"] == P.LIMITS_M["S0"] and P.LIMITS_H["S0h"] == P.LIMITS_M["S0h"])
    check("1. 'hard' entries come from the table: BOARD_BUDGET, S0_NOM, S6_NOM, WORK_PER_REF_S, S3_CAP_REF",
          P.BOARD_BUDGET["hard"] == H["board_budget"] and P.S0_NOM["hard"] == H["s0_nom"]
          and P.S6_NOM["hard"] == H["s6_nom"] and P.WORK_PER_REF_S["hard"] == H["work_per_ref_s"]
          and P.S3_CAP_REF["hard"] == H["s3_cap_ref"])
    # the merged values as built (a director's table edit changes these lines too)
    check("1. table = merged §3.1: S3 990 (--time-limit 742.5 work-s = 3.0 x medium), S5 300 open / 120, S0 300, S0h 60, "
          "S6 300, board 1350, S0_NOM 3, S6_NOM 30, k 1 / 1, S3_CAP_REF 0, pads 1656",
          H["limits"] == {"S0": 300, "S0h": 60, "S3": 990, "S5": 120, "S6": 300} and P.LIMITS_H["S3"] * 0.75 == 742.5
          and P.LIMITS_H["S3"] * 0.75 == 3.0 * P.LIMITS_M["S3"] * 0.75 and H["s5_open"] == 300.0
          and H["board_budget"] == 1350.0 and H["s0_nom"] == 3.0 and H["s6_nom"] == 30.0
          and H["work_per_ref_s"] == {"S3": 1.0, "S5": 1.0} and H["s3_cap_ref"] == 0.0 and H["pads"] == 1656)
    check("1. REPAIR_MAX_UNC untouched (40 unless PCBR_REPAIR_MAX_UNC)", P.REPAIR_MAX_UNC == 40)
if old is not None:
    for nm in ("LIMITS", "LIMITS_M", "S6_RESERVE", "S5_BACKSTOP", "S3_BACKSTOP", "HT_TIMEOUT", "PW_TIMEOUT", "LARGE_2L_PADS",
               "REPAIR_MAX_UNC", "S3_STEPS", "S5_CAP_SMALL", "LAMBDA_FREE_MM", "STAGES", "STORED_CAP_DET", "BOARD_CAP_DET"):
        check("1. %s as at %s" % (nm, BASE), getattr(P, nm) == getattr(old, nm))
    for nm in ("BOARD_BUDGET", "S0_NOM", "S6_NOM", "WORK_PER_REF_S", "S3_CAP_REF"):
        o, n = getattr(old, nm), getattr(P, nm)
        check("1. %s: small / medium as at %s, 'hard' only new" % (nm, BASE),
              {k: n[k] for k in o} == o and set(n) - set(o) <= {"hard"} and "hard" not in o)

# ---------------------------------------------------------------- 2. time: the merger's replay, this table's constants
ROWS = os.path.join(DATA, "box", "h15x_9c73490_pull", "gate_h15_files", "ht35_9c73490_R%s", "rows.jsonl")


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def replay_boards():
    """per board, over the four stored 9c73490 sets (RM, RI, RMfl, RIfl; m3_table.py's fields): S0, S6 and the judge-side
    seconds (S0j + S0h + t_ref_judge_s) at their worst; W3 = the largest S3 stage seconds (both runs where the vcap rerun
    ran); q5 = the worst S5 wall per S5 work-limit second under the medium formula it ran with; open = S3 left nets open"""
    sets = {}
    for a in ("M", "I", "Ifl", "Mfl"):
        path = ROWS % a
        if os.path.exists(path):
            sets[a] = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    B = {}
    for a, rows in sets.items():
        for r in rows:
            st, pl, ds = r.get("stage_s") or {}, r.get("pipeline") or {}, r.get("detail_stats") or {}
            if "S3" not in st:
                continue
            bid = str(r.get("id"))[:3]
            runs = 2 if (pl.get("S3") or {}).get("vcap_opened") else 1
            s3work = _f(ds.get("seconds_work")) or 0.0
            tl5_old = 0.8 * min(400.0, max(120.0, 600.0 - (3.0 + runs * s3work) - 90.0))   # pipeline.py:1755 at 83cada5
            jud = (st.get("S0j") or 0) + (st.get("S0h") or 0) + (r.get("t_ref_judge_s") or 0)
            b = B.setdefault(bid, {"S0": 0.0, "S6": 0.0, "J": 0.0, "W3": 0.0, "q5": 0.0, "open": False, "runs": 1, "rows": 0})
            b["rows"] += 1
            b["S0"] = max(b["S0"], st.get("S0") or 0)
            b["S6"] = max(b["S6"], st.get("S6") or 0)
            b["J"] = max(b["J"], jud)
            if st["S3"] > b["W3"]:
                b["W3"], b["runs"] = st["S3"], runs
            b["q5"] = max(b["q5"], (st.get("S5") or 0) / tl5_old)
            b["open"] = b["open"] or bool((pl.get("S3") or {}).get("open"))
    return B


def predict(b):
    """(expected, S5 at its kill) bench seconds with this table: S0 + m x W3 + S5 + S6 + judge side; m = the hard S3
    --time-limit / the medium one; S5's --time-limit from s5_open (or LIMITS_H["S5"] without opens); its kill S5_BACKSTOP x
    tl5 + 60 (pipeline.py:1769); expected S5 = min(kill, q5 x tl5) (m6_calib.py predict)"""
    m = (P.LIMITS_H["S3"] * 0.75) / (P.LIMITS_M["S3"] * 0.75)
    tl5 = 0.8 * (H["s5_open"] if b["open"] else P.LIMITS_H["S5"]) * P.WORK_PER_REF_S["hard"]["S5"]
    cap5 = P.S5_BACKSTOP * tl5 + 60.0
    base = b["S0"] + m * b["W3"] + b["S6"] + b["J"]
    return base + min(cap5, b["q5"] * tl5), base + cap5


if H is not None:
    B = replay_boards()
    if check("2. stored HT-35 box rows found (9c73490, 4 sets): %d boards" % len(B), len(B) == 35 and "H37" in B):
        pr = {k: predict(v) for k, v in B.items()}
        h = pr["H37"]
        print("     H37: runs %d, W3 %.1f s, S0 %.1f, S6 %.1f, judge side %.1f, q5 %.2f, open %s" % (
            B["H37"]["runs"], B["H37"]["W3"], B["H37"]["S0"], B["H37"]["S6"], B["H37"]["J"], B["H37"]["q5"], B["H37"]["open"]))
        check("2. H37 replay with this table: predicted %.0f s expected, %.0f s with S5 at its kill, both < 3600 s" % h,
              h[0] < 3600 and h[1] < 3600)
        check("2. the replay reproduces the merger's H37 numbers (merged §2a: 2226 / 2821 s at m = 3.0, S5 300)",
              abs(h[0] - 2226) < 1.0 and abs(h[1] - 2821) < 1.0)
        top = sorted(pr.items(), key=lambda t: -t[1][1])[:4]
        print("     worst at S5's kill: %s" % ", ".join("%s %.0f / %.0f" % (k, v[0], v[1]) for k, v in top))
        check("2. every HT-35 board's prediction < 3600 s with S5 at its kill (worst %s %.0f s; margin %.1f%%)" % (
            top[0][0], top[0][1][1], 100.0 * (3600 - top[0][1][1]) / 3600), all(v[1] < 3600 for v in pr.values()))
        summary["replay"] = {k: [round(v[0], 1), round(v[1], 1)] for k, v in sorted(pr.items())}
    check("2. no wall cap: no HARD_S3_KILL_CAP, and _s3_kill(742.5) = 2 x S3_BACKSTOP x 742.5 + 60 = %.0f s" % P._s3_kill(742.5),
          not hasattr(P, "HARD_S3_KILL_CAP") and P._s3_kill(742.5) == 2 * P.S3_BACKSTOP * 742.5 + 60)
    if old is not None:
        check("2. _s3_kill as at %s (on 247.5, 742.5, 30, 75)" % BASE,
              all(P._s3_kill(t) == old._s3_kill(t) for t in (247.5, 742.5, 30.0, 75.0)))

# ---------------------------------------------------------------- 3. synthetic boards
SYN = os.path.join(TMP, "synth")
os.makedirs(SYN)


def synth(name, layers, pads, regions=()):
    p = os.path.join(SYN, name + ".pcbr")
    lines = (["PCBR 1"] + ["LAYER %d L%d S" % (i, i) for i in range(layers)] + ["REGION 0 I * board"]
             + ["REGION %d E * %s" % (i + 1, r) for i, r in enumerate(regions)] + ["PAD %d" % i for i in range(pads)] + ["END"])
    with open(p, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return p


CASES = [  # name, layers, pads, regions
    ("s2_50", 2, 50, ()), ("s2_700", 2, 700, ()), ("s2_arr", 2, 100, ("courtyard", "array:U1")),
    ("s2_600_arr", 2, 600, ("array:U1",)), ("m2_601_arr", 2, 601, ("array:U1",)),
    ("m4_arr", 4, 900, ("array:U3",)), ("m6_300", 6, 300, ()), ("m4_1656", 4, 1656, ()), ("m2_1657", 2, 1657, ()),
    ("m8_1000_noarr", 8, 1000, ("courtyard", "arrayU1", "xarray:U2")), ("m3_200", 3, 200, ()),
    ("m14_arr", 14, 5000, ("array:IC1", "array:IC2")),
]
OFF_VALUES = (None, "", "0", "2", "true", "TRUE", "yes", "on", "01", "1.0")
ON_VALUES = ("1", " 1 ")
fn = getattr(P, "_board_tier", None)
if check("3. pipeline._board_tier exists", fn is not None):
    bad_off, bad_on, hard_n = [], [], 0
    for name, nl, n, regs in CASES:
        p = synth(name, nl, n, regs)
        if P._count_pads(p) != (n, nl):
            bad_off.append((name, "count", P._count_pads(p)))
        for v in OFF_VALUES:
            with _env(v):
                m = {}
                t = fn(p, n, nl, m)
            if t != today(n, nl) or m:
                bad_off.append((name, v, t, m))
        for v in ON_VALUES:
            with _env(v):
                m = {}
                t = fn(p, n, nl, m)
            want = "hard" if trigger(n, nl, arrays_of(p)) else today(n, nl)
            if t != want or m.get("hard_tier", {}).get("hard") != (want == "hard") or m["hard_tier"].get("tier_off") != today(n, nl):
                bad_on.append((name, v, t, want, m))
        hard_n += trigger(n, nl, arrays_of(p))
    check("3. unset and %d other values: today's tier on all %d synthetic boards, nothing written to meta" % (
        len(OFF_VALUES) - 1, len(CASES)), not bad_off)
    if bad_off:
        print("     ", bad_off[:6])
    check("3. '1' (and ' 1 ', stripped as PCBR_HUMAN_REF): hard exactly on the %d medium boards with an array: REGION or "
          "> 1656 pads; small boards (with arrays too) stay small" % hard_n, not bad_on)
    if bad_on:
        print("     ", bad_on[:6])
    with _env("1"):
        m = {}
        check("3. no board file (S0 failed): no tier change and nothing read", fn(None, 5000, 14, m) == "medium" and m == {})

# ---------------------------------------------------------------- 4. stored S0 outputs
SETS = {
    "HT35": os.path.join(DATA, "ht35_s0_e8afcb3", "boards", "*", "board.pcbr"),
    "HT35b": os.path.join(DATA, "roles_r", "run3", "one_base", "H*", "board.pcbr"),
    "PWM36": os.path.join(DATA, "t2r_full_boards_pull_1116", "x", "pwm36_9c73490_T2R_off", "boards", "*", "board.pcbr"),
    "PW679": os.path.join(DATA, "t2r_full_boards_pull_1116", "x", "pw679_9c73490_T2R_off", "boards", "*", "board.pcbr"),
}
if SAMPLES:
    samples = [dict(r) for r in json.load(open(SAMPLES, encoding="utf-8"))]
else:
    samples = [{"set": s, "id": os.path.basename(os.path.dirname(p)), "path": p} for s, pat in SETS.items()
               for p in sorted(glob.glob(pat))]
samples = [r for r in samples if os.path.exists(r["path"])]
summary.update(samples=len(samples), by_set={})
for r in samples:
    n, nl = P._count_pads(r["path"])
    r.update(pads=n, layers=nl, arrays=arrays_of(r["path"]))
if fn is not None and samples:
    bad_off, bad_on, changed = [], [], []
    for r in samples:
        n, nl = r["pads"], r["layers"]
        if old is not None and old._count_pads(r["path"]) != (n, nl):
            bad_off.append((r["set"], r["id"], "count"))
        with _env(None):
            t0 = fn(r["path"], n, nl)
        with _env("0"):
            t0b = fn(r["path"], n, nl)
        if not (t0 == t0b == today(n, nl)):
            bad_off.append((r["set"], r["id"], t0, t0b))
        with _env("1"):
            t1 = fn(r["path"], n, nl)
        want = "hard" if trigger(n, nl, r["arrays"]) else today(n, nl)
        if t1 != want:
            bad_on.append((r["set"], r["id"], t1, want))
        if t1 != today(n, nl):
            changed.append((r["set"], r["id"], today(n, nl)))
    for s in sorted({r["set"] for r in samples}):
        rs = [r for r in samples if r["set"] == s]
        summary["by_set"][s] = {"boards": len(rs), "small": sum(today(r["pads"], r["layers"]) == "small" for r in rs),
                                "hard": [r["id"] for r in rs if trigger(r["pads"], r["layers"], r["arrays"])]}
        hs = summary["by_set"][s]["hard"]
        print("     %-6s boards %3d, small %3d, hard %3d%s" % (s, len(rs), summary["by_set"][s]["small"], len(hs),
                                                             (": " + ", ".join(x[:4] for x in hs)) if len(hs) < 6 else ""))
    check("4. unset (and '0'): today's tier on all %d stored S0 outputs%s" % (
        len(samples), " (and _count_pads = %s's)" % BASE if old is not None else ""), not bad_off)
    check("4. '1': hard exactly when the trigger holds, all %d samples; HT35 %d of %d" % (
        len(samples), len(summary["by_set"].get("HT35", {}).get("hard", [])), summary["by_set"].get("HT35", {}).get("boards", 0)),
        not bad_on and len(summary["by_set"].get("HT35", {}).get("hard", [])) == 35)
    small = [r for r in samples if today(r["pads"], r["layers"]) == "small"]
    check("4. '1': every small board keeps its tier (%d, of which %d have an array: REGION)" % (
        len(small), sum(1 for r in small if r["arrays"])), not any(c[2] == "small" for c in changed))
    summary["changed"] = changed

# ---------------------------------------------------------------- 5 / 6. run_board end to end with fakes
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
    return "pcbr " + str(cmd[1])


FIXED_MT = 4.1e9   # 2099: the fakes' outputs' mtime, as test_pass1_retry / test_signoff_kicad (router 1b94070)


def _fix(path):
    # one fixed mtime: stage signatures (_sig: size, whole-second mtime) repeat; after every attempt's start, so 1b94070's
    # S0 / S0j step records read a report as written by its attempt (kicad_step._written; before, 1.7e9: every S0 step
    # read "no_report" and ran 3 times with RETRY_WAIT_S = 10 s waits)
    os.utime(path, (FIXED_MT, FIXED_MT))


def _write(path, text):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    _fix(path)


VCAP0 = {}


def vcap0_nets(path):
    """the board's nets with vcap 0 (NET <nid> <name> <cid> <vcap> <kind>), net 0 aside: the fake S3 leaves two of them
    open, so the vcap rerun (pipeline.py S3 block) runs where the real board has such nets (H37)"""
    if path not in VCAP0:
        out = []
        with open(path, encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("NET "):
                    t = line.split()
                    if len(t) >= 6 and t[4] == "0" and t[1] != "0":
                        out.append(int(t[1]))
        VCAP0[path] = out
    return VCAP0[path]


class Fake:
    """subprocess.run stand-in. S0 `one` / `ref` copy the sample's stored board.pcbr (our own S0 output); `pcbr detail`
    writes a routes file with STAT seconds_work = 0.9 x its --time-limit and two time-labelled OPENs (the board's first
    vcap-0 nets if it has them, else nets 1 and 2; none with opens=False); `pcbr opt` the same at 0.9 x with one OPEN.
    cut: `pcbr detail` ends on our timeout (subprocess.TimeoutExpired)."""

    def __init__(self, sample, cut=False, opens=True):
        self.sample, self.cut, self.opens, self.calls = sample, cut, opens, []
        v0 = vcap0_nets(sample)
        self.open_ids = (v0[:2] if len(v0) >= 2 else [1, 2]) if opens else []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):   # codecopy.info's git queries: not a stage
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
            if self.cut:
                raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
            tl = float(cmd[cmd.index("--time-limit") + 1])
            vcap_run = os.path.basename(cmd[2]) == "board_v.pcbr"
            ids = [1, 2] if (vcap_run and self.opens) else self.open_ids   # the rerun with vias allowed leaves other nets open
            _write(cmd[3], "PCBR-ROUTES 1\nSTAT seconds_work %.3f\nSTAT open_connections %d\n%s" % (
                0.9 * tl, max(1, 60 - int(tl // 10)) if ids else 0, "".join("OPEN %d time\n" % i for i in ids)))
        elif s == "pcbr opt":
            tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
            _write(cmd[4], "PCBR-ROUTES 1\nSTAT seconds_work %.3f\n%s" % (0.9 * tl, "OPEN 1 open\n" if self.opens else ""))
        else:
            raise RuntimeError("unexpected subprocess %r" % (cmd,))
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


SIGN = {"n": 0, "unc": 499}


def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    """signoff.signoff's parameters as at router 1b94070 (where=, no ref_cache / ref_from; checked in 6) and its own
    verdict names (X15.2: c2_drc_clean_pipeline, all4_pipeline, which repair_loop reads; the row's c2_drc_clean / all4
    are bench's)"""
    k = SIGN["n"]
    SIGN["n"] += 1
    SIGN.setdefault("where", []).append(where)
    unc = max(0, SIGN["unc"] - 5 * k)
    return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": unc, "c1_complete": unc == 0,
            "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": unc == 0,
            "drc_route_errors": 0, "wl_exact_mm": 100.0 + k, "vias": 3, "time_s": round((time_s or 0.0) + 1.0, 2),
            "signed": os.path.basename(routes_path or os.path.join(wd, "opt.routes"))}


def run(mod, name, sample, env=None, unc=499, adapt=False, cut=False, opens=True, limits=None):
    root = os.path.join(TMP, name)
    wd = os.path.join(root, "boards", "b")
    fake = Fake(sample, cut, opens)
    saved_env = dict(os.environ)
    real = (subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT)
    os.environ.pop(SW, None)
    os.environ.update(env or {})
    subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = fake, _nolock, fake_signoff, adapt
    SIGN.update(n=0, unc=unc, where=[])
    err, row = None, None
    try:
        row = mod.run_board(ORIG, wd, board_id="b", pcbr=PCBR_FAKE, threads=4, ingest=P.INGEST, limits=limits)
    except Exception as e:  # noqa: BLE001
        err = repr(e)
    finally:
        subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = real
        os.environ.clear()
        os.environ.update(saved_env)
    jd = os.path.join(root, "judge", "b")
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    ls = lambda d: sorted(os.listdir(d)) if os.path.isdir(d) else None  # noqa: E731
    return {"row": row, "err": err, "stages": rd("stages.json"), "pipe": rd("pipeline.json"), "rowfile": rd("row.json"),
            "calls": fake.calls, "root": root, "wd": wd, "jd": jd, "ls_wd": ls(wd), "ls_jd": ls(jd),
            "sign_where": list(SIGN["where"])}


CID_KEYS = ("call_id", "PCBR_KICAD_STEP_CHILD")
_HEX32 = re.compile(r"[0-9a-f]{32}")


def cid_tags(R):
    """Router 1b94070: every S0 / S0j KiCad step has a fresh call_id (kicad_step.new_call_id, a uuid4: 32 hex digits) on
    its record (pipeline.json / row kicad_steps) and, as kicad_step's mark PCBR_KICAD_STEP_CHILD, in its program's env.
    A run's ids are named CID1, CID2, ... in order of first appearance (the calls' env, then stages.json, pipeline.json,
    row.json, the row), so two runs compare equal only when the same calls and records share an id; a value that is not
    32 hex digits keeps its own text."""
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
    """wall timings dropped ("s", "t", "seconds", *_s), the run dirs' paths replaced by a tag; a stage signature keeps its
    suffix only (its hash is over file sizes and whole-second mtimes, and the adaptive step copies detail.routes with a
    fresh mtime)"""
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
    """the first leaf where two JSON-like values differ (for the report)"""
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


def diffs(Ra, Rb, drop_env=(), drop_meta=()):
    """the parts where two runs differ (timings aside), each with its first differing leaf; drop_meta: pipeline.json keys
    left out (the switch's own record of its choice)"""
    tags = [(Ra["root"], "ROOT"), (Rb["root"], "ROOT")]
    out = []
    if drop_meta:
        Ra, Rb = dict(Ra), dict(Rb)
        Ra["pipe"] = {k: v for k, v in (Ra["pipe"] or {}).items() if k not in drop_meta}
        Rb["pipe"] = {k: v for k, v in (Rb["pipe"] or {}).items() if k not in drop_meta}
    tags += cid_tags(Ra) + cid_tags(Rb)   # router 1b94070's call_ids, named per run (uuid4s: no clash between runs)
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
    for k in ("t_det_s", "t_repair_det_s"):   # deterministic seconds the norm drops
        if (Ra["rowfile"] or {}).get(k) != (Rb["rowfile"] or {}).get(k):
            out.append("row." + k)
    return out


def drop(*Rs):
    for R in Rs:
        testkeep.rmtree(R["root"], ignore_errors=True)


def pick(set_name, ids=None):
    rs = [r for r in samples if r["set"] == set_name]
    if ids is not None:
        rs = [r for r in rs if any(r["id"].startswith(i) for i in ids)]
    return rs


calls_of = lambda R, verb: [(c, kw) for c, kw in R["calls"] if step(c) == verb]  # noqa: E731


def arg(c, flag):
    return c[c.index(flag) + 1] if flag in c else None


# 5. off identity, run_board end to end
trig = lambda r: trigger(r["pads"], r["layers"], r["arrays"])  # noqa: E731
if old is not None and samples:
    pw_arr = [r for r in pick("PW679") if r["arrays"] or r["pads"] > 1656]
    pw_rest = [r for r in pick("PW679") if not (r["arrays"] or r["pads"] > 1656)]
    sel = pick("HT35") + pick("PWM36") + pw_arr + pw_rest[::25]
    if QUICK:
        sel = pick("HT35", ids=("H24", "H37")) + pick("PWM36")[:2] + pw_arr[:2] + pw_rest[:2]
    print("     5. run_board old vs new on %d boards (HT35 %d, PWM36 %d, PW679 %d, of which %d small with an array: REGION)" % (
        len(sel), sum(r["set"] == "HT35" for r in sel), sum(r["set"] == "PWM36" for r in sel),
        sum(r["set"] == "PW679" for r in sel), sum(1 for r in sel if r["arrays"] and today(r["pads"], r["layers"]) == "small")),
        flush=True)
    bad5, bad5b, bad5c, n5, n5c, tiers5, vcap5 = [], [], [], 0, 0, {}, 0
    for i, r in enumerate(sel):
        Ro = run(old, "o%03d" % i, r["path"])
        Rn = run(P, "n%03d" % i, r["path"])
        d = diffs(Ro, Rn)
        if d or Ro["err"]:
            bad5.append((r["set"], r["id"], d, Ro["err"]))
        t = (Rn["pipe"] or {}).get("tier")
        tiers5[t] = tiers5.get(t, 0) + 1
        vcap5 += bool(((Rn["stages"] or {}).get("S3") or {}).get("vcap_opened"))
        if i % 3 == 0:   # other off values on a third of the boards
            for v in ("0", "true"):
                Rv = run(P, "v%03d" % i, r["path"], env={SW: v})
                d = diffs(Ro, Rv, drop_env=(SW,))
                if d:
                    bad5b.append((r["set"], r["id"], v, d))
                drop(Rv)
        if not trig(r):   # switch on, a board without the trigger: as the base (env and the hard_tier record aside)
            R1 = run(P, "w%03d" % i, r["path"], env={SW: "1"})
            d = diffs(Ro, R1, drop_env=(SW,), drop_meta=("hard_tier",))
            if (R1["pipe"] or {}).get("hard_tier", {}).get("hard") is not False:
                d.append("pipeline.json hard_tier %s" % (R1["pipe"] or {}).get("hard_tier"))
            if d:
                bad5c.append((r["set"], r["id"], d))
            n5c += 1
            drop(R1)
        n5 += 1
        drop(Ro, Rn)
        if (i + 1) % 20 == 0:
            print("     ... %d boards, %.0f s" % (i + 1, time.time() - T0), flush=True)
    check("5. off (unset): run_board of %s = this file on %d boards (calls, env, stages, pipeline.json, row.json, "
          "files, t_det); tiers %s; vcap rerun on %d" % (BASE, n5, tiers5, vcap5), not bad5)
    if bad5:
        print("     ", bad5[:5])
    check("5. off ('0', 'true'): the same, env aside (%d board runs each)" % len(range(0, len(sel), 3)), not bad5b)
    if bad5b:
        print("     ", bad5b[:5])
    check("5. on, boards without the trigger (%d): as %s, env aside; pipeline.json adds only hard_tier {hard: false}"
          % (n5c, BASE), not bad5c)
    if bad5c:
        print("     ", bad5c[:5])
    # scenarios: the repair loop (12 unconnected), adaptive S3, both, S3 without opens; off
    scen = pick("HT35", ids=("H24",)) + pick("PWM36")[:1] + pw_rest[:2]
    bad5d = []
    for i, r in enumerate(scen):
        for nm, kw in (("rep", {"unc": 12}), ("adapt", {"adapt": True}), ("both", {"unc": 12, "adapt": True}),
                       ("noopen", {"opens": False})):
            Ro = run(old, "so%d%s" % (i, nm), r["path"], **kw)
            Rn = run(P, "sn%d%s" % (i, nm), r["path"], **kw)
            d = diffs(Ro, Rn)
            if d or Ro["err"]:
                bad5d.append((r["set"], r["id"], nm, d, Ro["err"]))
            if nm == "both" and i == len(scen) - 1:
                check("5. scenario sanity (small PW board, adapt + repair): adaptive reruns and repair loops ran",
                      len(calls_of(Rn, "pcbr detail")) > 1 and len(calls_of(Rn, "pcbr opt")) > 2)
            drop(Ro, Rn)
    check("5. off, repair loop / adaptive S3 / both / S3 without opens, on %d boards: %s = this file" % (len(scen), BASE),
          not bad5d)
    if bad5d:
        print("     ", bad5d[:5])

# 6. on: the hard tier
if H is not None and samples:
    ht = pick("HT35")
    if QUICK:
        ht = pick("HT35", ids=("H24", "H31", "H10", "H37"))
    tl3 = P.LIMITS_H["S3"] * 0.75
    k5 = P.WORK_PER_REF_S["hard"]["S5"]
    tl5 = H["s5_open"] * 0.8 * k5
    bad6, nv = [], 0
    for i, r in enumerate(ht):
        R = run(P, "h%03d" % i, r["path"], env={SW: "1"})
        pipe = R["pipe"] or {}
        d3 = calls_of(R, "pcbr detail")
        o5 = [(c, kw) for c, kw in calls_of(R, "pcbr opt") if "--time-limit" in c]
        s0h = [kw["timeout"] for c, kw in calls_of(R, "pcbr opt") if "--time-limit" not in c]
        vc = bool(((R["stages"] or {}).get("S3") or {}).get("vcap_opened"))
        nv += vc
        why = []
        if pipe.get("tier") != "hard" or not trig(r):
            why.append("tier %s" % pipe.get("tier"))
        if ([arg(c, "--time-limit") for c, _ in d3] != [str(tl3)] * (2 if vc else 1)
                or [kw["timeout"] for _, kw in d3] != [P._s3_kill(tl3)] * (2 if vc else 1)):
            why.append("S3 argv / kill %s" % [(arg(c, "--time-limit"), kw["timeout"]) for c, kw in d3])
        if [arg(c, "--time-limit") for c, _ in o5] != ["%.1f" % tl5] or [kw["timeout"] for _, kw in o5] != [tl5 * P.S5_BACKSTOP + 60]:
            why.append("S5 argv / kill %s" % [(arg(c, "--time-limit"), kw["timeout"]) for c, kw in o5])
        if s0h != [P.LIMITS_M["S0h"]]:
            why.append("S0h timeout %s" % s0h)
        if pipe.get("limits") != dict(P.LIMITS_H, S5=H["s5_open"]):
            why.append("limits %s" % pipe.get("limits"))
        if (R["stages"] or {}).get("S3", {}).get("tier") != "hard" or (pipe.get("hard_tier") or {}).get("hard") is not True:
            why.append("records %s %s" % ((R["stages"] or {}).get("S3", {}).get("tier"), pipe.get("hard_tier")))
        if R["err"] or (R["rowfile"] or {}).get("error"):
            why.append("error %s %s" % (R["err"], (R["rowfile"] or {}).get("error")))
        if why:
            bad6.append((r["id"], why))
        drop(R)
    check("6. on, %d HT boards: all hard; every pcbr detail run --time-limit %s, kill %.0f s (the vcap rerun too, on %d "
          "boards); S5 --time-limit %.1f (S3 left nets open), kill %.0f s; S0h (judge side) timeout %s as before; records"
          % (len(ht), tl3, P._s3_kill(tl3), nv, tl5, tl5 * P.S5_BACKSTOP + 60, P.LIMITS_M["S0h"]), not bad6 and (QUICK or nv >= 1))
    if bad6:
        print("     ", bad6[:5])
    h24 = pick("HT35", ids=("H24",))
    if h24:
        s = h24[0]["path"]
        R = run(P, "hn", s, env={SW: "1"}, opens=False)
        o5 = [c for c, _ in calls_of(R, "pcbr opt") if "--time-limit" in c]
        check("6. on, S3 left no net open: S5 at LIMITS_H['S5'] %s (--time-limit %.1f), no formula" % (
            P.LIMITS_H["S5"], P.LIMITS_H["S5"] * 0.8 * k5),
            [arg(c, "--time-limit") for c in o5] == ["%.1f" % (P.LIMITS_H["S5"] * 0.8 * k5)] and R["pipe"]["limits"]["S5"] == P.LIMITS_H["S5"])
        drop(R)
        R = run(P, "ha", s, env={SW: "1"}, adapt=True)
        check("6. on + PCBR_S3_ADAPT: one S3 run, no adaptive step, sig without |adapt",
              len(calls_of(R, "pcbr detail")) == 1 and "s3_adapt" not in R["stages"]["S3"] and "|adapt" not in R["stages"]["S3"]["sig"]
              and R["pipe"]["tier"] == "hard")
        # S3 ROOM (12-06): the fake's S3 runs take ~0 s, so the room before S3_ROOM_END_S allows the top multiplier
        P.S3_ROOM = True
        try:
            Rm = run(P, "hm", s, env={SW: "1"}, limits={"S3": 40})   # the fake: fewer opens at a larger limit below ~600
            P.S3_ROOM_FILL = 0.7
            Rmf = run(P, "hmf", s, env={SW: "1"}, limits={"S3": 40})
            P.S3_ROOM_FILL = 1.0
            P.S3_ROOM_DETBASE = True
            Rmd = run(P, "hmd", s, env={SW: "1"}, limits={"S3": 40})
            P.S3_ROOM_DETBASE = False
            P.S3_ROOM_END_S = 0.0
            Rm0 = run(P, "hm0", s, env={SW: "1"})
        finally:
            P.S3_ROOM, P.S3_ROOM_END_S, P.S3_ROOM_FILL, P.S3_ROOM_DETBASE = False, 1500.0, 1.0, False
        smd = (Rmd["stages"] or {}).get("S3") or {}
        check("6. on + S3 ROOM DETBASE (12-07): the kept rerun leaves the base run(s) on t_det (S3 record t_det_s, its "
              "extra t_det_extra_s3, as S3_ADAPT); off (the plain ROOM run): no t_det_s on S3; sig |room1500d|",
              not Rmd["err"] and (smd.get("s3_room") or {}).get("kept") is True and "t_det_s" in smd
              and "t_det_extra_s3" in smd and "|room1500d|" in smd.get("sig", "")
              and "t_det_s" not in ((Rm["stages"] or {}).get("S3") or {})) \
            or print("     ", Rmd["err"], {k: smd.get(k) for k in ("t_det_s", "t_det_extra_s3", "sig")})
        drop(Rmd)
        smf = (Rmf["stages"] or {}).get("S3") or {}
        rmf = smf.get("s3_room") or {}
        check("6. on + S3 ROOM FILL 0.7: record fill 0.7, still the top multiplier (fake S3 ~0 s), sig |room1500f0.7|",
              not Rmf["err"] and rmf.get("fill") == 0.7 and rmf.get("mult") == 8.0 and "|room1500f0.7|" in smf.get("sig", "")) \
            or print("     ", Rmf["err"], rmf, smf.get("sig"))
        dm = calls_of(Rm, "pcbr detail")
        sm = (Rm["stages"] or {}).get("S3") or {}
        rm = sm.get("s3_room") or {}
        nb = len(dm) - 1
        check("6. on + S3 ROOM: S3's run(s) at %s, then one rerun from scratch at 8 x (--time-limit %s, the same board copy, "
              "--pre and env), its kill min(_s3_kill, room + 60); fewer open connections: kept (detail_base.routes = the base), "
              "record s3_room, sig |room1500" % (30.0, 240.0),
              not Rm["err"] and nb >= 1 and [arg(c, "--time-limit") for c, _ in dm] == ["30.0"] * nb + ["240.0"]
              and abs(dm[-1][1]["timeout"] - min(P._s3_kill(240.0), rm.get("room_s", 0) + 60.0)) < 0.1
              and dm[-1][0][2] == dm[-2][0][2] and dm[-1][0][8:] == dm[-2][0][8:]
              and rm.get("mult") == 8.0 and rm.get("kept") is True and rm.get("oc_room") < rm.get("oc_base")
              and os.path.exists(os.path.join(Rm["wd"], "detail_base.routes")) and "|room1500|" in sm.get("sig", "")) \
            or print("     ", Rm["err"], [(arg(c, "--time-limit"), kw.get("timeout")) for c, kw in dm], rm, sm.get("sig"))
        rm0 = ((Rm0["stages"] or {}).get("S3") or {}).get("s3_room") or {}
        check("6. on + S3 ROOM, no room (S3_ROOM_END_S 0): no rerun, record skipped",
              not Rm0["err"] and all(arg(c, "--time-limit") == str(tl3) for c, _ in calls_of(Rm0, "pcbr detail"))
              and (rm0.get("skipped") or "").startswith("mult ") and "mult" not in rm0) or print("     ", rm0)
        drop(Rm, Rmf, Rm0)
        R0 = run(P, "h0", s)
        ks0 = (R0["rowfile"] or {}).get("kicad_steps") or []
        check("6. fakes (router 1b94070): fake_signoff takes signoff.signoff's parameters (where=, no ref_cache / ref_from); "
              "every S0 / S0j KiCad step (strip, pass1 / S0, ref / S0j) ran once, ok, its report written by that attempt; no "
              "retry in the log; each step its own 32-hex call_id; the sign-off's where S6",
              inspect.signature(fake_signoff) == inspect.signature(SG.signoff)
              and [(x["step"], x["where"], len(x["tries"]), x["ok"], all(t["report"] for t in x["tries"])) for x in ks0]
              == [("strip", "S0", 1, True, True), ("pass1", "S0", 1, True, True), ("ref", "S0j", 1, True, True)]
              and not any("retry" in e for e in (R0["pipe"] or {}).get("log") or [] if isinstance(e, dict))
              and all(_HEX32.fullmatch(str(x.get("call_id"))) for x in ks0) and len({x.get("call_id") for x in ks0}) == len(ks0)
              and R0["sign_where"] == ["S6"])
        sg = lambda R_, st: R_["stages"][st]["sig"]  # noqa: E731
        check("6. S3 and S5 signatures carry |hard before the arm / mode suffix (|L0 last), so a medium stage is never "
              "resumed as a hard one: %s / %s" % (sg(R, "S3").split("|", 1)[1], sg(R, "S5").split("|", 1)[1]),
              "|hard" in sg(R, "S3") and "|hard" in sg(R, "S5") and sg(R, "S3").endswith("|L0") and sg(R, "S5").endswith("|L0")
              and "|hard" not in sg(R0, "S3") + sg(R0, "S5") and sg(R, "S3") != sg(R0, "S3") and sg(R, "S0") == sg(R0, "S0"))
        drop(R, R0)
        R = run(P, "hr", s, env={SW: "1"}, unc=12)
        rep = [(c, kw) for c, kw in calls_of(R, "pcbr opt") if "rep1_in.routes" in " ".join(map(str, c))]
        tdet = R["pipe"]["t_det_before_s6"]
        budget = P.BOARD_BUDGET["hard"] - (tdet + P.S6_NOM["hard"])
        want = "%.0f" % (max(10.0, min(H["s5_open"] * 0.8 * 2, budget * 0.5)) * k5)
        check("6. on, 12 unconnected: the repair loop runs on BOARD_BUDGET['hard'] %.0f through its own formula (t_det %.2f, "
              "budget %.2f, first loop --time-limit %s)" % (P.BOARD_BUDGET["hard"], tdet, budget, want),
              len(rep) == 1 and arg(rep[0][0], "--time-limit") == want and R["rowfile"].get("s6_repair"))
        tdet_want = P.S0_NOM["hard"] + 0.9 * tl3 / P.WORK_PER_REF_S["hard"]["S3"] + 0.9 * tl5 / k5
        check("6. t_det before S6 = S0_NOM['hard'] + S3 work / k3 + S5 work / k5 (%.2f)" % tdet_want, abs(tdet - tdet_want) < 0.05)
        check("6. the repair loop's sign-offs are labelled S6 repair <k> (router 1b94070's where=): %s" % R["sign_where"],
              R["sign_where"][:2] == ["S6", "S6 repair 1"] and not (R["rowfile"] or {}).get("error"))
        drop(R)
        R = run(P, "hl", s, env={SW: "1"}, limits={"S3": 100.0, "S5": 200.0})
        d3 = calls_of(R, "pcbr detail")
        o5 = [c for c, _ in calls_of(R, "pcbr opt") if "--time-limit" in c]
        check("6. on, --limits S3=100,S5=200: an explicit limit wins (S3 --time-limit 75.0, kill %.0f; S5 160.0)" % P._s3_kill(75.0),
              [arg(c, "--time-limit") for c, _ in d3] == ["75.0"] and [kw["timeout"] for _, kw in d3] == [P._s3_kill(75.0)]
              and [arg(c, "--time-limit") for c in o5] == ["160.0"])
        drop(R)
        R = run(P, "hc", s, env={SW: "1"}, cut=True)
        d3 = calls_of(R, "pcbr detail")
        check("6. on, S3 ends on our timeout: the row is the detail failure it always was (rc=-9), kill %.0f s, no cap record"
              % P._s3_kill(tl3), (R["rowfile"] or {}).get("error", "").startswith("detail failed rc=-9")
              and [kw["timeout"] for _, kw in d3] == [P._s3_kill(tl3)] and not any("hard" in k for k in R["pipe"] if k != "hard_tier"))
        drop(R)
        if old is not None:
            Ro, Rn = run(old, "ho", s), run(P, "he", s, env={SW: ""})
            check("6. off (empty value) on an HT board: as %s" % BASE, not diffs(Ro, Rn, drop_env=(SW,)))
            drop(Ro, Rn)

# ---------------------------------------------------------------- 7. source
if old is not None:
    src_o = open(OLD, encoding="utf-8").read()
    src_n0 = open(P.__file__, encoding="utf-8").read()

    def ladder_norm(src):
        """Branch `ladder` (hardtier + planefirst + escfirst): the S3 calls carry PLANEFIRST's / ESCFIRST's argument
        plumbing (s3_argv, s3_env, the S3 copy b3 / bv3 / bx3 and its restore). Mapped back here so the checks below
        compare HARDTIER's own lines; the S1p / S1e blocks themselves are cut (test_planefirst / test_ladder check them).
        A no-op on branch hardtier."""
        for a, b in (("    # ---- S1p PLANEFIRST", "    # ---- S3 detail"),):
            if a in src:
                i = src.index(a)
                src = src[:i] + src[src.index(b, i):]
        out = []
        for ln in src.split("\n"):
            if "_s3_board(" in ln or "_s3_source(" in ln:
                continue
            ln = (ln.replace(" + s3_argv", "").replace("dict(_env_rust(), **s3_env)", "_env_rust()")
                  .replace('"detail", bx3,', '"detail", board_file,').replace('"detail", bv3,', '"detail", bv,')
                  .replace('"detail", b3,', '"detail", board_file,'))
            out.append(ln)
        return "\n".join(out)
    src_n = ladder_norm(src_n0)

    def block(src, a, b):
        i = src.index(a)
        return src[i:src.index(b, i + len(a))]

    for nm, a, b in (("adaptive S3 block (PCBR_S3_ADAPT)", "            if ok and S3_ADAPT and S3_CAP_REF.get(tier) and _open_time",
                      "            if bs3:"),
                     ("REPAIR_MAX_UNC line", "REPAIR_MAX_UNC = ", "\n"),
                     ("_s3_kill", "def _s3_kill(", "def _backstop("),
                     ("S3_BACKSTOP / HT_TIMEOUT lines", "S3_BACKSTOP = ", "PW_TIMEOUT"),
                     ("S0 ingest + S0j judge side", "    # ---- S0 ingest.", "    board_file = p(\"board.pcbr\")"),
                     ("S0h human trim (judge side)", "    # ---- S0h human trim", "    # ---- S3 detail"),
                     ("S6 sign-off block", "    # ---- S6 sign-off", "    if row is None:"),
                     ("repair_loop", "def repair_loop(", "def _vias_over("),
                     ("ledger", "def ledger(", "def run_board(")):
        try:
            check("7. unchanged: %s" % nm, block(src_o, a, b) == block(src_n, a, b))
        except ValueError:
            check("7. unchanged: %s (marker not found)" % nm, False)
    S3CALL = 'rc, out, err, dt = _run_router(cmd, _s3_kill(lim["S3"] * 0.75), _env_rust(), log, wd)'
    check("7. both S3 calls (strict, vcap rerun) keep %s's kill _s3_kill(lim['S3'] * 0.75); no wall cap in the file" % BASE,
          src_o.count(S3CALL) == src_n.count(S3CALL) == 2 and "KILL_CAP" not in src_n and "kill3" not in src_n)
    ADDED5 = ('        elif tier == "hard" and "S5" not in (limits or {}) and stages.get("S3", {}).get("open"):\n'
              '            lim["S5"] = HARD_TIER["s5_open"]   # HARDTIER: nets left open by S3: a fixed limit, no formula\n')
    SIG5_N = ('        sig5 = (_sig([pcbr, board_file, p("detail.routes")] + ([p("human_trim.routes"), p("human_stats.json")] if HUMAN_REF else [])\n'
              '                     + [os.path.join(HERE, "plan_nets.py")]) + "|S5=%d|K5=%.2f" % (round(lim["S5"]), k5)\n'
              '                + ("|hard" if tier == "hard" else "") + _arm_sig() + MODE_SIG)\n')
    SIG5_O = ('        sig5 = _sig([pcbr, board_file, p("detail.routes")] + ([p("human_trim.routes"), p("human_stats.json")] if HUMAN_REF else [])\n'
              '                    + [os.path.join(HERE, "plan_nets.py")]) + "|S5=%d|K5=%.2f" % (round(lim["S5"]), k5) + _arm_sig() + MODE_SIG\n')
    b5o = block(src_o, "    # ---- S5 opt", "    meta[\"t_det_before_s6\"]")
    b5n = block(src_n, "    # ---- S5 opt", "    meta[\"t_det_before_s6\"]")
    check("7. S5 block: %s's plus exactly the hard S5 branch (2 lines) and sig5's |hard token" % BASE,
          b5n.count(ADDED5) == 1 and b5n.count(SIG5_N) == 1 and b5n.replace(ADDED5, "").replace(SIG5_N, SIG5_O) == b5o)
    check("7. today's tier expression is still the off path (once, in _board_tier)", src_n.count(
        'tier = "medium" if (n_layers > 2 or n_pads > LARGE_2L_PADS) else "small"') == 1)
    dl = list(difflib.unified_diff(src_o.splitlines(), src_n0.splitlines(), lineterm="", n=0))
    plus = sum(1 for x in dl if x.startswith("+") and not x.startswith("+++"))
    minus = sum(1 for x in dl if x.startswith("-") and not x.startswith("---"))
    print("     pipeline.py vs %s: +%d -%d lines" % (BASE, plus, minus))
    summary["diff"] = {"plus": plus, "minus": minus}

summary.update(fail=FAIL, notes=NOTES, seconds=round(time.time() - T0, 1))
if OUT:
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
testkeep.rmtree(TMP, ignore_errors=True)
print("%.0f s" % (time.time() - T0))
print("FAILED (%d): %s" % (len(FAIL), FAIL) if FAIL else "all ok")
sys.exit(1 if FAIL else 0)
