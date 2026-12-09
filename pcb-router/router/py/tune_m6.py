"""M6 harness (S4 length tuning on the human's copper), one board. Owner: M6 (agent), 2026-11-14.

  venv python tune_m6.py <Hxx> <outdir> [--exe m6drv.exe|pcbr.exe] [--stages prep,untune,tune,check,apply,judge]
                         [--time-limit S]

prep    tune_prep.prep: tune_groups.txt (rules of the current hard.kicad_dru), patterns.txt (KiCad tuning patterns)
untune  remove the human's meanders: the pattern objects where the board has them, else geometric (tune.rs)
tune    tune.rs: accordions to the A4 targets of every length / skew rule
check   `pcbr check` on board.pcbr: tuned routes vs the human routes (violations per relation, excess)
apply   tune_kicad.apply: the human ref_refill board with the changed tracks (KiCad python, under kicad_lock)
judge   tools\\judge_hard.judge (refill + KiCad DRC under hard.kicad_dru, under kicad_lock)
Writes <outdir>\\m6_row.json (the TABLE.md row) and the stage outputs.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import pcbr_io  # noqa: E402
import tune_prep  # noqa: E402

DATA = r"C:\Users\notin\pcb-route-data"
DRV = os.path.join(DATA, "runs", "m6", "drv", "target", "release", "m6drv.exe")
PCBR = os.path.join(ROOT, "router", "rs", "target", "release", "pcbr.exe")
K9 = os.path.join(DATA, "boards", "hardtier_k9")
C4 = ("length_out_of_range", "skew_out_of_range", "diff_pair_gap_out_of_range", "diff_pair_uncoupled_length_too_long")


def run_exe(args, log, timeout=3600):
    t = time.time()
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
    with open(log, "w", encoding="utf-8") as f:
        f.write(p.stdout + "\n--- stderr\n" + p.stderr)
    res = [l for l in p.stdout.splitlines() if l.startswith("RESULT")]
    if not res:
        raise RuntimeError("%s failed rc=%s: %s" % (os.path.basename(args[0]), p.returncode, (p.stdout + p.stderr)[-800:]))
    return res[-1], round(time.time() - t, 2)


def kv(line):
    return dict(x.split("=", 1) for x in line.split()[2:] if "=" in x)


def read_report(path):
    """UNTUNE / TUNE / VERDICT lines of a tune.rs report."""
    out = {"untune": {}, "tune": {}, "verdict": []}
    for ln in open(path, encoding="ascii", errors="replace"):
        t = ln.split()
        if not t:
            continue
        if t[0] == "UNTUNE":
            d = kv(ln)
            out["untune"][int(t[1])] = {"name": t[2], "removed": float(d["removed"]), "before": float(d["before"]),
                                        "after": float(d["after"]), "skipped": d.get("skipped", "-")}
        elif t[0] == "TUNE":
            d = kv(ln)
            out["tune"][int(t[1])] = {"name": t[2], "status": d["status"], "before": float(d["before"]),
                                      "after": float(d["after"]), "bumps": int(d["bumps"])}
        elif t[0] == "VERDICT":
            d = kv(ln)
            out["verdict"].append({"fam": t[1], "k": int(t[2]), "name": t[3], "nets": int(d["nets"]), "bad": int(d["bad"])})
    return out


def check_counts(board, routes, report):
    p = subprocess.run([PCBR, "check", board, routes, "--report", report], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=3600)
    res = [l for l in p.stdout.splitlines() if l.startswith("RESULT")]
    by = {}
    if os.path.exists(report):
        for line in open(report, encoding="utf-8", errors="replace"):
            if line.startswith("VIOL "):
                rel = line.split()[1]
                by[rel] = by.get(rel, 0) + 1
    return {"result": res[-1] if res else "rc=%s %s" % (p.returncode, (p.stdout + p.stderr)[-300:]), "by_rel": by}


# tuner builds whose DRC lengths leave out pad-to-die (before A14, 19db8de)
PRE_A14 = {"m6drv_af1fe3c", "m6drv_5780476", "m6drv_858c318", "m6drv_742ca39", "m6drv_e0214cd"}


def human_added(groups_txt, rep, tuned_nets, die_in_lengths=True):
    """Per member net: the human's meander length (pattern objects where present, else routed - 1.05 x pad MST),
    nm; our added = tuned - untuned (DRC lengths). Since A14 the DRC lengths hold the pads' die lengths; they are
    taken out of 'routed' here (die_in_lengths)."""
    netp = {}
    die = {}
    for ln in open(groups_txt, encoding="ascii"):
        t = ln.split()
        if t and t[0] == "NETP":
            netp[int(t[1])] = (int(t[4]), int(t[5]))
        elif t and t[0] == "DIE" and len(t) >= 5:
            die[int(t[1])] = die.get(int(t[1]), 0) + int(t[4])
    hum, ours = 0.0, 0.0
    per = {}
    for n, u in rep["untune"].items():
        pa, mst = netp.get(n, (-1, 0))
        routed = u["before"] - (die.get(n, 0) if die_in_lengths else 0)
        h = pa if pa >= 0 else max(0.0, routed - 1.05 * mst)
        o = tuned_nets[n]["after"] - u["after"] if n in tuned_nets else 0.0
        per[n] = (u["name"], h, o)
        hum += h
        ours += o
    return hum, ours, per


def member_viol(board_p, routes_p, report, members, pcbr=PCBR):
    """`pcbr check` on board.pcbr; the violations with a member net's track or via on either side, by relation."""
    p = subprocess.run([pcbr, "check", board_p, routes_p, "--report", report], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=3600)
    res = [l for l in p.stdout.splitlines() if l.startswith("RESULT")]
    r = pcbr_io.read_routes(routes_p)

    def net_of(lab):
        try:
            if lab[0] == "T":
                return r["tracks"][int(lab[1:])]["net"]
            if lab[0] == "V":
                return r["vias"][int(lab[1:])]["net"]
        except (ValueError, IndexError):
            pass
        return None
    by, allv = {}, 0
    if os.path.exists(report):
        for line in open(report, encoding="utf-8", errors="replace"):
            t = line.split()
            if t and t[0] == "VIOL":
                allv += 1
                if net_of(t[2]) in members or (len(t) > 3 and net_of(t[3]) in members):
                    by[t[1]] = by.get(t[1], 0) + 1
    return {"result": res[-1] if res else "rc=%s %s" % (p.returncode, (p.stdout + p.stderr)[-300:]), "member_by_rel": by,
            "member_total": sum(by.values()), "all_total": allv}


