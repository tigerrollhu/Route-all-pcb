"""FX-CALLID-E2E: a row the router really makes on the PC carries a call_id wherever valid's 5.9 asks for one, and so
does every kicad_steps.jsonl line its KiCad steps write (coordinator 11-17 11:10, the ruling on Line 32: valid's 5.9
asks every step record of a new look for a call_id, in a row's kicad_steps and kicad_steps_bench and in judge.json, so
every source of those records, each kicad_steps.jsonl line included, must carry one; the valid fixtures so far fed
hand-written rows). Against expected.json, written before the code.

  venv python -B -I tools/fixtures/callid_e2e/run_fx.py --combo <combo tree> --pcbr <pcbr.exe> --board <.kicad_pcb>
         --work <new dir> [--timeout 900] [--threads 2]

--combo: a test tree in a judge pack's layout (tools/combo_tree.py: router\\py + this repo's harness, tools, box); its
router\\py runs the board and its router\\py\\kicad_step.py is the pack's. --pcbr: a pcbr built from the same router
commit's rs. --board: a small PW board (dev run: no pin, no PCB_JENV); it and the .kicad_pro next to it are copied into
<work>\\in first, so nothing is written next to the original.
Run it under a private KiCad config (kcfg_run, pc_first_908): it refuses to start when KICAD_CONFIG_HOME or
KICAD_CACHE_HOME is unset or lies under the user's own %APPDATA% / %LOCALAPPDATA% KiCad folders.
A3 (RULES_GAPS 11-18 09:27, 09:44): run_fixtures starts it under the pin's PCB_JENV and the job's judge-side pair
(<job>\\judge\\config|cache). The bench child alone gets the environment without PCB_JENV (the board run is a dev run)
and with a private byte copy of the given pair under <work>\\kpair (private_pair: the router's leak guard refuses a
judge-side path); the given pair stays this process's. The user's own kicad_common.json is read before and after; a
change fails the run.
Steps: bench.py run (the combo's) on a one-board list with bench's default pipeline command plus --pcbr; the row is
the last of rows.jsonl. Then:
  - valid.writes_call_id(<combo>): the pack's kicad_step.py writes call_id, so its rows are a new look for 5.9;
  - valid's Checker.c59 on the row, given to it as a rejudged copy whose code is the combo: its 5.9 problems, split
    into those about call_id and the rest;
  - every step record in kicad_steps and kicad_steps_bench: a call_id of 32 hex digits;
  - every kicad_steps.jsonl line under the run root: a call_id of 32 hex digits; a record of the row with the line's
    (step, call_id); for each (step, call_id) of the lines, its start lines number the tries of the row's records with
    that key (an inner step's records, one per outer attempt, together).
Heavy: KiCad and pcbr run (a few minutes on a small board). Nothing is deleted.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
ARGV = sys.argv[1:]


def opt(name, default=None):
    return ARGV[ARGV.index(name) + 1] if name in ARGV else default


COMBO, PCBR, BOARD, WORK = opt("--combo"), opt("--pcbr"), opt("--board"), opt("--work")
TIMEOUT, THREADS = int(opt("--timeout", "900")), int(opt("--threads", "2"))
if not (COMBO and PCBR and BOARD and WORK):
    sys.exit("usage: run_fx.py --combo DIR --pcbr EXE --board PCB --work NEWDIR [--timeout S] [--threads N]")
if os.path.exists(WORK):
    sys.exit("FX-CALLID-E2E: --work must be a new folder: %s" % WORK)
user = [os.path.normcase(os.path.join(os.environ.get(v, "?"), "kicad")) for v in ("APPDATA", "LOCALAPPDATA")]
for v in ("KICAD_CONFIG_HOME", "KICAD_CACHE_HOME"):
    x = os.environ.get(v)
    if not x or any(os.path.normcase(os.path.abspath(x)).startswith(u) for u in user):
        sys.exit("FX-CALLID-E2E: %s is %r; run it under a private KiCad config (kcfg_run)" % (v, x))


def _kcfg():
    """box/kcfg.py of this tree (its listing(), JUDGE_MERGED 3.2), loaded without touching sys.path"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("kcfg_callid_e2e", os.path.join(R, "box", "kcfg.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def private_pair(dest):
    """RULES_GAPS 11-18 09:44 (coordinator; way (1) on top of option A): A3's run_fixtures gives this fixture the job's
    judge-side KiCad pair (<job>\\judge\\config, <job>\\judge\\cache), and the router's leak guard refuses that path for
    the board's router calls (ingest.JUDGE_DIRS, check_router_call). A byte copy of the given pair at `dest` (a new
    folder) for the bench child only, refused (exit, before the bench run) unless: no path component of the copy is
    judge / judge_pins; it is under neither %APPDATA% / %LOCALAPPDATA% nor the user's KiCad folders; its listing
    hashes (config, cache; box/kcfg.py listing) are the given pair's. -> (the variables for the bench child, a note
    naming both pairs)."""
    lst = _kcfg().listing
    cfg, cache = os.environ["KICAD_CONFIG_HOME"], os.environ["KICAD_CACHE_HOME"]
    croot, kroot = os.path.dirname(os.path.abspath(cfg)), os.path.dirname(os.path.abspath(cache))
    same = lambda a, b: os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))  # noqa: E731
    probs = ["%s %s is not %s" % (k, g, v) for k, v, g in (("XDG_CONFIG_HOME", croot, os.environ.get("XDG_CONFIG_HOME")),
                                                          ("XDG_CACHE_HOME", kroot, os.environ.get("XDG_CACHE_HOME")))
             if g and not same(g, v)]
    jd = os.environ.get("PCBR_KICAD_JOBDIR")
    if jd and not (same(croot, os.path.join(jd, "config")) and same(kroot, os.path.join(jd, "cache"))):
        probs.append("PCBR_KICAD_JOBDIR %s does not hold the given pair as config and cache" % jd)
    if os.path.exists(dest):
        probs.append("%s exists (a new folder only)" % dest)
    env, hg = {}, None
    if not probs:
        pc, pk = os.path.join(dest, "config"), os.path.join(dest, "cache")
        shutil.copytree(croot, pc, symlinks=True)
        shutil.copytree(kroot, pk, symlinks=True)
        env = {"KICAD_CONFIG_HOME": os.path.join(pc, os.path.basename(os.path.abspath(cfg))),
               "KICAD_CACHE_HOME": os.path.join(pk, os.path.basename(os.path.abspath(cache)))}
        for k, v in (("XDG_CONFIG_HOME", pc), ("XDG_CACHE_HOME", pk), ("PCBR_KICAD_JOBDIR", dest)):
            if os.environ.get(k):
                env[k] = v
        home = os.path.expanduser("~")
        roots = [os.path.normcase(os.path.abspath(x)) for x in (
            os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA"), os.path.join(home, ".config", "kicad"),
            os.path.join(home, ".local", "share", "kicad"), os.path.join(home, ".cache", "kicad")) if x]
        for k, v in sorted(env.items()):
            n = os.path.normcase(os.path.abspath(v))
            if {"judge", "judge_pins"} & {x.lower() for x in re.split(r"[\\/]+", n) if x}:
                probs.append("%s %s has a path component judge / judge_pins" % (k, v))
            if any(n == r or n.startswith(r.rstrip("\\/") + os.sep) for r in roots):
                probs.append("%s %s is under the user's folders %s" % (k, v, roots))
        hg = (lst(croot)["listing_sha256"], lst(kroot)["listing_sha256"])
        hc = (lst(pc)["listing_sha256"], lst(pk)["listing_sha256"])
        if hc != hg:
            probs.append("listing sha256 (config, cache) of the copy %s, of the given pair %s" % (hc, hg))
    if probs:
        sys.exit("FX-CALLID-E2E: private pair refused (RULES_GAPS 11-18 09:44): %s" % "; ".join(probs))
    return env, ("private pair for the bench child: %s; the given pair, kept for this process: %s; listing sha256 "
                 "config %s, cache %s (both pairs)" % (json.dumps(env, sort_keys=True),
                                                       json.dumps({k: os.environ[k] for k in env}, sort_keys=True),
                                                       hg[0], hg[1]))


