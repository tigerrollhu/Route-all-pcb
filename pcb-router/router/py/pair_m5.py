"""Standalone diff-pair test of pair.rs (M5 prep, ARCH §3.2 / A12 / A15). Owner: B.

MODULE TEST (design\\unified\\MERGED.md §5, audit R18 / class M): with human.routes as `pcbr pair`'s second argument,
array balls start from the human's escape copper, which is kept. Its numbers are a module test that starts from human
escape copper: each row and each summary carries `module_test` ("human_escapes" when the pair, or any pair of the
board, keeps such copper, else "none"), and they are quoted only with that label and in the three arms of
results\\AUDIT_LEAK.md §7. The leak-free module number is arm (c), no human escape copper.

  venv python pair_m5.py <Hxx> <out_dir> [--exe pcbr] [--skip-route] [--no-judge] [--no-hgeo] [--time-limit S]
  venv python pair_m5.py --table <out_root> H37,H38,...      (per-board table from the m5_pairs.json files)
  venv python pair_m5.py --rescore <out_root> [H37,H38,...] [--human-ref] [--exe pcbr]   (a judged set under the
        current clean definition, from its stored files and `pcbr pairopen`: <Hxx>\\m5_rescore.json and the table)
  venv python pair_m5.py --set <out_root> --boards H37,H38,... [--jobs N] [--variant NAME:K=V,K=V ...]
                         [--exe pcbr] [--no-judge] [--no-hgeo] [--time-limit S]
        (every variant x board as its own process, N at a time; <out_root>/<variant>/<Hxx>/, then SET.json + SET.md;
         a variant's K=V pairs are environment variables of its pcbr runs, e.g. base:PCBR_PAIR_GAP=human)

Steps: `pcbr pair` on the board's board.pcbr with its human.routes (only the diff pairs are routed, every other net
is absent, array balls start from the human's escapes, which are kept: pairs that carry them are counted apart,
`hesc`). The A15 fallback geometry is G1 (rules only). With PCBR_HUMAN_REF=1 (measurement only) it is the human's
own widths and gaps: the board's PAIRGEO records (FORMAT item 29), or for a board without them a PAIRW side file
(`human_widths`: per net and layer the length-weighted most common width of the human copper, from human.routes =
the reference board's copper) with gaps pcbr measures itself. The human's via counts in the table are counted here
from human.routes -> pcbr_io.routes_to_apply_json -> signoff.py --kicad-apply-nofill onto
bare.kicad_pcb -> tools\\judge_hard.py (no refill, no pcbr c2) under D's KiCad lock -> the full DRC report's
pair-rule hits (diff_pair_gap_out_of_range, diff_pair_uncoupled_length_too_long, skew_out_of_range) per pair,
against pcbr's own verdict per pair (length::diff_pair with the pair's window). One KiCad process at a time.
A pair is clean when KiCad reports no pair-rule hit and both nets are connected (coordinator 11-14): no KiCad
unconnected item, and pcbr's `open` = 0 (open pad groups under KiCad's connectivity rules; KiCad's own list is
capped at 499 items, which a pair-only board's unrouted nets fill). The pair rules alone are `kicad_clean_rules`,
and pcbr's verdict is compared with those.
--no-judge stops after `pcbr pair` (pcbr's verdict only; no KiCad, no board files).
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
for p in (HERE, os.path.join(ROOT, "tools"), os.path.join(ROOT, "harness"), os.path.join(ROOT, "constraints")):
    if p not in sys.path:
        sys.path.insert(0, p)

import plat  # noqa: E402
import pcbr_io  # noqa: E402

PCBR_HT = plat.data("runs", "pcbr_ht", "boards")
DEF_EXE = os.path.join(ROOT, "router", "rs", "target", "release", "pcbr" + plat.EXE)
PAIR_TYPES = ("diff_pair_gap_out_of_range", "diff_pair_uncoupled_length_too_long", "skew_out_of_range")
KEYS_INT = ("unc", "unc_max", "skew", "skew_max", "gap_bad", "vias", "human_vias", "bumps", "fallbacks", "astar", "pops",
            "vtry", "vok", "capped", "acc", "hesc", "open")


def human_ref(env=None):
    """PCBR_HUMAN_REF=1: the measurement mode in which routing may read human-derived data (A15 PAIRW widths)."""
    return (env or os.environ).get("PCBR_HUMAN_REF") == "1"


def human_via_counts(wd):
    """The judge's own count of the human's vias per net (from human.routes; measurement only, never a router input)."""
    c = {}
    with open(os.path.join(wd, "human.routes"), encoding="utf-8") as f:
        for ln in f:
            if ln.startswith("V "):
                net = int(ln.split()[1])
                c[net] = c.get(net, 0) + 1
    return c


def board_dir(h):
    for d in sorted(os.listdir(PCBR_HT)):
        if d.startswith(h + "_"):
            return os.path.join(PCBR_HT, d)
    raise SystemExit("no board %s under %s" % (h, PCBR_HT))


def human_widths(wd, out_path):
    """A15: PAIRW <net> <layer> <width> for every diff-pair net and layer the human routes it on: the width with the
    most track length there (ties: the narrower). pcbr raises it to the board's DRC minimum."""
    nets = set()
    with open(os.path.join(wd, "board.pcbr"), encoding="utf-8") as f:
        for ln in f:
            if ln.startswith("DIFFPAIR "):
                t = ln.split()
                nets.update((int(t[2]), int(t[3])))
    acc = {}
    with open(os.path.join(wd, "human.routes"), encoding="utf-8") as f:
        for ln in f:
            if not ln.startswith("T "):
                continue
            t = ln.split()
            net, layer, w = int(t[1]), int(t[2]), int(t[4])
            if net not in nets:
                continue
            x1, y1, x2, y2 = (int(v) for v in t[6:10])
            d = acc.setdefault((net, layer), {})
            d[w] = d.get(w, 0.0) + ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    lines = []
    for (net, layer), d in sorted(acc.items()):
        w = max(d.items(), key=lambda kv: (kv[1], -kv[0]))[0]
        lines.append("PAIRW %d %d %d" % (net, layer, w))
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("# human widths of the diff-pair nets (pair_m5.human_widths, ARCH A15)\n" + "\n".join(lines) + "\n")
    return len(lines)


