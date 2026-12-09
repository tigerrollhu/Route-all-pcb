"""Per-net routed length + net class + diff-pair partner, run under KiCad 9's python (pcbnew).

  <KiCad9>\\bin\\python.exe extract_nets.py <board.kicad_pcb> <out_nets.json>

Lengths are millimetres. Track length = sum of PCB_TRACK segment lengths + PCB_ARC true arc
lengths (PCB_ARC::GetLength = r * angle). Via barrel length is NOT included here (KiCad 9's DRC
adds it, plus pad-to-die); the rule writer takes tolerances from KiCad DRC's own measurement.
Also dumps footprints (ref/value/fpid/pad count), net classes (incl. diff-pair width/gap) and
the KiCad 8+ tuning-pattern objects (targets per net) parsed from the board text.
"""
import json
import re
import sys

sys.path.insert(0, r"D:\fuether\pcb-route\harness")
import kquiet  # noqa: E402,F401  (silence modal wx message boxes before pcbnew loads)
import pcbnew  # noqa: E402

NM = 1e-6


def match_dp_suffix(name):
    """Port of KiCad DRC_ENGINE::MatchDpSuffix: returns (sign, base, complement) or None."""
    rv = 0
    count = 0
    comp = ""
    for ch in reversed(name):
        count += 1
        if ch.isdigit() or ch == "_":
            continue
        if ch == "+":
            comp, rv = "-", 1
        elif ch == "-":
            comp, rv = "+", -1
        elif ch == "N":
            comp, rv = "P", -1
        elif ch == "P":
            comp, rv = "N", 1
        break
    if rv == 0:
        return None
    base = name[: len(name) - count]
    return rv, base, base + comp + name[len(name) - count + 1:]


def netclass_info(ds):
    out = {}
    ns = ds.m_NetSettings
    items = []
    try:
        items.append(("Default", ns.GetDefaultNetclass()))
    except Exception:
        pass
    try:
        ncs = ns.GetNetclasses()
        for k in list(ncs.keys()):
            items.append((str(k), ncs[k]))
    except Exception as e:
        out["_error"] = repr(e)
    for name, nc in items:
        d = {}
        for key, getter in (("clearance", "GetClearance"), ("track_width", "GetTrackWidth"),
                            ("diff_pair_width", "GetDiffPairWidth"), ("diff_pair_gap", "GetDiffPairGap"),
                            ("via_diameter", "GetViaDiameter")):
            try:
                d[key] = round(getattr(nc, getter)() * NM, 5)
            except Exception:
                pass
        out[name] = d
    return out


TP_RE = re.compile(r"\(generated\s*\(uuid [^)]*\)\s*\(type tuning_pattern\)(.*?)\(members", re.S)


def tuning_patterns(path):
    txt = open(path, encoding="utf-8", errors="replace").read()
    res = []
    for m in TP_RE.finditer(txt):
        body = m.group(1)

        def g(key, num=True):
            mm = re.search(r"\(" + key + r" (\"[^\"]*\"|[^)\s]+)\)", body)
            if not mm:
                return None
            v = mm.group(1).strip('"')
            if num:
                try:
                    return float(v)
                except ValueError:
                    return v
            return v
        res.append({
            "net": g("last_netname", False), "mode": g("tuning_mode", False),
            "override": g("override_custom_rules", False), "layer": g("layer", False),
            "target": g("target_length"), "tmin": g("target_length_min"), "tmax": g("target_length_max"),
            "skew": g("target_skew"), "smin": g("target_skew_min"), "smax": g("target_skew_max"),
            "status": g("last_status", False), "tuning": g("last_tuning", False),
        })
    return res


def main():
    path, out = sys.argv[1], sys.argv[2]
    b = pcbnew.LoadBoard(path)
    ns = b.GetDesignSettings().m_NetSettings
    nets = {}
    for code, ni in b.GetNetsByNetcode().items():
        if code <= 0:
            continue
        name = ni.GetNetname()
        ncn = ""
        try:
            nc = ns.GetEffectiveNetClass(name)
            ncn = nc.GetName()
            if not ncn:
                ncn = nc.GetHumanReadableName()
        except Exception:
            pass
        if not ncn:
            try:
                ncn = ni.GetNetClass().GetName()
            except Exception:
                ncn = ""
        nets[name] = {"code": code, "netclass": ncn, "len": 0.0, "nseg": 0, "narc": 0, "nvia": 0,
                      "layers": [], "pads": [], "p2d": 0.0}
    for t in b.GetTracks():
        name = t.GetNetname()
        if name not in nets:
            continue
        r = nets[name]
        tt = t.Type()
        if tt == pcbnew.PCB_VIA_T:
            r["nvia"] += 1
            continue
        r["len"] += t.GetLength() * NM
        if tt == pcbnew.PCB_ARC_T:
            r["narc"] += 1
        else:
            r["nseg"] += 1
        ln = b.GetLayerName(t.GetLayer())
        if ln not in r["layers"]:
            r["layers"].append(ln)
    fps = {}
    for fp in b.GetFootprints():
        ref = fp.GetReference()
        fps[ref] = {"value": fp.GetValue(), "fpid": fp.GetFPIDAsString(), "npads": len(fp.Pads()),
                    "side": "B" if fp.IsFlipped() else "F"}
        pos = fp.GetPosition()
        fps[ref]["x"] = round(pos.x * NM, 4)
        fps[ref]["y"] = round(pos.y * NM, 4)
        for p in fp.Pads():
            name = p.GetNetname()
            if name in nets:
                nets[name]["pads"].append(ref + "-" + str(p.GetNumber()))
                pp = p.GetPosition()
                try:
                    pf = p.GetPinFunction()
                except Exception:
                    pf = ""
                nets[name].setdefault("padinfo", []).append(
                    [ref, str(p.GetNumber()), round(pp.x * NM, 4), round(pp.y * NM, 4), pf])
                try:
                    nets[name]["p2d"] += p.GetPadToDieLength() * NM
                except Exception:
                    pass
    names = set(nets)
    for name, r in nets.items():
        r["len"] = round(r["len"], 4)
        r["p2d"] = round(r["p2d"], 4)
        m = match_dp_suffix(name)
        if m and m[2] in names:
            r["dp_sign"] = m[0]
            r["dp_partner"] = m[2]
            r["dp_base"] = m[1]
    ds = b.GetDesignSettings()
    res = {"board": path, "copper_layers": b.GetCopperLayerCount(), "nets": nets, "footprints": fps,
           "netclasses": netclass_info(ds), "tuning_patterns": tuning_patterns(path)}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=0)
    print("nets", len(nets), "fps", len(fps), "tp", len(res["tuning_patterns"]))


if __name__ == "__main__":
    main()
