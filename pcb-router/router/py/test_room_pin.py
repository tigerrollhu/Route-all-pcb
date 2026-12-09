"""Tests of PCBR_S3_ROOM_PIN (py\\pipeline.py _room_pin). Light: Python only, no exe, no box.

  python -I test_room_pin.py

  pin      the board id's entry, else the wd's name; a board missing from the file -> None (the wall rule);
           0 stays 0 (no rerun); the file is read once;
  off      without PCBR_S3_ROOM_PIN -> None for every board.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


CHILD = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
import pipeline as P
out = {"id": P._room_pin("/x/boards/H03_a", "H03_a"), "wd": P._room_pin("/x/boards/H04_b"),
       "zero": P._room_pin("/x/boards/H40_c", "H40_c"), "miss": P._room_pin("/x/boards/H99_z", "H99_z"),
       "sig": P.S3_ROOM_PIN, "wc": P.S3_ROOM_WALLCAP, "wc900": P._room_wallcap(900.0), "wc100": P._room_wallcap(100.0)}
print(json.dumps(out))
"""


def run(env_extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PCBR_")}
    env.update(env_extra)
    p = subprocess.run([sys.executable, "-I", "-c", CHILD, HERE], capture_output=True, text=True, env=env)
    if p.returncode != 0:
        print(p.stderr[-800:])
        return None
    return json.loads(p.stdout.strip().splitlines()[-1])


def main():
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "t1.json"), "w") as f:
        json.dump({"H03_a": 4.7, "H04_b": 3.4, "H40_c": 0}, f)
    r = run({"PCBR_S3_ROOM": "1", "PCBR_S3_ROOM_PIN": "t1", "PCBR_PIN_DIR": d})
    check(r is not None, "pinned: pipeline imports")
    if r:
        check(r["id"] == 4.7, "pin: by board id (%s)" % r["id"])
        check(r["wd"] == 3.4, "pin: by the wd's name (%s)" % r["wd"])
        check(r["zero"] == 0.0, "pin: 0 stays 0 (%s)" % r["zero"])
        check(r["miss"] is None, "pin: missing board -> None (%s)" % r["miss"])
        check(r["sig"] == "t1", "pin: the name for sig3")
    r = run({"PCBR_S3_ROOM": "1", "PCBR_PIN_DIR": d})
    check(r is not None and r["id"] is None and r["wd"] is None and r["sig"] == "", "off: None everywhere")
    r = run({"PCBR_S3_ROOM_PIN": "t1", "PCBR_PIN_DIR": d})
    check(r is not None and r["id"] is None and r["sig"] == "", "ROOM off: the pin is ignored")
    check(r is not None and r["wc"] is False, "wallcap: off without its key")
    r = run({"PCBR_S3_ROOM": "1", "PCBR_S3_ROOM_WALLCAP": "1"})
    check(r is not None and r["wc"] is True, "wallcap: on with ROOM + its key")
    check(r is not None and r["wc900"] == 780.0 and r["wc100"] == 30.0, "wallcap: room - 120 s, at least 30 (%s)" % r)
    r = run({"PCBR_S3_ROOM_WALLCAP": "1"})
    check(r is not None and r["wc"] is False, "wallcap: ROOM off -> off")
    print("RESULT", "FAIL %d" % len(FAILS) if FAILS else "OK")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
