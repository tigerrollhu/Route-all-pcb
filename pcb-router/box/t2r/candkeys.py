#!/usr/bin/env python3
# candkeys.py (G): read-only; the key paths inside list-valued fields of the T2R smoke rows (cands, gens, ...), with
# list indices as *, and one sample; plus box_meta / ledger keys of one smoke set
import json

R = "/root/pcbr/data/runs/box"
SETS = ["pw679_9c73490_T2Rsmk_off", "pw679_9c73490_T2Rsmk_on", "pwm36_9c73490_T2Rsmk_off", "pwm36_9c73490_T2Rsmk_on"]


def walk(x, p, out):
    if isinstance(x, dict):
        for k, v in x.items():
            walk(v, p + "." + k if p else k, out)
    elif isinstance(x, list):
        for v in x:
            walk(v, p + ".*", out)
    else:
        out.setdefault(p, set()).add(json.dumps(x)[:80])


out = {}
for s in SETS:
    for ln in open("%s/%s/rows.jsonl" % (R, s), encoding="utf-8"):
        if ln.strip():
            walk(json.loads(ln), "", out)
for k in sorted(out):
    if ".*" in k:
        v = sorted(out[k])
        print("%-60s distinct=%d  %s" % (k, len(v), v[0]))
s = R + "/" + SETS[0]
print("box_meta:", open(s + "/box_meta.jsonl").readline().strip()[:400])
import glob
for p in glob.glob(s + "/box_done_*.jsonl"):
    print(p.split("/")[-1], open(p).readline().strip()[:300])
print("set.json keys:", sorted(json.load(open(s + "/set.json"))))
print("set files:", sorted(__import__("os").listdir(s)))
