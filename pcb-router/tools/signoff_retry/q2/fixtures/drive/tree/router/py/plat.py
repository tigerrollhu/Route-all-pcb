"""plat.py (Q2 driver fixtures): a stand-in for the router's py/plat.py in the fake code tree (Part 7, P6 check N2).
harness/kicad_env.py imports it from the router tree (`import plat`, with <tree>/router/py appended to sys.path): it
gives what kicad_env takes from it, IS_WIN and data(*parts), with the values of kicad_env's own fallback (a router
older than plat.py), so a run behaves as before. When env FAKEQ2_PLAT_LOG names a file, every import appends one JSON
line {"module": "plat", "file": this file, "argv0": sys.argv[0]}, so a fixture can tell which router tree a process
of the driver loaded (the pinned code tree's, or a router folder beside the judge code that no plan pins)."""
import json
import os
import sys

IS_WIN = os.name == "nt"


def data(*parts):
    root = os.environ.get("PCBR_DATA") or (r"C:\Users\notin\pcb-route-data" if IS_WIN
                                           else os.path.expanduser("~/pcb-route-data"))
    return os.path.join(root, *parts)


if os.environ.get("FAKEQ2_PLAT_LOG"):
    with open(os.environ["FAKEQ2_PLAT_LOG"], "a", encoding="utf-8") as _f:
        _f.write(json.dumps({"module": "plat", "file": os.path.abspath(__file__),
                             "argv0": sys.argv[0] if sys.argv else None}) + "\n")
