"""fakelock.py (Q2 driver fixtures; test_q2switch.py sw_lock): a stand-in for the router's KiCad lock. pipeline.py
(router e5230fa :170, :1886, :1925, :2137) takes PCBR_KICAD_LOCK, else <PCBR_DATA>/runs/.kicad_lock_D, around its
KiCad steps and records the wait (mark(..., lock_wait_s=...), <wd>/lock_wait.json). This takes the file
PCBR_KICAD_LOCK names, else --shared (standing in for the default every run shares), holds it --hold seconds and while
the segment's own program (the argv after --) runs, writes <wd>/lock_wait.json {"lock_wait_s": the wait for the lock
once the file is open, rounded to 0.1 s}, and exits with the program's exit code (a schedule with no crash: the code is 0 or a small number).

  python -I fakelock.py --shared <file> --hold <seconds> --wd <wd> -- <program argv>
"""
import json
import os
import subprocess
import sys
import time


def take(f):
    if os.name == "nt":
        import msvcrt
        while True:
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(0.02)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)


def give(f):
    if os.name == "nt":
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def main(argv):
    i = argv.index("--")
    opts, prog = argv[1:i], argv[i + 1:]
    a = dict(zip(opts[::2], opts[1::2]))
    path = os.environ.get("PCBR_KICAD_LOCK") or a["--shared"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+b") as f:
        t0 = time.monotonic()       # the wait for the lock alone (making the file under load is not a wait)
        take(f)
        wait = time.monotonic() - t0
        try:
            time.sleep(float(a.get("--hold", "0")))
            sys.stdout.flush()
            rc = subprocess.call(prog)
        finally:
            give(f)
    os.makedirs(a["--wd"], exist_ok=True)
    with open(os.path.join(a["--wd"], "lock_wait.json"), "w", newline="\n") as g:
        json.dump({"lock_wait_s": round(wait, 1)}, g, sort_keys=True)
        g.write("\n")
    return rc if 0 <= rc < 256 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
