"""item12_s0_readout.py: raw counts of ITEM12 step 0 (design\\ITEM12_DECISION.md rows 0a / 0b / 0c; coordinator 11-15),
from box/l0/item12_s0.sh's outputs, beside the PE1 rows. Probe, not a reported row; S0 fc51a6a. Raw counts only. Owner G.

  python -I item12_s0_readout.py --probe <item12_s0_bde9bc4 dir> --pe1 <runs\\pair\\m1\\pe1n> --boards <classgap_boards_off\\boards>
      --tax <runs\\pair\\fable12A\\tax.json> --router-py <router\\py> [--smoke <pe1smoke_bde9bc4\\pe1>] > READOUT.txt

Definitions (the PE1 read-outs'):
  clean        status=clean and open=0 (fable12A agg.py `cat`); pairs with status "nothing" are left out.
  array pairs  pairs with at least one array end (A's tax.json `ends`, board geometry only).
  kinds        K1 = every array end at ring 0; else K2 on H38, K3 elsewhere (agg.py `kind`); free = no array end.
  escapes made the PAIR line's esc=<made>/<array ends>/<letters>: 0 pads, n E1, v E2, s E3, - none.
  esc reasons  cfail=esc:<why> (the first end that failed), counted per pair.
  coupled      routed=1, astar=0 and fallbacks=0 (the decision's 0b line).
  per array    a pair's letters follow its terminal order, rebuilt as pair.rs run_standalone does in ball mode (see
               order_refs); a pair whose rebuilt letter count differs from its esc= count is listed as unmapped.
"""
import argparse
import collections
import itertools
import json
import math
import os
import re
import sys

PAIRS10 = {"H42": [(314, 322), (317, 324), (319, 326), (321, 328)],
           "H38": [(65, 66), (100, 114), (12, 133), (99, 115)],
           "H37": [(384, 392), (383, 389)]}
RUNS = [("0a", "H38", "PCBR_PITCH=125000"), ("0a", "H41", "PCBR_PITCH=125000"),
        ("0b", "H42", "PCBR_PAIR_POPS1=599999"), ("0b", "H38", "PCBR_PAIR_POPS1=599999"), ("0b", "H37", "PCBR_PAIR_POPS1=599999"),
        ("0c", "H38", "pre-route file H38_t3stub.routes (LOPEN 1..8 -)")]


def parse_txt(path):
    pairs, other = collections.OrderedDict(), []
    if not os.path.exists(path):
        return pairs, other
    for ln in open(path, encoding="utf-8", errors="replace"):
        t = ln.split()
        if t and t[0] == "PAIR":
            d = {"p": int(t[1]), "n": int(t[2]), "name": t[3]}
            for kv in t[5:]:
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    d[k] = v
            pairs[(d["p"], d["n"])] = d
        elif t:
            other.append(ln.rstrip("\n"))
    return pairs, other


def clean(q):
    return bool(q) and q.get("status") == "clean" and q.get("open") in ("0", None)


def coupled(q):
    return bool(q) and q.get("routed") == "1" and q.get("astar") == "0" and q.get("fallbacks") == "0"


def esc3(q):
    e = (q or {}).get("esc")
    if not e or e.count("/") < 2:
        return 0, 0, ""
    a, b, c = e.split("/", 2)
    # "-" is the empty string only when there is no array end (esc=0/1/- is one end with letter "-")
    return int(a), int(b), ("" if int(b) == 0 else c)


