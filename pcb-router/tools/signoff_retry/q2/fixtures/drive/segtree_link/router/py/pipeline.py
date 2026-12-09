"""pipeline.py of the stub code tree for q2seg.py's route and reference (the coordinator 11-18 13:3x, item 2): the link
routers' shapes (link 1 e5230fa, link 2 9739c14 router/py/pipeline.py): STAGES, INGEST, LIMITS, LIMITS_M (chk_q2fix
甲1: S0j's limit is max(LIMITS["S0"], LIMITS_M["S0"]), 1b94070 :72, :78, :1782-1783), kicad_lock(path),
_kicad_py(), _env_kicad(), _run_pass1(cmd, timeout, env, log, meta, key, clean, aside, reports, where), _run_fill(ingest,
d, timeout, env, log, meta, key, where), _run(cmd, timeout, env, log, cwd, step), and the command line
pipeline.py PCB WD --id B --threads T --from-stage S --pcbr P. Each call is recorded (one JSON line to env
Q2SEG_STUB_LOG, else to stub_calls.jsonl in the folder the call works in; a pcbr by its file name only, so both arms
write the same lines); the files the steps make are written as stand-ins, from the bytes they read. Not the router's
code; it only answers like it."""
import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STAGES = ["S0", "S0j", "S0h", "S3", "S5", "S6"]
INGEST = os.path.join(HERE, "ingest.py")
LIMITS = {"S0": 120, "S0h": 30, "S3": 40, "S5": 15, "S6": 180}
LIMITS_M = {"S0": 300, "S0h": 60, "S3": 330, "S5": 120, "S6": 300}
SEEN_ENV = ("PCBR_HUMAN_REF", "KBOARD_REFILL_TIMEOUT")    # two of ingest.REF_ENV_KEYS: logged when a step sees them
KICAD_LOCK = os.environ.get("PCBR_KICAD_LOCK", os.path.join(HERE, ".kicad_lock_D"))
HELD = []                   # the lock paths held now (kicad_lock), recorded with each KiCad step


def _log(d, fn, **kw):
    p = os.environ.get("Q2SEG_STUB_LOG")
    if not p:
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "stub_calls.jsonl")
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(dict(kw, fn=fn, file=os.path.abspath(__file__)), default=str, sort_keys=True) + "\n")


def _sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _write(p, text):
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


class kicad_lock:
    def __init__(self, path=KICAD_LOCK):
        self.path = path

    def __enter__(self):
        HELD.append(self.path)
        return self

    def __exit__(self, *exc):
        HELD.pop()
        return False


def _kicad_py():
    return sys.executable


def _env_kicad():
    return dict(os.environ)


def _run_pass1(cmd, timeout, env, log, meta, key, clean=(), aside=(), reports=(), where=None):
    """S0j's first pass, ingest.py ref ORIG JD --id B: the judge dir's board model, human routes and reports, and the
    model.json the fill reads"""
    orig, jd = cmd[3], cmd[4]
    _log(jd, "_run_pass1", args=cmd[2:3] + cmd[5:], timeout=timeout, key=key, where=where, locked=bool(HELD),
         env_seen=sorted(k for k in SEEN_ENV if k in os.environ or k in (env or {})))
    raise_ = os.environ.get("Q2SEG_STUB_PASS1_RAISE")     # chk_q2fix 乙1 / 乙2: the router's own error, an env stop
    if raise_ == "KeyError":
        raise KeyError("stub: the router's own KeyError inside S0j")
    if raise_ == "KicadRunStop":
        import kicad_step
        raise kicad_step.KicadRunStop("user_config_changed", "stub: the user's KiCad config changed", "S0j", where)
    os.makedirs(jd, exist_ok=True)
    h = _sha(orig)
    human = "" if os.environ.get("Q2SEG_STUB_EMPTY_HUMAN") else "human routes of %s\n" % h
    for n, t in (("board.pcbr", "board model of %s\n" % h), ("human.routes", human),
                 ("human_stats.json", '{"wl_mm": 3.0}\n'), ("ingest_report.json", '{"board_sha256": "%s"}\n' % h),
                 ("model.json", "{}\n")):
        _write(os.path.join(jd, n), t)
    return 0, "", "", 0.1


def _run_fill(ingest, d, timeout, env, log, meta, key, where=None):
    _log(d, "_run_fill", timeout=timeout, key=key, where=where, locked=bool(HELD))
    os.remove(os.path.join(d, "model.json"))
    return 0, "", "", 0.1


def _run(cmd, timeout, env, log, cwd=None, step=None):
    """S0h: PCBR opt BOARD HUMAN TRIM (env Q2SEG_STUB_S0H_RC: its exit)"""
    rc = int(os.environ.get("Q2SEG_STUB_S0H_RC", "0"))
    _log(cwd, "_run", pcbr=os.path.basename(cmd[0]), args=[os.path.basename(x) for x in cmd[1:]], timeout=timeout)
    _write(cmd[4], "trimmed %s" % open(cmd[3], encoding="utf-8").read())
    return rc, "", "" if rc == 0 else "stub pcbr opt failed", 0.2


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("pcb")
    ap.add_argument("wd")
    ap.add_argument("--id")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--from-stage", choices=STAGES)
    ap.add_argument("--pcbr")
    a = ap.parse_args(argv[1:])
    rc = int(os.environ.get("Q2SEG_STUB_ROUTE_RC", "0"))
    _log(a.wd, "pipeline", id=a.id, threads=a.threads, from_stage=a.from_stage, pcbr=os.path.basename(a.pcbr or ""),
         pcb_sha256=_sha(a.pcb), kicad_lock=os.environ.get("PCBR_KICAD_LOCK") is not None)
    b = _sha(os.path.join(a.wd, "board.pcbr"))          # S0's board model, staged by the plan
    _write(os.path.join(a.wd, "opt.routes"), "routes of %s\n" % b)
    with open(os.path.join(a.wd, "row.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"ok": rc == 0, "board_pcbr_sha256": b, "from_stage": a.from_stage}, f, sort_keys=True)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
