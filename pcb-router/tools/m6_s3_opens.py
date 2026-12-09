"""T-M6-1 read-out (owner M6): why S3 left members open in a groups_first.py run. Needs the run made with PCBR_DEBUG=1
(detail.rs prints, per strict failure, a diagnostic search that may cross other copper: "no path even with conflicts",
or the alternative path's conflicts, `-> None` = copper S3 may not rip (pre-routes: the escapes), `-> Some(n)` = n
routed nets it could rip).

  venv python m6_s3_opens.py <gf_dir> <escape.routes> <board_dir> [--level 1]

Per open member: S3's reason, the diagnostic lines, conflicts with fixed copper and with members, the distance of the
fixed conflicts from the member's slots, and the slots. Prints one line per open member; writes <gf_dir>\\s3_opens.json.
"""
import argparse
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "router", "py"))
import groups_first  # noqa: E402
import pcbr_io  # noqa: E402

PT = re.compile(r"(L\d|via) Pt \{ x: (\d+), y: (\d+) \}(?: k\d)? -> (None|Some\(\d+\))")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gf_dir")
    ap.add_argument("escapes")
    ap.add_argument("board_dir")
    ap.add_argument("--level", type=int, default=1)
    a = ap.parse_args()
    b = pcbr_io.read_board(os.path.join(a.board_dir, "board.pcbr"))
    slots, _, _ = groups_first.escape_records(a.escapes)
    byn = {}
    for s in slots.values():
        byn.setdefault(s["net"], []).append(s)
    r = pcbr_io.read_routes(os.path.join(a.gf_dir, "s3_%d.routes" % a.level))
    log = open(os.path.join(a.gf_dir, "s3_%d.log" % a.level), encoding="utf-8", errors="replace").read().splitlines()
    out = []
    for n, why in sorted(r["open"]):
        lines = [l for l in log if l.startswith("  strict fail net %d:" % n)]
        fixed, mem, near = 0, 0, []
        for l in lines:
            for m in PT.finditer(l):
                x, y = int(m.group(2)), int(m.group(3))
                if m.group(4) == "None":
                    fixed += 1
                    if byn.get(n):
                        near.append(round(min(math.hypot(x - s["x"], y - s["y"]) for s in byn[n]) * 1e-6, 3))
                else:
                    mem += 1
        rec = {"net": b["nets"][n]["name"], "nid": n, "reason": why, "diag_lines": len(lines),
               "no_path_even_with_conflicts": sum(1 for l in lines if "no path even with conflicts" in l),
               "fixed_conflicts": fixed, "member_conflicts": mem, "fixed_dist_to_slot_mm": sorted(set(near))[:8],
               "slots": ["L%d(%.2f,%.2f)" % (s["layer"], s["x"] * 1e-6, s["y"] * 1e-6) for s in byn.get(n, [])]}
        out.append(rec)
        print(json.dumps(rec))
    with open(os.path.join(a.gf_dir, "s3_opens.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
