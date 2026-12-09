"""FX-QUIETPROC: box/quiet.py's own-tree walk on the box tells a reused pid apart by start time (/proc/<pid>/stat field
22), and a process whose start time cannot be read breaks the chain and counts as foreign (coordinator 11-17 20:4x;
RULES_GAPS 11-17 16:49, 20:46 A3 and B2; Q2 Part 7 check N6, the box half). Against expected.json, written before
the code. Light: no KiCad, no pcbr; nothing outside --work is written; no real process is read or touched.

  venv python -B -I tools/fixtures/quietproc/run_fx.py [--work DIR] [--tree DIR]

--tree: the tree whose box/quiet.py is tested (default: this fixture's own tree). A stand-in /proc is a folder under
--work with one <pid>/stat file per process; quiet.py's os and open are stand-ins in its own module only (os.listdir
and open of "/proc..." read the folder, os.sysconf gives 100 ticks a second, os.name is "posix", os.getloadavg a
fixed value), and its time module is a stand-in whose sleep moves the folder to the window's second state and whose
perf_counter gives a 5 s window. Cases (expected.json's _note has the processes):
  R1 _posix_snapshot: every process with its CPU seconds, parent, kernel flag and start time (None when unreadable);
  T1-T3 tree(500, a, b): our own tree; a reused pid is not ours; no start time breaks the chain;
  S1 sample(5.0, 500): the foreign processes, those above 0.5 core and the guards on the box's rule.
"""
import builtins
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time as _time

HERE = os.path.dirname(os.path.abspath(__file__))
ARGV = sys.argv[1:]
TREE = os.path.abspath(ARGV[ARGV.index("--tree") + 1]) if "--tree" in ARGV else \
    os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
WORK = os.path.abspath(ARGV[ARGV.index("--work") + 1]) if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_quietproc_")
if os.path.exists(WORK) and os.listdir(WORK):
    sys.exit("FX-QUIETPROC: --work must be new or empty: %s" % WORK)
os.makedirs(WORK, exist_ok=True)
EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
RES = []
PROC = os.path.join(WORK, "proc")
KT = 0x00200000   # PF_KTHREAD


def case(name, fn):
    try:
        got = fn()
    except Exception as e:  # noqa: BLE001
        got = "raised %r" % (e,)
    RES.append((name, got == EXP[name], got, EXP[name]))


def stat_line(pid, name, ppid, ut, start, flags=0, cut=False):
    """A /proc/<pid>/stat line: fields 1-21, then 22 (starttime) and two more; `start` "x" is unreadable; `cut` ends
    the line after field 21."""
    head = "%d (%s) S %d %d %d 0 -1 %d 0 0 0 0 %d 0 0 0 20 0 1 0" % (pid, name, ppid, pid, pid, flags, ut)
    return head + ("\n" if cut else " %s 4096 100 18446744073709551615\n" % start)


# pid -> (name, ppid, utime ticks, start, flags, cut) in the window's first (A) and second (B) state
A = {1: ("init", 0, 100, 1, 0, False), 2: ("kthreadd", 0, 0, 2, KT, False), 3: ("kworker/0:1", 2, 500, 3, KT, False),
     500: ("q2drive", 1, 0, 1000, 0, False), 501: ("python3", 500, 0, 1100, 0, False),
     502: ("kicad-cli", 501, 0, 1200, 0, False), 503: ("pcbr", 500, 0, 1150, 0, False),
     600: ("foreign", 1, 1000, 900, 0, False), 700: ("old_child", 500, 0, 950, 0, False),
     701: ("old_grandchild", 700, 0, 960, 0, False), 900: ("nostart", 500, 100, "x", 0, False),
     901: ("nostart_child", 900, 0, 1500, 0, False), 950: ("cutline", 500, 0, None, 0, True)}
B = dict(A)
B.update({3: ("kworker/0:1", 2, 1000, 3, KT, False), 500: ("q2drive", 1, 100, 1000, 0, False),
          501: ("reused", 1, 300, 1300, 0, False), 502: ("kicad-cli", 501, 250, 1200, 0, False),
          503: ("pcbr", 500, 400, 1150, 0, False), 600: ("foreign", 1, 1400, 900, 0, False),
          700: ("old_child", 500, 500, 950, 0, False), 701: ("old_grandchild", 700, 100, 960, 0, False),
          802: ("reused_child", 501, 200, 1350, 0, False), 900: ("nostart", 500, 450, "x", 0, False),
          901: ("nostart_child", 900, 50, 1500, 0, False), 950: ("cutline", 1, 300, None, 0, True)})


