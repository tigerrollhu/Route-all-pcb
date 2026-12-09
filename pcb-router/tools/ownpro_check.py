"""ownpro_check.py, link 2 form: AUDIT_MERGED 5.4's own project file on the boards with no .kicad_pro (coordinator
11-16 22:52 / 23:03: rerun after the recipe change). Diagnostic, not a look; heavy (KiCad 9.0.8, one process at a time).
Link 2 (MERGED.md Q1): 5.4's comparisons are made after the function (kpro.project_text) on both sides; the raw-byte
equalities are recorded beside them.

  venv python -B -I tools/ownpro_check.py --out <new dir under runs\\> [--k9 <hardtier_k9 dir>] [--queue Q ...]

Per board (default: the 7 boards of baseline\\q2_hard10.json / q4_hard_rest.json whose folder holds no .kicad_pro):
  1. `KICAD_PY harness/kpro.py own <orig> <out>\\<id>\\own_a` and `own_b` (ownpro's kicad_write_own), each into a fresh
     folder made first (5.4's recipe: the original as ref.kicad_pcb, LoadBoard, SaveBoard to the same path; the file is
     its ref.kicad_pro); condition (1): the two byte-equal after the function (condition1_bytes_equal; raw beside it);
  2. condition (3): after the function, byte-equal to <k9>\\<board folder>\\ref.kicad_pro after the function
     (bytes_equal_k9_ref_pro; the raw equality as raw_bytes_equal_k9_ref_pro); beside it, equality with
     ref_refill.kicad_pro, and the JSON paths at which the generated file and k9 ref.kicad_pro differ (json_differences);
  3. facts: the generated file's net classes item by item against the original's net_class blocks and against k9
     ref.kicad_pro (class names, clearance, track width, each class's nets; 5.4 (2) itself is the pin tool's KiCad
     load, not this); drc_exclusions; KiCad's version lines (`kicad-cli version`, pcbnew.GetBuildVersion()).
Writes <out>\\RUNARGS.txt first and <out>\\OWNPRO_CHECK.json after every board; reads the boards, writes nothing else.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "harness"))
import kpro  # noqa: E402
import ownpro  # noqa: E402
from kicad_env import KICAD_CLI, KICAD_PY, kicad_env  # noqa: E402

K9 = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
QUEUES = (r"D:\fuether\pcb-route\baseline\q2_hard10.json", r"D:\fuether\pcb-route\baseline\q4_hard_rest.json")


def rb(p):
    with open(p, "rb") as f:
        return f.read()


def sha(p):
    return hashlib.sha256(rb(p)).hexdigest() if p and os.path.exists(p) else None


def fn(p):
    """The function's file of p (link 2, MERGED.md Q1: kpro.project_text), or None when p does not exist."""
    return kpro.project_text(rb(p))[0] if p and os.path.exists(p) else None


def tok(s, i):
    while s[i] in " \t\r\n":
        i += 1
    if s[i] == '"':
        j = i + 1
        while s[j] != '"':
            j += 2 if s[j] == "\\" else 1
        return s[i + 1:j], j + 1
    if s[i] in "()":
        return s[i], i + 1
    j = i
    while s[j] not in " \t\r\n()":
        j += 1
    return s[i:j], j


def block_end(s, i):
    depth, j = 0, i
    while True:
        c = s[j]
        if c == '"':
            j += 1
            while s[j] != '"':
                j += 2 if s[j] == "\\" else 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1


def pcb_classes(p):
    s = open(p, encoding="utf-8", errors="replace").read()
    out = {}
    for m in re.finditer(r"\(net_class\s", s):
        body = s[m.start():block_end(s, m.start())]
        _, k = tok(body, 1)
        name, k = tok(body, k)
        cl = re.search(r"\(clearance\s+([-0-9.]+)\)", body)
        tw = re.search(r"\(trace_width\s+([-0-9.]+)\)", body)
        nets = [tok(body, nm.end())[0] for nm in re.finditer(r"\(add_net\s", body)]
        out[name] = {"clearance": float(cl.group(1)) if cl else None, "track_width": float(tw.group(1)) if tw else None,
                     "nets": sorted(nets)}
    return out


