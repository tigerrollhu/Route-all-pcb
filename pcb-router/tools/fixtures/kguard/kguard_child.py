"""FX-KGUARD's child: one mode per process, its results as one JSON line on stdout (the last line).

  python -B kguard_child.py <combo> <mode> <work>

Modes: module, programs, linux_programs, launch, mark, record, real (see run_fx.py). The combo's harness and router\\py
come first on sys.path; nothing of this repo's own tree is imported.
"""
import json
import os
import subprocess
import sys

COMBO, MODE, WORK = sys.argv[1], sys.argv[2], sys.argv[3]
for p in (os.path.join(COMBO, "router", "py"), os.path.join(COMBO, "harness"), os.path.join(COMBO, "tools"),
          os.path.join(COMBO, "box")):
    sys.path.insert(0, p)
OUT = {}


def outcome(fn):
    """refused (KicadLaunchOutsideStep), ok:<value>, or other:<exception class>"""
    try:
        r = fn()
        return "ok:%s" % (r if isinstance(r, (int, str)) else type(r).__name__)
    except Exception as e:  # noqa: BLE001
        return "refused" if type(e).__name__ == "KicadLaunchOutsideStep" else "other:%s" % type(e).__name__


ON_PC = os.name == "nt"


def fake_root():
    """the stand-ins run_fx.py made: Windows whoami.exe copies, on Linux #!/bin/sh scripts (Line 53)"""
    root = os.path.join(WORK, "fakek")
    if ON_PC:
        return root, os.path.join(root, "bin", "python.exe"), os.path.join(root, "bin", "kicad-cli.exe")
    return root, os.path.join(root, "bin", "python"), os.path.join(root, "bin", "kicad-cli")


def use_stand_ins():
    """kicad_env's KiCad programs are the stand-ins: PCB_KICAD_ROOT on the PC; PCB_KICAD_PY / PCB_KICAD_CLI on Linux
    (kicad_env.py:36-37; Line 53, coordinator 11-18 06:2x)"""
    root, kpy, kcli = fake_root()
    if ON_PC:
        os.environ["PCB_KICAD_ROOT"] = root
    else:
        os.environ.update({"PCB_KICAD_PY": kpy, "PCB_KICAD_CLI": kcli})


if MODE == "module":
    import kicad_env
    import kicad_step
    err = getattr(kicad_env, "KicadLaunchOutsideStep", None)
    st = getattr(sys, "pcb_kicad_guard", None)
    OUT["exports"] = bool(err) and issubclass(err, RuntimeError) and err.__name__ == "KicadLaunchOutsideStep"
    OUT["installed"] = st is not None and st.error is err
    try:
        import kicad_guard
        OUT["mark"] = getattr(kicad_step, "GUARD_CHILD_ENV", None) == kicad_guard.STEP_CHILD_ENV
        OUT["guard_file"] = os.path.normcase(os.path.abspath(kicad_guard.__file__)) == os.path.normcase(
            os.path.join(COMBO, "harness", "kicad_guard.py"))
    except ImportError:
        OUT["mark"] = OUT["guard_file"] = False

elif MODE == "programs":
    import kicad_env
    try:
        import kicad_guard
        pr = kicad_guard.kicad_programs()
        n = lambda p: os.path.normcase(os.path.abspath(p))  # noqa: E731
        OUT["py"] = n(kicad_env.KICAD_PY) in [n(p) for p in pr["py"]]
        OUT["cli"] = n(kicad_env.KICAD_CLI) in [n(p) for p in pr["cli"]]
    except ImportError:
        OUT["py"] = OUT["cli"] = False

elif MODE == "linux_programs":
    # kicad_env's Linux branch run with a stand-in plat (IS_WIN False), against kicad_guard.kicad_programs(is_win=False)
    import types
    plat = types.ModuleType("plat")
    plat.IS_WIN = False
    plat.data = lambda *parts: "/root/pcbr/data/" + "/".join(parts)
    sys.modules["plat"] = plat
    res = {}
    for label, env in (("defaults", {}), ("PCB_KICAD_PY / PCB_KICAD_CLI set",
                                          {"PCB_KICAD_PY": "/opt/k/bin/python3", "PCB_KICAD_CLI": "/opt/k/bin/kicad-cli"})):
        for k in ("PCB_KICAD_PY", "PCB_KICAD_CLI", "PCB_KICAD_ROOT"):
            os.environ.pop(k, None)
        os.environ.update(env)
        g = {"__file__": os.path.join(COMBO, "harness", "kicad_env.py"), "__name__": "kicad_env_linux"}
        src = open(os.path.join(COMBO, "harness", "kicad_env.py"), encoding="utf-8").read()
        try:
            exec(compile(src, g["__file__"], "exec"), g)
            import kicad_guard
            pr = kicad_guard.kicad_programs(dict(os.environ), is_win=False)
            res[label] = [g["KICAD_PY"] in pr["py"], g["KICAD_CLI"] in pr["cli"]]
        except Exception as e:  # noqa: BLE001
            res[label] = "error %s" % type(e).__name__
    OUT.update(res)

