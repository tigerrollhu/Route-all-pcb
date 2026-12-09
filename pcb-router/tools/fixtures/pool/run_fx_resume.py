"""FX-POOL resume (L; v2 F9 / final JM 5.3 "An interrupted run" read as the coordinator ruled 11-17 13:1x: B, the
finished arm's partner rerun in its own files): `pool.py resume` against expected_resume.json, written before the code.

  venv python -B -I tools/fixtures/pool/run_fx_resume.py [--work DIR] [--router DIR]

The stub code tree of run_fx.py (copied here), one queue b1-b4, arms off / on, ONE slot (a deterministic order: b1 off,
on; b2 on, off; b3 off, on; b4 on, off). The stand-in pipeline reads <code>/fx_ctl.json: "kill" [id, arm] ends the
pool's process (os.kill of --pool-pid, then the job's own exit: a machine or session stop with the job in flight);
"partner_fail": a partner rerun (a job under <set>/resume/) raises. b4 exits 9 without a row in every job (its arm's
own failure). The stand-in sampler reads "die_at_sample" N: the pool's N-th pre-start sample ends the pool (a stop
between a board's two jobs). Scenarios, each its own plan, sets and out dir:
  R1 the stop in b2's first job (on): resume refused without --resume-cause (nothing written), then resumed;
  R2 the stop in b2's second job (off), b2's first (on) has its row;
  R3 the stop between b2's two jobs (b2 on has its row, b2 off never started);
  R4 the stop in b4's second job (off), b4's first (on) ended without a row (abort);
  R5 as R2, the partner rerun fails (an error row in rows_resume.jsonl);
  R6 as R2, then the pcbr binary changes before the resume: VOID.
No KiCad, no pcbr; everything under --work; nothing is deleted.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(R, "box"))
import kcfg  # noqa: E402
import pinseed  # noqa: E402

EXP = json.load(open(os.path.join(HERE, "expected_resume.json"), encoding="utf-8"))
ARGV = sys.argv[1:]
WORK = os.path.abspath(ARGV[ARGV.index("--work") + 1]) if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_pool_resume_")
ROUTER = ARGV[ARGV.index("--router") + 1] if "--router" in ARGV else r"C:\Users\notin\pcb-route-data\wt\router_l1\py"
RES = []
WIN_DATA = r"C:\Users\notin\pcb-route-data"


def case(name, got, want):
    RES.append((name, got == want, got, want))


def w(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def rj(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def rjl(p):
    try:
        with open(p, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]
    except (OSError, ValueError):
        return []


def lines(p):
    try:
        with open(p, encoding="utf-8") as f:
            return [x for x in f.read().splitlines() if x.strip()]
    except OSError:
        return []


def norm(p):
    return os.path.normcase(os.path.normpath(os.path.abspath(str(p))))


def mapped(p):
    q = p.replace("/", "\\")
    if q.lower().startswith(WIN_DATA.lower() + "\\"):
        return os.path.join(WORK, "data", *[x for x in q[len(WIN_DATA):].split("\\") if x])
    return p


if os.path.exists(os.path.join(WORK, "code")):
    raise SystemExit("exists %s (give a new --work)" % os.path.join(WORK, "code"))

STUB_BENCH = '''import json, os
DEFAULT_FR = None
def load_boards(queue, layers=None, only=None, limit=None):
    with open(queue, encoding="utf-8") as f:
        bs = json.load(f)
    if only:
        bs = [b for b in bs if b["id"] in only]
    return bs[:limit] if limit else bs
def load_rows(path):
    out, order = {}, []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    if r["id"] not in out:
                        order.append(r["id"])
                        out[r["id"]] = r
    return out, order
def write_tables(root, queue, layers, fr, results, title):
    rows, order = load_rows(os.path.join(root, "rows.jsonl"))
    with open(os.path.join(root, "TABLE.md"), "w", encoding="utf-8") as f:
        f.write("# %s\\n\\n| board | all4 |\\n|---|---|\\n" % title + "".join("| %s | no |\\n" % i for i in order))
def evaluate_row(row, human=None):
    return {"all4": False}
def human_stats(wd):
    return {}
'''
STUB_PIPELINE = '''import json, os, signal, sys, time
PW_TIMEOUT = 600
HT_TIMEOUT = 3600
CODE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
def ctl():
    try:
        with open(os.path.join(CODE, "fx_ctl.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}
def run_one_lockfair(b, root, template, threads, timeout, run_record=None):
    bid = b["id"]
    wd = os.path.join(root, "boards", bid)
    os.makedirs(wd, exist_ok=True)
    if run_record is not None:
        run_record(cmd=template, argv=template.split(), cwd=wd, env=dict(os.environ), wd=wd)
    arm = "on" if "set_on" in root.replace("\\\\", "/").split("/") or "_on" + os.sep in root + os.sep else "off"
    partner = (os.sep + "resume" + os.sep) in (root + os.sep)
    with open(os.path.join(wd, "fx_seen.json"), "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "root": root, "arm": arm, "partner": partner}, f)
    c = ctl()
    time.sleep(0.2)
    if c.get("kill") == [bid, arm] and not partner and not os.path.exists(os.path.join(CODE, "fx_killed.json")):
        with open(os.path.join(CODE, "fx_killed.json"), "w", encoding="utf-8") as f:
            json.dump({"id": bid, "arm": arm}, f)
        pp = int(sys.argv[sys.argv.index("--pool-pid") + 1])
        os.kill(pp, signal.SIGTERM)
        time.sleep(0.5)
        os._exit(1)
    if bid == "b4":
        os._exit(9)
    if partner and c.get("partner_fail"):
        raise RuntimeError("fx partner failure")
    return {"id": bid, "unconnected": 0, "vias": 1, "kinds": [], "kicad_steps": [], "kicad_steps_bench": []}
'''
STUB_KENV = '''def language_now(env=None, is_win=None):
    return {"fx": "language"}
'''
STUB_JENV = '''"""FX-POOL stand-in for box/jenv.py: no KiCad."""
import json, os
def remeasure(jenv, template=None):
    return []
def run_record(argv, cwd=None, env=None, cmd=None, extra=None):
    d = {"argv": list(argv or []), "cwd": cwd, "cmd": cmd,
         "env": {k: v for k, v in sorted((env or {}).items()) if k.startswith(("PCBR_", "PCB_", "KICAD", "XDG_"))}}
    d.update(extra or {})
    return d
def write_run_record(path, rec):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
    os.replace(path + ".tmp", path)
def kicad_cli_record(kicad_cli, env=None):
    return {"fx": True}
'''
STUB_QUIET = '''"""FX-POOL resume stand-in for box/quiet.py: a quiet sample at once; the pool's N-th sample ends it (fx_ctl.json)."""
import json, os, time
HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
def sample(window_s=5.0, own_pid=None):
    try:
        with open(os.path.join(CODE, "fx_ctl.json"), encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        c = {}
    cp = os.path.join(CODE, "fx_samples.json")
    n = (json.load(open(cp, encoding="utf-8")).get("n", 0) if os.path.exists(cp) else 0) + 1
    with open(cp, "w", encoding="utf-8") as f:
        json.dump({"n": n}, f)
    if c.get("die_at_sample") == n and own_pid == os.getpid():
        os._exit(1)
    return {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "window_s": window_s, "platform": "fx",
            "ok": True, "broken": [], "foreign_sum": 0.0, "max_single": 0.0, "system_cores": 0.0, "load1": None,
            "own": [own_pid] if own_pid else [], "top": []}
'''

IDS = ("b1", "b2", "b3", "b4")
TPL = os.path.join(WORK, "tpl")
w(os.path.join(TPL, "kicad", "9.0", "kicad_common.json"), json.dumps({"system": {"language": "English"}}) + "\n")
TH = kcfg.listing(TPL)["listing_sha256"]
JENV = os.path.join(WORK, "JENV.json")
w(JENV, json.dumps({"kicad_config_template": {"path": TPL, "listing_sha256": TH}, "language": {"fx": "language"},
                    "platform": "fx"}, sort_keys=True))
PCB = {}
for k, bid in enumerate(IDS):
    PCB[bid] = os.path.join(WORK, "boards", bid + ".kicad_pcb")
    w(mapped(PCB[bid]), "(kicad_pcb %s)\n" % bid + "#" * (100 * (len(IDS) - k)))
Q = os.path.join(WORK, "q1.json")
w(Q, json.dumps([{"id": b, "pcb": PCB[b], "layers": 2} for b in IDS]))
PROOT = os.path.join(WORK, "judge_pins_fx", "P1")
MAN = {"pin_id": "P1", "boards": {}}
for bid in IDS:
    d = os.path.join(PROOT, "fx", bid)
    for n in pinseed.PIN_FILES:
        w(os.path.join(d, n), "%s %s\n" % (n, bid))
    MAN["boards"][bid] = {"set": "fx", "files": {n: sha(os.path.join(d, n)) for n in pinseed.PIN_FILES},
                          "board_files": {".kicad_pcb": sha(mapped(PCB[bid])), ".kicad_pro": None, ".kicad_dru": None},
                          "report_blocks": {pinseed.VIP_DECL: {"via_in_pad": False, "board": bid}}}
MP = os.path.join(WORK, "REF_PIN_P1.json")
w(MP, json.dumps(MAN, indent=1, sort_keys=True) + "\n")
ENV = dict(os.environ, PCB_KICAD_FX="1", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
for k in [k for k in ENV if k.startswith("PCBR_") and k != "PCBR_DATA"]:
    ENV.pop(k)
ENV["PCBR_DATA"] = os.path.join(WORK, "data")


def make_code(name):
    code = os.path.join(WORK, name, "code")
    os.makedirs(os.path.join(code, "box"), exist_ok=True)
    for n in ("pool.py", "pool_job.py", "run_set.py", "kcfg.py", "pinseed.py"):
        src = os.path.join(R, "box", n)
        if os.path.exists(src):
            shutil.copyfile(src, os.path.join(code, "box", n))
    w(os.path.join(code, "box", "jenv.py"), STUB_JENV)
    w(os.path.join(code, "box", "quiet.py"), STUB_QUIET)
    os.makedirs(os.path.join(code, "router", "py"), exist_ok=True)
    shutil.copyfile(os.path.join(ROUTER, "plat.py"), os.path.join(code, "router", "py", "plat.py"))
    w(os.path.join(code, "router", "py", "bench.py"), STUB_BENCH)
    w(os.path.join(code, "router", "py", "pipeline.py"), STUB_PIPELINE)
    w(os.path.join(code, "harness", "kicad_env.py"), STUB_KENV)
    return code


def run(code, args, timeout=300):
    p = subprocess.run([sys.executable, "-B", os.path.join(code, "box", "pool.py")] + args, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", env=ENV, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def scenario(name, ctl):
    """A stopped pool: its own code tree, plan, sets and out dir; -> dict."""
    d = os.path.join(WORK, name)
    code = make_code(name)
    w(os.path.join(code, "fx_ctl.json"), json.dumps(ctl))
    plan = os.path.join(d, "PLAN_%s.md" % name)
    w(plan, "# FX-POOL resume %s\n\nBoards b1-b4, arms off / on, 1 worker, threads 1, bench timeout 600 s.\n" % name)
    pcbr = os.path.join(d, "pcbr.bin")
    w(pcbr, "fx pcbr\n")
    sets = {"off": os.path.join(d, "set_off"), "on": os.path.join(d, "set_on")}
    out = os.path.join(d, "out")
    rc, so, se = run(code, ["run", "--out", out, "--pcbr", pcbr, "--slots", "1", "--threads", "1", "--queue", "q1", Q,
                            sets["off"], sets["on"], "--env", "PCBR_FX_COMMON=1", "--on-env", "PCBR_FX_ON=1",
                            "--mem-pw", "0.1", "--mem-hard", "0.1", "--timeout", "600", "--timeout-hard", "3600",
                            "--jenv", JENV, "--pin", MP, "--pin-root", PROOT, "--plan", plan])
    w(os.path.join(d, "run1.log"), "rc %s\n--- stdout\n%s\n--- stderr\n%s\n" % (rc, so, se))
    snap = {a: lines(os.path.join(s, "rows.jsonl")) for a, s in sets.items()}
    stopped = rc != 0 and not any(os.path.exists(os.path.join(s, "DONE.json")) for s in sets.values())
    return {"name": name, "dir": d, "code": code, "sets": sets, "out": out, "pcbr": pcbr, "rc1": rc, "rows_before": snap, "stopped": stopped,
            "led_before": rjl(os.path.join(out, "LEDGER.jsonl"))}


def resume(sc, cause="the session ended (fixture stand-in)"):
    args = ["resume", "--out", sc["out"]] + (["--resume-cause", cause] if cause else [])
    rc, so, se = run(sc["code"], args)
    w(os.path.join(sc["dir"], "resume%s.log" % ("" if cause else "_nocause")),
      "rc %s\n--- stdout\n%s\n--- stderr\n%s\n" % (rc, so, se))
    return rc


def lab_of(sc):
    return {norm(v): k for k, v in sc["sets"].items()}


def after_resume(sc):
    """The ledger after the resume event: [[arm, id, attempt, kind]] of the starts (kind partner / fresh)."""
    led = rjl(os.path.join(sc["out"], "LEDGER.jsonl"))
    k = max([i for i, e in enumerate(led) if e.get("event") == "resume"] or [None]) if any(e.get("event") == "resume" for e in led) else None
    if k is None:
        return led, None, []
    lab = lab_of(sc)
    out = []
    for e in led[k + 1:]:
        if e.get("event") == "start":
            sr = e.get("set_root") if e.get("partner") else e.get("root")
            out.append([lab.get(norm(sr or ""), sr), e.get("id"), e.get("attempt"), "partner" if e.get("partner") else "fresh"])
    return led, led[k], out


def ridx(led, rev):
    return led.index(rev) if rev is not None and rev in led else len(led)


def back_to_back(led, after, bid):
    """The board's two starts after index `after`: same slot, between them only the first job's end / abort on it."""
    ss = [i for i, e in enumerate(led) if i > after and e.get("event") == "start" and e.get("id") == bid]
    if len(ss) != 2 or led[ss[0]].get("slot") != led[ss[1]].get("slot"):
        return False
    mid = [e for e in led[ss[0] + 1:ss[1]] if e.get("slot") == led[ss[0]].get("slot")
           and e.get("event") in ("start", "end", "abort")]
    return [e.get("event") for e in mid] in (["end"], ["abort"]) and mid[0].get("id") == bid


def valid_on(sc):
    sys.path.insert(0, os.path.join(R, "tools"))
    try:
        import valid as VAL  # noqa: E402
        ck = VAL.Checker.__new__(VAL.Checker)
        ck.p = {c: [] for c in VAL.CHECKS}
        ck.inputs, ck.covered_rows, ck.not_sep, ck.rj = {}, [], [], []
        ck.g = {"timeout": 600}
        ck.sets = {}
        for a, d in sc["sets"].items():
            rows = rjl(os.path.join(d, "rows.jsonl"))
            st = {"arm": a, "dir": d, "gate": {}, "cfg": rj(os.path.join(d, "set.json"), {}), "recs": rows, "final": {},
                  "order": [], "jobs": rjl(os.path.join(d, "box_meta.jsonl"))}
            for r in rows:
                if r.get("id") not in st["final"]:
                    st["order"].append(r.get("id"))
                    st["final"][r.get("id")] = r
            lg, other = {}, []
            for p in sorted(os.listdir(d)):
                if p.startswith("box_done_") and p.endswith(".jsonl"):
                    for e in rjl(os.path.join(d, p)):
                        (other.append(e) if e.get("id") is None else lg.setdefault(e.get("id"), []).append(e))
            st["ledger"], st["ledger_other"] = lg, other
            ck.sets[a] = st
        ck.runargs = {(lb, bid): rj(os.path.join(d, "boards", bid, "RUNARGS.json")) for lb, d, ids in ck.job_lists() for bid in ids}
        ck.c56f()
        ck.c56q()
        ck.c53d_f9()
        return {c: ck.p[c] for c in ("5.6f", "5.6q", "5.3d", "5.3b")}
    except Exception as e:  # noqa: BLE001
        return {"error": repr(e)}


def common(sc, X, tag):
    """Cases every resumed scenario shares."""
    lab = lab_of(sc)
    led, rev, starts = after_resume(sc)
    case("L %s: stopped before the resume (no DONE.json, the in-flight job's start has no end)" % tag,
         sc["stopped"],
         X["stopped"])
    case("L %s: the resume event" % tag, bool(rev) and rev.get("cause") == "the session ended (fixture stand-in)"
         and (rev.get("stop") or {}).get("marker") in ("DIED", "STOPPED")
         and sorted(norm(x) for x in rev.get("roots") or []) == sorted(norm(x) for x in sc["sets"].values()),
         X["resume event: cause, stop marker (DIED or STOPPED), roots both sets"])
    runs = [e for e in led if e.get("event") == "run"]
    case("L %s: run events" % tag, [len(runs), [e.get("resume") for e in runs],
                                     len({json.dumps(e.get("code_id"), sort_keys=True) for e in runs})],
         X["two run events (resume false, true), one code_id"])
    case("L %s: done" % tag, all(os.path.exists(os.path.join(s, "DONE.json")) for s in sc["sets"].values()),
         X["both sets DONE after the resume"])
    return led, rev, starts, lab


# ---- R1: the stop in b2's first job (on)
X = EXP["R1"]
sc = scenario("R1", {"kill": ["b2", "on"]})
before = list(sc["led_before"])
rc = resume(sc, cause=None)
case("L R1: resume without --resume-cause", [rc != 0, rjl(os.path.join(sc["out"], "LEDGER.jsonl")) == before,
                                             any(os.path.exists(os.path.join(s, "VOID.json")) for s in sc["sets"].values())],
     X["a resume without --resume-cause: refused, the ledger unchanged, no VOID.json"])
rc = resume(sc)
case("L R1: resume rc", rc, 0)
led, rev, starts, lab = common(sc, EXP["common"], "R1")
case("L R1: starts after the resume", starts, X["starts after the resume (arm, id, attempt, kind)"])
case("L R1: b2 back to back", back_to_back(led, ridx(led, rev), "b2"), True)
parts = sorted([lab.get(norm(p.get("root") or "")), p.get("id"), all(os.path.exists(x) for x in p.get("to") or [])]
               for p in (rev or {}).get("partials") or [])
case("L R1: partials", parts, X["partials (arm, id, kept)"])
rows = {a: rjl(os.path.join(s, "rows.jsonl")) for a, s in sc["sets"].items()}
case("L R1: rows", {a: [r.get("id") for r in rs] for a, rs in rows.items()}, X["rows.jsonl ids in order per arm"])
case("L R1: no partner files", [os.path.exists(os.path.join(s, "rows_resume.jsonl")) for s in sc["sets"].values()], [False, False])
case("L R1: valid", valid_on(sc), X["valid 5.6f, 5.6q, 5.3b, 5.3d find nothing"])

# ---- R2: the stop in b2's second job (off); b2 on has its row
X = EXP["R2"]
sc = scenario("R2", {"kill": ["b2", "off"]})
rc = resume(sc)
led, rev, starts, lab = common(sc, EXP["common"], "R2")
case("L R2: starts after the resume", starts, X["starts after the resume (arm, id, attempt, kind)"])
case("L R2: b2 back to back", back_to_back(led, ridx(led, rev), "b2"), True)
parts = sorted([lab.get(norm(p.get("root") or "")), p.get("id"), all(os.path.exists(x) for x in p.get("to") or [])]
               for p in (rev or {}).get("partials") or [])
case("L R2: partials", parts, X["partials (arm, id, kept)"])
case("L R2: the resume names the pair", [[lab.get(norm(j.get("root") or "")), j.get("kind")] for p in (rev or {}).get("pairs") or []
                                         if p.get("id") == "b2" for j in p.get("jobs") or []],
     X["the resume event's pair for b2: [arm, kind] in order"])
on_rows = lines(os.path.join(sc["sets"]["on"], "rows.jsonl"))
case("L R2: A's first row untouched", [x for x in on_rows if json.loads(x).get("id") == "b2"]
     == [x for x in sc["rows_before"]["on"] if json.loads(x).get("id") == "b2"] and len(sc["rows_before"]["on"]) >= 2, True)
rr = rjl(os.path.join(sc["sets"]["on"], "rows_resume.jsonl"))
case("L R2: partner files", [[r.get("id"), r.get("kinds")] for r in rr] + [
    len(rjl(os.path.join(sc["sets"]["on"], "resume_done.jsonl"))), len(rjl(os.path.join(sc["sets"]["on"], "box_meta_resume.jsonl"))),
    os.path.exists(os.path.join(sc["sets"]["off"], "rows_resume.jsonl"))],
     X["on's rows_resume.jsonl [id, kinds], then resume_done and box_meta_resume line counts, then off has a rows_resume.jsonl"])
pd = os.path.join(sc["sets"]["on"], "resume", "b2.r1")
case("L R2: partner dirs", [os.path.isfile(os.path.join(pd, "boards", "b2", "fx_seen.json")),
                            os.path.isfile(os.path.join(pd, "judge", "b2", "PIN.json")),
                            os.path.isdir(os.path.join(pd, "kcfg")),
                            (rj(os.path.join(pd, "boards", "b2", "fx_seen.json"), {}) or {}).get("partner")],
     [True, True, True, True])
rows = {a: rjl(os.path.join(s, "rows.jsonl")) for a, s in sc["sets"].items()}
case("L R2: rows", {a: [r.get("id") for r in rs] for a, rs in rows.items()}, X["rows.jsonl ids in order per arm"])
pev = [e for e in led if e.get("partner")]
case("L R2: partner events", [[e.get("event"), lab.get(norm(e.get("set_root") or "")), e.get("id"),
                               norm(e.get("root") or "") == norm(pd)] for e in pev],
     X["partner events (event, arm, id, root is the resume dir)"])
case("L R2: valid", valid_on(sc), X["valid 5.6f, 5.6q, 5.3b, 5.3d find nothing"])

# ---- R3: the stop between b2's two jobs (the pool's 4th pre-start sample: b2 off's)
X = EXP["R3"]
sc = scenario("R3", {"die_at_sample": 4})
w(os.path.join(sc["code"], "fx_ctl.json"), json.dumps({}))
rc = resume(sc)
led, rev, starts, lab = common(sc, EXP["common"], "R3")
case("L R3: starts after the resume", starts, X["starts after the resume (arm, id, attempt, kind)"])
case("L R3: b2 back to back", back_to_back(led, ridx(led, rev), "b2"), True)
case("L R3: partials", rev.get("partials") if rev else None, X["partials"])
case("L R3: rows", {a: [r.get("id") for r in rjl(os.path.join(s, "rows.jsonl"))] for a, s in sc["sets"].items()},
     X["rows.jsonl ids in order per arm"])
case("L R3: valid", valid_on(sc), X["valid 5.6f, 5.6q, 5.3b, 5.3d find nothing"])

# ---- R4: the stop in b4's second job (off); b4's first (on) ended without a row
X = EXP["R4"]
sc = scenario("R4", {"kill": ["b4", "off"]})
rc = resume(sc)
led, rev, starts, lab = common(sc, EXP["common"], "R4")
case("L R4: starts after the resume", starts, X["starts after the resume (arm, id, attempt, kind)"])
case("L R4: b4 back to back", back_to_back(led, ridx(led, rev), "b4"), True)
rows = {a: rjl(os.path.join(s, "rows.jsonl")) for a, s in sc["sets"].items()}
case("L R4: b4 rows", {a: [r.get("kinds") for r in rs if r.get("id") == "b4"] for a, rs in rows.items()},
     X["b4's rows per arm (kinds)"])
case("L R4: partner files", [len(rjl(os.path.join(sc["sets"]["on"], "rows_resume.jsonl"))),
                             [e.get("event") for e in led if e.get("partner")]],
     X["on's rows_resume.jsonl lines, the partner events"])
case("L R4: valid", valid_on(sc), X["valid 5.6f, 5.6q, 5.3b, 5.3d find nothing"])

# ---- R5: as R2, the partner rerun fails
X = EXP["R5"]
sc = scenario("R5", {"kill": ["b2", "off"], "partner_fail": True})
rc = resume(sc)
led, rev, starts, lab = common(sc, EXP["common"], "R5")
on_rows = lines(os.path.join(sc["sets"]["on"], "rows.jsonl"))
case("L R5: A's first row untouched", [x for x in on_rows if json.loads(x).get("id") == "b2"]
     == [x for x in sc["rows_before"]["on"] if json.loads(x).get("id") == "b2"]
     and [json.loads(x).get("error") for x in on_rows if json.loads(x).get("id") == "b2"] == [None], True)
rr = rjl(os.path.join(sc["sets"]["on"], "rows_resume.jsonl"))
case("L R5: the failed partner row", [[r.get("id"), r.get("kinds")] for r in rr], X["on's rows_resume.jsonl [id, kinds]"])
case("L R5: valid", valid_on(sc), X["valid 5.6f, 5.6q, 5.3b, 5.3d find nothing"])

# ---- R6: as R2, then another binary: VOID
X = EXP["R6"]
sc = scenario("R6", {"kill": ["b2", "off"]})
w(sc["pcbr"], "fx pcbr, another build\n")
rc = resume(sc)
led = rjl(os.path.join(sc["out"], "LEDGER.jsonl"))
voids = {a: rj(os.path.join(s, "VOID.json")) for a, s in sc["sets"].items()}
vi = [i for i, e in enumerate(led) if e.get("event") == "void"]
case("L R6: VOID", [rc != 0, {a: (v or {}).get("diff") for a, v in voids.items()},
                    {a: (v or {}).get("counts_as_a_look") for a, v in voids.items()}, len(vi),
                    [e.get("event") for e in led[(vi[0] + 1 if vi else 0):]] if vi else None],
     X["rc != 0; VOID.json diff per arm; counts_as_a_look; one void event; the events after it"])
rc2, so, se = run(sc["code"], ["close", "--out", sc["out"]])
case("L R6: close refused", [rc2, any(os.path.exists(os.path.join(s, "CLOSED.json")) for s in sc["sets"].values())], [1, False])
rc3 = resume(sc)
case("L R6: a VOID run is never resumed", [rc3 != 0, len(rjl(os.path.join(sc["out"], "LEDGER.jsonl"))) == len(led)], [True, True])

bad = [x for x in RES if not x[1]]
for name, ok_, got_, want_ in RES:
    print("%s %s%s" % ("PASS" if ok_ else "FAIL", name, "" if ok_ else " (got %r, want %r)" % (got_, want_)))
print("FX-POOL-RESUME %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), WORK))
sys.exit(1 if bad else 0)
