"""PCBR_S0_OWNRULES gate (the director's ruling 11-20, item 2): S0's rules equal the rules the board is judged by,
item by item. A gate run before an arm; never called from a routing run (pipeline.py and ingest.py do not import it).

  any python:  python ownrules_check.py <spec.json> [--out <report.json>] [--md <table.md>]
               spec.json: [{"id": ..., "s0": <S0 work dir of a PCBR_S0_OWNRULES=1 run>,
                            "ref": <the reference .kicad_pro>, "ref_kind": "pin own.kicad_pro" | "judge project file",
                            "orig": <the original .kicad_pcb, for the provenance column only (optional)>}, ...]
  exit 0: every gated item of every board equal; 1: any mismatch (each listed on stderr and in the report); 2: a board
  that cannot be checked (no own_rules block, a file missing or unreadable).

The reference is the pin's own.kicad_pro on a board with no .kicad_pro of its own (the seven: H14 H15 H16 H17 H18 H22
H24), else the judge's project file (the board's own .kicad_pro), both through harness/kpro.py project_text, the file
the judge's KiCad loads. S0's side: the project file S0 staged (<s0>\\bare.kicad_pro, whose sha256 must be own_rules'
pro_sha256) and the values KiCad compiled from it (ingest_report.json own_rules.values). Items, each one row:
  staging     own_rules switch / applied; source (with "orig", gated: "board .kicad_pro" on a board with its own, else
              strip's kept file, the director's remedy (a) 11-20); bare.kicad_pro's sha256 = pro_sha256 (and =
              _ownrules\\s0_own.kicad_pro unless the board's own); on strip's kept file: input\\_ownrules_strip\\
              strip_saved.kicad_pro's sha256 = kept_sha256 = pro_sha256, its drc_exclusions empty
  file        board.design_settings.rules.<key>, board.design_settings.rule_severities.<key>, board.layer_pairs,
              net_settings.classes.<class>.<field> (cosmetic and schematic fields: listed, not gated),
              net_settings.netclass_patterns, net_settings.netclass_assignments
  compiled    own_rules.values.board.<min> against the reference's rule (KiCad 9.0.8's default when the file has no
              such key), own_rules.values.classes.<class>.<field> against the reference's class, and the effective
              class of every net (one row: the count and the first differing nets)
  info        the other board.design_settings keys (S0 reads none of them): listed, not gated
Provenance (with "orig"; reported, never gated): each reference item of the file group traced to the board's own text
(a KiCad 5 board: its (setup ...) token or (net_class ...) field or add_net line; a board with its own .kicad_pro: that
file), or KiCad's default (no such text and the KiCad 9.0.8 default value), or "unexplained" (neither: a candidate for
a value measured from something other than the rule text, ruling item 3).
"""
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.normpath(os.path.join(HERE, "..", "..", "harness"))
if HARNESS not in sys.path:
    sys.path.insert(0, HARNESS)

# own_rules.source as ingest.py writes it (OWNRULES_SRC_BOARD / OWNRULES_SRC_STRIP) and strip's kept file under the
# stripped input's folder (OWNRULES_KEEP_DIR / OWNRULES_KEPT); test_ownrules checks they are ingest's
SRC_BOARD = "board .kicad_pro"
SRC_STRIP = "strip: KiCad's save of the stripped board + kpro.project_text"
KEPT_FILE = "_ownrules_strip/strip_saved.kicad_pro"

# KiCad 9.0.8's defaults for what S0 compiles, as KiCad 9.0.8 writes them for a board without rules (the project file
# kicad_write_own makes of a stripped KiCad 5 board, PCBR_S0_OWNRULES 11-20 run on H24: sha256 50abec9d...)
KICAD_DEFAULT_RULES = {"max_error": 0.005, "min_clearance": 0.0, "min_connection": 0.0, "min_copper_edge_clearance": 0.5,
                       "min_groove_width": 0.0, "min_hole_clearance": 0.25, "min_hole_to_hole": 0.25,
                       "min_microvia_diameter": 0.2, "min_microvia_drill": 0.1, "min_resolved_spokes": 2,
                       "min_silk_clearance": 0.0, "min_text_height": 0.8, "min_text_thickness": 0.08,
                       "min_through_hole_diameter": 0.3, "min_track_width": 0.0, "min_via_annular_width": 0.1,
                       "min_via_diameter": 0.5, "solder_mask_to_copper_clearance": 0.0,
                       "use_height_for_length_calcs": True}