elif MODE == "launch":
    root, kpy, kcli = fake_root()
    use_stand_ins()
    import kicad_env  # noqa: F401  (installs the guard)
    other = os.path.join(WORK, "other", "kicad-cli.exe" if ON_PC else "kicad-cli")
    T = {
        "subprocess.run([KiCad's Python, ...])": lambda: subprocess.run([kpy, "x.py"]),
        "subprocess.Popen([kicad-cli, 'version'])": lambda: subprocess.Popen([kcli, "version"]),
        "subprocess.run(['x'], executable=KiCad's Python)": lambda: subprocess.run(["x"], executable=kpy),
        "a kicad-cli in another folder": lambda: subprocess.run([other, "version"]),
        "shell=True 'kicad-cli version'": lambda: subprocess.run("kicad-cli version", shell=True),
        "shell=True with kicad-cli's quoted path": lambda: subprocess.run('"%s" version' % kcli, shell=True),
        "os.system of KiCad's Python": lambda: os.system('"%s" -c pass' % kpy),
        "os.spawnv of KiCad's Python": lambda: os.spawnv(os.P_WAIT, kpy, [kpy, "-c", "pass"]),
        "'python' by name, found on PATH in KiCad's bin": lambda: subprocess.run(
            ["python", "-c", "pass"], env=dict(os.environ, PATH=os.path.dirname(kpy))),
        "timeout 5 <KiCad's Python>": lambda: subprocess.run(["timeout", "5", kpy, "-c", "pass"]),
        "this venv's python": lambda: subprocess.run([sys.executable, "-c", "pass"]).returncode,
        "'python' by name, found on PATH in this venv": lambda: subprocess.run(
            ["python", "-c", "pass"], env=dict(os.environ, PATH=os.path.dirname(sys.executable))).returncode,
        "shell=True 'echo ok' (no KiCad word)": lambda: subprocess.run("echo ok", shell=True, capture_output=True).returncode,
    }
    for k, fn in T.items():
        OUT[k] = outcome(fn)
    # os.execv in a process of its own (a start it lets through replaces that process)
    p = subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path[:0] = %r; import kicad_env, os; "
                        "os.execv(%r, [%r, \"-c\", \"pass\"])" % (sys.path[:4], kpy, kpy)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=dict(os.environ))
    OUT["os.execv of KiCad's Python"] = "refused" if "KicadLaunchOutsideStep" in (p.stderr or "") else "ran: rc %s" % p.returncode
    import kicad_step
    log = os.path.join(WORK, "launch_steps", "kicad_steps.jsonl")
    os.makedirs(os.path.dirname(log), exist_ok=True)

    def through_run():
        with kicad_step.context("fx", log=log):
            return kicad_step.run("fx_probe", [kcli, "version"], reports=[], ok_rcs=(0, 1))
    OUT["kicad_step.run([kicad-cli, 'version'])"] = outcome(through_run)
    import pipeline

    def through_s0():
        r = pipeline._s0_try([kpy, "-c", "pass"], 30, dict(os.environ), [], "fx_s0", 1, [], "fx")
        return r[0]
    OUT["pipeline._s0_try([KiCad's Python, ...])"] = outcome(through_s0)
    st = getattr(sys, "pcb_kicad_guard", None)
    OUT["refusals recorded"] = len(st.refused) if st else 0