def user_kicad_common():
    """RULES_GAPS 11-18 09:44 (e): the user's own kicad_common.json, read only: [path, size, sha256] (None, None when
    absent)"""
    import hashlib
    base = os.environ.get("APPDATA") if os.name == "nt" else os.path.join(os.path.expanduser("~"), ".config")
    p = os.path.join(base or "", "kicad", "9.0", "kicad_common.json")
    if not os.path.isfile(p):
        return [p, None, None]
    with open(p, "rb") as f:
        b = f.read()
    return [p, len(b), hashlib.sha256(b).hexdigest()]


UCC0 = user_kicad_common()
print("user kicad_common.json before: %s" % UCC0)
sys.path.insert(0, os.path.join(R, "tools"))
import valid as V  # noqa: E402

EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
RES = []
HEX = re.compile(r"[0-9a-f]{32}")


def is_id(x):
    return isinstance(x, str) and HEX.fullmatch(x) is not None


def case(name, got):
    RES.append((name, got == EXP[name], got, EXP[name]))


# the board, copied
inp = os.path.join(WORK, "in")
os.makedirs(inp)
stem = os.path.splitext(os.path.basename(BOARD))[0]
for ext in (".kicad_pcb", ".kicad_pro"):
    src = os.path.join(os.path.dirname(BOARD), stem + ext)
    if os.path.exists(src):
        shutil.copy2(src, os.path.join(inp, stem + ext))
