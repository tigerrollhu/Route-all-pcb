"""Copper-layer roles of S0, the merged rule (design\\unified\\LAYERS_MERGED.md section 1, final 11-14 21:58, with
SIGNOFF_LB.md round 6; the user's approval 11-14 ~22:15). Parts P1 (roles and records) and P2, writer half (class
bans, the `disallow track` rules left uninterpreted).

Switch (S0's environment): PCBR_ROLES = `interim` (default: ingest.py's interim rule, board.pcbr byte-identical to the
S0 before this module) or `merged` (this rule). Any other value stops S0. 83de108 made `merged` the default; this
was reverted on 11-15 by the director's call, until an HT-35 gate exists. The ROLES gate passed on PW-679 and PW-M
only (judge repo results\\ROLES\\ROLES_CHECK.md, a1f95c7), and those boards have no ZONE record, so the zone path of
the merged rule (role changes, closed planes, empty planes, class bans, the judge-side trim) is untested. The HT-35
gate is design\\ROLES_HT35_GATE.md in the judge repo.

Inputs (1.1), all from the stripped board: the copper layers in stack order with their declared type; the copper
zones (no teardrop zones, no rule areas): net, layers, priority, outline; the board outline and its area; the
compiled custom-rule rows S0 writes (CRULE; a row S0 drops is never an input), each with the source of its layer
clause; the dielectric thickness between adjacent copper layers where the file has a stack-up; the pad count of each
net. Never read: tracks, vias, any zone fill, layer names, keep-out shapes (only the report subtracts pour keep-outs),
anything from the judge side.

Pure python, apart from `zone_facts` (takes the pcbnew module). `keep_classes` is shared with pcbr_io.reserve_order,
which recomputes the keep tests, rungs and opening order from the board.pcbr records after a set of openings.
"""
import os

# section 1.7 (set on HT-35's own files; none from the human's copper or a pass count)
PLANE = 0.75        # step 3, and "a plane with copper" (1.2)
SOLID = 0.85        # step 4 and rungs R1 / R2: the ground net's share of the board on the layer
NEAR = 1.5          # K4: the other plane is at least 1.5 x farther from the routing layer
HOME_NET = 0.60     # home copper: at least 0.60 of the net's total share over all copper layers ...
HOME_BOARD = 0.02   # ... and at least 0.02 of the board
NETS_SHARE = 0.02   # "nets with a share of 0.02 or more" (opening order, LCLASS)
SHARE_REC = 0.005   # LSHARE: one record per zone net and layer with a share of 0.005 or more
WINDOW = (0.29, 0.87)  # flag `window`: decided by step 3 with c(l) in this range
PPM = 1000000       # shares and coverages are written in parts per million

WIDTH_TYPES = ("track_width", "diff_pair_gap", "diff_pair_uncoupled")  # step 1b
NET_ATOMS = ("NC", "HNC", "XNC", "NN", "DP")  # net-level atoms S0 compiles to rule-class sets (oracle.NET_ATOMS)
CLASSES = ("S", "K", "R1", "R2", "R3", "E")


def mode(env=None):
    """PCBR_ROLES: 'interim' (default, also when unset or empty) or 'merged'; anything else raises ValueError."""
    v = str((os.environ if env is None else env).get("PCBR_ROLES", "")).strip().lower()
    if v in ("", "interim"):
        return "interim"
    if v == "merged":
        return "merged"
    raise ValueError("PCBR_ROLES must be 'interim' or 'merged', not %r" % v)


# ------------------------------------------------------------------------------------------------------------------
# steps 1a / 1b and the class bans, from the compiled rule rows (1.3, 1.5)

def clause_source(rule):
    """Source of a rule's layer clause: 'names' (a `(layer "<name>")`, or a condition made only of A.Layer == '<x>'
    terms, which oracle.RuleSet turns into the layer clause), 'inner', 'outer', or 'none' (no clause)."""
    import oracle
    cond = rule.get("cond")
    if cond:
        try:
            atoms = oracle.formula_atoms(oracle.condition_formula(oracle.parse_condition(cond)))
        except Exception:  # noqa: BLE001
            atoms = []
        if atoms and all(a[0] == "LY" and a[1] == "A" for a in atoms):
            return "names"
    lay = rule.get("layer")
    if lay is None:
        return "none"
    s = str(lay).strip()
    return s if s in ("inner", "outer") else "names"


