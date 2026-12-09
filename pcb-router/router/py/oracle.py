"""Rule oracle (ARCH §1.3) under KiCad 9 python: widths, clearances and via padstacks from KiCad's
own constraint resolution, evaluated on synthetic items that are never added to the board.

KiCad 9 python facts this module rests on (probed 11-13 on PW-T boards):
- `PCB_TRACK.GetWidthConstraint()`, `PCB_VIA.GetWidthConstraint()` / `GetDrillConstraint()` return a
  swig `MINOPTMAX<int>*` that python cannot unwrap. `minoptmax` decodes it from memory: int32 min at
  +4, opt at +8, max at +12, bool has_min/has_opt/has_max at +16/+17/+18 (layout verified on Windows
  with a custom rule that sets all three, see `selftest_minoptmax`).
- Since 11-14 (coordinator, oracle step 2) no value is taken from that decode: the struct layout is
  untested on other builds (the box's Linux KiCad), and before SYNTHETIC_ALIVE a stale cache made it
  drift. Track and via windows come from the net class and board setup by KiCad 9.0.8's implicit
  rules (`track_window`, `via_window`; the .kicad_dru half is the compiled table below). The decode
  only checks them (`Oracle.check`, ingest_report.json `oracle_check`; PCBR_ORACLE_CHECK=0 skips it).
  Measured 11-14 on 12 boards (8 PW-679, H03 H07 H13 H24; 9,105 track and 6,005 through / micro via
  windows, every net on 2-3 layers): the pure windows equal the decoded ones on every item.
- `BOARD_CONNECTED_ITEM.GetOwnClearance(layer)` works on items that only have the board as parent.
- `BOARD_DESIGN_SETTINGS.m_DRCEngine` is not exposed; the engine LoadBoard initialised (with the
  board's .kicad_dru) is what the synthetic items query.

M1 scope: no custom rules on PW-T2, so regions are the board (rid 0) and, where a class has a
neck-down width, the union of footprint courtyards (rid 1, mode E).
M0b (hard boards): the .kicad_dru is compiled into the per-pair rule table (second half of this
file, pure python); the values in TRACKRULE/VIARULE/CU/HOLE then come from a board loaded without
its .kicad_dru (KiCad's implicit rules), and a second load with the rules checks the compiled
table against KiCad's engine on synthetic items.
"""
import ctypes
import math

NM_MAX_PLAUSIBLE = 100_000_000  # 100 mm
UNBOUNDED = 1 << 30            # written as w_max when KiCad sets no maximum
# Synthetic items are never freed during a run: KiCad 9 caches per-item facts keyed by the item's
# address, and a new synthetic item at a freed one's address inherits the stale entry (measured
# 11-14 on the K0 boards: a Default-class stub got the clearance of an earlier POE-class stub).
SYNTHETIC_ALIVE = []


def minoptmax(obj):
    """Decode a swig MINOPTMAX<int>* -> {"min","opt","max"} (None where unset), or None."""
    try:
        addr = int(obj)
    except Exception:
        return None
    if not addr:
        return None
    ints = (ctypes.c_int32 * 4).from_address(addr)
    flags = (ctypes.c_uint8 * 3).from_address(addr + 16)
    out = {}
    for k, i, f in (("min", 1, 0), ("opt", 2, 1), ("max", 3, 2)):
        if flags[f] not in (0, 1):
            return None
        v = int(ints[i])
        if flags[f] and not (0 <= v <= NM_MAX_PLAUSIBLE):
            return None
        out[k] = v if flags[f] else None
    return out


def even_up(v):
    v = int(v)
    return v + (v & 1)


def ceil_half(d):
    d = int(d)
    return (d + 1) // 2


