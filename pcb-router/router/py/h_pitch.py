"""Lattice pitch commensurate with tight fine-pitch pad rows (agent H experiment E5). Owner: H.

S3's lattice pitch is floor_5um(min (w + c) / 2) over the routed profiles (lattice.rs). A row of SMD pads at pitch
d whose nets need w + c close to d (slack d - (w + c) below one lattice pitch) can then not get one straight
escape per pad: the lattice lines near the pad centres alternate between too close and too far apart (0340: J2
0.5 mm FPC, class w + c = 0.5 mm, lattice 0.225 mm).

recommend(board.pcbr) -> (pitch_nm or None, info): the pitch d*/k (k = 1..10, rounded to 1 um) nearest to the
current pitch within [0.8, 1.3] x current, for the most common tight row pitch d* (>= MIN_TIGHT tight pads).
"""
import math
import sys
from collections import Counter, defaultdict

MIN_TIGHT = 8


def read(path):
    nets, prof, pads = {}, defaultdict(list), []
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            if t[0] == "NET" and len(t) >= 6:
                nets[int(t[1])] = int(t[3])
            elif t[0] == "PROFILE" and len(t) >= 5:
                prof[int(t[2])].append((int(t[3]), int(t[4])))
            elif t[0] == "PAD" and len(t) >= 9:
                pads.append({"fid": int(t[2]), "net": int(t[4]), "x": int(t[5]), "y": int(t[6]), "attr": t[7]})
    return nets, prof, pads


def recommend(path, mode="tight", round_nm=1000):
    """mode 'tight': the tight SMD rows above; 'any': the most common nearest-pad pitch inside footprints over all
    routed pads (SMD and THT), whatever the slack. round_nm: the pick d*/k is rounded to this (1 = nm-exact)."""
    nets, prof, pads = read(path)
    npads = Counter(p["net"] for p in pads if p["net"])
    p0 = min(((w + c) // 2 for n, cls in nets.items() if n and npads.get(n, 0) >= 2 for (w, c) in prof.get(cls, [])), default=250_000)
    cur = max(25_000, p0 // 5_000 * 5_000)
    by_fp = defaultdict(list)
    for p in pads:
        if p["net"] and npads.get(p["net"], 0) >= 2 and (p["attr"] == "smd" or mode == "any"):
            by_fp[p["fid"]].append(p)
    tight = Counter()
    for fid, ps in by_fp.items():
        for p in ps:
            d = min((math.hypot(p["x"] - q["x"], p["y"] - q["y"]) for q in ps if q is not p), default=0.0)
            if d <= 0:
                continue
            wc = max((w + c for (w, c) in prof.get(nets.get(p["net"], 0), [])), default=0)
            if mode == "any" or 0 <= d - wc < cur:
                tight[int(round(d / 1000.0)) * 1000] += 1
    info = {"cur": cur, "tight": dict(tight.most_common(4))}
    if not tight:
        return None, info
    dstar, cnt = tight.most_common(1)[0]
    if cnt < MIN_TIGHT:
        return None, info
    best = None
    for k in range(1, 11):
        pt = int(round(dstar / k / float(round_nm))) * round_nm
        if 0.8 * cur <= pt <= 1.3 * cur and pt != cur:
            if best is None or abs(pt - cur) < abs(best - cur):
                best = pt
    info["dstar"] = dstar
    return best, info


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(p, recommend(p))
