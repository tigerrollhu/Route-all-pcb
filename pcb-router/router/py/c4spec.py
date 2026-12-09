"""c4spec: the spec view of a judge pack's c4 constraints, the router's only c4 rule input (design\\NEXT_RUNGS_PAIRS_TUNE_FABLE.md
3.0; director's ruling RA 11-18 with its points (a)-(f) of 14:4x, design\\GATE_TEXT_AUDIT_20261118.md §3). Run once per
judge pack, outside the router process, like the copper strip step.

  venv python -I c4spec.py build <K9 root> <spec dir> [--slugs a,b,..]
  venv python -I c4spec.py leak  <K9 root> <scratch dir> [--slugs a,b,..]
  venv python -I c4spec.py verify <spec dir>

build: for every board <K9>\\<slug> with constraints\\report.json, writes <spec dir>\\<slug>\\spec.kicad_dru and
  spec_groups.json, and <spec dir>\\c4spec_manifest.json (sha256 of every output and of every input file read, the pairs
  dropped by rule (a), the windows left out). It refuses an output path inside the K9 root or under any folder named
  `constraints` (RA (b)).
leak: the perturbation leak test (3.0, RA), on a scratch copy of the pack (never the judge directory; the copy's
  constraint folders are named `cons`, so nothing is written into a `constraints` folder):
  B every field of report.json that build may not read is perturbed (the human side: human, human_gaps, human_U, tol,
    lo, hi, U, reported, the windows, own_widened, own_original, validation, ...), every number of hard.kicad_dru (the
    widened values), and every copper field of nets.json (len, nseg, narc, nvia, layers, tuning_patterns);
  C hard.kicad_dru removed and the report's human side perturbed with another seed;
  F (RA (a)) the membership rebuilt by the judge's own classification (constraints\\run_board.py Board.classify, imported
    in this test only) from nets.json with the human board's tracks and tuning patterns removed, against the same
    rebuild from the unchanged nets.json;
  all of them must leave both outputs byte-identical. Positive controls: a changed spec value (D) and a changed
  membership (E) must change both outputs. Exit 0 = pass.
verify: the manifest's sha256 against the files.

What build reads, and nothing else:
- report.json: skew_groups[] id, kind, family, nets, fromto, spec; dp_rules[] id, iface, pairs, noms, spec_lo, spec_hi;
  dps_rules[] id, iface, pairs, spec; the number of len_rules (manifest only). Never human, human_gaps, human_U, tol,
  lo, hi, U, reported, window, tmin, tmax.
- nets.json: the `netclass` of the nets of iface-"other" pairs only, for rule (a).
- the board's own rule file (<K9>\\<slug>\\ref_refill.kicad_dru, else ref.kicad_dru, else orig.kicad_dru), copied
  verbatim as section 0: the file S0 reads today without --dru, so the own rules reach S0 as today when a stage passes
  spec.kicad_dru as S0's --dru (ingest.py's --dru replaces the board's own file; RA (f)).
- never hard.kicad_dru: no promoted or widened (`__ht`, `__htw`) copy, no length window (ruling RE).

Rule (a): the judge gives an unclassified ("other") pair rules when the designer marked it: a non-Default net class, a
diff-pair tuning pattern on the human board, or an own diff-pair rule (run_board.py:168-173). The tuning pattern is human
routing, so a pair marked by it alone is dropped: in a pair group (dp_rules) every pair is free of own diff-pair rules
(run_board.py:198), so it stays only with a non-Default class on one of its nets; in an intra-pair skew group (dps_rules)
it stays with a non-Default class, or when its pair group left it out (that is, an own diff-pair rule may match it).

spec.kicad_dru: (version 1); section 0 = the own rules verbatim; section 2 = the judge's reconstructed rules under the
judge's names and conditions (membership as report.json, less rule (a)), at spec values: `HT_<id>` skew (max spec),
`HT_<id>_D` diff_pair_gap (min spec_lo, opt noms[0], max spec_hi) + diff_pair_uncoupled (max SPEC_TABLE's 5 mm, RA (f)),
`HT_<id>_S` skew (max spec) (within_diff_pairs). spec_groups.json: the same groups as data (mm), keys sorted.
"""
import hashlib
import json
import os
import random
import re
import shutil
import sys

