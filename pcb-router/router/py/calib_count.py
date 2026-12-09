"""M0b target 1: per board and routing-attributable error type, our violations vs KiCad's DRC report. Owner: B.

  venv:  calib_count.py one <calib_hard export dir> <kicad drc.json> <out.json>
Our VIOL lines (pcbr check on the human copper) and KiCad's error-severity violations are both reduced to
(type group, unordered item-uuid pair), KiCad's dedup unit (one report per item pair and type, whatever the layer).
Routing-attributable = at least one item of the pair is a track, arc or via. Groups: clearance = KiCad
clearance + shorting_items + tracks_crossing; via_size = via_diameter + drill_out_of_range + annular_width + hole size.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import calib_hard as ch  # noqa: E402

GROUP_K = {"clearance": "clearance", "shorting_items": "clearance", "tracks_crossing": "clearance",
           "hole_clearance": "hole_clearance", "hole_to_hole": "hole_to_hole", "copper_edge_clearance": "copper_edge_clearance",
           "solder_mask_bridge": "solder_mask_bridge", "items_not_allowed": "keepout", "track_width": "track_width",
           "via_diameter": "via_size", "drill_out_of_range": "via_size", "annular_width": "via_size", "microvia_drill_out_of_range": "via_size",
           "connection_width": "connection_width", "starved_thermal": "starved_thermal",
           "length_out_of_range": "length", "skew_out_of_range": "skew", "diff_pair_gap_out_of_range": "dp_gap",
           "diff_pair_uncoupled_length_too_long": "dp_uncoupled", "track_dangling": "dangling", "via_dangling": "dangling",
           "unconnected_items": "unconnected"}
GROUP_OURS = {"clearance": "clearance", "hole_clearance": "hole_clearance", "hole_to_hole": "hole_to_hole",
              "copper_edge_clearance": "copper_edge_clearance", "solder_mask_bridge": "solder_mask_bridge", "keepout": "keepout",
              "track_width": "track_width", "via_size": "via_size"}
NIL_UUID = "00000000-0000-0000-0000-000000000000"
ROUTING_TYPES = ("length", "skew", "dp_gap", "dp_uncoupled", "starved_thermal")
CAP = {"clearance": 499}
CAP_DEFAULT = 199


def our_pairs(d, items):
    """VIOL lines -> {(group, frozenset(uuids))}: list of raw lines."""
    # sid -> uuid of a copper graphic (statics start with the CU records in file order; GR uuids follow the CU G order)
    gr_of_sid = {}
    sid = 0
    g = 0
    with open(os.path.join(d, "board.pcbr"), encoding="ascii") as f:
        for line in f:
            if line.startswith("CU "):
                if line[3] == "G":
                    gr_of_sid[sid] = items["GR"][g] if g < len(items["GR"]) else None
                    g += 1
                sid += 1
    if g != len(items.get("GR", [])):
        print("warning: %d CU G records, %d GR uuids" % (g, len(items.get("GR", []))))
    rc, so, se = ch.run_pcbr(["check", os.path.join(d, "board.pcbr"), os.path.join(d, "human.routes"), "--report", os.path.join(d, "check_human.txt")])
    if rc not in (0, 1):
        raise SystemExit("pcbr check failed: %s" % se[-500:])
    out = {}
    with open(os.path.join(d, "check_human.txt"), encoding="utf-8") as f:
        for line in f:
            if not line.startswith("VIOL "):
                continue
            t = line.split()
            rel, a, b = t[1], t[2], t[3]
            grp = GROUP_OURS.get(rel, rel)
            us = []
            for lbl in (a, b):
                if lbl == "-":
                    continue
                m = re.match(r"^GR\d+:(\d+)$", lbl)
                u = gr_of_sid.get(int(m.group(1))) if m else ch.label_uuid(items, lbl)
                us.append(u if u else lbl)
            out.setdefault((grp, frozenset(us)), []).append(line.strip())
    return out


def our_lengths(d):
    """RULELEN violations of `pcbr length` (length rules incl. fromTo, FORMAT.md item 20) keyed by (rule, net)."""
    rep = os.path.join(d, "length_human.txt")
    rc, so, se = ch.run_pcbr(["length", os.path.join(d, "board.pcbr"), os.path.join(d, "human.routes"), "--report", rep])
    out = {}
    if rc != 0:
        print("warning: pcbr length rc %d %s" % (rc, se[-300:]))
        return out
    with open(rep, encoding="utf-8") as f:
        for line in f:
            t = line.split()
            if t and t[0] == "RULELEN" and t[9] == "1":
                out[("length", frozenset(("rule:" + ch.dec(t[2]), "net:" + ch.dec(t[4]))))] = [line.strip()]
    return out


def kicad_pairs(rep):
    out = {}
    for v in rep.get("violations", []):
        if v.get("severity") != "error":
            continue
        grp = GROUP_K.get(v["type"], "other:" + v["type"])
        # single-item reports carry a nil-uuid second item (the JSON writer resolves it to some board item)
        us = frozenset(it.get("uuid") for it in v.get("items", []) if it.get("uuid") != NIL_UUID)
        if grp == "length":  # KiCad reports 2 of the (rule, net) items; key by rule and net
            m = re.search(r"'([^']+)'", v.get("description", ""))
            nets = {re.search(r"\[([^\]]*)\]", it.get("description", "")).group(1) for it in v.get("items", [])
                    if re.search(r"\[([^\]]*)\]", it.get("description", ""))}
            us = frozenset(["rule:" + (m.group(1) if m else "?")] + ["net:" + n for n in nets])
        out.setdefault((grp, us), []).append({"type": v["type"], "desc": v.get("description"), "items": [it.get("description") for it in v.get("items", [])]})
    for v in rep.get("unconnected_items", []):
        us = frozenset(it.get("uuid") for it in v.get("items", []))
        out.setdefault(("unconnected", us), []).append({"type": "unconnected_items", "desc": v.get("description")})
    return out


def mode_one(argv):
    d, drc, outp = argv[0], argv[1], argv[2]
    with open(os.path.join(d, "items.json"), encoding="utf-8") as f:
        items = json.load(f)
    routed = set(items["T"]) | set(items["V"])
    ours = our_pairs(d, items)
    ours.update(our_lengths(d))
    with open(drc, encoding="utf-8") as f:
        rep = json.load(f)
    kic = kicad_pairs(rep)
    # KiCad's limit counts reports before our (pair) dedup: a type is capped when its raw error count reaches the cap
    raw = {}
    for v in rep.get("violations", []):
        if v.get("severity") == "error":
            g_ = GROUP_K.get(v["type"], "other:" + v["type"])
            raw[g_] = raw.get(g_, 0) + 1
    groups = sorted({k[0] for k in ours} | {k[0] for k in kic})
    res = {"board": d, "drc": drc, "groups": {}}
    for gname in groups:
        o = {k for k in ours if k[0] == gname}
        kk = {k for k in kic if k[0] == gname}
        # types caused by routing whatever items KiCad names (lengths: pads; starved thermals: pad + zone)
        k_route = set(kk) if gname in ROUTING_TYPES else {k for k in kk if k[1] & routed}
        k_static = kk - k_route
        cap = CAP.get(gname, CAP_DEFAULT)
        both = o & k_route
        res["groups"][gname] = {
            "ours": len(o), "kicad": len(kk), "kicad_routing": len(k_route), "kicad_static_only": len(k_static), "both": len(both),
            "kicad_capped": raw.get(gname, 0) >= cap, "kicad_raw": raw.get(gname, 0),
            "ours_only": [ours[k][0] for k in sorted(o - k_route, key=lambda x: sorted(map(str, x[1])))][:60],
            "kicad_only": [dict(kic[k][0], uuids=sorted(map(str, k[1]))) for k in sorted(k_route - o, key=lambda x: sorted(map(str, x[1])))][:60],
            "n_ours_only": len(o - k_route), "n_kicad_only": len(k_route - o),
            "static_examples": [kic[k][0] for k in list(k_static)[:5]],
        }
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    for gname, r in res["groups"].items():
        print("%-22s ours %4d  kicad %4d (routing %4d, static %4d%s)  both %4d  ours-only %4d  kicad-only %4d" % (
            gname, r["ours"], r["kicad"], r["kicad_routing"], r["kicad_static_only"], ", capped" if r["kicad_capped"] else "", r["both"],
            r["n_ours_only"], r["n_kicad_only"]))


def main():
    mode, argv = sys.argv[1], sys.argv[2:]
    {"one": mode_one}[mode](argv)


if __name__ == "__main__":
    main()