def pro_classes(p):
    j = json.loads(rb(p).decode("utf-8-sig"))
    ns = j.get("net_settings") or {}
    out = {c.get("name"): {"clearance": c.get("clearance"), "track_width": c.get("track_width"), "nets": []}
           for c in ns.get("classes") or []}
    for net, cl in (ns.get("netclass_assignments") or {}).items():
        for c in (cl if isinstance(cl, list) else [cl]):
            out.setdefault(c, {"clearance": None, "track_width": None, "nets": []})["nets"].append(net)
    for pt in ns.get("netclass_patterns") or []:
        out.setdefault(pt.get("netclass"), {"clearance": None, "track_width": None, "nets": []})["nets"].append(pt.get("pattern"))
    for v in out.values():
        v["nets"] = sorted(v["nets"])
    return out


def compare(a, b, la, lb):
    """Item by item: class names, clearance, track width, nets (Default's nets: every net not in another class, so
    compared only where both list them)."""
    d = []
    for n in sorted(set(a) | set(b)):
        if n not in a or n not in b:
            d.append("class %r only in %s" % (n, la if n in a else lb))
            continue
        for key in ("clearance", "track_width"):
            x, y = a[n].get(key), b[n].get(key)
            if x is None or y is None or abs(float(x) - float(y)) > 1e-9:
                d.append("%s %s: %s %r, %s %r" % (n, key, la, x, lb, y))
        if a[n]["nets"] != b[n]["nets"] and not (n == "Default" and (not a[n]["nets"] or not b[n]["nets"])):
            d.append("%s nets: %s %d, %s %d, differing %d" % (n, la, len(a[n]["nets"]), lb, len(b[n]["nets"]),
                                                             len(set(a[n]["nets"]) ^ set(b[n]["nets"]))))
    return d


