"""p5_v7.py: P5 under the v7 router contract's via_in_pad, by l0_table_v7.py's all4' rule (judge 758c15c), beside L0
OLD / NEW / NEW-N under the same rule (coordinator 11-15 ~22:20Z). G. Read-only: writes only --out.

  python p5_v7.py --runs <R> --code <P5 tag> --l0-table <tools/l0_table.py at 77c35f0> --v7 <tools/l0_table_v7.py at
                  758c15c> --vip-l0 <R/vip7_A_1115j> --vip-p5 <R/vip7_P5_f8a1aa4> --expect <results/L0/L0_TABLE_v7.json>
                  --q5 <baseline/q5_pcbworld_679.json> --out <dir> [--human-old <jsonl> --human-new <jsonl>]

The rule is not copied: the block `def evaluate_row(...)` ... `return e` is read from --v7 (sha256 checked) and executed
as written, with orig_eval = the code's bench.evaluate_row, vip = {set: {id: listing row}}, state = {"apply", "set"}
(l0_table_v7.py's own names). all4' = all4 and type (ii) via_in_pad == 0 from the KiCad listing (lk_vip_v7_list.py);
a board with no listing row, an error row or a listing that disagrees with fab_floor's count fails all4' (not checked).
(a) = l0_table.ok(), (b) = l0_table.beats() on the changed all4, by tools/l0_table.py at 77c35f0 (sha256 checked), as
l0_table_v7.py reads them. One code for every set: the P5 tag (L0's tree + f8a1aa4's six files, none of which bench.py
imports), as p5_credit.py / p5_leak.py read L0 NEW; bench.py, ingest.py, plat.py and pcbr_io.py are hashed in --code.

Per group (PW-679 = q5's 679 ids, PW-M = the union of the PW-M arms' ids) and arm (OLD, NEW, NEW-N, P5): boards,
(a) / (b) / all4 base -> v7, c1 / c2 / c3 / c5, boards with type (ii), type (ii) and (i) vias, boards not checked;
the flips; P5 against each L0 arm under v7, paired, (a) and (b) won / lost; P5's type (ii) boards by kept_gen. Checks:
the L0 arms reproduce L0_TABLE_v7.json's "PW-679" and "PW-M (own run)" rows (base and v7: boards, a, b, all4, c1, c2,
c3, c5; vip: boards_type_ii, type_ii_vias, type_i_vias, boards_no_listing); the listing's via count = the row's vias
on every board of every set; and, with --human-old / --human-new, the repeated human listing against the earlier one
(per board: sha256, list_ii, list_i, list_declared, agree, list). Exit 1 if a check fails.

With --adm-picks / --adm-new / --adm-ctl (coordinator 11-15 ~22:40Z): the admitted-list replay on PW-679 (F with G1b
and G_R100 dropped changes the pick on 14 boards): P5's rows with the changed picks swapped in, base picks from L0
NEW's row (cands[0] = L0 NEW), the others from rejudge_cand.py's rows (P5's own judge on the candidate's stored
copper), each under the same base and v7 rules, with its own listing; per board for the changed picks; paired
against the L0 arms under v7. Check: the control (rejudge_cand.py on the kept candidate of the same boards) gives P5's
own row (verdicts base and v7, vias, wl_mm, unconnected, excess_drc, fab_floor_by_type, sign-off c1 / c2 / c3 / all4)
and every rejudged board's copper check passes (its out_stats.json and apply.json = the candidate's stored ones)."""
import argparse
import collections
import hashlib
import importlib.util
import json
import os
import sys
import textwrap

L0_TABLE_SHA = "5be8095a46e4f09e0d5cd17aaf0f119828d4dec56329c4c70106dd57a629fdf8"
V7_SHA = "549b5d6fdad1f2e26af62fd4c0e034b344ac29152c3ff94fb8e11dd252daf93e"
ARMS = ("OLD", "NEW", "NEW-N", "P5")
SETS = {"PW-679": {"OLD": "pw679_fd79fd0_L0old", "NEW": "pw679_fd79fd0_L0new", "NEW-N": "pw679_fd79fd0_L0newn",
                   "P5": "pw679_f8a1aa4_P5"},
        "PW-M": {"OLD": "pwm36_fd79fd0_L0old", "NEW": "pwm36_fd79fd0_L0new", "NEW-N": "pwm36_fd79fd0_L0newn",
                 "P5": "pwm36_f8a1aa4_P5"}}
