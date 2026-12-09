"""Item 11 step 0 read-out (ITEM11_DECISION.md, T-B0; owner M6): the off arm's noise band over PCBR_SEED0 seeds.
Label as the runs'.

  venv python m6_seed_band.py <runs_root> [--boards H20,H21,H22,H07] [--seeds 0,1,2,3] [--json out.json]

<runs_root>\\<H>_s<k> are T-M6-1 run dirs (groups_first.py round 0 plus tune_m6.py --own check/apply/judge, then
m6_s3_opens.py). Per seed and board:
- open members with S3's reason (s3_opens.json; the label is S3's, not a proven cause);
- door distance of each open member: the smallest distance from a conflict S3 printed for it ("strict fail net n: alt
  path ... conflicts at [...]", first six conflicts per line; every level's log) to the nearest of its own S3 pins
  (only_<k>.txt pads on board_s3.pcbr: its slots, its lane ends under PCBR_GROUPS_LANES=1; the escape file's SLOT
  records if there is no board_s3.pcbr). None when S3 printed no conflict (no path even with conflicts, no access, time);
- per group: T (our longest routed member, eval_members_s4.txt, the S rules), the T-setter and the next two members,
  meander demand = sum over routed members of max(0, T - tol - L) before S4 (tol = the S rule's max, the skew
  tolerance, as reviewers A and B counted it; the GROUP line's tol if none), round-0
  shortfall below the hard minimum (tune_report.txt), clean by eval and by KiCad (t_m6_1.json);
- member vias, pcbr check member violations, eval = KiCad, stage seconds.
Per board over seeds: min / median / max of opens and of demand, each member's open count, and the share of opens
that are members open in at least 3 of the seeds (B's T-B0 reading). Over boards per seed: summed opens (median is
step 2's base) and demand summed over H20, H21 and H07 (step 1's base).
"""
import argparse
import glob
import json
import math
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "router", "py"))
import groups_first  # noqa: E402
import pcbr_io  # noqa: E402

PT = re.compile(r"(L\d+|via) Pt \{ x: (-?\d+), y: (-?\d+) \}(?: k\d+)? -> (None|Some\(\d+\))")
BASE = r"C:\Users\notin\pcb-route-data\runs\e1_m6_762180c\e1_m6_762180c\m6"


def board_dir(h):
    d = sorted(glob.glob(os.path.join(BASE, "router_dirs", h + "*")))
    return d[0] if d else None


def s3_pins(gd):
    """{net: [pin dicts with x, y]}: the net's S3 pins (only_<k>.txt pads on board_s3.pcbr) - its slots, or its lane
    ends under PCBR_GROUPS_LANES=1, or a ball that has no slot."""
    s3b = os.path.join(gd, "board_s3.pcbr")
    out = {}
    if not os.path.exists(s3b):
        return out
    sb = pcbr_io.read_board(s3b)
    for fn in sorted(glob.glob(os.path.join(gd, "only_*.txt"))):
        for ln in open(fn, encoding="ascii"):
            t = ln.split()
            if t and t[0] == "ONLY":
                for p in t[2:]:
                    q = sb["pads"][int(p)]
                    out.setdefault(int(t[1]), []).append({"x": q["x"], "y": q["y"]})
    return out


def door(gd, nid, slots_of):
    """Smallest distance (mm) from a printed conflict of net nid to its nearest own S3 pin, over every level's log."""
    best, n_conf = None, 0
    for lg in sorted(glob.glob(os.path.join(gd, "s3_*.log"))):
        if re.search(r"s3_p\d", os.path.basename(lg)):
            continue
        for ln in open(lg, encoding="utf-8", errors="replace"):
            if not ln.startswith("  strict fail net %d:" % nid):
                continue
            for m in PT.finditer(ln):
                n_conf += 1
                x, y = int(m.group(2)), int(m.group(3))
                if slots_of:
                    d = min(math.hypot(x - s["x"], y - s["y"]) for s in slots_of) * 1e-6
                    best = d if best is None else min(best, d)
    return (round(best, 3) if best is not None else None), n_conf


def groups_of(gd):
    """groups_first.read_groups plus each rule's max (the S rule's skew tolerance, nm) as rule["max"]."""
    p = os.path.join(gd, "tune_groups.txt")
    rules, groups = groups_first.read_groups(p)
    mx = {}
    for ln in open(p, encoding="ascii"):
        t = ln.split()
        if t and t[0] == "RULE":
            mx[int(t[1])] = None if t[5] == "-" else int(t[5])
    for r in rules:
        r["max"] = mx.get(r["k"])
    return rules, groups


