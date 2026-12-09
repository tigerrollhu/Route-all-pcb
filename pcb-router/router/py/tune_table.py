"""M6 table: one row per board from <root>\\Hxx\\m6_row.json (router\\py\\tune_m6.py). Owner: M6 (agent), 2026-11-14.

  venv python tune_table.py <root> <out.md> [H01 H02 ...]
"""
import json
import os
import sys

BOARDS = ["H01", "H02", "H07", "H13", "H15", "H18", "H20", "H21", "H22"]
C4 = ("length_out_of_range", "skew_out_of_range", "diff_pair_gap_out_of_range", "diff_pair_uncoupled_length_too_long")


def main(argv):
    root, out = argv[1], argv[2]
    boards = argv[3:] or BOARDS
    rows = []
    for h in boards:
        p = os.path.join(root, h, "m6_row.json")
        if not os.path.exists(p):
            rows.append((h, None))
            continue
        with open(p, encoding="utf-8") as f:
            rows.append((h, json.load(f)))
    L = ["| board | untune | groups clean (KiCad) / total | length | skew | dp gap | dp uncoupled | c4 clean | added ours / human (mm) | removed by untune (mm) | pcbr check excess | c1 c2 c3 | time tune (s) | apply + judge (s) | hard.kicad_dru | tuner |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    tot_g = tot_c = clean_boards = 0
    for h, r in rows:
        if r is None:
            L.append("| %s | not run |" % h)
            continue
        c4 = r.get("c4_by_type") or {}
        j = r.get("judge") or {}
        gt = r.get("groups_total", 0)
        gc = r.get("groups_clean_kicad")
        tot_g += gt
        tot_c += gc or 0
        zero = bool(c4) and all(c4.get(k, 0) == 0 for k in C4)
        clean_boards += zero
        t = r.get("times_s", {})
        tune_s = sum(t.get(k, 0) for k in ("prep", "untune", "tune"))
        aj = t.get("apply", 0) + t.get("judge", 0)
        ex = (r.get("pcbr_check") or {}).get("excess")
        exs = ", ".join("%s %+d" % (k, v) for k, v in sorted(ex.items()) if v > 0) if ex is not None else "-"
        dru = r.get("dru") or {}
        L.append("| %s | %s | %s / %d | %s | %s | %s | %s | %s | %s / %s | %s | %s | %s %s %s | %.0f | %.0f | %s | %s |" % (
            h, r.get("untune_mode", "-"), "-" if gc is None else gc, gt,
            c4.get(C4[0], "-"), c4.get(C4[1], "-"), c4.get(C4[2], "-"), c4.get(C4[3], "-"),
            "yes" if zero else ("no" if c4 else "-"),
            (r.get("added_mm") or {}).get("ours", "-"), (r.get("added_mm") or {}).get("human", "-"),
            r.get("untune_removed_mm", "-"), exs or "none",
            j.get("c1", "-"), j.get("c2", "-"), j.get("c3", "-"), tune_s, aj,
            dru.get("mtime") or ("box (local %s)" % dru["local_mtime"] if dru.get("local_mtime") else "-"),
            os.path.splitext(os.path.basename(r.get("exe", "-")))[0]))
    L.append("")
    L.append("Boards with 0 errors of the four types: %d / %d (target >= 6 / 9). Groups clean in KiCad: %d / %d = %.1f %% (target >= 97 %%)." % (
        clean_boards, len(rows), tot_c, tot_g, 100.0 * tot_c / tot_g if tot_g else 0.0))
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
