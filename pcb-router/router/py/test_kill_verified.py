"""plat.kill_tree stops only processes that are still ours (L21, coordinator 11-17: "only by exact PID, our own"):
the tree is taken by parent pid with a child never created before its parent; just before each signal the member's
creation time is checked again against the one recorded, and a member that no longer matches is skipped and named;
a caller holding a cached pid passes the root's recorded creation time (start=). Windows no longer runs
`taskkill /T` (its tree walk trusts a stale ParentProcessId): it terminates through a handle whose creation time it
has just checked. bench.kill_tree goes through plat.kill_tree. L's test, written before the code; expected values
inline.

  venv python -I test_kill_verified.py [py dir]

Stand-ins only: a stand-in /proc (os.listdir and open), os.kill, signal and subprocess, and the Windows calls; the
stand-in pids are not multiples of 4 (no real Windows process has them). The only real calls are proc_start on this
process and on pid 3 (none), and signal_verified on this process with a wrong creation time (it must send nothing).
"""
import builtins
import importlib.util
import io
import os
import sys
import types

ARGV = sys.argv[1:]
PY = os.path.abspath(ARGV[0]) if ARGV else os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PY)
spec = importlib.util.spec_from_file_location("plat_under_test", os.path.join(PY, "plat.py"))
plat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plat)

RES = []


def case(name, fn, want):
    try:
        got = fn()
    except Exception as ex:  # noqa: BLE001  (before the code)
        got = "raised %r" % (ex,)
    RES.append((name, got == want, got, want))


STOP, KILL = 19, 9
# the stand-in world: pid -> [ppid, start, name]; R 501 -> C 601 -> G 701; F 801 names 601 but was created before it
def world():
    return {1: [0, 10, "init"], 501: [1, 1000, "python"], 601: [501, 1100, "pcbr"], 701: [601, 1200, "kicad-cli"],
            801: [601, 900, "foreign"]}


class Posix:
    """plat's os / open / signal / subprocess for one call, on a stand-in /proc; os.kill records (pid, sig)."""

    def __init__(self, procs, on_kill=None):
        self.procs, self.sent, self.on_kill, self.ran = procs, [], on_kill, []

    def stat(self, pid):
        pp, st, name = self.procs[pid]
        return "%d (%s) S %d 0 0 0 -1 0 0 0 0 0 1 1 0 0 20 0 1 0 %d 0 0\n" % (pid, name, pp, st)

    def __enter__(self):
        me = self
        real_os = os

        class O:
            name = "posix"

            def __getattr__(self, k):
                return getattr(real_os, k)

            @staticmethod
            def listdir(p):
                if str(p).replace("\\", "/") == "/proc":
                    return [str(k) for k in me.procs] + ["self"]
                return real_os.listdir(p)

            @staticmethod
            def kill(pid, sig):
                if pid not in me.procs:
                    raise ProcessLookupError(pid)
                me.sent.append((pid, sig))
                if me.on_kill:
                    me.on_kill(pid, sig, me.procs)

        def fopen(p, mode="r", *a, **k):
            s = str(p).replace("\\", "/")
            if s.startswith("/proc/"):
                parts = s.split("/")
                pid = int(parts[2])
                if pid not in me.procs:
                    raise FileNotFoundError(s)
                if parts[3] == "stat":
                    t = me.stat(pid)
                elif parts[3] == "cmdline":
                    t = me.procs[pid][2] + "\0"
                else:
                    raise FileNotFoundError(s)
                return io.BytesIO(t.encode()) if "b" in mode else io.StringIO(t)
            return builtins.open(p, mode, *a, **k)

        sig = types.ModuleType("signal")
        sig.SIGSTOP, sig.SIGKILL, sig.SIGTERM = STOP, KILL, 15
        sub = types.SimpleNamespace(run=lambda *a, **k: me.ran.append(a[0] if a else k.get("args")),
                                    PIPE=-1, STDOUT=-2, DEVNULL=-3)
        self.saved = (plat.os, plat.__dict__.get("open"), plat.IS_WIN, sys.modules.get("signal"), plat.subprocess)
        plat.os, plat.open, plat.IS_WIN, plat.subprocess = O(), fopen, False, sub
        sys.modules["signal"] = sig
        return self

    def __exit__(self, *exc):
        o, op, w, sg, sub = self.saved
        plat.os, plat.IS_WIN, plat.subprocess = o, w, sub
        if op is None:
            plat.__dict__.pop("open", None)
        else:
            plat.open = op
        sys.modules["signal"] = sg
        return False


