#!/usr/bin/env python3
# ht35cmp.py: read-only (G). 1) KiCad crash counts per arm from pipeline.json logs (rc < 0 per step name, retried fills
# included); 2) on the 6 sign-off-failure boards, sha256 of the sign-off inputs under RI, RIfl and RM; 3) the time
# each arm-I error happened
import hashlib, json, os
R = "/root/pcbr/data/runs/box/ht35_9c73490_"
SIX = ("H04_antmicro-rdimm-ddr5-tester", "H07_antmicro-osm-l-bmc-som", "H12_antmicro-stm32h7-hdmi-board",
       "H37_thunderscope-rev-5-3", "H38_haasoscope-pro-adc-fpga-board", "H41_antmicro-oculink-10gbe-adapter")


def sh(p):
    if not os.path.exists(p):
        return None
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()[:12]


for s in ("RI", "RM", "RIfl"):
    d = R + s + "/boards/"
    if not os.path.isdir(d):
        continue
    crash = {}
    for b in sorted(os.listdir(d)):
        try:
            pj = json.load(open(d + b + "/pipeline.json"))
        except Exception:
            continue
        for e in pj.get("log", []):
            if e.get("cmd") and isinstance(e.get("rc"), int) and e["rc"] < 0:
                step = e["cmd"][2] if len(e["cmd"]) > 2 and e["cmd"][0].startswith("python") else os.path.basename(e["cmd"][0])
                crash.setdefault(step, []).append(b[:3])
    print(s, "crashed steps (rc<0) in pipeline logs:", {k: (len(v), v) for k, v in crash.items()})
print()
for b in SIX:
    out = []
    for s in ("RI", "RIfl", "RM"):
        wd = R + s + "/boards/" + b + "/"
        out.append("%s bare %s apply %s opt %s board %s" % (s, sh(wd + "bare.kicad_pcb"), sh(wd + "apply.json"),
                                                          sh(wd + "opt.routes"), sh(wd + "board.pcbr")))
    print(b[:4], " | ".join(out))
print()
for ln in open(R + "RI/rows.jsonl"):
    if ln.strip():
        r = json.loads(ln)
        if r.get("error"):
            wd = R + "RI/boards/" + r["id"] + "/"
            mt = os.path.getmtime(wd + "row.json") if os.path.exists(wd + "row.json") else None
            import time
            print(r["id"][:4], "row.json written", time.strftime("%H:%M:%S", time.gmtime(mt)) if mt else None,
                  "time_s", r.get("time_s"), str(r.get("error"))[:50])
