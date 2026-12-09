"""Unit checks of the P5 generator rules without routing (owner D): G1a / G1b triggers on synthetic detail.routes,
the medium-tier extra run of MERGED 2.10 and the small-tier board cap, with run_board stubbed.

  venv python -I test_generators.py <tmp dir>"""
import json
import os
import shutil
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)

testkeep.start("test_generators", sys.argv[1] if len(sys.argv) > 1 else None)
tmp = sys.argv[1]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("PCBR_HUMAN_REF", None)
import pipeline as P  # noqa: E402

FAIL = []


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)


def routes(d, opens, work_s=10.0):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "detail.routes"), "w", encoding="ascii") as f:
        f.write("PCBR-ROUTES 1\nSOURCE x\n" + "".join("OPEN %d %s\n" % (i + 1, r) for i, r in enumerate(opens))
                + "STAT seconds_work %.3f\nEND\n" % work_s)


testkeep.rmtree(tmp, ignore_errors=True)
base, g1a = os.path.join(tmp, "base"), os.path.join(tmp, "g1a")
routes(base, ["time", "blocked"])
routes(g1a, ["blocked"])
ctx = {"wd": base, "dirs": {"base": base}, "lim": {"S3": 40.0}, "kept_dir": base}
G = {g["name"]: g for g in P.GENERATORS}
GEN0 = dict(G)
check("generator list order G1a, G1b, G2", [g["name"] for g in P.GENERATORS][:3] == ["G1a", "G1b", "G2"])
check("G1a fires: S3 stopped on its clock with opens", G["G1a"]["trigger"]({}, ctx)[0])
check("G1b: G1a did not run -> no", not G["G1b"]["trigger"]({}, ctx)[0])
ctx["dirs"]["G1a"] = g1a
check("G1b: G1a's S3 not stopped on its clock -> no", not G["G1b"]["trigger"]({}, ctx)[0])
routes(g1a, ["time"])
check("G1b: G1a's S3 stopped on its clock -> fires", G["G1b"]["trigger"]({}, ctx)[0])
check("G1a / G1b on the medium tier: excluded by Addendum 1, no fire",
      not G["G1a"]["trigger"]({}, dict(ctx, tier="medium"))[0] and not G["G1b"]["trigger"]({}, dict(ctx, tier="medium"))[0]
      and "excluded by Addendum 1" in G["G1a"]["trigger"]({}, dict(ctx, tier="medium"))[1])
check("G1a on the small tier still fires", G["G1a"]["trigger"]({}, dict(ctx, tier="small"))[0])
check("G1a plan: S3 4x", G["G1a"]["plan"]({}, ctx) == {"limits": {"S3": 160.0}})
check("G1b plan: S3 8x", G["G1b"]["plan"]({}, ctx) == {"limits": {"S3": 320.0}})
check("generator list: G1a, G1b, G2, G_S5R, G_VIA, G_OPEN, G_R25, G_R100, G_L25 (LEAKWL step 3, appended), G_SEED, G_SEED2, G_SEED3 (12-07)",
      [g["name"] for g in P.GENERATORS] == ["G1a", "G1b", "G2", "G_S5R", "G_VIA", "G_OPEN", "G_R25", "G_R100", "G_L25",
                                            "G_SEED", "G_SEED2", "G_SEED3"])
check("G_R25 / G_R100 are full runs from the baseline's S3 (plan + bound + from_s3, no run)",
      all(G[n].get("from_s3") and "plan" in G[n] and "bound" in G[n] and "run" not in G[n] for n in ("G_R25", "G_R100")))
check("rung plans: PCBR_LAMBDA_NM 25 / 100 mm, no limits",
      G["G_R25"]["plan"]({}, ctx) == {"env": {"PCBR_LAMBDA_NM": "25000000"}}
      and G["G_R100"]["plan"]({}, ctx) == {"env": {"PCBR_LAMBDA_NM": "100000000"}})
check("G_S5R / G_VIA / G_OPEN are stored-copper generators (run + bound, no plan)",
      all("run" in G[n] and "bound" in G[n] and "plan" not in G[n] for n in ("G_S5R", "G_VIA", "G_OPEN")))

# ---- per-net lower bound from the pins (2.9 / P5) and the G_VIA / G_OPEN / G_S5R triggers, on the repo's tiny board
TINY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples", "tiny", "board.pcbr")
tiny = "".join(ln for ln in open(TINY, encoding="utf-8").read().splitlines(True) if not ln.startswith("#"))   # ASCII, as S0 writes


