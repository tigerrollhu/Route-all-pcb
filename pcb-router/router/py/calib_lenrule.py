"""M0b: KiCad 9 length-rule (fromTo) totals vs ours. Owner: B.

  venv:  calib_lenrule.py compare <length.txt from pcbr length> <kicad drc.json> [<out.json>]
KiCad's length_out_of_range reports carry the rule name, the bound and the actual length (0.1 µm); the net is the
bracketed name of the reported items. Ours = RULELEN lines (rule_lengths in length.rs).
"""
import json
import re
import sys

import calib_hard as ch


def ours(path):
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith("RULELEN "):
                t = line.split()
                out[(ch.dec(t[2]), ch.dec(t[4]))] = {"k": int(t[1]), "total_mm": float(t[5]) / 1e6, "items": int(t[6]),
                                                     "viol": t[9] == "1"}
    return out


def kicad(path, types=("length_out_of_range",)):
    rep = json.load(open(path, encoding="utf-8"))
    out = {}
    for v in rep.get("violations", []):
        if v["type"] not in types:
            continue
        d = v.get("description", "")
        m = re.search(r"'([^']+)'", d)
        a = re.findall(r"([-0-9.]+) mm", d)
        nets = {re.search(r"\[([^\]]*)\]", it.get("description", "")).group(1) for it in v.get("items", [])
                if re.search(r"\[([^\]]*)\]", it.get("description", ""))}
        for n in nets:
            out[(m.group(1) if m else "?", n)] = {"actual_mm": float(a[-1]) if a else None, "severity": v.get("severity"), "desc": d}
    return out


def mode_compare(argv):
    o = ours(argv[0])
    k = kicad(argv[1])
    ov = {x for x, v in o.items() if v["viol"]}
    kv = {x for x, v in k.items() if v["severity"] == "error"}
    diffs = []
    for x in sorted(kv & set(o)):
        if k[x]["actual_mm"] is not None:
            diffs.append((abs(o[x]["total_mm"] - k[x]["actual_mm"]), x))
    diffs.sort(reverse=True)
    res = {"ours_rule_lengths": len(o), "ours_violations": len(ov), "kicad_violations": len(kv), "both": len(ov & kv),
           "ours_only": sorted(map(list, ov - kv)), "kicad_only": sorted(map(list, kv - ov)),
           "kicad_without_ours": sorted(map(list, set(k) - set(o))),
           "max_abs_diff_um": round(diffs[0][0] * 1000, 3) if diffs else None,
           "worst": [[round(d * 1000, 3), list(x), o[x]["total_mm"], k[x]["actual_mm"]] for d, x in diffs[:10]]}
    print(json.dumps({kk: (vv if not isinstance(vv, list) or len(vv) < 12 else vv[:12] + ["..."]) for kk, vv in res.items()}, indent=1))
    if len(argv) > 2:
        with open(argv[2], "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)


if __name__ == "__main__":
    {"compare": mode_compare}[sys.argv[1]](sys.argv[2:])
