"""F1 judge fixture (design\\FABFLOOR_LEAKWL_FABLE.md section 1, judge d2b2515): writes the synthetic boards as text.
Judge fixture; not a reading of any arm. Plain Python, writes text only (no KiCad, no pcbnew).

  venv python -I make_boards.py [<fixture dir>]          (default: this file's folder)

Writes <fixture>/boards/<case>/<case>.kicad_pcb and <case>.kicad_pro, <fixture>/cases.json (every case: geometry,
intended gap, expected count, item uuids, sha256 of both files) and <fixture>/GAPS.txt (each case's intended
edge-to-edge gap from this file's geometry). Deterministic: the same files on every run.

Cases. One pair of copper items per board, spaced under the bound by a set deficit:
  kinds   tt    track-track: two parallel 0.254 mm tracks on F.Cu
          tv45  track-via: a 0.254 mm track at 45 degrees passing the side of a through via (board 0589's kind)
          tp    track-pad: a 0.254 mm track passing the long edge of an SMD rect pad
  groups  d75     the Default net class clearance is 0.075 mm, a designer value below the 88.9 um floor: bound 75 000
          dunset  the Default net class clearance is 0.04 mm, unmakeable (< FAB_UNMAKEABLE_NM), so unset: the floor
                  applies, bound 88 900 (fab_floor v7 replaces the class value by 0.0889 mm in its DRC copy)
          x100    info only, outside section 1's lines: the class clearance is 0.1 mm (above the floor), bound
                  min(d, F) = 88 900; shows how v7 reads a shortfall under the floor when d > F
  deficits 100, 400, 600, 1000 nm, and 0 nm (the control at exactly the bound)
Section 1's lines (fixed, not changed here): fab_floor_clearance is 0 at 100 and 400 nm and 1 at 600 and 1000 nm in
every case of d75 and dunset; the controls count 0. Board min clearance 0, no .kicad_dru, no zones.

Exactness. Coordinates are integers in nm, written as exact mm decimals (6 places), and KiCad's unit is 1 nm.
  tt, tp: the gap is the distance between parallel straight edges, an exact integer.
  tv45: a 45 degree line through integer points lies an irrational distance from any integer point, so the gap
  cannot be an integer exactly. The via sits at (-U, +U) from the foot of the perpendicular, U = 665 857 nm, so the
  centre-to-centreline distance is U*sqrt(2), whose square 2*U^2 = 941 664^2 + 2 is an exact integer (Pell: 665857^2
  - 2*470832^2 = 1). The distance is 941 664 nm + 1.062e-6 nm: the gap is the intended integer plus 1.062e-6 nm
  (the residual, printed per case). The via diameter carries the deficit: D = 2 (941 664 - 127 000 - gap).
  tt: the near pair is the two 0.254 mm segments. Track B leaves its parallel segment at both ends through 0.2 mm
  segments going straight away; their shared end points lie as close to track A as B's parallel run (a connected
  track's end point always does), so they are made narrower to sit 27 um farther (no second pair under any bound
  used here, the KiCad probe at bound + 2 um included).
"""
import hashlib
import json
import os
import sys
import uuid
from decimal import Decimal, getcontext

getcontext().prec = 50

HERE = os.path.dirname(os.path.abspath(__file__))
LABEL = "judge fixture; not a reading of any arm"
NS = uuid.UUID("6f1c0e5a-1f00-4f1a-9f10-000000000f01")  # fixed namespace for the fixture's item uuids

FLOOR_NM = 88900          # router py/ingest.py FAB_FLOOR_NM (fab_floor imports it); checked again on the box
O = (115000000, 110000000)  # the pair's centre on every board (nm)
W = 254000                # track width of every track of the pair (0.254 mm = 10 mil, the class track width)
W_CONN = 200000           # tt: track B's two connecting segments
TP = (600000, 600000)     # the end pads of every track (SMD rect)
U1 = (1200000, 800000)    # tp: the SMD rect pad of the pair
VIA_DRILL = 600000
U45 = 665857              # tv45: via centre at foot + (-U45, +U45)
Q45 = 470832              # Pell partner: U45^2 - 2*Q45^2 = 1
P45 = 2 * Q45             # 941 664: the integer the centre distance U45*sqrt(2) exceeds by 1.062e-6 nm
H45 = 1500000             # tv45: the track runs foot -+ (H45, H45)
OUTLINE = ((100000000, 100000000), (130000000, 120000000))

