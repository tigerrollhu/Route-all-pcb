"""quiet.py: the CPU quiet check of RUN_RECORDS.md rule 6 (final freeze, lines 1-4; AUDIT_MERGED M05). Owner G.

  sample(window_s=5.0, own_pid=None) -> one sample: the mean over one window per process, from CPU-time deltas
  guards(procs, own, system_cores, posix) -> the guards a sample breaks (names, in GUARDS order)

A sample: {"t": the window's start (UTC, plat form "%Y-%m-%dT%H:%M:%SZ"), "window_s": the window measured,
"platform": "win" | "posix", "ok": no guard broken, "broken": [names], "foreign_sum": cores of all foreign processes,
"max_single": the largest foreign process's cores, "system_cores": System's (pid 4) cores on Windows, else None,
"load1": the 1-minute load on POSIX, else None, "own": how many processes of our own tree, "over_half": how many
foreign processes are above 0.5 core (L19, 11-17), "top": every foreign process above 0.5 core, none left out (rule 6
line 3; Q2's check, coordinator 11-17; they are top[:over_half]), and at least the 8 busiest [{pid, name, cores}],
busiest first}.

Who is foreign (rule 6, "Who counts as foreign" and line 3): every process outside our own run's tree (own_pid and its
descendants, in either snapshot). Exempt: on Windows pid 0 (Idle) and pid 4 (System; its cores are recorded and have
their own guard); on POSIX kernel threads (PF_KTHREAD, kthreadd and its children), as pid 0 and 4 are on the PC.
The tree is guarded against a reused pid by creation time (Q2's check, coordinator 11-17): a child is never created
before its parent, so a process's parent is the process of its parent pid created last at or before it, and one
created before every process of that pid is nobody's child (its parent pid was reused); a process with no creation
time is nobody's child and nobody's parent: the chain breaks there and it is foreign (coordinator 11-17 20:4x). On
POSIX the creation time is /proc/<pid>/stat field 22 (starttime); a process whose starttime cannot be read is kept
with none. Within the window a pid is the same process when its creation time is the same (with none, when its parent
pid is the same); otherwise all its CPU time is the window's.
The guards, either one blocks a start:
  single  on the PC one foreign process above 1 core; on the box one process outside our tree above 0.5 core (line 3)
  sum     all foreign processes together 2 cores or more
  system  System alone 2 cores or more (Windows)
Windows reads every process's kernel + user time through NtQuerySystemInformation (no handle is opened, so System and
protected processes are read too); POSIX reads /proc/<pid>/stat (utime + stime). Nothing here changes any process.
"""
import os
import struct
import time

GUARDS = ("single", "sum", "system")
PC_SINGLE = 1.0      # rule 6: no single foreign process may use more than one core (PC)
BOX_SINGLE = 0.5     # rule 6 line 3: every process outside its own tree above 0.5 core (box)
SUM_CORES = 2.0      # all foreign processes together: 2 cores or more blocks
SYSTEM_CORES = 2.0   # System alone: 2 cores or more blocks
EXEMPT_WIN = (0, 4)
PF_KTHREAD = 0x00200000


