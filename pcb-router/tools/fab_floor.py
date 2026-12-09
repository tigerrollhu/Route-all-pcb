"""KiCad python: criterion 2's fab-floor checks on a routed board. User ruling 11-14 as amended 11-14 evening
("designer values stand"; MERGED.md 2.15 and P9). These are absolute checks on our board, with no comparison
against the human.

Rule text (one definition: router\\py\\ingest.py's constants and designer_unset(), design\\unified\\CONSTANTS.md
rows 21-24):
- Designer values stand. A class, DRU or board-minimum track width or clearance is the board's own process spec,
  and the vendor floor never raises it. The exception is an unmakeable value, treated as unset (the floor applies):
  - a value below FAB_UNMAKEABLE_NM (0.05 mm);
  - a value below FAB_DESIGNER_MIN_NM (0.0762 mm, provisional) on a board whose settings are implausible, i.e.
    any of its width / clearance settings lies in (0, 0.05) mm (judge report fab_rule.implausible_settings);
  - 0, KiCad's "no minimum" (unset, but no sign of an implausible board).
  From 0.0762 mm up a value always stands.
- BGA fan-out region: the area of a BGA package. A package is a pin array (plan_escape.find_arrays) whose pads are
  all SMD on one outer copper layer and whose ball box (on-grid ball centres +- half a pitch) holds no other
  footprint with pads on that layer (net ties do not count); a module's land pattern or a connector field around
  other parts is not a package. The region is the axis-aligned box of the ball box and the footprint's courtyard
  on that side, grown by FAB_BGA_MARGIN_NM (0.5 mm) on every side. It is never a whole module. The judge side's
  ingest_report.json lists them (fab_bga_regions; arrays_not_bga gives each rejected array's reason).
- Per track of net n, S0 class c, copper layer L:
  - cw = the class or DRU rule width of c on L (the smallest over region 0 and the DRU rule regions; unset when
    unmakeable);
  - rmin = the board's rule minimum for c on L (board setup, DRU minimum);
  - F = 0.0889 mm, or 0.0762 mm when the track touches a BGA fan-out region.
- C2 types:
  - fab_floor_width: a track of a net that is neither impedance-controlled nor a diff pair, narrower than
    min(cw - neck_tol(cw), max(rmin, F)).
  - A track is necked only when it is narrower than cw by more than neck_tol(cw) = max(NECK_TOL_MIN_NM = 5 um,
    the gap between cw and its nearest whole-mil value) (director 11-14: H04's DQS5_N at 0.256 mm = 10 mil in a
    0.26 mm class is rounding, not a neck; a few um is far below any fab's etch tolerance). The class value in
    fab_floor_width carries the same tolerance.
  - impedance_neck: an impedance-controlled or diff-pair net routes at its opt width (the matched DRU rule's opt,
    else the class diff-pair width, else the class track width). A necked track of such a net counts when it is
    narrower than its allowed neck: dm = the matched DRU track_width rule's own min, where that min is below opt
    (judge report fab_rule.class_dru_min_nm), lets it neck anywhere down to max(dm, board minimum, F); without
    one (director 11-14: "the old rule stands") it may neck only inside a BGA fan-out region, down to
    max(rmin, 0.0762 mm).
  - pair_neck_mismatch (coordinator 11-14, A20's intent: the pair necks over the same stretch and stays
    coupled): a KiCad diff pair with a necked track on either member whose two necked lengths differ by more
    than FAB_PAIR_NECK_TOL_NM (0.5 mm), or with a necked track that neither lies wholly inside one BGA fan-out
    region nor is allowed anywhere by a DRU min (above).
  - fab_floor_clearance: copper spacing of a track (to tracks, pads, zones, vias) under min(d, max(bmin, F)), where
    d is the designer clearance of the two items as KiCad resolves it from the board's own rules (net classes,
    DRU rules such as H01's 0.1 mm under the FPGA, local overrides; an unmakeable value is unset) and bmin is the
    board's minimum clearance (0 when unmakeable). Measured by kicad-cli DRC of a copy under the board's own
    .kicad_pro and .kicad_dru, every unmakeable net-class or DRU clearance replaced by max(bmin, 0.0889 mm): a
    clearance violation there that involves a track counts when its actual spacing is also under max(bmin, F).
- Disclosure only, never part of a verdict:
  - our narrowest track and, with --human, the human's (finer_than_human);
  - pair_gap_neck (coordinator 11-15: an output column, not a C2 type; a net-class DP gap is not a KiCad DRC rule,
    and a DRU diff_pair_gap rule is already checked by KiCad's DRC under criterion 2), counted on our board and,
    with --human, on the human's (human_pair_gap_neck). A KiCad diff pair's opt gap is the matched DRU
    diff_pair_gap rule's opt on that layer, else the net class's diff-pair gap (none when the class's DP values
    are KiCad's defaults; judge report fab_rule.pair_gap_nm). A stretch where its two members' straight segments
    run side by side (parallel within 0.5 degrees, overlapping >= 10 um) at an edge gap under opt - neck_tol(opt)
    is counted, one per pair, unless the DRU rule's own min below opt allows it anywhere (gap >= max(min, board
    minimum clearance, F)) or the stretch touches a BGA fan-out region (gap >= max(board minimum clearance,
    0.0762 mm)). Arcs are not measured.
  - human_via_below_class (with --human): via_below_class (below) counted on the human's board.
  - human_impedance_neck and human_fab_by_type (with --human; coordinator 11-15): fab_floor_width, impedance_neck
    and pair_neck_mismatch as above, counted on the human's board (no clearance DRC), beside ours. A designer often
    routes pairs at the class track width, below the class DP width (HT: H21, H15, H06, H24); whether that counts
    as a failure is on the user's list, and until then the rule above stands for our board.
- Router contract, not a C2 type (coordinator 11-15: a class's via size is a placement default, not a KiCad DRC
  rule; KiCad's DRC under criterion 2 checks the via minimums, diameter, hole and annular width):
  - via_below_class (user rule 11-14, PCBR_BGA_MINVIA): a through via smaller (diameter or drill) than every
    through padstack its class's rules give (judge report fab_via.<class>.rule_padstacks: the VIARULE padstacks
    of region 0 and the DRU rule regions) counts unless it lies wholly inside a BGA fan-out region and is at least
    the class's minimum padstack (fab_via.<class>.min). On our board any count fails the row as a router-contract
    violation (output router_contract, bench row router_contract_violations), never C2 and never a pass; with
    PCBR_BGA_MINVIA off the router places no such via.
  - via_in_pad (coordinator 11-15, package 1115f; KiCad 9's DRC does not flag a via inside an SMD pad of its own
    net, judge 4d29a1b lk_vipdrc.py): a via of ours (any type) whose copper on a layer it spans (its annulus where
    it is flashed, else its drill) overlaps the copper of a surface pad (SMD or edge-connector attribute; a
    through-hole pad does not count) of any net on that layer (PAD.HitTest with accuracy radius - 1, which KiCad
    takes as an edge distance up to the radius, so a land that only touches the pad counts too; A 11-15, five exact
    tangents among PW-679's human vias). One count per via. Exempt, and reported as their own columns, never a failure:
    - via_in_pad_nofit (user ruling 11-20: 只在放不下时允许, relayed by the director; the one definition is
      design\\VIP_NOFIT_RULE_20261120.md, sections 1-5; tools\\vip_nofit.py): via-in-pad is allowed only on a BGA
      package where, by the board's own rules (via size, clearance, pads), a through via really does not fit between
      the balls; every other array still forbids it. The judge computes its own no-fit list with its own code
      (vip_nofit.board_table, with the spec's amendments A1-A7: the judge report's fab_bga_regions, fab_via and
      fab_rule; the ORIGINAL board file's pads, setup, rule areas and courtyards (--human, else the judge report's
      "pcb"; without it the list is not computed; the arrays' pads are compared with the routed board's,
      pads_vs_routed); the rules of the board's own project file (own.kicad_pro on the seven boards that have none:
      --project, the file the clearance DRC loads) and its .kicad_dru) and never takes the router's. A listed array
      is the footprint itself: a listed reference that is not one footprint makes the list not computed, and the
      exemption matches pads by footprint. On a row whose router S0 report (--router-report) has via_in_pad.switch on (mode "nofit",
      or the old all-BGA PCBR_VIP=1 without a mode), the router's list is its bga_packages labelled "requires filled
      via-in-pad (POFV)". It must equal the judge's list: when it does not (or the judge's list could not be
      computed), router_contract.checked is false with why "via-in-pad no-fit lists differ: router-only [...],
      judge-only [...]", so the row fails all4 as not checked, and no POFV exemption applies. With equal lists a via
      whose overlapped pads all belong to packages on the judge's list counts as via_in_pad_nofit; a via touching
      any pad of an unlisted footprint stays type (ii). With the switch off there is no POFV exemption. The judge's
      list (and its fit table, one record per array that fits) is written either way, as disclosure
      (via_in_pad_nofit_judge; via_in_pad_nofit_router, via_in_pad_nofit_match);
    - via_in_pad_pofv: the 11-15 exemption of every labelled BGA package on a PCBR_VIP row; under the 11-20 ruling it
      is never given (always 0), and the column stays for the rows judged before it;
    - via_in_pad_declared: a via whose overlapped pads all belong to footprints the board file declares via-in-pad
      for (S0's default, director 11-14 (a): a VIA_IN_PAD / VIP footprint field, or the board setup's filled +
      capped vias, which covers every footprint). Under a pin the declaration is the pin's (--vip-decl, the pin
      job's from the board file; AUDIT_MERGED M44 D, JUDGE_MERGED 1.2 / 1.10; v7 fix), never the router report's;
      the output records what was read: via_in_pad_block (the router report's block as in the file),
      via_in_pad_report {path, sha256}, via_in_pad_pin {fp_field, board_setup}.
    Every other count is split by pad type (coordinator 11-15, package 1115g; tools\\vip_kind.py, read from the
    board file by tools\\kpcb_lite.py):
    - type (i), exposed or thermal pad (rules H heatsink, E exposed / tab pad, P paste reduction or window, Z
      zone-connected ground / power; vip_kind's docstring is the rule): via_in_pad_exposed, a column only, never a
      failure, by the owner's ruling (RULES_FROZEN.md section 4, 2026-11-16 13:19; thermal vias in an exposed pad
      are standard practice);
    - type (ii), any other surface pad (or a pad of another net): router_contract.via_in_pad, which fails the row.
    Without --router-report no package is exempt as no-fit; without --router-report and --vip-decl nothing is.
  - Cost columns, per board, never part of a verdict (user ruling 11-20): via_in_pad_used = via_in_pad_nofit +
    via_in_pad_pofv + via_in_pad_declared; process_tier "需要树脂塞孔 (filled and capped via-in-pad, POFV)" when
    via_in_pad_used > 0, else "standard". Both are in router_contract and at the top level of the output.
- Disclosure only, with --human: human_via_in_pad (all, nothing exempt), split as human_via_in_pad_exposed /
  human_via_in_pad_other. Measured on PW-679's human boards (lk_vip_kpcb.py with kpcb_lite's pad-offset fix of 11-15,
  per via equal to a KiCad listing, lk_vip_kicad_list.py: 884 / 884): 85 boards with a via in a pad, 83 of them with
  type (ii) (835 vias, none on another net's pad), 2 with type (i) only; 49 type (i) vias. (The figure before the fix,
  834 + 2 other-net, came from pads with a (drill (offset ..)) read at their anchor.)

- Inputs (coordinator 11-15): fab_inputs = "landing" when the judge report has the blocks of S0 05a3269
  (fab_rule.class_dru_min_nm, fab_rule.pair_gap_nm, fab_via with rule_padstacks), else "pre-landing" with
  fab_inputs_missing listing them. The checks then run without the missing blocks (no DRU-min necks, no pair-gap
  windows); without fab_via or its rule_padstacks, via_below_class / human_via_below_class are "not checked"
  (null), never 0. via_in_pad reads the pads of the routed board itself; when they cannot be read (an error, or a
  board with vias and no pads) it is "not checked" (null). router_contract.checked is true only when every contract
  type was checked. A report without fab_rule at all fails (rc 3).

  KiCad9 python fab_floor.py <routed.kicad_pcb> <out.json> --report <judge ingest_report.json>
                             [--router-report <router ingest_report.json>] [--vip-decl <via_in_pad_decl.json>]
                             [--human <orig.kicad_pcb>]
                             [--project <stem>] [--workdir DIR] [--no-drc] [--detail]
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess  # noqa: F401
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS)
sys.path.insert(0, os.path.join(ROOT, "harness"))
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
import kquiet  # noqa: E402,F401  (must precede pcbnew)
import pcbnew  # noqa: E402
from ingest import (FAB_FLOOR_NM, FAB_FLOOR_BGA_NM, FAB_PAIR_NECK_TOL_NM,  # noqa: E402  (one definition)
                    VIP_POFV_LABEL, designer_unset, is_neck, neck_tol)
sys.path.insert(0, TOOLS)
import kpcb_lite  # noqa: E402  (plain-Python board-file reader: the pad types)
import vip_kind  # noqa: E402  (type (i) / (ii): one definition with the plain-Python scans)
import vip_nofit  # noqa: E402  (user ruling 11-20: the judge's own via-in-pad no-fit list)

FAB_FLOOR_VERSION = 7   # what each version counted, and each "v7, fix k": tools\FAB_FLOOR_CHANGELOG.md (JUDGE_MERGED 7)
# version log. v7, fix (crash retry, director's ruling 3; judge design\CRASH_RETRY_FABLE.md 1.8): the clearance DRC is
# the KiCad step fab_drc of router\py\kicad_step.py; after its last failed attempt this tool writes its record to
# <out>.kicad_fail.json and exits STEP_FAILED_RC, and the JSON gains kicad_steps. No count and no other key changes.
# v7, user ruling 11-20 (via-in-pad no-fit; not a v2 F7 fix; tools\FAB_FLOOR_CHANGELOG.md): the POFV exemption is
# narrowed to the judge's own no-fit list (via_in_pad_nofit), with the list check and the cost columns. With the
# router's via-in-pad switch off every count is unchanged; the output gains the disclosure keys only.
STEP_FAILED_RC = 76
PROCESS_TIER_VIP = "需要树脂塞孔 (filled and capped via-in-pad, POFV)"   # process_tier when via_in_pad_used > 0
PROCESS_TIER_STD = "standard"
UNSET = 1 << 62
ROUTER_CONTRACT_RULE = ("user rule 11-14 / coordinator 11-15: only BGA fan-out escape vias may go below the class "
                        "via (to the class minimum, PCBR_BGA_MINVIA); any via_below_class on our board fails the row "
                        "as a router-contract violation, separate from C2. Coordinator 11-15 (1115f): a via of ours "
                        "in a surface pad (via_in_pad) fails the row the same way, unless the pad's footprint is a "
                        "PCBR_VIP package labelled '%s' or the board file declares via-in-pad for it. 1115g: only a "
                        "type (ii) pad counts; a via whose pads are all exposed / thermal pads of its own net (type "
                        "(i), tools\\vip_kind.py) is the column via_in_pad_exposed, never a failure, by the owner's "
                        "ruling (RULES_FROZEN.md section 4, 2026-11-16 13:19). User ruling 11-20: 只在放不下时允许 "
                        "(design\\VIP_NOFIT_RULE_20261120.md, the one definition): via-in-pad is allowed only on a BGA "
                        "package where, by the board's own rules (via size, clearance, pads), a through via does not "
                        "fit between the balls. The judge computes its own no-fit list (tools\\vip_nofit.py) and never "
                        "takes the router's; with the router's switch on, its POFV-labelled list must equal the judge's "
                        "(else the contract is not checked) and only packages on the judge's list are exempt "
                        "(via_in_pad_nofit); every other array still forbids via-in-pad" % VIP_POFV_LABEL)
VIP_GRID_NM = 2000000  # spatial grid of the pad index (via_in_pad)


def _inside(p, ring):
    x, y = p
    n = len(ring)
    c = False
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / float(y2 - y1) + x1:
            c = not c
    return c


def _cross(a, b, c, d):
    def o(p, q, r):
        v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return (v > 0) - (v < 0)
    return o(a, b, c) * o(a, b, d) <= 0 and o(c, d, a) * o(c, d, b) <= 0


def touches(pts, ring):
    """A polyline (track centreline points) touches a polygon: a point inside or an edge crossing."""
    if any(_inside(p, ring) for p in pts):
        return True
    n = len(ring)
    for i in range(len(pts) - 1):
        for j in range(n):
            if _cross(pts[i], pts[i + 1], ring[j], ring[(j + 1) % n]):
                return True
    return False


def track_pts(t):
    s, e = t.GetStart(), t.GetEnd()
    pts = [(int(s.x), int(s.y))]
    if t.GetClass() == "PCB_ARC":
        m = t.GetMid()
        pts.append((int(m.x), int(m.y)))
    pts.append((int(e.x), int(e.y)))
    return pts


_PADS = {}


def pad_at(b, p, layer):
    """What a track end at p on `layer` touches: "<ref> pad <num>" (a pad on that layer whose shape holds p), else
    "in <ref>" (inside a footprint's bounding box), else "-"."""
    if not _PADS:
        _PADS["pads"] = [(pd, pd.GetBoundingBox()) for fp in b.GetFootprints() for pd in fp.Pads()]
        _PADS["fps"] = [(fp, fp.GetBoundingBox(False)) for fp in b.GetFootprints()]
    v = pcbnew.VECTOR2I(int(p[0]), int(p[1]))
    for pd, bb in _PADS["pads"]:
        if bb.Contains(v) and pd.IsOnLayer(layer):
            try:
                hit = pd.HitTest(v, 0, layer)
            except Exception:  # noqa: BLE001
                hit = pd.HitTest(v)
            if hit:
                return "%s pad %s" % (pd.GetParentFootprint().GetReference(), pd.GetNumber())
    best = None
    for fp, bb in _PADS["fps"]:
        if bb.Contains(v):
            area = bb.GetWidth() * bb.GetHeight()
            if best is None or area < best[0]:
                best = (area, fp.GetReference())
    return "in %s" % best[1] if best else "-"


def seg_len(pts):
    return sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))


