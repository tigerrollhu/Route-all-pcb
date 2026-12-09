#!/usr/bin/env python3
"""ht35g3.py (G, 11-16): the HT-35 gate's G3 read two ways, side by side, from the driver's final ROLES_HT35.json.
Writes ROLES_HT35_G3_PAIRED.md / .json next to it (new files; the driver's read-out is not changed).

  mechanical  G3 and the reading exactly as roles_ht35_ro.py computed them (the file's own lines).
  paired      G3 read only on the boards where both arms have a row without an error (first runs, as the driver
              reads G3); a board with an error row on either arm is listed as "not comparable: arm <X> error". The
              other lines (G1, G2, G4, the W - L test) are the driver's, unchanged.
The paired reading was chosen after the results were in (coordinator and director, 11-16); the file says so.

Usage: python ht35g3.py <read-out dir> [<out dir>, default the read-out dir]"""
import json, os, sys

d = sys.argv[1]
J = json.load(open(os.path.join(d, "ROLES_HT35.json")))
if len(sys.argv) > 2:  # test runs: write elsewhere
    d = sys.argv[2]
B = J["boards"]
pairable, notcomp = [], {}
for i, e in sorted(B.items()):
    vI, vM = e.get("I"), e.get("M")
    eI = (vI or {}).get("flags", {}).get("error") if vI else "no row"
    eM = (vM or {}).get("flags", {}).get("error") if vM else "no row"
    if eI or eM:
        notcomp[i] = "not comparable: arm %s error" % ("I and M" if (eI and eM) else "I" if eI else "M")
        continue
    pairable.append(i)
moved = [i for i in pairable if B[i].get("ref_moved")]
unexpl = [i for i in moved if (B[i].get("trim") or {}).get("unexplained")]
g3p = not unexpl
lines = dict(J["lines"])
g_mech = dict(lines)
k3 = "G3 every reference move explained"
g_pair = dict(lines)
g_pair[k3] = g3p
kill_p = bool(J["conflicts"]) or bool(J["new_failures"]) or bool(unexpl) or any(J["kill_wl"].values())
reading_p = "GO (paired G3)" if all(g_pair.values()) else "KILL (paired G3)" if kill_p else "Between (paired G3)"
out = {"mechanical": {"lines": g_mech, "reading": J["reading"], "unexplained_ref_moves": J["unexplained_ref_moves"]},
       "paired": {"lines": g_pair, "reading": reading_p, "boards_read": pairable, "ref_moved": moved,
                  "unexplained_ref_moves": unexpl, "not_comparable": notcomp},
       "note": "The paired G3 reading was chosen after the results were in (coordinator and director, 11-16). "
               "The independent checker decides which reading fits G3's text; the director decides after that."}
json.dump(out, open(os.path.join(d, "ROLES_HT35_G3_PAIRED.json"), "w"), indent=1)
f = lambda b: "PASS" if b else "FAIL"  # noqa: E731
md = ["# HT-35 gate: G3 read two ways (addendum to ROLES_HT35.md; that file is unchanged)", "",
      "**The paired reading below was chosen after the results were in** (coordinator and director, 11-16). "
      "The independent checker decides which reading fits G3's text (design/ROLES_HT35_GATE.md §3); the director "
      "decides after that.", "",
      "| line | mechanical (driver, as in ROLES_HT35.md) | paired (boards where both arms have a row without an error) |",
      "|---|---|---|"]
for k in lines:
    md.append("| %s | %s | %s |" % (k, f(g_mech[k]), f(g_pair[k])))
md.append("| reading | %s | %s |" % (J["reading"], reading_p))
md += ["", "## Paired G3", "",
       "- boards read: %d; reference moved on %d %s; unexplained %d %s" % (len(pairable), len(moved), moved, len(unexpl), unexpl),
       "- not comparable (%d):" % len(notcomp)]
md += ["  - %s: %s" % (i, v) for i, v in notcomp.items()]
md += ["", "## Mechanical G3 (the driver's)", "",
       "- unexplained reference moves: %s" % J["unexplained_ref_moves"],
       "- on these boards the driver compares vias_ref / wl_ref_ll / wl_ref_trim_mm between the arms; an error row has none "
       "of them, so None against a value counts as a move."]
open(os.path.join(d, "ROLES_HT35_G3_PAIRED.md"), "w", newline="\n").write("\n".join(md) + "\n")
print("\n".join(md))
