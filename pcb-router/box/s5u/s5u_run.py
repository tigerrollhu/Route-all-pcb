"""s5u_run.py (D, 11-16): the box runs of the S5 clock fix (design/S5_CLOCK_FIX.md section 6). U1 = --mode count on
tag T1, U2 = --mode charge on tag T2. `pcbr opt` replays only, no KiCad; read-only on the stored sets; deletes nothing.
Label of every output: "S5 clock fix test: interim identity + H15 diagnostic; not a gate row". Enters no table.

  python3 -I s5u_run.py --mode count|charge --pcbr <tag exe> --gate-pcbr <9c73490 exe> --code <tag code dir>
      --route-gate <judge box/route_gate.py> --out <new dir> --cores 2-17
      --iset PW=<set dir> --iset RI=<set dir> --iset RIfl=<set dir> [--ids PW=<file of board ids>]
      --h15-i <RIfl set dir> --h15-m <RMfl set dir> [--need RI,RIfl,PW]

Cells (section 6):
  identity  one per board a set lists (its --ids file, else every id of its rows.jsonl) with a baseline S5
            (pipeline.json's `pcbr opt <board> <wd>/detail.routes <wd>/opt.routes --time-limit x` call, as h15x_a.py's
            s5_entry), detail.routes and S5's own output. A board in several sets takes the last --iset that holds
            those (RIfl after RI: H15 and the reruns from RIfl). The sets in --need (default RI, RIfl, PW: section 2.1)
            must be given, and a listed board with no S5 input in any set stops the run before it starts: nothing is
            skipped silently (code check F3).
  BX        RMfl's S5 board file, RIfl's H15 detail.routes, RIfl's --time-limit (H15X's B-X).
  BM        RMfl's S5 board file, RMfl's H15 detail.routes, RMfl's --time-limit (merged's own S5 input).
Reference of an identity cell: S5's stored output when its set ran on the gate exe (set.json pcbr_sha256 = sha256 of
--gate-pcbr): opt_s5.routes where the S6 repair loop replaced opt.routes, else opt.routes; a board whose S5 failed
(pipeline.json opt_fallback) has none. Else a replay of the same input with --gate-pcbr, PCBR_S5UNITS and PCBR_CHKUNITS
unset (job "ref").
Env of a cell (as h15x_b.py): this env + the set's set.json env, judge variables dropped (the tag's ingest.JUDGE_ENV /
JUDGE_ENV_WORDS), OMP / OPENBLAS threads 1, PCBR_LAMBDA_NM = "%.0f" % pipeline.json lambda_nm, then
  count: PCBR_CHKUNITS=1 PCBR_S5UNITS=count     charge: PCBR_CHKUNITS=1 PCBR_S5UNITS=1     ref: neither.
Each job: its inputs copied into its own dir (sha256 kept), `taskset -c <core> <exe> opt board.pcbr detail.routes
opt.routes --time-limit <stored string>`, timeout 4 x limit + 60 s, one core per job, longest first (H15 first).
Compare: route_gate.norm_routes (the `same` filter; the job dir / the stored work dir -> <WD>).

Lines (fixed in S5_CLOCK_FIX.md section 6 before any run):
  U1 PASS: every identity cell whose reference ends with backstop 0 equals it under `same`; every new job's STAT
     seconds_units has chk=1 (identity, excluded ones included, BX, BM), rc 0 or 1. Cells whose reference ends with
     backstop != 0 are listed (wall-bound, never identical). A missing input, reference or output is a FAIL. Then
     s5u_rule.py reads U.json.
  U2 identity PASS: every identity cell (reference backstop 0) equals its reference under `same`, chk=1, charged 0
     (printed to 1e-6 s) and first_charge "-" (no gate ever saw a charge).
  U2 H15 PASS: BX and BM end with rc 0 or 1, STAT backstop 0, chk=1 and charged > 0.
Out: <out>/U.json, <out>/U.md; last stdout lines "S5U_<U1|U2>_... PASS|FAIL".
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time

LABEL = "S5 clock fix test: interim identity + H15 diagnostic; not a gate row"
H15 = "H15_olimex-imx8mp-som-rev-b"
S5_BACKSTOP = 4.0


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def jl(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load():
    try:
        return open("/proc/loadavg").read().split()[:3]
    except OSError:
        return None


def fnum(x):
    try:
        return float(str(x).split()[0])
    except (TypeError, ValueError, IndexError):
        return None


def stats(p):
    st = {}
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for ln in f:
                if ln.startswith("STAT "):
                    t = ln.rstrip("\n").split(" ", 2)
                    st[t[1]] = t[2] if len(t) > 2 else ""
    except OSError:
        return None
    return st


def parse_units(v):
    """STAT seconds_units -> dict: excess_s, the k=v fields, cand {f: [seg, via]} (opt/topo.rs units_stat)."""
    if v is None:
        return None
    t = v.split(",")
    out = {"excess_s": fnum(t[0]), "cand": {}}
    for kv in t[1:]:
        k, _, x = kv.partition("=")
        if k.startswith("x") and k[1:].isdigit():
            a, _, b = x.partition("/")
            out["cand"][int(k[1:])] = [int(a), int(b)]
        else:
            out[k] = x
    return out


def s5_entry(pj, wd):
    """The baseline S5 call in pipeline.json's log (h15x_a.py's rule): the board's own dir, not cand/<gen>, not rep<k>."""
    hit = None
    bid = os.path.basename(os.path.normpath(wd))
    for e in (pj or {}).get("log") or []:
        c = e.get("cmd") or []
        if (len(c) >= 5 and c[1] == "opt" and os.path.basename(c[3]) == "detail.routes" and os.path.basename(c[4]) == "opt.routes"
                and os.path.dirname(c[3]) == os.path.dirname(c[4]) and os.path.basename(os.path.dirname(c[4])) == bid
                and os.path.basename(os.path.dirname(os.path.dirname(c[4]))) == "boards"):
            hit = e
    if not hit:
        return None
    c = hit["cmd"]
    return {"board_file": c[2], "time_limit": c[c.index("--time-limit") + 1] if "--time-limit" in c else None,
            "s": hit.get("s"), "rc": hit.get("rc")}


