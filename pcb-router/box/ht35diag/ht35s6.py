#!/usr/bin/env python3
# ht35s6.py (G): read-only; S6 stage marks (ok, s, lock wait) of the 6 sign-off boards under RI, RIfl, RM; the
# row's error; run_set driver.log MEMORY / kill lines; the box's OOM / segfault kernel lines if readable
import json, os, subprocess
R = "/root/pcbr/data/runs/box/ht35_9c73490_"
SIX = ("H04_antmicro-rdimm-ddr5-tester", "H07_antmicro-osm-l-bmc-som", "H12_antmicro-stm32h7-hdmi-board",
       "H37_thunderscope-rev-5-3", "H38_haasoscope-pro-adc-fpga-board", "H41_antmicro-oculink-10gbe-adapter")
for b in SIX:
    for s in ("RI", "RIfl", "RM"):
        wd = R + s + "/boards/" + b + "/"
        st = {}
        try:
            st = json.load(open(wd + "stages.json"))
        except Exception:
            pass
        s6 = st.get("S6") or {}
        try:
            r = json.load(open(wd + "row.json"))
        except Exception:
            r = {}
        mt = os.path.getmtime(wd + "row.json") if os.path.exists(wd + "row.json") else None
        print(b[:3], s, "S6 ok", s6.get("ok"), "s", s6.get("s"), "lock_wait", s6.get("lock_wait_s"),
              "| t_signoff_s", r.get("t_signoff_s"), "t_apply_s", r.get("t_apply_s"), "t_drc_s", r.get("t_drc_s"),
              "| err", (str(r.get("error"))[:40] if r.get("error") else None))
for s in ("RI", "RIfl", "RM"):
    p = R + s + "/driver.log"
    if os.path.exists(p):
        L = [ln.rstrip() for ln in open(p, errors="replace") if "MEMORY" in ln or "kill" in ln.lower()]
        print(s, "driver.log MEMORY/kill lines:", len(L), L[:5])
for cmd in (["dmesg", "-T"], ["journalctl", "-k", "--no-pager", "-n", "50"]):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        L = [ln for ln in (p.stdout or "").split("\n") if "segfault" in ln or "oom" in ln.lower() or "Killed process" in ln]
        print(" ".join(cmd), "rc", p.returncode, "lines", len(L), L[-12:], (p.stderr or "")[:120])
    except Exception as e:
        print(" ".join(cmd), "not available:", e)
