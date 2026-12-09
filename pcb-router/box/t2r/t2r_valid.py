#!/usr/bin/env python3
"""t2r_valid.py (G, T2R): read-only checks on T2R sets (smoke or full).
  validity line, every row (FABFLOOR_LEAKWL_FABLE.md 2): fab_floor_version 7, fab_inputs "landing",
    router_contract_checked true, judge not dirty (row code_dirty false; the tag's PACKAGE judge_git 839caa6);
  record guard: f.tau0 == 0.10 on both arms; band2 only on the on arm; set.json env PCBR_SEED0 == "1" and
    PCBR_F_TAU0 == "0.10" on both, PCBR_F_BAND2 == "1" only on the on arm;
  600 det-s cap: t_det_s <= 600; errors / crash / backstop per row; worker slot (box_meta.jsonl, else bench.log's kcfg/wN), done time
    (box_done_*.jsonl);
  --v2 <dir> ...: rejudge_l0.py outputs under L0's pack: rows, errors, fab_floor_version, all4 by evaluate_row of
    that tree (count only).
Usage: python3 t2r_valid.py --sets <off> <on> [<off> <on> ...] [--v2 <dir> ...] [--json out.json]"""
import argparse, glob, json, os, re

J839 = "839caa69bd8e5719842628798e5e3d45f886cac2"


def rows(d):
    """The set's rows, the last row of an id winning (bench.load_rows; a T2R rerun row is appended after its error row)."""
    out = {}
    p = os.path.join(d, "rows.jsonl")
    if os.path.exists(p):
        for ln in open(p, encoding="utf-8"):
            if ln.strip():
                r = json.loads(ln)
                out[r["id"]] = r
    return list(out.values())


def done_times(d):
    t = {}
    for p in glob.glob(os.path.join(d, "box_done_*.jsonl")):
        for ln in open(p, encoding="utf-8"):
            if ln.strip():
                r = json.loads(ln)
                t[r["id"]] = r.get("t")
    return t


def slot(d, bid):
    """The worker slot: box_meta.jsonl's (run_set and t2r_pool.py write it), else bench.log's kcfg/wN."""
    s = None
    try:
        for ln in open(os.path.join(d, "box_meta.jsonl"), encoding="utf-8"):
            if ln.strip():
                m = json.loads(ln)
                if m.get("id") == bid:
                    s = m.get("slot")
    except OSError:
        pass
    if s is not None:
        return s
    try:
        cmd = open(os.path.join(d, "boards", bid, "bench.log"), encoding="utf-8").read().split("\n", 1)[0]
        m = re.search(r"kcfg/w(\d+)/config", cmd)
        return int(m.group(1)) if m else None
    except OSError:
        return None


