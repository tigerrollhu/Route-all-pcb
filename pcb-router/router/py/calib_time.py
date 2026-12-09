"""M0b target 4: KiCad 9 wall times per board (load / zone refill / DRC), one board per process. Owner: B.

  KiCad python:  calib_time.py one <ref.kicad_pcb> <workdir> <out.json>
      copies the board (+ .kicad_pro, .kicad_dru) into <workdir>, then in this one process:
      load = pcbnew.LoadBoard, refill = ZONE_FILLER.Fill(all zones), drc = pcbnew.WriteDRCReport on the refilled board
      (custom rules from the copied .kicad_dru, all track errors); peak working set of the process.
  venv:          calib_time.py all <boards.json> <hardtier_k9 dir> <run dir>   one `one` subprocess per board, sequential,
      skips boards whose json exists; checks free memory before each board (needs 4 GB).
"""
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTER = os.path.dirname(HERE)
HARNESS = os.path.join(os.path.dirname(ROUTER), "harness")
KICAD_PY = r"C:\Users\notin\pcb-route-data\KiCad9\bin\python.exe"


def peak_ws_mb():
    import ctypes
    from ctypes import wintypes

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
    c = PMC()
    c.cb = ctypes.sizeof(PMC)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    gpmi = ctypes.windll.psapi.GetProcessMemoryInfo
    gpmi.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
    gpmi.restype = wintypes.BOOL
    gpmi(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return round(c.PeakWorkingSetSize / 2 ** 20)


def mode_one(argv):
    src, work, out = argv[0], argv[1], argv[2]
    sys.path.insert(0, HARNESS)
    import kquiet  # noqa: F401  (must precede pcbnew)
    import pcbnew
    os.makedirs(work, exist_ok=True)
    stem = os.path.splitext(src)[0]
    dst = os.path.join(work, "t.kicad_pcb")
    shutil.copyfile(src, dst)
    for ext in (".kicad_pro", ".kicad_dru"):
        if os.path.exists(stem + ext):
            shutil.copyfile(stem + ext, os.path.join(work, "t" + ext))
    res = {"board": src}
    t0 = time.time()
    b = pcbnew.LoadBoard(dst)
    res["load_s"] = round(time.time() - t0, 2)
    res["zones"] = len(list(b.Zones()))
    t0 = time.time()
    # harness kboard.refill: dedupes zone UUIDs first (KiCad 9 ZONE_FILLER deadlock on equal-priority overlapping
    # zones with one UUID: 0 CPU forever; hit on TinyFPGA) and has a watchdog
    import kboard
    ok, changed = kboard.refill(b)
    res["refill_ok"] = bool(ok)
    res["refill_uuid_dedupe"] = len(changed)
    res["refill_s"] = round(time.time() - t0, 2)
    t0 = time.time()
    rep = os.path.join(work, "drc.rpt")
    units = getattr(pcbnew, "EDA_UNITS_MM", None)
    if units is None:
        units = getattr(pcbnew, "EDA_UNITS_MILLIMETRES")
    try:
        ok = pcbnew.WriteDRCReport(b, rep, units, True)
    except SystemError as ex:  # KiCad 9.0.8 python: "returned a result with an exception set", report written
        ok = os.path.exists(rep)
        res["drc_note"] = str(ex)[:120]
    res["drc_s"] = round(time.time() - t0, 2)
    res["drc_ok"] = bool(ok)
    res["peak_ws_mb"] = peak_ws_mb()
    try:
        with open(rep, encoding="utf-8", errors="replace") as f:
            txt = f.read()
        import re
        m = re.search(r"\*\* Found (\d+) DRC violations \*\*", txt)
        res["drc_violations"] = int(m.group(1)) if m else None
        m = re.search(r"\*\* Found (\d+) unconnected pads \*\*", txt)
        res["unconnected"] = int(m.group(1)) if m else None
    except OSError:
        pass
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f)
    print(json.dumps(res), flush=True)


def free_gb():
    p = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory"],
                       capture_output=True, text=True)
    try:
        return int(p.stdout.strip()) / 2 ** 20
    except ValueError:
        return None


def mode_all(argv):
    boards, k9, run = argv[0], argv[1], argv[2]
    with open(boards, encoding="utf-8") as f:
        L = json.load(f)
    os.makedirs(run, exist_ok=True)
    for e in L:
        slug = e["id"].split("_", 1)[1]
        slug = "%02d_%s" % (int(e["id"][1:3]), slug)
        out = os.path.join(run, slug + ".json")
        if os.path.exists(out):
            continue
        src = os.path.join(k9, slug, "ref.kicad_pcb")
        for _ in range(60):
            g = free_gb()
            if g is None or g >= 4.0:
                break
            time.sleep(30)
        t0 = time.time()
        p = subprocess.run([KICAD_PY, os.path.abspath(__file__), "one", src, os.path.join(run, slug), out], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=3600)
        print(slug, "rc", p.returncode, round(time.time() - t0, 1), "s", "free GB before %.1f" % (g or -1), flush=True)
        if p.returncode != 0:
            print(p.stderr[-800:], flush=True)
        # the board copy is large; keep only the json and the report
        try:
            for fn in os.listdir(os.path.join(run, slug)):
                if fn.startswith("t.kicad_pcb") or fn.endswith(".kicad_prl"):
                    os.remove(os.path.join(run, slug, fn))
        except OSError:
            pass


def main():
    mode, argv = sys.argv[1], sys.argv[2:]
    {"one": mode_one, "all": mode_all}[mode](argv)


if __name__ == "__main__":
    main()