class Oracle:
    def __init__(self, pcbnew, board):
        import os
        self.pcbnew = pcbnew
        self.b = board
        self.ds = board.GetDesignSettings()
        self.ns = self.ds.m_NetSettings
        self.log = []
        self._names = None
        self.do_check = os.environ.get("PCBR_ORACLE_CHECK", "1") != "0"
        self.dp_applied = set()  # effective class names whose diff-pair nets took the class track width
        self.check = {"values": "net class + board setup (KiCad 9.0.8 implicit rules)", "decode_checked": self.do_check,
                      "items": 0, "agree": 0, "undecodable": 0, "differ": 0, "examples": []}

    # -- helpers ---------------------------------------------------------------------------------
    def netclass(self, netname):
        return self.ns.GetEffectiveNetClass(netname)

    def in_diff_pair(self, netname):
        """KiCad A.inDiffPair('*'): MatchDpSuffix and the partner net exists on the board."""
        if self._names is None:
            self._names = {str(n.GetNetname()) for c, n in self.b.GetNetInfo().NetsByNetcode().items() if int(c) > 0}
        pol, comp, _base = match_dp_suffix(netname or "")
        return pol != 0 and comp in self._names

    def track_window(self, netname, nc=None):
        """KiCad 9.0.8's implicit track_width constraint of a net (board without its .kicad_dru): min = board
        setup's minimum track width; opt = the effective net class's diff-pair width for a net in a diff pair
        (implicit rule "netclass 'X' (diff pair)": A.NetClass == 'X' && A.inDiffPair('*')), else its track
        width; no max."""
        nc = nc if nc is not None else self.netclass(netname)
        opt = int(nc.GetDiffPairWidth()) if self.in_diff_pair(netname) else int(nc.GetTrackWidth())
        if self.in_diff_pair(netname) and self.dp_is_unset(nc):
            opt = int(nc.GetTrackWidth())  # director 11-14: KiCad-default DP values do not bind
        return {"min": int(self.ds.m_TrackMinWidth), "opt": opt, "max": None}

    dp_unset = {}  # set by ingest.run_one: {class name: values} whose DP width / gap do not bind

    def dp_is_unset(self, nc):
        """The effective net class's DP width / gap are KiCad's defaults and every named member class is one of
        dp_unset (ingest.dp_default_classes), so its DP values do not bind."""
        if not self.dp_unset:
            return False
        names = [n.strip() for n in str(nc.GetName()).split(",") if n.strip()]
        return bool(names) and all(n in self.dp_unset for n in names) \
            and (int(nc.GetDiffPairWidth()), int(nc.GetDiffPairGap())) == (200000, 250000)

    def via_window(self, kind, nc):
        """KiCad 9.0.8's implicit via_diameter / hole_size constraints -> (dia window, drill window).
        Through / blind / buried: dia (board min, net-class via diameter), drill (board min through drill,
        net-class drill). Micro: dia min = the net class's micro-via diameter (KiCad's netclass rule sets min,
        not opt), drill (board min micro-via drill, net-class micro-via drill). No max."""
        ds = self.ds
        if kind == "micro":
            return ({"min": int(nc.GetuViaDiameter()), "opt": None, "max": None},
                    {"min": int(ds.m_MicroViasMinDrill), "opt": int(nc.GetuViaDrill()), "max": None})
        return ({"min": int(ds.m_ViasMinSize), "opt": int(nc.GetViaDiameter()), "max": None},
                {"min": int(ds.m_MinThroughDrill), "opt": int(nc.GetViaDrill()), "max": None})

    def _check(self, what, getter, pure):
        """KiCad's engine as the check only: the decoded constraint vs the pure window (values never taken)."""
        if not self.do_check:
            return
        c = self.check
        c["items"] += 1
        try:
            mom = minoptmax(getter())
        except Exception:  # noqa: BLE001
            mom = None
        if mom is None:
            c["undecodable"] += 1
        elif mom == pure:
            c["agree"] += 1
        else:
            c["differ"] += 1
            if len(c["examples"]) < 20:
                c["examples"].append({"item": what, "kicad": mom, "pure": pure})

    def _track(self, net_item, layer, width):
        p = self.pcbnew
        t = p.PCB_TRACK(self.b)
        SYNTHETIC_ALIVE.append(t)  # see SYNTHETIC_ALIVE
        t.SetStart(p.VECTOR2I(0, 0))
        t.SetEnd(p.VECTOR2I(1000000, 0))
        t.SetWidth(int(width))
        t.SetLayer(layer)
        if net_item is not None:
            t.SetNet(net_item)
        return t

    def _via(self, net_item, top, bot, vtype, dia=None, drill=None):
        p = self.pcbnew
        v = p.PCB_VIA(self.b)
        SYNTHETIC_ALIVE.append(v)
        v.SetPosition(p.VECTOR2I(0, 0))
        v.SetViaType(vtype)
        v.SetLayerPair(top, bot)
        if dia:
            v.SetWidth(int(dia))
        if drill:
            v.SetDrill(int(drill))
        if net_item is not None:
            v.SetNet(net_item)
        return v

    # -- tracks ----------------------------------------------------------------------------------
    def track(self, net_item, netname, layer):
        """KiCad window and routing width for a track of this net on this layer (region 0).
        Returns dict kmin, kopt, kmax (None = unbounded), route_w (even), clr, src."""
        nc = self.netclass(netname)
        nc_w = int(nc.GetTrackWidth())
        t = self._track(net_item, layer, nc_w)
        mom = self.track_window(netname, nc)
        dp_off = self.in_diff_pair(netname) and self.dp_is_unset(nc)
        # the check compares with KiCad's own implicit value (its engine still holds the DP width)
        self._check("track %s / %s" % (netname, self.b.GetLayerName(layer)), t.GetWidthConstraint,
                    dict(mom, opt=int(nc.GetDiffPairWidth())) if dp_off else mom)
        if dp_off:
            self.dp_applied.add(str(nc.GetName()))
        bmin = int(self.ds.m_TrackMinWidth)
        dmin = mom["min"] if mom["min"] is not None else bmin  # what KiCad's DRC checks
        kmin = max(bmin, dmin)                                 # what we may route with (neck floor)
        kmax = mom["max"]
        kopt = mom["opt"] if mom["opt"] is not None else nc_w
        w = kopt
        if w < kmin:
            w = kmin
        if kmax is not None and w > kmax:
            w = kmax
        w = even_up(w)
        if kmax is not None and w > kmax:
            w -= 2
        if w < kmin:  # window [kmin, kmax] holds one odd width only: keep it exact
            w = kmin
        t.SetWidth(w)
        clr = int(t.GetOwnClearance(layer))
        clr = max(clr, int(self.ds.m_MinClearance))
        return {"kmin": kmin, "dmin": dmin, "kopt": kopt, "kmax": kmax, "route_w": w, "clr": clr}

    def track_clearance(self, net_item, layer, width):
        t = self._track(net_item, layer, width)
        return max(int(t.GetOwnClearance(layer)), int(self.ds.m_MinClearance))

    # -- vias ------------------------------------------------------------------------------------
    def via(self, net_item, netname, top, bot, kind, layers):
        """Padstack and clearance of a via of this net on span (top, bot) of `kind`."""
        p = self.pcbnew
        nc = self.netclass(netname)
        ds = self.ds
        if kind == "micro":
            vtype = p.VIATYPE_MICROVIA
            nc_dia, nc_drill = int(nc.GetuViaDiameter()), int(nc.GetuViaDrill())
            bmin_dia, bmin_drill = int(ds.m_MicroViasMinSize), int(ds.m_MicroViasMinDrill)
        else:
            vtype = p.VIATYPE_THROUGH if kind == "through" else p.VIATYPE_BLIND_BURIED
            nc_dia, nc_drill = int(nc.GetViaDiameter()), int(nc.GetViaDrill())
            bmin_dia, bmin_drill = int(ds.m_ViasMinSize), int(ds.m_MinThroughDrill)
        v = self._via(net_item, top, bot, vtype, nc_dia, nc_drill)
        md, mh = self.via_window(kind, nc)
        self._check("via dia %s / %s" % (netname, kind), v.GetWidthConstraint, md)
        self._check("via drill %s / %s" % (netname, kind), v.GetDrillConstraint, mh)
        drill = mh["opt"] if mh["opt"] is not None else nc_drill
        drill = max(drill, bmin_drill, mh["min"] or 0)
        if mh["max"] is not None:
            drill = min(drill, mh["max"])
        dia = md["opt"] if md["opt"] is not None else nc_dia
        ann = int(getattr(ds, "m_ViasMinAnnularWidth", 0) or 0)
        dia = max(dia, bmin_dia, md["min"] or 0, drill + 2 * ann)
        if md["max"] is not None:
            dia = min(dia, md["max"])
        dia, drill = even_up(dia), even_up(drill)
        if md["max"] is not None and dia > md["max"]:
            dia -= 2
        v.SetWidth(dia)
        v.SetDrill(drill)
        clr = 0
        for l in layers:
            try:
                clr = max(clr, int(v.GetOwnClearance(l)))
            except Exception:
                pass
        clr = max(clr, int(ds.m_MinClearance))
        return {"dia": dia, "drill": drill, "clr": clr,
                "window": {"dia": md, "drill": mh, "annular_min": ann}}

    # -- board-level -----------------------------------------------------------------------------
    def hole_clearance(self):
        return int(self.ds.m_HoleClearance)

    def hole_to_hole(self):
        return int(self.ds.m_HoleToHoleMin)

    def edge_clearance(self):
        return int(self.ds.m_CopperEdgeClearance)


