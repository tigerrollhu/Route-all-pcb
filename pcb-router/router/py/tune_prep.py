"""M6 (S4 tuning) input: the length groups of one hard board as a `tune_groups.txt` for tune.rs. Owner: M6.

  venv python tune_prep.py <Hxx_slug | ingest dir> <out_dir> [--own] [--drop-pairs]

--own (the automatic path; TUNE_ROOM_DECISION.md §3): nothing of the human board is read (no ref_refill.kicad_pcb, no
  human.routes; it runs with both absent): every NETP line is `NETP <nid> -1 -1 -1 <pad_mst>`, no DIE lines (board.pcbr
  carries DIE, FORMAT item 28, and tune::evaluate uses groups-file DIE only for a board without them), no patterns.txt;
  the header carries `SOURCE own` and tune_prep.json "human": false. The tuner then uses its own constants
  (design\\unified\\CONSTANTS.md, M6 rows). Without --own the file is as before (assisted harness: the human's patterns).
--drop-pairs: the diff-pair nets (board.pcbr DIFFPAIR) leave the RULE and GROUP lists (members-only runs while pairs
  have no own escapes: "pairs absent").
PCBR_TUNE_K9=<dir>: another K9 root (tests: a copy without ref_refill.kicad_pcb, or with a perturbed one).

Sources (read only):
- groups and members: <K9>\\<slug>\\constraints\\report.json `skew_groups` (the judge's reconstructed length groups);
- which length / skew rules match each net: the ingest's constraints.json (`nets[name][type].matches`, file order);
- rule values: the CURRENT <K9>\\<slug>\\constraints\\hard.kicad_dru (the judge's file; A may widen it), matched to the
  constraints.json items by (rule name, constraint type, occurrence); its mtime and size are written as `DRU`;
- meander spacing / amplitude per net class: the median `min_spacing` / `max_amplitude` of the human's KiCad tuning
  patterns of that class (ARCH 3.1), else none (tune.rs then uses max(2 clearance, 3 w));
- the human's tuning per net, for the M6 "meander length added" comparison: the pattern objects' added length
  (members' track + arc length minus the base line, as K6) and the net's octilinear pad MST (the proxy's pin distance).

Output records (FORMAT.md lexical rules: nm integers, percent-encoded names):
  TUNEGROUPS 1
  BOARD <name> <board.pcbr fnv1a64 hex>
  DRU <path> <size> <mtime>
  RULE <k> <fam L|S> <name> <min|-> <max|-> <layers> <from|-> <to|-> <n> <nid>...   (k = constraints.json src, file order)
  GROUP <gi> <id> <kind> <tol_nm> <n> <nid>...
  NETP <nid> <spacing_nm|-1> <amp_nm|-1> <pattern_added_nm|-1> <pad_mst_nm>
  DIE <nid> <ref> <pad> <pad_to_die_nm>            (pads of member nets with a KiCad pad-to-die length)
  END
fam L = a `length` constraint (window [min, max] on the rule's item set), fam S = a `skew` constraint (spread <= max over
the nets whose items the rule wins). Both are KiCad 9 matched-length groups: per (rule, net) the items the rule wins.
"""
import json
import math
import os
import re
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
for p in (HERE, os.path.join(ROOT, "constraints")):
    if p not in sys.path:
        sys.path.insert(0, p)
import pcbr_io  # noqa: E402
import hardrules  # noqa: E402

HT = r"C:\Users\notin\pcb-route-data\runs\pcbr_ht\boards"
K9 = os.environ.get("PCBR_TUNE_K9") or r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
GEN_RE = re.compile(r"\(generated\s*\(uuid [^)]*\)\s*\(type tuning_pattern\)(.*?)\(members((?:\s*\"[^\"]+\")*)\s*\)", re.S)
BLK_RE = re.compile(r"^\t\((segment|arc)\s*\n(.*?)\n\t\)", re.S | re.M)
XY_RE = {k: re.compile(r"\(" + k + r" ([-\d.]+) ([-\d.]+)\)") for k in ("start", "mid", "end")}
NETN_RE = re.compile(r"\(net (\d+)\)")
UUID_RE = re.compile(r"\(uuid \"([^\"]+)\"\)")
NET_RE = re.compile(r"^\t\(net (\d+) \"((?:[^\"\\]|\\.)*)\"\)", re.M)
UNIT = {"mm": 1e6, "mil": 25400.0, "in": 25.4e6, "um": 1e3, "nm": 1.0}