def write_state(st):
    if os.path.isdir(PROC):
        shutil.rmtree(PROC)   # the stand-in folder under --work only
    for pid, (name, ppid, ut, start, flags, cut) in st.items():
        os.makedirs(os.path.join(PROC, str(pid)))
        with open(os.path.join(PROC, str(pid), "stat"), "w", encoding="utf-8", newline="\n") as f:
            f.write(stat_line(pid, name, ppid, ut, start, flags, cut))


class OsShim:
    name = "posix"

    def __getattr__(self, n):
        return getattr(os, n)

    @staticmethod
    def listdir(p):
        return sorted(os.listdir(PROC)) if p == "/proc" else os.listdir(p)

    @staticmethod
    def sysconf(n):
        if n != "SC_CLK_TCK":
            raise ValueError(n)
        return 100

    @staticmethod
    def getloadavg():
        return (1.0, 1.0, 1.0)


def fake_open(p, *a, **k):
    if isinstance(p, str) and p.startswith("/proc/"):
        p = os.path.join(PROC, *p[len("/proc/"):].split("/"))
    return builtins.open(p, *a, **k)


class TimeShim:
    def __init__(self):
        self.pc = [0.0, 5.0]

    def __getattr__(self, n):
        return getattr(_time, n)

    def perf_counter(self):
        return self.pc.pop(0) if self.pc else 5.0

    def sleep(self, s):
        write_state(B)


spec = importlib.util.spec_from_file_location("quiet_under_test", os.path.join(TREE, "box", "quiet.py"))
quiet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quiet)
quiet.os = OsShim()
quiet.open = fake_open


def start_of(v):
    return v[4] if len(v) > 4 else "no start field"


write_state(A)
SA = {}
SB = {}


def r1():
    SA.update(quiet._posix_snapshot())
    return {str(p): [round(SA[p][0], 3), SA[p][1], SA[p][3], start_of(SA[p])] if p in SA else "absent"
            for p in (3, 500, 501, 900, 950)}


case("R1 the reader keeps every process with its parent and CPU; field 22 is the start time, null when it cannot be read", r1)
write_state(B)
try:
    SB.update(quiet._posix_snapshot())
except Exception as e:  # noqa: BLE001  (the tree cases then fail on their own)
    print("second snapshot raised %r" % (e,))
T = []


def tree():
    if not T:
        T.append(set(quiet.tree(500, SA, SB)))
    return T[0]


case("T1 our own tree: the root and the processes started at or after the parent they name",
     lambda: sorted(tree() & {500, 501, 502, 503}))
case("T2 a reused pid is not ours: 700 and 701 (started before the process now at pid 500), 501 reused in the window and 802 its child",
     lambda: sorted(tree() & {700, 701, 501, 802}))
case("T3 no start time breaks the chain: 900 and 950 are read, and 900, 950 and 901 are not ours",
     lambda: [900 in SA, 950 in SA, 900 in tree(), 950 in tree(), 901 in tree()])


def s1():
    write_state(A)
    quiet.time = TimeShim()
    try:
        s = quiet.sample(5.0, 500)
    finally:
        quiet.time = _time
    over = s.get("over_half")
    top = sorted([t["pid"], round(t["cores"], 3)] for t in s["top"] if t["cores"] > 0)
    return {"own": s["own"], "over_half": over, "top": top, "broken": s["broken"], "foreign_sum": s["foreign_sum"]}


case("S1 a box sample counts them as foreign: own, over_half, every foreign process of top by pid, broken, foreign_sum", s1)

bad = [r for r in RES if not r[1]]
for name, ok, got, want in RES:
    print("%s %s" % ("PASS" if ok else "FAIL", name) + ("" if ok else " (got %s, want %s)" % (
        json.dumps(got, sort_keys=True), json.dumps(want, sort_keys=True))))
print("FX-QUIETPROC %s: %d cases, %d failed (tree %s, work %s)" % ("FAIL" if bad else "PASS", len(RES), len(bad), TREE, WORK))
sys.exit(1 if bad else 0)