def now_utc(t=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def guards(procs, own, system_cores, posix=None):
    """The guards broken by one sample. procs: [{pid, cores, kernel?}]; own: our tree's pids; system_cores: System's
    cores (None off Windows); posix: the box's rule (default: this machine's)."""
    posix = (os.name != "nt") if posix is None else posix
    fr = [p for p in procs if p["pid"] not in own and not p.get("kernel") and (posix or p["pid"] not in EXEMPT_WIN)]
    out = []
    if any(p["cores"] > (BOX_SINGLE if posix else PC_SINGLE) for p in fr):
        out.append("single")
    if sum(p["cores"] for p in fr) >= SUM_CORES:
        out.append("sum")
    if system_cores is not None and system_cores >= SYSTEM_CORES:
        out.append("system")
    return out


# ---- snapshots: {pid: (cpu seconds, ppid, name, kernel thread, created)}; created: Windows CreateTime (100 ns units
# since 1601), POSIX starttime (clock ticks since boot); one machine's values compare with each other only. A stand-in
# snapshot may leave created out (four values): no creation time.

def created_of(v):
    """A snapshot value's creation time, or None."""
    return v[4] if len(v) > 4 else None

def _win_snapshot():
    import ctypes
    if ctypes.sizeof(ctypes.c_void_p) != 8:
        raise OSError("quiet.py reads SYSTEM_PROCESS_INFORMATION with the 64-bit layout only")
    ntdll = ctypes.WinDLL("ntdll")
    size = 1 << 20
    while True:
        buf = ctypes.create_string_buffer(size)
        need = ctypes.c_ulong(0)
        st = ntdll.NtQuerySystemInformation(5, buf, size, ctypes.byref(need)) & 0xFFFFFFFF
        if st == 0xC0000004:   # STATUS_INFO_LENGTH_MISMATCH
            size = max(size * 2, need.value + (1 << 16))
            continue
        if st != 0:
            raise OSError("NtQuerySystemInformation: status 0x%08x" % st)
        break
    raw, base, out, off = buf.raw, ctypes.addressof(buf), {}, 0
    while True:
        nxt = struct.unpack_from("<I", raw, off)[0]
        created, user, kern = struct.unpack_from("<qqq", raw, off + 32)   # CreateTime, UserTime, KernelTime
        nlen = struct.unpack_from("<H", raw, off + 56)[0]
        nptr = struct.unpack_from("<Q", raw, off + 64)[0]
        pid, ppid = struct.unpack_from("<QQ", raw, off + 80)
        name = ""
        if nptr and nlen and base <= nptr < base + size:
            s = nptr - base
            name = raw[s:s + nlen].decode("utf-16-le", "replace")
        elif pid == 0:
            name = "Idle"
        out[int(pid)] = ((user + kern) / 1e7, int(ppid), name, False, int(created))
        if nxt == 0:
            break
        off += nxt
    return out


def _posix_snapshot():
    tck = float(os.sysconf("SC_CLK_TCK"))
    out = {}
    for n in os.listdir("/proc"):
        if not n.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % n, "rb") as f:
                st = f.read().decode("utf-8", "replace")
        except OSError:
            continue
        i, j = st.find("("), st.rfind(")")
        f = st[j + 2:].split()
        try:   # fields 4 ppid, 9 flags, 14 utime, 15 stime (f[0] is field 3)
            ppid, flags, ut, stt = int(f[1]), int(f[6]), int(f[11]), int(f[12])
        except (IndexError, ValueError):
            continue
        try:   # field 22 starttime; one that cannot be read is no creation time: the process is kept, nobody's child
            start = int(f[19])
        except (IndexError, ValueError):
            start = None
        pid = int(n)
        kern = bool(flags & PF_KTHREAD) or pid == 2 or ppid == 2
        out[pid] = ((ut + stt) / tck, ppid, st[i + 1:j], kern, start)
    return out


def snapshot():
    return _win_snapshot() if os.name == "nt" else _posix_snapshot()


def tree(own_pid, *snaps):
    """own_pid and every descendant in any of the snapshots -> their pids (a pid whose process in the last snapshot
    that has it is ours). A process is (pid, created); its parent is the process of its parent pid created last at or
    before it, so a child is never created before its parent (Q2's check, coordinator 11-17: a parent pid that died and
    was reused links no foreign process into our tree). A process with no creation time is nobody's child."""
    inst, last = {}, {}   # pid -> {created: ppid}; pid -> created of its process in the last snapshot that has it
    for s in snaps:
        for pid, v in s.items():
            c = created_of(v)
            inst.setdefault(pid, {})[c] = v[1]
            last[pid] = c
    kids = {}
    for pid, cs in inst.items():
        for c, pp in cs.items():
            if c is None or pp == pid:
                continue
            before = [pc for pc in inst.get(pp, {}) if pc is not None and pc <= c]
            if before:
                kids.setdefault((pp, max(before)), []).append((pid, c))
    seen = {(own_pid, c) for c in inst.get(own_pid, {None: None})}
    todo = list(seen)
    while todo:
        for k in kids.get(todo.pop(), ()):
            if k not in seen:
                seen.add(k)
                todo.append(k)
    return {own_pid} | {pid for pid, c in last.items() if (pid, c) in seen}


