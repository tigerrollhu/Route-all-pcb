"""abj_humans.py: the judge A/B's PW humans (owner G; coordinator 11-15). The positive control of A's judge_ab.py: each
PW board's human board judged as if it were the routed board, tools/fab_floor.py of head and of dev_d with --report the
board's judge-side ingest_report.json from the given set (as bench.fab_floor finds it) and the clearance DRC under the
human board's own .kicad_pro; a human fails when its by_type has any nonzero C2 type. Any python >= 3.8.

  python abj_humans.py run <set dir> <out dir> --head H --devd D --jenv <JENV.json> [--template DIR] [--jobs N]
  python abj_humans.py one <set dir> <out dir> --head H --devd D --id ID
  python abj_humans.py cmp <out dir>                     (HUMANS.md / .json against the coordinator's expected list)

Per board and side: <out>/<side>/<id>/fab_floor.json (+ stderr), <out>/humans.jsonl. Each board one fresh process
= one job, with a fresh copy of the pinned config template under PCB_JENV (JUDGE_MERGED 3.2, 3.4;
box/judge_job.env_job; the copy's dir and hash go in the board's humans.jsonl record, "job").
"""
import json
import os
import subprocess
import sys
import threading
import time

# coordinator 11-15 (A's list): 0301 flips pass -> fail; 0677 fails; 0021 and 0206 fail under the DRC part
EXPECTED = {"0301": "head pass -> dev fail", "0677": "fails", "0021": "fails (fab_floor_clearance)",
            "0206": "fails (fab_floor_clearance)"}
C2 = ("fab_floor_width", "impedance_neck", "pair_neck_mismatch", "fab_floor_clearance")


def arg(argv, k, d=None):
    return argv[argv.index(k) + 1] if k in argv else d


