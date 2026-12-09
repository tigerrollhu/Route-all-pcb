"""The KiCad launch guard (JUDGE_MERGED 2.1; coordinator 11-17 12:5x on J's line 34): "A KiCad launch in the pack that
does not go through `kicad_step.run` raises a named error before any KiCad process starts."

KiCad programs (kicad_env.py:28-29, :36-37; coordinator 12:5x item 4): kicad-cli (any program whose name is kicad-cli),
and KiCad's Python as harness/kicad_env.py names it: on Windows <PCB_KICAD_ROOT or data root\\KiCad9>\\bin\\python.exe
(and pythonw.exe beside it), on Linux PCB_KICAD_PY or /usr/bin/python3. A program given by name alone (python3,
kicad-cli) is looked up on PATH first; paths are compared as written (abspath, case on Windows), symbolic links are
not followed: a venv's python is not KiCad's Python, /usr/bin/python3 itself is.

Two parts, both in this file, with no import outside the standard library (it is also copied into a site-packages):
  1. An audit hook (sys.addaudithook), installed once per process by install(): on the events subprocess.Popen,
     os.system, os.exec, os.spawn, os.posix_spawn, os.startfile and _winapi.CreateProcess it raises
     KicadLaunchOutsideStep before the process is created when the program is a KiCad program, or a shell or a
     launcher (timeout, nice, env, ...) whose command names one, unless the launch is router kicad_step's own
     (kicad_step holds allow() around its Popen, and pipeline's S0 / S0j attempts around theirs). Python 3.12's
     _winapi.CreateProcess event carries no readable command line (seen 11-17: "\x01"); subprocess.Popen's own
     event, raised before it, is the one that refuses.
  2. A start check for KiCad's own Python (boot(kicad_python=True), from the .pth that `install --kicad-python` puts
     into KiCad's Python's site-packages): before any code of ours runs and before pcbnew is loaded, a process of
     KiCad's Python that was started by the pack (its script lies under a pack's code root, a folder with
     PACKAGE.json, or its environment has a PCBR_ key) and does not carry kicad_step's child mark
     (PCBR_KICAD_STEP_CHILD) writes the named error and exits REFUSED_RC. Other processes of that Python run as
     before (the box's /usr/bin/python3 serves others too). The residue (the process exists before it exits) is the
     coordinator's 12:5x reading, RULES_GAPS.

Installing (the process-wide part for every Python process of a venv, also scripts that never import kicad_env; JM
0.3:43 forbids editing scripts that already ran):
  python kicad_guard.py install [--site DIR] [--kicad-python]   copies this file to DIR/pcb_kicad_guard.py and writes
      DIR/pcb_kicad_guard.pth (`import pcb_kicad_guard; pcb_kicad_guard.boot(...)`); DIR defaults to the running
      interpreter's purelib. Prints {site, files, sha256}.
  python kicad_guard.py check [--site DIR]                       rc 0 when DIR's copy equals this file.
harness/kicad_env.py installs the hook at import too, so its importers have it without the .pth.
"""
import contextlib
import hashlib
import json
import os
import shlex
import shutil
import sys
import threading

STEP_CHILD_ENV = "PCBR_KICAD_STEP_CHILD"   # set by router kicad_step for the programs it starts (its call_id)
REFUSED_RC = 77                            # a refused start of KiCad's Python (part 2)
MODULE = "pcb_kicad_guard"                 # the name of the copy in a site-packages
EVENTS = ("subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile",
          "_winapi.CreateProcess")
SHELLS = ("sh", "bash", "dash", "zsh", "ksh", "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe")
LAUNCHERS = ("timeout", "nice", "ionice", "env", "stdbuf", "taskset", "chrt", "setsid", "nohup", "time", "xvfb-run",
             "flock", "sudo", "xargs")


class KicadLaunchOutsideStep(RuntimeError):
    """a KiCad program started outside router kicad_step.run (JUDGE_MERGED 2.1)"""


def _is_win(is_win):
    return (os.name == "nt") if is_win is None else is_win


def _path_mod(is_win):
    import ntpath
    import posixpath
    return ntpath if _is_win(is_win) else posixpath


def data_root(env=None, is_win=None):
    """kicad_env.py's data root when router plat.py is not loaded: PCBR_DATA, else the platform default"""
    env = os.environ if env is None else env
    if env.get("PCBR_DATA"):
        return env["PCBR_DATA"]
    return r"C:\Users\notin\pcb-route-data" if _is_win(is_win) else os.path.expanduser("~/pcb-route-data")


