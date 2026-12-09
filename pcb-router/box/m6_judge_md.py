"""m6_judge_md.py <out.md> <title> <id>=<judge dir> ... [--earlier <id>=<judge dir> ...]: M6_JUDGE.md in the m6_ja1 format
from judge_hard's judge.json files (G): c1..c5, all5, c2 excess by type, c4 count by type, vias / human, WL trim ratio,
and the c4 table by rule (types, nets). --earlier adds the earlier judgement's c1..c5 and c4 count per board."""
import json
import os
import sys


def load(d):
    with open(os.path.join(d, "judge.json"), encoding="utf-8") as f:
        return json.load(f)


def cs(j):
    return " ".join("%s=%s" % (k, ("T" if j[k] is True else "F" if j[k] is False else j[k])) for k in ("c1", "c2", "c3", "c4", "c5"))


def main(argv):
    out, title = argv[0], argv[1]
    cur, earlier, mode = [], {}, "cur"
    for x in argv[2:]:
        if x == "--earlier":
            mode = "earlier"
            continue
        i, d = x.split("=", 1)
        (cur.append((i, d)) if mode == "cur" else earlier.__setitem__(i, d))
    md = ["# %s" % title, "", "| board | c1..c5 | all5 | c2 excess (by type) | c4 count (by type) | vias / human | WL trim ratio |"
          + (" earlier c1..c5, c4 count |" if earlier else ""), "|---|---|---|---|---|---|---|" + ("---|" if earlier else "")]
    rules, n5 = [], 0
    for i, d in cur:
        j = load(d)
        c2 = j.get("c2_detail") or {}
        c3 = j.get("c3_detail") or {}
        c4 = j.get("c4_detail") or {}
        n5 += bool(j.get("all5"))
        row = "| %s | %s | %s | %s %s | %s %s | %s / %s | %s |" % (
            i, cs(j), j.get("all5"), c2.get("excess"), json.dumps(c2.get("excess_by_type") or {}), c4.get("count"),
            json.dumps(c4.get("by_type") or {}), c3.get("vias"), c3.get("human_vias"), c3.get("wl_ratio_trim"))
        if earlier:
            e = load(earlier[i]) if i in earlier else None
            row += " %s |" % ("%s, c4 %s" % (cs(e), (e.get("c4_detail") or {}).get("count")) if e else "-")
        md.append(row)
        for r, v in sorted((c4.get("rules") or {}).items()):
            rules.append((i, r, v.get("types"), v.get("nets")))
    md += ["", "All five: %d of %d" % (n5, len(cur)), "", "## c4 by rule", "", "| board | rule | types | nets |", "|---|---|---|---|"]
    md += ["| %s | %s | %s | %s |" % (i, r, json.dumps(t or {}), ", ".join(n or [])) for i, r, t, n in rules] or ["| - | none | | |"]
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main(sys.argv[1:])
