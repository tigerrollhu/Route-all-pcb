"""PCBR_POUR_RELAY (R4, director 11-26; design islands_1126\\DESIGN_ISLANDS_POUR_RELAY_V2_1126.md): S6's step after
POUR_ANCHOR (and after POUR_MEND's slot). It works from KiCad's own island list of the board as it stands (S6's last
kept sign-off: drc\\drc.json, out.kicad_pcb's saved fills) and moves only routed copper: no zone, keepout or rule is
touched. Router side only: pipeline._pour_relay runs plan() in its own process, no KiCad.

  plan(board, routes_text, pcb, drc, min_conn, deadline=None, clock=time.time) -> the plan (deterministic)
  apply_ops_routes(text, ops) -> the edited routes text
  iso_count(row), vd_count(row), capped_types(row), cells(drc, board), net_unconnected(drc, pcb, names), parse_pcb(path)

Islands. drc.json's isolated_copper items name their zone by uuid. A zone's dead pieces are the saved fill outlines KiCad
flagged (island) when their count equals DRC's count for that zone, else, when the zone's outlines are all islands
(KiCad keeps them all then and saves no flag), all of its outlines when their count equals DRC's; otherwise the zone is
skipped ("count mismatch"). Islands go in a fixed order (layer, zone uuid, box).

Tools per island, least change first; the first whose what-if removes the island with no new dead piece wins. Each tool
has its own what-if cap per island (CAP_ISLAND) and per board (CAP_BOARD), so a tool never spends another's budget
(director 11-26, review 甲1).
  - R1 slide: only on an island that passes the strip pre-check (arithmetic, no what-if): a strip along one axis-aligned
    cutting track (perpendicular extent below 2 x the zone's minimum width, elongated along the track, alongside its
    span). The track moves sideways toward the strip by k x 25 um (k from the arithmetic: the strip left must fall
    below min width - 2 um; k <= R1_KMAX), joined to its own unchanged end points by two 45-degree jogs; end points,
    vias and pads do not move. Every legal shift is a what-if; the centre of the longest run of passing shifts wins
    (an even run: the smaller shift).
  - S strap: an own-net track on the island's layer from inside the island to inside live fill of its net, both ends
    inside by half the width + S_INSET (the far end in the replica's live fill and in the fill KiCad saved for the board
    as it stands), octilinear on the 25 um grid, length <= S_MAX_LEN, width max(the net class's width on the layer,
    min_connection) with its profile.
  - R2 re-lay: the cutting net's hop on the island's layer (the chain of its tracks between two anchors) is ripped and
    its two end vias re-joined (fewest new vias first: 0, 1, 2) by a multi-layer octilinear search on the 25 um grid
    over the role-S layers in the hop box + R2_WIN; the zone's outline plus clearance is closed on the island's layer.
    A hop is tried only when its removal alone frees the island in the replica (a what-if). Both anchor vias must keep
    own-net copper on two layers afterwards.
  - V, once per board that has islands: a via_dangling via of ours, not fixed, whose own-net contacts (track ends at
    its centre, own-net pad copper, own-net fill) are all on one layer and whose track ends there stay joined without
    it, is dropped when the replica shows no new dead piece on any layer of its span (review 丙4's ring test).
Nets of a DIFFPAIR or LRULE record and tracks / vias with flag F or H are never moved.

The what-if oracle is a replica of KiCad's fill in a window: the zone's bare-board fill (board.pcbr FILL) minus the
knock-outs of the routed copper of other nets (clearance and hole clearance by the board's rules, FORMAT.md 11-14b item
10's resolution, + KiCad's 0.5 um), opened at min width / 2 - 1 um (outlines whose eroded extent is below min width
dropped). Pieces of one net that touch, or that one new own-net item overlaps, are one cluster; a cluster is live when
it holds existing own-net copper (pad, track, via, copper graphic) or touches the window's border; a change that splits
a zone's fill with a piece at the border is redone in a larger window (WIN_GROW x WIN_STEP), and still split there it
counts as a new dead piece. A zone whose outline meets a same-net zone's gets KiCad's apron (ZONE::BuildSmoothedPoly:
its fill is computed over its outline + those outlines within its min width, then cut back; higher-priority same-net
outlines are cut out after the min-width pass), with the board's own knock-outs there. Before any tool runs
on an island its window's replica must match the saved fill (SELF_IOU per zone) and hold the island as a dead piece;
otherwise the island is refused ("replica mismatch"). New copper must pass the exact legality test here (board rules,
CRULE resolution); `pcbr check` (the caller) is the rule-complete screen.

Output: the plan holds no timing (the caller times it): ops in plan order, a record per island, the per-tool counts.
A plan past its deadline (clock() > deadline, checked between steps) stops and says wall_bound; it is not used.
"""
import heapq
import json
import math
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

ISO = "isolated_copper"
VD = "via_dangling"
CAP_ISLAND = 24             # what-ifs per tool and island (R1, S, R2 each; director 11-26, review 甲1)
CAP_BOARD = 96              # what-ifs per tool and board
R1_KMAX = 12                # shifts of k x STEP, |k| <= R1_KMAX
STEP = 25000                # nm: the grid of every new end point and via centre, and R1's shift step
S_MAX_LEN = 2000000         # nm: a strap's length cap
S_MARGIN = 25000            # nm: the strap search's extra margin over the clearance (M1's E3)
S_INSET = 10000             # nm: strap ends inside the fills by half the width + this
S_WIN = 2000000             # nm: the strap search window around the island
R2_WIN = 3000000            # nm: R2's window = the hop's box grown by this
R2_MARGIN = 12000           # nm: R2's search margin over the clearance (M1's P1b)
R2_VIA_COST = 40000         # R2's cost of a new via (in thousandths of a grid step)
R2_MAX_VIAS = 2
EXTRA = 500                 # nm: KiCad's extra zone clearance (m_ExtraClearance)
WIN_G = 600000              # nm: the replica window around the changed copper / the island
WIN_PAD = 400000            # nm: the replica is computed this much beyond the window (border effects of the opening)
WIN_GROW = 3                # a what-if whose change adds a piece at the window's border is redone in a window grown
WIN_STEP = 2000000          # nm: by this much, at most WIN_GROW times; still split at the end: a new dead piece
SELF_IOU = 0.98             # replica vs saved fill, per zone in the window
ISLAND_IOU = 0.6            # the island's saved outline vs its dead replica piece
NOISE_NM2 = 1e8             # nm^2 (1e-4 mm^2): pieces below are noise
TOUCH = 1000.0              # nm: touching / overlap tolerance of the cluster tests
QUAD = 8                    # shapely buffer segments per quarter circle
MAX_OPS = 32                # ops one plan may hold
SKIP_FLAGS = ("F", "H")     # routes flags never moved
R1_ELONG = 4                # R1 pre-check: a strip's length along the track >= this x its width across
R2_NODE_CAP = 3000000       # R2 search: states popped per search (a count cap)
S_NODE_CAP = 1000000        # S search: nodes popped per search
# the eight octilinear steps (row, column, cost in thousandths of a step), in the search order
MOVES = ((-1, 0, 1000), (1, 0, 1000), (0, -1, 1000), (0, 1, 1000), (-1, -1, 1414), (-1, 1, 1414), (1, -1, 1414), (1, 1, 1414))


class Deadline(Exception):
    pass


# ---------------------------------------------------------------- counts (router side, no numpy)
def type_count(row, typ):
    """KiCad's items of one type in a sign-off, any severity (drc_by_type keys '<severity>:<type>')"""
    t = row.get("drc_by_type")
    if not isinstance(t, dict):
        return 0
    return sum(int(v or 0) for k, v in t.items() if k.split(":")[-1] == typ)


def iso_count(row):
    return type_count(row, ISO)


def vd_count(row):
    return type_count(row, VD)


# the types the step acts on or could raise (copper): a capped count could not show a rise (review 乙5)
CAP_TYPES = (ISO, VD, "track_dangling", "clearance", "hole_clearance", "hole_to_hole", "copper_edge_clearance",
             "connection_width", "starved_thermal", "shorting_items", "tracks_crossing", "solder_mask_bridge",
             "copper_sliver", "items_not_allowed", "holes_co_located", "annular_width", "via_diameter",
             "drill_out_of_range", "track_width", "unconnected_items", "zones_intersect")


def capped_types(row):
    """the copper types (CAP_TYPES) that the sign-off's drc_capped_types names"""
    return sorted(set(str(k).split(":")[-1] for k in (row.get("drc_capped_types") or [])) & set(CAP_TYPES))


# ---------------------------------------------------------------- our own out.kicad_pcb (no KiCad)
_XY = re.compile(r"\(xy\s+(-?[0-9.]+)\s+(-?[0-9.]+)\)")
_UUID = re.compile(r'\(uuid\s+"?([0-9a-fA-F-]{36})"?\)')
_NET = re.compile(r'\(net\s+(\d+)(?:\s+"((?:[^"\\]|\\.)*)")?\)')
_AT = re.compile(r"\((?:at|start)\s+(-?[0-9.]+)\s+(-?[0-9.]+)")


def mm_nm(s):
    """an mm decimal string -> nm by exact decimal rounding (never truncation; review 丙2)"""
    from decimal import Decimal, ROUND_HALF_EVEN
    return int((Decimal(s) * 1000000).to_integral_value(rounding=ROUND_HALF_EVEN))


def mm_fast(s):
    """an mm decimal string -> nm, exact (string arithmetic; the same result as mm_nm for up to 6 decimals)"""
    neg = s.startswith("-")
    if neg:
        s = s[1:]
    if "e" in s or "E" in s:
        return mm_nm(("-" if neg else "") + s)
    if "." in s:
        a, b = s.split(".", 1)
        if len(b) > 6:
            return mm_nm(("-" if neg else "") + a + "." + b)
        v = int(a or "0") * 1000000 + int((b + "000000")[:6])
    else:
        v = int(s) * 1000000
    return -v if neg else v