def kicad_programs(env=None, is_win=None, exists=os.path.exists):
    """{"cli": [paths], "py": [paths]}: KiCad's programs as harness/kicad_env.py:28-37 name them under `env`"""
    env = os.environ if env is None else env
    pm = _path_mod(is_win)
    if _is_win(is_win):   # kicad_env.py: os.environ.get("PCB_KICAD_ROOT", _data("KiCad9")), a set value as it is
        root = env.get("PCB_KICAD_ROOT", pm.join(data_root(env, is_win), "KiCad9"))
        kbin = pm.join(root, "bin")
        return {"cli": [pm.join(kbin, "kicad-cli.exe")], "py": [pm.join(kbin, "python.exe"), pm.join(kbin, "pythonw.exe")]}
    # kicad_env.py:33-37 word for word (its os.path: the box's posixpath)
    cli0 = next((p for p in ("/usr/local/bin/kicad-cli", "/usr/bin/kicad-cli") if exists(p)), "/usr/bin/kicad-cli")
    root = env.get("PCB_KICAD_ROOT", os.path.dirname(os.path.dirname(cli0)))
    cli = env.get("PCB_KICAD_CLI", os.path.join(os.path.join(root, "bin"), "kicad-cli"))
    return {"cli": [cli], "py": [env.get("PCB_KICAD_PY", "/usr/bin/python3")]}


def _norm(p, is_win=None):
    pm = _path_mod(is_win)
    p = pm.abspath(p) if (pm is os.path) else pm.normpath(p)
    return pm.normcase(p)


def _which(name, env, is_win=None):
    """name looked up on PATH (the launch's env, then this process's), as written; None when not found"""
    paths = []
    for e in (env, os.environ):
        if e and e.get("PATH") is not None:
            paths.append(e.get("PATH"))
    for path in paths:
        hit = shutil.which(name, path=path)
        if hit:
            return hit
    return None


def kind(prog, env=None, is_win=None):
    """'kicad-cli', 'kicad-python' or None for one program (a path or a name)"""
    if prog is None:
        return None
    prog = os.fsdecode(prog) if isinstance(prog, (bytes, os.PathLike)) else str(prog)
    prog = prog.strip().strip('"')
    if not prog:
        return None
    base = prog.replace("\\", "/").rsplit("/", 1)[-1].lower()
    if base == "kicad-cli" or base.startswith("kicad-cli."):
        return "kicad-cli"
    cands = [prog]
    if "/" not in prog and "\\" not in prog:
        hit = _which(prog, env, is_win)
        cands = [hit] if hit else []
    py, cli = set(), set()
    for e in ([env] if env is not None else []) + [os.environ]:   # the launch's env and this process's, both
        progs = kicad_programs(e, is_win)
        py |= {_norm(p, is_win) for p in progs["py"]}
        cli |= {_norm(p, is_win) for p in progs["cli"]}
    for c in cands:
        n = _norm(c, is_win)
        if n in cli:
            return "kicad-cli"
        if n in py:
            return "kicad-python"
    return None


def _split(cmd, is_win=None):
    if isinstance(cmd, (list, tuple)):
        return [os.fsdecode(x) if isinstance(x, (bytes, os.PathLike)) else str(x) for x in cmd]
    cmd = os.fsdecode(cmd) if isinstance(cmd, (bytes, os.PathLike)) else str(cmd or "")
    try:
        return shlex.split(cmd, posix=not _is_win(is_win))
    except ValueError:
        return cmd.split()


def _base(p):
    return str(p).replace("\\", "/").rsplit("/", 1)[-1].lower()


def _words(s, is_win=None, depth=0):
    """the words of a command string, a quoted command inside it split again (each quoted word kept whole too)"""
    out = []
    for t in _split(s, is_win):
        t2 = t.strip("();&|`")
        if len(t2) >= 2 and t2[0] == t2[-1] and t2[0] in "\"'":
            t2 = t2[1:-1]
        out.append(t2)
        if " " in t2 and depth < 3:
            out += _words(t2, is_win, depth + 1)
    return out


def launched(argv, env=None, is_win=None, executable=None):
    """the KiCad program a launch starts -> (kind, program) or None: the program itself, or for a shell or a launcher
    (timeout, nice, env, ...) any word of its command, a shell's command string split into words"""
    words = _split(argv, is_win)
    prog = executable if executable is not None else (words[0] if words else None)
    k = kind(prog, env, is_win)
    if k:
        return k, str(prog)
    b = _base(prog or "")
    if b in SHELLS or b in LAUNCHERS or b.rsplit(".", 1)[0] in SHELLS or b.rsplit(".", 1)[0] in LAUNCHERS:
        for w in words[1:]:
            for x in (_words(w, is_win) if b in SHELLS or b.rsplit(".", 1)[0] in SHELLS else [w]):
                if x and not x.startswith("-") and not (x.startswith("/") and len(x) <= 3):
                    k = kind(x, env, is_win)
                    if k:
                        return k, x
    return None


