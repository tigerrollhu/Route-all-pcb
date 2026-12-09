"""q2tracesite.py (judge repo tools/signoff_retry/q2): the child-process half of 2.1.4's traced run (final MERGED.md
2.1.4; Part 5 V14b, coordinator 11-17 02:3x). q2trace.py traces the segment's own Python process; this file traces
the Python processes the segment starts.

The driver copies this file, once per test, to <out>/trace_site/sitecustomize.py, a folder outside every code tree.
In a traced run of a Python hunk only (never in a compared run) it sets
  PYTHONPATH = <out>/trace_site            (before any PYTHONPATH the run already had)
  Q2TRACE    = {"site": <out>/trace_site, "out": <run dir>/trace, "code": <code tree>, "files": [paths in the tree]}
Every Python process of the run that reads PYTHONPATH (one started without -I, -E or -S) imports this module at
start-up, before its own code. If Q2TRACE is set it puts a line tracer on the named files of the code tree, in the
process and its threads, and writes <out>/<pid>.json at once and again at its end:
  {"format": "q2-trace-proc/1", "pid", "ppid", "executable", "argv", "ended": true|false, "files": {path: [lines]}}
("ended": false is a process that ended without Python's exit handlers, e.g. killed; its lines are those written at
start, none; "handed_to_q2trace": true is the segment's main process, which q2trace.py traces itself). After it, the next sitecustomize on sys.path (one the interpreter's own install has) is run as before.
The harness's kicad_env() drops PYTHONPATH for KiCad's processes; the recorder (q2rec.py), which stands in front of
KiCad's python, puts the site folder back for the real program when Q2TRACE is set, so KiCad's bundled python is
traced too if it reads PYTHONPATH (logged per platform). The code tree is not changed. Standard library only.
"""
import os
import sys


def _q2_start():
    spec = os.environ.get("Q2TRACE")
    if not spec:
        return None
    import json
    import threading
    try:
        cfg = json.loads(spec)
        out, code, files = cfg["out"], cfg["code"], list(cfg["files"])
    except (ValueError, KeyError, TypeError):
        return None
    want = {os.path.normcase(os.path.abspath(os.path.join(code, *f.split("/")))): f for f in files}
    st = {"hits": {f: set() for f in files}, "pid": os.getpid(), "on": True}
    seen = {}

    def rel_of(fn):
        r = seen.get(fn, False)
        if r is False:
            r = want.get(os.path.normcase(os.path.abspath(fn)))
            seen[fn] = r
        return r

    def tracer(frame, event, arg):
        rel = rel_of(frame.f_code.co_filename)
        if rel is None or not st["on"]:
            return None
        got = st["hits"][rel]

        def local(fr, ev, a):
            if ev == "line":
                got.add(fr.f_lineno)
            return local
        return local

    def dump(ended):
        try:
            os.makedirs(out, exist_ok=True)
            p = os.path.join(out, "%d.json" % os.getpid())
            with open(p + ".tmp", "w", encoding="utf-8", newline="\n") as f:
                json.dump({"format": "q2-trace-proc/1", "pid": os.getpid(), "ppid": os.getppid(),
                           "executable": sys.executable, "argv": list(getattr(sys, "orig_argv", None) or sys.argv),
                           "ended": ended, "handed_to_q2trace": st.get("handed", False),
                           "files": {k: sorted(v) for k, v in st["hits"].items()}}, f, indent=1)
                f.write("\n")
            os.replace(p + ".tmp", p)
        except OSError:
            pass

    def at_end():
        if st["on"]:
            sys.settrace(None)
            threading.settrace(None)
            dump(True)

    def handoff():
        """q2trace.py traces the main process itself (its trace.json); this hook stops in that process"""
        sys.settrace(None)
        threading.settrace(None)
        st["on"] = False
        st["handed"] = True
        dump(False)

    real_exit = os._exit

    def q2_exit(n):
        at_end()
        real_exit(n)

    def after_fork():
        st["hits"] = {f: set() for f in files}
        st["pid"] = os.getpid()
        dump(False)

    import atexit
    atexit.register(at_end)
    os._exit = q2_exit
    if hasattr(os, "register_at_fork"):
        os.register_at_fork(after_in_child=after_fork)
    dump(False)
    threading.settrace(tracer)
    sys.settrace(tracer)
    return handoff


def _q2_chain():
    """run the sitecustomize this one shadows (the next one on sys.path), as the interpreter would have"""
    import importlib.machinery
    import importlib.util
    here = os.path.normcase(os.path.dirname(os.path.abspath(__file__)))
    rest = [p for p in sys.path if os.path.normcase(os.path.abspath(p or os.curdir)) != here]
    try:
        spec = importlib.machinery.PathFinder.find_spec("sitecustomize", rest)
    except (ImportError, ValueError):
        spec = None
    if spec is not None and spec.loader is not None:
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)


q2_trace_handoff = _q2_start()
_q2_chain()