def _disallows_track(rec):
    return rec["type"] == "disallow" and "track" in set(str(a).lower() for x in rec.get("args", []) for a in str(x).split())


def rule_rows(hr, nl):
    """Steps 1a and 1b and the class bans (1.3, 1.5) from the compiled rows of oracle.RuleSet (`hr` = ingest's
    HardRules, or None on a board without custom rules). Only the rows S0 writes (ok) are inputs; a row S0 cannot
    compile is listed as not interpreted when it is a `disallow track` row, and a row that matches no net ("never
    matches") is neither (it bans nothing).
    -> {"k1": {layer: [rule]}, "s1b": {layer: [rule]}, "bans": [{"src", "rule", "layers"}],
        "not_interpreted": [{"rule", "why", "layers"}]}"""
    out = {"k1": {}, "s1b": {}, "bans": [], "not_interpreted": []}
    if hr is None:
        return out
    import oracle
    allv = list(range(nl))
    for rec in hr.compiled:
        it = hr.rs.items[rec["src"]]
        rule = it["rule"]
        lays = allv if rec["layers"] is None else list(rec["layers"])
        if _disallows_track(rec):
            if not rec["ok"]:
                if not str(rec.get("why") or "").startswith("never matches"):
                    out["not_interpreted"].append({"rule": rec["rule"], "why": "not compiled: %s" % rec.get("why"),
                                                   "layers": lays})
                continue
            atoms = oracle.formula_atoms(it["raw_formula"])
            src = clause_source(rule)
            if not atoms:  # step 1a: matches every net and every item
                for l in lays:
                    if 0 < l < nl - 1:
                        out["k1"].setdefault(l, []).append(rec["rule"])
                outer = [l for l in lays if l in (0, nl - 1)]
                if outer:
                    out["not_interpreted"].append({"rule": rec["rule"], "why": "outer-layer part of a step-1a row",
                                                   "layers": outer})
            elif src != "none" and all(a[0] in NET_ATOMS and a[1] == "A" for a in atoms):
                out["bans"].append({"src": rec["src"], "rule": rec["rule"], "layers": lays})
            else:
                out["not_interpreted"].append({"rule": rec["rule"], "why": "fits neither step 1a nor the class-ban form",
                                               "layers": lays})
            continue
        if rec["type"] in WIDTH_TYPES and rec["ok"] and clause_source(rule) == "names":
            for l in lays:
                if 0 < l < nl - 1:
                    out["s1b"].setdefault(l, []).append(rec["rule"])
    return out


def ban_classes(rec, ncls):
    """Rule classes for which a class-ban row matches (the A parts of its terms; '*' = every class)."""
    cl = set()
    for t in rec.get("terms", []):
        a_cls, a_lits, b_cls, b_lits = t
        if a_lits != "*" or b_cls != "*" or b_lits != "*":
            continue
        if a_cls == "*":
            return list(range(ncls))
        cl.update(int(c) for c in a_cls)
    return sorted(cl)


# ------------------------------------------------------------------------------------------------------------------
# zone outlines by priority (1.2), KiCad's polygon engine

def _bool(pcbnew, ps, other, op):
    f = getattr(ps, op)
    try:
        f(other)
    except TypeError:
        f(other, pcbnew.SHAPE_POLY_SET.PM_FAST)


def _simplify(pcbnew, ps):
    try:
        ps.Simplify()
    except TypeError:
        ps.Simplify(pcbnew.SHAPE_POLY_SET.PM_FAST)


def is_teardrop(z):
    try:
        return bool(z.IsTeardropArea())
    except Exception:  # noqa: BLE001
        return False


