"""M6 read-out (coordinator 11-15): per run and per band round, the nets short of the hard minimum (the trigger set),
their total shortfall, the watched nets' shortfall and the bands the planner gave each watched net. Label as the run's.

  venv python m6_trigger_table.py <gf_dir> [<gf_dir> ...] [--nets DDR3_DQ6,...] [--all]

Shortfall per net = max over its TUNE q entries of max(0, hard - after) (m6_shortfall_split.q_of), from
<gf_dir>\\tune_report.txt (round 0) and <gf_dir>\\round_<k>\\tune_report.txt. Bands per watched net = rounds.json
bands_by_owner of round k (round 0 has none). --all prints every short net, largest first.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from m6_shortfall_split import q_of, short  # noqa: E402


def shortfalls(report):
    q = q_of(report)
    s = {n: max(short(v) for v in q[n].values()) for n in q if q[n]}
    return {n: v for n, v in s.items() if v > 0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gf_dirs", nargs="+")
    ap.add_argument("--nets", default="")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    watch = [x for x in a.nets.split(",") if x]
    for gd in a.gf_dirs:
        gd = os.path.abspath(gd)
        reps = [os.path.join(gd, "tune_report.txt")]
        k = 1
        while os.path.exists(os.path.join(gd, "round_%d" % k, "tune_report.txt")):
            reps.append(os.path.join(gd, "round_%d" % k, "tune_report.txt"))
            k += 1
        rj = os.path.join(gd, "rounds.json")
        rr = json.load(open(rj, encoding="utf-8")).get("rounds", []) if os.path.exists(rj) else []
        for i, rep in enumerate(reps):
            s = shortfalls(rep)
            row = {"run": os.path.basename(gd), "round": i, "kept": None, "n_short": len(s),
                   "short_total_mm": round(sum(s.values()) * 1e-6, 2),
                   "watched_short_mm": {n: round(s.get(n, 0.0) * 1e-6, 2) for n in watch}}
            if i > 0 and i - 1 < len(rr):
                row["kept"] = rr[i - 1].get("kept")
                bo = rr[i - 1].get("bands_by_owner", {})
                row["watched_bands"] = {n: bo.get(n, 0) for n in watch}
            if a.all:
                row["short_mm"] = {n: round(v * 1e-6, 2) for n, v in sorted(s.items(), key=lambda x: -x[1])}
            print(json.dumps(row))
    return 0


if __name__ == "__main__":
    main()
