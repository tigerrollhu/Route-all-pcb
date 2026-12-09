"""q2trace.py (judge repo tools/signoff_retry/q2): the line tracer of 2.1.4's traced run (final MERGED.md 2.1.4; Part 4
V14). The driver runs one extra, uncompared run of the new arm per changed hunk; for a Python hunk the segment's own
command `python [flags] <script> args` becomes

  python [flags] q2trace.py --code <code tree> --file <path in the tree> [--file ...] --out <trace.json> [--isolated]
         -- <script> args

which runs <script> as __main__ (sys.argv as python would set it; with --isolated, the -I of the original command, the
script's folder is not put on sys.path) with a line tracer on the named files of the code tree, in this process and
its threads. At the end, however the script ends, it writes <out>:
  {"format": "q2-trace/1", "files": {path: [line numbers executed]}, "script": <script>}
and the script's own exit stands. A changed line that runs in a child process (KiCad's python, a helper started by
the code) is not seen here: q2tracesite.py (Part 5 V14b) traces those that read PYTHONPATH; the plan's if_not_run
says how a hunk that no traced run executes is known not to run.
Standard library only.
"""
import json
import os
import runpy
import sys
import threading


def main():
    args = sys.argv[1:]
    if "--" not in args:
        raise SystemExit("q2trace: usage: --code <tree> --file <path> ... --out <trace.json> [--isolated] -- <script> args")
    k = args.index("--")
    opts, rest = args[:k], args[k + 1:]
    code, out, files, iso = None, None, [], False
    i = 0
    while i < len(opts):
        if opts[i] in ("--code", "--file", "--out") and i + 1 < len(opts):
            if opts[i] == "--code":
                code = opts[i + 1]
            elif opts[i] == "--file":
                files.append(opts[i + 1])
            else:
                out = opts[i + 1]
            i += 2
        elif opts[i] == "--isolated":
            iso = True
            i += 1
        else:
            raise SystemExit("q2trace: unknown option %r" % opts[i])
    if not code or not out or not files or not rest:
        raise SystemExit("q2trace: --code, --out, at least one --file and a script are needed")
    want = {os.path.normcase(os.path.abspath(os.path.join(code, *f.split("/")))): f for f in files}
    hits = {f: set() for f in files}
    seen = {}

    def rel_of(fn):
        r = seen.get(fn, False)
        if r is False:
            r = want.get(os.path.normcase(os.path.abspath(fn)))
            seen[fn] = r
        return r

    def tracer(frame, event, arg):
        rel = rel_of(frame.f_code.co_filename)
        if rel is None:
            return None
        got = hits[rel]

        def local(fr, ev, a):
            if ev == "line":
                got.add(fr.f_lineno)
            return local
        return local

    def dump():
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"format": "q2-trace/1", "files": {k_: sorted(v) for k_, v in hits.items()}, "script": rest[0]},
                      f, indent=1)
            f.write("\n")

    script = rest[0]
    sys.argv = list(rest)
    # the script's sys.path as python gives it: never this folder (a run without -I put it first), and the script's
    # own folder first unless the original command had -I
    here = os.path.normcase(os.path.dirname(os.path.abspath(__file__)))
    sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.abspath(p or os.curdir)) != here]
    if not iso:
        sys.path.insert(0, os.path.dirname(os.path.abspath(script)))
    # Part 5 V14b: in a run whose own command reads PYTHONPATH, the child-process tracer (q2tracesite.py, imported as
    # sitecustomize) is on in this process too; this process is traced here, so that one stops
    handoff = getattr(sys.modules.get("sitecustomize"), "q2_trace_handoff", None)
    if callable(handoff):
        handoff()
    threading.settrace(tracer)
    sys.settrace(tracer)
    try:
        runpy.run_path(script, run_name="__main__")
    finally:
        sys.settrace(None)
        threading.settrace(None)
        dump()


if __name__ == "__main__":
    main()