KICAD_DEFAULT_CLASS = {"clearance": 0.2, "track_width": 0.2, "via_diameter": 0.6, "via_drill": 0.3,
                       "microvia_diameter": 0.3, "microvia_drill": 0.1, "diff_pair_width": 0.2, "diff_pair_gap": 0.25,
                       "diff_pair_via_gap": 0.25}
# own_rules.values.board key -> the .kicad_pro rule it is compiled from (BOARD_DESIGN_SETTINGS)
BOARD_RULE = {"min_clearance": "min_clearance", "min_track_width": "min_track_width",
              "min_via_diameter": "min_via_diameter", "min_through_drill": "min_through_hole_diameter",
              "min_via_annular_width": "min_via_annular_width", "min_hole_clearance": "min_hole_clearance",
              "min_hole_to_hole": "min_hole_to_hole", "min_copper_edge_clearance": "min_copper_edge_clearance",
              "min_microvia_diameter": "min_microvia_diameter", "min_microvia_drill": "min_microvia_drill"}
CLASS_FIELDS = ("clearance", "track_width", "via_diameter", "via_drill", "microvia_diameter", "microvia_drill",
                "diff_pair_width", "diff_pair_gap")   # what S0 compiles per class (own_rules.values.classes)
CLASS_INFO_FIELDS = ("bus_width", "wire_width", "line_style", "pcb_color", "schematic_color")   # schematic / colour
# KiCad 5 board text -> KiCad 9 project item (the legacy reader's mapping), for the provenance column
SETUP_TOKEN = {"rules.min_track_width": "trace_min", "rules.min_via_diameter": "via_min_size",
               "rules.min_through_hole_diameter": "via_min_drill", "rules.min_microvia_diameter": "uvia_min_size",
               "rules.min_microvia_drill": "uvia_min_drill", "rules.min_hole_to_hole": "hole_to_hole_min",
               "rules.min_copper_edge_clearance": "edge_clearance", "rules.min_hole_clearance": "hole_clearance",
               "rules.min_via_annular_width": "via_min_annulus", "rules.min_clearance": "min_clearance",
               "rules.solder_mask_min_width": "solder_mask_min_width"}
NETCLASS_TOKEN = {"clearance": "clearance", "track_width": "trace_width", "via_diameter": "via_dia",
                  "via_drill": "via_drill", "microvia_diameter": "uvia_dia", "microvia_drill": "uvia_drill",
                  "diff_pair_width": "diff_pair_width", "diff_pair_gap": "diff_pair_gap"}
# Default class fields a KiCad 5 setup also carries (the legacy reader sets the Default class from them)
SETUP_DEFAULT_CLASS = {"clearance": "trace_clearance", "via_diameter": "via_size", "via_drill": "via_drill",
                       "microvia_diameter": "uvia_size", "microvia_drill": "uvia_drill"}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def judged_project(path):
    """The reference file as the judge's KiCad loads it: kpro.project_text of its bytes, parsed."""
    import kpro
    with open(path, "rb") as f:
        text, _n = kpro.project_text(f.read())
    return json.loads(text.decode("utf-8-sig"))


def load_json(path):
    with open(path, "rb") as f:
        return json.loads(f.read().decode("utf-8-sig"))


def to_nm(mm):
    return None if mm is None else int(round(float(mm) * 1e6))


def same(a, b):
    """JSON values equal; numbers equal within 1e-9 relative (a float written twice), lists / dicts element-wise."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or a == b and type(a) is type(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)), abs(float(b)))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


_MISSING = "(absent)"


def _get(d, *path):
    cur = d
    for k in path:
        if not isinstance(cur, dict) or k not in cur:
            return _MISSING
        cur = cur[k]
    return cur


def _classes(pro):
    return {str(c.get("name")): c for c in (_get(pro, "net_settings", "classes") if isinstance(
        _get(pro, "net_settings", "classes"), list) else [])}


def _patterns(pro):
    p = _get(pro, "net_settings", "netclass_patterns")
    return sorted((str(x.get("netclass")), str(x.get("pattern"))) for x in (p if isinstance(p, list) else []))


def _assignments(pro):
    a = _get(pro, "net_settings", "netclass_assignments")
    return a if isinstance(a, dict) else {}


def kicad_pattern_match(pat, name):
    """KiCad 9's net class pattern test (EDA_COMBINED_MATCHER, CTX_NETCLASS, used through StartsWith): the pattern as a
    regular expression with ^ and $ added where missing, matching at the name's start; else as a wildcard (* any run,
    ? one character, everything else literal) matching the whole name. (Python's re stands in for wxRegEx.)"""
    rp = pat if pat.startswith("^") else "^" + pat
    rp = rp if rp.endswith("$") else rp + "$"
    try:
        m = re.search(rp, name)
        if m is not None and m.start() == 0:
            return True
    except re.error:
        pass
    w = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pat)
    return re.fullmatch(w, name, re.S) is not None


