"""Via-in-pad only where a through via does not fit between the balls: the judge's no-fit list (user ruling 11-20,
relayed by the director: 只在放不下时允许, allowed only where it does not fit). The one definition is
design\\VIP_NOFIT_RULE_20261120.md; this module implements its sections 1-4 (candidates, inputs, the test, the list
record), tools\\fab_floor.py its section 5 (exemption, list match, cost columns). The router side implements the same
text without reading this code. Plain Python, no KiCad: tools\\fixtures\\vipnofit tests it.

Rule text as implemented (section numbers are the spec's; A1-A7 are its 11-20 night amendments, which win):
- 1. Candidates: the judge report's fab_bga_regions (BGA packages; arrays_not_bga are never candidates).
- 2. Inputs. Routed copper and human copper are never read; copper zones are never read (A3).
  - A1, one rule source: the project file the judge's clearance DRC loads, i.e. the board's own project file
    (own.kicad_pro on the seven boards that have none), and the board's .kicad_dru. Net-class clearances come from
    that project file (H11: 0.2 mm; the KiCad 5 board file's 0.1 mm classes are not used).
  - A2, geometry source: pads, footprints, rule areas and the board setup fallback come from the ORIGINAL board file
    (fab_floor passes it), never from the routed board or its project.
  - Pads: the SMD pads of footprint `ref` on its ball layer (the outer copper layer most of them are on), with their
    real shapes and rotation (tools\\kpcb_lite.py Pad.dist); pads of other footprints are not used.
  - Ball grid: pad centres snapped to pitch_nm [px, py] in the package's own frame (S0 gives the pitch in the
    footprint frame and the ball box as that frame's box: frames), on the lattice offset most centres share
    (modal_offset); a pad more than a quarter pitch off the grid is not a ball (it still counts in the test). A cell
    is four balls (i, j), (i+1, j), (i, j+1), (i+1, j+1), all present; its site is the mean of their four centres. A
    staggered (hex) array snaps to a checkerboard: no cell, never on the list.
  - Nets (A3, no net-kind split): the via carries any ball net of the array (Default, no net, when no ball has
    one); the other pad of a pair is any other ball, no-net balls included (class Default; two no-net balls are
    distinct nets).
  - Floor via candidates: (1) the through padstacks of every class among the ball nets (Default when no ball has a
    net), judge report fab_via.<class>.rule (region 0) and the other entries of fab_via.<class>.rule_padstacks
    unless every DRU via rule (via_diameter / hole_size) plainly excludes this array; (2) the minimum padstack,
    always (A3), drill = minimum through drill, dia = max(minimum via diameter, drill + 2 x minimum annular ring),
    each minimum from the board setup (the project's design_settings.rules, else the original board's) or from a DRU
    hole_size / via_diameter / annular_width min that applies there, through ingest's fab gate (FAB_VIA_* constants:
    a drill under 50 um is unset and 150 um applies; a drill in [50, 150) um is HDI-only and the candidate is
    dropped; an annular ring under 50 um becomes 50 um; even_up).
  - Clearance c: per pair of distinct ball nets (via net, pad net) the larger of the two classes' net-class
    clearances (the net's class from the judge report's fab_rule.net_class; its clearance as A1's project file
    defines it: its class, a class it lacks taking its Default, a composite its highest-priority part, floored at
    the board's minimum clearance; a project without classes: fab_rule.class_clearance_nm), overridden by the DRU
    clearance rules that apply (priority = file order, the last one that applies wins; a constraint is read by its
    min, an opt-only constraint sets no DRC minimum and is not used; severity ignore = 0). A4: a pad with a local
    clearance override (its own, else its footprint's) has that clearance, max(override, board minimum clearance),
    as KiCad gives it precedence over everything else. An unmakeable value (ingest.designer_unset with the board's
    implausible flag) becomes FAB_FLOOR_BGA_NM. c = the smallest over the pairs.
  - Hole clearance h: the board setup's min_hole_clearance, overridden the same way by DRU hole_clearance rules;
    0 = no constraint. h = the smallest over the pairs.
  - When a rule's reach is unclear, assume the via fits: each DRU condition is evaluated three-valued (matches /
    plainly excluded / unclear) for the via (A or B) against a ball pad (the other), both at the ball-box centre.
    A matching rule is used; a plainly excluded one never; an unclear one only when it makes the via fit more
    easily AFTER the gates (A5): a clearance compared after designer_unset's floor, a via minimum through the fab
    gate (every value each minimum can take is combined and gated; what the gate keeps is a candidate, so a smaller
    unclear drill that the gate drops as HDI-only is not used and a larger one that rescues a dropped minimum is).
    Plain exclusions: an area or courtyard condition whose named area (holes honoured) / footprint courtyard does not
    contain the ball-box centre, or that names one the board does not have; a net-class or net-name condition no
    ball net meets; a layer clause without the ball layer (clearance, hole clearance; a through via is on every
    copper layer of the board for its size rules); a layer the board does not have (layer clause or existsOnLayer,
    A5); an item-type condition (A.Type == 'Track' / 'Zone', A.Pad_Type on a via, ...). Anything this reader does
    not know is unclear. KiCad 9 composite net classes (S0 'X,Default'): A.NetClass == 'X' is unclear,
    hasNetclass('X') matches.
- 3. The test, at a site S, for every pad P of the package on the ball layer: copper margin dist(S, P) - D/2 - c,
  hole margin dist(S, P) - d/2 - h (dist = the exact Euclidean distance to P's copper, 0 inside). A7: margins are
  exact, reported as integer nm rounded down (no half-to-even rounding), and a margin fits exactly when that integer
  is >= 0 (a margin of exactly 0 fits). An array is no-fit when no candidate fits at any of its cells; with no cell
  it is never on the list. The array margin is the largest min(copper, hole) over candidates and cells.
- 4. One record per array (the list, and the same record for each array that fits: the fit table). A6: a listed
  array is the footprint itself; a listed reference held by more than one footprint makes the list not computed.
"""
import fnmatch
import itertools
import json
import math
import os
import re

SPEC = "design\\VIP_NOFIT_RULE_20261120.md"
RULING = "user ruling 11-20: 只在放不下时允许 (via-in-pad allowed only where a through via does not fit)"
OFF_GRID = 0.25          # a pad more than this share of a pitch off the grid is not a ball
NOTHING = object()       # a property the item does not have (KiCad: null; == is false, != is true)


def _ing():
    import ingest   # noqa: WPS433  (at call time: fab_floor's one definition; the fixtures may stand it in)
    return ingest


def even_up(v):
    v = int(v)
    return v + (v & 1)