def cores(spec):
    out = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("count", "charge"), required=True)
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--gate-pcbr", required=True)
    ap.add_argument("--code", required=True)
    ap.add_argument("--route-gate", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cores", default="2-17")
    ap.add_argument("--iset", action="append", default=[], help="LABEL=<set dir>, in order (a later set wins a board)")
    ap.add_argument("--ids", action="append", default=[], help="LABEL=<file>: only these boards of that set")
    ap.add_argument("--h15-i", required=True)
    ap.add_argument("--h15-m", required=True)
    ap.add_argument("--need", default="RI,RIfl,PW", help="identity set labels that must be given (section 2.1: arm I and PW)")
    a = ap.parse_args()
    run = "U1" if a.mode == "count" else "U2"
    sys.path.insert(0, os.path.dirname(os.path.abspath(a.route_gate)))
    import route_gate as rg  # norm_routes: the `same` filter, not edited
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    import ingest  # the tag's JUDGE_ENV / JUDGE_ENV_WORDS
    os.makedirs(a.out)
    probs = []
    res = {"label": LABEL, "run": run, "mode": a.mode, "pcbr": a.pcbr, "pcbr_sha256": sha(a.pcbr), "gate_pcbr": a.gate_pcbr,
           "gate_pcbr_sha256": sha(a.gate_pcbr), "route_gate": os.path.realpath(a.route_gate), "route_gate_sha256": sha(a.route_gate),
           "cores": a.cores, "load_start": load(), "t_start": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if res["pcbr_sha256"] == res["gate_pcbr_sha256"]:
        probs.append("--pcbr is the gate exe")
    ids = {}
    for s in a.ids:
        k, _, p = s.partition("=")
        with open(p, encoding="utf-8") as f:
            ids[k] = {x.strip() for x in f if x.strip()}
    base = dict(os.environ)

    def env_of(set_env, lam, mode):
        env = dict(base)
        env.update(set_env or {})
        for k in list(env):
            ku = k.upper()
            if ku in ingest.JUDGE_ENV or (any(w in ku for w in ingest.JUDGE_ENV_WORDS) and ku not in ("PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN")):
                del env[k]
        env.pop("PCBR_S5UNITS", None)
        env.pop("PCBR_CHKUNITS", None)
        env["OPENBLAS_NUM_THREADS"], env["OMP_NUM_THREADS"] = "1", "1"
        env["PCBR_LAMBDA_NM"] = "%.0f" % float(lam)
        if mode == "count":
            env.update(PCBR_CHKUNITS="1", PCBR_S5UNITS="count")
        elif mode == "charge":
            env.update(PCBR_CHKUNITS="1", PCBR_S5UNITS="1")
        return env

    # sets
    sets = {}
    for s in a.iset:
        k, _, d = s.partition("=")
        sj = jl(os.path.join(d, "set.json")) or {}
        sets[k] = {"dir": d, "env": sj.get("env") or {}, "pcbr_sha256": sj.get("pcbr_sha256"), "code": sj.get("code")}
        sets[k]["stored_ref"] = sj.get("pcbr_sha256") == res["gate_pcbr_sha256"]
    res["sets"] = sets

    # cells. No board is skipped silently (code check F3): every board a set lists (its --ids file, else its rows.jsonl)
    # must give a cell from that set or from a later one, else the run does not start.
    for k in [x for x in a.need.split(",") if x]:
        if k not in sets:
            probs.append("identity set %s not given (--iset %s=...): section 2.1 needs it" % (k, k))
    cells, want, why = {}, {}, {}
    for k, sd in sets.items():
        bdir = os.path.join(sd["dir"], "boards")
        if k in ids:
            listed = set(ids[k])
        else:
            listed = set()
            rp = os.path.join(sd["dir"], "rows.jsonl")
            if os.path.exists(rp):
                with open(rp, encoding="utf-8") as f:
                    listed = {json.loads(ln)["id"] for ln in f if ln.strip()}
            if not listed:
                probs.append("set %s: no rows.jsonl rows and no --ids file" % k)
        for bid in sorted(listed):
            want.setdefault(bid, []).append(k)
            wd = os.path.join(bdir, bid)
            pj = jl(os.path.join(wd, "pipeline.json"))
            e = s5_entry(pj, wd)
            # the reference is S5's own output: opt_s5.routes where the S6 repair loop replaced opt.routes
            # (pipeline.py run_repair); none where S5 failed and detail.routes was signed off (meta opt_fallback)
            ref = os.path.join(wd, "opt_s5.routes") if os.path.exists(os.path.join(wd, "opt_s5.routes")) else os.path.join(wd, "opt.routes")
            miss = [n for n, ok in (("baseline S5 call in pipeline.json", e), ("detail.routes", os.path.exists(os.path.join(wd, "detail.routes"))),
                                    ("S5 output", os.path.exists(ref)), ("S5 ran (no opt_fallback)", not (pj or {}).get("opt_fallback")))
                    if not ok]
            if miss:
                why.setdefault(bid, []).append("%s: no %s" % (k, ", no ".join(miss)))
                continue
            cells[bid] = {"kind": "identity", "set": k, "id": bid, "wd": wd, "board_file": e["board_file"],
                          "routes": os.path.join(wd, "detail.routes"), "time_limit": e["time_limit"], "lambda_nm": (pj or {}).get("lambda_nm"),
                          "set_env": sd["env"], "stored_ref": sd["stored_ref"], "stored_s": e["s"], "ref_file": ref,
                          "stored_stat": stats(ref)}
    for bid in sorted(want):
        if bid not in cells:
            probs.append("board %s (listed by %s) has no S5 input: %s" % (bid, ", ".join(want[bid]), "; ".join(why.get(bid, []))))
    res["listed_boards"] = len(want)
    for name, sdir, rdir in (("BX", a.h15_m, a.h15_i), ("BM", a.h15_m, a.h15_m)):
        wb, wr = os.path.join(sdir, "boards", H15), os.path.join(rdir, "boards", H15)
        eb, er = s5_entry(jl(os.path.join(wb, "pipeline.json")), wb), s5_entry(jl(os.path.join(wr, "pipeline.json")), wr)
        sjr = jl(os.path.join(rdir, "set.json")) or {}
        if not eb or not er:
            probs.append("%s: no stored S5 call in %s or %s" % (name, wb, wr))
            continue
        cells[name] = {"kind": name, "set": name, "id": H15, "wd": wr, "board_file": eb["board_file"],
                       "routes": os.path.join(wr, "detail.routes"), "time_limit": er["time_limit"],
                       "lambda_nm": (jl(os.path.join(wr, "pipeline.json")) or {}).get("lambda_nm"), "set_env": sjr.get("env") or {},
                       "stored_ref": None, "stored_s": None, "ref_file": None, "stored_stat": None}
    for c in cells.values():
        if c["lambda_nm"] is None:
            probs.append("%s %s: pipeline.json has no lambda_nm" % (c["set"], c["id"]))
        if fnum(c["time_limit"]) is None:
            probs.append("%s %s: no --time-limit in the stored S5 call" % (c["set"], c["id"]))
    for k in ("RI", "RIfl"):
        if k in sets and not sets[k]["stored_ref"]:
            probs.append("set %s did not run on --gate-pcbr (set.json pcbr_sha256 %s)" % (k, str(sets[k]["pcbr_sha256"])[:16]))
    if not any(c["kind"] == "identity" for c in cells.values()):
        probs.append("no identity cell")
    res["problems"] = probs

    jobs = []
    if not probs:
        for key, c in cells.items():
            for role in (("new",) if c["stored_ref"] is not False else ("new", "ref")):
                d = os.path.join(a.out, "cells", c["set"] if c["kind"] != "identity" else "%s__%s" % (c["set"], c["id"]), role)
                os.makedirs(d)
                shutil.copy2(c["board_file"], os.path.join(d, "board.pcbr"))
                shutil.copy2(c["routes"], os.path.join(d, "detail.routes"))
                exe = a.pcbr if role == "new" else a.gate_pcbr
                env = env_of(c["set_env"], c["lambda_nm"], a.mode if role == "new" else "ref")
                tl = fnum(c["time_limit"])
                exp = (S5_BACKSTOP * tl) if c["kind"] != "identity" else (fnum(c["stored_s"]) or tl)
                jobs.append({"cell": key, "role": role, "dir": d, "exe": exe, "env": env, "tl": tl, "tl_s": c["time_limit"], "expect": exp,
                             "inputs": {"board_from": c["board_file"], "board_sha256": sha(os.path.join(d, "board.pcbr")),
                                        "board_src_sha256": sha(c["board_file"]), "routes_from": c["routes"],
                                        "routes_sha256": sha(os.path.join(d, "detail.routes"))},
                             "env_pcbr": {k: v for k, v in sorted(env.items()) if k.startswith("PCBR_") or k.endswith("_NUM_THREADS")}})
        for j in jobs:
            if j["inputs"]["board_sha256"] != j["inputs"]["board_src_sha256"]:
                probs.append("%s %s: board copy differs from its source" % (j["cell"], j["role"]))
        # H15's cells first, then the longest
        jobs.sort(key=lambda j: (cells[j["cell"]]["id"] != H15, -(j["expect"] or 0)))
    ts = shutil.which("taskset")
    if not ts:
        probs.append("no taskset")
    lock = threading.Lock()
    free = queue.Queue()
    for c in cores(a.cores):
        free.put(c)

    def run_job(j):
        core = free.get()
        try:
            cmd = [ts, "-c", str(core), j["exe"], "opt", os.path.join(j["dir"], "board.pcbr"), os.path.join(j["dir"], "detail.routes"),
                   os.path.join(j["dir"], "opt.routes"), "--time-limit", j["tl_s"]]
            j.update(cmd=cmd, core=core, load_before=load(), t_start=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            t0 = time.time()
            with open(os.path.join(j["dir"], "stdout.txt"), "w") as fo, open(os.path.join(j["dir"], "stderr.txt"), "w") as fe:
                try:
                    j["rc"] = subprocess.run(cmd, stdout=fo, stderr=fe, env=j["env"], cwd=j["dir"], timeout=j["tl"] * S5_BACKSTOP + 60).returncode
                except subprocess.TimeoutExpired:
                    j["rc"] = "timeout"
            j.update(wall_s=round(time.time() - t0, 2), load_after=load(), t_end=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            st = stats(os.path.join(j["dir"], "opt.routes"))
            j["stat"] = st
            j["units"] = parse_units((st or {}).get("seconds_units"))
            with lock:
                print("%s %s %s core %d rc %s wall %s backstop %s units %s" % (run, j["cell"], j["role"], core, j["rc"], j["wall_s"],
                      (st or {}).get("backstop"), (st or {}).get("seconds_units", "-")[:80]), flush=True)
        finally:
            free.put(core)
        return j

    if not probs:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(cores(a.cores))) as ex:
            list(ex.map(run_job, jobs))

    # read-out
    bs0 = lambda st: st is not None and str(st.get("backstop", "")).strip() in ("0", "0.0")  # noqa: E731
    by = {}
    for j in jobs:
        by.setdefault(j["cell"], {})[j["role"]] = j
    out_cells, fails = {}, list(probs)
    for key, c in cells.items():
        jn, jr = by.get(key, {}).get("new"), by.get(key, {}).get("ref")
        if c["stored_ref"] is False:
            ref_path, ref_sub, ref_stat = (os.path.join(jr["dir"], "opt.routes"), jr["dir"], jr.get("stat")) if jr else (None, None, None)
        else:
            ref_path, ref_sub, ref_stat = c["ref_file"], c["wd"], c["stored_stat"]
        o = {k: c[k] for k in ("kind", "set", "id", "time_limit", "lambda_nm", "stored_ref", "board_file", "routes", "ref_file")}
        o["wscale"] = fnum(((jn or {}).get("env") or {}).get("PCBR_OPT_WORKSCALE")) or 1.0
        if jn:
            st = jn.get("stat") or {}
            o.update(rc=jn.get("rc"), wall_s=jn.get("wall_s"), core=jn.get("core"), backstop=st.get("backstop"), seconds=fnum(st.get("seconds")),
                     seconds_work=fnum(st.get("seconds_work")), units=jn.get("units"), inputs=jn["inputs"], env_pcbr=jn["env_pcbr"],
                     work_counts={x: fnum(st.get(x)) for x in ("work_seg_checks", "work_via_checks", "work_astar_pops")},
                     log=[st[k] for k in sorted(st, key=lambda s: (len(s), s)) if k.startswith("log") and k[3:].isdigit()])
            o["r"] = (o["seconds"] / jn["tl"]) if (o["seconds"] is not None and jn["tl"]) else None
        if jr:
            o["ref_job"] = {k: jr.get(k) for k in ("rc", "wall_s", "core", "inputs")}
        u = o.get("units") or {}
        ok_run = bool(jn) and jn.get("rc") in (0, 1) and jn.get("stat") is not None
        if c["kind"] == "identity":
            o["ref_backstop"] = (ref_stat or {}).get("backstop")
            if not ok_run or not ref_path or not os.path.exists(ref_path):
                o["verdict"] = "missing"
                fails.append("%s %s: missing (new rc %s, reference %s)" % (c["set"], c["id"], (jn or {}).get("rc"), ref_path))
            elif not bs0(ref_stat):
                # held to chk=1 like every cell (code check F6): its units enter section 4's E_I
                o["verdict"] = "excluded: reference backstop %s" % o["ref_backstop"]
                if u.get("chk") != "1":
                    o["verdict"] += ", but chk is not 1"
                    fails.append("%s %s: excluded cell without chk=1" % (c["set"], c["id"]))
            else:
                same = rg.norm_routes(os.path.join(jn["dir"], "opt.routes"), [(jn["dir"], "<WD>")]) == rg.norm_routes(ref_path, [(ref_sub, "<WD>")])
                o["same"] = same
                if not same:
                    la = rg.norm_routes(os.path.join(jn["dir"], "opt.routes"), [(jn["dir"], "<WD>")])
                    lb = rg.norm_routes(ref_path, [(ref_sub, "<WD>")])
                    k = next((i for i, (x, y) in enumerate(zip(la, lb)) if x != y), min(len(la), len(lb)))
                    o["first_diff"] = {"line": k + 1, "new": (la[k] if k < len(la) else "(end)")[:200], "ref": (lb[k] if k < len(lb) else "(end)")[:200]}
                # U2: no charge ever reached a gate (first_charge "-", the exact test) and none at the end (code check F7)
                good = same and u.get("chk") == "1" and (a.mode == "count" or (fnum(u.get("charged")) == 0.0 and u.get("first_charge") == "-"))
                o["verdict"] = "identical" if good else ("MOVED" if not same else "identical, but chk / charged / first_charge fails")
                if not good:
                    fails.append("%s %s: %s" % (c["set"], c["id"], o["verdict"]))
        else:
            if a.mode == "count":
                good = ok_run and u.get("chk") == "1"
            else:
                good = ok_run and bs0(jn.get("stat")) and u.get("chk") == "1" and (fnum(u.get("charged")) or 0.0) > 0.0
            o["verdict"] = "pass" if good else "FAIL"
            if not good:
                fails.append("%s: rc %s backstop %s chk %s charged %s" % (key, (jn or {}).get("rc"), o.get("backstop"), u.get("chk"), u.get("charged")))
        out_cells[key] = o
    res["cells"] = out_cells
    ident = [o for o in out_cells.values() if o["kind"] == "identity"]
    res["count"] = {"identity": len(ident), "identical": sum(o["verdict"] == "identical" for o in ident),
                    "excluded": sorted("%s %s" % (o["set"], o["id"]) for o in ident if o["verdict"].startswith("excluded")),
                    "moved_or_failed": sorted("%s %s" % (o["set"], o["id"]) for o in ident if o["verdict"] not in ("identical",) and not o["verdict"].startswith("excluded"))}
    res["fails"] = fails
    if run == "U1":
        res["verdict"] = "PASS" if not fails else "FAIL"
        lines = ["S5U_U1_VERDICT " + res["verdict"]]
    else:
        idf = [f for f in fails if not f.startswith(("BX", "BM"))]
        h15f = [f for f in fails if f.startswith(("BX", "BM"))]
        res["verdict_identity"] = "PASS" if not idf else "FAIL"
        res["verdict_h15"] = "PASS" if (not h15f and not probs and "BX" in out_cells and "BM" in out_cells) else "FAIL"
        res["verdict"] = "PASS" if res["verdict_identity"] == res["verdict_h15"] == "PASS" else "FAIL"
        lines = ["S5U_U2_IDENTITY " + res["verdict_identity"], "S5U_U2_H15 " + res["verdict_h15"], "S5U_U2_VERDICT " + res["verdict"]]
    res.update(load_end=load(), t_end=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    with open(os.path.join(a.out, "U.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, default=str)
    md = ["# S5 clock fix, %s (%s): %s" % (run, a.mode, LABEL), "",
          "**%s.** Identity cells %d: identical %d, excluded %d (reference backstop != 0), moved or failed %d." % (
              " ".join(lines), res["count"]["identity"], res["count"]["identical"], len(res["count"]["excluded"]),
              len(res["count"]["moved_or_failed"])), "",
          "exe %s (%s), gate exe %s (%s), route_gate %s (%s); cores %s" % (a.pcbr, res["pcbr_sha256"][:16], a.gate_pcbr,
                                                                        res["gate_pcbr_sha256"][:16], res["route_gate"], res["route_gate_sha256"][:16], a.cores),
          "Sets: " + "; ".join("%s %s (reference: %s)" % (k, v["dir"], "stored" if v["stored_ref"] else "replay on the gate exe") for k, v in sets.items()), ""]
    if fails:
        md += ["## Fails", ""] + ["- " + f for f in fails] + [""]
    md += ["## Cells", "", "| cell | verdict | rc | wall s | r | work s | backstop | excess s | charged | first charge | u seg / via / out | x seg / via | max seg / via |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for key, o in sorted(out_cells.items(), key=lambda kv: (kv[1]["kind"] == "identity", kv[0])):
        u = o.get("units") or {}
        md.append("| %s %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s / %s / %s | %s / %s | %s / %s |" % (
            o["set"], o["id"][:24], o.get("verdict"), o.get("rc"), o.get("wall_s"), "%.3f" % o["r"] if o.get("r") is not None else "-",
            o.get("seconds_work"), o.get("backstop"), u.get("excess_s"), u.get("charged"), u.get("first_charge"),
            u.get("u_seg"), u.get("u_via"), u.get("u_out"), u.get("x_seg"), u.get("x_via"), u.get("max_seg"), u.get("max_via")))
    md.append("")
    for key in ("BX", "BM"):
        if key in out_cells:
            md += ["## %s log lines" % key, ""] + ["    " + x[:300] for x in out_cells[key].get("log") or []] + [""]
    with open(os.path.join(a.out, "U.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:6]))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