def _unq(s):
    s = s.strip()
    if s.startswith('"') and s.endswith('"'):
        return s[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return s


def _balanced(line):
    """the parenthesis depth change of one line (strings skipped)"""
    d = 0
    instr = False
    esc = False
    for c in line:
        if instr:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                instr = False
        elif c == '"':
            instr = True
        elif c == "(":
            d += 1
        elif c == ")":
            d -= 1
    return d


def _blocks(lines, i0, i1, ind):
    """(keyword, first line, last line) of the blocks that start at indent `ind` (tabs) in lines[i0:i1] (KiCad 9's
    writer: one item per line start, the closing ')' on its own line at the same indent; a one-line item closes on its
    own line)"""
    pre = "\t" * ind + "("
    close = "\t" * ind + ")"
    out = []
    i = i0
    while i < i1:
        ln = lines[i]
        if ln.startswith(pre):
            m = re.match(r"\(([A-Za-z_]+)", ln[ind:ind + 48])
            kw = m.group(1) if m else ""
            if _balanced(ln) <= 0:
                out.append((kw, i, i))
                i += 1
                continue
            j = i + 1
            while j < i1 and lines[j].rstrip("\r\n") != close:
                j += 1
            out.append((kw, i, j))
            i = j + 1
            continue
        i += 1
    return out


def parse_pcb(path):
    """our own signed out.kicad_pcb -> {nets {code: name}, zones [...], vias {uuid: {net, x, y}}, uuid_net {uuid: code}}.
    Zones: uuid, net, net_name, layers, priority, min_thickness, clearance (nm or None), island_mode (0 always,
    1 never, 2 area; absent: 0), island_area_min, keepout, outline [rings nm], fills [{layer, island, lazy ring}]."""
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().split("\n")
    nets, zones, vias, uuid_net = {}, [], {}, {}
    for kw, s, e in _blocks(lines, 0, len(lines), 1):
        if kw == "net" and s == e:
            m = _NET.search(lines[s])
            if m:
                nets[int(m.group(1))] = _unq('"%s"' % (m.group(2) or ""))
        elif kw in ("segment", "arc", "via"):
            code, uu, at = 0, None, None
            for k in range(s, e + 1):
                ln = lines[k]
                if ln.startswith("\t\t(net "):
                    code = int(re.match(r"\t\t\(net\s+(\d+)", ln).group(1))
                elif ln.startswith("\t\t(uuid "):
                    m = _UUID.search(ln)
                    uu = m.group(1) if m else None
                elif ln.startswith("\t\t(at "):
                    at = ln
            if uu:
                uuid_net[uu] = code
                if kw == "via" and at:
                    m = re.search(r"\(at\s+(-?[0-9.]+)\s+(-?[0-9.]+)", at)
                    vias[uu] = {"net": code, "x": mm_fast(m.group(1)), "y": mm_fast(m.group(2))}
        elif kw == "footprint":
            for ck, cs, ce in _blocks(lines, s + 1, e, 2):
                if ck == "pad":
                    code, uu = 0, None
                    for k in range(cs, ce + 1):
                        ln = lines[k]
                        if ln.startswith("\t\t\t(net "):
                            code = int(re.match(r"\t\t\t\(net\s+(\d+)", ln).group(1))
                        elif ln.startswith("\t\t\t(uuid "):
                            m = _UUID.search(ln)
                            uu = m.group(1) if m else None
                    if uu:
                        uuid_net[uu] = code
                elif ck == "zone":
                    zones.append(_zone(lines, cs, ce, 2))
        elif kw == "zone":
            zones.append(_zone(lines, s, e, 1))
    for z in zones:
        if z["uuid"]:
            uuid_net[z["uuid"]] = z["net"]
    return {"nets": nets, "zones": zones, "vias": vias, "uuid_net": uuid_net}


class _LazyRing:
    """a filled polygon's points, read from the board's lines on first use"""

    def __init__(self, lines, s, e):
        self.lines, self.s, self.e = lines, s, e
        self._pts = None

    def pts(self):
        if self._pts is None:
            pts = []
            for k in range(self.s, self.e + 1):
                for a, b in _XY.findall(self.lines[k]):
                    pts.append((mm_fast(a), mm_fast(b)))
            self._pts = pts
            self.lines = None
        return self._pts


def _zone(lines, s, e, ind):
    z = {"uuid": None, "net": 0, "net_name": None, "layers": [], "priority": 0, "min_thickness": 0, "clearance": None,
         "island_mode": 0, "island_area_min": None, "keepout": False, "outline": [], "fills": []}
    for ck, cs, ce in _blocks(lines, s + 1, e, ind + 1):
        head = lines[cs].strip()
        if ck == "net":
            m = re.match(r"\(net\s+(\d+)", head)
            z["net"] = int(m.group(1)) if m else 0
        elif ck == "net_name":
            z["net_name"] = _unq(head[len("(net_name"):-1])
        elif ck == "layer":
            z["layers"] = [_unq(head[len("(layer"):-1])]
        elif ck == "layers":
            z["layers"] = re.findall(r'"([^"]+)"', head) or head[len("(layers"):-1].split()
        elif ck == "uuid":
            m = _UUID.search(head)
            z["uuid"] = m.group(1) if m else None
        elif ck == "priority":
            z["priority"] = int(head[len("(priority"):-1])
        elif ck == "min_thickness":
            z["min_thickness"] = mm_fast(head[len("(min_thickness"):-1].strip())
        elif ck == "keepout":
            z["keepout"] = True
        elif ck in ("connect_pads", "fill"):
            blk = " ".join(lines[k].strip() for k in range(cs, ce + 1))
            m = re.search(r"\(clearance\s+(-?[0-9.]+)\)", blk)
            if m and ck == "connect_pads":
                z["clearance"] = mm_fast(m.group(1))
            m = re.search(r"\(island_removal_mode\s+(\d+)\)", blk)
            if m:
                z["island_mode"] = int(m.group(1))
            m = re.search(r"\(island_area_min\s+(-?[0-9.]+)\)", blk)
            if m:
                z["island_area_min"] = float(m.group(1))
        elif ck == "polygon":
            pts = []
            for k in range(cs, ce + 1):
                pts.extend((mm_fast(a), mm_fast(b)) for a, b in _XY.findall(lines[k]))
            if len(pts) >= 3:
                z["outline"].append(pts)
        elif ck == "filled_polygon":
            layer, island = None, False
            for k in range(cs + 1, min(ce, cs + 4)):
                t = lines[k].strip()
                if t.startswith("(layer "):
                    layer = _unq(t[len("(layer"):-1])
                elif t == "(island)":
                    island = True
            if layer is not None:
                z["fills"].append({"layer": layer, "island": island, "lazy": _LazyRing(lines, cs, ce)})
    return z


def min_connection_nm(pro_path):
    """out.kicad_pro board.design_settings.rules.min_connection (mm; KiCad's default 0.0) -> nm"""
    with open(pro_path, encoding="utf-8") as f:
        d = json.load(f)
    v = ((d.get("board") or {}).get("design_settings") or {}).get("rules", {}).get("min_connection", 0.0)
    return mm_nm(str(float(v or 0.0)))


# ---------------------------------------------------------------- drc.json reads
def drc_iso_zones(drc):
    """isolated_copper violations (any severity) per zone uuid (the violation's first item)"""
    out = {}
    for v in drc.get("violations") or []:
        if v.get("type") != ISO:
            continue
        its = v.get("items") or []
        u = its[0].get("uuid") if its else None
        if u:
            out[u] = out.get(u, 0) + 1
    return out


def drc_vd_uuids(drc):
    """via_dangling violations: the first item's uuid, in file order"""
    out = []
    for v in drc.get("violations") or []:
        if v.get("type") == VD:
            its = v.get("items") or []
            if its and its[0].get("uuid"):
                out.append(its[0]["uuid"])
    return out


def net_unconnected(drc, uuid_net, names):
    """KiCad's unconnected items per net name, the net read from the items' uuids on our own board (never from the
    description text; review 乙5): the first item whose uuid the board names; an item of no known uuid counts as '?'"""
    out = {}
    for u in drc.get("unconnected_items") or []:
        net = None
        for it in u.get("items") or []:
            c = uuid_net.get(it.get("uuid"))
            if c is not None:
                net = names.get(c, str(c))
                break
        net = net if net is not None else "?"
        out[net] = out.get(net, 0) + 1
    return out


# pg / sig cells: the ladder's four cells (pcbr k6 v6), POUR_MEND's definition (rung_h_pourmend_1126 fb21166,
# pour_mend.cells / bga_regions), copied here so this step does not depend on MEND's code (review 乙5)
_NAME_RE = re.compile(r"^[A-Z]{1,3}[0-9]{1,3}$")
_CONN_RE = re.compile(r"^(J|P|X|CN)[0-9_]")
_NETB_RE = re.compile(r"\[([^\]]+)\]")


def _size_of(shape):
    k = shape[0]
    if k == "C":
        return 2 * shape[3]
    if k == "K":
        return max(abs(shape[3] - shape[1]), abs(shape[4] - shape[2])) + 2 * shape[5]
    pts = shape[2] if k == "P" else [p for ring in shape[2] for p in ring]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return max(max(xs) - min(xs), max(ys) - min(ys)) + 2 * shape[1]


def bga_regions(board):
    per = {}
    for p in board["pads"]:
        per.setdefault(p["fp"], []).append(p)
    out = []
    for fi, pads in sorted(per.items()):
        if len(pads) < 25 or _CONN_RE.match(board["fps"][fi].get("ref") or ""):
            continue
        smd = [p for p in pads if p.get("attr") == "smd"]
        gx = set(int(round(p["x"] / 1e4)) for p in smd)
        gy = set(int(round(p["y"] / 1e4)) for p in smd)
        geo = len(smd) >= 25 and len(gx) >= 5 and len(gy) >= 5 and len(smd) >= 0.5 * len(gx) * len(gy)
        named = sum(1 for p in pads if _NAME_RE.match(p.get("num") or "")) >= 0.9 * len(pads)
        if not (geo or named):
            continue
        if geo and not named:
            pads = smd
        grow = max(max([_size_of(cu["shape"]) for cu in p["cu"]] or [0]) for p in pads)
        xs, ys = [p["x"] for p in pads], [p["y"] for p in pads]
        out.append((min(xs) - grow, min(ys) - grow, max(xs) + grow, max(ys) + grow))
    return out


def cells(drc, board, regions=None):
    """our own sign-off's unconnected items in the four cells (pg|bga, pg|out, sig|bga, sig|out), as POUR_MEND's"""
    names = [n["name"] for n in board["nets"]]
    pg = set(names[z["net"]] for z in board["zones"] if 0 <= z["net"] < len(names))
    regs = bga_regions(board) if regions is None else regions
    out = {"pg|bga": 0, "pg|out": 0, "sig|bga": 0, "sig|out": 0}
    for u in drc.get("unconnected_items") or []:
        its = u.get("items") or []
        m = _NETB_RE.search(its[0].get("description", "")) if its else None
        net = m.group(1) if m else None
        bga = False
        for it in its:
            pos = it.get("pos") or {}
            x, y = float(pos.get("x", 0.0)) * 1e6, float(pos.get("y", 0.0)) * 1e6
            if any(r[0] <= x <= r[2] and r[1] <= y <= r[3] for r in regs):
                bga = True
        out["%s|%s" % ("pg" if net in pg else "sig", "bga" if bga else "out")] += 1
    return out


# ---------------------------------------------------------------- the routes edit (router side)
def routes_records(text):
    """-> (lines, T line indices, V line indices) of a routes text"""
    lines = text.split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    ti, vi = [], []
    for n, line in enumerate(lines):
        t = line.split()
        if t and t[0] == "T":
            ti.append(n)
        elif t and t[0] == "V":
            vi.append(n)
    return lines, ti, vi


def t_line(t):
    return "T %d %d %d %d %s %d %d %d %d" % (int(t["net"]), int(t["layer"]), int(t["pid"]), int(t["width"]),
                                             t.get("flags") or "-", int(t["a"][0]), int(t["a"][1]), int(t["b"][0]), int(t["b"][1]))


def v_line(v):
    return "V %d %d %d %d %d %d %s" % (int(v["net"]), int(v["sid"]), int(v["x"]), int(v["y"]), int(v["dia"]),
                                       int(v["drill"]), v.get("flags") or "-")


class EditRefused(Exception):
    pass


def apply_ops_routes(text, ops):
    """text: a routes file; ops: plan ops ({del_t: [T index], del_v: [V index], add_t: [track], add_v: [via]}). The
    deleted records go; the new T records go right after the file's last T record, the new V records right after its
    last V record (after the new T records when the file has no V), STAT pourrelay_ops <n> before END. An ARC record
    over a deleted chord refuses the edit (EditRefused); ARC / VFLASH indices are renumbered. -> the new text"""
    lines, ti, vi = routes_records(text)
    del_t = sorted(set(int(k) for op in ops for k in op.get("del_t") or []))
    del_v = sorted(set(int(k) for op in ops for k in op.get("del_v") or []))
    add_t = [t for op in ops for t in op.get("add_t") or []]
    add_v = [v for op in ops for v in op.get("add_v") or []]
    for t in add_t:
        if not octilinear(t["a"], t["b"]):
            raise EditRefused("not octilinear: %r" % (t,))
    if any(k >= len(ti) for k in del_t) or any(k >= len(vi) for k in del_v):
        raise EditRefused("index out of range")
    dt, dv = set(del_t), set(del_v)
    tmap, vmap = {}, {}
    n = 0
    for k in range(len(ti)):
        if k not in dt:
            tmap[k] = n
            n += 1
    n_t_kept = n
    n = 0
    for k in range(len(vi)):
        if k not in dv:
            vmap[k] = n
            n += 1
    drop = set(ti[k] for k in dt) | set(vi[k] for k in dv)
    out = []
    last_t = ti[-1] if ti else None
    last_v = vi[-1] if vi else None
    new_t = [t_line(dict(t, flags="-")) for t in add_t]
    new_v = [v_line(dict(v, flags="-")) for v in add_v]
    placed_t = placed_v = False
    for n_, line in enumerate(lines):
        t = line.split()
        if n_ not in drop:
            if t and t[0] == "ARC":
                t0, cnt = int(t[1]), int(t[2])
                if any(k in dt for k in range(t0, t0 + cnt)):
                    raise EditRefused("an ARC record holds a deleted chord")
                t[1] = str(tmap[t0])
                line = " ".join(t)
            elif t and t[0] == "VFLASH":
                v0 = int(t[1])
                if v0 in dv:
                    line = None
                else:
                    t[1] = str(vmap[v0])
                    line = " ".join(t)
            elif t and t[0] == "END":
                if not placed_t:
                    out.extend(new_t)
                    placed_t = True
                if not placed_v:
                    out.extend(new_v)
                    placed_v = True
                out.append("STAT pourrelay_ops %d" % len(ops))
                out.append(line)
                continue
            if line is not None:
                out.append(line)
        if n_ == last_t and not placed_t:
            out.extend(new_t)
            placed_t = True
            if last_v is None and not placed_v:
                out.extend(new_v)
                placed_v = True
        if n_ == last_v and not placed_v:
            if not placed_t:
                out.extend(new_t)
                placed_t = True
            out.extend(new_v)
            placed_v = True
    if not placed_t:
        out.extend(new_t)
    if not placed_v:
        out.extend(new_v)
    if not any(ln.strip() == "END" for ln in out):
        out.append("STAT pourrelay_ops %d" % len(ops))
    del n_t_kept
    return "\n".join(out) + "\n"


def octilinear(a, b):
    """one segment at a multiple of 45 degrees, exactly in nm, non-zero (rs/routes.rs is_octilinear)"""
    dx, dy = abs(int(b[0]) - int(a[0])), abs(int(b[1]) - int(a[1]))
    return (dx or dy) and (dx == 0 or dy == 0 or dx == dy)


def label_map(text):
    """pcbr check's item labels T<i> / V<i> -> the record's text (review 乙3: compare VIOL keys by content)"""
    lines, ti, vi = routes_records(text)
    m = {}
    for k, n in enumerate(ti):
        m["T%d" % k] = lines[n].strip()
    for k, n in enumerate(vi):
        m["V%d" % k] = lines[n].strip()
    return m


def viol_by_content(counter, text):
    """a Counter of pcbr check VIOL keys (rel, a, b, layer) -> the same keys with T / V labels read as record text"""
    from collections import Counter
    m = label_map(text)
    out = Counter()
    for (rel, a, b, layer), n in counter.items():
        out[(rel, m.get(a, a), m.get(b, b), layer)] += n
    return out


# ---------------------------------------------------------------- exact geometry (floats, nm)
def d_pt_seg(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / L2
    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _orient(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def seg_cross(a, b, c, d):
    o1 = _orient(a[0], a[1], b[0], b[1], c[0], c[1])
    o2 = _orient(a[0], a[1], b[0], b[1], d[0], d[1])
    o3 = _orient(c[0], c[1], d[0], d[1], a[0], a[1])
    o4 = _orient(c[0], c[1], d[0], d[1], b[0], b[1])
    return ((o1 > 0) != (o2 > 0)) and ((o3 > 0) != (o4 > 0)) and o1 != 0 and o2 != 0 and o3 != 0 and o4 != 0


def d_seg_seg(a, b, c, d):
    if seg_cross(a, b, c, d):
        return 0.0
    return min(d_pt_seg(a[0], a[1], c[0], c[1], d[0], d[1]), d_pt_seg(b[0], b[1], c[0], c[1], d[0], d[1]),
               d_pt_seg(c[0], c[1], a[0], a[1], b[0], b[1]), d_pt_seg(d[0], d[1], a[0], a[1], b[0], b[1]))


def pt_in_ring(px, py, ring):
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > py) != (yj > py):
            xint = xi + (py - yi) * (xj - xi) / (yj - yi)
            if px < xint:
                inside = not inside
        j = i
    return inside


def seg_shape_dist(a, b, sh):
    """distance between the centreline a-b and the copper of a board.pcbr shape (core grown by its radius); <= 0 when
    they meet"""
    k = sh[0]
    if k == "C":
        return d_pt_seg(sh[1], sh[2], a[0], a[1], b[0], b[1]) - sh[3]
    if k == "K":
        return d_seg_seg(a, b, (sh[1], sh[2]), (sh[3], sh[4])) - sh[5]
    rings = [sh[2]] if k == "P" else sh[2]
    r = sh[1]
    if pt_in_ring(a[0], a[1], rings[0]) and not any(pt_in_ring(a[0], a[1], h) for h in rings[1:]):
        return -r
    if pt_in_ring(b[0], b[1], rings[0]) and not any(pt_in_ring(b[0], b[1], h) for h in rings[1:]):
        return -r
    best = 1e18
    for ring in rings:
        n = len(ring)
        for i in range(n):
            d = d_seg_seg(a, b, ring[i], ring[(i + 1) % n])
            if d < best:
                best = d
    return best - r


def shape_bbox(sh):
    k = sh[0]
    if k == "C":
        return (sh[1] - sh[3], sh[2] - sh[3], sh[1] + sh[3], sh[2] + sh[3])
    if k == "K":
        r = sh[5]
        return (min(sh[1], sh[3]) - r, min(sh[2], sh[4]) - r, max(sh[1], sh[3]) + r, max(sh[2], sh[4]) + r)
    pts = sh[2] if sh[0] == "P" else sh[2][0]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs) - sh[1], min(ys) - sh[1], max(xs) + sh[1], max(ys) + sh[1])


