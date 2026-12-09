"""combo_tree.py: a test tree in a judge pack's layout from working trees (owner G; tests only, never a scored run's
package: JUDGE_MERGED X10.1 / 3.7 use pack_commit.py).

  venv python -B -I tools/combo_tree.py --router <router worktree> --out DIR [--judge <judge worktree>]
                                        [--wc <checkout with baseline\\ and constraints\\>]

DIR/router/py from <router>/py; DIR/harness, DIR/tools, DIR/box from --judge (default: this file's repo);
DIR/baseline, DIR/constraints from --wc (default D:\\fuether\\pcb-route; the judge repo ignores them, pack_commit.py
takes them from the working copy too). __pycache__ and *.pyc are left out. DIR must not exist. A file
COMBO.json lists the sources and every copied file's sha256.
"""
import argparse
import hashlib
import json
import os
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def copy_tree(src, dst, files):
    for dp, dn, fn in os.walk(src):
        dn[:] = sorted(d for d in dn if d != "__pycache__")
        for n in sorted(fn):
            if n.endswith((".pyc", ".pyo")):
                continue
            s = os.path.join(dp, n)
            d = os.path.join(dst, os.path.relpath(s, src))
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copyfile(s, d)
            with open(d, "rb") as f:
                files[d] = hashlib.sha256(f.read()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="combo_tree.py")
    ap.add_argument("--router", required=True)
    ap.add_argument("--judge", default=ROOT)
    ap.add_argument("--wc", default=r"D:\fuether\pcb-route")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = os.path.abspath(a.out)
    if os.path.exists(out):
        raise SystemExit("exists " + out)
    files = {}
    copy_tree(os.path.join(a.router, "py"), os.path.join(out, "router", "py"), files)
    for t in ("harness", "tools", "box"):
        copy_tree(os.path.join(a.judge, t), os.path.join(out, t), files)
    for t in ("baseline", "constraints"):
        if os.path.isdir(os.path.join(a.wc, t)):
            copy_tree(os.path.join(a.wc, t), os.path.join(out, t), files)
    rel = {os.path.relpath(k, out).replace(os.sep, "/"): v for k, v in files.items()}
    with open(os.path.join(out, "COMBO.json"), "w", encoding="utf-8") as f:
        json.dump({"router": os.path.abspath(a.router), "judge": os.path.abspath(a.judge), "wc": os.path.abspath(a.wc),
                   "note": "test tree only, not a judge pack", "files": rel}, f, indent=1)
    print(json.dumps({"out": out, "files": len(rel)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
