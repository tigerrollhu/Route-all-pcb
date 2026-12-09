#!/usr/bin/env python3
"""ht35hist.py (G, 11-16): read-only. Every earlier box run of arm I's 10 error boards (HT-35 gate, 9c73490): board work
dirs under /root/pcbr/data/runs (any depth <= 6) holding row.json / pipeline.json / s0_stats.json, outside the gate's
own sets. Per dir: set, mtime, code / commit / tag, roles env, S0 / S0j / S6 stage marks, row error / unconnected /
all4 / fab_floor version. Prints a table and a per-board summary."""
import json, os, re, sys, time

TOP = "/root/pcbr/data/runs"
IDS = ("H04_", "H07_", "H11_", "H12_", "H14_", "H15_", "H27_", "H37_", "H38_", "H41_")
SKIP = ("ht35_9c73490_", "ht35diag")


def rj(p):
    try:
        with open(p) as f:
            return json.load(f)
    except Exception:
        return None


def find_set_json(d):
    q = d
    for _ in range(4):
        q = os.path.dirname(q)
        s = rj(os.path.join(q, "set.json"))
        if s is not None:
            return q, s
    return None, None


rows = []
for root, dirs, files in os.walk(TOP):
    depth = root[len(TOP):].count("/")
    if depth >= 6:
        dirs[:] = []
    dirs[:] = [x for x in dirs if not any(s in x for s in SKIP)]
    base = os.path.basename(root)
    if not base.startswith(IDS):
        continue
    if not any(n in files for n in ("row.json", "pipeline.json", "s0_stats.json")):
        continue
    if "/judge/" in root + "/" and "/boards/" not in root:
        kind = "judge"
    else:
        kind = "wd"
    r = rj(os.path.join(root, "row.json")) or {}
    pj = rj(os.path.join(root, "pipeline.json")) or {}
    st = pj.get("stages") or rj(os.path.join(root, "stages.json")) or {}
    roles = None
    try:
        cmd = open(os.path.join(root, "bench.log")).read().split("\n", 1)[0]
        m = re.search(r'PCBR_ROLES=([a-z]*)', cmd)
        roles = m.group(1) if m else "unset"
    except OSError:
        pass
    sroot, sj = find_set_json(root)
    code = (sj or {}).get("code") or ((pj.get("code") or {}).get("py_dir"))
    env = (sj or {}).get("env")
    if roles is None and env is not None:
        roles = env.get("PCBR_ROLES", "unset")
    marks = {k: (v.get("ok"), v.get("rc")) for k, v in st.items() if isinstance(v, dict) and k in ("S0", "S0j", "S0h", "S6")}
    ff = (r.get("fab_floor") or {}).get("fab_floor_version") if isinstance(r.get("fab_floor"), dict) else None
    fill = pj.get("fill_attempts")
    rows.append({"dir": root, "kind": kind, "t": time.strftime("%m-%d %H:%MZ", time.gmtime(os.path.getmtime(root))),
                 "board": base[:3], "code": code, "commit": (sj or {}).get("commit"), "roles": roles, "env": env,
                 "marks": marks, "error": (str(r.get("error"))[:70] if r.get("error") else None),
                 "unc": r.get("unconnected"), "all4": r.get("all4"), "ff": ff, "fill_attempts": fill,
                 "signed": os.path.exists(os.path.join(root, "out.kicad_pcb")) or os.path.exists(os.path.join(root, "out_stats.json"))})

rows.sort(key=lambda x: (x["board"], x["dir"]))
for x in rows:
    print("%s %-5s %s | %s | code %s | roles %s | marks %s | err %s | unc %s all4 %s | ff %s | signed %s%s" % (
        x["board"], x["kind"], x["t"], x["dir"].replace(TOP + "/", ""), (x["code"] or "-").replace("/root/pcbr/code/", ""),
        x["roles"], x["marks"], x["error"], x["unc"], x["all4"], x["ff"], x["signed"],
        (" fill " + json.dumps(x["fill_attempts"])) if x["fill_attempts"] else ""))
print()
print("== per board: work dirs with a sign-off (out_stats) and no error")
for b in sorted(set(x["board"] for x in rows) | set(i[:3] for i in IDS)):
    ok = [x for x in rows if x["board"] == b and x["kind"] == "wd" and x["signed"] and not x["error"]]
    print(b, len(ok), "ok signed:", sorted(set("%s/%s" % ((x["code"] or "-").replace("/root/pcbr/code/", "")[:28], x["roles"]) for x in ok)))
json.dump(rows, open(sys.argv[1], "w"), indent=1) if len(sys.argv) > 1 else None
