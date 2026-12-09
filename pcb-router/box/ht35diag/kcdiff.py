#!/usr/bin/env python3
# kcdiff.py (G): read-only; leaf-by-leaf diff of kicad_common.json: seed vs RI w1 vs RM w1 vs RIfl w0 vs judgecfg RI
import json
P = {"seed": "/root/pcbr/xdg/config/kicad/9.0/kicad_common.json",
     "RI_w1": "/root/pcbr/data/runs/box/ht35_9c73490_RI/kcfg/w1/config/kicad/9.0/kicad_common.json",
     "RM_w1": "/root/pcbr/data/runs/box/ht35_9c73490_RM/kcfg/w1/config/kicad/9.0/kicad_common.json",
     "RIfl_w0": "/root/pcbr/data/runs/box/ht35_9c73490_RIfl/kcfg/w0/config/kicad/9.0/kicad_common.json",
     "jcfg_RI": "/root/pcbr/data/runs/box/judgecfg/ht35_9c73490_RI/config/kicad/9.0/kicad_common.json"}


def flat(x, pre=""):
    out = {}
    if isinstance(x, dict):
        for k, v in x.items():
            out.update(flat(v, pre + "/" + k))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            out.update(flat(v, pre + "[%d]" % i))
    else:
        out[pre] = x
    return out


F = {k: flat(json.load(open(p))) for k, p in P.items()}
keys = sorted(set().union(*[set(v) for v in F.values()]))
for k in keys:
    vals = [F[n].get(k, "<absent>") for n in P]
    if len(set(map(str, vals))) > 1:
        print(k)
        for n, v in zip(P, vals):
            print("   %-8s %s" % (n, str(v)[:160]))
