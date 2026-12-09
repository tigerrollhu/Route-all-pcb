"""Re-score B's M5 pair sets with the coordinator's pair-clean rule of 11-14 (owner: G). Any python >= 3.8.

  python pair_clean.py <set dir> [<set dir> ...] [--md OUT]

A pair is clean only if it was clean before (m5_pairs.json kicad_clean: KiCad DRC shows none of the pair's rule
hits) AND KiCad shows no unconnected item (judge\\drc\\drc.json "unconnected_items") with an item on either of its
two nets. Net names are read from the "[...]" at the end of each item description and matched to pname / nname
exactly or after a leading '/' (KiCad's root-sheet prefix). Per <set>/<variant>/<Hxx>/; prints per board and variant:
pairs, clean before, clean now, and the pairs that drop (name: unconnected items on P / N).
"""
import json
import os
import re
import sys

NET = re.compile(r"\[([^\[\]]*)\]\s*$")


def unc_nets(drc):
    out = {}
    for u in drc.get("unconnected_items", []):
        for it in u.get("items", []):
            m = NET.search(it.get("description", ""))
            if m:
                out[m.group(1)] = out.get(m.group(1), 0) + 1
    return out


def count(nets, name):
    return sum(v for k, v in nets.items() if k == name or k.lstrip("/") == name.lstrip("/") or k.endswith("/" + name.lstrip("/")))


def score_board(d):
    with open(os.path.join(d, "m5_pairs.json"), encoding="utf-8") as f:
        j = json.load(f)
    p = os.path.join(d, "judge", "drc", "drc.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        nets = unc_nets(json.load(f))
    before = now = 0
    drops = []
    for x in j["pairs"]:
        if not x.get("kicad_clean"):
            continue
        before += 1
        up, un = count(nets, x["pname"]), count(nets, x["nname"])
        if up or un:
            drops.append("%s/%s: %d / %d" % (x["pname"], x["nname"], up, un))
        else:
            now += 1
    return {"pairs": len(j["pairs"]), "routed": sum(1 for x in j["pairs"] if x.get("routed")), "clean_before": before,
            "clean_now": now, "drops": drops}


def main(argv):
    md = None
    if "--md" in argv:
        k = argv.index("--md")
        md = argv[k + 1]
        argv = argv[:k] + argv[k + 2:]
    lines = []
    for s in argv:
        for v in sorted(os.listdir(s)):
            vd = os.path.join(s, v)
            if not os.path.isdir(vd) or v in ("kcfg",):
                continue
            boards = sorted(b for b in os.listdir(vd) if os.path.exists(os.path.join(vd, b, "m5_pairs.json")))
            if not boards:
                continue
            lines += ["## %s / %s" % (os.path.basename(s.rstrip("\\/")), v), "",
                      "| board | pairs | routed | clean before | clean (no unconnected item on either net) | pairs that drop (unconnected items on P / N) |",
                      "|---|---|---|---|---|---|"]
            tb = tn = tp = tr = 0
            for b in boards:
                r = score_board(os.path.join(vd, b))
                if r is None:
                    lines.append("| %s | - | - | - | no judge drc.json | |" % b)
                    continue
                tb, tn, tp, tr = tb + r["clean_before"], tn + r["clean_now"], tp + r["pairs"], tr + r["routed"]
                lines.append("| %s | %d | %d | %d | %d | %s |" % (b, r["pairs"], r["routed"], r["clean_before"], r["clean_now"],
                                                               "; ".join(r["drops"]) or "-"))
            lines += ["| total | %d | %d | %d | %d | |" % (tp, tr, tb, tn), ""]
    txt = "\n".join(lines) + "\n"
    if md:
        with open(md, "w", encoding="utf-8") as f:
            f.write(txt)
    print(txt)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
