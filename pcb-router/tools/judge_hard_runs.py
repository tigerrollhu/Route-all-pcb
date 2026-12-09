"""Controls and runs for tools\\judge_hard.py (venv python). One board at a time, one KiCad process at a time.

  python judge_hard_runs.py pos [--only SLUG,..] [--redo]      human ref_refill judged against itself, all 35
  python judge_hard_runs.py neg SLUG GROUP [SLUG GROUP ..]     detour on one GROUP member + one track deleted
  python judge_hard_runs.py fr ROWS.jsonl [ROWS.jsonl ..]      Freerouting rows that have a routed board
Results: C:\\Users\\notin\\pcb-route-data\\runs\\judge_hard\\{pos,neg,fr}\\ (one judge.json per board, plus
pos.jsonl / neg.jsonl / fr.jsonl with one compact line per board).
hard-tier judge: no fab floor / router contract (c2 = KiCad DRC excess vs human). Every command prints this line
first and the report carries it under its title (1115g, coordinator 11-15).

neg: the detour is constraints\\neg_edit.py's (longest straight segment of the victim replaced by a sideways
detour adding tol + 2 mm, net stays connected; victim chosen as in constraints\\neg_test.py), applied to
a copy of ref_refill; then neg_edit.py `remove` deletes the longest segment of a 2-pad signal net with no
vias that belongs to no constraint group. c4 must fail with the group's HT rule and c1 must fail.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "harness"))
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
import judge_hard as J  # noqa: E402
from ingest import free_mem_gb  # noqa: E402
from kicad_env import KICAD_PY, kicad_env  # noqa: E402

RUNS = os.path.join(J.DATA, "runs", "judge_hard")
NEG_EDIT = os.path.join(ROOT, "constraints", "neg_edit.py")
# 1115g (coordinator 11-15): tools\\judge_hard.py never runs tools\\fab_floor.py, so its results are not fab_floor v7
HARD_TIER_HEADER = "hard-tier judge: no fab floor / router contract (c2 = KiCad DRC excess vs human)"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def wait_mem(board_path, base_gb=4.0, per_gb=15.0, max_wait_s=7200):
    need = base_gb + per_gb * os.path.getsize(board_path) / float(1 << 30)
    t = time.time()
    while True:
        free = free_mem_gb()
        if free >= need:
            return round(free, 2), round(need, 2)
        if time.time() - t > max_wait_s:
            raise RuntimeError("memory: %.1f GB free < %.1f GB needed after %d s" % (free, need, max_wait_s))
        log("  waiting for memory: %.1f GB free, need %.1f GB" % (free, need))
        time.sleep(30)


def compact(r):
    c2 = r["c2_detail"]
    c3 = r["c3_detail"]
    return {"slug": r["slug"], "c1": r["c1"], "c2": r["c2"], "c3": r["c3"], "c4": r["c4"], "c5": r["c5"],
            "all5": r["all5"], "c3_raw": r["c3_raw"], "placement_same": r["placement_same"],
            "pads_same": r["pads_same"], "placement_ok": r.get("placement_ok", r["placement_same"]),
            "pads_ok": r.get("pads_ok", r["pads_same"]), "fp_max_shift_nm": r["fp_compare"].get("fp_max_shift_nm"),
            "pad_max_shift_nm": r["fp_compare"].get("pad_max_shift_nm"), "width_ok": r["width_ok"],
            "unconnected": r["c1_detail"]["unconnected"], "human_unconnected": r["c1_detail"]["human_unconnected"],
            "excess": c2["excess_by_type"], "other_excess": c2["other_excess_by_type"],
            "c2_kicad_only": c2.get("verdict_kicad_only"), "c2_counted_by": c2.get("counted_by"),
            "pcbr_counted": {t: c2["by_type"][t].get("pcbr") for t in c2.get("pcbr_counted_types", [])},
            "pcbr_error": c2.get("pcbr_error"),
            "capped": c2["capped_types"], "capped_status": {t: c2["by_type"][t]["status"] for t in c2["capped_types"]},
            "vias": c3["vias"], "human_vias": c3["human_vias"], "wl_trim_mm": c3["wl_trim_mm"],
            "human_wl_trim_mm": c3["human_wl_trim_mm"], "wl_mm": c3["wl_mm"], "human_wl_mm": c3["human_wl_mm"],
            "human_wl_trim_ingest_mm": c3["human_wl_trim_ingest_mm"],
            "c4_count": r["c4_detail"]["count"], "c4_by_type": r["c4_detail"]["by_type"],
            "c4_rules": {k: v["types"] for k, v in r["c4_detail"]["rules"].items()},
            "human_c4_count": r["c4_detail"]["human_count"], "c4_runs": r["c4_detail"].get("runs"),
            "c4_hits_per_run": r["c4_detail"].get("hits_per_run"),
            "c4_stable": [(h["rule"], h["type"], h["nets"]) for h in r["c4_detail"].get("stable", [])],
            "c4_unstable": [(h["rule"], h["type"], h["nets"], h["runs_hit"]) for h in r["c4_detail"].get("unstable", [])],
            "judge": r["judge"], "time_s": r["c5_detail"]["time_s"],
            "judge_s": r["times"]["total_s"], "drc_s": r["times"]["drc_s"], "kicad_side": r["times"]["kicad_side"]}


def done_slugs(path):
    if not os.path.exists(path):
        return set()
    return {json.loads(l)["slug"] for l in open(path, encoding="utf-8") if l.strip() and "error" not in json.loads(l)}


def append(path, row):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def cmd_pos(a):
    root = os.path.join(RUNS, "pos")
    os.makedirs(root, exist_ok=True)
    out = os.path.join(root, "pos.jsonl")
    done = set() if a.redo else done_slugs(out)
    slugs = sorted(os.listdir(J.K9), key=lambda s: os.path.getsize(os.path.join(J.K9, s, "ref_refill.kicad_pcb")))
    if a.only:
        want = set(J.resolve_slug(s) for s in a.only.split(","))
        slugs = [s for s in slugs if s in want]
    for s in slugs:
        if s in done:
            continue
        ref = os.path.join(J.K9, s, "ref_refill.kicad_pcb")
        free, need = wait_mem(ref)
        log("pos", s, "free %.1f GB (need %.1f)" % (free, need))
        try:
            r = J.judge(ref, s, os.path.join(root, s), time_s=0.0, log=log, c4_always=True)
            row = compact(r)
            ok = r["c2"] == "pass" and r["c4"] is True and not row["excess"]
            row["pos_ok"] = ok
            if ok:  # keep the judged board only where the control did not pass
                for ext in (".kicad_pcb", ".kicad_prl"):
                    p = os.path.join(root, s, "judge" + ext)
                    if os.path.exists(p):
                        os.remove(p)
        except Exception as e:  # noqa: BLE001
            row = {"slug": s, "error": repr(e)[:600]}
        append(out, row)
        log("  ", json.dumps({k: row.get(k) for k in ("c1", "c2", "c3", "c4", "excess", "other_excess", "capped",
                                                         "c4_count", "placement_same", "pads_same", "judge_s", "error")}))


def neg_edit(src, dst, net, mode, delta=None, logdir=None):
    cmd = [KICAD_PY, NEG_EDIT, src, dst, net, mode] + ([str(delta)] if delta is not None else [])
    with open(os.path.join(logdir, "neg_edit.stderr.txt"), "a", encoding="utf-8", errors="replace") as fe:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=fe, env=kicad_env(), timeout=3600,
                           encoding="utf-8", errors="replace")
    if p.returncode != 0 or not os.path.exists(dst):
        raise RuntimeError("neg_edit %s failed rc=%s %s" % (mode, p.returncode, p.stdout[-300:]))
    return p.stdout.strip()


def pick_neg(slug, want):
    cd = os.path.join(J.K9, slug, "constraints")
    rep = json.load(open(os.path.join(cd, "report.json"), encoding="utf-8"))
    nets = json.load(open(os.path.join(cd, "nets.json"), encoding="utf-8"))["nets"]
    dps = {g["id"]: g for g in rep["dps_rules"]}
    if want in dps:  # same choice as constraints\neg_test.py
        g = dps[want]
        rule = "HT_" + g["id"] + "_S"
        members = [n for p in g["pairs"] for n in p]
    else:
        g = next(x for x in rep["skew_groups"] if x["id"] == want)
        rule = "HT_" + g["id"]
        members = g["nets"]
    cands = [n for n in members if nets[n]["nseg"] > 0 and "DQ" in n.upper() and "DQS" not in n.upper()] or \
            [n for n in members if nets[n]["nseg"] > 0]
    victim = max(cands, key=lambda n: nets[n]["len"])
    grouped = set()
    for x in rep["skew_groups"]:
        grouped.update(x["nets"])
    for x in rep["dps_rules"] + (rep.get("dp_rules") or []):
        for p in x.get("pairs", []):
            grouped.update(p)
    two = [n for n, v in nets.items() if n not in grouped and n != victim and v["nseg"] >= 1 and v["nvia"] == 0
           and len(set(v["pads"])) == 2 and not n.lower().startswith("unconnected")]
    if not two:
        raise RuntimeError("no 2-pad net without vias outside the groups")
    cut = max(two, key=lambda n: nets[n]["len"])
    return {"group": g["id"], "rule": rule, "tol": g["tol"], "victim": victim, "cut": cut,
            "cut_len_mm": nets[cut]["len"], "cut_nseg": nets[cut]["nseg"]}


def cmd_neg(a):
    root = os.path.join(RUNS, "neg")
    os.makedirs(root, exist_ok=True)
    out = os.path.join(root, "neg.jsonl")
    pairs = list(zip(a.args[0::2], a.args[1::2]))
    for slug, grp in pairs:
        s = J.resolve_slug(slug)
        wd = os.path.join(root, s)
        os.makedirs(wd, exist_ok=True)
        ref = os.path.join(J.K9, s, "ref_refill.kicad_pcb")
        wait_mem(ref)
        row = {"slug": s}
        try:
            pk = pick_neg(s, grp)
            row.update(pk)
            src = os.path.join(wd, "src.kicad_pcb")
            shutil.copy(ref, src)
            shutil.copy(os.path.join(J.K9, s, "ref_refill.kicad_pro"), os.path.join(wd, "src.kicad_pro"))
            if os.path.exists(os.path.join(J.K9, s, "ref_refill.kicad_dru")):
                shutil.copy(os.path.join(J.K9, s, "ref_refill.kicad_dru"), os.path.join(wd, "src.kicad_dru"))
            mid = os.path.join(wd, "detour.kicad_pcb")
            neg = os.path.join(wd, "neg.kicad_pcb")
            delta = round(pk["tol"] + 2.0, 3)
            row["edit_detour"] = neg_edit(src, mid, pk["victim"], "detour", delta, logdir=wd)
            row["edit_remove"] = neg_edit(mid, neg, pk["cut"], "remove", logdir=wd)
            log("neg", s, row["edit_detour"], "|", row["edit_remove"])
            r = J.judge(neg, s, os.path.join(wd, "judge"), time_s=0.0, log=log)
            row.update(compact(r))
            row["slug"] = s
            row["rule_fired"] = pk["rule"] in set(h["rule"] for h in r["c4_detail"]["stable"])
            row["victim_listed"] = any(pk["victim"] in v["nets"] for v in r["c4_detail"]["rules"].values())
            row["neg_ok"] = (r["c4"] is False) and (not r["c1"]) and row["rule_fired"] and \
                r["c1_detail"]["unconnected"] > r["c1_detail"]["human_unconnected"]
            for p in (src, mid, neg):
                for ext in (".kicad_pcb", ".kicad_prl"):
                    q = os.path.splitext(p)[0] + ext
                    if os.path.exists(q):
                        os.remove(q)
        except Exception as e:  # noqa: BLE001
            row["error"] = repr(e)[:600]
        append(out, row)
        log("  ", json.dumps({k: row.get(k) for k in ("group", "rule", "victim", "cut", "c1", "unconnected", "c4",
                                                         "c4_rules", "rule_fired", "neg_ok", "error")}))


def cmd_fr(a):
    root = os.path.join(RUNS, "fr")
    os.makedirs(root, exist_ok=True)
    out = os.path.join(root, "fr.jsonl")
    for rows in a.args:
        tag = os.path.splitext(os.path.basename(rows))[0]
        for line in open(rows, encoding="utf-8"):
            if not line.strip():
                continue
            fr = json.loads(line)
            bid = fr["id"]
            board = fr.get("board") or ""
            base = {"slug": J.resolve_slug(bid), "id": bid, "rows": tag, "fr_time_s": fr.get("time_s"),
                    "fr_error": fr.get("error"), "dsn_zones": fr.get("dsn_zones", "keep" if "keep" in tag else None)}
            if fr.get("error") or not board.endswith("routed.kicad_pcb") or not os.path.exists(board):
                base["no_routed_board"] = True
                append(out, base)
                log("fr", bid, tag, "no routed board:", fr.get("error"))
                continue
            wait_mem(board)
            log("fr", bid, tag, board)
            try:
                r = J.judge(board, bid, os.path.join(root, tag, bid), time_s=fr.get("time_s"), log=log)
                base.update(compact(r))
                base["slug"] = r["slug"]
                base["fr_row"] = {k: fr.get(k) for k in ("unconnected", "vias", "wl_mm", "drc_errors", "completion")}
            except Exception as e:  # noqa: BLE001
                base["error"] = repr(e)[:600]
            append(out, base)
            log("  ", json.dumps({k: base.get(k) for k in ("c1", "c2", "c3", "c4", "c5", "unconnected", "excess",
                                                              "capped", "c4_count", "vias", "error")}))


MUT_K = os.path.join(ROOT, "tools", "judge_hard_mut_k.py")


def cmd_capc2(a):
    """c2 on capped types: every board whose human DRC caps an error type gets one mutated copy (one via that
    breaks hole_clearance, hole_to_hole, annular_width and clearance); judged with pcbr counting, the
    mutation must show as excess on a pcbr-counted type. Human vs human is the positive row (cmd pos)."""
    root = os.path.join(RUNS, "capc2")
    os.makedirs(root, exist_ok=True)
    out = os.path.join(root, "capc2.jsonl")
    pos = {r["slug"]: r for r in first_rows(os.path.join(RUNS, "pos", "pos.jsonl"))}
    slugs = [J.resolve_slug(s) for s in a.args] if a.args else sorted(s for s, r in pos.items() if r.get("capped"))
    for s in slugs:
        wd = os.path.join(root, s)
        os.makedirs(wd, exist_ok=True)
        ref = os.path.join(J.K9, s, "ref_refill.kicad_pcb")
        wait_mem(ref)
        row = {"slug": s}
        try:
            mut = os.path.join(wd, "mut.kicad_pcb")
            shutil.copy(os.path.join(J.K9, s, "ref_refill.kicad_pro"), os.path.join(wd, "mut.kicad_pro"))
            with open(os.path.join(wd, "mut_k.stderr.txt"), "w", encoding="utf-8", errors="replace") as fe:
                p = subprocess.run([KICAD_PY, MUT_K, ref, mut], stdout=subprocess.PIPE, stderr=fe, env=kicad_env(),
                                   encoding="utf-8", errors="replace", timeout=3600)
            if p.returncode != 0 or not os.path.exists(mut):
                raise RuntimeError("mutation failed rc=%s %s" % (p.returncode, p.stdout[-300:]))
            row["mutation"] = p.stdout.strip().splitlines()[-1]
            log("capc2", s, row["mutation"])
            r = J.judge(mut, s, os.path.join(wd, "judge"), time_s=0.0, log=log)
            row.update(compact(r))
            row["slug"] = s
            hp = pos.get(s, {})
            row["human_vs_human"] = {"c2": hp.get("c2"), "excess": hp.get("excess"), "pcbr_counted": hp.get("pcbr_counted")}
            row["mut_excess_on_pcbr_types"] = {t: row["excess"].get(t) for t in (row.get("pcbr_counted") or {})
                                               if row["excess"].get(t)}
            row["capc2_ok"] = bool(row["mut_excess_on_pcbr_types"]) and r["c2"] == "fail" and \
                hp.get("c2") == "pass" and not hp.get("excess")
            for ext in (".kicad_pcb", ".kicad_prl"):
                q = os.path.join(wd, "mut" + ext)
                if os.path.exists(q):
                    os.remove(q)
        except Exception as e:  # noqa: BLE001
            row["error"] = repr(e)[:600]
        append(out, row)
        log("  ", json.dumps({k: row.get(k) for k in ("c2", "excess", "pcbr_counted", "mut_excess_on_pcbr_types",
                                                         "human_vs_human", "capc2_ok", "error")}))


def first_rows(path):
    """each (rows, slug)'s FIRST line of a results jsonl, in order of first appearance; later lines are not read (JUDGE_MERGED
    5.3, JM:330 "Where an id has more than one row, the first is the row"; coordinator 11-17 14:1x on J's line 39; v2 F7
    fix, before: latest(), the last line of a (rows, slug) won)"""
    rows = {}
    if os.path.exists(path):
        for l in open(path, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                rows.setdefault((r.get("rows"), r["slug"]), r)
    return list(rows.values())


def fmt_d(d):
    return ", ".join("%s %s" % (k, v) for k, v in sorted(d.items())) if d else "0"


def capped_txt(r):
    """Capped KiCad types; a pcbr-counted one as `type (pcbr rel: ours X / human Y)`."""
    pc = r.get("pcbr_counted") or {}
    out = []
    for t in r.get("capped") or []:
        p = pc.get(t)
        out.append("%s (pcbr %s: %d / %d)" % (t, p["relation"], p["ours"], p["human"]) if p else t)
    return ", ".join(out) or "-"


def yn(x):
    return "-" if x is None else ("pass" if x is True else ("FAIL" if x is False else str(x)))


FINDINGS = [
    "KiCad 9.0.8 does not measure fromTo paths the same way twice. In the first positive run (judge v1, one DRC) "
    "the judged copy of the human board hit one fromTo skew rule on H08 (HT_mem02_ca, DDR3_RAS), H19 "
    "(HT_mem00_lane) and H20 (HT_mem02_ca, DDR3_CLK+). The cached human runs hit H19 (HT_mem00_lane, "
    "HT_mem01_lane) and H21 (HT_mem02_ca). Repeats on identical files: the H08 human copy hits in 1 of 3 runs "
    "(the group's longest fromTo length, DDR3_CLK+, is 19.09 mm in the hit run and at most 18.78 mm in the clean "
    "runs), and the judged copy also hits in 1 of 3. The H19 human copy hit in its cached run and in 0 of 4 repeats; "
    "the H20 human copy hits in 0 of 4. Every hit is on a "
    "rule with A.fromTo(), and every overshoot is under 0.32 mm. So the tolerances that hardtier\\CONSTRAINTS.md "
    "takes from one probe run (human value rounded up by 0.01 mm) lie inside KiCad's run-to-run spread for those "
    "groups. The judge now re-runs the DRC 3 times when a hit is on a fromTo rule (v2). Hits present in every run "
    "fail c4; hits that come and go make c4 `unstable`, which is not a pass. Re-judged with v2, H08, H19 and H20 "
    "are clean in the first run. The lasting fix belongs to the constraints: probe the fromTo groups over several "
    "runs and widen their tolerance by the spread.",
    "Done 11-14 (hardtier\\CONSTRAINTS.md, section `2026-11-14: fromTo stability patch`): 5 DRC runs of the human "
    "board per fromTo board (18 boards, 45 rules; H20 also 5 runs of its judged copy). KiCad moves single nets between "
    "a few fromTo path lengths (H19 /FPGA-DDR3L/LDM: 2.64, 3.26, 4.48 mm skew in 5 runs) while the group's worst net "
    "can stay put, so the bound is taken per net: max + (max - min) of each moving net. A rule is widened only where "
    "that bound + 0.05 mm passes its tolerance: 10 skew rules (+0.06 to +0.69 mm; H11 HT_mem09_ca and H08 "
    "HT_mem02_ca the most) and 2 H01 length windows (low end -0.11, -0.18 mm). The other 33 are unchanged. A first "
    "round that used the worst net's spread missed H20 (CLK+ 6.09 mm against 6.03 in 1 of 3 control runs, while the "
    "worst net stayed at 6.01). hard_v1.kicad_dru keeps the old file. Positive control with the patched rules: c4 "
    "passes on all 35 boards, and in all 3 DRC runs on each of the 18 fromTo boards. The judge keeps its 3-run rule.",
    "The positive rows of the other 32 boards were judged with v1 (one DRC, exact placement test). v2 and v3 "
    "change nothing there: none had a c4 hit, and all had exactly equal placement and pads.",
    "Placement (v3): the Freerouting boards move parts and pads by up to 45 nm. The SES import rounds "
    "coordinates, and with exact equality fp_compare reports them as changed (H21: 16 footprint and 334 pad "
    "tuples). The judge now pairs equal parts and pads and accepts shifts up to 1 um. The exact flags "
    "(placement_same, pads_same) stay in judge.json.",
    "The human board is itself incomplete in KiCad on H10 (2 unconnected), H12 (17), H14 (27), H16 (3), H24 (61) "
    "and H37 (2): 112 pairs. c1 = 0 unconnected is still the criterion on those boards; the section above has every "
    "pair. 85 come from the K9 refill (the source file's own fill joins them) and 27 are open in the source design "
    "too (H10 1, H24 24, H37 2). 66 are proven routable (a candidate with no DRC error of its own closes the pair): "
    "H10 2, H12 11, H14 6, H16 1, H24 46. H12's other 6 close too, but only by breaking POE_clearance (0.35 mm "
    "from GND, which the project puts in netclass POE, to every non-POE net), which the human copy itself breaks "
    "511 times. 27 are impossible. H37's 2: J11 pad 1 lies in keepouts that forbid tracks on all its layers. H14's "
    "19 and H24's 6: same-net copper inside a BGA field (H14 U20, 0.8 mm via pitch; H24 U1, 0.5 mm) ringed by "
    "other-net vias, where the board's hole clearance (0.25 mm) leaves no channel. A track needs 2 x (0.125 + 0.25) + "
    "0.102 = 0.852 mm between two H14 vias that are 0.8 mm apart, and 0.676 between two H24 vias 0.5 mm apart, and "
    "no via fits either. The router's impossibility pass confirms it: even at the board's minimum track and via, "
    "with every blocked radius shrunk by half a grid cell, the island cannot be left on any layer. The source fills "
    "joined these islands only by breaking the same hole clearance (H14 saved fill: 60 hole_clearance errors, H24: "
    "34). The other 13 are not proven: H14 2 (VCCAUX), H16 2 (GND islands 0.48 mm from the main GND, where the "
    "impossibility pass is inconclusive), H24 9 (no path in the window, or BGA via-in-pad items; one USB_D+ route "
    "closes but breaks diff_pair_uncoupled). H14's file repeats one track uuid on 12 tracks of 4 nets, so KiCad's "
    "report names a +1V0 track in 4 +3V3 pairs; the analysis resolves such items by the other item's net.",
]


def cmd_report(a):
    out = a.args[0] if a.args else os.path.join(ROOT, "results", "JUDGE_HARD.md")
    pos = sorted(first_rows(os.path.join(RUNS, "pos", "pos.jsonl")), key=lambda r: r["slug"])
    neg = first_rows(os.path.join(RUNS, "neg", "neg.jsonl"))
    fr = first_rows(os.path.join(RUNS, "fr", "fr.jsonl"))
    L = []
    w = L.append
    w("# Hard-tier judge: controls and Freerouting rows")
    w("")
    w("**" + HARD_TIER_HEADER + "**")  # 1115g (coordinator 11-15): so nobody reads this judge as fab_floor v7
    w("")
    w("Generated %s by `tools\\judge_hard_runs.py report`. Judge: `tools\\judge_hard.py <routed.kicad_pcb> <slug> <outdir> "
      "[--time-s T]` (venv python) -> `<outdir>\\judge.json`; KiCad side `tools\\judge_hard_k.py`. Runs: "
      "`C:\\Users\\notin\\pcb-route-data\\runs\\judge_hard\\{pos,neg,fr}\\`." % time.strftime("%Y-%m-%d %H:%M"))
    w("")
    w("## What the judge does")
    w("")
    for s in (
        "Rules: the routed board is copied to `<outdir>\\judge.kicad_pcb` with the human's `ref_refill.kicad_pro` and "
        "`constraints\\hard.kicad_dru` as its `.kicad_dru`, and its zones are refilled there (`harness\\kboard.py` refill, "
        "the refill that made `ref_refill`). The human side is `ref_refill.kicad_pcb` with the same two files, judged "
        "once and cached (`runs\\judge_hard\\human_cache\\<slug>\\`).",
        "DRC: `harness\\evaluate.py` run_drc (kicad-cli 9.0.8, `--severity-all --all-track-errors`); "
        "routing-attributable = an error item list holding a track/arc/via uuid (route_by_type). Stats: "
        "`harness\\kboard.py` stats (what evaluate.board_stats runs) and `tools\\fp_compare.py` snap, in one KiCad "
        "load per side.",
        "c1: KiCad unconnected = 0.",
        "c2: per error type, max(0, route(ours) - route(human)) = 0, the four c4 types excluded. A type is capped when "
        "kicad-cli's limit is reached on either side (>= 199 items; clearance >= 499): it is reported as "
        "`capped, not comparable` and never passes. c2 = `fail` when some type has a definite excess (uncapped, or "
        "ours capped with more routing items already listed than the human's), else `not comparable` when any "
        "error type is capped, else `pass`. The non-routing excess is reported (`other`), not judged.",
        "c3: vias <= human and WL <= human, both trimmed like-for-like (D7: `router\\py\\pcbr_io.wl_metrics`, the "
        "in-pad trim of ARCH 4.5 pass 6, on the human `board.pcbr` pads, applied to both sides); raw KiCad WL is "
        "reported as c3_raw.",
        "c4: zero `length_out_of_range`, `skew_out_of_range`, `diff_pair_gap_out_of_range`, "
        "`diff_pair_uncoupled_length_too_long` (any severity) under `hard.kicad_dru`; offending rules and nets in "
        "`judge.json` c4_detail (`constraints\\hardrules.py` parse_violations). When a hit is on a rule with "
        "A.fromTo(), the DRC runs 3 times: hits in every run fail c4, hits that come and go give c4 = `unstable` "
        "(not a pass); see Findings.",
        "c5: time_s <= 3600 (`--time-s`; no time = not passed).",
        "all5 = c1, c2 = pass, c3, c4, c5, and placement and pads unchanged (fp_compare: footprint id, layer, "
        "position, orientation; pad number, net, position, size, layers; equal sets with each position within "
        "1 um). min track width >= min(human, board minimum) is recorded as width_ok (as in `tools\\audit_m1.py`)."):
        w("- " + s)
    w("")
    # positive control
    w("## Positive control: human `ref_refill` judged against itself (%d boards)" % len(pos))
    w("")
    okb = [r for r in pos if r.get("pos_ok")]
    w("Required: c2 = pass, c4 = pass, zero excess. Passed on %d of %d boards; c4 = pass and zero routing excess "
      "on %d of %d." % (len(okb), len(pos), sum(1 for r in pos if r.get("c4") and not r.get("excess") and "error" not in r),
                        len(pos)))
    w("")
    w("| board | c1 (unconnected = human's own) | c2 | routing excess | other excess | capped types | c4 | vias | WL trim mm (ingest) | placement, pads | judge s |")
    w("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in pos:
        if "error" in r:
            w("| %s | error: %s |  |  |  |  |  |  |  |  |  |" % (r["slug"], r["error"][:120]))
            continue
        ing = r.get("human_wl_trim_ingest_mm")
        w("| %s | %s (%d) | %s | %s | %s | %s | %s (%d) | %d / %d | %.2f / %.2f (%s) | %s, %s | %.0f |" % (
            r["slug"], yn(r["c1"]), r["unconnected"], r["c2"], fmt_d(r["excess"]), fmt_d(r["other_excess"]),
            capped_txt(r), yn(r["c4"]), r["c4_count"], r["vias"], r["human_vias"], r["wl_trim_mm"],
            r["human_wl_trim_mm"], "%.2f" % ing if ing is not None else "-",
            "same" if r.get("placement_ok", r["placement_same"]) else "DIFF",
            "same" if r.get("pads_ok", r["pads_same"]) else "DIFF", r["judge_s"]))
    w("")
    bad = [r for r in pos if not r.get("pos_ok")]
    if bad:
        w("Boards where the control did not give c2 = c4 = pass with zero excess:")
        w("")
        for r in bad:
            if "error" in r:
                w("- %s: judge error %s" % (r["slug"], r["error"][:300]))
                continue
            why = []
            if r["capped"]:
                why.append("kicad-cli caps %s (%s)" % (", ".join(r["capped"]), "; ".join(
                    "%s: %s" % (t, r["capped_status"][t]) for t in r["capped"])))
            if r["excess"]:
                why.append("routing excess %s" % fmt_d(r["excess"]))
            if not r["c4"]:
                why.append("c4 hits %s" % r["c4_rules"])
            w("- %s: %s." % (r["slug"], "; ".join(why)))
        w("")
        if all(r.get("capped") and not r.get("excess") and r.get("c4") is True for r in bad if "error" not in r):
            w("Each of these boards fails only because kicad-cli caps a type, on the human board itself. Every "
              "uncapped type has zero excess, and c4 passes. c2 on these boards can be decided only from uncapped "
              "counts (ARCH R8: B's checker), never from kicad-cli.")
            w("")
    # negative control
    w("## Negative control: one detour + one deleted track (%d boards)" % len(neg))
    w("")
    w("Copy of `ref_refill`: `constraints\\neg_edit.py detour` lengthens one member of a reconstructed group by tol + 2 mm "
      "(victim chosen as in `constraints\\neg_test.py`), then `neg_edit.py remove` deletes the longest segment of a 2-pad "
      "net with no vias outside every constraint group. Required: c4 and c1 fail, with the group's own HT rule among the c4 hits.")
    w("")
    w("| board | group (rule) | detour | deleted | c1 (unconn., human) | c4 hits by rule | c2 | expected rule fired | control |")
    w("|---|---|---|---|---|---|---|---|---|")
    for r in neg:
        if "error" in r:
            w("| %s | error: %s |  |  |  |  |  |  |  |" % (r["slug"], r["error"][:150]))
            continue
        w("| %s | %s (%s) | %s | %s | %s (%d, %d) | %s | %s | %s | %s |" % (
            r["slug"], r["group"], r["rule"], r["edit_detour"], r["edit_remove"], yn(r["c1"]), r["unconnected"],
            r["human_unconnected"], "; ".join("%s: %s" % (k, fmt_d(v)) for k, v in r["c4_rules"].items()),
            r["c2"] + ((" (" + fmt_d(r["excess"]) + ")") if r["excess"] else ""), "yes" if r["rule_fired"] else "NO",
            "pass" if r.get("neg_ok") else "FAIL"))
    w("")
    # Freerouting
    w("## Freerouting hard rows")
    w("")
    w("Rows: `baseline\\fr_hard_rows.jsonl` (current queue, DSN zones dropped) and the archived "
      "`baseline\\fr_hard_rows_dsnzones_keep.jsonl` (DSN zones kept). Time = the row's time_s.")
    w("")
    w("| rows | board | routed | c1 (unconn.; human) | c2 (routing excess; capped) | c3 vias | c3 WL trim mm | WL raw mm | c4 (hits by type) | c5 (s) | placement, pads (max shift) | all5 |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in sorted(fr, key=lambda x: (x.get("rows") or "", x["slug"])):
        if r.get("no_routed_board"):
            w("| %s | %s | none (%s, %.0f s) |  |  |  |  |  |  |  |  | FAIL |" % (r["rows"], r["id"], r.get("fr_error"),
                                                                             r.get("fr_time_s") or 0))
            continue
        if "error" in r:
            w("| %s | %s | judge error %s |  |  |  |  |  |  |  |  |  |" % (r["rows"], r["id"], r["error"][:150]))
            continue
        w("| %s | %s | yes | %s (%d; %d) | %s (%s; %s) | %s %d / %d | %.1f / %.1f | %.1f / %.1f | %s (%s) | %s (%.0f) | %s, %s (%.0f nm) | %s |" % (
            r["rows"], r["id"], yn(r["c1"]), r["unconnected"], r["human_unconnected"], r["c2"], fmt_d(r["excess"]),
            capped_txt(r) if r["capped"] else "none", yn(r["vias"] <= r["human_vias"]), r["vias"], r["human_vias"],
            r["wl_trim_mm"], r["human_wl_trim_mm"], r["wl_mm"], r["human_wl_mm"], yn(r["c4"]), fmt_d(r["c4_by_type"]),
            yn(r["c5"]), r["time_s"] or 0, "same" if r.get("placement_ok") else "DIFF",
            "same" if r.get("pads_ok") else "DIFF", max(r.get("fp_max_shift_nm") or 0, r.get("pad_max_shift_nm") or 0),
            "pass" if r["all5"] else "FAIL"))
    w("")
    for r in sorted(fr, key=lambda x: (x.get("rows") or "", x["slug"])):
        if r.get("no_routed_board") or "error" in r:
            continue
        w("%s (%s) c4 hits by rule: %s." % (r["id"], r["rows"], "; ".join(
            "%s: %s" % (k, fmt_d(v)) for k, v in sorted(r["c4_rules"].items()))))
        w("")
    # c2 on capped types
    cap = sorted(first_rows(os.path.join(RUNS, "capc2", "capc2.jsonl")), key=lambda r: r["slug"])
    if cap:
        w("## c2 on capped types: counted by `pcbr check` on both sides (%d boards)" % len(cap))
        w("")
        w("Where kicad-cli caps an error type on either side, the judge (v4) counts that type with B's checker "
          "(`router\\rs\\target\\release\\pcbr.exe check <board_cal.pcbr> <routes> --report`) on both sides. Human side: "
          "`human_cal.routes` from the ingest (`runs\\pcbr_ht\\boards\\H<slug>\\`). Routed side: the judged copy is "
          "ingested the same way (`router\\py\\ingest.py one <judge.kicad_pcb> <dir> --id H<slug> --dru hard.kicad_dru`, "
          "KiCad python), which writes its own `board_cal.pcbr` and `human_cal.routes`. KiCad type -> pcbr rel: %s. "
          "Such types are reported as `pcbr-counted (rel: ours X, human Y)`; c2 = fail when any type has excess, "
          "`not comparable` when a capped type has no pcbr rel, else pass. Control: human vs human (positive rows) "
          "must give zero excess; one mutated copy per board (`tools\\judge_hard_mut_k.py`: one via of net A whose "
          "hole sits 0.02 mm from the hole of the nearest via of another net B, with B's drill and a 0.02 mm ring) "
          "must show excess on a pcbr-counted type." % ", ".join("%s -> %s" % kv for kv in sorted(J.K2P.items())))
        w("")
        posd = {r["slug"]: r for r in pos}
        w("| board | capped types | human vs human: pcbr counts (ours / human) | excess | mutation | mutated: pcbr counts (ours / human) | mutated excess | c2 mutated | control |")
        w("|---|---|---|---|---|---|---|---|---|")
        for r in cap:
            if "error" in r:
                w("| %s | error: %s |  |  |  |  |  |  |  |" % (r["slug"], r["error"][:200]))
                continue
            hp = posd.get(r["slug"], {})
            pc = lambda d: "; ".join("%s (%s) %d / %d" % (t, v["relation"], v["ours"], v["human"])  # noqa: E731
                                     for t, v in sorted((d or {}).items()) if v) or "-"
            w("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                r["slug"], ", ".join(r.get("capped") or []) or "-", pc(hp.get("pcbr_counted")),
                fmt_d(hp.get("excess") or {}), r.get("mutation", "").replace("mutation: ", "")[:160],
                pc(r.get("pcbr_counted")), fmt_d(r.get("excess") or {}), r.get("c2"),
                "pass" if r.get("capc2_ok") else "FAIL"))
        w("")
    # human unconnected items
    ucp = os.path.join(RUNS, "unconnected")
    if os.path.isdir(ucp):
        rows = []
        for s in sorted(os.listdir(ucp)):
            aj = os.path.join(ucp, s, "analysis.json")
            if s.endswith(("_route", "_route_relaxed")) or not os.path.exists(aj):
                continue
            d = json.load(open(aj, encoding="utf-8"))
            # merge per pair: straight candidate, routed candidate (board rules), routed with net-class clearances
            # only (relaxed). yes (any) > no (any) > at the human's practice (any) > not proven
            others = []
            for suf, tag in (("_route", "grid route"), ("_route_relaxed", "grid route at net-class clearances")):
                rj = os.path.join(ucp, s + suf, "analysis.json")
                if os.path.exists(rj):
                    others.append((tag, json.load(open(rj, encoding="utf-8"))))
            for r in d["rows"]:
                res = [("straight", r)] + [(tag, next((q for q in o["rows"] if q["i"] == r["i"]), None))
                                            for tag, o in others]
                res = [(tag, q) for tag, q in res if q]
                for want in ("yes", "no", "at the human's practice"):
                    hit = next(((tag, q) for tag, q in res if q.get("routable") == want), None)
                    if hit:
                        r["routable"], r["why"] = want, "%s: %s" % (hit[0], re.sub(r"^routed: ", "", hit[1].get("why") or ""))
                        break
                else:
                    r["routable"] = "not proven"
                    r["why"] = "; ".join("%s: %s" % (tag, re.sub(r"^(routed|router): ", "", q.get("why") or ""))
                                         for tag, q in res)
            if others:
                d["nets"] = others[0][1].get("nets") or {}
                d["drc_unconnected_after_routes"] = others[0][1].get("drc_unconnected_after_candidates")
                if len(others) > 1:
                    d["drc_unconnected_after_relaxed"] = others[1][1].get("drc_unconnected_after_candidates")
            import human_unconnected as HU  # noqa: E402  (the keepout rule, also applied by new runs)
            for r in d["rows"]:
                kb = HU.keepout_block(r)
                if kb and r.get("routable") != "yes":
                    r["routable"], r["why"] = "no", "; ".join(kb)
            rows.append((s, d))
        if rows:
            w("## The human boards' own unconnected items")
            w("")
            w("c1 stays strict (0 unconnected); the human count is reported beside it. `tools\\human_unconnected.py` "
              "takes each unconnected pair of the judged human copy (refilled, `hard.kicad_dru`) and (i) checks it "
              "against KiCad's DRC of the same board with the fill as saved in the source file "
              "(`hardtier_k9\\<slug>\\drc.json`): open there too = in the source design, closed there = the K9 refill "
              "(`kboard.refill`) of the K5-K8 fill; (ii) records net ties, pads outside the board outline, via spans "
              "and keepouts; (iii) tries two candidate connections, each on its own copy, refilled, then KiCad DRC: "
              "a straight track between the two items (or a through via when they share no layer), and a routed one "
              "(`--route`, `tools\\gridroute_k.py`: a 25 um grid search over every copper layer with through vias, "
              "keeping the clearance, hole clearance, edge clearance, keepouts and other nets' mask openings, between "
              "the two items' clusters, with the net-class clearances and the board's custom clearance rules), and the "
              "same search with net-class clearances only (`--relaxed`). A pair is routable (proven) when a "
              "candidate has no DRC error of its own and the pair is no longer unconnected; `at the human's practice` = "
              "the pair closes and the candidate's only errors are clearance errors under a custom rule that the human "
              "copy itself breaks (the count is listed); `not proven` = no candidate did either (the reasons are "
              "listed); `no` = a net tie, an item outside the outline, an item inside "
              "keepouts that forbid tracks on all its layers, or an enclosed cluster: after a failed search the "
              "router repeats it with the board's minimum track width and smallest legal via, every blocked radius "
              "shrunk by half a cell diagonal and corner cutting allowed, so no legal path is lost to the grid; a "
              "cluster that search cannot leave is enclosed. The cluster column checks the model: clusters - 1 = "
              "KiCad's unconnected count for that net. Some files repeat a uuid on several items (H14: one track "
              "uuid on 12 tracks of 4 nets); KiCad's report then names whichever item its lookup finds, so the "
              "analysis keeps the items with that uuid and the other item's net.")
            w("")
            w("| board | human unconnected | in the source fill | from the K9 refill | routable (proven) | at the human's practice | not proven | impossible | clusters - 1 = KiCad (per net) | unconnected left after the routed candidates (board rules / net-class clearances) |")
            w("|---|---|---|---|---|---|---|---|---|---|")
            for s, d in rows:
                rr = d["rows"]
                cnt = lambda k, v: sum(1 for r in rr if r.get(k) == v)  # noqa: E731
                cc = ", ".join("%s %s" % (n, "yes" if v.get("cluster_check") else "%d vs %d" % (v["clusters"] - 1, v["kicad_unconnected"]))
                               for n, v in (d.get("nets") or {}).items()) or "-"
                w("| %s | %d | %d | %d | %d | %d | %d | %d | %s | %s / %s |" % (
                    s, len(rr), sum(1 for r in rr if r.get("in_saved_fill")), sum(1 for r in rr if not r.get("in_saved_fill")),
                    cnt("routable", "yes"), cnt("routable", "at the human's practice"),
                    cnt("routable", "not proven") + cnt("routable", "not tested"),
                    cnt("routable", "no"), cc, d.get("drc_unconnected_after_routes", "-"),
                    d.get("drc_unconnected_after_relaxed", "-")))
            w("")
            for s, d in rows:
                w("%s:" % s)
                w("")
                groups = {}
                for r in d["rows"]:
                    its = r.get("items") or []
                    name = " - ".join(i.get("name", "?") for i in its) if its else r.get("error", "?")
                    nets = sorted(set(i.get("net", "") for i in its))
                    why_ = re.sub(r"\(\d+ expansions\)", "", r.get("why") or "")
                    why_ = re.sub(r"[-\d.]+ ?(mm|um|s)\b", "#", why_)
                    why_ = re.sub(r"\d+(\.\d+)?", "#", why_).replace("  ", " ").strip()
                    key = (r.get("routable"), r.get("cause"), why_)
                    groups.setdefault(key, []).append("%s [%s]" % (name, ",".join(nets)))
                for (rt, cause, why), names in sorted(groups.items(), key=lambda kv: (str(kv[0][0]), -len(kv[1]))):
                    shown = "; ".join(names[:8]) + ("; ... (%d more)" % (len(names) - 8) if len(names) > 8 else "")
                    w("- %d x routable %s; cause: %s; %s. %s" % (len(names), rt, cause, why, shown))
                w("")
    w("## Findings")
    w("")
    for s in FINDINGS:
        w("- " + s)
    w("")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    print("wrote", out, len(L), "lines")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("pos", "neg", "fr", "capc2", "report"))
    ap.add_argument("args", nargs="*")
    ap.add_argument("--only")
    ap.add_argument("--redo", action="store_true")
    a = ap.parse_args()
    print(HARD_TIER_HEADER, flush=True)
    {"pos": cmd_pos, "neg": cmd_neg, "fr": cmd_fr, "capc2": cmd_capc2, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main()