def selftest_minoptmax(pcbnew, board):
    """Returns the decoded window of a track on a board whose .kicad_dru sets
    (constraint track_width (min 0.15mm) (opt 0.3mm) (max 0.5mm)); expected 150000/300000/500000."""
    o = Oracle(pcbnew, board)
    net = None
    for code, n in board.GetNetInfo().NetsByNetcode().items():
        if code > 0:
            net = n
            break
    t = o._track(net, pcbnew.F_Cu, 200000)
    return minoptmax(t.GetWidthConstraint())


def octilinear_ok(dx, dy):
    return dx == 0 or dy == 0 or abs(dx) == abs(dy)


# ================================================================================================
# Custom rules (.kicad_dru) -> per-pair rule table (ARCH A8; FORMAT.md Change 2026-11-14b, CRULE/CTERM)
#
# Pure python (no pcbnew): parse the rule file, parse each condition into a boolean formula over
# atoms, compile it to disjunctive normal form, split each term into an A part and a B part.
# Net-level atoms (NetClass, hasNetclass, NetName, inDiffPair) become rule-class sets (S0 refines
# the KiCad net classes so that every net-level atom is constant per class); item-level atoms
# become literals R<rid> (rule areas, courtyards) and K<kind> (Type, Pad_Type). Atoms outside this
# form (fromTo, memberOfFootprint, Reference, Layer, isCoupledDiffPair, ...) make the rule
# uncompilable; length-type rules keep fromTo in the per-net constraint table instead.
#
# KiCad 9.0.8 semantics encoded here (pcbexpr_evaluator / libeval / drc_engine):
# - string == : case-insensitive; wildcard match (* ?) when the literal contains * or ?.
# - NetClass == 'x': true if x matches a constituent net class of the (composite) effective class
#   or the effective class's full name.  hasNetclass('x'): exact constituent name.
# - inDiffPair('x'): MatchDpSuffix (skip trailing digits/_; then + - P N), partner net must exist,
#   base name (or base without trailing _) matches x (wx Matches, case-sensitive).
# - insideCourtyard / intersectsCourtyard('ref*'): footprints whose reference matches (case-
#   sensitive wildcard), front and back courtyards, 2-D collision (touching counts).
# - intersectsArea('name'): rule areas of that name sharing a layer with the item; the area outline
#   is deflated by the DRC epsilon first (touching does not count); enclosedByArea: item inside the
#   (undeflated) outline.
# ================================================================================================

import fnmatch as _fnmatch
import re as _re

UNIT_NM = {"mm": 1e6, "um": 1e3, "mil": 25400.0, "mils": 25400.0, "in": 25.4e6, "nm": 1.0}
CHECKER_TYPES = ("clearance", "hole_clearance", "edge_clearance", "hole_to_hole", "track_width",
                 "via_diameter", "hole_size", "annular_width")
SINGLE_TYPES = ("track_width", "via_diameter", "hole_size", "annular_width", "via_count", "disallow",
                "length", "skew", "diff_pair_gap", "diff_pair_uncoupled")
NET_ATOMS = ("NC", "HNC", "XNC", "NN", "DP")
KIND_OF_TYPE = {"track": "track", "via": "via", "pad": "pad", "zone": "zone"}
KIND_OF_PADTYPE = {"smd": "smd", "through-hole": "pth", "npth, mechanical": "npth", "npth": "npth"}


def _sexpr(text):
    """Tokenise + parse an s-expression file into nested lists of str."""
    toks = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif c == "#":
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c in "()":
            toks.append(c)
            i += 1
        elif c == '"':
            j = i + 1
            buf = []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    buf.append(text[j + 1])
                    j += 2
                    continue
                buf.append(text[j])
                j += 1
            toks.append(("S", "".join(buf)))
            i = j + 1
        else:
            j = i
            while j < n and text[j] not in " \t\r\n()\"":
                j += 1
            toks.append(text[i:j])
            i = j
    pos = 0
    out = []
    stack = [out]
    for t in toks:
        if t == "(":
            nl = []
            stack[-1].append(nl)
            stack.append(nl)
        elif t == ")":
            if len(stack) > 1:
                stack.pop()
        else:
            stack[-1].append(t[1] if isinstance(t, tuple) else t)
        pos += 1
    return out


def _value_nm(items):
    """['0.1mm'] or ['0.1', 'mm'] or ['3'] -> (nm or count, unit)."""
    s = " ".join(str(x) for x in items).strip()
    m = _re.match(r"^\s*([-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*([A-Za-z]*)\s*$", s)
    if not m:
        return None, s
    v = float(m.group(1))
    u = m.group(2).lower()
    if u in UNIT_NM:
        return int(round(v * UNIT_NM[u])), u
    if u in ("", "deg"):
        return v, u
    return None, s


