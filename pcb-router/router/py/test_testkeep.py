"""Unit test of py/testkeep.py. Runs only under PCBR_TEST_KEEP=1 (off, the wrappers delete; this test never runs so).

  venv python -B -I test_testkeep.py --tmp <dir on D:>

Checks: a folder and a file are renamed aside, never deleted (contents kept); the same path set aside twice gets .kept1
and .kept2; away=True goes to <tmp>\\_kept_aside; a missing path keeps the original errors (rmtree ignore_errors
returns, otherwise FileNotFoundError; remove FileNotFoundError); a child process logs into the run's log; start()
refuses (exit 2) without a tmp and with a tmp on C:, creating nothing; the log's SET-ASIDE lines = the .kept paths on
disk; the off branch of each wrapper is the original call (source).
"""
import inspect
import os
import subprocess
import sys

import testkeep

RESULTS = []


def check(name, cond, info=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  %r" % (info,)))


def wfile(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def rtext(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def main(argv):
    if not testkeep.KEEP:
        sys.stderr.write("test_testkeep runs only under PCBR_TEST_KEEP=1\n")
        return 2
    tmp = argv[argv.index("--tmp") + 1] if "--tmp" in argv else None
    testkeep.start("test_testkeep", tmp)
    root = os.path.abspath(tmp)
    log = os.path.join(root, testkeep.LOG_NAME)

    d = os.path.join(root, "case", "s1e")
    wfile(os.path.join(d, "a.txt"), "one")
    testkeep.rmtree(d, ignore_errors=True)
    check("rmtree: the folder is gone and renamed to s1e.kept1 with its file", not os.path.exists(d)
          and rtext(os.path.join(d + ".kept1", "a.txt")) == "one")
    wfile(os.path.join(d, "a.txt"), "two")
    testkeep.rmtree(d)
    check("rmtree twice: .kept1 and .kept2, both with their contents", not os.path.exists(d)
          and rtext(os.path.join(d + ".kept1", "a.txt")) == "one" and rtext(os.path.join(d + ".kept2", "a.txt")) == "two")

    f = os.path.join(root, "case", "detail.routes")
    wfile(f, "r1")
    testkeep.remove(f)
    wfile(f, "r2")
    testkeep.remove(f)
    check("remove twice: detail.routes.kept1 and .kept2", not os.path.exists(f) and rtext(f + ".kept1") == "r1"
          and rtext(f + ".kept2") == "r2")

    g = os.path.join(root, "case", "watched", "pcbnew.json")
    wfile(g, "cfg")
    testkeep.remove(g, away=True)
    check("away=True: to <tmp>\\_kept_aside\\pcbnew.json.kept1, nothing new in the folder",
          not os.path.exists(g) and os.listdir(os.path.dirname(g)) == []
          and rtext(os.path.join(root, testkeep.AWAY_DIR, "pcbnew.json.kept1")) == "cfg")

    miss = os.path.join(root, "case", "no_such")
    testkeep.rmtree(miss, ignore_errors=True)
    try:
        testkeep.rmtree(miss)
        e1 = None
    except FileNotFoundError as e:
        e1 = e
    try:
        testkeep.remove(miss)
        e2 = None
    except FileNotFoundError as e:
        e2 = e
    check("missing: rmtree(ignore_errors) returns, rmtree and remove raise FileNotFoundError", e1 is not None
          and e2 is not None and not os.path.exists(miss + ".kept1"), (e1, e2))

    try:
        testkeep.rmtree(f + ".kept1")
        e3 = None
    except NotADirectoryError as e:
        e3 = e
    check("rmtree on a file: NotADirectoryError as shutil.rmtree, the file left as it is",
          e3 is not None and rtext(f + ".kept1") == "r1", e3)

    here = os.path.dirname(os.path.abspath(__file__))
    cf = os.path.join(root, "case", "child", "x.json")
    wfile(cf, "c")
    code = "import sys; sys.path.insert(0, %r); import testkeep; testkeep.remove(%r)" % (here, cf)
    r = subprocess.run([sys.executable, "-B", "-I", "-c", code], capture_output=True, text=True)
    lines = rtext(log).splitlines()
    check("a child process (no start()): set aside, logged in the run's log found above the path",
          r.returncode == 0 and rtext(cf + ".kept1") == "c"
          and any("\tSET-ASIDE\t" in ln and ln.split("\t")[5] == cf for ln in lines), (r.returncode, r.stderr))

    probe = os.path.join("C:\\", "pcbr_testkeep_probe_should_not_exist")
    rc = []
    for t in (None, probe):
        code = "import sys; sys.path.insert(0, %r); import testkeep; testkeep.start('probe', %r)" % (here, t)
        rc.append(subprocess.run([sys.executable, "-B", "-I", "-c", code], capture_output=True, text=True).returncode)
    check("start() refuses without a tmp and with a tmp on C: (exit 2), creating nothing", rc == [2, 2]
          and not os.path.exists(probe), rc)

    kept = []
    for top, dirs, files in os.walk(root):
        kept += [os.path.join(top, x) for x in dirs + files if ".kept" in x]
    n_log = sum(1 for ln in rtext(log).splitlines() if "\tSET-ASIDE\t" in ln)
    check("log: SET-ASIDE lines (%d) = .kept paths on disk (%d)" % (n_log, len(kept)), n_log == len(kept) == 6,
          (n_log, sorted(kept)))

    src_r, src_m = inspect.getsource(testkeep.rmtree), inspect.getsource(testkeep.remove)
    check("off branch = the original call: `if not KEEP: return shutil.rmtree(path, *args, **kwargs)` and "
          "`return os.remove(path, *args, **kwargs)`, before anything else",
          src_r.splitlines()[1:3] == ["    if not KEEP:", "        return shutil.rmtree(path, *args, **kwargs)"]
          and src_m.splitlines()[1:3] == ["    if not KEEP:", "        return os.remove(path, *args, **kwargs)"])

    n_ok = sum(1 for _, ok in RESULTS if ok)
    print("RESULT %d of %d passed" % (n_ok, len(RESULTS)))
    return 0 if n_ok == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
