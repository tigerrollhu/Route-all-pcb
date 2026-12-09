"""Custom DRU rules -> CRULE / CTERM records (FORMAT.md Change 2026-11-14b, ARCH A8). Owner: B.

Pure python (KiCad python and venv). Used by py\\calib.py to build calibration boards; agent A's ingest may
call it too. Net-level predicates are returned as atoms for class refinement; geometric predicates become
region requests; item predicates become kind literals.

compile_dru(text) -> (rules, unsupported)
  rules: [{"rule": name, "type": t, "layer": raw layer clause or None, "min": nm|None, "opt": .., "max": ..,
           "dnf": [ {"A": [lit..], "B": [lit..]} .. ]}]   (file order; dnf [] would mean "never")
  lit = (kind, arg, neg) with kind in
        nc (NetClass == arg, wildcards, any member of a composite class), hnc (hasNetclass), nn (NetName),
        dp (inDiffPair(arg)), area (intersectsArea / insideArea), earea (enclosedByArea),
        cy (insideCourtyard / intersectsCourtyard), kind (track|via|pad|zone|smd|pth|npth)
  unsupported: [(rule name, constraint type, reason)]
"""
import re

CHECKER_TYPES = ("clearance", "hole_clearance", "edge_clearance", "hole_to_hole", "track_width",
                 "via_diameter", "hole_size", "annular_width")
NET_KINDS = ("nc", "hnc", "nn", "dp")
UNIT = {"mm": 1e6, "mil": 25400.0, "mils": 25400.0, "in": 25.4e6, "um": 1e3, "nm": 1.0}


class Unsupported(Exception):
    pass


# ----------------------------------------------------------------------------- s-expression reader

def _sexp_tokens(text):
    s = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c.isspace():
            i += 1
        elif c in "()":
            yield c
            i += 1
        elif c == '"':
            j, buf = i + 1, []
            while j < n and s[j] != '"':
                if s[j] == "\\" and j + 1 < n:
                    buf.append(s[j + 1])
                    j += 2
                else:
                    buf.append(s[j])
                    j += 1
            yield ("S", "".join(buf))
            i = j + 1
        else:
            j = i
            while j < n and not s[j].isspace() and s[j] not in '()"':
                j += 1
            yield s[i:j]
            i = j


def _sexp(text):
    st = [[]]
    for t in _sexp_tokens(text):
        if t == "(":
            st.append([])
        elif t == ")":
            if len(st) > 1:
                x = st.pop()
                st[-1].append(x)
        else:
            st[-1].append(t)
    while len(st) > 1:
        x = st.pop()
        st[-1].append(x)
    return st[0]


def _atom(x):
    return x[1] if isinstance(x, tuple) else x


def to_nm(v):
    m = re.match(r"^\s*(-?[\d.]+)\s*([a-z]*)", v or "")
    if not m:
        return None
    return int(round(float(m.group(1)) * UNIT.get(m.group(2) or "mm", 1e6)))


# ----------------------------------------------------------------------------- condition parser

_TOK = re.compile(r"\s*(?:(?P<op>==|!=|&&|\|\||<=|>=|[!()<>,])|'(?P<s1>[^']*)'|\"(?P<s2>[^\"]*)\"|(?P<num>-?\d+(?:\.\d+)?[a-z]*)|(?P<id>[A-Za-z_][A-Za-z0-9_.]*))")


def _ctokens(s):
    i, out = 0, []
    while i < len(s):
        if s[i].isspace():
            i += 1
            continue
        m = _TOK.match(s, i)
        if not m or m.end() == i:
            raise Unsupported("cannot tokenize at %r" % s[i:i + 20])
        if m.group("op"):
            out.append(("op", m.group("op")))
        elif m.group("s1") is not None or m.group("s2") is not None:
            out.append(("str", m.group("s1") if m.group("s1") is not None else m.group("s2")))
        elif m.group("num"):
            out.append(("num", m.group("num")))
        else:
            out.append(("id", m.group("id")))
        i = m.end()
    return out


