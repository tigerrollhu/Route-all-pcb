"""pipeline.py of the stub code tree for q2seg.py's fixtures (P2 check P22): the repair loop pieces q2seg.py calls,
recording how they were called (one JSON line per call to env Q2SEG_STUB_LOG). Not the router's code."""
import json
import os


def _log(fn, **kw):
    with open(os.environ["Q2SEG_STUB_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(kw, fn=fn, file=os.path.abspath(__file__)), default=str) + "\n")


def _drc_nets(wd, row):
    _log("_drc_nets", wd=wd, row=row)
    return ["N1", "N2"], ["N3", "N2"]


def _net_ids(path):
    return {"N1": 1, "N2": 2, "N3": 3}


def _read_open(path):
    return [4]


def _strip_nets(src, dst, drop, open_ids):
    _log("_strip_nets", src=src, dst=dst, drop=sorted(drop), open=sorted(open_ids))
    with open(dst, "w", encoding="utf-8") as f:
        f.write("stripped\n")


def _opt_env(wd, rin, meta):
    meta["env"] = "stub"
    return dict(os.environ)


def _run_router(argv, backstop, env, log, wd):
    _log("_run_router", argv=argv, backstop=backstop, wd=wd)
    with open(argv[4], "w", encoding="utf-8") as f:
        f.write("routes\n")
    return 0, "", "", 0.5
