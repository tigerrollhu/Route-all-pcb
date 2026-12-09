"""e1_merge.py <E1 out dir> <tag>: the per-(arm, board) outputs of py/e1_capacity.py (box/l0/e1_m6.sh runs one process per
board: <arm>__<board>.json) merged into one <arm>.json per arm in <E1 out dir>/merged/, the input layout of E's
results/M4a/scripts/e1_table.py (G). Rows concatenated in board order; header = the boards' header (must agree on
every field but "boards" and "commit"), "boards" concatenated; "commit" (null on the box: the code package is not a git
checkout) set to the tag, with "merged_from" naming the files. Nothing else is changed."""
import glob
import json
import os
import sys


def main(d, tag):
    out = os.path.join(d, "merged")
    os.makedirs(out, exist_ok=True)
    for arm in ("I", "A", "M", "D", "I0ref"):
        fs = sorted(glob.glob(os.path.join(d, arm + "__*.json")))
        if not fs:
            continue
        H, rows, boards = None, [], []
        for p in fs:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
            h = {k: v for k, v in j["header"].items() if k not in ("boards", "commit")}
            if H is None:
                H, commit = h, j["header"].get("commit")
            elif h != H:
                raise SystemExit("%s: header differs from the arm's first file" % p)
            boards += j["header"].get("boards") or []
            rows += j["rows"]
        hdr = dict(H, boards=boards, commit=commit or tag,
                   merged_from="%d files %s/%s__<board>.json (box/l0/e1_merge.py)" % (len(fs), os.path.basename(os.path.normpath(d)), arm))
        with open(os.path.join(out, arm + ".json"), "w", encoding="utf-8") as f:
            json.dump({"header": hdr, "rows": rows}, f, indent=1)
        print(arm, "files", len(fs), "boards", len(boards), "rows", len(rows))


if __name__ == "__main__":
    main(*sys.argv[1:3])