GROUPS = [  # name, Default class clearance (nm) as written in the .kicad_pro, bound (nm), line
    ("d75", 75000, 75000, "section 1"),
    ("dunset", 40000, FLOOR_NM, "section 1"),
    ("x100", 100000, FLOOR_NM, "info"),
]
KINDS = [("tt", "track-track"), ("tv45", "track-via (45 degree track)"), ("tp", "track-pad (SMD)")]
DEFICITS = [0, 100, 400, 600, 1000]


def mm(v):
    """Integer nm -> exact mm decimal string (KiCad style: no trailing zeros)."""
    v = int(v)
    s = "-" if v < 0 else ""
    q, r = divmod(abs(v), 1000000)
    t = ("%d.%06d" % (q, r)).rstrip("0").rstrip(".")
    return s + t


def uid(case, item):
    return str(uuid.uuid5(NS, "%s/%s" % (case, item)))


def expected(group_line, deficit):
    if group_line != "section 1":
        return None
    return 1 if deficit >= 600 else 0


def code_prediction(group, deficit):
    """x100 only: what fab_floor v7's code gives (tools\\fab_floor.py 778-797: DRC under d = 0.1 mm flags every gap
    under 99.5 um; a hit counts when its text actual < max(F, bmin) = 88 900). Not a line."""
    return 1 if deficit > 0 else 0


# ------------------------------------------------------------------------------------------------ geometry

