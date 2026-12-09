"""Platform layer (owner: G): the few things that differ between the Windows PC and a Linux box.

On Windows every function does exactly what the code it replaces did (same default paths, the
same msvcrt byte lock, the same `taskkill /T /F`, the same psapi / kernel32 calls). On POSIX it
uses fcntl.flock, /proc and signals. Standard library only, Python >= 3.8, so the KiCad python
(3.11 on Windows, the system python3 on Ubuntu) can import it as well.

Roots (one env var each, Windows defaults unchanged):
  DATA  env PCBR_DATA, default C:\\Users\\notin\\pcb-route-data on Windows, ~/pcb-route-data elsewhere
  ROOT  env PCBR_ROOT, default the folder that holds router\\ (D:\\fuether\\pcb-route here)

  data(*parts)       os.path.join(DATA, *parts)
  map_path(p)        a Windows path under the PC's data root or campaign root -> the same file under
                     DATA / ROOT (queue files carry C:\\Users\\notin\\pcb-route-data\\... paths)
  EXE                ".exe" on Windows, "" elsewhere
  argv(cmd)          a command string -> what Popen(shell=False) needs (Windows: the string as is)
  kill_tree(pid, start=None, log=None)   kill a process and everything it started, only processes still ours: each
                     member's creation time is checked just before its signal (L21, 11-17; Windows no longer runs
                     `taskkill /T`); proc_start(pid), tree_of(pid, start), signal_verified(pid, start, sig)
  lock_nb(f) / unlock(f)   non-blocking exclusive lock on an open file (OSError when busy)
  free_mem_gb(), mem_limit_gb(), mem_info(), popen_peak_gb(p), tree_rss_gb(pid), cpu_count(),
  pids_max(), pids_current()
"""
import os
import shlex
import subprocess
import sys
import time

IS_WIN = os.name == "nt"
EXE = ".exe" if IS_WIN else ""
WIN_DATA = r"C:\Users\notin\pcb-route-data"
WIN_ROOT = r"D:\fuether\pcb-route"
DATA = os.environ.get("PCBR_DATA") or (WIN_DATA if IS_WIN else os.path.expanduser("~/pcb-route-data"))
ROOT = os.environ.get("PCBR_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GB = float(1 << 30)


def data(*parts):
    return os.path.join(DATA, *parts)


def map_path(p):
    """C:\\Users\\notin\\pcb-route-data\\x\\y -> DATA/x/y and D:\\fuether\\pcb-route\\x -> ROOT/x (any
    slash direction, case-insensitive drive); other paths unchanged."""
    if not p:
        return p
    q = p.replace("/", "\\")
    ql = q.lower()
    for pre, base in ((WIN_DATA, DATA), (WIN_ROOT, ROOT)):
        pl = pre.lower()
        if ql == pl or ql.startswith(pl + "\\"):
            parts = [x for x in q[len(pre):].split("\\") if x]
            return os.path.join(base, *parts) if parts else base
    return p


def argv(cmd):
    """Windows: CreateProcess parses the command string itself, so it is passed on unchanged.
    POSIX: shell-style split (the bench templates quote every path)."""
    if IS_WIN or not isinstance(cmd, str):
        return cmd
    return shlex.split(cmd)


# ----------------------------------------------------------------------------------------------
# processes

def _proc_children():
    """POSIX: {ppid: [pid, ...]} from /proc/<pid>/stat."""
    kids = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % name, "rb") as f:
                st = f.read().decode("ascii", "replace")
            ppid = int(st.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        kids.setdefault(ppid, []).append(int(name))
    return kids


def descendants(pid):
    """POSIX: every live process below `pid` (not `pid` itself)."""
    kids = _proc_children()
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        for c in kids.get(p, []):
            if c not in out:
                out.append(c)
                todo.append(c)
    return out


# process identity (L21, coordinator 11-17: "only by exact PID, our own"): a pid names a process only together with
# its creation time (Windows: CreateTime, FILETIME 100 ns since 1601; POSIX: starttime, clock ticks since boot); one
# machine's values compare with each other only

def _posix_stat(pid):
    """POSIX: (ppid, starttime) from /proc/<pid>/stat, or None."""
    try:
        with open("/proc/%d/stat" % int(pid), "rb") as f:
            st = f.read().decode("ascii", "replace")
        f2 = st.rsplit(")", 1)[1].split()
        return int(f2[1]), int(f2[19])   # field 4 ppid, field 22 starttime (f2[0] is field 3)
    except (OSError, ValueError, IndexError):
        return None


_PQLI, _PTERM = 0x1000, 0x0001   # PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_TERMINATE


def _k32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)   # private: argtypes here do not leak into ctypes.windll
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return ctypes, wintypes, k