GAP_PARALLEL_SIN = math.sin(math.radians(0.5))  # two straight segments run together within 0.5 degrees
GAP_MIN_OVERLAP_NM = 10000                      # side by side over at least 10 um


def coupled_gap(a, b):
    """Two straight track segments a, b = ((x0, y0), (x1, y1), width) running side by side: parallel within
    GAP_PARALLEL_SIN and overlapping along their direction by at least GAP_MIN_OVERLAP_NM. -> (edge gap nm,
    overlap nm), or None."""
    (p0, p1, wa), (q0, q1, wb) = a, b
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    ex, ey = q1[0] - q0[0], q1[1] - q0[1]
    la, lb = math.hypot(dx, dy), math.hypot(ex, ey)
    if la < 1 or lb < 1 or abs(dx * ey - dy * ex) > GAP_PARALLEL_SIN * la * lb:
        return None
    ux, uy = dx / la, dy / la
    s0 = (q0[0] - p0[0]) * ux + (q0[1] - p0[1]) * uy
    s1 = (q1[0] - p0[0]) * ux + (q1[1] - p0[1]) * uy
    lo, hi = max(0.0, min(s0, s1)), min(la, max(s0, s1))
    if hi - lo < GAP_MIN_OVERLAP_NM:
        return None
    mx = (q0[0] + q1[0]) / 2.0 - p0[0]
    my = (q0[1] + q1[1]) / 2.0 - p0[1]
    d = abs(mx * uy - my * ux)
    return d - (wa + wb) / 2.0, hi - lo


