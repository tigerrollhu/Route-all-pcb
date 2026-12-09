"""fakesampler.py (Q2 driver fixtures): a stand-in for box/quiet.py's sample(window_s, own_pid) (RUN_RECORDS.md rule 6;
L's interface, judge l1 68582a9), loaded by the driver from the path a fixture plan names (driver.monitor.sampler).
It never samples the machine. Its state is the folder in env FAKEQ2_SAMPLER_STATE (the case's state folder):
  - a sample breaks the guard "single" while <state>/foreign_now exists (fakeseg.py's action foreign makes it during
    one run), and for the first n calls when <state>/sampler.json holds {"broken_first": n};
  - every call appends {"n", "t", "own_pid", "window_s", "ok"} to <state>/samples.jsonl;
  - call n raises when <state>/sampler.json holds {"raise_at": n} (Part 7, P6 check d12).
It returns a sample in quiet.py's form: {t, window_s, platform, ok, broken, foreign_sum, max_single, system_cores,
load1, own, top}.
"""
import json
import os
import threading
import time

LOCK = threading.Lock()     # Part 7: the monitors of runs in flight at once call it from their own threads


def sample(window_s=5.0, own_pid=None):
    st = os.environ.get("FAKEQ2_SAMPLER_STATE") or "."
    t0 = time.time()
    time.sleep(max(0.0, float(window_s)))
    with LOCK:
        return _sample(st, t0, window_s, own_pid)


def _sample(st, t0, window_s, own_pid):
    cf = os.path.join(st, "sampler_n.txt")
    n = 1 + (int(open(cf).read()) if os.path.exists(cf) else 0)
    with open(cf, "w") as f:
        f.write(str(n))
    cfg = {}
    p = os.path.join(st, "sampler.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            cfg = json.load(f)
    if int(cfg.get("raise_at", 0)) == n:
        # Part 7 (P6 check d12 / N18): a sample that fails; the driver keeps the error and stops after the run
        raise RuntimeError("fixture sampler: call %d fails (sampler.json raise_at)" % n)
    busy =os.path.exists(os.path.join(st, "foreign_now")) or n <= int(cfg.get("broken_first", 0))
    with open(os.path.join(st, "samples.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"n": n, "t": t0, "own_pid": own_pid, "window_s": window_s, "ok": not busy}) + "\n")
    posix = os.name != "nt"
    top = [{"pid": 999999, "name": "fixture foreign", "cores": 3.0}] if busy else [{"pid": 999998, "name": "idle fixture",
                                                                                    "cores": 0.1}]
    return {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)), "window_s": round(float(window_s), 3),
            "platform": "posix" if posix else "win", "ok": not busy, "broken": ["single", "sum"] if busy else [],
            "foreign_sum": 3.0 if busy else 0.1, "max_single": 3.0 if busy else 0.1,
            "system_cores": None if posix else 0.5, "load1": 0.3 if posix else None, "own": 2, "top": top}