def json_paths(a, b, pre=""):
    """The JSON pointer paths at which two parsed documents differ."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append("%s/%s" % (pre, k))
            else:
                out += json_paths(a[k], b[k], "%s/%s" % (pre, k))
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += json_paths(x, y, "%s/%d" % (pre, i))
        return out
    return [] if a == b else [pre or "/"]


def boards(queues):
    out = []
    for q in queues:
        for b in json.load(open(q, encoding="utf-8")):
            stem = os.path.splitext(b["pcb"])[0]
            if not os.path.exists(stem + ".kicad_pro"):
                out.append({"id": b["id"], "pcb": b["pcb"], "queue": os.path.basename(q)})
    return sorted(out, key=lambda b: b["id"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--k9", default=K9)
    ap.add_argument("--queue", action="append", default=[])
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out)
    env = kicad_env()
    keys = sorted(k for k in env if k.startswith(("PCBR_", "PCB_KICAD", "PCB_JAVA", "KICAD", "XDG_", "LC_", "LANG",
                                                    "OMP_", "OPENBLAS_", "MKL_")))
    own_py = os.path.join(ROOT, "harness", "kpro.py")   # `own`: ownpro's kicad_write_own
    with open(os.path.join(out, "RUNARGS.txt"), "w", encoding="utf-8") as f:
        f.write("cmd: %s\ncwd: %s\npython: %s\nkpro: %s %s\nownpro: %s %s\nKICAD_PY: %s\nKICAD_CLI: %s\nenv: %s\nstart: %s\n" % (
            " ".join(sys.argv), os.getcwd(), sys.executable, own_py, sha(own_py), ownpro.__file__, sha(ownpro.__file__),
            KICAD_PY, KICAD_CLI, json.dumps({k: env[k] for k in keys}), time.strftime("%Y-%m-%d %H:%M:%S")))
    v = subprocess.run([KICAD_CLI, "version"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    res = {"kicad_cli_version": (v.stdout or v.stderr).strip(), "kpro_sha256": sha(own_py), "ownpro_sha256": sha(ownpro.__file__),
           "link": 2, "compared": "after the function, kpro.project_text, on both sides (link 2, MERGED.md Q1)",
           "boards": {}, "start": time.strftime("%Y-%m-%d %H:%M:%S")}
    for b in boards(a.queue or QUEUES):
        bid, orig = b["id"], b["pcb"]
        folder = os.path.basename(os.path.dirname(orig))
        r = {"pcb": orig, "pcb_sha256": sha(orig), "queue": b["queue"], "gens": {}}
        pros = {}
        for x in ("own_a", "own_b"):
            d = os.path.join(out, bid, x)
            os.makedirs(d)   # fresh
            t0 = time.time()
            p = subprocess.run([KICAD_PY, own_py, "own", orig, d], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", env=env, timeout=1800)
            info = {}
            for line in (p.stdout or "").splitlines()[::-1]:
                try:
                    info = json.loads(line)
                    break
                except ValueError:
                    continue
            pro = info.get("ref_kicad_pro")
            r["gens"][x] = {"rc": p.returncode, "s": round(time.time() - t0, 1), "file": pro, "sha256": sha(pro),
                            "kicad_version": info.get("kicad_version"), "files": sorted(os.listdir(d)),
                            "stderr_tail": (p.stderr or "")[-400:]}
            if pro and os.path.exists(pro):
                pros[x] = pro
        r["condition1_bytes_equal"] = len(pros) == 2 and fn(pros["own_a"]) == fn(pros["own_b"])
        r["condition1_raw_bytes_equal"] = len(pros) == 2 and rb(pros["own_a"]) == rb(pros["own_b"])
        own = pros.get("own_a")
        k9pro, k9refill = os.path.join(a.k9, folder, "ref.kicad_pro"), os.path.join(a.k9, folder, "ref_refill.kicad_pro")
        r["k9_ref_pro_sha256"], r["k9_ref_refill_pro_sha256"] = sha(k9pro), sha(k9refill)
        if own:
            r["function_sha256"] = hashlib.sha256(fn(own)).hexdigest()
            r["bytes_equal_k9_ref_pro"] = fn(k9pro) is not None and fn(own) == fn(k9pro)
            r["raw_bytes_equal_k9_ref_pro"] = sha(own) == sha(k9pro) and sha(own) is not None
            r["bytes_equal_k9_ref_refill_pro"] = fn(k9refill) is not None and fn(own) == fn(k9refill)
            if os.path.exists(k9pro):
                r["json_differences_vs_k9_ref_pro"] = json_paths(json.loads(rb(own).decode("utf-8-sig")),
                                                                 json.loads(rb(k9pro).decode("utf-8-sig")))
            gc, oc = pro_classes(own), pcb_classes(orig)
            r["classes"] = {n: {"clearance": c["clearance"], "track_width": c["track_width"], "nets": len(c["nets"])}
                            for n, c in sorted(gc.items())}
            r["classes_vs_orig"] = compare(oc, gc, "orig", "own")
            r["classes_vs_k9_ref_pro"] = compare(pro_classes(k9pro), gc, "k9 ref.kicad_pro", "own") if os.path.exists(k9pro) else ["no k9 ref.kicad_pro"]
            try:
                ownpro.check_exclusions(own)
                r["drc_exclusions"] = "[] (accepted by ownpro.check_exclusions)"
            except ownpro.OwnProjectExclusions as e:
                r["drc_exclusions"] = "refused: %s" % e
        res["boards"][bid] = r
        with open(os.path.join(out, "OWNPRO_CHECK.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, sort_keys=True)
    res["end"] = time.strftime("%Y-%m-%d %H:%M:%S")
    res["all_condition1"] = all(r.get("condition1_bytes_equal") for r in res["boards"].values())
    res["all_bytes_equal_k9_ref_pro"] = all(r.get("bytes_equal_k9_ref_pro") for r in res["boards"].values())
    with open(os.path.join(out, "OWNPRO_CHECK.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    print(json.dumps({k: res[k] for k in ("kicad_cli_version", "all_condition1", "all_bytes_equal_k9_ref_pro")}))
    for bid, r in res["boards"].items():
        print("%s: gens %s; cond1 %s; = k9 ref.pro %s; json diff %s; = ref_refill.pro %s; classes vs k9 %s; excl %s" % (
            bid, [(g["rc"], g["s"], (g["sha256"] or "")[:12], g["kicad_version"]) for g in r["gens"].values()],
            r.get("condition1_bytes_equal"), r.get("bytes_equal_k9_ref_pro"), r.get("json_differences_vs_k9_ref_pro"),
            r.get("bytes_equal_k9_ref_refill_pro"), r.get("classes_vs_k9_ref_pro"), r.get("drc_exclusions")))
    return 0 if res["all_condition1"] and res["all_bytes_equal_k9_ref_pro"] else 1


if __name__ == "__main__":
    sys.exit(main())