def board(d, text):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "board.pcbr"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def opt_routes(d, vias, opens=()):
    with open(os.path.join(d, "opt.routes"), "w", encoding="ascii", newline="\n") as f:
        f.write("PCBR-ROUTES 1\nSOURCE x\n" + "".join("V %d 0 %d 5000000 600000 300000\n" % (n, 3000000 + 100000 * i)
                                                      for i, n in enumerate(vias))
                + "".join("OPEN %d blocked\n" % n for n in opens) + "END\n")


s0, s1, s2 = (os.path.join(tmp, x) for x in ("lb_same", "lb_split", "lb_th"))
board(s0, tiny)                                                                     # both pads SMD on F.Cu
board(s1, tiny.replace("PAD 1 1 1 1 8000000 4000000 smd 0", "PAD 1 1 1 1 8000000 4000000 smd 1"))   # F.Cu and B.Cu
board(s2, tiny.replace("PAD 1 1 1 1 8000000 4000000 smd 0", "PAD 1 1 1 1 8000000 4000000 th 0,1"))  # one through-hole
check("lower bound: two SMD pads on one layer -> 0", P._net_lb(os.path.join(s0, "board.pcbr")) == {1: 0})
check("lower bound: SMD pads on F.Cu and B.Cu -> 1", P._net_lb(os.path.join(s1, "board.pcbr")) == {1: 1})
check("lower bound: a through-hole pad counts for every layer -> 0", P._net_lb(os.path.join(s2, "board.pcbr")) == {1: 0})
check("_lb0_nets from _net_lb", P._lb0_nets(os.path.join(s0, "board.pcbr")) == {1}
      and P._lb0_nets(os.path.join(s1, "board.pcbr")) == set())
s3, s4 = os.path.join(tmp, "lb_split_pth"), os.path.join(tmp, "lb_conn")
board(s3, tiny.replace("PAD 1 1 1 1 8000000 4000000 smd 0", "PAD 1 1 1 1 8000000 4000000 smd 1\n"
                       "PAD 2 1 2 1 9000000 4000000 pth 0,1"))   # 0413's case: SMD on F.Cu and B.Cu plus a PTH pad
board(s4, tiny.replace("PAD 0 0 1 1 2000000 4000000 smd 0", "PAD 0 0 1 1 2000000 4000000 conn 0")
      .replace("PAD 1 1 1 1 8000000 4000000 smd 0", "PAD 1 1 1 1 8000000 4000000 smd 1"))
check("lower bound, P5's rule (default): SMD on F.Cu and B.Cu plus a PTH pad -> 1 (no single layer reaches every pad)",
      P._net_lb(os.path.join(s3, "board.pcbr")) == {1: 1} and P._net_lb_p5(os.path.join(s3, "board.pcbr")) == {1: 1})
check("lower bound, P5's rule: any non-SMD pad counts for every layer (conn F.Cu + SMD B.Cu -> 0)",
      P._net_lb(os.path.join(s4, "board.pcbr")) == {1: 0})
check("lower bound, PCBR_LB_PTH rule: the PTH pad joins the layers (-> 0); conn on its own layer (-> 1)",
      P._net_lb(os.path.join(s3, "board.pcbr"), True) == {1: 0} and P._net_lb(os.path.join(s4, "board.pcbr"), True) == {1: 1})
os.environ["PCBR_LB_PTH"] = "1"
check("PCBR_LB_PTH=1 switches _net_lb / _lb0_nets to the PTH rule",
      P._net_lb(os.path.join(s3, "board.pcbr")) == {1: 0} and P._lb0_nets(os.path.join(s3, "board.pcbr")) == {1}
      and P._net_lb(os.path.join(s3, "board.pcbr"), False) == {1: 1})
os.environ.pop("PCBR_LB_PTH")
check("lower bound rules agree on the other cases (same layer, split, through-hole)",
      all(P._net_lb(os.path.join(d, "board.pcbr"), True) == P._net_lb(os.path.join(d, "board.pcbr"), False) for d in (s0, s1, s2)))
# 0413's case: one via on the SMD F / SMD B / PTH net; the default rule (P5) does not fire G_VIA or trigger 2, the
# PTH rule would; the reason strings say so
opt_routes(s3, [1])
routes(s3, [], work_s=5.0)
with open(os.path.join(s3, "board_neck.pcbr"), "w", encoding="ascii") as f_:
    f_.write("neck\n")
