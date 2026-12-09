"""Judge-lock identity test (owner G; coordinator 11-15). The runner's judge step (bench.augment in the run_set driver:
the PW judge extras = strict C2 + integrity, and fab_floor) takes the KiCad lock of the driver's environment; with
PCBR_KICAD_LOCK unset that is one lock for every driver on the box (runs/.kicad_lock_D), so the box runs one judge at a
time. The fix: each driver its own lock and its own KiCad config dir, a byte copy of the one the shared judge uses
(XDG_CONFIG_HOME=/root/pcbr/xdg/config; cache, data and state are empty there). This test redoes that judge step on
stored rows of a finished set, with the code tree that judged them, and compares.

  python3 lockid.py run <out> --code <tree> --sets <set dir>... --ids <file: "<set name> <id>" per line>
                        [--shared <file, same format>] [--jobs 5]
  python3 lockid.py one <out> --code <tree> --set <set dir> --id <id> --mode own|shared
  python3 lockid.py reread <out> [--sets-root /root/pcbr/data/runs/box]   (judge_x comparison redone from the files)

Per board, in a fresh process: the set's boards/<id> and judge/<id> are copied to <out>/<mode>/<set>/ (judge_x/ and
fab_floor/ left out, so they are rebuilt); the stored row (rows.jsonl) without the fields bench.augment writes goes
through bench.augment(row, <copy>/boards/<id>) of --code, with the set's set.json env applied as the driver applies it.
mode own: PCBR_KICAD_LOCK=<out>/locks/s<k>.lock, XDG_CONFIG_HOME / XDG_CACHE_HOME = <out>/kcfg/s<k>/ (config: byte copy
of /root/pcbr/xdg/config made at start; cache empty), k = the job slot, --jobs at once. mode shared (control):
PCBR_KICAD_LOCK unset and the box's XDG dirs, as the drivers run today (it waits for the live drivers' judges).
Compared with the stored set, time fields aside (keys with time / seconds / wall / elapsed / date / lock_wait, or ending
in _s) and the copy's root path written as the set's: (1) the bench row, every key; (2) the verdict
(bench.evaluate_row: c1 c2 c3 c5 all4 cause); (3) fab_floor/fab_floor.json; (4) every JSON under judge_x/.
Out: <out>/<mode>/results/<set>__<id>.json, <out>/CONFIG.txt (the config files and sha256 at start and end, source and
copies), <out>/LOCKID.md / .json.
"""
import argparse
import collections
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

AUG = {"h_unconnected", "h_vias", "h_wl_mm", "h_wl_center_mm", "h_drc_by_type", "h_drc_route_by_type", "h_drc_errors",
       "c3_wl_ref_field", "judge_x_version", "c2_strict_verdict", "c2_strict", "excess_strict_by_type", "c2_strict_detail",
       "c2_strict_error", "integrity", "integrity_ok", "integrity_error", "judge_x_s", "judge_x_error", "fab_floor_by_type",
       "fab_floor", "ours_min_track_nm", "human_min_track_nm", "finer_than_human", "fab_floor_error"}
TIME_KEY = re.compile(r"time|seconds|wall|elapsed|^date$|lock_wait|_s$|^t$|^t_", re.I)
SRC_CFG = "/root/pcbr/xdg/config"
BOX_XDG = {"XDG_CONFIG_HOME": "/root/pcbr/xdg/config", "XDG_CACHE_HOME": "/root/pcbr/xdg/cache",
           "XDG_DATA_HOME": "/root/pcbr/xdg/data", "XDG_STATE_HOME": "/root/pcbr/xdg/state"}
