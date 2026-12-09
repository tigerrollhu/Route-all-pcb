"""judge_hard on the box for boards routed elsewhere (M6's option a; owner: G).

  python run_judge.py all --req DIR --out DIR --pcbr BIN --jenv JENV.json [--template DIR] [--jobs N]
  python run_judge.py one --req DIR --out DIR --pcbr BIN --id Hxx      (what `all` runs per board)

--req holds boards.json ([{id, slug, time_s}], BOM ok) and <id>/tuned.kicad_pcb (or <id>/<name>.kicad_pcb
given as "pcb" in boards.json). Per board, in its own process with its own KiCad lock and a fresh copy of the pinned
config template under PCB_JENV (JUDGE_MERGED 3.2, 3.4; box/judge_job.env_job; its dir and hash go in runs.jsonl):
  tools/judge_hard.judge(pcb, slug, <out>/judge/<id>, time_s, refill=True, drop_board=True,
                         k9=$PCBR_DATA/boards/hardtier_k9, pcbr_root=$PCBR_DATA/runs/pcbr_ht/boards,
                         cache=$PCBR_DATA/runs/judge_hard/human_cache)
judge_hard.py hard-codes the PC's data root and dev exe; here its K9 / PCBR_ROOT / CACHE / FROMTO_LOG_DIR
come from plat.data and PCBR = --pcbr. Writes <out>/runs.jsonl: id, rc, wall_s, the hard.kicad_dru
sha256 + mtime (UTC) of the K9 slug, sha256 of judge_hard.py and of the pcbr binary, the code tag; and
<out>/JUDGE_DONE.json when all boards are done.
R2-12 (L, 11-17): <out> is the set root and a board's judge.json is <out>/judge/<id>/judge.json, its judge dir
(judge_dir(<id>); bench.judge_dir of <out>/boards/<id>), where valid.py and the read-out read it.
L15 (L, 11-17, coordinator): the job's own files in judge_job.job's layout (box/rejudge_l0.py): its config copy under
<out>/kcfg/<id>, its KiCad lock <out>/locks/<id>.lock (one per board, as before), its output <out>/logs/<id>.log; the
set root keeps no <id> dir.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(CODE, "router", "py"))
import plat  # noqa: E402

JH = os.path.join(CODE, "tools", "judge_hard.py")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_boards(req):
    with open(os.path.join(req, "boards.json"), encoding="utf-8-sig") as f:
        return json.load(f)


def board_pcb(req, b):
    return os.path.join(req, b["id"], b.get("pcb") or "tuned.kicad_pcb")


def judge_dir(out, bid):
    """R2-12: a board's judge dir under the set root <out>, <out>/judge/<id> (ingest.judge_dir_for(<out>/boards/<id>))."""
    return os.path.join(out, "judge", bid)


def cmd_one(a):
    sys.path.insert(0, os.path.join(CODE, "tools"))
    import judge_hard as J
    J.DATA = plat.DATA
    J.K9 = plat.data("boards", "hardtier_k9")
    J.PCBR_ROOT = plat.data("runs", "pcbr_ht", "boards")
    J.CACHE = plat.data("runs", "judge_hard", "human_cache")
    J.FROMTO_LOG_DIR = plat.data("runs", "judge_hard", "fromto_false")
    J.PCBR = os.path.abspath(a.pcbr)
    b = next(x for x in load_boards(a.req) if x["id"] == a.id)
    out = judge_dir(a.out, b["id"])
    res = J.judge(board_pcb(a.req, b), b["slug"], out, b.get("time_s"), refill=True, k9=J.K9, pcbr_root=J.PCBR_ROOT,
                  cache=J.CACHE, drop_board=True)
    print("JUDGE_RESULT " + json.dumps({k: res.get(k) for k in ("all4", "c1", "c2", "c4", "c5")} if isinstance(res, dict) else str(res)[:300]))
    return 0


