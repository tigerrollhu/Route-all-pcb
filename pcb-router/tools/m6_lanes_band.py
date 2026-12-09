"""Item 11 step 2 read-out (ITEM11_DECISION.md; owner M6): exit lanes off against on, 4 seeds, the four boards.
Label as the runs'.

  venv python m6_lanes_band.py <off_root> <on_root> [--suffix _lanes] [--boards H20,H21,H22,H07] [--seeds 0,1,2,3]
                               [--json out.json]

off = <off_root>\\<H>_s<k> (step 0), on = <on_root>\\<H>_s<k><suffix> (PCBR_GROUPS_LANES=1, same seed). Per run from
m6_seed_band.one_run: open members by S3's reason with the door distance (to the S3 pin: the lane end when lanes are
on), demand, round-0 shortfall, groups clean by eval, by KiCad and by KiCad on members; on runs also the member lanes
full / short / none (groups_first.json "lanes"). Lines as written in the decision file:
- go: median summed opens (over the four boards, per seed) at most 60 % of off's median, no board above its off
  range, demand up at most 10 %;
- kill: at least 85 % of off; between the two: double D once, then read again.
"No board above its off range" is read as: the board's on median not above its off maximum (the on maximum is
printed too). "Demand up at most 10 %" is read on the median over seeds of demand summed over the four boards (per
board printed too).
"""
import argparse
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m6_seed_band  # noqa: E402


def arm(root, boards, seeds, suffix):
    runs = {}
    for h in boards:
        for s in seeds:
            gd = os.path.join(root, "%s_s%d%s" % (h, s, suffix))
            if os.path.exists(os.path.join(gd, "t_m6_1.json")):
                r = m6_seed_band.one_run(gd, h)
                gf = json.load(open(os.path.join(gd, "groups_first.json"), encoding="utf-8"))
                r["lanes"] = (gf.get("lanes") or {}).get("counts")
                runs[(h, s)] = r
    return runs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("off_root")
    ap.add_argument("on_root")
    ap.add_argument("--suffix", default="_lanes")
    ap.add_argument("--boards", default="H20,H21,H22,H07")
    ap.add_argument("--seeds", default="0,1,2,3")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    boards = a.boards.split(",")
    seeds = [int(x) for x in a.seeds.split(",")]
    off, on = arm(a.off_root, boards, seeds, ""), arm(a.on_root, boards, seeds, a.suffix)
    per_board = {}
    for h in boards:
        o = [off[(h, s)]["n_open"] for s in seeds if (h, s) in off]
        n = [on[(h, s)]["n_open"] for s in seeds if (h, s) in on]
        if not o and not n:
            continue
        per_board[h] = {"opens_off": o, "opens_on": n, "off_range": m6_seed_band.rng(o), "on_range": m6_seed_band.rng(n),
                        "demand_off": [off[(h, s)]["demand_mm"] for s in seeds if (h, s) in off],
                        "demand_on": [on[(h, s)]["demand_mm"] for s in seeds if (h, s) in on],
                        "clean_kicad_off": [off[(h, s)]["clean_kicad"] for s in seeds if (h, s) in off],
                        "clean_kicad_on": [on[(h, s)]["clean_kicad"] for s in seeds if (h, s) in on],
                        "clean_kicad_members_off": [off[(h, s)]["clean_kicad_members"] for s in seeds if (h, s) in off],
                        "clean_kicad_members_on": [on[(h, s)]["clean_kicad_members"] for s in seeds if (h, s) in on],
                        "clean_eval_off": [off[(h, s)]["clean_eval"] for s in seeds if (h, s) in off],
                        "clean_eval_on": [on[(h, s)]["clean_eval"] for s in seeds if (h, s) in on],
                        "lanes_on": [on[(h, s)]["lanes"] for s in seeds if (h, s) in on]}
        pb = per_board[h]
        pb["above_off_range"] = bool(n and o and statistics.median(n) > max(o))
        print("BOARD %s %s" % (h, json.dumps(pb)))
        for s in seeds:
            if (h, s) in on:
                r = on[(h, s)]
                print("   on s%d opens=%d %s" % (s, r["n_open"], [(x["net"], x["reason"], x["door_mm"]) for x in r["opens"]]))
    full = [s for s in seeds if all((h, s) in off and (h, s) in on for h in per_board)]
    so = [sum(off[(h, s)]["n_open"] for h in per_board) for s in full]
    sn = [sum(on[(h, s)]["n_open"] for h in per_board) for s in full]
    do = [sum(off[(h, s)]["demand_mm"] for h in per_board) for s in full]
    dn = [sum(on[(h, s)]["demand_mm"] for h in per_board) for s in full]
    res = {"boards": sorted(per_board), "seeds_complete": full, "opens_sum_off": so, "opens_sum_on": sn,
           "demand_sum_off": [round(x, 2) for x in do], "demand_sum_on": [round(x, 2) for x in dn]}
    if full:
        mo, mn = statistics.median(so), statistics.median(sn)
        res.update({"opens_median_off": mo, "opens_median_on": mn, "opens_ratio": round(mn / mo, 4) if mo else None,
                    "demand_median_off": round(statistics.median(do), 2), "demand_median_on": round(statistics.median(dn), 2),
                    "boards_above_off_range": [h for h, v in per_board.items() if v["above_off_range"]]})
        res["demand_ratio"] = round(res["demand_median_on"] / res["demand_median_off"], 4) if res["demand_median_off"] else None
        res["go"] = bool(mo and mn <= 0.6 * mo and not res["boards_above_off_range"] and res["demand_ratio"] is not None and res["demand_ratio"] <= 1.10)
        res["kill"] = bool(mo and mn >= 0.85 * mo)
        res["between"] = not res["go"] and not res["kill"]
    print("STEP2 %s" % json.dumps(res))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"summary": res, "boards": per_board,
                       "runs_on": {"%s_s%d" % k: v for k, v in on.items()}}, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