def ingest_dir(arg):
    if os.path.isdir(arg):
        return arg
    for d in sorted(os.listdir(HT)):
        if d == arg or d.startswith(arg + "_"):
            return os.path.join(HT, d)
    raise SystemExit("no ingest dir for %s" % arg)


def k9_slug(ingest):
    base = os.path.basename(os.path.normpath(ingest))
    s = base[1:] if base[:1] in "Hh" and base[1:3].isdigit() else base
    if not os.path.isdir(os.path.join(K9, s)):
        raise SystemExit("no K9 folder %s" % s)
    return s


def nm_of(v):
    if v is None:
        return None
    m = re.match(r"^\s*(-?[\d.]+)\s*([a-z]*)\s*$", str(v))
    if not m:
        raise ValueError("bad value %r" % v)
    return int(round(float(m.group(1)) * UNIT.get(m.group(2) or "mm", 1e6)))


def arc_len(sx, sy, mx, my, ex, ey):
    d = 2 * (sx * (my - ey) + mx * (ey - sy) + ex * (sy - my))
    if abs(d) < 1e-12:
        return math.hypot(ex - sx, ey - sy)
    ux = ((sx * sx + sy * sy) * (my - ey) + (mx * mx + my * my) * (ey - sy) + (ex * ex + ey * ey) * (sy - my)) / d
    uy = ((sx * sx + sy * sy) * (ex - mx) + (mx * mx + my * my) * (sx - ex) + (ex * ex + ey * ey) * (mx - sx)) / d
    r = math.hypot(sx - ux, sy - uy)
    a0, a1, a2 = (math.atan2(y - uy, x - ux) for x, y in ((sx, sy), (mx, my), (ex, ey)))
    tw = 2 * math.pi
    s1, s2 = (a1 - a0) % tw, (a2 - a0) % tw
    return r * (s2 if s1 <= s2 else tw - s2)


def patterns(kpcb):
    """KiCad tuning-pattern objects: per pattern the net, settings and added length per member net (mm)."""
    txt = open(kpcb, encoding="utf-8", errors="replace").read()
    names = {int(m.group(1)): m.group(2) for m in NET_RE.finditer(txt)}
    segs = {}
    for m in BLK_RE.finditer(txt):
        kind, body = m.group(1), m.group(2)
        st, en, nt, ud = XY_RE["start"].search(body), XY_RE["end"].search(body), NETN_RE.search(body), UUID_RE.search(body)
        if not (st and en and nt and ud):
            continue
        sx, sy, ex, ey = float(st.group(1)), float(st.group(2)), float(en.group(1)), float(en.group(2))
        md = XY_RE["mid"].search(body) if kind == "arc" else None
        L = arc_len(sx, sy, float(md.group(1)), float(md.group(2)), ex, ey) if md else math.hypot(ex - sx, ey - sy)
        segs[ud.group(1)] = (int(nt.group(1)), L, (sx, sy), (ex, ey))
    out = []
    for m in GEN_RE.finditer(txt):
        body = m.group(1)
        mem = re.findall(r"\"([^\"]+)\"", m.group(2))

        def g(key):
            mm = re.search(r"\(" + key + r" (\"[^\"]*\"|[^)\s]+)\)", body)
            return mm.group(1).strip('"') if mm else None

        def bl(key):
            mm = re.search(r"\(" + key + r"\s*\(pts\s*\(xy ([-\d.]+) ([-\d.]+)\)\s*\(xy ([-\d.]+) ([-\d.]+)\)", body)
            if not mm:
                return None
            v = [float(x) for x in mm.groups()]
            return math.hypot(v[2] - v[0], v[3] - v[1])
        base, basec = bl("base_line"), bl("base_line_coupled")
        bynet = defaultdict(list)
        for u in mem:
            if u in segs:
                bynet[segs[u][0]].append(segs[u])
        main = g("last_netname")
        added = {}
        for n, ms in bynet.items():
            nm = names.get(n, str(n))
            # added = member length minus the straight span of each member run (the members also hold the untuned
            # leftovers of the tuned segment, so the base line alone undercounts the span)
            key = lambda p: (round(p[0] * 1000), round(p[1] * 1000))  # noqa: E731
            par = {}

            def find(x):
                while par.setdefault(x, x) != x:
                    x = par[x]
                return x
            deg = defaultdict(int)
            for s in ms:
                a, b2 = key(s[2]), key(s[3])
                deg[a] += 1
                deg[b2] += 1
                par[find(a)] = find(b2)
            comp_len, comp_ends = defaultdict(float), defaultdict(list)
            for s in ms:
                comp_len[find(key(s[2]))] += s[1]
            for p, dg in deg.items():
                if dg % 2 == 1:
                    comp_ends[find(p)].append(p)
            tot = 0.0
            for c, L in comp_len.items():
                e = comp_ends[c]
                if len(e) == 2:
                    tot += L - math.hypot((e[0][0] - e[1][0]) / 1000, (e[0][1] - e[1][1]) / 1000)
                else:
                    b0 = base if (nm == main or basec is None) else basec
                    tot += L - (b0 or 0.0)
            added[nm] = tot
        out.append({"net": main, "mode": g("tuning_mode"), "min_spacing": g("min_spacing"),
                    "max_amplitude": g("max_amplitude"), "added": added})
    return out