def _win_open(pid, access=0):
    """Windows: a handle to the process `pid` (query, plus `access`), or None."""
    _, _, k = _k32()
    return k.OpenProcess(access | _PQLI, False, int(pid)) or None


def _win_created(h):
    ctypes, wintypes, k = _k32()
    t = [wintypes.FILETIME() for _ in range(4)]
    if not k.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
        return None
    return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime


def _win_close(h):
    _k32()[2].CloseHandle(h)


def _win_terminate(h):
    return bool(_k32()[2].TerminateProcess(h, 1))


def _win_procs():
    """Windows: {pid: (ppid, CreateTime)} of every process, one NtQuerySystemInformation listing (no handle opened;
    the 64-bit SYSTEM_PROCESS_INFORMATION layout, as the judge's box/quiet.py reads it)."""
    import ctypes
    import struct
    if ctypes.sizeof(ctypes.c_void_p) != 8:
        raise OSError("plat._win_procs reads the 64-bit SYSTEM_PROCESS_INFORMATION layout only")
    nt = ctypes.WinDLL("ntdll")
    size = 1 << 20
    while True:
        buf = ctypes.create_string_buffer(size)
        need = ctypes.c_ulong(0)
        st = nt.NtQuerySystemInformation(5, buf, size, ctypes.byref(need)) & 0xFFFFFFFF
        if st == 0xC0000004:   # STATUS_INFO_LENGTH_MISMATCH
            size = max(size * 2, need.value + (1 << 16))
            continue
        if st != 0:
            raise OSError("NtQuerySystemInformation: status 0x%08x" % st)
        break
    raw, out, off = buf.raw, {}, 0
    while True:
        nxt = struct.unpack_from("<I", raw, off)[0]
        created = struct.unpack_from("<q", raw, off + 32)[0]
        pid, ppid = struct.unpack_from("<QQ", raw, off + 80)
        out[int(pid)] = (int(ppid), int(created))
        if nxt == 0:
            break
        off += nxt
    return out


def proc_start(pid):
    """The creation time of the live process `pid`, or None when no such process can be read."""
    if IS_WIN:
        h = _win_open(pid)
        if not h:
            return None
        try:
            return _win_created(h)
        finally:
            _win_close(h)
    s = _posix_stat(pid)
    return s[1] if s else None


def _procs():
    """{pid: (ppid, creation time)} of every process, one listing."""
    if IS_WIN:
        return _win_procs()
    out = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            s = _posix_stat(int(name))
            if s:
                out[int(name)] = s
    return out


def tree_of(pid, start, known=()):
    """[(pid, start), (child, its creation time), ...] in the order found: the process `pid` created at `start` and
    every process below it in one listing. A child counts only if created at or after its parent, so a stale parent
    pid that a process of ours reused links nothing; a parent counts only while its pid is still the process recorded
    (or has ended: then the children found later still link to it). known: (pid, start) pairs already taken."""
    ps = _procs()
    members, order = {pid: start}, [(pid, start)]
    for p, s in known:
        if p not in members:
            members[p] = s
            order.append((p, s))
    grew = True
    while grew:
        grew = False
        for c, (pp, cs) in ps.items():
            if c in members or c == pp or pp not in members or cs is None or members[pp] is None:
                continue
            if pp in ps and ps[pp][1] != members[pp]:
                continue   # the parent's pid is now another process
            if cs >= members[pp]:
                members[c] = cs
                order.append((c, cs))
                grew = True
    return order


def signal_verified(pid, start, sig=None):
    """Signal `sig` (POSIX) or terminate (Windows) the process `pid` only while it is the process created at `start`.
    -> True when sent; False when it is gone or now another process (nothing sent). Windows checks and terminates
    through one handle, so both name the same process."""
    if start is None:
        return False
    if IS_WIN:
        h = _win_open(pid, _PTERM)
        if not h:
            return False
        try:
            return _win_created(h) == start and _win_terminate(h)
        finally:
            _win_close(h)
    if proc_start(pid) != start:
        return False
    try:
        os.kill(pid, sig)
        return True
    except OSError:
        return False