def net_class_of(pro, net):
    """The class a net gets from a project file: its netclass_assignments entry, else every netclass_patterns pattern
    that matches the name (kicad_pattern_match), else Default. Several: their names joined with "," in file order
    (KiCad's composite class; compared as a set)."""
    asg = _assignments(pro).get(net)
    if asg:
        return ",".join(asg if isinstance(asg, list) else [str(asg)])
    pats = _get(pro, "net_settings", "netclass_patterns")
    hits = []
    for x in (pats if isinstance(pats, list) else []):
        cls, pat = str(x.get("netclass")), str(x.get("pattern"))
        if (pat == net or kicad_pattern_match(pat, net)) and cls not in hits:
            hits.append(cls)
    return ",".join(hits) if hits else "Default"


def _cls_set(name):
    return frozenset(x.strip() for x in str(name or "").split(",") if x.strip()) or frozenset(["Default"])


# ---------------------------------------------------------------------------------------- provenance (report only)

def new_overbar(s):
    """KiCad's ConvertToNewOverbarNotation (string_utils.cpp), which its reader applies to a KiCad 5 net name: '~'
    toggles an overbar, written '~{...}' (a space, '}' or ')' also ends it), '~~' is one '~'."""
    if s == "~":
        return s
    out, inbar, i = [], False, 0
    while i < len(s):
        ch = s[i]
        if ch == "~":
            nx = s[i + 1] if i + 1 < len(s) else None
            if nx == "~":
                if i + 2 < len(s) and s[i + 2] == "{":
                    out.append("~~{}")
                    i += 2
                    continue
                out.append("~")
                i += 2
                continue
            if nx == "{":
                return s
            out.append("}" if inbar else "~{")
            inbar = not inbar
            i += 1
            continue
        if ch in " })" and inbar:
            out.append("}")
            inbar = False
        out.append(ch)
        i += 1
    if inbar:
        out.append("}")
    return "".join(out)


