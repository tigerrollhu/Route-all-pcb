"""fakekicad.py (Q2 driver fixtures): a fake KiCad program; no KiCad. It stands where KiCad's kicad-cli or KiCad's
Python stands; the recorder (q2rec.py) runs it as the real program. The idea is the crash retry's fakekicad.py
(router py/test_fixtures/crashretry), copied, not imported.

  python -I fakekicad.py cli <kicad-cli arguments...>     (kicad-cli; the report is the argument after -o)
  python -I fakekicad.py py <script> <arguments...>       (KiCad's Python running a script of ours)

Its action is the JSON object in env FAKEQ2_ACT (the fake code tree sets it per call). Keys, all optional:
  rc        exit status (default 0). On Windows a fault code such as 3221225477 (0xC0000005) is passed as it is; on
            POSIX a negative rc -N is a death by signal N (-11: SIGSEGV), core files off.
  report    cli only: "ok" (default; a DRC report), "none" (no file), "partial" (a file that does not parse)
  entries   cli only: the number of DRC violations (default 1); each names the board's one track
  write     py only: {path: text} files to write
  sleep     seconds to sleep before the report or files are written (a step that runs past a time limit)
  dump      a path: write {"prog", "argv", "cwd", "path0"} there (what the recorder handed on)
  write_user_config   true or "config": write the user's own KiCad config (%APPDATA%/kicad/9.0/kicad_common.json, or
            on POSIX $HOME/.config/kicad/9.0/kicad_common.json), as a KiCad that ignored its private config would;
            "cache": write into the user's KiCad cache (%LOCALAPPDATA%/kicad/9.0, POSIX $HOME/.cache/kicad/9.0);
            "docs": write into the user's KiCad libraries (%USERPROFILE%/Documents/KiCad/9.0, POSIX
            $HOME/.local/share/kicad/9.0) (Part 6 F-06: the folders of harness/kicad_env.py user_config_dirs)
Every start also appends to $FAKEQ2_STATE/kenv.jsonl what KiCad would run under: the language keys (LANG, LC_ALL,
PCB_KICAD_LANG), the config and cache dirs KiCad 9 would use (Windows KICAD_CONFIG_HOME / KICAD_CACHE_HOME; POSIX
$XDG_CONFIG_HOME/kicad and $XDG_CACHE_HOME/kicad), the files of each with their sha256, PCBR_KICAD_JOBDIR and the
XDG_* keys (P2 check P2: box/kcfg.py's per-job keys).
Every start appends "<pid> <start token>" to env FAKEQ2_PIDS (a file), so a fixture can check that none is left
running. The start token is the process's creation time (Windows: GetProcessTimes; POSIX: /proc stat field 22), so a
pid the system has since given to another process is not taken for this one.
"""
import json
import os
import sys
import time


def append_line(path, text):
    """one line appended under a lock file: under the parallel driver (Part 7) several fake KiCad processes write the
    same log at once, and Windows has no append that is whole across processes. After 10 s without the lock the line
    is written anyway (a process killed while holding it)"""
    lock = path + ".lock"
    t0, fd = time.time(), None
    while fd is None and time.time() - t0 < 10:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):
            time.sleep(0.005)
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
    finally:
        if fd is not None:
            os.close(fd)
            try:
                os.remove(lock)
            except OSError:
                pass


def start_token(pid=None):
    """the creation time of a process (default: this one) as a string; None when it cannot be read"""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = wintypes.HANDLE
        k.GetCurrentProcess.restype = wintypes.HANDLE
        h = k.GetCurrentProcess() if pid is None else k.OpenProcess(0x1000, False, int(pid))
        if not h:
            return None
        ft = [wintypes.FILETIME() for _ in range(4)]
        ok = k.GetProcessTimes(wintypes.HANDLE(h), *[ctypes.byref(x) for x in ft])
        if pid is not None:
            k.CloseHandle(wintypes.HANDLE(h))
        return "%d" % ((ft[0].dwHighDateTime << 32) | ft[0].dwLowDateTime) if ok else None
    try:
        with open("/proc/%s/stat" % ("self" if pid is None else int(pid))) as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


