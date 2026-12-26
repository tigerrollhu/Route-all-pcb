"""Board utilities run under KiCad 9's bundled Python (pcbnew module).

Usage (KiCad python):
  python kboard.py stats  <board.kicad_pcb> <out.json>
  python kboard.py strip  <in.kicad_pcb> <out.kicad_pcb> [--zones keep|remove]
  python kboard.py dsn    <board.kicad_pcb> <out.dsn>
  python kboard.py ses    <board.kicad_pcb> <in.ses> <out.kicad_pcb> [--refill]
  python kboard.py refill <in.kicad_pcb> <out.kicad_pcb>
  python kboard.py place  <out.json> <board.kicad_pcb> [<board.kicad_pcb> ...]   (integrity snapshots)

All lengths in the JSON are millimetres.
Zone refill has a hard watchdog: env KBOARD_REFILL_TIMEOUT seconds (default 1500, 0 = off);
on expiry the process prints a traceback to stderr and exits with code 1, nothing is saved.
"""
import collections
import faulthandler
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kquiet  # noqa: E402,F401  (must precede pcbnew: no modal wx dialogs)
import pcbnew  # noqa: E402

NM = 1e-6  # nm -> mm


def _tracks(board):
    segs, arcs, vias = [], [], []
    for t in board.GetTracks():
        tt = t.Type()
        if tt == pcbnew.PCB_VIA_T:
            vias.append(t)
        elif tt == pcbnew.PCB_ARC_T:
            arcs.append(t)
        else:
            segs.append(t)
    return segs, arcs, vias


def stats(board):
    segs, arcs, vias = _tracks(board)
    layer_wl = {}
    net_wl = {}
    widths = []
    for t in segs + arcs:
        L = t.GetLength() * NM
        ln = board.GetLayerName(t.GetLayer())
        layer_wl[ln] = layer_wl.get(ln, 0.0) + L
        nn = t.GetNetname()
        net_wl[nn] = net_wl.get(nn, 0.0) + L
        widths.append(t.GetWidth() * NM)
    via_types = {}
    for v in vias:
        k = str(v.GetViaType())
        via_types[k] = via_types.get(k, 0) + 1
    ds = board.GetDesignSettings()
    netclasses = {}
    try:
        ncs = ds.m_NetSettings.GetNetclasses()
        items = list(ncs.items()) if hasattr(ncs, "items") else []
        dflt = ds.m_NetSettings.GetDefaultNetclass()
        items = [("Default", dflt)] + items
        for name, nc in items:
            d = {}
            for key, getter in (("clearance", "GetClearance"), ("track_width", "GetTrackWidth"),
                                ("via_diameter", "GetViaDiameter"), ("via_drill", "GetViaDrill"),
                                ("uvia_diameter", "GetuViaDiameter"), ("uvia_drill", "GetuViaDrill"),
                                ("diff_pair_width", "GetDiffPairWidth"), ("diff_pair_gap", "GetDiffPairGap")):
                try:
                    d[key] = getattr(nc, getter)() * NM
                except Exception:
                    pass
            netclasses[str(name)] = d
    except Exception as e:  # API drift between versions
        netclasses["_error"] = repr(e)
    board.BuildConnectivity()
    conn = board.GetConnectivity()
    try:
        unconnected = conn.GetUnconnectedCount(False)
    except Exception:
        unconnected = conn.GetUnconnectedCount()
    zones = []
    for z in board.Zones():
        zones.append({
            "net": z.GetNetname(),
            "layers": [board.GetLayerName(l) for l in z.GetLayerSet().Seq()],
            "keepout": bool(z.GetIsRuleArea()),
            "filled": bool(z.IsFilled()),
        })
    pads = list(board.GetPads())
    nets_with_pads = set(p.GetNetname() for p in pads if p.GetNetCode() > 0)
    out = {
        "copper_layers": board.GetCopperLayerCount(),
        "footprints": len(board.GetFootprints()),
        "pads": len(pads),
        "nets_with_pads": len(nets_with_pads),
        "segments": len(segs),
        "arcs": len(arcs),
        "vias": len(vias),
        "via_types": via_types,
        "wirelength_mm": sum(layer_wl.values()),
        "layer_wl_mm": layer_wl,
        "min_track_width_mm": min(widths) if widths else None,
        "rules": {
            "min_clearance": ds.m_MinClearance * NM,
            "min_track_width": ds.m_TrackMinWidth * NM,
            "min_via_diameter": ds.m_ViasMinSize * NM,
            "min_through_hole": ds.m_MinThroughDrill * NM,
            "min_microvia_diameter": ds.m_MicroViasMinSize * NM,
            "copper_edge_clearance": ds.m_CopperEdgeClearance * NM,
        },
        "netclasses": netclasses,
        "unconnected": unconnected,
        "zones": zones,
        "net_wl_mm": net_wl,
    }
    return out


