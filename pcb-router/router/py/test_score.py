"""Unit tests of score.py (MERGED.md P4 done-check 1): B's X / Y / Z example, ties, anchors, band, zero-via cap, the
order property. venv python -I test_score.py [py dir]"""
import os
import random
import sys

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__)))
import score  # noqa: E402

FAIL = []


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)


def c(opens=0, errors=0, vias=0, wl=100.0, ignored=None):
    return {"opens": opens, "errors": errors, "ignored": ignored, "vias": vias, "wl": float(wl)}


X, Y, Z = c(vias=10, wl=100), c(vias=8, wl=104), c(vias=12, wl=98)
# B's example (MERGED 2.2): the set-relative band keeps Y of {X, Y} and X of {X, Y, Z}; the anchored F keeps Y in both
check("XYZ: {X,Y} keeps Y", score.kept_of([X, Y]) == 1)
check("XYZ: {X,Y,Z} keeps Y", score.kept_of([X, Y, Z]) == 1)
check("XYZ: {X,Z,Y} keeps Y", score.kept_of([X, Z, Y]) == 2)
check("XYZ: Z alone after X: Z (12 vias) not kept over X (10)", score.kept_of([X, Z]) == 0)

# ties: identical numbers -> the earlier generator
check("tie: equal candidates keep the first", score.kept_of([c(vias=3, wl=50), c(vias=3, wl=50)]) == 0)
check("tie: equal candidates, three", score.kept_of([c(vias=3, wl=50)] * 3) == 0)

# steps 1 and 2 dominate
check("opens first: fewer opens wins over everything", score.kept_of([c(opens=1, vias=0, wl=10), c(opens=0, vias=50, wl=999)]) == 1)
check("errors second", score.kept_of([c(errors=2, vias=0, wl=10), c(errors=1, vias=9, wl=500)]) == 1)
check("opens before errors", score.kept_of([c(opens=0, errors=5), c(opens=1, errors=0)]) == 0)

# band anchored at the first candidate of the same steps 1-2 values
base = c(vias=10, wl=100)
check("inside band: fewer vias at +5 % wins", score.kept_of([base, c(vias=9, wl=105)]) == 1)
check("outside band: fewer vias at +5.1 % loses", score.kept_of([base, c(vias=9, wl=105.1)]) == 0)
check("zero-via complete: inside up to +15 %", score.kept_of([base, c(vias=0, wl=115)]) == 1)
check("zero-via complete: outside beyond +15 %", score.kept_of([base, c(vias=0, wl=115.2)]) == 0)
check("zero-via with an open: tau, not tau0", score.kept_of([c(opens=1, vias=10, wl=100), c(opens=1, vias=0, wl=110)]) == 0)
check("shorter with more vias inside band: vias decide", score.kept_of([base, c(vias=11, wl=90)]) == 0)
check("equal vias: WL decides", score.kept_of([base, c(vias=10, wl=99.9)]) == 1)
# a later class gets its own anchor: the completed candidate's band is from the first complete one, not the open base
op = c(opens=2, vias=3, wl=80)
g1 = c(opens=0, vias=12, wl=120)
g2 = c(opens=0, vias=10, wl=127)   # +5.8 % over g1: outside g1's band
g3 = c(opens=0, vias=10, wl=125)   # +4.2 %: inside
check("class anchor: complete g1 replaces open base", score.kept_of([op, g1]) == 1)
check("class anchor: g2 outside g1's band", score.kept_of([op, g1, g2]) == 1)
check("class anchor: g3 inside g1's band, fewer vias", score.kept_of([op, g1, g3]) == 2)
L = score.Ledger()
for o in (op, g1, g3):
    L.add("g", o)
check("class anchor recorded", [x["anchor"] for x in L.cands] == [0, 1, 1])

# invalid candidates (crash / no sign-off) are recorded, never kept
L = score.Ledger()
L.add("base", c(vias=5, wl=50))
L.add("G1", {"opens": None, "errors": 0, "ignored": None, "vias": 0, "wl": None})
check("invalid never kept", L.kept == 0 and L.cands[1]["key"] is None)
L2 = score.Ledger()
L2.add("base", None)
L2.add("G1", c(vias=1))
check("invalid baseline: the first valid candidate is kept", L2.kept == 1)
L3 = score.Ledger()
L3.add("base", None)
r3 = L3.record()
check("invalid baseline alone: record() works, kept None, anchor None", r3["kept"] is None and r3["anchor"] is None)

