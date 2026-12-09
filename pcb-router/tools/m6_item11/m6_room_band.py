"""Item 11 step 4 read-out (design\\ITEM11_DECISION.md step 4; owner M6). Label as the runs': "module test: members only,
own copper; pairs absent; interim layer roles; S0 762180c", on step 1's trim-on routes.

  venv python m6_room_band.py [--root C:\\Users\\notin\\pcb-route-data\\runs\\m6\\s4] [--arms off,group,claim]
                              [--boards H20,H21,H22,H07] [--seeds 0,1,2,3] [--json out.json]

<root>\\<H>_s<k>_<arm> are m6_s4job.ps1 run dirs (groups_first.py --s4-from runs\\m6\\s1\\<H>_s<k>_trim with N band
rounds, then the judge on round 0 = own_row_r0.json and on the best round = own_row_best.json). Arms:
  off   = --open-policy drop, PCBR_RESERVE_ORDER unset (deficit), PCBR_TUNE_CLAIM unset;
  group = --open-policy complete + PCBR_RESERVE_ORDER=group;
  claim = group + PCBR_TUNE_CLAIM=1 (`reserve --short`).
Per run and state (r0 = round 0, best = the rounds' best round, round 0 if none was kept), per group:
  complete = no open member;
  clean by eval   = complete and no bad entry on the group's rules (eval_tuned.txt / eval_r<k>_tuned.txt, full groups file);
  clean by KiCad  = tune_m6.py --own's groups_kicad (no stable c4 hit on its rules, no member open);
  clean by KiCad on members = complete, at least one member, and no KiCad hit net of its rules is a member
                    (KiCad's lane / CA rules include the DQS / CK pairs, absent here, so a real KiCad clean is
                    impossible while pairs are absent);
  nets under the hard minimum and shortfall (mm): groups_first.shortfall on that state's tune report.
The lines (fixed before the runs, read for each of the three clean counts), arm against off on the best state,
paired by board and seed:
  GO   = on at least 2 boards the clean groups summed over the seeds are at least off's + 1; no (board, seed, group)
         clean in off is unclean in the arm ("none lost"); and on no board are the nets under the hard minimum, summed
         over the seeds, above off's.
  KILL = no (board, seed, group) unclean in off is clean in the arm ("no group gained").
  claim stays only if its clean groups summed over every board and seed are more than group's.
Also printed: the same counts on round 0 alone (drop against complete before any band round).
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "router", "py"))
import groups_first  # noqa: E402
import pcbr_io  # noqa: E402

COUNTS = ("eval", "kicad", "kicad_members")


def load(p):
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None


def state(gd, which):
    gf = load(os.path.join(gd, "groups_first.json"))
    rj = load(os.path.join(gd, "rounds.json")) or {}
    k = int(rj.get("best_round", 0) or 0) if which == "best" else 0
    ev = os.path.join(gd, "eval_tuned.txt" if k == 0 else "eval_r%d_tuned.txt" % k)
    rep = os.path.join(gd, "tune_report.txt" if k == 0 else os.path.join("round_%d" % k, "tune_report.txt"))
    own = load(os.path.join(gd, "own_row_r0.json" if which == "r0" else "own_row_best.json"))
    if own is None or own.get("routes") != ("tuned.routes" if k == 0 else "r%d_tuned.routes" % k):
        raise RuntimeError("%s: judge of %s (round %d) missing" % (gd, which, k))
    jj = os.path.join(own.get("judge_dir") or "", "judge.json")
    c4 = ((load(jj) or {}).get("c4_detail") or {}).get("rules", {})
    brd = pcbr_io.read_board(os.path.join(gf["board_dir"], "board.pcbr"))
    names = [n["name"] for n in brd["nets"]]
    nid = {n: i for i, n in enumerate(names)}
    rules, groups = groups_first.read_groups(os.path.join(gd, "tune_groups.txt"))
    members = set(names[n] for r in rules for n in r["nets"])
    opn = set(nid[x] for x in gf.get("members_open", []))
    _, verd = groups_first.q_lines(ev)
    gk = {g["group"]: g for g in own.get("groups_kicad", [])}
    under, short, _ = groups_first.shortfall(rep)
    out = {"round": k, "under": under, "short_mm": short, "groups": {}}
    for g in groups:
        gn = set(g["nets"])
        keys = sorted(set((r["fam"], r["k"]) for r in rules if gn & set(r["nets"])))
        bad = sum(verd.get(x, 0) for x in keys)
        complete = not (gn & opn)
        kg = gk.get(g["id"], {})
        hits = sorted(set(x for rn in kg.get("rules", []) for x in c4.get(rn, {}).get("nets", [])))
        hit_m = [x for x in hits if x in members]
        out["groups"][g["id"]] = {"complete": complete, "members": len(gn), "open": sorted(names[n] for n in gn & opn), "bad": bad,
                                  "eval": complete and bad == 0, "kicad": bool(kg.get("clean_kicad")),
                                  "kicad_members": complete and len(gn) > 0 and kg.get("clean_kicad") is not None and not hit_m,
                                  "kicad_hit_members": hit_m}
    for c in COUNTS:
        out["clean_" + c] = sum(1 for v in out["groups"].values() if v[c])
    out["complete_groups"] = sum(1 for v in out["groups"].values() if v["complete"])
    out["rounds"] = [(r["round"], r.get("kept"), r.get("under"), r.get("short_mm"), r.get("result")) for r in rj.get("rounds", [])]
    out["step4"] = {k2: v for k2, v in (gf.get("step4") or {}).items() if k2 in ("gopen", "tfloor_mm", "s4", "open_without_committed")}
    return out


def lines(runs, arm, base, boards, seeds, which, c):
    """GO / KILL of `arm` against `base` on clean count c (module doc)."""
    gain_boards, lost, gained, under_up = [], [], [], []
    for h in boards:
        sa = sb = ua = ub = 0
        for s in seeds:
            A, B = runs.get((h, s, arm), {}).get(which), runs.get((h, s, base), {}).get(which)
            if A is None or B is None:
                return None
            sa += A["clean_" + c]
            sb += B["clean_" + c]
            ua += A["under"]
            ub += B["under"]
            for gid, gb in B["groups"].items():
                ga = A["groups"].get(gid, {})
                if gb[c] and not ga.get(c):
                    lost.append("%s s%s %s" % (h, s, gid))
                if not gb[c] and ga.get(c):
                    gained.append("%s s%s %s" % (h, s, gid))
        if sa >= sb + 1:
            gain_boards.append(h)
        if ua > ub:
            under_up.append("%s %d>%d" % (h, ua, ub))
    return {"boards_gained": gain_boards, "lost": lost, "gained": gained, "under_up": under_up,
            "go": len(gain_boards) >= 2 and not lost and not under_up, "kill": not gained}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=r"C:\Users\notin\pcb-route-data\runs\m6\s4")
    ap.add_argument("--arms", default="off,group,claim")
    ap.add_argument("--boards", default="H20,H21,H22,H07")
    ap.add_argument("--seeds", default="0,1,2,3")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    arms, boards, seeds = a.arms.split(","), a.boards.split(","), a.seeds.split(",")
    runs = {}
    for h in boards:
        for s in seeds:
            for arm in arms:
                gd = os.path.join(a.root, "%s_s%s_%s" % (h, s, arm))
                try:
                    runs[(h, s, arm)] = {"r0": state(gd, "r0"), "best": state(gd, "best")}
                except Exception as e:  # a missing or unfinished run
                    print("MISSING %s: %s" % (gd, e))
    for h in boards:
        for arm in arms:
            row = []
            for s in seeds:
                r = runs.get((h, s, arm))
                if r is None:
                    row.append("-")
                    continue
                b = r["best"]
                row.append("s%s r%d eval/kicad/mem %d/%d/%d under %d short %.1f (r0 %d/%d/%d under %d)" % (
                    s, b["round"], b["clean_eval"], b["clean_kicad"], b["clean_kicad_members"], b["under"], b["short_mm"],
                    r["r0"]["clean_eval"], r["r0"]["clean_kicad"], r["r0"]["clean_kicad_members"], r["r0"]["under"]))
            print("%s %-5s | %s" % (h, arm, " | ".join(row)))
    res = {"lines": {}, "totals": {}}
    for arm in arms:
        for which in ("r0", "best"):
            res["totals"]["%s_%s" % (arm, which)] = {c: sum(r[which]["clean_" + c] for (h, s, x), r in runs.items() if x == arm) for c in COUNTS}
            res["totals"]["%s_%s" % (arm, which)]["under"] = sum(r[which]["under"] for (h, s, x), r in runs.items() if x == arm)
    for arm in arms:
        if arm == "off":
            continue
        for which in ("best", "r0"):
            for c in COUNTS:
                res["lines"]["%s_%s_%s" % (arm, which, c)] = lines(runs, arm, "off", boards, seeds, which, c)
    if "claim" in arms and "group" in arms:
        res["claim_stays"] = {c: res["totals"]["claim_best"][c] > res["totals"]["group_best"][c] for c in COUNTS}
    print(json.dumps(res["totals"]))
    for k, v in res["lines"].items():
        print("LINE %s %s" % (k, json.dumps(v)))
    if "claim_stays" in res:
        print("CLAIM_STAYS %s" % json.dumps(res["claim_stays"]))
    if a.json:
        res["runs"] = {"%s_s%s_%s" % k: v for k, v in runs.items()}
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)


if __name__ == "__main__":
    main()
