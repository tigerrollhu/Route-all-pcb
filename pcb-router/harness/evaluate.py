"""Score a routed board against the five criteria (run with the pcb-route venv python).

  python evaluate.py <routed.kicad_pcb> --ref <ref_stats.json> --bare <bare_stats.json>
                     [--refill] [--out row.json] [--time-s T]

Calls kicad-cli DRC (JSON) and kboard.py stats (KiCad python). Prints one JSON row.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from kicad_env import KICAD_CLI, KICAD_PY, kicad_env  # noqa: E402
import kpro  # noqa: E402  (MERGED.md Q1 1.2: the one project-file function)


# JUDGE_MERGED X13 (frozen 11-16): KiCad 9 stops listing a DRC error code at ERROR_LIMIT items, and at
# EXTENDED_ERROR_LIMIT for clearance and unconnected items (pcbnew/drc/drc_engine.cpp RunTests). A type is capped on a
# board when its count summed over every severity key has reached its limit. The one table: every other file imports it.
ERROR_LIMIT = 199
EXTENDED_ERROR_LIMIT = 499
EXTENDED_TYPES = ("clearance", "unconnected_items")


def type_limit(typ):
    return EXTENDED_ERROR_LIMIT if typ in EXTENDED_TYPES else ERROR_LIMIT


def type_totals(by_type):
    """{"severity:type": n} -> {type: n summed over every severity key}."""
    t = {}
    for k, v in (by_type or {}).items():
        typ = k.split(":", 1)[-1]
        t[typ] = t.get(typ, 0) + v
    return t


def is_capped(totals, typ):
    """totals = type_totals(...): the type's count has reached KiCad's limit, so its list is cut short (a lower bound)."""
    return totals.get(typ, 0) >= type_limit(typ)


def capped_types(by_type, unconnected=None):
    """X13.2: the types whose total over every severity key reached the limit, sorted; "unconnected_items" when the
    unconnected list reached 499 (C1's, not C2's)."""
    tot = type_totals(by_type)
    out = sorted(t for t in tot if is_capped(tot, t))
    if unconnected is not None and unconnected >= EXTENDED_ERROR_LIMIT and "unconnected_items" not in out:
        out.append("unconnected_items")
    return out


# CAP-L, the director's F7 reading of X13.3 (RULES_GAPS 11-18 01:28; 'A capped count is a lower bound, never a count'):
# KiCad 9.0.8's multithreaded DRC overshoots a capped type by timing (H24 hole_clearance 244-252). Wherever the judge
# compares DRC per-type counts for equality (the reference values of 1.5 / 1.8 / 5.5, the register's value sets, the
# moved values of 1.9), it compares drc_compare_form of each side: every count of a type capped under X13.2 is CAPPED,
# every count below its limit stays its exact number. The same form as pins/pin_tool.py drc_compare_form (J3, pin1
# bc5523d). C2 (excess_by_type, X1.5) does not use it. tools/valid.py and box/pinseed.py read this definition by ast
# (CAPPED, the table above, type_limit and drc_compare_form, executed alone), so it uses nothing else of this module.
CAPPED = "capped"


def drc_compare_form(judged):
    """A value set (the pin's judged values, the checker's, a register set, a row's reference fields) as it is
    compared for equality. A type whose total over every key of ref_drc_by_type ("severity:type"; numbers only, a value
    that is not a number counts toward nothing) is at or above type_limit is CAPPED in every key of that type, whatever
    the key's value, in ref_drc_by_type and in ref_drc_route_by_type (the route split of a capped type is cut short too);
    ref_unconnected is CAPPED when it is a number at or above the unconnected_items limit (or the lists' own
    unconnected_items total reached it). Every other value, ref_drc_capped_types included, is unchanged; a key that is
    absent stays absent. Nothing capped, or no DRC list and no number of unconnected items: `judged` itself."""
    if not isinstance(judged, dict):
        return judged
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    by, unc = judged.get("ref_drc_by_type"), judged.get("ref_unconnected")
    if not isinstance(by, dict) and not num(unc):
        return judged
    tot = {}
    for k, v in (by or {}).items():
        if num(v):
            t = str(k).split(":", 1)[-1]
            tot[t] = tot.get(t, 0) + v
    capped = {t for t, n in tot.items() if n >= type_limit(t)}
    if num(unc) and unc >= type_limit("unconnected_items"):
        capped.add("unconnected_items")
    if not capped:
        return judged
    out = dict(judged)
    for f in ("ref_drc_by_type", "ref_drc_route_by_type"):
        if isinstance(judged.get(f), dict):
            out[f] = {k: (CAPPED if str(k).split(":", 1)[-1] in capped else v) for k, v in judged[f].items()}
    if "unconnected_items" in capped and num(unc):
        out["ref_unconnected"] = CAPPED
    return out


_DRU_SEVERITY_ERROR = re.compile(r"\(\s*severity\s+error\s*\)", re.I)


def board_rule_severity(pro, dru):
    """AUDIT_MERGED M50 / JUDGE_MERGED X1.5 (first bullet): the rules a board's DRC loads, as far as they set a severity.
    `pro` / `dru`: the .kicad_pro / .kicad_dru beside the board (a path that does not exist: no such file). ->
    {"setup": board.design_settings.rule_severities ({} with no .kicad_pro: KiCad's defaults; None when the file cannot
    be read), "dru_severity_error": a rule of the .kicad_dru carries (severity error) (comment lines skipped),
    "pro_sha256", "dru_sha256" (None: no file)}"""
    out = {"setup": {}, "dru_severity_error": False, "pro_sha256": None, "dru_sha256": None}
    if pro and os.path.isfile(pro):
        with open(pro, "rb") as f:
            b = f.read()
        out["pro_sha256"] = hashlib.sha256(b).hexdigest()
        try:
            sev = (((json.loads(b.decode("utf-8")) or {}).get("board") or {}).get("design_settings") or {}).get(
                "rule_severities") or {}
            out["setup"] = dict(sev) if isinstance(sev, dict) else None
        except (ValueError, UnicodeDecodeError, AttributeError):
            out["setup"] = None
    if dru and os.path.isfile(dru):
        with open(dru, "rb") as f:
            b = f.read()
        out["dru_sha256"] = hashlib.sha256(b).hexdigest()
        text = "\n".join(ln for ln in b.decode("utf-8", "replace").splitlines() if not ln.lstrip().startswith("#"))
        out["dru_severity_error"] = bool(_DRU_SEVERITY_ERROR.search(text))
    return out


def can_be_error(rules, typ):
    """X1.5: the board's own rules can give `typ` severity error: its board-setup severity is error, or a rule of its
    .kicad_dru carries (severity error). Strict (v2 F4): rules not recorded (None), an unreadable setup, or a setup that
    names no severity for the type (KiCad's default applies) can; only a setup of warning / ignore with no such rule
    cannot."""
    if not isinstance(rules, dict) or rules.get("dru_severity_error") or not isinstance(rules.get("setup"), dict):
        return True
    return rules["setup"].get(typ) not in ("warning", "ignore")


def excess_by_type(ours, human):
    """JUDGE_MERGED X1 (frozen 11-16), the one function for C2's DRC part. `ours` / `human`: {"by_type": the DRC
    counts per "severity:type" key, every severity; "route_by_type": the error entries naming a track, arc or via of
    that board, or None when the split is missing}; ours may carry "rule_severity" (board_rule_severity of the rules
    beside our board, the row's drc_rule_severity). For every type listed at severity error on either board:
      excess(t) = max(0, r - R) + max(0, (v - r) - (V - R))   (v, r ours; V, R the human's, error severity)
    X1.4: a missing split on either side leaves C2 not checked (split_missing); the raw totals are never compared in its
    place and a missing split is never read as 0. X1.5, by the cap table above: neither side capped, the formula decides;
    only the human's capped, excess 0 passes, else "capped, not comparable"; only ours capped, an excess above 0 fails
    with at least that excess, else not comparable; both capped, not comparable. Our own checker never decides a type.
    X1.5's second case (AUDIT_MERGED M50): a type capped on our board with no error listed on either board, whose rules
    can give it severity error (can_be_error), is "capped, not comparable"; a capped unconnected_items is C1's.
    -> {"excess_by_type": {type: n > 0}, "excess": sum, "not_comparable": [types], "split_missing": bool,
        "capped": {"ours": [...], "human": [...]}, "c2": the DRC part holds (no excess, nothing not comparable, split
        present)}. The fab types (X1.2) and the router contract are added by bench.evaluate_row, not here."""
    ob, hb = ours.get("by_type") or {}, human.get("by_type") or {}
    orr, hr = ours.get("route_by_type"), human.get("route_by_type")
    split_missing = orr is None or hr is None
    types = sorted({k.split(":", 1)[1] for d in (ob, hb) for k in d if k.startswith("error:")})
    to, th = type_totals(ob), type_totals(hb)
    excess, nc = {}, []
    if not split_missing:
        rules = ours.get("rule_severity")
        for t in sorted(to):
            if t not in types and t != "unconnected_items" and is_capped(to, t) and can_be_error(rules, t):
                nc.append(t)
        for t in types:
            k = "error:" + t
            v, V, r, R = ob.get(k, 0), hb.get(k, 0), orr.get(k, 0), hr.get(k, 0)
            ex = max(0, r - R) + max(0, (v - r) - (V - R))
            co, ch = is_capped(to, t), is_capped(th, t)
            if co and ch:
                nc.append(t)
            elif ch and not co:
                if ex:
                    nc.append(t)
            elif co and not ch:
                if ex:
                    excess[t] = ex
                else:
                    nc.append(t)
            elif ex:
                excess[t] = ex
    return {"excess_by_type": excess, "excess": sum(excess.values()), "not_comparable": sorted(nc),
            "split_missing": split_missing, "capped": {"ours": sorted(t for t in types if is_capped(to, t)),
                                                       "human": sorted(t for t in types if is_capped(th, t))},
            "c2": (not split_missing) and not excess and not nc}

# kicad-cli's documented "violations found" status: KiCad 9.0 include/cli/exit_codes.h, ERR_RC_VIOLATIONS = 5, returned
# by `pcb drc` under --exit-code-violations (run_drc does not pass it, so its runs end 0). An attempt that ends with it
# and a readable report passes (ruling 4, JUDGE_MERGED 2.3).
KICAD_CLI_VIOLATIONS_RC = 5


def _kstep():
    """the router's KiCad step helper, router\\py\\kicad_step.py (crash-retry; ruling 3, JUDGE_MERGED 2.1: the judge's own
    KiCad runs go through the same helper as the sign-off: up to 3 attempts whatever the cause, the checks and the
    10 s wait between them, a record per attempt)"""
    try:
        import kicad_step
    except ImportError:
        sys.path.append(os.path.normpath(os.path.join(HERE, "..", "router", "py")))
        import kicad_step
    return kicad_step


def run_drc(board, refill=True, workdir=None, step="drc"):
    """kicad-cli DRC of `board` -> counts; a KiCad step (`step`: drc, ref_drc, strict_drc, fab_drc; design 1.2), its
    report drc.json, its watch folders the report's and the board's"""
    workdir = workdir or tempfile.mkdtemp(prefix="drc_")
    out = os.path.join(workdir, "drc.json")
    # KiCad 9 kicad-cli has no --refill-zones: DRC uses zone fills as saved (same as the
    # PCBWorld scorer). Routed boards are refilled with pcbnew ZONE_FILLER when saved.
    cmd = [KICAD_CLI, "pcb", "drc", "--format", "json", "--severity-all", "--units", "mm",
           "--all-track-errors", "-o", out, board]
    if os.path.exists(out):
        os.remove(out)
    watch = [workdir] + ([os.path.dirname(os.path.abspath(board))]
                         if os.path.normcase(os.path.dirname(os.path.abspath(board))) != os.path.normcase(os.path.abspath(workdir)) else [])
    _kstep().run(step, cmd, reports=(out,), watch=watch, ok_rcs=(0, KICAD_CLI_VIOLATIONS_RC), env=kicad_env())
    with open(out, encoding="utf-8") as f:
        rep = json.load(f)
    viol = rep.get("violations", [])
    route_ids = route_uuids(board)
    by_type = {}
    route_by_type = {}
    n_err = 0
    n_warn = 0
    n_route_err = 0
    capped = []
    for v in viol:
        sev = v.get("severity", "")
        key = sev + ":" + v.get("type", "?")
        by_type[key] = by_type.get(key, 0) + 1
        if sev == "error":
            n_err += 1
            # routing-attributable: at least one item of the violation is a track/arc/via
            if any(it.get("uuid") in route_ids for it in v.get("items", [])):
                n_route_err += 1
                route_by_type[key] = route_by_type.get(key, 0) + 1
        elif sev == "warning":
            n_warn += 1
    # X13.2: a type is capped when its total over every severity key has reached its limit (the one table above);
    # every severity key of a capped type is listed
    tot = type_totals(by_type)
    capped = sorted(k for k in by_type if is_capped(tot, k.split(":", 1)[-1]))
    unc = rep.get("unconnected_items", [])
    if len(unc) >= EXTENDED_ERROR_LIMIT:
        capped.append("unconnected_items")
    # M50 / X1.5: the rules KiCad loaded with this board (<stem>.kicad_pro / .kicad_dru beside it), as far as they set a
    # severity; excess_by_type reads them for a type capped on our board with no error listed
    stem = os.path.splitext(board)[0]
    rules = board_rule_severity(stem + ".kicad_pro", stem + ".kicad_dru")
    return {
        "rule_severity": rules,
        "drc_errors": n_err,
        "drc_warnings": n_warn,
        "drc_route_errors": n_route_err,
        "route_by_type": route_by_type,
        "capped_types": capped,
        "unconnected": len(unc),
        "by_type": by_type,
        "report": out,
    }


def route_uuids(board):
    """UUIDs of every track segment, arc and via in a saved KiCad 8/9 board file."""
    ids = set()
    inside = False
    depth_tag = None
    try:
        with open(board, encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.lstrip("\t ")
                if not inside:
                    if s.startswith("(segment") or s.startswith("(arc") or s.startswith("(via"):
                        # only top-level board items (one tab of indent)
                        if line.startswith("\t(") and not line.startswith("\t\t"):
                            inside = True
                            if "(uuid" in s:  # single-line form
                                ids.add(s.split('(uuid "', 1)[1].split('"', 1)[0])
                                inside = s.rstrip().endswith(")") is False
                elif s.startswith("(uuid"):
                    ids.add(s.split('"', 2)[1])
                    inside = False
                elif line.startswith("\t)"):
                    inside = False
    except OSError:
        pass
    return ids


def board_stats(board, workdir=None, step="stats"):
    """kboard.py stats in KiCad's python; a KiCad step (`step`: stats, ref_stats), its report stats.json"""
    workdir = workdir or tempfile.mkdtemp(prefix="st_")
    out = os.path.join(workdir, "stats.json")
    if os.path.exists(out):
        os.remove(out)
    _kstep().run(step, [KICAD_PY, os.path.join(HERE, "kboard.py"), "stats", board, out], reports=(out,),
                 watch=(workdir,), env=kicad_env())
    with open(out, encoding="utf-8") as f:
        return json.load(f)


def score(routed, ref, bare, refill=True, time_s=None, workdir=None):
    workdir = workdir or tempfile.mkdtemp(prefix="ev_")
    drc = run_drc(routed, refill=refill, workdir=workdir)
    st = board_stats(routed, workdir=workdir)
    total = max(1, bare["unconnected"])
    completion = 1.0 - drc["unconnected"] / total
    row = {
        "board": routed,
        "completion": round(completion, 4),
        "unconnected": drc["unconnected"],
        "connections": bare["unconnected"],
        "drc_errors": drc["drc_errors"],
        "drc_warnings": drc["drc_warnings"],
        "drc_by_type": drc["by_type"],
        "drc_route_errors": drc["drc_route_errors"],
        "drc_route_by_type": drc["route_by_type"],
        "drc_capped_types": drc["capped_types"],
        "drc_rule_severity": drc.get("rule_severity"),   # M50 / X1.5: the rules beside our board at its DRC
        "vias": st["vias"],
        "vias_ref": ref["vias"],
        "wl_mm": round(st["wirelength_mm"], 1),
        "wl_ref_mm": round(ref["wirelength_mm"], 1),
        "min_width_mm": st["min_track_width_mm"],
        "min_width_ref_mm": ref["min_track_width_mm"],
        "time_s": time_s,
    }
    row["c1_complete"] = drc["unconnected"] == 0
    # JUDGE_MERGED X1.8 / X2: the raw error count and the raw-length comparison are reported numbers, never C2 or C3
    # (C2 = excess_by_type over the human plus the fab types; C3 = the pinned trimmed length, bench.evaluate_row)
    row["drc_zero"] = drc["drc_errors"] == 0
    row["c3_raw"] = (st["vias"] <= ref["vias"]) and (st["wirelength_mm"] <= ref["wirelength_mm"] * 1.0 + 1e-6)
    row["c5_time"] = (time_s is not None) and (time_s <= 3600)
    return row


# ------------------------------------------------------------------------------------------------
# judge extras (PCBWorld, coordinator 11-14, after the independent re-judge runs\review679\REVIEW.md):
# strict-severity C2, footprint / pad integrity. Called by router\py\bench.py augment (every PW row) and
# `bench.py rejudge` (judge-only rerun of a run's out.kicad_pcb files). The main C2 is unchanged.

JUDGE_X_VERSION = 1
# the five checks the PCBWorld .kicad_pro sets to "ignore" (so C2 never sees them); strict = "error"
STRICT_TYPES = ("hole_clearance", "copper_edge_clearance", "annular_width", "drill_out_of_range",
                "solder_mask_bridge")
TOOLS = os.path.normpath(os.path.join(HERE, "..", "tools"))
INGEST = os.path.normpath(os.path.join(HERE, "..", "router", "py", "ingest.py"))


def strict_project(src_pro, dst_pro, types=STRICT_TYPES):
    """The function's file of the board's .kicad_pro (MERGED.md Q1 1.2-1.3, harness\\kpro.py: drc_exclusions emptied,
    else a byte copy) with this path's stated edit: `types` at severity "error". Returns their severities before.
    Used by the strict C2 copies and by fab_floor v7's clearance DRC (tools\\fab_floor.py designer_project)."""
    pro = {}
    if src_pro and os.path.exists(src_pro):
        with open(src_pro, "rb") as f:
            txt, _ = kpro.project_text(f.read())
        pro = json.loads(txt.decode("utf-8-sig"))
    sev = pro.setdefault("board", {}).setdefault("design_settings", {}).setdefault("rule_severities", {})
    before = {t: sev.get(t) for t in types}
    for t in types:
        sev[t] = "error"
    with open(dst_pro, "w", encoding="utf-8") as f:
        json.dump(pro, f, indent=2)
    return before


def strict_drc(board, pro_src, dru_src, workdir, stem):
    """kicad-cli DRC (run_drc) of a copy <workdir>\\<stem>\\<stem>.kicad_pcb under the strict project
    (and the board's .kicad_dru if any). The copy is left for the caller (pcbr counting) to remove."""
    d = os.path.join(workdir, stem)
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, stem + ".kicad_pcb")
    shutil.copyfile(board, dst)
    before = strict_project(pro_src, os.path.join(d, stem + ".kicad_pro"))
    if dru_src and os.path.exists(dru_src):
        shutil.copyfile(dru_src, os.path.join(d, stem + ".kicad_dru"))
    r = run_drc(dst, workdir=d, step="strict_drc")
    r["board_copy"] = dst
    r["severities_before"] = before
    return r


def pcbr_side_counts(board_copy, pcbr, workdir):
    """B's checker on one side, as on the hard tier (tools\\judge_hard.py ingest_routes + pcbr_check_counts):
    S0 pass 1 on the strict copy, judge side (router\\py\\ingest.py ref: the pre-guard `one`; `one` is router S0
    since the leak guard and refuses a board with copper) -> board.pcbr (its RULE sev_* lines come from the
    strict .kicad_pro next to it) + human.routes (the board's copper); `pcbr check` -> violations per relation."""
    sys.path.insert(0, TOOLS)
    import judge_hard as J
    J.PCBR = pcbr
    os.makedirs(workdir, exist_ok=True)
    bp, hr = os.path.join(workdir, "board.pcbr"), os.path.join(workdir, "human.routes")
    # the KiCad step side_ref (design 1.2): its reports board.pcbr and human.routes; the passing attempt's stdout /
    # stderr go to the two files afterwards (design 1.3), a failed attempt's to its evidence folder
    out_, err_ = _kstep().run("side_ref", [KICAD_PY, INGEST, "ref", os.path.abspath(board_copy), os.path.abspath(workdir),
                                           "--id", "strict"], reports=(bp, hr), watch=(workdir,), timeout=3600,
                              env=kicad_env())
    for name, text in (("ingest.stdout.txt", out_), ("ingest.stderr.txt", err_)):
        with open(os.path.join(workdir, name), "w", encoding="utf-8", errors="replace") as f:
            f.write(text)
    for name in os.listdir(workdir):  # ingest's board copies (bare, ref) are not needed
        if name.endswith((".kicad_pcb", ".kicad_prl", ".kicad_pro", ".kicad_dru")):
            os.remove(os.path.join(workdir, name))
    return J.pcbr_check_counts(bp, hr, os.path.join(workdir, "pcbr_check.txt"))


def strict_c2(ours, human, counts=None):
    """Strict C2 (a judge extra, reported): per error type under the strict severities, the main C2's one function
    (excess_by_type above, JUDGE_MERGED X1.7) with its capped-type rule (X1.5) and the one cap table (X13). Our own
    checker never decides a type (X1.6): when a type is "capped, not comparable", counts() -> (ours by relation, human
    by relation) is called and its `pcbr check` counts are printed beside it in the detail ("pcbr"), never turning it
    into a pass. Returns (verdict "pass" | "fail" | "not comparable" | "not checked", detail)."""
    res = excess_by_type(ours, human)
    to, th = type_totals(ours["by_type"]), type_totals(human["by_type"])
    types = sorted({k.split(":", 1)[1] for d in (ours, human) for k in d["by_type"] if k.startswith("error:")})
    rows = {}
    for t in types:
        k = "error:" + t
        r = {"ours": ours["by_type"].get(k, 0), "human": human["by_type"].get(k, 0),
             "ours_route": (ours.get("route_by_type") or {}).get(k, 0),
             "human_route": (human.get("route_by_type") or {}).get(k, 0),
             "ours_capped": is_capped(to, t), "human_capped": is_capped(th, t)}
        r["status"] = ("capped, not comparable" if t in res["not_comparable"] else
                       "excess" if t in res["excess_by_type"] else "ok")
        rows[t] = r
    c2d = {"by_type": rows, "excess_by_type": res["excess_by_type"], "excess": res["excess"],
           "capped_types": sorted(set(res["capped"]["ours"]) | set(res["capped"]["human"])),
           "not_comparable": res["not_comparable"], "split_missing": res["split_missing"]}
    if res["split_missing"]:
        return "not checked", c2d
    if res["not_comparable"] and counts is not None:
        try:
            o_by, h_by = counts()
            c2d["pcbr"] = {"ours": o_by, "human": h_by, "note": "printed only (JUDGE_MERGED X1.6), never a pass"}
        except Exception as e:  # noqa: BLE001  (no counts: nothing printed beside the type)
            c2d["pcbr_error"] = repr(e)[:400]
    if res["excess"]:
        return "fail", c2d
    return ("not comparable" if res["not_comparable"] else "pass"), c2d


def placement(boards, out_json):
    """harness\\kboard.py place (one KiCad python load per board, one process)."""
    if os.path.exists(out_json):
        os.remove(out_json)
    _kstep().run("place", [KICAD_PY, os.path.join(HERE, "kboard.py"), "place", out_json] + list(boards),
                 reports=(out_json,), watch=(os.path.dirname(os.path.abspath(out_json)),), timeout=1800, env=kicad_env())
    with open(out_json, encoding="utf-8") as f:
        return json.load(f)


def integrity(h, o):
    """Footprints and pads of the routed board against the human board, matched by reference (the human
    files can hold duplicate footprint uuids; a reference held by several footprints is compared as a
    multiset). Exact equality of every field (fp_compare / reviewer fields), equal zone, rule-area and
    Edge.Cuts counts, and min track width >= min(human, board minimum) (judge_hard snap_compare width_ok)."""
    import collections

    def fkey(f):
        return (f["fpid"], f["layer"], f["x"], f["y"], f["rot"], f["flip"])

    def pkey(ref, p):
        return json.dumps([ref] + p)

    def by_ref(s):
        g = collections.defaultdict(list)
        for f in s["fps"]:
            g[f["ref"]].append(f)
        return g

    gh, go = by_ref(h), by_ref(o)
    fp_changed, pad_changed, examples = 0, 0, []
    for ref in sorted(set(gh) | set(go)):
        a, b = gh.get(ref, []), go.get(ref, [])
        ca, cb = collections.Counter(fkey(f) for f in a), collections.Counter(fkey(f) for f in b)
        nf = max(sum((ca - cb).values()), sum((cb - ca).values()))
        pa = collections.Counter(pkey(ref, p) for f in a for p in f["pads"])
        pb = collections.Counter(pkey(ref, p) for f in b for p in f["pads"])
        np_ = max(sum((pa - pb).values()), sum((pb - pa).values()))
        fp_changed += nf
        pad_changed += np_
        if (nf or np_) and len(examples) < 5:
            ex = {"ref": ref, "human": [list(k) for k in ca - cb][:2], "ours": [list(k) for k in cb - ca][:2]}
            if np_:
                ex["pads_human"] = [json.loads(k)[1:] for k in (pa - pb)][:2]
                ex["pads_ours"] = [json.loads(k)[1:] for k in (pb - pa)][:2]
            examples.append(ex)
    om, hm, bm = o["min_track_nm"], h["min_track_nm"], o["board_min_track_nm"]
    width_ok = (om >= min(hm or 0, bm or 0)) if om else True
    res = {"fps": [len(h["fps"]), len(o["fps"])], "pads": [sum(len(f["pads"]) for f in h["fps"]),
                                                          sum(len(f["pads"]) for f in o["fps"])],
           "fp_changed": fp_changed, "pad_changed": pad_changed,
           "zones": [h["zones"], o["zones"]], "rule_areas": [h["rule_areas"], o["rule_areas"]],
           "edge_items": [h["edge_items"], o["edge_items"]],
           "dup_refs_human": sum(1 for v in gh.values() if len(v) > 1),
           "dup_uuids_human": len(h["fps"]) - len(set(f["uuid"] for f in h["fps"])),
           "min_track_nm": om, "human_min_track_nm": hm, "board_min_track_nm": bm, "width_ok": width_ok}
    res["placement_ok"] = (fp_changed == 0 and pad_changed == 0 and res["fps"][0] == res["fps"][1]
                           and res["pads"][0] == res["pads"][1])
    res["ok"] = bool(res["placement_ok"] and width_ok and h["zones"] == o["zones"]
                     and h["rule_areas"] == o["rule_areas"] and h["edge_items"] == o["edge_items"])
    if examples:
        res["examples"] = examples
    return res


def judge_extras(routed, orig, workdir, pcbr=None, project=None):
    """New PW row fields: strict C2 (both boards: copies with the board's .kicad_pro, STRICT_TYPES at
    "error"), integrity, the name of the D7 field. `routed` = the signed-off out.kicad_pcb, `orig` = the
    human board; `project` = the .kicad_pro / .kicad_dru stem to use (default: the human board's, which
    signoff copies next to out.kicad_pcb). Board copies are deleted; the DRC JSONs stay in `workdir`."""
    import time
    t0 = time.time()
    os.makedirs(workdir, exist_ok=True)
    stem = project or os.path.splitext(orig)[0]
    pro, dru = stem + ".kicad_pro", stem + ".kicad_dru"
    out = {"judge_x_version": JUDGE_X_VERSION, "c3_wl_ref_field": "wl_ref_trim_mm"}
    for p in (routed, orig):
        if not os.path.exists(p):
            out.update({"c2_strict_verdict": "error", "c2_strict": None, "integrity_ok": None,
                        "judge_x_error": "missing board %s" % p})
            return out
    copies = []
    try:
        do = strict_drc(routed, pro, dru, workdir, "ours")
        copies.append(do["board_copy"])
        dh = strict_drc(orig, pro, dru, workdir, "human")
        copies.append(dh["board_copy"])

        def counts():
            if not pcbr or not os.path.exists(pcbr):
                raise RuntimeError("no pcbr binary for the capped types: %r" % (pcbr,))
            return (pcbr_side_counts(do["board_copy"], pcbr, os.path.join(workdir, "pcbr_ours"))["by_rel"],
                    pcbr_side_counts(dh["board_copy"], pcbr, os.path.join(workdir, "pcbr_human"))["by_rel"])

        verdict, c2d = strict_c2(do, dh, counts)
        c2d["types"] = list(STRICT_TYPES)
        c2d["severities_before"] = do["severities_before"]
        c2d["unconnected"] = [dh["unconnected"], do["unconnected"]]
        c2d["by_type"] = {k: v for k, v in c2d["by_type"].items() if v["ours"] or v["human"]}
        out["c2_strict_verdict"] = verdict
        out["c2_strict"] = {"pass": True, "fail": False}.get(verdict)
        out["excess_strict_by_type"] = dict(c2d["excess_by_type"])
        out["c2_strict_detail"] = c2d
    except Exception as e:  # noqa: BLE001
        out["c2_strict_verdict"] = "error"
        out["c2_strict"] = None
        out["c2_strict_error"] = repr(e)[:600]
    finally:
        for c in copies:
            if os.path.exists(c):
                os.remove(c)
    try:
        h, o = placement([orig, routed], os.path.join(workdir, "place.json"))
        os.remove(os.path.join(workdir, "place.json"))
        out["integrity"] = integrity(h, o)
        out["integrity_ok"] = out["integrity"]["ok"]
    except Exception as e:  # noqa: BLE001
        out["integrity_ok"] = None
        out["integrity_error"] = repr(e)[:600]
    out["judge_x_s"] = round(time.time() - t0, 2)
    return out


# ----------------------------------------------------------------------------------------------
# Criterion 2's fab-floor checks (user ruling 11-14 as amended 11-14 evening, "designer values stand"; MERGED.md
# 2.15 / P9): absolute checks on our board, tools\fab_floor.py, whose docstring is the rule text (BGA fan-out region,
# the designer-value gate, the bounds). Types fab_floor_width, fab_floor_clearance, impedance_neck,
# pair_neck_mismatch; they enter C2 as their own types (bench.py evaluate_row). ours_min_track_nm /
# human_min_track_nm / finer_than_human are outputs only. A judge report without the fab_rule block (S0 older
# than the amendment) makes the tool fail (rc 3), so C2 fails as fab_floor_check_error, never a silent pass.

FAB_FLOOR_TOOL = os.path.join(TOOLS, "fab_floor.py")
FAB_FLOOR_STEP_FAILED_RC = 76   # fab_floor.py's STEP_FAILED_RC: its inner DRC (fab_drc) failed after its last attempt
FAB_TYPES = ("fab_floor_width", "fab_floor_clearance", "impedance_neck", "pair_neck_mismatch")
# pair_gap_neck / human_pair_gap_neck (coordinator 11-15): output columns next to finer_than_human, never a C2 type.
# via_below_class (coordinator 11-15): not a C2 type (a class's via size is a placement default, not a KiCad DRC
# rule); on our board it is a router-contract check that fails the row on its own (bench.py evaluate_row,
# router_contract_violations); human_via_below_class is a disclosure column. via_in_pad (coordinator 11-15, 1115f):
# the same, for our vias in surface pads (KiCad 9's DRC does not flag them); PCBR_VIP rows report via_in_pad_pofv
# as a column; human_via_in_pad is a disclosure column. 1115g (fab_floor v7): only type (ii) pads count; vias in
# exposed / thermal pads of their own net are the column via_in_pad_exposed (tools\vip_kind.py).


def fab_floor_check(routed, judge_report, workdir, human=None, project=None, drc=True, timeout=3600,
                    router_report=None, vip_decl=None, step="fab_floor"):
    """tools\\fab_floor.py on the routed board. `step`: the KiCad step's name, "fab_floor", or "fab_floor.build2" for
    the run with the second build's report on an unstable board (AUDIT_MERGED M48; final JUDGE_MERGED 1.5, 2.4: two
    steps, each with its own 3 starts). `judge_report` = the judge side's ingest_report.json (its BGA
    regions, impedance-net list and class widths, all from the board files); `router_report` = the router's S0
    ingest_report.json (its via_in_pad block: PCBR_VIP rows, the board file's via-in-pad declarations; read only);
    `vip_decl` = the pin's declaration file (judge dir via_in_pad_decl.json): under a pin the declared exemptions
    come from it (AUDIT_MERGED M44 D);
    `human` = the human board (for human_min_track_nm); `project` = stem of the .kicad_pro the clearance DRC copy
    uses. -> the tool's JSON."""
    os.makedirs(workdir, exist_ok=True)
    out = os.path.join(workdir, "fab_floor.json")
    if os.path.exists(out):
        os.remove(out)
    cmd = [KICAD_PY, FAB_FLOOR_TOOL, os.path.abspath(routed), out, "--report", os.path.abspath(judge_report),
           "--workdir", os.path.abspath(workdir)]
    if router_report:
        cmd += ["--router-report", os.path.abspath(router_report)]
    if vip_decl:
        cmd += ["--vip-decl", os.path.abspath(vip_decl)]
    if human:
        cmd += ["--human", os.path.abspath(human)]
    if project:
        cmd += ["--project", project]
    if not drc:
        cmd.append("--no-drc")
    # the KiCad step fab_floor (design 1.2, 1.8), an inner=True step: its program runs the KiCad step fab_drc itself.
    # Every run of fab_drc, in every attempt of fab_floor, comes back through <out>.kicad_records.jsonl and joins the
    # records after fab_floor's own (JUDGE_MERGED 2.2 / 2.5), and fab_drc starts at most 3 times in all (2.4: 3 starts
    # per step per row). fab_floor is never run again after its own "not checked" (3) or after fab_drc failed for the
    # last time (FAB_FLOOR_STEP_FAILED_RC); then the inner record (<out>.kicad_fail.json, which the helper never moves)
    # is raised, its failure record over every fab_drc run of the row, so the row names fab_drc with the cause of its
    # first failed attempt (ruling 2). The passing attempt's stderr goes to the file afterwards.
    ks = _kstep()
    try:
        _, err_ = ks.run(step, cmd, reports=(out,), watch=(workdir,), timeout=timeout,
                         no_rerun=(3, FAB_FLOOR_STEP_FAILED_RC), env=kicad_env(), inner=True)
    except ks.KicadStepError as e:
        inner = out + ".kicad_fail.json"
        if e.record["tries"] and e.record["tries"][-1].get("rc") == FAB_FLOOR_STEP_FAILED_RC and os.path.exists(inner):
            with open(inner, encoding="utf-8") as f:
                rec = json.load(f)
            ex = ks.KicadStepError("%s (inner step: %s)" % (e, rec.get("step")), rec, "kicad-cli")
            ex.fail = ks.fail_records([r for r in e.inner if r.get("step") == rec.get("step")] or [rec], "kicad-cli")
            ex.inner = e.inner
            raise ex from e
        raise
    with open(os.path.join(workdir, "fab_floor.stderr.txt"), "w", encoding="utf-8", errors="replace") as fe:
        fe.write(err_)
    with open(out, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("routed")
    ap.add_argument("--ref", required=True)
    ap.add_argument("--bare", required=True)
    ap.add_argument("--no-refill", action="store_true")
    ap.add_argument("--time-s", type=float)
    ap.add_argument("--out")
    a = ap.parse_args()
    with open(a.ref, encoding="utf-8") as f:
        ref = json.load(f)
    with open(a.bare, encoding="utf-8") as f:
        bare = json.load(f)
    row = score(a.routed, ref, bare, refill=not a.no_refill, time_s=a.time_s)
    s = json.dumps(row, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(s)
    print(s)


if __name__ == "__main__":
    main()
