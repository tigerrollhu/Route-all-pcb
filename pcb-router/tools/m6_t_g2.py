"""T-G2 (TUNE_ROOM_DECISION.md §2 tests; owner M6): M6-2's band rounds against round 0 on a board that fired T-M6-1's
trigger. Label: "module test: members only, own copper; pairs absent; interim layer roles".

  venv python m6_t_g2.py <gf_dir> --pcbr <pcbr.exe> [--rounds 3] [--threads 2] [--s3-time 240] [--watch DQ6,DQ10,...]
                         [--no-room DQ9,DQ11] [--stages run,judge]

run    router\\py\\groups_first.py --rounds-from <gf_dir> --rounds N (round 0 is the T-M6-1 run already in gf_dir)
judge  router\\py\\tune_m6.py --own on the best round's r<k>_tuned.routes (check, apply, judge)
Read-out (t_g2.json): per round nets under the hard minimum, total shortfall, bands kept / yielded, crossers, crossers
given their old copper back (open or T-guard); the watched nets (the trigger's) shortfall round 0 -> best and whether
each is under its hard minimum; the "no room even with members moved" nets as they stand; the keep rule (fewer nets
under the hard minimum and less total shortfall, no more opens; strict reading on both); bands yielded with the crosser
unrouted (the S2R share); the group-clean line, which cannot be met while members are open. Planner read-out (11-15):
per round and pass, bands kept, crossers (and whether the set is the last pass's), and for each watched net its bands
placed by `pcbr tune reserve`, kept in the pass, and whether it moves (crosser), lost its bands as a mover, or is
excluded. `--stages judge` alone re-reads a finished run.
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, "router", "py")


def main():
    if os.name == "nt":  # PC-sharing rule 11-15: light job, BelowNormal (children inherit)
        import ctypes
        k = ctypes.windll.kernel32
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)
    ap = argparse.ArgumentParser()
    ap.add_argument("gf_dir")
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--rounds", default="3")
    ap.add_argument("--threads", default="2")
    ap.add_argument("--s3-time", default="240")
    ap.add_argument("--watch", default="")
    ap.add_argument("--no-room", default="")
    ap.add_argument("--stages", default="run,judge")
    a = ap.parse_args()
    gd = os.path.abspath(a.gf_dir)
    st = a.stages.split(",")
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    for k in ("PCBR_HUMAN_REF", "PCBR_ONLY", "PCBR_TUNE_RESERVE", "PCBR_TUNE_PAIRS", "PCBR_TUNE_ROOM"):
        env.pop(k, None)
    if "run" in st:
        p = subprocess.run([sys.executable, os.path.join(PY, "groups_first.py"), "--rounds-from", gd, "--rounds", a.rounds, "--pcbr", a.pcbr,
                            "--threads", a.threads, "--s3-time", a.s3_time], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        with open(os.path.join(gd, "rounds.log"), "w", encoding="utf-8") as f:
            f.write(p.stdout + "\n--- stderr\n" + p.stderr)
        if p.returncode != 0:
            raise SystemExit("rounds rc=%s %s" % (p.returncode, (p.stdout + p.stderr)[-1500:]))
        print(p.stdout)
    rj = json.load(open(os.path.join(gd, "rounds.json"), encoding="utf-8"))
    gf = json.load(open(os.path.join(gd, "groups_first.json"), encoding="utf-8"))
    best = rj.get("best_round", 0)
    judged = None
    if "judge" in st and best > 0:
        r0row = os.path.join(gd, "own_row.json")
        if os.path.exists(r0row) and not os.path.exists(os.path.join(gd, "own_row_r0.json")):
            os.replace(r0row, os.path.join(gd, "own_row_r0.json"))  # round 0's judge row is kept beside the best round's
        p = subprocess.run([sys.executable, os.path.join(PY, "tune_m6.py"), "--own", gf["board_dir"], gd, "--routes", "r%d_tuned.routes" % best],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        with open(os.path.join(gd, "own_judge_r%d.log" % best), "w", encoding="utf-8") as f:
            f.write(p.stdout + "\n--- stderr\n" + p.stderr)
        if p.returncode != 0:
            raise SystemExit("judge rc=%s %s" % (p.returncode, (p.stdout + p.stderr)[-1500:]))
        own = json.load(open(os.path.join(gd, "own_row.json"), encoding="utf-8"))
        judged = {k: own.get(k) for k in ("groups_clean_kicad", "groups_total", "eval_equals_kicad", "c4_rules_hit", "pcbr_check", "groups_kicad")}
    r0 = rj["round0"]
    br = r0 if best == 0 else [r for r in rj["rounds"] if r["round"] == best][0]
    per0, perb = r0["per_mm"], br["per_mm"]
    watch = [x for x in a.watch.split(",") if x]
    nor = [x for x in a.no_room.split(",") if x]

    def wrow(n):
        return {"net": n, "short_round0_mm": per0.get(n, 0.0), "short_best_mm": perb.get(n, 0.0),
                "under_hard_round0": n in per0, "under_hard_best": n in perb}
    yielded_unrouted = sum(len(p["open"]) for r in rj["rounds"] for p in r.get("passes", []))
    # planner read-out (coordinator 11-15): does the crosser set settle, bands kept per pass, and the watched nets'
    # bands placed / kept per pass (the deficit order is a property of the rule, reported as is)
    planner = []
    for r in rj["rounds"]:
        bo = r.get("bands_by_owner", {})
        prev = None
        rows = []
        for p in r.get("passes", []):
            cs = set(p["crossers"])
            rows.append({"pass": p["pass"], "kept_bands": p["kept_bands"], "crossers": len(cs),
                         "crossers_same_as_last": (cs == prev) if prev is not None else None,
                         "crossers_new": sorted(cs - prev) if prev is not None else sorted(cs),
                         "open": p["open"], "t_guard": p["t_guard"],
                         "watched": {n: {"bands_kept": p.get("kept_by_owner", {}).get(n, 0), "bands_placed": bo.get(n, 0),
                                         "crosser": n in cs, "bands_dropped_as_mover": n in p.get("dropped_owners", []),
                                         "excluded": n in p.get("excluded_before", [])} for n in watch}})
            prev = cs
        planner.append({"round": r["round"], "bands": r.get("bands"), "need_mm": {n: r.get("need_mm", {}).get(n) for n in watch},
                        "passes": rows, "result": r.get("result")})
    bands_total = sum(r.get("bands", 0) for r in rj["rounds"])
    res = {"gf_dir": gd, "label": "module test: members only, own copper; pairs absent; interim layer roles", "pcbr": a.pcbr,
           "round0": {"under": r0["under"], "short_mm": r0["short_mm"], "open": r0["open"]},
           "rounds": [{k: r.get(k) for k in ("round", "bands", "bands_kept", "bands_yielded", "crossers_final", "excluded", "under",
                                             "short_mm", "kept", "member_vias", "s", "result")} for r in rj["rounds"]],
           "best_round": best,
           "keep_rule_strict": bool(best > 0 and br["under"] < r0["under"] and br["short_mm"] < r0["short_mm"]),
           "watched": [wrow(n) for n in watch], "no_room_even_with_members_moved": [wrow(n) for n in nor],
           "crossers_open_after_reroute": yielded_unrouted, "bands_placed": bands_total,
           "group_clean_line": "cannot be met while members are open (%d open after S3)" % r0["open"] if r0["open"] else "open-free",
           "judged_best": judged, "planner": planner}
    with open(os.path.join(gd, "t_g2.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({k: res[k] for k in ("round0", "rounds", "best_round", "keep_rule_strict", "watched", "no_room_even_with_members_moved",
                                          "crossers_open_after_reroute", "group_clean_line")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