def bb_meet(a, b, m=0.0):
    return not (a[2] + m < b[0] or b[2] + m < a[0] or a[3] + m < b[1] or b[3] + m < a[1])


def shape_geom(sh):
    """board.pcbr shape -> shapely geometry of its copper"""
    from shapely.geometry import LineString, Point, Polygon
    k = sh[0]
    if k == "C":
        return Point(sh[1], sh[2]).buffer(max(sh[3], 1), quad_segs=QUAD)
    if k == "K":
        if sh[1] == sh[3] and sh[2] == sh[4]:
            return Point(sh[1], sh[2]).buffer(max(sh[5], 1), quad_segs=QUAD)
        return LineString([(sh[1], sh[2]), (sh[3], sh[4])]).buffer(max(sh[5], 1), quad_segs=QUAD)
    if k == "P":
        g = Polygon(sh[2])
    else:
        g = Polygon(sh[2][0], sh[2][1:])
    if not g.is_valid:
        g = g.buffer(0)
    return g.buffer(sh[1], quad_segs=QUAD) if sh[1] > 0 else g


def seg_geom(a, b, r):
    from shapely.geometry import LineString, Point
    if a[0] == b[0] and a[1] == b[1]:
        return Point(a).buffer(r, quad_segs=QUAD)
    return LineString([tuple(a), tuple(b)]).buffer(r, quad_segs=QUAD)


def disk_geom(x, y, r):
    from shapely.geometry import Point
    return Point(x, y).buffer(r, quad_segs=QUAD)


def ring_poly(ring):
    """a KiCad fill outline (fractured: holes bridged into one ring) -> a valid shapely polygonal geometry"""
    from shapely.geometry import Polygon
    import shapely
    g = Polygon(ring)
    if not g.is_valid:
        g = shapely.make_valid(g)
        g = polys_of(g)
    return g


def polys_of(g):
    """the polygonal part of a geometry"""
    from shapely.geometry import MultiPolygon, Polygon
    if g is None or g.is_empty:
        return Polygon()
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    parts = [p for p in getattr(g, "geoms", []) if p.geom_type in ("Polygon", "MultiPolygon")]
    out = []
    for p in parts:
        out.extend(list(p.geoms) if p.geom_type == "MultiPolygon" else [p])
    return MultiPolygon(out) if out else Polygon()


def parts(g):
    """the polygons of a geometry, in a fixed order (by their bounds)"""
    g = polys_of(g)
    if g.is_empty:
        return []
    ps = list(g.geoms) if g.geom_type == "MultiPolygon" else [g]
    ps = [p for p in ps if not p.is_empty]
    ps.sort(key=lambda p: tuple(round(v) for v in p.bounds))
    return ps


# ---------------------------------------------------------------- rules: the board's own (board.pcbr), CRULE resolution
class Rules:
    """clearances as `pcbr check` resolves them (FORMAT.md 11-14b item 10): for a pair on a layer the CRULEs of the
    type that hold the layer and match the pair (either order); the highest k of them that has a min gives the value;
    none with a min: the net classes' clearance floor; no CRULE: the implicit values (own clearances, PAIRCLR)."""

    def __init__(self, board):
        self.b = board
        self.layers = board["layers"]
        self.n = len(self.layers)
        self.nets = board["nets"]
        R = board["rules"]
        self.CMIN = int(R.get("min_clearance", 0))
        self.HC = int(R.get("hole_clearance", 0))
        self.HH = int(R.get("hole_to_hole", 0))
        self.EC = int(R.get("copper_edge_clearance", 0))
        self.nc = board.get("class_nc_clr") or []
        self.crules = [r for r in board.get("crules") or []]
        self.through = next((k for k, s in enumerate(board["spans"]) if s["top"] == 0 and s["bot"] == self.n - 1), 0)
        self.regs = []
        self._reg_geom = {}
        self._cache = {}
        self.dp_nets = set()
        for p, q in board.get("diffpairs") or []:
            self.dp_nets.update((int(p), int(q)))
        self.lr_nets = set()
        for lr in board.get("lrules") or []:
            self.lr_nets.update(int(x) for x in lr.get("nets") or [])
        self.byname = {}
        for i, nt in enumerate(self.nets):
            if i > 0:
                self.byname.setdefault(nt["name"], i)
        used = set()
        for r in self.crules:
            for t in r.get("terms") or []:
                for lits in (t[1], t[3]):
                    if lits != "*":
                        for lit in lits:
                            lit = lit[1:] if lit.startswith("!") else lit
                            if lit.startswith("R"):
                                used.add(int(lit[1:]))
        self.used_regions = sorted(used)

    # rows
    def cls(self, nid):
        return int(self.nets[nid]["cls"]) if 0 <= nid < len(self.nets) else 0

    def track(self, nid, L):
        """the net's region-0 TRACKRULE on L: {pid, w, clr, hclr, eclr} (the profile of pid_opt), or None"""
        c = self.cls(nid)
        for r in self.b["trackrules"]:
            if r["cls"] == c and r["rid"] == 0 and L in r["layers"] and r["pid_opt"] >= 0:
                pr = self.b["profiles"][r["pid_opt"]]
                return {"pid": r["pid_opt"], "w": int(pr["width"]), "clr": max(int(pr["clr"]), int(r["clr"])),
                        "hclr": max(int(r["hclr"]), 0), "eclr": max(int(r["eclr"]), self.EC)}
        return None

    def track_own(self, nid, L, pid):
        """own(track) = max(profile.clr, row.clr) (FORMAT.md §1.4); pid -1 (foreign copper): the row alone"""
        tr = self.track(nid, L)
        own = tr["clr"] if tr else self.CMIN
        if pid is not None and 0 <= pid < len(self.b["profiles"]):
            own = max(own, int(self.b["profiles"][pid]["clr"]))
        return own, (tr["hclr"] if tr else self.HC)

    def via(self, nid, sid=None):
        c = self.cls(nid)
        sid = self.through if sid is None else sid
        for r in self.b["viarules"]:
            if r["cls"] == c and r["sid"] == sid and r["rid"] == 0:
                return {"D": int(r["dia"]), "d": int(r["drill"]), "clr": int(r["clr"]), "hclr": int(r["hclr"]),
                        "h2h": max(int(r["h2h"]), self.HH), "eclr": max(int(r["eclr"]), self.EC)}
        return None

    # regions
    def region_geom(self, rid):
        if rid not in self._reg_geom:
            from shapely.geometry import Polygon
            from shapely.ops import unary_union
            reg = self.b["regions"][rid]
            ps = []
            for poly in reg["polys"]:
                g = Polygon(poly[0], poly[1:])
                ps.append(g if g.is_valid else g.buffer(0))
            self._reg_geom[rid] = (reg["mode"], set(reg["layers"]), ps, unary_union(ps) if ps else None)
        return self._reg_geom[rid]

    def regions_of(self, geom, layers):
        """the ids of the CRULE-used regions an item touches (mode I) or lies inside one polygon of (mode E)"""
        out = []
        if geom is None:
            return frozenset()
        for rid in self.used_regions:
            if rid == 0:
                out.append(0)
                continue
            mode, rl, ps, u = self.region_geom(rid)
            if not (set(layers) & rl) or u is None:
                continue
            if mode == "E":
                if any(p.contains(geom) for p in ps):
                    out.append(rid)
            elif u.intersects(geom):
                out.append(rid)
        return frozenset(out)

    # resolution
    @staticmethod
    def _holds(cls_part, lits, d):
        if cls_part != "*" and d.get("cls") not in cls_part:
            return False
        if lits == "*":
            return True
        for lit in lits:
            neg = lit.startswith("!")
            body = lit[1:] if neg else lit
            if body.startswith("R"):
                v = int(body[1:]) in d.get("regs", ())
            elif body.startswith("K"):
                v = body[1:] in d.get("kinds", ())
            else:
                v = False
            if v == neg:
                return False
        return True

    def _match(self, r, a, b):
        for t in r.get("terms") or [("*", "*", "*", "*")]:
            if (self._holds(t[0], t[1], a) and self._holds(t[2], t[3], b)) or (
                    self._holds(t[0], t[1], b) and self._holds(t[2], t[3], a)):
                return True
        return False

    def resolve(self, typ, a, b, L):
        """the clearance (typ 'clearance') or copper-to-hole clearance (typ 'hole_clearance') between item descriptors
        a and b on layer L. A descriptor: {cls, kinds, regs, own, hown}; a None cls (no net class) holds only '*'."""
        key = (typ, L, a.get("cls"), a.get("kinds"), a.get("regs"), a.get("own"), a.get("hown"),
               b.get("cls"), b.get("kinds"), b.get("regs"), b.get("own"), b.get("hown"))
        v = self._cache.get(key)
        if v is not None:
            return v
        best_k = None
        any_m = False
        for k, r in enumerate(self.crules):
            if r["type"] != typ or (r["layers"] is not None and L not in r["layers"]):
                continue
            if not self._match(r, a, b):
                continue
            any_m = True
            if r["min"] is not None:
                best_k = k
        if best_k is not None:
            v = int(self.crules[best_k]["min"])
        elif any_m:
            if typ == "clearance":
                v = max(self._nc(a), self._nc(b), self.CMIN)
            else:
                v = self.HC
        elif typ == "clearance":
            v = max(int(a.get("own") or 0), int(b.get("own") or 0), self.CMIN, self._pairclr(a, b, L))
        else:
            v = max(int(a.get("hown") or 0), int(b.get("hown") or 0), self.HC)
        self._cache[key] = v
        return v

    def _nc(self, d):
        c = d.get("cls")
        if c is None or c >= len(self.nc) or self.nc[c] is None:
            return self.CMIN
        return int(self.nc[c])

    def _pairclr(self, a, b, L):
        v = 0
        for p in self.b.get("pairclr") or []:
            if L in p["layers"] and {p["a"], p["b"]} == {a.get("cls"), b.get("cls")}:
                v = max(v, int(p["clr"]))
        return v


# ---------------------------------------------------------------- the scene: board + routes, our copper by layer
class Item:
    __slots__ = ("kind", "ident", "net", "layers", "shape", "bb", "desc", "hole", "hdesc", "h2h", "flags", "smd",
                 "fp", "new", "geom")

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k))


