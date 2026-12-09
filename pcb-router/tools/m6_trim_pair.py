"""Item 11 step 1 read-out (ITEM11_DECISION.md; owner M6): T-trim off against on, paired on step 0's stored S3 routes.
Label as the runs'.

  venv python m6_trim_pair.py <off_root> <on_root> [--boards H20,H21,H22,H07] [--seeds 0,1,2,3] [--json out.json]

off = <off_root>\\<H>_s<k> (step 0, PCBR_GROUPS_TRIM unset); on = <on_root>\\<H>_s<k>_trim (groups_first.py
--trim-from the off dir with PCBR_GROUPS_TRIM=1, then the same judge). Per pair, from m6_seed_band.one_run: opens,
member vias, each group's T, demand, round-0 shortfall and nets under the hard minimum, groups clean by eval and KiCad;
from the on run's groups_first.json trim read-out: groups tried (>= 1 reroute) and groups whose T fell (>= 1 kept).
Lines as written in the decision file:
- go: demand summed over H20, H21 and H07 at most 60 % of off, with opens, vias and every group's T not higher;
- kill: T falls in fewer than a third of the groups tried.
Sums run over every pair present on both sides (all seeds); per-seed sums are printed too.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m6_seed_band  # noqa: E402

GO_BOARDS = ("H20", "H21", "H07")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("off_root")
    ap.add_argument("on_root")
    ap.add_argument("--boards", default="H20,H21,H22,H07")
    ap.add_argument("--seeds", default="0,1,2,3")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    pairs = []
    for h in a.boards.split(","):
        for s in [int(x) for x in a.seeds.split(",")]:
            d0 = os.path.join(a.off_root, "%s_s%d" % (h, s))
            d1 = os.path.join(a.on_root, "%s_s%d_trim" % (h, s))
            if not (os.path.exists(os.path.join(d0, "t_m6_1.json")) and os.path.exists(os.path.join(d1, "t_m6_1.json"))):
                print(json.dumps({"pair": "%s_s%d" % (h, s), "missing": True}))
                continue
            r0, r1 = m6_seed_band.one_run(d0, h), m6_seed_band.one_run(d1, h)
            tr = json.load(open(os.path.join(d1, "groups_first.json"), encoding="utf-8")).get("trim", {})
            g0 = {g["group"]: g for g in r0["groups"]}
            gT = []
            for g in r1["groups"]:
                t = tr.get("groups", {}).get(g["group"], {})
                gT.append({"group": g["group"], "T_off": g0[g["group"]]["T_mm"], "T_on": g["T_mm"],
                           "demand_off": g0[g["group"]]["demand_mm"], "demand_on": g["demand_mm"],
                           "short_off": g0[g["group"]]["short_mm"], "short_on": g["short_mm"],
                           "clean_kicad_off": g0[g["group"]]["clean_kicad"], "clean_kicad_on": g["clean_kicad"],
                           "tried": t.get("tried", 0), "kept": t.get("kept", 0), "C_mm": t.get("C_mm"), "stop": t.get("stop"),
                           "steps": [(x["net"], x["L_mm"], x["new_mm"], x["kept"], x["vias_old"], x["vias_new"]) for x in t.get("steps", [])]})
            p = {"pair": "%s_s%d" % (h, s), "board": h, "seed": s,
                 "opens": [r0["n_open"], r1["n_open"]], "vias": [r0["member_vias"], r1["member_vias"]],
                 "demand": [r0["demand_mm"], r1["demand_mm"]], "short": [r0["short_mm"], r1["short_mm"]],
                 "under": [r0["short_n"], r1["short_n"]],
                 "clean_eval": [r0["clean_eval"], r1["clean_eval"]], "clean_kicad": [r0["clean_kicad"], r1["clean_kicad"]],
                 "clean_kicad_members": [r0["clean_kicad_members"], r1["clean_kicad_members"]],
                 "groups_total": r1["groups_total"], "check_member_viol": [r0["check_member_viol"], r1["check_member_viol"]],
                 "eval_equals_kicad": [r0["eval_equals_kicad"], r1["eval_equals_kicad"]],
                 "T_higher": [g["group"] for g in gT if g["T_on"] > g["T_off"] + 1e-6],
                 "groups_tried": sum(1 for g in gT if g["tried"]), "groups_T_fell": sum(1 for g in gT if g["kept"] and g["T_on"] < g["T_off"]),
                 "groups": gT}
            pairs.append(p)
            print(json.dumps({k: p[k] for k in ("pair", "opens", "vias", "demand", "short", "under", "clean_eval", "clean_kicad", "clean_kicad_members",
                                                 "groups_total", "T_higher", "groups_tried", "groups_T_fell", "check_member_viol")}))
            for g in gT:
                print("   %s T %.2f -> %.2f (C %s) demand %.1f -> %.1f short %.2f -> %.2f tried %d kept %d stop=%s steps=%s" % (
                    g["group"], g["T_off"], g["T_on"], g["C_mm"], g["demand_off"], g["demand_on"], g["short_off"], g["short_on"],
                    g["tried"], g["kept"], g["stop"], g["steps"]))
    go_p = [p for p in pairs if p["board"] in GO_BOARDS]
    d0 = sum(p["demand"][0] for p in go_p)
    d1 = sum(p["demand"][1] for p in go_p)
    tried = sum(p["groups_tried"] for p in pairs)
    fell = sum(p["groups_T_fell"] for p in pairs)
    per_seed = {}
    for p in go_p:
        x = per_seed.setdefault(p["seed"], [0.0, 0.0, []])
        x[0] += p["demand"][0]
        x[1] += p["demand"][1]
        x[2].append(p["board"])
    res = {"pairs": len(pairs), "go_pairs": len(go_p), "go_boards_present": sorted(set(p["board"] for p in go_p)),
           "demand_go_boards": [round(d0, 2), round(d1, 2)], "demand_ratio": round(d1 / d0, 4) if d0 else None,
           "demand_per_seed": {s: [round(v[0], 2), round(v[1], 2), round(v[1] / v[0], 4) if v[0] else None, v[2]] for s, v in sorted(per_seed.items())},
           "opens_higher": [p["pair"] for p in pairs if p["opens"][1] > p["opens"][0]],
           "vias_higher": [p["pair"] for p in pairs if (p["vias"][1] or 0) > (p["vias"][0] or 0)],
           "T_higher": [(p["pair"], p["T_higher"]) for p in pairs if p["T_higher"]],
           "groups_tried": tried, "groups_T_fell": fell,
           "clean_kicad": [sum(p["clean_kicad"][0] or 0 for p in pairs), sum(p["clean_kicad"][1] or 0 for p in pairs)],
           "clean_eval": [sum(p["clean_eval"][0] or 0 for p in pairs), sum(p["clean_eval"][1] or 0 for p in pairs)],
           "clean_kicad_members": [sum(p["clean_kicad_members"][0] for p in pairs), sum(p["clean_kicad_members"][1] for p in pairs)]}
    res["go"] = bool(d0 and d1 <= 0.6 * d0 and not res["opens_higher"] and not res["vias_higher"] and not res["T_higher"])
    res["kill"] = bool(tried and fell < tried / 3.0)
    print("STEP1 %s" % json.dumps(res))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"summary": res, "pairs": pairs}, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