elif MODE == "mark":
    import kicad_step
    import pipeline
    pr = [sys.executable, "-c", "import os; print('MARK=' + os.environ.get('PCBR_KICAD_STEP_CHILD', ''))"]
    log = os.path.join(WORK, "mark_steps", "kicad_steps.jsonl")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with kicad_step.context("fx", log=log):
        try:
            out, _ = kicad_step.run("fx_mark", pr, reports=[])
        except Exception as e:  # noqa: BLE001
            out = "error %s" % type(e).__name__
    m = [x[5:] for x in out.splitlines() if x.startswith("MARK=")]
    OUT["kicad_step.run"] = bool(m) and len(m[0]) == 32 and all(c in "0123456789abcdef" for c in m[0])
    try:
        rc, out2, err2, dt, att, t0 = pipeline._s0_try(pr, 60, dict(os.environ), [], "fx_s0", 1, [], "fx",
                                                        call_id="ab" * 16)
        m2 = [x[5:] for x in out2.splitlines() if x.startswith("MARK=")]
        OUT["pipeline._s0_try"] = m2 == ["ab" * 16]
    except Exception as e:  # noqa: BLE001
        OUT["pipeline._s0_try"] = "error %s" % type(e).__name__

elif MODE in ("record", "real"):
    if MODE == "record":   # no real KiCad here, whatever the code (fixture fix 11-17 13:1x)
        use_stand_ins()
    import kicad_step
    import kicad_env
    calls = []
    if MODE == "record":
        root, kpy, kcli = fake_root()

        def rec(step, argv, reports, **kw):
            calls.append([step, [os.path.basename(str(argv[0]))] + [str(a) for a in argv[1:]]])
            return ("9.0.8\nPCBNEW 9.0.8\n3.11.0\n", "")
        kicad_step.run = rec
    else:
        kpy, kcli = kicad_env.KICAD_PY, kicad_env.KICAD_CLI

    def take():
        got = [c[0] for c in calls]
        del calls[:]
        return got
    def safe(fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            return "error %s: %s" % (type(e).__name__, str(e)[:160])
    if MODE == "record":
        OUT["kicad_env.py run -- kicad-cli version"] = safe(lambda: [kicad_env.main(["run", "--", kcli, "version"]), take()])
        OUT["kicad_env.py run -- timeout 5 <KiCad's Python>"] = safe(
            lambda: [kicad_env.main(["run", "--", "timeout", "5", kpy, "-c", "pass"]), take()])
        OUT["kicad_env.py run -- <this venv's python>: not a KiCad program, run as before"] = safe(
            lambda: [kicad_env.main(["run", "--", sys.executable, "-c", "pass"]), take()])
    else:
        OUT["kicad_env.py run -- kicad-cli version"] = safe(lambda: kicad_env.main(["run", "--", kcli, "version"]))
    import jenv
    if MODE == "record":
        OUT["jenv._run (collect / remeasure)"] = safe(lambda: [jenv._run([kcli, "version"]), take()][1])
        OUT["jenv.kicad_cli_record, no env"] = safe(lambda: [jenv.kicad_cli_record(kcli), take()][1])
        OUT["jenv.kicad_cli_record, a job's env"] = safe(lambda: [jenv.kicad_cli_record(kcli, env=dict(os.environ)), take()][1])
    else:
        OUT["jenv.kicad_cli_record, a job's env"] = safe(
            lambda: jenv.kicad_cli_record(kcli, env=dict(os.environ))["version"].startswith("9.0.8"))
    sys.path.insert(0, os.path.join(COMBO, "tools", "f1_fixture"))
    import f1_run
    try:
        C = f1_run.Code(COMBO)
        kv = f1_run.kicad_versions(C)
        OUT["f1_run.kicad_versions"] = take() if MODE == "record" else [kv["kicad_cli_version"].startswith("9.0.8"),
                                                                        "9.0.8" in kv["pcbnew_version"]]
    except Exception as e:  # noqa: BLE001
        OUT["f1_run.kicad_versions"] = "error %s: %s" % (type(e).__name__, str(e)[:200])
    if MODE == "record":
        import ingest
        od = os.path.join(WORK, "ingest_rec")
        os.makedirs(od, exist_ok=True)
        try:
            r = ingest._run_kicad(["fill", od], os.path.join(od, "err.txt"), 60)
            OUT["ingest._run_kicad(['fill', d])"] = [take(), r[0]]
        except Exception as e:  # noqa: BLE001
            OUT["ingest._run_kicad(['fill', d])"] = "error %s: %s" % (type(e).__name__, str(e)[:200])
    else:
        OUT["a direct kicad-cli start"] = outcome(lambda: subprocess.run([kcli, "version"], capture_output=True))

print(json.dumps(OUT, ensure_ascii=False))
