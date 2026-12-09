"""Via / WL census of failing boards (agent H): one cause per board, from our copper vs the human's.

  venv python via_census.py <run_root> <ids.txt|id,id,...> <out.json> [--pcbr EXE] [--md OUT.md]

Per board (run_root\\boards\\<id>\\: board.pcbr or board_v.pcbr, detail.routes, opt.routes, human.routes):
- per net: vias in S3 (detail), S5 (opt) and the human; copper layers used; centre-line WL;
- excess nets: our S5 vias > the human's on that net;
- each excess net is put through a transplant test with `pcbr check`: our copper without that net plus the
  human's copper of that net. `fits` = the human copper of the net has no conflict with our other nets'
  copper (only conflicts the human copper does not already have against static items count);
- bus groups: >= 4 two-pin nets joining the same footprint pair; for each bus group with an excess net the
  whole group's human copper is transplanted at once (`bus_fits`);
- pad layers: SMD-only nets whose pads lie on more than one copper layer (a via is forced unless a THT pad
  of the net changes layer), and nets where the human changes layer through a THT pad.

Cause per excess net, first match:
  S5 miss        the single-net transplant fits: a route with fewer vias exists in our own context;
  bus            the net is in a bus group that the human routes on one layer without vias;
  pad layer      the human's fewer vias come from THT pads used as layer changes, or the net is forced;
  negotiation    the human route is blocked by our other nets' copper (S3 layer / topology choice).
The board's cause is the one with the most excess vias. WL boards are reported with their per-net WL
excess and the same transplant test on the nets with the largest WL excess.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def dec(tok):
    try:
        import pcbr_io
        return pcbr_io.dec(tok)
    except Exception:  # noqa: BLE001
        return tok


def read_board(path):
    b = {"nets": {}, "pads": {}, "fps": {}, "layers": [], "spans": {}, "rules": {}, "net_pads": defaultdict(list)}
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            k = t[0]
            if k == "NET" and len(t) >= 6:
                b["nets"][int(t[1])] = {"name": dec(t[2]), "vcap": int(t[4]), "kind": t[5]}
            elif k == "FP" and len(t) >= 7:
                b["fps"][int(t[1])] = {"ref": dec(t[2]), "side": t[6] if len(t) > 6 else "?"}
            elif k == "PAD" and len(t) >= 9:
                pid, fid, num, net = int(t[1]), int(t[2]), dec(t[3]), int(t[4])
                ls = t[8]
                layers = None if ls == "*" else [int(x) for x in ls.split(",") if x and x != "-"]
                b["pads"][pid] = {"fid": fid, "num": num, "net": net, "x": int(t[5]), "y": int(t[6]),
                                  "attr": t[7], "layers": layers}
                if net:
                    b["net_pads"][net].append(pid)
            elif k == "LAYER" and len(t) >= 6:
                b["layers"].append({"idx": int(t[1]), "name": t[3], "role": t[5]})
            elif k == "SPAN" and len(t) >= 5:
                b["spans"][int(t[1])] = (int(t[2]), int(t[3]))
            elif k == "RULE" and len(t) >= 3:
                try:
                    b["rules"][t[1]] = int(t[2])
                except ValueError:
                    pass
    nl = len(b["layers"])
    for p in b["pads"].values():
        if p["layers"] is None:
            p["layers"] = list(range(nl))
    return b


def read_routes(path):
    r = {"head": [], "T": [], "V": [], "other": []}
    if not os.path.exists(path):
        return None
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            t = line.split()
            if not t:
                continue
            if t[0] == "T":
                r["T"].append(line)
            elif t[0] == "V":
                r["V"].append(line)
            elif t[0] in ("PCBR-ROUTES", "SOURCE", "STAGE"):
                r["head"].append(line)
    return r


def net_stats(r, b):
    """per net: vias, layers used, WL (nm), WL per layer."""
    st = defaultdict(lambda: {"v": 0, "layers": set(), "wl": 0.0, "wl_l": defaultdict(float), "vpts": []})
    for line in r["T"]:
        t = line.split()
        n, lay = int(t[1]), int(t[2])
        ax, ay, bx, by = map(int, t[6:10])
        d = math.hypot(ax - bx, ay - by)
        s = st[n]
        s["layers"].add(lay)
        s["wl"] += d
        s["wl_l"][lay] += d
    for line in r["V"]:
        t = line.split()
        n = int(t[1])
        st[n]["v"] += 1
        st[n]["vpts"].append((int(t[3]), int(t[4])))
    return st


def write_routes(path, head, T, V):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        for h in head:
            if h.startswith("STAGE"):
                f.write("STAGE census\n")
            else:
                f.write(h + "\n")
        for x in T:
            f.write(x + "\n")
        for x in V:
            f.write(x + "\n")
        f.write("END\n")


def run_check(pcbr, board, routes, tmpd):
    rep = os.path.join(tmpd, "rep.txt")
    if os.path.exists(rep):
        os.remove(rep)
    subprocess.run([pcbr, "check", board, routes, "--report", rep], capture_output=True, text=True, timeout=600)
    out = []
    if os.path.exists(rep):
        with open(rep, encoding="ascii", errors="replace") as f:
            for line in f:
                t = line.split()
                if t and t[0] == "VIOL" and len(t) >= 5:
                    out.append((t[1], t[2], t[3], t[4]))
    return out


def _idx(label):
    if label[:1] in ("T", "V") and label[1:].isdigit():
        return label[0], int(label[1:])
    return None, None


def transplant(pcbr, board, ours, human, nets, tmpd, human_static_base):
    """Our copper without `nets` + the human copper of `nets`; conflicts of the moved copper with our other
    copper, and with static items beyond what the human copper already has (human_static_base: set of
    (net, rel, static label) the human board shows)."""
    keepT = [x for x in ours["T"] if int(x.split()[1]) not in nets]
    keepV = [x for x in ours["V"] if int(x.split()[1]) not in nets]
    movT = [x for x in human["T"] if int(x.split()[1]) in nets]
    movV = [x for x in human["V"] if int(x.split()[1]) in nets]
    p = os.path.join(tmpd, "tp.routes")
    write_routes(p, ours["head"], keepT + movT, keepV + movV)
    viol = run_check(pcbr, board, p, tmpd)
    nT, nV = len(keepT), len(keepV)

    def moved(lab):
        k, i = _idx(lab)
        if k == "T":
            return i >= nT
        if k == "V":
            return i >= nV
        return False

    def net_of(lab):
        k, i = _idx(lab)
        if k == "T":
            return int((keepT + movT)[i].split()[1])
        if k == "V":
            return int((keepV + movV)[i].split()[1])
        return None

    vs_ours, vs_static = 0, 0
    blockers = defaultdict(int)
    for rel, a, bb, lay in viol:
        ma, mb = moved(a), moved(bb)
        if not (ma or mb):
            continue
        other = bb if ma else a
        if ma and mb:
            continue  # moved copper against itself: the human's own business
        k, _ = _idx(other)
        if k is not None:
            vs_ours += 1
            blockers[net_of(other)] += 1
        else:
            key = (net_of(a if ma else bb), rel, other)
            if key not in human_static_base:
                vs_static += 1
    return {"vs_ours": vs_ours, "vs_static": vs_static, "blockers": dict(sorted(blockers.items(), key=lambda kv: -kv[1])[:6])}


def human_static_conflicts(pcbr, board, human, tmpd):
    p = os.path.join(tmpd, "hum.routes")
    write_routes(p, human["head"], human["T"], human["V"])
    viol = run_check(pcbr, board, p, tmpd)
    base = set()
    for rel, a, bb, lay in viol:
        for x, y in ((a, bb), (bb, a)):
            k, i = _idx(x)
            if k and _idx(y)[0] is None:
                net = int((human["T"] if k == "T" else human["V"])[i].split()[1])
                base.add((net, rel, y))
    return base


def bus_groups(b, min_size=4):
    """two-pin nets keyed by their unordered footprint pair; groups with >= min_size nets."""
    g = defaultdict(list)
    for n, pads in b["net_pads"].items():
        if len(pads) != 2:
            continue
        f1, f2 = b["pads"][pads[0]]["fid"], b["pads"][pads[1]]["fid"]
        if f1 == f2:
            continue
        g[tuple(sorted((f1, f2)))].append(n)
    return {k: v for k, v in g.items() if len(v) >= min_size}


def pad_info(b, n):
    pads = [b["pads"][p] for p in b["net_pads"].get(n, [])]
    smd_layers = set()
    tht = 0
    for p in pads:
        if p["attr"] in ("pth",):
            tht += 1
        else:
            smd_layers.update(p["layers"])
    forced = tht == 0 and len(smd_layers) > 1 and all(len(p["layers"]) == 1 for p in pads)
    return {"pins": len(pads), "tht": tht, "smd_layers": sorted(smd_layers), "forced_via": forced}


def census_board(pcbr, run_root, bid, tmp_root):
    wd = os.path.join(run_root, "boards", bid)
    bf = os.path.join(wd, "board_v.pcbr")
    if not os.path.exists(bf):
        bf = os.path.join(wd, "board.pcbr")
    b = read_board(bf)
    ours = read_routes(os.path.join(wd, "opt.routes"))
    det = read_routes(os.path.join(wd, "detail.routes"))
    hum = read_routes(os.path.join(wd, "human.routes"))
    row = {}
    try:
        with open(os.path.join(wd, "row.json"), encoding="utf-8") as f:
            row = json.load(f)
    except Exception:  # noqa: BLE001
        try:
            # h_dev.py work dir: dev_row.json
            with open(os.path.join(wd, "dev_row.json"), encoding="utf-8") as f:
                d = json.load(f)
            row = {"vias": d.get("vias"), "vias_ref": d.get("vias_h"), "wl_mm": d.get("wl_mm"), "wl_ref_trim_mm": d.get("wl_h_trim_mm"),
                   "opt_stats": {"lambda_v_nm": d.get("lambda_nm")}}
        except Exception:  # noqa: BLE001
            pass
    so, sd, sh = net_stats(ours, b), net_stats(det, b), net_stats(hum, b)
    nl = len(b["layers"])
    tmpd = tempfile.mkdtemp(prefix="vc_", dir=tmp_root)
    hbase = human_static_conflicts(pcbr, bf, hum, tmpd)
    buses = bus_groups(b)
    bus_of = {}
    for k, nets in buses.items():
        for n in nets:
            bus_of[n] = k
    nets = sorted(set(so) | set(sh) | set(sd))
    res = {"id": bid, "layers": nl, "pads": len(b["pads"]), "nets": len(b["net_pads"]),
           "vias_row": row.get("vias"), "vias_ref_row": row.get("vias_ref"),
           "wl_mm": row.get("wl_mm"), "wl_ref_trim_mm": row.get("wl_ref_trim_mm"),
           "vias_S3": sum(sd[n]["v"] for n in nets), "vias_S5": sum(so[n]["v"] for n in nets),
           "vias_H": sum(sh[n]["v"] for n in nets),
           "vcap0": all(x["vcap"] == 0 for k, x in b["nets"].items() if k),
           "board_file": os.path.basename(bf),
           "lambda_v_nm": (row.get("opt_stats") or {}).get("lambda_v_nm"),
           "buses": {"%s-%s" % (b["fps"][k[0]]["ref"], b["fps"][k[1]]["ref"]): len(v) for k, v in buses.items()},
           "excess": [], "saved": []}
    for n in nets:
        vo, vh, vd = so[n]["v"], sh[n]["v"], sd[n]["v"]
        if vo > vh:
            pi = pad_info(b, n)
            hl, ol = sorted(sh[n]["layers"]), sorted(so[n]["layers"])
            tp = transplant(pcbr, bf, ours, hum, {n}, tmpd, hbase)
            e = {"net": n, "name": b["nets"].get(n, {}).get("name"), "vS5": vo, "vS3": vd, "vH": vh,
                 "layers_ours": ol, "layers_h": hl, "wl_ours_mm": round(so[n]["wl"] / 1e6, 2),
                 "wl_h_mm": round(sh[n]["wl"] / 1e6, 2), "bus": None, **pi, "tp": tp}
            if n in bus_of:
                k = bus_of[n]
                e["bus"] = "%s-%s/%d" % (b["fps"][k[0]]["ref"], b["fps"][k[1]]["ref"], len(buses[k]))
            # human changes layer through a THT pad: more layers than vias + 1
            e["h_tht_layer_change"] = bool(pi["tht"]) and len(hl) > vh + 1
            res["excess"].append(e)
        elif vh > vo:
            res["saved"].append({"net": n, "name": b["nets"].get(n, {}).get("name"), "vS5": vo, "vH": vh})
    # bus transplant per bus group with an excess net (and the human single-layer check)
    res["bus_tp"] = {}
    for k, bn in buses.items():
        if not any(e["net"] in bn for e in res["excess"]):
            continue
        hv = sum(sh[n]["v"] for n in bn)
        hlay = set()
        for n in bn:
            hlay |= sh[n]["layers"]
        tp = transplant(pcbr, bf, ours, hum, set(bn), tmpd, hbase)
        res["bus_tp"]["%s-%s" % (b["fps"][k[0]]["ref"], b["fps"][k[1]]["ref"])] = {
            "nets": len(bn), "h_vias": hv, "h_layers": sorted(hlay), "ours_vias": sum(so[n]["v"] for n in bn), **tp}
    # all excess nets at once
    if res["excess"]:
        res["all_tp"] = transplant(pcbr, bf, ours, hum, {e["net"] for e in res["excess"]}, tmpd, hbase)
    # WL per net: largest excess over the human
    wlx = []
    for n in nets:
        d = (so[n]["wl"] - sh[n]["wl"]) / 1e6
        if d > 0.5:
            wlx.append((d, n))
    wlx.sort(reverse=True)
    res["wl_excess_nets"] = []
    for d, n in wlx[:8]:
        tp = transplant(pcbr, bf, ours, hum, {n}, tmpd, hbase)
        res["wl_excess_nets"].append({"net": n, "name": b["nets"].get(n, {}).get("name"), "d_mm": round(d, 2),
                                      "wl_ours_mm": round(so[n]["wl"] / 1e6, 2), "wl_h_mm": round(sh[n]["wl"] / 1e6, 2),
                                      "vS5": so[n]["v"], "vH": sh[n]["v"], "tp": tp})
    res["wl_ours_center_mm"] = round(sum(so[n]["wl"] for n in nets) / 1e6, 1)
    res["wl_h_center_mm"] = round(sum(sh[n]["wl"] for n in nets) / 1e6, 1)
    classify(res)
    return res


def classify(res):
    cause_v = defaultdict(int)
    for e in res["excess"]:
        x = e["vS5"] - e["vH"]
        bus_planar = False
        if e["bus"]:
            k = e["bus"].split("/")[0]
            bt = res["bus_tp"].get(k)
            bus_planar = bt is not None and bt["h_vias"] == 0 and len(bt["h_layers"]) == 1
        bound = (not e["tht"]) and len(e["smd_layers"]) == 1 and e["vH"] == 0 and e["layers_h"] == e["smd_layers"]
        e["bound_bridge"] = bound
        if e["tp"]["vs_ours"] == 0 and e["tp"]["vs_static"] == 0:
            c = "S5 miss"
        elif bus_planar:
            c = "bus"
        elif bound:
            c = "single-layer bridge"
        elif e["h_tht_layer_change"] or e["forced_via"]:
            c = "pad layer"
        else:
            c = "negotiation"
        e["cause"] = c
        cause_v[c] += x
    res["cause_vias"] = dict(cause_v)
    res["cause"] = max(cause_v.items(), key=lambda kv: kv[1])[0] if cause_v else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_root")
    ap.add_argument("ids")
    ap.add_argument("out")
    ap.add_argument("--pcbr", default=r"C:\Users\notin\pcb-route-data\runs\pcbr_m1\_frozen_19d8e4c\pcbr.exe")
    ap.add_argument("--tmp", default=r"C:\Users\notin\pcb-route-data\runs\h_via\tmp")
    a = ap.parse_args()
    if os.path.exists(a.ids):
        with open(a.ids, encoding="utf-8") as f:
            ids = [x.strip() for x in f if x.strip()]
    else:
        ids = a.ids.split(",")
    os.makedirs(a.tmp, exist_ok=True)
    out = []
    for bid in ids:
        try:
            r = census_board(a.pcbr, a.run_root, bid, a.tmp)
        except Exception as e:  # noqa: BLE001
            r = {"id": bid, "error": repr(e)}
        out.append(r)
        print(json.dumps({k: r.get(k) for k in ("id", "vias_S3", "vias_S5", "vias_H", "cause", "cause_vias", "error")}), flush=True)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