def parse_dru(text):
    """-> list of rules in file order: {idx, name, layer, cond, severity, constraints: [
    {type, min, opt, max, args}]} (lengths in nm; counts/angles unitless)."""
    rules = []
    for node in _sexpr(text):
        if not isinstance(node, list) or not node or node[0] != "rule":
            continue
        r = {"idx": len(rules), "name": str(node[1]) if len(node) > 1 else "", "layer": None,
             "cond": None, "severity": None, "constraints": []}
        for sub in node[2:]:
            if not isinstance(sub, list) or not sub:
                continue
            key = sub[0]
            if key == "layer" and len(sub) > 1:
                r["layer"] = str(sub[1])
            elif key == "condition" and len(sub) > 1:
                r["cond"] = " ".join(str(x) for x in sub[1:] if not isinstance(x, list))
            elif key == "severity" and len(sub) > 1:
                r["severity"] = str(sub[1])
            elif key == "constraint" and len(sub) > 1:
                c = {"type": str(sub[1]), "min": None, "opt": None, "max": None, "args": []}
                for a in sub[2:]:
                    if isinstance(a, list) and a and a[0] in ("min", "opt", "max"):
                        c[a[0]], _u = _value_nm(a[1:])
                    elif isinstance(a, list):
                        c["args"].append(" ".join(str(x) for x in a))
                    else:
                        c["args"].append(str(a))
                r["constraints"].append(c)
        rules.append(r)
    return rules


# ---- condition expressions ---------------------------------------------------------------------

_TOK = _re.compile(r"\s*(?:(\|\||&&|==|!=|<=|>=)|([!(),<>])|'([^']*)'|\"([^\"]*)\"|"
                   r"([A-Za-z_][A-Za-z0-9_.]*)|([0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?[A-Za-z]*))")


def _cond_tokens(s):
    out = []
    i = 0
    s = s.strip()
    while i < len(s):
        j = i
        while j < len(s) and s[j] in " \t\r\n":
            j += 1
        if j < len(s) and s[j] == "'" and s.find("'", j + 1) < 0:
            out.append(("str", s[j + 1:]))  # unterminated literal: KiCad reads to the end
            break
        m = _TOK.match(s, i)
        if not m or m.end() == i:
            if s[i:].strip() == "":
                break
            raise ValueError("cannot tokenise condition at %r" % s[i:i + 20])
        i = m.end()
        if m.group(1) or m.group(2):
            out.append(("op", m.group(1) or m.group(2)))
        elif m.group(3) is not None:
            out.append(("str", m.group(3)))
        elif m.group(4) is not None:
            out.append(("str", m.group(4)))
        elif m.group(5):
            out.append(("id", m.group(5)))
        elif m.group(6):
            out.append(("num", m.group(6)))
    return out


def parse_condition(s):
    """Condition string -> AST: ('or',[..]) ('and',[..]) ('not',x) ('cmp',op,l,r)
    ('call',obj,fn,[args]) ('prop',obj,name) ('str',s) ('num',s)."""
    toks = _cond_tokens(s)
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else ("eof", None)

    def take(kind=None, val=None):
        t = peek()
        if (kind and t[0] != kind) or (val and t[1] != val):
            raise ValueError("expected %s %s at token %d of %r" % (kind, val, pos[0], s))
        pos[0] += 1
        return t

    def p_or():
        xs = [p_and()]
        while peek() == ("op", "||"):
            take()
            xs.append(p_and())
        return xs[0] if len(xs) == 1 else ("or", xs)

    def p_and():
        xs = [p_not()]
        while peek() == ("op", "&&"):
            take()
            xs.append(p_not())
        return xs[0] if len(xs) == 1 else ("and", xs)

    def p_not():
        if peek() == ("op", "!"):
            take()
            return ("not", p_not())
        return p_cmp()

    def p_cmp():
        a = p_primary()
        t = peek()
        if t[0] == "op" and t[1] in ("==", "!=", "<", ">", "<=", ">="):
            take()
            b = p_primary()
            return ("cmp", t[1], a, b)
        return a

    def p_primary():
        t = peek()
        if t == ("op", "("):
            take()
            x = p_or()
            take("op", ")")
            return x
        if t[0] == "str":
            take()
            return ("str", t[1])
        if t[0] == "num":
            take()
            return ("num", t[1])
        if t[0] == "id":
            take()
            name = t[1]
            obj, _, prop = name.partition(".")
            if peek() == ("op", "("):
                take()
                args = []
                while peek() != ("op", ")"):
                    args.append(p_or())
                    if peek() == ("op", ","):
                        take()
                take("op", ")")
                return ("call", obj, prop, args)
            return ("prop", obj, prop) if prop else ("id", name)
        raise ValueError("unexpected token %r in %r" % (t, s))

    x = p_or()
    if pos[0] != len(toks):
        raise ValueError("trailing tokens in %r" % s)
    return x


def _render(n):
    k = n[0]
    if k == "str":
        return "'%s'" % n[1]
    if k in ("num", "id"):
        return n[1]
    if k == "prop":
        return "%s.%s" % (n[1], n[2])
    if k == "call":
        return "%s.%s(%s)" % (n[1], n[2], ",".join(_render(a) for a in n[3]))
    if k == "cmp":
        return "%s %s %s" % (_render(n[2]), n[1], _render(n[3]))
    if k == "not":
        return "!" + _render(n[1])
    return "(" + (" || " if k == "or" else " && ").join(_render(x) for x in n[1]) + ")"


def _str_arg(a):
    if a[0] == "str":
        return a[1]
    if a[0] in ("or", "and") and len(a[1]) == 1:
        return _str_arg(a[1][0])
    return None