class _P:
    def __init__(self, toks):
        self.t, self.i = toks, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self, v=None):
        k, x = self.peek()
        if v is not None and x != v:
            raise Unsupported("expected %r got %r" % (v, x))
        self.i += 1
        return k, x

    def expr(self):
        xs = [self.conj()]
        while self.peek() == ("op", "||"):
            self.take()
            xs.append(self.conj())
        return xs[0] if len(xs) == 1 else ("or", xs)

    def conj(self):
        xs = [self.neg()]
        while self.peek() == ("op", "&&"):
            self.take()
            xs.append(self.neg())
        return xs[0] if len(xs) == 1 else ("and", xs)

    def neg(self):
        if self.peek() == ("op", "!"):
            self.take()
            return ("not", self.neg())
        return self.cmp()

    def cmp(self):
        a = self.prim()
        k, x = self.peek()
        if k == "op" and x in ("==", "!=", "<", ">", "<=", ">="):
            self.take()
            b = self.prim()
            return ("cmp", x, a, b)
        return a

    def prim(self):
        k, x = self.peek()
        if (k, x) == ("op", "("):
            self.take()
            e = self.expr()
            self.take(")")
            return e
        if k == "str":
            self.take()
            return ("str", x)
        if k == "num":
            self.take()
            return ("num", x)
        if k == "id":
            self.take()
            if self.peek() == ("op", "("):
                self.take()
                args = []
                if self.peek() != ("op", ")"):
                    args.append(self.expr())
                    while self.peek() == ("op", ","):
                        self.take()
                        args.append(self.expr())
                self.take(")")
                return ("call", x, args)
            return ("id", x)
        raise Unsupported("unexpected token %r" % (x,))


_TYPE_KIND = {"track": "track", "arc": "track", "via": "via", "pad": "pad", "zone": "zone"}
_PADTYPE_KIND = {"smd": "smd", "through-hole": "pth", "npth, mechanical": "npth", "npth": "npth"}
_FUNC = {"insidecourtyard": "cy", "intersectscourtyard": "cy", "intersectsarea": "area", "insidearea": "area",
         "enclosedbyarea": "earea", "indiffpair": "dp", "hasnetclass": "hnc"}


def _side_prop(name):
    if "." not in name:
        raise Unsupported("bare identifier %s" % name)
    side, prop = name.split(".", 1)
    if side not in ("A", "B"):
        raise Unsupported("predicate on %s" % side)
    return side, prop


def _lit(node):
    """AST leaf -> (side, kind, arg)."""
    if node[0] == "cmp":
        op, a, b = node[1], node[2], node[3]
        if a[0] == "str" and b[0] == "id":
            a, b = b, a
        if op not in ("==", "!=") or a[0] != "id" or b[0] != "str":
            raise Unsupported("comparison %r" % (node,))
        side, prop = _side_prop(a[1])
        v = b[1]
        p = prop.lower()
        if p == "netclass":
            lit = (side, "nc", v)
        elif p == "netname":
            lit = (side, "nn", v)
        elif p == "type":
            k = _TYPE_KIND.get(v.lower())
            if not k:
                raise Unsupported("Type %s" % v)
            lit = (side, "kind", k)
        elif p == "pad_type":
            k = _PADTYPE_KIND.get(v.lower())
            if not k:
                raise Unsupported("Pad_Type %s" % v)
            lit = (side, "kind", k)
        else:
            raise Unsupported("property %s" % prop)
        return lit, op == "!="
    if node[0] == "call":
        side, fn = _side_prop(node[1])
        if fn.lower() == "fromto" and len(node[2]) == 2 and all(x[0] == "str" for x in node[2]):
            return (side, "ft", node[2][0][1] + "\x00" + node[2][1][1]), False  # compile_len_rules only
        k = _FUNC.get(fn.lower())
        if not k:
            raise Unsupported("function %s" % fn)
        if len(node[2]) != 1 or node[2][0][0] != "str":
            raise Unsupported("arguments of %s" % fn)
        return (side, k, node[2][0][1]), False
    raise Unsupported("leaf %r" % (node,))