def placement(board):
    """Footprints and pads as saved, for the judge's integrity check (harness\\evaluate.py integrity; the
    fields of tools\\fp_compare.py snap and the reviewer's 11-14 check). Per footprint: reference, fpid,
    layer, x, y, orientation, flipped, uuid; per pad: number, net, x, y, orientation, attribute, layer set,
    drill (x, y, shape) and per copper layer (shape, size, offset). Plus zones, rule areas, Edge.Cuts items
    (board and footprint), the minimum track / arc width and the board's minimum track width (nm)."""
    fps = []
    cu = list(board.GetEnabledLayers().CuStack())
    for fp in board.GetFootprints():
        p = fp.GetPosition()
        pads = []
        for pad in fp.Pads():
            q = pad.GetPosition()
            d = pad.GetDrillSize()
            per = []
            for L in cu:
                if pad.IsOnLayer(L):
                    s, o = pad.GetSize(L), pad.GetOffset(L)
                    per.append([int(L), int(pad.GetShape(L)), s.x, s.y, o.x, o.y])
            pads.append([pad.GetNumber(), pad.GetNetname(), q.x, q.y, round(pad.GetOrientationDegrees(), 3),
                         int(pad.GetAttribute()), pad.GetLayerSet().FmtHex(), d.x, d.y, int(pad.GetDrillShape()), per])
        fps.append({"ref": fp.GetReference(), "fpid": str(fp.GetFPIDAsString()), "layer": int(fp.GetLayer()),
                    "x": p.x, "y": p.y, "rot": round(fp.GetOrientationDegrees(), 3), "flip": bool(fp.IsFlipped()),
                    "uuid": fp.m_Uuid.AsString(), "pads": pads})
    segs, arcs, vias = _tracks(board)
    edge = sum(1 for d in board.GetDrawings() if d.GetLayer() == pcbnew.Edge_Cuts)
    edge += sum(1 for fp in board.GetFootprints() for d in fp.GraphicalItems() if d.GetLayer() == pcbnew.Edge_Cuts)
    ds = board.GetDesignSettings()
    return {"fps": fps, "zones": sum(1 for z in board.Zones() if not z.GetIsRuleArea()),
            "rule_areas": sum(1 for z in board.Zones() if z.GetIsRuleArea()), "edge_items": edge,
            "tracks": len(segs) + len(arcs), "vias": len(vias),
            "min_track_nm": min([t.GetWidth() for t in segs + arcs] or [0]),
            "board_min_track_nm": ds.m_TrackMinWidth}


def strip(board, zones_mode="keep"):
    segs, arcs, vias = _tracks(board)
    for t in segs + arcs + vias:
        board.Remove(t)
    if zones_mode == "remove":
        for z in list(board.Zones()):
            if not z.GetIsRuleArea():
                board.Remove(z)
    else:
        for z in board.Zones():
            if not z.GetIsRuleArea():
                z.UnFill()


