"""Reader/writer for board.pcbr and *.routes (FORMAT.md v1), routes -> kexport apply JSON,
and the wire-length metrics shared by ingest (human copper) and bench (our copper).

Pure python (no pcbnew): runs under KiCad's python and the venv python alike.

Shapes are tuples (FORMAT.md §0):
  ("C", x, y, r)                 circle core + radius
  ("K", ax, ay, bx, by, r)       segment core + radius
  ("P", r, [(x, y), ...])        convex polygon core + radius
  ("G", r, [ring, ring, ...])    polygon with holes (ring 0 outer) + radius
A poly is a list of rings, a ring a list of (x, y). A layer set is "*" or an iterable of ints.

CLI (venv python):
  python pcbr_io.py apply-json <board.pcbr> <in.routes> <out.json>
  python pcbr_io.py wl <board.pcbr> <in.routes>          # prints wl / wl_trim / wl_center (mm)
  python pcbr_io.py roundtrip <board.pcbr>               # parse + rewrite, compare bytes
"""
import json
import math
import os
import sys

FORMAT_MAJOR = 1
ROUTES_MAJOR = 1
COORD_LIMIT = 1 << 30
TRIM_MARGIN_NM = 2000  # ARCH 4.5 pass 6: end cap w/2 + 2 um fully inside the pad


# ----------------------------------------------------------------------------------------------
# strings, hash

def enc(s):
    """FORMAT.md §0 percent-encoding."""
    if s is None or s == "":
        return "%"
    out = []
    for c in str(s).encode("utf-8"):
        if 0x21 <= c <= 0x7E and c != 0x25:
            out.append(chr(c))
        else:
            out.append("%%%02X" % c)
    return "".join(out)


def dec(tok):
    if tok == "%":
        return ""
    b = bytearray()
    i = 0
    n = len(tok)
    while i < n:
        c = tok[i]
        if c == "%" and i + 3 <= n and _ishex(tok[i + 1:i + 3]):
            b.append(int(tok[i + 1:i + 3], 16))
            i += 3
        else:
            b.extend(c.encode("utf-8"))
            i += 1
    return b.decode("utf-8", errors="replace")


def _ishex(s):
    return len(s) == 2 and all(ch in "0123456789abcdefABCDEF" for ch in s)