VERSION = 2
# RA (f): report.json carries no spec-side uncoupled length, so the value comes from this table, with its source
SPEC_TABLE = {"uncoupled_max_mm": (5.0, "hardtier\\CONSTRAINTS.md spec table, 'diff-pair uncoupled length 5.0 mm: 5 mm max "
                                        "uncoupled (the KiCad 9 vme-wren demo's own zdiff rules)', = constraints\\hardrules.py "
                                        "UNCOUPLED_SPEC[0]; typical/unconfirmed")}
UNCOUPLED_SPEC_MM = SPEC_TABLE["uncoupled_max_mm"][0]
OWN_DRU = ("ref_refill.kicad_dru", "ref.kicad_dru", "orig.kicad_dru")   # the board's own rule file, first present
MANIFEST = "c4spec_manifest.json"
OUTPUTS = ("spec.kicad_dru", "spec_groups.json")
CONS = "constraints"       # the judge pack's constraint folder name (a scratch copy uses SCRATCH_CONS)
SCRATCH_CONS = "cons"
COPPER_FIELDS = ("len", "nseg", "narc", "nvia", "layers")   # nets.json fields measured on the human's copper

# the fields of report.json build reads (the leak test perturbs every other one)
READ = {
    "skew_groups": ("id", "kind", "family", "nets", "fromto", "spec"),
    "dp_rules": ("id", "iface", "pairs", "noms", "spec_lo", "spec_hi"),
    "dps_rules": ("id", "iface", "pairs", "spec"),
}


class Refused(Exception):
    pass


# ------------------------------------------------------------------ rule text (the judge's writer, constraints\run_board.py
# and hardrules.py, copied so that the spec rules carry the judge's names and conditions byte for byte)
def _fmt(x):
    return ("%.4f" % x).rstrip("0").rstrip(".") + "mm"


def _q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _emit_rule(name, constraints, condition):
    out = ["(rule " + _q(name), "\t(severity error)"]
    for c in constraints:
        parts = ["(constraint " + c["type"]]
        for k in ("min", "opt", "max"):
            if c.get(k) is not None:
                parts.append("(%s %s)" % (k, _fmt(float(c[k]))))
        for fl in c.get("flags", []):
            parts.append("(%s)" % fl)
        out.append("\t" + " ".join(parts) + ")")
    if condition:
        out.append("\t(condition " + _q(condition) + ")")
    out[-1] += ")"
    return "\n".join(out)


def _safe_name(n):
    return n.replace("\\", "?").replace("'", "?").replace('"', "?")


def _name_cond(names):
    return " || ".join("A.NetName == '%s'" % n for n in names)


def _group_cond(nets_, fromto):
    plain = [n for n in nets_ if n not in fromto]
    parts = []
    if plain:
        parts.append(_name_cond(plain))
    by = {}
    for n, ft in fromto.items():
        if n in nets_:
            by.setdefault(tuple(ft), []).append(n)
    for (a, b), lst in sorted(by.items()):
        parts.append("((%s) && A.fromTo('%s-*','%s-*'))" % (_name_cond(sorted(lst)), a, b))
    return " || ".join(parts)


def _cond(names, fromto=None):
    names = [_safe_name(n) for n in names]
    if fromto:
        return _group_cond(names, {_safe_name(k): v for k, v in fromto.items()})
    return _name_cond(names)


# ------------------------------------------------------------------ paths (RA (b))
def _parts(path):
    return [x.lower() for x in re.split(r"[\\/]+", os.path.abspath(path)) if x]