def kill_tree(pid, start=None, log=None):
    """Stop the process `pid` and everything it started: only processes still ours (L21, coordinator 11-17).
    start: the root's creation time as recorded when it was started or found (a caller holding a cached pid passes
    it); None: the caller holds the process (an un-waited Popen), so it is read now. The tree is taken by parent pid,
    a child never created before its parent (tree_of); just before each signal the member's creation time is checked
    again (signal_verified), and a member that is no longer the process recorded is skipped and named (log, else
    stderr). POSIX: SIGSTOP the tree (no new forks; up to 3 listings), then SIGKILL every member. Windows (it ran
    `taskkill /T /F`, whose tree walk trusts a stale ParentProcessId): terminate the root, then the tree, parents
    first, up to 3 listings. -> {"signalled": [pids], "skipped": [pids]}"""
    say = log or (lambda m: sys.stderr.write(m + "\n"))
    out = {"signalled": [], "skipped": []}
    if start is None:
        start = proc_start(pid)
        if start is None:
            return out

    def skip(p, s, what):
        if p not in out["skipped"]:
            out["skipped"].append(p)
            say("plat.kill_tree: pid %d not %s: no longer the process recorded (created %s, now %s)" % (
                p, what, s, proc_start(p)))
    members = []
    if IS_WIN:
        for _ in range(3):
            new = [m for m in tree_of(pid, start, members) if m not in members]
            if not new and members:
                break
            for p, s in new:
                members.append((p, s))
                if signal_verified(p, s):
                    out["signalled"].append(p)
                else:
                    skip(p, s, "terminated")
        return out
    import signal
    for _ in range(3):
        new = [m for m in tree_of(pid, start, members) if m not in members]
        if not new and members:
            break
        for p, s in new:
            members.append((p, s))
            if not signal_verified(p, s, signal.SIGSTOP):
                skip(p, s, "stopped")
    for p, s in members:
        if p in out["skipped"]:
            continue
        if signal_verified(p, s, signal.SIGKILL):
            out["signalled"].append(p)
        else:
            skip(p, s, "killed")
    return out


# ----------------------------------------------------------------------------------------------
# file lock (pipeline.kicad_lock)

def lock_nb(f):
    """Take an exclusive lock on the open file `f` or raise OSError at once. Windows: the msvcrt
    byte lock on byte 0 (per handle); POSIX: flock (per open file, so two opens conflict as on
    Windows, also inside one process)."""
    if IS_WIN:
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def unlock(f):
    if IS_WIN:
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


# ----------------------------------------------------------------------------------------------
# memory

def _win_pmc():
    import ctypes
    from ctypes import wintypes

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
    c = PMC()
    c.cb = ctypes.sizeof(PMC)
    return ctypes, wintypes, c


def _status_kb(pid, keys):
    out = {}
    try:
        with open("/proc/%s/status" % pid, encoding="ascii", errors="replace") as f:
            for line in f:
                k = line.split(":", 1)[0]
                if k in keys:
                    out[k] = int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return out


def mem_info(pid=None):
    """(resident, peak resident) bytes of `pid` (default: this process); (0, 0) when unknown.
    Windows: working set / peak working set (psapi GetProcessMemoryInfo); POSIX: VmRSS / VmHWM."""
    if IS_WIN:
        try:
            ctypes, wintypes, c = _win_pmc()
            # private library objects: argtypes set here must not leak into ctypes.windll users
            k32 = ctypes.WinDLL("kernel32")
            psapi = ctypes.WinDLL("psapi")
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(type(c)), wintypes.DWORD]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            if pid is None:
                k32.GetCurrentProcess.restype = wintypes.HANDLE
                h, close = k32.GetCurrentProcess(), False
            else:
                k32.OpenProcess.restype = wintypes.HANDLE
                k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
                h, close = k32.OpenProcess(0x1000 | 0x0010, False, int(pid)), True  # QUERY_LIMITED | VM_READ
                if not h:
                    return 0, 0
            try:
                if psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb):
                    return int(c.WorkingSetSize), int(c.PeakWorkingSetSize)
            finally:
                if close:
                    k32.CloseHandle(h)
        except Exception:  # noqa: BLE001
            pass
        return 0, 0
    st = _status_kb("self" if pid is None else pid, ("VmRSS", "VmHWM"))
    return st.get("VmRSS", 0) * 1024, st.get("VmHWM", 0) * 1024


def popen_peak_gb(popen):
    """Peak resident GB of a Popen child, or None. Windows: through the child's process handle,
    also after it exited (ingest.py's _peak_gb). POSIX: VmHWM while the child is not yet reaped,
    else None."""
    if IS_WIN:
        try:
            ctypes, wintypes, c = _win_pmc()
            h = int(popen._handle)
            if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(h), ctypes.byref(c), c.cb):
                return round(c.PeakWorkingSetSize / GB, 2)
        except Exception:  # noqa: BLE001
            pass
        return None
    hwm = _status_kb(popen.pid, ("VmHWM",)).get("VmHWM")
    return round(hwm * 1024 / GB, 2) if hwm else None


