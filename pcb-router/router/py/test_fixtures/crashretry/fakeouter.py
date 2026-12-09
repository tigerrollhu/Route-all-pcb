"""A fake KiCad program that runs an inner KiCad step itself, as fab_floor.py runs fab_drc (judge repo design
CRASH_RETRY_FABLE.md 1.8), for the unit tests of kicad_step's inner steps (independent check findings 乙-3 and 乙-4,
results/CRASHRETRY_A_CHECK/CHECK.md). No KiCad.

  python fakeouter.py <router py dir> <state dir> <out.json>

<state dir>\\plan.json is a list with one action per run of this program (the last one repeats); outer_n.txt counts the
runs. An action may hold:
  inner [actions]   run the inner step `fab_drc` through kicad_step.run: fakekicad.py with FAKEKICAD_STATE =
                    <state dir>\\inner<n> (this list is its plan.json) and the report <state dir>\\inner<n>\\drc.json.
                    When it raises KicadStepError, its record goes to <out>.kicad_fail.json and this program exits 76,
                    as fab_floor.py does (STEP_FAILED_RC). null or absent: no inner step.
  rc                the exit status after the inner step (default 0); on 0 the report <out> is written:
                    {"ok": n, "kicad_steps": kicad_step.STEPS}
  die_after s       this run ends itself with the Windows fault 0xC0000005 s seconds after it read its action, its
                    inner step still running if it has not ended (check B 乙 N2)
Every run writes outer<n>.json in the state dir: its environment.
"""
import json
import os
import sys
import threading

py, st, out = sys.argv[1:4]
sys.path.insert(0, py)
import kicad_step  # noqa: E402

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fakekicad.py")
nf = os.path.join(st, "outer_n.txt")
n = 1 + (int(open(nf).read()) if os.path.exists(nf) else 0)
with open(nf, "w") as f:
    f.write(str(n))
with open(os.path.join(st, "plan.json"), encoding="utf-8") as f:
    plan = json.load(f)
act = plan[min(n, len(plan)) - 1]
if act.get("die_after"):
    threading.Timer(act["die_after"], lambda: os._exit(-1073741819)).start()
with open(os.path.join(st, "outer%d.json" % n), "w", encoding="utf-8") as f:
    json.dump({"env": dict(os.environ)}, f)
if act.get("inner") is not None:
    d = os.path.join(st, "inner%d" % n)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "plan.json"), "w", encoding="utf-8") as f:
        json.dump(act["inner"], f)
    rep = os.path.join(d, "drc.json")
    try:
        kicad_step.run("fab_drc", [sys.executable, FAKE, "--out", rep], reports=(rep,),
                       env=dict(os.environ, FAKEKICAD_STATE=d))
    except kicad_step.KicadStepError as e:
        with open(out + ".kicad_fail.json", "w", encoding="utf-8") as f:
            json.dump(e.record, f, indent=1)
        sys.exit(76)
rc = act.get("rc", 0)
if rc == 0:
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"ok": n, "kicad_steps": kicad_step.STEPS}, f)
sys.exit(rc)
