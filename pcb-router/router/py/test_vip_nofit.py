"""PCBR_VIP=nofit, router side (design\\VIP_NOFIT_RULE_20261120.md sections 1-4 with A1-A7, section 6): S0's own
no-fit list (py\\nofit_list.py) on synthetic packages, each margin computed by hand in integer nm, and the S0 hook's
switch semantics (ingest.vip_nofit_block): FP vip only on the listed package; a package off the list, side by side
with a listed one, is untouched; PCBR_VIP unset / 1 do not reach the hook.

No KiCad and no pcbr.   venv python -B -I router/py/test_vip_nofit.py
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ingest  # noqa: E402
import nofit_list as nl  # noqa: E402

RES = []


def check(name, ok, info=""):
    RES.append((name, bool(ok), info))


def grid_pkg(ref, fid, n, m, pitch, dia, x0=10_000_000, y0=10_000_000, nets=None, shape="circle", rr=0,
             skip=(), start_pid=0, local=(), deg=0.0, py=None, hclr=0, clr=100000):
    """A full n x m ball grid (pads[pid] dicts) with its package record."""
    py = py or pitch
    pads, pids = {}, []
    pid = start_pid
    for j in range(m):
        for i in range(n):
            if (i, j) in skip:
                continue
            x, y = x0 + i * pitch, y0 + j * py
            net = nets(i, j) if nets else 1 + pid
            g = {"shape": shape, "cx": x, "cy": y, "w": dia, "h": dia, "deg": deg, "rr": rr}
            pads[pid] = {"num": "%s%d" % (chr(65 + j), i + 1), "net": net, "x": x, "y": y, "geom": g,
                         "clr": clr, "hclr": hclr, "local": pid in local}
            pids.append(pid)
            pid += 1
    ring = [(x0 - pitch // 2, y0 - py // 2), (x0 + (n - 1) * pitch + pitch // 2, y0 - py // 2),
            (x0 + (n - 1) * pitch + pitch // 2, y0 + (m - 1) * py + py // 2),
            (x0 - pitch // 2, y0 + (m - 1) * py + py // 2)]
    pk = {"ref": ref, "fid": fid, "layer": 0, "px": pitch, "py": py, "fp_xy": (x0, y0), "fp_deg": 0.0,
          "ball_box": ring, "pads": pids}
    return pk, pads, pid


def ctx_for(npads, board=None, vrows=None, crules=None, regions=None, first=None, refs=None, ncls=None,
            impl=False, via_own=None, unclear=None):
    nets = max(npads) + 2
    return {"net_cls": ncls or [0] * (nets + 10), "class_names": ["Default", "B"], "sid_t": 0,
            "vrows": vrows if vrows is not None else [{"cls": 0, "sid": 0, "rid": 0, "dia": 800000, "drill": 400000}],
            "via_own": via_own or {0: (100000, 0), 1: (100000, 0)},
            "nc_clr": [100000, 100000],
            "board": board or {"min_clearance": 0, "hole_clearance": 0, "min_via_diameter": 400000,
                               "min_through_drill": 200000, "min_annular": 0},
            "implausible": impl, "crules": crules or [], "unclear": unclear or [], "regions": regions or [],
            "first_rule_rid": first if first is not None else len(regions or []),
            "fp_refs": refs or ["U1", "U2", "U3"], "via_min_padstack": ingest.via_min_padstack,
            "designer_unset": ingest.designer_unset, "floor_bga_nm": ingest.FAB_FLOOR_BGA_NM}


def one(pk, pads, ctx):
    r = nl.compute([pk], pads, ctx)
    return (r["nofit"] + r["fits"])[0], r


# 1. 0.50 mm pitch, 0.30 mm balls, board minimum 400/200, c = 100 um (own clearances): the cell site is
#    0.25 * sqrt(2) mm = 353 553.39 nm from four ball centres: dist = 203 553.39; need 200 000 + 100 000 ->
#    margin -96 446.61 -> floor -96 447; listed
pk, pads, _ = grid_pkg("U1", 0, 4, 4, 500000, 300000)
rec, r = one(pk, pads, ctx_for(pads))
exp = math.floor(250000 * math.sqrt(2) - 150000 - 300000)
check("0.50 mm / 0.30 mm balls listed, margin by hand", rec["nofit"] and rec["margin_nm"] == exp,
      (rec["margin_nm"], exp, rec["via"], rec["side"]))
check("best candidate is the board minimum 400/200", rec["via"] == [400000, 200000] and rec["via_src"] == "board minimum",
      (rec["via"], rec["via_src"]))
check("cells = 9 on a 4 x 4 grid", rec["cells"] == 9, rec["cells"])
check("record fields of section 4", all(k in rec for k in ("ref", "pitch_nm", "pad", "via", "via_src", "clearance_nm",
                                                           "hole_clearance_nm", "margin_nm", "side", "cells", "reason")),
      sorted(rec))
check("reason line", rec["reason"].startswith("0.50 mm pitch, 0.30 mm pads: the best via 400/200 misses by 96"),
      rec["reason"])

# 2. 0.80 mm pitch, 0.40 mm balls: dist = 0.4 * sqrt(2) mm - 0.2 mm = 365 685.42; need 300 000 -> fits +65 685
pk, pads, _ = grid_pkg("U2", 1, 4, 4, 800000, 400000)
rec, r = one(pk, pads, ctx_for(pads))
exp = math.floor(400000 * math.sqrt(2) - 200000 - 300000)
check("0.80 mm / 0.40 mm balls fit, margin by hand", (not rec["nofit"]) and rec["margin_nm"] == exp and not r["list"],
      (rec["margin_nm"], exp))

# 3. a margin of exactly 0 fits: 3-4-5 geometry. Balls 600 000 apart in x, 800 000 in y: the site is 500 000 from
#    each centre; ball dia 400 000 (r 200 000), via 400 000 (D/2 200 000), c 100 000 -> 500 000 - 200 000 - 300 000 = 0
pk, pads, _ = grid_pkg("U1", 0, 2, 2, 600000, 400000, py=800000)
rec, r = one(pk, pads, ctx_for(pads))
check("margin exactly 0 fits (exact integers)", rec["margin_nm"] == 0 and not rec["nofit"], (rec["margin_nm"], rec["nofit"]))
# one nm more clearance: -1, listed
c1 = ctx_for(pads, via_own={0: (100001, 0)})
rec, r = one(pk, pads, c1)
check("one nm more clearance misses by 1 nm", rec["margin_nm"] == -1 and rec["nofit"], (rec["margin_nm"], rec["nofit"]))

# 4. no cell: a single row (staggered or 1 x n), never listed
pk, pads, _ = grid_pkg("U1", 0, 8, 1, 500000, 300000)
rec, r = one(pk, pads, ctx_for(pads))
check("no cell: never listed", rec["cells"] == 0 and not rec["nofit"] and not r["list"], (rec["cells"], rec["nofit"]))
stag = {}
pk0, p0, _ = grid_pkg("U1", 0, 8, 8, 500000, 300000)
keep = [q for q in pk0["pads"] if (int((p0[q]["x"] - 10_000_000) / 500000) + int((p0[q]["y"] - 10_000_000) / 500000)) % 2 == 0]
pk0["pads"] = keep
rec, r = one(pk0, {q: p0[q] for q in keep}, ctx_for(p0))
check("checkerboard (staggered) array: no cell, never listed", rec["cells"] == 0 and not r["list"], rec["cells"])

# 5. a depopulated centre: the cells around it are gone, the others count
pk, pads, _ = grid_pkg("U1", 0, 5, 5, 500000, 300000, skip={(2, 2)})
rec, r = one(pk, pads, ctx_for(pads))
check("depopulated centre: 16 - 4 = 12 cells", rec["cells"] == 12, rec["cells"])

# 6. local clearance override (A4): the pad's own value (KiCad floors it at the board minimum) ahead of the rules;
#    every pad 50 um own: c = 50 um, unmakeable? 50 000 is not < FAB_UNMAKEABLE_NM -> stays 50 000
pk, pads, _ = grid_pkg("U1", 0, 4, 4, 500000, 300000, local=set(range(16)), clr=50000)
cr = [{"type": "clearance", "ok": True, "layers": None, "min": 200000, "rule": "big", "terms": [("*", "*", "*", "*")]}]
rec, r = one(pk, pads, ctx_for(pads, crules=cr))
check("A4 local override ahead of a DRU rule", rec["clearance_nm"] == 50000 and rec["clearance_src"].startswith("local"),
      (rec["clearance_nm"], rec["clearance_src"]))
# without the override the DRU rule (it matches everything) gives 200 um
pk, pads, _ = grid_pkg("U1", 0, 4, 4, 500000, 300000)
rec, r = one(pk, pads, ctx_for(pads, crules=cr))
check("DRU clearance rule replaces the own clearances", rec["clearance_nm"] == 200000, rec["clearance_nm"])
# an unmakeable clearance (designer_unset, < 50 um) becomes FAB_FLOOR_BGA_NM
cr2 = [dict(cr[0], min=30000, rule="tiny")]
rec, r = one(pk, pads, ctx_for(pads, crules=cr2))
check("unmakeable clearance -> 0.0762 mm", rec["clearance_nm"] == 76200, rec["clearance_nm"])

# 7. a DRU rule whose area does not hold the ball-box centre is plainly excluded (A5): region 1 far away
far = [{"name": "board", "polys": [], "layers": "*"},
       {"name": "area:far", "layers": "*", "polys": [[[(0, 0), (1000, 0), (1000, 1000), (0, 1000)]]]}]
near = [far[0], {"name": "area:near", "layers": "*",
                 "polys": [[[(9_000_000, 9_000_000), (13_000_000, 9_000_000), (13_000_000, 13_000_000),
                             (9_000_000, 13_000_000)]]]}]
crA = [{"type": "clearance", "ok": True, "layers": None, "min": 60000, "rule": "area_small",
        "terms": [("*", ("R1",), "*", "*")]}]
rec, r = one(pk, pads, ctx_for(pads, crules=crA, regions=far, first=1))
check("area rule outside the ball box: excluded", rec["clearance_nm"] == 100000, rec["clearance_nm"])
rec, r = one(pk, pads, ctx_for(pads, crules=crA, regions=near, first=1))
check("area rule holding the ball-box centre: applies", rec["clearance_nm"] == 60000, rec["clearance_nm"])
# a DRU via minimum inside that area adds a smaller candidate (400 / 200 -> 300 / 150 with annular 75)
crV = [{"type": "hole_size", "ok": True, "layers": None, "min": 150000, "rule": "vmin", "terms": [("*", ("R1",), "*", "*")]},
       {"type": "via_diameter", "ok": True, "layers": None, "min": 300000, "rule": "vmin", "terms": [("*", ("R1",), "*", "*")]}]
rec, r = one(pk, pads, ctx_for(pads, crules=crV, regions=near, first=1))
check("DRU via minimum at the ball box: a candidate 300/150", [300000, 150000, "DRU vmin"] in rec["candidates"]
      and rec["via"] == [300000, 150000], (rec["candidates"], rec["via"]))
rec, r = one(pk, pads, ctx_for(pads, crules=crV, regions=far, first=1))
check("DRU via minimum of an area elsewhere: no candidate", all(c[:2] != [300000, 150000] for c in rec["candidates"]),
      rec["candidates"])

# 8. HDI-only minimum drill (in [50, 150) um): the minimum padstack is dropped, the class padstack stays
bh = {"min_clearance": 0, "hole_clearance": 0, "min_via_diameter": 250000, "min_through_drill": 100000, "min_annular": 0}
rec, r = one(pk, pads, ctx_for(pads, board=bh))
check("HDI-only minimum dropped, class padstack kept", rec["via"] == [800000, 400000] and rec.get("hdi_dropped"),
      (rec["via"], rec.get("hdi_dropped")))

# 9. hole margin binds: h 250 um, drill 200 -> need = max(200 + 100, 100 + 250) = 350 um on the hole side
pk, pads, _ = grid_pkg("U1", 0, 4, 4, 650000, 350000, hclr=250000)
rec, r = one(pk, pads, ctx_for(pads))
exp = math.floor(325000 * math.sqrt(2) - 175000 - 350000)
check("hole side binds, margin by hand", rec["side"] == "hole" and rec["margin_nm"] == exp, (rec["side"], rec["margin_nm"], exp))

# 10. A6: a listed reference held by two footprints -> not computed
pk, pads, _ = grid_pkg("U1", 0, 4, 4, 500000, 300000)
r = nl.compute([pk], pads, ctx_for(pads, refs=["U1", "U1", "U2"]))
check("A6: shared listed reference -> not computed", r["not_computed"] and "U1" in r["not_computed"], r["not_computed"])

# 11. roundrect and rotated 90 degrees, exact: 0.50 mm pitch, 0.30 x 0.30 roundrect r 0.075 at 90 degrees.
#     Core square half side 75 000; the site lies on the diagonal: dist to the core corner = sqrt(2) * 175 000;
#     minus r 75 000 = 172 487.37; need 300 000 -> -127 512.63 -> floor -127 513
pk, pads, _ = grid_pkg("U1", 0, 4, 4, 500000, 300000, shape="roundrect", rr=75000, deg=90.0)
rec, r = one(pk, pads, ctx_for(pads))
exp = math.floor(175000 * math.sqrt(2) - 75000 - 300000)
check("roundrect at 90 degrees, exact", rec["margin_nm"] == exp and rec["pad"]["shape"] == "roundrect", (rec["margin_nm"], exp))

# 12. no-net balls are distinct nets (A3): every ball without a net -> c from the own clearances, still a pair
pk, pads, _ = grid_pkg("U1", 0, 4, 4, 500000, 300000, nets=lambda i, j: 0)
rec, r = one(pk, pads, ctx_for(pads))
check("no-net balls: distinct nets, listed", rec["nofit"] and rec["clearance_nm"] == 100000, (rec["nofit"], rec["clearance_nm"]))

# 13. listed and non-listed side by side, through the S0 hook (ingest.vip_nofit_block with a stand-in input
#     builder): FP vip only on the listed one, its bga_packages entry labelled POFV, the other untouched
pkA, padsA, nxt = grid_pkg("U1", 0, 4, 4, 500000, 300000)
pkB, padsB, _ = grid_pkg("U2", 1, 4, 4, 800000, 400000, x0=30_000_000, start_pid=nxt)
allp = dict(padsA)
allp.update(padsB)
ctx13 = ctx_for(allp)
real_inputs = ingest.vip_nofit_inputs
ingest.vip_nofit_inputs = lambda *a, **k: ([pkA, pkB], allp, ctx13)
try:
    fps = [{"ref": "U1", "vip": False}, {"ref": "U2", "vip": False}, {"ref": "R1", "vip": False}]
    log = {"fp_field": [], "board_setup": {}, "board_setup_all_fps": 0, "switch": True, "bga_packages": []}
    cnt = {}
    model = {}
    s0pk = [{"fid": 0, "ref": "U1", "pads": pkA["pads"]}, {"fid": 1, "ref": "U2", "pads": pkB["pads"]}]
    # n_cu 6: a board the layer gate allows (director 11-26), the 11-22 behaviour
    ingest.vip_nofit_block(None, None, None, fps, s0pk, log, cnt,
                           {"fab_via": {"Default": {"rule_padstacks": [[800000, 400000]], "min": [400000, 200000]}},
                            "n_cu": 6},
                           model=model)
    # the same with the listed package failing the judge's BGA-box minimum: no record, reported
    log2 = {"fp_field": [], "board_setup": {}, "board_setup_all_fps": 0, "switch": True, "bga_packages": []}
    model2 = {}
    ingest.vip_nofit_block(None, None, None, [dict(f) for f in fps], s0pk, log2, {},
                           {"fab_via": {"Default": {"rule_padstacks": [[800000, 400000]], "min": [450000, 200000]}},
                            "n_cu": 6},
                           model=model2)
finally:
    ingest.vip_nofit_inputs = real_inputs
check("side by side: FP vip left as declared (the grant is VIPIN)", [f["vip"] for f in fps] == [False, False, False],
      [f["vip"] for f in fps])
check("side by side: one VIPIN record, the listed footprint and its class",
      model.get("vipin") == [{"fid": 0, "cls": 0, "sid": 0, "dia": 400000, "drill": 200000}], model.get("vipin"))
check("side by side: bga_packages = the list, POFV label", [(e["ref"], e["label"]) for e in log["bga_packages"]]
      == [("U1", ingest.VIP_POFV_LABEL)], log["bga_packages"])
check("side by side: mode nofit, records for both", log["mode"] == "nofit" and [x["ref"] for x in log["nofit"]] == ["U1"]
      and [x["ref"] for x in log["nofit_fits"]] == ["U2"], (log.get("mode"), log.get("nofit")))
check("in-pad via: the board minimum 400/200, at least the judge's BGA-box minimum, record written",
      log["in_pad_via"]["U1"]["Default"]["via"] == [400000, 200000] and log["in_pad_via"]["U1"]["Default"]["judge_ok"]
      and log["in_pad_via"]["U1"]["Default"]["record"], log["in_pad_via"])
check("counts: the report's vip_bga_packages = the list; the switch's own counts in the via_in_pad block only",
      cnt == {"vip_bga_packages": 1} and log["counts"] == {"vip_nofit_arrays": 1, "vip_nofit_fit_arrays": 1,
                                                          "vipin_records": 1, "vip_inpad_judge_conflicts": 0},
      (cnt, log.get("counts")))
check("judge conflict: listed, reported, no VIPIN record", "vipin" not in model2
      and log2["in_pad_via"]["U1"]["Default"]["record"] is False and [e["ref"] for e in log2["bga_packages"]] == ["U1"],
      (model2, log2["in_pad_via"]))

# 14. the in-pad via below the judge's BGA-box minimum is reported, never chosen silently
ip = nl.inpad_padstacks(pkA, [0], ctx13, {"Default": {"rule_padstacks": [[800000, 400000]], "min": [450000, 200000]}})
check("in-pad via below fab_via.min: judge_ok false with why", ip[0]["judge_ok"] is False and "below" in ip[0]["why"]
      and ip[0]["via"] == [400000, 200000], ip)

# 15. the switch: ingest's run_one reaches the hook only with PCBR_VIP=nofit; PCBR_VIP=1 keeps its loop
import inspect  # noqa: E402
src = inspect.getsource(ingest.run_one)
check("run_one: the hook is guarded by vip_mode == 'nofit'", 'if not href and vip_mode == "nofit":' in src)
check("run_one: the PCBR_VIP=1 loop is guarded by vip_mode == '1'", 'if vip_mode == "1":' in src)
check("run_one: switch on for 1 and nofit", '"switch": vip_mode in ("1", "nofit")' in src)

# 16. the layer gate (the director's ruling 11-26, point 2): an in-pad via only on a board with >= 6 copper layers, or
#     on H31 / H32 by the original's sha256; the gate withholds the grant (VIPIN), never the list (bga_packages, POFV)
H31 = "430a3b232c9b6e8219fbd726fc47128079de88286b93ab543ed676d9634188c1"
H32 = "000e11b99a3446da47099c9f1c698cb2266668149edc368152b7d63dcc8a530d"
OTHER = "ab" * 32
g = ingest.vip_layer_gate
check("gate: 6 and 8 copper layers allowed", g(6, None)["allowed"] and g(8, OTHER)["allowed"], (g(6, None), g(8, OTHER)))
check("gate: 4 layers, unknown sha or none: not allowed", not g(4, OTHER)["allowed"] and not g(4, None)["allowed"]
      and not g(2, OTHER)["allowed"], (g(4, OTHER), g(4, None)))
check("gate: H31 and H32 by sha, 4 layers: allowed and named", g(4, H31)["allowed"] and g(4, H31)["named"] == "H31"
      and g(4, H32)["allowed"] and g(4, H32)["named"] == "H32", (g(4, H31), g(4, H32)))
check("gate: unknown layer count not allowed", not g(None, OTHER)["allowed"], g(None, OTHER))


def gated_run(n_cu, sha):
    """test 13's two packages through vip_nofit_block on a board of n_cu layers and original sha256 `sha`"""
    real = ingest.vip_nofit_inputs
    ingest.vip_nofit_inputs = lambda *a, **k: ([pkA, pkB], allp, ctx13)
    try:
        fps_ = [{"ref": "U1", "vip": False}, {"ref": "U2", "vip": False}, {"ref": "R1", "vip": False}]
        log_ = {"fp_field": [], "board_setup": {}, "board_setup_all_fps": 0, "switch": True, "bga_packages": []}
        cnt_, model_ = {}, {}
        ctx_ = {"fab_via": {"Default": {"rule_padstacks": [[800000, 400000]], "min": [400000, 200000]}}, "n_cu": n_cu}
        if sha is not None:
            ctx_["orig_sha"] = sha
        ingest.vip_nofit_block(None, None, None, fps_, s0pk, log_, cnt_, ctx_, model=model_)
        return log_, cnt_, model_, fps_
    finally:
        ingest.vip_nofit_inputs = real