def parse_report(path, board):
    rows = []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            t = ln.split()
            if not t or t[0] != "PAIR":
                continue
            kv = dict(x.split("=", 1) for x in t[5:] if "=" in x)
            p, n = int(t[1]), int(t[2])
            num = lambda k: None if kv.get(k, "-") == "-" else int(kv[k])  # noqa: E731
            r = {"p": p, "n": n, "pname": board["nets"][p]["name"], "nname": board["nets"][n]["name"],
                 "routed": kv.get("routed") == "1", "status": kv.get("status"), "seconds": float(kv.get("seconds", 0)),
                 "cfail": None if kv.get("cfail", "-") == "-" else kv["cfail"], "hgeo": kv.get("hgeo") == "1",
                 "hw1": kv.get("hw1") == "1"}
            for k in KEYS_INT:
                r[k] = num(k)
            r["astar"] = r["astar"] or 0
            # MERGED.md §5: a pair that starts from (and keeps) the human's escape copper is a module test
            r["module_test"] = "human_escapes" if r.get("hesc") else "none"
            r["kind"] = None if not r["routed"] else ("astar" if r["astar"] else ("uncoupled" if r["fallbacks"] else "coupled"))
            rows.append(r)
    return rows


def cfail_class(c):
    """Coarse reason the coupled search failed: port, pops, path (window searched out), realise / emit, setup."""
    if not c:
        return None
    c = c.split(":", 1)[1] if c.startswith("seg") else c
    xl = "-xl" if "-xl" in c else ""
    if c.startswith("no-port"):
        return "port"
    if "pops" in c:
        return "pops" + xl
    if "no-path" in c:
        return "path" + xl
    if c in ("realise", "emit", "no-side") or "realise" in c:
        return "realise"
    return "setup:" + c.split(":")[0]


