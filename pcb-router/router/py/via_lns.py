"""Via large-neighbourhood search on finished copper (agent H). Owner: H.

The via census (results\\VIA_CENSUS.md) finds that most of our excess vias sit on nets whose via-free route is
blocked by our own other nets: no single-net change (S5) can remove them, but moving a few neighbours can. This
module does that with C's `pcbr detail` as the engine (PCBR_ONLY net filter, `--pre` fixed copper), no new
routing code, and no human data:

for each net N that has vias in the current copper (most vias first), until the budget is spent:
  1. route N alone with vias forbidden (every other net absent; its pads stay static obstacles);
     no complete route -> N needs its vias, next net;
  2. R = our nets whose copper conflicts with that path (`pcbr check` of the path in our copper without N);
     |R| > RMAX -> next net;
  3. re-route N and R together, N with vias forbidden, R as before, everything else fixed (`--pre`);
  4. keep the result when N and R are complete, `pcbr check` finds no more violations than before, and the
     board's via count drops.

lns(wd, board_file, routes_in, routes_out, pcbr, threads, env, budget_s) -> info dict; routes_out always written
(a copy of routes_in when nothing is kept). The caller runs S5 (`pcbr opt`) on routes_out afterwards.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import planar_bus  # noqa: E402

RMAX = 30
TL_ALONE = 2.0
TL_NB = 6.0


def _run(cmd, env, timeout):
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout)
        rc, out = p.returncode, p.stdout
    except subprocess.TimeoutExpired:
        rc, out = -9, ""
    return rc, out, time.time() - t0


def _write(path, head, T, V):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        for h in head:
            f.write(("STAGE lns" if h.startswith("STAGE") else h) + "\n")
        for x in T:
            f.write(x + "\n")
        for x in V:
            f.write(x + "\n")
        f.write("END\n")


def _net(line):
    return int(line.split()[1])


def check(pcbr, board_file, routes, rep):
    """(violation count, [(a, b) labels])."""
    if os.path.exists(rep):
        os.remove(rep)
    rc, out, _ = _run([pcbr, "check", board_file, routes, "--report", rep], None, 600)
    n = None
    for ln in out.splitlines():
        if ln.startswith("RESULT"):
            for tok in ln.split():
                if tok.startswith("violations="):
                    n = int(tok.split("=")[1])
    pairs = []
    if os.path.exists(rep):
        with open(rep, encoding="ascii", errors="replace") as f:
            for line in f:
                t = line.split()
                if t and t[0] == "VIOL" and len(t) >= 5:
                    pairs.append((t[2], t[3]))
    return (n if n is not None else 10 ** 6), pairs


def _lab(lab):
    if lab[:1] in ("T", "V") and lab[1:].isdigit():
        return lab[0], int(lab[1:])
    return None, None


def _region(path_T, T, margin):
    """Nets of `T` with a segment whose box meets the box of `path_T` grown by `margin` (nm)."""
    xs, ys = [], []
    for x in path_T:
        t = x.split()
        xs += [int(t[6]), int(t[8])]
        ys += [int(t[7]), int(t[9])]
    x0, x1, y0, y1 = min(xs) - margin, max(xs) + margin, min(ys) - margin, max(ys) + margin
    out = set()
    for x in T:
        t = x.split()
        ax, ay, bx, by = int(t[6]), int(t[7]), int(t[8]), int(t[9])
        if max(ax, bx) >= x0 and min(ax, bx) <= x1 and max(ay, by) >= y0 and min(ay, by) <= y1:
            out.add(int(t[1]))
    return out


MARGINS = (500_000, 1_500_000, 3_000_000)


def lns(wd, board_file, routes_in, routes_out, pcbr, threads, env, budget_s=60.0, rmax=RMAX, tl_alone=TL_ALONE, tl_nb=TL_NB,
        margins=MARGINS):
    t0 = time.time()
    d = os.path.join(wd, "lns")
    os.makedirs(d, exist_ok=True)
    p = lambda n: os.path.join(d, n)  # noqa: E731
    nets, pads, fps, nl = planar_bus.read_board(board_file)
    head, T, V, open0, st0 = planar_bus.read_routes(routes_in)
    v0, _ = check(pcbr, board_file, routes_in, p("rep0.txt"))
    info = {"vias_in": len(V), "viol_in": v0, "open_in": len(open0), "tried": [], "kept": [], "work_s": 0.0}
    cur_T, cur_V, cur_viol = list(T), list(V), v0
    done = set()
    while time.time() - t0 < budget_s:
        cnt = Counter(_net(x) for x in cur_V)
        cand = [n for n, _ in cnt.most_common() if n not in done and n in nets and len(nets[n]["pads"]) >= 2]
        if not cand:
            break
        N = cand[0]
        done.add(N)
        rec = {"net": N, "vias": cnt[N]}
        info["tried"].append(rec)
        # 1. N alone, vias forbidden
        bz = p("board_z.pcbr")
        planar_bus.rewrite_nets(board_file, bz, vcap0=[N])
        planar_bus.write_only(p("only_n.txt"), nets, [N])
        rc, _, dt = _run([pcbr, "detail", bz, p("alone.routes"), "--threads", str(threads), "--time-limit", "%.1f" % tl_alone],
                         dict(env, PCBR_ONLY=p("only_n.txt")), tl_alone * 3 + 60)
        if rc not in (0, 1) or not os.path.exists(p("alone.routes")):
            rec["alone"] = "rc=%s" % rc
            continue
        _, aT, aV, a_open, a_st = planar_bus.read_routes(p("alone.routes"))
        info["work_s"] += float(a_st.get("seconds_work", 0) or 0)
        aT = [x for x in aT if _net(x) == N]
        aV = [x for x in aV if _net(x) == N]
        if N in a_open or not aT:
            rec["alone"] = "open"
            continue
        # 2. the nets of our copper that the via-free path of N runs into
        keepT = [x for x in cur_T if _net(x) != N]
        keepV = [x for x in cur_V if _net(x) != N]
        _write(p("probe.routes"), head, keepT + aT, keepV + aV)
        _, pairs = check(pcbr, board_file, p("probe.routes"), p("rep_probe.txt"))
        allT, allV = keepT + aT, keepV + aV

        def net_of(lab):
            k, i = _lab(lab)
            if k == "T" and i < len(allT):
                return _net(allT[i]), i >= len(keepT)
            if k == "V" and i < len(allV):
                return _net(allV[i]), i >= len(keepV)
            return None, False

        R = set()
        for a, b in pairs:
            (na, ma), (nb, mb) = net_of(a), net_of(b)
            if ma and nb is not None and not mb and nb != N:
                R.add(nb)
            elif mb and na is not None and not ma and na != N:
                R.add(na)
        rec["blockers"] = len(R)
        if not R:
            # the via-free path fits as it is
            cand_T, cand_V = allT, allV
        else:
            # 3. N and a neighbourhood again, the rest fixed. Neighbourhoods: the blockers R, then R plus every net
            #    with copper in the box of N's via-free path grown by each margin. Per neighbourhood, first with vias
            #    forbidden on all of it (a planar re-arrangement), then on N and the nets that have no via now.
            had = {_net(x) for x in cur_V}
            cand_T, prev, nbs = None, set(), []
            for m in (None,) + tuple(margins):
                S = (R | _region(aT, keepT, m) | {N}) if m is not None else (R | {N})
                S = {n for n in S if n in nets and len(nets[n]["pads"]) >= 2}
                if S == prev or len(S) - 1 > rmax:
                    continue
                prev = S
                nbs.append(len(S) - 1)
                _write(p("pre.routes"), head, [x for x in cur_T if _net(x) not in S], [x for x in cur_V if _net(x) not in S])
                planar_bus.write_only(p("only_nb.txt"), nets, S)
                for tag, z in (("all", S), ("new", {N} | {n for n in S if n not in had})):
                    if tag == "new" and z == S:
                        continue
                    key = "nb%d_%s" % (len(S) - 1, tag)
                    bs = p("board_s.pcbr")
                    planar_bus.rewrite_nets(board_file, bs, vcap0=sorted(z))
                    rc, _, dt = _run([pcbr, "detail", bs, p("nb.routes"), "--pre", p("pre.routes"), "--threads", str(threads),
                                      "--time-limit", "%.1f" % tl_nb], dict(env, PCBR_ONLY=p("only_nb.txt")), tl_nb * 3 + 60)
                    if rc not in (0, 1) or not os.path.exists(p("nb.routes")):
                        rec[key] = "rc=%s" % rc
                        continue
                    _, nT, nV, n_open, n_st = planar_bus.read_routes(p("nb.routes"))
                    info["work_s"] += float(n_st.get("seconds_work", 0) or 0)
                    if set(n_open) & S:
                        rec[key] = "open %d" % len(set(n_open) & S)
                        continue
                    rec[key] = "vias %d" % len(nV)
                    if len(nV) < len(cur_V):
                        cand_T, cand_V = nT, nV
                        break
                if cand_T is not None or time.time() - t0 > budget_s:
                    break
            if cand_T is None:
                continue
        rec["vias_after"] = len(cand_V)
        if len(cand_V) >= len(cur_V):
            continue
        # 4. accept when no worse on violations
        _write(p("cand.routes"), head, cand_T, cand_V)
        vc, _ = check(pcbr, board_file, p("cand.routes"), p("rep_cand.txt"))
        rec["viol"] = vc
        if vc > cur_viol:
            continue
        cur_T, cur_V, cur_viol = cand_T, cand_V, vc
        info["kept"].append(N)
    if not info["kept"]:
        shutil.copyfile(routes_in, routes_out)
    else:
        # the OPEN records of the input stay (nets the input left open are not touched)
        with open(routes_in, encoding="ascii", errors="replace") as f:
            opens = [ln.rstrip("\n") for ln in f if ln.startswith("OPEN ")]
        _write(routes_out, head, cur_T, cur_V + opens)
    info.update({"vias_out": len(cur_V), "viol_out": cur_viol, "seconds": round(time.time() - t0, 1), "work_s": round(info["work_s"], 3)})
    with open(os.path.join(wd, "lns.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    return info


if __name__ == "__main__":
    # venv python via_lns.py <wd> <board.pcbr> <routes_in> <routes_out> --pcbr EXE [--budget S] [--threads N]
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("wd")
    ap.add_argument("board")
    ap.add_argument("routes_in")
    ap.add_argument("routes_out")
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--budget", type=float, default=60.0)
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--rmax", type=int, default=RMAX)
    a = ap.parse_args()
    print(json.dumps(lns(a.wd, a.board, a.routes_in, a.routes_out, a.pcbr, a.threads, dict(os.environ), a.budget, a.rmax), indent=1))