def condition_formula(ast):
    """AST -> formula over atoms: ('atom', atom) ('not', f) ('and'/'or', [f]) ('const', bool).
    Atoms (tuples): ('NC'|'HNC'|'XNC'|'NN'|'DP', side, pattern), ('TY', side, type), ('PT', side, padtype),
    ('AREA', side, name, 'I'|'E'), ('CY', side, refpattern, 'FB'|'F'|'B'), ('FT', side, a, b),
    ('LY', side, layername), ('CP', 'AB', None) = AB.isCoupledDiffPair(), ('?', text)."""
    k = ast[0]
    if k in ("or", "and"):
        return (k, [condition_formula(x) for x in ast[1]])
    if k == "not":
        return ("not", condition_formula(ast[1]))
    if k == "num":
        try:
            return ("const", float(_re.match(r"[0-9.eE+-]+", ast[1]).group(0)) != 0)
        except Exception:
            return ("atom", ("?", _render(ast)))
    if k == "cmp":
        op, l, r = ast[1], ast[2], ast[3]
        if l[0] in ("str", "or", "and") and r[0] == "prop":
            l, r = r, l
        rv = _str_arg(r)
        if l[0] == "prop" and rv is not None and op in ("==", "!="):
            side, prop = l[1], l[2].lower()
            atom = None
            if side in ("A", "B"):
                if prop == "netclass":
                    atom = ("NC", side, rv)
                elif prop == "netname":
                    atom = ("NN", side, rv)
                elif prop == "type":
                    atom = ("TY", side, rv.lower())
                elif prop == "pad_type":
                    atom = ("PT", side, rv.lower())
                elif prop == "layer":
                    atom = ("LY", side, rv)
            if atom is None:
                atom = ("?", _render(ast))
            return ("atom", atom) if op == "==" else ("not", ("atom", atom))
        return ("atom", ("?", _render(ast)))
    if k == "call":
        side, fn, args = ast[1], ast[2].lower(), [_str_arg(a) for a in ast[3]]
        a0 = args[0] if args else None
        if side == "AB" and fn == "iscoupleddiffpair" and not args:
            return ("atom", ("CP", "AB", None))
        if side in ("A", "B"):
            if fn == "hasexactnetclass" and a0 is not None:
                return ("atom", ("XNC", side, a0))
            if fn == "indiffpair" and a0 is not None:
                return ("atom", ("DP", side, a0))
            if fn == "hasnetclass" and a0 is not None:
                return ("atom", ("HNC", side, a0))
            if fn in ("intersectsarea", "insidearea") and a0 is not None:
                return ("atom", ("AREA", side, a0, "I"))
            if fn == "enclosedbyarea" and a0 is not None:
                return ("atom", ("AREA", side, a0, "E"))
            if fn in ("insidecourtyard", "intersectscourtyard") and a0 is not None:
                return ("atom", ("CY", side, a0, "FB"))
            if fn in ("insidefrontcourtyard", "intersectsfrontcourtyard") and a0 is not None:
                return ("atom", ("CY", side, a0, "F"))
            if fn in ("insidebackcourtyard", "intersectsbackcourtyard") and a0 is not None:
                return ("atom", ("CY", side, a0, "B"))
            if fn == "fromto" and len(args) == 2 and None not in args:
                return ("atom", ("FT", side, args[0], args[1]))
        return ("atom", ("?", _render(ast)))
    return ("atom", ("?", _render(ast)))


def formula_map(f, fn):
    """Replace every atom by fn(atom) (a formula)."""
    k = f[0]
    if k == "atom":
        return fn(f[1])
    if k == "not":
        return ("not", formula_map(f[1], fn))
    if k in ("and", "or"):
        return (k, [formula_map(x, fn) for x in f[1]])
    return f


def formula_atoms(f, out=None):
    out = [] if out is None else out
    k = f[0]
    if k == "atom":
        if f[1] not in out:
            out.append(f[1])
    elif k == "not":
        formula_atoms(f[1], out)
    elif k in ("and", "or"):
        for x in f[1]:
            formula_atoms(x, out)
    return out


def formula_eval(f, val):
    """Three-valued evaluation; val(atom) -> True/False/None."""
    k = f[0]
    if k == "const":
        return f[1]
    if k == "atom":
        return val(f[1])
    if k == "not":
        v = formula_eval(f[1], val)
        return None if v is None else (not v)
    vs = [formula_eval(x, val) for x in f[1]]
    if k == "and":
        if any(v is False for v in vs):
            return False
        return None if any(v is None for v in vs) else True
    if any(v is True for v in vs):
        return True
    return None if any(v is None for v in vs) else False


def formula_dnf(f, limit=20000):
    """-> list of terms (frozenset of (atom, positive)); [] = false, [frozenset()] = true."""
    def nnf(g, neg):
        k = g[0]
        if k == "atom":
            return ("lit", g[1], not neg)
        if k == "const":
            return ("const", g[1] != neg)
        if k == "not":
            return nnf(g[1], not neg)
        kk = k if not neg else ("or" if k == "and" else "and")
        return (kk, [nnf(x, neg) for x in g[1]])

    def ok(term):
        pos = set(a for a, p in term if p)
        return not any((a in pos) for a, p in term if not p)

    def go(g):
        k = g[0]
        if k == "lit":
            return [frozenset([(g[1], g[2])])]
        if k == "const":
            return [frozenset()] if g[1] else []
        if k == "or":
            out, seen = [], set()
            for x in g[1]:
                for t in go(x):
                    if t not in seen:
                        seen.add(t)
                        out.append(t)
            return out
        acc = [frozenset()]
        for x in g[1]:
            d = go(x)
            nxt, seen = [], set()
            for a in acc:
                for t in d:
                    u = a | t
                    if u not in seen and ok(u):
                        seen.add(u)
                        nxt.append(u)
            acc = nxt
            if len(acc) > limit:
                raise ValueError("DNF too large")
        return acc

    return go(nnf(f, False))


# ---- net-level predicates (KiCad semantics) ------------------------------------------------------

def _wild(pat):
    return ("*" in pat) or ("?" in pat)


def kicad_str_eq(value, pat):
    """libeval string ==: case-insensitive; wildcard when the literal has * or ?."""
    if _wild(pat):
        return _fnmatch.fnmatchcase((value or "").lower(), pat.lower())
    return (value or "").lower() == pat.lower()


