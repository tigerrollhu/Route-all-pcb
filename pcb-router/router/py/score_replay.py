"""MERGED.md P4 done-check 2 (owner D): replay of the nine stored PW-679 runs through score.Ledger.

  venv python score_replay.py [orders] [seed] [runs root]

Each board's nine rows are its candidates: the baseline run first, the other eight in `orders` random orders (default
20), added one at a time. Counts the boards where a step keeps an OLDER candidate in place of the kept one (must be 0),
for each of the nine runs taken as the baseline; the kept counts per run for the 2327794p baseline (reported, not used);
and, as a control that the check can see a replacement, the same replay under the set-relative band MERGED 2.2
rejected (the band from the shortest candidate so far)."""
import collections
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plat  # noqa: E402
import score  # noqa: E402

ORDERS = int(sys.argv[1]) if len(sys.argv) > 1 else 20
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
ROOT = sys.argv[3] if len(sys.argv) > 3 else plat.data("runs", "box")
RUNS = ["pw679_7034e77_prov", "pw679_19d8e4c_keep0", "pw679_2327794", "pw679_2327794p", "pw679_2327794p_unc100",
        "pw679_6943046", "pw679_2327794pa_adapt", "pw679_bc69bca", "pw679_bc69bca_rr0"]


def rows(run):
    out = {}
    with open(os.path.join(ROOT, run, "rows.jsonl"), encoding="utf-8") as f:
        for line in f:
            if line.strip():
                o = json.loads(line)
                if o.get("id"):
                    out[o["id"]] = o
    return out


data = {r: rows(r) for r in RUNS}
boards = sorted(set().union(*[set(d) for d in data.values()]))
rng = random.Random(SEED)
tot_bad = 0
for base in RUNS:
    others = [r for r in RUNS if r != base]
    bad_boards, steps, changes = set(), 0, 0
    for _ in range(ORDERS):
        order = [base] + rng.sample(others, len(others))
        for bid in boards:
            L = score.Ledger()
            prev = None
            for j, r in enumerate(order):
                row = data[r].get(bid)
                o = score.own(row) if row and not row.get("crash") and "unconnected" in row else None
                L.add(r, o)
                steps += 1
                if prev is not None and L.kept != prev:
                    changes += 1
                    if L.kept != j:
                        bad_boards.add(bid)
                prev = L.kept
    tot_bad += len(bad_boards)
    print("baseline %-24s orders %d boards %d steps %d kept changes %d  boards where an older candidate replaced the kept one: %d"
          % (base, ORDERS, len(boards), steps, changes, len(bad_boards)))
# the kept run per board, baseline 2327794p, list order (reported only)
kc = collections.Counter()
for bid in boards:
    L = score.Ledger()
    for r in ["pw679_2327794p"] + [x for x in RUNS if x != "pw679_2327794p"]:
        row = data[r].get(bid)
        L.add(r, score.own(row) if row and not row.get("crash") and "unconnected" in row else None)
    kc[L.cands[L.kept]["gen"] if L.kept is not None else None] += 1
print("kept per run (baseline 2327794p, list order):", dict(kc))
print("TOTAL boards with a replacement by an older candidate:", tot_bad)

# control: the set-relative band (DIRECTION_A's form, MERGED 2.2 rejected): band from the shortest candidate so far with
# the same steps 1-2; the same replay must find replacements by older candidates (shows the check can see them)
def kept_setrel(os_):
    best = None
    for j, o in enumerate(os_):
        if not score.valid(o):
            continue
        ks = []
        for i, p in enumerate(os_[:len(os_)]):
            if score.valid(p):
                same = [q for q in os_ if score.valid(q) and (q["opens"], q["errors"]) == (p["opens"], p["errors"])]
                a = min(same, key=lambda q: q["wl"])
                ks.append((score.key(p, a), i))
        best = min(ks)[1]
    return best


rng = random.Random(SEED)
bad = set()
base = "pw679_2327794p"
others = [r for r in RUNS if r != base]
for _ in range(ORDERS):
    order = [base] + rng.sample(others, len(others))
    for bid in boards:
        os_ = []
        prev = None
        for j, r in enumerate(order):
            row = data[r].get(bid)
            os_.append(score.own(row) if row and not row.get("crash") and "unconnected" in row else None)
            k = kept_setrel(os_)
            if prev is not None and k is not None and k != prev and k != j:
                bad.add(bid)
            prev = k
print("control, set-relative band (baseline 2327794p): boards where an older candidate replaced the kept one:", len(bad), sorted(bad)[:5])