def zone_facts(pcbnew, cu, zones, nid, outline, board_area, pour_ko=None):
    """Section 1.2 per copper layer. `zones`: the board's copper zones in file order (rule areas and teardrop zones
    already left out); `nid(zone)` its dense net id; `outline` the board outline (SHAPE_POLY_SET); `pour_ko`: per
    layer index a SHAPE_POLY_SET of pour keep-outs (report only).
    Zones on the layer in descending priority (equal priority: file order); each gets its outline clipped to the
    board minus the area already given to zones of other nets. The area a zone adds to its own net is its clipped
    outline minus everything taken before it (its own net's earlier area adds nothing new), so shares are sums of
    disjoint areas and c(l) = the sum of the shares.
    -> [{"shares": {net: share}, "cov", "nzones", "hatch", "cov_minus_pour_ko"}] (net 0 = zone without a net)"""
    hatch_mode = getattr(pcbnew, "ZONE_FILL_MODE_HATCH_PATTERN", 1)
    out = []
    for li, l in enumerate(cu):
        on = []
        for k, z in enumerate(zones):
            if not z.IsOnLayer(l):
                continue
            o = z.Outline()
            if o is None or not o.OutlineCount():
                continue
            on.append((-int(z.GetAssignedPriority()), k, z))
        on.sort(key=lambda t: (t[0], t[1]))
        shares = {}
        taken = pcbnew.SHAPE_POLY_SET()
        hatch = False
        for _p, _k, z in on:
            try:
                hatch = hatch or int(z.GetFillMode()) == int(hatch_mode)
            except Exception:  # noqa: BLE001
                pass
            if board_area <= 0:
                continue
            g = z.Outline().CloneDropTriangulation()
            _simplify(pcbnew, g)
            _bool(pcbnew, g, outline, "BooleanIntersection")
            if not g.OutlineCount():
                continue
            new = g.CloneDropTriangulation()
            if taken.OutlineCount():
                _bool(pcbnew, new, taken, "BooleanSubtract")
            a = float(new.Area()) if new.OutlineCount() else 0.0
            n = nid(z)
            shares[n] = shares.get(n, 0.0) + a / board_area
            _bool(pcbnew, taken, g, "BooleanAdd")
        cov = float(taken.Area()) / board_area if (board_area > 0 and taken.OutlineCount()) else 0.0
        cmk = cov
        ko = (pour_ko or {}).get(li)
        if ko is not None and ko.OutlineCount() and taken.OutlineCount():
            t2 = taken.CloneDropTriangulation()
            _bool(pcbnew, t2, ko, "BooleanSubtract")
            cmk = float(t2.Area()) / board_area if t2.OutlineCount() else 0.0
        out.append({"shares": shares, "cov": cov, "nzones": len(on), "hatch": hatch, "cov_minus_pour_ko": cmk})
    return out


def dielectric(pcb_path, cu, layer_id):
    """Dielectric thickness (nm) between adjacent copper layers i, i+1 from the file's `(stackup ...)`
    (calib_hard.stackup_items: every non-copper item between them, sublayers summed). -> list of nl-1 values,
    None where the file has no stack-up or the stack-up lacks one of the two copper layers."""
    import calib_hard
    nl = len(cu)
    try:
        items = calib_hard.stackup_items(pcb_path)
    except Exception:  # noqa: BLE001
        items = []
    pos = {}
    for k, (name, _subs) in enumerate(items):
        if name.startswith("dielectric"):
            continue
        try:
            lid = int(layer_id(name))
        except Exception:  # noqa: BLE001
            continue
        pos.setdefault(lid, k)
    out = []
    for i in range(nl - 1):
        a, b = pos.get(int(cu[i])), pos.get(int(cu[i + 1]))
        if a is None or b is None or b <= a:
            out.append(None)
            continue
        out.append(int(sum(sum(s) for _n, s in items[a + 1:b])))
    return out


# ------------------------------------------------------------------------------------------------------------------
# the rule (1.2 to 1.4), pure

def ground_net(facts, pads):
    """G = the zone net with the largest sum of shares over all copper layers; ties: more pads, then the lower net
    number. Net 0 (a zone without a net) is never G. -> (G or 0, {net: total share})"""
    tot = {}
    for F in facts:
        for n, s in F["shares"].items():
            if n > 0:
                tot[n] = tot.get(n, 0.0) + s
    if not tot:
        return 0, tot
    return sorted(tot, key=lambda k: (-tot[k], -pads.get(k, 0), k))[0], tot


def _top_net(shares):
    """the net with the largest share on a layer (ties: the higher net number, as the reference's sort)"""
    best = None
    for n, s in shares.items():
        if best is None or (s, n) > best:
            best = (s, n)
    return None if best is None else best[1]


