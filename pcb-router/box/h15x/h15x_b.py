"""h15x_b.py (G, 11-16): H15X step B (design/ROLES_HT35_FABLE.md 1.4): `pcbr opt` twice on arm I's own copper, one core,
alone; the board file is the only difference between the two cells. No KiCad. Label: "merged layer roles, H15
diagnostic; not a gate row" (S5 replay, H15 diagnostic; not a reading of any arm). Not judged; STAT lines only; not
reported outward; enters no table.

  python3 h15x_b.py --a <A.json> --code <tag dir> --pcbr <exe> --out <dir> --core N

| cell | board.pcbr                      | input routes          | --time-limit |
| B-I  | the board file RIfl's S5 read   | RIfl's detail.routes  | RIfl's       |
| B-X  | the board file RMfl's S5 read   | RIfl's detail.routes  | RIfl's       |

Inputs are copied into <out>/BI and <out>/BX (the gate's sets are not touched), sha256 recorded. Both cells run
`taskset -c N <exe> opt board.pcbr detail.routes opt.routes --time-limit <RIfl's string>` in their own dir, one after
the other, with one env: this process's env (env.sh) plus RIfl's set.json env, judge variables dropped as the
pipeline's _drop_judge_env does (the tag's ingest.JUDGE_ENV / JUDGE_ENV_WORDS), OPENBLAS / OMP threads 1 and
PCBR_LAMBDA_NM = "%.0f" % RIfl's pipeline.json lambda_nm (as _opt_env writes it). It must hold PCBR_A16=0 and
PCBR_S3_ADAPT=0 (the Fable's list), else no run. Timeout = 4 x limit + 60 s, as the pipeline's. Kept per cell:
opt.routes, stdout, stderr, wall s, rc, load and cgroup memory before and after.

Lines (the Fable's, fixed; r = STAT seconds / --time-limit):
  Valid only if B-I ends with backstop 0 and equals RIfl's stored opt.routes under the `same` filter (the work dir ->
  <WD>); else VOID: B-X is not read.
  GO: B-X ends with STAT backstop 1.   KILL: B-X backstop 0 and r(B-X) <= 1.5 x r(B-I).   Between: B-X backstop 0 and
  r(B-X) > 1.5 x r(B-I).
Out: <out>/B.json, <out>/B.md; last stdout line "H15X_B_VERDICT <verdict>".
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

LABEL = "merged layer roles, H15 diagnostic; not a gate row"
LABEL_B = "S5 replay, H15 diagnostic; not a reading of any arm"
S5_BACKSTOP = 4.0
KILL_RATIO = 1.5


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def load():
    try:
        return open("/proc/loadavg").read().split()[:3]
    except OSError:
        return None


def cgroup_gb():
    try:
        return round(int(open("/sys/fs/cgroup/memory.current").read()) / 2 ** 30, 2)
    except (OSError, ValueError):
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


def fnum(x):
    try:
        return float(str(x).split()[0])
    except (TypeError, ValueError, IndexError):
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True)
    ap.add_argument("--code", required=True)
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--core", type=int, default=2)
    a = ap.parse_args()
    A = json.load(open(a.a, encoding="utf-8"))
    if A.get("decision") != "RUN_B":
        print("step A decided %s: no step B" % A.get("decision"))
        print("H15X_B_VERDICT NOT_RUN")
        return 0
    sys.path.insert(0, os.path.join(a.code, "box"))
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    import roles_ht35_ro as ro  # route_gate's `same` filter, as the gate driver has it (not edited)
    import ingest  # the tag's: JUDGE_ENV / JUDGE_ENV_WORDS
    I, M = A["h15_s5"]["RIfl"], A["h15_s5"]["RMfl"]
    wdI = I["wd"]
    tl_s = I["s5_cmd"]["time_limit"]
    tl = float(tl_s)
    lam = I.get("lambda_nm")
    res = {"label": LABEL, "label_step": LABEL_B, "pcbr": a.pcbr, "pcbr_sha256": sha(a.pcbr), "core": a.core,
           "time_limit": tl_s, "lambda_nm": lam, "inputs": {}, "cells": {}}
    want = (A["set_env"]["RIfl"] or {}).get("pcbr_sha256")
    probs = []
    if want and res["pcbr_sha256"] != want:
        probs.append("pcbr sha256 %s != RIfl's set %s" % (res["pcbr_sha256"][:16], want[:16]))
    if lam is None:
        probs.append("RIfl's pipeline.json has no lambda_nm")
    # one env for both cells
    env = dict(os.environ)
    env.update((A["set_env"]["RIfl"] or {}).get("env") or {})
    for k in list(env):
        ku = k.upper()
        if ku in ingest.JUDGE_ENV or (any(w in ku for w in ingest.JUDGE_ENV_WORDS) and ku not in ("PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN")):
            del env[k]
    env["OPENBLAS_NUM_THREADS"], env["OMP_NUM_THREADS"] = "1", "1"
    if lam is not None:
        env["PCBR_LAMBDA_NM"] = "%.0f" % float(lam)
    if env.get("PCBR_A16") != "0" or env.get("PCBR_S3_ADAPT") != "0":
        probs.append("env lacks PCBR_A16=0 / PCBR_S3_ADAPT=0: %r / %r" % (env.get("PCBR_A16"), env.get("PCBR_S3_ADAPT")))
    res["env_pcbr"] = {k: v for k, v in sorted(env.items()) if k.startswith("PCBR_") or k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS")}
    ts = shutil.which("taskset")
    if not ts:
        probs.append("no taskset on the box")
    os.makedirs(a.out)
    cells = (("BI", I["s5_cmd"]["board_file"]), ("BX", M["s5_cmd"]["board_file"]))
    for c, bf in cells:
        d = os.path.join(a.out, c)
        os.makedirs(d)
        shutil.copy2(bf, os.path.join(d, "board.pcbr"))
        shutil.copy2(os.path.join(wdI, "detail.routes"), os.path.join(d, "detail.routes"))
        res["inputs"][c] = {"board_from": bf, "board_sha256": sha(os.path.join(d, "board.pcbr")),
                            "board_src_sha256": sha(bf), "routes_from": os.path.join(wdI, "detail.routes"),
                            "routes_sha256": sha(os.path.join(d, "detail.routes"))}
    if res["inputs"]["BI"]["routes_sha256"] != res["inputs"]["BX"]["routes_sha256"]:
        probs.append("the two cells' detail.routes differ")
    for c in ("BI", "BX"):
        if res["inputs"][c]["board_sha256"] != res["inputs"][c]["board_src_sha256"]:
            probs.append("%s board copy differs from its source" % c)
    res["problems"] = probs
    md = ["# H15X step B: %s" % LABEL, "", "(%s)" % LABEL_B, ""]
    if probs:
        res["verdict"] = "NOT_RUN"
        md += ["**Not run:** " + "; ".join(probs)]
    else:
        for c, _ in cells:
            d = os.path.join(a.out, c)
            cmd = [ts, "-c", str(a.core), a.pcbr, "opt", os.path.join(d, "board.pcbr"), os.path.join(d, "detail.routes"),
                   os.path.join(d, "opt.routes"), "--time-limit", tl_s]
            cell = {"cmd": cmd, "load_before": load(), "cgroup_gb_before": cgroup_gb(), "t_start": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            t0 = time.time()
            with open(os.path.join(d, "stdout.txt"), "w") as fo, open(os.path.join(d, "stderr.txt"), "w") as fe:
                try:
                    cell["rc"] = subprocess.run(cmd, stdout=fo, stderr=fe, env=env, cwd=d, timeout=tl * S5_BACKSTOP + 60).returncode
                except subprocess.TimeoutExpired:
                    cell["rc"] = "timeout"
            cell["wall_s"] = round(time.time() - t0, 2)
            cell.update({"load_after": load(), "cgroup_gb_after": cgroup_gb(), "t_end": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
            st = stats(os.path.join(d, "opt.routes"))
            cell["stat"] = st
            if st:
                cell["seconds"] = fnum(st.get("seconds"))
                cell["backstop"] = st.get("backstop")
                cell["r"] = cell["seconds"] / tl if cell["seconds"] is not None else None
            with open(os.path.join(d, "stdout.txt"), encoding="utf-8", errors="replace") as f:
                cell["result"] = [ln.strip() for ln in f if ln.startswith("RESULT")][-1:]
            res["cells"][c] = cell
            print("cell %s rc %s wall %s s r %s backstop %s" % (c, cell["rc"], cell["wall_s"], cell.get("r"), cell.get("backstop")), flush=True)
        BI, BX = res["cells"]["BI"], res["cells"]["BX"]
        same = (os.path.exists(os.path.join(a.out, "BI", "opt.routes")) and
                ro.norm_routes(os.path.join(a.out, "BI", "opt.routes"), [(os.path.join(a.out, "BI"), "<WD>")])
                == ro.norm_routes(os.path.join(wdI, "opt.routes"), [(wdI, "<WD>")]))
        res["bi_same_as_stored"] = same
        bs0 = lambda x: str(x.get("backstop")).strip() in ("0", "0.0")  # noqa: E731
        valid = bool(same) and bs0(BI) and BI.get("rc") in (0, 1)
        res["valid"] = valid
        if not valid:
            res["verdict"] = "VOID"
        elif BX.get("rc") == "timeout":
            # past 4 x limit + 60 s, our kill: the pipeline counts it as a backstop (pipeline.py bs5), the Fable's GO
            # line reads STAT backstop 1; reported as its own case, for the coordinator
            res["verdict"] = "BX_TIMEOUT"
        elif not BX.get("stat"):
            res["verdict"] = "VOID"
            res["void_why"] = "B-X wrote no opt.routes"
        elif not bs0(BX):
            res["verdict"] = "GO"
        elif BX.get("r") is not None and BI.get("r") and BX["r"] <= KILL_RATIO * BI["r"]:
            res["verdict"] = "KILL"
        else:
            res["verdict"] = "BETWEEN"
        res["ratio_r"] = (BX["r"] / BI["r"]) if (BX.get("r") and BI.get("r")) else None
        md += ["**Verdict: %s.** Valid %s (B-I backstop %s, B-I = stored RIfl opt.routes under the same filter: %s). "
               "B-X backstop %s; r(B-I) %s, r(B-X) %s, r(B-X) / r(B-I) %s (KILL needs <= %.1f)." % (
                   res["verdict"], valid, BI.get("backstop"), same, BX.get("backstop"), BI.get("r"), BX.get("r"),
                   res["ratio_r"], KILL_RATIO), "",
               "Lines: valid only if B-I ends with backstop 0 and equals RIfl's stored opt.routes (same filter); GO: B-X "
               "backstop 1; KILL: B-X backstop 0 and r(B-X) <= 1.5 x r(B-I); Between: backstop 0 and r(B-X) > 1.5 x r(B-I).", ""]
        for c in ("BI", "BX"):
            x = res["cells"][c]
            md += ["## %s (board from %s)" % (c, res["inputs"][c]["board_from"]),
                   "- rc %s, wall %s s, %s -> %s, load %s -> %s, cgroup %s -> %s GB, RESULT %s" % (
                       x["rc"], x["wall_s"], x["t_start"], x["t_end"], x["load_before"], x["load_after"],
                       x["cgroup_gb_before"], x["cgroup_gb_after"], x.get("result")),
                   "- STAT: " + "; ".join("%s %s" % (k, v) for k, v in (x.get("stat") or {}).items()), ""]
    md += ["## Inputs and env", "", "```", json.dumps(res["inputs"], indent=1), json.dumps(res["env_pcbr"], indent=1), "```"]
    with open(os.path.join(a.out, "B.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(a.out, "B.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:8]))
    print("H15X_B_VERDICT " + res["verdict"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