bid = "e2e_" + re.sub(r"[^A-Za-z0-9_]", "_", stem)[:40]
boards = os.path.join(WORK, "boards.json")
with open(boards, "w", encoding="utf-8") as f:
    json.dump([{"id": bid, "pcb": os.path.join(inp, stem + ".kicad_pcb"), "layers": 2}], f)
root = os.path.join(WORK, "run")
bench = os.path.join(COMBO, "router", "py", "bench.py")
sys.path.insert(0, os.path.dirname(bench))
import bench as B  # noqa: E402  (its default command, as a scored run's)
tmpl = B.DEFAULT_CMD + ' --pcbr "%s"' % PCBR.replace("{", "{{").replace("}", "}}")
# RULES_GAPS 11-18 09:27 / 09:44: the bench child (a dev run) gets this environment without PCB_JENV and with the
# private copy of the given KiCad pair (private_pair); the given pair stays this process's
pair, note = private_pair(os.path.join(WORK, "kpair"))
print(note)
benv = {k: v for k, v in os.environ.items() if k != "PCB_JENV"}
benv.update(pair)
t0 = time.time()
rc = subprocess.call([sys.executable, "-B", bench, "run", boards, root, "--cmd", tmpl, "--threads", str(THREADS),
                      "--timeout", str(TIMEOUT)], env=benv)
secs = round(time.time() - t0, 1)
rows = [json.loads(x) for x in open(os.path.join(root, "rows.jsonl"), encoding="utf-8") if x.strip()] \
    if os.path.exists(os.path.join(root, "rows.jsonl")) else []
row = rows[-1] if rows else {}
ks = row.get("kicad_steps") if isinstance(row.get("kicad_steps"), list) else []
kb = row.get("kicad_steps_bench") if isinstance(row.get("kicad_steps_bench"), list) else []
case("the run made one row, with KiCad step records on the board's side and the bench's",
     {"bench_rc": rc, "rows": len(rows), "kicad_steps": len(ks) > 0, "kicad_steps_bench": len(kb) > 0})

