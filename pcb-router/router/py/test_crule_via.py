"""Tests of PCBR_ESC_CRULEVIA's crule_via_min (py\\plan_escape.py). Light: Python only, no exe, no box.

  python -I test_crule_via.py

  area      a hole_size / via_diameter rule scoped to region 8 gives (max(dia min, drill + 2 annular), drill) for a via
            whose regions hold 8, None outside it;
  class     a class-scoped rule matches its class only;
  annular   an annular_width rule raises the diameter; the board's min_annular applies when no rule sets it;
  plain     a rule without terms (the board-wide minimum, S0's VIAMIN already) gives None; other rule types are
            ignored; a rule without a min is ignored;
  last      of two matching rules of one type the last wins (A8).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plan_escape as PE  # noqa: E402

FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def cr(typ, mn, terms):
    return {"type": typ, "layers": None, "min": mn, "opt": None, "max": None, "rule": "r", "args": [], "terms": terms,
            "ok": True}


AREA = [("*", ("R8",), "*", "*"), ("*", ("R9",), "*", "*")]
RULES = {"min_through_drill": 300000, "min_via_diameter": 400000, "min_annular": 100000}


def main():
    b = {"rules": RULES, "crules": [cr("clearance", 100000, AREA), cr("hole_size", 200000, AREA),
                                    cr("via_diameter", 400000, AREA)]}
    check(PE.crule_via_min(b, 0, {0, 2, 8}) == (400000, 200000), "area: inside R8 -> 400/200 (%s)" % (PE.crule_via_min(b, 0, {0, 2, 8}),))
    check(PE.crule_via_min(b, 3, {9}) == (400000, 200000), "area: inside R9, any class")
    check(PE.crule_via_min(b, 0, {0, 2}) is None, "area: outside -> None")
    b2 = {"rules": RULES, "crules": [cr("hole_size", 150000, [((2,), "*", "*", "*")])]}
    check(PE.crule_via_min(b2, 2, {0}) == (400000, 150000), "class: class 2 -> 400/150 (%s)" % (PE.crule_via_min(b2, 2, {0}),))
    check(PE.crule_via_min(b2, 1, {0}) is None, "class: class 1 -> None")
    b3 = {"rules": RULES, "crules": [cr("hole_size", 200000, AREA), cr("annular_width", 150000, AREA)]}
    check(PE.crule_via_min(b3, 0, {8}) == (500000, 200000), "annular: 200 + 2 x 150 = 500 (%s)" % (PE.crule_via_min(b3, 0, {8}),))
    b4 = {"rules": {"min_through_drill": 300000, "min_via_diameter": 300000, "min_annular": 125000},
          "crules": [cr("hole_size", 200000, AREA)]}
    check(PE.crule_via_min(b4, 0, {8}) == (450000, 200000), "annular: board min_annular 125 -> 450")
    b5 = {"rules": RULES, "crules": [cr("hole_size", 200000, []), cr("clearance", 50000, AREA),
                                     cr("via_diameter", None, AREA)]}
    check(PE.crule_via_min(b5, 0, {8}) is None, "plain: no terms / other types / no min -> None")
    b6 = {"rules": RULES, "crules": [cr("hole_size", 200000, AREA), cr("hole_size", 250000, AREA)]}
    check(PE.crule_via_min(b6, 0, {8}) == (450000, 250000), "last: the last matching hole_size wins (%s)" % (PE.crule_via_min(b6, 0, {8}),))
    check(PE.CRULE_VIA is False, "off by default")
    print("RESULT", "FAIL %d" % len(FAILS) if FAILS else "OK")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
