"""The pair-close judged run's judge-side S0 (owner G; coordinator 11-15, option b): ingest.py's judge side (`ref` on
the human board + fill + PAIRGEO, no human DRC) of the 7 HT-P boards at the run tag with PCBR_ROLES=interim, written
to a separate dir. It feeds tools/fab_floor.py's --report (fab_rule, impedance, fab_bga_regions) and nothing else:
the routing inputs (runs/pcbr_ht/boards, the 11-14 dirs) are not touched. Any python >= 3.8.

  python m5c_s0j.py all --code <tag dir> --out <dir> --pcbr <tag's pcbr> --jenv <JENV.json> [--template DIR] H37_... ...
  python m5c_s0j.py one --code <tag dir> --out <dir> --id <board id>          (one board, in its own process)
Each board is one job with a fresh copy of the pinned config template under PCB_JENV (JUDGE_MERGED 3.2, 3.4;
box/judge_job.env_job; the copy's dir and hash go in S0J.json's board records).

Board and rule file: ingest.ht_source(id) = K9's ref_refill.kicad_pcb and constraints/hard.kicad_dru, as batch-ht.
Per board: <out>/<id>/ (ingest_report.json, human_stats.json, ...), <out>/<id>.status.json; <out>/S0J.json.
"""
import hashlib
import json
import os
import subprocess
import sys
import threading
import time


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def arg(argv, k, d=None):
    return argv[argv.index(k) + 1] if k in argv else d


def one(argv):
    code, out, bid = arg(argv, "--code"), arg(argv, "--out"), arg(argv, "--id")
    for p in (os.path.join(code, "router", "py"), os.path.join(code, "harness")):
        sys.path.insert(0, p)
    import ingest
    import layer_roles
    pcb, dru = ingest.ht_source(bid)
    jd = os.path.join(out, bid)
    st = ingest.ingest_side(pcb, jd, bid, timeout=3600, with_drc=False, dru=dru, mode="ref")
    st.update({"src": pcb, "src_sha256": sha(pcb), "dru": dru, "dru_sha256": sha(dru) if dru else None,
               "roles_mode": layer_roles.mode(), "PCBR_ROLES": os.environ.get("PCBR_ROLES"), "code": code})
    rp = os.path.join(jd, "ingest_report.json")
    if os.path.exists(rp):
        rep = json.load(open(rp, encoding="utf-8"))
        st["report_has"] = {k: k in rep for k in ("fab_rule", "impedance", "fab_bga_regions")}
        st["report_sha256"] = sha(rp)
    with open(os.path.join(out, bid + ".status.json"), "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    print(json.dumps({k: st.get(k) for k in ("id", "ok", "s", "error", "roles_mode", "report_has")}), flush=True)
    return 0 if st.get("ok") else 1


def all_(argv):
    code, out, pcbr = arg(argv, "--code"), arg(argv, "--out"), arg(argv, "--pcbr")
    ids, rest = [], argv[2:]   # argv[0] = this file, argv[1] = "all"; positional ids after the --k v options
    while rest:
        x = rest.pop(0)
        if x.startswith("--"):
            rest.pop(0)
        else:
            ids.append(x)
    import judge_job
    jenv, tpl = arg(argv, "--jenv"), arg(argv, "--template")
    judge_job.read_jenv(jenv, tpl)   # JUDGE_MERGED 3.2: the pinned template, checked before the first job
    os.makedirs(out, exist_ok=True)
    recs, lock = [], threading.Lock()

    def run(bid):
        wd = os.path.join(out, "_env", bid)
        os.makedirs(wd, exist_ok=True)
        env = dict(os.environ)
        env.update({"PCBR_ROLES": "interim", "PCBR_EXE": pcbr, "PCBR_KICAD_LOCK": os.path.join(wd, "kicad.lock"),
                    "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"})
        for k in ("PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN", "PCBR_NECKS", "PCBR_H_RETRY"):
            env.pop(k, None)
        with lock:   # 3.2, 3.4: a fresh copy of the pinned template per job, never the live config
            kv, kmeta = judge_job.env_job(os.path.join(wd, "kcfg"), jenv, tpl)
        env.update(kv)
        t0 = time.time()
        with open(os.path.join(wd, "stdout.txt"), "w", encoding="utf-8") as lf:
            p = subprocess.run([sys.executable, os.path.abspath(__file__), "one", "--code", code, "--out", out, "--id", bid],
                               env=env, stdout=lf, stderr=subprocess.STDOUT)
        r = {"id": bid, "rc": p.returncode, "wall_s": round(time.time() - t0, 1), **kmeta}
        with lock:
            recs.append(r)
        print(json.dumps(r), flush=True)

    ts = [threading.Thread(target=run, args=(b,)) for b in ids]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    pk = os.path.join(code, "PACKAGE.json")
    res = {"code": code, "tag": json.load(open(pk, encoding="utf-8")).get("tag") if os.path.exists(pk) else None,
           "pcbr": pcbr, "pcbr_sha256": sha(pcbr), "PCBR_ROLES": "interim", "boards": sorted(recs, key=lambda r: r["id"]),
           "use": "fab_floor --report only (judge side); routing inputs untouched"}
    with open(os.path.join(out, "S0J.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    return 0 if all(r["rc"] == 0 for r in recs) else 1


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.exit(one(sys.argv) if cmd == "one" else all_(sys.argv) if cmd == "all" else 2)