if __name__ == "__main__":
    prog = sys.argv[1]
    args = sys.argv[2:]
    act = json.loads(os.environ.get("FAKEQ2_ACT") or "{}")
    pids = os.environ.get("FAKEQ2_PIDS")
    if pids:
        append_line(pids, "%d %s\n" % (os.getpid(), start_token() or "?"))
    st = os.environ.get("FAKEQ2_STATE")
    if st:
        import hashlib

        def listing(d):
            out = {}
            if d and os.path.isdir(d):
                for r, _, fs in os.walk(d):
                    for n in fs:
                        p = os.path.join(r, n)
                        with open(p, "rb") as fh:
                            out[os.path.relpath(p, d).replace(os.sep, "/")] = hashlib.sha256(fh.read()).hexdigest()
            return out
        if os.name == "nt":
            cfg, cache = os.environ.get("KICAD_CONFIG_HOME"), os.environ.get("KICAD_CACHE_HOME")
        else:
            x, y = os.environ.get("XDG_CONFIG_HOME"), os.environ.get("XDG_CACHE_HOME")
            cfg, cache = (os.path.join(x, "kicad") if x else None), (os.path.join(y, "kicad") if y else None)
        row = {"pid": os.getpid(), "prog": prog, "files": listing(cfg), "config_dir": cfg, "cache_dir": cache,
               "cache_files": listing(cache),
               "env": {k: os.environ.get(k) for k in ("LANG", "LC_ALL", "PCB_KICAD_LANG", "KICAD_CONFIG_HOME",
                                                      "KICAD_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
                                                      "PCBR_KICAD_JOBDIR")}}
        append_line(os.path.join(st, "kenv.jsonl"), json.dumps(row) + "\n")
    if act.get("write_user_config"):
        which = "config" if act["write_user_config"] is True else act["write_user_config"]
        home = os.environ.get("HOME") or os.path.expanduser("~")
        if os.name == "nt":
            base = {"config": os.path.join(os.environ.get("APPDATA") or "", "kicad"),
                    "cache": os.path.join(os.environ.get("LOCALAPPDATA") or "", "kicad"),
                    "docs": os.path.join(os.environ.get("USERPROFILE") or "", "Documents", "KiCad")}[which]
        else:
            base = {"config": os.path.join(home, ".config", "kicad"), "cache": os.path.join(home, ".cache", "kicad"),
                    "docs": os.path.join(home, ".local", "share", "kicad")}[which]
        d = os.path.join(base, "9.0")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "kicad_common.json" if which == "config" else "written_by_kicad.txt"), "a",
                  encoding="utf-8") as f:
            f.write("{}\n")
    if act.get("dump"):
        with open(act["dump"], "w", encoding="utf-8") as f:
            json.dump({"prog": prog, "argv": args, "cwd": os.getcwd(),
                       "path0": os.environ.get("PATH", "").split(os.pathsep)[0]}, f)
    print("FAKEKICAD %s" % prog, flush=True)
    if act.get("sleep"):
        time.sleep(float(act["sleep"]))
    if prog == "cli":
        out = None                       # the report file: -o X, --output X, -o=X or --output=X (as kicad-cli takes it)
        for j, x in enumerate(args):
            if x in ("-o", "--output") and j + 1 < len(args):
                out = args[j + 1]
            elif x.startswith(("--output=", "-o=")):
                out = x.split("=", 1)[1]
        board = args[-1]
        rep = act.get("report", "ok")
        if out and rep == "partial":
            with open(out, "w", encoding="utf-8") as f:
                f.write("partial")
        elif out and rep == "ok":
            tid = None
            if os.path.exists(board):
                with open(board, encoding="utf-8") as f:
                    for ln in f:
                        if "(segment" in ln and '(uuid "' in ln:
                            tid = ln.split('(uuid "', 1)[1].split('"', 1)[0]
            viol = [{"type": "clearance", "severity": "error", "description": "Clearance violation (fake)",
                     "items": [{"description": "Track [<no net>] on F.Cu", "uuid": tid, "pos": {"x": 1.0, "y": 2.0}}],
                     "uuid": "%d-%d" % (os.getpid(), i)} for i in range(int(act.get("entries", 1)))]
            with open(out, "w", encoding="utf-8") as f:
                json.dump({"$schema": "https://schemas.kicad.org/drc.v1.json", "coordinate_units": "mm",
                           "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "kicad_version": "9.0.8", "source": board,
                           "violations": viol, "unconnected_items": [], "schematic_parity": []}, f, indent=2)
    else:
        for p, text in (act.get("write") or {}).items():
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
    rc = int(act.get("rc", 0))
    if os.name == "nt" and rc >= 0x80000000:
        rc -= 0x100000000         # os._exit takes a C int; the process status is the same 32 bits (0xC0000005 and the like)
    sys.stdout.flush()
    sys.stderr.flush()
    if os.name != "nt" and rc < 0:
        # Line 53: on POSIX a negative rc is a death by that signal (-11: SIGSEGV, the box's KiCad crash), core files off
        import resource
        import signal
        try:
            resource.setrlimit(resource.RLIMIT_CORE, (0, resource.getrlimit(resource.RLIMIT_CORE)[1]))
        except (ValueError, OSError):
            pass
        signal.signal(-rc, signal.SIG_DFL)
        os.kill(os.getpid(), -rc)
        time.sleep(1)
    os._exit(rc)
