"""p5ovl.py R CODE label=START,END ...: P5 PW-679 boards whose run overlapped each window (coordinator 11-15 ~19:25Z).
A board's run = [t_start, t_start + wall_s] from box_meta.jsonl; boards still running come from running.json
(start = its t - elapsed) and are listed as running. Per board: backstop flags (row backstop list, s3_backstop,
s5_backstop), bench_timed_out, crash, time_s against L0 NEW's time_s for the same board, c5 on both (CODE's
bench.evaluate_row; c5 = no crash and time_s <= JUDGE_TIME). Read-only (G)."""
import calendar
import json
import os
import sys
import time

R, CODE = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.join(CODE, "router", "py"))
import bench  # noqa: E402


def iso(s):
    return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))


def hm(t):
    return time.strftime("%H:%M:%S", time.gmtime(t))


def rows(p):
    out = {}
    if os.path.exists(p):
        for ln in open(p, encoding="utf-8"):
            if ln.strip():
                r = json.loads(ln)
                out[r["id"]] = r
    return out


S = os.path.join(R, "pw679_f8a1aa4_P5")
p5, l0 = rows(os.path.join(S, "rows.jsonl")), rows(os.path.join(R, "pw679_fd79fd0_L0new", "rows.jsonl"))
meta = rows(os.path.join(S, "box_meta.jsonl"))
run = json.load(open(os.path.join(S, "running.json"))) if os.path.exists(os.path.join(S, "running.json")) else {}
rt = iso(run["t"]) if run.get("t") else time.time()
running = {x["id"]: rt - x["elapsed"] for x in run.get("running", [])}


def c5(r):
    try:
        return bench.evaluate_row(r)["c5"]
    except Exception as e:  # noqa: BLE001
        return "err %r" % e


print("P5 PW-679 rows %d, meta %d, running %d (running.json t %s); L0 NEW rows %d" % (len(p5), len(meta), len(running), run.get("t"), len(l0)))
allflag = [b for b, r in p5.items() if r.get("backstop") or r.get("s3_backstop") or r.get("s5_backstop") or r.get("bench_timed_out") or r.get("crash")]
print("whole set so far: rows with a backstop / timeout / crash flag: %d %s" % (len(allflag), allflag[:20]))
print("whole set so far: c5 false: P5 %s" % [b for b, r in p5.items() if c5(r) is not True])
for w in sys.argv[3:]:
    lab, se = w.split("=", 1)
    a, b = (iso(x) for x in se.split(","))
    print("\n== window %s %s - %s" % (lab, hm(a), hm(b)))
    hit = []
    for bid, m in meta.items():
        s, e = m["t_start"], m["t_start"] + m["wall_s"]
        if s < b and e > a:
            hit.append((s, bid, e, False))
    for bid, s in running.items():
        if s < b:
            hit.append((s, bid, None, True))
    hit.sort()
    nflag = nc5 = 0
    for s, bid, e, isrun in hit:
        if isrun:
            print("  %s %s - running (started before the window end)" % (bid[:40], hm(s)))
            continue
        r, q = p5.get(bid, {}), l0.get(bid, {})
        fl = {"backstop": r.get("backstop"), "s3": r.get("s3_backstop"), "s5": r.get("s5_backstop"),
              "bench_timed_out": r.get("bench_timed_out"), "crash": r.get("crash")}
        bad = bool(r.get("backstop") or r.get("s3_backstop") or r.get("s5_backstop") or r.get("bench_timed_out") or r.get("crash"))
        t, t0 = r.get("time_s"), q.get("time_s")
        c, c0 = c5(r), c5(q) if q else None
        nflag += bad
        nc5 += (c != c0)
        print("  %s %s-%s | flags %s%s | time_s %s vs L0 NEW %s (%s) | c5 %s / L0 NEW %s%s" % (
            bid[:40], hm(s), hm(e), json.dumps(fl), " **FLAG**" if bad else "", t, t0,
            ("%.2fx" % (t / t0)) if (t and t0) else "-", c, c0, " **c5 CHANGED**" if c != c0 else ""))
    print("  %d boards (%d running); flagged %d; c5 changed %d" % (len(hit), sum(1 for h in hit if h[3]), nflag, nc5))
