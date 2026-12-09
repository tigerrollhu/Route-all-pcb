"""Read-out of `pcbr tune access` (M6, T-M6-1 diagnostic, E's request 11-15; router tune.rs access_diag).

  venv python m6_access_sum.py <access report> [--json out.json]

Per pin: candidate nodes, access nodes, access nodes with a first move S3's seg_eval would take ("P" or "N"), and the
moves where the default profile is statically legal but blocked by fixed copper while the neck alone is free
("Pfix|n": S3 does not try the neck there, it only falls back to it on a static conflict).
"""
import argparse
import json
import re


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("report")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    pins, cur = {}, None
    for ln in open(a.report, encoding="ascii", errors="replace"):
        t = ln.split()
        if not t:
            continue
        if t[0] == "PIN":
            key = (int(t[2]), int(t[5]), t[6])
            pins[key] = {"net": t[3], "on_lattice": t[11] == "true", "acc": 0, "acc_s3_move": 0, "acc_neck_only_move": 0,
                         "moves_pfix_neck_free": 0, "moves": 0, "dogleg_static_only_neck": 0}
        elif t[0] == "ACC":
            key = (int(t[2]), int(t[4]), t[5])
            p = pins[key]
            p["acc"] += 1
            mv = re.findall(r"k\d=([^|\s]+)\|(\S+)", ln)
            s3 = [x for x, _ in mv if x in ("P", "N")]
            nk = [y for _, y in mv if y == "n"]
            p["moves"] += len(mv)
            p["moves_pfix_neck_free"] += sum(1 for x, y in mv if x.startswith("Pfix") and y == "n")
            if s3:
                p["acc_s3_move"] += 1
            elif nk:
                p["acc_neck_only_move"] += 1
            acc = re.search(r"\[(.*?)\]", ln).group(1)
            if "P" in acc and not re.search(r"P[sd]:ok", acc) and re.search(r"N[sd]:ok", acc):
                p["dogleg_static_only_neck"] += 1
        elif t[0] == "PINSUM":
            key = (int(t[2]), int(t[4]), t[5])
            pins[key]["snap"] = " ".join(t[t.index("snap") + 1:])
    out = []
    for (net, pid, lay), p in sorted(pins.items()):
        rec = dict(p, nid=net, pid=pid, layer=lay)
        out.append(rec)
        print("%s pid %d %s on_lattice=%s access=%d with_s3_move=%d neck_only_move=%d moves_default_blocked_by_fixed_neck_free=%d/%d snap=%s" % (
            p["net"], pid, lay, p["on_lattice"], p["acc"], p["acc_s3_move"], p["acc_neck_only_move"], p["moves_pfix_neck_free"], p["moves"], p.get("snap")))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1)
    return 0


if __name__ == "__main__":
    main()