def board_text_rules(pcb_text):
    """A KiCad 5 board's own rule text: {"setup": {token: value}, "classes": {name: {token: value}}, "nets": {net:
    class}} (values as written, mm; net names in KiCad's new overbar notation, as its reader converts them)."""
    out = {"setup": {}, "classes": {}, "nets": {}}
    m = re.search(r"\n\s*\(setup\b(.*?)\n\s*\(pcbplotparams", pcb_text or "", re.S)
    if m:
        for tok, val in re.findall(r"\(([a-z_0-9]+)\s+([^()\s]+)\)", m.group(1)):
            out["setup"].setdefault(tok, val)
    for cm in re.finditer(r"\(net_class\s+(\"(?:[^\"\\]|\\.)*\"|[^\s()]+)\s+(?:\"(?:[^\"\\]|\\.)*\"|[^\s()]+)?(.*?)\n\s*\)",
                          pcb_text or "", re.S):
        name = cm.group(1)
        name = json.loads(name) if name.startswith('"') else name
        body = cm.group(2)
        vals = {}
        for tok, val in re.findall(r"\(([a-z_0-9]+)\s+([^()\s\"]+)\)", body):
            if tok != "add_net":
                vals[tok] = val
        out["classes"][name] = vals
        for q in re.findall(r"\(add_net\s+(\"(?:[^\"\\]|\\.)*\"|[^\s()]+)\)", body):
            out["nets"][new_overbar(json.loads(q) if q.startswith('"') else q)] = name
    return out


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def provenance(item, ref_value, txt, own_pro):
    """Where a reference item's value comes from: its board's own text, KiCad's default, or unexplained."""
    if own_pro:
        return "board .kicad_pro text" if ref_value is not _MISSING else "KiCad default (key absent from the file)"
    if txt is None:
        return None
    parts = item.split(".")
    if parts[0] == "rules":
        tok = SETUP_TOKEN.get(item)
        if tok and tok in txt["setup"]:
            v = _num(txt["setup"][tok])
            ok = v is not None and same(v, _num(ref_value))
            return "board text: (setup (%s %s))%s" % (tok, txt["setup"][tok], "" if ok else " -- value differs")
        dflt = KICAD_DEFAULT_RULES.get(parts[1], _MISSING)
        if dflt is not _MISSING and same(dflt, ref_value):
            return "KiCad default (no setup token)"
        return "unexplained: no setup token, not KiCad's default %r" % (dflt,)
    if parts[0] == "classes" and len(parts) >= 3:
        cname, field = item[len("classes."):].rsplit(".", 1)   # a class name may hold a dot (H22 DDR3_CTRL_LM1.0)
        tok = NETCLASS_TOKEN.get(field)
        cl = txt["classes"].get(cname)
        if cl is not None and tok in cl:
            ok = same(_num(cl[tok]), _num(ref_value))
            return "board text: (net_class %s (%s %s))%s" % (cname, tok, cl[tok], "" if ok else " -- value differs")
        if cname == "Default" and SETUP_DEFAULT_CLASS.get(field) in txt["setup"]:
            t2 = SETUP_DEFAULT_CLASS[field]
            ok = same(_num(txt["setup"][t2]), _num(ref_value))
            return "board text: (setup (%s %s))%s" % (t2, txt["setup"][t2], "" if ok else " -- value differs")
        dflt = KICAD_DEFAULT_CLASS.get(field, _MISSING)
        if dflt is not _MISSING and same(dflt, ref_value):
            return "KiCad default (the class has no %s)" % (tok or field)
        if field in ("priority",) + CLASS_INFO_FIELDS:
            return "KiCad (not rule text)"
        return "unexplained: no net_class field, not KiCad's default %r" % (dflt,)
    if item == "netclass_patterns":
        got = set(ref_value or ())
        want = {(c, n) for n, c in txt["nets"].items()}
        return "board text: add_net lines (%d nets in %d net_class blocks)%s" % (
            len(txt["nets"]), len(txt["classes"]),
            ", the same (class, net) set" if got == want else
            " -- %d patterns not from an add_net line, %d add_net lines not a pattern" % (len(got - want), len(want - got)))
    return None


# ---------------------------------------------------------------------------------------------------------- checks

