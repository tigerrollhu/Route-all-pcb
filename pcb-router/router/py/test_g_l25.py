"""Unit checks of G_L25 and its trigger T_wl (LEAKWL step 3; judge design\\LEAKWL_DECISION.md step 3,
design\\LEAKWL_FABLE_A.md 2 P2b; owner D), without routing: the list order and the default (not listed), the plan,
t_wl's two parts on synthetic own numbers, the trigger reading G_R25's candidate from the ledger, the ledger with
run_board stubbed, and the identity: with G_L25 not listed, ledger() gives the same output as with G_L25 absent from
GENERATORS, except gen_list (the code's generator names). With a second argument (a py dir holding an older
pipeline.py, e.g. `git show f8a1aa4:py/pipeline.py`), the same stubbed boards also go through that file's ledger() and
must give the same json, again except gen_list.

  venv python -I test_g_l25.py <tmp dir> [old py dir]"""
import importlib.util
import json
import os
import shutil
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)

testkeep.start("test_g_l25", sys.argv[1] if len(sys.argv) > 1 else None)
tmp = sys.argv[1]
OLD = sys.argv[2] if len(sys.argv) > 2 else None
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for k in ("PCBR_HUMAN_REF", "PCBR_GENERATORS", "PCBR_F_BAND2", "PCBR_F_BAND2_P", "PCBR_F_TAU0", "PCBR_LAMBDA_FREE_MM",
          "PCBR_LAMBDA_NM", "PCBR_LB_PTH", "PCBR_SEED0"):
    os.environ.pop(k, None)
import pipeline as P  # noqa: E402
import score  # noqa: E402

FAIL = []


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)


P5_LIST = ["G1a", "G1b", "G2", "G_S5R", "G_VIA", "G_OPEN", "G_R25", "G_R100"]
names = [g["name"] for g in P.GENERATORS]
G = {g["name"]: g for g in P.GENERATORS}
GEN0 = list(P.GENERATORS)
check("G_L25 is in GENERATORS once, after G_R25, appended after the P5 list (then only 12-07's G_SEED, G_SEED2, G_SEED3)",
      names.count("G_L25") == 1 and names.index("G_L25") > names.index("G_R25") and names[len(P5_LIST)] == "G_L25"
      and names[:len(P5_LIST)] == P5_LIST and names[len(P5_LIST) + 1:] == ["G_SEED", "G_SEED2", "G_SEED3"])
check("G_L25 is a full run: name, trigger and plan only (no run / bound / from_s3)",
      set(G["G_L25"]) == {"name", "trigger", "plan"})
check("G_L25 plan: {'env': {'PCBR_LAMBDA_FREE_MM': '25'}}, no limits (the baseline's)",
      G["G_L25"]["plan"]({}, {}) == {"env": {"PCBR_LAMBDA_FREE_MM": "25"}})
check("default: PCBR_GENERATORS unset -> no generator", P._gens_on() == [])
os.environ["PCBR_GENERATORS"] = ",".join(P5_LIST)
on = P._gens_on()
check("P5's list (G_L25 not named): the same 8 generator entries, G_L25 not among them",
      [g["name"] for g in on] == P5_LIST and all(a is b for a, b in zip(on, GEN0[:8])))
os.environ["PCBR_GENERATORS"] = "G_L25,G_R25"
check("named: G_L25 runs after G_R25 (GENERATORS order, not the variable's)", [g["name"] for g in P._gens_on()] == ["G_R25", "G_L25"])
os.environ.pop("PCBR_GENERATORS")
check("t_wl uses only declared constants (score.REL_* = 0.06 / 5 / 50; tau / tau0 / p inside score.below)",
      (score.REL_RHO, score.REL_MIN_MM, score.REL_MAX_MM) == (0.06, 5.0, 50.0) and P.WL_RUNGS == ("G_R25", "G_RREL"))


def o(opens=0, errors=0, vias=0, wl=100.0):
    return {"opens": opens, "errors": errors, "ignored": None, "vias": vias, "wl": None if wl is None else float(wl)}


