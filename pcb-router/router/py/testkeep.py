"""PCBR_TEST_KEEP=1: the test suites delete nothing (the user's rule; the director, 11-22).

The suites call these wrappers where they used shutil.rmtree / os.remove:

  testkeep.rmtree(path, *args, **kwargs)    for shutil.rmtree
  testkeep.remove(path, *args, **kwargs)    for os.remove / os.unlink / Path.unlink

Off (PCBR_TEST_KEEP unset, or anything but "1"): each wrapper calls exactly the function it replaces, with the same
arguments, and start() does nothing. Behaviour is unchanged.

On (PCBR_TEST_KEEP=1; child processes inherit it):
- a path that exists is renamed aside to <path>.kept<N> in the same directory, N = 1, 2, ... the first free one. The
  test sees the path gone as before; all its contents stay on disk. With away=True (for a folder whose listing the
  code under test reads, where a sibling would change what it sees) the path goes to <tmp root>\\_kept_aside\\
  <name>.kept<N> instead;
- one line per wrapper call is appended to <tmp root>\\TEST_KEEP.log (tab-separated): time, suite, pid, what
  (SET-ASIDE, MISSING, NOT-A-DIR, NOT-A-FILE, FAILED), the call, the original path, the new path. The tmp root is the
  --tmp the suite gave start(); a child process (a fake the suite starts) finds it as the nearest folder above the path
  that holds a TEST_KEEP.log, else uses the path's own folder;
- a missing path follows the original call's semantics: rmtree with ignore_errors returns, otherwise the same error
  shutil.rmtree raises; remove raises the same FileNotFoundError os.remove raises. Nothing is ever deleted;
- start(suite, tmp) prints the banner first and, at exit, how many paths were set aside during the run (the suite's
  own calls and its children's, counted from the log). Without a tmp, or with a tmp on C:, it refuses: exit code 2.

A suite that clears PCBR_* from its environment imports this module before it does, so KEEP is read first.
Stdlib only.
"""
import atexit
import datetime
import errno
import os
import shutil
import sys
import time

ENV = "PCBR_TEST_KEEP"
KEEP = os.environ.get(ENV, "").strip() == "1"
LOG_NAME = "TEST_KEEP.log"
AWAY_DIR = "_kept_aside"

_state = {"suite": None, "log": None, "start_at": 0}


def _now():
    return datetime.datetime.now().isoformat(timespec="milliseconds")


def _suite():
    if _state["suite"]:
        return _state["suite"]
    return os.path.basename(sys.argv[0]) if sys.argv and sys.argv[0] else "?"


def _find_log(p):
    """The log of this run: start()'s, else the nearest TEST_KEEP.log above p, else one in p's folder."""
    if _state["log"]:
        return _state["log"]
    d = os.path.dirname(os.path.abspath(p))
    x = d
    while True:
        cand = os.path.join(x, LOG_NAME)
        if os.path.isfile(cand):
            return cand
        up = os.path.dirname(x)
        if up == x:
            return os.path.join(d, LOG_NAME)
        x = up


def _log(what, call, p, q=""):
    line = "\t".join((_now(), _suite(), str(os.getpid()), what, call, p, q)) + "\n"
    with open(_find_log(p), "a", encoding="utf-8") as f:
        f.write(line)


def _follow(p, q):
    """p was renamed to q: if the log lay inside p, it moved with it."""
    lg = _state["log"]
    if lg and os.path.normcase(lg).startswith(os.path.normcase(p) + os.sep):
        _state["log"] = q + lg[len(p):]


def _aside(p, call, away):
    """Rename p to the first free <p>.kept<N> (away: <tmp root>\\_kept_aside\\<name>.kept<N>); -> the new path.
    Raises the last OSError when it cannot."""
    p = os.path.abspath(p)
    if away:
        d = os.path.join(os.path.dirname(_find_log(p)), AWAY_DIR)
        os.makedirs(d, exist_ok=True)
        stem = os.path.join(d, os.path.basename(p))
    else:
        stem = p
    last = None
    for _ in range(6):
        n = 1
        while os.path.lexists("%s.kept%d" % (stem, n)):
            n += 1
        q = "%s.kept%d" % (stem, n)
        try:
            os.rename(p, q)
        except FileExistsError as e:   # taken meanwhile: the next free N
            last = e
            continue
        except OSError as e:            # held open for a moment (Windows): retry briefly, then give up
            last = e
            time.sleep(0.2)
            continue
        _follow(p, q)
        _log("SET-ASIDE", call, p, q)
        return q
    _log("FAILED", call, p, repr(last))
    raise last


