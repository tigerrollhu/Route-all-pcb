"""T-M6-1 diagnostic proxy (c) (M6; coordinator 11-15). Label: "diagnostic proxy; not a routing result".

S3's seg_eval (C's detail.rs) tries the neck only when the default profile is statically illegal; a conflict with
fixed routed copper (the escapes, loaded with --pre) ends the move. This arm writes the escapes into a copy of
board_s3.pcbr as static copper (one `CU G -1` per track and per flashed via layer, one `HOLE` per via), so the default
profile next to them is statically illegal and the neck is tried there. S3 then runs on the members at the same level
with the same build and settings as the control arm (m6_snap_arm.py --control), with an empty --pre.

  venv python m6_static_esc_arm.py <gf_dir> <escape.routes> <out_dir> --pcbr <pcbr.exe> [--threads 2] [--s3-time 240]
          [--level 1] [--nets 205,206,209,212] [--control-dir <arm_control dir>] [--control-access <access_4.txt>]

`--near-pins MM` (11-15, the hybrid arm): only the escape copper within MM of a stand-in pin centre is written as
static copper; the rest stays routed in --pre (empty.routes then holds it). Run with PCBR_NECK_FIXED=1, it differs
from the switch-on run only near the pins, where build_access chooses its stubs by static legality.
Writes board_s3_static.pcbr, empty.routes (that copy's hash), s3_static.routes / .log, access_static.txt (`pcbr tune
access` on the copy at the --nets pins), static_arm.json. `--stages check` alone adds the check to an existing out_dir:
`pcbr check` on board_s3.pcbr (escapes as routed copper, as in the control) of the escapes alone, of the escapes plus
the proxy's S3 copper, and of the control's output; the proxy's copper is legal against the escapes iff it adds no
violation.
Neck check (ARCH A20): for every track S3 wrote, the applicable TRACKRULE row is found as board.rs track_rule does
(rows of the net's class on the layer, the highest region the track matches; E = enclosed in one polygon, I =
touches one). A track narrower than its class's region-0 row is a neck; it is valid only if that applicable row is a
region row (rid > 0) whose pid_neck is the track's profile, its width is inside the row's window and at least the
floor min(class width, max(RULE min_track_width, 76200)). Anything else is listed and makes the proxy invalid. The
control's S3 tracks (its output minus the escapes it passed through) get the same check.
"""
import argparse
import json
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
import groups_first  # noqa: E402
import pcbr_io  # noqa: E402

BGA_FLOOR = 76200  # A20: neck floor inside the BGA fan-out region (nm)


def _inside(pt, ring):
    x, y = pt
    c = False
    n = len(ring)
    for i in range(n):
        (x1, y1), (x2, y2) = ring[i], ring[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c


def _seg_seg(a, b, c, d):
    """Distance between segments a-b and c-d (0 if they cross)."""
    def cross(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    def pt_seg(p, s0, s1):
        vx, vy = s1[0] - s0[0], s1[1] - s0[1]
        L = vx * vx + vy * vy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - s0[0]) * vx + (p[1] - s0[1]) * vy) / L))
        return math.hypot(p[0] - s0[0] - t * vx, p[1] - s0[1] - t * vy)
    d1, d2, d3, d4 = cross(c, d, a), cross(c, d, b), cross(a, b, c), cross(a, b, d)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) and d1 and d2 and d3 and d4:
        return 0.0
    return min(pt_seg(a, c, d), pt_seg(b, c, d), pt_seg(c, a, b), pt_seg(d, a, b))


def _poly_dist(a, b, poly):
    return min(_seg_seg(a, b, ring[i], ring[(i + 1) % len(ring)]) for ring in poly for i in range(len(ring)))


def region_matches(board, rid, a, b, r):
    reg = board["regions"][rid]
    if not reg["polys"]:
        return True  # region 0: the whole board
    for poly in reg["polys"]:
        outer, holes = poly[0], poly[1:]
        if reg["mode"] == "E":
            if _inside(a, outer) and _inside(b, outer) and not any(_inside(a, h) or _inside(b, h) for h in holes) \
                    and _poly_dist(a, b, poly) >= r:
                return True
        else:
            if _inside(a, outer) or _inside(b, outer) or _poly_dist(a, b, poly) <= r:
                return True
    return False