class _State:
    def __init__(self, source):
        self.error = KicadLaunchOutsideStep
        self.local = threading.local()
        self.source = source
        self.sha256 = _sha(source)
        self.refused = []   # (event, program) of every refusal in this process

    @contextlib.contextmanager
    def allow(self):
        self.local.depth = getattr(self.local, "depth", 0) + 1
        try:
            yield
        finally:
            self.local.depth -= 1

    def allowed(self):
        return getattr(self.local, "depth", 0) > 0

    def hook(self, event, args):
        if event not in EVENTS or self.allowed():
            return
        try:
            hit = self._hit(event, args)
        except Exception:  # noqa: BLE001  (a malformed event is not ours to judge)
            hit = None
        if hit:
            self.refused.append((event, hit[1]))
            raise self.error("kicad_guard refused: %s %s started outside kicad_step.run (%s; JUDGE_MERGED 2.1, "
                             "coordinator 11-17 12:5x): no process started" % (hit[0], hit[1], event))

    def _hit(self, event, a):
        if event == "subprocess.Popen":   # (executable, args, cwd, env)
            return launched(a[1], a[3], executable=a[0])
        if event == "os.system":          # (command,): read as a shell's command string
            cmd = os.fsdecode(a[0]) if isinstance(a[0], (bytes, os.PathLike)) else str(a[0] or "")
            return launched(["sh", "-c", cmd], None)
        if event == "os.exec":            # (path, args, env)
            return launched(list(a[1]) if a[1] else [a[0]], a[2], executable=a[0])
        if event == "os.spawn":           # (mode, path, args, env)
            return launched(list(a[2]) if a[2] else [a[1]], a[3], executable=a[1])
        if event == "os.posix_spawn":     # (path, argv, env)
            return launched(list(a[1]) if a[1] else [a[0]], a[2], executable=a[0])
        if event == "os.startfile":       # (path, operation[, arguments, cwd, show_cmd])
            return launched([a[0]], None)
        if event == "_winapi.CreateProcess":   # (application_name, command_line, current_directory)
            return launched(a[1] or a[0], None, executable=a[0] or None)
        return None


def _sha(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def install():
    """the process's guard state (sys.pcb_kicad_guard): made and its audit hook added on the first call in the
    process, whichever copy of this file makes it; later calls (any copy) return it"""
    st = getattr(sys, "pcb_kicad_guard", None)
    if st is None:
        st = _State(os.path.abspath(__file__))
        sys.pcb_kicad_guard = st
        sys.addaudithook(st.hook)
    return st


def allow():
    """with kicad_guard.allow(): a launch of this thread is kicad_step's own (router kicad_step uses the state's)"""
    return install().allow()


def pack_root(path):
    """the pack code root that holds `path` (a folder with PACKAGE.json among its parents), or None"""
    if not path:
        return None
    d = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.isfile(os.path.join(d, "PACKAGE.json")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def script_of(argv):
    """the script a Python command line runs (its first argument after the interpreter's options), or None (-c, -m,
    stdin, the interactive prompt)"""
    a = list(argv or [])[1:]
    i = 0
    while i < len(a):
        x = a[i]
        if x in ("-c", "-m", "-"):
            return None
        if x in ("-W", "-X", "-Q"):
            i += 2
            continue
        if x.startswith("-") and len(x) > 1:
            if x[1:2] in ("c", "m") and len(x) > 2:
                return None
            i += 1
            continue
        return x
    return None


def start_refusal(argv=None, env=None):
    """part 2: the reason this start of KiCad's Python is refused, or None"""
    env = os.environ if env is None else env
    if env.get(STEP_CHILD_ENV):
        return None
    argv = list(argv if argv is not None else (getattr(sys, "orig_argv", None) or sys.argv or []))
    script = script_of(argv)
    root = pack_root(script) if script else None
    keys = sorted(k for k in env if k.startswith("PCBR_"))
    if not root and not keys:
        return None
    why = ("its script %s lies under the pack %s" % (script, root)) if root else ("its environment has %s" % ", ".join(keys[:5]))
    return ("KicadLaunchOutsideStep: kicad_guard refused: KiCad's Python %s started outside kicad_step.run (%s; no %s; "
            "JUDGE_MERGED 2.1, coordinator 11-17 12:5x)" % (sys.executable, why, STEP_CHILD_ENV))


def boot(kicad_python=False):
    """from the .pth: the hook for this process; in KiCad's own Python also the start check (part 2)"""
    install()
    if kicad_python:
        why = start_refusal()
        if why:
            try:
                sys.stderr.write(why + "\n")
                sys.stderr.flush()
            finally:
                os._exit(REFUSED_RC)


def _site(a):
    if "--site" in a:
        return os.path.abspath(a[a.index("--site") + 1])
    import sysconfig
    return sysconfig.get_paths()["purelib"]


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] not in ("install", "check"):
        sys.stderr.write("usage: kicad_guard.py install [--site DIR] [--kicad-python] | check [--site DIR]\n")
        return 2
    site = _site(a)
    me = os.path.abspath(__file__)
    dst, pth = os.path.join(site, MODULE + ".py"), os.path.join(site, MODULE + ".pth")
    if a[0] == "check":
        ok = _sha(dst) == _sha(me) and os.path.isfile(pth)
        print(json.dumps({"site": site, "copy": dst, "same": ok}))
        return 0 if ok else 1
    os.makedirs(site, exist_ok=True)
    shutil.copyfile(me, dst + ".tmp")
    os.replace(dst + ".tmp", dst)
    line = "import %s; %s.boot(kicad_python=%s)\n" % (MODULE, MODULE, "--kicad-python" in a)
    with open(pth + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        f.write(line)
    os.replace(pth + ".tmp", pth)
    print(json.dumps({"site": site, "files": [dst, pth], "sha256": _sha(dst), "kicad_python": "--kicad-python" in a}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
