"""Per-board candidate data on the v7 WL-only leak boards that F's picks leave (LEAK_V7.json remaining ids).

For each board:
- the numbers criterion 3 compares against (human vias_ref, wl_ref_ll), as a READ-OUT ONLY, never an input to F;
- every candidate we already have: L0 OLD / NEW / NEW-N, P3 seed 1 / seed 2 / 25 mm / 100 mm, P8 r50 / r25 / r100 / rrel,
  with vias, wl, unconnected, and c1 / c2 / c3 / c3* by bench.evaluate_row (l0_table.py 77c35f0's rows(), run code fd79fd0);
- F's three picks from F_LEDGER.jsonl (G, leak_rows_1115): candidate order, F's key per candidate, kept.

Usage: python -I leak_v7_boards.py CODE_ROOT L0_ROWS_BOX_DIR LEAK_ROWS_DIR LEAK_V7.json out_prefix
  CODE_ROOT has tools\\l0_table.py (77c35f0) and router\\py\\bench.py (fd79fd0).
"""
import json
import os
import sys


def main():
    code, l0box, lk, lv7, out = sys.argv[1:6]
    sys.path.insert(0, os.path.join(code, "tools"))
    sys.path.insert(0, os.path.join(code, "router", "py"))
    import l0_table as T
    import bench
    T.BENCH = bench

    lv = json.load(open(lv7, encoding="utf-8"))
    sets = lv["sets"]
    rem = {}
    for sname, s in sets.items():
        for i in s["remaining_after_selector_union"]:
            rem.setdefault(i, []).append(sname)
    ids = sorted(rem)

    box = os.path.join(lk, "data", "runs", "box")
    cand_dirs = [
        ("L0 OLD", os.path.join(l0box, "pw679_fd79fd0_L0old")),
        ("L0 NEW (seed 0, 50 mm)", os.path.join(l0box, "pw679_fd79fd0_L0new")),
        ("L0 NEW-N", os.path.join(l0box, "pw679_fd79fd0_L0newn")),
        ("P3 seed 1", os.path.join(box, "pw679_fd79fd0_P3s1")),
        ("P3 seed 2", os.path.join(box, "pw679_fd79fd0_P3s2")),
        ("P3 25 mm", os.path.join(box, "pw679_fd79fd0_P3l25")),
        ("P3 100 mm", os.path.join(box, "pw679_fd79fd0_P3l100")),
        ("P8 r50 (S5 only)", os.path.join(box, "p8rungs_fd79fd0", "run", "r50")),
        ("P8 r25 (S5 only)", os.path.join(box, "p8rungs_fd79fd0", "run", "r25")),
        ("P8 r100 (S5 only)", os.path.join(box, "p8rungs_fd79fd0", "run", "r100")),
        ("P8 rrel (S5 only)", os.path.join(box, "p8rungs_fd79fd0", "run", "rrel")),
    ]
    R = {}
    for name, d in cand_dirs:
        R[name] = T.rows(d)

    led = {}
    for line in open(os.path.join(lk, "F_LEDGER.jsonl"), encoding="utf-8"):
        if line.strip():
            x = json.loads(line)
            led[(x["id"], x["pick"])] = x

    res = {"inputs": sys.argv[1:6], "note": "human numbers are a read-out only; F never sees them", "boards": {}}
    md = ["# Remaining v7 WL-only leak boards: every candidate we have, and F's three picks", "",
          "Human vias / WL are the numbers criterion 3 compares against (bench.evaluate_row: vias <= vias_ref, wl <= wl_ref_ll). "
          "They are a read-out only; F never sees them. c3* = c1 and c2 and c3. WL in mm.", ""]
    for i in ids:
        b = {"in_sets": rem[i], "cands": {}, "picks": {}}
        e0 = R["L0 NEW (seed 0, 50 mm)"].get(i, {}).get("_e", {})
        b["human"] = {"vias_ref": e0.get("vias_ref"), "wl_ref_ll": e0.get("wl_ref_ll")}
        for name, _ in cand_dirs:
            r = R[name].get(i)
            if not r:
                b["cands"][name] = None
                continue
            e = r.get("_e", {})
            c = {k: bool(T.crit(r, k)) for k in ("c1", "c2", "c3")}
            c["c3*"] = c["c1"] and c["c2"] and c["c3"]
            b["cands"][name] = {"vias": r.get("vias"), "wl": e.get("wl"), "unconnected": r.get("unconnected"), **c}
        for pick in ("P3 seeds", "P3 price", "P8"):
            x = led.get((i, pick))
            if x:
                b["picks"][pick] = {"order": x["order"], "keys": [c.get("key") for c in x["ledger"]["cands"]],
                                    "kept": x["kept"], "equal_report": x["equal"]}
        res["boards"][i] = b
        h = b["human"]
        md += [f"## {i}  (in: {', '.join(s.replace('c3 leak ', '') for s in rem[i])})", "",
               f"Human (read-out only): vias {h['vias_ref']}, WL {h['wl_ref_ll']:.2f}" if h["wl_ref_ll"] is not None else "Human: n/a", "",
               "| candidate | vias | WL | unconnected | c1 | c2 | c3 | c3* |", "|---|---|---|---|---|---|---|---|"]
        for name, c in b["cands"].items():
            if c is None:
                md.append(f"| {name} | - | - | - | - | - | - | - |")
            else:
                wl = f"{c['wl']:.2f}" if c["wl"] is not None else "-"
                md.append(f"| {name} | {c['vias']} | {wl} | {c['unconnected']} | {'y' if c['c1'] else 'n'} | "
                          f"{'y' if c['c2'] else 'n'} | {'y' if c['c3'] else 'n'} | {'Y' if c['c3*'] else 'n'} |")
        md.append("")
        for pick, p in b["picks"].items():
            md.append(f"F, {pick}: kept **{p['kept']}**; keys: " + "; ".join(f"{g} {k}" for g, k in zip(p["order"], p["keys"])))
        md.append("")
    json.dump(res, open(out + ".json", "w", encoding="utf-8", newline="\n"), indent=1)
    open(out + ".md", "w", encoding="utf-8", newline="\n").write("\n".join(md) + "\n")
    print(len(ids), "boards")


if __name__ == "__main__":
    main()