c3_ = {"wd": s3, "tier": "small", "kept_dir": s3}
check("G_VIA on 0413's case, default: no fire, note 'with PCBR_LB_PTH=1: fires'",
      G["G_VIA"]["trigger"]({}, c3_) == (False, "vias 1 at the per-net lower bound (1); with PCBR_LB_PTH=1: fires"))
check("G_S5R on 0413's case, default: no fire, the same note",
      G["G_S5R"]["trigger"]({"unconnected": 0}, c3_)[0] is False
      and G["G_S5R"]["trigger"]({"unconnected": 0}, c3_)[1].endswith("; with PCBR_LB_PTH=1: fires"))
check("G_S5R: no note when G_OPEN fires anyway", "PCBR_LB_PTH" not in G["G_S5R"]["trigger"]({"unconnected": 1}, c3_)[1])
check("G2 on 0413's case, default: no 2.9 trigger, note 'with PCBR_LB_PTH=1: fires'",
      G["G2"]["trigger"]({}, c3_) == (False, "no 2.9 trigger; with PCBR_LB_PTH=1: fires"))
check("rung on 0413's case: the note names the triggers under the other rule",
      G["G_R25"]["trigger"]({}, c3_) == (True, "no 2.9 trigger; fires on every board (P8's setting); with PCBR_LB_PTH=1 the 2.9 triggers are t2"))
os.environ["PCBR_LB_PTH"] = "1"
check("with PCBR_LB_PTH=1: G_VIA and G2 fire on 0413's case, the note names the default rule",
      G["G_VIA"]["trigger"]({}, c3_) == (True, "via; vias 1, lower bound 0: 1 over it on 1 nets; with PCBR_LB_PTH=0: no fire")
      and G["G2"]["trigger"]({}, c3_) == (True, "t2; with PCBR_LB_PTH=0: no fire"))
os.environ.pop("PCBR_LB_PTH")
opt_routes(s0, [1, 1])
opt_routes(s1, [1])
check("excess: 2 vias on a bound-0 net -> 2", P._via_excess(os.path.join(s0, "board.pcbr"), os.path.join(s0, "opt.routes"))[:2] == (2, 1))
check("excess: 1 via on a bound-1 net -> 0", P._via_excess(os.path.join(s1, "board.pcbr"), os.path.join(s1, "opt.routes"))[0] == 0)
tc = lambda d: {"wd": d, "tier": "small"}  # noqa: E731
check("G_VIA fires on vias over the bound", G["G_VIA"]["trigger"]({}, tc(s0))[0]
      and G["G_VIA"]["trigger"]({}, tc(s0))[1].split(";")[0] == "via")
check("G_VIA does not fire at the bound", not G["G_VIA"]["trigger"]({}, tc(s1))[0])
opt_routes(s1, [1, 1])
check("G_VIA fires on 2 vias over a bound of 1", G["G_VIA"]["trigger"]({}, tc(s1))[0])
opt_routes(s1, [1])
check("G_OPEN fires on KiCad unconnected >= 1 (our own output)", G["G_OPEN"]["trigger"]({"unconnected": 1}, tc(s1))[0]
      and not G["G_OPEN"]["trigger"]({"unconnected": 0}, tc(s1))[0])
check("G_S5R fires where either fires, trigger names first",
      G["G_S5R"]["trigger"]({"unconnected": 0}, tc(s0))[1].split(";")[0] == "via"
      and G["G_S5R"]["trigger"]({"unconnected": 2}, tc(s1))[1].split(";")[0] == "open"
      and G["G_S5R"]["trigger"]({"unconnected": 2}, tc(s0))[1].split(";")[0] == "via+open"
      and not G["G_S5R"]["trigger"]({"unconnected": 0}, tc(s1))[0])
check("G_S5R bound: 60 work-s / k5 + the sign-off", abs(G["G_S5R"]["bound"]({}, tc(s0)) - (60 / 2.6 + 3.0)) < 1e-9
      and abs(G["G_S5R"]["bound"]({}, {"wd": s0, "tier": "medium"}) - (60 + 30.0)) < 1e-9)
opt_routes(s1, [1], opens=(1, 2))
check("G_OPEN bound: 2 open nets, 3 passes -> 3 tries of alone + re-route",
      abs(G["G_OPEN"]["bound"]({}, tc(s1)) - (3 * 25 / 2.2 + 61 / 2.6 + 3.0)) < 1e-9)
