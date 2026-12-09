"""Single-layer bus pre-pass for S3 (agent H). Owner: H.

A bus = >= MIN_BUS two-pin nets that join the same footprint pair and whose two pads share a copper layer
(the shape of a connector-to-connector or connector-to-IC bus). On the boards where we lose to the human on vias,
the human routes such buses on one layer without vias in a planar order, and the human's bus copper fits into our
own copper of the other nets (results\\VIA_CENSUS.md, transplant test).

s3_bus(wd, board_file, pcbr, threads, limit, env) runs S3 in two steps, with C's `pcbr detail` and its
PCBR_ONLY net filter, no new routing code:
  A. the bus nets alone (every other net absent, its pads static obstacles), vias forbidden (vcap 0 in a copy
     of the board): S3's negotiation then finds a planar order among the bus nets themselves;
  B. every other net, plus the bus nets A left open, with A's complete bus copper fixed (`--pre`); the pipeline's
     zero-via-board rule (vcap -1 on the nets left open, one re-run) applies to B as in pipeline.py.
Writes <wd>\\detail.routes (A's copper + B's), bus.json (buses, A's result), and returns the board file S5 should
use (board.pcbr, or board_v.pcbr after the zero-via re-run) and a summary dict. Returns (None, info) when the
board has no bus.
"""
import json
import os
import subprocess
import sys
import time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

MIN_BUS = 4
# share of the S3 limit for step A (bus nets only)
A_SHARE = 0.25


def read_board(path):
    nets, pads, fps = {}, {}, {}
    nl = 0
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            if t[0] == "NET" and len(t) >= 6:
                nets[int(t[1])] = {"vcap": int(t[4]), "kind": t[5], "pads": []}
            elif t[0] == "LAYER":
                nl += 1
            elif t[0] == "FP" and len(t) >= 3:
                fps[int(t[1])] = t[2]
            elif t[0] == "PAD" and len(t) >= 9:
                pid, fid, net = int(t[1]), int(t[2]), int(t[4])
                ls = t[8]
                pads[pid] = {"fid": fid, "net": net, "attr": t[7],
                             "layers": None if ls == "*" else {int(x) for x in ls.split(",") if x and x != "-"}}
                if net and net in nets:
                    nets[net]["pads"].append(pid)
    for p in pads.values():
        if p["layers"] is None:
            p["layers"] = set(range(nl))
    return nets, pads, fps, nl


def find_buses(nets, pads, min_bus=MIN_BUS):
    """{(fid_a, fid_b): [net, ...]} for footprint pairs joined by >= min_bus two-pin signal nets whose pads
    share a copper layer."""
    g = defaultdict(list)
    for n, x in nets.items():
        if n == 0 or x["kind"] != "S" or len(x["pads"]) != 2:
            continue
        pa, pb = pads[x["pads"][0]], pads[x["pads"][1]]
        if pa["fid"] == pb["fid"] or not (pa["layers"] & pb["layers"]):
            continue
        g[tuple(sorted((pa["fid"], pb["fid"])))].append(n)
    return {k: sorted(v) for k, v in g.items() if len(v) >= min_bus}


def find_bound(nets, pads):
    """Layer-bound nets: signal nets with >= 2 pads, every pad on one and the same single copper layer (SMD
    on one side). Their only via-free route is on that layer; nets with THT pads can change layer for free."""
    out = []
    for n, x in nets.items():
        if n == 0 or x["kind"] != "S" or len(x["pads"]) < 2:
            continue
        ls = [pads[p]["layers"] for p in x["pads"]]
        if all(len(s) == 1 for s in ls) and len(set.union(*ls)) == 1:
            out.append(n)
    return sorted(out)


def select_nets(nets, pads, mode, min_bus=MIN_BUS):
    buses = find_buses(nets, pads, min_bus)
    sel = set()
    if mode in ("bus", "both"):
        sel |= {n for v in buses.values() for n in v}
    if mode in ("bound", "both"):
        sel |= set(find_bound(nets, pads))
    return buses, sorted(sel)


def rewrite_nets(src, dst, vcap0=(), vcap_open=()):
    """Copy board.pcbr with vcap 0 on `vcap0` and vcap -1 on `vcap_open` (where it was 0)."""
    z, o = set(vcap0), set(vcap_open)
    with open(src, "rb") as f:
        lines = f.read().decode("ascii").split("\n")
    n = 0
    for i, line in enumerate(lines):
        if line.startswith("NET "):
            t = line.split()
            if len(t) >= 6:
                nid = int(t[1])
                if nid in z and t[4] != "0":
                    t[4] = "0"
                    lines[i] = " ".join(t)
                    n += 1
                elif nid in o and t[4] == "0":
                    t[4] = "-1"
                    lines[i] = " ".join(t)
                    n += 1
    with open(dst, "wb") as f:
        f.write("\n".join(lines).encode("ascii"))
    return n