t = P.t_wl
# part 1: clamp(0.06 x WL, 5, 50) < 50, i.e. WL < 833.33 mm
check("part 1: WL 832 -> fires (49.92 mm)", t(o(vias=3, wl=832.0), [])[0] and t(o(vias=3, wl=832.0), [])[1].startswith("t_wl1"))
check("part 1: WL 833 -> fires (49.98 mm)", t(o(vias=3, wl=833.0), [])[0])
check("part 1: WL 834 -> no (clamped to 50 mm)", not t(o(vias=3, wl=834.0), [])[0])
check("part 1: WL 10 -> fires (clamped up to 5 mm)", t(o(wl=10.0), [])[0])
check("no rung, WL over 833: no fire, the reason says no S5 rung ran",
      t(o(vias=1, wl=1000.0), []) == (False, "relative price 50.00 mm (baseline WL 1000.00 mm); no S5 rung ran"))
# part 2: an S5 rung below the band anchored at the baseline (score.below, p = 25 mm by default)
b = o(vias=1, wl=1000.0)
f2 = t(b, [("G_R25", o(vias=2, wl=900.0))])
check("part 2: (2, 900) against (1, 1000): 1000 > 1.05 x 900 and 100 > 25 x 1 -> fires on part 2 only",
      f2[0] and f2[1].startswith("t_wl2: G_R25 below the band") and "t_wl1" not in f2[1])
check("part 2: (2, 960): the baseline is inside its band (1000 <= 1008) -> no", not t(b, [("G_R25", o(vias=2, wl=960.0))])[0])
check("part 2: (6, 900): clause (b) stops it (100 mm for 5 vias <= 25 mm each) -> no", not t(b, [("G_R25", o(vias=6, wl=900.0))])[0])
check("part 2: (1, 940), same vias, shorter by more than 5 % -> fires", t(b, [("G_R25", o(vias=1, wl=940.0))])[0])
check("part 2: (0, 900), fewer vias and shorter -> fires", t(b, [("G_R25", o(vias=0, wl=900.0))])[0])
check("part 2: a rung with another (opens, errors) class is not read (anchor not the baseline)",
      not t(b, [("G_R25", o(opens=1, vias=1, wl=500.0))])[0] and not t(b, [("G_R25", o(errors=2, vias=1, wl=500.0))])[0])
check("part 2: a rung without a valid sign-off is not read", not t(b, [("G_R25", None)])[0]
      and not t(b, [("G_R25", o(vias=None, wl=500.0))])[0])
z = o(vias=0, wl=1000.0)
check("part 2, zero-via complete baseline: tau0 = 15 % from the anchor's side: (1, 900) no, (1, 860) fires",
      not t(z, [("G_R25", o(vias=1, wl=900.0))])[0] and t(z, [("G_R25", o(vias=1, wl=860.0))])[0])
f3 = t(b, [("G_R25", o(vias=2, wl=960.0)), ("G_RREL", o(vias=2, wl=900.0))])
check("part 2: G_RREL when it ran: fires naming G_RREL only", f3[0] and "G_RREL below" in f3[1] and "G_R25 below" not in f3[1])
check("part 2 = score.below on the baseline's class, case by case",
      all(t(b, [("G_R25", x)])[0] == bool(score.below(x, b)) for x in (o(vias=v, wl=w) for v in range(0, 8) for w in (700.0, 900.0, 950.0, 960.0, 1000.0, 1100.0))))
a0096 = t(o(vias=1, wl=290.96), [("G_R25", o(vias=2, wl=243.94))])
check("A's 0096 numbers (1, 290.96) and r25 (2, 243.94): both parts", a0096[0] and "t_wl1" in a0096[1] and "t_wl2" in a0096[1])
check("invalid baseline: never fires", not t(o(vias=None, wl=300.0), [])[0] and not t(None, [])[0])

# the trigger reads the ledger's own numbers: the baseline candidate and the WL_RUNGS candidates added so far
L = score.Ledger()
L.add("base", b)
L.add("G_S5R", o(vias=1, wl=800.0))
L.add("G_R100", o(vias=1, wl=800.0))
check("trigger: G_S5R / G_R100 are not rungs of T_wl; no G_R25 yet -> no fire", not P._wl_trigger({}, {"ledger": L})[0])
L.add("G_R25", o(vias=2, wl=900.0))
check("trigger = t_wl(baseline, [G_R25]) from the ledger", P._wl_trigger({"vias": 99}, {"ledger": L}) == t(b, [("G_R25", o(vias=2, wl=900.0))]))

# ---- the ledger with run_board stubbed
testkeep.rmtree(tmp, ignore_errors=True)
wd = os.path.join(tmp, "wd")
os.makedirs(wd)
calls = []
OWN = {}


