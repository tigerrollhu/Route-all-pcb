"""q2rec.py (judge repo tools/signoff_retry/q2): the KiCad process recorder (MERGED.md 2.2.4; Part 5 item 2 (a)).

It stands where KiCad's programs stand. The driver points the code at it, the same bytes in both arms:
  - box: PCB_KICAD_CLI = <rec>/bin/kicad-cli and PCB_KICAD_PY = <rec>/bin/python (harness/kicad_env.py:36-37);
  - PC:  PCB_KICAD_ROOT = <rec>, so kicad_env.py:26-29 takes <rec>\\bin\\kicad-cli.exe and <rec>\\bin\\python.exe.
Every program file under <rec>/bin is this one script under KiCad's program name (on the PC inside pip's own console
launcher, distlib t64.exe, the stub every venv's pip.exe is made of; see install()). The name says which program it is.

Per process it appends to the log named by env PCBR_Q2_CALLS (else <rec>/fallback_calls.jsonl, which the driver
checks stays empty), one JSON object per line, then runs the real program (<rec>/q2rec.json) with the same
arguments, environment, working directory and standard streams:
  {"ev": "start", "id", "prog": "kicad-cli"|"python", "argv": [...], "pid", "job": true|false|null}
  (P2 check P11: on Windows the program is started suspended, put in the recorder's job, the start line written with
  job true, or false when the job could not be made, and then resumed; POSIX: null, PR_SET_PDEATHSIG instead. Test
  hook: Q2REC_TEST_NOJOB=1 skips the job, read only with Q2_FIXTURE=1, which the driver sets for a fixture plan run
  with --fixture)
  {"ev": "end", "id", "rc", "s", "report": null | {"path", "state": "readable"|"missing"|"unreadable"|"stale"|
   "no_output_arg", "before", "after"}, "outside": null|N,
   "pid"} (P2 check P9: the end carries the recorder's pid as the start does)
It hands the exit status back unchanged: a death by signal N is a death by signal N (POSIX: the default action is
restored and the signal sent to itself, with core files off so that nothing new lands in the work dir); a Windows
status (0xC0000005 and the like) is passed back as the same 32-bit code. A signal sent to the recorder from outside
(SIGTERM, SIGINT, SIGHUP) is passed to the program and marked "outside". When the recorder is killed outright
(SIGKILL, taskkill /F), the program dies with it (POSIX: PR_SET_PDEATHSIG; Windows: the launcher's job object) and no
end line is written. The comparator reads both as our own time limit only when the run's record shows that limit, and
otherwise as an unknown end, a crash (check Y7; SPEC.md R15).
The one change it makes to the environment: on the PC, kicad_env puts <rec>\\bin first on PATH; the recorder puts
the real program's folder there instead, as kicad_env would without the recorder.
Under a Python that has the KiCad launch guard (harness/kicad_guard.py's .pth; SPEC.md R130) a call that carries
kicad_step's mark (PCBR_KICAD_STEP_CHILD) starts the real program inside the guard's allow(); one without it is
refused by the guard as before.
Standard library only.
"""
import hashlib
import json
import os
import subprocess
import sys
import time

ENV_LOG = "PCBR_Q2_CALLS"
PROGS = ("kicad-cli", "python")
IS_WIN = os.name == "nt"


def _self_path():
    p = os.path.abspath(sys.argv[0])
    return p


def _prog_of(p):
    n = os.path.basename(p)
    if n.lower().endswith(".exe"):
        n = n[:-4]
    if n in ("python3",):
        n = "python"
    return n


def _report_of(prog, argv):
    """the report file a kicad-cli call names: -o X, --output X, -o=X or --output=X (P2 check P17); None if none"""
    if prog != "kicad-cli":
        return None
    for i, x in enumerate(argv):
        if x in ("-o", "--output") and i + 1 < len(argv):
            return argv[i + 1]
        for pre in ("--output=", "-o="):
            if x.startswith(pre) and len(x) > len(pre):
                return x[len(pre):]
    return None


def _file_state(path):
    """P2 check P10: a report file as it is now (size, mtime_ns, sha256), or None when there is none"""
    try:
        st = os.stat(path)
        with open(path, "rb") as f:
            sha = hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": sha}