lg4, cn4, md4, fp4 = gated_run(4, OTHER)
check("gated 4-layer board: the POFV list unchanged (= the no-fit list, as on an allowed board)",
      [(e["ref"], e["label"]) for e in lg4["bga_packages"]] == [(e["ref"], e["label"]) for e in log["bga_packages"]]
      == [("U1", ingest.VIP_POFV_LABEL)] and [x["ref"] for x in lg4["nofit"]] == ["U1"], lg4["bga_packages"])
check("gated 4-layer board: no VIPIN record, in_pad_via record false with layer_gate false, gate recorded",
      "vipin" not in md4 and lg4["in_pad_via"]["U1"]["Default"]["record"] is False
      and lg4["in_pad_via"]["U1"]["Default"]["layer_gate"] is False and lg4["layer_gate"]["allowed"] is False
      and lg4["layer_gate"]["n_cu"] == 4 and lg4["counts"]["vipin_records"] == 0, (md4, lg4["in_pad_via"], lg4["layer_gate"]))
check("gated 4-layer board: report count vip_bga_packages = the list (1), FP vip as declared",
      cn4 == {"vip_bga_packages": 1} and [f["vip"] for f in fp4] == [False, False, False], (cn4, fp4))
lg31, cn31, md31, _ = gated_run(4, H31)
lg8, cn8, md8, _ = gated_run(8, OTHER)
for nm, lg_, md_ in (("H31 (4 layers, by sha)", lg31, md31), ("an 8-layer board", lg8, md8)):
    check("%s: the 11-22 behaviour (records, list and in_pad_via as on the 6-layer run)" % nm,
          md_.get("vipin") == model.get("vipin") == [{"fid": 0, "cls": 0, "sid": 0, "dia": 400000, "drill": 200000}]
          and lg_["bga_packages"] == log["bga_packages"] and lg_["in_pad_via"] == log["in_pad_via"]
          and lg_["layer_gate"]["allowed"] is True, (md_, lg_["layer_gate"]))