def own_main(argv):
    """--own (M6-1, TUNE_ROOM_DECISION.md §2 guards): judge one groups_first.py run on our own copper.

      venv python tune_m6.py --own <board_dir> <gf_dir> [--routes tuned.routes] [--stages check,apply,judge]

    check  `pcbr check` on board.pcbr: violations on member copper (guard: 0)
    apply  the routes onto the board dir's bare.kicad_pcb (signoff.py --kicad-apply-nofill, KiCad python, kicad_lock)
    judge  judge_hard.judge (KiCad DRC under the K9 hard.kicad_dru, ref_refill.kicad_pro; fromTo-false v6; hits on
           fromTo rules re-checked over C4_RUNS runs), no refill, no pcbr c2. Read: c4 per rule against `pcbr tune
           eval` (VERDICT bad entries) per rule of the groups file (guard: equal); each GROUP clean in KiCad (no c4
           hit on its rules and no member open). Every other criterion is meaningless here (members only).
    Writes <gf_dir>\\own_row.json."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--own", action="store_true")
    ap.add_argument("board_dir")
    ap.add_argument("gf_dir")
    ap.add_argument("--routes", default="tuned.routes")
    ap.add_argument("--stages", default="check,apply,judge")
    a = ap.parse_args(argv[1:])
    st = set(a.stages.split(","))
    bd, gd = os.path.abspath(a.board_dir), os.path.abspath(a.gf_dir)
    with open(os.path.join(gd, "groups_first.json"), encoding="utf-8") as f:
        gf = json.load(f)
    pcbr = gf.get("pcbr") or PCBR
    bp = os.path.join(bd, "board.pcbr")
    rp = os.path.join(gd, a.routes)
    tag = os.path.splitext(a.routes)[0]
    board = pcbr_io.read_board(bp)
    import groups_first
    rules, groups = groups_first.read_groups(os.path.join(gd, "tune_groups.txt"))
    members = set(n for r in rules for n in r["nets"])
    row_p = os.path.join(gd, "own_row.json")
    row = {}
    if os.path.exists(row_p):
        with open(row_p, encoding="utf-8") as f:
            row = json.load(f)
    row.update({"board_dir": bd, "gf_dir": gd, "routes": a.routes, "pcbr": pcbr, "label": gf.get("label", "")})
    times = row.setdefault("times_s", {})
    if "check" in st:
        t = time.time()
        row["pcbr_check"] = member_viol(bp, rp, os.path.join(gd, "check_%s.txt" % tag), members, pcbr=pcbr)
        times["check"] = round(time.time() - t, 2)
    out_pcb = os.path.join(gd, "own_%s.kicad_pcb" % tag)
    if "apply" in st:
        from pipeline import kicad_lock
        from kicad_env import KICAD_PY, kicad_env
        t = time.time()
        aj = os.path.join(gd, "apply_%s.json" % tag)
        with open(aj, "w", encoding="utf-8") as f:
            json.dump(pcbr_io.routes_to_apply_json(pcbr_io.read_routes(rp), board), f)
        sj = os.path.join(gd, "apply_%s_stats.json" % tag)
        for x in (out_pcb, sj):
            if os.path.exists(x):  # an earlier apply's output is kept aside, not deleted (rule 11-15)
                k = 1
                while os.path.exists("%s.prev%d" % (x, k)):
                    k += 1
                os.rename(x, "%s.prev%d" % (x, k))
        with kicad_lock():
            pr = subprocess.run([KICAD_PY, os.path.join(HERE, "signoff.py"), "--kicad-apply-nofill", os.path.join(bd, "bare.kicad_pcb"),
                                 aj, out_pcb, sj], capture_output=True, text=True, encoding="utf-8", errors="replace",
                                env=kicad_env(), timeout=1800)
        if pr.returncode != 0 or not os.path.exists(out_pcb):
            raise RuntimeError("apply failed: %s %s" % (pr.stdout[-800:], pr.stderr[-800:]))
        row["apply_stats"] = json.load(open(sj, encoding="utf-8")) if os.path.exists(sj) else None
        times["apply"] = round(time.time() - t, 2)
    if "judge" in st:
        from pipeline import kicad_lock
        import judge_hard
        t = time.time()
        with kicad_lock():
            jr = judge_hard.judge(out_pcb, os.path.basename(bd), os.path.join(gd, "judge_%s" % tag), time_s=None, refill=False,
                                  pcbr_c2=False, drop_board=True)
        times["judge"] = round(time.time() - t, 2)
        # the applied board (the judge's input) stays: director's rule 11-15, delete nothing (the 11-14 disk rule's
        # removal is withdrawn)
        c4d = jr["c4_detail"]
        stable = {}
        for v in c4d["stable"]:
            stable.setdefault(v["rule"], []).append(v)
        unstable = {}
        for v in c4d["unstable"]:
            unstable.setdefault(v["rule"], []).append(v)
        _, verd = groups_first.q_lines(os.path.join(gd, "eval_%s.txt" % tag)) if os.path.exists(os.path.join(gd, "eval_%s.txt" % tag)) else ({}, {})
        per_rule, eq = [], True
        for r in rules:
            if any(x["name"] == r["name"] for x in per_rule):
                continue
            ks = [(x["fam"], x["k"]) for x in rules if x["name"] == r["name"]]
            ev_bad = sum(verd.get(k, 0) for k in set(ks))
            kh = len(stable.get(r["name"], []))
            ku = len(unstable.get(r["name"], []))
            same = (ev_bad == 0) == (kh == 0)
            eq &= same
            per_rule.append({"name": r["name"], "eval_bad": ev_bad, "kicad_stable_hits": kh, "kicad_unstable_hits": ku, "equal": same})
        opened = set(gf.get("members_open", []))
        names = [n["name"] for n in board["nets"]]
        gclean = []
        for g in groups:
            rn = set(r["name"] for r in rules if set(g["nets"]) & set(r["nets"]))
            op = sorted(names[n] for n in g["nets"] if names[n] in opened)
            hit = sorted(x for x in rn if stable.get(x))
            gclean.append({"group": g["id"], "rules": sorted(rn), "kicad_hit_rules": hit, "open": op, "clean_kicad": not hit and not op})
        row["judge"] = {k: jr[k] for k in ("c1", "c4")}
        row["c4_by_type"] = c4d["by_type"]
        row["c4_rules_hit"] = sorted(stable)
        row["c4_rules_unstable"] = sorted(unstable)
        row["c4_rules_outside_groups"] = sorted(set(stable) - set(r["name"] for r in rules))
        row["per_rule"] = per_rule
        row["eval_equals_kicad"] = eq
        row["groups_kicad"] = gclean
        row["groups_clean_kicad"] = sum(1 for g in gclean if g["clean_kicad"])
        row["groups_total"] = len(gclean)
        row["fromto_false"] = jr.get("fromto_false")
        row["judge_dir"] = os.path.join(gd, "judge_%s" % tag)
    with open(row_p, "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    print(json.dumps({k: row.get(k) for k in ("groups_total", "groups_clean_kicad", "eval_equals_kicad", "c4_rules_hit",
                                               "c4_rules_outside_groups", "times_s")}))
    if "pcbr_check" in row:
        print("PCBR_CHECK member=%d all=%d %s" % (row["pcbr_check"]["member_total"], row["pcbr_check"]["all_total"], row["pcbr_check"]["member_by_rel"]))
    return 0


def main(argv):
    if "--own" in argv[1:]:
        return own_main(argv)
    ap = argparse.ArgumentParser()
    ap.add_argument("board")
    ap.add_argument("outdir")
    ap.add_argument("--exe", default=DRV)
    ap.add_argument("--stages", default="prep,untune,tune,check,apply,judge")
    ap.add_argument("--time-limit", type=float, default=1200.0)
    # on by default since 906235f (batch10 judged on the box: no group lost against R6 on any board, H02 gained);
    # PCBR_TUNE_RESERVE=0 or --no-reserve gives the R6 behaviour
    ap.add_argument("--reserve", dest="reserve", action="store_true", default=os.environ.get("PCBR_TUNE_RESERVE", "1") != "0",
                    help="meander reservations in untune and tune (ARCH §3.3, A11); the default")
    ap.add_argument("--no-reserve", dest="reserve", action="store_false", help="no meander reservations (R6 behaviour)")
    ap.add_argument("--judge-from", default=None,
                    help="a judge dir run elsewhere (G's box: runs\\box\\m6_<name>\\<id>\\judge): read its judge.json "
                         "instead of running the judge stage")
    a = ap.parse_args(argv[1:])
    st = set(a.stages.split(","))
    od = os.path.abspath(a.outdir)
    os.makedirs(od, exist_ok=True)
    ing = tune_prep.ingest_dir(a.board)
    slug = os.path.basename(os.path.normpath(ing))[1:]
    bp = os.path.join(ing, "board.pcbr")
    hr = os.path.join(ing, "human.routes")
    gt = os.path.join(od, "tune_groups.txt")
    pt = os.path.join(od, "patterns.txt")
    ut = os.path.join(od, "untuned.routes")
    tt = os.path.join(od, "tuned.routes")
    row_p = os.path.join(od, "m6_row.json")
    row = {}
    if os.path.exists(row_p):
        with open(row_p, encoding="utf-8") as f:
            row = json.load(f)
    row.update({"board": a.board, "slug": slug, "exe": a.exe})
    times = row.setdefault("times_s", {})
    bl = os.path.join(od, "board_len.pcbr")
    if "prep" in st:
        t = time.time()
        row["prep"] = tune_prep.prep(ing, od)
        # KiCad 9 counts via heights in matched lengths; the HT ingests lack FORMAT item 16 (see NOTES.md)
        from pipeline import kicad_lock
        import tune_kicad
        if not (os.path.exists(bl) and os.path.getmtime(bl) > os.path.getmtime(bp)):  # one KiCad load per board.pcbr
            row["len_rules_added"] = tune_kicad.board_with_len_rules(bp, os.path.join(K9, slug, "ref_refill.kicad_pcb"), bl, lock=kicad_lock)
        times["prep"] = round(time.time() - t, 2)
    if os.path.exists(bl):
        bp = bl
    # meander reservations (ARCH §3.3 / A11): untune places them and routes the other nets' shortcuts around them (or
    # the band yields), tune keeps the other nets' meanders out until the net's first try. On by default;
    # PCBR_TUNE_RESERVE=0 or --no-reserve turns them off
    rf = os.path.join(od, "reserve.txt")
    if "untune" in st:
        pats = os.path.exists(pt) and any(l.startswith("PAT ") for l in open(pt, encoding="ascii"))
        args = [a.exe, "untune", bp, hr, gt, ut, "--report", os.path.join(od, "untune_report.txt")]
        if pats:
            args += ["--patterns", pt]
        if a.reserve:
            args += ["--reserve-out", rf]
        elif os.path.exists(rf):
            os.remove(rf)
        row["untune_result"], times["untune"] = run_exe(args, os.path.join(od, "untune.log"))
        row["untune_mode"] = "patterns" if pats else "geometric"
        row["reserve"] = bool(a.reserve)
    if "tune" in st:
        args = [a.exe, "tune", bp, ut, gt, tt, "--report", os.path.join(od, "tune_report.txt"), "--time-limit", str(a.time_limit)]
        if a.reserve and os.path.exists(rf):
            args += ["--reserve", rf]
        row["tune_result"], times["tune"] = run_exe(args, os.path.join(od, "tune.log"))
    if "check" in st:
        t = time.time()
        ours = check_counts(bp, tt, os.path.join(od, "check_tuned.txt"))
        hum = check_counts(bp, hr, os.path.join(od, "check_human.txt"))
        rels = sorted(set(ours["by_rel"]) | set(hum["by_rel"]))
        row["pcbr_check"] = {"ours": ours, "human": hum,
                             "excess": {r: ours["by_rel"].get(r, 0) - hum["by_rel"].get(r, 0) for r in rels
                                        if ours["by_rel"].get(r, 0) != hum["by_rel"].get(r, 0)}}
        times["check"] = round(time.time() - t, 2)
    if "apply" in st or "judge" in st or a.judge_from:
        from pipeline import kicad_lock
        import tune_kicad
        import judge_hard
        out_pcb = os.path.join(od, "tuned.kicad_pcb")
        if "apply" in st:
            t = time.time()
            row["apply"] = tune_kicad.apply(os.path.join(ing, "board.pcbr"), hr, tt, os.path.join(K9, slug, "ref_refill.kicad_pcb"), out_pcb, lock=kicad_lock)
            times["apply"] = round(time.time() - t, 2)
        if "judge" in st or a.judge_from:
            t = time.time()
            dru = os.path.join(K9, slug, "constraints", "hard.kicad_dru")
            tune_s = sum(times.get(k, 0) for k in ("prep", "untune", "tune"))
            if a.judge_from:
                # judged elsewhere (G's box, same commit's tools\judge_hard.py on the K9 sources there)
                with open(os.path.join(a.judge_from, "judge.json"), encoding="utf-8") as f:
                    jr = json.load(f)
                row["judged_at"] = os.path.abspath(a.judge_from)
                row["dru"] = {"path": "box K9 copy (see judge.json)", "local_mtime": time.strftime("%m-%d %H:%M:%S", time.localtime(os.path.getmtime(dru)))}
            else:
                row["dru"] = {"path": dru, "size": os.path.getsize(dru), "mtime": time.strftime("%m-%d %H:%M:%S", time.localtime(os.path.getmtime(dru)))}
                with kicad_lock():
                    jr = judge_hard.judge(out_pcb, slug, os.path.join(od, "judge"), time_s=tune_s, refill=True, drop_board=True)
                times["judge"] = round(time.time() - t, 2)
            c4d = jr["c4_detail"]
            row["judge"] = {k: jr[k] for k in ("c1", "c2", "c3", "c4", "c5", "all5")}
            row["c4_by_type"] = {k: c4d["by_type"].get(k, 0) for k in C4}
            row["c4_rules"] = {r: v["types"] for r, v in c4d["rules"].items()}
            row["c4_stable"] = c4d["stable"]
            row["c4_unstable"] = c4d["unstable"]
            row["human_c4_count"] = c4d["human_count"]
            row["c2_excess"] = jr["c2_detail"].get("excess_by_type")
            row["c1_unconnected"] = jr["c1_detail"]
    # summary (from the reports)
    if os.path.exists(os.path.join(od, "tune_report.txt")) and os.path.exists(os.path.join(od, "untune_report.txt")):
        ru = read_report(os.path.join(od, "untune_report.txt"))
        rt = read_report(os.path.join(od, "tune_report.txt"))
        pre = os.path.splitext(os.path.basename(a.exe))[0] in PRE_A14
        hum, ours, per = human_added(gt, ru, rt["tune"], die_in_lengths=not pre)
        row["added_mm"] = {"ours": round(ours * 1e-6, 2), "human": round(hum * 1e-6, 2)}
        row["untune_removed_mm"] = round(sum(u["removed"] for u in ru["untune"].values()) * 1e-6, 2)
        rules = [v["name"] for v in rt["verdict"]]
        row["groups_total"] = len(rules)
        row["groups_clean_eval"] = sum(1 for v in rt["verdict"] if v["bad"] == 0)
        if "c4_rules" in row:
            hit = set(row["c4_rules"])
            row["groups_clean_kicad"] = sum(1 for r in rules if r not in hit)
            row["c4_rules_outside_groups"] = sorted(hit - set(rules))
        stat = {}
        for n in rt["tune"].values():
            stat[n["status"]] = stat.get(n["status"], 0) + 1
        row["tune_status"] = stat
    with open(row_p, "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    print(json.dumps({k: row.get(k) for k in ("board", "groups_total", "groups_clean_eval", "groups_clean_kicad",
                                               "c4_by_type", "added_mm", "times_s")}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
