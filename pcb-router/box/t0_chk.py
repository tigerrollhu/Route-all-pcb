"""REVIEW_BACKSTOP T0 (owner: G): rows of the given box sets whose S3 ran the checker path, i.e. chk_seg_calls or
chk_via_calls > 0, read from the row's detail_stats and from every detail*.routes STAT line of the board dir.

  python3 t0_chk.py <runs/box> <set> [<set> ...]
"""
import json
import os
import sys

KEYS = ("chk_seg_calls", "chk_via_calls")


def main(argv):
    runs, sets = argv[1], argv[2:]
    total, hits, seen = 0, [], {k: 0 for k in KEYS}
    for s in sets:
        d = os.path.join(runs, s)
        with open(os.path.join(d, "rows.jsonl"), encoding="utf-8") as f:
            rows = [json.loads(ln) for ln in f if ln.strip()]
        for r in rows:
            total += 1
            vals = {}
            ds = r.get("detail_stats") or {}
            for k in KEYS:
                if k in ds:
                    vals["row:" + k] = ds[k]
            wd = os.path.join(d, "boards", r["id"])
            for n in sorted(os.listdir(wd)) if os.path.isdir(wd) else []:
                if n.startswith("detail") and n.endswith(".routes"):
                    with open(os.path.join(wd, n), encoding="utf-8", errors="replace") as f:
                        for ln in f:
                            t = ln.split()
                            if len(t) >= 3 and t[0] == "STAT" and t[1] in KEYS:
                                vals["%s:%s" % (n, t[1])] = t[2]
            for k in KEYS:
                seen[k] += any(x.endswith(k) for x in vals)
            pos = {k: v for k, v in vals.items() if str(v) not in ("0", "0.0", "-", "")}
            if pos:
                hits.append({"set": s, "id": r["id"], "values": pos})
    print(json.dumps({"rows": total, "rows_reporting": seen, "rows_with_checker_calls": len(hits), "hits": hits}, indent=1))
    return 0 if not hits else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