def _inside(path, root):
    a, b = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(root))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def check_out(path, k9):
    """Every path build or leak writes: never inside the K9 root, never under a folder named `constraints`."""
    if k9 and _inside(path, k9):
        raise Refused("c4spec: %s lies inside the judge pack %s" % (path, k9))
    if CONS in _parts(path):
        raise Refused("c4spec: %s lies under a constraints folder" % path)
    return path


# ------------------------------------------------------------------ one board
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _num(x):
    return None if x is None else float(x)


def _non_default(netclass):
    return any(c and c != "Default" for c in (netclass or "Default").split(","))


def spec_view(rep, netclass):
    """report.json (the READ fields) and the nets' classes -> (length groups, pair groups, intra-pair groups, dropped)."""
    lg, pg, sg, dropped = [], [], [], []
    for g in rep.get("skew_groups") or []:
        lg.append({"rule": "HT_" + g["id"], "id": g["id"], "kind": g.get("kind"), "family": g.get("family"),
                   "nets": list(g["nets"]), "fromto": {k: list(v) for k, v in (g.get("fromto") or {}).items()},
                   "tol_mm": _num(g.get("spec"))})
    dp_pairs = {}
    for g in rep.get("dp_rules") or []:
        pairs = [list(p) for p in g["pairs"]]
        dp_pairs[g["id"]] = [tuple(p) for p in pairs]
        if g.get("iface") == "other":   # rule (a): no own diff-pair rule matches a pair here (run_board.py:198)
            keep = [p for p in pairs if any(_non_default(netclass.get(n)) for n in p)]
            dropped += [("dp", g["id"], p) for p in pairs if p not in keep]
            pairs = keep
        if not pairs:
            continue
        noms = [float(x) for x in (g.get("noms") or [])]
        pg.append({"rule": "HT_" + g["id"] + "_D", "id": g["id"], "iface": g.get("iface"), "pairs": pairs,
                   "gap_min_mm": _num(g.get("spec_lo")), "gap_opt_mm": noms[0] if noms else None,
                   "gap_max_mm": _num(g.get("spec_hi")), "noms_mm": noms, "uncoupled_max_mm": UNCOUPLED_SPEC_MM})
    for g in rep.get("dps_rules") or []:
        pairs = [list(p) for p in g["pairs"]]
        if g.get("iface") == "other":   # rule (a): kept by a class, or by an own diff-pair rule (not in its pair group)
            keep = [p for p in pairs if any(_non_default(netclass.get(n)) for n in p) or tuple(p) not in dp_pairs.get(g["id"], [])]
            dropped += [("dps", g["id"], p) for p in pairs if p not in keep]
            pairs = keep
        if not pairs:
            continue
        sg.append({"rule": "HT_" + g["id"] + "_S", "id": g["id"], "iface": g.get("iface"), "pairs": pairs,
                   "skew_max_mm": _num(g.get("spec"))})
    return lg, pg, sg, dropped


def own_rules_file(kd):
    for name in OWN_DRU:
        if os.path.exists(os.path.join(kd, name)):
            return os.path.join(kd, name)
    return None


def read_netclass(nets_json, rep):
    """nets.json's `netclass` of the nets of iface-"other" pairs (rule (a)); nothing else of the file is kept"""
    want = {n for key in ("dp_rules", "dps_rules") for g in rep.get(key) or [] if g.get("iface") == "other"
            for p in g["pairs"] for n in p}
    if not want:
        return {}
    if not os.path.exists(nets_json):   # check 丙-6: rule (a) needs the classes; never drop every "other" pair
        raise Refused("c4spec: %s is missing, and rule (a) needs the classes of %d net(s) of 'other' pairs"
                      % (nets_json, len(want)))
    with open(nets_json, encoding="utf-8") as f:
        nets = json.load(f).get("nets") or {}
    return {n: (nets.get(n) or {}).get("netclass") for n in want}


