"""Paths to the KiCad 9.0.8 install and a clean environment for its tools.

Windows (unchanged): the portable install under <data root>\\KiCad9 with its own python.exe.
Linux box (box\\install.sh): KiCad 9.0.8, kicad-cli in /usr/local/bin (built from the 9.0.8 tag) or
/usr/bin (PPA .deb), the pcbnew module in the system python3. Overrides: PCB_KICAD_ROOT, PCB_KICAD_CLI, PCB_KICAD_PY (Linux),
PCB_JAVA, PCB_FREEROUTING_JAR; the data root is router\\py\\plat.py's (env PCBR_DATA).
"""
import os
import sys

_RPY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "router", "py")
if _RPY not in sys.path:
    sys.path.append(_RPY)
try:
    import plat  # noqa: E402  (router\py\plat.py)
    _IS_WIN, _data = plat.IS_WIN, plat.data
except ImportError:  # a router snapshot older than plat.py
    _IS_WIN = os.name == "nt"

    def _data(*parts):
        root = os.environ.get("PCBR_DATA") or (r"C:\Users\notin\pcb-route-data" if _IS_WIN
                                               else os.path.expanduser("~/pcb-route-data"))
        return os.path.join(root, *parts)

if _IS_WIN:
    KICAD_ROOT = os.environ.get("PCB_KICAD_ROOT", _data("KiCad9"))
    KICAD_BIN = os.path.join(KICAD_ROOT, "bin")
    KICAD_CLI = os.path.join(KICAD_BIN, "kicad-cli.exe")
    KICAD_PY = os.path.join(KICAD_BIN, "python.exe")
    JAVA = os.environ.get("PCB_JAVA", r"C:\Program Files\Eclipse Adoptium\jdk-25.0.4.101-hotspot\bin\java.exe")
else:
    # /usr/local: KiCad built from the 9.0.8 tag (install.sh route 3); /usr: the PPA .deb (routes 1, 2)
    _CLI0 = next((p for p in ("/usr/local/bin/kicad-cli", "/usr/bin/kicad-cli") if os.path.exists(p)), "/usr/bin/kicad-cli")
    KICAD_ROOT = os.environ.get("PCB_KICAD_ROOT", os.path.dirname(os.path.dirname(_CLI0)))
    KICAD_BIN = os.path.join(KICAD_ROOT, "bin")
    KICAD_CLI = os.environ.get("PCB_KICAD_CLI", os.path.join(KICAD_BIN, "kicad-cli"))
    KICAD_PY = os.environ.get("PCB_KICAD_PY", "/usr/bin/python3")
    JAVA = os.environ.get("PCB_JAVA", "java")
FREEROUTING_JAR = os.environ.get("PCB_FREEROUTING_JAR", _data("dl", "freerouting", "freerouting-2.5.0.jar"))


def kicad_env():
    env = dict(os.environ)
    # keep the venv's Python from leaking into KiCad's interpreter
    for k in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(k, None)
    env["PATH"] = KICAD_BIN + os.pathsep + env.get("PATH", "")
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["OMP_NUM_THREADS"] = "1"
    if not _IS_WIN and os.environ.get("PCB_KICAD_LANG"):
        # the PC's KiCad speaks its Windows UI language (zh-CN); DRC descriptions are parsed for net names
        env["LC_ALL"] = env["LANG"] = os.environ["PCB_KICAD_LANG"]
    return env
