"""FX-CLEANUP (L21, coordinator 11-17): box/cleanup.sh stops a listed pid only while it is still the process listed
(its starttime, /proc/<pid>/stat field 22, re-read just before each kill). Expected values in expected.json, written
before the code.

  venv python -B -I tools/fixtures/cleanup/run_fx.py [--work DIR] [--bash PATH]

Git bash sources box/cleanup.sh with PCBR_CLEANUP_LIB=1, which returns after the script's functions: its body (the
listing of real processes, the kills, the deletes) never runs. A cleanup.sh without that mode is not run at all (its
cases fail as "no lib mode"). The functions read a stand-in proc dir under --work; kill is a stand-in that records.
No real process is read or signalled; nothing is deleted.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SCRIPT = os.path.join(R, "box", "cleanup.sh")
ARGV = sys.argv[1:]
WORK = os.path.abspath(ARGV[ARGV.index("--work") + 1]) if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_cleanup_")
BASH = ARGV[ARGV.index("--bash") + 1] if "--bash" in ARGV else \
    r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\bin\bash.exe"
X = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
RES = []


def case(name, got, want):
    RES.append((name, got == want, got, want))


def msys(p):
    """C:\\a\\b -> /c/a/b (Git bash)."""
    p = os.path.abspath(p).replace("\\", "/")
    return "/" + p[0].lower() + p[2:] if len(p) > 1 and p[1] == ":" else p


def stat_line(pid, name, start):
    return "%d (%s) S 1 %d %d 0 -1 4194560 100 0 0 0 0 0 0 0 20 0 1 0 %d 0 0\n" % (pid, name, pid, pid, start)


def main():
    fake = os.path.join(WORK, "proc")
    for pid, name, start, argv in ((5101, "python3", 9000, ["python3", "/root/pcbr/code/box/run_set.py", "run"]),
                                   (5102, "sshd", 9050, ["sshd", "-D"]),
                                   (5103, "pcbr", 9100, ["/root/pcbr/bin/pcbr", "--threads", "2"])):
        os.makedirs(os.path.join(fake, str(pid)), exist_ok=True)
        with open(os.path.join(fake, str(pid), "stat"), "w", encoding="ascii", newline="\n") as f:
            f.write(stat_line(pid, name, start))
        with open(os.path.join(fake, str(pid), "cmdline"), "wb") as f:
            f.write(b"\0".join(x.encode() for x in argv) + b"\0")
    with open(SCRIPT, encoding="utf-8") as f:
        src = f.read()
    res = {}
    if "PCBR_CLEANUP_LIB" in src:
        klog = os.path.join(WORK, "kill.log")
        lf = {}   # LF copies under --work: a Windows checkout (core.autocrlf) has CRLF, which bash does not read
        for name, path in (("cleanup.sh", SCRIPT), ("fx.sh", os.path.join(HERE, "fx.sh"))):
            with open(path, encoding="utf-8") as f:
                t = f.read().replace("\r", "")
            lf[name] = os.path.join(WORK, "lf_" + name)
            with open(lf[name], "w", encoding="utf-8", newline="\n") as f:
                f.write(t)
        p = subprocess.run([BASH, msys(lf["fx.sh"]), msys(lf["cleanup.sh"]), msys(fake), msys(klog)],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        print(p.stdout + p.stderr)
        for ln in p.stdout.splitlines():
            if ln.startswith("RESULT "):
                k, _, v = ln[7:].partition(" ")
                res[k] = v

        def klines(path):
            try:
                with open(path, encoding="utf-8") as f:
                    return [x.strip() for x in f if x.strip()]
            except OSError:
                return None
        k1, k2 = klines(klog + ".1"), klines(klog)
    else:
        k1 = k2 = None
    no = "no lib mode (PCBR_CLEANUP_LIB): not run"

    def part(key, i):
        v = res.get(key)
        if v is None:
            return no
        return v.split(" ", 1)[i] if i < len(v.split(" ", 1)) else ""
    case("FX-CLEANUP: ours lists each pid with its starttime", res["ours"].split() if "ours" in res else no,
         X["ours: 5101 and 5103 name a path under $BOX/ (starttimes 9000, 9100); 5102 does not"])
    rc1 = part("stop5101", 0)
    case("FX-CLEANUP: sig_checked signals a pid that is still the process listed",
         [k1, int(rc1)] if rc1 not in (no, "") else no,
         X["sig_checked STOP 5101 9000 while 5101 is still that process: kill -STOP 5101 sent, rc 0"])
    rc2 = part("kill5103", 0)
    case("FX-CLEANUP: sig_checked sends nothing to a reused pid and names it",
         [k2, int(rc2), "5103" in part("kill5103", 1)] if rc2 not in (no, "") else no,
         X["5103's pid is now another process (starttime 9999, a command line without $BOX/): sig_checked KILL 5103 9100 sends nothing, rc 1, a line names 5103"])
    body = src.split("PCBR_CLEANUP_LIB", 1)[-1]
    case("FX-CLEANUP: the kill rounds go through sig_checked",
         "sig_checked STOP" in body and "sig_checked KILL" in body and 'kill -STOP "$p"' not in body
         and 'kill -KILL "$p"' not in body,
         X["the kill rounds send every STOP and KILL through sig_checked, no bare kill by pid (source)"])
    bad = [r for r in RES if not r[1]]
    for name, ok, got, want in RES:
        print("%s %s" % ("PASS" if ok else "FAIL", name) + ("" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-CLEANUP %s: %d cases, %d failed (work %s)" % ("FAIL" if bad else "PASS", len(RES), len(bad), WORK))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