def applicable_row(board, cls, layer, a, b, r):
    best = None
    for tr in board["trackrules"]:
        if tr["cls"] != cls or layer not in tr["layers"]:
            continue
        if best is not None and best["rid"] >= tr["rid"]:
            continue
        if region_matches(board, tr["rid"], a, b, r):
            best = tr
    return best


def default_row(board, cls, layer):
    for tr in board["trackrules"]:
        if tr["cls"] == cls and tr["rid"] == 0 and layer in tr["layers"] and tr["pid_opt"] >= 0:
            return tr
    return None


def neck_check(board, tracks):
    floor0 = board["rules"].get("min_track_width", 0)
    necks, bad, by_net = 0, [], {}
    for t in tracks:
        cls = board["nets"][t["net"]]["cls"]
        d = default_row(board, cls, t["layer"])
        if d is None or t["width"] >= d["w_min"]:
            continue
        necks += 1
        r = (t["width"] + 1) // 2
        row = applicable_row(board, cls, t["layer"], t["a"], t["b"], r)
        floor = min(d["w_min"], max(floor0, BGA_FLOOR))
        ok = (row is not None and row["rid"] > 0 and row["pid_neck"] == t["pid"] and row["w_min"] <= t["width"] <= row["w_max"]
              and t["width"] >= floor)
        nm = board["nets"][t["net"]]["name"]
        e = by_net.setdefault(nm, {"necks": 0, "mm": 0.0, "regions": set()})
        e["necks"] += 1
        e["mm"] += math.hypot(t["b"][0] - t["a"][0], t["b"][1] - t["a"][1]) * 1e-6
        if row is not None:
            e["regions"].add(board["regions"][row["rid"]]["name"])
        if not ok:
            bad.append({"net": nm, "layer": t["layer"], "pid": t["pid"], "width": t["width"], "a": t["a"], "b": t["b"],
                        "row": None if row is None else {k: row[k] for k in ("cls", "rid", "w_min", "pid_opt", "pid_neck")}})
    return {"neck_tracks": necks, "invalid": bad, "valid": not bad,
            "by_net": {k: {"necks": v["necks"], "mm": round(v["mm"], 3), "regions": sorted(v["regions"])} for k, v in sorted(by_net.items())}}


