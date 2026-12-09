"""Pair-escape leak arm (director rule 11-15: a fully automatic pcbr pair row runs PCBR_PAIR_ESC=ball and never reads
human escape copper). Two parts:

  python esc_leak.py perturb <H> <human.routes> <ref.txt> <out.routes>
      The human routes with the array-ball fan-out copper perturbed: every track and via of a pair net with an end in
      B's census (an array end, runs\\rev_pair_esc_b\\census.json) that lies in that end's array box inflated by 2 mm
      (pair.rs ESC_NEAR) - a track by either end point - is shifted by +0.1 mm in x, and every second one of them (file
      order, tracks and vias apart) is deleted. ARC records over a selected track are dropped, VFLASH records follow
      their vias. The pair nets come from the PAIR lines of <ref.txt> (a pcbr pair report of the same board). Prints
      the counts.

  python esc_leak.py cmp <dirA>/<tagA> <dirB>/<tagB> [boards] [--drop vt,...]
      Per board: are <H>_<tag>.routes without its STAT seconds line (and the STAT lines starting with a --dropstat
      prefix), and the report's PAIR lines without seconds= (and the --drop fields), identical in sequence? Prints the
      first differing lines.
"""
import json
import os
import sys

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402

CEN = r"C:\Users\notin\pcb-route-data\runs\rev_pair_esc_b\census.json"
ESC_NEAR = 2_000_000
SHIFT = 100_000
BOARDS = ["H41", "H38", "H42", "H43", "H39", "H37", "H40"]


def pair_nets(ref):
    out = {}
    for ln in open(ref, encoding="utf-8"):
        t = ln.split()
        if t and t[0] == "PAIR":
            out[pcbr_io.dec(t[3])] = (int(t[1]), int(t[2]))
    return out


def perturb(h, src, ref, dst):
    nets = pair_nets(ref)
    boxes = {}  # net -> [inflated boxes]
    miss = 0
    for r in json.load(open(CEN)):
        if r["board"] != h or not r["ends"]:
            continue
        pn = nets.get(r["pname"])
        if pn is None:
            miss += 1
            continue
        for e in r["ends"]:
            x0, y0, x1, y1 = e["box"]
            for n in pn:
                boxes.setdefault(n, []).append((x0 - ESC_NEAR, y0 - ESC_NEAR, x1 + ESC_NEAR, y1 + ESC_NEAR))

    def inb(n, x, y):
        return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes.get(n, ()))

    rt = pcbr_io.read_routes(src)
    st = [i for i, t in enumerate(rt["tracks"]) if inb(t["net"], *t["a"]) or inb(t["net"], *t["b"])]
    sv = [i for i, v in enumerate(rt["vias"]) if inb(v["net"], v["x"], v["y"])]
    del_t, del_v = set(st[1::2]), set(sv[1::2])
    sel_t, sel_v = set(st), set(sv)
    tmap, vmap = {}, {}
    tracks, vias = [], []
    for i, t in enumerate(rt["tracks"]):
        if i in del_t:
            continue
        if i in sel_t:
            t = dict(t, a=(t["a"][0] + SHIFT, t["a"][1]), b=(t["b"][0] + SHIFT, t["b"][1]))
        tmap[i] = len(tracks)
        tracks.append(t)
    for i, v in enumerate(rt["vias"]):
        if i in del_v:
            continue
        if i in sel_v:
            v = dict(v, x=v["x"] + SHIFT)
        vmap[i] = len(vias)
        vias.append(v)
    arcs = []
    dropped_arcs = 0
    for a in rt.get("arcs", []):
        rng = range(a["t0"], a["t0"] + a["n"])
        if any(i in sel_t for i in rng):
            dropped_arcs += 1
            continue
        arcs.append(dict(a, t0=tmap[a["t0"]]))
    out = {"stage": rt["stage"], "tracks": tracks, "vias": vias, "open": rt["open"], "stats": rt["stats"]}
    if arcs:
        out["arcs"] = arcs
    pcbr_io.write_routes(dst, out, rt["source"])
    print("%s: pair nets with array ends %d (census rows not in the report %d); tracks %d selected, %d deleted, %d "
          "shifted; vias %d selected, %d deleted, %d shifted; ARC dropped %d; tracks %d -> %d, vias %d -> %d"
          % (h, len(boxes), miss, len(st), len(del_t), len(st) - len(del_t), len(sv), len(del_v), len(sv) - len(del_v),
             dropped_arcs, len(rt["tracks"]), len(tracks), len(rt["vias"]), len(vias)))


DROP = ["seconds="]
DROP_STAT = [b"STAT seconds"]


def strip_pair(ln):
    return " ".join(x for x in ln.split() if not any(x.startswith(d) for d in DROP))


def body(d, tag, h):
    rp = os.path.join(d, "%s_%s.routes" % (h, tag))
    tp = os.path.join(d, "%s_%s.txt" % (h, tag))
    if not (os.path.exists(rp) and os.path.exists(tp)):
        return None, None
    with open(rp, "rb") as f:
        r = [ln for ln in f.read().split(b"\n") if not any(ln.startswith(s) for s in DROP_STAT)]
    p = [strip_pair(ln) for ln in open(tp, encoding="utf-8") if ln.startswith("PAIR ")]
    return r, p


def first_diff(a, b):
    for i in range(max(len(a), len(b))):
        x = a[i] if i < len(a) else "<end>"
        y = b[i] if i < len(b) else "<end>"
        if x != y:
            return i, x, y
    return None


def cmp(a, b, boards):
    da, ta = a.rsplit("/", 1)
    db, tb = b.rsplit("/", 1)
    same = 0
    for h in boards:
        ra, pa = body(da, ta, h)
        rb, pb = body(db, tb, h)
        if ra is None or rb is None:
            print("%s: missing" % h)
            continue
        ok_r, ok_p = ra == rb, pa == pb
        npd = sum(1 for x, y in zip(pa, pb) if x != y) + abs(len(pa) - len(pb))
        print("%s: routes %s (%d / %d lines), PAIR %s (%d / %d lines, %d differ)"
              % (h, "identical" if ok_r else "DIFFER", len(ra), len(rb), "identical" if ok_p else "DIFFER", len(pa), len(pb), npd))
        same += ok_r and ok_p
        for lab, x, y in (("routes", ra, rb), ("PAIR", pa, pb)):
            fd = first_diff(x, y)
            if fd:
                i, u, v = fd
                u = u.decode() if isinstance(u, bytes) else u
                v = v.decode() if isinstance(v, bytes) else v
                print("   %s line %d:\n     A %s\n     B %s" % (lab, i + 1, u[:160], v[:160]))
    print("identical on %d / %d boards" % (same, len(boards)))


if __name__ == "__main__":
    if sys.argv[1] == "perturb":
        perturb(*sys.argv[2:6])
    elif sys.argv[1] == "cmp":
        if "--drop" in sys.argv:  # more PAIR fields left out (a reference set older than a field: vt=)
            i = sys.argv.index("--drop")
            DROP += [f + "=" for f in sys.argv[i + 1].split(",")]
            del sys.argv[i:i + 2]
        if "--dropstat" in sys.argv:  # STAT lines of the routes file left out by prefix (a count-only marker's)
            i = sys.argv.index("--dropstat")
            DROP_STAT += [("STAT " + f).encode() for f in sys.argv[i + 1].split(",")]
            del sys.argv[i:i + 2]
        cmp(sys.argv[2], sys.argv[3], sys.argv[4].split(",") if len(sys.argv) > 4 else BOARDS)