def min_track(b):
    ws = [int(t.GetWidth()) for t in b.GetTracks() if t.GetClass() in ("PCB_TRACK", "PCB_ARC")]
    return min(ws) if ws else None


def via_below(b, fab_via, net_class, boxes):
    """via_below_class on board b (docstring, router contract): a through via smaller (diameter or drill) than every
    through padstack its class's rules give (judge report fab_via.<class>.rule_padstacks: VIARULE region 0 and the
    rule regions), unless wholly inside a BGA fan-out region and at least the class's minimum padstack there.
    -> (count, first 5 examples)."""
    n_v, ex_v = 0, []
    for t in b.GetTracks():
        if t.GetClass() != "PCB_VIA":
            continue
        fv = fab_via.get(net_class.get(t.GetNetname(), ""))
        if not fv or t.GetViaType() != pcbnew.VIATYPE_THROUGH:
            continue
        try:
            vd = int(t.GetWidth(pcbnew.F_Cu))
        except TypeError:
            vd = int(t.GetWidth())
        vh = int(t.GetDrillValue())
        pads_ok = [ps for ps in (fv.get("rule_padstacks") or [fv.get("rule")]) if ps]
        if not pads_ok or any(vd >= ps[0] and vh >= ps[1] for ps in pads_ok):
            continue
        p0 = t.GetPosition()
        r_ = vd / 2.0
        ring_pts = [(p0.x - r_, p0.y - r_), (p0.x + r_, p0.y - r_), (p0.x + r_, p0.y + r_), (p0.x - r_, p0.y + r_)]
        inside = any(all(_inside(q, rg) for q in ring_pts) for rg in boxes)
        mn = fv.get("min")
        if inside and mn and vd >= mn[0] and vh >= mn[1]:
            continue
        n_v += 1
        if len(ex_v) < 5:
            ex_v.append({"net": t.GetNetname(), "dia_nm": vd, "drill_nm": vh, "rule": fv.get("rule"), "min": mn,
                         "in_bga": inside, "at": [int(p0.x), int(p0.y)]})
    return n_v, ex_v


def vip_state(rr, decl=None):
    """The via-in-pad exemptions of a row.
    - pofv, the PCBR_VIP packages: from the router's S0 report (ingest_report.json of the router's work dir; its
      via_in_pad block, ingest 05a3269): the BGA packages labelled VIP_POFV_LABEL when its switch is on. valid.py
      checks that block against the arm's PCBR_VIP and the pin (JUDGE_MERGED 5.8). User ruling 11-20: this is the
      router's list (its claim); main compares it with the judge's own no-fit list (vip_nofit.list_match) and
      exempts only packages on the judge's list, as via_in_pad_nofit, never as pofv.
    - declared / declared_all, the footprints the board file declares via-in-pad for (footprint field; board setup
      filled + capped = every footprint): from `decl`, the pin's declaration (read_vip_decl; AUDIT_MERGED M44 D,
      JUDGE_MERGED 1.2 / 1.10 "a via is exempt only under the board file's own declaration pinned in 1.2"; v7 fix,
      v2 F7: before it they came from the router report). Only without a pin (decl None, an unscored run) from the
      router report, as before. declared_from says which.
    rr None (no router report): no pofv."""
    st = {"router_report": rr is not None, "vip_row": False, "pofv": [], "declared": [], "declared_all": False,
          "declared_from": None}
    v = rr.get("via_in_pad") if rr is not None else None
    if rr is not None and v is None:
        st["note"] = "router report has no via_in_pad block (S0 before 05a3269: no PCBR_VIP, no declarations read)"
    if v and v.get("switch"):
        st["pofv"] = sorted({str(p["ref"]) for p in v.get("bga_packages") or [] if p.get("label") == VIP_POFV_LABEL})
    st["vip_row"] = bool(st["pofv"])
    src = decl if decl is not None else v
    if src is not None:
        st["declared"] = sorted(str(x) for x in src.get("fp_field") or [])
        st["declared_all"] = bool((src.get("board_setup") or {}).get("filled_capped"))
        st["declared_from"] = "pin" if decl is not None else "router report"
    return st