def one_run(gd, h):
    tj = json.load(open(os.path.join(gd, "t_m6_1.json"), encoding="utf-8"))
    gf = json.load(open(os.path.join(gd, "groups_first.json"), encoding="utf-8"))
    bd = gf["board_dir"]
    brd = pcbr_io.read_board(os.path.join(bd, "board.pcbr"))
    names = [n["name"] for n in brd["nets"]]
    nid = {n: i for i, n in enumerate(names)}
    slots, _, _ = groups_first.escape_records(gf["pre"])
    slots_of = {}
    for s in slots.values():
        slots_of.setdefault(s["net"], []).append(s)
    for n, ps in s3_pins(gd).items():  # the S3 pins (slot, lane end, or ball) where S3 had them
        slots_of[n] = ps
    so = json.load(open(os.path.join(gd, "s3_opens.json"), encoding="utf-8")) if os.path.exists(os.path.join(gd, "s3_opens.json")) else []
    why = {r["net"]: r["reason"] for r in so}
    opens = []
    for nm in gf.get("members_open", []):
        n = nid[nm]
        dd, nc = door(gd, n, slots_of.get(n, []))
        r = next((x for x in so if x["net"] == nm), {})
        opens.append({"net": nm, "reason": why.get(nm, "level>1"), "door_mm": dd, "conflicts_printed": nc,
                      "fixed_conflicts": r.get("fixed_conflicts"), "member_conflicts": r.get("member_conflicts"),
                      "no_path_even_with_conflicts": r.get("no_path_even_with_conflicts")})
    rules, groups = groups_of(gd)
    q0, _ = groups_first.q_lines(os.path.join(gd, "eval_members_s4.txt"))
    tl = groups_first.tune_lines(os.path.join(gd, "tune_report.txt"))
    kg = {g["group"]: g for g in tj.get("groups", [])}
    opn = set(nid[x] for x in gf.get("members_open", []))
    # KiCad's hit nets per group (judge.json c4_detail), to tell a group whose only KiCad hits are nets outside our
    # groups file (the DQS / clock pairs, absent in this module test) from one with a member hit
    own_p = os.path.join(gd, "own_row.json")
    own = json.load(open(own_p, encoding="utf-8")) if os.path.exists(own_p) else {}
    jj = os.path.join(own.get("judge_dir") or os.path.join(gd, "judge_tuned"), "judge.json")
    c4 = (json.load(open(jj, encoding="utf-8")).get("c4_detail") or {}).get("rules", {}) if os.path.exists(jj) else {}
    grules = {g["group"]: g.get("rules", []) for g in own.get("groups_kicad", [])}
    member_names = set(names[n] for r in groups_of(gd)[0] for n in r["nets"])
    gout = []
    for g in groups:
        gn = set(g["nets"])
        srules = [r for r in rules if gn & set(r["nets"]) and r["fam"] == "S"] or [r for r in rules if gn & set(r["nets"])]
        L = {}
        for r in srules:
            for n in r["nets"]:
                if n in gn and n not in opn:
                    v = q0.get((r["fam"], r["k"]), {}).get(n)
                    if v is not None:
                        L[n] = max(L.get(n, 0.0), v)
        T = max(L.values()) if L else 0.0
        top = sorted(L.items(), key=lambda x: -x[1])[:3]
        tol = min([r["max"] for r in srules if r["fam"] == "S" and r.get("max") is not None] or [g["tol"]])
        dem = sum(max(0.0, T - tol - v) for v in L.values())
        sh = {names[n]: round(tl[n]["short_mm"], 3) for n in gn if n in tl and tl[n]["short_mm"] > 1e-3}
        k = kg.get(g["id"], {})
        hits = sorted(set(x for r in grules.get(g["id"], []) for x in c4.get(r, {}).get("nets", [])))
        hit_m = [x for x in hits if x in member_names]
        gout.append({"group": g["id"], "members": len(gn), "routed": len(L), "open": sorted(names[n] for n in gn & opn),
                     "kicad_hit_nets": hits, "kicad_hit_members": hit_m,
                     "clean_kicad_members": (k.get("clean_kicad") is not None) and not (gn & opn) and not hit_m and len(gn) > 0,
                     "T_mm": round(T * 1e-6, 3), "tol_mm": round(tol * 1e-6, 3),
                     "setter": [[names[n], round(v * 1e-6, 3)] for n, v in top],
                     "demand_mm": round(dem * 1e-6, 2), "short_n": len(sh), "short_mm": round(sum(sh.values()), 3),
                     "clean_eval": k.get("clean_eval"), "clean_kicad": k.get("clean_kicad")})
    gd_ = tj.get("guards", {})
    return {"run": os.path.basename(gd), "board": h, "members": tj.get("members"), "opens": opens, "n_open": len(opens),
            "groups": gout, "groups_total": tj.get("groups_total"),
            "clean_eval": tj.get("groups_clean_eval"), "clean_kicad": tj.get("groups_clean_kicad"),
            "clean_kicad_members": sum(1 for g in gout if g["clean_kicad_members"]),
            "demand_mm": round(sum(g["demand_mm"] for g in gout), 2),
            "short_mm": round(sum(g["short_mm"] for g in gout), 3), "short_n": sum(g["short_n"] for g in gout),
            "member_vias": (gd_.get("member_vias") or [None])[0], "check_member_viol": gd_.get("pcbr_check_member_violations"),
            "eval_equals_kicad": gd_.get("eval_equals_kicad"), "stage_s": gd_.get("stage_s"),
            "s3_s": gf.get("times_s", {}).get("s3"), "levels": [(x["level"], x["nets"], len(x["open"]), x["s"]) for x in gf.get("levels", [])]}