def min_padstack(drill_min, dia_min, ann_min):
    """Section 2's fab gate (ingest.via_min_padstack, its FAB_VIA_* constants) -> (dia, drill, verdicts); dia and
    drill None when the drill is in the HDI-only range."""
    ing = _ing()
    ver = []
    drill = int(drill_min or 0)
    if drill < ing.FAB_VIA_UNMAKEABLE_NM:
        ver.append("drill %d unset: floor %d" % (drill, ing.FAB_VIA_MIN_DRILL_NM))
        drill = ing.FAB_VIA_MIN_DRILL_NM
    elif drill < ing.FAB_VIA_MIN_DRILL_NM:
        ver.append("drill %d in the HDI-only range (< %d): dropped" % (drill, ing.FAB_VIA_MIN_DRILL_NM))
        return None, None, ver
    ann = int(ann_min or 0)
    if ann < ing.FAB_VIA_MIN_ANNULAR_NM:
        ver.append("annular ring %d unset: %d" % (ann, ing.FAB_VIA_MIN_ANNULAR_NM))
        ann = ing.FAB_VIA_MIN_ANNULAR_NM
    dia = max(int(dia_min or 0), drill + 2 * ann)
    return even_up(dia), even_up(drill), ver or ["ok"]


# ---------------------------------------------------------------------------------------------- DRU file
UNIT_NM = {"mm": 1e6, "mil": 25400.0, "mils": 25400.0, "um": 1e3, "in": 25.4e6, "nm": 1.0, None: 1e6}
VAL = re.compile(r"^([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(mm|mils|mil|um|in|nm)?$")
STOK = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')


def length_nm(tok):
    """'0.1mm', '4mil', '0.1' (mm), '0.mm' -> nm (int), or None."""
    m = VAL.match(str(tok).strip())
    if not m:
        return None
    return int(round(float(m.group(1)) * UNIT_NM[m.group(2)]))


def _strip_comments(text):
    out, inq, i, n = [], False, 0, len(text)
    while i < n:
        ch = text[i]
        if inq:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                inq = False
        elif ch == '"':
            inq = True
            out.append(ch)
        elif ch == "#":
            while i < n and text[i] != "\n":
                i += 1
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _sexpr(text):
    stack, cur = [], []
    for m in STOK.finditer(_strip_comments(text)):
        t = m.group(0)
        if t == "(":
            stack.append(cur)
            cur = []
        elif t == ")":
            if not stack:
                continue
            done = cur
            cur = stack.pop()
            cur.append(done)
        else:
            cur.append(t[1:-1].replace('\\"', '"') if t[0] == '"' else t)
    while stack:   # an unclosed list: keep what was read
        done = cur
        cur = stack.pop()
        cur.append(done)
    return cur


def parse_dru(text):
    """A .kicad_dru -> its rules in file order: {index, name, layer (the clause's words or None), condition (str or
    None; several conditions are joined with &&), severity, constraints {type: {min, opt, max} (nm) or {"args"}}}."""
    rules = []
    for node in _sexpr(text or ""):
        if not isinstance(node, list) or not node or node[0] != "rule":
            continue
        r = {"index": len(rules), "name": str(node[1]) if len(node) > 1 and isinstance(node[1], str) else "?",
             "layer": None, "condition": None, "severity": None, "constraints": {}}
        conds = []
        for x in node[2:]:
            if not isinstance(x, list) or not x:
                continue
            head = x[0]
            if head == "layer":
                r["layer"] = [str(w) for w in x[1:] if isinstance(w, str)]
            elif head == "condition":
                conds += [str(w) for w in x[1:] if isinstance(w, str)]
            elif head == "severity":
                r["severity"] = str(x[1]) if len(x) > 1 else None
            elif head == "constraint" and len(x) > 1 and isinstance(x[1], str):
                c = {"min": None, "opt": None, "max": None, "args": []}
                for y in x[2:]:
                    if isinstance(y, list) and y and y[0] in ("min", "opt", "max"):
                        c[y[0]] = length_nm("".join(str(w) for w in y[1:] if isinstance(w, str)))
                    elif isinstance(y, str):
                        c["args"].append(y)
                r["constraints"][str(x[1])] = c
        if conds:
            r["condition"] = " && ".join("(%s)" % c for c in conds) if len(conds) > 1 else conds[0]
        rules.append(r)
    return rules


# ---------------------------------------------------------------------------------------------- conditions
ETOK = re.compile(r"\s*(?:(?P<str>'(?:[^'\\]|\\.)*')|(?P<op>&&|\|\||==|!=|<=|>=|<|>|!|\(|\)|,)|"
                  r"(?P<num>\d+(?:\.\d*)?(?:mm|mils|mil|um|in)?)|(?P<id>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*))")


class Unparsed(Exception):
    pass


def parse_cond(s):
    """A DRU condition -> an expression tree; Unparsed when this reader does not know its syntax."""
    toks, pos, s = [], 0, s or ""
    while pos < len(s):
        if s[pos:].strip() == "":
            break
        m = ETOK.match(s, pos)
        if not m or m.end() == pos:
            raise Unparsed(s[pos:pos + 20])
        pos = m.end()
        kind = m.lastgroup
        toks.append((kind, m.group(kind)))
    i = [0]

    def peek():
        return toks[i[0]] if i[0] < len(toks) else (None, None)

    def take(v=None):
        t = peek()
        if v is not None and t[1] != v:
            raise Unparsed("want %r at %r" % (v, t))
        i[0] += 1
        return t

    def p_or():
        xs = [p_and()]
        while peek()[1] == "||":
            take()
            xs.append(p_and())
        return xs[0] if len(xs) == 1 else ("or", xs)

    def p_and():
        xs = [p_un()]
        while peek()[1] == "&&":
            take()
            xs.append(p_un())
        return xs[0] if len(xs) == 1 else ("and", xs)

    def p_un():
        if peek()[1] == "!":
            take()
            return ("not", p_un())
        a = p_prim()
        if peek()[1] in ("==", "!=", "<", ">", "<=", ">="):
            op = take()[1]
            return ("cmp", op, a, p_prim())
        return a

    def p_prim():
        k, v = peek()
        if v == "(":
            take()
            e = p_or()
            take(")")
            return e
        if k == "str":
            take()
            return ("str", v[1:-1].replace("\\'", "'"))
        if k == "num":
            take()
            return ("num", length_nm(v))
        if k == "id":
            take()
            obj, _, name = v.partition(".")
            if not name:
                obj, name = None, v
            if peek()[1] == "(":
                take()
                args = []
                while peek()[1] != ")":
                    args.append(p_or())
                    if peek()[1] == ",":
                        take()
                    elif peek()[1] != ")":
                        raise Unparsed("args")
                take(")")
                return ("call", obj, name, args)
            return ("prop", obj, name)
        raise Unparsed(repr(v))
    e = p_or()
    if i[0] != len(toks):
        raise Unparsed("trailing %r" % (toks[i[0]:],))
    return e


