"""Self-test of router/py/plat.py on this machine (Windows PC or Linux box). Owner: G.

  python test_plat.py        exit 0 when every check passes

Checks: path mapping, command splitting of batch templates (ids with spaces), the KiCad lock
across processes and across two handles of one process, kill_tree on a child + grandchild,
memory / cpu / pids readings.
"""
import os
import shlex
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "router", "py"))
import plat  # noqa: E402

BAD = []


def check(name, ok, info=""):
    print("%-4s %s %s" % ("ok" if ok else "FAIL", name, info))
    if not ok:
        BAD.append(name)


def t_paths():
    p = plat.map_path(r"C:\Users\notin\pcb-route-data\boards\pcbworld_subset\newdrc\a b\processed_v9_guide_v3.kicad_pcb")
    want = os.path.join(plat.DATA, "boards", "pcbworld_subset", "newdrc", "a b", "processed_v9_guide_v3.kicad_pcb")
    check("map_path data root", p == want, p)
    check("map_path slashes", plat.map_path("c:/users/notin/pcb-route-data/x/y.json") == os.path.join(plat.DATA, "x", "y.json"))
    check("map_path root", plat.map_path(r"D:\fuether\pcb-route\baseline\q1.json") == os.path.join(plat.ROOT, "baseline", "q1.json"))
    check("map_path other", plat.map_path("/etc/hosts") == "/etc/hosts")
    if plat.IS_WIN and not os.environ.get("PCBR_DATA"):
        check("windows DATA default", plat.DATA == r"C:\Users\notin\pcb-route-data")
        q = r"C:\Users\notin\pcb-route-data\boards\x\y.kicad_pcb"
        check("windows map_path identity", plat.map_path(q) == q)
    check("EXE", plat.EXE == (".exe" if plat.IS_WIN else ""))


def t_argv():
    tmpl = ('"{py}" "{p}" "{pcb}" "{dir}" --id "{id}" --threads {threads} --pcbr "{pcbr}"')
    cmd = tmpl.format(py="/root/pcbr/venv/bin/python", p="/x/router/py/pipeline.py", pcb="/d/a b/x.kicad_pcb",
                      dir="/r/boards/0022_OpenVNAVI_motor unit", id="0022_OpenVNAVI_motor unit", threads=4,
                      pcbr="/root/pcbr/bin/t/pcbr")
    v = shlex.split(cmd)
    check("shlex split ids with spaces", v[3] == "/r/boards/0022_OpenVNAVI_motor unit" and v[5] == "0022_OpenVNAVI_motor unit"
          and len(v) == 10, repr(v))
    odd = "0007_raspberry_pi_pullup_button_pullup_shutdown_button(revB)"
    v = shlex.split('env "A=B C" "x" --id "%s"' % odd)
    check("shlex env prefix + parentheses", v == ["env", "A=B C", "x", "--id", odd], repr(v))
    check("argv passthrough on Windows" if plat.IS_WIN else "argv split on POSIX",
          plat.argv(cmd) == (cmd if plat.IS_WIN else shlex.split(cmd)))


CHILD_LOCK = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import plat
f = open(sys.argv[2], "a+b")
plat.lock_nb(f)
open(sys.argv[3], "w").close()
time.sleep(float(sys.argv[4]))
plat.unlock(f)
f.close()
"""


def t_lock():
    d = tempfile.mkdtemp(prefix="plat_")
    lp, ready = os.path.join(d, "lock"), os.path.join(d, "ready")
    rpy = os.path.dirname(plat.__file__)
    p = subprocess.Popen([sys.executable, "-c", CHILD_LOCK, rpy, lp, ready, "3"])
    t0 = time.time()
    while not os.path.exists(ready) and time.time() - t0 < 30:
        time.sleep(0.05)
    f = open(lp, "a+b")
    try:
        plat.lock_nb(f)
        busy = False
        plat.unlock(f)
    except OSError:
        busy = True
    check("lock held by another process -> OSError", busy)
    p.wait(timeout=30)
    try:
        plat.lock_nb(f)
        got = True
    except OSError:
        got = False
    check("lock free after the holder exits", got)
    g = open(lp, "a+b")
    try:
        plat.lock_nb(g)
        second = True
        plat.unlock(g)
    except OSError:
        second = False
    check("second handle in the same process is refused", not second)
    plat.unlock(f)
    f.close()
    g.close()


CHILD_TREE = r"""
import subprocess, sys, time
g = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
open(sys.argv[1], "w").write(str(g.pid))
time.sleep(120)
"""


def alive(pid):
    if plat.IS_WIN:
        return plat.pid_alive(pid)
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def t_kill():
    d = tempfile.mkdtemp(prefix="plat_")
    gp = os.path.join(d, "g.pid")
    p = subprocess.Popen([sys.executable, "-c", CHILD_TREE, gp])
    t0 = time.time()
    while not (os.path.exists(gp) and os.path.getsize(gp)) and time.time() - t0 < 30:
        time.sleep(0.05)
    g = int(open(gp).read())
    if not plat.IS_WIN:
        check("descendants sees the grandchild", g in plat.descendants(p.pid))
        gb = plat.tree_rss_gb(p.pid)
        check("tree_rss_gb > 0", gb is not None and gb > 0.001, "%.3f GB" % gb)
        check("popen_peak_gb (live child)", (plat.popen_peak_gb(p) or 0) > 0)
    plat.kill_tree(p.pid)
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    time.sleep(1)
    check("kill_tree: child gone", p.poll() is not None)
    check("kill_tree: grandchild gone", not alive(g), "pid %d" % g)


def t_mem():
    rss, peak = plat.mem_info()
    check("mem_info self", rss > 1 << 20 and peak >= rss, "%.0f / %.0f MB" % (rss / 2 ** 20, peak / 2 ** 20))
    fr = plat.free_mem_gb()
    lim = plat.mem_limit_gb()
    check("free_mem_gb", fr is not None and fr > 0, "%s GB" % (None if fr is None else round(fr, 1)))
    check("mem_limit_gb", lim is not None and lim > 0, "%s GB" % (None if lim is None else round(lim, 1)))
    check("cpu_count", plat.cpu_count() >= 1, str(plat.cpu_count()))
    print("info pids %s / %s" % (plat.pids_current(), plat.pids_max()))


if __name__ == "__main__":
    print("plat", plat.__file__, "IS_WIN", plat.IS_WIN, "DATA", plat.DATA, "ROOT", plat.ROOT, "python", sys.version.split()[0])
    for t in (t_paths, t_argv, t_lock, t_kill, t_mem):
        try:
            t()
        except Exception as e:  # noqa: BLE001
            check(t.__name__, False, repr(e))
    print("RESULT", "ok" if not BAD else "FAIL " + ", ".join(BAD))
    sys.exit(1 if BAD else 0)