def build_board(kd, slug, out_dir, k9=None, cons=CONS):
    """Writes <out_dir>\\spec.kicad_dru and spec_groups.json for <kd> (= <K9>\\<slug>); -> manifest entry."""
    rp = os.path.join(kd, cons, "report.json")
    with open(rp, encoding="utf-8") as f:
        rep = json.load(f)
    npth = os.path.join(kd, cons, "nets.json")
    netclass = read_netclass(npth, rep)
    lg, pg, sg, dropped = spec_view(rep, netclass)
    own = own_rules_file(kd)
    own_text = ""
    if own:
        with open(own, encoding="utf-8") as f:
            own_text = f.read()
    L = ["(version 1)", "",
         "# c4spec %d: spec view of %s for the router (design\\NEXT_RUNGS_PAIRS_TUNE_FABLE.md 3.0, ruling RA 11-18)." % (VERSION, slug),
         "# Section 0: this board's own rules (%s), verbatim. Section 2: the judge's reconstructed rules, membership as" % (
             os.path.basename(own) if own else "none"),
         "# report.json, spec values only. No length window, no promoted or widened copy of an own rule, no pair marked",
         "# only by a tuning pattern.",
         "", "# ===== section 0: this board's own rules, verbatim"]
    for line in own_text.splitlines():
        if line.strip().startswith("(version"):
            continue
        L.append(line)
    L += ["", "# ===== section 2: reconstructed constraints at spec values (gap window = spec; uncoupled max = %s)" % _fmt(UNCOUPLED_SPEC_MM)]
    skipped = []
    for g in lg:
        if g["tol_mm"] is None:
            skipped.append(g["rule"])
            continue
        L.append("# %s: %d nets, spec %.3f mm" % (g["id"], len(g["nets"]), g["tol_mm"]))
        L.append(_emit_rule(g["rule"], [{"type": "skew", "max": g["tol_mm"]}], _cond(g["nets"], g["fromto"])))
    for g in pg:
        names = [n for p in g["pairs"] for n in p]
        L.append("# %s: %d pairs, nominal gap %s mm" % (g["iface"], len(g["pairs"]), g["noms_mm"]))
        L.append(_emit_rule(g["rule"], [
            {"type": "diff_pair_gap", "min": g["gap_min_mm"], "opt": g["gap_opt_mm"], "max": g["gap_max_mm"]},
            {"type": "diff_pair_uncoupled", "max": g["uncoupled_max_mm"]}], _cond(names)))
    for g in sg:
        if g["skew_max_mm"] is None:
            skipped.append(g["rule"])
            continue
        names = [n for p in g["pairs"] for n in p]
        L.append(_emit_rule(g["rule"], [{"type": "skew", "max": g["skew_max_mm"], "flags": ["within_diff_pairs"]}], _cond(names)))
    L.append("")
    groups = {"c4spec": VERSION, "slug": slug, "units": "mm", "length_groups": lg, "pair_groups": pg, "intra_skew_groups": sg,
              "uncoupled_max_source": SPEC_TABLE["uncoupled_max_mm"][1],
              "left_out": {"rules_without_spec": skipped, "length_windows": "all (ruling RE)",
                           "own_rule_copies": "hard.kicad_dru section 1 (promoted and __htw widened copies): not read",
                           "pairs_marked_only_by_a_tuning_pattern": "dropped (RA (a)); listed in the manifest"},
              "own_rules_file": os.path.basename(own) if own else None}
    for n in OUTPUTS:
        check_out(os.path.join(out_dir, n), k9)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "spec.kicad_dru"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L))
    with open(os.path.join(out_dir, "spec_groups.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(groups, indent=1, sort_keys=True) + "\n")
    inputs = {cons + "/report.json": sha256_file(rp)}
    if netclass:
        inputs[cons + "/nets.json"] = sha256_file(npth)
    if own:
        inputs[os.path.basename(own)] = sha256_file(own)
        same = {n: sha256_file(os.path.join(kd, n)) == inputs[os.path.basename(own)]
                for n in OWN_DRU if n != os.path.basename(own) and os.path.exists(os.path.join(kd, n))}
    else:
        same = {}
    return {"outputs": {n: sha256_file(os.path.join(out_dir, n)) for n in OUTPUTS}, "inputs": inputs,
            "own_rules_copies_equal": same, "dropped_rule_a": [list(x) for x in dropped],
            "counts": {"length_groups": len(lg), "length_nets": sum(len(g["nets"]) for g in lg), "pair_groups": len(pg),
                       "pairs": sum(len(g["pairs"]) for g in pg), "intra_skew_groups": len(sg),
                       "intra_skew_pairs": sum(len(g["pairs"]) for g in sg),
                       "length_windows_left_out": len(rep.get("len_rules") or []),
                       "rules_without_spec": len(skipped), "dropped_rule_a": len(dropped)}}


def slugs_of(k9, only=None, cons=CONS):
    out = []
    for s in sorted(os.listdir(k9)):
        if os.path.exists(os.path.join(k9, s, cons, "report.json")) and (not only or s in only):
            out.append(s)
    return out


def build(k9, spec_dir, only=None, quiet=False, cons=CONS, judge_root=None):
    """judge_root: the real pack's root that no output may enter (default: k9 itself)"""
    jr = judge_root or k9
    check_out(os.path.join(spec_dir, MANIFEST), jr)
    man = {"tool": "c4spec.py", "version": VERSION, "tool_sha256": sha256_file(os.path.abspath(__file__)),
           "k9_root": os.path.abspath(k9), "spec_table": {k: list(v) for k, v in SPEC_TABLE.items()}, "boards": {}}
    for s in slugs_of(k9, only, cons):
        man["boards"][s] = build_board(os.path.join(k9, s), s, os.path.join(spec_dir, s), jr, cons)
        if not quiet:
            c = man["boards"][s]["counts"]
            print("%-50s length %3d (%4d nets)  pair %3d (%4d)  intra %3d  windows left out %d  dropped (a) %d" % (
                s, c["length_groups"], c["length_nets"], c["pair_groups"], c["pairs"], c["intra_skew_groups"],
                c["length_windows_left_out"], c["dropped_rule_a"]), flush=True)
    with open(os.path.join(spec_dir, MANIFEST), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(man, indent=1, sort_keys=True) + "\n")
    return man


def verify(spec_dir):
    with open(os.path.join(spec_dir, MANIFEST), encoding="utf-8") as f:
        man = json.load(f)
    bad = []
    for s, e in man["boards"].items():
        for n, h in e["outputs"].items():
            p = os.path.join(spec_dir, s, n)
            if not os.path.exists(p) or sha256_file(p) != h:
                bad.append((s, n))
    return man, bad


# ------------------------------------------------------------------ the leak test
_NUM_RE = re.compile(r"(-?\d+(?:\.\d+)?)(\s*(?:mm|mil|um|in)?)")
_DRU_NUM_RE = re.compile(r"\((min|opt|max) (-?\d+(?:\.\d+)?)(mm|mil|um|in)?\)")


def _perturb_value(v, rnd):
    """every number (and number-like string) changed; structure kept"""
    if isinstance(v, bool):
        return not v
    if isinstance(v, (int, float)):
        return round(v * 1.37 + 0.123 + rnd.random(), 4)
    if isinstance(v, str):
        return _NUM_RE.sub(lambda m: "%s%s" % (round(float(m.group(1)) * 1.37 + 0.123, 4), m.group(2)), v) if _NUM_RE.search(v) else v + "_x"
    if isinstance(v, list):
        return [_perturb_value(x, rnd) for x in v] + ([7.77] if all(isinstance(x, (int, float)) for x in v) else [])
    if isinstance(v, dict):
        return {k: _perturb_value(x, rnd) for k, x in v.items()}
    return v


def perturb_report(rep, seed=0):
    """every field build may not read changed; the READ fields untouched"""
    rnd = random.Random(seed)
    out = {}
    for k, v in rep.items():
        if k in READ:
            lst = []
            for g in v:
                lst.append({kk: (vv if kk in READ[k] else _perturb_value(vv, rnd)) for kk, vv in g.items()})
                for extra in ("human", "tol", "U", "lo", "hi", "human_gaps", "human_U"):   # present on every group, perturbed
                    if extra not in lst[-1] and extra not in READ[k]:
                        lst[-1][extra] = round(rnd.random() * 9, 3)
            out[k] = lst
        elif k == "len_rules":
            out[k] = [{kk: (vv if kk == "id" else _perturb_value(vv, rnd)) for kk, vv in g.items()} for g in v]
        elif k in ("slug", "n"):
            out[k] = v
        else:
            out[k] = _perturb_value(v, rnd)
    return out


def perturb_dru(text, seed=0):
    """every (min|opt|max) number of hard.kicad_dru changed (the widened values, and the rest), plus one extra rule"""
    rnd = random.Random(seed)
    t = _DRU_NUM_RE.sub(lambda m: "(%s %s%s)" % (m.group(1), round(float(m.group(2)) * 1.37 + 0.011 + rnd.random(), 4), m.group(3) or ""), text)
    return t + '\n(rule "HT_leak_probe__htw0"\n\t(severity error)\n\t(constraint skew (max 99.9mm))\n\t(condition "A.NetName == \'X\'"))\n'


def strip_copper(nets_doc, perturb=False, seed=0):
    """nets.json with the human board's tracks and tuning patterns removed (perturb: changed instead of zeroed)"""
    rnd = random.Random(seed)
    d = dict(nets_doc)
    d["tuning_patterns"] = [] if not perturb else [{"net": n, "mode": "diff_pair", "tmin": 1.0, "tmax": 2.0, "target": 1.5}
                                                  for n in list(d.get("nets") or {})[:5]]
    nets = {}
    for nm, r in (d.get("nets") or {}).items():
        r = dict(r)
        for k in COPPER_FIELDS:
            if k in r:
                r[k] = ([] if k == "layers" else 0) if not perturb else _perturb_value(r[k], rnd)
        nets[nm] = r
    d["nets"] = nets
    return d


def _copy_pack(k9, slugs, dst, judge_root):
    """the files c4spec may touch, and hard.kicad_dru (to be perturbed): small files only; the copy's constraint folder is
    named SCRATCH_CONS"""
    for s in slugs:
        os.makedirs(check_out(os.path.join(dst, s, SCRATCH_CONS), judge_root), exist_ok=True)
        for n in ("report.json", "hard.kicad_dru", "nets.json"):
            src = os.path.join(k9, s, CONS, n)
            if os.path.exists(src):
                shutil.copyfile(src, check_out(os.path.join(dst, s, SCRATCH_CONS, n), judge_root))
        for n in OWN_DRU:
            if os.path.exists(os.path.join(k9, s, n)):
                shutil.copyfile(os.path.join(k9, s, n), check_out(os.path.join(dst, s, n), judge_root))


def _outputs(spec_dir, slugs):
    res = {}
    for s in slugs:
        for n in OUTPUTS:
            with open(os.path.join(spec_dir, s, n), "rb") as f:
                res[(s, n)] = f.read()
    return res


def _judge_classifier():
    """the judge's own membership code (constraints\\run_board.py, hardrules.py), for leak case F only"""
    root = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", CONS))
    if not os.path.exists(os.path.join(root, "run_board.py")):
        root = r"D:\fuether\pcb-route\constraints"
    if root not in sys.path:
        sys.path.insert(0, root)
    import run_board   # noqa: E402  (imports kicad_env for paths only; nothing is run)
    return run_board


def rebuild_membership(rb, slug, bd, nets_doc):
    """report.json's three membership lists, rebuilt by run_board.Board.classify from `nets_doc` and the own rules under
    `bd` (a scratch copy; Board.__init__ is not called, so nothing is created in the judge pack)"""
    b = object.__new__(rb.Board)
    b.slug, b.bd, b.cd = slug, bd, os.path.join(bd, SCRATCH_CONS)
    b.row = rb.ref_row(slug)
    b.n = b.row.get("n") if b.row else None
    b.notes = []
    b.data = json.loads(json.dumps(nets_doc))
    b.nets = b.data["nets"]
    for nm, r in b.nets.items():
        r["name"] = nm
    b.load_own()
    b.classify()
    return {"skew_groups": b.skew_groups, "dp_rules": b.dp_rules, "dps_rules": b.dps_rules, "len_rules": b.len_rules}


def leak(k9, scratch, only=None, quiet=False):
    """-> (ok, summary). Writes only under `scratch` (outside the K9 root and every constraints folder)."""
    check_out(os.path.join(scratch, "x"), k9)
    slugs = slugs_of(k9, only)
    packs = {}
    for name in ("A", "B", "C", "D", "E", "F0", "F1"):
        d = os.path.join(scratch, "pack" + name)
        if os.path.isdir(d):
            shutil.rmtree(d)
        _copy_pack(k9, slugs, d, k9)
        packs[name] = d
    changed_fields, rebuild_same, rb = 0, [], _judge_classifier()
    for s in slugs:
        def path(pk, n):
            return os.path.join(packs[pk], s, SCRATCH_CONS, n)
        # B: every non-read report field, every hard.kicad_dru number, every nets.json copper field perturbed
        rep = json.load(open(path("B", "report.json"), encoding="utf-8"))
        rep2 = perturb_report(rep, seed=sum(map(ord, s)))
        changed_fields += sum(1 for k in rep if json.dumps(rep[k], sort_keys=True) != json.dumps(rep2.get(k), sort_keys=True))
        with open(path("B", "report.json"), "w", encoding="utf-8") as f:
            json.dump(rep2, f, indent=1)
        if os.path.exists(path("B", "hard.kicad_dru")):
            txt = open(path("B", "hard.kicad_dru"), encoding="utf-8").read()
            with open(path("B", "hard.kicad_dru"), "w", encoding="utf-8", newline="\n") as f:
                f.write(perturb_dru(txt, seed=len(s)))
        nets_doc = json.load(open(path("A", "nets.json"), encoding="utf-8"))
        with open(path("B", "nets.json"), "w", encoding="utf-8") as f:
            json.dump(strip_copper(nets_doc, perturb=True, seed=len(s)), f)
        # C: no hard.kicad_dru at all, and the report's human side perturbed with another seed
        if os.path.exists(path("C", "hard.kicad_dru")):
            os.remove(path("C", "hard.kicad_dru"))
        with open(path("C", "report.json"), "w", encoding="utf-8") as f:
            json.dump(perturb_report(rep, seed=12345), f)
        # D: a spec value changed (positive control); E: a membership changed (positive control)
        for pk, mut in (("D", "spec"), ("E", "member")):
            r = json.load(open(path(pk, "report.json"), encoding="utf-8"))
            done = False
            for key, fld in (("skew_groups", "spec"), ("dps_rules", "spec"), ("dp_rules", "spec_lo")):
                for g in r.get(key) or []:
                    if done:
                        break
                    if mut == "spec" and g.get(fld) is not None:
                        g[fld] = float(g[fld]) + 0.0517
                        done = True
                    elif mut == "member" and key == "skew_groups" and len(g["nets"]) > 1:
                        g["nets"] = g["nets"][:-1]
                        done = True
                    elif mut == "member" and key != "skew_groups" and len(g["pairs"]) > 0 and g.get("iface") != "other":
                        g["pairs"] = g["pairs"] + [["LEAK_P", "LEAK_N"]]
                        done = True
            with open(path(pk, "report.json"), "w", encoding="utf-8") as f:
                json.dump(r, f)
        # F (RA (a)): the membership rebuilt by the judge's classification, from nets.json as it is (F0) and with the human
        # board's tracks and tuning patterns removed (F1); the spec-side numbers come with it (noms from the classes)
        for pk, doc in (("F0", nets_doc), ("F1", strip_copper(nets_doc))):
            m = rebuild_membership(rb, s, os.path.join(packs[pk], s), doc)
            r = dict(rep)
            r.update(m)
            with open(path(pk, "report.json"), "w", encoding="utf-8") as f:
                json.dump(r, f)
            with open(path(pk, "nets.json"), "w", encoding="utf-8") as f:
                json.dump(doc, f)
            if pk == "F0":
                same = all(json.dumps([{k: g.get(k) for k in READ[key]} for g in m[key]], sort_keys=True)
                           == json.dumps([{k: g.get(k) for k in READ[key]} for g in rep.get(key) or []], sort_keys=True)
                           for key in READ)
                if same:
                    rebuild_same.append(s)
    outs = {}
    for name in packs:
        od = os.path.join(scratch, "out" + name)
        if os.path.isdir(od):
            shutil.rmtree(od)
        build(packs[name], od, quiet=True, cons=SCRATCH_CONS, judge_root=k9)
        outs[name] = _outputs(od, slugs)
    real = os.path.join(scratch, "outReal")
    if os.path.isdir(real):
        shutil.rmtree(real)
    build(k9, real, only=set(slugs), quiet=True, judge_root=k9)
    outs["real"] = _outputs(real, slugs)
    keys = list(outs["A"])
    same_real = [k for k in keys if outs["A"][k] == outs["real"][k]]
    same_B = [k for k in keys if outs["A"][k] == outs["B"][k]]
    same_C = [k for k in keys if outs["A"][k] == outs["C"][k]]
    same_F = [k for k in keys if outs["F0"][k] == outs["F1"][k]]
    same_FA = [k for k in keys if outs["F1"][k] == outs["A"][k]]

    def both_changed(pk):
        return [s for s in slugs if all(outs["A"][(s, n)] != outs[pk][(s, n)] for n in OUTPUTS)]
    diff_D, diff_E = both_changed("D"), both_changed("E")
    summ = {"boards": len(slugs), "files": len(keys), "report_fields_perturbed": changed_fields,
            "copy_equals_real_pack": len(same_real), "B_identical": len(same_B), "C_identical": len(same_C),
            "F_identical_stripped_vs_unstripped": len(same_F), "F_stripped_identical_to_A": len(same_FA),
            "F_rebuild_reproduces_report_membership": len(rebuild_same), "D_changed": len(diff_D), "E_changed": len(diff_E)}
    n = len(keys)
    ok = (len(slugs) > 0 and len(same_real) == n and len(same_B) == n and len(same_C) == n and len(same_F) == n
          and len(same_FA) == n and len(rebuild_same) == len(slugs)   # check 丙-8: case F valid only with a full rebuild
          and len(diff_D) == len(slugs) and len(diff_E) == len(slugs))
    if not quiet:
        print(json.dumps(summ))
        if len(same_FA) != n:
            print("note: F1 differs from A on %s (rebuild drift, see F_rebuild_reproduces_report_membership)"
                  % sorted({k[0] for k in keys if k not in same_FA})[:10])
        print("LEAK TEST", "PASS" if ok else "FAIL")
    return ok, summ


def main(argv):
    pos = [a for a in argv[1:] if not a.startswith("--")]
    only = None
    if "--slugs" in argv:
        v = argv[argv.index("--slugs") + 1]
        pos.remove(v)
        only = set(v.split(","))
    try:
        if len(pos) == 3 and pos[0] == "build":
            build(pos[1], pos[2], only)
            return 0
        if len(pos) == 3 and pos[0] == "leak":
            ok, _ = leak(pos[1], pos[2], only)
            return 0 if ok else 1
    except Refused as e:
        print(str(e))
        return 3
    if len(pos) == 2 and pos[0] == "verify":
        man, bad = verify(pos[1])
        print("%d boards, %d bad: %s" % (len(man["boards"]), len(bad), bad[:10]))
        return 0 if not bad else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