check("G_VIA bound: (120 work-s budget + one net) / k3 + S5",
      abs(G["G_VIA"]["bound"]({}, tc(s1)) - ((120 + 2 + 2 * 4 * 6) / 2.2 + 60 / 2.6 + 3.0)) < 1e-9)

# ---- the price rungs: trigger (always, the 2.9 names in the reason), bound, the inherited S3 stage
routes(s0, ["blocked"], work_s=4.4)    # S3 left a net open (t1); 2 vias on a bound-0 net (t2); 4.4 work-s (no t3)
routes(s1, [], work_s=2.0)             # no open, 1 via on a bound-1 net, 2.0 work-s (t3)
check("rung trigger fires with the 2.9 triggers named (t1+t2)", G["G_R25"]["trigger"]({}, tc(s0)) == (True, "t1+t2; fires on every board (P8's setting)"))
check("rung trigger fires with only t3", G["G_R100"]["trigger"]({}, tc(s1)) == (True, "t3; fires on every board (P8's setting)"))
testkeep.remove(os.path.join(s1, "detail.routes"))
routes(s1, [], work_s=5.0)
check("rung trigger fires with no 2.9 trigger", G["G_R25"]["trigger"]({}, tc(s1)) == (True, "no 2.9 trigger; fires on every board (P8's setting)"))
rc_ = lambda tier, s3, s5: {"wd": s0, "tier": tier, "stages": {"S3": s3}, "lim": {"S5": s5}}  # noqa: E731
check("rung bound, small: S0 + max(S5 + S6, 120 - S0 - S3) + 15 (S3 from detail.routes: 4.4 / 2.2)",
      abs(G["G_R25"]["bound"]({}, rc_("small", {"s": 9.0}, 30.0)) - (1.5 + max(24 + 3, 120 - 1.5 - 2.0) + 15)) < 1e-9)
check("rung bound, small: S3's t_det_s when the stage has it",
      abs(G["G_R25"]["bound"]({}, rc_("small", {"s": 9.0, "t_det_s": 10.0}, 30.0)) - (1.5 + 108.5 + 15)) < 1e-9)
check("rung bound, medium: the repair budget from the end of S3 (600 - 3 - 200) + S0 + 15",
      abs(G["G_R100"]["bound"]({}, rc_("medium", {"t_det_s": 200.0}, 120.0)) - (3 + 397 + 15)) < 1e-9)
with open(os.path.join(s0, "board_v.pcbr"), "w", encoding="ascii") as f_:
    f_.write("vcap board\n")
with open(os.path.join(s0, "detail_strict.routes"), "w", encoding="ascii") as f_:
    f_.write("PCBR-ROUTES 1\nSOURCE x\nSTAT seconds_work 2.200\nEND\n")
cr = os.path.join(tmp, "cand_r25")
os.makedirs(cr, exist_ok=True)
with open(os.path.join(cr, "stages.json"), "w", encoding="utf-8") as f_:
    json.dump({"S0": {"s": 0.0, "sig": "s0"}}, f_)
ictx = {"wd": s0, "tier": "small", "stages": {"S3": {"sig": "x", "ok": True, "s": 9.0, "vcap_opened": 1, "open": 1,
                                                     "board_file": os.path.join(s0, "board_v.pcbr")}}}
t3_ = P._inherit_s3(ictx, cr)
with open(os.path.join(cr, "stages.json"), encoding="utf-8") as f_:
    st_ = json.load(f_)
check("inherit S3: detail.routes, detail_strict.routes and board_v.pcbr copied",
      all(open(os.path.join(cr, n), "rb").read() == open(os.path.join(s0, n), "rb").read()
          for n in ("detail.routes", "detail_strict.routes", "board_v.pcbr")))
check("inherit S3: stages.json's S3 at 0 s, its sig / ok / open kept, board_file in the candidate dir, S0 kept",
      st_["S3"]["s"] == 0.0 and st_["S3"]["inherited"] == "base" and (st_["S3"]["sig"], st_["S3"]["ok"], st_["S3"]["open"]) == ("x", True, 1)
      and st_["S3"]["board_file"] == os.path.join(cr, "board_v.pcbr") and st_["S0"]["sig"] == "s0")
check("inherit S3: t_det_s = detail + strict work / k3 (4.4 / 2.2 + 2.2 / 2.2 = 3.0), returned and stored",
      abs(t3_ - 3.0) < 1e-9 and st_["S3"]["t_det_s"] == t3_ and "t_det_s" not in ictx["stages"]["S3"])

