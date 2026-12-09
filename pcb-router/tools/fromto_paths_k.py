"""KiCad python: can an A.fromTo('F','T') term match anything on this board? (judge_hard: fromTo -> false)

  KiCad9 python fromto_paths_k.py <board.kicad_pcb> <terms.json> <out.json>
  (also imported by tools\\judge_hard_k.py: analyse(board, terms))

terms.json = [[F, T], ...] (the wildcard pairs of the rule file). KiCad 9's FROM_TO_CACHE (cacheFromToPaths)
stores a path for a pad endpoint whose name ('REF-NUM' or 'REF') matches F only when the pad's routing
cluster (pads, tracks, arcs, vias of its net) holds exactly one other pad endpoint matching T, and then traces
it. When no F pad qualifies the cache stays empty, A.fromTo('F','T') is false for every item, and KiCad
re-runs the cache build on every evaluation (results\\M3\\NOTES.md). This reports, per term, whether some F
pad qualifies ("possible"). The routing cluster is walked over KiCad's own connectivity graph
(GetConnectedTracks / GetConnectedPads, same net; GetConnectedItems cannot take its type list from python).
Hedge: for a zone net, the whole net's pads are also tried, so a zone that joined the cluster could only add
"possible" answers. An error in the walk keeps the term (possible).
"""
import json
import re
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, r"D:\fuether\pcb-route\harness")
    import kquiet  # noqa: F401  (must precede pcbnew)
import pcbnew  # noqa: E402


def wild_re(pat):
    """KiCad WildCompareString(pattern, name, case-insensitive): '*' any run, '?' one character."""
    out = []
    for ch in pat:
        out.append(".*" if ch == "*" else "." if ch == "?" else re.escape(ch))
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE | re.DOTALL)


def cluster_pads(conn, pad, net):
    """The pads (uuid strings) of pad's routing cluster: KiCad's SearchClusters(CSM_CONNECTIVITY_CHECK,
    {PAD, ARC, VIA, TRACE}, net) as a walk over the connectivity graph. KiCad 9's python cannot pass the
    std::vector<KICAD_T> of GetConnectedItems, so the walk uses GetConnectedTracks (tracks, arcs, vias) and
    GetConnectedPads, the direct CN neighbours of an item, and keeps items of the pad's net only, as the
    cluster search does. Zones are never stepped through."""
    seen = {pad.m_Uuid.AsString()}
    out = set()
    stack = [pad]
    while stack:
        it = stack.pop()
        if it.Type() == pcbnew.PCB_PAD_T:
            out.add(it.m_Uuid.AsString())
        for nb in list(conn.GetConnectedTracks(it)) + list(conn.GetConnectedPads(it)):
            if nb.GetNetCode() != net:
                continue
            k = nb.m_Uuid.AsString()
            if k not in seen:
                seen.add(k)
                stack.append(nb)
    return out


def analyse(b, terms):
    """Per term: possible = some F pad (net > 0) has exactly one T endpoint among the other pads of its routing
    cluster (KiCad's rule). Hedge for zone nets, in case a zone joins a from-to cluster after all: a zone net
    whose pads hold exactly one T endpoint besides the F pad also counts as possible ("net" mode)."""
    t0 = time.time()
    try:
        b.BuildConnectivity()
    except Exception:  # noqa: BLE001
        pass
    conn = b.GetConnectivity()
    zone_nets = set()
    for z in b.Zones():
        if z.IsOnCopperLayer() and not z.GetIsRuleArea() and z.GetNetCode() > 0:
            zone_nets.add(z.GetNetCode())
    pads = []  # (uuid, net, names, pad)
    for fp in b.GetFootprints():
        ref = fp.GetReference()
        for p in fp.Pads():
            pads.append((p.m_Uuid.AsString(), p.GetNetCode(), ("%s-%s" % (ref, p.GetNumber()), ref), p))
    by_uuid = {u: (net, names, p) for u, net, names, p in pads}
    net_pads = {}
    for u, net, names, p in pads:
        net_pads.setdefault(net, set()).add(u)
    memo = {}  # pad uuid -> its routing cluster (shared by every pad of the cluster)
    res = []
    for F, T in terms:
        rf, rt = wild_re(F), wild_re(T)
        fpads = [(u, net, p) for u, net, names, p in pads if any(rf.match(n) for n in names)]
        tcount = {u: sum(1 for n in names if rt.match(n)) for u, net, names, p in pads}
        tnets = set(net for u, net, names, p in pads if tcount[u] > 0 and net > 0)
        cand = [(u, net, p) for u, net, p in fpads if net > 0 and net in tnets]
        row = {"from": F, "to": T, "from_pads": len(fpads), "to_pads": sum(1 for v in tcount.values() if v),
               "from_pads_sharing_a_net_with_to": len(cand), "qualifying": [], "possible": False,
               "clusters_walked": 0}
        err = None
        for u, net, p in cand:
            if u in memo:
                cl = memo[u]
            else:
                try:
                    cl = cluster_pads(conn, p, net)
                except Exception as ex:  # noqa: BLE001
                    err = "cluster walk failed: %r" % (ex,)
                    break
                row["clusters_walked"] += 1
                for x in cl:
                    memo[x] = cl
            modes = [("routing", cl)]
            if net in zone_nets:
                modes.append(("net", net_pads[net]))
            for mode, group in modes:
                if sum(tcount.get(x, 0) for x in group if x != u) == 1:
                    row["possible"] = True
                    if len(row["qualifying"]) < 5:
                        row["qualifying"].append({"pad": by_uuid[u][1][0], "net": p.GetNetname(), "mode": mode,
                                                  "pads": len(group)})
        if err:
            row["error"] = err
            row["possible"] = True  # unknown = keep the rule
        res.append(row)
    return {"terms": res, "s": round(time.time() - t0, 2)}


def main():
    src, terms_p, out = sys.argv[1], sys.argv[2], sys.argv[3]
    b = pcbnew.LoadBoard(src)
    terms = json.load(open(terms_p, encoding="utf-8"))
    r = analyse(b, terms)
    json.dump(r, open(out, "w", encoding="utf-8"), indent=1)
    print("ok", len(r["terms"]), "terms;", sum(1 for t in r["terms"] if not t["possible"]), "impossible;", r["s"], "s")


if __name__ == "__main__":
    main()