FP_RE = re.compile(r"^\t\(footprint (.*?)^\t\)", re.S | re.M)
REF_RE = re.compile(r"\(property \"Reference\" \"((?:[^\"\\]|\\.)*)\"")
PAD_RE = re.compile(r"^\t\t\(pad \"((?:[^\"\\]|\\.)*)\"(.*?)^\t\t\)", re.S | re.M)
PADNET_RE = re.compile(r"\(net \d+ \"((?:[^\"\\]|\\.)*)\"\)")
DIE_RE = re.compile(r"\(die_length ([-\d.eE]+)\)")


def pad_die(kpcb):
    """Pads with a pad-to-die length (KiCad 9 adds it to the matched length): [(net name, ref, pad, mm)]."""
    txt = open(kpcb, encoding="utf-8", errors="replace").read()
    out = []
    for fm in FP_RE.finditer(txt):
        body = fm.group(1)
        if "(die_length" not in body:
            continue
        rm = REF_RE.search(body)
        ref = rm.group(1) if rm else "?"
        for pm in PAD_RE.finditer(body):
            d, n = DIE_RE.search(pm.group(2)), PADNET_RE.search(pm.group(2))
            if d and n and float(d.group(1)) != 0.0:
                out.append((n.group(1), ref, pm.group(1), float(d.group(1))))
    return out


LAYER_RE = re.compile(r"\(layer \"?([^\"()\s]+)\"?\)")
BASE_RE = {k: re.compile(r"\(" + k + r"\s*\(pts\s*\(xy ([-\d.]+) ([-\d.]+)\)\s*\(xy ([-\d.]+) ([-\d.]+)\)") for k in ("base_line", "base_line_coupled")}


