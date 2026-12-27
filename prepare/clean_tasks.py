"""Make all v1.7.4 tasks from an installed v1.7.3 catalogue. One script for all 127; --cases only chooses which run now.

  python clean_tasks.py --source CATALOG_OF_v1.7.3 --kicad KICAD_PYTHON [--cases 70 55 ...] [--first-core30] [--redo]

One board at a time. Waits while the PC has little memory left. The v1.7.3 catalogue is only read.
Results: build/tasks/<case>/, one line per case in reports/clean.jsonl.
"""
import argparse
import ctypes
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from neutral import neutral, neutral_project

ROOT = Path(__file__).resolve().parents[1]
BUILD, WORK, LOG = ROOT / "build/tasks", ROOT / "build/work", ROOT / "reports/clean.jsonl"


def commit_free_mb():
    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [(n, ctypes.c_uint64) for n in (
            "phys", "phys_free", "page", "page_free", "virt", "virt_free", "ext")]
    s = Status()
    s.length = ctypes.sizeof(s)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
    return s.page_free / 2**20, s.phys_free / 2**20


def wait_for_memory(need, limit_s=2400):
    t = time.monotonic()
    while commit_free_mb()[0] < need:
        if time.monotonic() - t > limit_s:
            return False
        time.sleep(15)
    return True


def run(case, a):
    src, out, work = a.source / case, BUILD / case, WORK / case
    for p in (out, work):
        if p.exists():
            shutil.rmtree(p)          # only this script's own output of an earlier try
    work.mkdir(parents=True)
    need = 1400 + 14 * (src / "fixed/input.kicad_pcb").stat().st_size / 2**20
    if not wait_for_memory(need):
        return dict(id=case, error=f"less than {need:.0f} MB of memory free for 40 minutes")
    env = {k: v for k, v in os.environ.items() if k.upper() not in {"PYTHONHOME", "PYTHONPATH"}}
    env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", OPENBLAS_NUM_THREADS="1")
    with open(work / "log.txt", "wb") as log:
        p = subprocess.Popen([str(a.kicad), "-B", "-X", "utf8", str(ROOT / "prepare/clean_worker.py"), str(src), str(out), str(work)],
                             stdout=log, stderr=log, env=env, cwd=work, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
        try:
            p.wait(a.timeout)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
            p.wait()
            return dict(id=case, error=f"no result after {a.timeout} s")
    if p.returncode or not (work / "note.json").is_file():
        tail = (work / "log.txt").read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1:]
        return dict(id=case, error=(tail or ["exit " + str(p.returncode)])[0][:300])
    for side in ("exam", "fixed"):
        neutral(out / side / "input.kicad_pcb")
        neutral_project(out / side / "input.kicad_pro")
    return json.loads((work / "note.json").read_text(encoding="utf-8"))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--kicad", type=Path, required=True)
    p.add_argument("--cases", nargs="*")
    p.add_argument("--first-core30", action="store_true", help="the 30 boards of Core30 first, then the rest")
    p.add_argument("--redo", action="store_true", help="also cases that already have a result")
    p.add_argument("--timeout", type=int, default=2400)
    p.add_argument("--neutral-only", action="store_true", help="only the last text step, on tasks already built")
    a = p.parse_args()
    a.source = a.source.resolve()
    every = sorted(d.name for d in a.source.iterdir() if (d / "exam/challenge.json").is_file())
    core = (ROOT / "core30/boards_core30.txt").read_text(encoding="utf-8").replace(",", " ").split()
    todo = a.cases or ([c for c in core if c in every] + [c for c in every if c not in core] if a.first_core30 else every)
    if a.neutral_only:
        print("lines changed:", sum(neutral(p) for c in todo for p in sorted((BUILD / c).glob("*/input.kicad_pcb"))),
              "project sections emptied:", sum(neutral_project(p) for c in todo for p in sorted((BUILD / c).glob("*/input.kicad_pro"))))
        return
    LOG.parent.mkdir(exist_ok=True)
    done = {}
    if LOG.is_file():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            done[r["id"]] = r
    for case in todo:
        if not a.redo and case in done and "error" not in done[case] and (BUILD / case / "exam/challenge.json").is_file():
            continue
        r = run(case, a)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(case, r.get("error") or f"ok {r['seconds']} s, removed {r['removed']}, sizes {len(r['class_sizes'])}, probe {r['probe_errors']}, "
              f"excused {r['excused']}, left {r['blank_after']}, open {r['open_listed']}", flush=True)


if __name__ == "__main__":
    main()
