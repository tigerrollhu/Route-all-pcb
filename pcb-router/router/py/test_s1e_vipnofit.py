"""Rung H VIPNOFIT (PCBR_VIP=nofit), the routing half: tests T4 / T5 of design\\H_VIPNOFIT_ROUTER_FABLE.md section 5,
the side-by-side test of the 11-22 brief (requirement 5: an array that is not on the list cannot be touched), the
realiser and the checker on a planned in-pad via, the S3 copy carrying VIPIN, and pcbr_io's VIPIN reader.

Fixture: a 4-layer board with a 5 x 5 BGA U1 at 0.65 mm pitch, 0.30 mm balls, the class via 800 / 400 with 200 um
clearance (it fits at no dogbone site: 460 - 150 - 400 < 200) and board minimums 400 / 200 / ring 100, so the in-pad
via 400 / 200 fits on every ball (650 - 150 - 200 = 300 >= 200; two neighbours 650 - 400 = 250 >= 200). Signal nets
class 0 (Default), GND class 1 (PWR) with a plane on In2. `VIPIN` lines as S0 writes them.

    python -I test_s1e_vipnofit.py [--exe <pcbr.exe>] [--base-py <467263b py dir>] [--tmp <dir>]
"""
import importlib.util
import math
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbr_io  # noqa: E402
import plan_escape as P  # noqa: E402
import s1_escape as S  # noqa: E402

MM = 1_000_000
PITCH = 650_000
GND = 1
GND_BALLS = {(1, 1), (3, 3), (2, 2), (1, 3), (3, 1)}
RESULTS = []


def check(name, ok, detail=None):
    RESULTS.append((name, bool(ok)))
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok or detail is None else "  -> %r" % (detail,)))


def ball_xy(c, r, cx=10 * MM, cy=10 * MM, pitch=PITCH, n=5):
    return cx + (2 * c - (n - 1)) * pitch // 2, cy + (2 * r - (n - 1)) * pitch // 2