def _pss_bytes(pid):
    """POSIX: proportional set size (shared library pages split between their users), else RSS."""
    try:
        with open("/proc/%d/smaps_rollup" % pid, encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("Pss:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    try:
        with open("/proc/%d/statm" % pid) as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return 0


def tree_rss_gb(pid):
    """POSIX: memory of `pid` and all its descendants (sum of PSS), GB. Windows: None (not used)."""
    if IS_WIN:
        return None
    return sum(_pss_bytes(p) for p in [pid] + descendants(pid)) / GB


def _cgroup_mem():
    """POSIX: (limit bytes or None, usage bytes or None) of this cgroup (v2, then v1)."""
    for lim_p, use_p in (("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
                         ("/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes")):
        try:
            with open(lim_p) as f:
                s = f.read().strip()
        except OSError:
            continue
        lim = None if s == "max" else int(s)
        if lim is not None and lim >= (1 << 60):  # v1 "unlimited"
            lim = None
        use = None
        try:
            with open(use_p) as f:
                use = int(f.read().strip())
        except (OSError, ValueError):
            pass
        return lim, use
    return None, None


def _meminfo():
    out = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                out[k] = int(v.split()[0]) * 1024
    except (OSError, ValueError):
        pass
    return out


def free_mem_gb(default=None):
    """Available physical memory, GB. Windows: GlobalMemoryStatusEx ullAvailPhys (ingest.py's
    free_mem_gb); POSIX: MemAvailable, capped by what the cgroup limit leaves."""
    if IS_WIN:
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        s = MS()
        s.dwLength = ctypes.sizeof(MS)
        try:
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
            return s.ullAvailPhys / GB
        except Exception:  # noqa: BLE001
            return default
    mi = _meminfo()
    if "MemAvailable" not in mi:
        return default
    avail = mi["MemAvailable"]
    lim, use = _cgroup_mem()
    if lim is not None and use is not None:
        avail = min(avail, max(0, lim - use))
    return avail / GB


def mem_limit_gb():
    """Physical memory this process may use, GB: min(MemTotal, cgroup limit). Windows: total RAM."""
    if IS_WIN:
        import ctypes
        kb = ctypes.c_ulonglong(0)
        try:
            ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kb))
            return kb.value * 1024 / GB
        except Exception:  # noqa: BLE001
            return None
    total = _meminfo().get("MemTotal")
    lim, _ = _cgroup_mem()
    vals = [v for v in (total, lim) if v]
    return min(vals) / GB if vals else None


# ----------------------------------------------------------------------------------------------
# cpus and pids

def cpu_count():
    """CPUs this process may use: affinity, then the cgroup quota (cpu.max), rounded down."""
    n = os.cpu_count() or 1
    if IS_WIN:
        return n
    try:
        n = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        pass
    for path in ("/sys/fs/cgroup/cpu.max",):
        try:
            with open(path) as f:
                q, per = f.read().split()[:2]
            if q != "max":
                n = max(1, min(n, int(int(q) / int(per))))
        except (OSError, ValueError):
            pass
    try:
        with open("/sys/fs/cgroup/cpu/cpu.cfs_quota_us") as f:
            q = int(f.read())
        with open("/sys/fs/cgroup/cpu/cpu.cfs_period_us") as f:
            per = int(f.read())
        if q > 0:
            n = max(1, min(n, q // per))
    except (OSError, ValueError):
        pass
    return n


def _read_int(paths):
    for p in paths:
        try:
            with open(p) as f:
                s = f.read().strip()
            return None if s == "max" else int(s)
        except (OSError, ValueError):
            continue
    return None


def pids_max():
    """POSIX: the cgroup's pids.max (None = no limit or unknown)."""
    if IS_WIN:
        return None
    return _read_int(("/sys/fs/cgroup/pids.max", "/sys/fs/cgroup/pids/pids.max"))


def pids_current():
    if IS_WIN:
        return None
    return _read_int(("/sys/fs/cgroup/pids.current", "/sys/fs/cgroup/pids/pids.current"))


def proc_cmdline(pid):
    """POSIX: argv of a live process as a list ([] when gone)."""
    try:
        with open("/proc/%d/cmdline" % int(pid), "rb") as f:
            return [x.decode("utf-8", "replace") for x in f.read().split(b"\0") if x]
    except (OSError, ValueError):
        return []


def pid_alive(pid):
    if IS_WIN:
        p = subprocess.run(["tasklist", "/FI", "PID eq %d" % int(pid), "/NH"], capture_output=True, text=True)
        return str(int(pid)) in p.stdout
    return os.path.exists("/proc/%d" % int(pid))


def now_utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