def fnv1a64_bytes(data):
    h = 0xcbf29ce484222325
    for c in data:
        h ^= c
        h = (h * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return "%016x" % h


def fnv1a64_file(path):
    with open(path, "rb") as f:
        return fnv1a64_bytes(f.read())


# ----------------------------------------------------------------------------------------------
# token formatting

def _i(v):
    v = int(v)
    return str(v)


def _c(v):
    v = int(v)
    if abs(v) > COORD_LIMIT:
        raise ValueError("coordinate beyond 2^30 nm: %d" % v)
    return str(v)


def fmt_layerset(ls, nl):
    if ls == "*":
        return "*"
    s = sorted(set(int(x) for x in ls))
    if not s:
        return "-"  # FORMAT.md Change 2026-11-14 item 2: empty layer set (pad without copper)
    if s == list(range(nl)):
        return "*"
    for x in s:
        if x < 0 or x >= nl:
            raise ValueError("layer %d out of range" % x)
    return ",".join(str(x) for x in s)


def fmt_ring(ring):
    out = [str(len(ring))]
    for x, y in ring:
        out.append(_c(x))
        out.append(_c(y))
    return " ".join(out)


def fmt_poly(poly):
    return " ".join([str(len(poly))] + [fmt_ring(r) for r in poly])


def fmt_shape(s):
    k = s[0]
    if k == "C":
        return "C %s %s %s" % (_c(s[1]), _c(s[2]), _i(s[3]))
    if k == "K":
        return "K %s %s %s %s %s" % (_c(s[1]), _c(s[2]), _c(s[3]), _c(s[4]), _i(s[5]))
    if k == "P":
        pts = s[2]
        return "P %s %d %s" % (_i(s[1]), len(pts), " ".join("%s %s" % (_c(x), _c(y)) for x, y in pts))
    if k == "G":
        return "G %s %s" % (_i(s[1]), fmt_poly(s[2]))
    raise ValueError("bad shape %r" % (k,))


# ----------------------------------------------------------------------------------------------
# board.pcbr writer

def _fmt_list(v):
    """ordered comma list of ints, `-` when empty (LBOARD order, PROTECT is space separated)"""
    return ",".join(str(int(x)) for x in v) if v else "-"


def layer_role_lines(lr, nl):
    """FORMAT.md Change 2026-11-14i: LBOARD, LCLASS (one per copper layer), LSHARE, LBAN, PROTECT."""
    out = ["LBOARD %d %s" % (int(lr["G"]), _fmt_list(lr["order"]))]
    for c in lr["layers"]:
        adj = ",".join("%d:%d:%d" % (int(j), int(t), int(g)) for j, t, g in c["adj"]) or "-"
        out.append("LCLASS %d %s %s %s %d %d %d %d %s %s %s" % (
            int(c["layer"]), c["class"], c["step"], ",".join(c["keep"]) or "-", int(c["cov"]), int(c["gshare"]),
            int(c["nzones"]), int(c["nnets2"]), adj, ",".join(c["flags"]) or "-", c["marks"] or "-"))
    for layer, net, ppm, home in lr.get("shares", []):
        out.append("LSHARE %d %d %d %d" % (int(layer), int(net), int(ppm), int(home)))
    for bn in lr.get("bans", []):
        out.append("LBAN %d %s %s" % (int(bn["k"]), fmt_layerset(bn["layers"], nl), _fmt_list(bn["classes"])))
    pn = sorted(int(x) for x in lr.get("protected", []))
    out.append("PROTECT %d%s" % (len(pn), "".join(" %d" % x for x in pn)))
    return out


def _fmt_cls(c):
    return "*" if c == "*" else ",".join(str(int(x)) for x in c)


def _fmt_lits(l):
    return "*" if l == "*" else ",".join(l)


def write_board(path, m):
    """Write a board model (dict, see ingest.py) as FORMAT.md §1. Ids are list positions.

    Record order: header, RULE, LAYER, SPAN, REGION/RPOLY, CLASS, PROFILE, TRACKRULE, VIARULE,
    PAIRCLR, CRULE/CTERM, NET, DIFFPAIR, PAIRGEO, LRULE, LBOARD/LCLASS/LSHARE/LBAN/PROTECT (layer roles, only with
    m["layer_roles"]), FP, PAD (+ its FREEPAD, DIE, CU and MASK), GMASK, CU G, HOLE, OUTLINE, EDGE, KEEPOUT, ZONE,
    THERMAL, CU Z, END.
    Regions come before the rule rows because TRACKRULE/VIARULE reference region ids (ids before
    use, FORMAT.md §0)."""
    nl = len(m["layers"])
    L = []
    w = L.append
    w("PCBR %d" % FORMAT_MAJOR)
    w("BOARD %s" % enc(m["name"]))
    w("SOURCE %s" % enc(m.get("source", "")))
    for k, v in m["rules"]:
        w("RULE %s %s" % (k, _i(v)))
    for i, la in enumerate(m["layers"]):
        w("LAYER %d %d %s %s %s" % (i, la["kicad_id"], enc(la["name"]), la["type"], la["role"]))
    for i, sp in enumerate(m["spans"]):
        w("SPAN %d %d %d %s" % (i, sp["top"], sp["bot"], sp["kind"]))
    regions = m.get("regions") or [{"mode": "I", "layers": "*", "name": "board", "polys": []}]
    for i, rg in enumerate(regions):
        w("REGION %d %s %s %s" % (i, rg["mode"], fmt_layerset(rg["layers"], nl), enc(rg["name"])))
        if i > 0:
            for p in rg["polys"]:
                w("RPOLY %d %s" % (i, fmt_poly(p)))
    ncc = m.get("class_nc_clr")
    for i, c in enumerate(m["classes"]):
        if ncc:  # FORMAT.md Change 2026-11-14b item 9: net-class clearance appended
            w("CLASS %d %s %s" % (i, enc(c), _i(ncc[i])))
        else:
            w("CLASS %d %s" % (i, enc(c)))
    for i, p in enumerate(m["profiles"]):
        w("PROFILE %d %d %s %s" % (i, p["cls"], _i(p["width"]), _i(p["clr"])))
    for r in m["trackrules"]:
        extra = ""
        if "drc_wmin" in r:  # appended fields (FORMAT.md §0 rule b): KiCad's own DRC window
            extra = " %s %s" % (_i(r["drc_wmin"]), _i(r["drc_wmax"]))
        w("TRACKRULE %d %s %d %s %s %s %s %s %d %d%s" % (
            r["cls"], fmt_layerset(r["layers"], nl), r["rid"], _i(r["w_min"]), _i(r["w_max"]),
            _i(r["clr"]), _i(r["hclr"]), _i(r["eclr"]), r["pid_opt"], r["pid_neck"], extra))
    for r in m["viarules"]:
        w("VIARULE %d %d %d %s %s %s %s %s %s" % (
            r["cls"], r["sid"], r["rid"], _i(r["dia"]), _i(r["drill"]), _i(r["clr"]), _i(r["hclr"]),
            _i(r["h2h"]), _i(r["eclr"])))
    # FORMAT.md Change 2026-11-15a (A, PCBR_BGA_MINVIA=1 only): inside BGA region rid an escape via of class cls on
    # span sid may use (dia, drill); clearances, hole-to-hole and annular ring stay on the VIARULE row
    for r in m.get("viamin", []):
        w("VIAMIN %d %d %d %s %s" % (r["cls"], r["sid"], r["rid"], _i(r["dia"]), _i(r["drill"])))
    # FORMAT.md Change 2026-11-22 (PCBR_VIP=nofit only, VIP_NOFIT_RULE section 6): footprint fid is on S0's no-fit
    # list; a via of class cls on span sid centred on a same-net pad of fid takes this padstack (the via in pad)
    for r in m.get("vipin", []):
        w("VIPIN %d %d %d %s %s" % (r["fid"], r["cls"], r["sid"], _i(r["dia"]), _i(r["drill"])))
    for r in m.get("pairclr", []):
        w("PAIRCLR %d %d %s %s" % (r["a"], r["b"], fmt_layerset(r["layers"], nl), _i(r["clr"])))
    # FORMAT.md Change 2026-11-14b item 10: custom rules, one CRULE per (rule, constraint), file order
    for k, r in enumerate(m.get("crules", [])):
        def _o(v):
            return "-" if v is None else _i(v)
        extra = "".join(" " + enc(a) for a in r.get("args", []))
        ls = "*" if r["layers"] is None else fmt_layerset(r["layers"], nl)
        w("CRULE %d %s %s %s %s %s %s%s" % (k, r["type"], ls, _o(r["min"]), _o(r["opt"]), _o(r["max"]),
                                            enc(r["rule"]), extra))
        for t in r.get("terms", []):
            w("CTERM %d %s %s %s %s" % (k, _fmt_cls(t[0]), _fmt_lits(t[1]), _fmt_cls(t[2]), _fmt_lits(t[3])))
    for i, n in enumerate(m["nets"]):
        w("NET %d %s %d %d %s" % (i, enc(n["name"]), n["cls"], n["vcap"], n["kind"]))
    for i, dp in enumerate(m.get("diffpairs", [])):
        w("DIFFPAIR %d %d %d" % (i, dp[0], dp[1]))
    # FORMAT.md item 29 (ARCH A15): the human's own pair geometry per DIFFPAIR and layer (ingest.py pair_geo)
    for g in m.get("pairgeo", []):
        w("PAIRGEO %d %d %s %s %s" % (g["dp"], g["layer"], _i(g["wp"]), _i(g["wn"]), _i(g["gap"])))
    # FORMAT.md Change 2026-11-14d item 20: one LRULE per DNF term of a length rule
    for lr in m.get("lrules", []):
        ls = "*" if lr["layers"] is None else fmt_layerset(lr["layers"], nl)
        w("LRULE %d %s %s %s %s %s %s %s %s %d%s" % (
            lr["k"], lr["type"], ls, "-" if lr["min"] is None else _i(lr["min"]),
            "-" if lr["max"] is None else _i(lr["max"]), "-" if lr["opt"] is None else _i(lr["opt"]),
            enc(lr["name"]), enc(lr["from"]) if lr["from"] else "-", enc(lr["to"]) if lr["to"] else "-",
            len(lr["nets"]), "".join(" %d" % n for n in lr["nets"])))
    # FORMAT.md Change 2026-11-14i (LAYERS_MERGED.md 1.6): merged copper-layer roles; only under PCBR_ROLES=merged on
    # a board with an inner copper layer (no key, no record: board.pcbr as the interim S0's)
    if m.get("layer_roles"):
        for line in layer_role_lines(m["layer_roles"], nl):
            w(line)
    any_tie = any(f.get("nettie") for f in m["fps"])
    for i, f in enumerate(m["fps"]):
        # FORMAT.md Change 2026-11-14b item 14: appended <nettie> (written when the board has a net tie)
        w("FP %d %s %s %s %d %s %d%s" % (i, enc(f["ref"]), _c(f["x"]), _c(f["y"]), int(f["rot_mdeg"]),
                                         f["side"], 1 if f["vip"] else 0,
                                         (" %d" % (1 if f.get("nettie") else 0)) if any_tie else ""))
    for i, p in enumerate(m["pads"]):
        extra = ""
        if "zconn" in p:  # appended (A, M0b): pad/footprint zone-connection override, thermal gap, spoke
            extra = " %s %s %s" % (p["zconn"] or "-", _i(p.get("th_gap", -1)), _i(p.get("th_spoke", -1)))
        w("PAD %d %d %s %d %s %s %s %s%s" % (i, p["fp"], enc(p["num"]), p["net"], _c(p["x"]), _c(p["y"]),
                                             p["attr"], fmt_layerset(p["layers"], nl), extra))
        if p.get("free"):  # proposed (A, 11-14): KiCad free pad, see API.md note
            w("FREEPAD %d" % i)
        if p.get("die"):  # FORMAT.md item 28: KiCad pad-to-die length (nm), nonzero only
            w("DIE %d %s" % (i, _i(p["die"])))
        for cu in p["cu"]:
            w("CU P %d %d %d %s %s %s" % (i, cu["layer"], p["net"], _i(cu["clr"]), _i(cu["hclr"]),
                                          fmt_shape(cu["shape"])))
        for mk in p.get("mask", []):
            w("MASK %d %d %s" % (i, mk["layer"], fmt_shape(mk["shape"])))
    for gm in m.get("gmasks", []):  # FORMAT.md item 26: mask opening drawn as a graphic (fid or -1)
        # appended field (FORMAT.md Change 2026-11-21, PCBR_DRCFIX ingest only): the KiCad mask item of the record
        w("GMASK %d %d %s%s" % (gm["oid"], gm["layer"], fmt_shape(gm["shape"]), " %d" % gm["item"] if "item" in gm else ""))
    for g in m.get("graphics", []):
        w("CU G %d %d %d %s %s %s" % (g["oid"], g["layer"], g["net"], _i(g["clr"]), _i(g["hclr"]),
                                      fmt_shape(g["shape"])))
    for i, h in enumerate(m["holes"]):
        w("HOLE %d %d %d %d %d %d %s %s %s" % (i, h["pid"], h["net"], 1 if h["plated"] else 0, h["ltop"],
                                               h["lbot"], _i(h["hclr"]), _i(h["h2h"]), fmt_shape(h["shape"])))
    for p in m.get("outline", []):
        w("OUTLINE %s" % fmt_poly(p))
    for i, e in enumerate(m.get("edges", [])):
        w("EDGE %d %s" % (i, fmt_shape(e)))
    for i, k in enumerate(m.get("keepouts", [])):
        w("KEEPOUT %d %s %s %s" % (i, k["flags"] or "-", fmt_layerset(k["layers"], nl), fmt_poly(k["poly"])))
    for i, z in enumerate(m.get("zones", [])):
        w("ZONE %d %d %s %d %s %s %s %s %s %d" % (
            i, z["net"], fmt_layerset(z["layers"], nl), z["prio"], _i(z["clr"]), _i(z["min_width"]),
            z["connect"], _i(z["th_gap"]), _i(z["th_spoke"]), z["min_spokes"]))
        for p in z.get("outline", []):
            w("ZPOLY %d %s" % (i, fmt_poly(p)))
        for layer, p in z.get("fills", []):
            w("FILL %d %d %s" % (i, layer, fmt_poly(p)))
    # FORMAT.md Change 2026-11-14e item 22: thermal spokes of (pad, zone, layer), after the PAD and ZONE records
    for t in m.get("thermals", []):
        toks = ["THERMAL", "%d" % t["pid"], "%d" % t["zid"], "%d" % t["layer"], _i(t["gap"]), _i(t["spoke_w"]),
                "%d" % t["min_spokes"], "%d" % len(t["spokes"])]
        for s in t["spokes"]:
            toks += [_c(s["c"][0]), _c(s["c"][1]), _c(s["m"][0]), _c(s["m"][1]), _c(s["t"][0]), _c(s["t"][1]),
                     "1" if s["avail"] else "0"]
        w(" ".join(toks))
    # FORMAT.md Change 2026-11-14b item 11: zone fill copper of the source board (calibration files only)
    for zc in m.get("zone_cu", []):
        w("CU Z %d %d %d %s %s %s" % (zc["zid"], zc["layer"], zc["net"], _i(zc["clr"]), _i(zc["hclr"]),
                                      fmt_shape(zc["shape"])))
    w("END")
    data = ("\n".join(L) + "\n").encode("ascii")
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return fnv1a64_bytes(data)


# ----------------------------------------------------------------------------------------------
# readers

class _Cur:
    def __init__(self, toks, ln):
        self.t = toks
        self.i = 1
        self.ln = ln

    def tok(self):
        if self.i >= len(self.t):
            raise ValueError("line %d: missing field: %s" % (self.ln, " ".join(self.t)[:160]))
        v = self.t[self.i]
        self.i += 1
        return v

    def int(self):
        return int(self.tok())

    def pt(self):
        return (self.int(), self.int())

    def s(self):
        return dec(self.tok())

    def layerset(self, nl):
        t = self.tok()
        if t == "*":
            return list(range(nl))
        if t == "-":
            return []
        return [int(x) for x in t.split(",")]

    def poly(self):
        nr = self.int()
        rings = []
        for _ in range(nr):
            n = self.int()
            rings.append([self.pt() for _ in range(n)])
        return rings

    def shape(self):
        k = self.tok()
        if k == "C":
            x, y = self.pt()
            return ("C", x, y, self.int())
        if k == "K":
            ax, ay = self.pt()
            bx, by = self.pt()
            return ("K", ax, ay, bx, by, self.int())
        if k == "P":
            r = self.int()
            n = self.int()
            return ("P", r, [self.pt() for _ in range(n)])
        if k == "G":
            r = self.int()
            return ("G", r, self.poly())
        raise ValueError("line %d: unknown shape %r" % (self.ln, k))

    def rest(self):
        v = self.t[self.i:]
        self.i = len(self.t)
        return v


def _lines(path):
    with open(path, "rb") as f:
        data = f.read()
    text = data.decode("utf-8", errors="replace")
    for ln, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        yield ln, line.split()


def read_board(path):
    """Parse board.pcbr into a dict of lists indexed by id (see module docstring for shapes)."""
    b = {"name": "", "source": "", "rules": {}, "layers": [], "spans": [], "regions": [], "classes": [],
         "profiles": [], "trackrules": [], "viarules": [], "pairclr": [], "nets": [], "fps": [], "pads": [],
         "graphics": [], "holes": [], "outline": [], "edges": [], "keepouts": [], "zones": [], "unknown": 0}
    seen_end = False
    first = True
    for ln, toks in _lines(path):
        c = _Cur(toks, ln)
        kw = toks[0]
        if first:
            if kw != "PCBR" or c.int() != FORMAT_MAJOR:
                raise ValueError("not a board.pcbr v%d file" % FORMAT_MAJOR)
            first = False
            continue
        if seen_end:
            raise ValueError("line %d: content after END" % ln)
        nl = len(b["layers"])
        if kw == "BOARD":
            b["name"] = c.s()
        elif kw == "SOURCE":
            b["source"] = c.s()
        elif kw == "RULE":
            k = c.s()
            b["rules"][k] = c.int()
        elif kw == "LAYER":
            c.int()
            b["layers"].append({"kicad_id": c.int(), "name": c.s(), "type": c.tok(), "role": c.tok()})
        elif kw == "SPAN":
            c.int()
            b["spans"].append({"top": c.int(), "bot": c.int(), "kind": c.tok()})
        elif kw == "REGION":
            c.int()
            b["regions"].append({"mode": c.tok(), "layers": c.layerset(nl), "name": c.s(), "polys": []})
        elif kw == "RPOLY":
            rid = c.int()
            b["regions"][rid]["polys"].append(c.poly())
        elif kw == "CLASS":
            c.int()
            b["classes"].append(c.s())
            ex = c.rest()
            b.setdefault("class_nc_clr", []).append(int(ex[0]) if ex else None)
        elif kw == "CRULE":
            k = c.int()
            typ = c.tok()
            lt = c.tok()
            lays = None if lt == "*" else ([] if lt == "-" else [int(x) for x in lt.split(",")])
            vals = []
            for _ in range(3):
                t = c.tok()
                vals.append(None if t == "-" else int(t))
            name = c.s()
            args = [dec(x) for x in c.rest()]
            if k != len(b.setdefault("crules", [])):
                raise ValueError("line %d: CRULE ids must be dense" % ln)
            b["crules"].append({"type": typ, "layers": lays, "min": vals[0], "opt": vals[1], "max": vals[2],
                                "rule": name, "args": args, "terms": [], "ok": True})
        elif kw == "CTERM":
            k = c.int()
            parts = []
            for i_ in range(4):
                t = c.tok()
                if i_ % 2 == 0:
                    parts.append("*" if t == "*" else tuple(int(x) for x in t.split(",")))
                else:
                    parts.append("*" if t == "*" else tuple(t.split(",")))
            b["crules"][k]["terms"].append(tuple(parts))
        elif kw == "DIFFPAIR":
            c.int()
            b.setdefault("diffpairs", []).append((c.int(), c.int()))
        elif kw == "PAIRGEO":  # FORMAT.md item 29 (ARCH A15); -1 = none
            b.setdefault("pairgeo", []).append({"dp": c.int(), "layer": c.int(), "wp": c.int(), "wn": c.int(),
                                                "gap": c.int()})
        elif kw == "LRULE":
            k = c.int()
            typ = c.tok()
            lt = c.tok()
            lays = None if lt == "*" else ([] if lt == "-" else [int(x) for x in lt.split(",")])
            vals = []
            for _ in range(3):
                t = c.tok()
                vals.append(None if t == "-" else int(t))
            name = c.s()
            ft = []
            for _ in range(2):
                t = c.tok()
                ft.append(None if t == "-" else dec(t))
            n = c.int()
            b.setdefault("lrules", []).append({"k": k, "type": typ, "layers": lays, "min": vals[0], "max": vals[1],
                                               "opt": vals[2], "name": name, "from": ft[0], "to": ft[1],
                                               "nets": [c.int() for _ in range(n)]})
        elif kw in ("LBOARD", "LCLASS", "LSHARE", "LBAN", "PROTECT"):  # FORMAT.md Change 2026-11-14i
            lr = b.setdefault("layer_roles", {"G": 0, "order": [], "layers": [], "shares": [], "bans": [],
                                              "protected": []})
            if kw == "LBOARD":
                lr["G"] = c.int()
                t = c.tok()
                lr["order"] = [] if t == "-" else [int(x) for x in t.split(",")]
            elif kw == "LCLASS":
                layer = c.int()
                if layer != len(lr["layers"]) or layer >= nl:
                    raise ValueError("line %d: LCLASS layers must be 0, 1, ... in order" % ln)
                cls, step, keep = c.tok(), c.tok(), c.tok()
                cov, gsh, nz, nn2 = c.int(), c.int(), c.int(), c.int()
                adj_t, flags, marks = c.tok(), c.tok(), c.tok()
                adj = [] if adj_t == "-" else [[int(v) for v in x.split(":")] for x in adj_t.split(",")]
                lr["layers"].append({"layer": layer, "class": cls, "step": step,
                                     "keep": [] if keep == "-" else keep.split(","), "cov": cov, "gshare": gsh,
                                     "nzones": nz, "nnets2": nn2, "adj": adj,
                                     "flags": [] if flags == "-" else flags.split(","),
                                     "marks": "" if marks == "-" else marks})
            elif kw == "LSHARE":
                lr["shares"].append([c.int(), c.int(), c.int(), c.int()])
            elif kw == "LBAN":
                k = c.int()
                lays = c.layerset(nl)
                t = c.tok()
                lr["bans"].append({"k": k, "layers": lays, "classes": [] if t == "-" else [int(x) for x in t.split(",")]})
            else:
                n = c.int()
                lr["protected"] = [c.int() for _ in range(n)]
        elif kw == "PROFILE":
            c.int()
            b["profiles"].append({"cls": c.int(), "width": c.int(), "clr": c.int()})
        elif kw == "TRACKRULE":
            r = {"cls": c.int(), "layers": c.layerset(nl), "rid": c.int(), "w_min": c.int(), "w_max": c.int(),
                 "clr": c.int(), "hclr": c.int(), "eclr": c.int(), "pid_opt": c.int(), "pid_neck": c.int()}
            ex = c.rest()
            if len(ex) >= 2:
                r["drc_wmin"], r["drc_wmax"] = int(ex[0]), int(ex[1])
            b["trackrules"].append(r)
        elif kw == "VIARULE":
            b["viarules"].append({"cls": c.int(), "sid": c.int(), "rid": c.int(), "dia": c.int(), "drill": c.int(),
                                  "clr": c.int(), "hclr": c.int(), "h2h": c.int(), "eclr": c.int()})
        elif kw == "VIAMIN":  # FORMAT.md Change 2026-11-15a (PCBR_BGA_MINVIA=1 only)
            b.setdefault("viamin", []).append({"cls": c.int(), "sid": c.int(), "rid": c.int(), "dia": c.int(),
                                               "drill": c.int()})
        elif kw == "VIPIN":  # FORMAT.md Change 2026-11-22 (PCBR_VIP=nofit only)
            b.setdefault("vipin", []).append({"fid": c.int(), "cls": c.int(), "sid": c.int(), "dia": c.int(),
                                              "drill": c.int()})
        elif kw == "PAIRCLR":
            b["pairclr"].append({"a": c.int(), "b": c.int(), "layers": c.layerset(nl), "clr": c.int()})
        elif kw == "NET":
            c.int()
            b["nets"].append({"name": c.s(), "cls": c.int(), "vcap": c.int(), "kind": c.tok()})
        elif kw == "FP":
            c.int()
            ref = c.s()
            x, y = c.pt()
            b["fps"].append({"ref": ref, "x": x, "y": y, "rot_mdeg": c.int(), "side": c.tok(), "vip": c.int() != 0})
            ex = c.rest()
            b["fps"][-1]["nettie"] = bool(ex and ex[0] == "1")
        elif kw == "PAD":
            c.int()
            fp = c.int()
            num = c.s()
            net = c.int()
            x, y = c.pt()
            b["pads"].append({"fp": fp, "num": num, "net": net, "x": x, "y": y, "attr": c.tok(),
                              "layers": c.layerset(nl), "cu": [], "mask": []})
            ex = c.rest()
            if len(ex) >= 3:
                b["pads"][-1].update({"zconn": None if ex[0] == "-" else ex[0], "th_gap": int(ex[1]),
                                      "th_spoke": int(ex[2])})
        elif kw == "FREEPAD":
            b["pads"][c.int()]["free"] = True
        elif kw == "DIE":
            pid = c.int()
            b["pads"][pid]["die"] = c.int()
        elif kw == "CU":
            owner = c.tok()
            oid = c.int()
            layer = c.int()
            net = c.int()
            clr = c.int()
            hclr = c.int()
            shp = c.shape()
            rec = {"layer": layer, "net": net, "clr": clr, "hclr": hclr, "shape": shp}
            if owner == "P":
                b["pads"][oid]["cu"].append(rec)
            elif owner == "Z":
                rec["zid"] = oid
                b.setdefault("zone_cu", []).append(rec)
            else:
                rec["oid"] = oid
                b["graphics"].append(rec)
        elif kw == "MASK":
            pid = c.int()
            layer = c.int()
            b["pads"][pid]["mask"].append({"layer": layer, "shape": c.shape()})
        elif kw == "GMASK":
            oid = c.int()
            layer = c.int()
            gm = {"oid": oid, "layer": layer, "shape": c.shape()}
            rest = c.rest()
            if rest:   # FORMAT.md Change 2026-11-21: the record's KiCad mask item
                gm["item"] = int(rest[0])
            b.setdefault("gmasks", []).append(gm)
        elif kw == "HOLE":
            c.int()
            b["holes"].append({"pid": c.int(), "net": c.int(), "plated": c.int() != 0, "ltop": c.int(),
                               "lbot": c.int(), "hclr": c.int(), "h2h": c.int(), "shape": c.shape()})
        elif kw == "OUTLINE":
            b["outline"].append(c.poly())
        elif kw == "EDGE":
            c.int()
            b["edges"].append(c.shape())
        elif kw == "KEEPOUT":
            c.int()
            b["keepouts"].append({"flags": c.tok(), "layers": c.layerset(nl), "poly": c.poly()})
        elif kw == "ZONE":
            c.int()
            b["zones"].append({"net": c.int(), "layers": c.layerset(nl), "prio": c.int(), "clr": c.int(),
                               "min_width": c.int(), "connect": c.tok(), "th_gap": c.int(), "th_spoke": c.int(),
                               "min_spokes": c.int(), "outline": [], "fills": []})
        elif kw == "ZPOLY":
            z = c.int()
            b["zones"][z]["outline"].append(c.poly())
        elif kw == "FILL":
            z = c.int()
            layer = c.int()
            b["zones"][z]["fills"].append((layer, c.poly()))
        elif kw == "THERMAL":
            t = {"pid": c.int(), "zid": c.int(), "layer": c.int(), "gap": c.int(), "spoke_w": c.int(),
                 "min_spokes": c.int(), "spokes": []}
            for _ in range(c.int()):
                cc, mm, tt = c.pt(), c.pt(), c.pt()
                t["spokes"].append({"c": cc, "m": mm, "t": tt, "avail": c.int() != 0})
            b.setdefault("thermals", []).append(t)
        elif kw == "END":
            seen_end = True
        else:
            b["unknown"] += 1
    if not seen_end:
        raise ValueError("truncated board.pcbr (no END): %s" % path)
    if not b["regions"]:
        b["regions"].append({"mode": "I", "layers": list(range(len(b["layers"]))), "name": "board", "polys": []})
    lr = b.get("layer_roles")
    if lr is not None and len(lr["layers"]) != len(b["layers"]):
        raise ValueError("%s: %d LCLASS records for %d copper layers" % (path, len(lr["layers"]), len(b["layers"])))
    b["hash"] = fnv1a64_file(path)
    return b


def reserve_order(board, opened=()):
    """LAYERS_MERGED.md 1.4: the opening order of the reserve after the planes in `opened` (layer indices) have been
    opened. An opened layer counts as a routing layer; K1 to K5, the rungs and the order are computed again, and a
    plane that has become kept leaves the reserve. Reads the LCLASS records and the LAYER role tokens of a board from
    read_board; [] on a board without the records (interim roles, or no inner copper layer).
    The first plane of the list that a via span reaches from every routing layer is the next to open (1.5); that
    test is the caller's (it needs the spans and the routing layers of the moment)."""
    lr = board.get("layer_roles")
    if not lr:
        return []
    layer_roles = _layer_roles()
    st = layer_roles.state_from_records(lr, [la["role"] for la in board["layers"]])
    return layer_roles.keep_classes(st, opened)["order"]


def _layer_roles():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import layer_roles
    return layer_roles


def layer_classes(board, opened=()):
    """The classes (S, K, R1, R2, R3, E) of every copper layer after the openings in `opened`, from the records
    (None without them). Same computation as reserve_order."""
    lr = board.get("layer_roles")
    if not lr:
        return None
    layer_roles = _layer_roles()
    st = layer_roles.state_from_records(lr, [la["role"] for la in board["layers"]])
    return layer_roles.keep_classes(st, opened)["cls"]


def read_routes(path):
    r = {"source": "", "stage": "", "tracks": [], "vias": [], "open": [], "stats": {}, "unknown": 0}
    seen_end = False
    first = True
    for ln, t in _lines(path):
        kw = t[0]
        if first:
            if kw != "PCBR-ROUTES" or int(t[1]) != ROUTES_MAJOR:
                raise ValueError("not a routes v%d file: %s" % (ROUTES_MAJOR, path))
            first = False
            continue
        if kw == "SOURCE":
            r["source"] = t[1].lower()
        elif kw == "STAGE":
            r["stage"] = t[1] if len(t) > 1 else ""
        elif kw == "T":
            r["tracks"].append({"net": int(t[1]), "layer": int(t[2]), "pid": int(t[3]), "width": int(t[4]),
                                "flags": "" if t[5] == "-" else t[5],
                                "a": (int(t[6]), int(t[7])), "b": (int(t[8]), int(t[9]))})
        elif kw == "V":
            r["vias"].append({"net": int(t[1]), "sid": int(t[2]), "x": int(t[3]), "y": int(t[4]), "dia": int(t[5]),
                              "drill": int(t[6]), "flags": "" if len(t) < 8 or t[7] == "-" else t[7]})
        elif kw == "ARC":  # FORMAT.md Change 2026-11-14b item 15
            r.setdefault("arcs", []).append({"t0": int(t[1]), "n": int(t[2]), "xm": int(t[3]), "ym": int(t[4])})
        elif kw == "VFLASH":  # FORMAT.md Change 2026-11-14b item 13 (refers to an earlier V record)
            r["vias"][int(t[1])]["flashed"] = [] if t[2] == "-" else [int(x) for x in t[2].split(",")]
        elif kw == "OPEN":
            r["open"].append((int(t[1]), t[2] if len(t) > 2 else ""))
        elif kw == "STAT":
            v = t[2] if len(t) > 2 else ""
            try:
                v = int(v)
            except ValueError:
                try:
                    v = float(v)
                except ValueError:
                    pass
            r["stats"][t[1]] = v
        elif kw == "END":
            seen_end = True
        else:
            r["unknown"] += 1
    if not seen_end:
        raise ValueError("truncated routes file (no END): %s" % path)
    return r


def write_routes(path, routes, source_hash):
    """routes: {"stage", "tracks": [{net, layer, pid, width, flags, a, b}], "vias": [{net, sid, x, y, dia,
    drill, flags}], "open": [(net, reason)], "stats": {k: v}}. Zero-length tracks are rejected."""
    L = ["PCBR-ROUTES %d" % ROUTES_MAJOR, "SOURCE %s" % source_hash.lower(),
         "STAGE %s" % (routes.get("stage") or "-")]
    for t in routes.get("tracks", []):
        a, b = t["a"], t["b"]
        if a[0] == b[0] and a[1] == b[1]:
            raise ValueError("zero-length track")
        L.append("T %d %d %d %s %s %s %s %s %s" % (t["net"], t["layer"], t.get("pid", -1), _i(t["width"]),
                                                  t.get("flags") or "-", _c(a[0]), _c(a[1]), _c(b[0]), _c(b[1])))
    vflash = []
    for vi, v in enumerate(routes.get("vias", [])):
        L.append("V %d %d %s %s %s %s %s" % (v["net"], v["sid"], _c(v["x"]), _c(v["y"]), _i(v["dia"]),
                                            _i(v["drill"]), v.get("flags") or "-"))
        fl = v.get("flashed")  # FORMAT.md Change 2026-11-14b item 13: copper only on these span layers
        if fl is not None:
            vflash.append("VFLASH %d %s" % (vi, ",".join(str(x) for x in sorted(fl)) if fl else "-"))
    L.extend(vflash)
    for a in routes.get("arcs", []):  # FORMAT.md Change 2026-11-14b item 15: chords t0..t0+n-1 of one arc
        L.append("ARC %d %d %s %s" % (a["t0"], a["n"], _c(a["xm"]), _c(a["ym"])))
    for net, reason in routes.get("open", []):
        L.append("OPEN %d %s" % (net, reason or "-"))
    for k, v in routes.get("stats", {}).items():
        L.append("STAT %s %s" % (k, v))
    L.append("END")
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(("\n".join(L) + "\n").encode("ascii"))
    os.replace(tmp, path)


def routes_to_apply_json(routes, board):
    """FORMAT.md §2.1: routes -> harness\\kexport.py apply JSON (one entry per segment)."""
    layers = board["layers"]
    nets = board["nets"]
    spans = board["spans"]
    tracks = []
    for t in routes["tracks"]:
        if t["net"] <= 0:
            continue
        tracks.append({"net": nets[t["net"]]["name"], "layer": layers[t["layer"]]["name"],
                       "width": int(t["width"]), "pts": [list(t["a"]), list(t["b"])]})
    vias = []
    for v in routes["vias"]:
        if v["net"] <= 0:
            continue
        sp = spans[v["sid"]]
        kind = {"through": "through", "micro": "micro"}.get(sp["kind"], "blind")
        vias.append({"net": nets[v["net"]]["name"], "x": v["x"], "y": v["y"], "dia": v["dia"],
                     "drill": v["drill"], "type": kind, "top": layers[sp["top"]]["name"],
                     "bot": layers[sp["bot"]]["name"]})
    return {"tracks": tracks, "vias": vias}


# ----------------------------------------------------------------------------------------------
# float geometry on shape tuples (statistics only: never used for legality)

def _seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 <= 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / L2
    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _in_ring(px, py, ring):
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > py) != (yj > py):
            xc = xi + (py - yi) * (xj - xi) / (yj - yi)
            if px < xc:
                inside = not inside
        j = i
    return inside