def and3(xs):
    xs = list(xs)
    if any(x is False for x in xs):
        return False
    return None if any(x is None for x in xs) else True


def or3(xs):
    xs = list(xs)
    if any(x is True for x in xs):
        return True
    return None if any(x is None for x in xs) else False


class ClassVal(object):
    """A net's KiCad net class(es): S0's class name without its own suffixes (':1', '~dp'), split at ','."""
    def __init__(self, s0):
        base = re.sub(r"(?::\d+|~dp)+$", "", str(s0 or "Default"))
        self.parts = [p for p in base.split(",") if p] or ["Default"]
        self.name = ",".join(self.parts)


def _wild(pat, s):
    return fnmatch.fnmatchcase(str(s), str(pat))


def class_eq(cv, pat):
    """A.NetClass == pat: the single class (or the whole composite name) -> True; one part of a composite -> unclear;
    else False."""
    if _wild(pat, cv.name):
        return True
    if len(cv.parts) > 1 and any(_wild(pat, p) for p in cv.parts):
        return None
    return False


def _in_ring(pt, ring):
    x, y = pt
    n = len(ring)
    c = False
    for k in range(n):
        x1, y1 = ring[k]
        x2, y2 = ring[(k + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / float(y2 - y1) + x1:
            c = not c
    return c


def in_polys(pt, polys):
    """pt inside any of polys: a polygon is a ring [(x, y), ...] or {"outline": ring, "holes": [ring, ...]} (inside
    the outline and in none of its holes)."""
    for poly in polys:
        if isinstance(poly, dict):
            if _in_ring(pt, poly.get("outline") or []) and not any(_in_ring(pt, h) for h in poly.get("holes") or []):
                return True
        elif _in_ring(pt, poly):
            return True
    return False


ZONE_UUID = re.compile(r"^(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9a-fA-F]{8})$")


def _cu_pattern(name):
    return str(name).endswith(".Cu") or str(name) == "*"


class Item(object):
    """One side of a rule check: the via (kind 'via') or a ball pad (kind 'pad'), or None (no B side)."""
    def __init__(self, kind, net="", s0class="Default", diff=None, ball_layer="F.Cu"):
        self.kind, self.net, self.cls, self.diff, self.ball_layer = kind, net, ClassVal(s0class), diff, ball_layer

    def prop(self, name):
        n = name.lower()
        if n == "type":
            return "Via" if self.kind == "via" else "Pad"
        if n == "netname":
            return self.net
        if n == "netclass":
            return self.cls
        if n == "pad_type":
            return "SMD" if self.kind == "pad" else NOTHING
        if n == "via_type":
            return "Through" if self.kind == "via" else NOTHING
        if n == "layer":
            return self.ball_layer if self.kind == "pad" else None
        return None

    def call(self, name, args, ctx):
        n = name.lower()
        a0 = args[0] if args else None
        if n in ("intersectsarea", "insidearea", "enclosedbyarea"):
            if a0 is None:
                return None
            names = [k for k in ctx["areas"] if _wild(a0, k)]
            if any(in_polys(ctx["at"], ctx["areas"][k]) for k in names):
                return True
            if any(_wild(a0, k) for k in ctx.get("zone_names") or ()):
                return None   # a copper zone or a footprint's zone of that name: never read (A3), its reach is unclear
            if ZONE_UUID.match(str(a0)):
                return None   # KiCad also takes a zone's UUID (board or footprint zones): not read, unclear
            if not names:   # no such area on the board (the glue read every one the conditions name): KiCad: false
                return False if ctx.get("areas_complete") else None
            return False
        if n in ("intersectscourtyard", "insidecourtyard", "intersectsfrontcourtyard", "insidefrontcourtyard",
                 "intersectsbackcourtyard", "insidebackcourtyard"):
            side = "F" if "front" in n else ("B" if "back" in n else None)
            refs = [k for k in ctx["courtyards"] if a0 is not None and _wild(a0, k)]
            if not refs:    # no such footprint on the board: KiCad: false
                return False if (ctx.get("areas_complete") and a0 is not None) else None
            polys = []
            for k in refs:
                cy = ctx["courtyards"][k]
                polys += [p for s, ps in cy.items() if side is None or s == side for p in ps]
            if not polys:
                return None
            return in_polys(ctx["at"], polys)
        if n == "hasnetclass":
            return any(_wild(a0, p) for p in self.cls.parts) if a0 is not None else None
        if n == "indiffpair":
            if self.diff is False:
                return False
            return self.diff if a0 == "*" else None
        if n == "existsonlayer":
            # A5: a layer the board does not have never matches. A through via is on every copper layer of the board;
            # a ball pad on its ball layer (its other layers, mask / paste, are not copper: unclear)
            if a0 is None:
                return None
            cu = ctx.get("cu_layers")
            if not _cu_pattern(a0):
                return None
            if self.kind == "via":
                if cu is None:   # the board's layers unknown: only the outer layers are certain
                    return True if any(_wild(a0, L) for L in ("F.Cu", "B.Cu")) else None
                return any(_wild(a0, L) for L in cu)
            return _wild(a0, self.ball_layer)
        if n == "isplated":
            return True if self.kind == "via" else None
        if n in ("ismicrovia", "isblindburiedvia", "isblindvia", "isburiedvia"):
            return False
        return None


def _eval(e, A, B, ctx):
    k = e[0]
    if k == "or":
        return or3(_eval(x, A, B, ctx) for x in e[1])
    if k == "and":
        return and3(_eval(x, A, B, ctx) for x in e[1])
    if k == "not":
        v = _eval(e[1], A, B, ctx)
        return None if v is None or v is NOTHING else (not v if isinstance(v, bool) else None)
    if k == "str":
        return e[1]
    if k == "num":
        return e[1]
    obj = {"A": A, "B": B}.get(e[1]) if e[1] in ("A", "B") else None
    if k == "prop":
        return obj.prop(e[2]) if obj is not None else None
    if k == "call":
        if obj is None:
            return None
        args = [_eval(x, A, B, ctx) for x in e[3]]
        if any(not isinstance(x, str) for x in args):
            return None
        return obj.call(e[2], args, ctx)
    if k == "cmp":
        op, l, r = e[1], _eval(e[2], A, B, ctx), _eval(e[3], A, B, ctx)
        if l is None or r is None:
            return None
        if l is NOTHING or r is NOTHING:
            return (op == "!=") if op in ("==", "!=") else False
        if isinstance(r, ClassVal):
            l, r = r, l
        if isinstance(l, ClassVal):
            if not isinstance(r, str) or op not in ("==", "!="):
                return None
            v = class_eq(l, r)
            return v if (op == "==" or v is None) else (not v)
        if op in ("==", "!="):
            if isinstance(l, str) and isinstance(r, str):
                v = _wild(r, l) or _wild(l, r)
            else:
                v = l == r
            return v if op == "==" else (not v)
        try:
            return {"<": l < r, ">": l > r, "<=": l <= r, ">=": l >= r}[op]
        except TypeError:
            return None
    return None


def layer_match(words, ball_layer, through, cu=None):
    """A rule's layer clause: for a through via's size rules (through) any copper layer of the board matches; for
    clearances the ball layer must be in it. A layer the board does not have never matches (A5; cu = the board's
    copper layers, None when unknown). -> True / False / None."""
    if not words:
        return True
    w = " ".join(words).strip().strip('"')
    if through:
        if w == "outer":
            return True
        if w == "inner":
            return True if cu is None else any(L not in ("F.Cu", "B.Cu") for L in cu)
        if w.endswith(".Cu") or "*" in w:
            return True if cu is None else any(_wild(w, L) for L in cu)
        return None
    if w == "outer":
        return ball_layer in ("F.Cu", "B.Cu")
    if w == "inner":
        return ball_layer not in ("F.Cu", "B.Cu")
    if w.endswith(".Cu") or "*" in w:
        return _wild(w, ball_layer)
    return None


class Rules(object):
    """The DRU rules with their parsed conditions; `match` gives a rule's three-valued reach for an item pair."""
    def __init__(self, rules):
        self.rules = rules
        lits = set()
        for r in rules:
            try:
                r["_cond"] = parse_cond(r["condition"]) if r.get("condition") else None
                r["_unparsed"] = False
            except Unparsed:
                r["_cond"], r["_unparsed"] = None, True
            lits.update(re.findall(r"'((?:[^'\\]|\\.)*)'", r.get("condition") or ""))
        self.literals = sorted(lits)   # every string a condition names: a net matching the same ones is alike

    def names(self):
        """The rule-area names and courtyard refs the conditions name (for the KiCad glue)."""
        areas, cys = set(), set()
        for r in self.rules:
            for m in re.finditer(r"\.(\w+)\(\s*'([^']*)'", r.get("condition") or ""):
                f = m.group(1).lower()
                if f.endswith("area"):
                    areas.add(m.group(2))
                elif "courtyard" in f:
                    cys.add(m.group(2))
        return sorted(areas), sorted(cys)

    def match(self, r, X, Y, ctx, through=False):
        lm = layer_match(r.get("layer"), ctx["ball_layer"], through, ctx.get("cu_layers"))
        if lm is False:
            return False
        if r["_unparsed"]:
            return and3([lm, None])
        if r["_cond"] is None:
            return lm
        if Y is None:   # a single-item constraint (via size): the via is A
            v = _eval(r["_cond"], X, None, ctx)
        else:           # a pair constraint: either item may be A
            v = or3([_eval(r["_cond"], X, Y, ctx), _eval(r["_cond"], Y, X, ctx)])
        v = v if isinstance(v, bool) or v is None else None
        return and3([lm, v])

    def options(self, base, ctype, X, Y, ctx, through=False):
        """The values a constraint can take for the item pair. In priority order (file order, the last applying
        rule wins) the last plainly matching rule sets it (else `base`, the board's own value); a rule of unclear
        reach after it may be the one that applies. -> (forced value, its source "DRU <rule>" or None, [(value,
        "DRU <rule> (reach unclear, assumed)") for each unclear rule after the last matching one])."""
        cur, src, unclear = base, None, []
        for r in self.rules:
            c = r["constraints"].get(ctype)
            if not c:
                continue
            v = 0 if r.get("severity") == "ignore" else c.get("min")
            if v is None:
                continue
            m = self.match(r, X, Y, ctx, through)
            if m is False:
                continue
            if m is True:
                cur, src, unclear = v, "DRU %s" % r["name"], []
            else:
                unclear.append((v, "DRU %s (reach unclear, assumed)" % r["name"]))
        return cur, src, unclear

    def resolve(self, base, ctype, X, Y, ctx, through=False, gate=None):
        """Section 2, "when a rule's reach is unclear", A5: an unclear rule is used only when it makes the via fit
        more easily after the gate (gate(value): the value the test then uses, e.g. designer_unset's floor for a
        clearance; smaller fits more easily). -> (value, [used])."""
        g = gate or (lambda v: v)
        cur, src, unclear = self.options(base, ctype, X, Y, ctx, through)
        for v, s in unclear:
            if cur is None or g(v) < g(cur):
                cur, src = v, s
        return cur, ([src] if src else [])

    def via_rules_excluded(self, X, ctx):
        """True when every DRU rule with a via_diameter / hole_size constraint is plainly excluded for via X."""
        rs = [r for r in self.rules if "via_diameter" in r["constraints"] or "hole_size" in r["constraints"]]
        return all(self.match(r, X, None, ctx, through=True) is False for r in rs)


# ---------------------------------------------------------------------------------------------- project
SETUP_KEYS = {"drill": "min_through_hole_diameter", "dia": "min_via_diameter", "annular": "min_via_annular_width",
              "hole_clearance": "min_hole_clearance", "min_clearance": "min_clearance"}


def read_setup(stem, fallback=None):
    """The board setup minimums (nm) from <stem>.kicad_pro's board.design_settings.rules; a key the file lacks (or
    no file) from `fallback` (the loaded board's design settings, same keys). -> {key: nm or None, "source": {key:
    where}, "classes": {net class: {"clearance": nm or None, "priority": int or None}} from the file's
    net_settings.classes ({} without a file)}."""
    rules, src = {}, {}
    pro = (stem + ".kicad_pro") if stem else None
    classes = {}
    if pro and os.path.exists(pro):
        with open(pro, "rb") as f:
            d = json.loads(f.read().decode("utf-8-sig"))
        rules = ((d.get("board") or {}).get("design_settings") or {}).get("rules") or {}
        for c in ((d.get("net_settings") or {}).get("classes") or []):
            v = c.get("clearance")
            if c.get("name") is not None:
                classes[str(c["name"])] = {"clearance": int(round(v * 1e6)) if isinstance(v, (int, float)) else None,
                                           "priority": c.get("priority") if isinstance(c.get("priority"), int) else None}
    out = {"classes": classes}
    for k, key in SETUP_KEYS.items():
        v = rules.get(key)
        if isinstance(v, (int, float)):
            out[k], src[k] = int(round(v * 1e6)), "%s %s" % (os.path.basename(pro), key)
        elif fallback and fallback.get(k) is not None:
            out[k], src[k] = int(fallback[k]), "board design settings (KiCad)"
        else:
            out[k], src[k] = None, "none"
    out["source"] = src
    return out


def read_dru(stem):
    p = (stem + ".kicad_dru") if stem else None
    if p and os.path.exists(p):
        with open(p, encoding="utf-8", errors="replace") as f:
            return parse_dru(f.read()), p
    return [], None


# ---------------------------------------------------------------------------------------------- geometry
def ball_layer_of(pads):
    cnt = {}
    for p in pads:
        for L in p.layers:
            if L in ("F.Cu", "B.Cu"):
                cnt[L] = cnt.get(L, 0) + 1
    return max(sorted(cnt), key=lambda L: cnt[L]) if cnt else None


def package_pads(kb, ref, box=None):
    """The SMD pads of footprint `ref` on its ball layer (inside the region box when one is given) -> (pads, layer)."""
    pads = [p for fp in kb.fps if fp["ref"] == ref for p in fp["pads"] if str(p.kind) == "smd"]
    if box:
        xs, ys = [q[0] for q in box], [q[1] for q in box]
        inb = [p for p in pads if min(xs) <= p.sx() <= max(xs) and min(ys) <= p.sy() <= max(ys)]
        pads = inb or pads
    L = ball_layer_of(pads)
    return [p for p in pads if L in p.layers], L


def frames(pitch, ball_box, pads):
    """The package's grid frames to try -> [(origin (x, y), u, v, pu, pv)]; u and v are board unit vectors.
    pitch_nm is in the footprint frame (ingest.pin_arrays: E's find_arrays on footprint-frame pad positions), and
    the ball box is that frame's box, the on-grid ball centres +- half a pitch:
    - for a footprint at an angle that is not a multiple of 90 degrees, its corners (u0, v0), (u1, v0), (u1, v1),
      (u0, v1) rotated onto the board: one frame, u along corner 0 -> 1, v along corner 0 -> 3;
    - for a footprint at a multiple of 90 degrees, the board-axis box rounded outward, which does not say which board
      axis carries px: both are tried (grid keeps the one that snaps more balls, px on x on a tie).
    Without a ball box (the fixtures' plain grids): board axes from the lowest pad centres."""
    px, py = int(pitch[0]), int(pitch[1])
    if not ball_box:
        return [((min(p.sx() for p in pads), min(p.sy() for p in pads)), (1.0, 0.0), (0.0, 1.0), px, py)]
    xs, ys = [q[0] for q in ball_box], [q[1] for q in ball_box]
    if len(ball_box) != 4 or (len(set(xs)) <= 2 and len(set(ys)) <= 2):
        X0, Y0 = min(xs), min(ys)
        out = [((X0 + px / 2.0, Y0 + py / 2.0), (1.0, 0.0), (0.0, 1.0), px, py)]
        if px != py:
            out.append(((X0 + py / 2.0, Y0 + px / 2.0), (0.0, 1.0), (1.0, 0.0), px, py))
        return out
    (x0, y0), (x1, y1), (x3, y3) = ball_box[0], ball_box[1], ball_box[3]
    lu, lv = math.hypot(x1 - x0, y1 - y0), math.hypot(x3 - x0, y3 - y0)
    u, v = ((x1 - x0) / lu, (y1 - y0) / lu), ((x3 - x0) / lv, (y3 - y0) / lv)
    return [((x0 + u[0] * px / 2.0 + v[0] * py / 2.0, y0 + u[1] * px / 2.0 + v[1] * py / 2.0), u, v, px, py)]


RES_BIN = 2000   # nm: the bin of the lattice-offset vote (modal_offset)


def modal_offset(vals, p):
    """The lattice offset along one axis that most ball centres share: vals = the centres' projections (nm) on the
    axis, p = the pitch -> offset in [0, p). A 2 um vote, circular, each bin counted with its two neighbours; a tie
    keeps the offset nearest 0 (the frame's own origin). Needed where S0's ball box is not on the main lattice, e.g.
    a package with an outer ring 0.45 mm off its 0.65 mm grid (H17 U1)."""
    M = max(1, int(round(p / float(RES_BIN))))
    cnt = {}
    for x in vals:
        k = int(round((x % p) / RES_BIN)) % M
        cnt[k] = cnt.get(k, 0) + 1
    if not cnt:
        return 0.0
    best = max(sorted(cnt), key=lambda k: (cnt.get((k - 1) % M, 0) + cnt[k] + cnt.get((k + 1) % M, 0),
                                           -min(k, M - k)))
    c0 = best * RES_BIN
    near = [((x - c0 + p / 2.0) % p) - p / 2.0 for x in vals]
    near = [d for d in near if abs(d) <= 1.5 * RES_BIN]
    return (c0 + (sum(near) / len(near) if near else 0.0)) % p


def grid(pads, pitch, ball_box=None):
    """Section 2's ball grid: the ball centres snapped to the package's pitch in its own frame (frames), on the
    lattice offset most centres share (modal_offset) -> ({(i, j): pad}, off-grid pads, the frame used). A pad more
    than a quarter pitch from every grid point is off grid. Of several frames, the one that snaps the most balls."""
    best = None
    ps = sorted(pads, key=lambda q: (q.sy(), q.sx(), str(q.num)))
    for fr in frames(pitch, ball_box, pads):
        (ox, oy), (ux, uy), (vx, vy), pu, pv = fr
        pr = [((p.sx() - ox) * ux + (p.sy() - oy) * uy, (p.sx() - ox) * vx + (p.sy() - oy) * vy) for p in ps]
        su, sv = modal_offset([a for a, _ in pr], pu), modal_offset([b for _, b in pr], pv)
        g, off = {}, []
        for p, (a, b) in zip(ps, pr):
            fu, fv = (a - su) / pu, (b - sv) / pv
            i, j = int(round(fu)), int(round(fv))
            if abs(fu - i) <= OFF_GRID and abs(fv - j) <= OFF_GRID and (i, j) not in g:
                g[(i, j)] = p
            else:
                off.append(p)
        if best is None or len(g) > len(best[0]):
            best = (g, off, fr)
    return best


def pad_radius(p):
    r = math.hypot(p.w, p.h) / 2.0 + math.hypot(p.ox, p.oy)
    for kind, geo, wd in p.prims:
        pts = geo if kind == "poly" else ([(geo[0], geo[1]), (geo[2], geo[3])] if kind == "line" else
                                          [(geo[0] + geo[2], geo[1]), (geo[0] - geo[2], geo[1])])
        for q in pts:
            r = max(r, math.hypot(q[0], q[1]) + wd / 2.0 + (geo[2] if kind == "circle" else 0))
    return r


def site_table(pads, pitch, ball_box=None):
    """Every cell's site and its distance to the nearest pad copper -> (cells [(i, j, (x, y), dist nm, pad)], grid
    size, frame). Pads more than two pitches from a site cannot be nearer than its four balls, except a pad larger
    than a pitch, which is checked at every site."""
    g, off, fr = grid(pads, pitch, ball_box)
    px, py = int(pitch[0]), int(pitch[1])
    big = [p for p in pads if pad_radius(p) > max(px, py) / 2.0]
    always = off + [p for p in big if p not in off]
    cells = []
    for (i, j) in sorted(g):
        four = [g.get((i, j)), g.get((i + 1, j)), g.get((i, j + 1)), g.get((i + 1, j + 1))]
        if any(q is None for q in four):
            continue
        sx = sum(q.sx() for q in four) / 4.0
        sy = sum(q.sy() for q in four) / 4.0
        near = [g[(a, b)] for a in range(i - 1, i + 3) for b in range(j - 1, j + 3) if (a, b) in g] + always
        best, bp = None, None
        for q in near:
            d = q.dist(sx, sy)
            if best is None or d < best:
                best, bp = d, q
        cells.append((i, j, (sx, sy), best, bp))   # the exact distance (A7: no rounding before the test)
    return cells, len(g), fr


EPS_NM = 1e-6   # float noise of an exact distance (A7)


def floor_nm(x):
    """A7: a margin in exact integer nm, rounded down (never half to even): >= 0 exactly when the margin is."""
    return int(math.floor(x + EPS_NM))


def _fmt_mm(nm):
    return ("%.3f" % (nm / 1e6)).rstrip("0").rstrip(".") if nm % 10000 else "%.2f" % (nm / 1e6)


def _fmt_um(nm):
    return ("%.1f" % (nm / 1e3)).rstrip("0").rstrip(".")


def pad_desc(p):
    if p is None:
        return None
    shape = p.shape
    if shape == "circle" or (shape in ("oval", "roundrect") and p.w == p.h and (shape == "oval" or p.rratio >= 0.5)):
        txt = "%s mm round" % _fmt_mm(p.w)
    elif p.w == p.h:
        txt = "%s mm %s" % (_fmt_mm(p.w), shape)
    else:
        txt = "%sx%s mm %s" % (_fmt_mm(p.w), _fmt_mm(p.h), shape)
    return {"num": str(p.num), "shape": shape, "size_nm": [int(p.w), int(p.h)], "angle": p.a, "text": txt}


# ---------------------------------------------------------------------------------------------- one array
def array_record(ref, pads, ball_layer, pitch, ball_box, candidates, c, h, c_from, h_from):
    """Section 3 at every cell of one array -> its section 4 record. candidates: [{"dia", "drill", "source"}]."""
    cells, n_balls, fr = site_table(pads, pitch, ball_box)
    rec = {"ref": ref, "pitch_nm": [int(pitch[0]), int(pitch[1])], "ball_layer": ball_layer, "pads": len(pads),
           "balls": n_balls, "cells": len(cells),
           "grid_u_deg": round(math.degrees(math.atan2(fr[1][1], fr[1][0])), 3) if fr else None,
           "clearance_nm": c, "clearance_from": c_from,
           "hole_clearance_nm": h, "hole_clearance_from": h_from, "candidates": []}
    pt = "%s mm pitch" % _fmt_mm(pitch[0]) if pitch[0] == pitch[1] else "%s x %s mm pitch" % (
        _fmt_mm(pitch[0]), _fmt_mm(pitch[1]))
    if not cells:
        rec.update({"nofit": False, "margin_nm": None, "binding": None, "via": None, "pad": None, "site": None,
                    "reason": "%s: no cell (no four balls (i, j), (i+1, j), (i, j+1), (i+1, j+1) all present): never "
                              "on the list" % pt})
        return rec
    bi, bj, site, dist, bpad = max(cells, key=lambda t: (t[3], -t[1], -t[0]))
    rec["site"] = {"cell": [bi, bj], "at": [int(round(site[0])), int(round(site[1]))], "dist_nm": floor_nm(dist)}
    rec["pad"] = pad_desc(bpad)
    best = None
    for cd in candidates:
        if cd.get("dia") is None:
            continue
        D, d = int(cd["dia"]), int(cd["drill"])
        # A7: the exact margins (dist is the exact distance), reported rounded down to an integer nm
        mc, mh = dist - D / 2.0 - c, dist - d / 2.0 - h
        m = min(mc, mh)
        side = "copper" if mc <= mh else "hole"
        e = {"dia_nm": D, "drill_nm": d, "source": cd["source"], "copper_margin_nm": floor_nm(mc),
             "hole_margin_nm": floor_nm(mh), "margin_nm": floor_nm(m), "binding": side, "fits": floor_nm(m) >= 0}
        rec["candidates"].append(e)
        if best is None or m > best[0]:
            best = (m, e)
    dropped = [cd for cd in candidates if cd.get("dia") is None]
    ptxt = "%s pads" % rec["pad"]["text"] if rec["pad"] else "pads"
    if best is None:
        rec.update({"nofit": True, "margin_nm": None, "binding": None,
                    "via": {"dia_nm": None, "drill_nm": None,
                            "source": "HDI-only dropped" if dropped else "no candidate"},
                    "reason": "%s, %s: no floor-via candidate (%s)" % (
                        pt, ptxt, "the minimum padstack is HDI-only, dropped; no class padstack" if dropped
                        else "no class padstack, no minimum padstack")})
        return rec
    m, e = best
    rec["via"] = {"dia_nm": e["dia_nm"], "drill_nm": e["drill_nm"], "source": e["source"]}
    rec["margin_nm"] = e["margin_nm"]
    rec["binding"] = e["binding"]
    rec["nofit"] = e["margin_nm"] < 0
    side_c = "c %s um" % _fmt_um(c) if e["binding"] == "copper" else "h %s um" % _fmt_um(h)
    vtxt = "%s/%s" % (_fmt_um(e["dia_nm"]), _fmt_um(e["drill_nm"]))
    if rec["nofit"]:
        rec["reason"] = "%s, %s: the best via %s misses by %s um %s (%s)" % (
            pt, ptxt, vtxt, _fmt_um(-e["margin_nm"]), e["binding"], side_c)
    else:
        rec["reason"] = "%s, %s: the via %s fits with %s um %s (%s)" % (
            pt, ptxt, vtxt, _fmt_um(e["margin_nm"]), e["binding"], side_c)
    if dropped:
        rec["reason"] += "; the minimum padstack is HDI-only, dropped"
    return rec


# ---------------------------------------------------------------------------------------------- the board
def board_table(kb, rep, setup, rules, areas=None, courtyards=None, implausible=None, areas_complete=False,
                zone_names=None):
    """Sections 1-4 on one board. kb = kpcb_lite.Board of the ORIGINAL board file (A2); rep = the judge report
    (fab_bga_regions, fab_via, fab_rule.net_class / class_clearance_nm / implausible_settings, impedance.pairs);
    setup = read_setup's dict; rules = parse_dru's list; areas {name: [ring or {"outline", "holes"}]} (rule areas);
    courtyards {ref: {"F"/"B": [rings]}}; areas_complete: every rule area and courtyard the conditions name was
    looked for on the board (one not found: the condition is false, as in KiCad); zone_names: the names of copper
    zones and of zones inside footprints the conditions name (never read, A3: such a condition is unclear, as is a
    zone UUID). -> {"refs" (the no-fit list), "list"
    (its records), "fit" (the fit table), "errors"}."""
    ing = _ing()
    R = rules if isinstance(rules, Rules) else Rules(rules or [])
    fr = rep.get("fab_rule") or {}
    net_class = fr.get("net_class") or {}
    class_clr = fr.get("class_clearance_nm") or {}
    impl = bool(fr.get("implausible_settings")) if implausible is None else bool(implausible)
    fab_via = rep.get("fab_via") or {}
    diff_nets = {n for p in ((rep.get("impedance") or {}).get("pairs") or []) for n in p}
    out = {"refs": [], "list": [], "fit": [], "errors": [], "spec": SPEC, "ruling": RULING,
           "dru_rules": len(R.rules), "dru_unparsed": [r["name"] for r in R.rules if r["_unparsed"]],
           "setup": setup}
    if "fab_bga_regions" not in rep:
        out["errors"].append("judge report has no fab_bga_regions%s" % (
            " (%s)" % rep.get("fab_bga_regions_error") if rep.get("fab_bga_regions_error") else ""))
        return out

    pro_cls = (setup or {}).get("classes") or {}
    bmin = int((setup or {}).get("min_clearance") or 0)

    def cls_of(net):
        # kpcb_lite keeps a quoted name's escapes ("PA0\\WKUP1" in the file); the judge report has KiCad's name
        if not net:
            return "Default"
        if net in net_class:
            return net_class[net]
        return net_class.get(net.replace('\\"', '"').replace("\\\\", "\\"), "Default")

    def clr_of(s0):
        """Section 2's net-class clearance of S0 class s0 -> (nm, the class that gives it). A1: as the judge's
        clearance DRC resolves it, from the board's own project file (own.kicad_pro on the seven boards that have
        none): its class (a composite 'X,Default': its highest-priority part that sets a clearance; a class the
        project does not define: the project's Default), floored at the board's minimum clearance. Without classes
        in the project: S0's class_clearance_nm (KiCad's resolution at ingest). The two differ on H11 only (a KiCad 5
        board whose 0.1 mm net classes live in the board file; its project file's Default is 0.2 mm)."""
        v = class_clr.get(s0)
        if v is None:
            v = class_clr.get("Default")
        v = int(v) if v is not None else 0
        if not pro_cls:
            return v, s0
        parts = [p for p in ClassVal(s0).parts if p != "Default" and p in pro_cls
                 and pro_cls[p]["clearance"] is not None]
        if parts:
            name = min(parts, key=lambda p: (pro_cls[p]["priority"] is None, pro_cls[p]["priority"] or 0,
                                             parts.index(p)))
        elif (pro_cls.get("Default") or {}).get("clearance") is not None:
            name = "Default"
        else:
            return v, s0
        return max(int(pro_cls[name]["clearance"]), bmin), name

    def c_gate(v):   # A5: the clearance the test then uses (designer_unset's floor)
        return ing.FAB_FLOOR_BGA_NM if ing.designer_unset(v, impl) else v
    h0 = int((setup or {}).get("hole_clearance") or 0)
    cu_layers = getattr(kb, "cu", None) or None

    for reg in rep.get("fab_bga_regions") or []:
        ref = str(reg["ref"])
        try:
            pads, L = package_pads(kb, ref, reg.get("box"))
            if not pads:
                raise ValueError("no SMD pads of %s in the board file" % ref)
            bb = reg.get("ball_box") or reg.get("box")
            ctx = {"areas": areas or {}, "courtyards": courtyards or {}, "ball_layer": L,
                   "cu_layers": cu_layers, "areas_complete": bool(areas_complete), "zone_names": list(zone_names or []),
                   "at": ((min(q[0] for q in bb) + max(q[0] for q in bb)) / 2.0,
                          (min(q[1] for q in bb) + max(q[1] for q in bb)) / 2.0)}
            nets = sorted({p.netname for p in pads if p.netname})
            nonet = sum(1 for p in pads if not p.netname)
            # A3: no net-kind split, zones never read. The via carries any ball net (Default, no net, when no ball has
            # one); the pad of the pair is any other ball, no-net balls included; two no-net balls are distinct nets.
            via_nets = nets or [""]

            def prof(n):   # nets with one profile meet every rule alike: class, diff pair, the names rules test
                return (cls_of(n), (n in diff_nets) if n else False, tuple(_wild(x, n) for x in R.literals))
            via_g, pad_g = {}, {}
            for n in via_nets:
                via_g.setdefault(prof(n), []).append(n)
            for p in pads:
                n = p.netname or ""
                g = pad_g.setdefault((prof(n), pad_override(p)), [])
                if n not in g:
                    g.append(n)
            c_best, h_best = None, None
            for vk, vn in sorted(via_g.items(), key=lambda kv: str(kv[0])):
                for pk, pn in sorted(pad_g.items(), key=lambda kv: str(kv[0])):
                    pair = next(((x, y) for x in vn for y in sorted(pn) if x != y or (x == y == "" and nonet >= 2)),
                                None)
                    if pair is None:
                        continue   # the same single net: no clearance between them
                    n1, n2 = pair
                    ov = pk[1]
                    V = Item("via", n1, cls_of(n1), (n1 in diff_nets) if n1 else False, L)
                    P = Item("pad", n2, cls_of(n2), (n2 in diff_nets) if n2 else False, L)
                    if ov is not None:
                        # A4: the pad's local clearance override is its clearance; KiCad: it takes precedence over
                        # everything except the board minimum clearance (the via has none)
                        cv = max(int(ov), bmin)
                        cfrom = "local clearance override %s mm (pad of %s)" % (_fmt_mm(ov), n2 or "no net")
                    else:
                        (b1, k1), (b2, k2) = clr_of(cls_of(n1)), clr_of(cls_of(n2))
                        cv, cu = R.resolve(max(b1, b2), "clearance", V, P, ctx, gate=c_gate)
                        cfrom = cu[-1] if cu else "net class (%s / %s)" % (k1, k2)
                    if ing.designer_unset(cv, impl):
                        cfrom = "%s unmakeable %d: floor %d" % (cfrom, cv, ing.FAB_FLOOR_BGA_NM)
                        cv = ing.FAB_FLOOR_BGA_NM
                    hv, hu = R.resolve(h0, "hole_clearance", V, P, ctx)
                    hfrom = hu[-1] if hu else "board setup"
                    if c_best is None or cv < c_best[0]:
                        c_best = (int(cv), cfrom)
                    if h_best is None or (hv or 0) < h_best[0]:
                        h_best = (int(hv or 0), hfrom)
            if c_best is None:   # a package with one net only
                c_best = (ing.FAB_FLOOR_BGA_NM, "one net only: floor")
                h_best = (h0, "board setup")
            mins, seen_m, ccands, seen_c = [], set(), [], set()   # the minimum padstacks first: a tie keeps the first
            for n in sorted(vn[0] for vn in via_g.values()):
                s0 = cls_of(n)
                V = Item("via", n, s0, (n in diff_nets) if n else False, L)
                fv = fab_via.get(s0) or {}
                ps = []
                if fv.get("rule"):
                    ps.append(tuple(fv["rule"]))
                if not R.via_rules_excluded(V, ctx):
                    ps += [tuple(x) for x in fv.get("rule_padstacks") or [] if tuple(x) not in ps]
                for dia, drl in ps:
                    k = (int(dia), int(drl), "class padstack %s" % s0)
                    if k not in seen_c:
                        seen_c.add(k)
                        ccands.append({"dia": int(dia), "drill": int(drl), "source": k[2]})
                # the board-minimum padstack (A3: always a candidate). A5: every value each minimum can take (the
                # forced one, and each rule of unclear reach after it), each combination through the fab gate; a
                # combination the gate keeps is a candidate (the test keeps the one that fits most easily), so an
                # unclear rule counts only by what the gate makes of it
                opts = []
                for key, ctype in (("drill", "hole_size"), ("dia", "via_diameter"), ("annular", "annular_width")):
                    cur, src, unclear = R.options(setup.get(key), ctype, V, None, ctx, through=True)
                    vals = [(cur, [src] if src else [])]
                    for v, s in unclear:   # every distinct value, none dropped (review 新乙-3)
                        if all(v != x for x, _ in vals):
                            vals.append((v, [s]))
                    opts.append(vals)
                any_kept, dropped = False, []
                for (hmin, hu), (dmin, du), (amin, au) in itertools.product(*opts):
                    dia, drl, ver = min_padstack(hmin, dmin, amin)
                    used = sorted(set(hu + du + au))
                    src = ("DRU %s" % ", ".join(u[4:] for u in used)) if used else "board minimum"
                    e = {"dia": dia, "drill": drl, "source": src if dia is not None else "HDI-only dropped",
                         "inputs": {"drill": hmin, "dia": dmin, "annular": amin}, "gate": ver}
                    if dia is None:
                        e["dropped_source"] = src
                        dropped.append(e)
                        continue
                    any_kept = True
                    if (dia, drl) not in seen_m:
                        seen_m.add((dia, drl))
                        mins.append(e)
                if not any_kept and dropped and "dropped" not in seen_m:   # every combination HDI-only: one entry
                    seen_m.add("dropped")
                    mins.append(dropped[0])
            cands = mins + ccands
            rec = array_record(ref, pads, L, reg.get("pitch_nm") or [0, 0], reg.get("ball_box"), cands,
                               c_best[0], h_best[0], c_best[1], h_best[1])
            rec["ball_nets"] = len(nets)
            rec["no_net_balls"] = nonet
            rec["min_padstacks"] = mins
            rec["footprints"] = sum(1 for fp in kb.fps if fp["ref"] == ref)
            (out["list"] if rec["nofit"] else out["fit"]).append(rec)
        except Exception as ex:  # noqa: BLE001  (one array unreadable: the list is not computed)
            out["errors"].append("%s: %r" % (ref, ex))
    out["refs"] = sorted(r["ref"] for r in out["list"])
    # A6: a listed array is the footprint itself; a listed reference held by more than one footprint -> not computed
    for r in sorted(set(out["refs"])):
        k = sum(1 for fp in kb.fps if fp["ref"] == r)
        if k > 1:
            out["errors"].append("%s: listed reference held by %d footprints on the board (A6): not computed" % (r, k))
    return out


def pad_override(p):
    """A4: a pad's local clearance override as KiCad reads it: the pad's own (clearance x), else its footprint's; an
    override of 0 is none -> nm or None."""
    v = getattr(p, "clearance", None)
    if v is None:
        fp = getattr(p, "fp", None)
        v = fp.get("clearance") if isinstance(fp, dict) else None
    return int(v) if v is not None and v > 0 else None


def _pad_sig(p):
    return (str(p.num), str(p.kind), str(p.shape), int(round(p.sx())), int(round(p.sy())), int(p.w), int(p.h),
            round(float(p.a), 3), str(p.netname or ""), tuple(sorted(L for L in p.layers if str(L).endswith(".Cu"))),
            pad_override(p))


def pads_compare(kb_a, kb_b, refs):
    """A2 integrity: the pads of each array's footprint(s) in two board files (the original and the routed) ->
    {"arrays", "pads" (compared, in kb_a), "differ": [refs whose pads are not identical]}."""
    out = {"arrays": 0, "pads": 0, "differ": []}
    for ref in sorted(set(refs)):
        a = sorted(_pad_sig(p) for fp in kb_a.fps if fp["ref"] == ref for p in fp["pads"])
        b = sorted(_pad_sig(p) for fp in kb_b.fps if fp["ref"] == ref for p in fp["pads"])
        out["arrays"] += 1
        out["pads"] += len(a)
        if a != b:
            out["differ"].append(ref)
    return out


# ---------------------------------------------------------------------------------------------- section 5 inputs
def router_list(rr, label):
    """The router's side of section 5 from its S0 report -> {switch, mode, refs (POFV-labelled bga_packages),
    records}."""
    v = (rr or {}).get("via_in_pad") if rr is not None else None
    sw = bool(v and v.get("switch"))
    refs = sorted({str(p.get("ref")) for p in (v.get("bga_packages") or []) if p.get("label") == label}) if sw else []
    return {"switch": sw, "mode": (v or {}).get("mode"), "refs": refs, "records": (v or {}).get("nofit") if v else None}


def list_match(judge, router):
    """judge: board_table's dict (or None when not computed); router: router_list's dict -> {switch, mode, judge,
    router, equal, router_only, judge_only, exempt, why}. Only arrays on the judge's list are exempt, and only when
    the switch is on and the two lists are equal."""
    jr = None if (judge is None or judge.get("errors")) else list(judge["refs"])
    m = {"switch": router["switch"], "mode": router["mode"], "judge": jr, "router": router["refs"], "equal": None,
         "router_only": None, "judge_only": None, "exempt": [], "why": None}
    if not router["switch"]:
        return m
    if jr is None:
        m["why"] = "via-in-pad switch on and the judge's no-fit list not computed (%s)" % (
            "; ".join((judge or {}).get("errors") or ["no judge table"]))
        return m
    ro = sorted(set(router["refs"]) - set(jr))
    jo = sorted(set(jr) - set(router["refs"]))
    m.update({"equal": not ro and not jo, "router_only": ro, "judge_only": jo})
    if m["equal"]:
        m["exempt"] = jr
    else:
        m["why"] = "via-in-pad no-fit lists differ: router-only %s, judge-only %s" % (ro, jo)
    return m