def write_only(path, nets, which):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        for n in sorted(which):
            pl = nets[n]["pads"]
            if len(pl) >= 2:
                f.write("ONLY %d %s\n" % (n, " ".join(str(p) for p in pl)))


def read_routes(path):
    head, T, V, open_, stats = [], [], [], [], {}
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            t = line.split()
            if not t:
                continue
            if t[0] in ("PCBR-ROUTES", "SOURCE", "STAGE"):
                head.append(line)
            elif t[0] == "T":
                T.append(line)
            elif t[0] == "V":
                V.append(line)
            elif t[0] == "OPEN":
                open_.append(int(t[1]))
            elif t[0] == "STAT" and len(t) >= 3:
                stats[t[1]] = t[2]
    return head, T, V, open_, stats


def _run(cmd, env, timeout):
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout)
        rc, err = p.returncode, p.stderr
    except subprocess.TimeoutExpired:
        rc, err = -9, "timeout"
    return rc, err, time.time() - t0


def s3_bus(wd, board_file, pcbr, threads, limit, env, min_bus=MIN_BUS, a_share=A_SHARE, out_name="detail.routes", mode="bus"):
    p = lambda n: os.path.join(wd, n)  # noqa: E731
    nets, pads, fps, nl = read_board(board_file)
    buses, bus_nets = select_nets(nets, pads, mode, min_bus)
    info = {"mode": mode, "buses": {"%s-%s" % (fps.get(k[0], k[0]), fps.get(k[1], k[1])): len(v) for k, v in buses.items()}}
    if not bus_nets:
        return None, info
    # A: bus nets alone, no vias
    bb = p("board_bus.pcbr")
    rewrite_nets(board_file, bb, vcap0=bus_nets)
    write_only(p("only_bus.txt"), nets, bus_nets)
    ea = dict(env, PCBR_ONLY=p("only_bus.txt"))
    tla = max(3.0, limit * a_share)
    rc, err, dta = _run([pcbr, "detail", bb, p("bus_a.routes"), "--threads", str(threads), "--time-limit", "%.1f" % tla], ea, tla * 2 + 120)
    info.update({"a_rc": rc, "a_s": round(dta, 2), "bus_nets": len(bus_nets)})
    if rc not in (0, 1) or not os.path.exists(p("bus_a.routes")):
        info["a_err"] = err[-400:]
        return None, info
    head, T, V, open_a, st_a = read_routes(p("bus_a.routes"))
    done = [n for n in bus_nets if n not in set(open_a)]
    info.update({"a_complete": len(done), "a_open": len(open_a), "a_work": float(st_a.get("seconds_work", 0) or 0)})
    if not done:
        return None, info
    ds = set(done)
    with open(p("bus_pre.routes"), "w", encoding="ascii", newline="\n") as f:
        for h in head:
            f.write(("STAGE bus" if h.startswith("STAGE") else h) + "\n")
        for x in T:
            if int(x.split()[1]) in ds:
                f.write(x + "\n")
        for x in V:
            if int(x.split()[1]) in ds:
                f.write(x + "\n")
        f.write("END\n")
    # B: the rest, with the complete bus copper fixed
    rest = [n for n, x in nets.items() if n and len(x["pads"]) >= 2 and n not in ds]
    write_only(p("only_rest.txt"), nets, rest)
    eb = dict(env, PCBR_ONLY=p("only_rest.txt"))
    out = p(out_name)
    cmd = lambda bf: [pcbr, "detail", bf, out, "--pre", p("bus_pre.routes"), "--threads", str(threads), "--time-limit", "%.1f" % limit]  # noqa: E731
    rc, err, dtb = _run(cmd(board_file), eb, limit * 1.4 + 120)
    info.update({"b_rc": rc, "b_s": round(dtb, 2)})
    if rc not in (0, 1) or not os.path.exists(out):
        info["b_err"] = err[-400:]
        return None, info
    bf_out = board_file
    open_b = read_routes(out)[3]
    if open_b:
        # zero-via board rule of pipeline.py: vias allowed on the nets left open, one re-run of B
        bv = p("board_v.pcbr")
        nv = rewrite_nets(board_file, bv, vcap_open=open_b)
        if nv:
            os.replace(out, p("bus_b_strict.routes"))
            rc, err, dt2 = _run(cmd(bv), eb, limit * 1.4 + 120)
            info.update({"b_vcap_opened": nv, "b_s2": round(dt2, 2)})
            if rc in (0, 1) and os.path.exists(out):
                bf_out = bv
            else:
                os.replace(p("bus_b_strict.routes"), out)
    _, T2, V2, open_f, st_b = read_routes(out)
    info.update({"b_open": len(open_f), "vias": len(V2), "b_work": float(st_b.get("seconds_work", 0) or 0)})
    with open(p("bus.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    return bf_out, info


if __name__ == "__main__":
    # venv python planar_bus.py <board.pcbr>: list the buses
    nets, pads, fps, nl = read_board(sys.argv[1])
    for k, v in find_buses(nets, pads).items():
        print(fps.get(k[0]), fps.get(k[1]), len(v), v)