def _dnf(node, neg=False):
    """-> list of conjunctions; conjunction = tuple of (side, kind, arg, neg)."""
    t = node[0]
    if t == "not":
        return _dnf(node[1], not neg)
    if t in ("or", "and"):
        parts = [_dnf(c, neg) for c in node[1]]
        is_or = (t == "or") != neg
        if is_or:
            out = []
            for p in parts:
                out.extend(p)
            return out
        out = [()]
        for p in parts:
            out = [a + b for a in out for b in p]
            if len(out) > 512:
                raise Unsupported("condition too large")
        return out
    (side, kind, arg), n0 = _lit(node)
    return [((side, kind, arg, n0 != neg),)]


def condition_dnf(cond):
    """KiCad rule condition -> list of terms {"A": [(kind, arg, neg)], "B": [...]}; [] = always false."""
    if cond is None or not cond.strip():
        return [{"A": [], "B": []}]
    p = _P(_ctokens(cond))
    ast = p.expr()
    if p.i != len(p.t):
        raise Unsupported("trailing tokens")
    terms = []
    seen = set()
    for conj in _dnf(ast):
        lits = set(conj)
        if any((s, k, a, not n) in lits for (s, k, a, n) in lits):
            continue  # x && !x
        key = tuple(sorted(lits))
        if key in seen:
            continue
        seen.add(key)
        terms.append({"A": sorted((k, a, n) for (s, k, a, n) in lits if s == "A"),
                      "B": sorted((k, a, n) for (s, k, a, n) in lits if s == "B")})
    return terms


def compile_dru(text):
    rules, unsupported = [], []
    for e in _sexp(text):
        if not isinstance(e, list) or not e or _atom(e[0]) != "rule":
            continue
        name = _atom(e[1]) if len(e) > 1 else "?"
        layer, cond, sev, cons = None, None, None, []
        for cl in e[2:]:
            if not isinstance(cl, list) or not cl:
                continue
            h = _atom(cl[0])
            if h == "condition":
                cond = _atom(cl[1]) if len(cl) > 1 else ""
            elif h == "layer":
                layer = _atom(cl[1]) if len(cl) > 1 else None
            elif h == "severity":
                sev = _atom(cl[1]) if len(cl) > 1 else None
            elif h == "constraint":
                c = {"type": _atom(cl[1]) if len(cl) > 1 else "?"}
                for v in cl[2:]:
                    if isinstance(v, list) and v and _atom(v[0]) in ("min", "opt", "max") and len(v) > 1:
                        c[_atom(v[0])] = to_nm(_atom(v[1]))
                cons.append(c)
        try:
            dnf = condition_dnf(cond)
            err = None
        except Unsupported as ex:
            dnf, err = None, str(ex)
        if not err and dnf and any(k == "ft" for t in dnf for s in ("A", "B") for (k, a, n) in t[s]):
            err = "fromTo (length/skew only, compile_len_rules)"
        for c in cons:
            if c["type"] not in CHECKER_TYPES:
                continue
            if err:
                unsupported.append((name, c["type"], err))
                continue
            if sev and sev not in ("error",):
                unsupported.append((name, c["type"], "rule severity %s" % sev))
                continue
            single = c["type"] in ("track_width", "via_diameter", "hole_size", "annular_width")
            if single and any(t["B"] for t in dnf):
                unsupported.append((name, c["type"], "B predicate in a single-item constraint"))
                continue
            rules.append({"rule": name, "type": c["type"], "layer": layer, "min": c.get("min"), "opt": c.get("opt"),
                          "max": c.get("max"), "dnf": dnf})
    return rules, unsupported


LEN_TYPES = ("length",)
NET_LEVEL = ("nc", "nn", "dp", "hnc")


