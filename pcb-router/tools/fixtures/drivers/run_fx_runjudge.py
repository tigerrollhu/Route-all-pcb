"""FX-DRIVERS run_judge (L, 11-17): box/run_judge.py's judge dir against expected_runjudge.json (written before the code).

  venv python -B tools/fixtures/drivers/run_fx_runjudge.py --work DIR      exit 0 PASS, 1 FAIL; one line per case

R2-12: a hard-tier board's judge.json is <set root>/judge/<id>/judge.json. The real box/run_judge.py is copied into a stub
tree under --work (router/py/plat.py, tools/judge_hard.py, box/judge_job.py, PACKAGE.json) and run there: `all` on two
boards, `one` on a third. No KiCad, no pcbr; nothing is deleted. Run without -I: run_judge.py imports its own folder's
judge_job and starts `one` as a child, as on the box.
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
EXP = json.load(open(os.path.join(HERE, "expected_runjudge.json"), encoding="utf-8"))
RES = []

PLAT = '''import os
import time
DATA = %r


def data(*p):
    return os.path.join(DATA, *p)


def now_utc():
    return time.strftime("%%Y-%%m-%%dT%%H:%%M:%%SZ", time.gmtime())
'''
JUDGE_HARD = '''"""FX stub of tools/judge_hard.py: judge() writes judge.json into the outdir it is given and records that outdir."""
import json
import os
DATA = K9 = PCBR_ROOT = CACHE = FROMTO_LOG_DIR = PCBR = None


def judge(routed, slug, outdir, time_s=None, refill=True, k9=None, pcbr_root=None, cache=None, drop_board=False, **kw):
    os.makedirs(outdir, exist_ok=True)
    res = {"all4": True, "c1": True, "c2": True, "c4": True, "c5": True, "slug": slug, "outdir": os.path.abspath(outdir)}
    with open(os.path.join(outdir, "judge.json"), "w", encoding="utf-8") as f:
        json.dump(res, f)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "OUTDIRS.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"slug": slug, "outdir": os.path.abspath(outdir), "lock": os.environ.get("PCBR_KICAD_LOCK")}) + "\\n")
    return res
'''
JUDGE_JOB = '''"""FX stub of box/judge_job.py: no template, no config copy."""
import os


def read_jenv(jenv, template=None):
    return "E", {}, template, "0" * 64


def env_job(job_dir, jenv, template=None):
    os.makedirs(job_dir, exist_ok=True)
    return {}, {"job_dir": job_dir, "kcfg": job_dir, "environment_id": "E", "template_sha256": "0" * 64}
'''


def case(name, got):
    RES.append((name, got == EXP[name], got, EXP[name]))


def w(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def main(argv):
    work = argv[argv.index("--work") + 1]
    if os.path.exists(work):
        raise SystemExit("exists %s (give a new --work)" % work)
    code, data = os.path.join(work, "code"), os.path.join(work, "data")
    os.makedirs(os.path.join(code, "box"))
    shutil.copy2(os.path.join(R, "box", "run_judge.py"), os.path.join(code, "box", "run_judge.py"))
    w(os.path.join(code, "router", "py", "plat.py"), PLAT % data)
    w(os.path.join(code, "tools", "judge_hard.py"), JUDGE_HARD)
    w(os.path.join(code, "box", "judge_job.py"), JUDGE_JOB)
    w(os.path.join(code, "PACKAGE.json"), json.dumps({"tag": "fx"}))
    req = os.path.join(work, "req")
    boards = [{"id": "H01", "slug": "s1", "time_s": 1.0}, {"id": "H02", "slug": "s2", "time_s": 2.0},
              {"id": "H03", "slug": "s3", "time_s": 3.0}]
    w(os.path.join(req, "boards.json"), json.dumps(boards))
    for b in boards:
        w(os.path.join(req, b["id"], "tuned.kicad_pcb"), "(kicad_pcb %s)\n" % b["id"])
        w(os.path.join(data, "boards", "hardtier_k9", b["slug"], "constraints", "hard.kicad_dru"), "(version 1)\n")
    pcbr = os.path.join(work, "pcbr.exe")
    w(pcbr, "stub")
    jenv = os.path.join(work, "JENV.json")
    w(jenv, "{}")
    out = os.path.join(work, "set")   # <out> the set root
    w(os.path.join(work, "req_all", "boards.json"), json.dumps(boards[:2]))
    for b in boards[:2]:
        w(os.path.join(work, "req_all", b["id"], "tuned.kicad_pcb"), "(kicad_pcb %s)\n" % b["id"])
    rj = os.path.join(code, "box", "run_judge.py")
    with open(os.path.join(work, "all_stdout.txt"), "w", encoding="utf-8") as f:
        rc_all = subprocess.call([sys.executable, "-B", rj, "all", "--req", os.path.join(work, "req_all"), "--out", out,
                                  "--pcbr", pcbr, "--jenv", jenv, "--jobs", "1"], stdout=f, stderr=subprocess.STDOUT)
    ids = [b["id"] for b in boards[:2]]
    case("L run_judge all: each board's judge.json at <out>/judge/<id>/judge.json",
         rc_all == 0 and all(os.path.isfile(os.path.join(out, "judge", i, "judge.json")) for i in ids))
    rec = []
    p = os.path.join(code, "OUTDIRS.jsonl")
    if os.path.exists(p):
        rec = [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]
    case("L run_judge all: judge_hard.judge was given <out>/judge/<id> as its outdir",
         sorted(os.path.normcase(x["outdir"]) for x in rec) ==
         sorted(os.path.normcase(os.path.abspath(os.path.join(out, "judge", i))) for i in ids))
    case("L run_judge all: no judge.json at the old place <out>/<id>/judge/judge.json",
         not any(os.path.exists(os.path.join(out, i, "judge", "judge.json")) for i in ids))
    runs = []
    if os.path.exists(os.path.join(out, "runs.jsonl")):
        runs = [json.loads(x) for x in open(os.path.join(out, "runs.jsonl"), encoding="utf-8") if x.strip()]
    case("L run_judge all: runs.jsonl says judge_json true for each board",
         sorted(r.get("id") for r in runs) == ids and all(r.get("judge_json") is True for r in runs))
    case("L run_judge all: JUDGE_DONE.json written", os.path.isfile(os.path.join(out, "JUDGE_DONE.json")))
    # L15 (coordinator 11-17): the job's own files in judge_job.job's layout; no <id> dir at the set root
    case("L15 run_judge all: no <id> dir at the set root", not any(os.path.exists(os.path.join(out, i)) for i in ids))
    case("L15 run_judge all: each job's config copy under <out>/kcfg/<id>",
         all(os.path.isdir(os.path.join(out, "kcfg", i)) for i in ids))
    slug_of = {b["slug"]: b["id"] for b in boards}
    case("L15 run_judge all: each job's KiCad lock is <out>/locks/<id>.lock",
         len(rec) == len(ids) and all(os.path.normcase(str(x.get("lock"))) == os.path.normcase(
             os.path.abspath(os.path.join(out, "locks", slug_of[x["slug"]] + ".lock"))) for x in rec))
    case("L15 run_judge all: each job's output at <out>/logs/<id>.log",
         all(os.path.isfile(os.path.join(out, "logs", i + ".log")) for i in ids))
    out1 = os.path.join(work, "set_one")
    with open(os.path.join(work, "one_stdout.txt"), "w", encoding="utf-8") as f:
        rc_one = subprocess.call([sys.executable, "-B", rj, "one", "--req", req, "--out", out1, "--pcbr", pcbr, "--id", "H03"],
                                 stdout=f, stderr=subprocess.STDOUT)
    case("L run_judge one: judge.json at <out>/judge/<id>/judge.json",
         rc_one == 0 and os.path.isfile(os.path.join(out1, "judge", "H03", "judge.json")))
    bad = [x for x in RES if not x[1]]
    for name, ok, got, want in RES:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-DRIVERS run_judge %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), work))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