def rows(sd):
    out, order = {}, []
    with open(os.path.join(sd, "rows.jsonl"), encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                r = json.loads(ln)
                if r["id"] not in out:
                    order.append(r["id"])
                out[r["id"]] = r
    return out, order


def report(sd, bid):
    for p in (os.path.join(sd, "judge", bid, "ingest_report.json"), os.path.join(sd, "boards", bid, "ingest_report.json")):
        if os.path.exists(p):
            return p
    return None


def one(argv):
    sd, out, bid = argv[2], argv[3], arg(argv, "--id")
    head, devd = arg(argv, "--head"), arg(argv, "--devd")
    R, _ = rows(sd)
    r = R[bid]
    sys.path.insert(0, os.path.join(head, "router", "py"))
    sys.path.insert(0, os.path.join(head, "harness"))   # kicad_env lives in harness/ (11-15 r2: the first L1 run lacked it)
    import plat
    from kicad_env import KICAD_PY, kicad_env
    orig = plat.map_path(r["orig"]) if r.get("orig") else None
    rep = report(sd, bid)
    rec = {"id": bid, "orig": orig, "report": rep, "dev_tree": devd}
    if not (orig and os.path.exists(orig) and rep):
        rec["error"] = "no human board or no judge-side report"
    else:
        project = os.path.splitext(orig)[0] if os.path.exists(os.path.splitext(orig)[0] + ".kicad_pro") else None
        rec["project"] = project
        for side, tree in (("head", head), ("dev_d", devd)):
            wd = os.path.join(out, side, bid)
            os.makedirs(wd, exist_ok=True)
            o = os.path.join(wd, "fab_floor.json")
            cmd = [KICAD_PY, os.path.join(tree, "tools", "fab_floor.py"), orig, o, "--report", rep, "--workdir", wd]
            if project:
                cmd += ["--project", project]
            t0 = time.time()
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=kicad_env(), timeout=3600)
            with open(os.path.join(wd, "fab_floor.stderr.txt"), "w", encoding="utf-8") as f:
                f.write(p.stderr)
            x = {"rc": p.returncode, "s": round(time.time() - t0, 1)}
            if p.returncode == 0 and os.path.exists(o):
                j = json.load(open(o, encoding="utf-8"))
                x.update({"version": j.get("fab_floor_version"), "by_type": j.get("by_type"),
                          "fab_inputs": j.get("fab_inputs"), "fab_inputs_missing": j.get("fab_inputs_missing")})
                x["fail"] = any((j.get("by_type") or {}).get(k) for k in C2)
            rec[side] = x
            # the DRC copies stay in place (director 11-15: delete nothing, scratch included)
    with open(os.path.join(out, "one_%s.json" % bid), "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    return 0


def run(argv):
    sd, out = argv[2], argv[3]
    jobs = int(arg(argv, "--jobs", "12"))
    os.makedirs(out, exist_ok=True)
    _, order = rows(sd)
    keep = ["--head", arg(argv, "--head"), "--devd", arg(argv, "--devd")]
    lock, sem = threading.Lock(), threading.Semaphore(jobs)
    import judge_job
    jenv, tpl = arg(argv, "--jenv"), arg(argv, "--template")
    judge_job.read_jenv(jenv, tpl)   # JUDGE_MERGED 3.2: the pinned template, checked before the first job

    def w(bid):
        with sem:
            xd = os.path.join(out, "_env", bid)
            os.makedirs(xd, exist_ok=True)
            env = dict(os.environ)
            env.update({"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"})
            for k in ("PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN", "PCBR_NECKS", "PCBR_BGA_MINVIA", "PCBR_VIP"):
                env.pop(k, None)
            with lock:   # 3.2, 3.4: a fresh copy of the pinned template per job, never the live config
                kv, kmeta = judge_job.env_job(os.path.join(xd, "kcfg"), jenv, tpl)
            env.update(kv)
            with open(os.path.join(xd, "stdout.txt"), "w", encoding="utf-8") as lf:
                p = subprocess.run([sys.executable, os.path.abspath(__file__), "one", sd, out, "--id", bid] + keep,
                                   env=env, stdout=lf, stderr=subprocess.STDOUT)
            rp = os.path.join(out, "one_%s.json" % bid)
            rec = json.load(open(rp, encoding="utf-8")) if os.path.exists(rp) else {"id": bid, "error": "rc %s" % p.returncode}
            rec["job"] = kmeta
            with lock:
                with open(os.path.join(out, "humans.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")

    ts = [threading.Thread(target=w, args=(b,)) for b in order]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return cmp_(["", "cmp", out])


def cmp_(argv):
    out = argv[2]
    recs = [json.loads(ln) for ln in open(os.path.join(out, "humans.jsonl"), encoding="utf-8") if ln.strip()]
    fails, flips, errs, per, stale = [], [], [], {}, []
    for r in recs:
        b = r["id"][:4]
        h, d = r.get("head") or {}, r.get("dev_d") or {}
        if r.get("error") or h.get("rc") != 0 or d.get("rc") != 0:
            errs.append({"id": r["id"], "error": r.get("error"), "rc": [h.get("rc"), d.get("rc")]})
            continue
        if "pre" in str(d.get("fab_inputs") or "").lower():   # v5: a stale (pre-landing) report, listed, not counted
            stale.append({"id": r["id"], "fab_inputs": d.get("fab_inputs"), "missing": d.get("fab_inputs_missing")})
            continue
        per[b] = {"id": r["id"], "head": [h["fail"], {k: v for k, v in (h.get("by_type") or {}).items() if v}],
                  "dev_d": [d["fail"], {k: v for k, v in (d.get("by_type") or {}).items() if v}]}
        if h["fail"] or d["fail"]:
            fails.append(b)
        if h["fail"] != d["fail"]:
            flips.append(b)
    exp_ok = {"0301": per.get("0301", {}).get("head", [None])[0] is False and per.get("0301", {}).get("dev_d", [None])[0] is True,
              "0677": bool(per.get("0677")) and per["0677"]["dev_d"][0] is True,
              "0021": bool(per.get("0021")) and (per["0021"]["dev_d"][1].get("fab_floor_clearance", 0) > 0) and per["0021"]["dev_d"][0],
              "0206": bool(per.get("0206")) and (per["0206"]["dev_d"][1].get("fab_floor_clearance", 0) > 0) and per["0206"]["dev_d"][0]}
    off = sorted((set(fails) | set(flips)) - set(EXPECTED))
    dn = next((os.path.basename(os.path.normpath(r["dev_tree"])) for r in recs if r.get("dev_tree")), "dev_d")
    res = {"boards": len(recs), "errors": errs, "failing": {b: per[b] for b in sorted(fails)}, "flips": sorted(flips),
           "expected": EXPECTED, "expected_met": exp_ok, "off_list": {b: per[b] for b in off},
           "stale_pre_landing_not_counted": stale}
    md = ["# PW humans under head and %s (positive control: the human board as the routed board)" % dn, "",
          "Dev tree: %s (the json keys say dev_d for every dev tree)." % dn, "",
          "Boards %d, errors %d. Failing (either side): %s. Flips head -> %s: %s." % (
              len(recs), len(errs), ", ".join(sorted(fails)) or "none", dn, ", ".join(flips) or "none"), "",
          "Expected (coordinator 11-15): %s" % "; ".join("%s %s: %s" % (b, e, "met" if exp_ok[b] else "NOT MET") for b, e in EXPECTED.items()), "",
          "Off the list: %s" % ("; ".join("%s %s" % (b, json.dumps(per[b])) for b in off) or "none"), "",
          "Stale (pre-landing) judge-side reports on %s, listed and not counted: %s" % (dn,
              "; ".join("%s %s" % (x["id"][:4], x["missing"]) for x in stale) or "none"), ""]
    md += ["- %s: head %s, %s %s" % (per[b]["id"][:40], json.dumps(per[b]["head"]), dn, json.dumps(per[b]["dev_d"])) for b in sorted(fails)]
    if errs:
        md += ["", "Errors: %s" % "; ".join("%s %s %s" % (e["id"][:4], e["error"], e["rc"]) for e in errs[:30])]
    with open(os.path.join(out, "HUMANS.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(out, "HUMANS.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    c = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.exit(one(sys.argv) if c == "one" else run(sys.argv) if c == "run" else cmp_(sys.argv) if c == "cmp" else 2)
