"""For incomplete baseline boards: Freerouting's own unrouted count vs KiCad's unconnected count,
and the unconnected items KiCad lists (net, item kinds), to separate router failures from
translation/harness artefacts.

  python incomplete_why.py <rows.jsonl> [max_boards]
"""
import json
import os
import sys
from collections import Counter


def main():
    rows = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
    mx = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    agree = Counter()
    for r in rows:
        if r.get("error") or r.get("unconnected", 0) == 0:
            continue
        wd = os.path.dirname(r["board"])
        rep = None
        for name in ("drc.json", "routed_drc.json"):
            p = os.path.join(wd, name)
            if os.path.exists(p):
                rep = p
                break
        if rep is None:
            cands = [f for f in os.listdir(wd) if f.endswith(".json") and "drc" in f.lower()]
            rep = os.path.join(wd, cands[0]) if cands else None
        kinds = Counter()
        nets = Counter()
        if rep:
            d = json.load(open(rep, encoding="utf-8"))
            for u in d.get("unconnected_items", []):
                its = u.get("items", [])
                kinds[" + ".join(sorted(i.get("description", "?").split(" ")[0] for i in its))] += 1
                for i in its:
                    desc = i.get("description", "")
                    if "[" in desc:
                        nets[desc.split("[", 1)[1].split("]", 1)[0]] += 1
        fu = r.get("fr_unrouted")
        tag = "FR also unrouted" if fu else ("FR says 0" if fu == 0 else "FR count n/a")
        agree[tag] += 1
        if mx > 0:
            mx -= 1
            print("%s L%s pads %s: kicad unconnected %s, FR unrouted %s, FR violations %s, stage %s | %s | nets %s"
                  % (os.path.basename(wd), r.get("layers"), r.get("pads"), r["unconnected"], fu,
                     r.get("fr_violations"), r.get("fr_stage"), dict(kinds), dict(nets.most_common(4))))
    print(dict(agree))


if __name__ == "__main__":
    main()