class Scene:
    """the copper of board.pcbr (pads, copper graphics, holes, edges, keepouts) and of a routes file (tracks T<i>,
    vias V<i>), in board.pcbr layer indices and nm; deleted routes items and new items are kept as an overlay (the
    working state of the plan)"""

    def __init__(self, board, routes, rules):
        import numpy as np
        self.b, self.R = board, rules
        self.n = rules.n
        self.items = []            # every copper item (pads per CU record, graphics, tracks, vias)
        self.holes = []            # (ident, net, ltop, lbot, shape, desc, h2h, plated)
        self.dead = set()          # idents of deleted routes items
        self.routes = routes
        b = board
        nettie_fp = set(k for k, f in enumerate(b["fps"]) if f.get("nettie"))
        for pid, p in enumerate(b["pads"]):
            kinds = frozenset(("pad", p["attr"] if p["attr"] != "conn" else "smd"))
            for k, cu in enumerate(p["cu"]):
                sh = cu["shape"]
                self._add(Item(kind="pad", ident="P%d" % pid, net=int(cu["net"]), layers=[cu["layer"]], shape=sh,
                               bb=shape_bbox(sh), smd=p["attr"] in ("smd", "conn"), fp=p["fp"],
                               desc={"cls": rules.cls(int(cu["net"])), "kinds": kinds, "own": int(cu["clr"]),
                                     "hown": int(cu["hclr"]), "regs": None}))
        for gi, g in enumerate(b["graphics"]):
            sh = g["shape"]
            self._add(Item(kind="gfx", ident="G%d" % gi, net=int(g["net"]), layers=[g["layer"]], shape=sh, bb=shape_bbox(sh),
                           fp=g.get("oid") if g.get("oid") in nettie_fp else None,
                           desc={"cls": rules.cls(int(g["net"])), "kinds": frozenset(("graphic",)), "own": int(g["clr"]),
                                 "hown": int(g["hclr"]), "regs": None}))
        for hi, h in enumerate(b["holes"]):
            pad = b["pads"][h["pid"]] if 0 <= h["pid"] < len(b["pads"]) else None
            kinds = frozenset(("pad", pad["attr"] if pad["attr"] != "conn" else "smd")) if pad else frozenset(("hole",))
            self.holes.append(["H%d" % hi, int(h["net"]), int(h["ltop"]), int(h["lbot"]), h["shape"],
                               {"cls": rules.cls(int(h["net"])) if h["net"] > 0 else 0, "kinds": kinds, "own": 0,
                                "hown": int(h["hclr"]), "regs": None}, int(h["h2h"]), bool(h["plated"])])
        self.edges = [e for e in b.get("edges") or []]
        self.keep_t = [(set(k["layers"]), k["poly"]) for k in b.get("keepouts") or [] if "T" in k["flags"]]
        self.keep_v = [(set(k["layers"]), k["poly"]) for k in b.get("keepouts") or [] if "V" in k["flags"]]
        for i, t in enumerate(routes["tracks"]):
            self.add_track(t, "T%d" % i)
        for i, v in enumerate(routes["vias"]):
            self.add_via(v, "V%d" % i)
        self._bb = np.zeros((0, 4))
        self._dirty = True
        self._outline = None

    def _add(self, it):
        self.items.append(it)
        self._dirty = True

    def add_track(self, t, ident, new=False):
        own, hown = self.R.track_own(int(t["net"]), int(t["layer"]), int(t["pid"]))
        w = int(t["width"])
        sh = ("K", int(t["a"][0]), int(t["a"][1]), int(t["b"][0]), int(t["b"][1]), (w + 1) // 2)
        it = Item(kind="track", ident=ident, net=int(t["net"]), layers=[int(t["layer"])], shape=sh, bb=shape_bbox(sh),
                  flags=t.get("flags") or "", new=new,
                  desc={"cls": self.R.cls(int(t["net"])), "kinds": frozenset(("track",)), "own": own, "hown": hown,
                        "regs": None})
        self._add(it)
        return it

    def add_via(self, v, ident, new=False):
        sp = self.b["spans"][int(v["sid"])]
        vr = self.R.via(int(v["net"]), int(v["sid"])) or {"clr": self.R.CMIN, "hclr": self.R.HC, "h2h": self.R.HH}
        flashed = v.get("flashed")
        lays = list(range(sp["top"], sp["bot"] + 1))
        cu_l = lays if flashed is None else ([L for L in lays if L in flashed] or lays)
        r = (int(v["dia"]) + 1) // 2
        sh = ("C", int(v["x"]), int(v["y"]), r)
        desc = {"cls": self.R.cls(int(v["net"])), "kinds": frozenset(("via",)), "own": int(vr["clr"]),
                "hown": int(vr["hclr"]), "regs": None}
        it = Item(kind="via", ident=ident, net=int(v["net"]), layers=cu_l, shape=sh, bb=shape_bbox(sh),
                  flags=v.get("flags") or "", new=new, desc=desc,
                  hole=("C", int(v["x"]), int(v["y"]), (int(v["drill"]) + 1) // 2), h2h=int(vr["h2h"]))
        it.hdesc = (sp["top"], sp["bot"])
        self._add(it)
        return it

    def bbs(self):
        import numpy as np
        if self._dirty:
            self._bb = np.array([it.bb for it in self.items], dtype=np.float64).reshape(-1, 4)
            self._dirty = False
        return self._bb

    def near(self, box, grow=0.0, layer=None):
        """live items (not deleted) whose box meets box grown by grow, on layer (None: any)"""
        import numpy as np
        B = self.bbs()
        if not len(B):
            return []
        x0, y0, x1, y1 = box
        m = (B[:, 2] >= x0 - grow) & (B[:, 0] <= x1 + grow) & (B[:, 3] >= y0 - grow) & (B[:, 1] <= y1 + grow)
        out = []
        for i in np.nonzero(m)[0].tolist():
            it = self.items[i]
            if it.ident in self.dead:
                continue
            if layer is not None and layer not in it.layers:
                continue
            out.append(it)
        return out

    def holes_near(self, box, grow=0.0, layer=None):
        """board holes and the drills of live vias near box (on layer: the hole passes it)"""
        out = []
        for h in self.holes:
            sh = h[4]
            if layer is not None and not (h[2] <= layer <= h[3]):
                continue
            if bb_meet(shape_bbox(sh), box, grow):
                out.append(h)
        for it in self.near(box, grow + 1000000):
            if it.kind != "via":
                continue
            top, bot = it.hdesc
            if layer is not None and not (top <= layer <= bot):
                continue
            if bb_meet(shape_bbox(it.hole), box, grow):
                out.append([it.ident + ".h", it.net, top, bot, it.hole, dict(it.desc), it.h2h, True])
        return out

    def regs_of(self, it):
        if it.desc.get("regs") is None:
            it.desc["regs"] = self.R.regions_of(shape_geom(it.shape), it.layers)
        return it.desc["regs"]

    def desc(self, it):
        self.regs_of(it)
        return it.desc

    def outline(self):
        if self._outline is None:
            from shapely.geometry import Polygon
            from shapely.ops import unary_union
            ps = []
            for poly in self.b.get("outline") or []:
                g = Polygon(poly[0], poly[1:])
                ps.append(g if g.is_valid else g.buffer(0))
            self._outline = unary_union(ps) if ps else None
        return self._outline


def new_desc(R, kind, net, geom, layers, own, hown):
    """a new item's descriptor (its regions from its own geometry)"""
    return {"cls": R.cls(net), "kinds": frozenset((kind,)), "own": own, "hown": hown,
            "regs": R.regions_of(geom, layers)}


# ---------------------------------------------------------------- exact legality of new copper
def check_track(sc, net, L, w, a, b, own, hown, margin=0):
    """a new track of net on layer L, width w, a-b -> (ok, worst margin nm, worst ident, failures). Every other-net
    copper item of the layer (a net-tie footprint's graphics excepted against its own pads' nets is not modelled: such
    graphics are kept as obstacles, the stricter reading), every other-net or unplated hole on the layer, the edges, the
    no-track rule areas, the board outline."""
    R = sc.R
    g = seg_geom(a, b, w / 2.0)
    me = new_desc(R, "track", net, g, [L], own, hown)
    box = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
    worst, who, fails = 1e18, None, []
    for it in sc.near(box, w / 2.0 + 1500000, L):
        if it.net == net and net != 0:
            continue
        need = R.resolve("clearance", me, sc.desc(it), L)
        d = seg_shape_dist(a, b, it.shape) - w / 2.0
        mg = d - need - margin
        if mg < worst:
            worst, who = mg, it.ident
        if mg < 0:
            fails.append((it.ident, round(d), need))
    for h in sc.holes_near(box, w / 2.0 + 1500000, L):
        if h[1] == net and net != 0 and h[7]:
            continue
        need = R.resolve("hole_clearance", me, h[5], L)
        d = seg_shape_dist(a, b, h[4]) - w / 2.0
        mg = d - need - margin
        if mg < worst:
            worst, who = mg, h[0]
        if mg < 0:
            fails.append((h[0], round(d), need))
    tr = R.track(net, L)
    ecl = tr["eclr"] if tr else R.EC
    for e in sc.edges:
        if not bb_meet(shape_bbox(e), box, w / 2.0 + ecl + 1000):
            continue
        d = seg_shape_dist(a, b, e) - w / 2.0
        if d - ecl - margin < worst:
            worst, who = d - ecl - margin, "edge"
        if d - ecl - margin < 0:
            fails.append(("edge", round(d), ecl))
    for lays, poly in sc.keep_t:
        if L in lays:
            from shapely.geometry import Polygon
            kp = Polygon(poly[0], poly[1:])
            if kp.intersection(g).area > 1.0:
                fails.append(("keepout", 0, 0))
    ol = sc.outline()
    if ol is not None and not (ol.contains(seg_geom(a, b, 1.0))):
        fails.append(("outline", 0, 0))
    return (not fails), worst, who, fails


def check_via(sc, net, x, y, vr, margin=0, layers=None):
    """a new through via of net at (x, y), padstack vr -> (ok, worst margin, worst ident, failures): its land keeps the
    clearance from other-net copper on every span layer, its hole the hole clearance from other-net copper and the
    hole-to-hole distance from every hole (own net included), no via-in-pad on an outer layer unless the footprint
    allows it, no no-via rule area, the edges and the outline"""
    R = sc.R
    n = R.n
    layers = list(range(n)) if layers is None else layers
    lr, hr = vr["D"] / 2.0, vr["d"] / 2.0
    g = disk_geom(x, y, lr)
    me = new_desc(R, "via", net, g, layers, vr["clr"], vr["hclr"])
    box = (x, y, x, y)
    worst, who, fails = 1e18, None, []
    for L in layers:
        for it in sc.near(box, lr + 1500000, L):
            d = seg_shape_dist((x, y), (x, y), it.shape)
            if it.net == net and net != 0:
                if it.kind == "pad" and it.smd and L in (0, n - 1) and d - lr < 0:
                    vip = sc.b["fps"][it.fp].get("vip") if it.fp is not None else False
                    if not vip:
                        fails.append((it.ident + " via-in-pad", round(d - lr), 0))
                continue
            need = R.resolve("clearance", me, sc.desc(it), L)
            mg = d - lr - need - margin
            if mg < worst:
                worst, who = mg, "%s L%d" % (it.ident, L)
            if mg < 0:
                fails.append(("%s L%d" % (it.ident, L), round(d - lr), need))
            hn = R.resolve("hole_clearance", me, sc.desc(it), L)
            if d - hr - hn - margin < 0:
                fails.append(("%s hole-clr L%d" % (it.ident, L), round(d - hr), hn))
    for h in sc.holes_near(box, lr + 1500000):
        d = seg_shape_dist((x, y), (x, y), h[4]) - hr
        need = max(vr["h2h"], int(h[6] or 0))
        if d - need - margin < worst:
            worst, who = d - need - margin, "h2h " + h[0]
        if d - need - margin < 0:
            fails.append(("h2h " + h[0], round(d), need))
        if not (h[1] == net and net != 0 and h[7]):
            for L in layers:
                if h[2] <= L <= h[3]:
                    hn = R.resolve("hole_clearance", me, h[5], L)
                    dd = seg_shape_dist((x, y), (x, y), h[4]) - lr
                    if dd - hn - margin < 0:
                        fails.append(("%s land-hole L%d" % (h[0], L), round(dd), hn))
    for e in sc.edges:
        if not bb_meet(shape_bbox(e), box, lr + vr["eclr"] + 1000):
            continue
        d = seg_shape_dist((x, y), (x, y), e) - lr
        if d - vr["eclr"] - margin < 0:
            fails.append(("edge", round(d), vr["eclr"]))
    for lays, poly in sc.keep_v:
        if lays & set(layers):
            from shapely.geometry import Polygon
            kp = Polygon(poly[0], poly[1:])
            if kp.intersection(g).area > 1.0:
                fails.append(("keepout", 0, 0))
    ol = sc.outline()
    if ol is not None and not ol.contains(g):
        fails.append(("outline", 0, 0))
    return (not fails), worst, who, fails


# ---------------------------------------------------------------- the fill replica (shapely, nm)
class Zones:
    """the zones of our signed board (out.kicad_pcb) joined to board.pcbr's ZONE records (outline match) for their
    bare-board fills"""

    def __init__(self, board, pcb, rules):
        self.b, self.R = board, rules
        lname = {la["name"]: i for i, la in enumerate(board["layers"])}
        names = pcb["nets"]
        self.zs = []
        used = set()
        for kz in pcb["zones"]:
            if kz["keepout"] or not kz["outline"]:
                continue
            nm = kz.get("net_name") if kz.get("net_name") is not None else names.get(kz["net"], "")
            nid = rules.byname.get(nm, 0) if nm else 0
            lays = sorted(lname[x] for x in kz["layers"] if x in lname)
            key = set((p[0] // 1000, p[1] // 1000) for p in kz["outline"][0])
            zid = None
            for k, bz in enumerate(board["zones"]):
                if k in used or bz["net"] != nid or sorted(bz["layers"]) != lays or not bz["outline"]:
                    continue
                bkey = set((p[0] // 1000, p[1] // 1000) for p in bz["outline"][0][0])
                if len(key & bkey) >= 0.9 * max(len(key), len(bkey)):
                    zid = k
                    break
            if zid is not None:
                used.add(zid)
            z = dict(kz)
            z.update(nid=nid, lays=lays, zid=zid, cls=rules.cls(nid),
                     clr=int(board["zones"][zid]["clr"]) if zid is not None else (kz.get("clearance") or rules.CMIN),
                     min_width=int(board["zones"][zid]["min_width"]) if zid is not None else int(kz["min_thickness"]))
            z["_outline"] = None
            z["_bare"] = {}
            z["_saved"] = {}
            self.zs.append(z)
        self.by_uuid = {z["uuid"]: z for z in self.zs}

    def outline_geom(self, z):
        if z["_outline"] is None:
            from shapely.geometry import Polygon
            from shapely.ops import unary_union
            ps = []
            for ring in z["outline"]:
                g = Polygon(ring)
                ps.append(g if g.is_valid else g.buffer(0))
            z["_outline"] = unary_union(ps)
        return z["_outline"]

    def bare(self, z, L):
        if L not in z["_bare"]:
            from shapely.geometry import Polygon
            from shapely.ops import unary_union
            ps = []
            if z["zid"] is not None:
                for layer, poly in self.b["zones"][z["zid"]]["fills"]:
                    if layer != L:
                        continue
                    g = Polygon(poly[0], poly[1:])
                    ps.append(g if g.is_valid else polys_of(g.buffer(0)))
            z["_bare"][L] = unary_union(ps) if ps else None
        return z["_bare"][L]

    def saved(self, z, L):
        """[(geom, island flag)] of the zone's saved fill outlines on L"""
        if L not in z["_saved"]:
            lname = self.b["layers"][L]["name"]
            z["_saved"][L] = [(ring_poly(f["lazy"].pts()), f["island"]) for f in z["fills"] if f["layer"] == lname]
        return z["_saved"][L]

    def on_layer(self, L, box):
        out = []
        for z in self.zs:
            if L not in z["lays"]:
                continue
            ob = self.outline_geom(z).bounds
            if bb_meet(ob, box):
                out.append(z)
        out.sort(key=lambda z: (-int(z["priority"]), z["uuid"]))
        return out

    def desc(self, z, L):
        if "_desc" not in z:
            z["_desc"] = {}
        if L not in z["_desc"]:
            z["_desc"][L] = {"cls": z["cls"], "kinds": frozenset(("zone",)), "own": int(z["clr"]), "hown": 0,
                             "regs": self.R.regions_of(self.outline_geom(z), [L])}
        return z["_desc"][L]

    def same_net(self, z, L):
        """the zone's same-net zones on L whose outline meets its outline, and those of them of higher priority"""
        if "_sn" not in z:
            z["_sn"] = {}
        if L not in z["_sn"]:
            O = self.outline_geom(z)
            sn, hp = [], []
            if z["nid"] != 0:
                for y in self.zs:
                    if y is z or y["nid"] != z["nid"] or L not in y["lays"]:
                        continue
                    if self.outline_geom(y).intersects(O):
                        sn.append(y)
                        if int(y["priority"]) > int(z["priority"]):
                            hp.append(y)
            z["_sn"][L] = (sn, hp)
        return z["_sn"][L]

    def extra(self, sc, z, L, Wb):
        """the fill KiCad computes outside what the bare-board fill shows, in Wb (ZONE::BuildSmoothedPoly): the apron,
        (outline + the outlines of same-net zones that meet it) within the zone's min width of its outline, and the
        part of the outline under higher-priority same-net zones (their outlines are cut out after the min-width pass),
        each less the board's own knock-outs there (other-net pads and copper graphics, board holes, higher-priority
        other-net zones' bare fills, each by its clearance + 0.5 um) -> (that fill or None, the higher-priority
        same-net outlines or None)"""
        from shapely.ops import unary_union
        sn, hp = self.same_net(z, L)
        if not sn:
            return None, None
        minw = float(z["min_width"])
        bx = Wb.bounds
        Wg = Wb.buffer(minw + 1000.0, join_style="mitre")
        O_full = self.outline_geom(z)
        O = O_full.intersection(Wg)
        snu = unary_union([self.outline_geom(y).intersection(Wg) for y in sn])
        A = O.union(snu.intersection(O.buffer(minw, quad_segs=QUAD)))
        HPg = unary_union([self.outline_geom(y).intersection(Wg) for y in hp]) if hp else None
        E = A.difference(O_full)
        if HPg is not None and not HPg.is_empty:
            E = E.union(O.intersection(HPg))
        E = polys_of(E.intersection(Wb))
        if E.is_empty:
            return None, HPg
        zd = self.desc(z, L)
        eb = E.bounds
        kn = []
        for it in sc.near(eb, 1500000, L):
            if it.kind not in ("pad", "gfx") or it.net == z["nid"]:
                continue
            c = self.R.resolve("clearance", zd, sc.desc(it), L)
            kn.append(shape_geom(it.shape).buffer(c + EXTRA, quad_segs=QUAD))
        for h in sc.holes:
            if not (h[2] <= L <= h[3]) or not bb_meet(shape_bbox(h[4]), eb, 1500000):
                continue
            if h[1] == z["nid"] and z["nid"] != 0 and h[7]:
                continue
            c = self.R.resolve("hole_clearance", zd, h[5], L)
            kn.append(shape_geom(h[4]).buffer(c + EXTRA, quad_segs=QUAD))
        for y in self.on_layer(L, (eb[0] - 1500000, eb[1] - 1500000, eb[2] + 1500000, eb[3] + 1500000)):
            if y is z or y["nid"] == z["nid"] or int(y["priority"]) <= int(z["priority"]):
                continue
            b = self.bare(y, L)
            if b is None or b.is_empty:
                continue
            c = self.R.resolve("clearance", zd, self.desc(y, L), L)
            bb = b.intersection(E.buffer(c + EXTRA + 1000.0, join_style="mitre"))
            if not bb.is_empty:
                kn.append(bb.buffer(c + EXTRA, quad_segs=QUAD))
        if kn:
            E = polys_of(E.difference(unary_union(kn)))
        return (E if not E.is_empty else None), HPg


def opening(raw, minw):
    """KiCad's minimum-width pass: erode by min width / 2 - 1 um, drop outlines whose extent is below min width, dilate
    back (inside raw)"""
    from shapely.geometry import MultiPolygon
    if raw is None or raw.is_empty:
        return raw
    r = minw / 2.0 - 1000.0
    if r <= 0:
        return raw
    er = raw.buffer(-r, quad_segs=QUAD)
    keep = [p for p in parts(er) if max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]) >= minw - 2 * r]
    if not keep:
        return MultiPolygon()
    back = MultiPolygon(keep).buffer(r, quad_segs=QUAD)
    return polys_of(back.intersection(raw))


def layer_replica(sc, zones, L, W, extra_dead=()):
    """the replica on layer L in the window W (shapely box, computed on W grown by WIN_PAD): {uuid: fill geometry}
    for every zone of the layer that meets the window, with the knock-outs of the scene's live copper"""
    from shapely.geometry import box as sbox
    from shapely.ops import unary_union
    Wb = W.buffer(WIN_PAD, join_style="mitre")
    bx = Wb.bounds
    out = {}
    for z in zones.on_layer(L, bx):
        bare = zones.bare(z, L)
        if bare is None or bare.is_empty:
            out[z["uuid"]] = None
            continue
        raw = bare.intersection(Wb)
        ext, hpg = zones.extra(sc, z, L, Wb)
        if ext is not None:
            raw = raw.union(ext)
        if raw.is_empty:
            out[z["uuid"]] = raw
            continue
        zd = zones.desc(z, L)
        kn = []
        for it in sc.near(bx, 1500000, L):
            if it.net == z["nid"] and z["nid"] != 0:
                continue
            if it.kind in ("pad", "gfx"):
                continue   # in the bare fill already
            c = sc.R.resolve("clearance", zd, sc.desc(it), L)
            kn.append(shape_geom(it.shape).buffer(c + EXTRA, quad_segs=QUAD))
        for h in sc.holes_near(bx, 1500000, L):
            if not h[0].endswith(".h"):
                continue   # board holes: in the bare fill already
            if h[1] == z["nid"] and z["nid"] != 0:
                continue
            c = sc.R.resolve("hole_clearance", zd, h[5], L)
            kn.append(shape_geom(h[4]).buffer(c + EXTRA, quad_segs=QUAD))
        if kn:
            raw = raw.difference(unary_union(kn))
        f = opening(polys_of(raw), z["min_width"])
        if f is not None and not f.is_empty:
            f = polys_of(f.intersection(zones.outline_geom(z)))
            if hpg is not None and not hpg.is_empty:
                f = polys_of(f.difference(hpg))
        out[z["uuid"]] = f
    return out


def clusters(sc, zones, L, W, fills):
    """the dead pieces of the layer's replica in W -> [(uuid, geometry)] (fixed order). Pieces of one net that touch,
    or that one new own-net item overlaps, are one cluster; live: existing own-net copper (pad, graphic, track, via, not
    new) overlaps one of its pieces, or a piece touches the border of the computed window"""
    Wb = W.buffer(WIN_PAD, join_style="mitre")
    border = Wb.exterior
    pcs = []
    for u, f in sorted(fills.items()):
        if f is None or f.is_empty:
            continue
        z = zones.by_uuid[u]
        for p in parts(f):
            if p.area < NOISE_NM2:
                continue
            pcs.append({"u": u, "net": z["nid"], "g": p, "live": p.distance(border) < TOUCH})
    par = list(range(len(pcs)))

    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for i in range(len(pcs)):
        for j in range(i + 1, len(pcs)):
            if pcs[i]["net"] == pcs[j]["net"] and pcs[i]["u"] != pcs[j]["u"] and pcs[i]["g"].distance(pcs[j]["g"]) < TOUCH:
                par[find(i)] = find(j)
    bx = Wb.bounds
    for it in sc.near(bx, 0.0, L):
        hit = [k for k, p in enumerate(pcs) if p["net"] == it.net and it.net != 0]
        if not hit:
            continue
        g = shape_geom(it.shape)
        touch = [k for k in hit if pcs[k]["g"].distance(g) < TOUCH]
        if not touch:
            continue
        for k in touch[1:]:
            par[find(touch[0])] = find(k)
        if not it.new:
            for k in touch:
                pcs[k]["live"] = True
    live = {}
    for k, p in enumerate(pcs):
        r = find(k)
        live[r] = live.get(r, False) or p["live"]
    return [(p["u"], p["g"]) for k, p in enumerate(pcs) if not live[find(k)]]


def border_counts(W, fills):
    """{zone uuid: (its pieces in the computed window, those of them that touch its border)} (a piece at the border is
    taken as live)"""
    border = W.buffer(WIN_PAD, join_style="mitre").exterior
    out = {}
    for u, f in sorted(fills.items()):
        if f is None or f.is_empty:
            continue
        ps = [p for p in parts(f) if p.area >= NOISE_NM2]
        if ps:
            out[u] = (len(ps), sum(1 for p in ps if p.distance(border) < TOUCH))
    return out


def dead_state(sc, zones, wins):
    """{layer: (window, fills, dead pieces, border counts)} for the windows {layer: shapely box}"""
    out = {}
    for L in sorted(wins):
        f = layer_replica(sc, zones, L, wins[L])
        out[L] = (wins[L], f, clusters(sc, zones, L, wins[L], f), border_counts(wins[L], f))
    return out


_NONE = (None, None, [], {})


def new_dead(before, after, target=None):
    """(the target island cured, the after-dead pieces that overlap no before-dead piece) between two dead_state()s;
    target: (layer, geometry)"""
    cured = True
    if target is not None:
        L, tg = target
        for u, g in after.get(L, _NONE)[2]:
            if g.intersection(tg).area > NOISE_NM2:
                cured = False
    fresh = []
    for L, st in sorted(after.items()):
        bd = before.get(L, _NONE)[2]
        for u, g in st[2]:
            if not any(g.intersection(h).area > NOISE_NM2 for _u, h in bd):
                fresh.append((L, u, round(g.area / 1e6, 1)))
    return cured, fresh


def border_splits(before, after):
    """[(layer, zone uuid)] where the change split a zone's fill (more pieces in the window than before) and one of its
    pieces touches the window's border: that piece may be dead beyond the window"""
    out = []
    for L, st in sorted(after.items()):
        b = before.get(L, _NONE)[3]
        for u, (n, nb) in sorted(st[3].items()):
            if n > b.get(u, (0, 0))[0] and nb:
                out.append((L, u))
    return out


def win_box(boxes, grow):
    from shapely.geometry import box as sbox
    x0 = min(b[0] for b in boxes) - grow
    y0 = min(b[1] for b in boxes) - grow
    x1 = max(b[2] for b in boxes) + grow
    y1 = max(b[3] for b in boxes) + grow
    return sbox(x0, y0, x1, y1)


# ---------------------------------------------------------------- the 25 um node grid and its masks
class NodeGrid:
    """the nodes at multiples of STEP inside a box (nm); node (j, i) = (row, column)"""

    def __init__(self, x0, y0, x1, y1):
        import numpy as np
        self.i0 = int(math.ceil(x0 / STEP - 1e-9))
        self.j0 = int(math.ceil(y0 / STEP - 1e-9))
        self.nx = max(0, int(math.floor(x1 / STEP + 1e-9)) - self.i0 + 1)
        self.ny = max(0, int(math.floor(y1 / STEP + 1e-9)) - self.j0 + 1)
        self.xs = (np.arange(self.nx, dtype=np.float64) + self.i0) * STEP
        self.ys = (np.arange(self.ny, dtype=np.float64) + self.j0) * STEP

    def node(self, p):
        return (int(round(p[1] / STEP)) - self.j0, int(round(p[0] / STEP)) - self.i0)

    def xy(self, j, i):
        return ((self.i0 + i) * STEP, (self.j0 + j) * STEP)

    def has(self, n):
        return 0 <= n[0] < self.ny and 0 <= n[1] < self.nx

    def bounds(self):
        return (self.i0 * STEP, self.j0 * STEP, (self.i0 + self.nx - 1) * STEP, (self.j0 + self.ny - 1) * STEP)


def on_grid(p):
    return int(p[0]) % STEP == 0 and int(p[1]) % STEP == 0


_CORE = {}


def _core_geom(sh):
    """a polygon shape's core (no radius) as a prepared shapely geometry (cached per shape)"""
    c = _CORE.get(id(sh))
    if c is not None and c[0] is sh:
        return c[1]
    import shapely
    from shapely.geometry import Polygon
    g = Polygon(sh[2]) if sh[0] == "P" else Polygon(sh[2][0], sh[2][1:])
    if not g.is_valid:
        g = polys_of(g.buffer(0))
    shapely.prepare(g)
    _CORE[id(sh)] = (sh, g)
    return g


def shape_dist_grid(sh, X, Y):
    """distance from the points (X, Y, broadcast) to the shape's copper (<= 0 inside)"""
    import numpy as np
    k = sh[0]
    if k == "C":
        return np.hypot(X - sh[1], Y - sh[2]) - sh[3]
    if k == "K":
        ax, ay, bx, by, r = sh[1], sh[2], sh[3], sh[4], sh[5]
        dx, dy = float(bx - ax), float(by - ay)
        L2 = dx * dx + dy * dy
        if L2 == 0:
            return np.hypot(X - ax, Y - ay) - r
        t = np.clip(((X - ax) * dx + (Y - ay) * dy) / L2, 0.0, 1.0)
        return np.hypot(X - (ax + t * dx), Y - (ay + t * dy)) - r
    import shapely
    XX, YY = np.broadcast_arrays(X, Y)
    d = shapely.distance(_core_geom(sh), shapely.points(XX.ravel(), YY.ravel())).reshape(XX.shape)
    return d - sh[1]


def _span(ng, bb, R):
    i_lo = max(0, int(math.ceil((bb[0] - R) / STEP)) - ng.i0)
    i_hi = min(ng.nx - 1, int(math.floor((bb[2] + R) / STEP)) - ng.i0)
    j_lo = max(0, int(math.ceil((bb[1] - R) / STEP)) - ng.j0)
    j_hi = min(ng.ny - 1, int(math.floor((bb[3] + R) / STEP)) - ng.j0)
    return i_lo, i_hi, j_lo, j_hi


def knock(mask, ng, sh, R):
    """clear the nodes of mask closer than R to the shape's copper"""
    i_lo, i_hi, j_lo, j_hi = _span(ng, shape_bbox(sh), R)
    if i_lo > i_hi or j_lo > j_hi:
        return
    d = shape_dist_grid(sh, ng.xs[i_lo:i_hi + 1][None, :], ng.ys[j_lo:j_hi + 1][:, None])
    mask[j_lo:j_hi + 1, i_lo:i_hi + 1] &= ~(d < R)


def knock_geom(mask, ng, geom, R):
    """clear the nodes of mask closer than R to a shapely geometry"""
    import numpy as np
    import shapely
    if geom is None or geom.is_empty:
        return
    i_lo, i_hi, j_lo, j_hi = _span(ng, geom.bounds, R)
    if i_lo > i_hi or j_lo > j_hi:
        return
    XX, YY = np.meshgrid(ng.xs[i_lo:i_hi + 1], ng.ys[j_lo:j_hi + 1])
    d = shapely.distance(geom, shapely.points(XX.ravel(), YY.ravel())).reshape(XX.shape)
    mask[j_lo:j_hi + 1, i_lo:i_hi + 1] &= ~(d < R)


def inside_mask(ng, geom, d=0.0):
    """the nodes inside geom by at least d"""
    import numpy as np
    import shapely
    if geom is None or geom.is_empty or ng.nx == 0 or ng.ny == 0:
        return np.zeros((ng.ny, ng.nx), dtype=bool)
    g = geom.buffer(-d, quad_segs=QUAD) if d > 0 else geom
    if g.is_empty:
        return np.zeros((ng.ny, ng.nx), dtype=bool)
    shapely.prepare(g)
    XX, YY = np.meshgrid(ng.xs, ng.ys)
    return shapely.contains_xy(g, XX, YY)


def _me_variants(R, kind, net, own, hown, win, layers):
    """the new item's descriptors for a mask: no CRULE region, and every CRULE region that meets the window (the
    larger of the two values is used; the exact test follows)"""
    regs = set()
    for rid in R.used_regions:
        if rid == 0:
            regs.add(0)
            continue
        mode, rl, ps, u = R.region_geom(rid)
        if (set(layers) & rl) and u is not None and u.intersects(win):
            regs.add(rid)
    base = {"cls": R.cls(net), "kinds": frozenset((kind,)), "own": own, "hown": hown}
    lo = dict(base, regs=frozenset(r for r in regs if r == 0))
    hi = dict(base, regs=frozenset(regs))
    return [lo, hi] if hi["regs"] != lo["regs"] else [lo]


def track_free(sc, ng, net, L, w, own, hown, margin, closed=None, closed_clr=0):
    """the nodes where a track of net, width w, may pass on L (node test with the extra margin): other-net copper and
    holes, edges, no-track areas, the outline; closed: a shapely geometry kept clear by closed_clr"""
    import numpy as np
    from shapely.geometry import box as sbox
    R = sc.R
    free = np.ones((ng.ny, ng.nx), dtype=bool)
    if ng.nx == 0 or ng.ny == 0:
        return free
    bx = ng.bounds()
    mes = _me_variants(R, "track", net, own, hown, sbox(*bx), [L])
    half = w / 2.0
    for it in sc.near(bx, half + 1500000, L):
        if it.net == net and net != 0:
            continue
        od = sc.desc(it)
        need = max(R.resolve("clearance", m, od, L) for m in mes)
        knock(free, ng, it.shape, need + half + margin)
    for h in sc.holes_near(bx, half + 1500000, L):
        if h[1] == net and net != 0 and h[7]:
            continue
        need = max(R.resolve("hole_clearance", m, h[5], L) for m in mes)
        knock(free, ng, h[4], need + half + margin)
    tr = R.track(net, L)
    ecl = tr["eclr"] if tr else R.EC
    for e in sc.edges:
        knock(free, ng, e, ecl + half + margin)
    for lays, poly in sc.keep_t:
        if L in lays:
            knock(free, ng, ("G", 0, poly), half + margin)
    ol = sc.outline()
    if ol is not None:
        free &= inside_mask(ng, ol, half)
    if closed is not None:
        knock_geom(free, ng, closed, closed_clr + half + margin)
    return free


def via_free(sc, ng, net, vr, margin, layers=None):
    """the nodes where a new through via of net (padstack vr) may stand (node test with the extra margin)"""
    import numpy as np
    from shapely.geometry import box as sbox
    R = sc.R
    n = R.n
    layers = list(range(n)) if layers is None else list(layers)
    free = np.ones((ng.ny, ng.nx), dtype=bool)
    if ng.nx == 0 or ng.ny == 0:
        return free
    bx = ng.bounds()
    lr, hr = vr["D"] / 2.0, vr["d"] / 2.0
    mes = _me_variants(R, "via", net, vr["clr"], vr["hclr"], sbox(*bx), layers)
    for L in layers:
        for it in sc.near(bx, lr + 1500000, L):
            if it.net == net and net != 0:
                if it.kind == "pad" and it.smd and L in (0, n - 1):
                    vip = sc.b["fps"][it.fp].get("vip") if it.fp is not None else False
                    if not vip:
                        knock(free, ng, it.shape, lr + margin)
                continue
            od = sc.desc(it)
            need = max(R.resolve("clearance", m, od, L) for m in mes)
            hn = max(R.resolve("hole_clearance", m, od, L) for m in mes)
            knock(free, ng, it.shape, max(need + lr, hn + hr) + margin)
    for h in sc.holes_near(bx, lr + 1500000):
        knock(free, ng, h[4], max(vr["h2h"], int(h[6] or 0)) + hr + margin)
        if not (h[1] == net and net != 0 and h[7]):
            hs = [R.resolve("hole_clearance", m, h[5], L) for m in mes for L in layers if h[2] <= L <= h[3]]
            if hs:
                knock(free, ng, h[4], max(hs) + lr + margin)
    for e in sc.edges:
        knock(free, ng, e, vr["eclr"] + lr + margin)
    for lays, poly in sc.keep_v:
        if lays & set(layers):
            knock(free, ng, ("G", 0, poly), lr + margin)
    ol = sc.outline()
    if ol is not None:
        free &= inside_mask(ng, ol, lr)
    return free


# ---------------------------------------------------------------- searches (Dijkstra on the node grid, fixed order)
def search_ml(frees, vfree, s, t, s_layers, t_layers, via_cost=R2_VIA_COST, max_vias=R2_MAX_VIAS, cap=R2_NODE_CAP):
    """the cheapest octilinear path from node s to node t over the layers of frees ({layer: mask}); it starts on a
    layer of s_layers and ends on one of t_layers; a layer change only at a vfree node, at most max_vias of them, each
    costing via_cost. -> ([(layer, j, i)], why)"""
    layers = sorted(frees)
    ny, nx = vfree.shape
    fl = {la: frees[la].ravel().tolist() for la in layers}
    vf = vfree.ravel().tolist()
    sid, tid = s[0] * nx + s[1], t[0] * nx + t[1]
    INF = 1 << 60
    best, prev, pq = {}, {}, []
    for la in layers:
        if la in s_layers:
            best[(la, sid, 0)] = 0
            pq.append((0, la, sid, 0))
    heapq.heapify(pq)
    goal = None
    pops = 0
    while pq:
        d, la, u, nv = heapq.heappop(pq)
        if best.get((la, u, nv), INF) < d:
            continue
        pops += 1
        if pops > cap:
            return None, "node cap"
        if u == tid and la in t_layers:
            goal = (la, u, nv)
            break
        fr = fl[la]
        j, i = divmod(u, nx)
        for dj, di, c in MOVES:
            j2, i2 = j + dj, i + di
            if j2 < 0 or i2 < 0 or j2 >= ny or i2 >= nx:
                continue
            v = j2 * nx + i2
            if not fr[v] and not ((v == tid and la in t_layers) or (v == sid and la in s_layers)):
                continue
            if dj and di and not fr[u + di] and not fr[u + dj * nx]:
                continue
            key = (la, v, nv)
            nd = d + c
            if nd < best.get(key, INF):
                best[key] = nd
                prev[key] = (la, u, nv)
                heapq.heappush(pq, (nd, la, v, nv))
        if nv < max_vias and vf[u] and u != sid and u != tid:
            for lb in layers:
                if lb == la or not fl[lb][u]:
                    continue
                key = (lb, u, nv + 1)
                nd = d + via_cost
                if nd < best.get(key, INF):
                    best[key] = nd
                    prev[key] = (la, u, nv)
                    heapq.heappush(pq, (nd, lb, u, nv + 1))
    if goal is None:
        return None, "no path"
    out = []
    cur = goal
    while True:
        j, i = divmod(cur[1], nx)
        out.append((cur[0], j, i))
        if cur not in prev:
            break
        cur = prev[cur]
    out.reverse()
    return out, "ok"


def field(free, sources, cap=S_NODE_CAP):
    """octilinear Dijkstra distances from the source nodes over the free nodes -> (dist list, parent {node: node})"""
    ny, nx = free.shape
    fr = free.ravel().tolist()
    INF = 1 << 60
    dist = [INF] * (ny * nx)
    par = {}
    pq = []
    for j, i in sources:
        if 0 <= j < ny and 0 <= i < nx:
            dist[j * nx + i] = 0
            pq.append((0, j, i))
    heapq.heapify(pq)
    pops = 0
    while pq:
        d, j, i = heapq.heappop(pq)
        u = j * nx + i
        if d > dist[u]:
            continue
        pops += 1
        if pops > cap:
            break
        for dj, di, c in MOVES:
            j2, i2 = j + dj, i + di
            if j2 < 0 or i2 < 0 or j2 >= ny or i2 >= nx:
                continue
            v = j2 * nx + i2
            if not fr[v]:
                continue
            if dj and di and not fr[u + di] and not fr[u + dj * nx]:
                continue
            nd = d + c
            if nd < dist[v]:
                dist[v] = nd
                par[v] = u
                heapq.heappush(pq, (nd, j2, i2))
    return dist, par


def walk(par, u):
    out = [u]
    while u in par:
        u = par[u]
        out.append(u)
    return out


def to_segments(ng, nodes):
    """grid nodes (j, i) -> octilinear segments [(a, b)] in nm, collinear steps merged"""
    pts = [ng.xy(j, i) for j, i in nodes]
    out = []
    a = last = pts[0]
    dirv = None
    for p in pts[1:]:
        d = ((p[0] - last[0]) // STEP, (p[1] - last[1]) // STEP)
        if dirv is None:
            dirv = d
        elif d != dirv:
            out.append((a, last))
            a = last
            dirv = d
        last = p
    if last != a:
        out.append((a, last))
    return out


def seg_len(segs):
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in segs)


# ---------------------------------------------------------------- islands and the replica self-check
def _mm2(a):
    return round(a / 1e12, 4)


def _box(g):
    return [int(round(v)) for v in g.bounds]


def island_list(zones, drc):
    """-> (islands in the fixed order (layer, zone uuid, box), skipped zones)"""
    isl, skipped = [], []
    for u, n in sorted(drc_iso_zones(drc).items()):
        z = zones.by_uuid.get(u)
        if z is None:
            skipped.append({"zone": u, "why": "zone not on the board"})
            continue
        flagged, allp = [], []
        for L in z["lays"]:
            for g, flag in zones.saved(z, L):
                if g.is_empty:
                    continue
                allp.append((L, g))
                if flag:
                    flagged.append((L, g))
        if len(flagged) == n:
            pcs, how = flagged, "kicad_flag"
        elif not flagged and len(allp) == n:
            pcs, how = allp, "all_islands"
        else:
            skipped.append({"zone": u, "why": "count mismatch", "drc": n, "flagged": len(flagged), "outlines": len(allp)})
            continue
        for L, g in pcs:
            isl.append({"zone": u, "layer": L, "geom": g, "net": z["nid"], "how": how, "area": _mm2(g.area),
                        "box": _box(g)})
    isl.sort(key=lambda r: (r["layer"], r["zone"], r["box"]))
    return isl, skipped


def self_check(sc, zones, isl):
    """the replica in the island's window against the saved fill (IoU per zone >= SELF_IOU; dead pieces of a zone
    whose island mode removes islands are taken out first when something else of the zone remains), and the island
    held as a dead piece (IoU >= ISLAND_IOU) -> (ok, record)"""
    from shapely.ops import unary_union
    L = isl["layer"]
    W = win_box([isl["geom"].bounds], WIN_G)
    fills = layer_replica(sc, zones, L, W)
    dead = clusters(sc, zones, L, W, fills)
    ious = {}
    for u, f in sorted(fills.items()):
        z = zones.by_uuid[u]
        sv = [g for g, _fl in zones.saved(z, L)]
        sv = unary_union(sv).intersection(W) if sv else None
        rp = f.intersection(W) if f is not None and not f.is_empty else None
        if rp is not None and int(z["island_mode"]) == 0:
            dz = [g for uu, g in dead if uu == u]
            if dz:
                rest = rp.difference(unary_union(dz))
                if rest.area > NOISE_NM2:
                    rp = rest
        a_s = sv.area if sv is not None else 0.0
        a_r = rp.area if rp is not None else 0.0
        if a_s < NOISE_NM2 and a_r < NOISE_NM2:
            continue
        inter = sv.intersection(rp).area if (sv is not None and rp is not None) else 0.0
        ious[u] = inter / max(a_s + a_r - inter, 1.0)
    hit = 0.0
    for u, g in dead:
        if u == isl["zone"]:
            inter = g.intersection(isl["geom"]).area
            hit = max(hit, inter / max(g.area + isl["geom"].area - inter, 1.0))
    worst = min(ious.items(), key=lambda kv: (kv[1], kv[0])) if ious else (None, None)
    ok = (not ious or worst[1] >= SELF_IOU) and hit >= ISLAND_IOU
    return ok, {"iou_min": round(worst[1], 4) if worst[1] is not None else None, "iou_zone": worst[0],
                "island_iou": round(hit, 4), "zones": len(ious)}


# ---------------------------------------------------------------- the plan
class CapOut(Exception):
    pass


class Ctx:
    """the plan's working state: the scene with the accepted ops applied, the what-if counters, the deadline"""

    def __init__(self, board, routes, pcb, drc, min_conn, deadline, clock):
        self.b, self.routes, self.pcb, self.drc = board, routes, pcb, drc
        self.R = Rules(board)
        self.sc = Scene(board, routes, self.R)
        self.zones = Zones(board, pcb, self.R)
        self.min_conn = int(min_conn or 0)
        self.deadline, self.clock = deadline, clock
        self.arc_chords = set()
        for a in routes.get("arcs") or []:
            self.arc_chords.update(range(int(a["t0"]), int(a["t0"]) + int(a["n"])))
        self.n_isl = {}
        self.n_board = {"R1": 0, "S": 0, "R2": 0, "V": 0}
        self.seq = 0
        self.version = 0
        self._before = {}

    def tick(self):
        if self.deadline is not None and self.clock() > self.deadline:
            raise Deadline()

    def movable(self, it):
        if it.new or not it.ident[:1] in ("T", "V") or not it.ident[1:].isdigit():
            return False
        if any(f in (it.flags or "") for f in SKIP_FLAGS):
            return False
        if it.net in self.R.dp_nets or it.net in self.R.lr_nets or it.net <= 0:
            return False
        if it.kind == "track" and int(it.ident[1:]) in self.arc_chords:
            return False
        return True

    def left(self, tool, ii):
        cap_i = CAP_ISLAND if ii is not None else CAP_BOARD
        used = self.n_isl.get((tool, ii), 0)
        return min(cap_i - used, CAP_BOARD - self.n_board[tool])

    def count(self, tool, ii):
        if self.left(tool, ii) <= 0:
            raise CapOut(tool)
        self.n_isl[(tool, ii)] = self.n_isl.get((tool, ii), 0) + 1
        self.n_board[tool] += 1

    # scene edits
    def apply(self, dels, add_t, add_v):
        for d in dels:
            self.sc.dead.add(d)
        added = []
        for t in add_t:
            self.seq += 1
            added.append(self.sc.add_track(t, "N%d" % self.seq, new=True))
        for v in add_v:
            self.seq += 1
            added.append(self.sc.add_via(v, "N%d" % self.seq, new=True))
        return added

    def undo(self, dels, added):
        for d in dels:
            self.sc.dead.discard(d)
        for it in added:
            self.sc.dead.add(it.ident)

    def accept(self, added):
        for it in added:
            it.new = False
        self.version += 1
        self._before = {}

    def state(self, wins):
        """dead_state with a cache of the unedited scene per (layer, window)"""
        out = {}
        for L in sorted(wins):
            key = (self.version, L, tuple(round(v) for v in wins[L].bounds))
            st = self._before.get(key)
            if st is None:
                st = dead_state(self.sc, self.zones, {L: wins[L]})[L]
                self._before[key] = st
            out[L] = st
        return out

    def whatif(self, tool, ii, dels, add_t, add_v, boxes_by_layer, target):
        """one what-if of tool (counted): the change's dead pieces against the scene's -> (cured, fresh, added items
        (applied: the caller keeps or undoes them))"""
        self.tick()
        self.count(tool, ii)
        for a in range(WIN_GROW + 1):
            wins = {L: win_box(bxs, WIN_G + a * WIN_STEP) for L, bxs in boxes_by_layer.items()}
            before = self.state(wins)
            added = self.apply(dels, add_t, add_v)
            after = dead_state(self.sc, self.zones, wins)
            cured, fresh = new_dead(before, after, target)
            split = border_splits(before, after)
            if not split or fresh:
                break
            if a == WIN_GROW:   # still split at the largest window: taken as a new dead piece (the safe side)
                fresh = [(L, u, "split at the window border") for L, u in split]
                break
            self.undo(dels, added)
        return cured, fresh, added


def _track_rec(net, L, pid, w, a, b):
    return {"net": int(net), "layer": int(L), "pid": int(pid), "width": int(w), "flags": "",
            "a": (int(a[0]), int(a[1])), "b": (int(b[0]), int(b[1]))}


def _seg_box(segs):
    xs = [p[0] for s in segs for p in s]
    ys = [p[1] for s in segs for p in s]
    return (min(xs), min(ys), max(xs), max(ys))


def legal_tracks(sc, net, recs):
    """exact legality of new tracks (no margin) -> (ok, worst margin nm, worst ident, failures)"""
    worst, who, fails = 1e18, None, []
    for t in recs:
        own, hown = sc.R.track_own(net, t["layer"], t["pid"])
        ok, mg, w_id, f = check_track(sc, net, t["layer"], t["width"], t["a"], t["b"], own, hown)
        if mg < worst:
            worst, who = mg, w_id
        fails.extend(f)
    return (not fails), worst, who, fails


def find_cutters(ctx, isl):
    """other-net routed tracks / vias on the island's layer within clearance + 0.5 um + min width of the island,
    in index order (tracks first) -> (movable, fixed idents)"""
    sc, zones = ctx.sc, ctx.zones
    L = isl["layer"]
    z = zones.by_uuid[isl["zone"]]
    zd = zones.desc(z, L)
    g = isl["geom"]
    out = []
    for it in sc.near(g.bounds, 2000000, L):
        if it.kind not in ("track", "via") or it.net == z["nid"] or it.new:
            continue
        need = sc.R.resolve("clearance", zd, sc.desc(it), L) + EXTRA + z["min_width"]
        if shape_geom(it.shape).distance(g) < need:
            out.append(it)
    out.sort(key=lambda it: (it.kind != "track", it.ident[0], int(it.ident[1:]) if it.ident[1:].isdigit() else 0))
    return [it for it in out if ctx.movable(it)], [it.ident for it in out if not ctx.movable(it)]


# R1 ------------------------------------------------------------
def r1_precheck(ctx, isl, it):
    """the strip pre-check (arithmetic, no what-if) -> (None, why) or (geometry dict, 'ok')"""
    if it.kind != "track":
        return None, "not a track"
    sh = it.shape
    ax, ay, bx, by = sh[1], sh[2], sh[3], sh[4]
    if ax == bx:
        axis, c, s_lo, s_hi = "v", ax, min(ay, by), max(ay, by)
    elif ay == by:
        axis, c, s_lo, s_hi = "h", ay, min(ax, bx), max(ax, bx)
    else:
        return None, "not axis-aligned"
    x0, y0, x1, y1 = isl["geom"].bounds
    p_lo, p_hi, a_lo, a_hi = (x0, x1, y0, y1) if axis == "v" else (y0, y1, x0, x1)
    if p_hi <= c:
        side, gap = -1, c - p_hi
    elif p_lo >= c:
        side, gap = 1, p_lo - c
    else:
        return None, "island on both sides"
    z = ctx.zones.by_uuid[isl["zone"]]
    L = isl["layer"]
    minw = int(z["min_width"])
    ext, along = p_hi - p_lo, a_hi - a_lo
    need = ctx.sc.R.resolve("clearance", ctx.zones.desc(z, L), ctx.sc.desc(it), L) + EXTRA
    if ext >= 2 * minw:
        return None, "not narrow (%.0f >= 2 x %d)" % (ext, minw)
    if along < R1_ELONG * ext:
        return None, "not elongated (%.0f < %d x %.0f)" % (along, R1_ELONG, ext)
    if gap > sh[5] + need + 2 * STEP:
        return None, "not beside the track (gap %.0f)" % gap
    if a_lo < s_lo or a_hi > s_hi:
        return None, "not alongside the track's span"
    k_min = max(1, int(math.ceil((ext - (minw - 2000)) / STEP)))
    if k_min > R1_KMAX:
        return None, "shift k %d > %d" % (k_min, R1_KMAX)
    if s_hi - s_lo <= 2 * R1_KMAX * STEP:
        return None, "track too short for the jogs"
    return {"axis": axis, "c": c, "side": side, "k_min": k_min, "ext": round(ext), "along": round(along)}, "ok"


def r1_segments(it, geo, k):
    """the slid track: its two unchanged end points joined to the shifted run by 45-degree jogs"""
    sh = it.shape
    a, b = (sh[1], sh[2]), (sh[3], sh[4])
    s = k * STEP
    c2 = geo["c"] + geo["side"] * s
    if geo["axis"] == "v":
        dr = 1 if b[1] > a[1] else -1
        p1, p2 = (c2, a[1] + dr * s), (c2, b[1] - dr * s)
    else:
        dr = 1 if b[0] > a[0] else -1
        p1, p2 = (a[0] + dr * s, c2), (b[0] - dr * s, c2)
    return [(a, p1), (p1, p2), (p2, b)]


def run_centre(res):
    """{k: 'pass' | other} -> (the centre of the longest run of consecutive passing shifts (an even run: the smaller
    shift; equal runs: the one of smaller shifts), that run) or (None, None)"""
    runs, cur, last = [], [], None
    for k in sorted(res):
        if res[k] == "pass" and (not cur or k == last + 1):
            cur.append(k)
        else:
            if cur:
                runs.append(cur)
            cur = [k] if res[k] == "pass" else []
        last = k
    if cur:
        runs.append(cur)
    if not runs:
        return None, None
    run = max(runs, key=lambda rn: (len(rn), -rn[0]))
    return run[(len(run) - 1) // 2], run


def r1_try(ctx, ii, isl, cuts, rec):
    sc = ctx.sc
    L = isl["layer"]
    for it in cuts:
        geo, why = r1_precheck(ctx, isl, it)
        if geo is None:
            rec.append({"tool": "R1", "cutter": it.ident, "precheck": why})
            continue
        t = ctx.routes["tracks"][int(it.ident[1:])]
        res = {}
        for k in range(geo["k_min"], R1_KMAX + 1):
            if ctx.left("R1", ii) <= 0:
                res[k] = "cap"
                break
            segs = r1_segments(it, geo, k)
            recs = [_track_rec(it.net, L, t["pid"], t["width"], a, b) for a, b in segs]
            sc.dead.add(it.ident)
            ok, mg, who, fails = legal_tracks(sc, it.net, recs)
            sc.dead.discard(it.ident)
            if not ok:
                res[k] = "illegal"
                continue
            boxes = {L: [isl["geom"].bounds, it.bb, _seg_box(segs)]}
            cured, fresh, added = ctx.whatif("R1", ii, [it.ident], recs, [], boxes, (L, isl["geom"]))
            ctx.undo([it.ident], added)
            res[k] = "pass" if (cured and not fresh) else ("fresh" if cured else "kept")
        r = {"tool": "R1", "cutter": it.ident, "precheck": "ok", "k_min": geo["k_min"],
             "shifts": " ".join("%d:%s" % (k, res[k]) for k in sorted(res))}
        k, run = run_centre(res)
        if k is not None:
            segs = r1_segments(it, geo, k)
            recs = [_track_rec(it.net, L, t["pid"], t["width"], a, b) for a, b in segs]
            added = ctx.apply([it.ident], recs, [])
            ctx.accept(added)
            r.update(cure=True, k=k, run=[run[0], run[-1]])
            rec.append(r)
            return {"kind": "R1", "del_t": [int(it.ident[1:])], "del_v": [], "add_t": recs, "add_v": [],
                    "nets": [ctx.R.nets[it.net]["name"]]}
        rec.append(r)
    return None


# S ------------------------------------------------------------
def s_try(ctx, ii, isl, rec):
    sc, zones, R = ctx.sc, ctx.zones, ctx.R
    import numpy as np
    from shapely.ops import unary_union
    net, L = isl["net"], isl["layer"]
    tr = R.track(net, L)
    if tr is None or net <= 0:
        rec.append({"tool": "S", "why": "no track rule"})
        return None
    if ctx.left("S", ii) <= 0:
        rec.append({"tool": "S", "why": "cap"})
        return None
    w = max(int(tr["w"]), ctx.min_conn)
    pid = tr["pid"]
    own, hown = R.track_own(net, L, pid)
    W = win_box([isl["geom"].bounds], S_WIN)
    fills = layer_replica(sc, zones, L, W)
    dead = clusters(sc, zones, L, W, fills)
    live = []
    for u, f in sorted(fills.items()):
        z = zones.by_uuid[u]
        if z["nid"] != net or f is None or f.is_empty:
            continue
        dz = [g for uu, g in dead if uu == u]
        g = f.difference(unary_union(dz)) if dz else f
        live.append(g)
    live = unary_union(live) if live else None
    # the far end also lies in the fill KiCad saved for the board as it stands (an own-net track does not change
    # its own net's fill): live replica fill and saved fill of the net, the island's own outline excluded
    saved = []
    for z in zones.on_layer(L, W.bounds):
        if z["nid"] != net:
            continue
        for g, _fl in zones.saved(z, L):
            if not g.is_empty and g.intersects(W) and g.intersection(isl["geom"]).area < NOISE_NM2:
                saved.append(g.intersection(W))
    if live is not None and saved:
        live = live.intersection(unary_union(saved))
    elif live is not None:
        live = None
    if live is None or live.is_empty:
        rec.append({"tool": "S", "why": "no live fill of the net in the window"})
        return None
    ng = NodeGrid(*W.bounds)
    srcm = inside_mask(ng, isl["geom"], w / 2.0 + S_INSET)
    tgtm = inside_mask(ng, live, w / 2.0 + S_INSET)
    srcs = [tuple(int(v) for v in x) for x in np.argwhere(srcm)]
    if not srcs:
        rec.append({"tool": "S", "why": "no node inside the island"})
        return None
    free = track_free(sc, ng, net, L, w, own, hown, S_MARGIN)
    dist, par = field(free, srcs)
    INF = 1 << 60
    nx = ng.nx
    best = None
    for j, i in np.argwhere(tgtm):
        u = int(j) * nx + int(i)
        if dist[u] < INF and (best is None or (dist[u], u) < (dist[best], best)):
            best = u
    if best is None:
        rec.append({"tool": "S", "why": "no path"})
        return None
    nodes = [divmod(u, nx) for u in walk(par, best)]
    segs = to_segments(ng, nodes)
    if not segs:
        rec.append({"tool": "S", "why": "zero length"})
        return None
    length = seg_len(segs)
    if length > S_MAX_LEN:
        rec.append({"tool": "S", "why": "too long (%.0f nm)" % length})
        return None
    recs = [_track_rec(net, L, pid, w, a, b) for a, b in segs]
    ok, mg, who, fails = legal_tracks(sc, net, recs)
    if not ok:
        rec.append({"tool": "S", "why": "illegal", "fails": [list(f) for f in fails[:3]]})
        return None
    boxes = {L: [isl["geom"].bounds, _seg_box(segs)]}
    cured, fresh, added = ctx.whatif("S", ii, [], recs, [], boxes, (L, isl["geom"]))
    r = {"tool": "S", "segments": len(segs), "length_nm": int(round(length)), "width": w, "margin_nm": int(round(mg)),
         "worst": who, "cured": cured, "fresh": fresh}
    if cured and not fresh:
        ctx.accept(added)
        r["cure"] = True
        rec.append(r)
        return {"kind": "S", "del_t": [], "del_v": [], "add_t": recs, "add_v": [], "nets": [R.nets[net]["name"]]}
    ctx.undo([], added)
    rec.append(r)
    return None


# R2 ------------------------------------------------------------
def _pads_at(sc, net, L, p):
    out = []
    for it in sc.near((p[0], p[1], p[0], p[1]), 0.0, L):
        if it.kind == "pad" and it.net == net and seg_shape_dist(p, p, it.shape) <= 0:
            out.append(it)
    return out


def _vias_at(sc, net, p):
    return [it for it in sc.near((p[0], p[1], p[0], p[1]), 0.0)
            if it.kind == "via" and it.net == net and (it.shape[1], it.shape[2]) == (p[0], p[1])]


def hop_of(ctx, it0):
    """the chain of it0's net's tracks on its layer through plain two-track joints, between two anchors (a via of the
    net at the point, a pad of the net under it, or a joint of three or more tracks) -> (chain, anchors) or
    (None, why)"""
    sc = ctx.sc
    net, L = it0.net, it0.layers[0]
    tracks = [it for it in sc.items if it.kind == "track" and it.net == net and L in it.layers and it.ident not in sc.dead]
    ends = {}
    for it in tracks:
        for p in ((it.shape[1], it.shape[2]), (it.shape[3], it.shape[4])):
            ends.setdefault(p, []).append(it)

    def anchor(p):
        if _vias_at(sc, net, p):
            return "via"
        if _pads_at(sc, net, L, p):
            return "pad"
        k = len(ends.get(p, []))
        if k >= 3:
            return "joint"
        if k <= 1:
            return "end"
        return None
    chain = [it0]
    anchors = []
    for p0 in ((it0.shape[1], it0.shape[2]), (it0.shape[3], it0.shape[4])):
        p, prev = p0, it0
        steps = 0
        while True:
            kind = anchor(p)
            if kind is not None:
                anchors.append((p, kind))
                break
            nxt = [t for t in ends[p] if t is not prev]
            if len(nxt) != 1 or nxt[0] in chain:
                return None, "loop"
            prev = nxt[0]
            chain.append(prev)
            q = (prev.shape[1], prev.shape[2])
            p = (prev.shape[3], prev.shape[4]) if q == p else q
            steps += 1
            if steps > 400:
                return None, "chain too long"
    if any(k == "end" for _p, k in anchors):
        return None, "dangling end"
    return chain, anchors


def _anchor_layers(ctx, net, p, kind, L):
    if kind == "via":
        return set(_vias_at(ctx.sc, net, p)[0].layers)
    if kind == "pad":
        return set(x for it in ctx.sc.near((p[0], p[1], p[0], p[1]), 0.0) if it.kind == "pad" and it.net == net
                   and seg_shape_dist(p, p, it.shape) <= 0 for x in it.layers)
    return {L}


def contact_layers(sc, zones, it):
    """the layers on which a via of ours meets own-net copper: tracks that reach its land, own-net pads and copper
    graphics under its centre, own-net saved fill that reaches its land -> (layers, off-centre track ends)"""
    x, y, r = it.shape[1], it.shape[2], it.shape[3]
    lays, off = set(), 0
    for o in sc.near((x, y, x, y), r + 1000):
        if o is it or o.net != it.net or not (set(o.layers) & set(it.layers)):
            continue
        if o.kind == "track":
            if seg_shape_dist((x, y), (x, y), o.shape) <= r:
                lays.add(o.layers[0])
                if (o.shape[1], o.shape[2]) != (x, y) and (o.shape[3], o.shape[4]) != (x, y):
                    off += 1
        elif o.kind in ("pad", "gfx"):
            if seg_shape_dist((x, y), (x, y), o.shape) <= r:
                lays.add(o.layers[0])
        elif o.kind == "via":
            if math.hypot(o.shape[1] - x, o.shape[2] - y) <= r + o.shape[3]:
                lays.update(set(o.layers) & set(it.layers))
    from shapely.geometry import Point
    pt = Point(x, y)
    for z in zones.zs:
        if z["nid"] != it.net:
            continue
        for L in z["lays"]:
            if L not in it.layers or L in lays:
                continue
            for g, _fl in zones.saved(z, L):
                if not g.is_empty and g.distance(pt) <= r:
                    lays.add(L)
                    break
    return lays, off


def r2_try(ctx, ii, isl, cuts, rec):
    sc, zones, R = ctx.sc, ctx.zones, ctx.R
    L = isl["layer"]
    z = zones.by_uuid[isl["zone"]]
    tried = set()
    for it in cuts:
        if it.kind != "track":
            continue
        if ctx.left("R2", ii) <= 0:
            rec.append({"tool": "R2", "why": "cap"})
            return None
        chain, anchors = hop_of(ctx, it)
        if chain is None:
            rec.append({"tool": "R2", "cutter": it.ident, "why": anchors})
            continue
        key = tuple(sorted(t.ident for t in chain))
        if key in tried:
            continue
        tried.add(key)
        r = {"tool": "R2", "cutter": it.ident, "hop": [t.ident for t in chain], "anchors": [[p[0], p[1], k] for p, k in anchors]}
        if not all(ctx.movable(t) for t in chain):
            r["why"] = "hop not movable"
            rec.append(r)
            continue
        if not all(on_grid(p) for p, _k in anchors):
            r["why"] = "anchor off the grid"
            rec.append(r)
            continue
        net = it.net
        dels = [t.ident for t in chain]
        hop_box = (min(t.bb[0] for t in chain), min(t.bb[1] for t in chain), max(t.bb[2] for t in chain),
                   max(t.bb[3] for t in chain))
        old_len = sum(math.hypot(t.shape[3] - t.shape[1], t.shape[4] - t.shape[2]) for t in chain)
        r["old_len_nm"] = int(round(old_len))
        # pre-test: removal alone frees the island
        cured, fresh, added = ctx.whatif("R2", ii, dels, [], [], {L: [isl["geom"].bounds, hop_box]}, (L, isl["geom"]))
        ctx.undo(dels, added)
        r["removal_frees"] = bool(cured)
        if not cured:
            rec.append(r)
            continue
        vr = R.via(net)
        lays = [l for l in range(R.n) if ctx.b["layers"][l]["role"] == "S" and R.track(net, l) is not None]
        if L not in lays:
            r["why"] = "island layer not a signal layer"
            rec.append(r)
            continue
        Wg = win_box([hop_box], R2_WIN)
        ng = NodeGrid(*Wg.bounds)
        (pa, ka), (pb, kb) = anchors
        s, t = ng.node(pa), ng.node(pb)
        if not (ng.has(s) and ng.has(t)):
            r["why"] = "anchor outside the window"
            rec.append(r)
            continue
        sl = _anchor_layers(ctx, net, pa, ka, L) & set(lays)
        tl = _anchor_layers(ctx, net, pb, kb, L) & set(lays)
        for d in dels:
            sc.dead.add(d)
        try:
            zd = zones.desc(z, L)
            frees, width = {}, {}
            for la in lays:
                trl = R.track(net, la)
                own, hown = R.track_own(net, la, trl["pid"])
                width[la] = (int(trl["w"]), int(trl["pid"]))
                closed = zones.outline_geom(z) if la == L else None
                cc = 0
                if closed is not None:
                    me = {"cls": R.cls(net), "kinds": frozenset(("track",)), "own": own, "hown": hown, "regs": frozenset()}
                    cc = R.resolve("clearance", zd, me, L) + EXTRA
                frees[la] = track_free(sc, ng, net, la, trl["w"], own, hown, R2_MARGIN, closed=closed, closed_clr=cc)
            vfree = via_free(sc, ng, net, vr, R2_MARGIN) if vr is not None else None
            if vfree is None:
                import numpy as np
                vfree = np.zeros((ng.ny, ng.nx), dtype=bool)
            found = None
            tries = []
            for mv in range(0, R2_MAX_VIAS + 1):
                ctx.tick()
                path, why = search_ml(frees, vfree, s, t, sl, tl, max_vias=mv)
                if path is None:
                    tries.append("%d:%s" % (mv, why))
                    continue
                runs, cur = [], [path[0]]
                for nd in path[1:]:
                    if nd[0] != cur[-1][0]:
                        runs.append(cur)
                        cur = [nd]
                    else:
                        cur.append(nd)
                runs.append(cur)
                recs, vias = [], []
                for k, rn in enumerate(runs):
                    if len(rn) > 1:
                        la = rn[0][0]
                        for a, b in to_segments(ng, [(j, i) for _l, j, i in rn]):
                            recs.append(_track_rec(net, la, width[la][1], width[la][0], a, b))
                    if k < len(runs) - 1:
                        x, y = ng.xy(rn[-1][1], rn[-1][2])
                        vias.append({"net": net, "sid": R.through, "x": x, "y": y, "dia": vr["D"], "drill": vr["d"],
                                     "flags": ""})
                ok, mg, who, fails = legal_tracks(sc, net, recs)
                vok = True
                for v in vias:
                    okv, mgv, whov, fv = check_via(sc, net, v["x"], v["y"], vr)
                    vok = vok and okv
                    if not okv:
                        fails.extend(fv)
                    mg = min(mg, mgv)
                if not (ok and vok):
                    tries.append("%d:illegal %s" % (mv, [list(f) for f in fails[:2]]))
                    continue
                found = (mv, recs, vias, mg, who)
                break
        finally:
            for d in dels:
                sc.dead.discard(d)
        r["search"] = tries
        if found is None:
            rec.append(r)
            continue
        mv, recs, vias, mg, who = found
        boxes = {}
        boxes.setdefault(L, []).extend([isl["geom"].bounds, hop_box])
        for t_ in recs:
            boxes.setdefault(t_["layer"], []).append(_seg_box([(t_["a"], t_["b"])]))
        for v in vias:
            vb = (v["x"] - v["dia"] / 2.0, v["y"] - v["dia"] / 2.0, v["x"] + v["dia"] / 2.0, v["y"] + v["dia"] / 2.0)
            for la in range(R.n):
                boxes.setdefault(la, []).append(vb)
        if ctx.left("R2", ii) <= 0:
            r["why"] = "cap"
            rec.append(r)
            return None
        cured, fresh, added = ctx.whatif("R2", ii, dels, recs, vias, boxes, (L, isl["geom"]))
        anchors_ok = True
        for p, k in anchors:
            if k == "via":
                v_it = _vias_at(sc, net, p)[0]
                cl, _off = contact_layers(sc, zones, v_it)
                if len(cl) < 2:
                    anchors_ok = False
        new_len = sum(math.hypot(t_["b"][0] - t_["a"][0], t_["b"][1] - t_["a"][1]) for t_ in recs)
        r.update(new_vias=len(vias), segments=len(recs), new_len_nm=int(round(new_len)), margin_nm=int(round(mg)),
                 worst=who, cured=cured, fresh=fresh, anchors_ok=anchors_ok)
        if cured and not fresh and anchors_ok:
            ctx.accept(added)
            r["cure"] = True
            rec.append(r)
            return {"kind": "R2", "del_t": sorted(int(d[1:]) for d in dels), "del_v": [], "add_t": recs, "add_v": vias,
                    "nets": [R.nets[net]["name"]]}
        ctx.undo(dels, added)
        rec.append(r)
    return None


# V ------------------------------------------------------------
def v_pass(ctx, rec):
    """the via_dangling vias of ours that touch own-net copper on one layer only -> ops"""
    sc, zones, R = ctx.sc, ctx.zones, ctx.R
    ops = []
    for u in drc_vd_uuids(ctx.drc):
        r = {"tool": "V", "uuid": u}
        rec.append(r)
        pv = ctx.pcb["vias"].get(u)
        if pv is None:
            r["why"] = "uuid not a via of the board"
            continue
        nid = R.byname.get(ctx.pcb["nets"].get(pv["net"], ""), 0)
        cand = [it for it in sc.near((pv["x"], pv["y"], pv["x"], pv["y"]), 0.0)
                if it.kind == "via" and it.net == nid and (it.shape[1], it.shape[2]) == (pv["x"], pv["y"])]
        if len(cand) != 1:
            r["why"] = "%d routes vias at the point" % len(cand)
            continue
        it = cand[0]
        r["via"] = it.ident
        if not ctx.movable(it):
            r["why"] = "not movable"
            continue
        lays, off = contact_layers(sc, zones, it)
        r["contact_layers"] = sorted(lays)
        if len(lays) > 1:
            r["why"] = "own-net copper on two layers"
            continue
        if off:
            r["why"] = "a track meets the land off centre"
            continue
        if ctx.left("V", None) <= 0:
            r["why"] = "cap"
            break
        vb = it.bb
        boxes = {la: [vb] for la in sorted(set(range(it.hdesc[0], it.hdesc[1] + 1)))}
        cured, fresh, added = ctx.whatif("V", None, [it.ident], [], [], boxes, None)
        r["fresh"] = fresh
        if fresh:
            ctx.undo([it.ident], added)
            r["why"] = "new dead piece"
            continue
        ctx.accept(added)
        r["cure"] = True
        ops.append({"kind": "V", "del_t": [], "del_v": [int(it.ident[1:])], "add_t": [], "add_v": [],
                    "nets": [R.nets[nid]["name"]], "island": None, "area": 0.0})
    return ops


def plan(board, routes, pcb, drc, min_conn=0, deadline=None, clock=time.time):
    """the plan for the standing sign-off's islands and dangling vias (deterministic; no timing inside) ->
    {ops, islands, skipped, counts, wall_bound}"""
    out = {"ops": [], "islands": [], "skipped": [], "counts": {}, "wall_bound": False}
    try:
        ctx = Ctx(board, routes, pcb, drc, min_conn, deadline, clock)
        isls, skipped = island_list(ctx.zones, drc)
        out["skipped"] = skipped
        for ii, isl in enumerate(isls):
            ctx.tick()
            r = {"index": ii, "zone": isl["zone"], "layer": isl["layer"], "how": isl["how"], "area_mm2": isl["area"],
                 "box": isl["box"], "tools": []}
            out["islands"].append(r)
            if len(out["ops"]) >= MAX_OPS:
                r["why"] = "op cap"
                continue
            ok, chk = self_check(ctx.sc, ctx.zones, isl)
            r["self_check"] = chk
            if not ok:
                r["why"] = "replica mismatch"
                continue
            cuts, fixed = find_cutters(ctx, isl)
            r["cutters"] = [c.ident for c in cuts]
            r["fixed"] = fixed
            op = None
            try:
                op = r1_try(ctx, ii, isl, cuts, r["tools"])
            except CapOut:
                r["tools"].append({"tool": "R1", "why": "cap"})
            if op is None:
                try:
                    op = s_try(ctx, ii, isl, r["tools"])
                except CapOut:
                    r["tools"].append({"tool": "S", "why": "cap"})
            if op is None:
                cuts, fixed = find_cutters(ctx, isl)
                try:
                    op = r2_try(ctx, ii, isl, cuts, r["tools"])
                except CapOut:
                    r["tools"].append({"tool": "R2", "why": "cap"})
            if op is None:
                r["why"] = "no cure"
                continue
            op.update(island=ii, zone=isl["zone"], layer=isl["layer"], area=isl["area"])
            r["cure"] = op["kind"]
            out["ops"].append(op)
        if isls or out["skipped"]:
            vrec = []
            out["vias"] = vrec
            try:
                out["ops"].extend(v_pass(ctx, vrec)[:max(0, MAX_OPS - len(out["ops"]))])
            except CapOut:
                vrec.append({"tool": "V", "why": "cap"})
        out["counts"] = {"what_ifs": dict(ctx.n_board), "ops": len(out["ops"]),
                         "by_kind": {k: sum(1 for o in out["ops"] if o["kind"] == k) for k in ("R1", "S", "R2", "V")}}
    except Deadline:
        return {"ops": [], "islands": out["islands"], "skipped": out["skipped"], "counts": {}, "wall_bound": True}
    return json.loads(json.dumps(out))