# Zone refill deadlock (see notes/DSN_EXPORT_FIX.md, "refill hang").
# KiCad 9 ZONE_FILLER::Fill makes a zone wait until every zone of aZones that outranks it
# (ZONE::HigherPriority: teardrop class, then priority, then UUID) and touches it on a shared
# layer with another net is filled; the main thread polls every 100 ms with no exit when there
# is no progress reporter. HigherPriority breaks equal priorities by UUID, so two overlapping
# other-net zones with equal priority AND the same UUID each wait for the other forever (0 CPU).
# KiCad-5 boards carry "(tstamp 0)" zones, which all load as UUID 00000000-...-000000000000
# (H24 TinyFPGA EX: +1V2A and GND on B.Cu).
# Fix: before filling, every zone whose UUID repeats an earlier zone's gets a deterministic
# successor (KIID.Increment(), skipping UUIDs already used by zones). This is exactly KiCad 9's
# own tie rule applied to unique UUIDs: the later zone in file order outranks the earlier one;
# order against all other zones is unchanged (unless an existing zone UUID sits right after the
# duplicate, which is skipped). Outlines, nets, priorities and fill settings are untouched; the
# new UUID is saved in the output board.

REFILL_TIMEOUT_S = int(os.environ.get("KBOARD_REFILL_TIMEOUT", "1500"))


def dedupe_zone_uuids(zones):
    """Give copper zones with a repeated UUID a deterministic unique one. Rule areas never make a
    zone wait (and are knocked out regardless of priority), so they are left alone.
    Returns [(old, new, net)]."""
    used = set(z.m_Uuid.AsString() for z in zones)
    first = set()
    changed = []
    for z in zones:
        if z.GetIsRuleArea():
            continue
        old = z.m_Uuid.AsString()
        if old not in first:
            first.add(old)
            continue
        kid = z.m_Uuid  # the zone's own KIID: Increment() edits it in place
        while True:
            kid.Increment()
            if kid.AsString() not in used:
                break
        new = z.m_Uuid.AsString()
        used.add(new)
        changed.append((old, new, z.GetNetname()))
    return changed


def refill(board, timeout_s=None):
    zones = list(board.Zones())
    changed = dedupe_zone_uuids(zones)
    if changed:
        nets = collections.Counter(n or "<no net>" for _, _, n in changed)
        print("refill_patch zone_uuid_dedupe: %d zones, uuids %r, nets %r"
              % (len(changed), sorted(set(o for o, _, _ in changed)), dict(nets)), flush=True)
    timeout_s = REFILL_TIMEOUT_S if timeout_s is None else timeout_s
    if timeout_s > 0:  # C-level watchdog thread: fires even while Fill() holds the GIL
        faulthandler.dump_traceback_later(timeout_s, exit=True)
    try:
        filler = pcbnew.ZONE_FILLER(board)
        ok = filler.Fill(zones, False, None)
    finally:
        if timeout_s > 0:
            faulthandler.cancel_dump_traceback_later()
    return ok, changed


# ---------------------------------------------------------------------------------------------
# Specctra DSN export / SES import workarounds (see notes/DSN_EXPORT_FIX.md).
#
# KiCad 9's exporter (specctra_export.cpp, SPECCTRA_DB::FromBOARD) throws IO_ERROR before writing
# anything when a footprint has an empty reference or two footprints share a reference
# ("Multiple footprints have the reference designator '%s'"); the python wrapper turns that into
# a bare False. Many open-source boards carry several "REF**" (mounting holes), "G***" (logos)
# or copy-pasted test points with one shared refdes. Pad geometry is never the cause: there is
# no throw on pads (custom shapes become DSN polygons).
#
# Fix: on the in-memory board only (never saved; the bare .kicad_pcb used for SES import and DRC
# is untouched) every footprint whose reference is empty or shared is renamed to a unique
# "<REF>_dsn<k>" before export. Copper, pads, nets and placement are unchanged, so the routing
# problem is identical; only the component/pin names in the DSN differ for those footprints
# (pins become e.g. "TP12_dsn3-1" instead of an ambiguous "TP12-1").
# On SES import, KiCad looks up each (placement (component (place REF ...))) entry by reference
# and throws "Reference '%s' not found" if it is missing (and with shared refs it would move the
# first match onto every placement). Freerouting never moves parts, so place entries whose REF
# does not name exactly one footprint of the board are dropped from a temporary copy of the SES
# before import; those footprints simply keep their board position. Wires and vias in the SES
# are keyed by net name, not by reference, and are imported unchanged.
# Boards with unique, non-empty references take exactly the old code paths.
# ---------------------------------------------------------------------------------------------