# ---- _run_stored's plumbing with the routers stubbed: every router call through the guard, work-s on the clock,
# a backstop in an inner run flags the candidate, the patched _run restored
import p6_open  # noqa: E402
import signoff  # noqa: E402
import via_lns  # noqa: E402
guards, real_guard, real_signoff, real_lns, real_lock = [], P._guard, signoff.signoff, via_lns.lns, P.kicad_lock
run_saved = (via_lns._run, p6_open._run)


MT = [1.7e9]


def _touch(path):   # a fresh mtime per write (the stubs write faster than the file clock ticks)
    MT[0] += 1.0
    os.utime(path, (MT[0], MT[0]))


def fake_run0(cmd, env, timeout):
    if cmd[1] == "detail":
        with open(cmd[3], "w", encoding="ascii") as f:
            f.write("PCBR-ROUTES 1\nSOURCE x\nSTAT seconds_work 4.400\nSTAT backstop %d\nEND\n" % (1 if "first" not in LNS else 0))
        _touch(cmd[3])
        LNS["first"] = 1
    if cmd[1] == "opt":
        with open(cmd[4], "w", encoding="ascii") as f:
            f.write("PCBR-ROUTES 1\nSOURCE x\nSTAT seconds_work 26.000\nEND\n")
        _touch(cmd[4])
    return 0, "RESULT ok", 0.01


LNS = {}


def fake_lns(wd_, bf, rin, rout, pcbr, threads, env, budget_s=60.0):
    # via_lns.lns's budget loop, as written: `while time.time() - t0 < budget_s`, one `pcbr detail` per pass
    LNS["budget"], LNS["clock"] = budget_s, via_lns.time
    t0, n = via_lns.time.time(), 0
    while via_lns.time.time() - t0 < budget_s:
        via_lns._run([pcbr, "detail", bf, os.path.join(wd_, "alone.routes"), "--threads", "1"], env, 10)
        n += 1
        if n > 1000:
            break
    LNS["passes"] = n
    shutil.copyfile(rin, rout)
    return {"vias_in": 2, "vias_out": 2, "kept": [], "tried": [{"net": 1}], "work_s": 4.4 * n,
            "seconds": round(via_lns.time.time() - t0, 1)}


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


P._guard = lambda cmd, env, wd_: guards.append(cmd[1])
via_lns._run = fake_run0
via_lns.lns = fake_lns
signoff.signoff = lambda wd_, orig, routes, **kw: {"unconnected": 0, "drc_route_errors": 0, "vias": 2, "wl_exact_mm": 50.0,
                                                  "time_s": kw.get("time_s")}
P.kicad_lock = _nolock
cd = os.path.join(tmp, "cand_via")
os.makedirs(cd, exist_ok=True)
rg = P._run_stored({}, {"wd": s0, "tier": "small", "pcbr": "pcbr.exe", "threads": 1, "orig": "o", "ref_cache": None,
                        "ref_from": None, "jd": s0, "board_id": "b"}, cd, "via")
NP = 28   # passes until the work clock reaches 120 work-s at 4.4 work-s each: ceil(120 / 4.4)
check("G_VIA: lns runs on the work clock: budget 120 work-s, %d passes of 4.4 work-s" % NP,
      LNS["budget"] == 120.0 and isinstance(LNS["clock"], P._WorkClock) and LNS["passes"] == NP)
check("G_VIA: via_lns's time module restored after lns", via_lns.time is P.time)
check("G_VIA: stored info: budget_work_s, clock_work_s (lns.json's seconds), wall_s",
      rg["stored"]["via_lns"]["budget_work_s"] == 120.0 and abs(rg["stored"]["via_lns"]["clock_work_s"] - round(4.4 * NP, 1)) < 1e-9
      and rg["stored"]["via_lns"]["wall_s"] >= 0)
check("_WorkClock: other names are the time module's", P._WorkClock([]).sleep is P.time.sleep and P._WorkClock([]).time() == 0)
check("stored: every router call through the guard (detail + opt)", guards == ["detail"] * NP + ["opt"])
check("stored: t_det = detail work / k3 + opt work / k5 + the sign-off nominal",
      abs(rg["t_det_s"] - round(NP * 4.4 / 2.2 + 26.0 / 2.6 + 3.0, 2)) < 1e-9)
