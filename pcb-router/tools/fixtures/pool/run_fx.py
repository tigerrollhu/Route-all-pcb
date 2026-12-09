"""FX-POOL (L; AUDIT_CODE_PLAN 3.3, R2-16, 1.7, M04 / M05 on the pool): box/pool.py and box/pool_job.py against
expected.json, both written before the code.

  venv python -B -I tools/fixtures/pool/run_fx.py [--work DIR] [--router DIR]

A stub code tree under <work>/code: this repo's box/pool.py, pool_job.py, run_set.py, kcfg.py, pinseed.py (copied),
the router's py/plat.py (--router, default C:\\Users\\notin\\pcb-route-data\\wt\\router_l1\\py; copied, read only), and
stand-ins: box/jenv.py (no KiCad: remeasure finds no difference, the run record as a plain dict), box/quiet.py (a
sample at once; the first N samples broken, N from <code>/fx_loud.json), router/py/bench.py, router/py/pipeline.py,
harness/kicad_env.py. The stand-in pipeline.run_one_lockfair writes the run record, records what the job saw in
<set>/boards/<id>/fx_seen.json and starts no board command; b3 raises in the driver, b4's job process exits (code 9)
without a row. A config template, JENV.json, a plan file and a pin for b1-b4 are written by hand. The pool runs 2 slots
over one queue and two arms (off, on). tools/valid.py (this repo's) reads the run's 5.6f, 5.6q and 5.3b / 5.3d. No
KiCad, no pcbr; everything is under --work (default a new temp folder); nothing is deleted.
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

EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
ARGV = sys.argv[1:]
WORK = os.path.abspath(ARGV[ARGV.index("--work") + 1]) if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_pool_")
ROUTER = ARGV[ARGV.index("--router") + 1] if "--router" in ARGV else r"C:\Users\notin\pcb-route-data\wt\router_l1\py"
RES = []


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


def norm(p):
    return os.path.normcase(os.path.normpath(os.path.abspath(str(p))))


def same(a, b):
    return a is not None and b is not None and norm(a) == norm(b)


if os.path.exists(os.path.join(WORK, "out")):
    raise SystemExit("exists %s (give a new --work)" % os.path.join(WORK, "out"))

T = EXP["L t2r originals sha256 (byte for byte, not edited)"]
for rel, want in T.items():
    case("L t2r original %s" % rel, sha(os.path.join(R, *rel.split("/"))), want)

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
                    if r["id"] not in out:   # the first row of an id is its row (JM:330; bench.load_rows, router 5399542)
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
STUB_PIPELINE = '''import json, os, time
PW_TIMEOUT = 600
HT_TIMEOUT = 3600
KEYS = ("PCB_JENV", "KICAD_CONFIG_HOME", "XDG_CONFIG_HOME", "KICAD_CACHE_HOME", "XDG_CACHE_HOME", "PCBR_KICAD_JOBDIR",
        "PCBR_KICAD_LOCK", "PCBR_FX_COMMON", "PCBR_FX_ON")
def run_one_lockfair(b, root, template, threads, timeout, run_record=None):
    bid = b["id"]
    wd = os.path.join(root, "boards", bid)
    os.makedirs(wd, exist_ok=True)
    jd = os.path.join(root, "judge", bid)
    files = sorted(os.path.relpath(os.path.join(dp, n), jd).replace(os.sep, "/") for dp, _, fn in os.walk(jd) for n in fn)
    if run_record is not None:
        run_record(cmd=template, argv=template.split(), cwd=wd, env=dict(os.environ), wd=wd)
    seen = {"template": template, "judge_files": files, "env": {k: os.environ.get(k) for k in KEYS}, "pid": os.getpid(),
            "timeout": timeout}
    with open(os.path.join(wd, "fx_seen.json"), "w", encoding="utf-8") as f:
        json.dump(seen, f)
    time.sleep(0.3)
    if bid == "b3":
        raise RuntimeError("fx driver exception")
    if bid == "b4":
        os._exit(9)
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
STUB_QUIET = '''"""FX-POOL stand-in for box/quiet.py: a sample at once; the first N broken (N in <code>/fx_loud.json, counted down)."""
import json, os, time
HERE = os.path.dirname(os.path.abspath(__file__))
LOUD = os.path.join(os.path.dirname(HERE), "fx_loud.json")
def sample(window_s=5.0, own_pid=None):
    n = 0
    try:
        with open(LOUD, encoding="utf-8") as f:
            n = int(json.load(f).get("left", 0))
    except (OSError, ValueError):
        n = 0
    broken = []
    if n > 0:
        broken = ["single"]
        with open(LOUD, "w", encoding="utf-8") as f:
            json.dump({"left": n - 1}, f)
    return {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "window_s": window_s, "platform": "fx",
            "ok": not broken, "broken": broken, "foreign_sum": 1.5 if broken else 0.0, "max_single": 1.5 if broken else 0.0,
            "system_cores": 0.0, "load1": None, "own": [own_pid] if own_pid else [], "top": [], "own_pid": own_pid,
            "sampler_pid": os.getpid()}
'''

CODE = os.path.join(WORK, "code")
os.makedirs(os.path.join(CODE, "box"), exist_ok=True)
for n in ("pool.py", "pool_job.py", "run_set.py", "kcfg.py", "pinseed.py"):
    src = os.path.join(R, "box", n)
    if os.path.exists(src):
        shutil.copyfile(src, os.path.join(CODE, "box", n))
w(os.path.join(CODE, "box", "jenv.py"), STUB_JENV)
w(os.path.join(CODE, "box", "quiet.py"), STUB_QUIET)
os.makedirs(os.path.join(CODE, "router", "py"), exist_ok=True)
shutil.copyfile(os.path.join(ROUTER, "plat.py"), os.path.join(CODE, "router", "py", "plat.py"))
w(os.path.join(CODE, "router", "py", "bench.py"), STUB_BENCH)
w(os.path.join(CODE, "router", "py", "pipeline.py"), STUB_PIPELINE)
w(os.path.join(CODE, "harness", "kicad_env.py"), STUB_KENV)
POOL = os.path.join(CODE, "box", "pool.py")
LOUD = os.path.join(CODE, "fx_loud.json")

TPL = os.path.join(WORK, "tpl")
w(os.path.join(TPL, "kicad", "9.0", "kicad_common.json"), json.dumps({"system": {"language": "English"}}) + "\n")
TH = kcfg.listing(TPL)["listing_sha256"]
JENV = os.path.join(WORK, "JENV.json")
w(JENV, json.dumps({"kicad_config_template": {"path": TPL, "listing_sha256": TH}, "language": {"fx": "language"},
                    "platform": "fx"}, sort_keys=True))
PCBR = os.path.join(WORK, "pcbr.bin")
w(PCBR, "fx pcbr\n")
PLAN = os.path.join(WORK, "PLAN_fx.md")
w(PLAN, "# FX-POOL table plan\n\nBoards b1-b4, arms off / on, 2 workers, threads 1, bench timeout 600 s.\n")

IDS = ("b1", "b2", "b3", "b4")
PCB = {}
WIN_DATA = r"C:\Users\notin\pcb-route-data"


def mapped(p):
    """Where router plat.map_path sends a queue's board path in the pool's processes (PCBR_DATA = <work>/data below):
    a path under C:\\Users\\notin\\pcb-route-data goes under PCBR_DATA. The board files are written there, so the
    fixture runs the same under any --work."""
    q = p.replace("/", "\\")
    if q.lower().startswith(WIN_DATA.lower() + "\\"):
        return os.path.join(WORK, "data", *[x for x in q[len(WIN_DATA):].split("\\") if x])
    return p


for k, bid in enumerate(IDS):
    PCB[bid] = os.path.join(WORK, "boards", bid + ".kicad_pcb")
    w(mapped(PCB[bid]), "(kicad_pcb %s)\n" % bid + "#" * (100 * (len(IDS) - k)))   # b1 largest
Q = os.path.join(WORK, "q1.json")
w(Q, json.dumps([{"id": b, "pcb": PCB[b], "layers": 2} for b in IDS]))


def make_pin(root):
    man = {"pin_id": "P1", "boards": {}}
    for bid in IDS:
        d = os.path.join(root, "fx", bid)
        for n in pinseed.PIN_FILES:
            w(os.path.join(d, n), "%s %s\n" % (n, bid))
        man["boards"][bid] = {"set": "fx", "files": {n: sha(os.path.join(d, n)) for n in pinseed.PIN_FILES},
                              "board_files": {".kicad_pcb": sha(mapped(PCB[bid])), ".kicad_pro": None, ".kicad_dru": None},
                              "report_blocks": {pinseed.VIP_DECL: {"via_in_pad": False, "board": bid}}}
    return man


PROOT = os.path.join(WORK, "judge_pins_fx", "P1")
MAN = make_pin(PROOT)
MP = os.path.join(WORK, "REF_PIN_P1.json")
w(MP, json.dumps(MAN, indent=1, sort_keys=True) + "\n")
ENV = dict(os.environ, PCB_KICAD_FX="1", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
for k in [k for k in ENV if k.startswith("PCBR_") and k != "PCBR_DATA"]:
    ENV.pop(k)
ENV["PCBR_DATA"] = os.path.join(WORK, "data")
REG = os.path.join(WORK, "data", "runs", "PLAN_RUNS.jsonl")


def run(args, timeout=300):
    p = subprocess.run([sys.executable, "-B", POOL] + args, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=ENV, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def pool_args(out, off, on, proot=PROOT, jenv=True, pin=True, plan=True):
    a = ["run", "--out", out, "--pcbr", PCBR, "--slots", "2", "--threads", "1", "--queue", "q1", Q, off, on,
         "--env", "PCBR_FX_COMMON=1", "--on-env", "PCBR_FX_ON=1", "--mem-pw", "0.1", "--mem-hard", "0.1",
         "--timeout", "600", "--timeout-hard", "3600"]
    if jenv:
        a += ["--jenv", JENV]
    if pin:
        a += ["--pin", MP, "--pin-root", proot]
    if plan:
        a += ["--plan", PLAN]
    return a


def nothing_made(out, *sets):
    return not os.path.exists(out) and not any(os.path.exists(os.path.join(s, "set.json")) for s in sets)


# ---- refusals
F = EXP["refusals"]
ok = True
for k, kw in enumerate(({"jenv": False}, {"pin": False}, {"plan": False})):
    o, s0, s1 = os.path.join(WORK, "out0_%d" % k), os.path.join(WORK, "s0_%d_off" % k), os.path.join(WORK, "s0_%d_on" % k)
    rc, so, se = run(pool_args(o, s0, s1, **kw))
    ok = ok and rc != 0 and nothing_made(o, s0, s1)
case("L refusal: no --jenv / --pin / --plan", ok,
     F["L a run without --jenv, --pin or --plan is refused and makes no out dir and no set"])
PBAD = os.path.join(WORK, "judge_pins_bad", "P1")
make_pin(PBAD)
w(os.path.join(PBAD, "fx", "b2", "human_stats.json"), "changed\n")
o1 = os.path.join(WORK, "out1")
rc, so, se = run(pool_args(o1, os.path.join(WORK, "s1_off"), os.path.join(WORK, "s1_on"), proot=PBAD))
case("L refusal: bad pin", rc != 0 and nothing_made(o1, os.path.join(WORK, "s1_off"), os.path.join(WORK, "s1_on"))
     and not rjl(REG), F["L a pin whose file is off its sha256 stops the run before any set, out dir or plan line exists"])

# ---- the run
OUT = os.path.join(WORK, "out")
SETS = {"off": os.path.join(WORK, "set_off"), "on": os.path.join(WORK, "set_on")}
w(LOUD, json.dumps({"left": 2}))
rc, so, se = run(pool_args(OUT, SETS["off"], SETS["on"]))
w(os.path.join(WORK, "pool_run.log"), "rc %s\n--- stdout\n%s\n--- stderr\n%s\n" % (rc, so, se))
case("L run: rc 0", rc, 0)

S = EXP["sets"]
cfgs = {a: rj(os.path.join(d, "set.json"), {}) or {} for a, d in SETS.items()}
case("L sets: environment and pin", all(
    c.get("environment_id") == sha(JENV) and (c.get("pin") or {}).get("id") == "P1"
    and (c.get("pin") or {}).get("manifest_sha256") == sha(MP) and os.path.exists(os.path.join(SETS[a], "JENV.json"))
    and sha(os.path.join(SETS[a], "JENV.json")) == sha(JENV) for a, c in cfgs.items()),
     S["L each arm's set.json: environment_id = sha256 of JENV.json, pin id and manifest sha256; JENV.json a byte copy"])
pools = {a: c.get("pool") if isinstance(c.get("pool"), dict) else {} for a, c in cfgs.items()}
case("L sets: pool block", all(p.get("driver") == "pool" and same(p.get("ledger"), os.path.join(OUT, "LEDGER.jsonl"))
                               and p.get("workers") == 2 and c.get("workers") == 2 for p, c in
                               ((pools[a], cfgs[a]) for a in SETS))
     and pools["off"].get("job_order") == pools["on"].get("job_order"),
     S["L each arm's set.json pool: driver pool, ledger <out>/LEDGER.jsonl, workers = slots (= set.json workers), the same job order in both"])
lab = {norm(d): a for a, d in SETS.items()}
order = [[lab.get(norm(x[0]), x[0]), x[1]] for x in (pools["off"].get("job_order") or [])]
case("L sets: job order", order, S["L set.json job order [set dir, id]: largest first; off then on for even k, on then off for odd k"])
ARM_SAME = ("threads", "workers", "limits", "timeout", "timeout_hard", "from_stage", "redo", "mem_hard_gb", "mem_pw_gb",
            "mem_frac", "mem_action")
case("L sets: arms agree", all(cfgs["off"].get(k) == cfgs["on"].get(k) for k in ARM_SAME)
     and cfgs["off"].get("code_id") and cfgs["off"].get("code_id") == cfgs["on"].get("code_id")
     and cfgs["off"].get("plan_sha256") == cfgs["on"].get("plan_sha256") == sha(PLAN)
     and sorted(norm(x) for x in cfgs["off"].get("run_roots") or []) == sorted(norm(x) for x in SETS.values())
     and cfgs["off"].get("run_roots") == cfgs["on"].get("run_roots") and cfgs["off"].get("run_id") == cfgs["on"].get("run_id"),
     S["L the arms' set.json agree in ARM_SAME, code_id, plan_sha256 (the plan's), run_roots (both set dirs) and run_id"])
case("L sets: arm env", cfgs["off"].get("env") == {"PCBR_FX_COMMON": "1"}
     and cfgs["on"].get("env") == {"PCBR_FX_COMMON": "1", "PCBR_FX_ON": "1"}
     and (cfgs["off"].get("env_pcbr") or {}).get("PCBR_FX_COMMON") == "1" and "PCBR_FX_ON" not in (cfgs["off"].get("env_pcbr") or {})
     and (cfgs["on"].get("env_pcbr") or {}).get("PCBR_FX_ON") == "1",
     S["L the on arm's env holds --env and --on-env, the off arm's --env only; env_pcbr records them"])
pj = rj(os.path.join(OUT, "POOL.json"), {}) or {}
case("L sets: POOL.json", [pj.get("order"), pj.get("slots"), (pj.get("run_env") or {}).get("PCB_KICAD_FX")],
     S["L POOL.json: order [queue, arm, id], slots, run_env holding a PCB_KICAD key set for the run (A4)"])

P = EXP["plan"]
led = rjl(os.path.join(OUT, "LEDGER.jsonl"))
starts = [e for e in led if e.get("event") == "start"]
ends = [e for e in led if e.get("event") in ("end", "abort")]
reg = [x for x in rjl(REG) if x.get("plan_sha256") == sha(PLAN)]
own = {a: rjl(os.path.join(d, "PLAN_RUNS.jsonl")) for a, d in SETS.items()}
first_t = starts[0].get("t") if starts else None
case("L plan: lines before the first job", len(reg) == 2 and all(len(own[a]) == 1 for a in SETS)
     and {norm(x.get("root")) for x in reg} == {norm(d) for d in SETS.values()}
     and first_t is not None and all((x.get("t") or "9") <= first_t for x in reg)
     and all(x.get("resume") is False for x in reg),
     P["L R2-16: both arms' start lines in the machine register and in each set's PLAN_RUNS.jsonl, none a resume, written before the first job's start"])
r_off = [x for x in reg if same(x.get("root"), SETS["off"])]
r_on = [x for x in reg if same(x.get("root"), SETS["on"])]
case("L plan: first start and arm", bool(r_off and r_on) and r_off[0].get("arm_of") is None
     and r_off[0].get("plan_run") == r_off[0].get("run_id") and (r_on[0].get("arm_of") or {}).get("root") is not None
     and same((r_on[0].get("arm_of") or {}).get("root"), SETS["off"]) and r_on[0].get("plan_run") == r_off[0].get("plan_run")
     and sorted(norm(x) for x in r_off[0].get("run_roots") or []) == sorted(norm(x) for x in SETS.values()),
     P["L the first job's arm (off) has the run's first start (arm_of null, plan_run its run_id); the on arm's arm_of names it; run_roots both set dirs"])

L = EXP["ledger"]
ev0 = led[0] if led else {}
case("L ledger: run event", ev0.get("event") == "run" and sorted(norm(x) for x in ev0.get("roots") or []) == sorted(norm(d) for d in SETS.values())
     and ev0.get("code_id") == cfgs["off"].get("code_id") and ev0.get("workers") == 2 and isinstance(ev0.get("pid"), int)
     and ev0.get("resume") is False,
     L["L the first event is the pool's run event: roots both set dirs, the sets' code_id, workers 2, the pool's pid, resume false"])
case("L ledger: start order", [[lab.get(norm(e.get("root")), e.get("root")), e.get("id")] for e in starts],
     L["L the starts in ledger order are set.json's job order"])
okp = len(starts) == 8
for bid in IDS:
    ss = [e for e in starts if e.get("id") == bid]
    if len(ss) != 2 or ss[0].get("slot") != ss[1].get("slot"):
        okp = False
        continue
    s0, s1 = led.index(ss[0]), led.index(ss[1])
    between = [e for e in led[s0 + 1:s1] if e.get("slot") == ss[0].get("slot") and e.get("event") in ("start", "end", "abort")]
    if [e.get("event") for e in between] not in (["end"], ["abort"]) or between[0].get("id") != bid:
        okp = False
case("L ledger: pairs back to back", okp,
     L["L each board's two jobs on one slot, back to back on it: between them only the first job's end or abort on that slot"])
keys_ok = all(all(k in e for k in ("run_id", "q", "arm", "id", "attempt", "slot", "root")) and e.get("attempt") == 0
              for e in starts + ends) and len(ends) == 8
case("L ledger: event keys", keys_ok, L["L start / end / abort events carry run_id, q, arm, id, attempt 0, slot and root"])
ek = sorted((lab.get(norm(e.get("root"))), e.get("id"), e.get("event"), e.get("recorded"), e.get("rc")) for e in ends)
case("L ledger: ends", [[a, i, k, r] + ([c] if k == "abort" else []) for a, i, k, r, c in ek],
     L["L b1-b3: an end event each, recorded true; b4: an abort event each, recorded false, rc 9 (no end event: 5.9 counts ends)"])
case("L ledger: end copies", all(e.get("job_dir") and ((e.get("kcfg") or {}).get("board") or {}).get("listing_sha256") == TH
                                 and ((e.get("kcfg") or {}).get("judge") or {}).get("listing_sha256") == TH
                                 for e in ends if e.get("event") == "end") and len(ends) == 8,
     L["L end events carry job_dir and kcfg board / judge with the template's listing hash (3.4)"])
case("L ledger: no other events", sorted({e.get("event") for e in led}), L["L the events of a clean run"])

J = EXP["jobs"]
seen = {(a, b): rj(os.path.join(d, "boards", b, "fx_seen.json")) for a, d in SETS.items() for b in IDS}
slot_of = {(lab.get(norm(e.get("root"))), e.get("id")): e.get("slot") for e in starts}
ok_copies, ok_split, ok_jenv, ok_judge, ok_lock, ok_jlock, copies = True, True, True, True, True, True, []
want_judge = sorted(["PIN.json", pinseed.VIP_DECL_FILE] + [pinseed.PLACE.get(n, n).replace(os.sep, "/") for n in pinseed.PIN_FILES])
for (a, b), s in seen.items():
    if not s:
        ok_copies = ok_split = ok_jenv = ok_judge = ok_lock = ok_jlock = False
        continue
    kd = [d for d in sorted(os.listdir(os.path.join(SETS[a], "kcfg"))) if d == b or d.startswith(b + ".r")]
    if len(kd) != 1:
        ok_copies = False
        continue
    jd = os.path.join(SETS[a], "kcfg", kd[0])
    bcopy, jcopy = os.path.join(jd, "board", "config"), os.path.join(jd, "judge", "config")
    for c in (bcopy, jcopy):
        copies.append(norm(c))
        if not (os.path.isdir(c) and kcfg.listing(c)["listing_sha256"] == TH):
            ok_copies = False
    e = s.get("env") or {}
    jvar = e.get("KICAD_CONFIG_HOME") or e.get("XDG_CONFIG_HOME") or ""
    tmpl = s.get("template") or ""
    if bcopy not in tmpl or jcopy in tmpl or not norm(jvar).startswith(norm(jcopy)):
        ok_split = False
    if not same(e.get("PCB_JENV"), os.path.join(SETS[a], "JENV.json")):
        ok_jenv = False
    if s.get("judge_files") != want_judge:
        ok_judge = False
    if '"PCBR_KICAD_LOCK=%s"' % os.path.join(OUT, "locks", "w%s.lock" % slot_of.get((a, b))) not in tmpl:
        ok_lock = False
    if not same(e.get("PCBR_KICAD_LOCK"), os.path.join(OUT, "locks", "j%s.lock" % slot_of.get((a, b)))):
        ok_jlock = False
case("L jobs: copies", ok_copies, J["L every job had its own board and judge copies under <set>/kcfg/<id>, each with the template's listing hash"])
case("L jobs: no shared copy", [len(copies), len(set(copies))], J["L no config copy is used by two jobs (8 jobs, 16 copies)"])
case("L jobs: board / judge split", ok_split, J["L the board copy's variables are in the board command, the judge copy's in the job process"])
case("L jobs: PCB_JENV", ok_jenv, J["L PCB_JENV in the job process is the set's JENV.json"])
case("L jobs: judge dir seeded", ok_judge, J["L the job's judge/<id> holds the pin's seal, declaration and files before the pipeline runs"])
case("L jobs: board lock", ok_lock, J["L the board command's KiCad lock is the slot's <out>/locks/w<K>.lock (the same for both arms of a board)"])
case("L jobs: judge lock", ok_jlock, J["L the judge step's KiCad lock (the job process's PCBR_KICAD_LOCK) is the slot's <out>/locks/j<K>.lock"])
pids = [s.get("pid") for s in seen.values() if s]
case("L jobs: own processes", len(pids) == 8 and len(set(pids)) == 8 and ev0.get("pid") not in pids,
     J["L every job ran in its own process, not the pool's"])
case("L jobs: own_pid", len(ends) == 8 and all(e.get("own_pid") == ev0.get("pid") for e in ends if e.get("event") == "end"),
     J["L the job's rule-6 samples count the pool's process tree as ours (end event own_pid = the pool's pid)"])

Q6 = EXP["rule6"]
fl = {a: rjl(os.path.join(d, "FOREIGN.log")) for a, d in SETS.items()}
ok6 = len(starts) == 8
for e in starts:
    a = lab.get(norm(e.get("root")))
    pre = [x for x in fl.get(a, []) if x.get("id") == e.get("id") and x.get("phase") == "pre" and (x.get("t") or "9") <= (e.get("t") or "")]
    if not pre or not pre[-1].get("ok") or pre[-1].get("own_pid") != ev0.get("pid"):
        ok6 = False
case("L rule 6: pre samples", ok6, Q6["L every job's pre-start samples are in its arm's FOREIGN.log, taken by the pool (own_pid its pid), the last before its start quiet"])
case("L rule 6: b1 off waited", [x.get("ok") for x in fl.get("off", []) if x.get("id") == "b1" and x.get("phase") == "pre"],
     Q6["L the first job (b1 off) started after its third sample (two broken)"])
ra_ok = True
for a, d in SETS.items():
    for b in ("b1", "b2", "b3"):
        ra = rj(os.path.join(d, "boards", b, "RUNARGS.json"), {}) or {}
        fb = ra.get("foreign") or {}
        if ra.get("foreign_load") is not False or fb.get("log") != "FOREIGN.log" or fb.get("samples") != 0 \
                or not (fb.get("pre") or {}).get("ok") or ra.get("timeout_s") != 600:
            ra_ok = False
case("L rule 6: run records", ra_ok, Q6["L run records of b1-b3: foreign_load false, foreign {log FOREIGN.log, samples 0, pre quiet}, timeout_s 600"])
metas = {a: rjl(os.path.join(d, "box_meta.jsonl")) for a, d in SETS.items()}
case("L rule 6: box_meta", {a: sorted([m.get("id"), m.get("foreign_load")] for m in ms) for a, ms in metas.items()},
     Q6["L box_meta.jsonl: b1-b3, foreign_load false"])

W = EXP["rows"]
rows = {a: rjl(os.path.join(d, "rows.jsonl")) for a, d in SETS.items()}
ledg = {a: [x for p in sorted(os.listdir(d)) if p.startswith("box_done_") for x in rjl(os.path.join(d, p)) if x.get("id")]
        if os.path.isdir(d) else [] for a, d in SETS.items()}


def of(rs, bid):
    return [r for r in rs if r.get("id") == bid]


case("L rows: b1 b2", all(len(of(rows[a], b)) == 1 and of(rows[a], b)[0].get("kinds") == []
                          and (of(rows[a], b)[0].get("pin_check") or {}).get("ok") is True
                          and (("PCBR_FX_ON" in (of(rows[a], b)[0].get("run_env_pcbr") or {})) == (a == "on"))
                          for a in SETS for b in ("b1", "b2")),
     W["L b1, b2: one row per arm, kinds [], pin_check ok, run_env_pcbr has the on key on the on arm only"])
case("L rows: b3", all(len(of(rows[a], "b3")) == 1 and of(rows[a], "b3")[0].get("kinds") == ["error"]
                       and of(rows[a], "b3")[0].get("crash") is False for a in SETS),
     W["L b3 (driver exception): one row per arm, kinds [error], crash false; no rerun"])
case("L rows: b4", all(len(of(rows[a], "b4")) == 1 and of(rows[a], "b4")[0].get("kinds") == ["missing board"]
                       and not of(ledg[a], "b4") for a in SETS),
     W["L b4 (job process died, no row): one kind-7 row per arm from the close step, no ledger entry for it"])
case("L rows: rows = ledger", all(len(of(rows[a], b)) == len(of(ledg[a], b)) == 1 for a in SETS for b in ("b1", "b2", "b3")),
     W["L every non-kind-7 id has as many rows as box_done ledger entries (valid 5.3b)"])

N = EXP["finish"]
closed = {a: rj(os.path.join(d, "CLOSED.json"), {}) or {} for a, d in SETS.items()}
case("L finish: markers", all(os.path.exists(os.path.join(d, "DONE.json")) and os.path.exists(os.path.join(d, "TABLE.md"))
                              and [c.get("written") for c in closed[a].get("closes") or []] == [["b4"]]
                              for a, d in SETS.items()),
     N["L each set has DONE.json, TABLE.md and CLOSED.json with one close naming b4"])
pdone = rj(os.path.join(OUT, "POOL_DONE.json"), {}) or {}
ps = pdone.get("sets") or {}
case("L finish: POOL_DONE", {k: [v.get("rows"), v.get("error_rows"), v.get("kind7_rows")] for k, v in ps.items()},
     N["L POOL_DONE.json per set: rows 4, error rows (not kind 7) 1, kind-7 rows 1"])
rc, so, se = run(["close", "--out", OUT])
try:
    cl = json.loads(so.strip().splitlines()[-1])
except (ValueError, IndexError):
    cl = None
case("L finish: close again", rc == 0 and isinstance(cl, dict) and cl.get("closed") == {"q1_off": [], "q1_on": []},
     N["L close after the finish writes nothing more"])

V = EXP["valid"]
sys.path.insert(0, os.path.join(R, "tools"))
try:
    import valid as VAL  # noqa: E402  (this repo's checker)
    ck = VAL.Checker.__new__(VAL.Checker)
    ck.p = {c: [] for c in VAL.CHECKS}
    ck.inputs, ck.covered_rows, ck.not_sep, ck.rj = {}, [], [], []
    ck.g = {"timeout": 600}
    ck.sets = {}
    for a, d in SETS.items():
        st = {"arm": a, "dir": d, "gate": {}, "cfg": cfgs[a], "recs": rows[a], "final": {}, "order": [], "jobs": metas[a]}
        for r in st["recs"]:
            if r.get("id") not in st["final"]:   # the first row of an id is its row (JM:330; valid.first_rows)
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
    got = {c: ck.p[c] for c in ("5.6f", "5.6q", "5.3d", "5.3b")}
except Exception as e:  # noqa: BLE001
    got = {"error": repr(e)}
case("L valid: 5.6f 5.6q 5.3b 5.3d on the run", got, V["L tools/valid.py's 5.6f, 5.6q, 5.3b and 5.3d find nothing in the run (one pool, the ledger, the samples)"])

C = EXP["close"]
OUT2 = os.path.join(WORK, "out2")
S2 = {"off": os.path.join(WORK, "died_off"), "on": os.path.join(WORK, "died_on")}
for a, d in S2.items():
    w(os.path.join(d, "set.json"), json.dumps({"queue": Q, "layers": None, "only": None, "only_file": None, "limit": None,
                                               "run_id": "R1", "plan": PLAN, "plan_sha256": sha(PLAN)}))
    w(os.path.join(d, "rows.jsonl"), json.dumps({"id": "b1", "unconnected": 0, "kinds": []}) + "\n")
    w(os.path.join(d, "box_done_R1.jsonl"), json.dumps({"id": "b1", "error": None, "kinds": []}) + "\n")
w(os.path.join(OUT2, "POOL.json"), json.dumps({"queues": [{"name": "q1", "queue": Q, "sets": S2}], "pid": None}))
rc, so, se = run(["close", "--out", OUT2])
k7 = {a: sorted(r["id"] for r in rjl(os.path.join(d, "rows.jsonl")) if "missing board" in (r.get("kinds") or [])) for a, d in S2.items()}
case("L close: died pool", [rc, k7, any(os.path.exists(os.path.join(d, "CLOSED.json")) for d in S2.values())],
     C["L close on a pool that died with unfinished boards: refused (rc 1), no kind-7 row, no CLOSED.json (v2 F9: resumed, not closed)"])

ST = EXP["steps"]
tsv = os.path.join(WORK, "kicad_steps.tsv")
argline = "python signoff.py %s x" % os.path.join(SETS["off"], "boards", "b1")
w(tsv, "seen_utc\tstart\targs\tload1\tcgroup_gb\tpid\n2099-01-01T00:00:00Z\t0\t%s\t0.1\t1.0\t42\n" % argline)
rc, so, se = run(["steps", "--out", OUT, "--tsv", tsv])
st_rows = []
try:
    with open(os.path.join(OUT, "KICAD_STEPS.tsv"), encoding="utf-8") as f:
        hd = f.readline().rstrip("\n").split("\t")
        st_rows = [dict(zip(hd, x.rstrip("\n").split("\t"))) for x in f if x.strip()]
except OSError:
    pass
case("L steps: matched", rc == 0 and len(st_rows) == 1 and st_rows[0].get("arm") == "off" and st_rows[0].get("id") == "b1"
     and st_rows[0].get("step") == "signoff", ST["L a KiCad step line under a job's work dir is matched to its arm and id"])

R2 = EXP["refusals"]
rc, so, se = run(pool_args(OUT, os.path.join(WORK, "s3_off"), os.path.join(WORK, "s3_on")))
case("L refusal: out exists", rc != 0 and not os.path.exists(os.path.join(WORK, "s3_off", "set.json")),
     R2["L an out dir that exists is refused"])
o4 = os.path.join(WORK, "out4")
n_reg = len(rjl(REG))
rc, so, se = run(pool_args(o4, os.path.join(WORK, "s4_off"), os.path.join(WORK, "s4_on")))
case("L refusal: plan ran", rc != 0 and nothing_made(o4, os.path.join(WORK, "s4_off"), os.path.join(WORK, "s4_on"))
     and len(rjl(REG)) == n_reg,
     R2["L the same plan again on the same board list (a second run, no --rerun-of) is refused before any set, out dir or line exists"])

# ---- K, PCBR_S0_FILL1 on the pool (JUDGE_MERGED A2 (a); coordinator 11-17): every arm's set.json carries the s0_fill1
# block (run_set.s0_fill1); a scored pool run with PCBR_S0_FILL1 in force on an arm and a plan that does not declare it
# is refused before any out dir, set or plan line exists; a plan that names PCBR_S0_FILL1=1 lets it run
KF = EXP.get("K s0_fill1 (A2 (a))") or {}
case("K2 each arm's set.json of the run carries s0_fill1 (the switch not in force)",
     {a: c.get("s0_fill1") for a, c in cfgs.items()}, KF.get("K2 the run's set.json s0_fill1, per arm"))
PK1 = os.path.join(WORK, "PLAN_k1.md")
w(PK1, "# FX-POOL K1 plan\n\nBoards b1-b4, arms off / on; no switch declared.\n")
o5 = os.path.join(WORK, "out_k1")
s5 = (os.path.join(WORK, "k1_off"), os.path.join(WORK, "k1_on"))
n_reg = len(rjl(REG))
a5 = pool_args(o5, s5[0], s5[1])
a5[a5.index("--plan") + 1] = PK1
rc, so, se = run(a5 + ["--on-env", "PCBR_S0_FILL1=1"])
case("K1 a scored pool run with PCBR_S0_FILL1=1 on an arm and a plan that does not declare it is refused",
     {"refused": rc != 0, "nothing made": nothing_made(o5, *s5) and len(rjl(REG)) == n_reg, "names A2 (a)": "A2 (a)" in (se + so)},
     KF.get("K1 --on-env PCBR_S0_FILL1=1, the plan does not name it"))
PK3 = os.path.join(WORK, "PLAN_k3.md")
w(PK3, "# FX-POOL K3 plan\n\nBoards b1-b4, arms off / on. Declared switch: PCBR_S0_FILL1=1 on the on arm.\n")
o6 = os.path.join(WORK, "out_k3")
s6 = {"off": os.path.join(WORK, "k3_off"), "on": os.path.join(WORK, "k3_on")}
a6 = pool_args(o6, s6["off"], s6["on"])
a6[a6.index("--plan") + 1] = PK3
rc, so, se = run(a6 + ["--on-env", "PCBR_S0_FILL1=1"])
w(os.path.join(WORK, "pool_k3.log"), "rc %s\n--- stdout\n%s\n--- stderr\n%s\n" % (rc, so, se))
case("K3 a plan that names PCBR_S0_FILL1=1: the run goes; set.json s0_fill1 per arm",
     {"rc": rc, "s0_fill1": {a: (rj(os.path.join(d, "set.json"), {}) or {}).get("s0_fill1") for a, d in s6.items()}},
     KF.get("K3 --on-env PCBR_S0_FILL1=1, the plan names PCBR_S0_FILL1=1"))

bad = [x for x in RES if not x[1]]
for name, ok_, got_, want_ in RES:
    print("%s %s%s" % ("PASS" if ok_ else "FAIL", name, "" if ok_ else " (got %r, want %r)" % (got_, want_)))
print("FX-POOL %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), WORK))
sys.exit(1 if bad else 0)