import pipeline  # noqa: E402
src_p = inspect.getsource(pipeline._run_board)
check("row: the POFV count pofv_final on every board of a nofit run (0 without VIPIN), behind _vip_nofit_on",
      'row.setdefault("vip_nofit", {})["pofv_final"] = (' in src_p and '{"vias": 0, "padstacks": {}}' in src_p
      and src_p.index("if _vip_nofit_on() and os.path.exists(p(\"board.pcbr\")):") < src_p.index('["pofv_final"]'), "")
import hashlib  # noqa: E402
_was = os.environ.pop("PCBR_VIP", None)
try:
    a_off = pipeline._vip_orig_sha_args(pipeline.__file__)
    os.environ["PCBR_VIP"] = "1"
    a_one = pipeline._vip_orig_sha_args(pipeline.__file__)
    os.environ["PCBR_VIP"] = "nofit"
    a_on = pipeline._vip_orig_sha_args(pipeline.__file__)
finally:
    os.environ.pop("PCBR_VIP", None)
    if _was is not None:
        os.environ["PCBR_VIP"] = _was
with open(pipeline.__file__, "rb") as f_:
    want_sha = hashlib.sha256(f_.read()).hexdigest()
check("pipeline S0: --orig-sha <the original's sha256> on `one` only under PCBR_VIP=nofit ([] unset and 1)",
      a_off == [] and a_one == [] and a_on == ["--orig-sha", want_sha]
      and '[_kicad_py(), ingest, "one", inp, wd, "--id", bid] + _vip_orig_sha_args(orig)' in src_p, (a_off, a_one, a_on))
src_r = inspect.getsource(ingest.ingest_router)
check("ingest_router: --orig-sha only under PCBR_VIP=nofit (the argv as before when off)",
      'if os.environ.get("PCBR_VIP", "0") == "nofit":' in src_r and '"--orig-sha"' in src_r
      and 'one_args = ["one", inp, outdir, "--id", bid]' in src_r, "")

bad = [x for x in RES if not x[1]]
for name, ok, info in RES:
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else "   " + repr(info)[:400]))
print("%d / %d PASS" % (len(RES) - len(bad), len(RES)))
sys.exit(1 if bad else 0)