# step 3 is off: the ignored counts do not enter
check("step 3 off", score.kept_of([c(vias=5, ignored=9), c(vias=5, ignored=0)]) == 0)
score.STEP3 = True
check("step 3 on: cleaner and near -> kept", score.kept_of([c(vias=5, wl=100, ignored=9), c(vias=6, wl=101, ignored=0)]) == 1)
check("step 3 on: cleaner but far (WL +9 %) -> no credit", score.kept_of([c(vias=5, wl=100, ignored=9), c(vias=4, wl=109, ignored=0)]) == 0)
score.STEP3 = False

# own(): sign-off fields only
row = {"unconnected": 2, "drc_route_errors": 1, "vias": 7, "wl_exact_mm": 123.4567, "wl_mm": 123.5, "all4": True,
       "vias_ref": 3, "wl_ref_trim_mm": 1.0, "excess_drc": 9}
o = score.own(row)
check("own(): numbers", o == {"opens": 2, "errors": 1, "ignored": None, "vias": 7, "wl": 123.4567})
row2 = dict(row)
for k in ("all4", "vias_ref", "wl_ref_trim_mm", "excess_drc"):
    row2[k] = "changed"
check("own(): judge fields do not enter", score.own(row2) == o)
check("own(): route_by_type fallback", score.own({"unconnected": 0, "drc_route_by_type": {"a": 2, "b": 1}, "vias": 0, "wl_mm": 5})["errors"] == 3)
# a row without a via count is not a zero-via candidate (design\LEAKWL_DECISION.md, small items)
nov = score.own({"unconnected": 0, "drc_route_errors": 0, "wl_exact_mm": 50.0})
check("own(): missing vias -> vias None, not 0", nov["vias"] is None)
check("own(): missing vias -> invalid", not score.valid(nov))
check("own(): vias None -> invalid", not score.valid(score.own({"unconnected": 0, "vias": None, "wl_mm": 5})))
check("own(): vias 0 stays a valid zero-via candidate", score.valid(score.own({"unconnected": 0, "vias": 0, "wl_mm": 5})))
L = score.Ledger()
L.add("base", c(vias=3, wl=60))
L.add("G1", nov)
check("missing vias: never kept, even when shorter", L.kept == 0 and L.cands[1]["key"] is None)

# the order property: adding candidates one at a time, the kept one changes only to the new candidate, and the kept
# candidate of a set does not depend on the order of the later generators beyond generator order itself
rng = random.Random(7)
bad = 0
for t in range(3000):
    n = rng.randint(2, 9)
    cs = [c(opens=rng.choice([0, 0, 0, 1, 2]), errors=rng.choice([0, 0, 1]), vias=rng.randint(0, 12),
            wl=round(rng.uniform(90, 112), 1)) for _ in range(n)]
    if rng.random() < 0.3:
        cs[rng.randrange(n)] = dict(cs[0])   # exact ties with the baseline
    L = score.Ledger()
    prev = None
    for j, o in enumerate(cs):
        L.add(j, o)
        if prev is not None and L.kept not in (prev, j):
            bad += 1
        prev = L.kept
check("order property: 0 replacements by an older candidate in 3000 random ledgers", bad == 0)

# ---- PCBR_F_BAND2 (design\LEAKWL_FABLE_A.md 2 P1; design\LEAKWL_DECISION.md T1)
check("BAND2 off by default", score.BAND2 is False and score.BAND2_P == "25")
rng = random.Random(11)
same = True
for t in range(5000):
    a_ = c(opens=rng.choice([0, 0, 1]), vias=rng.randint(0, 12), wl=round(rng.uniform(50, 150), 2))
    o_ = c(opens=a_["opens"], vias=rng.randint(0, 12), wl=round(rng.uniform(50, 150), 2))
    for tau0 in (None, 0.10):
        t0 = score.TAU0 if tau0 is None else tau0
        lim = (1.0 + (t0 if (o_["opens"] == 0 and o_["vias"] == 0) else score.TAU)) * a_["wl"]
        want = (o_["opens"], o_["errors"], 0, 0 if o_["wl"] <= lim + 1e-9 else 1, o_["vias"], o_["wl"])
        same = same and score.key(o_, a_, None, tau0) == want
check("BAND2 off: key() is the F of MERGED 2.2 on 10000 random pairs", same)
L = score.Ledger()
L.add("base", c(vias=1, wl=290.96))
check("BAND2 off: record() has no band2 field", "band2" not in L.record()["f"])

