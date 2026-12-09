"""abj_probe.py <abj out root> <set> <id prefix> ...: the A/B rows of given boards on both sides (owner G): verdict
fields, fab / C2 detail, the human fab fields, by each side's bench.evaluate_row. Prints one JSON per side and board."""
import importlib
import json
import os
import sys

KEYS = ("all4", "c1", "c2", "c3", "c4", "c5", "crash", "fab_floor_by_type", "fab_floor_check_error", "c2_types",
        "c2_by_type", "drc_by_type", "router_contract_violations", "router_contract_by_type", "human_fab_by_type",
        "human_impedance_neck", "human_via_below_class", "pair_gap_neck", "human_pair_gap_neck", "orig", "vias",
        "vias_ref", "wl", "wl_ref_ll", "backstop")


def bench_of(tree):
    sys.path.insert(0, os.path.join(tree, "router", "py"))
    for m in ("bench", "evaluate", "fab_floor"):
        sys.modules.pop(m, None)
    b = importlib.import_module("bench")
    sys.path.pop(0)
    return b


def main(argv):
    root, st, ids = argv[1], argv[2], argv[3:]
    for side, tree in (("head", "/root/pcbr/abj/head"), ("dev_d", "/root/pcbr/abj/dev_d")):
        b = bench_of(tree)
        p = os.path.join(root, side, st, "rows.jsonl")
        for ln in open(p, encoding="utf-8"):
            r = json.loads(ln)
            if not any(str(r.get("id", "")).startswith(i) for i in ids):
                continue
            ev = None
            try:
                ev = b.evaluate_row(r)
            except Exception as ex:  # noqa: BLE001
                ev = "evaluate_row error %r" % ex
            out = {"side": side, "set": st, "id": r.get("id"), "row": {k: r.get(k) for k in KEYS if k in r},
                   "evaluate_row": ev if not isinstance(ev, dict) else {k: v for k, v in ev.items() if not isinstance(v, (list, dict)) or k in ("fails", "why", "c2_fail_types")}}
            print(json.dumps(out, default=str)[:3000])


if __name__ == "__main__":
    main(sys.argv)
