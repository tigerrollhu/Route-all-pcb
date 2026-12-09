"""s5u_pc_ident.py (D, 11-16): the S5 clock fix's mandatory PC identity test (design/S5_CLOCK_FIX.md section 5 step 4).
On H15's B-I cell (the pulled H15X input), three `pcbr opt` runs, one at a time, BelowNormal priority, BLAS 1:
  ref    a PC build of 9c73490, PCBR_S5UNITS unset;
  unset  the new build (the branch head), PCBR_S5UNITS unset;
  count  the new build, PCBR_S5UNITS=count + PCBR_CHKUNITS=1.
Lines (same platform, same input; route_gate's `same` filter): unset equals ref, and has no seconds_units line; count
equals ref, with chk=1; all three end with backstop 0. Reported, not a line: each against the cell's stored
opt.routes (the box's gate exe; another platform's float library may differ).
Label: "S5 clock fix test: interim identity + H15 diagnostic; not a gate row".

  python -I s5u_pc_ident.py --pcbr <new pcbr.exe> --ref-pcbr <9c73490 pcbr.exe> --cell <pulled B-I dir>
                            --route-gate <judge box\route_gate.py> --out <new dir> [--time-limit 217.4]

The cell dir holds board.pcbr, detail.routes and opt.routes; it is only read (inputs are copied per run). Env: this
env with every PCBR_* dropped, then B-I's (B.json env_pcbr): PCBR_A16=0, PCBR_S3_ADAPT=0, PCBR_LAMBDA_NM=50000000,
OMP / OPENBLAS threads 1. Last stdout lines "S5U_PC_UNSET SAME|MOVED|FAIL" and "S5U_PC_COUNT SAME|MOVED|FAIL".
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

BELOW_NORMAL = 0x00004000


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def stats(p):
    st = {}
    with open(p, encoding="utf-8", errors="replace") as f:
        for ln in f:
            if ln.startswith("STAT "):
                t = ln.rstrip("\n").split(" ", 2)
                st[t[1]] = t[2] if len(t) > 2 else ""
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--ref-pcbr", required=True)
    ap.add_argument("--cell", required=True)
    ap.add_argument("--route-gate", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--time-limit", default="217.4")
    a = ap.parse_args()
    sys.path.insert(0, os.path.dirname(os.path.abspath(a.route_gate)))
    import route_gate as rg
    os.makedirs(a.out)
    base = {k: v for k, v in os.environ.items() if not k.upper().startswith("PCBR_")}
    base.update(PCBR_A16="0", PCBR_S3_ADAPT="0", PCBR_LAMBDA_NM="50000000", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    stored = os.path.join(a.cell, "opt.routes")
    res = {"pcbr": a.pcbr, "pcbr_sha256": sha(a.pcbr), "ref_pcbr": a.ref_pcbr, "ref_pcbr_sha256": sha(a.ref_pcbr),
           "cell": a.cell, "stored_sha256": sha(stored), "route_gate_sha256": sha(a.route_gate), "runs": {}}
    if res["pcbr_sha256"] == res["ref_pcbr_sha256"]:
        print("--pcbr and --ref-pcbr are the same file")
        return 1
    norm = lambda p, d: rg.norm_routes(p, [(d, "<WD>")])  # noqa: E731
    want = norm(stored, a.cell)
    for mode, exe, extra in (("ref", a.ref_pcbr, {}), ("unset", a.pcbr, {}),
                             ("count", a.pcbr, {"PCBR_CHKUNITS": "1", "PCBR_S5UNITS": "count"})):
        d = os.path.join(a.out, mode)
        os.makedirs(d)
        for n in ("board.pcbr", "detail.routes"):
            shutil.copy2(os.path.join(a.cell, n), os.path.join(d, n))
        env = dict(base, **extra)
        cmd = [exe, "opt", os.path.join(d, "board.pcbr"), os.path.join(d, "detail.routes"), os.path.join(d, "opt.routes"),
               "--time-limit", a.time_limit]
        t0 = time.time()
        with open(os.path.join(d, "stdout.txt"), "w") as fo, open(os.path.join(d, "stderr.txt"), "w") as fe:
            try:
                rc = subprocess.run(cmd, stdout=fo, stderr=fe, env=env, cwd=d, timeout=float(a.time_limit) * 4 + 60,
                                    creationflags=BELOW_NORMAL if os.name == "nt" else 0).returncode
            except subprocess.TimeoutExpired:
                rc = "timeout"
        r = {"rc": rc, "wall_s": round(time.time() - t0, 2), "dir": d,
             "env_pcbr": {k: v for k, v in sorted(env.items()) if k.startswith("PCBR_")}}
        out = os.path.join(d, "opt.routes")
        if rc in (0, 1) and os.path.exists(out):
            st = stats(out)
            r.update(backstop=st.get("backstop"), seconds=st.get("seconds"), seconds_work=st.get("seconds_work"),
                     seconds_units=st.get("seconds_units"), same_as_stored_box=(norm(out, d) == want))
        res["runs"][mode] = r
        print("%s rc %s wall %s backstop %s same as the stored box output %s" % (mode, rc, r["wall_s"], r.get("backstop"),
                                                                                r.get("same_as_stored_box")), flush=True)
    R = res["runs"]
    lines = []
    ref_ok = R["ref"].get("backstop") == "0"
    for mode in ("unset", "count"):
        x = R[mode]
        if not ref_ok or x.get("backstop") != "0":
            v = "FAIL"
        else:
            same = norm(os.path.join(x["dir"], "opt.routes"), x["dir"]) == norm(os.path.join(R["ref"]["dir"], "opt.routes"), R["ref"]["dir"])
            su = x.get("seconds_units")
            ok_line = (su is None) if mode == "unset" else (su is not None and ",chk=1," in su)
            v = "SAME" if (same and ok_line) else ("MOVED" if not same else "FAIL")
            x["same_as_ref"] = same
        x["verdict"] = v
        lines.append("S5U_PC_%s %s" % (mode.upper(), v))
    with open(os.path.join(a.out, "PC_IDENT.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