def fake_run_board(orig, cdir, bid, pcbr, threads, fs, force, rc, rf, lims, ing, judge_dir=None, candidate=None, repair=True):
    calls.append({"cand": candidate, "lims": dict(lims), "repair": repair, "env": os.environ.get("PCBR_LAMBDA_FREE_MM"),
                  "lambda": P._lambda_mm()})
    v, w = OWN[candidate]
    r = {"unconnected": 0, "drc_route_errors": 0, "vias": v, "wl_exact_mm": w, "time_s": 5.0, "t_det_s": 50.0}
    if os.environ.get("PCBR_LAMBDA_FREE_MM"):   # as run_board writes a P3 arm's switch into the candidate's row
        r.update(arm={"PCBR_LAMBDA_FREE_MM": os.environ["PCBR_LAMBDA_FREE_MM"]}, arm_lambda_mm=P._lambda_mm())
    return r


def stub(mod):
    mod.run_board = fake_run_board
    mod._seed_candidate = lambda ctx, cdir, board=None: os.makedirs(cdir, exist_ok=True)
    mod._drop_kicad = lambda d: None
    mod._install_kept = lambda wd_, cdir: None
    mod._inherit_s3 = lambda c, cdir: 20.0


stub(P)
always = lambda row, ctx: (True, "test")  # noqa: E731
R25 = dict(G["G_R25"], trigger=always, bound=lambda r, c: 40.0)   # the real rung entry, trigger / bound stubbed (no files)
row = {"unconnected": 0, "drc_route_errors": 0, "vias": 1, "wl_exact_mm": 1000.0, "time_s": 100.0, "t_det_s": 200.0}


def run(mod, tier="small", row_=None, limits=None):
    calls.clear()
    ctx = dict(orig="o", wd=wd, jd=wd, board_id="b", pcbr="p", threads=1, ref_cache=None, ref_from=None, limits=limits,
               ingest="i", tier=tier, lim={"S3": 330.0 if tier == "medium" else 40.0}, stages={}, meta={}, bad=None)
    return mod.ledger(dict(row_ or row), ctx, [])


P.GENERATORS[:] = [R25, G["G_L25"]]
os.environ["PCBR_GENERATORS"] = "G_R25,G_L25"
OWN.update({"G_R25": (2, 900.0), "G_L25": (1, 950.0)})
out = run(P)
check("ledger: G_R25 below the band -> G_L25 runs after it", [c["cand"] for c in calls] == ["G_R25", "G_L25"]
      and out["gens"][1]["fired"] and out["gens"][1]["why"].startswith("t_wl2"))
check("ledger: G_L25 runs S3 / S5 / repair at 25 mm (PCBR_LAMBDA_FREE_MM '25', _lambda_mm 25), restored after",
      (calls[1]["env"], calls[1]["lambda"]) == ("25", 25.0) and os.environ.get("PCBR_LAMBDA_FREE_MM") is None and P._lambda_mm() == 50.0)
check("ledger: G_L25 with the baseline's limits (none here) and the repair loop on the small tier",
      calls[1]["lims"] == {} and calls[1]["repair"] is True)
lim_run = run(P, limits={"S3": 55.0, "S5": 20.0})
check("ledger: the baseline's limits pass to G_L25 unchanged", calls[1]["lims"] == {"S3": 55.0, "S5": 20.0})
check("ledger: F keeps G_L25 (1, 950) over the baseline (1, 1000) and G_R25 (2, 900); the run's arm fields, not its",
      out["kept_gen"] == "G_L25" and "arm" not in out and "arm_lambda_mm" not in out and out["vias"] == 1)
OWN["G_R25"] = (2, 960.0)
out = run(P)
check("ledger: G_R25 inside the band, WL 1000 -> G_L25 not run, reason from t_wl",
      [c["cand"] for c in calls] == ["G_R25"] and not out["gens"][1]["fired"]
      and out["gens"][1]["why"] == "relative price 50.00 mm (baseline WL 1000.00 mm); no rung below the band (G_R25)")
out = run(P, row_=dict(row, wl_exact_mm=500.0))
check("ledger: baseline WL 500 -> G_L25 runs on part 1", [c["cand"] for c in calls] == ["G_R25", "G_L25"]
      and out["gens"][1]["why"].startswith("t_wl1"))