def static_state(role, facts, G, home, k1, thick):
    """The per-layer facts keep_classes needs (what the LCLASS records carry): role token, c(l) >= 0.75 (`cu`),
    G holds the largest share (`gtop`), s(l, G) >= 0.85 (`gsol`), home copper of a net other than G (`home`), step 1a
    (`k1`), zone count, nets with a share of 0.02 or more, and the dielectric thickness to each adjacent layer."""
    n = len(role)
    return {"n": n, "role": list(role),
            "cu": [F["cov"] >= PLANE for F in facts],
            "gtop": [G > 0 and _top_net(F["shares"]) == G for F in facts],
            "gsol": [G > 0 and F["shares"].get(G, 0.0) >= SOLID for F in facts],
            "home": [bool(h) for h in home],
            "k1": [i in k1 for i in range(n)],
            "nz": [F["nzones"] for F in facts],
            "nn2": [sum(1 for s in F["shares"].values() if s >= NETS_SHARE) for F in facts],
            "thick": {(i, i + 1): thick[i] for i in range(n - 1)}}


def _thick(st, a, b):
    t = st["thick"].get((min(a, b), max(a, b)))
    return t if (t is not None and t > 0) else None


def keep_classes(st, opened=()):
    """Section 1.4 on the current state: `opened` planes count as routing layers. Only a plane with copper counts as
    "a plane" in K2 to K5 and in the rungs. -> {"cls": [S|K|R1|R2|R3|E], "keep": [sorted tests], "order": [layers],
    "noref": [routing layers with no plane with copper next to them], "ref": [[adjacent planes with copper]]}"""
    n = st["n"]
    opened = set(opened)
    rt = [st["role"][i] == "S" or i in opened for i in range(n)]
    pl = [not x for x in rt]
    cu = [pl[i] and st["cu"][i] for i in range(n)]
    isg = [cu[i] and st["gtop"][i] for i in range(n)]
    sol = [cu[i] and st["gsol"][i] for i in range(n)]
    nsol = sum(sol)
    keep = [set() for _ in range(n)]
    noref, ref = [], [[] for _ in range(n)]
    for i in range(n):
        if pl[i] and st["k1"][i]:
            keep[i].add("K1")
    for r in range(n):
        if not rt[r]:
            continue
        pn = [j for j in (r - 1, r + 1) if 0 <= j < n and cu[j]]
        ref[r] = pn
        if not pn:
            noref.append(r)
        elif len(pn) == 1:
            keep[pn[0]].add("K2")
        else:
            a, b = pn
            if isg[a] and not isg[b]:
                keep[a].add("K3")
            if isg[b] and not isg[a]:
                keep[b].add("K3")
            da, db = _thick(st, r, a), _thick(st, r, b)
            if da and db:
                if db >= NEAR * da:
                    keep[a].add("K4")
                if da >= NEAR * db:
                    keep[b].add("K4")
    for i in range(1, n - 1):
        if cu[i] and not cu[i - 1] and not cu[i + 1]:
            keep[i].add("K5")
    cls = ["S"] * n
    for i in range(n):
        if not pl[i]:
            continue
        if not cu[i]:  # a plane under 0.75 (C1): K by step 1a, else E (no zone) or R3 (zones)
            cls[i] = "K" if "K1" in keep[i] else ("E" if st["nz"][i] == 0 else "R3")
            continue
        if keep[i]:
            cls[i] = "K"
            continue
        npl = sum(1 for j in (i - 1, i + 1) if 0 <= j < n and cu[j])
        if sol[i] and nsol >= 2 and not st["home"][i] and npl == 2:
            cls[i] = "R1"
        elif sol[i] and nsol >= 2 and not st["home"][i] and npl == 1:
            cls[i] = "R2"
        else:
            cls[i] = "R3"
    order = sorted((i for i in range(n) if cls[i] in ("R1", "R2", "R3")), key=lambda i: (cls[i], st["nn2"][i], i))
    return {"cls": cls, "keep": [sorted(k) for k in keep], "order": order, "noref": noref, "ref": ref}


