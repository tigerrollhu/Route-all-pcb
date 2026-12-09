"""Hard-tier judge: score a routed hard board on the five criteria (run with the pcb-route venv python).

  python judge_hard.py <routed.kicad_pcb> <slug> <outdir> [--time-s T] [--no-refill] [--drop-board]
                       [--k9 DIR] [--pcbr-root DIR] [--cache DIR]

slug = the board's folder under boards\\hardtier_k9 (e.g. 22_orangecrab-r0-2-1; "H22_..." is accepted).
Writes <outdir>\\judge.json.

Both sides are judged under the same rules: the human reference ref_refill.kicad_pcb with its own
ref_refill.kicad_pro, and the judge rules constraints\\hard.kicad_dru as the board's .kicad_dru
(hardtier\\CONSTRAINTS.md lines 5-7). The routed board is copied to <outdir>\\judge.kicad_pcb with that
.kicad_pro and .kicad_dru next to it and its zones are refilled there (harness\\kboard.py refill, the
same refill that produced ref_refill), unless --no-refill. KiCad DRC = harness\\evaluate.py run_drc
(kicad-cli, JSON, --severity-all --all-track-errors; route_by_type = error items with a track/arc/via
uuid among them). Stats = harness\\kboard.py stats (what evaluate.board_stats runs); placement/pads =
tools\\fp_compare.py snap; both in one KiCad python load per side (tools\\judge_hard_k.py). The human
side is computed once per reference and cached (--cache).

Criteria (JUDGE_MERGED.md X1.7 / X2.5, 11-16: these are the hard-tier judge's own c2 and c3, not the definitions of
C2 and C3; C1, C2, C3 and C5 of every v2 gate come from bench.evaluate_row; a table that prints this c2 labels it
"routing part only, hard-tier rules"; the c3 length here is the python in-pad estimate, reported, never judged):
  c1  KiCad unconnected == 0.
  c2  per error type, routing-attributable excess max(0, route(ours) - route(human)) == 0 for every type,
      the four c4 types excluded. A type is capped when kicad-cli's per-type limit is reached on either
      side (count >= 199; clearance >= 499): such a type is "capped, not comparable", never a pass. c2 =
      "fail" if any type has a definite excess (an uncapped excess, or ours capped with more routing
      items already listed than the human has), else "not comparable" if any error type is capped, else
      "pass". The non-routing excess per type is reported, not judged.
      v4: a capped type is then re-decided by B's checker on both sides ("pcbr-counted"): ours = S0 pass 1
      (router\\py\\ingest.py one, --dru hard.kicad_dru) on the judged board -> board_cal.pcbr +
      human_cal.routes, the human = runs\\pcbr_ht board_cal.pcbr + human_cal.routes; `pcbr check` on each,
      excess = max(0, ours - human) for the type's relation (K2P; annular_width / via_diameter / drill ->
      via_size). A capped type without a relation stays "not comparable".
      pcbr c2 v2 (B, 11-14; boards with no capped type are untouched): one relation can hold several KiCad types
      (clearance = clearance + shorting_items + tracks_crossing; via_size = via_diameter + annular_width +
      drill_out_of_range), so the capped types of a relation get max(0, pcbr ours - pcbr human) once, booked on the
      relation's first capped type, kept within what the capped lists prove (ours capped, human not: excess >=
      ours - human listed; human capped, ours not: excess <= ours - listed human); the KiCad delta of the relation's
      uncapped types is reported beside it (its items may count twice). Not covered by the
      checker (no relation): connection_width, starved_thermal (KiCad lists pad + zone only), and the types KiCad
      never lists with a track or via (courtyards, zones_intersect, footprint, padstack, silk, text); a capped one
      is decided only when its KiCad bounds meet, else c2 = "not comparable" (unknown). unconnected_items (capped
      at 499) is c1's. --no-pcbr-c2 turns the counting off.
  c3  vias <= human, and wire length <= human trimmed like-for-like (decision D7: both sides trimmed by
      router\\py\\pcbr_io.wl_metrics, the in-pad trim of ARCH 4.5 pass 6, on the human board.pcbr pads);
      the raw KiCad wire length is reported too (c3_raw).
  c4  zero length_out_of_range, skew_out_of_range, diff_pair_gap_out_of_range,
      diff_pair_uncoupled_length_too_long (any severity) under hard.kicad_dru; offending rules and nets
      are listed (constraints\\hardrules.py parse_violations). KiCad 9.0.8 measures fromTo paths
      differently from run to run, so when a hit is on a rule with A.fromTo() the DRC is run C4_RUNS = 3
      times: hits present in every run are stable (c4 = False), hits that come and go are unstable
      (c4 = "unstable", not a pass); no hit = True. A clean first run is not repeated (--c4-always: 3 runs
      whenever the board has fromTo rules).
  c5  time_s <= 3600 (--time-s; missing time = not passed).
  all5 = c1 and c2 == "pass" and c3 and c4 is True and c5 and placement and pads unchanged (fp_compare
  snap; equal parts and pads, each within PLACE_TOL_NM = 1 um: the SES import moves parts by up to 20 nm);
  min track width >= min(human, board minimum) is recorded (width_ok) as in tools\\audit_m1.py.

fromTo -> 0 (v6 default; v5 --fromto-false; --keep-fromto = the old behaviour): KiCad 9's from-to cache keeps
only paths it finds, so on a judged board where no from-to path of an A.fromTo('F','T') term can exist (all
such nets open, e.g. a power-only run) every evaluation rebuilds the cache and the DRC takes 7-80x longer
(results\\M3\\NOTES.md; H15 power-only 480 s -> 6 s). The KiCad side checks each term on the JUDGED board
(tools\\fromto_paths_k.py: no F pad whose routing cluster, walked over KiCad's connectivity, holds exactly one
T pad; for zone nets the whole net is tried too), and judge.kicad_dru gets `0` for each such term; judge.json
lists the rules as fromto_false (and fromto_check), and runs\\judge_hard\\fromto_false\\judged.jsonl gets one
line per judged board. The human side always keeps the original file. Equivalence test:
tools\\fromto_false_test.py (original vs rewritten DRU, violations by type + item uuids, unconnected per net).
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
sys.path.insert(0, os.path.join(ROOT, "harness"))
sys.path.insert(0, os.path.join(ROOT, "constraints"))
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
import evaluate  # noqa: E402
import hardrules  # noqa: E402
import pcbr_io  # noqa: E402
from kicad_env import KICAD_PY, kicad_env  # noqa: E402
import kpro  # noqa: E402  (MERGED.md Q1 1.2-1.3: copies of ref_refill.kicad_pro go through the one function)

JUDGE_VERSION = 6       # 2: c4 hits on fromTo rules re-checked over C4_RUNS DRC runs (stable / unstable)
#                         3: placement / pads compared within PLACE_TOL_NM after pairing (exact flags kept)
#                         4: capped KiCad types counted by B's `pcbr check` on both sides (c2 "pcbr-counted")
#                         5: --fromto-false (switch, default off = v4): A.fromTo() terms with no possible
#                            from-to path on the judged board become 0 in judge.kicad_dru (D's request 11-14)
#                         6: that rewrite is the default (coordinator 11-14, after the equivalence test on
#                            H13/H15/H18/H20/H21/H22 ours); --keep-fromto (fromto_false=False) = the old file
HUMAN_CACHE_VERSION = 1  # human side unchanged by v2
PCBR = os.path.join(ROOT, "router", "rs", "target", "release", "pcbr.exe")
INGEST = os.path.join(ROOT, "router", "py", "ingest.py")
# KiCad error type -> pcbr check relation (the same pairing as results\INGEST_HT.md). One relation can hold several
# KiCad types; on the human boards' uncapped types pcbr clearance = KiCad clearance + shorting_items (+ tracks_crossing)
# and pcbr via_size = via_diameter + annular_width + drill_out_of_range on vias.
K2P = {"clearance": "clearance", "shorting_items": "clearance", "tracks_crossing": "clearance",
       "hole_clearance": "hole_clearance", "hole_to_hole": "hole_to_hole",
       "copper_edge_clearance": "copper_edge_clearance", "solder_mask_bridge": "solder_mask_bridge",
       "track_width": "track_width", "via_diameter": "via_size", "annular_width": "via_size",
       "drill_out_of_range": "via_size", "items_not_allowed": "keepout"}
PCBR_C2_VERSION = 2  # B 11-14 (recorded in c2_detail of capped boards only). 1 (judge v4): excess = pcbr ours - human
#                      per capped type. 2: per relation (booked once on its first capped type), kept within what the
#                      capped KiCad lists prove (kicad_bounds); KiCad-decided types need no relation. The KiCad delta of
#                      the relation's uncapped types is reported, not subtracted: KiCad counts some item pairs once per
#                      layer (a via on a via: shorting_items on every layer, H12 control) where pcbr counts one
#                      violation, so a subtraction hides the capped type's own excess; those items may count twice.
C4_RUNS = 3
DATA = r"C:\Users\notin\pcb-route-data"
K9 = os.path.join(DATA, "boards", "hardtier_k9")
PCBR_ROOT = os.path.join(DATA, "runs", "pcbr_ht", "boards")
CACHE = os.path.join(DATA, "runs", "judge_hard", "human_cache")
SIDE = os.path.join(ROOT, "tools", "judge_hard_k.py")
C4_TYPES = tuple(hardrules.CONSTRAINT_TYPES)
CAP_DEFAULT = evaluate.ERROR_LIMIT  # JUDGE_MERGED X13: the one cap table lives in harness\evaluate.py
CAP_BY_TYPE = {"clearance": evaluate.EXTENDED_ERROR_LIMIT}  # kicad-cli 9 stops a type at 199 items, clearance at 499
TIME_LIMIT = 3600.0
PLACE_TOL_NM = 1000  # placement / pads unchanged: same parts and pads, each within 1 um (SES import rounds by nm)
# Crash retry (JUDGE_MERGED 2.1, 2.6; option (b) of check finding 丙-10): the hard-tier judge's KiCad steps and their
# `where`. Bookkeeping labels from a v2 §F4 reading, not from 2.6's text (pcb-family RULES_GAPS.md 11-16 17:10, director
# approved 17:10:48); they live only here. side / ref_side: judge_hard_k.py on the judged / human board (run_side);
# side_ref: ingest.py ref on the judged board (ingest_routes; 2.6's side_ref, the same command as
# evaluate.pcbr_side_counts'); drc / ref_drc: kicad-cli DRC of the judged / human board (drc_side); where: every
# record judge() makes; m3: for signoff.power_signoff's own steps (router side, not used in this file).
KICAD_STEP_NAMES = {"side": "side", "ref_side": "ref_side", "side_ref": "side_ref", "drc": "drc", "ref_drc": "ref_drc",
                    "where": "hard", "m3": "M3"}


def _kstep():
    """the router's KiCad step helper, router\\py\\kicad_step.py (on sys.path above; the module evaluate.py uses, and the
    router's own when the router calls in): up to 3 attempts whatever the cause, the checks and the 10 s wait between
    them, a record per attempt (JUDGE_MERGED 2.1-2.5)"""
    import kicad_step
    return kicad_step


def resolve_slug(slug, k9=K9):
    s = slug[1:] if slug[:1] in ("H", "h") and slug[1:3].isdigit() else slug
    if not os.path.isdir(os.path.join(k9, s)):
        raise SystemExit("no board folder %s under %s" % (s, k9))
    return s


def stamp(paths):
    out = []
    for p in paths:
        st = os.stat(p)
        out.append([os.path.basename(p), st.st_size, int(st.st_mtime)])
    return out


FROMTO_LOG_DIR = os.path.join(DATA, "runs", "judge_hard", "fromto_false")  # judged.jsonl: the v6 rewrite per judged board
FROMTO_RE = re.compile(r"A\.fromTo\(\s*'([^']*)'\s*,\s*'([^']*)'\s*\)")
FROMTO_FALSE = "0"  # libeval: a number; `x && 0` is false


def fromto_terms(text):
    """Distinct [F, T] wildcard pairs of every A.fromTo('F','T') in a rule file."""
    seen = []
    for m in FROMTO_RE.finditer(text):
        t = [m.group(1), m.group(2)]
        if t not in seen:
            seen.append(t)
    return seen


def rewrite_fromto(text, impossible):
    """Replace every A.fromTo('F','T') whose (F, T) is in `impossible` with FROMTO_FALSE, inside rule
    conditions only. Returns (new text, names of the rules whose condition changed)."""
    names = []
    out, last = [], 0
    blocks =[(mm.start(), mm.group(1) or mm.group(2)) for mm in re.finditer(r'\(rule\s+(?:"([^"]+)"|([^\s()]+))', text)]
    for i, (s, name) in enumerate(blocks):
        e = blocks[i + 1][0] if i + 1 < len(blocks) else len(text)
        blk = text[s:e]
        new = FROMTO_RE.sub(lambda m: FROMTO_FALSE if (m.group(1), m.group(2)) in impossible else m.group(0), blk)
        if new != blk:
            names.append(name)
            out.append(text[last:s])
            out.append(new)
            last = e
    out.append(text[last:])
    return "".join(out), names


def run_side(src, out_json, logdir, refill_to=None, timeout=3600, fromto_terms_json=None, step=None):
    cmd = [KICAD_PY, SIDE, src, out_json]
    if refill_to:
        cmd += ["--refill", refill_to]
    if fromto_terms_json:
        cmd += ["--fromto", fromto_terms_json]
    if os.path.exists(out_json):
        os.remove(out_json)
    # one KiCad step (`step`: side, or ref_side for the human board): the same command, env and time limit; its reports
    # out_json and the saved board (--refill), removed before each attempt; watch folder logdir. The passing attempt's
    # stdout / stderr go to the two files afterwards (design 1.3), a failed attempt's to its evidence folder
    # (<logdir>\kicad_fail\); after the last failed attempt KicadStepError (a RuntimeError) with the failure record
    out, err = _kstep().run(step or KICAD_STEP_NAMES["side"], cmd, reports=[out_json] + ([refill_to] if refill_to else []),
                            watch=(logdir,), timeout=timeout, env=kicad_env())
    for name, text in (("kicad_side.stdout.txt", out), ("kicad_side.stderr.txt", err)):
        with open(os.path.join(logdir, name), "w", encoding="utf-8", errors="replace") as f:
            f.write(text)
    with open(out_json, encoding="utf-8") as f:
        return json.load(f)


def trim_metrics(board, side):
    """pcbr_io.wl_metrics on a side's copper with the human board.pcbr pads (nm). The python in-pad estimate: not the
    definition of C3's human length (JUDGE_MERGED.md X2.1, X2.5: that is pcbr opt's human_trim.routes, from the pin)."""
    nid = {n["name"]: i for i, n in enumerate(board["nets"])}
    lid = {l["kicad_id"]: i for i, l in enumerate(board["layers"])}
    tracks, skipped = [], 0
    for net, layer, w, ax, ay, bx, by in side["tracks"]:
        li = lid.get(layer)
        if li is None:
            skipped += 1
            continue
        tracks.append({"net": nid.get(net, -1), "layer": li, "width": w, "a": (ax, ay), "b": (bx, by)})
    vias = [{"net": nid.get(net, -1), "x": x, "y": y} for net, x, y in side["vias"]]
    m = pcbr_io.wl_metrics(board, tracks, vias)
    m["noncopper_skipped"] = skipped
    return m


def drc_side(board_path, workdir, dru_names, step=None):
    os.makedirs(workdir, exist_ok=True)
    t = time.time()
    d = evaluate.run_drc(board_path, workdir=workdir, step=step or KICAD_STEP_NAMES["drc"])   # drc, or ref_drc
    with open(d["report"], encoding="utf-8") as f:
        rep = json.load(f)
    viol = hardrules.parse_violations(rep, dru_names)
    c4 = [{"type": v["type"], "severity": v["severity"], "rule": v["rule"], "nets": v["nets"], "desc": v["desc"]}
          for v in viol if v["type"] in C4_TYPES]
    d["c4_violations"] = c4
    d["drc_s"] = round(time.time() - t, 2)
    return d


def totals(by_type):
    t = {}
    for k, v in (by_type or {}).items():
        typ = k.split(":", 1)[1]
        t[typ] = t.get(typ, 0) + v
    return t


def is_capped(tot, typ):
    return evaluate.is_capped(tot, typ)   # JUDGE_MERGED X13: the one cap table (same limits as CAP_* above)


def judge_c2(ours, human):
    to, th = totals(ours["by_type"]), totals(human["by_type"])
    err_types = set(k.split(":", 1)[1] for d in (ours, human) for k in d["by_type"] if k.startswith("error:"))
    rows, excess, other = {}, {}, {}
    definite, capped = False, []
    for typ in sorted(err_types):
        if typ in C4_TYPES:
            continue
        k = "error:" + typ
        o_all, h_all = ours["by_type"].get(k, 0), human["by_type"].get(k, 0)
        o_r, h_r = ours["route_by_type"].get(k, 0), human["route_by_type"].get(k, 0)
        co, ch = is_capped(to, typ), is_capped(th, typ)
        r = {"ours": o_all, "human": h_all, "ours_route": o_r, "human_route": h_r,
             "ours_capped": co, "human_capped": ch}
        if not co and not ch:
            ex = max(0, o_r - h_r)
            r["status"] = "excess" if ex else "ok"
            if ex:
                excess[typ] = ex
                definite = True
            oex = max(0, (o_all - o_r) - (h_all - h_r))
            if oex:
                other[typ] = oex
        else:
            capped.append(typ)
            if co and not ch and o_r > h_r:
                r["status"] = "capped; excess >= %d (ours capped)" % (o_r - h_r)
                excess[typ] = o_r - h_r
                definite = True
            elif ch and not co and o_r <= h_r:
                r["status"] = "capped, not comparable (ours %d <= human's capped count %d)" % (o_r, h_r)
            else:
                r["status"] = "capped, not comparable"
        rows[typ] = r
    verdict = "fail" if definite else ("not comparable" if capped else "pass")
    return verdict, {"by_type": rows, "excess_by_type": excess, "excess": sum(excess.values()),
                     "capped_types": capped, "other_excess_by_type": other}


def pcbr_check_counts(board_cal, routes, report):
    """B's checker on one side: violations per relation (every pcbr violation involves a routed item)."""
    p = subprocess.run([PCBR, "check", board_cal, routes, "--report", report], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=3600)
    res = [l for l in p.stdout.splitlines() if l.startswith("RESULT")]
    if not res or not os.path.exists(report):
        raise RuntimeError("pcbr check failed rc=%s: %s" % (p.returncode, (p.stdout + p.stderr)[-500:]))
    by = {}
    with open(report, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("VIOL "):
                rel = line.split()[1]
                by[rel] = by.get(rel, 0) + 1
    return {"by_rel": by, "result": res[-1]}


def ingest_routes(board, wd, slug, dru):
    """S0 pass 1 on a routed board, judge side (router\\py\\ingest.py ref, KiCad python: the pre-guard `one`; `one` is
    router S0 since the leak guard and refuses a board with copper): board_cal.pcbr (its statics and zone fill) +
    human_cal.routes (its copper), made exactly as ingest makes them for the human board."""
    os.makedirs(wd, exist_ok=True)
    cmd = [KICAD_PY, INGEST, "ref", os.path.abspath(board), os.path.abspath(wd), "--id", "H" + slug, "--dru", dru]
    t = time.time()
    bc, hr = os.path.join(wd, "board_cal.pcbr"), os.path.join(wd, "human_cal.routes")
    # the KiCad step side_ref: the same command, env and time limit; its reports board_cal.pcbr and human_cal.routes,
    # removed before each attempt; watch folder wd. The passing attempt's stdout / stderr go to the two files afterwards
    # (design 1.3), a failed attempt's to its evidence folder (<wd>\kicad_fail\); after the last failed attempt
    # KicadStepError (a RuntimeError) with the failure record
    out, err = _kstep().run(KICAD_STEP_NAMES["side_ref"], cmd, reports=(bc, hr), watch=(wd,), timeout=3600,
                            env=kicad_env())
    for name, text in (("ingest.stdout.txt", out), ("ingest.stderr.txt", err)):
        with open(os.path.join(wd, name), "w", encoding="utf-8", errors="replace") as f:
            f.write(text)
    for name in ("bare.kicad_pcb", "ref.kicad_pcb", "bare.kicad_prl", "ref.kicad_prl"):
        q = os.path.join(wd, name)
        if os.path.exists(q):
            os.remove(q)
    return bc, hr, round(time.time() - t, 2)


def human_pcbr(slug, pcbr_dir, cache):
    bc, hr = os.path.join(pcbr_dir, "board_cal.pcbr"), os.path.join(pcbr_dir, "human_cal.routes")
    key = {"files": stamp([bc, hr, PCBR])}
    cd = os.path.join(cache, slug)
    os.makedirs(cd, exist_ok=True)
    cj = os.path.join(cd, "pcbr_human.json")
    if os.path.exists(cj):
        with open(cj, encoding="utf-8") as f:
            h = json.load(f)
        if h.get("key") == key:
            return h
    h = pcbr_check_counts(bc, hr, os.path.join(cd, "pcbr_check_human.txt"))
    h["key"] = key
    h["board_cal"], h["routes"] = bc, hr
    with open(cj, "w", encoding="utf-8") as f:
        json.dump(h, f)
    return h


def kicad_bounds(r):
    """What kicad-cli's lists prove about a capped type's routing excess max(0, ours - human): (lo, hi), hi None =
    unbounded. A capped side has at least its listed routing count, an uncapped side exactly its count."""
    o, h = r["ours_route"], r["human_route"]
    if r["ours_capped"]:
        return (0 if r["human_capped"] else max(0, o - h)), None
    return 0, max(0, o - h)


def apply_pcbr(c2d, ours_by, hum_by):
    """Re-decide every capped KiCad type with the pcbr counts of both sides (PCBR_C2_VERSION 2); returns the new
    verdict. Per pcbr relation R holding capped types C (K2P): estimate = max(0, pcbr ours - pcbr human), kept within
    the summed kicad_bounds of C and booked on the first type of C; the KiCad routing delta (ours_route -
    human_route) of R's uncapped types is reported beside it. A capped type with no relation is decided by kicad-cli
    when its bounds meet; otherwise it stays open and c2 is "not comparable" (unknown) unless some type has excess."""
    rows, capped = c2d["by_type"], c2d["capped_types"]
    counted, open_, decided, groups = [], [], [], {}
    for typ in capped:
        rel = K2P.get(typ)
        if rel is not None:
            groups.setdefault(rel, []).append(typ)
            continue
        r = rows[typ]
        lo, hi = kicad_bounds(r)
        c2d["excess_by_type"].pop(typ, None)
        if lo:  # ours capped with more routing items listed than the human has: a definite excess
            c2d["excess_by_type"][typ] = lo
        if hi is not None and hi == lo:
            r["status"] += "; no pcbr relation, decided by kicad-cli's lists (excess %d)" % lo
            decided.append(typ)
        else:
            r["status"] += "; no pcbr relation"
            open_.append(typ)
    for rel, cap in sorted(groups.items()):
        unc = sorted(s for s in rows if s not in capped and K2P.get(s) == rel)
        d_unc = sum(rows[s]["ours_route"] - rows[s]["human_route"] for s in unc)
        o, h = ours_by.get(rel, 0), hum_by.get(rel, 0)
        est = max(0, o - h)
        b = [kicad_bounds(rows[t]) for t in cap]
        lo = sum(x[0] for x in b)
        hi = None if any(x[1] is None for x in b) else sum(x[1] for x in b)
        ex = max(est, lo) if hi is None else min(max(est, lo), hi)
        info = {"relation": rel, "ours": o, "human": h, "types": cap, "uncapped_same_relation": unc,
                "uncapped_delta": d_unc, "estimate": est, "kicad_lo": lo, "kicad_hi": hi, "excess": ex}
        for i, typ in enumerate(cap):
            r = rows[typ]
            r["pcbr"] = info
            c2d["excess_by_type"].pop(typ, None)
            if i:
                r["status"] = "pcbr-counted with %s (%s)" % (cap[0], rel)
            else:
                r["status"] = "pcbr-counted (%s: ours %d, human %d" % (rel, o, h) + (
                    "; uncapped %s KiCad delta %+d)" % ("+".join(unc), d_unc) if unc and d_unc else ")")
                if ex != est:
                    r["status"] += "; kicad-cli bounds [%d, %s]" % (lo, "inf" if hi is None else hi)
                if ex:
                    r["status"] += "; excess %d" % ex
                    c2d["excess_by_type"][typ] = ex
            counted.append(typ)
    c2d["excess"] = sum(c2d["excess_by_type"].values())
    c2d["pcbr_counted_types"] = counted
    c2d["capped_not_counted"] = open_
    c2d["kicad_decided_types"] = decided
    c2d["pcbr_c2_version"] = PCBR_C2_VERSION
    if c2d["excess"]:
        return "fail"
    return "not comparable" if open_ else "pass"


def human_side(slug, k9, pcbr_board, cache, dru_names, log=print):
    kd = os.path.join(k9, slug)
    ref = os.path.join(kd, "ref_refill.kicad_pcb")
    pro = os.path.join(kd, "ref_refill.kicad_pro")
    dru = os.path.join(kd, "constraints", "hard.kicad_dru")
    key = {"judge": HUMAN_CACHE_VERSION, "files": stamp([ref, pro, dru])}
    # MERGED.md Q1 1.3: a stored reference records the sha256 of the project file its DRC used; on a board whose own
    # file holds an exclusion, a cache without that record (or with another value) is remade; other caches are reused
    n_excl = kpro.exclusions(pro)
    pro_sha = kpro.function_sha256(pro)
    if n_excl:
        key["project"] = {"treatment": kpro.TREATMENT, "sha256": pro_sha}
    cd = os.path.join(cache, slug)
    cj = os.path.join(cd, "human.json")
    if os.path.exists(cj):
        with open(cj, encoding="utf-8") as f:
            h = json.load(f)
        if h.get("key") == key:
            return h
    os.makedirs(cd, exist_ok=True)
    log("  human side (cache miss): %s" % slug)
    hb = os.path.join(cd, "human.kicad_pcb")
    shutil.copy(ref, hb)
    kpro.write_project(pro, os.path.join(cd, "human.kicad_pro"))   # MERGED.md Q1 1.3 (was a byte copy)
    shutil.copy(dru, os.path.join(cd, "human.kicad_dru"))
    side = run_side(hb, os.path.join(cd, "side.json"), cd, step=KICAD_STEP_NAMES["ref_side"])
    t = time.time()
    tm = trim_metrics(pcbr_board, side)
    trim_s = round(time.time() - t, 2)
    d = drc_side(hb, os.path.join(cd, "drc"), dru_names, step=KICAD_STEP_NAMES["ref_drc"])
    h = {"key": key, "board": hb, "ref": ref, "stats": side["stats"], "snap": side["snap"],
         "project_sha256": kpro.sha256_file(os.path.join(cd, "human.kicad_pro")), "drc_exclusions_emptied": n_excl,
         "project_treatment": kpro.TREATMENT,
         "trim": {k: v for k, v in tm.items()}, "drc": d,
         "times": dict(side["times"], trim_s=trim_s, drc_s=d["drc_s"])}
    with open(cj, "w", encoding="utf-8") as f:
        json.dump(h, f)
    os.remove(os.path.join(cd, "side.json"))
    return h


def matched_shift(hs, os_, ix, iy):
    """Pair items of equal key (every field but x, y) nearest-first; returns (all paired, max shift nm)."""
    def groups(xs):
        g = {}
        for t in xs:
            g.setdefault(tuple(v for i, v in enumerate(t) if i not in (ix, iy)), []).append((t[ix], t[iy]))
        return g
    gh, go = groups(hs), groups(os_)
    if set(gh) != set(go):
        return False, None
    worst = 0.0
    for k, a in gh.items():
        b = list(go[k])
        if len(a) != len(b):
            return False, None
        for (x, y) in a:
            j = min(range(len(b)), key=lambda i: (b[i][0] - x) ** 2 + (b[i][1] - y) ** 2)
            worst = max(worst, ((b[j][0] - x) ** 2 + (b[j][1] - y) ** 2) ** 0.5)
            b.pop(j)
    return True, worst


def snap_compare(h, o):
    def tup(xs):
        return [tuple(x) for x in xs]
    hf, of = tup(h["fps"]), tup(o["fps"])
    hp, op = tup(h["pads"]), tup(o["pads"])
    fm, fshift = (True, 0.0) if hf == of else matched_shift(hf, of, 2, 3)
    pm, pshift = (True, 0.0) if hp == op else matched_shift(hp, op, 2, 3)
    res = {"placement_same": hf == of, "pads_same": hp == op,
           "placement_ok": bool(fm and fshift <= PLACE_TOL_NM), "pads_ok": bool(pm and pshift <= PLACE_TOL_NM),
           "fp_max_shift_nm": fshift, "pad_max_shift_nm": pshift, "shift_tol_nm": PLACE_TOL_NM,
           "n_fps": len(hf), "n_pads": len(hp),
           "fp_diff": len(set(hf) ^ set(of)), "pad_diff": len(set(hp) ^ set(op)),
           "zones": [h["zones"], o["zones"]], "rule_areas": [h["rule_areas"], o["rule_areas"]],
           "human_min_track_nm": h["min_track_nm"], "ours_min_track_nm": o["min_track_nm"],
           "board_min_track_nm": o["board_min_track_nm"]}
    if not res["pads_same"]:
        res["pad_diff_examples"] = [list(x) for x in sorted(set(hp) ^ set(op))[:6]]
    if not res["placement_same"]:
        res["fp_diff_examples"] = [list(x) for x in sorted(set(hf) ^ set(of))[:6]]
    om = o["min_track_nm"]
    res["width_ok"] = (om >= min(h["min_track_nm"] or 0, o["board_min_track_nm"] or 0)) if om else True
    return res


def c4_summary(viol):
    rules = {}
    for v in viol:
        r = rules.setdefault(v["rule"] or "?", {"types": {}, "nets": []})
        r["types"][v["type"]] = r["types"].get(v["type"], 0) + 1
        for n in v["nets"]:
            if n not in r["nets"]:
                r["nets"].append(n)
    by_type = {}
    for v in viol:
        by_type[v["type"]] = by_type.get(v["type"], 0) + 1
    return {"count": len(viol), "by_type": by_type, "rules": rules}


def judge(routed, slug, outdir, time_s=None, refill=True, k9=K9, pcbr_root=PCBR_ROOT, cache=CACHE,
          drop_board=False, log=print, c4_always=False, pcbr_c2=True, fromto_false=True):
    """Judge one routed hard board (module docstring). Crash retry: every KiCad step of the call runs inside
    kicad_step.context(where "hard"); their step records, in start order, are judge.json's kicad_steps (JUDGE_MERGED
    2.5), and they join every open context of the caller too. Every exception raised here carries the step records
    made so far (.kicad_steps), as router signoff.signoff's do, so a caller without a context of its own keeps them
    (check B 丙 N9)."""
    with _kstep().context(KICAD_STEP_NAMES["where"]) as steps:
        try:
            return _judge(routed, slug, outdir, time_s=time_s, refill=refill, k9=k9, pcbr_root=pcbr_root, cache=cache,
                          drop_board=drop_board, log=log, c4_always=c4_always, pcbr_c2=pcbr_c2,
                          fromto_false=fromto_false, kicad_steps=steps)
        except Exception as e:
            try:
                e.kicad_steps = list(steps)
            except Exception:  # noqa: BLE001  (an exception type without attributes keeps its own)
                pass
            raise


def _judge(routed, slug, outdir, time_s=None, refill=True, k9=K9, pcbr_root=PCBR_ROOT, cache=CACHE,
           drop_board=False, log=print, c4_always=False, pcbr_c2=True, fromto_false=True, kicad_steps=None):
    t_all = time.time()
    slug = resolve_slug(slug, k9)
    kd = os.path.join(k9, slug)
    pro = os.path.join(kd, "ref_refill.kicad_pro")
    dru = os.path.join(kd, "constraints", "hard.kicad_dru")
    with open(dru, encoding="utf-8") as f:
        dru_text = f.read()
    dru_rules = hardrules.parse_dru(dru_text)
    dru_names = [r["name"] for r in dru_rules]
    fromto_rules = set(r["name"] for r in dru_rules if "fromTo" in (r["condition"] or ""))
    pcbr_dir = os.path.join(pcbr_root, "H" + slug)
    # ingest.py batch-ht since the leak guard: <root>\boards\<id> is the router side (no human files), the human's
    # board.pcbr / board_cal.pcbr / human_cal.routes / human_stats.json are in <root>\judge\<id>
    jdir = os.path.join(os.path.dirname(os.path.normpath(pcbr_root)), "judge", "H" + slug)
    if os.path.exists(os.path.join(jdir, "human_stats.json")):
        pcbr_dir = jdir
    t = time.time()
    pboard = pcbr_io.read_board(os.path.join(pcbr_dir, "board.pcbr"))
    read_s = round(time.time() - t, 2)
    human = human_side(slug, k9, pboard, cache, dru_names, log=log)

    os.makedirs(outdir, exist_ok=True)
    jb = os.path.join(outdir, "judge.kicad_pcb")
    # v5 --fromto-false: the KiCad side checks every A.fromTo() pair on the judged board (never the human's)
    terms = fromto_terms(dru_text) if (fromto_false and fromto_rules) else []
    terms_json = None
    if terms:
        terms_json = os.path.join(outdir, "fromto_terms.json")
        with open(terms_json, "w", encoding="utf-8") as f:
            json.dump(terms, f)
    if refill:
        src = os.path.join(outdir, "judge_in.kicad_pcb")
        shutil.copy(routed, src)
        kpro.write_project(pro, os.path.join(outdir, "judge_in.kicad_pro"))   # MERGED.md Q1 1.3
        shutil.copy(dru, os.path.join(outdir, "judge_in.kicad_dru"))
        side = run_side(src, os.path.join(outdir, "side.json"), outdir, refill_to=jb, fromto_terms_json=terms_json)
        for ext in (".kicad_pcb", ".kicad_pro", ".kicad_dru", ".kicad_prl"):
            p = os.path.join(outdir, "judge_in" + ext)
            if os.path.exists(p):
                os.remove(p)
    else:
        shutil.copy(routed, jb)
        side = run_side(jb, os.path.join(outdir, "side.json"), outdir, fromto_terms_json=terms_json)
    kpro.write_project(pro, os.path.join(outdir, "judge.kicad_pro"))   # MERGED.md Q1 1.3
    fromto_info = {"switch": "on" if fromto_false else "off", "rules_rewritten": [], "terms": None}
    judge_dru_text = dru_text
    if terms:
        ft = side.get("fromto") or {}
        impossible = set((r["from"], r["to"]) for r in ft.get("terms", []) if not r.get("possible", True))
        judge_dru_text, changed = rewrite_fromto(dru_text, impossible)
        fromto_info.update({"rules_rewritten": changed, "terms": ft.get("terms"), "check_s": ft.get("s"),
                            "false_literal": FROMTO_FALSE})
        if not ft:
            fromto_info["error"] = "the KiCad side returned no fromto check; rule file kept as it is"
        log("  fromTo -> 0 (v6): %d of %d terms have no possible path on the judged board; rules rewritten: %s" % (
            len(impossible), len(terms), ", ".join(changed) or "none"))
        try:  # one line per judged board (D's sign-offs included)
            os.makedirs(FROMTO_LOG_DIR, exist_ok=True)
            with open(os.path.join(FROMTO_LOG_DIR, "judged.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "slug": slug, "outdir": outdir,
                                    "routed": routed, "terms": len(terms), "impossible": sorted(map(list, impossible)),
                                    "rules_rewritten": changed}) + "\n")
        except OSError:
            pass
    if fromto_info["rules_rewritten"]:
        with open(os.path.join(outdir, "judge.kicad_dru"), "w", encoding="utf-8") as f:
            f.write(judge_dru_text)
    else:  # the old behaviour: the rule file as it is
        shutil.copy(dru, os.path.join(outdir, "judge.kicad_dru"))
    t = time.time()
    tm = trim_metrics(pboard, side)
    trim_s = round(time.time() - t, 2)
    ours = drc_side(jb, os.path.join(outdir, "drc"), dru_names)
    # KiCad 9.0.8 measures a fromTo path differently from run to run (11-14: the human H08 copy hits
    # HT_mem02_ca in 1 of 3 runs on identical files); a hit on a fromTo rule is re-checked over C4_RUNS runs
    c4_runs = [ours["c4_violations"]]
    rerun_s = 0.0
    fromto_live = fromto_rules if not fromto_info["rules_rewritten"] else set(
        r["name"] for r in hardrules.parse_dru(judge_dru_text) if "fromTo" in (r["condition"] or ""))
    if (c4_always and fromto_live) or any(v["rule"] in fromto_live for v in ours["c4_violations"]):
        for i in range(1, C4_RUNS):
            d = drc_side(jb, os.path.join(outdir, "drc_c4_%d" % i), dru_names)
            c4_runs.append(d["c4_violations"])
            rerun_s += d["drc_s"]
    run_keys = [set((v["type"], v["rule"], tuple(v["nets"])) for v in run) for run in c4_runs]
    stable = set.intersection(*run_keys)
    unstable = set.union(*run_keys) - stable
    hd = human["drc"]
    st, hs = side["stats"], human["stats"]

    # c1
    c1 = ours["unconnected"] == 0
    # c2 (capped KiCad types: B's checker counts both sides)
    c2, c2d = judge_c2(ours, hd)
    c2d["verdict_kicad_only"] = c2
    c2d["counted_by"] = "kicad"
    pcbr_s = 0.0
    fail_hard = None   # judge.json's fail_hard (RULES_GAPS 11-16 22:45, a v2 F4 reading; check B 丙 N10)
    if pcbr_c2 and c2d["capped_types"]:
        try:
            hp = human_pcbr(slug, pcbr_dir, cache)
            bc, hr, ing_s = ingest_routes(jb, os.path.join(outdir, "pcbr_ours"), slug, dru)
            t = time.time()
            op = pcbr_check_counts(bc, hr, os.path.join(outdir, "pcbr_ours", "pcbr_check.txt"))
            pcbr_s = round(ing_s + time.time() - t, 2)
            c2 = apply_pcbr(c2d, op["by_rel"], hp["by_rel"])
            c2d["counted_by"] = "kicad+pcbr"
            c2d["pcbr"] = {"ours": op["by_rel"], "human": hp["by_rel"], "ours_result": op["result"],
                           "human_result": hp["result"], "human_board_cal": hp["board_cal"]}
        except Exception as e:  # noqa: BLE001  (c2 stays "not comparable")
            c2d["pcbr_error"] = repr(e)[:600]
            if getattr(e, "fail", None):   # a KiCad step that failed after its last attempt (side_ref): its record,
                fail_hard = e.fail          # at judge.json's top level (before: c2_detail.pcbr_fail)
    # c3
    wl, hwl = st["wirelength_mm"], hs["wirelength_mm"]
    wl_t = wl - tm["trim_saved"] * 1e-6
    hwl_t = hwl - human["trim"]["trim_saved"] * 1e-6
    vias_ok = st["vias"] <= hs["vias"]
    c3 = vias_ok and wl_t <= hwl_t + 1e-6   # python estimate on both sides (JUDGE_MERGED X2.5): not C3's definition
    c3_raw = vias_ok and wl <= hwl + 1e-6
    # c4
    c4s = c4_summary(ours["c4_violations"])
    c4 = False if stable else ("unstable" if unstable else True)
    c4s["runs"] = len(c4_runs)
    c4s["hits_per_run"] = [len(r) for r in c4_runs]
    c4s["stable"] = [{"type": t, "rule": r, "nets": list(n)} for t, r, n in sorted(stable)]
    c4s["unstable"] = [{"type": t, "rule": r, "nets": list(n), "runs_hit": sum(1 for k in run_keys if (t, r, n) in k)}
                       for t, r, n in sorted(unstable)]
    c4s["fromto_rules"] = sorted(fromto_rules)
    # c5
    c5 = (time_s is not None) and float(time_s) <= TIME_LIMIT
    cmpd = snap_compare(human["snap"], side["snap"])
    place = cmpd["placement_ok"] and cmpd["pads_ok"]
    hs_ing = None
    try:
        with open(os.path.join(pcbr_dir, "human_stats.json"), encoding="utf-8") as f:
            hs_ing = json.load(f).get("wl_trim_mm")
    except OSError:
        pass
    res = {
        "judge": "judge_hard v%d" % JUDGE_VERSION, "slug": slug, "routed": os.path.abspath(routed),
        "judged_board": jb, "human": human["ref"], "rules": dru, "project": pro, "refilled": bool(refill),
        "c1": c1, "c2": c2, "c3": c3, "c4": c4, "c5": c5,
        "all5": bool(c1 and c2 == "pass" and c3 and c4 is True and c5 and place),
        "c3_raw": c3_raw, "placement_same": cmpd["placement_same"], "pads_same": cmpd["pads_same"],
        "placement_ok": cmpd["placement_ok"], "pads_ok": cmpd["pads_ok"], "width_ok": cmpd["width_ok"],
        "c1_detail": {"unconnected": ours["unconnected"], "human_unconnected": hd["unconnected"]},
        "c2_detail": c2d,
        "c3_detail": {"vias": st["vias"], "human_vias": hs["vias"], "vias_ok": vias_ok,
                      "wl_trim_mm": round(wl_t, 3), "human_wl_trim_mm": round(hwl_t, 3),
                      "wl_mm": round(wl, 3), "human_wl_mm": round(hwl, 3),
                      "wl_ratio_trim": round(wl_t / hwl_t, 4) if hwl_t else None,
                      "wl_ratio_raw": round(wl / hwl, 4) if hwl else None,
                      "trim": {k: tm[k] * 1e-6 if k in ("wl", "trim_saved", "wl_trim", "center_add", "wl_center")
                               else tm[k] for k in tm},
                      "human_trim_saved_mm": human["trim"]["trim_saved"] * 1e-6,
                      "human_wl_trim_ingest_mm": hs_ing},
        "c4_detail": dict(c4s, human_count=len(hd["c4_violations"]),
                          examples=[{"type": v["type"], "rule": v["rule"], "nets": v["nets"][:4],
                                     "desc": v["desc"][:200]} for v in ours["c4_violations"][:12]]),
        "c5_detail": {"time_s": time_s, "limit_s": TIME_LIMIT},
        "fp_compare": cmpd,
        "fromto_false": fromto_info["rules_rewritten"], "fromto_check": fromto_info,
        "drc": {"ours_by_type": ours["by_type"], "ours_route_by_type": ours["route_by_type"],
                "human_by_type": hd["by_type"], "human_route_by_type": hd["route_by_type"],
                "ours_report": ours["report"], "human_report": hd["report"]},
        "times": {"pcbr_read_s": read_s, "kicad_side": side["times"], "trim_s": trim_s, "drc_s": ours["drc_s"],
                  "c4_rerun_drc_s": round(rerun_s, 2), "pcbr_c2_s": pcbr_s, "total_s": None},
        "kicad_steps": kicad_steps if kicad_steps is not None else [],   # crash retry: this call's KiCad step records
    }
    if fail_hard is not None:
        # a KiCad step of this call that failed after its last attempt and that judge() caught (L2 side_ref: C2 then
        # stays "not comparable"): its JUDGE_MERGED 2.5 fail record, at the top level like a row's fail / fail_bench;
        # absent when none, so a run without a failure writes the keys of before (ruling 3). RULES_GAPS 11-16 22:45
        res["fail_hard"] = fail_hard
    res["times"]["total_s"] = round(time.time() - t_all, 2)
    os.remove(os.path.join(outdir, "side.json"))
    if drop_board:
        for ext in (".kicad_pcb", ".kicad_prl"):
            p = os.path.join(outdir, "judge" + ext)
            if os.path.exists(p):
                os.remove(p)
    with open(os.path.join(outdir, "judge.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("routed")
    ap.add_argument("slug")
    ap.add_argument("outdir")
    ap.add_argument("--time-s", type=float)
    ap.add_argument("--no-refill", action="store_true")
    ap.add_argument("--drop-board", action="store_true")
    ap.add_argument("--k9", default=K9)
    ap.add_argument("--pcbr-root", default=PCBR_ROOT)
    ap.add_argument("--cache", default=CACHE)
    ap.add_argument("--c4-always", action="store_true", help="3 DRC runs whenever the board has fromTo rules")
    ap.add_argument("--no-pcbr-c2", action="store_true", help="leave capped types 'not comparable'")
    ap.add_argument("--keep-fromto", action="store_true",
                    help="the old behaviour (v4/v5 default): judge.kicad_dru = hard.kicad_dru as it is, no fromTo -> 0 "
                         "rewrite")
    ap.add_argument("--fromto-false", action="store_true", help="(default since v6; kept for old command lines)")
    a = ap.parse_args()
    r = judge(a.routed, a.slug, a.outdir, time_s=a.time_s, refill=not a.no_refill, k9=a.k9,
              pcbr_root=a.pcbr_root, cache=a.cache, drop_board=a.drop_board, c4_always=a.c4_always,
              pcbr_c2=not a.no_pcbr_c2, fromto_false=not a.keep_fromto)
    print(json.dumps({k: r[k] for k in ("slug", "c1", "c2", "c3", "c4", "c5", "all5", "c3_raw", "placement_ok",
                                         "pads_ok", "width_ok")}))
    print(json.dumps({"unconnected": r["c1_detail"]["unconnected"], "excess": r["c2_detail"]["excess_by_type"],
                      "capped": r["c2_detail"]["capped_types"], "vias": [r["c3_detail"]["vias"], r["c3_detail"]["human_vias"]],
                      "wl_trim": [r["c3_detail"]["wl_trim_mm"], r["c3_detail"]["human_wl_trim_mm"]],
                      "c4": r["c4_detail"]["by_type"], "time_s": r["times"]["total_s"]}))


if __name__ == "__main__":
    main()
