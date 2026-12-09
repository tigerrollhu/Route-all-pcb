"""fakejenv.py (Q2 driver fixtures): a stand-in for `box/jenv.py check <JENV.json> --template <dir>` (JUDGE_MERGED 3.7's
pre-flight, AUDIT_MERGED M15: every item of JENV.json measured again; box/jenv.py remeasure). No KiCad is started.

  python -I fakejenv.py <state> check <JENV.json> --template <dir>

The items it reports as differing are the list in <state>/jenv_differ.json (default: none). Like box/jenv.py it prints
one JSON line {"jenv": <path>, "differ": [dotted items]} and exits 1 when any item differs, else 0. Every call appends
to <state>/jenv_calls.jsonl its arguments and the variables it was given that box/jenv.py measures or that the runs'
shared environment sets (KICAD*, PCB_KICAD*, LC_*, LANG, PCBR_*, Q2_FIXTURE, the thread counts), so a fixture can check
that the pre-flight measured the environment the runs get, and the temp folder it was given (Part 7, P6 check N13:
box/jenv.py keeps its KiCad steps' records in a temp folder). Part 7: <state>/jenv_kstep.json {"judge": <root>} takes
router kicad_step as box/jenv.py does and logs its file (N1, N2); <state>/jenv_user_write.json makes it write into the
user's own KiCad config (N13).
"""
import json
import os
import sys
import tempfile


def main(argv):
    st = argv[1]
    rest = argv[2:]
    differ = []
    p = os.path.join(st, "jenv_differ.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            differ = json.load(f)
    keep = ("KICAD", "PCB_KICAD", "LC_", "LANG", "PCBR_", "Q2_FIXTURE", "OMP_", "OPENBLAS_", "MKL_")
    env = {k: v for k, v in sorted(os.environ.items()) if k.startswith(keep)}
    row = {"argv": rest, "env": env, "tmp": os.path.abspath(tempfile.gettempdir())}
    # Part 7 (P6 check N1 / N2): with <state>/jenv_kstep.json {"judge": <root>}, router kicad_step is taken as box/jenv.py
    # takes it (_kstep): from sys.path, else from <judge>/router/py; the file it came from is logged
    ks = os.path.join(st, "jenv_kstep.json")
    if os.path.exists(ks):
        with open(ks, encoding="utf-8") as f:
            judge = json.load(f)["judge"]
        try:
            import kicad_step
        except ImportError:
            sys.path.append(os.path.join(judge, "router", "py"))
            import kicad_step
        row["kicad_step"] = os.path.abspath(kicad_step.__file__)
    # Part 7 (P6 check N13): with <state>/jenv_user_write.json, the pre-flight writes into the user's own KiCad config
    # (as a KiCad that ignored its private config would), so a fixture can check the folders are compared after it
    if os.path.exists(os.path.join(st, "jenv_user_write.json")):
        home = os.environ.get("HOME") or os.path.expanduser("~")
        base = os.path.join(os.environ.get("APPDATA") or "", "kicad") if os.name == "nt" else \
            os.path.join(home, ".config", "kicad")
        os.makedirs(os.path.join(base, "9.0"), exist_ok=True)
        with open(os.path.join(base, "9.0", "kicad_common.json"), "a", encoding="utf-8") as f:
            f.write("{}\n")
    with open(os.path.join(st, "jenv_calls.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")
    jenv = rest[1] if len(rest) > 1 else None
    print(json.dumps({"jenv": jenv, "differ": differ}))
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
