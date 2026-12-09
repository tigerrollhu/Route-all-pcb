#!/usr/bin/env python3
"""ht35cross.py (G, 11-16): (e) of the arm I diagnostic, read-only on the sets. On the 6 sign-off-failure boards:
the LAYER lines whose role token differs between arm I's and arm M's board.pcbr, arm I's final copper (opt.routes:
tracks per layer, vias) on those layers, and `pcbr check <M board.pcbr> <I opt.routes>` (closed_plane / class_ban /
all VIOL counts), as the gate's 2.5 does, here also where the gate skipped it (the boards differ in a FILL record)."""
import os, subprocess

R = "/root/pcbr/data/runs/box/ht35_9c73490_"
PCBR = "/root/pcbr/bin/9c73490-202611151253/pcbr"
SIX = ("H04_antmicro-rdimm-ddr5-tester", "H07_antmicro-osm-l-bmc-som", "H12_antmicro-stm32h7-hdmi-board",
       "H37_thunderscope-rev-5-3", "H38_haasoscope-pro-adc-fpga-board", "H41_antmicro-oculink-10gbe-adapter")


def layers(p):
    L = {}
    for ln in open(p, errors="replace"):
        if ln.startswith("LAYER "):
            t = ln.split()
            L[t[1]] = ln.strip()
    return L


for b in SIX:
    bi, bm = R + "RI/boards/" + b + "/board.pcbr", R + "RM/boards/" + b + "/board.pcbr"
    ro = R + "RI/boards/" + b + "/opt.routes"
    LI, LM = layers(bi), layers(bm)
    diff = [k for k in LI if LI.get(k) != LM.get(k)]
    tr, vias = {}, 0
    for ln in open(ro, errors="replace"):
        if ln.startswith("T "):
            l = ln.split()[2]
            tr[l] = tr.get(l, 0) + 1
        elif ln.startswith("V "):
            vias += 1
    print("==", b)
    for k in diff:
        print("   I:", LI.get(k)[:150])
        print("   M:", (LM.get(k) or "-")[:150])
        print("   arm I final tracks on layer", k, ":", tr.get(k, 0))
    print("   arm I final: tracks per layer", dict(sorted(tr.items(), key=lambda x: int(x[0]) if x[0].isdigit() else 99)),
          "vias", vias)
    env = dict(os.environ, OMP_NUM_THREADS="1", RAYON_NUM_THREADS="1")
    p = subprocess.run(["nice", "-n", "10", PCBR, "check", bm, ro], capture_output=True, text=True, timeout=900, env=env)
    c = {}
    for ln in (p.stdout or "").split("\n"):
        if ln.startswith("VIOL "):
            rel = ln.split()[1]
            c[rel] = c.get(rel, 0) + 1
    print("   pcbr check M board + I routes: rc", p.returncode, "VIOL by relation", c,
          "| warn another board:", "another board.pcbr" in (p.stderr or ""))
