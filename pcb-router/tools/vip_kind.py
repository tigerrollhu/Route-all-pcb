"""Plain Python: which kind of surface pad a via sits in (coordinator 11-15, package 1115g). One definition for the
judge (tools\\fab_floor.py through its pcbnew adapter) and the plain-Python scans (lk_vip_kpcb.py).

Type (i), exposed or thermal pad: the pad meets at least one of
  H heatsink: its fabrication property is heatsink (KiCad pad_prop_heatsink);
  E exposed / tab pad: it is its footprint's unique largest copper pad by area, the footprint has at least 3 copper
    pads, and either the footprint name matches PKG (no-lead and power packages: QFN, DFN, SON, MLF / MLP, LFCSP, LGA,
    PowerPAK / PowerPAD / PowerSO, DPAK / D2PAK, TO-252 / 263 / 268 / 277, SOT-223, SOT-89, SC-73, HSOP, HTSSOP,
    HVSSOP, HSOIC, HTQFP, HLQFP, or "EP" / "ExposedPad" / "ThermalPad" in the name), or its area is at least
    TAB_RATIO (4) times the footprint's next-largest copper pad;
  P paste reduction or paste window: its own solder-paste margin or margin ratio is negative (the footprint's when
    the pad sets none), or an item on its footprint's paste layer (a paste-layer graphic, or a pad with paste and no
    copper) has its centre inside the pad;
  Z zone-connected to ground or power: its net name (last path component) matches PWR, a copper zone of that net on
    the pad's layer holds the pad centre inside its outline, and neither the pad (or, when the pad sets none, its
    footprint) says zone connection "none" nor the zone says connect_pads "no".
Type (ii): every other surface pad.
A via is type (i) when every surface pad it overlaps is of its own net and type (i); otherwise type (ii)."""
import re

TAB_RATIO = 4.0
PKG = re.compile(r"QFN|DFN|SON|MLF|MLP|LFCSP|LGA|POWERPAK|POWERPAD|POWERSO|DPAK|TO-?252|TO-?263|TO-?268|TO-?277|"
                 r"SOT-?223|SOT-?89|SC-?73|HSOP|HTSSOP|HVSSOP|HSOIC|HTQFP|HLQFP|EXPOSED|THERMAL|\dEP|(?<![A-Z])EP(?![A-Z])")
PWR = re.compile(r"GND|VSS|VEE|EARTH|VCC|VDD|VBUS|VBAT|VIN|VSYS|VPP|VREF|VCORE|PWR|POWER|SUPPLY")
PWR_V = re.compile(r"^[+-]|^\d+(\.\d+)?V\d*$|^\d+V\d+$|^0V$|^V[+-]$")


def declared_field(props):
    """S0's leak-free footprint vip rule (ingest.py, b830061): a field named VIA_IN_PAD or VIP (letters and digits,
    any case) with the value 1 / yes / y / true / allowed / allow. props: {field name: text}."""
    for k, v in (props or {}).items():
        if "".join(ch for ch in str(k).lower() if ch.isalnum()) in ("viainpad", "vip") and \
                str(v).strip().lower() in ("1", "yes", "y", "true", "allowed", "allow"):
            return True
    return False


def power_name(netname):
    n = (netname or "").split("/")[-1].upper()
    return bool(n) and (PWR.search(n) is not None or PWR_V.search(n) is not None)


def board_kinds(B, in_poly):
    """kind(pad, layer) -> the type (i) rule letters of a surface pad on one copper layer ("" = type (ii)), for a
    kpcb_lite.Board B (in_poly = kpcb_lite.in_poly). Cached per (pad, layer)."""
    fpinfo = {}
    for fp in B.fps:
        cu_pads = [p for p in fp["pads"] if any(l.endswith(".Cu") for l in p.layers)]
        paste = list(fp["paste_items"])
        for p in fp["pads"]:
            if not any(l.endswith(".Cu") for l in p.layers) and any(l.endswith(".Paste") for l in p.layers):
                paste += [(l, p.sx(), p.sy()) for l in p.layers if l.endswith(".Paste")]
        fpinfo[id(fp)] = ([p.area() for p in cu_pads], paste)
    zones = {}
    for z in B.zones:
        for l in z["layers"]:
            zones.setdefault((z["net"], l), []).append(z)
    cache = {}

    def kind(p, layer):
        key = (id(p), layer)
        if key not in cache:
            fp = p.fp
            areas, paste = fpinfo[id(fp)]
            side = layer.split(".")[0]
            pts = [(x, y) for l, x, y in paste if l.split(".")[0] == side]
            zone_hit = any(z["mode"] != "no" and any(in_poly(p.sx(), p.sy(), o) for o in z["outlines"])
                           for z in zones.get((p.net, layer), ()))
            cache[key] = pad_rules({"area": p.area(), "props": p.props, "paste_margin": p.paste_margin,
                                    "paste_ratio": p.paste_ratio, "zone_connect": p.zone_connect,
                                    "netname": p.netname, "inside": lambda x, y: p.dist(x, y) <= 0.0},
                                   {"name": fp["lib"].split(":")[-1], "paste_margin": fp["paste_margin"],
                                    "paste_ratio": fp["paste_ratio"], "zone_connect": fp["zone_connect"]},
                                   areas, pts, zone_hit)
        return cache[key]
    return kind


def pad_rules(pad, fp, copper_pads, paste_points, zone_hit):
    """The type (i) rules a surface pad meets, as a sorted string of letters ("" = type (ii)).
    pad: dict area, props (list of str), paste_margin, paste_ratio, zone_connect, netname, inside(x, y) -> bool;
    fp: dict name, paste_margin, paste_ratio, zone_connect; copper_pads: areas of the footprint's copper pads (this
    pad included); paste_points: centres of the footprint's paste-layer items on the pad's side; zone_hit: True when a
    copper zone of the pad's net on its layer holds the pad centre and its connect_pads is not "no"."""
    r = set()
    if any("heatsink" in str(p).lower() for p in pad.get("props") or ()):
        r.add("H")
    areas = sorted(copper_pads, reverse=True)
    if len(areas) >= 3 and pad["area"] >= areas[0] - 1 and areas[0] > areas[1] + 1:
        if PKG.search((fp.get("name") or "").upper()) or areas[0] >= TAB_RATIO * areas[1]:
            r.add("E")
    pm = pad.get("paste_margin") if pad.get("paste_margin") is not None else fp.get("paste_margin")
    pr = pad.get("paste_ratio") if pad.get("paste_ratio") is not None else fp.get("paste_ratio")
    if (pm is not None and pm < 0) or (pr is not None and pr < 0) or any(pad["inside"](x, y) for x, y in paste_points):
        r.add("P")
    zc = pad.get("zone_connect") if pad.get("zone_connect") is not None else fp.get("zone_connect")
    if zone_hit and zc != 0 and power_name(pad.get("netname")):
        r.add("Z")
    return "".join(sorted(r))