def rmtree(path, *args, away=False, **kwargs):
    if not KEEP:
        return shutil.rmtree(path, *args, **kwargs)
    p = os.fspath(path)
    ignore = kwargs.get("ignore_errors", args[0] if args else False)
    onerror = kwargs.get("onerror", args[1] if len(args) > 1 else None)
    onexc = kwargs.get("onexc")
    if os.path.isdir(p) and not os.path.islink(p):
        try:
            _aside(p, "rmtree", away)
        except OSError:
            if not ignore:
                raise
        return
    # missing, a file or a link: shutil.rmtree deletes nothing there and fails; the same error, from scandir
    _log("MISSING" if not os.path.lexists(p) else "NOT-A-DIR", "rmtree", os.path.abspath(p))
    try:
        with os.scandir(p):
            pass
        raise NotADirectoryError(errno.ENOTDIR, "Cannot call rmtree on a symbolic link", p)
    except OSError as e:
        if ignore:
            return
        if onexc is not None:
            onexc(os.scandir, p, e)
        elif onerror is not None:
            onerror(os.scandir, p, sys.exc_info())
        else:
            raise


def remove(path, *args, away=False, **kwargs):
    if not KEEP:
        return os.remove(path, *args, **kwargs)
    p = os.fspath(path)
    if not os.path.lexists(p):
        _log("MISSING", "remove", os.path.abspath(p))
        os.lstat(p)   # raises the FileNotFoundError os.remove raises for this path
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), p)
    if os.path.isdir(p) and not os.path.islink(p):   # os.remove refuses a folder and deletes nothing
        _log("NOT-A-FILE", "remove", os.path.abspath(p))
        if os.name == "nt":
            raise OSError(errno.EACCES, "Access is denied", p, 5)
        raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR), p)
    _aside(p, "remove", away)


def _set_aside_since(log, at):
    try:
        with open(log, "rb") as f:
            f.seek(at)
            return sum(1 for ln in f.read().decode("utf-8", "replace").splitlines() if "\tSET-ASIDE\t" in ln)
    except OSError:
        return -1


def start(suite, tmp):
    """Under KEEP: refuse a run without a tmp or with a tmp on C: (exit 2); else open the log, print the banner and,
    at exit, the set-aside count. Off: nothing."""
    if not KEEP:
        return
    _state["suite"] = suite
    if not tmp:
        sys.stderr.write("%s=1: %s refuses to start: no --tmp given (its default scratch is on C:); give a --tmp on "
                         "D:.\n" % (ENV, suite))
        sys.stderr.flush()
        sys.exit(2)
    root = os.path.abspath(tmp)
    if os.path.splitdrive(root)[0].upper() == "C:":
        sys.stderr.write("%s=1: %s refuses to start: --tmp %s is on C: (short of space); give a --tmp on D:.\n"
                         % (ENV, suite, root))
        sys.stderr.flush()
        sys.exit(2)
    os.makedirs(root, exist_ok=True)
    log = os.path.join(root, LOG_NAME)
    with open(log, "a", encoding="utf-8") as f:
        f.write("\t".join((_now(), suite, str(os.getpid()), "START", "", root, "")) + "\n")
        at = f.tell()
    _state["log"], _state["start_at"] = log, at
    print("TEST_KEEP=1: nothing is deleted; set-aside paths are listed in %s" % log, flush=True)

    def _end():
        lg = _state["log"]
        n = _set_aside_since(lg, _state["start_at"])
        try:
            with open(lg, "a", encoding="utf-8") as f:
                f.write("\t".join((_now(), suite, str(os.getpid()), "END", "", root, "set aside %d" % n)) + "\n")
        except OSError:
            pass
        print("TEST_KEEP=1: %d path(s) set aside, none deleted (%s)" % (n, lg), flush=True)

    atexit.register(_end)