def cmd_all(a):
    import judge_job
    judge_job.read_jenv(a.jenv, a.template)   # before the first board
    os.makedirs(a.out, exist_ok=True)
    boards = load_boards(a.req)
    tag = (json.load(open(os.path.join(CODE, "PACKAGE.json"), encoding="utf-8")).get("tag")
           if os.path.exists(os.path.join(CODE, "PACKAGE.json")) else None)
    common = {"code_tag": tag, "judge_hard_sha256": sha(JH), "pcbr": os.path.abspath(a.pcbr), "pcbr_sha256": sha(a.pcbr)}
    log_path = os.path.join(a.out, "runs.jsonl")
    lock = threading.Lock()
    sem = threading.Semaphore(a.jobs)

    def run(b):
        with sem:
            bid = b["id"]
            for sub in ("locks", "logs", "kcfg"):   # L15: judge_job.job's layout, no <out>/<id> dir
                os.makedirs(os.path.join(a.out, sub), exist_ok=True)
            env = dict(os.environ)
            env["PCBR_KICAD_LOCK"] = os.path.join(a.out, "locks", bid + ".lock")
            # JUDGE_MERGED 3.2, 3.4: a fresh copy of the pinned template per job (JENV.json's), never the live config
            kv, kmeta = judge_job.env_job(os.path.join(a.out, "kcfg", bid), a.jenv, a.template)
            env.update(kv)
            dru = os.path.join(plat.data("boards", "hardtier_k9"), b["slug"], "constraints", "hard.kicad_dru")
            rec = {"id": bid, "slug": b["slug"], "time_s_routed": b.get("time_s"), "pcb": board_pcb(a.req, b),
                   "pcb_sha256": sha(board_pcb(a.req, b)), "dru": dru, "dru_sha256": sha(dru),
                   "dru_mtime_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(os.path.getmtime(dru))),
                   "start_utc": plat.now_utc()}
            pd = os.path.join(plat.data("runs", "pcbr_ht", "boards"), "H" + b["slug"])
            for fn in ("board.pcbr", "board_cal.pcbr", "human_cal.routes"):
                p = os.path.join(pd, fn)
                rec["pcbr_ht_" + fn.replace(".", "_") + "_sha256"] = sha(p) if os.path.exists(p) else None
            rec.update(common)
            rec.update(kmeta)
            t0 = time.time()
            with open(os.path.join(a.out, "logs", bid + ".log"), "w", encoding="utf-8") as lf:
                p = subprocess.run([sys.executable, os.path.abspath(__file__), "one", "--req", a.req, "--out", a.out,
                                    "--pcbr", a.pcbr, "--id", bid], env=env, stdout=lf, stderr=subprocess.STDOUT)
            rec["rc"] = p.returncode
            rec["wall_s"] = round(time.time() - t0, 1)
            jj = os.path.join(judge_dir(a.out, bid), "judge.json")
            rec["judge_json"] = os.path.exists(jj)
            with lock:
                with open(log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")
            print(json.dumps({k: rec[k] for k in ("id", "rc", "wall_s", "judge_json")}), flush=True)

    ts = [threading.Thread(target=run, args=(b,)) for b in boards]
    t0 = time.time()
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    with open(os.path.join(a.out, "JUDGE_DONE.json"), "w", encoding="utf-8") as f:
        json.dump({"boards": len(boards), "wall_s": round(time.time() - t0, 1), "t": plat.now_utc(), **common}, f, indent=1)
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="run_judge.py")
    ap.add_argument("mode", choices=("all", "one"))
    ap.add_argument("--req", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--jobs", type=int, default=16)
    ap.add_argument("--id")
    ap.add_argument("--jenv", help="all: the pinned environment's JENV.json (JUDGE_MERGED 3.2: its template, a fresh copy per job)")
    ap.add_argument("--template", help="all: the config template (default: JENV.json's)")
    a = ap.parse_args(argv)
    if a.mode == "all" and not a.jenv:
        ap.error("all needs --jenv (JUDGE_MERGED 3.2)")
    return cmd_all(a) if a.mode == "all" else cmd_one(a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