class Win:
    """plat's Windows calls for one call: the process list, the handle calls, subprocess (taskkill) recorded."""

    def __init__(self, procs, on_term=None):
        self.procs, self.term, self.on_term, self.ran = procs, [], on_term, []

    def __enter__(self):
        me = self
        names = ("_win_procs", "_win_open", "_win_created", "_win_close", "_win_terminate")
        self.saved = {k: plat.__dict__.get(k) for k in names}
        self.saved_sub, self.saved_win = plat.subprocess, plat.IS_WIN
        plat._win_procs = lambda: {p: (v[0], v[1]) for p, v in me.procs.items()}
        plat._win_open = lambda pid, access=0: pid if pid in me.procs else None
        plat._win_created = lambda h: me.procs[h][1] if h in me.procs else None
        plat._win_close = lambda h: None

        def term(h):
            me.term.append(h)
            if me.on_term:
                me.on_term(h, me.procs)
            return True
        plat._win_terminate = term
        plat.subprocess = types.SimpleNamespace(run=lambda *a, **k: me.ran.append(a[0] if a else k.get("args")),
                                                PIPE=-1, STDOUT=-2, DEVNULL=-3)
        plat.IS_WIN = True
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            if v is None:
                plat.__dict__.pop(k, None)
            else:
                setattr(plat, k, v)
        plat.subprocess, plat.IS_WIN = self.saved_sub, self.saved_win
        return False


def quiet_log():
    lines = []
    return lines, lines.append


def t1():
    with Posix(world()) as P:
        plat.kill_tree(501)
    return P.sent


case("POSIX: the tree is 501, 601, 701 (801 names 601 but was created before it): STOP each, then KILL each", t1,
     [(501, STOP), (601, STOP), (701, STOP), (501, KILL), (601, KILL), (701, KILL)])


def t2():
    def reuse(pid, sig, procs):
        if (pid, sig) == (701, STOP):   # 601 ends and its pid is taken by another process before the KILL round
            procs[601] = [1, 5000, "other"]
    lines, log = quiet_log()
    with Posix(world(), reuse) as P:
        r = plat.kill_tree(501, log=log)
    return [P.sent, (r or {}).get("skipped"), any("601" in x for x in lines)]


case("POSIX: 601's pid is another process by the KILL round: 601 not killed, skipped and named", t2,
     [[(501, STOP), (601, STOP), (701, STOP), (501, KILL), (701, KILL)], [601], True])


def t3():
    lines, log = quiet_log()
    with Posix(world()) as P:
        plat.kill_tree(501, start=999, log=log)   # a cached pid recorded with creation time 999; the live 501 is 1000
    return P.sent


case("POSIX: kill_tree with the root's recorded creation time, the pid now another process: nothing sent", t3, [])


def t4():
    with Win(world()) as W:
        plat.kill_tree(501)
    return [W.term, W.ran]


case("Windows: terminate 501, 601, 701 through checked handles (not 801); no taskkill", t4, [[501, 601, 701], []])


def t5():
    def reuse(h, procs):
        if h == 501:   # 601 ends and its pid is taken by another process before its turn
            procs[601] = [1, 5000, "other"]
    lines, log = quiet_log()
    with Win(world(), reuse) as W:
        r = plat.kill_tree(501, log=log)
    return [W.term, (r or {}).get("skipped"), any("601" in x for x in lines), W.ran]


case("Windows: 601's pid is another process at its turn: not terminated, skipped and named", t5,
     [[501, 701], [601], True, []])


def t6():
    s = plat.proc_start(os.getpid())
    return [isinstance(s, int) and s > 0, plat.proc_start(3)]


case("proc_start: this process has an integer creation time; pid 3 (no such process) None", t6, [True, None])


def t7():
    s = plat.proc_start(os.getpid())
    return plat.signal_verified(os.getpid(), s + 1, 0)


case("signal_verified on this process with a wrong creation time: nothing sent (False)", t7, False)


def t8():
    spec2 = importlib.util.spec_from_file_location("bench_under_test", os.path.join(PY, "bench.py"))
    bench = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(bench)
    calls, ran = [], []
    saved = (plat.kill_tree, sys.modules.get("plat"), bench.subprocess)
    plat.kill_tree = lambda pid, start=None, log=None: calls.append(pid)
    sys.modules["plat"] = plat
    bench.subprocess = types.SimpleNamespace(run=lambda *a, **k: ran.append(a[0] if a else k.get("args")))
    try:
        bench.kill_tree(601)
    finally:
        plat.kill_tree = saved[0]
        if saved[1] is None:
            sys.modules.pop("plat", None)
        else:
            sys.modules["plat"] = saved[1]
        bench.subprocess = saved[2]
    return [calls, ran]


case("bench.kill_tree goes through plat.kill_tree (no taskkill /T of its own)", t8, [[601], []])

bad = [r for r in RES if not r[1]]
for name, ok, got, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
print("TEST-KILL-VERIFIED %s: %d cases, %d failed" % ("PASS" if not bad else "FAIL", len(RES), len(bad)))
sys.exit(1 if bad else 0)