def summarise(h, rows, times):
    # pairs with nothing to route (one pad per net, no human copper; pcbr status "nothing") are listed, not counted
    nothing = [r["pname"] for r in rows if r["status"] == "nothing"]
    rows = [r for r in rows if r["status"] != "nothing"]
    routed = [r for r in rows if r["routed"]]
    s = {
        "board": h, "pairs": len(rows), "nothing_to_route": nothing, "routed": len(routed),
        # MERGED.md §5: the board's numbers are a module test when any pair starts from human escape copper
        "module_test": "human_escapes" if any(r.get("hesc") for r in rows) else "none",
        "clean_ours": sum(1 for r in rows if r["status"] == "clean"),
        "kind": {k: sum(1 for r in routed if r["kind"] == k) for k in ("coupled", "uncoupled", "astar")},
        "clean_by_kind": {k: sum(1 for r in routed if r["kind"] == k and r["status"] == "clean") for k in ("coupled", "uncoupled", "astar")},
        "hgeo_pairs": sum(1 for r in rows if r["hgeo"]),
        # pairs carrying kept human escape copper at array balls (a module test there, not a routing claim)
        "hesc_pairs": sum(1 for r in rows if r.get("hesc")),
        "hw1_pairs": sum(1 for r in rows if r.get("hw1")),
        "acc_pairs": sum(1 for r in rows if r.get("acc")),
        "unc_sum_mm": round(sum(r["unc"] for r in routed) * 1e-6, 2),
        "unc_budget_sum_mm": round(sum(r["unc_max"] or 0 for r in routed) * 1e-6, 2),
        "unc_max_ratio": round(max([r["unc"] / r["unc_max"] for r in routed if r["unc_max"]] or [0]), 3),
        "vias_ours": sum(r["vias"] for r in routed), "vias_human": sum(r["human_vias"] for r in routed),
        "fallback_pairs": sum(1 for r in routed if r["fallbacks"]),
        "astar_pairs": sum(1 for r in routed if r["astar"]),
        "fail_status": {}, "cfail_routed": {}, "cfail_failed": {},
        "times_s": times,
    }
    for r in rows:
        c = cfail_class(r["cfail"])
        if r["routed"] and r["kind"] != "coupled" and c:
            s["cfail_routed"][c] = s["cfail_routed"].get(c, 0) + 1
        if not r["routed"]:
            k = r["status"].split(":")[0] if not r["status"].startswith("seg") else r["status"].split(":", 1)[1].split(":")[0]
            s["fail_status"][k] = s["fail_status"].get(k, 0) + 1
            if c:
                s["cfail_failed"][c] = s["cfail_failed"].get(c, 0) + 1
    return s


def human_copper_nets(routes_p):
    """Kept human escape copper (flag F) in a `pcbr pair` routes file: items per net."""
    s = {}
    with open(routes_p, encoding="utf-8") as f:
        for ln in f:
            t = ln.split()
            if t and ((t[0] == "T" and len(t) > 5 and "F" in t[5]) or (t[0] == "V" and len(t) > 7 and "F" in t[7])):
                s[int(t[1])] = s.get(int(t[1]), 0) + 1
    return s


def unconnected_by_net(report, names):
    """KiCad's unconnected items per net, for the given net names (an item names its net as "[<name>]")."""
    with open(report, encoding="utf-8") as f:
        rep = json.load(f)
    keys = {nm: "[" + nm + "]" for nm in set(names)}
    c = {}
    for it in rep.get("unconnected_items", []):
        for x in it.get("items", []):
            d = x.get("description", "")
            for nm, k in keys.items():
                if k in d:
                    c[nm] = c.get(nm, 0) + 1
    return c