def _ring_dist(px, py, ring):
    d = float("inf")
    n = len(ring)
    for i in range(n):
        ax, ay = ring[i]
        bx, by = ring[(i + 1) % n]
        d = min(d, _seg_dist(px, py, ax, ay, bx, by))
    return d


def core_dist(s, px, py):
    """Distance from point to the shape's core (0 inside a polygon core)."""
    k = s[0]
    if k == "C":
        return math.hypot(px - s[1], py - s[2])
    if k == "K":
        return _seg_dist(px, py, s[1], s[2], s[3], s[4])
    if k == "P":
        ring = s[2]
        if _in_ring(px, py, ring):
            return 0.0
        return _ring_dist(px, py, ring)
    if k == "G":
        rings = s[2]
        inside = _in_ring(px, py, rings[0]) and not any(_in_ring(px, py, h) for h in rings[1:])
        if inside:
            return 0.0
        return min(_ring_dist(px, py, r) for r in rings)
    raise ValueError(k)


def shape_radius(s):
    return s[3] if s[0] == "C" else (s[5] if s[0] == "K" else s[1])


def point_in_shape(s, px, py, tol=0.0):
    return core_dist(s, px, py) <= shape_radius(s) + tol


def _poly_ccw(ring):
    a = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return a > 0


def disc_inside(s, cx, cy, rho):
    """Is the disc (c, rho) inside the convex shape s? (False for G shapes: not convex.)"""
    k = s[0]
    if k == "C":
        return math.hypot(cx - s[1], cy - s[2]) + rho <= s[3]
    if k == "K":
        return _seg_dist(cx, cy, s[1], s[2], s[3], s[4]) + rho <= s[5]
    if k == "P":
        r = s[1]
        ring = s[2]
        if rho <= r:
            return core_dist(s, cx, cy) <= r - rho
        need = rho - r
        ccw = _poly_ccw(ring)
        n = len(ring)
        for i in range(n):
            ax, ay = ring[i]
            bx, by = ring[(i + 1) % n]
            ex, ey = bx - ax, by - ay
            L = math.hypot(ex, ey)
            if L <= 0:
                continue
            # signed distance to the edge line, positive towards the interior
            cr = (ex * (cy - ay) - ey * (cx - ax)) / L
            if not ccw:
                cr = -cr
            if cr < need:
                return False
        return True
    return False