def rng(v):
    v = [x for x in v if x is not None]
    return [min(v), statistics.median(v), max(v)] if v else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--boards", default="H20,H21,H22,H07")
    ap.add_argument("--seeds", default="0,1,2,3")
    ap.add_argument("--suffix", default="", help="run dir suffix after _s<k> (e.g. _t480)")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    seeds = [int(s) for s in a.seeds.split(",")]
    runs, boards = [], {}
    for h in a.boards.split(","):
        per = []
        for s in seeds:
            gd = os.path.join(a.root, "%s_s%d%s" % (h, s, a.suffix))
            if not os.path.exists(os.path.join(gd, "t_m6_1.json")):
                print(json.dumps({"run": os.path.basename(gd), "missing": True}))
                continue
            r = one_run(gd, h)
            r["seed"] = s
            per.append(r)
            runs.append(r)
            print(json.dumps({k: r[k] for k in ("run", "n_open", "clean_eval", "clean_kicad", "clean_kicad_members", "groups_total", "demand_mm", "short_mm",
                                                 "short_n", "member_vias", "check_member_viol", "eval_equals_kicad", "stage_s")}))
            for o in r["opens"]:
                print("   open %s %s door=%s conf=%s fixed=%s member=%s" % (o["net"], o["reason"], o["door_mm"], o["conflicts_printed"],
                                                                       o["fixed_conflicts"], o["member_conflicts"]))
            for g in r["groups"]:
                print("   group %s T=%.2f tol=%.2f setter=%s demand=%.1f short=%d/%.2f open=%d clean eval=%s kicad=%s kicad_members=%s kicad_hits=%s" % (
                    g["group"], g["T_mm"], g["tol_mm"], g["setter"], g["demand_mm"], g["short_n"], g["short_mm"], len(g["open"]),
                    g["clean_eval"], g["clean_kicad"], g["clean_kicad_members"], g["kicad_hit_nets"]))
        if not per:
            continue
        cnt = {}
        for r in per:
            for o in r["opens"]:
                cnt[o["net"]] = cnt.get(o["net"], 0) + 1
        n_opens = sum(r["n_open"] for r in per)
        struct = sum(c for c in cnt.values() if c >= 3)
        doors = [o["door_mm"] for r in per for o in r["opens"] if o["door_mm"] is not None]
        boards[h] = {"seeds": [r["seed"] for r in per], "opens": [r["n_open"] for r in per], "opens_range": rng([r["n_open"] for r in per]),
                     "demand": [r["demand_mm"] for r in per], "demand_range": rng([r["demand_mm"] for r in per]),
                     "short": [r["short_mm"] for r in per], "clean_eval": [r["clean_eval"] for r in per],
                     "clean_kicad": [r["clean_kicad"] for r in per], "clean_kicad_members": [r["clean_kicad_members"] for r in per], "member_vias": [r["member_vias"] for r in per],
                     "stage_s": [r["stage_s"] for r in per], "open_count": dict(sorted(cnt.items(), key=lambda x: -x[1])),
                     "share_open_ge3": round(struct / n_opens, 3) if n_opens else None,
                     "door_le_0p5": sum(1 for d in doors if d <= 0.5), "door_le_1p0": sum(1 for d in doors if d <= 1.0),
                     "door_known": len(doors), "opens_total": n_opens,
                     "group_T": {g["group"]: [x["T_mm"] for r in per for x in r["groups"] if x["group"] == g["group"]] for g in per[0]["groups"]},
                     "group_setter": {g["group"]: [x["setter"][0][0] if x["setter"] else None for r in per for x in r["groups"] if x["group"] == g["group"]] for g in per[0]["groups"]}}
        print("BOARD %s %s" % (h, json.dumps({k: boards[h][k] for k in ("opens", "opens_range", "demand", "demand_range", "clean_eval", "clean_kicad", "clean_kicad_members",
                                                                       "share_open_ge3", "door_le_0p5", "door_le_1p0", "door_known", "opens_total")})))
    tot = {}
    for s in seeds:
        rs = [r for r in runs if r["seed"] == s]
        if len(rs) == len(boards):
            tot[s] = {"opens_sum": sum(r["n_open"] for r in rs),
                      "demand_H20_H21_H07": round(sum(r["demand_mm"] for r in rs if r["board"] in ("H20", "H21", "H07")), 2)}
    summ = {"per_seed": tot}
    if tot:
        summ["opens_sum_median"] = statistics.median(v["opens_sum"] for v in tot.values())
        summ["demand_H20_H21_H07_median"] = statistics.median(v["demand_H20_H21_H07"] for v in tot.values())
    print("TOTAL %s" % json.dumps(summ))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"root": os.path.abspath(a.root), "boards": boards, "total": summ, "runs": runs}, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
