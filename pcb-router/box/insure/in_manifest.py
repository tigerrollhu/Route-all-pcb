"""in_manifest.py (G, 11-16): sha256 manifest of the board inputs the box used, read-only.

  python3 -I in_manifest.py <queue.json> [<queue.json> ...] > manifest.tsv

For every queue entry: its pcb path mapped as plat.map_path does (C:\\Users\\notin\\pcb-route-data\\x -> /root/pcbr/data/x),
then the three files of that stem in the board dir: <stem>.kicad_pcb, <stem>.kicad_pro, <stem>.kicad_dru.
One line per file: queue, id, path relative to /root/pcbr/data/boards, sha256 or ABSENT. Reads only.
"""
import hashlib
import json
import os
import sys

WIN = "C:\\Users\\notin\\pcb-route-data\\"
DATA = "/root/pcbr/data/"
BOARDS = "/root/pcbr/data/boards/"


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    print("queue\tid\tpath\tsha256")
    for q in sys.argv[1:]:
        qn = os.path.basename(q)
        for e in json.load(open(q, encoding="utf-8")):
            p = e["pcb"]
            if not p.startswith(WIN):
                print("%s\t%s\t%s\tNOT_MAPPED" % (qn, e["id"], p))
                continue
            bp = DATA + p[len(WIN):].replace("\\", "/")
            stem = bp[: -len(".kicad_pcb")] if bp.endswith(".kicad_pcb") else bp
            for ext in (".kicad_pcb", ".kicad_pro", ".kicad_dru"):
                f = stem + ext
                rel = f[len(BOARDS):] if f.startswith(BOARDS) else f
                print("%s\t%s\t%s\t%s" % (qn, e["id"], rel, sha(f) if os.path.isfile(f) else "ABSENT"))


if __name__ == "__main__":
    main()
