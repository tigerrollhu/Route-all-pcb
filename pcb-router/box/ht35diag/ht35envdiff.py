#!/usr/bin/env python3
"""ht35envdiff.py (G, 11-16): read-only. Arm I against arm M: the env each sign-off board ran with (bench.log's env
assignments + the gate driver's base env, from a live run_set process's /proc environ), and every file in the KiCad
config / cache dirs those boards' workers used (size, mtime UTC, sha256[:12]); differences listed, and files written
inside the RI window (01:48:21-02:21:22Z)."""
import hashlib, json, os, re, sys, time, calendar

R = "/root/pcbr/data/runs/box/ht35_9c73490_"
BOARDS = ("H04_antmicro-rdimm-ddr5-tester", "H37_thunderscope-rev-5-3", "H41_antmicro-oculink-10gbe-adapter",
          "H07_antmicro-osm-l-bmc-som", "H12_antmicro-stm32h7-hdmi-board", "H38_haasoscope-pro-adc-fpga-board")
W0 = calendar.timegm(time.strptime("2026-11-16T01:48:21", "%Y-%m-%dT%H:%M:%S"))
W1 = calendar.timegm(time.strptime("2026-11-16T02:21:22", "%Y-%m-%dT%H:%M:%S"))


def sh(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()[:12]


def tree(d):
    out = {}
    if not d or not os.path.isdir(d):
        return out
    for root, _, files in os.walk(d):
        for n in files:
            p = os.path.join(root, n)
            try:
                st = os.lstat(p)
                out[os.path.relpath(p, d)] = (st.st_size, st.st_mtime, sh(p) if os.path.isfile(p) else "link")
            except OSError as e:
                out[os.path.relpath(p, d)] = (None, None, repr(e))
    return out


def env_of(arm, b):
    try:
        cmd = open(R + arm + "/boards/" + b + "/bench.log").read().split("\n", 1)[0]
    except OSError:
        return None
    return dict(re.findall(r'"([A-Z0-9_]+)=([^"]*)"', cmd))


T = lambda t: time.strftime("%H:%M:%S", time.gmtime(t)) if t else None  # noqa: E731
# base env of the gate's run_set processes (the arms were started by one driver with one env; RIfl/RMfl too)
for pid in os.listdir("/proc"):
    if pid.isdigit():
        try:
            cl = open("/proc/%s/cmdline" % pid, "rb").read().split(b"\0")
            if any(x.endswith(b"run_set.py") for x in cl) and b"run" in cl:
                ev = dict(x.split("=", 1) for x in open("/proc/%s/environ" % pid, "rb").read().decode("utf-8", "replace").split("\0") if "=" in x)
                keep = {k: v for k, v in ev.items() if k in ("HOME", "USER", "PATH", "LANG", "LC_ALL", "PCBR_DATA", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
                        "XDG_DATA_HOME", "XDG_STATE_HOME", "KICAD_CONFIG_HOME", "PYTHONPATH", "DISPLAY", "TMPDIR") or k.startswith(("KICAD", "PCBR_", "PCB_", "FONTCONFIG"))}
                print("live run_set pid", pid, "argv", b" ".join(cl)[:160].decode("utf-8", "replace"))
                print("  base env:", json.dumps(keep, sort_keys=True))
        except OSError:
            pass
print()
for b in BOARDS:
    eI, eM, eF = env_of("RI", b), env_of("RM", b), env_of("RIfl", b)
    print("==", b)
    for nm, e in (("RI", eI), ("RM", eM), ("RIfl", eF)):
        print("  %-4s env:" % nm, json.dumps(e, sort_keys=True) if e else None)
    if eI and eM:
        print("  keys differing RI vs RM:", sorted(k for k in set(eI) | set(eM) if eI.get(k) != eM.get(k)))
done = set()
print()
for b in BOARDS[:3]:
    for nm in ("RI", "RM", "RIfl"):
        e = env_of(nm, b) or {}
        for k in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
            d = e.get(k)
            if not d or d in done:
                continue
            done.add(d)
    # pairwise diff of the config and cache dirs, RI vs RM (same board) and RI vs RIfl
    eI, eM, eF = env_of("RI", b) or {}, env_of("RM", b) or {}, env_of("RIfl", b) or {}
    for k in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        tI, tM, tF = tree(eI.get(k)), tree(eM.get(k)), tree(eF.get(k))
        print("== %s %s: RI %s (%d files) | RM %s (%d) | RIfl %s (%d)" % (b[:3], k, eI.get(k), len(tI), eM.get(k), len(tM), eF.get(k), len(tF)))
        for f in sorted(set(tI) | set(tM) | set(tF)):
            a, m, c = tI.get(f), tM.get(f), tF.get(f)
            same = a and m and a[0] == m[0] and a[2] == m[2]
            inwin = a and a[1] and W0 <= a[1] <= W1
            print("   %s %-48s RI %s | RM %s | RIfl %s%s" % ("  " if same else "!=", f[:48],
                  (a[0], T(a[1]), a[2]) if a else None, (m[0], T(m[1]), m[2]) if m else None,
                  (c[0], T(c[1]), c[2]) if c else None, "  [RI written in RI window]" if inwin else ""))
print()
print("== judge config copies (judgecfg/<set>)")
for s in ("RI", "RM", "RIfl", "RMfl"):
    t = tree("/root/pcbr/data/runs/box/judgecfg/ht35_9c73490_" + s + "/config")
    print(" ", s, len(t), "files", {f: (v[0], T(v[1]), v[2]) for f, v in sorted(t.items())} if t else "none")
print("== seed source /root/pcbr/xdg/config/kicad")
print(" ", {f: (v[0], T(v[1]), v[2]) for f, v in sorted(tree("/root/pcbr/xdg/config/kicad").items())})
