"""lclass_audit.py: layer-roles label audit (coordinator 11-15 ~19:35Z). Which box runs ran S0 (router side or S0j) at a
tag holding 83de108 but not 9c73490 (4d75aec, 825e58a, bde9bc4, d1baf90, e8afcb3, fc51a6a), and with which roles, decided
by the boards: merged S0 writes LCLASS records (one per copper layer) into board.pcbr, interim writes none. For each
candidate dir: every board.pcbr (regular file), how many have an inner copper layer (> 2 LAYER records), how many of
those carry LCLASS, one example with its LAYER / LCLASS counts and sha256; and the launcher's env lines (ENV.txt lines
naming PCBR_ROLES; set.json env). Also every run_set set under R whose set.json code is one of those tags. Read-only (G)."""
import glob
import hashlib
import json
import os
import re
import sys

D = "/root/pcbr/data"
R = D + "/runs/box"
TAGS = ("4d75aec", "825e58a", "bde9bc4", "d1baf90", "e8afcb3", "fc51a6a")
DIRS = [D + "/runs/pair/classgap_boards_off", D + "/runs/pair/classgap_boards", D + "/runs/pair/minvia_boards"]
for t in TAGS:
    DIRS += sorted(p for p in glob.glob(R + "/*%s*" % t) if os.path.isdir(p))
DIRS += [R + "/m5c_smoke"] + sorted(p for p in glob.glob(R + "/lockstart_test*") if os.path.isdir(p))


def counts(p):
    n_layer = n_lclass = 0
    with open(p, "rb") as f:
        for ln in f:
            if ln.startswith(b"LAYER "):
                n_layer += 1
            elif ln.startswith(b"LCLASS "):
                n_lclass += 1
    return n_layer, n_lclass


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()[:16]


seen = set()
for d in DIRS:
    if d in seen or not os.path.isdir(d):
        continue
    seen.add(d)
    files = []
    for root, dirs, fs in os.walk(d):
        for n in fs:
            if n.endswith(".pcbr") and n.startswith("board"):
                p = os.path.join(root, n)
                if os.path.isfile(p) and not os.path.islink(p):
                    files.append(p)
    inner, inner_l, two_l = [], [], 0
    for p in files:
        nl, nc = counts(p)
        if nl > 2:
            inner.append((p, nl, nc))
            if nc:
                inner_l.append(p)
        elif nc:
            two_l += 1
    print("== %s" % d)
    print("   board*.pcbr files %d; inner-layer %d, of them with LCLASS %d; 2-layer with LCLASS %d" % (
        len(files), len(inner), len(inner_l), two_l))
    if inner:
        ex = sorted(inner, key=lambda x: (x[0].count("/"), x[0]))[0]
        print("   example %s: LAYER %d, LCLASS %d, sha256 %s" % (ex[0][len(d) + 1:], ex[1], ex[2], sha(ex[0])))
    names = sorted({os.path.basename(p) for p in files})[:6]
    if names:
        print("   file names: %s" % names)
    for e in ("ENV.txt", "ENV_S0.txt", "LABEL.txt"):
        pe = os.path.join(d, e)
        if os.path.exists(pe):
            ls = [l.rstrip() for l in open(pe, encoding="utf-8", errors="replace") if re.search(r"PCBR_ROLES|roles|^tag=|tag ", l)]
            for l in ls[:4]:
                print("   %s: %s" % (e, l[:220]))
    sj = os.path.join(d, "set.json")
    if os.path.exists(sj):
        c = json.load(open(sj))
        print("   set.json code %s env %s" % (c.get("code"), {k: v for k, v in (c.get("env") or {}).items() if "ROLES" in k} or "(no PCBR_ROLES)"))
print("\n== run_set sets under R on those tags")
for sj in sorted(glob.glob(R + "/*/set.json")):
    try:
        c = json.load(open(sj))
    except Exception:  # noqa: BLE001
        continue
    code = os.path.basename(str(c.get("code") or ""))
    if any(code.startswith(t) for t in TAGS):
        print("   %s code %s PCBR_ROLES %s" % (os.path.basename(os.path.dirname(sj)), code, (c.get("env") or {}).get("PCBR_ROLES", "unset")))
