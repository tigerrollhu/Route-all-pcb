"""Which box sets have rows whose own c2_drc_clean / all4 fields disagree with the judge's bench.evaluate_row because
of criterion 2's fab-floor types (owner: G; coordinator 11-15). Read-only.

  python3 fab_field_scan.py <runs/box>

Per set (any dir with rows.jsonl): rows, rows carrying fab_floor_by_type, rows with a nonzero fab type while the row
says c2_drc_clean (the disagreement), and of those the rows whose own all4 is true (where a table that read the row
field counted a pass the judge does not give); set.json created / code tag.
"""
import json
import os
import sys


def main(argv):
    runs = argv[1]
    out = []
    for s in sorted(os.listdir(runs)):
        p = os.path.join(runs, s, "rows.jsonl")
        if not os.path.isfile(p):
            continue
        n = fab = dis = dis4 = 0
        ids = []
        with open(p, encoding="utf-8") as f:
            for ln in f:
                if not ln.strip():
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                n += 1
                fb = r.get("fab_floor_by_type")
                if fb is not None or r.get("fab_floor_error"):
                    fab += 1
                    if r.get("c2_drc_clean") and (any(v for v in (fb or {}).values()) or r.get("fab_floor_error")):
                        dis += 1
                        if r.get("all4"):
                            dis4 += 1
                            ids.append(r.get("id", "?")[:4])
        try:
            with open(os.path.join(runs, s, "set.json"), encoding="utf-8") as f:
                c = json.load(f)
            meta = (c.get("created"), c.get("tag"))
        except (OSError, ValueError):
            meta = (None, None)
        if fab:
            out.append((s, n, fab, dis, dis4, meta, ids))
    for s, n, fab, dis, dis4, meta, ids in out:
        print("%-40s rows %4d fab-field %4d c2-field-clean-but-fab %3d of-which-all4 %3d created %s tag %s %s" % (
            s, n, fab, dis, dis4, meta[0], meta[1], ",".join(ids)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
