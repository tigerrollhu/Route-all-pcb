"""l1rows.py R board: L1 read-out helper (G). Prints the board's row verdict fields in gate2 vs L1 (both arms), and per
set the sum / median of row time_s plus the run window from DONE.json, for gate2 (4307add G2) and L1 (05a3269)."""
import glob
import json
import os
import statistics
import sys

R, B = sys.argv[1], sys.argv[2]


def row(setdir, b):
    for p in (os.path.join(setdir, "rows", b + ".json"), os.path.join(setdir, "boards", b, "row.json")):
        if os.path.exists(p):
            return json.load(open(p))
    rj = os.path.join(setdir, "rows.jsonl")
    if os.path.exists(rj):
        for ln in open(rj):
            r = json.loads(ln)
            if r.get("board") == b or r.get("id") == b or r.get("slug") == b:
                return r
    return None


def rows(setdir):
    out = []
    rj = os.path.join(setdir, "rows.jsonl")
    if os.path.exists(rj):
        out = [json.loads(ln) for ln in open(rj) if ln.strip()]
    else:
        out = [json.load(open(p)) for p in glob.glob(os.path.join(setdir, "rows", "*.json"))]
    return out


KEYS = ("all4", "c1", "c2", "c3", "c5", "pass", "vias", "wl_mm", "routed_pct", "open", "time_s")
for a in ("new", "newn"):
    for s in ("pw679_4307add_G2" + a, "pw679_05a3269_L1" + a):
        r = row(os.path.join(R, s), B)
        if r is None:
            print(s, B, "no row")
            continue
        flat = {k: r.get(k) for k in KEYS if k in r}
        v = r.get("verdict") or r.get("judge") or {}
        if isinstance(v, dict):
            flat.update({k: v.get(k) for k in KEYS if k in v})
        print(s, B, json.dumps(flat))
        print("   keys:", sorted(r.keys())[:40])

print("== time per set")
for s in ("pw679_4307add_G2new", "pw679_4307add_G2newn", "pw679_05a3269_L1new", "pw679_05a3269_L1newn",
          "pwm36_4307add_G2new", "pwm36_4307add_G2newn", "pwm36_05a3269_L1new", "pwm36_05a3269_L1newn"):
    d = os.path.join(R, s)
    rs = rows(d)
    ts = [float(r["time_s"]) for r in rs if isinstance(r.get("time_s"), (int, float))]
    dj = {}
    if os.path.exists(os.path.join(d, "DONE.json")):
        dj = json.load(open(os.path.join(d, "DONE.json")))
    win = {k: dj.get(k) for k in ("start", "started", "end", "ended", "wall_s", "elapsed_s") if k in dj}
    if ts:
        print(s, "rows", len(rs), "timed", len(ts), "sum_s", round(sum(ts), 1), "median_s", round(statistics.median(ts), 2),
              "max_s", round(max(ts), 1), json.dumps(win))
    else:
        print(s, "rows", len(rs), "no time_s;", json.dumps(win), "row keys", sorted(rs[0].keys())[:30] if rs else None)