os.environ["PCBR_GENERATORS"] = "G_L25"
out = run(P)
check("ledger: G_L25 alone (G_R25 not listed), WL 1000 -> no fire, no S5 rung ran",
      calls == [] and out["gens"][0]["why"].endswith("no S5 rung ran"))
os.environ["PCBR_GENERATORS"] = "G_R25,G_L25"
out = run(P, row_=dict(row, wl_exact_mm=500.0, t_det_s=500.0))
check("ledger, small tier: the board cap holds G_L25 like any full run (500 + 30 + 2 x 30 / 2.2 + 120 > 600)",
      [c["cand"] for c in calls] == ["G_R25"] and "board cap" in out["gens"][1]["why"])
out = run(P, tier="medium", row_=dict(row, wl_exact_mm=500.0))
R_ = 600 - 200 - 30
check("ledger, medium tier: G_L25 takes 2.10's one extra run (S3 min(247, R - 96), S5 96 s, no repair), at 25 mm",
      [c["cand"] for c in calls] == ["G_R25", "G_L25"] and abs(calls[1]["lims"]["S3"] * 0.75 - min(247, R_ - 96)) < 1e-6
      and abs(calls[1]["lims"]["S5"] * 0.8 - 96) < 1e-6 and calls[1]["repair"] is False and calls[1]["env"] == "25")

# ---- identity: G_L25 not listed -> the ledger's output equals the output without G_L25 in GENERATORS (gen_list aside)
cnt = {"n": 0}


def counted_trigger(r, c):
    cnt["n"] += 1
    return G["G_L25"]["trigger"](r, c)


B = {"name": "B", "trigger": always, "plan": lambda r, c: {}}
C = {"name": "C", "trigger": always, "plan": lambda r, c: {"limits": {"S3": 160}}}
L25c = dict(G["G_L25"], trigger=counted_trigger)
OWN.update({"B": (1, 990.0), "C": (0, 1040.0), "G_R25": (2, 900.0)})
CASES = [("small", row), ("small", dict(row, wl_exact_mm=500.0)), ("medium", row), ("small", dict(row, t_det_s=500.0)),
         ("small", dict(row, unconnected=None))]


def dump(x, drop_list=True):
    return json.dumps({k: v for k, v in x.items() if not (drop_list and k == "gen_list")}, sort_keys=True)


def variants(mod, with_l25):
    """(PCBR_GENERATORS value, tier, json, gen_list, calls) for every case and every list that does not name G_L25"""
    res = []
    for val in ("", "B", "B,C", "B,C,G_R25", "G_R25"):
        mod.GENERATORS[:] = [B, C, R25] + ([L25c] if with_l25 else [])
        if val:
            os.environ["PCBR_GENERATORS"] = val
        else:
            os.environ.pop("PCBR_GENERATORS", None)
        for tier, r in CASES:
            out = run(mod, tier, r)
            res.append((val, tier, dump(out), out["gen_list"], json.dumps(calls, sort_keys=True)))
    return res


cnt["n"] = 0
without, with_ = variants(P, False), variants(P, True)
check("identity: %d boards x lists, G_L25 not listed: same json (gen_list aside) and the same run_board calls" % len(without),
      [(a[0], a[1], a[2], a[4]) for a in without] == [(b_[0], b_[1], b_[2], b_[4]) for b_ in with_])
check("identity: gen_list differs only by the appended name G_L25", all(b_[3] == a[3] + ["G_L25"] for a, b_ in zip(without, with_)))
check("identity: G_L25's trigger is never called when it is not listed", cnt["n"] == 0)
if OLD:
    spec = importlib.util.spec_from_file_location("pipeline_old", os.path.join(OLD, "pipeline.py"))
    PO = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(PO)
    old_names = [g["name"] for g in PO.GENERATORS]
    stub(PO)
    old = variants(PO, False)
    check("identity against the old pipeline.py (%s): the same json, gen_list and run_board calls" % OLD,
          [(a[0], a[1], a[2], a[3], a[4]) for a in old] == [(b_[0], b_[1], b_[2], b_[3], b_[4]) for b_ in without])
    check("identity against the old pipeline.py: its GENERATORS names are the new ones without G_L25",
          old_names == names[:-1])
os.environ.pop("PCBR_GENERATORS", None)
P.GENERATORS[:] = GEN0
print("ALL OK" if not FAIL else "FAILED: %s" % FAIL)
sys.exit(1 if FAIL else 0)