def open_sequence(st, opened=()):
    """Open the first reserve plane, recompute, repeat (1.4) -> the planes opened in turn."""
    seq = list(opened)
    cur = keep_classes(st, seq)
    while cur["order"]:
        seq.append(cur["order"][0])
        cur = keep_classes(st, seq)
    return seq[len(list(opened)):]


def classify(types, facts, k1, s1b, pads, thick):
    """Sections 1.2 to 1.4 on one board. `types`: declared type per copper layer; `facts`: zone_facts; `k1` / `s1b`:
    inner layers decided by steps 1a / 1b; `pads`: pad count per net; `thick`: dielectric() list.
    -> dict with G, typed, role, step, home, flags, state (for keep_classes) and the static keep_classes result."""
    n = len(types)
    G, tot = ground_net(facts, pads)
    typed = any(t in ("power", "mixed") for t in types)
    role, step = [None] * n, [None] * n
    for i in range(n):
        c = facts[i]["cov"]
        if i in (0, n - 1):
            role[i], step[i] = "S", "outer"
        elif i in k1:
            role[i], step[i] = "P", "1a"
        elif i in s1b:
            role[i], step[i] = "S", "1b"
        elif typed and types[i] == "power":
            role[i], step[i] = "P", "2"
        elif typed and types[i] in ("signal", "mixed"):
            role[i], step[i] = "S", "2"
        else:
            role[i], step[i] = ("P" if c >= PLANE else "S"), "3"
    gsh = [facts[i]["shares"].get(G, 0.0) if G > 0 else 0.0 for i in range(n)]
    cul = [facts[i]["cov"] >= PLANE for i in range(n)]
    changed = True
    while changed:  # step 4, reference closure
        changed = False
        for i in range(n):
            if role[i] != "S":
                continue
            nb = [j for j in (i - 1, i + 1) if 0 <= j < n]
            if any(role[j] == "P" and cul[j] for j in nb):
                continue
            cand = [j for j in nb if 0 < j < n - 1 and role[j] == "S" and step[j] in ("2", "3") and gsh[j] >= SOLID]
            if cand:
                j = max(cand, key=lambda j: (gsh[j], -j))
                role[j], step[j] = "P", "4"
                changed = True
                break
    home = [[] for _ in range(n)]
    for i in range(n):
        for nn, s in facts[i]["shares"].items():
            if nn > 0 and nn != G and s >= HOME_BOARD and s >= HOME_NET * tot.get(nn, 0.0):
                home[i].append((nn, s))
        home[i].sort(key=lambda t: (-t[1], t[0]))
    st = static_state(role, facts, G, home, k1, thick)
    res = {"G": G, "typed": typed, "role": role, "step": step, "home": home, "state": st,
           "static": keep_classes(st), "tot": tot}
    res["flags"] = _flags(res, facts)
    return res


def _flags(res, facts):
    """power_empty, power_partial, window, hatch, no_plane_neighbour (1.3; written and reported, no effect)."""
    flags = []
    for i in range(len(facts)):
        f, c = [], facts[i]["cov"]
        if res["role"][i] == "P" and c < PLANE:
            f.append("power_empty" if facts[i]["nzones"] == 0 else "power_partial")
        if res["step"][i] == "3" and WINDOW[0] <= c <= WINDOW[1]:
            f.append("window")
        if facts[i]["hatch"]:
            f.append("hatch")
        if i in res["static"]["noref"]:
            f.append("no_plane_neighbour")
        flags.append(f)
    return flags


def apply_override(res, facts, override):
    """PCBR_HUMAN_REF=1 router side only (measurement): the layers the old human-copper override makes routing
    layers count as opened; classes, flags and the opening order are recomputed on that state (step 'human')."""
    if not override:
        return res
    for i in override:
        res["role"][i] = "S"
        res["step"][i] = "human"
    res["state"]["role"] = list(res["role"])
    res["static"] = keep_classes(res["state"])
    res["flags"] = _flags(res, facts)
    return res


# ------------------------------------------------------------------------------------------------------------------
# S0 (ingest.py run_one, block "layers and roles (§4.3)", PCBR_ROLES=merged)

GND_WORDS = ("GND", "VSS", "EARTH", "CHASSIS", "SHIELD")


