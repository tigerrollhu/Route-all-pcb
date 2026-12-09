"""MERGED.md P6, open half: the multi-net move with existing tools, on stored routes (agent H). Owner: H.

Scripts only, no router change, and nothing from the human: the board copy has vcap -1 on every net and no
RULE human_vias / human_wl, and the move reads only the board, our routes and C's tools.

Per board, for each net with an OPEN record in our routes (one pass; up to PASSES passes while a pass keeps a move):
  1. route the net alone on the empty board (`pcbr detail`, PCBR_ONLY = the net, no --pre);
  2. blockers = our nets whose copper conflicts with that path (`pcbr check` of our copper without the net plus the
     path); at most RMAX of them, the ones with the most conflicts first;
  3. rip the net and the blockers; re-route them with `pcbr detail --pre <the rest> ` and PCBR_ONLY, vias allowed,
     TL_NB work-seconds;
  4. keep the result only if the board's open count drops and `pcbr check` is clean.
Then S5 (`pcbr opt`, TL_S5 work-seconds) on the final copper. Complete = S5 reports no open net and the check of
its output is clean.

  venv python p6_open.py <wd> <board.pcbr> <routes_in> --pcbr EXE [--threads 4]
writes <wd>\\board_free.pcbr, <wd>\\p6\\*, <wd>\\moved.routes, <wd>\\final.routes and <wd>\\p6.json.
"""
import json
import os
import shutil
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import planar_bus  # noqa: E402
from via_lns import _lab, _net, _run, _write, check  # noqa: E402

RMAX = 30          # blockers ripped with the open net (MERGED.md P6)
TL_ALONE = 5.0     # work-seconds for the net alone on the empty board
TL_NB = 20.0       # work-seconds for the re-route of the net and its blockers (MERGED.md P6)
TL_S5 = 60.0       # work-seconds for the closing S5
PASSES = 3


def free_board(src, dst):
    """board.pcbr without anything from the human: vcap -1 on every net, no RULE human_vias / human_wl."""
    out, nv, nr = [], 0, 0
    with open(src, "rb") as f:
        lines = f.read().decode("ascii").split("\n")
    for line in lines:
        t = line.split()
        if t and t[0] == "RULE" and len(t) >= 2 and t[1] in ("human_vias", "human_wl"):
            nr += 1
            continue
        if t and t[0] == "NET" and len(t) >= 6 and t[4] != "-1":
            t[4] = "-1"
            line = " ".join(t)
            nv += 1
        out.append(line)
    with open(dst, "wb") as f:
        f.write("\n".join(out).encode("ascii"))
    return {"vcap_reset": nv, "human_rules_dropped": nr}


def opens_of(path):
    with open(path, encoding="ascii", errors="replace") as f:
        return [ln.rstrip("\n") for ln in f if ln.startswith("OPEN ")]


def result_open(out):
    for ln in out.splitlines():
        if ln.startswith("RESULT"):
            for tok in ln.split():
                if tok.startswith("open="):
                    return int(tok.split("=")[1])
    return None


