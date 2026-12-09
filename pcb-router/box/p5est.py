"""p5est.py R: P5's end estimate from the board times so far (G, 11-15). Per set: rows done, their time_s against the
same boards' L0 NEW time_s (ratio), the not-yet-done boards' L0 NEW time_s scaled by that ratio, divided over the
workers; plus the wall so far and the rate. Prints the arithmetic."""
import json
import os
import sys
import time

R = sys.argv[1]
now = time.time()
for q, w in (("pw679", 8), ("pwm36", 6)):
    s = os.path.join(R, q + "_f8a1aa4_P5")
    rows = [json.loads(l) for l in open(os.path.join(s, "rows.jsonl")) if l.strip()] if os.path.exists(os.path.join(s, "rows.jsonl")) else []
    base = {}
    for l in open(os.path.join(R, q + "_fd79fd0_L0new", "rows.jsonl")):
        if l.strip():
            r = json.loads(l); base[r["id"]] = r
    done = {r["id"] for r in rows}
    t_p5 = sum(float(r.get("time_s") or 0) for r in rows)
    t_l0_same = sum(float(base[i].get("time_s") or 0) for i in done if i in base)
    rest = [float(r.get("time_s") or 0) for i, r in base.items() if i not in done]
    ratio = t_p5 / t_l0_same if t_l0_same else None
    sj = json.load(open(os.path.join(s, "set.json")))
    st = sj.get("started_utc") or sj.get("start_utc") or sj.get("t")
    running = json.load(open(os.path.join(s, "running.json"))) if os.path.exists(os.path.join(s, "running.json")) else {}
    print("%s: rows %d of %d; P5 board time %.0f s vs L0 NEW %.0f s on the same boards: ratio %s; L0 NEW time of the rest %.0f s (%d boards)" % (
        q, len(rows), len(base), t_p5, t_l0_same, "%.2f" % ratio if ratio else "-", sum(rest), len(rest)))
    if ratio:
        left = sum(rest) * ratio / w
        print("   rest at that ratio over %d workers: %.0f s = %.1f h (lower bound: no lock wait, perfect packing)" % (w, left, left / 3600))
    print("   running.json:", json.dumps(running)[:300])
    print("   L0 NEW whole-set board time %.0f s; x ratio / workers = %.1f h" % (sum(float(r.get("time_s") or 0) for r in base.values()),
          (sum(float(r.get("time_s") or 0) for r in base.values()) * (ratio or 0) / w) / 3600))