def pair_open(exe, board_pcbr, routes_p):
    """`pcbr pairopen`: per P net, the open pad groups of P plus N in a routes file (KiCad's connectivity rules)."""
    p = subprocess.run([exe, "pairopen", board_pcbr, routes_p], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("pcbr pairopen failed rc=%s: %s" % (p.returncode, p.stderr[-800:]))
    out = {}
    for ln in p.stdout.splitlines():
        t = ln.split()
        if t and t[0] == "OPEN":
            out[int(t[1])] = int(t[3]) + int(t[4])
    return out


def score_kicad(rows, ours, unconn, fnets, hgeo_human, human=None):
    """Per pair, the verdicts (coordinator 11-14). Clean: routed, no KiCad pair-rule hit, and both nets connected:
    no KiCad unconnected item on either net and `open` = 0. KiCad's unconnected list is capped at 499 items, which a
    pair-only board's unrouted nets fill, so `open` (pcbr's count of open pad groups under KiCad's connectivity rules,
    PAIR field or `pcbr pairopen`) carries the check; a row without it counts as connected. `kicad_clean_rules`: the
    pair rules alone, the verdict pcbr's own is compared with (`agree`). Human-copper-free (`hfree`): no kept escape
    copper on either net, and no human geometry (`hgeo` where it was the human's: PCBR_HUMAN_REF=1, or a set from
    before 426c2ec). `human`: the human board's pair-rule hits (None keeps the rows' own `human_hits`)."""
    for r in rows:
        hh = ours.get(r["pname"], []) + ours.get(r["nname"], [])
        r["kicad_hits"] = sorted(set(x["type"] for x in hh))
        r["kicad_unc"] = next((x["nums"] for x in hh if x["type"] == "diff_pair_uncoupled_length_too_long"), None)
        r["kicad_unconnected"] = unconn.get(r["pname"], 0) + unconn.get(r["nname"], 0)
        r["kicad_clean_rules"] = r["routed"] and not hh
        r["kicad_clean"] = r["kicad_clean_rules"] and not r["kicad_unconnected"] and not r.get("open")
        if human is not None:
            r["human_hits"] = sorted(set(x["type"] for x in human.get(r["pname"], []) + human.get(r["nname"], [])))
        r["ours_clean"] = r["status"] == "clean"
        r["agree"] = (r["ours_clean"] == r["kicad_clean_rules"]) if r["routed"] else None
        r["hfree"] = r["p"] not in fnets and r["n"] not in fnets and not (hgeo_human and r["hgeo"])


def kicad_summary(rows):
    rows_c = [r for r in rows if r["status"] != "nothing"]
    routed = [r for r in rows_c if r["routed"]]
    return {
        "clean_kicad": sum(1 for r in rows_c if r["kicad_clean"]),
        "clean_kicad_rules": sum(1 for r in rows_c if r["kicad_clean_rules"]),
        "unconnected_pairs": sum(1 for r in routed if r["kicad_unconnected"] or r.get("open")),
        "unconnected_clean_rules": [r["pname"] for r in rows_c if r["kicad_clean_rules"] and (r["kicad_unconnected"] or r.get("open"))],
        "kicad_unconnected_pairs": sum(1 for r in routed if r["kicad_unconnected"]),
        "open_pairs": sum(1 for r in routed if r.get("open")),
        "agree": sum(1 for r in routed if r["agree"]), "disagree": [r["pname"] for r in routed if r["agree"] is False],
        "kicad_hits_by_type": {t: sum(1 for r in rows_c if t in r["kicad_hits"]) for t in PAIR_TYPES},
        "human_dirty_pairs": sum(1 for r in rows_c if r["human_hits"]),
        "astar_clean_kicad": sum(1 for r in routed if r["astar"] and r["kicad_clean"]),
        "hesc_clean_kicad": sum(1 for r in rows_c if r.get("hesc") and r["kicad_clean"]),
        "hfree_pairs": sum(1 for r in rows_c if r["hfree"]),
        "hfree_clean_kicad": sum(1 for r in rows_c if r["hfree"] and r["kicad_clean"]),
        "hfree_clean_kicad_rules": sum(1 for r in rows_c if r["hfree"] and r["kicad_clean_rules"]),
    }


def rescore(root, boards=None, human_ref_set=False, exe=DEF_EXE):
    """Re-score a judged set from its stored files (no routing, no KiCad): <root>/<Hxx>/m5_pairs.json, pair.routes and
    judge\\drc\\drc.json, with `pcbr pairopen` (exe) on the board's board.pcbr for rows without `open`. Writes
    <root>/<Hxx>/m5_rescore.json (rows and summary under the current definitions) and returns the per-board
    summaries. The set's own m5_pairs.json is left as it is."""
    out = {}
    for h in sorted(boards or os.listdir(root)):
        d = os.path.join(root, h)
        mp, rp, dj = (os.path.join(d, x) for x in ("m5_pairs.json", "pair.routes", os.path.join("judge", "drc", "drc.json")))
        if not all(os.path.exists(x) for x in (mp, rp, dj)):
            continue
        with open(mp, encoding="utf-8") as f:
            old = json.load(f)
        rows = old["pairs"]
        # before 426c2ec (no hesc field) hgeo was A15's human geometry
        hgeo_human = human_ref_set or any("hesc" not in r or r["hesc"] is None for r in rows)
        # the pair-rule hits are those the set stored (kicad_hits per row); the human's stay as stored
        ours = {}
        for r in rows:
            for t in r.get("kicad_hits", []):
                ours.setdefault(r["pname"], []).append({"type": t, "nums": r.get("kicad_unc") if t == "diff_pair_uncoupled_length_too_long" else None})
        unconn = unconnected_by_net(dj, [x for r in rows for x in (r["pname"], r["nname"])])
        fn = human_copper_nets(rp)
        if any(r.get("open") is None for r in rows):
            op = pair_open(exe, os.path.join(board_dir(h), "board.pcbr"), rp)
            for r in rows:
                if r.get("open") is None:
                    r["open"] = op.get(r["p"])
        for r in rows:
            if r.get("hesc") is None:
                # sets from before 426c2ec: the kept escape items of both nets, counted from pair.routes
                r["hesc"] = fn.get(r["p"], 0) + fn.get(r["n"], 0)
        score_kicad(rows, ours, unconn, fn, hgeo_human)
        s = dict(old["summary"])
        s.update(kicad_summary(rows))
        s["hesc_pairs"] = sum(1 for r in rows if r["status"] != "nothing" and r.get("hesc"))
        s["module_test"] = "human_escapes" if s["hesc_pairs"] else "none"
        for r in rows:
            r["module_test"] = "human_escapes" if r.get("hesc") else "none"
        s["rescored"] = ("kicad_clean = KiCad pair rules, and both nets connected: no KiCad unconnected item and open = 0 "
                         "(pcbr pairopen, KiCad's connectivity rules; KiCad's own list is capped at 499) (coordinator 11-14)")
        with open(os.path.join(d, "m5_rescore.json"), "w", encoding="utf-8") as f:
            json.dump({"summary": s, "pairs": rows}, f, indent=1)
        out[h] = s
    return out


def run_board(h, out, exe=DEF_EXE, skip_route=False, time_limit=900, log=print, wd=None, judge=True, hgeo=True):
    t0 = time.time()
    # set variants switch the human widths off by environment (PCBR_M5_HGEO=0 = net-class geometry only, v2)
    hgeo = hgeo and os.environ.get("PCBR_M5_HGEO", "1") != "0"
    wd = wd or board_dir(h)
    os.makedirs(out, exist_ok=True)
    routes_p = os.path.join(out, "pair.routes")
    rep_p = os.path.join(out, "pair_report.txt")
    t_route = None
    if not skip_route:
        cmd = [exe, "pair", os.path.join(wd, "board.pcbr"), os.path.join(wd, "human.routes"), routes_p]
        env = dict(os.environ)
        with open(os.path.join(wd, "board.pcbr"), encoding="utf-8") as f:
            has_geo = any(ln.startswith("PAIRGEO ") for ln in f)
        if not hgeo:
            env["PCBR_PAIR_HGEO"] = "0"
        elif not has_geo and human_ref(env):
            # measurement mode only: a board without PAIRGEO records (FORMAT item 29) gets the PAIRW side file
            pw = os.path.join(out, "pair_widths.txt")
            human_widths(wd, pw)
            cmd.append(pw)
        tr = time.time()
        p = subprocess.run(cmd + ["--report", rep_p, "--time-limit", str(time_limit)], capture_output=True, text=True, env=env)
        t_route = round(time.time() - tr, 1)
        if p.returncode not in (0, 1) or not os.path.exists(rep_p):
            raise RuntimeError("pcbr pair failed rc=%s: %s" % (p.returncode, p.stderr[-800:]))
    board = pcbr_io.read_board(os.path.join(wd, "board.pcbr"))
    rows = parse_report(rep_p, board)
    # the human's vias per pair for the table: counted here (pcbr pair reads no human via count by default)
    hv = human_via_counts(wd)
    for r in rows:
        r["human_vias"] = hv.get(r["p"], 0) + hv.get(r["n"], 0)
    if not judge:
        summ = summarise(h, rows, {"route": t_route, "total": round(time.time() - t0, 1)})
        with open(os.path.join(out, "m5_pairs.json"), "w", encoding="utf-8") as f:
            json.dump({"summary": summ, "pairs": rows, "judged": False}, f, indent=1)
        return summ
    from pipeline import kicad_lock
    from kicad_env import KICAD_PY, kicad_env
    import hardrules
    import judge_hard
    routes = pcbr_io.read_routes(routes_p)
    apply_json = os.path.join(out, "apply.json")
    with open(apply_json, "w", encoding="utf-8") as f:
        json.dump(pcbr_io.routes_to_apply_json(routes, board), f)
    out_pcb = os.path.join(out, "pair.kicad_pcb")
    stats_json = os.path.join(out, "pair_stats.json")
    for x in (out_pcb, stats_json):
        if os.path.exists(x):
            os.remove(x)
    signoff_py = os.path.join(HERE, "signoff.py")
    ta = time.time()
    with kicad_lock():
        pr = subprocess.run([KICAD_PY, signoff_py, "--kicad-apply-nofill", os.path.join(wd, "bare.kicad_pcb"), apply_json,
                             out_pcb, stats_json], capture_output=True, text=True, encoding="utf-8", errors="replace",
                            env=kicad_env(), timeout=1800)
    if pr.returncode != 0 or not os.path.exists(out_pcb):
        raise RuntimeError("apply failed: %s %s" % (pr.stdout[-800:], pr.stderr[-800:]))
    t_apply = round(time.time() - ta, 1)
    jdir = os.path.join(out, "judge")
    tj = time.time()
    with kicad_lock():
        jr = judge_hard.judge(out_pcb, os.path.basename(wd), jdir, time_s=None, refill=False, log=log, pcbr_c2=False, drop_board=True)
    t_judge = round(time.time() - tj, 1)
    # the applied board is only the judge's input (disk rule 11-14: big files are not kept)
    if os.path.exists(out_pcb):
        os.remove(out_pcb)
    # pair-rule hits per net, ours and the human's (both under hard.kicad_dru)
    kd = os.path.join(judge_hard.K9, judge_hard.resolve_slug(os.path.basename(wd)))
    with open(os.path.join(kd, "constraints", "hard.kicad_dru"), encoding="utf-8") as f:
        names = [r["name"] for r in hardrules.parse_dru(f.read())]

    def hits(report):
        with open(report, encoding="utf-8") as f:
            rep = json.load(f)
        by = {}
        for v in hardrules.parse_violations(rep, names):
            if v["type"] in PAIR_TYPES:
                for nm in v["nets"]:
                    by.setdefault(nm, []).append({"type": v["type"], "rule": v["rule"], "nums": v["nums"]})
        return by
    ours = hits(jr["drc"]["ours_report"])
    human = hits(jr["drc"]["human_report"])
    unconn = unconnected_by_net(jr["drc"]["ours_report"], [x for r in rows for x in (r["pname"], r["nname"])])
    score_kicad(rows, ours, unconn, human_copper_nets(routes_p), hgeo_human=human_ref(), human=human)
    summ = summarise(h, rows, {"route": t_route, "apply": t_apply, "judge": t_judge, "total": round(time.time() - t0, 1)})
    summ.update(kicad_summary(rows))
    res = {"summary": summ, "pairs": rows, "judged": True, "judge_c4": jr["c4_detail"]["by_type"]}
    with open(os.path.join(out, "m5_pairs.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    return summ


def table(root, boards, fname="m5_pairs.json"):
    """Per-board table. Clean (KiCad) = no pair-rule hit and no unconnected item on either net (coordinator 11-14);
    "pair rules only" is the earlier definition. Human-copper-free: no kept escape copper, no human geometry."""
    out = ["| board | pairs | nothing to route (not counted) | routed | clean (KiCad) | clean (KiCad, pair rules only) | clean (pcbr) | pcbr = KiCad (pair rules) | coupled / uncoupled / A* (clean) | fallback geometry | with human escapes (clean) | human-copper-free (clean) | U used / budget (mm) | vias ours / human | coupled search failed on fallback pairs | not routed |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    tot = {}
    for h in boards:
        p = os.path.join(root, h, fname)
        if not os.path.exists(p):
            out.append("| %s |" % h + " - |" * 15)
            continue
        with open(p, encoding="utf-8") as f:
            s = json.load(f)["summary"]
        s["nothing_n"] = len(s.get("nothing_to_route", []))
        for k in ("pairs", "nothing_n", "routed", "clean_ours", "clean_kicad", "clean_kicad_rules", "hesc_pairs", "hesc_clean_kicad",
                  "hfree_pairs", "hfree_clean_kicad"):
            tot[k] = tot.get(k, 0) + (s.get(k) or 0)
        fails = ", ".join("%s %d" % kv for kv in sorted(s["fail_status"].items())) or "-"
        cf = ", ".join("%s %d" % kv for kv in sorted(s.get("cfail_routed", {}).items())) or "-"
        k, ck = s.get("kind", {}), s.get("clean_by_kind", {})
        kinds = " / ".join("%d (%d)" % (k.get(x, 0), ck.get(x, 0)) for x in ("coupled", "uncoupled", "astar"))
        agree = "%d/%d" % (s["agree"], s["routed"]) if "agree" in s else "-"
        out.append("| %s | %d | %d | %d | %s | %s | %d | %s | %s | %d | %s (%s) | %s (%s) | %.1f / %.1f | %d / %d | %s | %s |" % (
            h, s["pairs"], s["nothing_n"], s["routed"], s.get("clean_kicad", "-"), s.get("clean_kicad_rules", "-"), s["clean_ours"], agree, kinds,
            s.get("hgeo_pairs", 0), s.get("hesc_pairs", "-"), s.get("hesc_clean_kicad", "-"), s.get("hfree_pairs", "-"), s.get("hfree_clean_kicad", "-"),
            s["unc_sum_mm"], s["unc_budget_sum_mm"], s["vias_ours"], s["vias_human"], cf, fails))
    out.append("| total | %d | %d | %d | %s | %s | %d | | | | %d (%d) | %d (%d) | | | | |" % (
        tot.get("pairs", 0), tot.get("nothing_n", 0), tot.get("routed", 0), tot.get("clean_kicad", "-"), tot.get("clean_kicad_rules", "-"),
        tot.get("clean_ours", 0), tot.get("hesc_pairs", 0), tot.get("hesc_clean_kicad", 0), tot.get("hfree_pairs", 0), tot.get("hfree_clean_kicad", 0)))
    if tot.get("hesc_pairs"):
        out.insert(0, "module_test=human_escapes: a module test that starts from the human's escape copper at array balls "
                      "(%d pairs; design\\unified\\MERGED.md section 5). Quote it only with this label.\n" % tot["hesc_pairs"])
    return "\n".join(out)


def run_set(root, boards, variants, jobs, passthru):
    """Every (variant, board) as its own `pair_m5.py <board> <out>` process, `jobs` at a time."""
    os.makedirs(root, exist_ok=True)
    work = [(v, envs, h) for v, envs in variants for h in boards]
    run, done = [], []
    t0 = time.time()
    while work or run:
        while work and len(run) < jobs:
            v, envs, h = work.pop(0)
            out = os.path.join(root, v, h)
            os.makedirs(out, exist_ok=True)
            env = dict(os.environ, **envs)
            lf = open(os.path.join(out, "m5_out.txt"), "w", encoding="utf-8")
            pr = subprocess.Popen([sys.executable, os.path.abspath(__file__), h, out] + passthru, stdout=lf, stderr=subprocess.STDOUT, env=env)
            run.append((pr, lf, v, h, time.time()))
        time.sleep(2)
        for x in list(run):
            if x[0].poll() is not None:
                x[1].close()
                run.remove(x)
                done.append({"variant": x[2], "board": x[3], "rc": x[0].returncode, "wall_s": round(time.time() - x[4], 1)})
    res = {"boards": boards, "variants": [{"name": v, "env": e} for v, e in variants], "runs": done,
           "wall_s": round(time.time() - t0, 1), "args": passthru}
    md = []
    for v, e in variants:
        md.append("## %s %s\n\n%s\n" % (v, " ".join("%s=%s" % kv for kv in e.items()) or "(defaults)", table(os.path.join(root, v), boards)))
    with open(os.path.join(root, "SET.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    with open(os.path.join(root, "SET.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    return res


def main(argv):
    if len(argv) >= 2 and argv[1] == "--table":
        print(table(argv[2], argv[3].split(",")))
        return 0
    if len(argv) >= 3 and argv[1] == "--rescore":
        # --rescore <set_root> [H37,H38,...] [--human-ref] [--exe pcbr]: current clean definition from the stored files
        bl = argv[3].split(",") if len(argv) >= 4 and not argv[3].startswith("--") else None
        exe = argv[argv.index("--exe") + 1] if "--exe" in argv else DEF_EXE
        res = rescore(argv[2], bl, human_ref_set="--human-ref" in argv, exe=exe)
        print(table(argv[2], sorted(res), fname="m5_rescore.json"))
        for h, s in sorted(res.items()):
            if s["unconnected_clean_rules"]:
                print("%s: clean by the pair rules but with an unconnected item: %s" % (h, ", ".join(s["unconnected_clean_rules"])))
        return 0
    import argparse
    if len(argv) >= 2 and argv[1] == "--set":
        ap = argparse.ArgumentParser()
        ap.add_argument("--set", required=True)
        ap.add_argument("--boards", required=True)
        ap.add_argument("--jobs", type=int, default=7)
        ap.add_argument("--variant", action="append", default=[])
        a, rest = ap.parse_known_args(argv[1:])
        variants = []
        for v in a.variant or ["base:"]:
            name, _, kv = v.partition(":")
            variants.append((name, dict(x.split("=", 1) for x in kv.split(",") if "=" in x)))
        print(json.dumps(run_set(a.set, a.boards.split(","), variants, a.jobs, rest), indent=1))
        return 0
    ap = argparse.ArgumentParser()
    ap.add_argument("board")
    ap.add_argument("out")
    ap.add_argument("--exe", default=DEF_EXE)
    ap.add_argument("--skip-route", action="store_true")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--no-hgeo", action="store_true", help="no PAIRW file: net-class geometry only (v2)")
    ap.add_argument("--time-limit", type=float, default=900)
    ap.add_argument("--board-dir", help="ingest dir to use instead of the pcbr_ht one (same basename), e.g. a local layer-role override")
    a = ap.parse_args(argv[1:])
    s = run_board(a.board, a.out, exe=a.exe, skip_route=a.skip_route, time_limit=a.time_limit, log=lambda *x: None, wd=a.board_dir,
                  judge=not a.no_judge, hgeo=not a.no_hgeo)
    print(json.dumps(s))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
