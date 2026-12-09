"""Driver of MERGED.md P6's open half over stored boards (agent H). Owner: H.

  python p6_driver.py <stored_root> <out_root> --pcbr EXE [--threads 4] [--ids id,id,...]

stored_root/<id>/ holds opt.routes (the copper S6 signed off) and board.pcbr, plus board_lf.pcbr (S0 re-run
leak-free) when available. board_lf.pcbr is used when its NET and PAD ids equal the stored board's, so the stored
routes still mean the same nets; else the stored board.pcbr is used (flagged). Either way p6_open.free_board sets
vcap -1 on every net and drops RULE human_*.
Writes out_root/<id>/ (p6_open's files), out_root/rows.jsonl (one row per board, resumable) and out_root/SUMMARY.md.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import p6_open  # noqa: E402

IDS21 = "0121 0217 0219 0228 0270 0325 0440 0496 0513 0558 0559 0583 0587 0588 0601 0623 0639 0645 0662 0667 0669".split()


def ids_map(path):
    nets, pads = {}, {}
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            if t[0] == "NET" and len(t) >= 3:
                nets[t[1]] = t[2]
            elif t[0] == "PAD" and len(t) >= 5:
                pads[t[1]] = (t[2], t[3], t[4])
    return nets, pads


def summary(rows):
    done = [r for r in rows if "complete" in r]
    n = sum(1 for r in done if r["complete"])
    out = ["# P6 open half: %d of %d boards complete" % (n, len(done)), "",
           "| board | board file | open nets in (S5 count) | moves kept | open after the move | after S5 | violations after S5 | vias after S5 | complete | s |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if "complete" not in r:
            out.append("| %s | error: %s |" % (r["id"], r.get("error")))
            continue
        out.append("| %s | %s | %d (%s) | %s | %d | %s | %s | %s | %s | %s |" % (
            r["id"], r["board_used"], len(r["open_in"]), r.get("open_in_s5"), " ".join(map(str, r["kept"])) or "-", r["open_moved"],
            r["open_final"], r["viol_final"], r["vias_final"], "yes" if r["complete"] else "no", r["seconds"]))
    return "\n".join(out) + "\n"


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("stored_root")
    ap.add_argument("out_root")
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--ids", default="")
    a = ap.parse_args(argv)
    want = [x for x in a.ids.split(",") if x] or IDS21
    dirs = sorted(os.listdir(a.stored_root))
    os.makedirs(a.out_root, exist_ok=True)
    rows_path = os.path.join(a.out_root, "rows.jsonl")
    rows = []
    if os.path.exists(rows_path):
        with open(rows_path, encoding="utf-8") as f:
            rows = [json.loads(x) for x in f if x.strip()]
    done = {r["id"] for r in rows}
    for w in want:
        bid = next((d for d in dirs if d.startswith(w)), None)
        if bid is None or bid in done:
            continue
        src = os.path.join(a.stored_root, bid)
        board = os.path.join(src, "board.pcbr")
        used = "board.pcbr (stored, freed)"
        lf = os.path.join(src, "board_lf.pcbr")
        if os.path.exists(lf):
            if ids_map(lf) == ids_map(board):
                board, used = lf, "board_lf.pcbr"
            else:
                used = "board.pcbr (stored, freed; board_lf ids differ)"
        try:
            r = p6_open.move_board(os.path.join(a.out_root, bid), board, os.path.join(src, "opt.routes"), os.path.abspath(a.pcbr), a.threads)
            r = dict(r, id=bid, board_used=used)
        except Exception as e:  # noqa: BLE001
            r = {"id": bid, "error": repr(e)[:300]}
        rows.append(r)
        with open(rows_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(r) + "\n")
        print(json.dumps({k: r.get(k) for k in ("id", "board_used", "open_in", "kept", "open_moved", "open_final", "viol_final", "complete", "seconds", "error")}), flush=True)
    with open(os.path.join(a.out_root, "SUMMARY.md"), "w", encoding="utf-8") as f:
        f.write(summary(rows))
    print(json.dumps({"P6_DONE": True, "complete": sum(1 for r in rows if r.get("complete")), "boards": len(rows)}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