def wx_matches(value, pat):
    """wxString::Matches (case-sensitive * ? wildcards)."""
    return _fnmatch.fnmatchcase(value or "", pat.replace("[", "[[]"))


def match_dp_suffix(name):
    """DRC_ENGINE::MatchDpSuffix -> (polarity, complement, base) ; polarity 0 = not a pair name."""
    rv = 0
    count = 0
    comp = ""
    for ch in reversed(name):
        count += 1
        if ch.isdigit() or ch == "_":
            continue
        if ch == "+":
            comp, rv = "-", 1
        elif ch == "-":
            comp, rv = "+", -1
        elif ch == "N":
            comp, rv = "P", -1
        elif ch == "P":
            comp, rv = "N", 1
        break
    if rv == 0 or count < 1:
        return 0, "", ""
    base = name[:len(name) - count]
    return rv, base + comp + name[len(name) - count + 1:], base


class NetInfo:
    """Net-level facts of one board: name -> (effective net class name, constituent names)."""

    def __init__(self, nets):
        # nets: list of (name, eff_class_name, [constituent names]); index 0 = the no-net
        self.nets = nets
        self.names = set(n[0] for n in nets if n[0])
        self.index = {n[0]: i for i, n in enumerate(nets) if n[0]}

    def partner(self, name):
        pol, comp, base = match_dp_suffix(name or "")
        if pol != 0 and comp in self.names:
            return pol, comp, base
        return 0, "", ""

    def coupled(self, i):
        """KiCad AB.isCoupledDiffPair(): A's net name matches the diff-pair suffix rule and B's net is
        the complement name. -> the index of B's net, or None."""
        if i == 0:
            return None
        pol, comp, _base = match_dp_suffix(self.nets[i][0] or "")
        if pol == 0:
            return None
        return self.index.get(comp)

    def atom(self, i, atom):
        name, eff, cons = self.nets[i]
        k, pat = atom[0], atom[2]
        if k == "NC":
            return any(kicad_str_eq(c, pat) for c in list(cons) + [eff])
        if k == "HNC":
            return pat in cons
        if k == "XNC":  # hasExactNetclass: the effective net class name, exact
            return eff == pat
        if k == "NN":
            return kicad_str_eq(name, pat)
        if k == "DP":
            pol, comp, base = self.partner(name)
            if pol == 0:
                return False
            if wx_matches(base, pat):
                return True
            return base.endswith("_") and wx_matches(base[:-1], pat)
        raise KeyError(atom)


# ---- compile ------------------------------------------------------------------------------------

def layer_clause_set(layer, layer_names, nl):
    """(layer ..) clause -> sorted list of layer indices, or None (no clause = every layer).
    layer_names: list of names per index (canonical and user names accepted)."""
    if layer is None:
        return None
    s = layer.strip()
    if s == "outer":
        return sorted(set([0, nl - 1]))
    if s == "inner":
        return list(range(1, nl - 1))
    for i, names in enumerate(layer_names):
        if s in names:
            return [i]
    return []