def check_board(spec):
    """-> {"id", "rows": [...], "mismatches": n, "error": str|None}"""
    bid = spec.get("id")
    s0 = spec["s0"]
    res = {"id": bid, "ref": spec.get("ref"), "ref_kind": spec.get("ref_kind"), "rows": [], "error": None}
    rows = res["rows"]

    def row(group, item, s0v, refv, gated=True, equal=None, prov=None):
        eq = same(s0v, refv) if equal is None else equal
        rows.append({"group": group, "item": item, "s0": s0v, "ref": refv, "gated": gated, "equal": bool(eq),
                     "provenance": prov})

    try:
        rep = load_json(os.path.join(s0, "ingest_report.json"))
        own = rep.get("own_rules")
        if not own:
            raise ValueError("ingest_report.json has no own_rules block (S0 ran with PCBR_S0_OWNRULES off)")
        bare = os.path.join(s0, "bare.kicad_pro")
        s0pro = load_json(bare)
        ref = judged_project(spec["ref"])
    except (OSError, ValueError, KeyError) as ex:
        res["error"] = "%s: %s" % (type(ex).__name__, ex)
        res["mismatches"] = None
        return res
    txt = None
    own_pro = False
    if spec.get("orig"):
        own_pro = os.path.exists(os.path.splitext(spec["orig"])[0] + ".kicad_pro")
        if not own_pro:
            with open(spec["orig"], encoding="utf-8", errors="replace") as f:
                txt = board_text_rules(f.read())
    vals = own.get("values") or {}
    # -- staging
    row("staging", "own_rules.switch", own.get("switch"), True)
    row("staging", "own_rules.applied", own.get("applied"), True)
    src = own.get("source") or ""
    if spec.get("orig"):   # the source the ruling gives the board: its own file, else strip's kept file (remedy (a))
        row("staging", "own_rules.source", src, SRC_BOARD if own_pro else SRC_STRIP)
    else:
        row("staging", "own_rules.source", src, src, gated=False)
    row("staging", "bare.kicad_pro sha256 = own_rules.pro_sha256", sha256_file(bare), own.get("pro_sha256"))
    if src and src != SRC_BOARD:
        p = os.path.join(s0, "_ownrules", "s0_own.kicad_pro")
        row("staging", "_ownrules/s0_own.kicad_pro sha256 = pro_sha256",
            sha256_file(p) if os.path.exists(p) else None, own.get("pro_sha256"))
    if src == SRC_STRIP:   # the staged file is strip's kept file, byte for byte (its exclusions already emptied)
        k = os.path.join(s0, "input", *KEPT_FILE.split("/"))
        row("staging", "input/%s sha256 = own_rules.kept_sha256 = pro_sha256" % KEPT_FILE,
            sha256_file(k) if os.path.exists(k) else None, own.get("kept_sha256"),
            equal=os.path.exists(k) and sha256_file(k) == own.get("kept_sha256") == own.get("pro_sha256"))
        ex = _get(load_json(k), "board", "design_settings", "drc_exclusions") if os.path.exists(k) else None
        row("staging", "kept file's drc_exclusions (empty or absent)", ex, [],
            equal=os.path.exists(k) and (ex == [] or ex == _MISSING))
    # -- file: rules, severities, layer pairs
    for sect, gated in (("rules", True), ("rule_severities", True)):
        a, b = _get(s0pro, "board", "design_settings", sect), _get(ref, "board", "design_settings", sect)
        a = a if isinstance(a, dict) else {}
        b = b if isinstance(b, dict) else {}
        for k in sorted(set(a) | set(b)):
            item = "%s.%s" % (sect, k)
            rv = b.get(k, _MISSING)
            if sect == "rules":
                prov = provenance(item, rv, txt, own_pro)
            elif own_pro:
                prov = "board .kicad_pro text" if rv is not _MISSING else "KiCad default (key absent from the file)"
            else:
                prov = "KiCad default (a KiCad 5 board has no severity text)" if txt is not None else None
            row("file", item, a.get(k, _MISSING), rv, gated, prov=prov)
    lp_a, lp_b = _get(s0pro, "board", "layer_pairs"), _get(ref, "board", "layer_pairs")
    row("file", "layer_pairs", lp_a, lp_b, prov="board .kicad_pro text" if own_pro else "KiCad (no rule text)")
    # -- file: classes
    ca, cb = _classes(s0pro), _classes(ref)
    for cname in sorted(set(ca) | set(cb), key=lambda n: (n != "Default", n)):
        # a class on one side only: one row per field of the side that has it (the other side "(absent)")
        fa, fb = ca.get(cname, {}), cb.get(cname, {})
        for fld in sorted(set(fa) | set(fb)):
            if fld == "name":
                continue
            item = "classes.%s.%s" % (cname, fld)
            rv = fb.get(fld, _MISSING) if cname in cb else _MISSING
            row("file", item, fa.get(fld, _MISSING) if cname in ca else _MISSING, rv, gated=fld not in CLASS_INFO_FIELDS,
                prov=provenance(item, rv, txt, own_pro) if cname in cb else None)
    pa, pb = _patterns(s0pro), _patterns(ref)
    row("file", "netclass_patterns", "%d patterns" % len(pa), "%d patterns" % len(pb), equal=pa == pb,
        prov=provenance("netclass_patterns", pb, txt, own_pro) if txt else
        ("board .kicad_pro text" if own_pro else None))
    if pa != pb:
        sa, sb = set(pa), set(pb)
        rows[-1]["detail"] = {"only_s0": sorted(sa - sb)[:20], "only_ref": sorted(sb - sa)[:20],
                              "n_only_s0": len(sa - sb), "n_only_ref": len(sb - sa)}
    row("file", "netclass_assignments", _assignments(s0pro), _assignments(ref),
        prov="board .kicad_pro text" if own_pro else "KiCad (no assignment text)")
    # -- compiled values
    rb = _get(ref, "board", "design_settings", "rules")
    rb = rb if isinstance(rb, dict) else {}
    for k, rk in BOARD_RULE.items():
        want = rb.get(rk, KICAD_DEFAULT_RULES.get(rk))
        row("compiled", "values.board.%s (rules.%s%s)" % (k, rk, "" if rk in rb else ", KiCad default"),
            (vals.get("board") or {}).get(k), to_nm(want))
    vc = vals.get("classes") or {}
    for cname in sorted(set(vc) | set(cb), key=lambda n: (n != "Default", n)):
        if cname not in cb:
            row("compiled", "values.classes.%s" % cname, "compiled", _MISSING)
            continue
        if cname not in vc:
            row("compiled", "values.classes.%s" % cname, _MISSING, "defined")
            continue
        for fld in CLASS_FIELDS:
            rv = cb[cname].get(fld)
            if rv is None and cname == "Default":
                rv = KICAD_DEFAULT_CLASS.get(fld)
            row("compiled", "values.classes.%s.%s" % (cname, fld), vc[cname].get(fld),
                to_nm(rv) if rv is not None else _MISSING)
    nn = vals.get("net_netclass") or {}
    diff = [(n, c, net_class_of(ref, n)) for n, c in sorted(nn.items()) if _cls_set(c) != _cls_set(net_class_of(ref, n))]
    row("compiled", "values.net_netclass (%d nets)" % len(nn), "%d nets differ" % len(diff), "0 nets differ",
        equal=not diff)
    if diff:
        rows[-1]["detail"] = [{"net": n, "s0": c, "ref": r} for n, c, r in diff[:25]]
        rows[-1]["n_differ"] = len(diff)
    # -- info: the design_settings keys S0 does not read
    da, db = _get(s0pro, "board", "design_settings"), _get(ref, "board", "design_settings")
    for k in sorted((set(da) if isinstance(da, dict) else set()) | (set(db) if isinstance(db, dict) else set())):
        if k in ("rules", "rule_severities"):
            continue
        row("info", "design_settings.%s" % k, _get(s0pro, "board", "design_settings", k),
            _get(ref, "board", "design_settings", k), gated=False)
    res["mismatches"] = sum(1 for r in rows if r["gated"] and not r["equal"])
    return res