# valid: the pack is a new look; 5.9 on the row
case("valid.writes_call_id(combo): the pack's kicad_step.py writes call_id", V.writes_call_id(COMBO))
c = V.Checker(None)
c.sets = {}
c.rj = [{"dir": root, "final": {bid: row}, "gate": {}, "run": {"code": COMBO}}]
c.fab_types = V.fab_types_of(COMBO)
c.c59()
p59 = c.p["5.9"]
case("valid 5.9 on the row: no problem about call_id", [x for x in p59 if "call_id" in x])
case("valid 5.9 on the row: no other problem", [x for x in p59 if "call_id" not in x])
recs = [s for s in ks + kb if isinstance(s, dict)]
case("every step record of the row (kicad_steps, kicad_steps_bench) has a call_id of 32 hex digits",
     {"records": len(recs) > 0, "all": all(is_id(s.get("call_id")) for s in recs),
      "without": sorted({"%s at %s" % (s.get("step"), s.get("where")) for s in recs if not is_id(s.get("call_id"))})})

# the kicad_steps.jsonl lines under the run root
lines = []
for p in sorted(glob.glob(os.path.join(root, "**", "kicad_steps.jsonl"), recursive=True)):
    for x in open(p, encoding="utf-8"):
        if x.strip():
            lines.append((os.path.relpath(p, root), json.loads(x)))
case("every kicad_steps.jsonl line has a call_id of 32 hex digits",
     {"lines": len(lines) > 0, "all": all(is_id(x.get("call_id")) for _, x in lines),
      "files_without": sorted({p for p, x in lines if not is_id(x.get("call_id"))})})
keys = {(s.get("step"), s.get("call_id")) for s in recs}
case("every kicad_steps.jsonl line has a record of the row with its (step, call_id)",
     sorted({"%s %s" % (x.get("step"), x.get("call_id")) for _, x in lines if (x.get("step"), x.get("call_id")) not in keys}))
starts = {}
for _, x in lines:
    if "rc" not in x:   # a start line: {step, where, call_id, try}; an end line adds rc, cause, s
        k = (x.get("step"), x.get("call_id"))
        starts[k] = starts.get(k, 0) + 1
tries = {}
for s in recs:
    k = (s.get("step"), s.get("call_id"))
    tries[k] = tries.get(k, 0) + len(s.get("tries") or [])
case("per (step, call_id) of the lines: start lines = the tries of the row's records with that key",
     sorted("%s %s: %d start lines, %d tries" % (k[0], k[1], n, tries.get(k, 0)) for k, n in starts.items() if n != tries.get(k, 0)))

with open(os.path.join(WORK, "observed.json"), "w", encoding="utf-8") as f:
    json.dump({"bench_rc": rc, "seconds": secs, "row_id": row.get("id"), "kinds": row.get("kinds"),
               "records": [[s.get("step"), s.get("where"), s.get("call_id"), len(s.get("tries") or [])] for s in recs],
               "jsonl": [[p, x] for p, x in lines], "valid_5_9": p59}, f, indent=1)
nbad = [r for r in RES if not r[1]]
for name, ok, got_, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %s, want %s)" % (json.dumps(got_)[:1500], json.dumps(want))))
UCC1 = user_kicad_common()   # RULES_GAPS 11-18 09:44 (e)
print("user kicad_common.json after: %s%s" % (UCC1, "" if UCC1 == UCC0 else " CHANGED: the run fails"))
print("FX-CALLID-E2E %s: %d cases, %d failed (combo %s; pcbr %s; %s s; work %s)" % (
    "PASS" if not nbad and UCC1 == UCC0 else "FAIL", len(RES), len(nbad), COMBO, PCBR, secs, WORK))
sys.exit(1 if nbad or UCC1 != UCC0 else 0)