def _report_state(path):
    if not os.path.exists(path):
        return "missing"
    try:
        if path.lower().endswith(".json"):
            with open(path, encoding="utf-8") as f:
                json.load(f)
            return "readable"
        return "readable" if os.path.getsize(path) > 0 else "unreadable"
    except (OSError, ValueError):
        return "unreadable"


def _append(log, obj):
    line = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


def _fix_path(env, rec_bin, real0):
    """kicad_env prepends KICAD_BIN (here the recorder's bin) to PATH; give the program the PATH it would have had"""
    parts = env.get("PATH", "").split(os.pathsep)
    norm = lambda x: os.path.normcase(os.path.normpath(x)) if x else x  # noqa: E731
    if parts and norm(parts[0]) == norm(rec_bin):
        parts[0] = os.path.dirname(real0)
        env = dict(env)
        env["PATH"] = os.pathsep.join(parts)
    return env


def _win_job(p):
    """Windows: the program in a job of its own that is killed when the recorder ends (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE).
    The launcher's own job lets children break away, so without this a kill of the launcher alone (Popen.kill) would
    leave the real program running, which it would not do without the recorder. -> the job handle, or None."""
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p)
        k.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        k.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Ext(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]
        job = k.CreateJobObjectW(None, None)
        info = Ext()
        info.Basic.LimitFlags = 0x2000
        if not k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        if not k.AssignProcessToJobObject(job, int(p._handle)):
            return None
        return job
    except Exception:  # noqa: BLE001
        return None


def _resume(p):
    """Windows: the program, created suspended and put in the job, starts"""
    import ctypes
    nt = ctypes.WinDLL("ntdll")
    nt.NtResumeProcess.argtypes = (ctypes.c_void_p,)
    nt.NtResumeProcess(ctypes.c_void_p(int(p._handle)))


def _pdeathsig():
    try:
        import ctypes
        import signal
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.prctl(1, signal.SIGKILL, 0, 0, 0)        # PR_SET_PDEATHSIG
    except Exception:  # noqa: BLE001  (not Linux: nothing to set)
        pass


