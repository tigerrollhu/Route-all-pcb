"""M6 item 11: shortfall per run (mm, summed over the groups' members) for the step 0 / 1 / 2 arms, by the same read-out
as m6_seed_band.py (one_run()['short_mm']: the tuner's short_mm per member, from the run's tune report).

  venv python m6_short_sum.py [--root C:\\Users\\notin\\pcb-route-data\\runs\\m6] [--arm name:subdir:suffix ...]

Default arms: off = s0\\<H>_s<k>, trim = s1\\<H>_s<k>_trim, lanes = s2\\<H>_s<k>_lanes, boards H20 H21 H22 H07, seeds 0-3.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import m6_seed_band as sb  # noqa: E402

ARMS = ["off:s0:", "trim:s1:_trim", "lanes:s2:_lanes"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=r"C:\Users\notin\pcb-route-data\runs\m6")
    ap.add_argument("--arm", action="append", default=[])
    ap.add_argument("--boards", default="H20,H21,H22,H07")
    ap.add_argument("--seeds", default="0,1,2,3")
    a = ap.parse_args()
    for spec in a.arm or ARMS:
        arm, sub, suf = (spec.split(":") + ["", ""])[:3]
        row = []
        for h in a.boards.split(","):
            v = []
            for k in a.seeds.split(","):
                gd = os.path.join(a.root, sub, "%s_s%s%s" % (h, k, suf))
                try:
                    v.append("%.1f" % sb.one_run(gd, h)["short_mm"])
                except Exception as e:  # a missing or unfinished run
                    v.append("err:%s" % type(e).__name__)
            row.append("%s %s" % (h, "/".join(v)))
        print(arm, "; ".join(row))


if __name__ == "__main__":
    main()