check("stored: an inner run's backstop flags s3_backstop; S5 clean", rg["s3_backstop"] == 1 and rg["s5_backstop"] == 0)
check("stored: the router board is p6_open.free_board's copy", os.path.exists(os.path.join(cd, "board_free.pcbr"))
      and rg["stored"]["free"] is not None)
check("stored: via_lns._run / p6_open._run restored", (via_lns._run, p6_open._run) == (fake_run0, run_saved[1]))
P._guard, signoff.signoff, via_lns.lns, P.kicad_lock = real_guard, real_signoff, real_lns, real_lock
via_lns._run, p6_open._run = run_saved

# the ledger's tier rules, with run_board stubbed (records the limits / repair of each candidate run)
calls = []


def fake_run_board(orig, cdir, bid, pcbr, threads, fs, force, rc, rf, lims, ing, judge_dir=None, candidate=None, repair=True):
    calls.append({"cand": candidate, "lims": dict(lims), "repair": repair})
    return {"unconnected": 0, "drc_route_errors": 0, "vias": 1, "wl_exact_mm": 100.0, "time_s": 5.0, "t_det_s": 50.0}


P.run_board = fake_run_board
P._seed_candidate = lambda ctx, cdir, board=None: os.makedirs(cdir, exist_ok=True)
P._drop_kicad = lambda d: None
P._install_kept = lambda wd, cdir: None
always = lambda row, ctx: (True, "test")  # noqa: E731
P.GENERATORS[:] = [{"name": "A", "trigger": lambda r, c: (False, "no"), "plan": lambda r, c: {}},
                   {"name": "B", "trigger": always, "plan": lambda r, c: {"limits": {"S3": 160}}},
                   {"name": "C", "trigger": always, "plan": lambda r, c: {}}]
os.environ["PCBR_GENERATORS"] = "A,B,C"
wd = os.path.join(tmp, "wd")
os.makedirs(wd, exist_ok=True)
row = {"unconnected": 0, "drc_route_errors": 0, "vias": 2, "wl_exact_mm": 100.0, "time_s": 100.0, "t_det_s": 200.0}


def run(tier, row_):
    calls.clear()
    ctx = dict(orig="o", wd=wd, jd=wd, board_id="b", pcbr="p", threads=1, ref_cache=None, ref_from=None, limits=None,
               ingest="i", tier=tier, lim={"S3": 330.0 if tier == "medium" else 40.0}, stages={}, meta={}, bad=None)
    return P.ledger(dict(row_), ctx, [])


out = run("medium", row)
print("   calls", calls, "gens", out["gens"])
R = 600 - 200 - 30
check("medium: one extra run, the first generator whose trigger fires (B)", [c["cand"] for c in calls] == ["B"])
check("medium: S3 = min(247, R - 96) work-s, S5 96 s, no repair",
      calls and abs(calls[0]["lims"]["S3"] * 0.75 - min(247, R - 96)) < 1e-6 and abs(calls[0]["lims"]["S5"] * 0.8 - 96) < 1e-6
      and calls[0]["repair"] is False)
check("medium: C recorded as not run", [g["fired"] for g in out["gens"]] == [False, True, False])
out = run("medium", dict(row, t_det_s=301.0))
check("medium: t_det > 300 -> no extra run", calls == [] and "300" in out["gens"][0]["why"])
out = run("medium", dict(row, t_det_s=450.0 - 1e-9 + 0))
check("medium: t_det 450 > 300 -> none", calls == [])
out = run("medium", dict(row, t_det_s=300.0))
R = 600 - 300 - 30
check("medium: t_det 300 fires (R - 96 = 174 >= 60)", [c["cand"] for c in calls] == ["B"])
out = run("small", row)
print("   calls", calls, "gens", out["gens"])
check("small: every generator that fires runs, repair on", [c["cand"] for c in calls] == ["B", "C"] and all(c["repair"] for c in calls))
check("small: generator limits passed", calls[0]["lims"]["S3"] == 160)
check("small: time is additive", abs(out["time_s"] - (100 + 5 + 5)) < 1e-6 and out["time_s_base"] == 100.0)
out = run("small", dict(row, t_det_s=500.0))
check("small: board cap skips a generator over 600 det-s", [c["cand"] for c in calls] == [] and "board cap" in out["gens"][1]["why"])
check("tie with the baseline: kept stays 0", out["kept"] == 0)

# ---- stored-copper generators in the ledger: not 2.10's extra run (medium), the board cap with their bound, F between
# G_VIA and G_OPEN, their trigger reads the baseline's row, credit goes to the one F keeps
seen = []