def main():
    me = _self_path()
    rec_bin = os.path.dirname(me)
    rec = os.path.dirname(rec_bin)
    with open(os.path.join(rec, "q2rec.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    prog = _prog_of(me)
    real = list(cfg["real"][prog])            # argv prefix of the real program
    argv = sys.argv[1:]
    log = os.environ.get(ENV_LOG) or os.path.join(rec, "fallback_calls.jsonl")
    cid = "%d.%d" % (os.getpid(), time.time_ns() % 1000000007)
    start = {"ev": "start", "id": cid, "prog": prog, "argv": argv, "pid": os.getpid(), "job": None}
    if not IS_WIN:
        _append(log, start)
    env = _fix_path(dict(os.environ), rec_bin, real[0]) if IS_WIN else dict(os.environ)
    if prog == "python" and env.get("Q2TRACE"):
        # Part 5 V14b (2.1.4): in a traced run only (the driver sets Q2TRACE nowhere else) KiCad's python gets the
        # tracing folder back on PYTHONPATH, which the harness's kicad_env() drops; nothing else of the venv's
        try:
            site = json.loads(env["Q2TRACE"])["site"]
            env["PYTHONPATH"] = site + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        except (ValueError, KeyError, TypeError):
            pass
    rp = _report_of(prog, argv)
    before = _file_state(rp) if rp else None          # P2 check P10: the report as it was before this call
    t0 = time.time()
    outside = {"n": None}
    kw = {}
    if not IS_WIN:
        kw["preexec_fn"] = _pdeathsig
    else:
        kw["creationflags"] = 0x00000004            # CREATE_SUSPENDED: in the job before it runs
    # S1 (the integration check; RULES_GAPS 11-18 04:34): where this Python has the KiCad guard (box/install.sh puts
    # harness/kicad_guard.py into the venv's site-packages as a .pth, which -I does not stop), a call kicad_step.run
    # started and marked (PCBR_KICAD_STEP_CHILD) starts the real program inside the guard's own allow(), its process
    # state sys.pcb_kicad_guard (kicad_guard.install()); not imported here. Without the mark the hook refuses as before
    g = getattr(sys, "pcb_kicad_guard", None)
    if g is not None and os.environ.get("PCBR_KICAD_STEP_CHILD"):
        with g.allow():
            p = subprocess.Popen(real + argv, env=env, **kw)
    else:
        p = subprocess.Popen(real + argv, env=env, **kw)
    job = None
    if IS_WIN:
        nojob = os.environ.get("Q2REC_TEST_NOJOB") == "1" and os.environ.get("Q2_FIXTURE") == "1"
        job = None if nojob else _win_job(p)      # held open for the recorder's life
        start["job"] = job is not None
        _append(log, start)
        _resume(p)
    if not IS_WIN:
        import signal

        def fwd(sig, _frame):
            outside["n"] = sig
            try:
                p.send_signal(sig)
            except OSError:
                pass
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(s, fwd)
    while True:
        try:
            rc = p.wait()
            break
        except InterruptedError:
            continue
    rep = None
    if prog == "kicad-cli":
        if rp is None:
            rep = {"path": None, "state": "no_output_arg"}      # P2 check P17 (RULES_GAPS 11-16 18:18): fails the pass rule
        else:
            after = _file_state(rp)
            st = _report_state(rp)
            if before is not None and after == before:
                st = "stale"            # P2 check P10: the report is as it was before this call, not written by it
            rep = {"path": rp, "state": st, "before": before, "after": after}
    _append(log, {"ev": "end", "id": cid, "rc": rc, "s": round(time.time() - t0, 3), "report": rep,
                  "outside": outside["n"], "pid": os.getpid()})
    sys.stdout.flush()
    sys.stderr.flush()
    if not IS_WIN and rc < 0:
        import resource
        import signal
        try:
            resource.setrlimit(resource.RLIMIT_CORE, (0, resource.getrlimit(resource.RLIMIT_CORE)[1]))
        except (ValueError, OSError):
            pass
        signal.signal(-rc, signal.SIG_DFL)
        os.kill(os.getpid(), -rc)
        time.sleep(1)
        os._exit(128 - rc)                  # the signal did not end us (blocked): the shell's convention
    if IS_WIN and rc >= 0x80000000:
        rc -= 0x100000000                   # sys.exit takes a C int; the process status is the same 32 bits
    os._exit(rc)


# ------------------------------------------------------------------------------------------------------------------
# install (the driver calls this; it does not run as the recorder)

def launcher_stub():
    """pip's own console-script launcher (distlib t64.exe) from the running Python's pip, with its sha256"""
    import hashlib
    try:
        import pip._vendor.distlib as dl
    except ImportError:
        raise SystemExit("q2rec install: pip's distlib is not importable; it holds the launcher stub t64.exe")
    p = os.path.join(os.path.dirname(dl.__file__), "t64.exe")
    with open(p, "rb") as f:
        b = f.read()
    return p, b, hashlib.sha256(b).hexdigest()


def install(rec, real, python=None):
    """<rec>/bin/{kicad-cli,python}[.exe] = this recorder under KiCad's program names; <rec>/q2rec.json = the real
    programs (argv prefixes). Returns the record of what was written (paths and sha256s)."""
    import hashlib
    import io
    import zipfile
    python = python or sys.executable
    os.makedirs(os.path.join(rec, "bin"))
    with open(os.path.abspath(__file__), "rb") as f:
        src = f.read()
    out = {"rec": rec, "recorder_py_sha256": hashlib.sha256(src).hexdigest(), "python": python, "files": {}}
    with open(os.path.join(rec, "q2rec.json"), "w", encoding="utf-8") as f:
        json.dump({"real": real}, f, indent=1)
    if IS_WIN:
        stub_p, stub, stub_sha = launcher_stub()
        out["launcher_stub"] = {"path": stub_p, "sha256": stub_sha}
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as zf:
            zi = zipfile.ZipInfo("__main__.py", date_time=(1980, 1, 1, 0, 0, 0))
            zf.writestr(zi, src)
        body = stub + ('#!"%s" -I\r\n' % python).encode("utf-8") + z.getvalue()
        names = ("kicad-cli.exe", "python.exe")
    else:
        body = ("#!%s -I\n" % python).encode("utf-8") + src
        names = ("kicad-cli", "python")
    for n in names:
        p = os.path.join(rec, "bin", n)
        with open(p, "wb") as f:
            f.write(body)
        if not IS_WIN:
            os.chmod(p, 0o755)
        out["files"][n] = hashlib.sha256(body).hexdigest()
    return out


if __name__ == "__main__":
    main()
