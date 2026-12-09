"""Tests of STITCH CAPTIE (py\\pipeline.py _stitch_better captie, S6_CAPTIE, _stitch_sig). Light: Python only, no exe.

  python -I test_captie.py

  on        both at the cap: kept with more length / vias, refused when route errors or a drc type rise; one under
            the cap: the old rule; captie=False (the old loop's call): the old rule at the cap too; sig |ctie;
  off       without PCBR_STITCH_CAPTIE (or without STITCH): the old rule everywhere, sig as before.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


CHILD = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import pipeline as P
def row(u, wl, re=0, d=None):
    return {"unconnected": u, "vias": 100, "wl_exact_mm": wl, "drc_route_errors": re,
            "drc_by_type": d or {"error:unconnected_items": min(u, 499), "warning:x": 3}}
b = row(499, 1000.0)
out = {"tie_longer": P._stitch_better(row(499, 1010.0), b, captie=True)[0],
       "tie_errs": P._stitch_better(row(499, 1010.0, re=1), b, captie=True),
       "tie_type": P._stitch_better(row(499, 1010.0, d={"error:unconnected_items": 499, "warning:x": 4}), b, captie=True)[0],
       "under": P._stitch_better(row(450, 1010.0), b, captie=True)[0],
       "old_call": P._stitch_better(row(499, 1010.0), b)[0],
       "below_cap_same": P._stitch_better(row(300, 1010.0), row(300, 1000.0), captie=True)[0],
       "sig": P._stitch_sig(), "on": P.S6_CAPTIE, "cap": P.KICAD_UNC_CAP}
print(json.dumps(out))
"""


def run(env_extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PCBR_")}
    env.update(env_extra)
    p = subprocess.run([sys.executable, "-I", "-c", CHILD, HERE], capture_output=True, text=True, env=env)
    if p.returncode != 0:
        print(p.stderr[-2000:])
        return None
    return json.loads(p.stdout.strip().splitlines()[-1])


def main():
    r = run({"PCBR_S6_STITCH": "1", "PCBR_STITCH_CAPTIE": "1"})
    check(r is not None, "on: child ran")
    if r:
        check(r["on"] and r["cap"] == 499, "on: S6_CAPTIE, cap 499")
        check(r["tie_longer"], "on: both 499, longer -> kept")
        check(r["tie_errs"] == [False, "capped tie: route errs up"], "on: both 499, route errs up -> refused (%s)" % r["tie_errs"])
        check(not r["tie_type"], "on: both 499, a drc type up -> refused")
        check(r["under"], "on: under the cap -> the old rule keeps a lower U")
        check(not r["old_call"], "on: captie=False (old loop) at the cap -> the old rule (longer refused)")
        check(not r["below_cap_same"], "on: equal U below the cap, longer -> refused (old rule)")
        check(r["sig"].endswith("|ctie"), "on: sig |ctie (%s)" % r["sig"])
    r = run({"PCBR_S6_STITCH": "1"})
    if r:
        check(not r["on"] and not r["tie_longer"] and "ctie" not in r["sig"], "off: old rule, sig as before (%s)" % r["sig"])
    r = run({"PCBR_STITCH_CAPTIE": "1"})
    if r:
        check(not r["on"] and r["sig"] == "", "off without STITCH: S6_CAPTIE off, sig ''")
    print("RESULT", "OK" if not FAILS else "FAIL %d" % len(FAILS))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