def stored(name, own, bound=10.0, fires=True):
    def trig(r, c):
        seen.append((name, r.get("vias")))
        return fires, "test"

    def runf(r, c, cdir):
        calls.append({"cand": name, "stored": True})
        return dict(own, time_s=3.0, t_det_s=bound)
    return {"name": name, "trigger": trig, "run": runf, "bound": lambda r, c: bound}


def own(opens=0, vias=2, wl=100.0):
    return {"unconnected": opens, "drc_route_errors": 0, "vias": vias, "wl_exact_mm": wl}


P.GENERATORS[:] = [{"name": "B", "trigger": always, "plan": lambda r, c: {}, },
                   stored("G_S5R", own(vias=2, wl=99.0)), stored("G_VIA", own(vias=1, wl=103.0)),
                   stored("G_OPEN", own(vias=0, wl=104.0))]
os.environ["PCBR_GENERATORS"] = "B,G_S5R,G_VIA,G_OPEN"
seen.clear()
out = run("medium", row)
check("medium: the full generator takes the extra run, the stored ones still run",
      [c["cand"] for c in calls] == ["B", "G_S5R", "G_VIA", "G_OPEN"])
check("stored triggers read the baseline's row", seen and all(v == 2 for _, v in seen))
check("F keeps G_OPEN (0 vias, +4 % WL in the band) over G_VIA and G_S5R; credit to it", out["kept_gen"] == "G_OPEN")
check("time: the stored candidates' time is additive", abs(out["time_s"] - (100 + 5 + 3 * 3)) < 1e-6)
import subprocess  # noqa: E402
rp = os.path.join(tmp, "rows.jsonl")
with open(rp, "w", encoding="utf-8") as f:
    f.write(json.dumps(dict(out, id="b1")) + "\n")
ro = subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "gen_readout.py"), rp],
                    capture_output=True, text=True).stdout
print("   " + ro.replace("\n", "\n   "))
gl = {}
for ln in ro.splitlines():   # the table's line of each generator (its first line; admission lines come later)
    if ln.split() and ln.split()[0] in ("B", "G_S5R", "G_VIA", "G_OPEN"):
        gl.setdefault(ln.split()[0], ln.split())
check("gen_readout: G_OPEN kept and counted once; G_VIA / G_S5R not kept",
      gl.get("G_OPEN", [0] * 5)[3:5] == ["1", "1"] and gl.get("G_VIA", [0] * 5)[3:5] == ["0", "0"]
      and gl.get("G_S5R", [0] * 5)[3] == "0")
check("ledger rows carry gen_tier and lb_pth with generators on", out.get("gen_tier") == "medium" and out.get("lb_pth") is False)
check("gen_readout coverage: G_OPEN ran on the medium board", "G_OPEN medium 1 0 0 0 0" in " ".join(ro.split()))
# coverage and the lower-bound switch on synthetic rows: a small board (G_VIA ran, G_R25 skipped by the cap, G_OPEN not
# triggered, G2 not triggered but would be with the PTH rule) and a medium one (G1a after 2.10's run, G1b excluded)
c0 = {"gen": "base", "key": [0, 0, 1, 100.0, 0, 0], "own": {"vias": 1}, "time_s": 10.0, "t_det_s": 20.0}
rows_s = [dict(id="s1", gen_tier="small", kept_gen="base", cands=[c0], gens=[
    {"gen": "G2", "fired": False, "why": "no 2.9 trigger; with PCBR_LB_PTH=1: fires"},
    {"gen": "G_VIA", "fired": True, "why": "via; vias 2, lower bound 0: 2 over it on 1 nets", "time_s": 1.0},
    {"gen": "G_OPEN", "fired": False, "why": "no open connection"},
    {"gen": "G_R25", "fired": False, "why": "t2; fires on every board (P8's setting); skipped: board cap (590 + 130 > 600 det-s)"}]),
    dict(id="m1", layers=4, pads=900, kept_gen="base", cands=[c0], gens=[
        {"gen": "G1a", "fired": False, "why": "medium: the extra run is taken"},
        {"gen": "G1b", "fired": False, "why": "medium: excluded by Addendum 1 (MERGED.md: ...)"}])]
rp2 = os.path.join(tmp, "rows_cov.jsonl")
with open(rp2, "w", encoding="utf-8") as f:
    f.write("".join(json.dumps(r) + "\n" for r in rows_s))
ro2 = " ".join(subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "gen_readout.py"), rp2],
                              capture_output=True, text=True).stdout.split())