def pinned_apart(own_pid, pids):
    """box4 slots (2026-12-05): when our own process is pinned to a strict subset of the online CPUs, a process whose
    CPU affinity shares no CPU with ours cannot take our cores, so it is not foreign (another pinned arm, the pinned
    build lane). An unpinned driver (affinity = every CPU) exempts nothing, so the rule is unchanged there; a process
    whose affinity cannot be read stays foreign. -> the set of exempt pids."""
    if os.name == "nt" or not hasattr(os, "sched_getaffinity"):
        return set()
    try:
        mine = os.sched_getaffinity(own_pid)
        every = os.sched_getaffinity(1) | set(range(os.cpu_count() or 0))
    except OSError:
        return set()
    if not mine or mine >= every:
        return set()
    out = set()
    for pid in pids:
        try:
            if not (os.sched_getaffinity(pid) & mine):
                out.add(pid)
        except OSError:
            pass
    return out


def sample(window_s=5.0, own_pid=None):
    """One sample (module docstring): two snapshots window_s apart; cores = CPU-seconds delta / wall delta."""
    own_pid = os.getpid() if own_pid is None else own_pid
    posix = os.name != "nt"
    t0 = time.time()
    w0 = time.perf_counter()
    a = snapshot()
    time.sleep(max(0.0, window_s))
    b = snapshot()
    dw = max(1e-6, time.perf_counter() - w0)
    own_tree = tree(own_pid, a, b)
    apart = pinned_apart(own_pid, [p for p in b if p not in own_tree]) if posix else set()
    own = own_tree | apart
    procs = []
    for pid, v in b.items():
        cpu, ppid, name, kern = v[:4]
        c, ca = created_of(v), created_of(a[pid]) if pid in a else None
        if pid in a and (c == ca if c is not None and ca is not None else a[pid][1] == ppid):
            prev = a[pid][0]   # the same process (the same creation time; with none, the same parent pid)
        else:   # a process born inside the window, a pid reused in it, or one with no creation time whose parent pid
            # changed: all its CPU time is the window's
            prev = 0.0
        procs.append({"pid": pid, "ppid": ppid, "name": name, "cores": max(0.0, (cpu - prev) / dw), "kernel": kern})
    system = None
    if not posix:
        sp = [p for p in procs if p["pid"] == 4]
        system = round(sp[0]["cores"], 3) if sp else None
    br = guards(procs, own, system, posix)
    fr = sorted((p for p in procs if p["pid"] not in own and not p["kernel"] and (posix or p["pid"] not in EXEMPT_WIN)),
                key=lambda p: -p["cores"])
    n_half = sum(1 for x in fr if x["cores"] > BOX_SINGLE)
    load1 = None
    if posix:
        try:
            load1 = round(os.getloadavg()[0], 2)
        except OSError:
            load1 = None
    return {"t": now_utc(t0), "window_s": round(dw, 3), "platform": "posix" if posix else "win", "ok": not br,
            "broken": br, "foreign_sum": round(sum(p["cores"] for p in fr), 3),
            "max_single": round(fr[0]["cores"], 3) if fr else 0.0, "system_cores": system, "load1": load1,
            "own": len(own_tree & set(b)), "apart": len(apart & set(b)), "over_half": n_half,
            # rule 6 line 3 (Q2's check, coordinator 11-17): every foreign process above 0.5 core, none left out, and at
            # least the 8 busiest (fr is busiest first, so those above 0.5 core are its head: top[:over_half])
            "top": [{"pid": p["pid"], "name": p["name"], "cores": round(p["cores"], 3)} for p in fr[:max(8, n_half)]]}


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(sample(float(sys.argv[1]) if len(sys.argv) > 1 else 5.0), indent=1))