def static_lines(board, esc, nholes):
    cu, holes = [], []
    for t in esc["tracks"]:
        cls = board["nets"][t["net"]]["cls"]
        d = default_row(board, cls, t["layer"])
        pclr = board["profiles"][t["pid"]]["clr"] if 0 <= t["pid"] < len(board["profiles"]) else 0
        clr = max(pclr, d["clr"] if d else 0)
        hclr = d["hclr"] if d else board["rules"].get("hole_clearance", 0)
        cu.append("CU G -1 %d %d %d %d K %d %d %d %d %d" % (t["layer"], t["net"], clr, hclr, t["a"][0], t["a"][1], t["b"][0], t["b"][1],
                                                         (t["width"] + 1) // 2))
    for v in esc["vias"]:
        cls = board["nets"][v["net"]]["cls"]
        vr = [r for r in board["viarules"] if r["cls"] == cls and r["sid"] == v["sid"] and r["rid"] == 0]
        clr = vr[0]["clr"] if vr else board["rules"].get("min_clearance", 0)
        hclr = vr[0]["hclr"] if vr else board["rules"].get("hole_clearance", 0)
        h2h = vr[0]["h2h"] if vr else board["rules"].get("hole_to_hole", 0)
        sp = board["spans"][v["sid"]]
        lays = v.get("flashed")
        if lays is None:
            lays = list(range(sp["top"], sp["bot"] + 1))
        for l in lays:
            cu.append("CU G -1 %d %d %d %d C %d %d %d" % (l, v["net"], clr, hclr, v["x"], v["y"], (v["dia"] + 1) // 2))
        holes.append("HOLE %d -1 %d 1 %d %d %d %d C %d %d %d" % (nholes + len(holes), v["net"], sp["top"], sp["bot"], hclr, h2h,
                                                              v["x"], v["y"], (v["drill"] + 1) // 2))
    return cu, holes


def _pt_seg(p, s0, s1):
    vx, vy = s1[0] - s0[0], s1[1] - s0[1]
    L = vx * vx + vy * vy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - s0[0]) * vx + (p[1] - s0[1]) * vy) / L))
    return math.hypot(p[0] - s0[0] - t * vx, p[1] - s0[1] - t * vy)


def split_near(esc, pins, r_nm):
    """(escape copper within r_nm of a pin centre: the static part, the rest: stays routed in --pre)."""
    near = {"tracks": [], "vias": []}
    far = {"tracks": [], "vias": [], "open": [], "stats": {}, "stage": "-"}
    for t in esc["tracks"]:
        hit = any(_pt_seg(p, t["a"], t["b"]) <= r_nm + t["width"] / 2 for p in pins)
        (near if hit else far)["tracks"].append(t)
    for v in esc["vias"]:
        hit = any(math.hypot(p[0] - v["x"], p[1] - v["y"]) <= r_nm + v["dia"] / 2 for p in pins)
        (near if hit else far)["vias"].append(v)
    return near, far


def own_tracks(r, esc):
    ek = {(t["net"], t["layer"], tuple(t["a"]), tuple(t["b"])) for t in esc["tracks"]}
    return [t for t in r["tracks"] if (t["net"], t["layer"], tuple(t["a"]), tuple(t["b"])) not in ek]


def access_counts(path, nets):
    """Per pin of an access report: first moves, and by S3's verdict (P default taken, N neck taken, Pfix default
    blocked by fixed copper, Nfix, x none)."""
    out = {}
    for ln in open(path, encoding="ascii", errors="replace"):
        t = ln.split()
        if not t or t[0] != "ACC" or (nets and int(t[2]) not in nets):
            continue
        key = "%s pid %s %s" % (t[2], t[4], t[5])
        e = out.setdefault(key, {"access_nodes": 0, "moves": 0, "P": 0, "N": 0, "Pfix": 0, "Nfix": 0, "x": 0, "nodes_with_neck_move": 0})
        e["access_nodes"] += 1
        mv = re.findall(r"k\d=([^|\s]+)\|", ln)
        e["moves"] += len(mv)
        for x in mv:
            k = "Pfix" if x.startswith("Pfix") else "Nfix" if x.startswith("Nfix") else x
            e[k] = e.get(k, 0) + 1
        if "N" in mv:
            e["nodes_with_neck_move"] += 1
    tot = {k: sum(e[k] for e in out.values()) for k in ("access_nodes", "moves", "P", "N", "Pfix", "Nfix", "x", "nodes_with_neck_move")}
    return {"pins": out, "total": tot}


def check_by_rel(pcbr, board, routes, report, env):
    groups_first.run([pcbr, "check", board, routes, "--report", report], report + ".log", env=env, timeout=1800)
    by = {}
    if os.path.exists(report):
        for ln in open(report, encoding="utf-8", errors="replace"):
            if ln.startswith("VIOL "):
                r = ln.split()[1]
                by[r] = by.get(r, 0) + 1
    return by


def check_stage(a, gd, od, esc, env):
    """`pcbr check` on board_s3.pcbr (the escapes as routed copper, as S3 sees them in the control): the escapes alone,
    the escapes plus the proxy's S3 copper, and the control's S3 output (which carries the escapes). The proxy's copper
    is legal against the escapes iff the second adds no violation to the first."""
    sb = os.path.join(gd, "board_s3.pcbr")
    h = pcbr_io.fnv1a64_file(sb)
    e = os.path.join(od, "chk_escapes.routes")
    pcbr_io.write_routes(e, {"stage": "-", "tracks": esc["tracks"], "vias": esc["vias"], "open": [], "stats": {}}, h)
    s3 = pcbr_io.read_routes(os.path.join(od, "s3_static.routes"))
    m = os.path.join(od, "chk_merged.routes")
    vk = {(v["net"], v["x"], v["y"], v["sid"]) for v in esc["vias"]}
    s3v = [v for v in s3["vias"] if (v["net"], v["x"], v["y"], v["sid"]) not in vk]  # S3 passes --pre copper through
    pcbr_io.write_routes(m, {"stage": "-", "tracks": esc["tracks"] + own_tracks(s3, esc), "vias": esc["vias"] + s3v, "open": [], "stats": {}}, h)
    out = {"escapes": check_by_rel(a.pcbr, sb, e, os.path.join(od, "chk_escapes.txt"), env),
           "escapes_plus_proxy": check_by_rel(a.pcbr, sb, m, os.path.join(od, "chk_merged.txt"), env)}
    if a.control_dir:
        c = os.path.join(od, "chk_control.routes")
        cr = pcbr_io.read_routes(os.path.join(a.control_dir, "s3_snap.routes"))
        pcbr_io.write_routes(c, {"stage": "-", "tracks": cr["tracks"], "vias": cr["vias"], "open": [], "stats": {}}, h)
        out["control"] = check_by_rel(a.pcbr, sb, c, os.path.join(od, "chk_control.txt"), env)
    out["added_by_proxy"] = {r: out["escapes_plus_proxy"].get(r, 0) - out["escapes"].get(r, 0)
                             for r in sorted(set(out["escapes_plus_proxy"]) | set(out["escapes"]))
                             if out["escapes_plus_proxy"].get(r, 0) != out["escapes"].get(r, 0)}
    return out


def main():
    if os.name == "nt":  # PC-sharing rule 11-15: light job, BelowNormal (children inherit)
        import ctypes
        k = ctypes.windll.kernel32
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)
    ap = argparse.ArgumentParser()
    ap.add_argument("gf_dir")
    ap.add_argument("escapes")
    ap.add_argument("out_dir")
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--threads", default="2")
    ap.add_argument("--s3-time", default="240")
    ap.add_argument("--level", type=int, default=1)
    ap.add_argument("--nets", default="205,206,209,212")
    ap.add_argument("--control-dir", default=None)
    ap.add_argument("--control-access", default=None)
    ap.add_argument("--stages", default="s3,check", help="s3 (build the copy, S3, access, neck check), check (pcbr check)")
    ap.add_argument("--near-pins", type=float, default=0.0,
                    help="mm: only escape copper within this distance of a stand-in pin centre is static, the rest stays "
                         "routed in --pre (0: all static, the original proxy)")
    a = ap.parse_args()
    gd, od = os.path.abspath(a.gf_dir), os.path.abspath(a.out_dir)
    os.makedirs(od, exist_ok=True)
    st = a.stages.split(",")
    if "s3" not in st:
        esc = pcbr_io.read_routes(a.escapes)
        env = {k: v for k, v in os.environ.items() if k not in ("PCBR_HUMAN_REF", "PCBR_TUNE_RESERVE", "PCBR_TUNE_PAIRS", "PCBR_TUNE_ROOM", "PCBR_ONLY")}
        env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
        p = os.path.join(od, "static_arm.json")
        res_j = json.load(open(p, encoding="utf-8"))
        res_j["check"] = check_stage(a, gd, od, esc, env)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(res_j, f, indent=1)
        print(json.dumps(res_j["check"]))
        return 0
    gf = json.load(open(os.path.join(gd, "groups_first.json"), encoding="utf-8"))
    src = os.path.join(gd, "board_s3.pcbr")
    bs3 = pcbr_io.read_board(src)
    bfull = pcbr_io.read_board(os.path.join(gf["board_dir"], "board.pcbr"))
    esc = pcbr_io.read_routes(a.escapes)
    lines = open(src, encoding="ascii").read().split("\n")
    nholes = sum(1 for ln in lines if ln.startswith("HOLE "))
    rest = {"tracks": [], "vias": [], "open": [], "stats": {}, "stage": "-"}
    if a.near_pins > 0:  # only the escape copper near the stand-in pins is static; the rest stays routed in --pre
        npads = len(bfull["pads"])
        pins = [(p["x"], p["y"]) for i, p in enumerate(bs3["pads"]) if i >= npads]
        stat, rest = split_near(esc, pins, a.near_pins * 1e6)
    else:
        stat = esc
    cu, holes = static_lines(bs3, stat, nholes)
    last_cu = max(i for i, ln in enumerate(lines) if ln.startswith("CU "))
    out = lines[:last_cu + 1] + cu + lines[last_cu + 1:]
    hl = [i for i, ln in enumerate(out) if ln.startswith("HOLE ")]
    at = (hl[-1] + 1) if hl else next(i for i, ln in enumerate(out) if ln.startswith(("OUTLINE ", "EDGE ", "KEEPOUT ", "ZONE ", "END")))
    out = out[:at] + holes + out[at:]
    sb = os.path.join(od, "board_s3_static.pcbr")
    with open(sb, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(out))
    h = pcbr_io.fnv1a64_file(sb)
    empty = os.path.join(od, "empty.routes")  # --pre: nothing, or (--near-pins) the escape copper left routed
    pcbr_io.write_routes(empty, rest, h)
    only = os.path.join(gd, "only_%d.txt" % a.level)
    s3o = os.path.join(od, "s3_static.routes")
    env = {k: v for k, v in os.environ.items() if k not in ("PCBR_HUMAN_REF", "PCBR_TUNE_RESERVE", "PCBR_TUNE_PAIRS", "PCBR_TUNE_ROOM")}
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", PCBR_ONLY=only)
    rc, res, dt = groups_first.run([a.pcbr, "detail", sb, s3o, "--threads", a.threads, "--time-limit", a.s3_time, "--pre", empty],
                                   os.path.join(od, "s3_static.log"), env=env, timeout=int(float(a.s3_time) * 10 + 300))
    r = pcbr_io.read_routes(s3o)
    opens = sorted((bfull["nets"][n]["name"], why) for n, why in r["open"])
    warn = "made for another board" in open(os.path.join(od, "s3_static.log"), encoding="utf-8", errors="replace").read()
    nets = [int(x) for x in a.nets.split(",") if x]
    names = [bfull["nets"][n]["name"] for n in nets]
    env2 = {k: v for k, v in env.items() if k != "PCBR_ONLY"}
    acc = os.path.join(od, "access_static.txt")
    groups_first.run([a.pcbr, "tune", "access", sb, empty, os.path.join(gd, "tune_groups.txt"), only, "--nets", a.nets, "--report", acc],
                     os.path.join(od, "access_static.log"), env=env2, timeout=900)
    res_j = {"label": "diagnostic proxy; not a routing result", "gf_dir": gd, "escapes": os.path.abspath(a.escapes), "pcbr": a.pcbr,
             "threads": a.threads, "s3_time": a.s3_time, "level": a.level, "static_cu_records": len(cu), "static_holes": len(holes),
             "escape_tracks": len(esc["tracks"]), "escape_vias": len(esc["vias"]), "opens": opens, "open_count": len(opens),
             "watched": {n: [w for m, w in opens if m == n] for n in names},
             "near_pins_mm": a.near_pins, "static_tracks": len(stat["tracks"]), "static_vias": len(stat["vias"]),
             "routed_pre_tracks": len(rest["tracks"]), "routed_pre_vias": len(rest["vias"]),
             "env_neck_fixed": os.environ.get("PCBR_NECK_FIXED", ""),
             "result": res, "s": dt, "source_warning": warn, "neck_check": neck_check(bs3, own_tracks(r, esc)),
             "access_static": access_counts(acc, set(nets))["total"]}
    if a.control_dir:
        cj = json.load(open(os.path.join(a.control_dir, "snap_arm.json"), encoding="utf-8"))
        cr = pcbr_io.read_routes(os.path.join(a.control_dir, "s3_snap.routes"))
        ek = {(t["net"], t["layer"], tuple(t["a"]), tuple(t["b"])) for t in esc["tracks"]}
        own = [t for t in cr["tracks"] if (t["net"], t["layer"], tuple(t["a"]), tuple(t["b"])) not in ek]
        res_j["control"] = {"opens": cj["opens"], "open_count": cj["open_count"], "result": cj.get("result"),
                            "neck_check": neck_check(bs3, own)}
        cs, ps = {n for n, _ in cj["opens"]}, {n for n, _ in opens}
        res_j["cleared_vs_control"] = sorted(cs - ps)
        res_j["new_opens_vs_control"] = sorted(ps - cs)
    if a.control_access:
        res_j["access_control"] = access_counts(a.control_access, set(nets))["total"]
    if "check" in st:
        res_j["check"] = check_stage(a, gd, od, esc, env2)
    with open(os.path.join(od, "static_arm.json"), "w", encoding="utf-8") as f:
        json.dump(res_j, f, indent=1)
    print(json.dumps({k: res_j.get(k) for k in ("open_count", "opens", "watched", "cleared_vs_control", "new_opens_vs_control", "access_static",
                                                  "access_control", "source_warning", "result")}))
    print(json.dumps({"neck_check": {k: res_j["neck_check"][k] for k in ("neck_tracks", "valid")},
                      "invalid": res_j["neck_check"]["invalid"][:10],
                      "control_neck_check": {k: res_j.get("control", {}).get("neck_check", {}).get(k) for k in ("neck_tracks", "valid")}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