def check_set(d, on):
    sj = json.load(open(os.path.join(d, "set.json"), encoding="utf-8"))
    env = sj.get("env") or {}
    pkg = {}
    try:
        pkg = json.load(open(os.path.join(sj["code"], "PACKAGE.json"), encoding="utf-8"))
    except Exception:
        pass
    probs = []
    if env.get("PCBR_SEED0") != "1":
        probs.append("set env PCBR_SEED0 %r" % env.get("PCBR_SEED0"))
    if env.get("PCBR_F_TAU0") != "0.10":
        probs.append("set env PCBR_F_TAU0 %r" % env.get("PCBR_F_TAU0"))
    if on != (env.get("PCBR_F_BAND2") == "1") or (not on and "PCBR_F_BAND2" in env) or "PCBR_F_BAND2_P" in env:
        probs.append("set env BAND2 %r on=%s" % (env.get("PCBR_F_BAND2"), on))
    if pkg.get("judge_git") != J839:
        probs.append("tag judge_git %r" % pkg.get("judge_git"))
    dt = done_times(d)
    per, bad = [], []
    for r in rows(d):
        bid = r["id"]
        ff = r.get("fab_floor") if isinstance(r.get("fab_floor"), dict) else {}
        f = r.get("f") or {}
        v = {"id": bid, "slot": slot(d, bid), "done_t": dt.get(bid), "time_s": r.get("time_s"), "t_det_s": r.get("t_det_s"),
             "error": (str(r.get("error"))[:160] if r.get("error") else None), "crash": bool(r.get("crash")),
             "backstop": r.get("backstop") or [], "kept_gen": r.get("kept_gen"),
             "ffv": ff.get("fab_floor_version"), "fab_inputs": r.get("fab_inputs"),
             "rc_checked": r.get("router_contract_checked"), "code_dirty": r.get("code_dirty"),
             "tau0": f.get("tau0"), "band2": f.get("band2")}
        vb = []
        if not v["error"]:
            if v["ffv"] != 7: vb.append("ffv %r" % v["ffv"])
            if v["fab_inputs"] != "landing": vb.append("fab_inputs %r" % v["fab_inputs"])
            if v["rc_checked"] is not True: vb.append("router_contract_checked %r" % v["rc_checked"])
        if v["code_dirty"] is not False: vb.append("code_dirty %r" % v["code_dirty"])
        if v["tau0"] is None or abs(float(v["tau0"]) - 0.10) > 1e-12: vb.append("f.tau0 %r" % v["tau0"])
        if on != bool(v["band2"]): vb.append("f.band2 %r on=%s" % (v["band2"], on))
        if v["t_det_s"] is not None and float(v["t_det_s"]) > 600: vb.append("t_det_s %s > 600" % v["t_det_s"])
        v["problems"] = vb
        per.append(v)
        if vb:
            bad.append((bid, vb))
    return {"set": d, "on": on, "env": env, "rows": len(per), "errors": [p["id"] for p in per if p["error"]],
            "set_problems": probs, "row_problems": bad, "per_board": per}


def check_v2(d):
    rr = rows(d)
    ffv = {}
    for r in rr:
        ff = r.get("fab_floor") if isinstance(r.get("fab_floor"), dict) else {}
        k = ff.get("fab_floor_version")
        ffv[str(k)] = ffv.get(str(k), 0) + 1
    return {"dir": d, "rows": len(rr), "errors": [(r["id"], str(r.get("error"))[:200]) for r in rr if r.get("error")],
            "fab_floor_version": ffv, "done": os.path.exists(os.path.join(d, "DONE.json"))}


ap = argparse.ArgumentParser()
ap.add_argument("--sets", nargs="+", required=True)
ap.add_argument("--v2", nargs="*", default=[])
ap.add_argument("--json")
a = ap.parse_args()
res = {"sets": [], "v2": []}
for k, d in enumerate(a.sets):
    res["sets"].append(check_set(d, on=(k % 2 == 1)))
for d in a.v2:
    res["v2"].append(check_v2(d))
ok = True
for s in res["sets"]:
    print("== %s (%s arm): %d rows, errors %s" % (os.path.basename(s["set"]), "on" if s["on"] else "off", s["rows"], s["errors"]))
    print("   env %s" % {k: v for k, v in s["env"].items() if k.startswith("PCBR_")})
    print("   set problems: %s" % (s["set_problems"] or "none"))
    print("   rows with a validity / guard problem: %d %s" % (len(s["row_problems"]), s["row_problems"][:6]))
    for p in s["per_board"]:
        print("   %-34s slot %s done %s time_s %s t_det_s %s kept %s ffv %s inputs %s rc_checked %s dirty %s tau0 %s band2 %s err %s"
              % (p["id"][:34], p["slot"], p["done_t"], p["time_s"], p["t_det_s"], p["kept_gen"], p["ffv"], p["fab_inputs"],
                 p["rc_checked"], p["code_dirty"], p["tau0"], p["band2"], p["error"]))
    ok = ok and not s["set_problems"] and not s["row_problems"] and not s["errors"]
for v in res["v2"]:
    print("== v2 %s: rows %d, DONE %s, errors %s, fab_floor_version %s" % (v["dir"], v["rows"], v["done"], v["errors"][:4], v["fab_floor_version"]))
print("VALIDITY LINE + GUARDS:", "PASS" if ok else "FAIL")
if a.json:
    json.dump(res, open(a.json, "w", encoding="utf-8"), indent=1)
