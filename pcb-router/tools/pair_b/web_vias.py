"""Pair-net vias whose land lies within the mask web of their own array ball pad (coordinator 11-15: D3 of
results\\M5\\XSITE_STEP1_CHECK.md, a count in item 12 step 2's read-out; a count only, no rule).
- Geometry as the checker's recount.py geom(): an array footprint has >= 16 pads (at most 4000) on a field where most
  pads have >= 3 neighbours at the median nearest-neighbour pitch (<= 1.3 mm). A via's edge is core_dist - shape
  radius - via radius to the nearest own-net pad of an array footprint within 1.2 pitch. Within the web: edge < the
  board's mask_min_web, or 0.1 mm when that is 0.
- Source, by the letter of the pair's end at that ball's array (PAIR esc=; esc_at= names each letter's array when the
  report has it): E1 (n), direct (0: the balls kept, no escape), s, other (v E2, g GATE, - a failed pair, or no end
  of the pair at that array). When the pair's ends there carry different letters and esc_at= cannot tell them apart,
  the via is `unresolved` with the letters.
  python web_vias.py <boards_dir> <dir> <tag>[,<tag>...] [boards]
"""
import math
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402

BOARDS = ["H37", "H38", "H39", "H40", "H41", "H42", "H43"]
SRC = {"n": "E1", "0": "direct", "s": "s", "v": "other v", "g": "other g", "-": "other -"}


def arrays(b):
    byfp = defaultdict(list)
    for i, p in enumerate(b["pads"]):
        byfp[p["fp"]].append(i)
    arr = {}
    for fp, ids in byfp.items():
        if len(ids) < 16 or len(ids) > 4000:
            continue
        pts = [(b["pads"][i]["x"], b["pads"][i]["y"]) for i in ids]
        nn = sorted(min(math.hypot(x - u, y - v) for j, (u, v) in enumerate(pts) if j != i) for i, (x, y) in enumerate(pts[:200]))
        pitch = nn[len(nn) // 2]
        nb = sum(1 for (x, y) in pts[:200] if sum(1 for (u, v) in pts if 0 < math.hypot(x - u, y - v) <= pitch * 1.01) >= 3)
        if nb >= 0.5 * min(200, len(pts)) and pitch <= 1_300_000:
            arr[fp] = pitch
    return arr


def pairs_of(path):
    out = {}
    for ln in open(path, encoding="utf-8"):
        t = ln.split()
        if not t or t[0] != "PAIR":
            continue
        kv = dict(x.split("=", 1) for x in t[5:] if "=" in x)
        lets = kv.get("esc", "0/0/").split("/")[-1]
        at = kv["esc_at"].split(",") if kv.get("esc_at") else None
        rec = (t[3], lets, at)
        out[int(t[1])] = rec
        out[int(t[2])] = rec
    return out


def main():
    bdir, d, tags = sys.argv[1], sys.argv[2], sys.argv[3].split(",")
    boards = sys.argv[4].split(",") if len(sys.argv) > 4 else BOARDS
    tot = {t: Counter() for t in tags}
    for h in boards:
        bid = next(x for x in sorted(os.listdir(bdir)) if x.startswith(h + "_"))
        b = pcbr_io.read_board(os.path.join(bdir, bid, "board.pcbr"))
        web = b["rules"].get("mask_min_web", 0) or 100_000
        arr = arrays(b)
        padx = defaultdict(list)
        for i, p in enumerate(b["pads"]):
            if p["fp"] in arr:
                padx[p["net"]].append(i)
        for t in tags:
            pr = pairs_of(os.path.join(d, "%s_%s.txt" % (h, t)))
            rt = pcbr_io.read_routes(os.path.join(d, "%s_%s.routes" % (h, t)))
            c = Counter()
            emin = None
            unres = Counter()
            for v in rt["vias"]:
                if v["net"] not in pr:
                    continue
                best = None
                for i in padx.get(v["net"], ()):
                    p = b["pads"][i]
                    if math.hypot(p["x"] - v["x"], p["y"] - v["y"]) > arr[p["fp"]] * 1.2:
                        continue
                    for cu in p["cu"]:
                        s = cu["shape"]
                        e = pcbr_io.core_dist(s, v["x"], v["y"]) - pcbr_io.shape_radius(s) - v["dia"] / 2.0
                        if best is None or e < best[0]:
                            best = (e, i)
                if best is None or best[0] >= web:
                    continue
                e, i = best
                emin = round(e) if emin is None else min(emin, round(e))
                name, lets, at = pr[v["net"]]
                ref = b["fps"][b["pads"][i]["fp"]]["ref"]
                if at is not None and len(at) == len(lets):
                    cand = [lets[k] for k in range(len(lets)) if at[k] == ref]
                    if not cand:
                        cand = ["x"]
                else:
                    cand = list(lets) or ["x"]
                c["all"] += 1
                if len(set(cand)) == 1:
                    c[SRC.get(cand[0], "other no end")] += 1
                else:
                    c["unresolved"] += 1
                    unres["".join(cand)] += 1
            tot[t].update(c)
            keys = ["E1", "direct", "s", "other v", "other g", "other -", "other no end", "unresolved"]
            print("%s %s web %d nm: within web %d (min edge %s nm); %s%s" % (
                h, t, web, c["all"], emin, ", ".join("%s %d" % (k, c[k]) for k in keys if c[k]),
                (" (unresolved letters: %s)" % dict(unres)) if unres else ""))
    for t in tags:
        c = tot[t]
        print("all %s: within web %d; %s" % (t, c["all"], ", ".join("%s %d" % (k, c[k]) for k in ["E1", "direct", "s", "other v", "other g", "other -", "other no end", "unresolved"] if c[k])))


if __name__ == "__main__":
    main()
