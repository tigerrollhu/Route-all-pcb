"""ht35_probe.py: has bench / run_set run HT-35 on the box before, and how far (coordinator 11-15 ~19:35Z, the HT-35
ROLES gate's stop-first check). Every run_set set under R whose queue is an HT one (q2_hard10, q4_hard_rest or any queue
whose ids start with H): tag, env, rows, errors / crashes / timeouts, which pipeline stages its rows carry (row
"pipeline" keys), whether S0j / S0h fields exist, time_s and peak memory (box_meta). Also the HT queue files of the
current tags and the board sources they name. Read-only (G)."""
import glob
import json
import os
import collections

R = "/root/pcbr/data/runs/box"
out = []
for sj in sorted(glob.glob(R + "/*/set.json")):
    try:
        c = json.load(open(sj))
    except Exception:  # noqa: BLE001
        continue
    q = str(c.get("queue") or c.get("q") or "")
    d = os.path.dirname(sj)
    rows = []
    rp = os.path.join(d, "rows.jsonl")
    if os.path.exists(rp):
        rows = [json.loads(l) for l in open(rp) if l.strip()]
    ht = ("hard" in os.path.basename(q)) or (rows and all(str(r.get("id", "")).startswith("H") for r in rows))
    if not ht:
        continue
    st = collections.Counter()
    for r in rows:
        for k in (r.get("pipeline") or {}):
            st[k] += 1
    meta = [json.loads(l) for l in open(os.path.join(d, "box_meta.jsonl")) if l.strip()] if os.path.exists(os.path.join(d, "box_meta.jsonl")) else []
    peak = max((m.get("peak_gb") or 0) for m in meta) if meta else None
    ts = sorted(r.get("time_s") or 0 for r in rows)
    print("== %s  code %s  queue %s" % (os.path.basename(d), os.path.basename(str(c.get("code"))), os.path.basename(q)))
    print("   env %s workers %s threads %s timeouts %s / %s" % (c.get("env"), c.get("workers"), c.get("threads"), c.get("timeout"), c.get("timeout_hard")))
    print("   rows %d; errors %d crash %d timed_out %d; stages %s" % (
        len(rows), sum(1 for r in rows if r.get("error")), sum(1 for r in rows if r.get("crash")),
        sum(1 for r in rows if r.get("bench_timed_out")), dict(st)))
    if rows:
        r0 = rows[0]
        print("   S0j / S0h keys in rows: %s" % sorted(k for k in r0 if "s0j" in k.lower() or "s0h" in k.lower() or "trim" in k.lower())[:12])
        print("   time_s median %.0f max %.0f; peak GB %s; ids %s..." % (ts[len(ts) // 2], ts[-1], peak, [r["id"][:3] for r in rows[:6]]))
        errs = [(r["id"][:12], str(r.get("error"))[:100]) for r in rows if r.get("error")][:5]
        if errs:
            print("   errors: %s" % errs)
print("\n== HT queue files in the newest tags")
for t in sorted(glob.glob("/root/pcbr/code/*/"))[-6:]:
    for qn in ("q2_hard10", "q4_hard_rest", "q_ht35", "q_hard35"):
        for p in (t + "baseline/%s.json" % qn, t + "box/%s.json" % qn):
            if os.path.exists(p):
                q = json.load(open(p))
                print("   %s: %d boards, first %s" % (p.replace("/root/pcbr/code/", ""), len(q), json.dumps(q[0])[:300]))
