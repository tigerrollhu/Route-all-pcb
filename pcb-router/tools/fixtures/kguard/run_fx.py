"""FX-KGUARD: the KiCad launch guard (JUDGE_MERGED 2.1 "A KiCad launch in the pack that does not go through
`kicad_step.run` raises a named error before any KiCad process starts"; coordinator 11-17 12:5x on J's line 34:
option (a), items 1-5, and the second 12:5x message: KiCad's own Python refuses a start by the pack without
kicad_step's mark, a python3 not started by the pack runs as before). Against expected.json, written before the code.

  venv python -B -I tools/fixtures/kguard/run_fx.py --combo <combo tree> --work <new dir> [--real]

--combo: a test tree in a judge pack's layout (tools/combo_tree.py: router\\py + harness, tools, box). Every module
is the combo's. Two fresh venvs are made in <work> from this interpreter (python -m venv --without-pip) and the
combo's harness/kicad_guard.py is installed into them by its own `install` command: v_kpy as KiCad's Python
(--kicad-python: the start check), v_venv as the pack's venv (the hook only). A stand-in KiCad root <work>\\fakek holds
copies of Windows' whoami.exe as bin\\python.exe and bin\\kicad-cli.exe (fixture fix 11-17 13:1x: the first
version's empty files made cmd.exe wait on Windows' "can't run" prompt in the run before the code): a start the guard
lets through runs whoami (rc 1 on any argument, no output to us), one it refuses raises KicadLaunchOutsideStep.
The calib_time case runs router py/calib_time.py from the combo, byte for byte the router commit's (its sha256 is in
expected.json), in v_venv with no PCB_KICAD_ROOT: its own KICAD_PY is the real KiCad's, and the guard must refuse it.
When v_venv has no guard (the code before), that case is not run, so no KiCad starts.
--real (heavy: real kicad-cli and KiCad's Python, a few seconds each; run it under kcfg_run with pc_first_908 in the
heavy slot): kicad_env.py run --, jenv.kicad_cli_record and f1_run.kicad_versions start the real KiCad through
kicad_step.run, and a direct start of the real kicad-cli is refused.
It refuses to start unless KICAD_CONFIG_HOME and KICAD_CACHE_HOME are set outside the user's own KiCad folders.
Linux (Line 53, coordinator 11-18 06:2x; before: Windows' whoami.exe only, so the box stopped at the first copy): the
stand-ins are `#!/bin/sh` scripts (exit 1 on any argument), mode 755, <work>/fakek/bin/kicad-cli and
<work>/fakek/bin/python named to kicad_env by PCB_KICAD_CLI / PCB_KICAD_PY (kicad_env.py:36-37; PCB_KICAD_ROOT is the
PC's override), <work>/other/kicad-cli; the user's own folders are kicad_env.user_config_dirs' Linux three; under
PCB_JENV the children get JENV.json's PCB_KICAD_LANG (the box's language is the environment's, JM 3.2; on the PC it is
the job copy's). The wants that differ are expected.json's "linux" section: os.spawnv is os.py's fork and exec there
(the guard refuses the exec in the forked copy, os.py exits it 127, no KiCad process starts), and calib_time.py is a
PC script (its KICAD_PY the PC's path, free_gb starts powershell), so its run is the PC's case only.
Nothing is deleted.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ARGV = sys.argv[1:]


def opt(name, default=None):
    return ARGV[ARGV.index(name) + 1] if name in ARGV else default


COMBO, WORK, REAL = opt("--combo"), opt("--work"), "--real" in ARGV
if not (COMBO and WORK):
    sys.exit("usage: run_fx.py --combo DIR --work NEWDIR [--real]")
if os.path.exists(WORK):
    sys.exit("FX-KGUARD: --work must be a new folder: %s" % WORK)
COMBO = os.path.abspath(COMBO)
ON_PC = os.name == "nt"
if ON_PC:
    user = [os.path.normcase(os.path.join(os.environ.get(v, "?"), "kicad")) for v in ("APPDATA", "LOCALAPPDATA")]
else:   # Line 53: kicad_env.user_config_dirs' Linux folders
    _h = os.path.expanduser("~")
    user = [os.path.join(_h, ".config", "kicad"), os.path.join(_h, ".cache", "kicad"),
            os.path.join(_h, ".local", "share", "kicad")]
for v in ("KICAD_CONFIG_HOME", "KICAD_CACHE_HOME"):
    x = os.environ.get(v)
    if not x or any(os.path.normcase(os.path.abspath(x)).startswith(u) for u in user):
        sys.exit("FX-KGUARD: %s is %r; run it under a private KiCad config (kcfg_run)" % (v, x))
os.makedirs(WORK)
EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
RES = []
CHILD = os.path.join(HERE, "kguard_child.py")
GUARD = os.path.join(COMBO, "harness", "kicad_guard.py")


def case(name, got, want):
    RES.append((name, got == want, got, want))


def jenv_lang():
    """Linux under PCB_JENV: JENV.json's PCB_KICAD_LANG (a job's language on the box), else None"""
    if ON_PC or not os.environ.get("PCB_JENV"):
        return None
    try:
        return (json.load(open(os.environ["PCB_JENV"], encoding="utf-8")).get("language") or {}).get("PCB_KICAD_LANG")
    except (OSError, ValueError, AttributeError):
        return None


JLANG = jenv_lang()


def base_env(**extra):
    """this process's environment without PCBR_ keys, PYTHONPATH or a KiCad program override (PCB_KICAD_ROOT; on Linux
    also PCB_KICAD_PY / PCB_KICAD_CLI, which the PC's kicad_env does not read), on Linux under PCB_JENV JENV.json's
    PCB_KICAD_LANG, plus `extra`"""
    e = {k: v for k, v in os.environ.items() if not k.startswith("PCBR_") and k not in ("PYTHONPATH", "PYTHONHOME",
                                                                                       "PCB_KICAD_ROOT", "PCB_KICAD_PY",
                                                                                       "PCB_KICAD_CLI")}
    if JLANG:
        e["PCB_KICAD_LANG"] = JLANG
    e.update(extra)
    return e


def child(mode, env=None):
    p = subprocess.run([sys.executable, "-B", CHILD, COMBO, mode, WORK], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env or base_env(), timeout=900)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"child failed": "rc %s: %s" % (p.returncode, (p.stderr or "")[-600:])}


root = os.path.join(WORK, "fakek")
if ON_PC:
    KPY, KCLI, OTHER = (os.path.join(root, "bin", "python.exe"), os.path.join(root, "bin", "kicad-cli.exe"),
                        os.path.join(WORK, "other", "kicad-cli.exe"))
    KENV = {"PCB_KICAD_ROOT": root}
else:   # Line 53: the box's KiCad programs are named by PCB_KICAD_PY / PCB_KICAD_CLI (kicad_env.py:36-37)
    KPY, KCLI, OTHER = (os.path.join(root, "bin", "python"), os.path.join(root, "bin", "kicad-cli"),
                        os.path.join(WORK, "other", "kicad-cli"))
    KENV = {"PCB_KICAD_PY": KPY, "PCB_KICAD_CLI": KCLI}
for p in (KPY, KCLI, OTHER):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if ON_PC:
        shutil.copyfile(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "whoami.exe"), p)
    else:
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(p, 0o755)
LX = EXP.get("linux", {})

# ---- module, programs
M = EXP["module"]
r = child("module")
case("module: kicad_env exports KicadLaunchOutsideStep (a RuntimeError)", r.get("exports"), M["exports"])
case("module: importing kicad_env installs the guard (sys.pcb_kicad_guard, its error the same class)", r.get("installed"),
     M["installed"])
case("module: kicad_step's child mark is the guard's (PCBR_KICAD_STEP_CHILD)", r.get("mark"), M["mark"])
case("module: the guard is the combo's harness/kicad_guard.py", r.get("guard_file"), M["guard_file"])
P = EXP["programs"]
r = child("programs")
case("programs: kicad_env's KICAD_PY is a KiCad Python of the guard's (defaults)", r.get("py"), P["py"])
case("programs: kicad_env's KICAD_CLI is a kicad-cli of the guard's (defaults)", r.get("cli"), P["cli"])
r = child("programs", base_env(**KENV))
if ON_PC:
    case("programs: the same with PCB_KICAD_ROOT set", [r.get("py"), r.get("cli")], P["with PCB_KICAD_ROOT"])
else:
    case("programs: the same with PCB_KICAD_PY / PCB_KICAD_CLI set (the stand-ins)", [r.get("py"), r.get("cli")],
         LX["programs with PCB_KICAD_PY / PCB_KICAD_CLI"])
r = child("linux_programs")
case("programs: kicad_env's Linux branch (stand-in plat), defaults", r.get("defaults"), P["linux defaults"])
case("programs: kicad_env's Linux branch, PCB_KICAD_PY / PCB_KICAD_CLI set", r.get("PCB_KICAD_PY / PCB_KICAD_CLI set"),
     P["linux set"])

# ---- launches in a process that imported kicad_env
L = EXP["launch"] if ON_PC else dict(EXP["launch"], **LX["launch"])
r = child("launch")
for k, want in L.items():
    case("launch: " + k, r.get(k, r.get("child failed")), want)

# ---- kicad_step's child mark
K = EXP["mark"]
r = child("mark")
case("mark: kicad_step.run's program gets PCBR_KICAD_STEP_CHILD = its call_id", r.get("kicad_step.run"), K["run"])
case("mark: pipeline._s0_try's program gets PCBR_KICAD_STEP_CHILD = the step's call_id", r.get("pipeline._s0_try"), K["s0"])

# ---- the three places and kicad_env.py run --, through kicad_step.run (kicad_step.run replaced by a recorder)
R = EXP["record"]
r = child("record")
for k, want in R.items():
    case("through kicad_step.run: " + k, r.get(k, r.get("child failed")), want)


# ---- the two venvs: install, the start check, the venv hook, calib_time
def venv(name, kicad_python):
    d = os.path.join(WORK, name)
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", d], check=True, capture_output=True, timeout=600)
    py = os.path.join(d, "Scripts", "python.exe") if os.name == "nt" else os.path.join(d, "bin", "python")
    if not os.path.isfile(GUARD):
        return py, None
    p = subprocess.run([py, GUARD, "install"] + (["--kicad-python"] if kicad_python else []), capture_output=True,
                       text=True, env=base_env(), timeout=120)
    try:
        return py, json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return py, None


V = EXP["venvs"]
kpy_v, inst_k = venv("v_kpy", True)
venv_v, inst_v = venv("v_venv", False)
case("install --kicad-python: the copy and the .pth in the venv's site-packages", bool(inst_k) and inst_k.get("kicad_python") is True
     and all(os.path.isfile(f) for f in inst_k.get("files", [])), V["install kicad-python"])
case("install: the copy and the .pth (hook only)", bool(inst_v) and inst_v.get("kicad_python") is False
     and all(os.path.isfile(f) for f in inst_v.get("files", [])), V["install venv"])
chk = subprocess.run([venv_v, GUARD, "check"], capture_output=True, text=True, env=base_env(), timeout=120) if inst_v else None
case("check: the venv's copy equals the combo's file", bool(chk) and chk.returncode == 0, V["check"])
outside = os.path.join(WORK, "plain", "s.py")
pack = os.path.join(WORK, "pack")
inside = os.path.join(pack, "tools", "s.py")
for p in (outside, inside):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write("import os, sys\nopen(sys.argv[1], 'w').write('ran')\nprint('ran')\n")
with open(os.path.join(pack, "PACKAGE.json"), "w", encoding="utf-8") as f:
    f.write("{}\n")


def start(py, script, env, tag):
    flag = os.path.join(WORK, "flag_%s.txt" % tag)
    argv = [py, "-B", script, flag] if script else [py, "-c", "open(%r, 'w').write('ran'); print('ran')" % flag]
    p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120)
    named = "KicadLaunchOutsideStep" in (p.stderr or "")
    return [p.returncode, os.path.exists(flag), named]


S = EXP["start check"]
case("start check: KiCad's Python, a script outside any pack, no PCBR_ key: runs as before (not started by the pack)",
     start(kpy_v, outside, base_env(), "a"), S["outside, no PCBR_"])
case("start check: the same script with a PCBR_ key and no mark: refused, named, the script never ran",
     start(kpy_v, outside, base_env(PCBR_X="1"), "b"), S["outside, PCBR_"])
case("start check: a script under a pack's code root (PACKAGE.json), no PCBR_ key: refused",
     start(kpy_v, inside, base_env(), "c"), S["inside a pack"])
case("start check: -c with a PCBR_ key: refused", start(kpy_v, None, base_env(PCBR_X="1"), "d"), S["-c, PCBR_"])
case("start check: a PCBR_ key and kicad_step's mark: runs", start(kpy_v, outside, base_env(PCBR_X="1", PCBR_KICAD_STEP_CHILD="m" * 32), "e"),
     S["mark"])
case("start check: this venv's python (not KiCad's) with a PCBR_ key: runs", start(venv_v, outside, base_env(PCBR_X="1"), "f"),
     S["venv python, PCBR_"])
code = ("import sys; sys.path[:0] = [%r, %r]; import kicad_step; "
        "d = %r; import os; os.makedirs(d, exist_ok=True)\n"
        "with kicad_step.context('fx', log=os.path.join(d, 'kicad_steps.jsonl')):\n"
        "    out, err = kicad_step.run('fx_kpy', [%r, '-B', %r, %r], reports=[], env=dict(os.environ))\n"
        "print('OUT=' + out.strip())\n") % (os.path.join(COMBO, "router", "py"), os.path.join(COMBO, "harness"),
                                           os.path.join(WORK, "kstep"), kpy_v, inside, os.path.join(WORK, "flag_g.txt"))
p = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, encoding="utf-8", errors="replace",
                   env=base_env(PCBR_X="1"), timeout=300)
case("start check: the pack's script started through kicad_step.run with a PCBR_ key: runs",
     ["OUT=ran" in p.stdout, os.path.exists(os.path.join(WORK, "flag_g.txt"))], S["through kicad_step.run"])
# K, 11-17 (coordinator on J's finding, M26 U x the guard): a replay record of S0 holds the env without kicad_step's mark
# (pipeline._s0_replay; _s0_try marks only its own start). kicad_step.replay_attempt must give the replay's program the
# mark (the record's call_id) and start it inside launch_scope, in a driver that imported kicad_env (the guard on).
RP = EXP["replay"]


def replay(tag, prog, extra_env):
    flag = os.path.join(WORK, "flag_%s.txt" % tag)
    ev = os.path.join(WORK, "replay_%s" % tag)
    rc_code = ("import sys, os, json; sys.path[:0] = [%r, %r]; import kicad_env, kicad_step\n"
               "kicad_step.USER_CFG_WIN = False\n"
               "rec = {'format': 1, 'step': 'strip', 'where': 'S0', 'call_id': %r, 'process': 'kicad-python',\n"
               "       'argv': [%r, '-B', %r, %r], 'reports': [], 'watch': [], 'timeout': 120, 'no_rerun': [],\n"
               "       'ok_rcs': [0], 'inner': False, 'env': {'PCBR_X': '1'}, 'job': None, 'tries': 3}\n"
               "try:\n"
               "    att = kicad_step.replay_attempt(rec, 1, env=dict(os.environ), evidence=%r)\n"
               "    out = [None, att.get('rc')]\n"
               "except Exception as ex:\n"
               "    out = [type(ex).__name__, None]\n"
               "print('REPLAY=' + json.dumps(out))\n") % (os.path.join(COMBO, "router", "py"), os.path.join(COMBO, "harness"),
                                                          "c" * 32, prog, inside, flag, ev)
    q = subprocess.run([sys.executable, "-B", "-c", rc_code], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=base_env(**extra_env), timeout=300)
    line = [x for x in (q.stdout or "").splitlines() if x.startswith("REPLAY=")]
    got = json.loads(line[-1][7:]) if line else ["child failed: %s" % (q.stderr or "")[-400:], None]
    err = ""
    for n in (os.listdir(ev) if os.path.isdir(ev) else []):
        if n.startswith("stderr"):
            err += open(os.path.join(ev, n), encoding="utf-8", errors="replace").read()
    return got + [os.path.exists(flag), "KicadLaunchOutsideStep" in err]


case("replay: kicad_step.replay_attempt of S0's record (no mark in it), a PCBR_ key, KiCad's Python with the start check: "
     "runs (the mark is the record's call_id)", replay("h", kpy_v, {}), RP["start check"])
case("replay: the same in a driver whose guard sees the program as KiCad's Python (%s): "
     "not refused in the driver, the stand-in runs (rc 1)" % ("PCB_KICAD_ROOT = the stand-in root" if ON_PC else
                                                              "PCB_KICAD_PY / PCB_KICAD_CLI = the stand-ins"),
     replay("i", KPY, KENV)[:2], RP["launch guard"])
H = EXP["venv hook"]
hook_s = os.path.join(WORK, "plain", "launch_fake.py")
with open(hook_s, "w", encoding="utf-8") as f:
    f.write("import subprocess, sys\nsubprocess.run([sys.argv[1], '-c', 'pass'])\n")
p = subprocess.run([venv_v, "-B", hook_s, KPY], capture_output=True, text=True,
                   encoding="utf-8", errors="replace", env=base_env(**KENV), timeout=120)
case("venv hook: a script that never imports kicad_env, started by the venv's python, launches KiCad's Python: refused",
     [p.returncode != 0, "KicadLaunchOutsideStep" in p.stderr],
     H["refused"])

C = EXP["calib_time"]
ct = os.path.join(COMBO, "router", "py", "calib_time.py")
case("calib_time: py/calib_time.py is the router commit's blob, byte for byte (a CRLF checkout read as LF)",
     hashlib.sha256(open(ct, "rb").read().replace(b"\r\n", b"\n")).hexdigest(),
     C["sha256"])
ctw = os.path.join(WORK, "calib")
os.makedirs(os.path.join(ctw, "k9"))
with open(os.path.join(ctw, "boards.json"), "w", encoding="utf-8") as f:
    json.dump([{"id": "H01_fx"}], f)
if not ON_PC:   # Line 53: a PC script; on the box it would stop at free_gb's powershell before any KiCad start
    cts = open(ct, encoding="utf-8").read()
    case("calib_time: not run on Linux: py/calib_time.py is a PC script (its KICAD_PY the PC's KiCad9 python.exe, "
         "free_gb starts powershell), so it starts no KiCad on the box",
         [bool(re.search(r'^KICAD_PY = r"C:\\[^"\n]*\\bin\\python\.exe"$', cts, re.M)),
          bool(re.search(r'\["powershell", "-NoProfile"', cts))], LX["calib_time is a PC script"])
elif inst_v:
    p = subprocess.run([venv_v, "-B", ct, "all", os.path.join(ctw, "boards.json"), os.path.join(ctw, "k9"),
                        os.path.join(ctw, "run")], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=base_env(), timeout=600)
    tail = (p.stderr or "")[-1500:]
    got = [p.returncode != 0, "KicadLaunchOutsideStep" in tail, bool(re.search(r"calib_time\.py\", line 123", tail)),
           os.path.exists(os.path.join(ctw, "run", "01_fx"))]
else:
    got = "not run: the venv has no guard"
if ON_PC:
    case("calib_time: `calib_time.py all` in the venv, its KICAD_PY the real KiCad's: refused at its line 123, no board run",
         got, C["refused"])

# ---- static: the box scripts' helper and the guard's install
B = EXP["box scripts"]
for f in ("box.sh", "install.sh"):
    t = open(os.path.join(COMBO, "box", f), encoding="utf-8").read()
    m = re.search(r"kpriv\s*\(\)\s*\{(.*?)\n\}", t, re.S)
    body = m.group(1) if m else ""
    case("box/%s: kpriv runs kicad_env.py with the venv's python, not python3" % f,
         [bool(m), "kicad_env.py" in body, bool(re.search(r"(^|[\s;])(/usr/bin/)?python3\s", body))], B["kpriv"])
t = open(os.path.join(COMBO, "box", "install.sh"), encoding="utf-8").read()
case("box/install.sh: installs the guard into the venv and into KiCad's Python",
     ["kicad_guard.py\" install" in t or "kicad_guard.py install" in t, "--kicad-python" in t], B["install"])

if REAL:
    E = EXP["real"]
    r = child("real", dict(os.environ))
    for k, want in E.items():
        case("real: " + k, r.get(k, r.get("child failed")), want)

nbad = [x for x in RES if not x[1]]
for name, ok, got, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
print("FX-KGUARD %s: %d cases, %d failed (combo %s, work %s)" % ("PASS" if not nbad else "FAIL", len(RES), len(nbad),
                                                                 COMBO, WORK))
sys.exit(1 if nbad else 0)