score.BAND2 = True
P_, Q_ = c(vias=1, wl=290.96), c(vias=2, wl=243.94)
for price in ("25", "low"):
    score.BAND2_P = price
    s = " (p %s)" % price
    check("BAND2: XYZ {X,Y} keeps Y" + s, score.kept_of([X, Y]) == 1)
    check("BAND2: XYZ {X,Y,Z} keeps Y" + s, score.kept_of([X, Y, Z]) == 1)
    check("BAND2: XYZ {X,Z,Y} keeps Y" + s, score.kept_of([X, Z, Y]) == 2)
    check("BAND2: (1, 290.96) then (2, 243.94) keeps the second" + s, score.kept_of([P_, Q_]) == 1)
    check("BAND2: (2, 243.94) then (1, 290.96) keeps the first, the same board" + s, score.kept_of([Q_, P_]) == 0)
    check("BAND2: key of (2, 243.94) at anchor (1, 290.96) is below (-1)" + s, score.key(Q_, P_)[3] == -1)
    # clause (b): 52 -> 67 vias for 74 mm, 4.9 mm per via, under both prices -> the baseline stays
    check("BAND2: clause (b) keeps the baseline" + s, score.kept_of([c(vias=52, wl=1000), c(vias=67, wl=926)]) == 0)
    # complete zero-via anchor against a candidate 10 % shorter with a via: tau0 = 15 % keeps the anchor
    check("BAND2: zero-via anchor vs 10 % shorter, tau0 15 %: anchor kept" + s,
          score.kept_of([c(vias=0, wl=100), c(vias=1, wl=90)]) == 0)
    check("BAND2: fewer vias and outside the swapped band: below, kept" + s,
          score.key(c(vias=2, wl=90), c(vias=3, wl=100))[3] == -1 and score.kept_of([c(vias=3, wl=100), c(vias=2, wl=90)]) == 1)
    check("BAND2: never below and outside at once" + s,
          all(not (score.band(o, a) and score.below(o, a))
              for a in (c(vias=v, wl=w) for v in (0, 1, 5) for w in (50, 100, 400))
              for o in (c(vias=v, wl=w) for v in (0, 1, 2, 6, 9) for w in (40, 49, 52, 90, 100, 104, 106, 380, 420))))
# the price: anchor (1, 100), candidate (2, 90) saves 10 mm for one via: below at "low" (p = 6 mm), not at "25"
score.BAND2_P = "25"
check("BAND2 p 25: 10 mm for a via is not enough", score.p_low(c(wl=100)) == 25.0 and score.kept_of([c(vias=1, wl=100), c(vias=2, wl=90)]) == 0)
check("BAND2 p 25: 30 mm for a via is", score.kept_of([c(vias=1, wl=100), c(vias=2, wl=70)]) == 1)
check("BAND2 p 25: tau0 10 %, zero-via anchor, 10 mm per via: anchor kept",
      score.kept_of([c(vias=0, wl=100), c(vias=1, wl=90)], tau0=0.10) == 0)
score.BAND2_P = "low"
check("BAND2 p low: clamp(0.06 x 100, 5, 25) = 6", abs(score.p_low(c(wl=100)) - 6.0) < 1e-12)
check("BAND2 p low: clamp at 5 and 25", score.p_low(c(wl=40)) == 5.0 and score.p_low(c(wl=1000)) == 25.0)
check("BAND2 p low: 10 mm for a via is enough", score.kept_of([c(vias=1, wl=100), c(vias=2, wl=90)]) == 1)
check("BAND2 p low: tau0 10 %, zero-via anchor, 10 mm per via: candidate kept",
      score.kept_of([c(vias=0, wl=100), c(vias=1, wl=90)], tau0=0.10) == 1)
score.BAND2_P = "25"
# the step: anchor (3, 100); C1 (2, 99) inside with fewer vias; C2 (4, 70) below (30 mm for a via) beats C1
check("BAND2: a below candidate outranks an inside one with fewer vias",
      score.kept_of([c(vias=3, wl=100), c(vias=2, wl=99), c(vias=4, wl=70)]) == 2)
check("BAND2: (4, 80) saves 20 mm < 25: not below, the inside one stays",
      score.kept_of([c(vias=3, wl=100), c(vias=2, wl=99), c(vias=4, wl=80)]) == 1)
L = score.Ledger()
L.add("base", P_)
L.add("r25", Q_)
r = L.record()
check("BAND2: record() states the switch", r["f"].get("band2") is True and r["f"].get("band2_p") == "25" and r["kept"] == 1)
score.BAND2_P = "12.5"
try:
    score.p_low(c(wl=100))
    check("BAND2: an undeclared price is refused", False)