UNSET = ("PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN", "PCBR_NECKS", "PCBR_ROLES", "PCBR_BGA_MINVIA", "PCBR_BACKSTOP", "PCBR_H_RETRY",
         "PCBR_KICAD_LOCK", "PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tree_list(top):
    out = []
    for dp, dns, fns in os.walk(top):
        dns.sort()
        for fn in sorted(fns):
            p = os.path.join(dp, fn)
            out.append("%s %d %s" % (sha(p)[:16], os.path.getsize(p), os.path.relpath(p, top)))
    return out


def strip(x):
    if isinstance(x, dict):
        return {k: strip(v) for k, v in x.items() if not TIME_KEY.search(str(k))}
    if isinstance(x, list):
        return [strip(v) for v in x]
    return x


def diff(a, b, path="", unordered=False):
    """Paths where two JSON values differ (time keys already stripped). unordered (the judge_x JSONs): a list equal to
    the other as a multiset (the same entries in another order, e.g. KiCad's DRC violations) is no difference (fix
    11-15 after the independent check: 0601's two violations in swapped order had been counted as "other"); a list that
    differs as a multiset is compared position by position as before. Rows and fab_floor.json stay ordered."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a:
                out.append("%s/%s: only new" % (path, k))
            elif k not in b:
                out.append("%s/%s: only stored" % (path, k))
            else:
                out += diff(a[k], b[k], "%s/%s" % (path, k), unordered)
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        if unordered and a != b and multiset(a) == multiset(b):
            return []
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += diff(x, y, "%s[%d]" % (path, i), unordered)
        return out
    return [] if a == b else ["%s: stored %s | new %s" % (path, json.dumps(a)[:160], json.dumps(b)[:160])]


def multiset(xs):
    return collections.Counter(json.dumps(x, sort_keys=True) for x in xs)


def norm(x, frm, to):
    return json.loads(json.dumps(x).replace(frm, to))


def load_json(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def stored_row(setdir, bid):
    r = None
    with open(os.path.join(setdir, "rows.jsonl"), encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                x = json.loads(ln)
                if x["id"] == bid:
                    r = x
    return r


def judge_x_compare(res, setdir, root, bid):
    """judge_x JSONs of the stored set against the copy's (<root>/judge/<bid>/judge_x), lists compared as multisets;
    fills res: judge_x_files, judge_x_diff, judge_x_classes, drc_counts, identical, judged_identical."""
    jx = []
    xo, xn = os.path.join(setdir, "judge", bid, "judge_x"), os.path.join(root, "judge", bid, "judge_x")
    names = set()
    for top in (xo, xn):
        for dp, _, fns in os.walk(top):
            names |= {os.path.relpath(os.path.join(dp, f), top) for f in fns if f.endswith(".json")}
    for n in sorted(names):
        po, pn = load_json(os.path.join(xo, n)), load_json(os.path.join(xn, n))
        if (po is None) != (pn is None):
            jx.append("%s: only on one side" % n)
        elif po is not None:
            jx += ["%s %s" % (n, d) for d in diff(strip(po), strip(norm(pn, root, setdir)), unordered=True)]
    res["judge_x_files"] = len(names)
    res["judge_x_diff"] = jx
    # classes of judge_x differences: the side S0's board hashes (pcbr_side_counts ingests the board copies: zone fill
    # jitter), KiCad's choice of the item it names in an unconnected pair (description / pos / uuid of items[]), other
    cls = {}
    for d in jx:
        p = d.split(":", 1)[0]
        c = ("side S0 hash" if p.rstrip().endswith("_hash") else
             "DRC item named in a pair" if "drc.json" in p and re.search(r"/items\[\d+\]/(description|pos/[xy]|uuid)$", p.strip()) else "other")
        cls[c] = cls.get(c, 0) + 1
    res["judge_x_classes"] = cls
    cnt = {}
    for n in sorted(names):
        if os.path.basename(n) == "drc.json":
            def tally(x):
                if not x:
                    return None
                return {"violations": sorted("%s/%s" % (v.get("type"), v.get("severity")) for v in x.get("violations", [])),
                        "unconnected": len(x.get("unconnected_items", [])),
                        "unconnected_nets": sorted(sorted(i.get("description", "").split("[")[-1].split("]")[0] for i in v.get("items", []))[0]
                                                   if v.get("items") else "" for v in x.get("unconnected_items", [])),
                        "parity": len(x.get("schematic_parity", []))}
            to, tn = tally(load_json(os.path.join(xo, n))), tally(load_json(os.path.join(xn, n)))
            cnt[n] = "equal" if to == tn else {"stored": to, "new": tn}
    res["drc_counts"] = cnt
    res["identical"] = not (res["row_diff"] or res["verdict_diff"] or (res["fab_diff"] and res["fab_diff"] != "both absent") or jx)
    res["judged_identical"] = (not (res["row_diff"] or res["verdict_diff"] or (res["fab_diff"] and res["fab_diff"] != "both absent"))
                               and not cls.get("other") and all(v == "equal" for v in cnt.values()))
    return res


def cmd_one(a):
    setdir = os.path.abspath(a.set)
    sname = os.path.basename(setdir)
    root = os.path.join(a.out, a.mode, sname)
    wd, jd = os.path.join(root, "boards", a.id), os.path.join(root, "judge", a.id)
    for d in (wd, jd):
        if os.path.isdir(d):
            shutil.rmtree(d)
    shutil.copytree(os.path.join(setdir, "boards", a.id), wd)
    shutil.copytree(os.path.join(setdir, "judge", a.id), jd, ignore=shutil.ignore_patterns("judge_x", "fab_floor"))
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    sys.path.insert(0, os.path.join(a.code, "harness"))
    import bench
    assert os.path.abspath(bench.judge_dir(wd)) == os.path.abspath(jd), (bench.judge_dir(wd), jd)
    cfg = load_json(os.path.join(setdir, "set.json")) or {}
    os.environ.update(cfg.get("env") or {})   # as run_set's driver: --env reaches the judge step
    st = stored_row(setdir, a.id)
    new = {k: v for k, v in st.items() if k not in AUG}
    t0 = time.time()
    bench.augment(new, wd)
    secs = round(time.time() - t0, 1)
    with open(os.path.join(wd, "row_lockid.json"), "w", encoding="utf-8") as f:
        json.dump(new, f, indent=1)
    newn = norm(new, root, setdir)
    res = {"set": sname, "id": a.id, "mode": a.mode, "augment_s": secs,
           "env": {k: os.environ.get(k) for k in ("PCBR_KICAD_LOCK", "XDG_CONFIG_HOME", "XDG_CACHE_HOME")},
           "row_diff": diff(strip(st), strip(newn))}
    hs_old, hs_new = bench.human_stats(os.path.join(setdir, "boards", a.id)) or {}, bench.human_stats(wd) or {}
    ks = ("c1", "c2", "c3", "c5", "all4", "cause")
    eo, en = bench.evaluate_row(st, human=hs_old), bench.evaluate_row(newn, human=hs_new)
    res["verdict_stored"] = {k: eo.get(k) for k in ks}
    res["verdict_new"] = {k: en.get(k) for k in ks}
    res["verdict_diff"] = [k for k in ks if eo.get(k) != en.get(k)]
    fo = load_json(os.path.join(setdir, "judge", a.id, "fab_floor", "fab_floor.json"))
    fn = load_json(os.path.join(jd, "fab_floor", "fab_floor.json"))
    res["fab_diff"] = ("both absent" if fo is None and fn is None else
                       ["fab_floor.json only on one side"] if (fo is None) != (fn is None) else
                       diff(strip(fo), strip(norm(fn, root, setdir))))
    judge_x_compare(res, setdir, root, a.id)
    os.makedirs(os.path.join(a.out, a.mode, "results"), exist_ok=True)
    with open(os.path.join(a.out, a.mode, "results", "%s__%s.json" % (sname, a.id)), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print("LOCKID " + json.dumps({k: res[k] for k in ("set", "id", "mode", "identical", "augment_s")}), flush=True)
    return 0


def cmd_run(a):
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    sets = {os.path.basename(os.path.abspath(s)): os.path.abspath(s) for s in a.sets}

    def read_ids(p):
        # "<set name> <id>": the id may hold spaces (0021_..._RPi PWM Fan interface)
        return [tuple(x.rstrip("\r\n").split(" ", 1)) for x in open(p, encoding="utf-8") if x.strip()] if p else []
    own, shared = read_ids(a.ids), read_ids(a.shared)
    cfg_log = ["source %s at start:" % SRC_CFG] + ["  " + x for x in tree_list(SRC_CFG)]
    for k in range(a.jobs):
        kc = os.path.join(out, "kcfg", "s%d" % k)
        shutil.copytree(SRC_CFG, os.path.join(kc, "config"))
        os.makedirs(os.path.join(kc, "cache"), exist_ok=True)
        cfg_log += ["copy s%d at start:" % k] + ["  " + x for x in tree_list(os.path.join(kc, "config"))]
    os.makedirs(os.path.join(out, "locks"), exist_ok=True)
    os.makedirs(os.path.join(out, "logs"), exist_ok=True)
    slots, lock = list(range(a.jobs)), threading.Lock()
    base = {k: v for k, v in os.environ.items() if k not in UNSET}
    base.update(BOX_XDG)
    base.update({"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})

    def go(item, mode):
        sname, bid = item
        env = dict(base)
        k = None
        if mode == "own":
            with lock:
                k = slots.pop()
            kc = os.path.join(out, "kcfg", "s%d" % k)
            env.update({"PCBR_KICAD_LOCK": os.path.join(out, "locks", "s%d.lock" % k),
                        "XDG_CONFIG_HOME": os.path.join(kc, "config"), "XDG_CACHE_HOME": os.path.join(kc, "cache")})
        try:
            cmd = [sys.executable, os.path.abspath(__file__), "one", out, "--code", a.code, "--set", sets[sname],
                   "--id", bid, "--mode", mode]
            t0 = time.time()
            with open(os.path.join(out, "logs", "%s_%s__%s.log" % (mode, sname, bid)), "w", encoding="utf-8") as lf:
                rc = subprocess.run(cmd, env=env, stdout=lf, stderr=subprocess.STDOUT, timeout=3600).returncode
            with lock:
                with open(os.path.join(out, "runs.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps({"mode": mode, "set": sname, "id": bid, "rc": rc, "slot": k,
                                        "wall_s": round(time.time() - t0, 1), "load1": os.getloadavg()[0]}) + "\n")
        finally:
            if k is not None:
                with lock:
                    slots.append(k)

    def shared_all():
        for it in shared:
            go(it, "shared")
    th = threading.Thread(target=shared_all)
    th.start()
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as ex:
        list(ex.map(lambda it: go(it, "own"), own))
    th.join()
    cfg_log += ["source %s at end:" % SRC_CFG] + ["  " + x for x in tree_list(SRC_CFG)]
    for k in range(a.jobs):
        cfg_log += ["copy s%d at end:" % k] + ["  " + x for x in tree_list(os.path.join(out, "kcfg", "s%d" % k, "config"))]
    with open(os.path.join(out, "CONFIG.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(cfg_log) + "\n")
    return readout(out, a.code, a.jobs, own, shared)


def cmd_reread(a):
    """The judge_x comparison redone from the files a finished run left (no judging): every results JSON's judge_x
    fields recomputed with the current rule (multiset lists), the old results kept as results_v1/, then the read-out.
    The stored set is <sets root>/<set>; the copy is <out>/<mode>/<set>."""
    out = a.out
    own = [tuple(x.rstrip("\r\n").split(" ", 1)) for x in open(os.path.join(out, "ids.txt"), encoding="utf-8") if x.strip()]
    shared = ([tuple(x.rstrip("\r\n").split(" ", 1)) for x in open(os.path.join(out, "shared.txt"), encoding="utf-8") if x.strip()]
              if os.path.exists(os.path.join(out, "shared.txt")) else [])
    for mode, items in (("own", own), ("shared", shared)):
        rd = os.path.join(out, mode, "results")
        if os.path.isdir(rd) and not os.path.exists(os.path.join(out, mode, "results_v1")):
            shutil.copytree(rd, os.path.join(out, mode, "results_v1"))
        for sname, bid in items:
            p = os.path.join(rd, "%s__%s.json" % (sname, bid))
            r = load_json(p)
            if r is None:
                continue
            judge_x_compare(r, os.path.join(a.sets_root, sname), os.path.join(out, mode, sname), bid)
            r["reread"] = "judge_x recomputed 11-15 (multiset lists)"
            with open(p, "w", encoding="utf-8") as f:
                json.dump(r, f, indent=1)
    old = load_json(os.path.join(out, "LOCKID.json")) or {}
    for n in ("LOCKID.md", "LOCKID.json"):
        if os.path.exists(os.path.join(out, n)) and not os.path.exists(os.path.join(out, n.replace(".", "_v1."))):
            shutil.copyfile(os.path.join(out, n), os.path.join(out, n.replace(".", "_v1.")))
    return readout(out, old.get("code") or a.code, a.jobs, own, shared)


def readout(out, code, jobs, own, shared):
    res = {"code": code, "own": [], "shared": []}
    for mode, items in (("own", own), ("shared", shared)):
        for sname, bid in items:
            r = load_json(os.path.join(out, mode, "results", "%s__%s.json" % (sname, bid))) or {"set": sname, "id": bid, "identical": None}
            res[mode].append(r)
    n_own = sum(1 for r in res["own"] if r.get("identical"))
    n_sh = sum(1 for r in res["shared"] if r.get("identical"))
    j_own = sum(1 for r in res["own"] if r.get("judged_identical"))
    j_sh = sum(1 for r in res["shared"] if r.get("judged_identical"))
    res["verdict"] = ("ALL IDENTICAL" if n_own == len(own) and n_sh == len(shared) else
                      "JUDGED IDENTICAL (bench row, verdict, fab_floor.json, DRC counts); judge_x scratch differs only in the "
                      "side S0 hashes / the DRC item named in a pair" if j_own == len(own) and j_sh == len(shared) else "DIFFERENCES")
    md = ["# Judge-lock identity test (bench.augment: judge extras + fab_floor, on stored rows)", "",
          "code %s; own: %d jobs at once, each its own lock and a byte copy of %s; shared: the box's lock and XDG "
          "(control); judge_x lists compared as multisets" % (code, jobs, SRC_CFG), "",
          "**%s**: own %d of %d byte-identical, %d of %d judged identical; shared %d of %d byte-identical, %d of %d judged "
          "identical." % (res["verdict"], n_own, len(own), j_own, len(own), n_sh, len(shared), j_sh, len(shared)), "",
          "| mode | set | board | identical | judged identical | row fields differing | verdict fields differing | fab_floor.json | DRC counts | judge_x JSONs (differing / files; classes) | stored verdict (all4, cause) | augment s |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for mode in ("own", "shared"):
        for r in res[mode]:
            fd = r.get("fab_diff")
            dc = r.get("drc_counts") or {}
            md.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s / %s; %s | %s, %s | %s |" % (
                mode, r.get("set"), r.get("id"), r.get("identical"), r.get("judged_identical"), len(r.get("row_diff") or []),
                ",".join(r.get("verdict_diff") or []) or "-",
                fd if isinstance(fd, str) else ("equal" if not fd else "%d differ" % len(fd)),
                "equal" if all(v == "equal" for v in dc.values()) else "DIFFER",
                len(r.get("judge_x_diff") or []), r.get("judge_x_files"), json.dumps(r.get("judge_x_classes") or {}),
                (r.get("verdict_stored") or {}).get("all4"), (r.get("verdict_stored") or {}).get("cause"), r.get("augment_s")))
    md += ["", "Differences (first 10 per board):"]
    for mode in ("own", "shared"):
        for r in res[mode]:
            ds = (r.get("row_diff") or []) + ["verdict " + x for x in (r.get("verdict_diff") or [])] + \
                 (["fab " + x for x in r["fab_diff"]] if isinstance(r.get("fab_diff"), list) else []) + \
                 ["judge_x " + x for x in (r.get("judge_x_diff") or [])]
            for d in ds[:10]:
                md.append("- %s %s %s: %s" % (mode, r.get("set"), r.get("id"), d))
    with open(os.path.join(out, "LOCKID.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(out, "LOCKID.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("run", "one", "reread"))
    ap.add_argument("out")
    ap.add_argument("--code", default="")
    ap.add_argument("--sets-root", default="/root/pcbr/data/runs/box")
    ap.add_argument("--sets", nargs="+")
    ap.add_argument("--ids")
    ap.add_argument("--shared")
    ap.add_argument("--jobs", type=int, default=5)
    ap.add_argument("--set")
    ap.add_argument("--id")
    ap.add_argument("--mode", dest="m", choices=("own", "shared"))
    a = ap.parse_args(argv)
    a.out = os.path.abspath(a.out)
    a.code = os.path.abspath(a.code) if a.code else ""
    if a.mode == "reread":
        return cmd_reread(a)
    if not a.code:
        ap.error("--code is required for run / one")
    if a.mode == "one":
        a.mode = a.m
        return cmd_one(a)
    return cmd_run(a)


if __name__ == "__main__":
    raise SystemExit(main())