# ----------------------------------------------------------------------------------------------
# wire-length metrics (ARCH 4.5 pass 6 trim; wl_center = ends extended to pad centres)

def wl_metrics(board, tracks, vias, margin=TRIM_MARGIN_NM):
    """tracks: [{net, layer, width, a, b}], vias: [{net, x, y}] (board ids).
    Returns dict (nm, floats): wl (sum of segment lengths), trim_saved, wl_trim, center_add, wl_center,
    ends_in_pad, ends_trimmed, segs_dropped.

    Trim rule (identical for the human copper and ours): a track end E that lies inside the copper of a
    convex pad P of its own net on its layer, with no via centred at E, moves along its segment to the
    farthest point E' such that the disc (E', w/2 + 2 um) lies inside P, provided that disc at E itself
    lies inside P; if the far end qualifies too, the whole segment is dropped and the ends that met it
    there are examined in turn. wl_center adds |E - pad position| for every track end E inside a
    same-net pad on its layer (no via at E): the same copper with every pad end extended to the pad
    centre."""
    pads_at = {}
    for pid, p in enumerate(board["pads"]):
        if p["net"] <= 0:
            continue
        for cu in p["cu"]:
            pads_at.setdefault((p["net"], cu["layer"]), []).append((pid, cu["shape"], p["x"], p["y"]))
    via_pts = set((v["net"], v["x"], v["y"]) for v in vias)

    def find_pad(net, layer, x, y):
        for pid, s, px, py in pads_at.get((net, layer), ()):
            if point_in_shape(s, x, y, 0.5):
                return pid, s, px, py
        return None

    segs = []
    wl = 0.0
    for t in tracks:
        (ax, ay), (bx, by) = t["a"], t["b"]
        L = math.hypot(bx - ax, by - ay)
        wl += L
        segs.append([float(ax), float(ay), float(bx), float(by), t["net"], t["layer"], t["width"], L, True])

    # wl_center: on the untrimmed copper
    center_add = 0.0
    ends_in_pad = 0
    for s in segs:
        for (x, y) in ((s[0], s[1]), (s[2], s[3])):
            if (s[4], int(x), int(y)) in via_pts:
                continue
            hit = find_pad(s[4], s[5], x, y)
            if hit:
                ends_in_pad += 1
                center_add += math.hypot(x - hit[2], y - hit[3])

    # trim
    ends_at = {}
    for i, s in enumerate(segs):
        ends_at.setdefault((s[4], s[5], s[0], s[1]), []).append((i, 0))
        ends_at.setdefault((s[4], s[5], s[2], s[3]), []).append((i, 1))
    work = []
    for i, s in enumerate(segs):
        work.append((i, 0))
        work.append((i, 1))
    saved = 0.0
    trimmed = 0
    dropped = 0
    done = set()
    while work:
        i, k = work.pop()
        if (i, k) in done:
            continue
        s = segs[i]
        if not s[8]:
            continue
        done.add((i, k))
        net, layer, w = s[4], s[5], s[6]
        ex, ey = (s[0], s[1]) if k == 0 else (s[2], s[3])
        fx, fy = (s[2], s[3]) if k == 0 else (s[0], s[1])
        if (net, int(round(ex)), int(round(ey))) in via_pts:
            continue
        hit = find_pad(net, layer, ex, ey)
        if not hit or hit[1][0] == "G":
            continue
        shp = hit[1]
        rho = w / 2.0 + margin
        if not disc_inside(shp, ex, ey, rho):
            continue
        L = math.hypot(fx - ex, fy - ey)
        if L <= 0:
            continue
        if disc_inside(shp, fx, fy, rho):
            s[8] = False
            saved += L
            dropped += 1
            # the ends that met this segment at F now end inside P: examine them
            key = (net, layer, s[2], s[3]) if k == 0 else (net, layer, s[0], s[1])
            for (j, kj) in ends_at.get(key, ()):
                if j != i and segs[j][8]:
                    done.discard((j, kj))
                    work.append((j, kj))
            continue
        ux, uy = (fx - ex) / L, (fy - ey) / L
        lo, hi = 0.0, L
        for _ in range(48):
            mid = 0.5 * (lo + hi)
            if disc_inside(shp, ex + ux * mid, ey + uy * mid, rho):
                lo = mid
            else:
                hi = mid
        if lo < 1.0:
            continue
        nx, ny = ex + ux * lo, ey + uy * lo
        if k == 0:
            s[0], s[1] = nx, ny
        else:
            s[2], s[3] = nx, ny
        s[7] = L - lo
        saved += lo
        trimmed += 1
    return {"wl": wl, "trim_saved": saved, "wl_trim": wl - saved, "center_add": center_add,
            "wl_center": wl + center_add, "ends_in_pad": ends_in_pad, "ends_trimmed": trimmed,
            "segs_dropped": dropped}


def routes_wl_metrics(board, routes):
    return wl_metrics(board, routes["tracks"], routes["vias"])


# ----------------------------------------------------------------------------------------------
# CLI

def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "apply-json":
        b = read_board(argv[2])
        r = read_routes(argv[3])
        with open(argv[4], "w", encoding="utf-8") as f:
            json.dump(routes_to_apply_json(r, b), f)
        return 0
    if cmd == "wl":
        b = read_board(argv[2])
        r = read_routes(argv[3])
        m = routes_wl_metrics(b, r)
        print(json.dumps({k: (round(v * 1e-6, 4) if isinstance(v, float) else v) for k, v in m.items()}))
        return 0
    if cmd == "roundtrip":
        b = read_board(argv[2])
        print("ok", argv[2], "layers", len(b["layers"]), "nets", len(b["nets"]), "pads", len(b["pads"]),
              "unknown", b["unknown"])
        return 0
    print("unknown command", cmd)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
