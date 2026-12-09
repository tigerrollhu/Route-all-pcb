"""kicad_step.py (Q2 driver fixtures): a stand-in for the router's py/kicad_step.py in the fake code tree (Part 7, P6
check N1 / N2). box/jenv.py takes kicad_step from sys.path, else from <judge>/router/py; the stand-in pre-flight
(fakejenv.py) does the same when the case asks. Nothing else is in it. When env FAKEQ2_PLAT_LOG names a file, every
import appends one JSON line {"module": "kicad_step", "file": this file, "argv0": sys.argv[0]}."""
import json
import os
import sys

if os.environ.get("FAKEQ2_PLAT_LOG"):
    with open(os.environ["FAKEQ2_PLAT_LOG"], "a", encoding="utf-8") as _f:
        _f.write(json.dumps({"module": "kicad_step", "file": os.path.abspath(__file__),
                             "argv0": sys.argv[0] if sys.argv else None}) + "\n")