def write_patterns(kpcb, b, out_path):
    """patterns.txt: `PAT <pi> <mode> <layer> <nmem> <main_nid>`, optional `PBASE|PBASEC <pi> <ax> <ay> <bx> <by>`,
    then `PSEG <pi> <nid> <layer> <ax> <ay> <bx> <by>` / `PARC <pi> <nid> <layer> <sx> <sy> <mx> <my> <ex> <ey>` per member
    (nm, board.pcbr net ids and layer indices; the member's own layer, since the pattern-level layer is often absent)."""
    txt = open(kpcb, encoding="utf-8", errors="replace").read()
    knames = {int(m.group(1)): m.group(2) for m in NET_RE.finditer(txt)}
    nid = {n["name"]: i for i, n in enumerate(b["nets"])}
    lidx = {l["name"]: i for i, l in enumerate(b["layers"])}
    # tracks name canonical layers (F.Cu, In1.Cu, ...); board.pcbr may carry the user names of the layer table
    for lm in re.finditer(r"\(\d+ \"([^\"]+\.Cu)\" (?:signal|power|mixed|jumper)(?: \"([^\"]+)\")?\)", txt):
        if lm.group(2) and lm.group(2) in lidx and lm.group(1) not in lidx:
            lidx[lm.group(1)] = lidx[lm.group(2)]
    items = {}
    for m in BLK_RE.finditer(txt):
        kind, body = m.group(1), m.group(2)
        st, en, nt, ud = XY_RE["start"].search(body), XY_RE["end"].search(body), NETN_RE.search(body), UUID_RE.search(body)
        ly = LAYER_RE.search(body)
        if not (st and en and nt and ud and ly):
            continue
        nm = lambda s: int(round(float(s) * 1e6))  # noqa: E731
        rec = {"kind": kind, "net": nid.get(knames.get(int(nt.group(1)), ""), -1), "layer": lidx.get(ly.group(1), -1),
               "s": (nm(st.group(1)), nm(st.group(2))), "e": (nm(en.group(1)), nm(en.group(2)))}
        if kind == "arc":
            md = XY_RE["mid"].search(body)
            rec["m"] = (nm(md.group(1)), nm(md.group(2)))
        items[ud.group(1)] = rec
    lines = ["PATTERNS 1"]
    n = 0
    for pi, m in enumerate(GEN_RE.finditer(txt)):
        body = m.group(1)
        mem = [items[u] for u in re.findall(r"\"([^\"]+)\"", m.group(2)) if u in items]
        md = re.search(r"\(tuning_mode \"?([a-z_]+)", body)
        ly = LAYER_RE.search(body)
        mn = re.search(r"\(last_netname \"([^\"]*)\"\)", body)
        main = nid.get(mn.group(1), -1) if mn else -1
        lines.append("PAT %d %s %d %d %d" % (pi, md.group(1) if md else "-", lidx.get(ly.group(1), -1) if ly else -1, len(mem), main))
        for key, tag in (("base_line", "PBASE"), ("base_line_coupled", "PBASEC")):
            bm = BASE_RE[key].search(body)
            if bm:
                v = [int(round(float(x) * 1e6)) for x in bm.groups()]
                lines.append("%s %d %d %d %d %d" % (tag, pi, v[0], v[1], v[2], v[3]))
        for r in mem:
            if r["kind"] == "arc":
                lines.append("PARC %d %d %d %d %d %d %d %d %d" % ((pi, r["net"], r["layer"]) + r["s"] + r["m"] + r["e"]))
            else:
                lines.append("PSEG %d %d %d %d %d %d %d" % ((pi, r["net"], r["layer"]) + r["s"] + r["e"]))
        n += 1
    lines.append("END")
    with open(out_path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return n


def octi(a, b):
    dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
    return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)


def octi_mst(pts):
    n = len(pts)
    if n < 2:
        return 0.0
    inT = [False] * n
    d = [float("inf")] * n
    d[0] = 0.0
    tot = 0.0
    for _ in range(n):
        u = min((i for i in range(n) if not inT[i]), key=lambda i: d[i])
        inT[u] = True
        tot += d[u]
        for v in range(n):
            if not inT[v]:
                w = octi(pts[u], pts[v])
                if w < d[v]:
                    d[v] = w
    return tot