def bad_refs(board):
    """References that make the DSN exporter throw: empty, or shared by >1 footprint."""
    counts = collections.Counter(fp.GetReference() for fp in board.GetFootprints())
    return {r: n for r, n in counts.items() if r == "" or n > 1}


def make_refs_unique(board):
    """Rename (in memory) every footprint with an empty or shared reference. Returns
    [(old, new), ...]. All members of a shared group are renamed, so no DSN/SES name is
    ambiguous."""
    fps = list(board.GetFootprints())
    counts = collections.Counter(fp.GetReference() for fp in fps)
    taken = set(counts)
    serial = collections.Counter()
    renamed = []
    for fp in fps:
        ref = fp.GetReference()
        if ref != "" and counts[ref] == 1:
            continue
        stem = re.sub(r"[^A-Za-z0-9_]", "_", ref) or "NOREF"
        while True:
            serial[stem] += 1
            new = "%s_dsn%d" % (stem, serial[stem])
            if new not in taken:
                break
        taken.add(new)
        fp.SetReference(new)
        renamed.append((ref, new))
    return renamed


def drop_zones_for_dsn(board, mode):
    """In memory only (the board is never saved): remove copper zones before DSN export.
    Freerouting reads an exported zone outline as solid copper of its net, so an unfilled
    whole-board pour blocks every foreign via and track on that layer.
      mode "drop": all copper zones; "power-only": keep zones only on layers of type power.
    Returns the number of zones removed. The removed objects stay referenced (KiCad 9 python
    returns broken proxies if a removed item is garbage-collected)."""
    if mode == "keep":
        return 0
    removed = []
    for z in list(board.Zones()):
        if z.GetIsRuleArea():
            continue
        if mode == "power-only":
            layers = list(z.GetLayerSet().Seq())
            if layers and all(board.GetLayerType(l) == pcbnew.LT_POWER for l in layers):
                continue
        board.Remove(z)
        removed.append(z)
    drop_zones_for_dsn.keep_alive = removed
    return len(removed)


def export_dsn(board, out_path, zones_mode="keep"):
    """ExportSpecctraDSN with the duplicate/empty-reference workaround. Returns (ok, patch)
    where patch is None when the board was exported as-is."""
    n_dropped = drop_zones_for_dsn(board, zones_mode)
    if n_dropped:
        print("dsn zones %s: %d copper zones left out of the DSN" % (zones_mode, n_dropped))
    bad = bad_refs(board)
    patch = None
    if bad:
        renamed = make_refs_unique(board)
        patch = {"kind": "refdes_unique", "bad_refs": bad, "renamed": renamed}
    ok = bool(pcbnew.ExportSpecctraDSN(board, out_path))
    if not ok:
        left = bad_refs(board)
        print("dsn export failed; remaining bad refs: %r" % (left,))
    return ok, patch


_TOK = re.compile(r'"[^"]*"|\(|\)|[^\s()"]+')


def _sexpr_end(text, i):
    """Index just past the list that opens at text[i] == '(' (quote-aware, '"' strings)."""
    depth, inq = 0, False
    for j in range(i, len(text)):
        c = text[j]
        if inq:
            if c == '"':
                inq = False
        elif c == '"':
            inq = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
    raise ValueError("unbalanced s-expression at %d" % i)


def _parse(text):
    stack = [[]]
    for t in _TOK.findall(text):
        if t == "(":
            stack.append([])
        elif t == ")":
            lst = stack.pop()
            stack[-1].append(lst)
        else:
            stack[-1].append(t)
    return stack[0][0]


def _fmt(node, ind=0):
    if not isinstance(node, list):
        return node
    if not any(isinstance(c, list) for c in node):
        return "(" + " ".join(node) + ")"
    parts = []  # keep the original order of atoms and sub-lists
    for c in node:
        if isinstance(c, list):
            parts.append("\n" + "  " * (ind + 1) + _fmt(c, ind + 1))
        else:
            parts.append((" " if parts else "") + c)
    return "(" + "".join(parts) + "\n" + "  " * ind + ")"


