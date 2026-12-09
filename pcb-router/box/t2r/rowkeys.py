#!/usr/bin/env python3
# rowkeys.py (G): read-only; every flattened key path of the T2R smoke rows (arm rows and their v2 rejudge rows), with
# a sample value, so the identity check's excluded-field list can be written from the real schema
import json, re, sys

R = "/root/pcbr/data/runs/box"
O = R + "/t2r_9c73490_smoke"
SETS = ["pw679_9c73490_T2Rsmk_off", "pw679_9c73490_T2Rsmk_on", "pwm36_9c73490_T2Rsmk_off", "pwm36_9c73490_T2Rsmk_on"]


def flat(x, p="", out=None):
    out = {} if out is None else out
    if isinstance(x, dict):
        if not x:
            out[p] = "{}"
        for k, v in x.items():
            flat(v, p + "." + k if p else k, out)
    elif isinstance(x, list):
        out[p] = "list[%d] %s" % (len(x), json.dumps(x)[:90])
    else:
        out[p] = json.dumps(x)[:110]
    return out


for kind, pat in (("arm", R + "/%s/rows.jsonl"), ("v2", O + "/v2_%s/rows.jsonl")):
    keys = {}
    for s in SETS:
        for ln in open(pat % s, encoding="utf-8"):
            if ln.strip():
                r = json.loads(ln)
                for k, v in flat(r).items():
                    keys.setdefault(k, []).append(v)
    print("==== %s rows: %d key paths" % (kind, len(keys)))
    for k in sorted(keys):
        vs = keys[k]
        nd = len(set(vs))
        flag = "T" if re.search(r"(^|[._])(t|t0|t1|ts|time|wall|elapsed|started|ended|stamp|date|utc|when)($|[._])|_s$|seconds|_sec|wall|time", k) else ""
        flag += "P" if any(("/root/" in v or "/tmp/" in v) for v in vs) else ""
        print("%-3s %-70s n=%d distinct=%d  %s" % (flag, k, len(vs), nd, vs[0][:100]))