def median(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else None


def prep(ingest, out_dir, own=False, drop_pairs=False):
    slug = k9_slug(ingest)
    kd = os.path.join(K9, slug)
    dru_p = os.path.join(kd, "constraints", "hard.kicad_dru")
    rep = json.load(open(os.path.join(kd, "constraints", "report.json"), encoding="utf-8"))
    cons = json.load(open(os.path.join(ingest, "constraints.json"), encoding="utf-8"))
    b = pcbr_io.read_board(os.path.join(ingest, "board.pcbr"))
    nl = len(b["layers"])
    nid = {n["name"]: i for i, n in enumerate(b["nets"])}
    lname = {l["name"]: i for i, l in enumerate(b["layers"])}

    # current rule values, by (name, type, occurrence)
    dru = hardrules.parse_dru(open(dru_p, encoding="utf-8").read())
    cur = {}
    occ = defaultdict(int)
    for r in dru:
        for c in r["constraints"]:
            key = (r["name"], c["type"])
            cur[key + (occ[key],)] = (r, c)
            occ[key] += 1
    occ2 = defaultdict(int)
    src_val = {}
    stale = []
    for it in cons["rules"]:
        key = (it["rule"], it["type"])
        o = occ2[key]
        occ2[key] += 1
        hit = cur.get(key + (o,))
        if hit is None:
            stale.append(it["rule"])
            src_val[it["src"]] = (it["min"], it["max"], it.get("layers"))
            continue
        r, c = hit
        src_val[it["src"]] = (nm_of(c.get("min")), nm_of(c.get("max")), r.get("layer"))
        if it["type"] in ("length", "skew") and " ".join((r.get("condition") or "").split()) != " ".join((it.get("cond") or "").split()):
            stale.append(it["rule"] + " (condition changed)")
    src_rule = {it["src"]: it for it in cons["rules"]}

    def layers_tok(lay):
        if not lay:
            return "*"
        names = [lay] if isinstance(lay, str) else list(lay)
        ids = []
        for nm in names:
            nm = str(nm).strip('"')
            if nm in lname:
                ids.append(lname[nm])
            elif nm in ("outer", "Outer"):
                ids += [0, nl - 1]
            elif nm in ("inner", "Inner"):
                ids += list(range(1, nl - 1))
        return ",".join(str(x) for x in sorted(set(ids))) if ids else "*"

    # --drop-pairs: the diff-pair nets leave every list (pairs absent)
    pair_names = set()
    if drop_pairs:
        for p, n in b.get("diffpairs", []):
            pair_names.update((b["nets"][p]["name"], b["nets"][n]["name"]))
    members = []
    for g in rep["skew_groups"]:
        for nm in g["nets"]:
            if nm in nid and nm not in members and nm not in pair_names:
                members.append(nm)
    rule_nets = defaultdict(list)  # (src, fam) -> nets
    for nm in members:
        ent = cons["nets"].get(nm, {})
        for typ, fam in (("length", "L"), ("skew", "S")):
            for mt in (ent.get(typ) or {}).get("matches", []):
                rule_nets[(mt["src"], fam)].append(nid[nm])
    lines = ["TUNEGROUPS 1"] + (["SOURCE own"] if own else []) + [
        "BOARD %s %s" % (pcbr_io.enc(b["name"]), b["hash"]),
        "DRU %s %d %d" % (pcbr_io.enc(dru_p), os.path.getsize(dru_p), int(os.path.getmtime(dru_p)))]
    widened = []
    # per-net fromTo of the reconstructed skew rules: report.json group "fromto" {net: [from_ref, to_ref]} (the rule
    # condition is `NetName == .. || ((NetName == ..) && A.fromTo('F-*','T-*'))`, so only those nets carry the fromTo)
    grp_ft = {"HT_" + g["id"]: g.get("fromto") or {} for g in rep["skew_groups"]}
    names_of = {i: n["name"] for i, n in enumerate(b["nets"])}
    for (src, fam), nets in sorted(rule_nets.items()):
        it = src_rule[src]
        mn, mx, lay = src_val[src]
        if (mn, mx) != (it["min"], it["max"]):
            widened.append("%s %s: %s..%s -> %s..%s" % (it["rule"], it["type"], it["min"], it["max"], mn, mx))
        terms = defaultdict(list)  # (from, to) -> nets
        if fam == "S" and it["rule"] in grp_ft:
            for n in sorted(set(nets)):
                f = grp_ft[it["rule"]].get(names_of[n])
                terms[(f[0] + "-*", f[1] + "-*") if f else (None, None)].append(n)
        else:  # own length rules (H01): `NetClass == .. && A.fromTo(..)` for every net of the rule
            ft = it.get("fromto") or [None, None]
            terms[(ft[0], ft[1])] = sorted(set(nets))
        for (f, t), ns in sorted(terms.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or "")):
            lines.append("RULE %d %s %s %s %s %s %s %s %d %s" % (
                src, fam, pcbr_io.enc(it["rule"]), "-" if mn is None else mn, "-" if mx is None else mx, layers_tok(lay),
                pcbr_io.enc(f) if f else "-", pcbr_io.enc(t) if t else "-", len(ns), " ".join(str(n) for n in ns)))
    for gi, g in enumerate(rep["skew_groups"]):
        ns = [nid[nm] for nm in g["nets"] if nm in nid and nm not in pair_names]
        lines.append("GROUP %d %s %s %d %d %s" % (gi, pcbr_io.enc(g["id"]), g["kind"], nm_of(g["tol"]), len(ns),
                                                  " ".join(str(n) for n in ns)))
    pads_of = defaultdict(list)
    for p in b["pads"]:
        if p["net"]:
            pads_of[p["net"]].append((p["x"], p["y"]))
    if own:
        # the automatic path reads nothing of the human board: no spacing, amplitude or pattern length, no DIE
        # lines (board.pcbr's DIE records), no patterns.txt
        for nm in members:
            n = nid[nm]
            lines.append("NETP %d -1 -1 -1 %d" % (n, int(round(octi_mst(pads_of.get(n, []))))))
        lines.append("END")
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "tune_groups.txt"), "w", encoding="ascii", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        pt = os.path.join(out_dir, "patterns.txt")
        if os.path.exists(pt):
            os.remove(pt)
        info = {"slug": slug, "dru": dru_p, "dru_mtime": os.path.getmtime(dru_p), "groups": len(rep["skew_groups"]),
                "members": len(members), "rules": len(rule_nets), "stale_rules": sorted(set(stale)), "widened": widened,
                "human": False, "drop_pairs": bool(drop_pairs), "pairs_dropped": sorted(pair_names & set(nid)),
                "patterns": 0, "die_pads": 0}
        with open(os.path.join(out_dir, "tune_prep.json"), "w", encoding="utf-8") as f:
            json.dump(info, f, indent=1)
        return info
    # meander spacing / amplitude per class from the human's patterns, human tuning per net
    pats = patterns(os.path.join(kd, "ref_refill.kicad_pcb"))
    sp_cls, amp_cls = defaultdict(list), defaultdict(list)
    added = defaultdict(float)
    for pt in pats:
        for nm, ad in pt["added"].items():
            added[nm] += ad
        n = nid.get(pt["net"])
        if n is not None:
            c = b["nets"][n]["cls"]
            if pt["min_spacing"]:
                sp_cls[c].append(float(pt["min_spacing"]))
            if pt["max_amplitude"]:
                amp_cls[c].append(float(pt["max_amplitude"]))
    for nm in members:
        n = nid[nm]
        c = b["nets"][n]["cls"]
        sp = median(sp_cls.get(c, []))
        am = median(amp_cls.get(c, []))
        pa = added.get(nm) if pats else None
        lines.append("NETP %d %d %d %d %d" % (n, -1 if sp is None else int(round(sp * 1e6)),
                                             -1 if am is None else int(round(am * 1e6)),
                                             -1 if pa is None else int(round(pa * 1e6)),
                                             int(round(octi_mst(pads_of.get(n, []))))))
    # pad-to-die lengths of the member nets (not in FORMAT.md; KiCad 9 adds them to every matched length)
    ndie = 0
    mem_set = set(members)
    for nm, ref, pad, mm in pad_die(os.path.join(kd, "ref_refill.kicad_pcb")):
        if nm in mem_set:
            lines.append("DIE %d %s %s %d" % (nid[nm], pcbr_io.enc(ref), pcbr_io.enc(pad), int(round(mm * 1e6))))
            ndie += 1
    lines.append("END")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "tune_groups.txt"), "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    # the human's tuning-pattern objects (members as geometry) for the pattern-mode untune
    npat = write_patterns(os.path.join(kd, "ref_refill.kicad_pcb"), b, os.path.join(out_dir, "patterns.txt"))
    info = {"slug": slug, "dru": dru_p, "dru_mtime": os.path.getmtime(dru_p), "groups": len(rep["skew_groups"]),
            "members": len(members), "rules": len(rule_nets), "stale_rules": sorted(set(stale)), "widened": widened,
            "patterns": len(pats), "pattern_nets": len(added), "patterns_written": npat, "die_pads": ndie}
    with open(os.path.join(out_dir, "tune_prep.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    return info


def main(argv):
    flags = [a for a in argv[1:] if a.startswith("--")]
    pos = [a for a in argv[1:] if not a.startswith("--")]
    if len(pos) != 2 or set(flags) - {"--own", "--drop-pairs"}:
        print(__doc__)
        return 2
    info = prep(ingest_dir(pos[0]), pos[1], own="--own" in flags, drop_pairs="--drop-pairs" in flags)
    print(json.dumps(info))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