class RuleSet:
    """Compiled .kicad_dru of one board.

    Inputs: parsed rules, NetInfo, layer names, and callbacks that map item-level atoms to region
    ids: area_regions(name, mode) -> [rid] and courtyard_region(refpat, sides) -> rid or None.
    After `classify(net_eff_names)` the rule classes are fixed; `crules()` yields the CRULE/CTERM
    records."""

    def __init__(self, rules, netinfo, layer_names, area_regions, courtyard_region):
        self.rules = rules
        self.ni = netinfo
        self.nl = len(layer_names)
        self.layer_names = layer_names
        self.report = []
        self.items = []    # one per (rule, constraint) in file order
        for r in rules:
            try:
                ast = parse_condition(r["cond"]) if r["cond"] else None
                f = condition_formula(ast) if ast else ("const", True)
                err = None
            except Exception as ex:  # noqa: BLE001
                f, err = ("const", False), "parse error: %s" % ex
            # A condition that is a disjunction of A.Layer == 'x' only is a layer clause.
            lays = layer_clause_set(r["layer"], layer_names, self.nl)
            f, lays = self._layer_atoms_to_clause(f, lays)

            def subst(atom):
                if atom[0] == "AREA":
                    rids = area_regions(atom[2], atom[3])
                    if not rids:
                        return ("const", False)
                    return ("or", [("atom", ("R", atom[1], rid)) for rid in rids])
                if atom[0] == "CY":
                    rid = courtyard_region(atom[2], atom[3])
                    if rid is None:
                        return ("const", False)
                    return ("atom", ("R", atom[1], rid))
                if atom[0] == "TY":
                    kd = KIND_OF_TYPE.get(atom[2])
                    return ("atom", ("K", atom[1], kd)) if kd else ("atom", ("?", "%s.Type=='%s'" % (atom[1], atom[2])))
                if atom[0] == "PT":
                    kd = KIND_OF_PADTYPE.get(atom[2])
                    return ("atom", ("K", atom[1], kd)) if kd else ("atom", ("?", "%s.Pad_Type=='%s'" % (atom[1], atom[2])))
                return ("atom", atom)

            g = formula_map(f, subst)
            for c in r["constraints"]:
                self.items.append({"rule": r, "c": c, "formula": g, "raw_formula": f, "layers": lays,
                                   "err": err})
        self.net_atoms = []
        for it in self.items:
            for a in formula_atoms(it["formula"]):
                if a[0] in NET_ATOMS and a not in self.net_atoms:
                    self.net_atoms.append(a)
        self.classes = None

    def _layer_atoms_to_clause(self, f, lays):
        atoms = formula_atoms(f)
        if not atoms or any(a[0] != "LY" or a[1] != "A" for a in atoms):
            return f, lays
        try:
            terms = formula_dnf(f)
        except ValueError:
            return f, lays
        if not terms or any(len(t) != 1 or not next(iter(t))[1] for t in terms):
            return f, lays
        want = set()
        for t in terms:
            (atom, _pos), = tuple(t)
            want.update(layer_clause_set(atom[2], self.layer_names, self.nl) or [])
        if lays is not None:
            want &= set(lays)
        return ("const", True), sorted(want)

    # -- rule classes ----------------------------------------------------------------------------
    def _atom_set(self, atom):
        if atom not in self._aset:
            self._aset[atom] = frozenset(i for i in range(len(self.ni.nets)) if self.ni.atom(i, atom))
        return self._aset[atom]

    def classify(self, net_sets):
        """Rule classes = the coarsest partition of the nets that keeps the effective KiCad net class
        and every term's net set (net_sets) constant per class. Class 0 = the no-net's (Default)."""
        sets = list(net_sets)
        key_of = {}
        names, reps = [], []
        net_cls = []
        used = {}
        for i, (name, eff, cons) in enumerate(self.ni.nets):
            eff0 = "Default" if i == 0 else eff
            key = (eff0, tuple(i in s for s in sets))
            if key not in key_of:
                key_of[key] = len(names)
                k = used.get(eff0, 0)
                used[eff0] = k + 1
                names.append(eff0 if k == 0 else "%s:%d" % (eff0, k))
                reps.append(i)
            net_cls.append(key_of[key])
        self.classes = {"names": names, "net_cls": net_cls, "reps": reps}
        return self.classes

    def _expand_coupled(self, pt, cp, nall):
        """A term with an AB.isCoupledDiffPair() literal over net sets -> terms without it (the rule
        classes then single out the pairs involved: classify keeps every term's net set constant per
        class). Same-net pairs never meet a clearance test, so (a, a) may match freely.
        Positive: one term per coupled pair {i, j} (both nets in one set when the two sides allow).
        Negative: A-nets without a coupled net keep B; for the rest, B outside every pair involved,
        plus 2 x ceil(log2 #pairs) terms over the pair-index bits (A and B in pairs whose indices
        differ in bit t), which covers exactly the B-nets of other pairs. Keeps the term count low
        (pcbr's checker takes at most 128 checker-type terms per board)."""
        def S(s):
            s = frozenset(s)
            return "*" if s == nall else s
        nsA = nall if pt[0] == "*" else pt[0]
        nsB = nall if pt[2] == "*" else pt[2]
        out, plain, seen = [], [], set()
        pid = {}
        for i in sorted(nsA):
            j = self.ni.coupled(i)
            if j is None or (cp and j not in nsB):
                if not cp:
                    plain.append(i)
                continue
            key = (min(i, j), max(i, j))
            if cp:
                if pt[1] == pt[3] and i in nsB and j in nsA:
                    if key not in seen:
                        seen.add(key)
                        out.append((frozenset(key), pt[1], frozenset(key), pt[3]))
                else:
                    out.append((frozenset([i]), pt[1], frozenset([j]), pt[3]))
            else:
                pid.setdefault(key, len(pid))
        if cp:
            return out
        if plain:
            out.append((S(plain), pt[1], pt[2], pt[3]))
        if not pid:
            return out
        idx = {}
        for (i, j), k in pid.items():
            idx[i] = k
            idx[j] = k
        Q = [i for i in sorted(nsA) if i in idx and i not in plain]
        U = frozenset(idx)
        far = nsB - U
        if far:
            out.append((S(Q), pt[1], S(far), pt[3]))
        nb = max(1, (len(pid) - 1).bit_length())
        UB = [n for n in sorted(U) if n in nsB]
        for t in range(nb):
            q0 = [i for i in Q if not (idx[i] >> t) & 1]
            q1 = [i for i in Q if (idx[i] >> t) & 1]
            u0 = [n for n in UB if not (idx[n] >> t) & 1]
            u1 = [n for n in UB if (idx[n] >> t) & 1]
            if q0 and u1:
                out.append((S(q0), pt[1], S(u1), pt[3]))
            if q1 and u0:
                out.append((S(q1), pt[1], S(u0), pt[3]))
        return out

    # -- CRULE / CTERM ---------------------------------------------------------------------------
    def compile(self):
        """-> list of compiled items {src, rule, type, layers, min, opt, max, args, terms, ok, why}
        with terms = [(a_cls, a_lits, b_cls, b_lits)]; a_cls/b_cls '*' or sorted class ids,
        lits '*' or tuple of 'R<rid>', '!R<rid>', 'K<kind>', '!K<kind>'. Also fixes the rule classes
        (self.classes): terms are first built over net sets, merged, and the classes are the
        partition those sets induce."""
        self._aset = {}
        nall = frozenset(range(len(self.ni.nets)))
        out = []
        for src, it in enumerate(self.items):
            r, c = it["rule"], it["c"]
            rec = {"src": src, "rule": r["name"], "rule_idx": r["idx"], "type": c["type"],
                   "layers": it["layers"], "min": c["min"], "opt": c["opt"], "max": c["max"],
                   "args": c["args"], "severity": r["severity"], "cond": r["cond"], "ok": True,
                   "why": None, "terms": [], "fromto": None}
            if it["err"]:
                rec.update(ok=False, why=it["err"])
                out.append(rec)
                continue
            atoms = formula_atoms(it["formula"])
            ft = [a for a in atoms if a[0] == "FT"]
            bad = [a for a in atoms if a[0] in ("?", "LY", "FT")]
            if ft:
                rec["fromto"] = [ft[0][2], ft[0][3]]
            if bad:
                rec.update(ok=False, why="not compilable: " + "; ".join(
                    (a[1] if a[0] == "?" else "%s.%s" % (a[1], {"LY": "Layer", "FT": "fromTo"}[a[0]])) for a in bad))
                out.append(rec)
                continue
            try:
                terms = formula_dnf(it["formula"])
            except ValueError as ex:
                rec.update(ok=False, why=str(ex))
                out.append(rec)
                continue
            if not terms:
                rec.update(ok=False, why="never matches")
                out.append(rec)
                continue
            parts = []
            for t in terms:
                sides = {"A": {"net": [], "lits": []}, "B": {"net": [], "lits": []}}
                cp = None
                for atom, pos in t:
                    s = atom[1]
                    if atom[0] == "CP":
                        cp = pos
                    elif atom[0] in NET_ATOMS:
                        sides[s]["net"].append((atom, pos))
                    elif atom[0] == "R":
                        sides[s]["lits"].append(("" if pos else "!") + "R%d" % atom[2])
                    elif atom[0] == "K":
                        sides[s]["lits"].append(("" if pos else "!") + "K" + atom[2])
                pt = []
                dead = False
                for s in ("A", "B"):
                    if sides[s]["net"]:
                        ns = nall
                        for a, p in sides[s]["net"]:
                            ns = ns & (self._atom_set(a) if p else (nall - self._atom_set(a)))
                        if not ns:
                            dead = True
                        pt.append("*" if ns == nall else ns)
                    else:
                        pt.append("*")
                    pt.append(tuple(sorted(set(sides[s]["lits"]))) or "*")
                if dead:
                    continue
                if cp is None:
                    parts.append(tuple(pt))
                else:
                    parts.extend(self._expand_coupled(pt, cp, nall))
            parts = _merge_terms(parts, nall)
            if not parts:
                rec.update(ok=False, why="never matches")
            rec["terms"] = parts
            out.append(rec)
        # classes from the merged net sets, then net sets -> class id tuples
        sets = []
        seen = set()
        for rec in out:
            for t in rec["terms"]:
                for s in (t[0], t[2]):
                    if s != "*" and s not in seen:
                        seen.add(s)
                        sets.append(s)
        cl = self.classify(sets)
        ncls = len(cl["names"])
        for rec in out:
            nt = []
            for t in rec["terms"]:
                conv = []
                for s in (t[0], t[2]):
                    if s == "*":
                        conv.append("*")
                    else:
                        c = tuple(sorted(set(cl["net_cls"][i] for i in s)))
                        conv.append("*" if len(c) == ncls else c)
                nt.append((conv[0], t[1], conv[1], t[3]))
            rec["terms"] = nt
        self.compiled = out
        return out