def geometry(kind, gap):
    """-> dict: segments [(name, (x0, y0), (x1, y1), width, net)], vias [(name, (x, y), dia, drill, net)],
    pads [(ref, (x, y), (w, h), net)], near pair (item names), exact gap as Decimal, residual."""
    ox, oy = O
    segs, vias, pads = [], [], []
    if kind == "tt":
        s = gap + W  # centre distance of the two parallel 0.254 mm tracks
        a0, a1 = (ox - 5000000, oy), (ox + 5000000, oy)
        segs.append(("A", a0, a1, W, 1))
        pads += [("TP1", a0, TP, 1), ("TP2", a1, TP, 1)]
        b0, b1 = (ox - 2000000, oy + s), (ox + 2000000, oy + s)
        segs.append(("B", b0, b1, W, 2))
        segs.append(("B_conn1", b0, (b0[0], b0[1] + 3000000), W_CONN, 2))
        segs.append(("B_conn2", b1, (b1[0], b1[1] + 3000000), W_CONN, 2))
        pads += [("TP3", (b0[0], b0[1] + 3000000), TP, 2), ("TP4", (b1[0], b1[1] + 3000000), TP, 2)]
        near = ("A", "B")
        exact = Decimal(s) - Decimal(W)
        resid = Decimal(0)
        extra = {"centre_distance_nm": s}
    elif kind == "tv45":
        a0, a1 = (ox - H45, oy - H45), (ox + H45, oy + H45)
        segs.append(("A", a0, a1, W, 1))
        pads += [("TP1", a0, TP, 1), ("TP2", a1, TP, 1)]
        c = (ox - U45, oy + U45)
        r_v = P45 - W // 2 - gap
        dia = 2 * r_v
        vias.append(("VIA", c, dia, VIA_DRILL, 2))
        e = (c[0] - 2000000, c[1] + 2000000)
        segs.append(("B_conn", c, e, W, 2))
        pads.append(("TP3", e, TP, 2))
        near = ("A", "VIA")
        d2 = 2 * U45 * U45  # squared centre-to-centreline distance, an exact integer
        assert d2 == P45 * P45 + 2
        exact = Decimal(d2).sqrt() - Decimal(r_v) - Decimal(W // 2)
        resid = exact - Decimal(gap)
        extra = {"via_dia_nm": dia, "via_drill_nm": VIA_DRILL, "centre_distance_sq_nm2": d2,
                 "centre_distance_nm": str(Decimal(d2).sqrt().quantize(Decimal("1e-12")))}
    elif kind == "tp":
        a0, a1 = (ox, oy - 3000000), (ox, oy + 3000000)
        segs.append(("A", a0, a1, W, 1))
        pads += [("TP1", a0, TP, 1), ("TP2", a1, TP, 1)]
        px = ox - W // 2 - gap - U1[0] // 2
        pads.append(("U1", (px, oy), U1, 2))
        e = (px - 3000000, oy)
        segs.append(("B_conn", (px, oy), e, W, 2))
        pads.append(("TP3", e, TP, 2))
        near = ("A", "U1")
        exact = Decimal(ox - W // 2) - Decimal(px + U1[0] // 2)
        resid = Decimal(0)
        extra = {"pad_size_nm": list(U1), "pad_centre_nm": [px, oy]}
    else:
        raise ValueError(kind)
    assert W % 2 == 0 and all(p[2][0] % 2 == 0 and p[2][1] % 2 == 0 for p in pads)
    return {"segs": segs, "vias": vias, "pads": pads, "near": near, "exact": exact, "resid": resid, "extra": extra}


# ------------------------------------------------------------------------------------------------ files

USER_LAYERS = [(9, "F.Adhes"), (11, "B.Adhes"), (13, "F.Paste"), (15, "B.Paste"), (5, "F.SilkS"), (7, "B.SilkS"),
               (1, "F.Mask"), (3, "B.Mask"), (17, "Dwgs.User"), (19, "Cmts.User"), (21, "Eco1.User"),
               (23, "Eco2.User"), (25, "Edge.Cuts"), (27, "Margin"), (31, "F.CrtYd"), (29, "B.CrtYd"),
               (35, "F.Fab"), (33, "B.Fab")]
NETS = {1: "F1_A", 2: "F1_B"}


def footprint(case, ref, at, size, net):
    lib = "F1:SMD_%sx%s" % (mm(size[0]), mm(size[1]))
    val = "PAD" if ref.startswith("U") else "TP"
    font = ["\t\t\t(effects", "\t\t\t\t(font", "\t\t\t\t\t(size 1 1)", "\t\t\t\t\t(thickness 0.15)", "\t\t\t\t)",
            "\t\t\t)"]
    out = ['\t(footprint "%s"' % lib, '\t\t(layer "F.Cu")', '\t\t(uuid "%s")' % uid(case, "fp/" + ref),
           "\t\t(at %s %s)" % (mm(at[0]), mm(at[1])),
           '\t\t(property "Reference" "%s"' % ref, "\t\t\t(at 0 -1.5 0)", '\t\t\t(layer "F.SilkS")', "\t\t\t(hide yes)",
           '\t\t\t(uuid "%s")' % uid(case, "fp/%s/ref" % ref)] + font + ["\t\t)",
           '\t\t(property "Value" "%s"' % val, "\t\t\t(at 0 1.5 0)", '\t\t\t(layer "F.Fab")', "\t\t\t(hide yes)",
           '\t\t\t(uuid "%s")' % uid(case, "fp/%s/val" % ref)] + font + ["\t\t)",
           "\t\t(attr smd)",
           '\t\t(pad "1" smd rect', "\t\t\t(at 0 0)", "\t\t\t(size %s %s)" % (mm(size[0]), mm(size[1])),
           '\t\t\t(layers "F.Cu" "F.Mask" "F.Paste")', '\t\t\t(net %d "%s")' % (net, NETS[net]),
           '\t\t\t(uuid "%s")' % uid(case, "pad/" + ref), "\t\t)",
           "\t\t(embedded_fonts no)", "\t)"]
    return out


def board_text(case, g):
    L = ["(kicad_pcb", "\t(version 20241229)", '\t(generator "f1_fixture")', '\t(generator_version "9.0")',
         "\t(general", "\t\t(thickness 1.6)", "\t\t(legacy_teardrops no)", "\t)", '\t(paper "A4")', "\t(layers",
         '\t\t(0 "F.Cu" signal)', '\t\t(2 "B.Cu" signal)']
    L += ['\t\t(%d "%s" user)' % (n, s) for n, s in USER_LAYERS]
    L += ["\t)", "\t(setup", "\t\t(pad_to_mask_clearance 0)", "\t\t(allow_soldermask_bridges_in_footprints no)",
          "\t\t(tenting front back)", "\t)", '\t(net 0 "")']
    L += ['\t(net %d "%s")' % (n, s) for n, s in sorted(NETS.items())]
    for ref, at, size, net in g["pads"]:
        L += footprint(case, ref, at, size, net)
    (x0, y0), (x1, y1) = OUTLINE
    for i, (a, b) in enumerate((((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0)))):
        L += ["\t(gr_line", "\t\t(start %s %s)" % (mm(a[0]), mm(a[1])), "\t\t(end %s %s)" % (mm(b[0]), mm(b[1])),
              "\t\t(stroke", "\t\t\t(width 0.1)", "\t\t\t(type solid)", "\t\t)", '\t\t(layer "Edge.Cuts")',
              '\t\t(uuid "%s")' % uid(case, "edge/%d" % i), "\t)"]
    for name, c, dia, drill, net in g["vias"]:
        L += ["\t(via", "\t\t(at %s %s)" % (mm(c[0]), mm(c[1])), "\t\t(size %s)" % mm(dia),
              "\t\t(drill %s)" % mm(drill), '\t\t(layers "F.Cu" "B.Cu")', "\t\t(net %d)" % net,
              '\t\t(uuid "%s")' % uid(case, "via/" + name), "\t)"]
    for name, a, b, w, net in g["segs"]:
        L += ["\t(segment", "\t\t(start %s %s)" % (mm(a[0]), mm(a[1])), "\t\t(end %s %s)" % (mm(b[0]), mm(b[1])),
              "\t\t(width %s)" % mm(w), '\t\t(layer "F.Cu")', "\t\t(net %d)" % net,
              '\t\t(uuid "%s")' % uid(case, "seg/" + name), "\t)"]
    L += ["\t(embedded_fonts no)", ")"]
    return "\n".join(L) + "\n"


RULE_SEVERITIES = {  # KiCad 9 defaults as a KiCad 9 board of the PC set carries them (kitspace_sop8breakout)
    "annular_width": "error", "clearance": "error", "connection_width": "warning", "copper_edge_clearance": "error",
    "copper_sliver": "warning", "courtyards_overlap": "error", "creepage": "error",
    "diff_pair_gap_out_of_range": "error", "diff_pair_uncoupled_length_too_long": "error",
    "drill_out_of_range": "error", "duplicate_footprints": "warning", "extra_footprint": "warning",
    "footprint": "error", "footprint_filters_mismatch": "ignore", "footprint_symbol_mismatch": "warning",
    "footprint_type_mismatch": "ignore", "hole_clearance": "error", "hole_to_hole": "warning",
    "holes_co_located": "warning", "invalid_outline": "error", "isolated_copper": "warning",
    "item_on_disabled_layer": "error", "items_not_allowed": "error", "length_out_of_range": "error",
    "lib_footprint_issues": "warning", "lib_footprint_mismatch": "warning", "malformed_courtyard": "error",
    "microvia_drill_out_of_range": "error", "mirrored_text_on_front_layer": "warning", "missing_courtyard": "ignore",
    "missing_footprint": "warning", "net_conflict": "warning", "nonmirrored_text_on_back_layer": "warning",
    "npth_inside_courtyard": "ignore", "padstack": "warning", "pth_inside_courtyard": "ignore",
    "shorting_items": "error", "silk_edge_clearance": "warning", "silk_over_copper": "warning",
    "silk_overlap": "warning", "skew_out_of_range": "error", "solder_mask_bridge": "error",
    "starved_thermal": "error", "text_height": "warning", "text_on_edge_cuts": "error",
    "text_thickness": "warning", "through_hole_pad_without_hole": "error", "too_many_vias": "error",
    "track_angle": "error", "track_dangling": "warning", "track_segment_length": "error", "track_width": "error",
    "tracks_crossing": "error", "unconnected_items": "error", "unresolved_variable": "error",
    "via_dangling": "warning", "zones_intersect": "error"}


def project(case, clr_nm):
    rules = {"max_error": 0.005, "min_clearance": 0.0, "min_connection": 0.0, "min_copper_edge_clearance": 0.5,
             "min_groove_width": 0.0, "min_hole_clearance": 0.25, "min_hole_to_hole": 0.25,
             "min_microvia_diameter": 0.2, "min_microvia_drill": 0.1, "min_resolved_spokes": 2,
             "min_silk_clearance": 0.0, "min_text_height": 0.8, "min_text_thickness": 0.08,
             "min_through_hole_diameter": 0.3, "min_track_width": 0.0, "min_via_annular_width": 0.1,
             "min_via_diameter": 0.4, "solder_mask_to_copper_clearance": 0.0, "use_height_for_length_calcs": True}
    default = {"bus_width": 12, "clearance": clr_nm / 1e6, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25,
               "diff_pair_width": 0.2, "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1,
               "name": "Default", "pcb_color": "rgba(0, 0, 0, 0.000)", "priority": -1,
               "schematic_color": "rgba(0, 0, 0, 0.000)", "track_width": W / 1e6, "via_diameter": 0.6,
               "via_drill": 0.3, "wire_width": 6}
    pro = {"board": {"design_settings": {"diff_pair_dimensions": [], "drc_exclusions": [],
                                         "meta": {"filename": "board_design_settings.json", "version": 2},
                                         "rule_severities": RULE_SEVERITIES, "rules": rules, "track_widths": [],
                                         "via_dimensions": [], "zones_allow_external_fillets": False}},
           "boards": [], "libraries": {"pinned_footprint_libs": [], "pinned_symbol_libs": []},
           "meta": {"filename": case + ".kicad_pro", "version": 3},
           "net_settings": {"classes": [default], "meta": {"version": 4}, "net_colors": None,
                            "netclass_assignments": None, "netclass_patterns": []},
           "sheets": [], "text_variables": {}}
    return json.dumps(pro, indent=2) + "\n"


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def main(argv):
    fx = os.path.abspath(argv[1]) if len(argv) > 1 else HERE
    bdir = os.path.join(fx, "boards")
    cases, lines = [], []
    for gname, clr, bound, line in GROUPS:
        for kind, kdesc in KINDS:
            for dfc in DEFICITS:
                case = "%s_%s_m%04d" % (kind, gname, dfc)
                gap = bound - dfc
                g = geometry(kind, gap)
                d = os.path.join(bdir, case)
                os.makedirs(d, exist_ok=True)
                pcb, pro = os.path.join(d, case + ".kicad_pcb"), os.path.join(d, case + ".kicad_pro")
                with open(pcb, "w", encoding="utf-8", newline="\n") as f:
                    f.write(board_text(case, g))
                with open(pro, "w", encoding="utf-8", newline="\n") as f:
                    f.write(project(case, clr))
                ln = line if dfc else ("control" if line == "section 1" else "info")
                items = {n: uid(case, "seg/" + n) for n, *_ in g["segs"]}
                items.update({n: uid(case, "via/" + n) for n, *_ in g["vias"]})
                items.update({r: uid(case, "pad/" + r) for r, *_ in g["pads"]})
                rec = {"case": case, "label": LABEL, "line": ln, "group": gname, "kind": kind, "kind_desc": kdesc,
                       "class_clearance_nm": clr, "class_clearance_mm": mm(clr), "bound_nm": bound,
                       "deficit_nm": dfc, "intended_gap_nm": gap,
                       "gap_exact_nm": format(g["exact"].quantize(Decimal("1e-12")), "f"),
                       "gap_residual_nm": format(g["resid"].quantize(Decimal("1e-12")), "f"),
                       "expected_fab_floor_clearance": expected(line, dfc),
                       "code_reading_prediction": code_prediction(gname, dfc) if line == "info" else None,
                       "near_pair": list(g["near"]), "near_pair_uuids": [items[n] for n in g["near"]],
                       "items": items, "geometry": g["extra"],
                       "pcb": "boards/%s/%s.kicad_pcb" % (case, case), "pro": "boards/%s/%s.kicad_pro" % (case, case),
                       "pcb_sha256": sha(pcb), "pro_sha256": sha(pro)}
                assert g["resid"] >= 0 and g["resid"] < Decimal("1e-5")
                cases.append(rec)
                lines.append("%-18s %-9s %-9s d %-6s mm  bound %6d  deficit %4d  intended gap %6d nm  exact %s nm"
                             % (case, ln, kind, mm(clr), bound, dfc, gap, rec["gap_exact_nm"]))
    meta = {"label": LABEL, "source": "design\\FABFLOOR_LEAKWL_FABLE.md section 1 (judge d2b2515)",
            "lines": "fab_floor_clearance 0 at 100 and 400 nm, 1 at 600 and 1000 nm, in every case of d75 and dunset; "
                     "controls (0 nm) count 0. x100 is info only, outside the lines.",
            "floor_nm": FLOOR_NM, "track_width_nm": W, "made_by": "tools/f1_fixture/make_boards.py", "cases": cases}
    with open(os.path.join(fx, "cases.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, indent=1)
        f.write("\n")
    hdr = ["F1 judge fixture: intended edge-to-edge gap of each case's pair, from make_boards.py's geometry (%s)." % LABEL,
           "tt / tp: exact integers. tv45: exact = intended + 1.062e-6 nm (squared centre distance 941664^2 + 2, an "
           "integer).", ""]
    with open(os.path.join(fx, "GAPS.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(hdr + lines) + "\n")
    print("\n".join(lines))
    print("%d cases -> %s" % (len(cases), bdir))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