def move_board(wd, board_src, routes_in, pcbr, threads=4, env=None):
    t0 = time.time()
    env = dict(env or os.environ)
    env.pop("PCBR_HUMAN_REF", None)
    d = os.path.join(wd, "p6")
    os.makedirs(d, exist_ok=True)
    p = lambda n: os.path.join(d, n)  # noqa: E731
    bf = os.path.join(wd, "board_free.pcbr")
    info = {"board": os.path.basename(board_src), "free": free_board(board_src, bf), "nets": [], "kept": [], "work_s": 0.0}
    nets, pads, fps, nl = planar_bus.read_board(bf)
    head, T, V, open0, st0 = planar_bus.read_routes(routes_in)
    open_lines = {int(ln.split()[1]): ln for ln in opens_of(routes_in)}
    v0, _ = check(pcbr, bf, routes_in, p("rep0.txt"))
    # our own open count at the start, in the units of the closing S5: a short S5 on the stored copper (its output is
    # only read, the move starts from the stored copper); its OPEN nets join the routes' own OPEN records
    rc, out, _ = _run([pcbr, "opt", bf, routes_in, p("s5_in.routes"), "--time-limit", "1.0"], env, 120)
    info["open_in_s5"] = result_open(out)
    if os.path.exists(p("s5_in.routes")):
        for ln in opens_of(p("s5_in.routes")):
            open_lines.setdefault(int(ln.split()[1]), ln)
    info.update({"open_in": sorted(open_lines), "viol_in": v0})
    cur_T, cur_V, cur_open = list(T), list(V), dict(open_lines)
    for pas in range(PASSES):
        progress = False
        for N in sorted(cur_open):
            if N not in cur_open or N not in nets or len(nets[N]["pads"]) < 2:
                continue
            rec = {"pass": pas, "net": N}
            info["nets"].append(rec)
            # 1. the net alone on the empty board
            planar_bus.write_only(p("only_n.txt"), nets, [N])
            rc, out, _ = _run([pcbr, "detail", bf, p("alone.routes"), "--threads", str(threads), "--time-limit", "%.1f" % TL_ALONE],
                              dict(env, PCBR_ONLY=p("only_n.txt")), TL_ALONE * 4 + 60)
            if rc not in (0, 1) or not os.path.exists(p("alone.routes")):
                rec["alone"] = "rc=%s" % rc
                continue
            _, aT, aV, a_open, a_st = planar_bus.read_routes(p("alone.routes"))
            info["work_s"] += float(a_st.get("seconds_work", 0) or 0)
            aT = [x for x in aT if _net(x) == N]
            aV = [x for x in aV if _net(x) == N]
            if N in a_open:
                rec["alone"] = "open"
                continue
            # 2. blockers: our nets whose copper the path runs into
            keepT = [x for x in cur_T if _net(x) != N]
            keepV = [x for x in cur_V if _net(x) != N]
            _write(p("probe.routes"), head, keepT + aT, keepV + aV)
            _, pairs = check(pcbr, bf, p("probe.routes"), p("rep_probe.txt"))
            allT, allV = keepT + aT, keepV + aV

            def net_of(lab):
                k, i = _lab(lab)
                if k == "T" and i < len(allT):
                    return _net(allT[i]), i >= len(keepT)
                if k == "V" and i < len(allV):
                    return _net(allV[i]), i >= len(keepV)
                return None, False

            hits = Counter()
            for a, b in pairs:
                (na, ma), (nb, mb) = net_of(a), net_of(b)
                if ma and nb is not None and not mb and nb != N:
                    hits[nb] += 1
                elif mb and na is not None and not ma and na != N:
                    hits[na] += 1
            R = [n for n, _ in hits.most_common() if n in nets and len(nets[n]["pads"]) >= 2][:RMAX]
            rec["blockers"] = len(hits)
            rec["ripped"] = len(R)
            # 3. the net and its blockers again, the rest fixed, vias allowed
            S = set(R) | {N}
            _write(p("pre.routes"), head, [x for x in cur_T if _net(x) not in S], [x for x in cur_V if _net(x) not in S])
            planar_bus.write_only(p("only_s.txt"), nets, S)
            rc, out, _ = _run([pcbr, "detail", bf, p("nb.routes"), "--pre", p("pre.routes"), "--threads", str(threads),
                               "--time-limit", "%.1f" % TL_NB], dict(env, PCBR_ONLY=p("only_s.txt")), TL_NB * 4 + 60)
            if rc not in (0, 1) or not os.path.exists(p("nb.routes")):
                rec["nb"] = "rc=%s" % rc
                continue
            _, nT, nV, n_open, n_st = planar_bus.read_routes(p("nb.routes"))
            info["work_s"] += float(n_st.get("seconds_work", 0) or 0)
            nb_open = {int(ln.split()[1]): ln for ln in opens_of(p("nb.routes"))}
            new_open = {n: ln for n, ln in cur_open.items() if n not in S}
            new_open.update({n: ln for n, ln in nb_open.items() if n in S})
            rec["open_before"], rec["open_after"] = len(cur_open), len(new_open)
            rec["nb_open"] = sorted(n for n in nb_open if n in S)
            if len(new_open) >= len(cur_open):
                continue
            # 4. kept only when the check is clean
            _write(p("cand.routes"), head, nT, nV + list(new_open.values()))
            vc, _ = check(pcbr, bf, p("cand.routes"), p("rep_cand.txt"))
            rec["viol"] = vc
            if vc != 0:
                continue
            cur_T, cur_V, cur_open = nT, nV, new_open
            info["kept"].append(N)
            progress = True
        if not progress or not cur_open:
            break
    moved = os.path.join(wd, "moved.routes")
    _write(moved, head, cur_T, cur_V + list(cur_open.values()))
    info.update({"open_moved": len(cur_open), "vias_moved": len(cur_V)})
    # closing S5 on the final copper (leak-free S5: no targets from the human)
    final = os.path.join(wd, "final.routes")
    rc, out, dt = _run([pcbr, "opt", bf, moved, final, "--time-limit", "%.1f" % TL_S5], env, TL_S5 * 4 + 60)
    if rc not in (0, 1) or not os.path.exists(final):
        shutil.copyfile(moved, final)
        info["s5"] = "rc=%s" % rc
    st = planar_bus.read_routes(final)[4]
    info["work_s"] += float(st.get("seconds_work", 0) or 0)
    of = result_open(out)
    info["open_final"] = of if of is not None else len(opens_of(final))
    info["viol_final"], _ = check(pcbr, bf, final, p("rep_final.txt"))
    info["vias_final"] = len(planar_bus.read_routes(final)[2])
    info["complete"] = info["open_final"] == 0 and info["viol_final"] == 0
    info["seconds"] = round(time.time() - t0, 1)
    info["work_s"] = round(info["work_s"], 3)
    with open(os.path.join(wd, "p6.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    return info


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("wd")
    ap.add_argument("board")
    ap.add_argument("routes_in")
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--threads", type=int, default=4)
    a = ap.parse_args(argv)
    os.makedirs(a.wd, exist_ok=True)
    r = move_board(a.wd, a.board, a.routes_in, a.pcbr, a.threads)
    print(json.dumps({k: r.get(k) for k in ("open_in", "viol_in", "kept", "open_moved", "open_final", "viol_final", "vias_final",
                                            "complete", "seconds", "work_s")}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