def _merge_terms(parts, nall):
    """Merge terms that differ only in one side's net set."""
    def cls_union(a, b):
        if a == "*" or b == "*":
            return "*"
        u = a | b
        return "*" if u == nall else u

    for side in (0, 2):
        groups = {}
        order = []
        for p in parts:
            key = tuple(x for i, x in enumerate(p) if i != side)
            if key not in groups:
                groups[key] = p[side]
                order.append(key)
            else:
                groups[key] = cls_union(groups[key], p[side])
        parts = []
        for key in order:
            lst = list(key)
            lst.insert(side, groups[key])
            parts.append(tuple(lst))
    # drop exact duplicates
    seen, out = set(), []
    for p in parts:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


# ---- resolution (python mirror of the checker semantics, for S0 rows and validation) -----------

def _lits_hold(lits, item):
    if lits == "*":
        return True
    for l in lits:
        neg = l.startswith("!")
        body = l[1:] if neg else l
        if body[0] == "R":
            v = int(body[1:]) in item["regions"]
        else:
            k = body[1:]
            if k in ("smd", "pth", "npth"):
                v = item["kind"] == "pad" and item.get("padattr") == k
            else:
                v = item["kind"] == k
        if v == neg:
            return False
    return True


def term_holds(term, a, b):
    """Ordered (A = a, B = b). b None = single-item: B part must be '* *'."""
    a_cls, a_lits, b_cls, b_lits = term
    if a_cls != "*" and a["cls"] not in a_cls:
        return False
    if not _lits_hold(a_lits, a):
        return False
    if b is None:
        return b_cls == "*" and b_lits == "*"
    if b_cls != "*" and b.get("cls") not in b_cls:
        return False
    return _lits_hold(b_lits, b)


def rule_matches(rec, a, b, layer=None):
    if not rec["ok"]:
        return False
    if layer is not None and rec["layers"] is not None and layer not in rec["layers"]:
        return False
    if not rec["terms"]:
        return False
    for t in rec["terms"]:
        if term_holds(t, a, b) or (b is not None and term_holds(t, b, a)):
            return True
    return False


def resolve_pair(compiled, ctype, a, b, layer, implicit, nc_clr_of=None, board_value=None):
    """ARCH A8 pair value: (value, rule name or None). implicit = max(own(a), own(b)) used when no
    custom rule of the type matches; nc_clr_of(item) for rules without a min."""
    M = [r for r in compiled if r["type"] == ctype and rule_matches(r, a, b, layer)]
    if not M:
        return implicit, None
    v = None
    for r in M:
        if r["min"] is not None:
            v = r["min"]
    if v is None:
        if ctype == "clearance" and nc_clr_of is not None:
            v = max(nc_clr_of(a), nc_clr_of(b))
        else:
            v = board_value
    return v, M[-1]["rule"]


def resolve_single(compiled, ctype, a, layer=None):
    """Single-item constraint: per field, the last matching rule that sets it.
    -> {min, opt, max, rules: [names]} (None where no rule sets the field)."""
    out = {"min": None, "opt": None, "max": None, "rules": []}
    for r in compiled:
        if r["type"] != ctype:
            continue
        lay = None if ctype in ("via_diameter", "hole_size", "annular_width", "via_count") else layer
        if not rule_matches(r, a, None, lay):
            continue
        out["rules"].append(r["rule"])
        for f in ("min", "opt", "max"):
            if r[f] is not None:
                out[f] = r[f]
    return out


def arc_chord_points(cx, cy, R, a0, sweep, sag=1000.0):
    """Points along an arc (centre, radius, start angle, signed sweep in radians), chord sagitta <= sag.
    Returns (points as float tuples, actual sagitta)."""
    if R <= sag:
        n = max(1, int(math.ceil(abs(sweep) / (math.pi / 2))))
    else:
        half = math.acos(max(-1.0, 1.0 - sag / R))
        n = max(1, int(math.ceil(abs(sweep) / (2 * half))))
    pts = []
    for i in range(n + 1):
        a = a0 + sweep * i / n
        pts.append((cx + R * math.cos(a), cy + R * math.sin(a)))
    s = R * (1 - math.cos(abs(sweep) / (2 * n)))
    return pts, s