def _ps_from_polys(pcbnew, polys):
    ps = pcbnew.SHAPE_POLY_SET()
    for poly in polys:
        ps.NewOutline()
        for (x, y) in poly[0]:
            ps.Append(int(x), int(y))
        for h in poly[1:]:
            hi = ps.NewHole()
            for (x, y) in h:
                ps.Append(int(x), int(y), -1, hi)
    return ps


def s0_roles(pcbnew, b, cu, types, copper_zones, nid, outline, board_area, hr, pads_m, pcb, keepouts_m, net_names):
    """The merged rule in S0's pass 1. `copper_zones`: the board's copper zones (rule areas left out; teardrop zones,
    present only on the judge side's human board, are dropped here); `pads_m` S0's pad records (net per pad);
    `pcb` the input file (stack-up); `keepouts_m` S0's keep-outs (the report's coverage minus pour keep-outs only).
    -> (result of classify, zone facts, rule rows, report dict, dielectric thicknesses). The caller applies the
    PCBR_HUMAN_REF override (apply_override)."""
    nl = len(cu)
    zones = [z for z in copper_zones if not is_teardrop(z)]
    ko = {}
    for k in keepouts_m or ():
        if "Z" not in k["flags"]:
            continue
        for li in k["layers"]:
            ko.setdefault(li, []).append(k["poly"])
    pour_ko = {}
    for li, polys in ko.items():
        ps = _ps_from_polys(pcbnew, polys)
        _simplify(pcbnew, ps)
        pour_ko[li] = ps
    facts = zone_facts(pcbnew, cu, zones, nid, outline, board_area, pour_ko)
    rows = rule_rows(hr, nl)
    pads = {}
    for p in pads_m:
        if p["net"] > 0:
            pads[p["net"]] = pads.get(p["net"], 0) + 1
    thick = dielectric(pcb, cu, lambda name: b.GetLayerID(name))
    res = classify(types, facts, set(rows["k1"]), set(rows["s1b"]), pads, thick)
    G = res["G"]
    zn = sorted(res["tot"])
    most = sorted(zn, key=lambda k: (-pads.get(k, 0), k))[0] if zn else 0
    gname = net_names[G] if G else ""
    rep = {"rule": "LAYERS_MERGED.md section 1 (PCBR_ROLES=merged)", "G": gname, "G_id": G,
           "most_pads_zone_net": net_names[most] if most else "", "G_is_most_pads": G == most,
           "G_name_ground": any(w in gname.upper() for w in GND_WORDS) or gname.upper() == "0V",
           "typed": res["typed"], "zones": len(zones), "teardrop_zones_left_out": len(copper_zones) - len(zones),
           "stackup": any(t is not None for t in thick), "step_1a": {str(k): v for k, v in rows["k1"].items()},
           "step_1b": {str(k): v for k, v in rows["s1b"].items()}}
    rep["flags"] = [f for f, ok in (("G_not_most_pads", rep["G_is_most_pads"]), ("G_name_not_ground", rep["G_name_ground"]))
                    if G and not ok]
    return res, facts, rows, rep, thick


def s0_report(res, facts, rows, thick, layer_names, net_names, rep):
    """ingest_report.json `layer_roles`: per layer the record's fields plus the layer name, coverage minus pour
    keep-outs and the net shares by name (for reading only: nothing in the router reads them)."""
    st, kc = res["state"], res["static"]
    G = res["G"]
    layers = []
    for i in range(st["n"]):
        layers.append({"i": i, "name": layer_names[i], "role": res["role"][i], "class": kc["cls"][i],
                       "step": res["step"][i], "keep": kc["keep"][i] if kc["cls"][i] != "S" else [],
                       "cov": round(facts[i]["cov"], 6), "cov_minus_pour_keepouts": round(facts[i]["cov_minus_pour_ko"], 6),
                       "g_share": round(facts[i]["shares"].get(G, 0.0), 6) if G else 0.0, "nzones": facts[i]["nzones"],
                       "nnets2": st["nn2"][i], "flags": res["flags"][i],
                       "thickness_up_nm": thick[i - 1] if i > 0 else None,
                       "home": [[net_names[nn], round(s, 6)] for nn, s in res["home"][i]],
                       "shares": [[net_names[nn] if nn > 0 else "", round(s, 6)]
                                  for nn, s in sorted(facts[i]["shares"].items(), key=lambda t: (-t[1], t[0]))
                                  if s >= SHARE_REC]})
    rep = dict(rep, layers=layers, reserve_order=list(kc["order"]), opens_in_sequence=open_sequence(st),
               no_plane_neighbour=list(kc["noref"]))
    return rep


