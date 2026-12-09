"""p5proj.py R: P5 PW-679's end projection from the done boards' P5 time against their L0 NEW time (G, 11-15). Fits
P5 = a + b * L0 by least squares on the done boards with L0 NEW time below 60 s (the size class still to run), then
sums it over the not-yet-done boards, divided over 8 workers, from running.json's time. Read-only."""
import calendar
import json
import os
import sys
import time

R = sys.argv[1]
S = os.path.join(R, "pw679_f8a1aa4_P5")
p5 = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(S, "rows.jsonl")) if l.strip()}
l0 = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(R, "pw679_fd79fd0_L0new", "rows.jsonl")) if l.strip()}
pts = [(l0[i]["time_s"], r["time_s"]) for i, r in p5.items() if i in l0 and l0[i].get("time_s") and r.get("time_s") and l0[i]["time_s"] < 60]
n = len(pts)
mx, my = sum(x for x, _ in pts) / n, sum(y for _, y in pts) / n
b = sum((x - mx) * (y - my) for x, y in pts) / max(1e-9, sum((x - mx) ** 2 for x, _ in pts))
a = my - b * mx
rest = [l0[i]["time_s"] or 0 for i in l0 if i not in p5]
run = json.load(open(os.path.join(S, "running.json")))
t0 = calendar.timegm(time.strptime(run["t"], "%Y-%m-%dT%H:%M:%SZ"))
tot = sum(a + b * x for x in rest)
print("fit on %d done boards with L0 NEW < 60 s: P5 = %.1f + %.2f * L0 (mean L0 %.1f s, mean P5 %.1f s)" % (n, a, b, mx, my))
print("rest %d boards: L0 NEW %.0f s -> projected P5 %.0f s; over 8 workers %.0f s = %.2f h -> end ~%s" % (
    len(rest), sum(rest), tot, tot / 8, tot / 8 / 3600, time.strftime("%H:%MZ", time.gmtime(t0 + tot / 8))))
small = sorted(pts)[:20]
print("smallest 20 done: L0 mean %.1f s, P5 mean %.1f s" % (sum(x for x, _ in small) / 20, sum(y for _, y in small) / 20))
