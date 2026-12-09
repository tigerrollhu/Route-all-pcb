"""FX-CALLID: every KiCad step the judge runs through the router's kicad_step.run has its own `call_id` (coordinator
11-17 02:2x; JUDGE_MERGED 2.4 "per step per row", 2.5, 5.9; J2's 1befb2b), against expected.json (written before the
code). The judge's own code calls kicad_step.run at harness/evaluate.py run_drc, board_stats, pcbr_side_counts,
placement, fab_floor_check and tools/judge_hard.py run_side, ingest_routes; the call_id comes from the helper.

  venv python -B -I tools/fixtures/callid/run_fx.py [--router <router py dir>] [--wc DIR] [--work DIR]

--router: the router's py folder whose kicad_step.py is used (default <repo>/router/py, as in a combined tree).
--wc: the checkout whose constraints\\ (hardrules.py, for judge_hard) is used when <repo>/constraints is missing (default
D:\\fuether\\pcb-route, as tools/combo_tree.py takes it).
Light: no KiCad and no process. kicad_step's one attempt (_attempt) is a stand-in that writes the step's report; the
records, the contexts and the call_id are the helper's own. The user's own KiCad config is not read (USER_CFG_WIN off).
Cases: bench, evaluate.judge_extras (strict_drc on our board and on the human's, then place) in the context "bench";
hard, judge_hard.drc_side twice in the context "hard" (judge_hard.py:608 and :617); fab_floor, evaluate.fab_floor_check
(an inner=True step): its program gets the call's call_id in PCBR_KICAD_CALL_ID, for the fab_drc it runs. Nothing is
deleted.
"""
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
ARGV = sys.argv[1:]
ROUTER = ARGV[ARGV.index("--router") + 1] if "--router" in ARGV else os.path.join(R, "router", "py")
WORK = ARGV[ARGV.index("--work") + 1] if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_callid_")
os.makedirs(WORK, exist_ok=True)
WC = ARGV[ARGV.index("--wc") + 1] if "--wc" in ARGV else r"D:\fuether\pcb-route"
CONS = os.path.join(R, "constraints") if os.path.isdir(os.path.join(R, "constraints")) else os.path.join(WC, "constraints")
for p in (CONS, os.path.join(R, "tools"), os.path.join(R, "harness"), ROUTER):
    sys.path.insert(0, p)
import kicad_step as K  # noqa: E402
import evaluate as E  # noqa: E402

EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
RES = []
K.USER_CFG_WIN = False   # never the user's own KiCad folders here
E.kicad_env = lambda: {k: v for k, v in os.environ.items() if not k.startswith("PCBR_KICAD")}   # no KiCad starts
CALLS = []
CE = getattr(K, "CALL_ENV", "PCBR_KICAD_CALL_ID")


def attempt(cmd, env, timeout):
    """kicad_step._attempt's stand-in: the report the step names, then (rc 0, stdout, stderr, timed out, seconds)"""
    CALLS.append({"cmd": [os.path.basename(str(c)) for c in cmd[:3]], "call_env": (env or {}).get(CE)})
    if "-o" in cmd:   # kicad-cli pcb drc ... -o <drc.json>
        rep, text = cmd[cmd.index("-o") + 1], {"violations": [], "unconnected_items": []}
    elif len(cmd) > 3 and str(cmd[1]).endswith("kboard.py") and cmd[2] == "place":
        rep, text = cmd[3], {}
    elif len(cmd) > 3 and str(cmd[1]).endswith("fab_floor.py"):
        rep, text = cmd[3], {"by_type": {}, "kicad_steps": []}
    else:
        return 1, "", "stand-in: unknown command %r" % (cmd[:3],), False, 0.01
    with open(rep, "w", encoding="utf-8") as f:
        json.dump(text, f)
    return 0, "", "", False, 0.01


K._attempt = attempt


def case(name, got):
    want = EXP[name]
    RES.append((name, got == want, got, want))


def is_id(x):
    return isinstance(x, str) and re.fullmatch(r"[0-9a-f]{32}", x) is not None


def obs(recs):
    ids = [r.get("call_id") for r in recs]
    return {"steps": [[r["step"], r["where"]] for r in recs], "ids_form": [is_id(x) for x in ids],
            "distinct": None not in ids and len(set(ids)) == len(ids)}


def board(p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write("(kicad_pcb (version 20240108))\n")
    return p


ALL = []
# bench: judge_extras, as bench.augment calls it on every PW row
routed, orig = board(os.path.join(WORK, "b", "out.kicad_pcb")), board(os.path.join(WORK, "b", "orig.kicad_pcb"))
with K.context("bench") as got:
    x = E.judge_extras(routed, orig, os.path.join(WORK, "b", "judge_x"))
ALL += list(got)
case("bench: judge_extras, strict_drc on our board and on the human's, then place", obs(list(got)))
# hard: drc_side twice, as judge_hard._judge runs it at :608 and :617 (a fromTo hit re-checked)
import judge_hard as J  # noqa: E402
jb = board(os.path.join(WORK, "h", "judge.kicad_pcb"))
with K.context(J.KICAD_STEP_NAMES["where"]) as got:
    J.drc_side(jb, os.path.join(WORK, "h", "drc"), [])
    J.drc_side(jb, os.path.join(WORK, "h", "drc_c4_1"), [])
ALL += list(got)
case("hard: drc_side twice, (drc, hard) both", obs(list(got)))
# fab_floor: an inner=True step; its program (fab_floor.py, which runs fab_drc through kicad_step.run) gets the call_id
rep = os.path.join(WORK, "f", "ingest_report.json")
os.makedirs(os.path.dirname(rep), exist_ok=True)
with open(rep, "w", encoding="utf-8") as f:
    f.write("{}")
n0 = len(CALLS)
with K.context("bench") as got:
    E.fab_floor_check(routed, rep, os.path.join(WORK, "f", "ff"))
recs = list(got)
ALL += recs
o = obs(recs)
o["program_env_call_id_is_the_record's"] = [c["call_env"] is not None and c["call_env"] == (recs[0].get("call_id") if recs else None)
                                            for c in CALLS[n0:]]
case("fab_floor: fab_floor_check, its program gets the call_id", o)
ids = [r.get("call_id") for r in ALL]
case("one row: no call_id repeated over the three", {"records": len(ALL), "distinct": None not in ids and len(set(ids)) == len(ids)})

nbad = [r for r in RES if not r[1]]
for name, ok, got_, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %s, want %s)" % (json.dumps(got_), json.dumps(want))))
print("FX-CALLID %s: %d cases, %d failed (router %s; work %s)" % ("PASS" if not nbad else "FAIL", len(RES), len(nbad), ROUTER, WORK))
sys.exit(1 if nbad else 0)