# ------------------------------------------------------------------------------------------------------------------
# records (1.6, FORMAT.md Change 2026-11-14i)

def _ppm(x):
    return int(round(float(x) * PPM))


def layer_records(res, facts):
    """-> {"G", "order", "layers": [LCLASS fields], "shares": [LSHARE fields]} (JSON-safe: model.json carries it to
    pass 2, which rewrites board.pcbr)."""
    st, kc = res["state"], res["static"]
    n = st["n"]
    cuplane = [kc["cls"][j] in ("K", "R1", "R2", "R3") and st["cu"][j] for j in range(n)]
    layers = []
    for i in range(n):
        adj = []
        for j in (i - 1, i + 1):
            if 0 <= j < n and cuplane[j]:
                t = st["thick"].get((min(i, j), max(i, j)))
                adj.append([j, -1 if t is None else int(t), 1 if st["gtop"][j] else 0])
        marks = "".join(m for m, v in (("C", st["cu"][i]), ("G", st["gtop"][i]), ("S", st["gsol"][i]),
                                       ("H", st["home"][i])) if v)
        layers.append({"layer": i, "class": kc["cls"][i], "step": res["step"][i],
                       "keep": kc["keep"][i] if kc["cls"][i] != "S" else [],
                       "cov": _ppm(facts[i]["cov"]), "gshare": _ppm(facts[i]["shares"].get(res["G"], 0.0)) if res["G"] else 0,
                       "nzones": st["nz"][i], "nnets2": st["nn2"][i], "adj": adj, "flags": list(res["flags"][i]),
                       "marks": marks})
    shares = []
    for i in range(n):
        homes = set(nn for nn, _s in res["home"][i])
        rows = sorted(((nn, s) for nn, s in facts[i]["shares"].items() if nn > 0 and s >= SHARE_REC),
                      key=lambda t: (-_ppm(t[1]), t[0]))
        for nn, s in rows:
            shares.append([i, nn, _ppm(s), 1 if nn in homes else 0])
    return {"G": res["G"], "order": list(kc["order"]), "layers": layers, "shares": shares}


def s0_records(res, facts, rows, crules, ncls, protected):
    """model["layer_roles"]: layer_records plus one LBAN per class ban (k = the row's index among the written CRULE
    records, its rule classes after S0's final class split) and the protected nets."""
    rec = layer_records(res, facts)
    k_of = {r["src"]: k for k, r in enumerate(crules or [])}
    bans = []
    for bn in rows["bans"]:
        k = k_of.get(bn["src"])
        if k is None:
            continue
        cl = ban_classes(crules[k], ncls)
        if cl:
            bans.append({"k": k, "layers": sorted(bn["layers"]), "classes": cl})
    rec["bans"] = bans
    rec["protected"] = sorted(int(x) for x in protected)
    return rec


def state_from_records(lr, roles):
    """keep_classes state from the records of one board (pcbr_io.read_board's "layer_roles") and the LAYER role
    tokens."""
    n = len(roles)
    L = {c["layer"]: c for c in lr["layers"]}
    thick = {}
    for c in lr["layers"]:
        for j, t, _g in c["adj"]:
            if t is not None and t >= 0:
                thick[(min(c["layer"], j), max(c["layer"], j))] = t
    return {"n": n, "role": list(roles),
            "cu": ["C" in L[i]["marks"] for i in range(n)],
            "gtop": ["G" in L[i]["marks"] for i in range(n)],
            "gsol": ["S" in L[i]["marks"] for i in range(n)],
            "home": ["H" in L[i]["marks"] for i in range(n)],
            "k1": ["K1" in L[i]["keep"] or L[i]["step"] == "1a" for i in range(n)],
            "nz": [L[i]["nzones"] for i in range(n)],
            "nn2": [L[i]["nnets2"] for i in range(n)],
            "thick": thick}