def _short(v):
    s = json.dumps(v, sort_keys=True) if not isinstance(v, str) else v
    return s if len(s) <= 60 else s[:57] + "..."


def write_md(results, path):
    out = ["# PCBR_S0_OWNRULES check: S0 vs the judged project file, item by item", ""]
    for r in results:
        out.append("## %s (%s: %s)" % (r["id"], r.get("ref_kind"), os.path.basename(r.get("ref") or "")))
        if r["error"]:
            out += ["", "ERROR: %s" % r["error"], ""]
            continue
        out += ["", "gated mismatches: %d" % r["mismatches"], "",
                "| group | item | S0 | reference | equal | gated | provenance of the reference value |",
                "|---|---|---|---|---|---|---|"]
        for x in r["rows"]:
            if x["group"] == "info":
                continue
            out.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                x["group"], x["item"], _short(x["s0"]).replace("|", "/"), _short(x["ref"]).replace("|", "/"),
                "yes" if x["equal"] else "**NO**", "yes" if x["gated"] else "no", x.get("provenance") or ""))
        out.append("")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")


def main(argv):
    if len(argv) < 2:
        sys.stderr.write(__doc__)
        return 2
    spec = load_json(argv[1])
    results = [check_board(s) for s in spec]
    rc = 0
    for r in results:
        if r["error"]:
            sys.stderr.write("ownrules_check %s: cannot check: %s\n" % (r["id"], r["error"]))
            rc = max(rc, 2)
            continue
        bad = [x for x in r["rows"] if x["gated"] and not x["equal"]]
        for x in bad:
            sys.stderr.write("ownrules_check %s MISMATCH %s: S0 %s, reference %s\n"
                             % (r["id"], x["item"], _short(x["s0"]), _short(x["ref"])))
        if bad and rc == 0:
            rc = 1
        print(json.dumps({"id": r["id"], "mismatches": len(bad), "rows": len(r["rows"])}))
    if "--out" in argv:
        with open(argv[argv.index("--out") + 1], "w", encoding="utf-8") as f:
            json.dump(results, f, indent=1)
    if "--md" in argv:
        write_md(results, argv[argv.index("--md") + 1])
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