def filter_ses_placement(board, ses_text):
    """Drop SES (place REF ...) entries whose REF is not the reference of exactly one footprint
    of `board` (KiCad would throw or move the wrong part). Returns (text, dropped_refs); the
    text is returned unchanged when nothing is dropped."""
    m = re.search(r"\(\s*placement\b", ses_text)
    if not m:
        return ses_text, []
    s = m.start()
    e = _sexpr_end(ses_text, s)
    tree = _parse(ses_text[s:e])
    counts = collections.Counter(fp.GetReference() for fp in board.GetFootprints())
    dropped = []
    new_tree = []
    for child in tree:
        if isinstance(child, list) and child and child[0] == "component":
            kept = []
            n_place = 0
            for c in child:
                if isinstance(c, list) and c and c[0] == "place":
                    ref = c[1].strip('"') if len(c) > 1 else ""
                    if counts.get(ref, 0) != 1:
                        dropped.append(ref)
                        continue
                    n_place += 1
                kept.append(c)
            if n_place == 0 and any(isinstance(c, list) and c and c[0] == "place" for c in child):
                continue  # every place of this component was dropped
            new_tree.append(kept)
        else:
            new_tree.append(child)
    if not dropped:
        return ses_text, []
    return ses_text[:s] + _fmt(new_tree, 1) + ses_text[e:], dropped


def import_ses(board, ses_path):
    with open(ses_path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    try:
        text2, dropped = filter_ses_placement(board, text)
    except Exception as e:  # unparsable placement block: import the SES as it is
        print("ses placement filter skipped: %r" % (e,))
        text2, dropped = text, []
    path = ses_path
    if dropped:
        path = os.path.splitext(ses_path)[0] + ".placefix.ses"
        with open(path, "w", encoding="utf-8") as f:
            f.write(text2)
        print("ses placement entries dropped (ref not unique on board): %d %r"
              % (len(dropped), sorted(set(dropped))[:20]))
    return bool(pcbnew.ImportSpecctraSES(board, path))


def main(argv):
    cmd = argv[1]
    if cmd == "stats":
        b = pcbnew.LoadBoard(argv[2])
        with open(argv[3], "w", encoding="utf-8") as f:
            json.dump(stats(b), f, indent=1)
    elif cmd == "strip":
        b = pcbnew.LoadBoard(argv[2])
        mode = "keep"
        if "--zones" in argv:
            mode = argv[argv.index("--zones") + 1]
        strip(b, mode)
        pcbnew.SaveBoard(argv[3], b)
    elif cmd == "dsn":
        b = pcbnew.LoadBoard(argv[2])
        zmode = argv[argv.index("--zones") + 1] if "--zones" in argv else "keep"
        ok, patch = export_dsn(b, argv[3], zmode)  # b is never saved: changes stay in memory
        sidecar = argv[3] + ".patch.json"
        if patch:
            with open(sidecar, "w", encoding="utf-8") as f:
                json.dump(patch, f, indent=1)
            print("dsn_patch refdes_unique: %d footprints renamed, bad refs %r"
                  % (len(patch["renamed"]), patch["bad_refs"]))
        elif os.path.exists(sidecar):
            os.remove(sidecar)
        print("dsn", ok)
    elif cmd == "ses":
        b = pcbnew.LoadBoard(argv[2])
        ok = import_ses(b, argv[3])
        print("ses", ok, flush=True)
        if "--refill" in argv:
            print("refill", refill(b)[0], flush=True)
        pcbnew.SaveBoard(argv[4], b)
    elif cmd == "refill":
        b = pcbnew.LoadBoard(argv[2])
        print("refill", refill(b)[0], flush=True)
        pcbnew.SaveBoard(argv[3], b)
    elif cmd == "place":  # place <out.json> <board> [<board> ...]: a list of placement() snapshots
        res = [placement(pcbnew.LoadBoard(p)) for p in argv[3:]]
        with open(argv[2], "w", encoding="utf-8") as f:
            json.dump(res, f)
    elif cmd == "convert":  # LoadBoard + SaveBoard round trip (KiCad 9 format + .kicad_pro)
        b = pcbnew.LoadBoard(argv[2])
        pcbnew.SaveBoard(argv[3], b)
    else:
        raise SystemExit("unknown command " + cmd)


if __name__ == "__main__":
    main(sys.argv)