def copper(path):
    """sorted T / V records (the routed copper), and the T layers histogram"""
    recs, lay = [], collections.Counter()
    if not os.path.exists(path):
        return None, lay
    for ln in open(path, encoding="utf-8"):
        t = ln.split()
        if t and t[0] in ("T", "V", "ARC", "VFLASH"):
            recs.append(" ".join(t))
            if t[0] == "T":
                lay[int(t[2])] += 1
    return sorted(recs), lay


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", required=True)
    ap.add_argument("--pe1", required=True)
    ap.add_argument("--boards", required=True)
    ap.add_argument("--tax", required=True)
    ap.add_argument("--router-py", required=True)
    ap.add_argument("--smoke")
    a = ap.parse_args()
    sys.path.insert(0, a.router_py)
    import pcbr_io
    tax = json.load(open(a.tax, encoding="utf-8"))
    ends = {(r["board"], r["p"], r["n"]): r["ends"] for r in tax}
    env = open(os.path.join(a.probe, "ENV.txt"), encoding="utf-8").read().splitlines()
    print("ITEM12 step 0 read-out: probe, not a reported row; S0 fc51a6a. Router bde9bc4, PE1 environment (PCBR_PAIR_ESC=ball, "
          "env -i, thread vars 1, --time-limit 0), classgap_boards_off; PCBR_PAIR_LOG=1 for the pitch line. Raw counts only.")
    print("PE1 rows beside them: %s (B's judged PE1 rows)." % a.pe1)
    print()
    board_cache = {}

    def board(h):
        if h not in board_cache:
            d = [x for x in os.listdir(a.boards) if x.startswith(h + "_")][0]
            b = pcbr_io.read_board(os.path.join(a.boards, d, "board.pcbr"))
            board_cache[h] = (d, b)
        return board_cache[h]

    def order_refs(h, key):
        """array refs of the letters, in the router's order (pair.rs run_standalone, ball mode): P nodes in
        shortest_path_order (first minimum over permutations with perm[0] < perm[-1]), N nodes mated greedily by
        distance, segments = consecutive terminals, one letter per segment end that is an array terminal. Pads are
        taken as nodes one by one (no same_node merge); None when the counts do not fit (unmapped)"""
        _, b = board(h)
        e = ends.get((h,) + key) or []
        arr_refs = {x["ref"] for x in e}
        P = b["pads"]
        pos = lambda i: (P[i]["x"], P[i]["y"])  # noqa: E731

        def groups(net):
            # pad_groups with same_node by distance only (< 0.3 mm; the shape-touch half is left out)
            ps = [i for i, p in enumerate(P) if p["net"] == net]
            root = list(range(len(ps)))

            def find(i):
                while root[i] != i:
                    i = root[i]
                return i
            for i in range(len(ps)):
                for j in range(i + 1, len(ps)):
                    if math.dist(pos(ps[i]), pos(ps[j])) < 300_000:
                        ri, rj = find(i), find(j)
                        root[max(ri, rj)] = min(ri, rj)
            out, at = [], {}
            for i in range(len(ps)):
                r = find(i)
                if r not in at:
                    at[r] = len(out)
                    out.append([])
                out[at[r]].append(ps[i])
            return out
        gP, gN = groups(key[0]), groups(key[1])
        if len(gP) != len(gN):
            # bridge_join: a two-pad P-N footprint whose one pad is merged and the other alone; the lone one joins its
            # own net's nearest other node within 1 mm
            fpp = collections.defaultdict(list)
            for i, p in enumerate(P):
                fpp[p["fp"]].append(i)
            for g, gpart in ((gP, gN), (gN, gP)):
                for lone_g in [x for x in g if len(x) == 1]:
                    lone = lone_g[0]
                    two = fpp[P[lone]["fp"]]
                    if len(two) != 2:
                        continue
                    partner = two[0] if two[1] == lone else two[1]
                    if {P[lone]["net"], P[partner]["net"]} != set(key) or not any(len(x) > 1 and partner in x for x in gpart):
                        continue
                    others = [x for x in g if x is not lone_g]
                    dd = [(min(math.dist(pos(lone), pos(q)) for q in x), k) for k, x in enumerate(others)]
                    if dd and min(dd)[0] <= 1_000_000:
                        others[min(dd)[1]].append(lone)
                        g.remove(lone_g)
        pp, pn = [x[0] for x in gP], [x[0] for x in gN]
        if len(pp) != len(pn) or not 2 <= len(pp) <= 6:
            return None
        best = None
        for perm in itertools.permutations(range(len(pp))):
            if perm[0] < perm[-1]:
                c = sum(math.dist(pos(pp[perm[i]]), pos(pp[perm[i + 1]])) for i in range(len(perm) - 1))
                if best is None or c < best[0]:
                    best = (c, perm)
        mate, used = {}, set()
        for _, i, j in sorted((math.dist(pos(pp[i]), pos(pn[j])), i, j) for i in range(len(pp)) for j in range(len(pn))):
            if i not in mate and j not in used:
                mate[i] = j
                used.add(j)
        ref = lambda i: b["fps"][P[i]["fp"]]["ref"]  # noqa: E731
        terms = []
        for k in best[1]:
            rp, rn = ref(pp[k]), ref(pn[mate[k]])
            terms.append(rp if rp in arr_refs else (rn if rn in arr_refs else None))
        return [t for w in zip(terms, terms[1:]) for t in w if t is not None]

    def summary(h, pairs, label):
        rows = [(k, q) for k, q in pairs.items() if q.get("status") != "nothing"]
        kc = collections.Counter()
        for k, q in rows:
            e = ends.get((h,) + k)
            if e is None:
                kind = "?"
            elif not e:
                kind = "free"
            elif all(x["depth"] == 0 for x in e):
                kind = "K1"
            else:
                kind = "K2" if h == "H38" else "K3"
            kc[(kind, clean(q))] += 1
        kinds = {k: "%d/%d" % (kc[(k, True)], kc[(k, True)] + kc[(k, False)]) for k in ("free", "K1", "K2", "K3", "?") if kc[(k, True)] + kc[(k, False)]}
        arr = [(k, q) for k, q in rows if ends.get((h,) + k)]
        made = sum(esc3(q)[0] for _, q in arr)
        tot = sum(esc3(q)[1] for _, q in arr)
        letters = collections.Counter("".join(esc3(q)[2] for _, q in arr))
        reasons = collections.Counter(q.get("cfail") for _, q in arr if (q.get("cfail") or "").startswith("esc:"))
        print("  %-5s pairs %d, clean %d; array pairs clean %d/%d; by kind %s" % (
            label, len(rows), sum(clean(q) for _, q in rows), sum(clean(q) for _, q in arr), len(arr), kinds))
        print("  %-5s escapes made %d/%d (array ends); letters %s; esc reasons (pairs) %s" % (
            label, made, tot, dict(sorted(letters.items())), dict(reasons.most_common())))
        per = collections.defaultdict(collections.Counter)
        unm = []
        grp = collections.defaultdict(collections.Counter)
        for k, q in arr:
            m, n, lt = esc3(q)
            one = sorted({x["ref"] for x in ends[(h,) + k]})
            refs = one * len(lt) if len(one) == 1 else order_refs(h, k)
            g = "+".join(one)
            grp[g]["pairs"] += 1
            grp[g]["clean"] += clean(q)
            if (q.get("cfail") or "").startswith("esc:"):
                grp[g][q["cfail"]] += 1
            if refs is None or len(refs) != len(lt):
                unm.append(q["name"])
                continue
            for r, c in zip(refs, lt):
                per[r]["ends"] += 1
                per[r]["made"] += c in "nvs"
                per[r]["letter " + c] += 1
        for r in sorted(per):
            c = per[r]
            print("  %-5s   array %-5s escapes made %d/%d; letters %s" % (label, r, c["made"], c["ends"], {k[7:]: v for k, v in sorted(c.items()) if k.startswith("letter ")}))
        for g in sorted(grp):
            c = grp[g]
            print("  %-5s   pairs on %-8s %d, clean %d; esc reasons %s" % (label, g, c["pairs"], c["clean"], {k: v for k, v in c.items() if k.startswith("esc:")}))
        if unm:
            print("  %-5s   unmapped to arrays (more than two pads per net, or letters != array ends): %d %s" % (label, len(unm), " ".join(unm[:8])))

    for st, h, what in RUNS:
        d, _ = board(h)
        base = os.path.join(a.probe, st, "%s_%s" % (h, st))
        pairs, other = parse_txt(base + ".txt")
        pe1, pe1o = parse_txt(os.path.join(a.pe1, "%s_pe1.txt" % h))
        print("== %s %s (%s): %s" % (st, h, d, what))
        for ln in env:
            if (" %s %s start" % (st, h)) in ln or (" %s %s done" % (st, h)) in ln:
                print("  " + ln)
        err = open(base + ".err", encoding="utf-8", errors="replace").read().splitlines() if os.path.exists(base + ".err") else []
        pl = [x for x in err if "lattice pitch" in x]
        print("  stderr pitch line: %s; other stderr lines not 'pair ...': %d" % (pl[0] if pl else "NONE", sum(1 for x in err if not x.startswith("pair"))))
        lp = os.path.join(a.probe, st, "load_%s.txt" % h)
        L, rss = [], []
        for ln in (open(lp) if os.path.exists(lp) else []):
            f = ln.split()
            try:
                L.append(float(f[1]))
                rss.append(int(f[4]))
            except (IndexError, ValueError):
                pass
        if L:
            print("  load1 over the run: n=%d min %.2f mean %.2f max %.2f of 92; max RSS %.0f MB" % (len(L), min(L), sum(L) / len(L), max(L), max(rss or [0]) / 1024))
        for x in other:
            if x.startswith(("RESULT", "PROFWALL")):
                print("  probe %s" % x)
        for x in pe1o:
            if x.startswith("RESULT"):
                print("  PE1   %s" % x)
        summary(h, pairs, "probe")
        summary(h, pe1, "PE1")
        if st == "0b" and h in PAIRS10:
            print("  the named pairs (probe | PE1):")
            for k in PAIRS10[h]:
                q, r = pairs.get(k, {}), pe1.get(k, {})
                f = lambda z: "routed=%s status=%s clean=%d coupled=%d astar=%s fallbacks=%s cfail=%s esc=%s pops=%s" % (
                    z.get("routed"), z.get("status"), clean(z), coupled(z), z.get("astar"), z.get("fallbacks"), z.get("cfail"), z.get("esc"), z.get("pops"))
                print("    %-40s %s" % (q.get("name") or r.get("name"), f(q)))
                print("    %-40s %s" % ("  PE1", f(r)))
        rc, lay = copper(base + ".routes")
        r1, lay1 = copper(os.path.join(a.pe1, "%s_pe1.routes" % h))
        print("  track records by layer: probe %s; PE1 %s" % (dict(sorted(lay.items())), dict(sorted(lay1.items()))))
        if st == "0c":
            print("  copper (sorted T / V / ARC / VFLASH records) equal to PE1's row: %s (probe %d records, PE1 %d)" % (
                rc == r1, len(rc or []), len(r1 or [])))
            if a.smoke:
                r2, _ = copper(os.path.join(a.smoke, "H38_pe1.routes"))
                print("  copper equal to the box's own PE1 smoke run of H38: %s" % (rc == r2))
            lo = [x for x in open(base + ".routes", encoding="utf-8") if x.startswith("LOPEN")] if os.path.exists(base + ".routes") else []
            print("  LOPEN records in the probe's output: %d (%s)" % (len(lo), " | ".join(x.strip() for x in lo)))
        print()


if __name__ == "__main__":
    main()