def read_vip_decl(path):
    """--vip-decl: the pin's via-in-pad declaration of the board (box/pinseed.py writes it into the judge dir as
    via_in_pad_decl.json from the manifest's report_blocks.via_in_pad_decl, J3's PIN_SCHEMA_AUDIT.md 3.1) ->
    {fp_field, board_setup}. ValueError when it cannot be read or is not that shape (fab_floor then stops, rc 3)."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError("via-in-pad declaration %s unreadable: %r" % (path, e))
    if not isinstance(d, dict) or not isinstance(d.get("fp_field"), list) or not isinstance(d.get("board_setup"), dict):
        raise ValueError("via-in-pad declaration %s: want {fp_field: [refs], board_setup: {...}}" % path)
    return {"fp_field": sorted(str(x) for x in d["fp_field"]), "board_setup": d["board_setup"]}


def vip_record(rr, rr_path, decl):
    """What the exemptions read, for the row (router bench.fab_floor maps these into row["fab_floor"] as via_in_pad,
    via_in_pad_report, via_in_pad_pin; valid.py's JUDGE_MERGED 5.8 check reads them): the router report's via_in_pad
    block as it stands in the file (None without a report or the block); {path, sha256} of that report (None
    without one); the pin's {fp_field, board_setup} (None without a pin)."""
    rep = None
    if rr_path and os.path.isfile(rr_path):
        with open(rr_path, "rb") as f:
            rep = {"path": os.path.abspath(rr_path), "sha256": hashlib.sha256(f.read()).hexdigest()}
    return {"via_in_pad_block": rr.get("via_in_pad") if rr is not None else None, "via_in_pad_report": rep,
            "via_in_pad_pin": ({"fp_field": list(decl.get("fp_field") or []), "board_setup": decl.get("board_setup")}
                               if decl is not None else None)}


def _surface_attrs():
    out = {int(pcbnew.PAD_ATTRIB_SMD): "smd"}
    if hasattr(pcbnew, "PAD_ATTRIB_CONN"):
        out[int(pcbnew.PAD_ATTRIB_CONN)] = "conn"
    return out


def pad_kind_lookup(path, kb=None):
    """1115g: the pad types of a board file (tools\\kpcb_lite.py reads it, tools\\vip_kind.py types it) ->
    look(ref, number, layer name, x, y) -> type (i) rule letters ("" = type (ii)), or None when no such pad is in the
    file. Pads are matched by reference and number, the nearest by position when several share them. kb: the file
    already read by kpcb_lite (main reads it once for this and the no-fit list)."""
    kb = kb if kb is not None else kpcb_lite.Board(path)
    kind = vip_kind.board_kinds(kb, kpcb_lite.in_poly)
    idx = {}
    for p in kb.pads:
        idx.setdefault((p.fp["ref"], str(p.num)), []).append(p)

    def look(ref, num, layer, x, y):
        cands = idx.get((ref, num))
        if not cands:
            return None
        p = min(cands, key=lambda q: (q.x - x) ** 2 + (q.y - y) ** 2)
        return kind(p, layer)
    return look


def via_in_pad(b, st=None, kinds=None):
    """via_in_pad on board b (docstring, router contract): vias whose copper on a layer they span (annulus where
    flashed, else the drill) reaches a surface pad's copper on that layer (HitTest(r - 1): touching counts). With st (vip_state), vias
    whose overlapped pads all belong to exempt footprints count as pofv / nofit / declared instead (user ruling 11-20:
    st["nofit"] = the packages on the judge's no-fit list when the router's list equals it, main; a via whose pads mix
    listed and declared footprints is nofit). 1115g, with kinds
    (pad_kind_lookup of the same board's file): a non-exempt via whose pads are all of its own net and all type (i)
    counts as exposed, every other one as count (type (ii)). -> {count (not exempt, type (ii)), exposed (type (i),
    a column), exposed_rules, pofv, nofit, declared, vias_in_pad (all), by_fp (type (ii)), by_fp_exposed, by_fp_exempt,
    examples (first 5 type (ii)), examples_exposed, examples_exempt, pads_indexed, typed}; None when the pads cannot
    be read (a board with vias and no surface or through pads). Without kinds every non-exempt via is type (ii)."""
    st = st or {}
    pofv, decl, decl_all = set(st.get("pofv") or []), set(st.get("declared") or []), bool(st.get("declared_all"))
    # A6 (spec 11-20 night): the no-fit exemption matches pads by their footprint (fp_key), never by the reference
    # string alone; st["nofit"] (the refs) is disclosure
    nofit_fps = set(st.get("nofit_fps") or [])
    attrs = _surface_attrs()
    cu = [int(x) for x in b.GetEnabledLayers().CuStack()]
    grid = {}
    n_pads_all = n_idx = 0
    for fp in b.GetFootprints():
        ref = str(fp.GetReference())
        fk = fp_key(fp)
        for pd in fp.Pads():
            n_pads_all += 1
            at = attrs.get(int(pd.GetAttribute()))
            if at is None:
                continue
            bb = pd.GetBoundingBox()
            x0, x1 = int(bb.GetLeft()) // VIP_GRID_NM, int(bb.GetRight()) // VIP_GRID_NM
            y0, y1 = int(bb.GetTop()) // VIP_GRID_NM, int(bb.GetBottom()) // VIP_GRID_NM
            rec = (pd, (int(bb.GetLeft()), int(bb.GetTop()), int(bb.GetRight()), int(bb.GetBottom())), ref, at, fk)
            for L in cu:
                if not pd.IsOnLayer(L):
                    continue
                n_idx += 1
                for gx in range(x0, x1 + 1):
                    for gy in range(y0, y1 + 1):
                        grid.setdefault((L, gx, gy), []).append(rec)
    vias = [t for t in b.GetTracks() if t.GetClass() == "PCB_VIA"]
    if vias and not n_pads_all:
        return None
    names = {L: str(b.GetLayerName(L)) for L in cu}
    res = {"count": 0, "exposed": 0, "exposed_rules": {}, "pofv": 0, "nofit": 0, "declared": 0, "vias_in_pad": 0, "by_fp": {},
           "by_fp_exposed": {}, "by_fp_exempt": {}, "examples": [], "examples_exposed": [], "examples_exempt": [],
           "pads_indexed": n_idx, "surface_attrs": sorted(attrs.values()), "typed": kinds is not None,
           "untyped_pads": 0}
    for t in vias:
        p0 = t.GetPosition()
        px, py = int(p0.x), int(p0.y)
        try:
            drill = int(t.GetDrillValue())
        except Exception:  # noqa: BLE001
            drill = int(t.GetDrill())
        hits = []
        for L in cu:
            if not t.IsOnLayer(L):
                continue
            try:
                dia = int(t.GetWidth(L))
            except TypeError:
                dia = int(t.GetWidth())
            try:
                flashed = bool(t.FlashLayer(L))
            except Exception:  # noqa: BLE001
                flashed = True
            r = max(dia if flashed else 0, drill) // 2
            v = pcbnew.VECTOR2I(px, py)
            seen = set()
            for gx in range((px - r) // VIP_GRID_NM, (px + r) // VIP_GRID_NM + 1):
                for gy in range((py - r) // VIP_GRID_NM, (py + r) // VIP_GRID_NM + 1):
                    for rec in grid.get((L, gx, gy), ()):
                        pd, (l_, t_, r_, b_), ref, at, fk = rec
                        if id(pd) in seen or px < l_ - r or px > r_ + r or py < t_ - r or py > b_ + r:
                            continue
                        seen.add(id(pd))
                        try:
                            hit = pd.HitTest(v, max(0, r - 1), L)
                        except TypeError:
                            hit = pd.HitTest(v, max(0, r - 1))
                        if hit:
                            pp = pd.GetPosition()
                            hits.append((ref, str(pd.GetNumber()), str(pd.GetNetname()), at, names[L], dia if flashed else None,
                                         int(pp.x), int(pp.y), fk))
        if not hits:
            continue
        res["vias_in_pad"] += 1
        refs = {h[0] for h in hits}
        fks = {h[8] for h in hits}

        def exempt_hit(h):
            return h[0] in pofv or h[8] in nofit_fps or decl_all or h[0] in decl
        if refs <= pofv:
            kind = "pofv"
        elif nofit_fps and fks <= nofit_fps:
            kind = "nofit"
        elif decl_all or refs <= decl:
            kind = "declared"
        elif all(exempt_hit(h) for h in hits):
            kind = "nofit" if fks & nofit_fps else "pofv"
        else:
            kind = None
        ex = {"net": str(t.GetNetname()), "via_type": str(int(t.GetViaType())), "drill_nm": drill,
              "at": [px, py], "pads": [{"pad": "%s %s" % (h[0], h[1]), "pad_net": h[2], "same_net": h[2] == str(t.GetNetname()),
                                        "attr": h[3], "layer": h[4], "via_dia_nm": h[5]} for h in hits[:3]]}
        typ, rules = "ii", []
        if kind is None and kinds is not None:
            rules = [kinds(h[0], h[1], h[4], h[6], h[7]) for h in hits]
            res["untyped_pads"] += sum(1 for x in rules if x is None)
            if all(h[2] == str(t.GetNetname()) for h in hits) and all(rules):
                typ = "i"
        if kind is None and typ == "i":
            res["exposed"] += 1
            key = "".join(sorted(set("".join(rules))))
            res["exposed_rules"][key] = res["exposed_rules"].get(key, 0) + 1
            for rf in refs:
                res["by_fp_exposed"][rf] = res["by_fp_exposed"].get(rf, 0) + 1
            if len(res["examples_exposed"]) < 3:
                res["examples_exposed"].append(dict(ex, rules=rules))
        elif kind is None:
            res["count"] += 1
            for rf in sorted({h[0] for h in hits if not exempt_hit(h)}):
                res["by_fp"][rf] = res["by_fp"].get(rf, 0) + 1
            if len(res["examples"]) < 5:
                res["examples"].append(dict(ex, rules=rules) if rules else ex)
        else:
            res[kind] += 1
            for rf in refs:
                res["by_fp_exempt"][rf] = res["by_fp_exempt"].get(rf, 0) + 1
            if len(res["examples_exempt"]) < 3:
                res["examples_exempt"].append(dict(ex, exempt=kind))
    return res


def _ring(ch):
    return [(int(ch.CPoint(k).x), int(ch.CPoint(k).y)) for k in range(ch.PointCount())]


def _rings(ps):
    """A KiCad SHAPE_POLY_SET's outlines -> [[(x, y), ...], ...] (holes left out)."""
    return [_ring(ps.Outline(i)) for i in range(ps.OutlineCount())]


def _polys(ps):
    """A KiCad SHAPE_POLY_SET -> [{"outline": ring, "holes": [ring, ...]}, ...] (vip_nofit.in_polys honours holes)."""
    out = []
    for i in range(ps.OutlineCount()):
        try:
            holes = [_ring(ps.Hole(i, k)) for k in range(ps.HoleCount(i))]
        except Exception:  # noqa: BLE001  (no hole accessors: the outline alone)
            holes = []
        out.append({"outline": _ring(ps.Outline(i)), "holes": holes})
    return out


def original_boards(orig, workdir):
    """A2: the original board file as KiCad reads it -> (kpcb_lite.Board, pcbnew board). kpcb_lite reads the current
    file format only (a KiCad 5 original has user-named copper layers, e.g. H14's TOP_GND, legacy net-name escapes and
    overbars), so pcbnew loads the original and writes it in the current format to `workdir`/vipnofit_original.kicad_pcb
    (settings not written; the file is kept, written again by the next run, never removed) that kpcb_lite reads; the
    pcbnew board gives the rule areas, courtyards and design settings."""
    ob = pcbnew.LoadBoard(orig)
    os.makedirs(workdir, exist_ok=True)
    p = os.path.join(workdir, "vipnofit_original.kicad_pcb")
    if not pcbnew.SaveBoard(p, ob, True):
        raise RuntimeError("pcbnew.SaveBoard of the original failed")
    kb = kpcb_lite.Board(p)
    return kb, ob


def fp_key(fp):
    """A footprint's identity on one loaded board (A6): its UUID, else its reference and position."""
    try:
        return str(fp.m_Uuid.AsString())
    except Exception:  # noqa: BLE001
        p = fp.GetPosition()
        return "%s@%d,%d" % (fp.GetReference(), int(p.x), int(p.y))


def nofit_footprints(b, exempt):
    """A6 on the routed board b: the footprints whose pads the no-fit exemption covers -> (sorted fp_keys, None), or
    ([], why) when a listed reference is not exactly one footprint, or when the key of a listed footprint occurs on
    more than one footprint (review 新乙-1: a footprint sharing a listed footprint's UUID would be exempt too); then
    the no-fit list is not computed and nothing is exempt."""
    fk_of, fk_n = {}, {}
    for fp in b.GetFootprints():
        k = fp_key(fp)
        fk_of.setdefault(str(fp.GetReference()), []).append(k)
        fk_n[k] = fk_n.get(k, 0) + 1
    exempt = list(exempt or [])
    dup = sorted(r for r in exempt if len(fk_of.get(r, [])) != 1)
    shared = sorted(r for r in exempt if r not in dup and fk_n[fk_of[r][0]] != 1)
    if dup or shared:
        why = "; ".join((["listed references %s are not one footprint each" % dup] if dup else []) +
                        (["the footprint keys (UUIDs) of listed references %s are shared with other footprints" % shared]
                         if shared else []))
        return [], "via-in-pad switch on and %s on the routed board (A6): the no-fit list is not computed" % why
    return sorted(fk_of[r][0] for r in exempt), None


def vip_nofit_table(b, kb, rep, project):
    """User ruling 11-20 (design\\VIP_NOFIT_RULE_20261120.md, with its amendments A1-A7): the judge's own no-fit
    list. b and kb are the ORIGINAL board file (A2): pcbnew's load, and kpcb_lite's read of it as pcbnew writes it
    (original_boards); the routed board is never read here. A1: the board setup minimums, net-class clearances and DRU rules come from `project`, the stem of the
    project file the judge's clearance DRC loads (the board's own project file, own.kicad_pro on the seven boards
    that have none: bench's --project) with its .kicad_dru; a minimum the file lacks, or no project, from the original
    board's design settings; no classes in the file: the judge report's class_clearance_nm. The rule areas (holes
    honoured) and courtyards the DRU conditions name come from the original board; copper zones and the zones inside
    footprints are never read (A3, review 新乙-2: a condition naming one, or a zone UUID, is unclear). -> vip_nofit.board_table's dict, with the error listed instead of
    raising (a list with errors is "not computed")."""
    try:
        rules, dru_path = vip_nofit.read_dru(project)
        R = vip_nofit.Rules(rules)
        ds = b.GetDesignSettings()
        fb = {"drill": int(ds.m_MinThroughDrill), "dia": int(ds.m_ViasMinSize),
              "annular": int(getattr(ds, "m_ViasMinAnnularWidth", 0) or 0), "hole_clearance": int(ds.m_HoleClearance),
              "min_clearance": int(ds.m_MinClearance)}
        setup = vip_nofit.read_setup(project, fb)
        a_names, c_refs = R.names()
        areas, cys, znames = {}, {}, set()
        if a_names:
            for z in b.Zones():
                zn = str(z.GetZoneName())
                if zn and any(vip_nofit._wild(p, zn) for p in a_names):
                    if z.GetIsRuleArea():
                        areas.setdefault(zn, []).extend(_polys(z.Outline()))
                    else:
                        znames.add(zn)
            # KiCad's area functions also search the zones inside footprints (review 新乙-2): not read, so a condition
            # naming one is unclear (A5: it counts only if it eases the fit), as is a zone UUID (vip_nofit.Item.call)
            for fp in b.GetFootprints():
                for z in fp.Zones():
                    zn = str(z.GetZoneName())
                    if zn and any(vip_nofit._wild(p, zn) for p in a_names):
                        znames.add(zn)
        if c_refs:
            for fp in b.GetFootprints():
                ref = str(fp.GetReference())
                if not any(vip_nofit._wild(p, ref) for p in c_refs):
                    continue
                try:
                    fp.BuildCourtyardCaches()
                except Exception:  # noqa: BLE001
                    pass
                cy = {}
                for side, lay in (("F", pcbnew.F_CrtYd), ("B", pcbnew.B_CrtYd)):
                    try:
                        cy[side] = _polys(fp.GetCourtyard(lay))
                    except Exception:  # noqa: BLE001  (no courtyard: the condition stays unclear)
                        cy[side] = []
                cys.setdefault(ref, {"F": [], "B": []})
                for side in cy:
                    cys[ref][side] += cy[side]
        t = vip_nofit.board_table(kb, rep, setup, R, areas, cys, IMPLAUSIBLE[0], areas_complete=True,
                                  zone_names=sorted(znames))
        t.update({"project": project, "dru": dru_path, "areas_read": sorted(areas), "courtyards_read": sorted(cys),
                  "zone_names_unread": sorted(znames)})
        return t
    except Exception as ex:  # noqa: BLE001  (not computed: with the switch on the contract is not checked)
        return {"refs": [], "list": [], "fit": [], "errors": ["no-fit table not computed: %r" % (ex,)],
                "spec": vip_nofit.SPEC, "ruling": vip_nofit.RULING}


def vip_cost(vp):
    """The cost columns (user ruling 11-20; never part of a verdict) from via_in_pad's result -> (used, tier)."""
    if not vp:
        return None, None
    used = int(vp.get("nofit") or 0) + int(vp.get("pofv") or 0) + int(vp.get("declared") or 0)
    return used, (PROCESS_TIER_VIP if used > 0 else PROCESS_TIER_STD)


def pair_gap(b, gap_tab, boxes, bcl):
    """pair_gap_neck (disclosure only) on board b: per KiCad diff pair with a gap window (judge report
    fab_rule.pair_gap_nm), the stretches where the two members run side by side (coupled_gap) closer than
    opt - neck_tol(opt), unless a DRU diff_pair_gap min below opt allows it (anywhere, down to max(min, board minimum
    clearance bcl, F)) or it touches a BGA fan-out region (down to max(bcl, 0.0762 mm)); a stretch at or under 0 is
    a short (fab_floor_clearance). -> (records of the pairs with a counted stretch, stretches counted)."""
    cu_ids = [int(l) for l in b.GetEnabledLayers().CuStack()]
    lidx = {l: i for i, l in enumerate(cu_ids)}
    gap_nets = {nn for g in gap_tab for nn in g["pair"]}
    segs = {}  # (net, S0 layer index) -> straight segments (a, b, width, touches a BGA region)
    for t in b.GetTracks():
        if t.GetClass() != "PCB_TRACK" or t.GetNetname() not in gap_nets:
            continue
        pts = track_pts(t)
        segs.setdefault((t.GetNetname(), str(lidx.get(int(t.GetLayer())))), []).append(
            (pts[0], pts[-1], int(t.GetWidth()), any(touches(pts, r) for r in boxes)))
    recs, n_gs = [], 0
    for g in gap_tab:
        p_, n_ = g["pair"]
        bad = []
        for li, win in sorted(g["layers"].items()):
            opt, dm = int(win["opt"]), win.get("dru_min")
            for sa in segs.get((p_, li), ()):
                for sb in segs.get((n_, li), ()):
                    cg = coupled_gap(sa[:3], sb[:3])
                    if cg is None or cg[0] <= 0 or not is_neck(int(round(cg[0])), opt):
                        continue
                    in_bga = sa[3] or sb[3]
                    bound = max(int(dm), bcl, FAB_FLOOR_BGA_NM if in_bga else FAB_FLOOR_NM) if dm else UNSET
                    if in_bga:
                        bound = min(bound, max(bcl, FAB_FLOOR_BGA_NM))
                    if cg[0] < bound:
                        bad.append({"layer": b.GetLayerName(cu_ids[int(li)]),
                                    "gap_nm": int(round(cg[0])), "opt_nm": opt, "dru_min_nm": dm,
                                    "length_mm": round(cg[1] / 1e6, 3), "in_bga": in_bga, "at": sa[0]})
        if bad:
            n_gs += len(bad)
            recs.append({"pair": [p_, n_], "stretches": len(bad), "first": bad[0],
                         "necked_mm": round(sum(x["length_mm"] for x in bad), 3), "gap_stretches": bad})
    return recs, n_gs


IMPLAUSIBLE = [False]  # the judge report's fab_rule.implausible_settings (set in main)


def eff(v):
    """A designer value, or UNSET when it is unmakeable (ingest.designer_unset, with the board's flag)."""
    if v is None:
        return UNSET
    v = int(v)
    return UNSET if designer_unset(v, IMPLAUSIBLE[0]) else v


DRU_CLR = re.compile(r"(\(constraint\s+clearance\b[^()]*\(min\s+)([-+]?\d*\.?\d+)\s*(mm|mil|um|in)?(\s*\))")
UNIT_NM = {"mm": 1e6, None: 1e6, "um": 1e3, "mil": 25400.0, "in": 25.4e6}


def designer_project(project, d, stem, repl_nm):
    """The DRC copy's project in <d>: the board's own .kicad_pro (clearance at severity error) and .kicad_dru,
    every unmakeable copper clearance (net class, DRU clearance min) replaced by repl_nm. -> replaced values."""
    sys.path.insert(0, os.path.join(ROOT, "harness"))
    import evaluate
    evaluate.strict_project(project + ".kicad_pro" if project else None, stem + ".kicad_pro", types=("clearance",))
    with open(stem + ".kicad_pro", encoding="utf-8") as f:
        pro = json.load(f)
    done = []
    for c in (pro.get("net_settings") or {}).get("classes") or []:
        v = c.get("clearance")
        if isinstance(v, (int, float)) and eff(int(round(v * 1e6))) == UNSET:
            done.append(["class", c.get("name"), v])
            c["clearance"] = repl_nm / 1e6
    with open(stem + ".kicad_pro", "w", encoding="utf-8") as f:
        json.dump(pro, f, indent=2)
    dru = project + ".kicad_dru" if project else None
    if dru and os.path.exists(dru):
        txt = open(dru, encoding="utf-8", errors="replace").read()

        def sub(m):
            v = float(m.group(2)) * UNIT_NM[m.group(3)]
            if eff(int(round(v))) == UNSET:
                done.append(["dru", m.group(0)[:60], v / 1e6])
                return "%s%.4fmm%s" % (m.group(1), repl_nm / 1e6, m.group(4))
            return m.group(0)
        with open(stem + ".kicad_dru", "w", encoding="utf-8") as f:
            f.write(DRU_CLR.sub(sub, txt))
    return done


def clearance_drc(routed, project, workdir, repl_nm):
    """kicad-cli DRC of a copy of the routed board under the board's own rules (designer_project): its clearance
    violations are the pairs closer than the designer clearance KiCad resolves for them (net classes, DRU rules,
    local overrides), an unmakeable value being replaced by repl_nm. -> (violations, info, replaced)."""
    sys.path.insert(0, os.path.join(ROOT, "harness"))
    import evaluate
    d = os.path.join(workdir, "fab_drc")
    ev = os.path.join(d, "kicad_fail")
    if os.path.isdir(ev):   # an earlier run's failed attempts: kept (design 1.6 c1, nothing deleted)
        keep = os.path.join(workdir, "kicad_fail")
        os.makedirs(keep, exist_ok=True)
        q, n = os.path.join(keep, "fab_drc_earlier"), 2
        while os.path.lexists(q):
            q, n = os.path.join(keep, "fab_drc_earlier_%d" % n), n + 1
        shutil.move(ev, q)
    if os.path.exists(d):
        shutil.rmtree(d)
    os.makedirs(d)
    stem = os.path.join(d, "fab")
    shutil.copyfile(routed, stem + ".kicad_pcb")
    replaced = designer_project(project, d, stem, repl_nm)
    r = evaluate.run_drc(stem + ".kicad_pcb", workdir=d, step="fab_drc")
    with open(r["report"], encoding="utf-8") as f:
        rep = json.load(f)
    hits = [v for v in rep.get("violations", []) if v.get("type") == "clearance"]
    for n in os.listdir(d):
        if n.endswith((".kicad_pcb", ".kicad_prl", ".kicad_pro", ".kicad_dru")):
            os.remove(os.path.join(d, n))
    # X13: the cap flag from the one table (harness\evaluate.py): clearance's total over its severity keys at its limit
    return hits, {"clearance_violations_all": len(hits),
                  "capped": evaluate.is_capped(evaluate.type_totals(r.get("by_type")), "clearance")}, replaced


MM = re.compile(r"(-?\d+(?:\.\d+)?)\s*mm")
NET = re.compile(r"\[([^\]]*)\]")


def width_checks(b, want_detail, imp_nets, pairs, net_class, cw_tab, rmin_tab, drumin_tab, bmin_w, boxes):
    """fab_floor_width, impedance_neck and pair_neck_mismatch on board b (docstring rule text): our board, and with
    --human the human's for the disclosure columns (human_fab_by_type, human_impedance_neck). -> counts, first
    examples, every track width, track uuid -> touches a BGA region, and the --detail records."""
    cu_ids = [int(l) for l in b.GetEnabledLayers().CuStack()]
    lidx = {l: i for i, l in enumerate(cu_ids)}
    n_w = n_i = 0
    ex_w, ex_i = [], []
    widths = []
    necked = {}   # net -> [(pts, wholly inside one BGA region)] tracks that are necks of cw (is_neck)
    track_bga = {}  # track / arc uuid -> touches a BGA fan-out region
    detail = []   # --detail: every impedance_neck track
    for t in b.GetTracks():
        if t.GetClass() not in ("PCB_TRACK", "PCB_ARC"):
            continue
        w = int(t.GetWidth())
        widths.append(w)
        pts = track_pts(t)
        name = t.GetNetname()
        c = net_class.get(name, "")
        li = str(lidx.get(int(t.GetLayer())))
        cw = eff((cw_tab.get(c) or {}).get(li))
        rmin = max(int((rmin_tab.get(c) or {}).get(li) or 0), bmin_w)
        in_bga = any(touches(pts, r) for r in boxes)
        track_bga[str(t.m_Uuid.AsString())] = in_bga
        # a width within neck_tol(cw) under the class width is rounding, not a neck (director 11-14)
        neck = cw < UNSET and is_neck(w, cw)
        if name in imp_nets:
            if neck:
                inside = any(all(_inside(p, r) for p in pts) for r in boxes)
                dmin = (drumin_tab.get(c) or {}).get(li)
                # director 11-14: a matched DRU rule's own min below opt lets the net neck to it anywhere, never
                # below the board minimum or the vendor floor; without one, BGA regions only, to max(rmin, 0.0762)
                dru_bound = max(int(dmin), bmin_w, FAB_FLOOR_BGA_NM if in_bga else FAB_FLOOR_NM) if dmin else UNSET
                dru_ok = w >= dru_bound
                necked.setdefault(name, []).append((pts, inside or dru_ok))
                bound = min(max(rmin, FAB_FLOOR_BGA_NM), dru_bound) if in_bga else dru_bound
                if w < bound:
                    n_i += 1
                    rec = {"net": name, "class": c, "layer": b.GetLayerName(t.GetLayer()), "width_nm": w,
                           "class_or_rule_nm": cw, "dru_min_nm": int(dmin) if dmin else None, "in_bga": in_bga,
                           "at": pts[0], "length_mm": round(seg_len(pts) / 1e6, 3)}
                    if len(ex_i) < 5:
                        ex_i.append(rec)
                    if want_detail:
                        rec["touches"] = [pad_at(b, p, t.GetLayer()) for p in (pts[0], pts[-1])]
                        detail.append(rec)
        else:
            # min(cw, max(rmin, F)), the class value taken with its rounding tolerance
            bound = max(rmin, FAB_FLOOR_BGA_NM if in_bga else FAB_FLOOR_NM)
            if cw < UNSET:
                bound = min(bound, cw - neck_tol(cw))
            if w < bound:
                n_w += 1
                if len(ex_w) < 5:
                    ex_w.append({"net": name, "layer": b.GetLayerName(t.GetLayer()), "width_nm": w, "bound_nm": bound,
                                 "class_or_rule_nm": None if cw == UNSET else cw, "in_bga": in_bga, "at": pts[0]})
    # pair_neck_mismatch (coordinator 11-14, A20's intent "same stretch, pair stays coupled"): when either member
    # of a KiCad diff pair necks, both members' necked lengths agree within FAB_PAIR_NECK_TOL_NM and every neck
    # lies wholly inside one BGA fan-out region
    n_p = 0
    ex_p = []
    for p_, n_ in pairs:
        lp = sum(seg_len(x) for x, _ in necked.get(p_, ()))
        ln_ = sum(seg_len(x) for x, _ in necked.get(n_, ()))
        if lp == 0 and ln_ == 0:
            continue
        why = []
        if abs(lp - ln_) > FAB_PAIR_NECK_TOL_NM:
            why.append("necked lengths %.3f / %.3f mm differ by more than %.2f mm"
                       % (lp / 1e6, ln_ / 1e6, FAB_PAIR_NECK_TOL_NM / 1e6))
        outside = sum(1 for nn in (p_, n_) for _, ins in necked.get(nn, ()) if not ins)
        if outside:
            why.append("%d necked track(s) not wholly inside a BGA region (and not allowed by a DRU min)" % outside)
        if why:
            n_p += 1
            if len(ex_p) < 5:
                ex_p.append({"pair": [p_, n_], "why": "; ".join(why), "necked_mm": [round(lp / 1e6, 3), round(ln_ / 1e6, 3)]})
            if want_detail:
                detail.append({"pair": [p_, n_], "why": "; ".join(why),
                               "necked_mm": [round(lp / 1e6, 3), round(ln_ / 1e6, 3)]})
    return {"n_w": n_w, "n_i": n_i, "n_p": n_p, "ex_w": ex_w, "ex_i": ex_i, "ex_p": ex_p, "widths": widths,
            "track_bga": track_bga, "detail": detail}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("routed")
    ap.add_argument("out")
    ap.add_argument("--report", required=True, help="the judge side's ingest_report.json")
    ap.add_argument("--router-report", default=None,
                    help="the router's S0 ingest_report.json (its via_in_pad block: PCBR_VIP rows, whose labelled "
                         "list must equal the judge's no-fit list (user ruling 11-20), and the board file's "
                         "via-in-pad declarations); without it no via_in_pad is exempt as no-fit")
    ap.add_argument("--vip-decl", default=None,
                    help="the pin's via-in-pad declaration (<judge dir>/via_in_pad_decl.json); under a pin the "
                         "declared exemptions come from it, not from --router-report (AUDIT_MERGED M44 D)")
    ap.add_argument("--human", default=None)
    ap.add_argument("--project", default=None, help="stem of the .kicad_pro to use (default: the routed board's)")
    ap.add_argument("--workdir", default=None)
    ap.add_argument("--no-drc", action="store_true")
    ap.add_argument("--detail", action="store_true", help="list every impedance_neck track (with the pads its ends "
                                                          "touch) and every pair_neck_mismatch pair")
    a = ap.parse_args()
    rep = json.load(open(a.report, encoding="utf-8"))
    out = {"fab_floor_version": FAB_FLOOR_VERSION, "floor_nm": FAB_FLOOR_NM, "floor_bga_nm": FAB_FLOOR_BGA_NM}
    decl = None
    if a.vip_decl:   # M44 D: the pin's declaration, read first; unreadable: not checked (rc 3), never the router's
        try:
            decl = read_vip_decl(a.vip_decl)
        except ValueError as ex:
            out["error"] = "%s: not checked" % ex
            out["kicad_steps"] = []
            with open(a.out, "w", encoding="utf-8") as f:
                json.dump(out, f, indent=1)
            print(json.dumps({"error": out["error"]}))
            sys.exit(3)
    fr = rep.get("fab_rule")
    if not fr:
        out["error"] = "judge report has no fab_rule block (S0 older than the 11-14 amendment): not checked"
        out["kicad_steps"] = []   # design 1.8: no KiCad step ran
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1)
        print(json.dumps({"error": out["error"]}))
        sys.exit(3)
    IMPLAUSIBLE[0] = bool(fr.get("implausible_settings"))
    out["implausible_settings"] = IMPLAUSIBLE[0]
    # coordinator 11-15: a judge report from an S0 before 05a3269 lacks the landing's blocks; the checks then run
    # without them (no DRU-min necks, no pair-gap windows, no via check), so the row says so instead of passing quietly
    missing = [k for k in ("class_dru_min_nm", "pair_gap_nm") if k not in fr]
    if "fab_via" not in rep:
        missing.append("fab_via")
    elif any("rule_padstacks" not in v for v in (rep.get("fab_via") or {}).values()):
        missing.append("fab_via.rule_padstacks")
    out["fab_inputs"] = "pre-landing" if missing else "landing"
    out["fab_inputs_missing"] = missing
    # without rule_padstacks only region 0's padstack would be known, so vias legal in a DRU region could count
    via_checked = not any(k.startswith("fab_via") for k in missing)
    boxes = [r["box"] for r in rep.get("fab_bga_regions", [])]
    out["bga_regions"] = len(boxes)
    imp = rep.get("impedance") or {}
    imp_nets = set(imp.get("nets", []))
    pairs = [tuple(p) for p in imp.get("pairs", [])]
    net_class = fr.get("net_class", {})
    cw_tab = fr.get("class_width_nm", {})
    rmin_tab = fr.get("class_rule_min_nm", {})
    drumin_tab = fr.get("class_dru_min_nm", {})
    clr_tab = fr.get("class_clearance_nm", {})
    bmin_w = int(fr.get("board_min_width_nm") or 0)
    bmin_c = int(fr.get("board_min_clearance_nm") or 0)
    out["impedance_nets"] = len(imp_nets)
    out["pairs"] = len(pairs)
    b = pcbnew.LoadBoard(a.routed)
    gap_tab = fr.get("pair_gap_nm") or []
    fab_via = rep.get("fab_via") or {}
    wc = width_checks(b, a.detail, imp_nets, pairs, net_class, cw_tab, rmin_tab, drumin_tab, bmin_w, boxes)
    n_w, n_i, n_p = wc["n_w"], wc["n_i"], wc["n_p"]
    ex_w, ex_i, ex_p = wc["ex_w"], wc["ex_i"], wc["ex_p"]
    widths, track_bga, detail = wc["widths"], wc["track_bga"], wc["detail"]
    # pair_gap_neck: disclosure only (coordinator 11-15), on our board and with --human on the human's; never in
    # by_type, so never in a verdict
    bcl = eff(bmin_c)
    bcl = 0 if bcl == UNSET else bcl
    g_recs, n_gs = pair_gap(b, gap_tab, boxes, bcl)
    out["pair_gap_neck"] = len(g_recs)
    out["pair_gap"] = {"pairs_with_window": len(gap_tab), "stretches_counted": n_gs,
                       "measured": "straight segments only (arcs not measured)",
                       "verdict": "disclosure only (coordinator 11-15), not a C2 type",
                       "examples": [{k: v for k, v in r_.items() if k != "gap_stretches"} for r_ in g_recs[:5]]}
    if a.detail:
        detail.extend(g_recs)
        out["detail"] = detail
    out["ours_min_track_nm"] = min(widths) if widths else None
    # via_below_class: a router-contract check on our board (coordinator 11-15), never in by_type, so never C2;
    # bench.evaluate_row fails the row on any count (router_contract_violations)
    why = []
    if via_checked:
        n_v, ex_v = via_below(b, fab_via, net_class, boxes)
    else:  # no fab_via block: "not checked", never 0
        n_v, ex_v = None, []
        why.append("judge report lacks %s (S0 before 05a3269): via_below_class not checked"
                   % ", ".join(k for k in missing if k.startswith("fab_via")))
    # via_in_pad (coordinator 11-15, 1115f): the pads are the routed board's own; the PCBR_VIP packages from the router
    # report, the declared footprints from the pin when there is one (M44 D)
    rr = None
    if a.router_report:
        try:
            rr = json.load(open(a.router_report, encoding="utf-8"))
        except (OSError, ValueError) as ex:
            why.append("router report unreadable (%s): no PCBR_VIP package exempt" % ex.__class__.__name__)
    st = vip_state(rr, decl)
    out.update(vip_record(rr, a.router_report, decl))
    # 1115g: the pad types (type (i) exposed / thermal, type (ii) other) from the routed board's own file
    kb = None
    try:
        kb = kpcb_lite.Board(a.routed)
        kinds = pad_kind_lookup(a.routed, kb)
        k_why = None
    except Exception as ex:  # noqa: BLE001  (unreadable: via_in_pad not checked, never 0)
        kinds, k_why = None, "pad types unreadable (kpcb_lite): %r" % (ex,)
    # user ruling 11-20 (只在放不下时允许; design\VIP_NOFIT_RULE_20261120.md section 5): the judge's own no-fit list,
    # always written (disclosure); with the router's switch on its POFV-labelled list must equal it, and only the
    # packages on the judge's list are exempt (no POFV exemption otherwise; vip_state's pofv is the router's claim).
    # A2: the list's geometry is the ORIGINAL board file's (--human, as bench passes it; else the judge report's own
    # source board, its "pcb"); without it the list is not computed. A1: its rules are the project file the clearance
    # DRC loads (--project: the board's own project file, own.kicad_pro on the seven), never the routed board's.
    orig = a.human if (a.human and os.path.exists(a.human)) else (
        rep.get("pcb") if rep.get("pcb") and os.path.exists(str(rep.get("pcb"))) else None)
    nf_project = a.project or (os.path.splitext(orig)[0] if orig else None)
    if nf_project and not os.path.exists(nf_project + ".kicad_pro"):
        nf_project = None
    ob = kb_o = None
    if orig is None:
        o_why = "original board not available (no --human, judge report pcb missing): not computed (A2)"
    else:
        try:
            kb_o, ob = original_boards(orig, a.workdir or os.path.dirname(os.path.abspath(a.out)))
            o_why = None
        except Exception as ex:  # noqa: BLE001
            ob = kb_o = None
            o_why = "original board unreadable: %r" % (ex,)
    if kb_o is not None:
        nf = vip_nofit_table(ob, kb_o, rep, nf_project)
    else:
        nf = {"refs": [], "list": [], "fit": [], "errors": [o_why], "spec": vip_nofit.SPEC, "ruling": vip_nofit.RULING}
    nf["board"] = orig
    if kb_o is not None and kb is not None:
        # A2 integrity: the arrays' pads on the original and on the routed board; a listed array whose pads differ
        # makes the list not computed
        pc = vip_nofit.pads_compare(kb_o, kb, [r["ref"] for r in nf.get("list", []) + nf.get("fit", [])])
        nf["pads_vs_routed"] = pc
        bad = sorted(set(pc["differ"]) & set(nf.get("refs") or []))
        if bad:
            nf.setdefault("errors", []).append("listed arrays %s: pads differ between the original and the routed "
                                               "board (A2): not computed" % bad)
    ob = None   # the original's pcbnew board is not used past the list (the human block loads its own, as before)
    nf_router = vip_nofit.router_list(rr, VIP_POFV_LABEL)
    nf_match = vip_nofit.list_match(nf, nf_router)
    # A6: the exemption is the listed footprint itself (nofit_footprints: one footprint per listed reference on the
    # routed board, with a key no other footprint shares), matched by that key, not by the reference string
    keys, a6_why = nofit_footprints(b, nf_match["exempt"])
    if a6_why:
        nf_match["why"], nf_match["exempt"] = a6_why, []
    exempt = list(nf_match["exempt"])
    st_ex = dict(st, pofv=[], nofit=exempt, nofit_fps=keys)
    nf_match["exempt_footprints"] = st_ex["nofit_fps"]
    try:
        vp = via_in_pad(b, st_ex, kinds) if kinds is not None else None
        vp_why = k_why if kinds is None else (None if vp is not None else
                                              "routed board has vias and no pads: pad geometry missing")
    except Exception as ex:  # noqa: BLE001  (unreadable pad geometry: not checked, never 0)
        vp, vp_why = None, "pad geometry unreadable: %r" % (ex,)
    if vp_why:
        why.append(vp_why + ": via_in_pad not checked")
    if nf_match["why"]:   # switch on, lists differ (or the judge's list not computed): the contract is not checked
        why.append(nf_match["why"])
    n_p_ = vp["count"] if vp else None
    vip_used, vip_tier = vip_cost(vp)
    vip_cols = {"via_in_pad_nofit_judge": nf, "via_in_pad_nofit_router": nf_router,
                "via_in_pad_nofit_match": {k: nf_match[k] for k in ("switch", "mode", "equal", "router_only",
                                                                     "judge_only", "exempt", "exempt_footprints", "why")},
                "via_in_pad_nofit": vp["nofit"] if vp else None, "via_in_pad_used": vip_used,
                "process_tier": vip_tier}
    out["router_contract"] = {"via_below_class": n_v, "via_in_pad": n_p_,
                              "checked": n_v is not None and n_p_ is not None and not nf_match["why"],
                              "rule": ROUTER_CONTRACT_RULE,
                              "examples": ex_v, "via_in_pad_detail": vp, "vip_state": st}
    if why:
        out["router_contract"]["why"] = "; ".join(why)
    out["router_contract"].update(vip_cols)
    out.update(vip_cols)
    out["via_below_class"] = n_v
    out["via_in_pad"] = n_p_
    out["via_in_pad_other"] = n_p_
    out["via_in_pad_exposed"] = vp["exposed"] if vp else None
    out["via_in_pad_exposed_rules"] = vp["exposed_rules"] if vp else None
    out["via_in_pad_pofv"] = vp["pofv"] if vp else None
    out["via_in_pad_declared"] = vp["declared"] if vp else None
    out["vip_row"] = st["vip_row"]
    by = {"fab_floor_width": n_w, "impedance_neck": n_i, "pair_neck_mismatch": n_p}
    out["examples"] = {"fab_floor_width": ex_w, "impedance_neck": ex_i, "pair_neck_mismatch": ex_p}
    if not a.no_drc:
        project = a.project or os.path.splitext(a.routed)[0]
        if not os.path.exists(project + ".kicad_pro"):
            project = None
        bc = eff(bmin_c)
        bc = 0 if bc == UNSET else bc
        fl, flb = max(FAB_FLOOR_NM, bc), max(FAB_FLOOR_BGA_NM, bc)
        # the DRC under the board's own rules gives the pairs closer than their designer clearance d (as KiCad
        # resolves it: net classes, DRU rules, local overrides; an unmakeable value replaced by fl); of these,
        # a pair with a track counts when it is also closer than max(board minimum clearance, F)
        import kicad_step
        try:
            hits, info, replaced = clearance_drc(a.routed, project, a.workdir or os.path.dirname(os.path.abspath(a.out)), fl)
        except kicad_step.KicadStepError as ex:   # design 1.8: the inner step's record for the caller; not rerun outside
            with open(a.out + ".kicad_fail.json", "w", encoding="utf-8") as f:
                json.dump(ex.record, f, indent=1)
            print(json.dumps({"error": "fab_drc failed after its last attempt", "fail": ex.fail}))
            sys.exit(STEP_FAILED_RC)
        n_c, ex_c, above, no_track = 0, [], 0, 0
        for v in hits:
            uu = [str(it.get("uuid")) for it in v.get("items", [])]
            tr = [u for u in uu if u in track_bga]
            if not tr:
                no_track += 1
                continue
            nums = [float(x) for x in MM.findall(v.get("description", ""))]
            actual = int(round(nums[-1] * 1e6)) if nums else 0
            bound = flb if any(track_bga[u] for u in tr) else fl
            if actual < bound:
                n_c += 1
                if len(ex_c) < 5:
                    ex_c.append({"description": v.get("description"), "bound_nm": bound,
                                 "designer_nm": int(round(nums[0] * 1e6)) if len(nums) > 1 else None,
                                 "items": [it.get("description") for it in v.get("items", [])][:2]})
            else:
                above += 1
        by["fab_floor_clearance"] = n_c
        out["examples"]["fab_floor_clearance"] = ex_c
        info["designer_rule_hits"] = len(hits)
        info["hits_without_track"] = no_track
        info["hits_at_or_above_floor"] = above
        info["unmakeable_replaced"] = replaced
        out["clearance_drc"] = info
    out["by_type"] = by
    if a.human:
        hb = pcbnew.LoadBoard(a.human)
        out["human_min_track_nm"] = min_track(hb)
        hm, om = out["human_min_track_nm"], out["ours_min_track_nm"]
        out["finer_than_human"] = bool(hm and om and om < hm)
        h_recs, h_gs = pair_gap(hb, gap_tab, boxes, bcl)
        out["human_pair_gap_neck"] = len(h_recs)
        out["pair_gap"]["human_stretches_counted"] = h_gs
        out["pair_gap"]["human_examples"] = [{k: v for k, v in r_.items() if k != "gap_stretches"} for r_ in h_recs[:5]]
        # disclosure only (coordinator 11-15): the human's vias below their class's via are the designer's choice
        h_v, h_ex = via_below(hb, fab_via, net_class, boxes) if via_checked else (None, [])
        out["human_via_below_class"] = h_v
        out["human_via_below_class_examples"] = h_ex
        # disclosure only (coordinator 11-15, 1115f): the human's vias in surface pads, nothing exempt; 1115g: split
        # by pad type with the same rule (human_via_in_pad = all = exposed + other)
        try:
            hvp = via_in_pad(hb, None, pad_kind_lookup(a.human))
        except Exception as ex:  # noqa: BLE001
            hvp = None
            out["human_via_in_pad_error"] = repr(ex)[:300]
        out["human_via_in_pad"] = (hvp["count"] + hvp["exposed"]) if hvp else None
        out["human_via_in_pad_other"] = hvp["count"] if hvp else None
        out["human_via_in_pad_exposed"] = hvp["exposed"] if hvp else None
        out["human_via_in_pad_examples"] = (hvp or {}).get("examples", [])
        out["human_via_in_pad_by_fp"] = (hvp or {}).get("by_fp", {})
        # disclosure only (coordinator 11-15, row 33 on the user's list): the same width checks on the human's
        # board, so a row shows our impedance_neck beside the human's
        hw = width_checks(hb, False, imp_nets, pairs, net_class, cw_tab, rmin_tab, drumin_tab, bmin_w, boxes)
        out["human_fab_by_type"] = {"fab_floor_width": hw["n_w"], "impedance_neck": hw["n_i"],
                                    "pair_neck_mismatch": hw["n_p"]}
        out["human_impedance_neck"] = hw["n_i"]
        out["human_fab_examples"] = {"fab_floor_width": hw["ex_w"], "impedance_neck": hw["ex_i"],
                                     "pair_neck_mismatch": hw["ex_p"]}
    if "kicad_step" in sys.modules:   # design 1.8: this process's KiCad step records ([] with --no-drc)
        out["kicad_steps"] = list(sys.modules["kicad_step"].STEPS)
    else:
        out["kicad_steps"] = []
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print(json.dumps({"by_type": by, "ours_min_track_nm": out["ours_min_track_nm"],
                      "human_min_track_nm": out.get("human_min_track_nm"), "pair_gap_neck": out["pair_gap_neck"],
                      "human_pair_gap_neck": out.get("human_pair_gap_neck"), "via_below_class": n_v,
                      "human_via_below_class": out.get("human_via_below_class"),
                      "via_in_pad": n_p_, "via_in_pad_exposed": out["via_in_pad_exposed"],
                      "via_in_pad_pofv": out["via_in_pad_pofv"],
                      "via_in_pad_declared": out["via_in_pad_declared"], "vip_row": out["vip_row"],
                      "via_in_pad_nofit": out["via_in_pad_nofit"], "via_in_pad_used": out["via_in_pad_used"],
                      "process_tier": out["process_tier"], "vip_nofit_list": nf.get("refs"),
                      "vip_nofit_errors": nf.get("errors"), "vip_nofit_match": nf_match["equal"],
                      "human_via_in_pad": out.get("human_via_in_pad"),
                      "human_via_in_pad_exposed": out.get("human_via_in_pad_exposed"),
                      "human_via_in_pad_other": out.get("human_via_in_pad_other"),
                      "human_impedance_neck": out.get("human_impedance_neck"), "fab_inputs": out["fab_inputs"],
                      "fab_inputs_missing": missing}))


if __name__ == "__main__":
    main()