def board(path, vipin=(), pitch=PITCH, cls_via=(800000, 400000, 200000, 250000, 250000), vip=0, under=None,
          second=False, cls_gnd=1, n=5, gnd=None, tclr=100000):
    """vipin: VIPIN lines' (fid, cls, sid, dia, drill); under: (c, r) of a ball of U1 with a GND pad of footprint R2
    under it on B.Cu; second: a second, unlisted array U2 (fid 3) of the same geometry at (20, 10) mm, its own nets;
    n: the array is n x n; gnd: its GND balls (default GND_BALLS); tclr: the track clearance (150 um closes the L0
    channels between 0.65 mm balls: 100 + 2 x 150 > 350)."""
    gnd = GND_BALLS if gnd is None else gnd
    d, dr, clr, hclr, h2h = cls_via
    L = ["PCBR 1", "BOARD vn", "SOURCE hand-written",
         "RULE min_clearance 100000", "RULE hole_clearance 250000", "RULE hole_to_hole 250000",
         "RULE mask_to_copper 0", "RULE via_mask_margin -1", "RULE eps 0",
         "RULE min_via_diameter 400000", "RULE min_through_drill 200000", "RULE min_annular 100000",
         "LAYER 0 0 F.Cu signal S", "LAYER 1 1 In1.Cu signal S", "LAYER 2 2 In2.Cu power P",
         "LAYER 3 31 B.Cu signal S", "SPAN 0 0 3 through",
         "CLASS 0 Default", "CLASS 1 PWR", "PROFILE 0 0 100000 %d" % tclr]
    for c in (0, 1):
        L.append("TRACKRULE %d * 0 100000 100000 %d 150000 200000 0 -1" % (c, tclr))
    for c in (0, 1):
        L.append("VIARULE %d 0 0 %d %d %d %d %d 200000" % (c, d, dr, clr, hclr, h2h))
    for (fid, c, sid, vd, vdr) in vipin:
        L.append("VIPIN %d %d %d %d %d" % (fid, c, sid, vd, vdr))
    L += ["REGION 0 I * board", "REGION 1 E * array:U1",
          "RPOLY 1 1 4 %d %d %d %d %d %d %d %d" % (int(7.5 * MM), int(7.5 * MM), int(12.5 * MM), int(7.5 * MM),
                                                   int(12.5 * MM), int(12.5 * MM), int(7.5 * MM), int(12.5 * MM))]
    if second:
        L += ["REGION 2 E * array:U2",
              "RPOLY 2 1 4 %d %d %d %d %d %d %d %d" % (int(17.5 * MM), int(7.5 * MM), int(22.5 * MM), int(7.5 * MM),
                                                       int(22.5 * MM), int(12.5 * MM), int(17.5 * MM), int(12.5 * MM))]
    L.append("NET 0 % 0 0 X")
    L.append("NET 1 GND %d -1 Z" % cls_gnd)
    arrays = [(0, 10 * MM)] + ([(3, 20 * MM)] if second else [])
    nets, net = {}, 2
    for (fid, cx) in arrays:
        for r in range(n):
            for c in range(n):
                if (c, r) in gnd:
                    nets[(fid, c, r)] = GND
                else:
                    nets[(fid, c, r)] = net
                    L.append("NET %d S%d 0 -1 S" % (net, net))
                    net += 1
    L += ["FP 0 U1 %d %d 0 F %d" % (10 * MM, 10 * MM, vip), "FP 1 J1 %d %d 0 F 0" % (35 * MM, 14 * MM),
          "FP 2 R1 %d %d 0 F 0" % (20 * MM, 25 * MM)]
    if second:
        L.append("FP 3 U2 %d %d 0 F 0" % (20 * MM, 10 * MM))
    if under is not None:
        L.append("FP %d R2 %d %d 0 B 0" % (4 if second else 3, *ball_xy(*under, n=n)))
    pads = []
    for (fid, cx) in arrays:
        for r in range(n):
            for c in range(n):
                x, y = ball_xy(c, r, cx=cx, pitch=pitch, n=n)
                pads.append((fid, "%s%d" % ("ABCDEFGHJK"[r], c + 1), nets[(fid, c, r)], x, y, 150000, "0"))
    for k, nn in enumerate(range(2, net)):
        pads.append((1, str(k + 1), nn, 35 * MM, 2 * MM + k * 500000, 150000, "0"))
    pads.append((1, "G", GND, 35 * MM, int(28.5 * MM), 300000, "0"))
    pads.append((2, "1", GND, 20 * MM, 25 * MM, 300000, "0"))
    if under is not None:
        x, y = ball_xy(*under, n=n)
        pads.append((4 if second else 3, "1", GND, x, y, 150000, "3"))
    for pid, (fid, num, pn, x, y, rr, lay) in enumerate(pads):
        L.append("PAD %d %d %s %d %d %d smd %s" % (pid, fid, num, pn, x, y, lay))
        L.append("CU P %d %s %d 100000 150000 C %d %d %d" % (pid, lay, pn, x, y, rr))
    L += ["ZONE 0 1 2 0 200000 100000 solid 0 0 0",
          "ZPOLY 0 1 4 0 0 %d 0 %d %d 0 %d" % (40 * MM, 40 * MM, 30 * MM, 30 * MM),
          "OUTLINE 1 4 0 0 %d 0 %d %d 0 %d" % (40 * MM, 40 * MM, 30 * MM, 30 * MM),
          "EDGE 0 K 0 0 %d 0 50000" % (40 * MM), "END"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    return path, nets


def records(text, kw):
    return [ln.split() for ln in text.splitlines() if ln.split()[:1] == [kw]]


def no_source(text):
    return "\n".join(ln for ln in text.splitlines() if not ln.startswith("SOURCE "))


def plan_of(mod, bdir, cache, ref="U1"):
    """mod's plan_array + write_plan for array `ref` of the board in bdir -> (plan dict, plan text)"""
    B = mod.BoardData(bdir, cache)
    arrs = [a for a in mod.find_arrays(B.b) if B.b["fps"][a["fid"]]["ref"] == ref]
    plan = mod.plan_array(B, arrs[0], "strict", {}, {}, lambda s: None)
    pp = os.path.join(cache, "escape_plan.txt")
    mod.write_plan(pp, B, [(0, plan)])
    return B, plan, open(pp, encoding="ascii").read()


def load_base(base_py):
    spec = importlib.util.spec_from_file_location("plan_escape_base", os.path.join(base_py, "plan_escape.py"))
    Pb = importlib.util.module_from_spec(spec)
    sys.path.insert(0, base_py)
    try:
        spec.loader.exec_module(Pb)
    finally:
        sys.path.remove(base_py)
    return Pb


def inpad_vias(text, nets, fid=0, cx=10 * MM, n=5):
    """VIA records (vid -> (net, x, y, chain)), VIAIN records (vid -> (dia, drill)), and the VIA records centred on a
    ball of the n x n array (vid -> (c, r))"""
    via = {int(t[2]): (int(t[3]), int(t[4]), int(t[5]), t[6]) for t in records(text, "VIA")}
    vin = {int(t[2]): (int(t[3]), int(t[4])) for t in records(text, "VIAIN")}
    at = {}
    for vid, (net, x, y, ch) in via.items():
        for r in range(n):
            for c in range(n):
                if (x, y) == ball_xy(c, r, cx=cx, n=n) and nets[(fid, c, r)] == net:
                    at[vid] = (c, r)
    return via, vin, at


def t_planner(tmp, base_py):
    d = os.path.join(tmp, "plan")
    full = [(0, 0, 0, 400000, 200000), (0, 1, 0, 400000, 200000)]
    # (a) listed, both classes: in-pad vias on the balls with no other site, each with the VIPIN padstack
    bp, nets = board(os.path.join(d, "a", "board.pcbr"), vipin=full)
    Ba, Pa, ta = plan_of(P, os.path.dirname(bp), os.path.join(d, "ca"))
    via, vin, at = inpad_vias(ta, nets)
    check("T5a: the board has the VIPIN records (BoardData.vipin)", Ba.vipin == {0: {0: (0, 400000, 200000),
                                                                                  1: (0, 400000, 200000)}}, Ba.vipin)
    check("T5a: VIAIN records, each after a VIA centred on its own ball (same net), chain = the through span, "
          "padstack 400 / 200", vin and set(vin) == set(at) and all(via[v][3] == "0" for v in vin)
          and set(vin.values()) == {(400000, 200000)}, (sorted(vin), sorted(at)))
    check("T5a: the plane balls of the inner ring take their own pad (no other site fits)",
          {at[v] for v in vin} >= {(1, 1), (3, 3), (2, 2), (1, 3), (3, 1)}, sorted(at.values()))
    check("T5a: no AVIAPAD / VIAPAD record (the array keeps its class padstack elsewhere)",
          not records(ta, "AVIAPAD") and not records(ta, "VIAPAD"))
    check("T5a: no via in a pad without a VIAIN record", set(at) <= set(vin), (sorted(at), sorted(vin)))
    vn = Pa.get("vip_nofit")
    check("T5a: plan read-out vip_nofit (signal + plane = VIAIN records, padstack per class)",
          vn is not None and vn["signal"] + vn["plane"] == len(vin) and vn["plane"] >= 5
          and vn["padstack"] == {"0": [400000, 200000], "1": [400000, 200000]}, vn)
    # (b) every ball has a dogbone (1 mm pitch, class via 400 / 200 / clr 100): no VIAIN; the plan text equals the plan
    # of the same board without VIPIN records but for SOURCE
    bpb, nb = board(os.path.join(d, "b", "board.pcbr"), vipin=full, pitch=MM,
                    cls_via=(400000, 200000, 100000, 150000, 150000))
    bpb0, _ = board(os.path.join(d, "b0", "board.pcbr"), vipin=(), pitch=MM,
                    cls_via=(400000, 200000, 100000, 150000, 150000))
    _, Pb_, tb = plan_of(P, os.path.dirname(bpb), os.path.join(d, "cb"))
    _, _, tb0 = plan_of(P, os.path.dirname(bpb0), os.path.join(d, "cb0"))
    check("T5b: every ball has a dogbone: 0 VIAIN, the plan equals the board without VIPIN (but SOURCE)",
          not records(tb, "VIAIN") and no_source(tb) == no_source(tb0) and Pb_["vip_nofit"]["signal"] == 0
          and Pb_["vip_nofit"]["plane"] == 0)
    # (c) a GND pad of another footprint under ball (1, 1) on B.Cu: that ball gets no in-pad via (ViaInPad), the others do
    bpc, nc = board(os.path.join(d, "c", "board.pcbr"), vipin=full, under=(1, 1))
    _, _, tc = plan_of(P, os.path.dirname(bpc), os.path.join(d, "cc"))
    _, vinc, atc = inpad_vias(tc, nc)
    check("T5c: a same-net pad of another footprint under the ball: no in-pad via there; others keep theirs",
          (1, 1) not in atc.values() and (3, 3) in [atc[v] for v in vinc], sorted(atc.values()))
    # (d) a class without a VIPIN record: its balls get no in-pad via. d0: VIPIN for Default only, so the GND (PWR)
    # balls, which have no other site, get no via at all; d1: VIPIN for PWR only, the GND balls take their pads
    bpd, nd = board(os.path.join(d, "d0", "board.pcbr"), vipin=[full[0]])
    _, Pd, td = plan_of(P, os.path.dirname(bpd), os.path.join(d, "cd0"))
    _, vind, atd = inpad_vias(td, nd)
    check("T5d: no VIPIN for class PWR: no GND ball in its pad (no VIAIN, no via centred on a ball)",
          not vind and not atd and Pd["vip_nofit"]["plane"] == 0, sorted(atd.values()))
    bpd1, nd1 = board(os.path.join(d, "d1", "board.pcbr"), vipin=[full[1]])
    _, Pd1, td1 = plan_of(P, os.path.dirname(bpd1), os.path.join(d, "cd1"))
    _, vind1, atd1 = inpad_vias(td1, nd1)
    check("T5d: VIPIN for PWR only: the in-pad vias are on GND balls only, padstack of class 1 only",
          vind1 and all(nd1[(0,) + atd1[v]] == GND for v in vind1) and set(Pd1["vip_nofit"]["padstack"]) == {"1"},
          sorted(atd1.values()))
    # (f) signal balls in their pads: the 5 x 5 array of signals (GND only in the centre, no plane net) with the L0 channels
    # closed (track clearance 150 um): the inner balls have no other site
    bpf, nf = board(os.path.join(d, "f", "board.pcbr"), vipin=full, n=5, gnd={(2, 2)}, tclr=150000)
    _, Pf, tf = plan_of(P, os.path.dirname(bpf), os.path.join(d, "cf"))
    viaf, vinf, atf = inpad_vias(tf, nf, n=5)
    sig_in = sorted(vinf)    # every ball here is a signal ball (GND has 3 pads: no plane net)
    esc_in = [t for t in records(tf, "ESC") if int(t[3]) in sig_in]
    check("T5f: signal balls with no other site take their own pad (VIAIN), and their escapes start there",
          len(sig_in) >= 8 and {atf[v] for v in sig_in} >= {(1, 1), (1, 2), (1, 3), (2, 1), (2, 3), (3, 1), (3, 2), (3, 3)}
          and Pf["vip_nofit"]["signal"] == len(sig_in) and Pf["vip_nofit"]["plane"] == 0 and len(esc_in) == len(sig_in)
          and all((int(t[6]), int(t[7])) == viaf[int(t[3])][1:3] for t in esc_in), (sorted(atf.values()), Pf["vip_nofit"]))
    # (e) FP vip 1 without VIPIN, and FP vip 1 with VIPIN (declared wins): the plan equals the base planner's
    if base_py:
        Pbase = load_base(base_py)
        for tag, vv in (("e0", ()), ("e1", full)):
            bpe, _ = board(os.path.join(d, tag, "board.pcbr"), vipin=vv, vip=1)
            _, _, te = plan_of(P, os.path.dirname(bpe), os.path.join(d, "c" + tag))
            _, _, teb = plan_of(Pbase, os.path.dirname(bpe), os.path.join(d, "c" + tag + "b"))
            check("T5e: FP vip 1 %s VIPIN: the plan equals the base planner's (%s), in-pad first as today" % (
                "with" if vv else "without", base_py), te == teb and not records(te, "VIAIN"))
        # the listed board planned by the base planner: no VIAIN (it does not know the record)
        _, _, tab = plan_of(Pbase, os.path.dirname(bp), os.path.join(d, "cab"))
        check("T8: on a board without VIPIN the plan equals the base planner's; the listed board differs from it "
              "only by the new branch", not records(tab, "VIAIN") and records(ta, "VIAIN") and tab != ta)
        bp0, _ = board(os.path.join(d, "a0", "board.pcbr"), vipin=())
        _, _, t0n = plan_of(P, os.path.dirname(bp0), os.path.join(d, "ca0"))
        _, _, t0b = plan_of(Pbase, os.path.dirname(bp0), os.path.join(d, "ca0b"))
        check("T8: board without VIPIN records: new planner == base planner, byte for byte", t0n == t0b)
    return [(bp, nets, ta, 5, "a"), (bpf, nf, tf, 5, "f")]


def t_side_by_side(tmp, base_py):
    """Requirement 5 of the brief: a listed array (U1) and an unlisted one (U2) side by side. U2's plan is byte-identical
    (but SOURCE) to its plan on the same board without VIPIN records, and to the base planner's; U1's has VIAIN."""
    d = os.path.join(tmp, "sbs")
    full = [(0, 0, 0, 400000, 200000), (0, 1, 0, 400000, 200000)]
    bp, nets = board(os.path.join(d, "on", "board.pcbr"), vipin=full, second=True)
    bp0, _ = board(os.path.join(d, "off", "board.pcbr"), vipin=(), second=True)
    _, P2, t2 = plan_of(P, os.path.dirname(bp), os.path.join(d, "c2"), ref="U2")
    _, P20, t20 = plan_of(P, os.path.dirname(bp0), os.path.join(d, "c20"), ref="U2")
    check("side by side: the unlisted U2's plan equals its plan without VIPIN records (but SOURCE)",
          no_source(t2) == no_source(t20) and not records(t2, "VIAIN") and "vip_nofit" not in P2)
    check("side by side: U2's plan has no via in a pad", not inpad_vias(t2, nets, fid=3, cx=20 * MM)[2])
    _, P1, t1 = plan_of(P, os.path.dirname(bp), os.path.join(d, "c1"), ref="U1")
    check("side by side: the listed U1 gets VIAIN records", records(t1, "VIAIN") and P1.get("vip_nofit"))
    if base_py:
        Pbase = load_base(base_py)
        _, _, t2b = plan_of(Pbase, os.path.dirname(bp), os.path.join(d, "c2b"), ref="U2")
        check("side by side: U2's plan equals the base planner's on the same (listed) board, byte for byte", t2 == t2b)


def t_realise(tmp, exe, bp, nets, plan_text, n=5, tag="a"):
    """pcbr escape on T5a's plan: the in-pad vias stand with 400 / 200 at their ball centres; pcbr check finds no
    violation; vip_vias in the report; the routes STATs."""
    d = os.path.join(tmp, "real_" + tag)
    os.makedirs(d, exist_ok=True)
    pp = os.path.join(d, "escape_plan.txt")
    with open(pp, "w", encoding="ascii", newline="\n") as f:
        f.write(plan_text)
    out, rep, chk = (os.path.join(d, nm) for nm in ("escape.routes", "escape_report.txt", "check.txt"))
    r = subprocess.run([exe, "escape", bp, pp, out, "--report", rep, "--time-limit", "30"], capture_output=True)
    check("realise %s: pcbr escape ran (rc 0 / 1)" % tag, r.returncode in (0, 1) and os.path.exists(out),
          r.stderr[-400:])
    if not os.path.exists(out):
        return
    rt = pcbr_io.read_routes(out)
    centred = [v for v in rt["vias"] if any((v["x"], v["y"]) == ball_xy(c, r_, n=n) and nets[(0, c, r_)] == v["net"]
                                            for r_ in range(n) for c in range(n))]
    nvin = len(records(plan_text, "VIAIN"))
    repl = open(rep, encoding="ascii").read()
    arr = [ln for ln in repl.splitlines() if ln.startswith("ARRAY ")]
    check("realise %s: vias stand on their balls with the VIPIN padstack 400 / 200 (%d of %d VIAIN)" % (
        tag, len(centred), nvin),
          centred and all((v["dia"], v["drill"]) == (400000, 200000) for v in centred) and len(centred) <= nvin)
    check("realise: ARRAY line vip_vias / vip_vias_ok; STAT vip_nofit_vias = the centred vias",
          arr and (" vip_vias=%d vip_vias_ok=%d" % (nvin, len(centred))) in arr[0]
          and int(rt["stats"].get("vip_nofit_vias", -1)) == len(centred)
          and int(rt["stats"].get("vip_nofit_vias_planned", -1)) == nvin, (arr, rt["stats"]))
    others = [v for v in rt["vias"] if v not in centred]
    check("realise: every other via keeps the class padstack 800 / 400",
          all((v["dia"], v["drill"]) == (800000, 400000) for v in others))
    r2 = subprocess.run([exe, "check", bp, out, "--report", chk], capture_output=True)
    viol = [ln for ln in open(chk, encoding="ascii").read().splitlines() if ln.startswith("VIOL")] \
        if os.path.exists(chk) else None
    check("realise: pcbr check passes the realised file (no violation; no via_in_pad)", viol == [], (viol or [])[:5])
    # the read-outs by geometry agree
    import nofit_list
    cen = nofit_list.listed_ball_centres(bp)
    cc = nofit_list.count_centred(cen, out)
    check("read-out: nofit_list.count_centred = the centred vias, with their padstack",
          cc == {"vias": len(centred), "padstacks": {"400000/200000": len(centred)}} if centred else cc["vias"] == 0, cc)
    b = pcbr_io.read_board(bp)
    check("read-out: nofit_list.centred_vias (board dict) agrees",
          len(nofit_list.centred_vias(b, rt["vias"])) == len(centred))


def t_io_and_copy(tmp):
    d = os.path.join(tmp, "io")
    bp, _ = board(os.path.join(d, "board.pcbr"), vipin=[(0, 0, 0, 400000, 200000), (0, 1, 0, 400000, 200000)])
    b = pcbr_io.read_board(bp)
    check("pcbr_io: read_board gives the VIPIN records (key vipin)",
          b.get("vipin") == [{"fid": 0, "cls": 0, "sid": 0, "dia": 400000, "drill": 200000},
                             {"fid": 0, "cls": 1, "sid": 0, "dia": 400000, "drill": 200000}], b.get("vipin"))
    bp0, _ = board(os.path.join(d, "off", "board.pcbr"), vipin=())
    check("pcbr_io: no VIPIN record, no key (the board dict as before)", "vipin" not in pcbr_io.read_board(bp0))
    sc = S.scan_board(bp)
    check("s1_escape: scan_board lists the VIPIN records", sc.get("vipin") == [[0, 0, 0, 400000, 200000],
                                                                              [0, 1, 0, 400000, 200000]])
    check("s1_escape: no VIPIN record, no scan key", "vipin" not in S.scan_board(bp0))
    # make_s3_board carries the VIPIN lines into the S3 copy (slot set of one slot, the escape of ball (0, 0))
    ss = S.slot_set(sc, [{"ref": "U1", "slots": [{"ball": 0, "net": 2, "layer": 0, "x": int(8.0 * MM), "y": int(8.0 * MM),
                                                  "fid": 0, "side": "N", "order": 0}],
                          "served": [], "noesc": [], "array_lines": []}])
    cp = os.path.join(d, "board_s3.pcbr")
    S.make_s3_board(bp, ss, cp)
    lines = [ln for ln in open(cp, encoding="ascii").read().splitlines() if ln.startswith("VIPIN ")]
    check("s1_escape: make_s3_board carries the VIPIN lines into board_s3.pcbr",
          lines == ["VIPIN 0 0 0 400000 200000", "VIPIN 0 1 0 400000 200000"]
          and pcbr_io.read_board(cp).get("vipin") == b.get("vipin"), lines)


def main(argv):
    exe, base_py, tmp = None, None, None
    i = 1
    while i < len(argv):
        if argv[i] == "--exe":
            exe = argv[i + 1]
            i += 2
        elif argv[i] == "--base-py":
            base_py = argv[i + 1]
            i += 2
        elif argv[i] == "--tmp":
            tmp = argv[i + 1]
            i += 2
        else:
            i += 1
    # a fresh folder per run (nothing is deleted: no stale state to clear)
    tmp = os.path.join(tmp or os.path.join(os.environ.get("TEMP", HERE), "test_s1e_vipnofit"),
                       "run_%d_%d" % (int(time.time()), os.getpid()))
    os.makedirs(tmp)
    t_io_and_copy(tmp)
    cases = t_planner(tmp, base_py)
    t_side_by_side(tmp, base_py)
    if exe:
        for (bp, nets, ta, n, tag) in cases:
            t_realise(tmp, exe, bp, nets, ta, n, tag)
    else:
        print("SKIP  realise (no --exe)")
    n_ok = sum(1 for _, ok in RESULTS if ok)
    print("%d / %d PASS" % (n_ok, len(RESULTS)))
    return 0 if n_ok == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