EXPECT_TIER = {"PW-679": "PW-679", "PW-M": "PW-M (own run)"}


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def load_jsonl(p):
    out = {}
    with open(p, encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                r = json.loads(ln)
                out[r["id"]] = r
    return out


def rule_block(path):
    """the `def evaluate_row` block of l0_table_v7.py's main(), as written (dedented)"""
    lines = open(path, encoding="utf-8").read().splitlines()
    i = next(k for k, ln in enumerate(lines) if ln.startswith("    def evaluate_row(r, hs_dir=None, fr=False, human=None):"))
    j = next(k for k in range(i + 1, len(lines)) if lines[k] == "        return e")
    return textwrap.dedent("\n".join(lines[i:j + 1])) + "\n", (i + 1, j + 1)


def main():
    ap = argparse.ArgumentParser()
    for k in ("--runs", "--code", "--l0-table", "--v7", "--vip-l0", "--vip-p5", "--expect", "--q5", "--out"):
        ap.add_argument(k, required=True)
    ap.add_argument("--human-old")
    ap.add_argument("--human-new")
    ap.add_argument("--runs-p5", help="the dir holding the P5 sets (default --runs; a PC test only)")
    ap.add_argument("--adm-picks", help="the admitted-list replay's changed picks on PW-679: '<id>\\t<gen>' per line (gen base = L0 NEW's row)")
    ap.add_argument("--adm-new", help="rejudge_cand.py's dir of the new picks (under --runs-p5; its listing <name>.jsonl in --vip-p5)")
    ap.add_argument("--adm-ctl", help="rejudge_cand.py's dir of the kept candidates on the same boards (the control)")
    a = ap.parse_args()
    a.runs_p5 = a.runs_p5 or a.runs
    fails = []
    if sha(a.l0_table) != L0_TABLE_SHA:
        sys.exit("l0_table.py is not the 77c35f0 blob")
    if sha(a.v7) != V7_SHA:
        sys.exit("l0_table_v7.py is not the 758c15c blob")
    src, (l1, l2) = rule_block(a.v7)

    spec = importlib.util.spec_from_file_location("l0_table", a.l0_table)
    L = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(L)
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    import bench  # noqa: E402
    state = {"apply": False, "set": None}
    vip = {}
    for g in SETS.values():
        for arm, name in g.items():
            vip[name] = load_jsonl(os.path.join(a.vip_p5 if arm == "P5" else a.vip_l0, name + ".jsonl"))
    adm_dirs = [d for d in (a.adm_new, a.adm_ctl) if d]
    for d in adm_dirs:
        vip[os.path.basename(os.path.normpath(d))] = load_jsonl(os.path.join(a.vip_p5, os.path.basename(os.path.normpath(d)) + ".jsonl"))
    ns = {"orig_eval": bench.evaluate_row, "state": state, "vip": vip}
    exec(compile(src, "%s:%d-%d" % (a.v7, l1, l2), "exec"), ns)  # noqa: S102  (the 758c15c rule, as written)
    bench.evaluate_row = ns["evaluate_row"]
    L.BENCH = bench

    q5 = sorted(x["id"] for x in json.load(open(a.q5, encoding="utf-8")))
    per, rowsets = {}, {}
    for g, arms in SETS.items():
        for arm, name in arms.items():
            d = os.path.join(a.runs_p5 if arm == "P5" else a.runs, name)
            out = {}
            for tag, apply in (("base", False), ("v7", True)):
                state["apply"], state["set"] = apply, name
                R = L.rows(d)
                out[tag] = {i: {"all4": L.crit(r, "all4"), "a": L.ok(r), "b": L.beats(r),
                                "c1": L.crit(r, "c1"), "c2": L.crit(r, "c2"), "c3": L.crit(r, "c3"), "c5": L.crit(r, "c5"),
                                "why": (r.get("_e") or {}).get("v7_cause")} for i, r in R.items()}
                if apply:
                    rowsets[name] = R
            per[(g, arm)] = out
    state["apply"] = False
    ids = {"PW-679": q5, "PW-M": sorted(set().union(*[set(per[("PW-M", k)]["base"]) for k in ARMS]))}

    tab, flips, unchecked, vias_check = {}, {}, {}, {}
    for (g, arm), out in per.items():
        name = SETS[g][arm]
        lv, R = vip[name], rowsets[name]
        I = ids[g]
        row = {}
        for tag in ("base", "v7"):
            o = out[tag]
            row[tag] = {"boards": len(I)}
            for k in ("a", "b", "all4", "c1", "c2", "c3", "c5"):
                row[tag][k] = sum(1 for i in I if (o.get(i) or {}).get(k))
        row["vip"] = {"boards_type_ii": sum(1 for i in I if (lv.get(i) or {}).get("list_ii")),
                      "type_ii_vias": sum((lv.get(i) or {}).get("list_ii") or 0 for i in I),
                      "type_i_vias": sum((lv.get(i) or {}).get("list_i") or 0 for i in I),
                      "boards_no_listing": sum(1 for i in I if i not in lv)}
        tab["%s %s" % (g, arm)] = row
        fl = {}
        for i in I:
            b, v = out["base"].get(i) or {}, out["v7"].get(i) or {}
            if any(b.get(k) != v.get(k) for k in ("all4", "a", "b")):
                x = lv.get(i) or {}
                fl[i] = {"kept_gen": (R.get(i) or {}).get("kept_gen") or ("base" if arm == "P5" else None),
                         "all4": [b.get("all4"), v.get("all4")], "a": [b.get("a"), v.get("a")], "b": [b.get("b"), v.get("b")],
                         "why": v.get("why"), "type_ii_vias": (x.get("v7") or {}).get("count"), "by_fp": (x.get("v7") or {}).get("by_fp"),
                         "first_pads": [y["pads"][0]["pad"] for y in (x.get("list") or []) if y["class"] == "ii"][:4]}
            if any(b.get(k) != v.get(k) for k in ("c1", "c2", "c3", "c5")):
                fails.append("%s %s %s: c1-c5 differ between base and v7" % (g, arm, i))
        flips["%s %s" % (g, arm)] = fl
        unchecked["%s %s" % (g, arm)] = sorted(i for i in I if ((out["v7"].get(i) or {}).get("why") or "").startswith("via_in_pad not checked"))
        bad = [(i[:4], (lv.get(i) or {}).get("vias"), (R.get(i) or {}).get("vias")) for i in sorted(R)
               if (lv.get(i) or {}).get("vias") != (R.get(i) or {}).get("vias")]
        vias_check["%s %s" % (g, arm)] = {"rows": len(R), "listing_rows": len(lv), "differ": bad[:20], "n_differ": len(bad)}
        if bad:
            fails.append("%s %s: listing vias != row vias on %d boards" % (g, arm, len(bad)))

    # the L0 arms against L0_TABLE_v7.json
    exp = json.load(open(a.expect, encoding="utf-8"))["tiers"]
    selfcheck = []
    for g, t in EXPECT_TIER.items():
        for arm in ("OLD", "NEW", "NEW-N"):
            mine, theirs = tab["%s %s" % (g, arm)], exp[t][arm]
            for tag in ("base", "v7"):
                for k in ("boards", "a", "b", "all4", "c1", "c2", "c3", "c5"):
                    if mine[tag][k] != theirs[tag][k]:
                        selfcheck.append("%s %s %s %s: mine %s, L0_TABLE_v7 %s" % (g, arm, tag, k, mine[tag][k], theirs[tag][k]))
            for k in ("boards_type_ii", "type_ii_vias", "type_i_vias", "boards_no_listing"):
                if mine["vip"][k] != theirs["vip"][k]:
                    selfcheck.append("%s %s vip %s: mine %s, L0_TABLE_v7 %s" % (g, arm, k, mine["vip"][k], theirs["vip"][k]))
    fails += selfcheck

    # P5 against each L0 arm under v7 (paired, same boards), and P5 v7 against P5 base
    paired = {}
    for g in SETS:
        p = per[(g, "P5")]["v7"]
        for arm in ("OLD", "NEW", "NEW-N"):
            o = per[(g, arm)]["v7"]
            d = {}
            for k in ("a", "b", "all4"):
                w = sorted(i for i in ids[g] if (p.get(i) or {}).get(k) and not (o.get(i) or {}).get(k))
                l_ = sorted(i for i in ids[g] if (o.get(i) or {}).get(k) and not (p.get(i) or {}).get(k))
                d[k] = {"won": len(w), "lost": len(l_), "won_ids": [x[:4] for x in w], "lost_ids": [x[:4] for x in l_]}
            paired["%s P5 vs %s (v7)" % (g, arm)] = d
    kg = {}
    for g in SETS:
        R, lv = rowsets[SETS[g]["P5"]], vip[SETS[g]["P5"]]
        c = collections.defaultdict(lambda: collections.Counter())
        for i in ids[g]:
            k = (R.get(i) or {}).get("kept_gen") or "base"
            c[k]["boards"] += 1
            x = lv.get(i) or {}
            c[k]["boards_type_ii"] += bool(x.get("list_ii"))
            c[k]["type_ii_vias"] += x.get("list_ii") or 0
            c[k]["boards_type_i"] += bool(x.get("list_i"))
        kg[g] = {k: dict(v) for k, v in sorted(c.items())}

    # the admitted-list replay (coordinator 11-15 ~22:40Z): PW-679's rows with the changed picks swapped in
    adm = None
    if a.adm_picks and a.adm_new and a.adm_ctl:
        picks = {}
        for ln in open(a.adm_picks, encoding="utf-8"):
            if ln.strip():
                i, g_ = ln.rstrip("\n").split("\t")
                picks[i] = g_
        ev = {}
        nn, cn = (os.path.basename(os.path.normpath(d)) for d in (a.adm_new, a.adm_ctl))
        for d, name in ((a.adm_new, nn), (a.adm_ctl, cn)):
            o = {}
            for tag, apply in (("base", False), ("v7", True)):
                state["apply"], state["set"] = apply, name
                R = L.rows(d)
                o[tag] = {i: {"all4": L.crit(r, "all4"), "a": L.ok(r), "b": L.beats(r),
                              "c1": L.crit(r, "c1"), "c2": L.crit(r, "c2"), "c3": L.crit(r, "c3"), "c5": L.crit(r, "c5"),
                              "why": (r.get("_e") or {}).get("v7_cause")} for i, r in R.items()}
                if apply:
                    rowsets[name] = R
            ev[name] = o
        state["apply"] = False
        P5n, NEWn = SETS["PW-679"]["P5"], SETS["PW-679"]["NEW"]
        p5v, newv = per[("PW-679", "P5")], per[("PW-679", "NEW")]
        bad = []
        for i, r in rowsets[cn].items():   # the control: the kept candidate through the same path = P5's own row
            q = rowsets[P5n].get(i) or {}
            for tag in ("base", "v7"):
                for k in ("a", "b", "all4", "c1", "c2", "c3", "c5"):
                    if ev[cn][tag][i][k] != (p5v[tag].get(i) or {}).get(k):
                        bad.append("control %s %s %s: rejudge %s, P5 %s" % (i[:4], tag, k, ev[cn][tag][i][k], (p5v[tag].get(i) or {}).get(k)))
            for k in ("vias", "wl_mm", "unconnected", "excess_drc", "fab_floor_by_type", "c1_complete", "c2_drc_clean", "c3_vias_wl", "all4"):
                if r.get(k) != q.get(k):
                    bad.append("control %s %s: rejudge %s, P5 row %s" % (i[:4], k, json.dumps(r.get(k))[:60], json.dumps(q.get(k))[:60]))
            if (r.get("kept_gen") or "") != (q.get("kept_gen") or ""):
                bad.append("control %s: generator %s, P5 kept %s" % (i[:4], r.get("kept_gen"), q.get("kept_gen")))
            if not (r.get("rejudge") or {}).get("check_ok"):
                bad.append("control %s: copper check %s" % (i[:4], (r.get("rejudge") or {}).get("check") or (r.get("rejudge") or {}).get("skip")))
        for i, r in rowsets[nn].items():
            if not (r.get("rejudge") or {}).get("check_ok"):
                bad.append("new %s %s: copper check %s" % (i[:4], r.get("kept_gen"), (r.get("rejudge") or {}).get("check") or (r.get("rejudge") or {}).get("skip")))
        for name in (nn, cn):
            R, lv = rowsets[name], vip[name]
            dv = [(i[:4], (lv.get(i) or {}).get("vias"), (R.get(i) or {}).get("vias")) for i in sorted(R)
                  if (lv.get(i) or {}).get("vias") != (R.get(i) or {}).get("vias")]
            vias_check[name] = {"rows": len(R), "listing_rows": len(lv), "differ": dv[:20], "n_differ": len(dv)}
            if dv:
                bad.append("%s: listing vias != row vias on %d boards %s" % (name, len(dv), dv[:5]))
        miss = [i[:4] for i, g_ in picks.items() if g_ != "base" and i not in ev[nn]["v7"]]
        if miss:
            bad.append("new picks without a rejudged row: %s" % miss)
        fails += bad

        def pick_src(i):
            if i not in picks:
                return "P5", p5v, vip[P5n], rowsets[P5n]
            if picks[i] == "base":
                return "L0 NEW", newv, vip[NEWn], rowsets[NEWn]
            return "rejudge", ev[nn], vip[nn], rowsets[nn]
        I = ids["PW-679"]
        row = {}
        for tag in ("base", "v7"):
            row[tag] = {"boards": len(I)}
            for k in ("a", "b", "all4", "c1", "c2", "c3", "c5"):
                row[tag][k] = sum(1 for i in I if (pick_src(i)[1][tag].get(i) or {}).get(k))
        row["vip"] = {"boards_type_ii": sum(1 for i in I if (pick_src(i)[2].get(i) or {}).get("list_ii")),
                      "type_ii_vias": sum((pick_src(i)[2].get(i) or {}).get("list_ii") or 0 for i in I),
                      "type_i_vias": sum((pick_src(i)[2].get(i) or {}).get("list_i") or 0 for i in I),
                      "boards_no_listing": sum(1 for i in I if i not in pick_src(i)[2])}
        tab["PW-679 P5 admitted (G1b, G_R100 off)"] = row
        board = {}
        for i in sorted(picks):
            s, v, lv, R = pick_src(i)
            board[i] = {"P5 kept": (rowsets[P5n].get(i) or {}).get("kept_gen"), "new pick": picks[i], "from": s,
                        "P5 a / b / all4": {t: [(p5v[t].get(i) or {}).get(k) for k in ("a", "b", "all4")] for t in ("base", "v7")},
                        "new a / b / all4": {t: [(v[t].get(i) or {}).get(k) for k in ("a", "b", "all4")] for t in ("base", "v7")},
                        "new c1 / c2 / c3": [(v["v7"].get(i) or {}).get(k) for k in ("c1", "c2", "c3")],
                        "new vias / wl_mm / type (ii)": [(R.get(i) or {}).get("vias"), (R.get(i) or {}).get("wl_mm"), (lv.get(i) or {}).get("list_ii")],
                        "new c2 fab types": (R.get(i) or {}).get("fab_floor_by_type"),
                        "copper check": ((R.get(i) or {}).get("rejudge") or {}).get("check_ok") if s == "rejudge" else None}
        pa = {}
        for arm in ("OLD", "NEW", "NEW-N"):
            o = per[("PW-679", arm)]["v7"]
            d = {}
            for k in ("a", "b", "all4"):
                w = sorted(i for i in I if (pick_src(i)[1]["v7"].get(i) or {}).get(k) and not (o.get(i) or {}).get(k))
                l_ = sorted(i for i in I if (o.get(i) or {}).get(k) and not (pick_src(i)[1]["v7"].get(i) or {}).get(k))
                d[k] = {"won": len(w), "lost": len(l_), "won_ids": [x[:4] for x in w], "lost_ids": [x[:4] for x in l_]}
            paired["PW-679 P5 admitted vs %s (v7)" % arm] = d
        adm = {"picks": picks, "boards": board, "control_and_copper_checks": bad,
               "rejudge_new": os.path.abspath(a.adm_new), "rejudge_control": os.path.abspath(a.adm_ctl)}

    human = None
    if a.human_old and a.human_new:
        ho, hn = load_jsonl(a.human_old), load_jsonl(a.human_new)
        keys = ("sha256", "list_ii", "list_i", "list_declared", "agree", "list", "v7", "error")
        diff = [i[:4] for i in sorted(set(ho) | set(hn)) if i not in ho or i not in hn or any(ho[i].get(k) != hn[i].get(k) for k in keys)]
        human = {"old_rows": len(ho), "new_rows": len(hn), "differ": len(diff), "differ_ids": diff[:20],
                 "old_sha256": sha(a.human_old), "new_sha256": sha(a.human_new)}
        if diff:
            fails.append("human listing repeat differs on %d boards" % len(diff))

    code_h = {f: sha(os.path.join(a.code, "router", "py", f)) for f in ("bench.py", "ingest.py", "plat.py", "pcbr_io.py")}
    inputs = {"l0_table.py (77c35f0)": [a.l0_table, sha(a.l0_table)], "l0_table_v7.py (758c15c)": [a.v7, sha(a.v7)],
              "rule block": "%s lines %d-%d, sha256 %s" % (os.path.basename(a.v7), l1, l2, hashlib.sha256(src.encode()).hexdigest()),
              "p5_v7.py": [os.path.abspath(__file__), sha(os.path.abspath(__file__))], "code": a.code, "code router/py": code_h,
              "L0_TABLE_v7.json": [a.expect, sha(a.expect)], "q5": [a.q5, sha(a.q5)], "argv": sys.argv[1:]}
    for g in SETS.values():
        for arm, name in g.items():
            p = os.path.join(a.runs_p5 if arm == "P5" else a.runs, name, "rows.jsonl")
            inputs["rows " + name] = [p, sha(p)]
            p = os.path.join(a.vip_p5 if arm == "P5" else a.vip_l0, name + ".jsonl")
            inputs["listing " + name] = [p, sha(p)]
    if adm:
        for d in adm_dirs:
            name = os.path.basename(os.path.normpath(d))
            p = os.path.join(d, "rows.jsonl")
            inputs["rows " + name] = [p, sha(p)]
            p = os.path.join(a.vip_p5, name + ".jsonl")
            inputs["listing " + name] = [p, sha(p)]
        inputs["adm picks"] = [a.adm_picks, sha(a.adm_picks)]
    res = {"tables": tab, "paired_v7": paired, "p5_type_ii_by_kept_gen": kg, "admitted": adm, "flips": flips, "via_in_pad_not_checked": unchecked,
           "listing_vias_vs_row_vias": vias_check, "selfcheck_vs_L0_TABLE_v7": selfcheck, "human_repeat": human,
           "fails": fails, "inputs_sha256": inputs}
    os.makedirs(a.out, exist_ok=True)
    json.dump(res, open(os.path.join(a.out, "P5_V7.json"), "w", encoding="utf-8"), indent=1)

    md = ["# P5 under the v7 via_in_pad contract (l0_table_v7.py's all4' rule, judge 758c15c)", "",
          "P5 copper (f8a1aa4 on L0's tree) and L0's (fd79fd0), every row judged by tools/l0_table.py at 77c35f0 with the "
          "P5 tag's bench.evaluate_row plus the v7 router contract's via_in_pad type (ii) (fab_floor v7, judge be03e3f, by "
          "KiCad's PAD.HitTest on each stored out.kicad_pcb; listing lk_vip_v7_list.py from A's vip7_A_1115j tree, "
          "unchanged). Rule block executed from %s lines %d-%d. Other judge changes since L0_TABLE not applied, as in "
          "L0_TABLE_v7.md. Interim layer roles." % (os.path.basename(a.v7), l1, l2), "",
          "| group | arm | boards | (a) base -> v7 | (b) base -> v7 | all4 base -> v7 | c1 | c2 | c3 | c5 | boards with type (ii) | type (ii) vias | type (i) vias | no listing |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for key, row in tab.items():
        b, v, x = row["base"], row["v7"], row["vip"]
        g, arm = key.split(" ", 1)
        md.append("| %s | %s | %d | %d -> %d | %d -> %d | %d -> %d | %d | %d | %d | %d | %d | %d | %d | %d |" % (
            g, arm, b["boards"], b["a"], v["a"], b["b"], v["b"], b["all4"], v["all4"], v["c1"], v["c2"], v["c3"], v["c5"],
            x["boards_type_ii"], x["type_ii_vias"], x["type_i_vias"], x["boards_no_listing"]))
    md += ["", "## P5 against L0 under v7 (paired, same boards)", "", "| pair | (a) won / lost | (b) won / lost | all4 won / lost |", "|---|---|---|---|"]
    for k, d in paired.items():
        md.append("| %s | %d / %d | %d / %d | %d / %d |" % (k, d["a"]["won"], d["a"]["lost"], d["b"]["won"], d["b"]["lost"],
                                                          d["all4"]["won"], d["all4"]["lost"]))
    for k, d in paired.items():
        md.append("- %s: (a) won %s lost %s; (b) won %s lost %s" % (k, d["a"]["won_ids"], d["a"]["lost_ids"], d["b"]["won_ids"], d["b"]["lost_ids"]))
    md += ["", "## P5's type (ii) by F's kept_gen", ""]
    for g, c in kg.items():
        md.append("- %s: %s" % (g, json.dumps(c)))
    if adm:
        yn = lambda v: "-" if v is None else ("y" if v else "n")  # noqa: E731
        md += ["", "## The admitted-list replay (G1b and G_R100 dropped): the changed picks on PW-679", "",
               "New picks judged by box/rejudge_cand.py (P5's tag: signoff.signoff on the candidate's stored opt.routes, "
               "bench.augment, evaluate_row); base picks read from L0 NEW's row (cands[0] = L0 NEW). Control: the kept "
               "candidate on the same boards through the same path must give P5's own row.", "",
               "| board | P5 kept | new pick | from | P5 a/b/all4 base | P5 a/b/all4 v7 | new a/b/all4 base | new a/b/all4 v7 | new c1/c2/c3 | new vias / WL / type (ii) | new fab types | copper check |",
               "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for i, x in adm["boards"].items():
            md.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                i[:40], x["P5 kept"], x["new pick"], x["from"],
                "/".join(yn(v) for v in x["P5 a / b / all4"]["base"]), "/".join(yn(v) for v in x["P5 a / b / all4"]["v7"]),
                "/".join(yn(v) for v in x["new a / b / all4"]["base"]), "/".join(yn(v) for v in x["new a / b / all4"]["v7"]),
                "/".join(yn(v) for v in x["new c1 / c2 / c3"]), " / ".join(str(v) for v in x["new vias / wl_mm / type (ii)"]),
                json.dumps(x["new c2 fab types"]), yn(x["copper check"])))
        md += ["", "- Control and copper checks: %s." % ("all equal (%d controls = P5's rows; every new pick's out_stats.json "
               "and apply.json = its own stored sign-off's)" % len(rowsets[cn]) if not adm["control_and_copper_checks"] else "; ".join(adm["control_and_copper_checks"][:10]))]
    md += ["", "## Boards that flip (base -> v7)", ""]
    for key, fl in flips.items():
        md.append("- %s: %d board(s)%s" % (key, len(fl), "" if fl else "."))
        if key.endswith("P5"):
            for i, x in fl.items():
                md.append("  - %s (kept %s): all4 %s -> %s, (a) %s -> %s, (b) %s -> %s; %s; by footprint %s; first pads %s" % (
                    i, x["kept_gen"], x["all4"][0], x["all4"][1], x["a"][0], x["a"][1], x["b"][0], x["b"][1], x["why"],
                    json.dumps(x["by_fp"]), ", ".join(x["first_pads"])))
    md += ["", "## Checks", "",
           "- L0 arms against L0_TABLE_v7.json (PW-679, PW-M (own run); base and v7; vip columns): %s." % (
               "equal on every number" if not selfcheck else "; ".join(selfcheck[:12])),
           "- Listing via count = row vias: %s." % "; ".join("%s %d / %d rows%s" % (k, v["rows"] - v["n_differ"], v["rows"],
                                                                                    "" if not v["n_differ"] else " DIFFER %s" % v["differ"][:5])
                                                           for k, v in vias_check.items()),
           "- Boards not checked (no listing / error / disagreement; they fail all4'): %s." % (
               "none" if not any(unchecked.values()) else json.dumps({k: v for k, v in unchecked.items() if v})),
           "- Human listing repeated with the same code: %s." % ("not given" if human is None else (
               "equal on all %d boards (sha256, counts, agree, per-via list)" % human["new_rows"] if not human["differ"]
               else "DIFFERS on %d boards %s" % (human["differ"], human["differ_ids"]))),
           "- Result: %s." % ("all checks pass" if not fails else "FAIL: " + "; ".join(fails[:8])), "",
           "Inputs and sha256: P5_V7.json inputs_sha256."]
    open(os.path.join(a.out, "P5_V7.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
