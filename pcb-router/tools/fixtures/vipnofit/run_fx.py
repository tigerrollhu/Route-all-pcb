"""FX-VIPNOFIT: the judge's via-in-pad no-fit list (user ruling 11-20: 只在放不下时允许; the one definition is
design\\VIP_NOFIT_RULE_20261120.md) against expected.json: tools/vip_nofit.py (sections 1-4: the test, the DRU
reach, the gate, the list record), its section 5 helpers (router_list, list_match), and tools/fab_floor.py's
section 5 (via_in_pad's nofit exemption on stand-in board objects, the cost columns, main's wiring).
Light: no KiCad, no pcbr.

  venv python -B -I tools/fixtures/vipnofit/run_fx.py [--router <router py dir>] [--work DIR]
--router: the router's py dir (read only) whose ingest.py gives the constants (FAB_VIA_*, FAB_FLOOR_BGA_NM,
designer_unset, via_min_padstack); default <repo>/router/py.
"""
import importlib.util
import inspect
import json
import math
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
TOOLS = os.path.join(ROOT, "tools")
RESULTS = []
LABEL = "requires filled via-in-pad (POFV)"


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def sub(d, keys):
    return {k: d.get(k) for k in keys} if isinstance(d, dict) else d


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main(argv):
    router = argv[argv.index("--router") + 1] if "--router" in argv else os.path.join(ROOT, "router", "py")
    work = argv[argv.index("--work") + 1] if "--work" in argv else tempfile.mkdtemp(prefix="fx_vipnofit_")
    os.makedirs(work, exist_ok=True)
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    sys.path.insert(0, router)
    sys.path.insert(0, TOOLS)
    import ingest   # the real constants (read only)
    import kpcb_lite
    V = load("vip_nofit", os.path.join(TOOLS, "vip_nofit.py"))
    sys.modules["vip_nofit"] = V

    def pad(x, y, shape="circle", w=400000, h=None, a=0.0, net=0, netname="", num="1", rratio=0.25):
        p = kpcb_lite.Pad()
        p.num, p.kind, p.shape = num, "smd", shape
        p.x, p.y, p.a, p.w, p.h = x, y, a, w, (w if h is None else h)
        p.ox = p.oy = 0.0
        p.layers = ["F.Cu", "F.Paste", "F.Mask"]
        p.net, p.netname = net, netname
        p.rratio, p.delta, p.anchor, p.prims = rratio, (0, 0), "rect", []
        p.paste_margin = p.paste_ratio = p.zone_connect = None
        p.props, p.fp, p.uuid = [], None, None
        return p

    def grid_pads(n, m, px, py, x0=0, y0=0, keep=None, **kw):
        out = []
        for i in range(n):
            for j in range(m):
                if keep is None or keep(i, j):
                    k = len(out) + 1
                    out.append(pad(x0 + i * px, y0 + j * py, net=k, netname="N%d" % k, num=str(k), **kw))
        return out

    def rec(pads, pitch, D, d, c, h=0, extra=None):
        return V.array_record("U1", pads, "F.Cu", pitch, None, [{"dia": D, "drill": d, "source": "t"}], c, h, "t", "t")

    G = exp["geometry"]
    K = ("nofit", "margin_nm", "binding", "cells")

    def geo(key, r):
        want = G[key]
        case("geometry: " + key, {k: r.get(k) for k in want}, want)
    geo("0.8 mm pitch, round 0.40 mm pads, via 400/200, c 100 um: fits by 65685 nm (copper)",
        rec(grid_pads(4, 4, 800000, 800000), [800000, 800000], 400000, 200000, 100000))
    geo("0.5 mm pitch, the same pads and via: no fit, -146447 nm",
        rec(grid_pads(4, 4, 500000, 500000), [500000, 500000], 400000, 200000, 100000))
    geo("0.6 x 0.8 mm cell, round 0.40 mm pads, via 400/200, c 100 um: margin exactly 0 fits",
        rec(grid_pads(3, 3, 600000, 800000), [600000, 800000], 400000, 200000, 100000))
    geo("hole margin binds: 0.8 pitch, 0.40 pads, via 300/250, c 50 um, h 200 um: +40685 hole",
        rec(grid_pads(3, 3, 800000, 800000), [800000, 800000], 300000, 250000, 50000, 200000))
    geo("hole margin binds to no fit: h 300 um: -59315 hole",
        rec(grid_pads(3, 3, 800000, 800000), [800000, 800000], 300000, 250000, 50000, 300000))
    geo("rect 0.40 x 0.40 pads at 0.8 pitch, via 400/200, c 100 um: -17157.3, read -17158 (the corner; A7 rounds down)",
        rec(grid_pads(3, 3, 800000, 800000, shape="rect"), [800000, 800000], 400000, 200000, 100000))
    geo("roundrect 0.40 x 0.40 (rratio 0.25) pads: +24264",
        rec(grid_pads(3, 3, 800000, 800000, shape="roundrect"), [800000, 800000], 400000, 200000, 100000))
    geo("rect 0.60 x 0.20 pads at 0 deg, via 400/200, c 100 um: +16227.8, read +16227 (A7 rounds down)",
        rec(grid_pads(3, 3, 800000, 800000, shape="rect", w=600000, h=200000), [800000, 800000], 400000, 200000,
            100000))
    geo("the same pads rotated 45 deg: -34315 (two pads point at the site)",
        rec(grid_pads(3, 3, 800000, 800000, shape="rect", w=600000, h=200000, a=45.0), [800000, 800000], 400000,
            200000, 100000))
    geo("a depopulated grid (checkerboard) has no full cell: never on the list",
        rec(grid_pads(4, 4, 800000, 800000, keep=lambda i, j: (i + j) % 2 == 0), [800000, 800000], 400000,
            200000, 100000))
    geo("one row of balls: no cell, never on the list",
        rec(grid_pads(6, 1, 800000, 800000), [800000, 800000], 400000, 200000, 100000))
    pc = grid_pads(4, 4, 800000, 800000) + [pad(1200000, 1200000, w=300000, net=99, netname="C", num="99")]
    r_off = rec(pc, [800000, 800000], 400000, 200000, 100000)
    cells = V.site_table(pc, [800000, 800000])[0]
    mid = [t for t in cells if (t[0], t[1]) == (1, 1)]
    r_off["off_grid_pad_in_test"] = bool(mid) and mid[0][3] == 0 and mid[0][4].num == "99"
    geo("a pad off the grid (a centre pad) counts in the test: the site inside it has dist 0", r_off)

    # the fab gate: a copy of ingest.via_min_padstack with its constants
    GT = exp["gate"]
    ins = [(300000, 400000, 100000), (0, 0, 0), (100000, 450000, 125000), (200000, 350000, 30000), (149999, 0, 0),
           (50000, 0, 0)]
    case("gate: same as ingest.via_min_padstack", all(V.min_padstack(*x)[:2] == ingest.via_min_padstack(*x)[:2]
                                                      for x in ins),
         GT["min_padstack = ingest.via_min_padstack on (300000, 400000, 100000), (0, 0, 0), (100000, 450000, 125000), "
            "(200000, 350000, 30000), (149999, 0, 0), (50000, 0, 0)"])
    case("gate: HDI-only", list(V.min_padstack(100000, 450000, 125000)[:2]), GT["drill 100 um: HDI-only, dropped"])
    case("gate: unset", list(V.min_padstack(0, 0, 0)[:2]), GT["drill 0: unset, 150 um; annular 0: 50 um -> 250/150"])

    # board_table: rules, areas, classes
    D_ = exp["dru"]

    class KB(object):
        def __init__(self, fps, zones=()):
            self.fps = [{"ref": r, "pads": ps} for r, ps in fps]
            self.pads = [p for _, ps in fps for p in ps]
            self.zones = list(zones)

    def ring(x0, y0, x1, y1):
        return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]

    def region(ref, pads, pitch):
        xs, ys = [p.sx() for p in pads], [p.sy() for p in pads]
        bb = ring(min(xs) - pitch[0] // 2, min(ys) - pitch[1] // 2, max(xs) + pitch[0] // 2, max(ys) + pitch[1] // 2)
        return {"ref": ref, "box": ring(bb[0][0] - 500000, bb[0][1] - 500000, bb[2][0] + 500000, bb[2][1] + 500000),
                "ball_box": bb, "pitch_nm": list(pitch)}

    def report(regions, net_class=None, clr=None, fab_via=None):
        return {"fab_bga_regions": regions, "fab_via": fab_via or {},
                "fab_rule": {"net_class": net_class or {}, "class_clearance_nm": clr or {"Default": 100000},
                             "implausible_settings": False}, "impedance": {"pairs": []}}

    def by_ref(t, ref):
        for r in t["list"] + t["fit"]:
            if r["ref"] == ref:
                return r
        return {"error": t["errors"]}

    def dsub(r, want):
        out = {}
        for k in want:
            if k == "via":
                out[k] = [r["via"]["dia_nm"], r["via"]["drill_nm"]] if r.get("via") else None
            elif k == "via_source":
                out[k] = (r.get("via") or {}).get("source")
            else:
                out[k] = r.get(k)
        return out

    # H01-like: the area rule lowers the via minimum (and the clearance) inside the area only
    u1 = grid_pads(4, 4, 800000, 800000, w=450000)
    u2 = grid_pads(4, 4, 800000, 800000, x0=20000000, w=450000)
    for p in u2:
        p.net += 100
        p.netname = "M%d" % p.net
    h01 = V.parse_dru('(version 1)\n# comment\n(rule "clearance_under_fpga"\n (constraint clearance (min 0.1mm) )\n'
                      ' (constraint hole_size (min 0.2mm) )\n (constraint via_diameter (min 0.4mm) )\n'
                      ' (condition "A.intersectsArea(\'underFPGA\') || A.intersectsArea(\'underDDR\')" )\n)\n')
    rep = report([region("U1", u1, (800000, 800000)), region("U2", u2, (800000, 800000))],
                 clr={"Default": 125000},
                 fab_via={"Default": {"rule": [600000, 300000], "rule_padstacks": [[400000, 200000], [600000, 300000]]}})
    setup = {"drill": 300000, "dia": 400000, "annular": 100000, "hole_clearance": 0, "source": {}}
    areas = {"underFPGA": [[(-1000000, -1000000), (4000000, -1000000), (4000000, 4000000), (-1000000, 4000000)]],
             "underDDR": [[(50000000, 0), (60000000, 0), (60000000, 9000000), (50000000, 9000000)]]}
    t = V.board_table(KB([("U1", u1), ("U2", u2)]), rep, setup, h01, areas, {})
    w1 = D_["H01-like area rule inside the area: 400/200 from the DRU, c 100 um (the rule), fits +40685"]
    case("dru: H01 inside", dsub(by_ref(t, "U1"), w1), w1)
    w2 = D_["H01-like area rule, array outside the area: board minimum 500/300, c 125 um, no fit -34315"]
    case("dru: H01 outside", dsub(by_ref(t, "U2"), w2), w2)
    case("dru: H01 outside drops the area's padstack",
         all((c_["dia_nm"], c_["drill_nm"]) != (400000, 200000) for c_ in by_ref(t, "U2").get("candidates") or [])
         and t["refs"] == ["U2"],
         D_["the area's rule_padstacks entry 400/200 is dropped outside the area (rule plainly excluded)"])

    # 0.5 pitch, 0.25 pads, 300/150: the clearance decides
    def fine(rules_txt, net_class=None, clr=None, zones=(), extra_pads=None, setup_=None):
        ps = grid_pads(4, 4, 500000, 500000, w=250000)
        if extra_pads:
            extra_pads(ps)
        rp = report([region("U3", ps, (500000, 500000))], net_class=net_class, clr=clr,
                    fab_via={k: {"rule": [300000, 150000], "rule_padstacks": [[300000, 150000]]}
                             for k in (set((net_class or {}).values()) | {"Default"})})
        st_ = setup_ or {"drill": 150000, "dia": 300000, "annular": 75000, "hole_clearance": 0, "source": {}}
        tb = V.board_table(KB([("U3", ps)], zones), rp, st_, V.parse_dru(rules_txt), {}, {})
        return by_ref(tb, "U3"), tb

    def dru_case(key, txt, **kw):
        r, _ = fine(txt, **kw)
        case("dru: " + key, dsub(r, D_[key]), D_[key])
        return r
    dru_case("0.5 pitch, 0.25 pads, 300/150, c 100 um: no fit -21447 (no rule)", "")
    dru_case("an unclear smaller-clearance rule (unknown property) is assumed: c 60 um, fits +18553",
             '(rule loose (constraint clearance (min 0.06mm)) (condition "A.Reference == \'U3\'"))')
    dru_case("an unclear larger-clearance rule is not used: c stays 100 um",
             '(rule tight (constraint clearance (min 0.3mm)) (condition "A.memberOfGroup(\'g\')"))')
    dru_case("a net-class condition matching no signal net is plainly excluded: c 100 um",
             '(rule hs (constraint clearance (min 0.06mm)) (condition "A.NetClass == \'HS\'"))')
    dru_case("a layer clause without the ball layer (inner) is plainly excluded: c 100 um",
             '(rule inner (layer inner) (constraint clearance (min 0.06mm)) (condition "A.Type == \'Via\'"))')
    allhs = {"N%d" % k: "HS,Default" for k in range(1, 17)}
    dru_case("a composite class 'HS,Default' against A.NetClass == 'HS': unclear, the smaller value assumed: c 60 um",
             '(rule hs (constraint clearance (min 0.06mm)) (condition "A.NetClass == \'HS\'"))', net_class=allhs,
             clr={"Default": 100000, "HS,Default": 100000})
    dru_case("hasNetclass('HS') on 'HS,Default' matches: a larger value is used, c 150 um",
             '(rule hs (constraint clearance (min 0.15mm)) (condition "A.hasNetclass(\'HS\')"))', net_class=allhs,
             clr={"Default": 100000, "HS,Default": 100000})
    dru_case("a plainly matching unmakeable clearance (0.03 mm) becomes FAB_FLOOR_BGA_NM 76200: fits +2353",
             '(rule tiny (constraint clearance (min 0.03mm)) (condition "A.Type == \'Via\'"))')
    dru_case("the later of two matching rules wins (file order): 0.2 mm then 0.06 mm -> 60 um",
             '(rule a (constraint clearance (min 0.2mm)) (condition "A.Type == \'Via\'"))\n'
             '(rule b (constraint clearance (min 0.06mm)) (condition "A.Type == \'Via\'"))')

    def pwr(ps):   # one ball on a zone net of class PWR (not a signal net)
        ps[0].net, ps[0].netname = 500, "VCC"
    dru_case("two-sided condition A.NetClass == 'PWR' && B.NetClass == 'Default': the pair (signal Default, PWR ball) "
             "takes 0.06 mm -> c 60 um",
             '(rule p (constraint clearance (min 0.06mm)) (condition "A.NetClass == \'PWR\' && B.NetClass == \'Default\'"))',
             net_class={"VCC": "PWR"}, clr={"Default": 100000, "PWR": 100000}, zones=[{"net": 500}], extra_pads=pwr)
    st_p = {"drill": 150000, "dia": 300000, "annular": 75000, "hole_clearance": 0, "source": {}}
    all_x = {"N%d" % k: "100ohm_ext" for k in range(1, 17)}
    dru_case("project classes: a class the project does not define takes the project's Default (H11-like: S0 100 um, "
             "project Default 0.2 mm) -> c 200 um, no fit -121447", "", net_class=all_x,
             clr={"Default": 100000, "100ohm_ext": 100000},
             setup_=dict(st_p, classes={"Default": {"clearance": 200000, "priority": None}}, min_clearance=0))
    dru_case("project classes: the board minimum clearance 0.125 mm floors a class at 0.1 mm -> c 125 um, -46447", "",
             setup_=dict(st_p, classes={"Default": {"clearance": 100000, "priority": None}}, min_clearance=125000))
    dru_case("project classes: composite 'HS,Default' takes HS (it sets a clearance; Default is the fallback) -> c 60 "
             "um, fits +18553", "", net_class=allhs, clr={"Default": 100000, "HS,Default": 100000},
             setup_=dict(st_p, classes={"HS": {"clearance": 60000, "priority": 0},
                                        "Default": {"clearance": 150000, "priority": None}}, min_clearance=0))
    r_h, _ = fine('(rule "Via IPI" (constraint hole_clearance (min 0.3mm)) (condition "(A.Type == \'Via\')"))',
                  setup_={"drill": 150000, "dia": 300000, "annular": 75000, "hole_clearance": 100000, "source": {}})
    kh = "a DRU hole_clearance rule on vias (A.Type == 'Via') sets h"
    case("dru: " + kh, dsub(r_h, D_[kh]), D_[kh])
    ps = grid_pads(4, 4, 500000, 500000, w=250000)
    tb = V.board_table(KB([("U3", ps)]), report([region("U3", ps, (500000, 500000))]),
                       {"drill": 100000, "dia": 300000, "annular": 75000, "hole_clearance": 0, "source": {}}, [], {}, {})
    kn = "no candidate at all (minimum HDI-only, no class padstack): no fit, source HDI-only dropped"
    case("dru: " + kn, dsub(by_ref(tb, "U3"), D_[kn]), D_[kn])
    # a footprint at 90 deg, read from a board file by kpcb_lite (footprint placement, board-frame pitch)
    lines = ['(kicad_pcb (version 20240108) (generator "fx")', ' (layers (0 "F.Cu" signal) (31 "B.Cu" signal))',
             ' (net 0 "")']
    for k in range(1, 10):
        lines.append(' (net %d "Q%d")' % (k, k))
    lines.append(' (footprint "fx:BGA9" (layer "F.Cu") (at 50 50 90) (property "Reference" "U9")')
    k = 0
    for lx in (-0.8, 0.0, 0.8):
        for ly in (-0.65, 0.0, 0.65):
            k += 1
            lines.append('  (pad "%d" smd circle (at %g %g 90) (size 0.35 0.35) (layers "F.Cu" "F.Paste" "F.Mask") '
                         '(net %d "Q%d"))' % (k, lx, ly, k, k))
    lines += [" )", ")"]
    bf = os.path.join(work, "bga9.kicad_pcb")
    with open(bf, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    kb = kpcb_lite.Board(bf)
    pads9 = [p for p in kb.pads if p.fp["ref"] == "U9"]
    reg9 = region("U9", pads9, (650000, 800000))
    t9 = V.board_table(kb, report([reg9], fab_via={"Default": {"rule": [400000, 200000], "rule_padstacks": [[400000, 200000]]}}),
                       {"drill": 200000, "dia": 400000, "annular": 100000, "hole_clearance": 0, "source": {}}, [], {}, {})
    k9 = "a footprint at 90 deg read from a .kicad_pcb by kpcb_lite: board-frame pitch [650000, 800000], 4 cells, +40388"
    r9 = dict(by_ref(t9, "U9"), refs=t9["refs"])
    case("dru: " + k9, dsub(r9, D_[k9]), D_[k9])

    def s0_box(ox, oy, us, vs, pitch, deg):
        """ingest.pin_arrays' ball box: the footprint-frame ball box (u, v ball offsets +- half a pitch), rotated onto
        the board; at a multiple of 90 degrees the board-axis box rounded outward."""
        u0, v0 = min(us) - pitch[0] / 2.0, min(vs) - pitch[1] / 2.0
        u1, v1 = max(us) + pitch[0] / 2.0, max(vs) + pitch[1] / 2.0
        ca, sa = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        cs = [(ox + u * ca - v * sa, oy + u * sa + v * ca) for u, v in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))]
        if deg % 90 == 0:
            X0, Y0 = int(math.floor(min(c_[0] for c_ in cs))), int(math.floor(min(c_[1] for c_ in cs)))
            X1, Y1 = int(math.ceil(max(c_[0] for c_ in cs))), int(math.ceil(max(c_[1] for c_ in cs)))
            return ring(X0, Y0, X1, Y1)
        return [[int(round(x)), int(round(y))] for x, y in cs]
    fv9 = {"Default": {"rule": [400000, 200000], "rule_padstacks": [[400000, 200000]]}}
    st9 = {"drill": 200000, "dia": 400000, "annular": 100000, "hole_clearance": 0, "source": {}}
    # S0's convention: pitch_nm in the footprint frame (u = the footprint's x: 0.8 mm), the box on board axes
    reg9s = {"ref": "U9", "box": reg9["box"], "pitch_nm": [800000, 650000],
             "ball_box": s0_box(50000000, 50000000, [-800000, 0, 800000], [-650000, 0, 650000], (800000, 650000), 90)}
    t9s = V.board_table(kb, report([reg9s], fab_via=fv9), st9, [], {}, {})
    k9s = ("the same footprint with S0's footprint-frame pitch [800000, 650000] and its axis box: the swapped frame "
           "snaps all 9 balls, 4 cells, +40388")
    case("dru: " + k9s, dsub(dict(by_ref(t9s, "U9"), refs=t9s["refs"]), D_[k9s]), D_[k9s])
    # a footprint at 30 deg: S0's ball box is the rotated footprint-frame box
    th = math.radians(30.0)
    p30, us_, vs_ = [], [], []
    for i in range(4):
        for j in range(4):
            u_, v_ = i * 800000, j * 650000
            us_.append(u_)
            vs_.append(v_)
            k = len(p30) + 1
            p30.append(pad(7000000 + u_ * math.cos(th) - v_ * math.sin(th), 3000000 + u_ * math.sin(th) + v_ * math.cos(th),
                           w=350000, net=k, netname="R%d" % k, num=str(k)))
    reg30 = {"ref": "U30", "box": ring(0, 0, 20000000, 20000000), "pitch_nm": [800000, 650000],
             "ball_box": s0_box(7000000, 3000000, us_, vs_, (800000, 650000), 30.0)}
    t30 = V.board_table(KB([("U30", p30)]), report([reg30], fab_via=fv9), st9, [], {}, {})
    k30 = "a 4 x 4 package at 30 deg (footprint-frame pitch [800000, 650000], S0's rotated ball box): 16 balls, 9 cells, +40388"
    case("dru: " + k30, dsub(dict(by_ref(t30, "U30"), refs=t30["refs"]), D_[k30]), D_[k30])
    # H17-like: a 5 x 5 grid at 0.65 mm with an outer column 0.45 mm off it; the ball box starts at that column
    p17 = grid_pads(5, 5, 650000, 650000, x0=1000000, y0=1000000, w=300000)
    for j in range(5):
        k = len(p17) + 1
        p17.append(pad(1000000 - 450000, 1000000 + j * 650000, w=300000, net=k, netname="N%d" % k, num=str(k)))
    t17 = V.board_table(KB([("U17", p17)]), report([region("U17", p17, (650000, 650000))], fab_via=fv9), st9, [], {}, {})
    k17 = ("an outer column 0.45 mm off a 0.65 mm grid, the ball box from that column: the lattice most balls share "
           "(25 balls, 16 cells, +9619)")
    case("dru: " + k17, dsub(dict(by_ref(t17, "U17"), refs=t17["refs"]), D_[k17]), D_[k17])
    # the spec's 11-20 night amendments A1-A7 (the Opus xhigh review of b005326 and its probes P1-P6)
    A_ = exp["amend"]

    def acase(key, got):
        case("amend: " + key, got, A_[key])
    FV8 = {"Default": {"rule": [600000, 300000], "rule_padstacks": [[600000, 300000]]}}
    ST8 = {"drill": 200000, "dia": 400000, "annular": 100000, "hole_clearance": 0, "min_clearance": 0, "source": {},
           "classes": {}}
    p8 = grid_pads(4, 4, 800000, 800000)
    K8 = ["nofit", "margin_nm", "via", "via_source", "clearance_nm"]

    def t8(rules_txt="", ps=None, setup_=None, fv=None, areas_=None, complete=False, kb_=None, regs=None, **kw):
        ps = ps or p8
        return V.board_table(kb_ or KB([("U1", ps)]),
                             report(regs or [region("U1", ps, (800000, 800000))], fab_via=fv or FV8, **kw),
                             setup_ or ST8, V.parse_dru(rules_txt), areas_ or {}, {}, areas_complete=complete)
    acase("A5 (P1b): an unclear hole_size min 0.1 mm, HDI-only after the gate, is not used: the board minimum 400/200 "
          "fits +65685", dsub(by_ref(t8('(rule hdi (constraint hole_size (min 0.1mm)) (condition '
                                        '"A.memberOfGroup(\'hdi\')"))'), "U1"), K8))
    acase("A5 (P1c): the same rule naming an area the board does not have (every named area read): plainly "
          "excluded, +65685",
          dsub(by_ref(t8('(rule hdi (constraint hole_size (min 0.1mm)) (condition "A.insideArea(\'NoSuchArea\')"))',
                         complete=True), "U1"), K8))
    st_h = dict(ST8, drill=100000)
    fv_h = {"Default": {"rule": [900000, 500000], "rule_padstacks": [[900000, 500000]]}}
    acase("A5 mirror, without a rule: the board minimum drill 0.1 mm is HDI-only (dropped); the class padstack "
          "900/500 misses by 184315", dsub(by_ref(t8(setup_=st_h, fv=fv_h), "U1"), K8))
    acase("A5 mirror: an unclear hole_size min 0.2 mm rescues the dropped minimum: 400/200 fits +65685",
          dsub(by_ref(t8('(rule std (constraint hole_size (min 0.2mm)) (condition "A.memberOfGroup(\'g\')"))',
                         setup_=st_h, fv=fv_h), "U1"), K8))
    p_nonet = grid_pads(4, 4, 800000, 800000)
    for p in p_nonet:
        p.net, p.netname = 0, ""
    acase("A3 (P2): a BGA whose balls carry no net: the Default class padstack and the board minimum are candidates, "
          "c from two no-net balls (Default 100 um): fits +65685", dsub(by_ref(t8(ps=p_nonet), "U1"), K8))
    p7 = grid_pads(4, 4, 700000, 700000)
    nc7 = {"N%d" % k: ("FINE" if k <= 8 else "Default") for k in range(1, 17)}
    fv7 = {"Default": {"rule": [400000, 200000], "rule_padstacks": [[400000, 200000]]},
           "FINE": {"rule": [400000, 200000], "rule_padstacks": [[400000, 200000]]}}
    r7a = by_ref(t8(ps=p7, fv=fv7, regs=[region("U1", p7, (700000, 700000))], net_class=nc7,
                    clr={"Default": 150000, "FINE": 60000}), "U1")
    r7b = by_ref(t8(ps=p7, fv=fv7, regs=[region("U1", p7, (700000, 700000))], net_class=nc7,
                    clr={"Default": 150000, "FINE": 60000},
                    kb_=KB([("U1", p7)], zones=[{"net": k} for k in range(1, 9)])), "U1")
    acase("A3 (P3): copper zones are never read: with or without zones on N1..N8 (class FINE 60 um) c = 60 um, fits "
          "+34974", {"no_zones": dsub(r7a, K8), "zones": dsub(r7b, K8)})
    pa = grid_pads(4, 4, 500000, 500000, w=300000)
    pb = grid_pads(4, 4, 1000000, 1000000, x0=30000000)
    for p in pb:
        p.net += 100
        p.netname = "M%d" % p.net
    t_dup = t8(kb_=KB([("U1", pa), ("U1", pb)]), regs=[region("U1", pa, (500000, 500000)),
                                                       region("U1", pb, (1000000, 1000000))])
    acase("A6 (P4): two footprints with the reference U1, one no-fit: the list is not computed, nothing exempt",
          {"refs": t_dup["refs"], "not_computed": bool(t_dup["errors"]),
           "error_A6": any("A6" in e for e in t_dup["errors"]),
           "exempt": V.list_match(t_dup, {"switch": True, "mode": "nofit", "refs": ["U1"], "records": None})["exempt"]})
    r5 = V.parse_dru('(rule x (constraint clearance (min 0.3mm)) (condition "A.existsOnLayer(\'In7.Cu\')"))')
    R5 = V.Rules(r5)
    got5 = {}
    for n_ in (2, 4, 10):
        cu_ = ["F.Cu"] + ["In%d.Cu" % k for k in range(1, n_ - 1)] + ["B.Cu"]
        ctx5 = {"areas": {}, "courtyards": {}, "ball_layer": "F.Cu", "at": (0, 0), "cu_layers": cu_}
        got5["%d layers" % n_] = R5.match(r5[0], V.Item("via", "N1"), V.Item("pad", "N2"), ctx5)
    acase("A5 (P5): existsOnLayer('In7.Cu') never matches on a board without In7.Cu", got5)
    p27 = grid_pads(4, 4, 500000, 500000, w=270000)
    fv27 = {"Default": {"rule": [300000, 150000], "rule_padstacks": [[300000, 150000]]}}
    st27 = {"drill": 150000, "dia": 300000, "annular": 75000, "hole_clearance": 0, "min_clearance": 0, "source": {},
            "classes": {}}

    def t27(txt, ps=None, setup_=None):
        ps = ps or p27
        return by_ref(V.board_table(KB([("U6", ps)]), report([region("U6", ps, (500000, 500000))], clr={"Default": 60000},
                                                             fab_via=fv27), setup_ or st27, V.parse_dru(txt), {}, {}), "U6")
    acase("A5 (P6e): an unclear unmakeable clearance 0.03 mm (76.2 um after designer_unset) does not replace the class "
          "60 um: 0.27 mm pads fit +8553",
          dsub(t27('(rule tiny (constraint clearance (min 0.03mm)) (condition "A.memberOfGroup(\'g\')"))'), K8))
    acase("A5 (P6f): a plainly matching 0.03 mm rule is used, 76.2 um after designer_unset: no fit -7647",
          dsub(t27('(rule tiny (constraint clearance (min 0.03mm)) (condition "A.Type == \'Via\'"))'), K8))
    p_ov = grid_pads(4, 4, 500000, 500000, w=250000)
    for p in p_ov:
        p.fp = {"clearance": 60000}
    acase("A4: a footprint local clearance override 0.06 mm on a class 100 um package: c = 60 um (local clearance "
          "override), 0.25 mm pads fit +18553",
          dsub(by_ref(V.board_table(KB([("U6", p_ov)]), report([region("U6", p_ov, (500000, 500000))],
                                                              fab_via=fv27), st27, [], {}, {}), "U6"), K8))
    acase("A4: the same override under a board minimum clearance 0.08 mm: c = 80 um, no fit -1447",
          dsub(by_ref(V.board_table(KB([("U6", p_ov)]), report([region("U6", p_ov, (500000, 500000))], fab_via=fv27),
                                    dict(st27, min_clearance=80000), [], {}, {}), "U6"), K8))
    p_ov2 = grid_pads(4, 4, 500000, 500000, w=250000)
    for p in p_ov2:
        p.fp = {"clearance": 200000}
        p.clearance = 60000
    acase("A4: a pad's own override (0.06 mm) wins over its footprint's (0.2 mm), and over a matching DRU rule: c = "
          "60 um, +18553",
          dsub(by_ref(V.board_table(KB([("U6", p_ov2)]), report([region("U6", p_ov2, (500000, 500000))], fab_via=fv27),
                                    st27, V.parse_dru('(rule t (constraint clearance (min 0.2mm)) (condition '
                                                      '"A.Type == \'Via\'"))'), {}, {}), "U6"), K8))
    holed = {"underFPGA": [{"outline": [(-5000000, -5000000), (9000000, -5000000), (9000000, 9000000),
                                        (-5000000, 9000000)],
                            "holes": [[(0, 0), (2400000, 0), (2400000, 2400000), (0, 2400000)]]}]}
    th_ = V.board_table(KB([("U1", u1)]), report([region("U1", u1, (800000, 800000))], clr={"Default": 125000},
                                                 fab_via={"Default": {"rule": [600000, 300000],
                                                                      "rule_padstacks": [[400000, 200000],
                                                                                         [600000, 300000]]}}),
                        setup, h01, holed, {}, areas_complete=True)
    acase("丙-5: a rule area whose hole holds the ball-box centre does not reach the array: board minimum 500/300, "
          "c 125 um, no fit -34315", dsub(by_ref(th_, "U1"), K8))
    acase("A7: an exact margin of 0 (dist 300000.5 nm, via 400001/200000, c 100 um) fits with margin 0",
          {k: rec(grid_pads(2, 2, 600000, 800000, w=399999), [600000, 800000], 400001, 200000, 100000).get(k)
           for k in ("nofit", "margin_nm")})
    acase("A7: margins round down to an integer nm: the rect corner case -17157.29 reads -17158",
          {k: rec(grid_pads(3, 3, 800000, 800000, shape="rect"), [800000, 800000], 400000, 200000, 100000).get(k)
           for k in ("nofit", "margin_nm")})
    p_esc = grid_pads(4, 4, 500000, 500000, w=250000)
    for p in p_esc:
        p.netname = "P%s\\\\X" % p.net           # as kpcb_lite keeps it from the file: P1\\X
    nc_esc = {"P%d\\X" % k: "FINE" for k in range(1, 17)}   # the judge report's (KiCad's) name: P1\X
    acase("a net name with a backslash (kpcb_lite keeps the file's escape) finds its class in the judge report: "
          "FINE 60 um, +18553",
          dsub(by_ref(V.board_table(KB([("U6", p_esc)]), report([region("U6", p_esc, (500000, 500000))], net_class=nc_esc,
                                                                clr={"Default": 100000, "FINE": 60000},
                                                                fab_via={"FINE": fv27["Default"], "Default": fv27["Default"]}),
                                    st27, [], {}, {}), "U6"), K8))
    # 新乙-2: a condition naming a zone inside a footprint (glue: zone_names) or a zone UUID is unclear, never false,
    # even with every board-level area read; it eases the fit (a smaller clearance is assumed) and never tightens it
    pz = grid_pads(4, 4, 500000, 500000, w=250000)
    stz = {"drill": 150000, "dia": 300000, "annular": 75000, "hole_clearance": 0, "source": {}}
    fvz = {"Default": {"rule": [300000, 150000], "rule_padstacks": [[300000, 150000]]}}

    def tz(txt, zn):
        return dsub(by_ref(V.board_table(KB([("U3", pz)]), report([region("U3", pz, (500000, 500000))], fab_via=fvz), stz,
                                         V.parse_dru(txt), {}, {}, areas_complete=True, zone_names=zn), "U3"),
                    ["nofit", "margin_nm", "clearance_nm"])
    acase("新乙-2: footprint zones and zone UUIDs are unclear: a 0.06 mm rule naming FPZONE (a footprint's zone) or a "
          "zone UUID is assumed (c 60 um, +18553); a 0.3 mm one is not used (c 100 um); without the footprint zone the "
          "name is plainly absent (c 100 um, -21447)",
          {"fp zone, 0.06": tz('(rule z (constraint clearance (min 0.06mm)) (condition "A.insideArea(\'FPZONE\')"))',
                               ["FPZONE"]),
           "uuid, 0.06": tz('(rule z (constraint clearance (min 0.06mm)) (condition '
                            '"A.intersectsArea(\'5d1f2c3a-1111-2222-3333-444455556666\')"))', []),
           "fp zone, 0.3": tz('(rule z (constraint clearance (min 0.3mm)) (condition "A.insideArea(\'FPZONE\')"))',
                              ["FPZONE"]),
           "no such zone, 0.06": tz('(rule z (constraint clearance (min 0.06mm)) (condition "A.insideArea(\'FPZONE\')"))',
                                    [])})
    # 新乙-3: every distinct unclear value counts (the earlier cap kept five): six HDI-only drills, then 0.2 mm, the
    # seventh unclear rule, rescues the dropped board minimum
    many = "\n".join('(rule r%d (constraint hole_size (min %smm)) (condition "A.memberOfGroup(\'g\')"))' % (k + 1, v)
                     for k, v in enumerate(("0.06", "0.07", "0.08", "0.09", "0.11", "0.12", "0.2")))
    acase("新乙-3: seven unclear hole_size rules, the seventh (0.2 mm) rescues the HDI-only board minimum: 400/200 fits "
          "+65685 (no value dropped)", dsub(by_ref(t8(many, setup_=st_h, fv=fv_h), "U1"), K8))
    tno =V.board_table(KB([]), {"fab_rule": {}}, setup, [], {}, {})
    case("dru: no fab_bga_regions", bool(tno["errors"]) and tno["refs"] == [],
         D_["the judge report without fab_bga_regions: not computed (an error)"])

    # section 5: router_list, list_match
    M = exp["match"]
    judge = {"refs": ["U2"], "list": [], "fit": [], "errors": []}

    def rr(switch, refs, mode="nofit", others=()):
        pk = [{"ref": r, "label": LABEL} for r in refs] + [{"ref": r, "label": "other"} for r in others]
        v = {"switch": switch, "bga_packages": pk, "fp_field": [], "board_setup": {}}
        if mode is not None:
            v["mode"] = mode
        return {"via_in_pad": v}

    def mcase(key, m):
        want = M[key]
        got = {k: m.get(k) for k in want if k != "why_starts"}
        if "why_starts" in want:
            got["why_starts"] = want["why_starts"] if str(m.get("why") or "").startswith(want["why_starts"]) else m.get("why")
        case("match: " + key, got, want)
    mcase("switch on (mode nofit), lists equal: exempt = the list", V.list_match(judge, V.router_list(rr(True, ["U2"]), LABEL)))
    mcase("router-only", V.list_match(judge, V.router_list(rr(True, ["U1", "U2"]), LABEL)))
    mcase("judge-only", V.list_match(judge, V.router_list(rr(True, []), LABEL)))
    mcase("switch off: no exemption, no check", V.list_match(judge, V.router_list(rr(False, ["U2"]), LABEL)))
    mcase("old all-BGA PCBR_VIP=1 (no mode, every BGA labelled): lists differ",
          V.list_match(judge, V.router_list(rr(True, ["U1", "U2"], mode=None), LABEL)))
    mcase("switch on and the judge's list not computed: not checked",
          V.list_match({"refs": [], "list": [], "fit": [], "errors": ["x"]}, V.router_list(rr(True, ["U2"]), LABEL)))
    case("match: labels", V.router_list(rr(True, ["U2"], others=["U7"]), LABEL)["refs"],
         M["only labelled packages are the router's list"])

    # fab_floor.via_in_pad on stand-in board objects (KiCad's API as fab_floor uses it)
    P = exp["via_in_pad"]
    pc_ = types.ModuleType("pcbnew")
    pc_.PAD_ATTRIB_SMD, pc_.PAD_ATTRIB_PTH = 1, 0
    pc_.VIATYPE_THROUGH = 3

    class Vec(object):
        def __init__(self, x, y):
            self.x, self.y = x, y
    pc_.VECTOR2I = Vec

    class BB(object):
        def __init__(self, x, y, r):
            self.b = (x - r, y - r, x + r, y + r)

        def GetLeft(self):
            return self.b[0]

        def GetTop(self):
            return self.b[1]

        def GetRight(self):
            return self.b[2]

        def GetBottom(self):
            return self.b[3]

    class SPad(object):
        def __init__(self, ref, num, x, y, r, net):
            self.ref, self.num, self.x, self.y, self.r, self.net = ref, num, x, y, r, net

        def GetAttribute(self):
            return 1

        def GetBoundingBox(self):
            return BB(self.x, self.y, self.r)

        def IsOnLayer(self, L):
            return L == 0

        def HitTest(self, v, acc=0, L=0):
            return math.hypot(v.x - self.x, v.y - self.y) <= self.r + acc

        def GetPosition(self):
            return Vec(self.x, self.y)

        def GetNumber(self):
            return self.num

        def GetNetname(self):
            return self.net

    class Uid(object):
        def __init__(self, s):
            self.s = s

        def AsString(self):
            return self.s

    class SFp(object):
        def __init__(self, ref, pads, uid=None):
            self.ref, self.pads = ref, pads
            self.m_Uuid = Uid(uid or "uuid-" + ref)

        def GetReference(self):
            return self.ref

        def Pads(self):
            return self.pads

    class SVia(object):
        def __init__(self, x, y, net, dia=400000, drill=200000):
            self.x, self.y, self.net, self.dia, self.drill = x, y, net, dia, drill

        def GetClass(self):
            return "PCB_VIA"

        def GetPosition(self):
            return Vec(self.x, self.y)

        def GetDrillValue(self):
            return self.drill

        def IsOnLayer(self, L):
            return True

        def GetWidth(self, L=None):
            return self.dia

        def FlashLayer(self, L):
            return True

        def GetNetname(self):
            return self.net

        def GetViaType(self):
            return 3

    class LS(object):
        def CuStack(self):
            return [0, 31]

    class SBoard(object):
        def __init__(self, fps, vias):
            self.fps, self.vias = fps, vias

        def GetEnabledLayers(self):
            return LS()

        def GetFootprints(self):
            return self.fps

        def GetTracks(self):
            return self.vias

        def GetLayerName(self, L):
            return {0: "F.Cu", 31: "B.Cu"}[L]

    ing = types.ModuleType("ingest")
    for k_ in ("FAB_FLOOR_NM", "FAB_FLOOR_BGA_NM", "FAB_PAIR_NECK_TOL_NM", "VIP_POFV_LABEL", "designer_unset",
               "is_neck", "neck_tol"):
        setattr(ing, k_, getattr(ingest, k_))
    names = ("kquiet", "pcbnew", "kpcb_lite", "vip_kind", "ingest")
    saved = {k_: sys.modules.get(k_) for k_ in names}
    sys.modules.update({"kquiet": types.ModuleType("kquiet"), "pcbnew": pc_, "kpcb_lite": kpcb_lite,
                        "vip_kind": types.ModuleType("vip_kind"), "ingest": ing})
    try:
        FF = load("fab_floor_fx", os.path.join(TOOLS, "fab_floor.py"))
    finally:
        for k_, v_ in saved.items():
            if v_ is not None:
                sys.modules[k_] = v_
            else:
                sys.modules.pop(k_, None)
    bga = SFp("U1", [SPad("U1", "A1", 0, 0, 200000, "S1"), SPad("U1", "A2", 800000, 0, 200000, "S2")])
    res = SFp("R5", [SPad("R5", "1", 400000, 0, 150000, "S1")])
    dcl = SFp("J2", [SPad("J2", "1", 3000000, 0, 200000, "S3")])
    v_in = SVia(0, 0, "S1")                    # in U1's A1 only
    v_mix = SVia(300000, 0, "S1", dia=300000)  # touches U1 A1 and R5 1
    v_u1_j2 = SVia(1900000, 0, "S3", dia=2400000)  # a big via over U1 A2 and J2 1

    def run(vias, st, fps=(bga, res, dcl)):
        return FF.via_in_pad(SBoard(list(fps), vias), st, None)
    base = {"pofv": [], "declared": [], "declared_all": False}
    nf_u1 = dict(base, nofit=["U1"], nofit_fps=["uuid-U1"])
    r1 = run([v_in], nf_u1)
    case("via_in_pad: listed", sub(r1, ["nofit", "pofv", "declared", "count"]), P["listed package, lists equal: nofit 1, count 0"])
    r2 = run([v_mix], nf_u1)
    case("via_in_pad: listed + unlisted", sub(r2, ["nofit", "count", "by_fp"]),
         P["a via touching a listed pad and an unlisted pad: type (ii), count 1"])
    r3 = run([v_in], dict(base))
    case("via_in_pad: switch off", sub(r3, ["nofit", "pofv", "count"]),
         P["switch off (no exemption): the via in the BGA pad is type (ii)"])
    r4 = run([v_u1_j2], dict(nf_u1, declared=["J2"]))
    case("via_in_pad: listed + declared", sub(r4, ["nofit", "declared", "count"]),
         P["a listed pad with a declared footprint's pad: nofit"])
    # A6: the exemption is the listed footprint itself (its key), never the reference string alone
    r1b = run([v_in], dict(base, nofit=["U1"]))
    case("via_in_pad: A6 the ref alone (no footprint key) exempts nothing", sub(r1b, ["nofit", "count", "by_fp"]),
         P["A6: the reference U1 without its footprint key: type (ii), count 1"])
    twin = SFp("U1", [SPad("U1", "A1", 9000000, 0, 200000, "S9")], uid="uuid-U1-twin")
    v_twin = SVia(9000000, 0, "S9")
    r1c = run([v_in, v_twin], nf_u1, fps=(bga, res, dcl, twin))
    case("via_in_pad: A6 a second footprint with the same reference is not exempt", sub(r1c, ["nofit", "count", "by_fp"]),
         P["A6: listed footprint uuid-U1 exempt, the other U1 (uuid-U1-twin): nofit 1, count 1"])
    r5 = run([v_in], dict(base, declared=["U1"]))
    case("via_in_pad: declared", sub(r5, ["declared", "nofit", "count"]), P["declared only: declared 1 (unchanged)"])
    r6 = run([v_in], dict(base, pofv=["U1"]))
    case("via_in_pad: old pofv", sub(r6, ["pofv", "nofit"]),
         P["the old pofv set, when given, still counts as pofv (no change for callers passing it)"])
    cw = P["cost columns: used = nofit + pofv + declared, tier"]
    case("cost columns", {"used": FF.vip_cost({"nofit": 1, "pofv": 1, "declared": 1})[0],
                          "tier": FF.vip_cost({"nofit": 1, "pofv": 1, "declared": 1})[1],
                          "zero_tier": FF.vip_cost({"nofit": 0, "pofv": 0, "declared": 0})[1],
                          "none": list(FF.vip_cost(None))}, cw)
    src = inspect.getsource(FF.main)
    case("fab_floor main wiring",
         all(s in src for s in ("st_ex = dict(st, pofv=[], nofit=exempt, nofit_fps=",
                                "via_in_pad(b, st_ex, kinds)", "not nf_match[\"why\"]",
                                "out[\"router_contract\"].update(vip_cols)", "out.update(vip_cols)",
                                "vip_nofit.list_match(nf, nf_router)"))
         and FF.FAB_FLOOR_VERSION == 7 and "只在放不下时允许" in FF.ROUTER_CONTRACT_RULE
         and "VIP_NOFIT_RULE_20261120.md" in FF.ROUTER_CONTRACT_RULE and "只在放不下时允许" in FF.__doc__,
         True)
    # A2: the list's geometry is the original board's (--human, else the judge report's pcb), never the routed one;
    # A1: its project is --project (the clearance DRC's: the board's own project file), else the original's stem
    case("fab_floor main wiring: A2 original board, A1 project, A6 routed footprints",
         all(s in src for s in ("orig = a.human if (a.human and os.path.exists(a.human)) else (",
                                "rep.get(\"pcb\")", "kb_o, ob = original_boards(orig,",
                                "vip_nofit_table(ob, kb_o, rep, nf_project)",
                                "nf_project = a.project or (os.path.splitext(orig)[0] if orig else None)",
                                "vip_nofit.pads_compare(kb_o, kb,", "nofit_footprints(b, nf_match[\"exempt\"])"))
         and "vip_nofit_table(b, kb" not in src and "os.path.splitext(a.routed)[0]   # the clearance" not in src,
         True)
    # A2: the original as KiCad reads it (pcbnew loads it and writes it in the current format for kpcb_lite)
    osrc = inspect.getsource(FF.original_boards)
    case("fab_floor original_boards: pcbnew.LoadBoard(orig), SaveBoard (settings skipped) to the workdir's "
         "vipnofit_original.kicad_pcb (kept, never removed), kpcb_lite reads that file",
         all(s in osrc for s in ("pcbnew.LoadBoard(orig)", "\"vipnofit_original.kicad_pcb\"",
                                 "pcbnew.SaveBoard(p, ob, True)", "kb = kpcb_lite.Board(p)"))
         and not any(s in osrc for s in ("TemporaryDirectory", "os.remove", "rmtree", "unlink")), True)
    # A2 + A3: vip_nofit_table reads rule areas only (copper zones never), with their holes, and passes areas_complete;
    # 新乙-2: the zones inside footprints are not read, their names go to zone_names (unclear)
    tsrc = inspect.getsource(FF.vip_nofit_table)
    case("fab_floor vip_nofit_table: rule areas with holes, copper zone and footprint zone names unclear, areas_complete",
         all(s in tsrc for s in ("z.GetIsRuleArea()", "_polys(z.Outline())", "areas_complete=True",
                                 "zone_names=sorted(znames)", "for z in fp.Zones():")), True)
    # 新乙-1: the exemption's footprints on the routed board (nofit_footprints, stand-in board objects)
    u1b = SFp("U1", [SPad("U1", "A1", 0, 0, 200000, "S1")], uid="uuid-U1")
    u7_same = SFp("U7", [SPad("U7", "A1", 5000000, 0, 200000, "S7")], uid="uuid-U1")   # shares U1's UUID
    u1_twin = SFp("U1", [SPad("U1", "A1", 9000000, 0, 200000, "S9")], uid="uuid-U1-twin")
    got_k = {}
    for tag, fps_ in (("unique", [u1b, res]), ("uuid shared with U7", [u1b, u7_same]), ("two U1", [u1b, u1_twin]),
                      ("switch off (nothing listed)", [u1b, u7_same])):
        keys_, why_ = FF.nofit_footprints(SBoard(fps_, []), [] if tag.startswith("switch off") else ["U1"])
        got_k[tag] = {"keys": keys_, "not_computed": why_ is not None,
                      "why_names": ("shared" in why_) if why_ else None}
    case("新乙-1 nofit_footprints: a listed footprint's UUID must occur once on the routed board", got_k,
         P["新乙-1: exempt keys only when each listed reference is one footprint with a UUID of its own"])
    bad = [x for x in RESULTS if not x[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-VIPNOFIT %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad), work))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-VIPNOFIT FAIL: %r" % (ex,))
        sys.exit(1)