print("   " + ro2[ro2.find("coverage"):][:900])
check("gen_readout coverage per generator and tier: ran / cap / 2.10 run / excluded / no trigger",
      all(x in ro2 for x in ("G_VIA small 1 0 0 0 0", "G_R25 small 0 1 0 0 0", "G_OPEN small 0 0 0 0 1", "G2 small 0 0 0 0 1",
                             "G1a medium* 0 0 1 0 0", "G1b medium* 0 0 0 1 0")))
check("gen_readout: boards where the PTH rule would change the decision", "G2 {'PCBR_LB_PTH=1: fires': 1}" in ro2)
P.GENERATORS[:] = [stored("G_S5R", own(vias=1, wl=99.0)), stored("G_VIA", own(vias=1, wl=98.0))]
os.environ["PCBR_GENERATORS"] = "G_S5R,G_VIA"
out = run("small", row)
check("G_VIA kept over G_S5R on WL alone (kept_gen G_VIA)", out["kept_gen"] == "G_VIA")
P.GENERATORS[:] = [stored("G_S5R", own(vias=1), bound=350.0), stored("G_VIA", own(vias=0), bound=60.0)]
out = run("small", row)
check("stored board cap: 200 + 350 runs; then 200 + 350 + 60 > 600 skips G_VIA",
      [c["cand"] for c in calls] == ["G_S5R"] and "board cap" in out["gens"][1]["why"])
out = run("medium", dict(row, t_det_s=560.0))
check("medium stored cap: 560 + 350 > 600 skips", calls == [] and "board cap" in out["gens"][0]["why"])
# ---- the price rungs G_R25 / G_R100 (P8): S5 + S6 from the baseline's S3 routes at the rung's price, with repair
P.GENERATORS[:] = [{"name": "B", "trigger": always, "plan": lambda r, c: {}},
                   dict(GEN0["G_R25"], trigger=always, bound=lambda r, c: 40.0),
                   dict(GEN0["G_R100"], trigger=always, bound=lambda r, c: 40.0)]
os.environ["PCBR_GENERATORS"] = "B,G_R25,G_R100"
inh = []
real_inherit = P._inherit_s3
P._inherit_s3 = lambda c, cdir: inh.append(cdir) or 20.0
env_seen = []
run_board_saved = P.run_board


def fake_run_board2(orig, cdir, bid, pcbr, threads, fs, force, rc, rf, lims, ing, judge_dir=None, candidate=None, repair=True):
    env_seen.append((candidate, os.environ.get("PCBR_LAMBDA_NM"), P._lambda_mm()))
    return fake_run_board(orig, cdir, bid, pcbr, threads, fs, force, rc, rf, lims, ing, judge_dir, candidate, repair)


P.run_board = fake_run_board2
out = run("medium", row)
check("rungs on the medium tier: B takes the extra run, both rungs still run, with repair and without 2.10's limits",
      [c["cand"] for c in calls] == ["B", "G_R25", "G_R100"] and calls[1]["repair"] and calls[2]["repair"]
      and "S5" not in calls[1]["lims"] and calls[0]["repair"] is False)
check("rungs: S5 / repair at 25 and 100 mm (PCBR_LAMBDA_NM, _lambda_mm), restored after",
      env_seen[1:] == [("G_R25", "25000000", 25.0), ("G_R100", "100000000", 100.0)] and os.environ.get("PCBR_LAMBDA_NM") is None)
check("rungs: the baseline's S3 inherited, their clock without it (50 - 20 det-s)",
      len(inh) == 2 and [c.get("t_det_s") for c in out["cands"][2:]] == [30.0, 30.0])
P.run_board, P._inherit_s3 = run_board_saved, real_inherit
os.environ["PCBR_GENERATORS"] = "G_S5R,G_VIA"
P.GENERATORS[:] = [stored("G_S5R", own(vias=1)), {"name": "G_VIA", "trigger": lambda r, c: (True, "t"),
                                                   "run": lambda r, c, d: (_ for _ in ()).throw(RuntimeError("boom")),
                                                   "bound": lambda r, c: 1.0}]
out = run("small", row)
check("a crashing stored candidate is recorded invalid; the board keeps its result",
      out["cands"][2]["key"] is None and "crashed" in str(out["cands"][2].get("error")) and out["kept_gen"] == "G_S5R")
print("ALL OK" if not FAIL else "FAILED: %s" % FAIL)
sys.exit(1 if FAIL else 0)
