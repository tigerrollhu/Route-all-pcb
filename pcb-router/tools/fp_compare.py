"""KiCad python: compare placement and fixed copper of two boards (human original vs routed).

  KiCad9 python fp_compare.py <a.kicad_pcb> <b.kicad_pcb> <out.json>

Placement = multiset of (footprint id, layer, x, y, orientation) and per-pad (number, net name,
x, y, size, layer set). Also counts zones, copper graphics and the minimum track width on b.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "harness"))
import kquiet  # noqa: E402,F401  (must precede pcbnew)
import pcbnew  # noqa: E402


def snap(path):
    b = pcbnew.LoadBoard(path)
    fps = []
    pads = []
    for fp in b.GetFootprints():
        p = fp.GetPosition()
        fps.append((str(fp.GetFPID().GetUniStringLibItemName()), fp.GetLayer(), p.x, p.y,
                    round(fp.GetOrientationDegrees(), 3)))
        for pad in fp.Pads():
            q = pad.GetPosition()
            s = pad.GetSize()
            pads.append((pad.GetNumber(), pad.GetNetname(), q.x, q.y, s.x, s.y,
                         pad.GetLayerSet().FmtHex()))
    tracks = [t for t in b.GetTracks() if t.GetClass() in ("PCB_TRACK", "PCB_ARC")]
    vias = [t for t in b.GetTracks() if t.GetClass() == "PCB_VIA"]
    zones = [z for z in b.Zones() if not z.GetIsRuleArea()]
    ds = b.GetDesignSettings()
    return {
        "fps": sorted(fps), "pads": sorted(pads),
        "zones": len(zones), "rule_areas": sum(1 for z in b.Zones() if z.GetIsRuleArea()),
        "tracks": len(tracks), "vias": len(vias),
        "min_track_nm": min([t.GetWidth() for t in tracks] or [0]),
        "min_via_dia_nm": min([v.GetWidth(pcbnew.F_Cu) for v in vias] or [0]),
        "min_via_drill_nm": min([v.GetDrillValue() for v in vias] or [0]),
        "board_min_track_nm": ds.m_TrackMinWidth,
        "board_min_clear_nm": ds.m_MinClearance,
    }


def main():
    a = snap(sys.argv[1])
    b = snap(sys.argv[2])
    out = {
        "placement_same": a["fps"] == b["fps"],
        "pads_same": a["pads"] == b["pads"],
        "n_fps": len(a["fps"]), "n_pads": len(a["pads"]),
        "fp_diff": len(set(a["fps"]) ^ set(b["fps"])),
        "pad_diff": len(set(a["pads"]) ^ set(b["pads"])),
        "zones": [a["zones"], b["zones"]], "rule_areas": [a["rule_areas"], b["rule_areas"]],
        "human_min_track_nm": a["min_track_nm"], "ours_min_track_nm": b["min_track_nm"],
        "human_min_via_dia_nm": a["min_via_dia_nm"], "ours_min_via_dia_nm": b["min_via_dia_nm"],
        "human_min_via_drill_nm": a["min_via_drill_nm"], "ours_min_via_drill_nm": b["min_via_drill_nm"],
        "board_min_track_nm": b["board_min_track_nm"], "board_min_clear_nm": b["board_min_clear_nm"],
    }
    with open(sys.argv[3], "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