def compile_len_rules(text):
    """Length-type rules in file order (k = rule index in the file, later wins):
    [{"k", "rule", "type", "layer", "min", "opt", "max", "terms": [(net literals [(kind, arg, neg)], (from, to) | None)]}],
    plus [(rule, type, reason)] for rules that cannot be written as LRULE (B literals, item-position literals other
    than one positive fromTo per term)."""
    out, unsupported = [], []
    k = -1
    for e in _sexp(text):
        if not isinstance(e, list) or not e or _atom(e[0]) != "rule":
            continue
        k += 1
        name = _atom(e[1]) if len(e) > 1 else "?"
        layer, cond, cons = None, None, []
        for cl in e[2:]:
            if not isinstance(cl, list) or not cl:
                continue
            h = _atom(cl[0])
            if h == "condition":
                cond = _atom(cl[1]) if len(cl) > 1 else ""
            elif h == "layer":
                layer = _atom(cl[1]) if len(cl) > 1 else None
            elif h == "constraint":
                c = {"type": _atom(cl[1]) if len(cl) > 1 else "?"}
                for v in cl[2:]:
                    if isinstance(v, list) and v and _atom(v[0]) in ("min", "opt", "max") and len(v) > 1:
                        c[_atom(v[0])] = to_nm(_atom(v[1]))
                cons.append(c)
        for c in cons:
            if c["type"] not in LEN_TYPES:
                continue
            try:
                dnf = condition_dnf(cond)
            except Unsupported as ex:
                unsupported.append((name, c["type"], str(ex)))
                continue
            terms, bad = [], None
            for t in dnf:
                if t["B"]:
                    bad = "B predicate"
                    break
                ft = [(a, n) for (kk, a, n) in t["A"] if kk == "ft"]
                other = [(kk, a, n) for (kk, a, n) in t["A"] if kk != "ft"]
                if len(ft) > 1 or any(n for (_, n) in ft) or any(kk not in NET_LEVEL for (kk, _, _) in other):
                    bad = "item literal %r" % (t["A"],)
                    break
                terms.append((other, tuple(ft[0][0].split("\x00")) if ft else None))
            if bad:
                unsupported.append((name, c["type"], bad))
                continue
            out.append({"k": k, "rule": name, "type": c["type"], "layer": layer, "min": c.get("min"), "opt": c.get("opt"),
                        "max": c.get("max"), "terms": terms})
    return out, unsupported


def layer_set(layer, names, nl):
    """Raw layer clause -> list of copper layer indices (None clause -> all). names: idx -> KiCad name."""
    if layer is None:
        return list(range(nl))
    s = layer.strip()
    if s == "outer":
        return [0, nl - 1]
    if s == "inner":
        return list(range(1, nl - 1))
    return [i for i in range(nl) if names[i] == s]


def eval_net_atom(kind, arg, netname, ncnames, dp_info):
    """Net-level literal for one net. ncnames: constituent net-class names; dp_info: (base, partner_exists)."""
    import fnmatch
    if kind == "nc":
        full = ",".join(ncnames)
        return fnmatch.fnmatchcase(full, arg) or any(fnmatch.fnmatchcase(n, arg) for n in ncnames)
    if kind == "hnc":
        return any(fnmatch.fnmatchcase(n, arg) for n in ncnames)
    if kind == "nn":
        return fnmatch.fnmatchcase(netname, arg)
    if kind == "dp":
        if not dp_info or not dp_info[1]:
            return False
        base = dp_info[0]
        return fnmatch.fnmatchcase(base, arg) or (base.endswith("_") and fnmatch.fnmatchcase(base[:-1], arg))
    raise ValueError(kind)


def match_dp_suffix(name):
    """KiCad DRC_ENGINE::MatchDpSuffix -> (sign, base, partner name) or None."""
    rv, count, comp = 0, 0, ""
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
    if rv == 0:
        return None
    base = name[: len(name) - count]
    return rv, base, base + comp + name[len(name) - count + 1:]
