"""Fake KiCad modules for the crash-retry unit tests (no KiCad). This folder is put on PYTHONPATH of the "KiCad
python" that the tests start (the venv python), so `signoff.py --kicad-apply` runs its own code with these stand-ins
for kquiet, pcbnew, kexport and kboard. Env FAKE_KICAD_PATHS: folders appended to sys.path (the router py and the
harness, for a signoff.py copied elsewhere). Env FAKE_KICAD_DUMP: each LoadBoard writes the run's argv and environment
to <dir>\\run<n>.json."""
import json
import os
import sys
import types

for _p in (os.environ.get("FAKE_KICAD_PATHS") or "").split(os.pathsep):
    if _p and _p not in sys.path:
        sys.path.append(_p)


def _dump():
    d = os.environ.get("FAKE_KICAD_DUMP")
    if not d:
        return
    os.makedirs(d, exist_ok=True)
    n = 1 + len([x for x in os.listdir(d) if x.startswith("run")])
    with open(os.path.join(d, "run%d.json" % n), "w", encoding="utf-8") as f:
        json.dump({"argv": sys.argv, "env": dict(os.environ)}, f)


class _Conn:
    def GetUnconnectedCount(self, *a):
        return 7


class _NetInfo:
    def NetsByName(self):
        return {"N1": None}


class _Zone:
    def GetIsRuleArea(self):
        return False


class _Board:
    def __init__(self, path):
        self.path = path

    def BuildConnectivity(self):
        pass

    def GetConnectivity(self):
        return _Conn()

    def GetNetInfo(self):
        return _NetInfo()

    def Zones(self):
        return [_Zone()]


class _Filler:
    def __init__(self, b):
        self.b = b

    def Fill(self, zones):
        return True


def _load(path):
    _dump()
    with open(path, encoding="utf-8") as f:
        f.read()
    return _Board(path)


def _save(path, b):
    with open(path, "w", encoding="utf-8") as f:
        f.write("(kicad_pcb fake)\n")


pcbnew = types.ModuleType("pcbnew")
pcbnew.LoadBoard = _load
pcbnew.SaveBoard = _save
pcbnew.ZONE_FILLER = _Filler
kexport = types.ModuleType("kexport")
kexport.apply = lambda b, routes: None
kboard = types.ModuleType("kboard")
kboard.stats = lambda b: {"wirelength_mm": 99.0, "vias": 3, "min_track_width_mm": 0.2}
sys.modules.update(kquiet=types.ModuleType("kquiet"), pcbnew=pcbnew, kexport=kexport, kboard=kboard)