except ValueError:
    check("BAND2: an undeclared price is refused", True)
score.BAND2_P = "25"
# the order property under BAND2: the key is still fixed from the anchor (MERGED 2.2)
for price in ("25", "low"):
    score.BAND2_P = price
    rng = random.Random(13)
    bad = 0
    for t in range(3000):
        n = rng.randint(2, 9)
        cs = [c(opens=rng.choice([0, 0, 0, 1, 2]), errors=rng.choice([0, 0, 1]), vias=rng.randint(0, 12),
                wl=round(rng.uniform(70, 130), 1)) for _ in range(n)]
        L = score.Ledger()
        prev = None
        for j, o in enumerate(cs):
            L.add(j, o)
            if prev is not None and L.kept not in (prev, j):
                bad += 1
            prev = L.kept
    check("BAND2 (p %s): order property, 0 replacements by an older candidate in 3000 random ledgers" % price, bad == 0)
score.BAND2, score.BAND2_P = False, "25"
# the switch is read from the environment at import
import importlib  # noqa: E402
env0 = {k: os.environ.get(k) for k in ("PCBR_F_BAND2", "PCBR_F_BAND2_P")}
os.environ["PCBR_F_BAND2"] = "1"
os.environ.pop("PCBR_F_BAND2_P", None)
importlib.reload(score)
check("env: PCBR_F_BAND2=1 turns it on, p defaults to 25", score.BAND2 is True and score.BAND2_P == "25")
os.environ["PCBR_F_BAND2_P"] = "low"
importlib.reload(score)
check("env: PCBR_F_BAND2_P=low", score.BAND2 is True and score.BAND2_P == "low")
os.environ["PCBR_F_BAND2_P"] = "20"
try:
    importlib.reload(score)
    check("env: an undeclared PCBR_F_BAND2_P fails at import", False)
except ValueError:
    check("env: an undeclared PCBR_F_BAND2_P fails at import", True)
os.environ["PCBR_F_BAND2"] = "0"
importlib.reload(score)
check("env: PCBR_F_BAND2=0 is off, and an off switch ignores PCBR_F_BAND2_P", score.BAND2 is False)
for k, v in env0.items():
    if v is None:
        os.environ.pop(k, None)
    else:
        os.environ[k] = v
importlib.reload(score)
check("env restored: off", score.BAND2 is False)

# ---- PCBR_F_TAU0: tau0 as a logged run switch
t0env = os.environ.get("PCBR_F_TAU0")
os.environ.pop("PCBR_F_TAU0", None)
importlib.reload(score)
L = score.Ledger()
L.add("base", c(vias=1, wl=100))
check("TAU0 switch unset: TAU0 0.15, nothing in record()", score.TAU0 == 0.15 and score.TAU0_SWITCH is None
      and "PCBR_F_TAU0" not in L.record()["f"] and L.record()["f"]["tau0"] == 0.15)
os.environ["PCBR_F_TAU0"] = "0.10"
importlib.reload(score)
L = score.Ledger()
L.add("base", c(vias=1, wl=100))
L.add("zv", c(vias=0, wl=112))     # +12 %: inside at 15 %, outside at 10 %
r = L.record()
check("TAU0 switch 0.10: used as tau0, written into record()", score.TAU0 == 0.10 and r["f"]["tau0"] == 0.10
      and r["f"].get("PCBR_F_TAU0") == 0.10 and r["kept"] == 0)
check("TAU0 switch 0.10: a passed tau0 still wins", score.kept_of([c(vias=1, wl=100), c(vias=0, wl=112)], tau0=0.15) == 1)
for bad_v in ("abc", "", "0", "1", "1.5", "-0.1", "nan", "inf"):
    os.environ["PCBR_F_TAU0"] = bad_v
    try:
        importlib.reload(score)
        check("TAU0 switch %r refused at import" % bad_v, False)
    except ValueError:
        check("TAU0 switch %r refused at import" % bad_v, True)
if t0env is None:
    os.environ.pop("PCBR_F_TAU0", None)
else:
    os.environ["PCBR_F_TAU0"] = t0env
importlib.reload(score)
check("TAU0 switch restored", score.TAU0 == (0.15 if t0env is None else float(t0env)))

print("ALL OK" if not FAIL else "FAILED: %s" % FAIL)
sys.exit(1 if FAIL else 0)
