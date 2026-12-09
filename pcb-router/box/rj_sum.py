"""rj_sum.py <dir with RJCMP_<set>.json> <out.md> [<out.json>]: the judge noise floor in one table (G; coordinator 11-15):
per arm (set), verdict flips between the two fresh rejudges (R1-R2) and between L0's own judgement and each (L0-R1,
L0-R2), by criterion, with the boards; DRC counts, DRC reports as sets, FILL exactly, the rest of out.kicad_pcb as sets."""
import glob
import json
import os
import sys

ORDER = ["pw679_fd79fd0_L0old", "pw679_fd79fd0_L0new", "pw679_fd79fd0_L0newn", "pwm36_fd79fd0_L0old", "pwm36_fd79fd0_L0new",
         "pwm36_fd79fd0_L0newn"]
ARM = {"L0old": "OLD", "L0new": "NEW", "L0newn": "NEW-N"}


def main(d, out_md, out_json=None):
    S = {}
    for p in glob.glob(os.path.join(d, "RJCMP_*.json")):
        with open(p, encoding="utf-8") as f:
            x = json.load(f)["summary"]
        S[x["label"]] = x
    sets = [s for s in ORDER if s in S] + sorted(s for s in S if s not in ORDER)
    md = ["# Judge noise floor (two fresh rejudges of L0's stored copper)", "",
          "Verdicts by bench.evaluate_row, as tools/l0_table.py ((a) = all four and no backstop / crash row). R1 / R2 = the "
          "two rejudges (box/rejudge_l0.py, a fresh process per board, code fd79fd0-202611142309); L0 = the set's own rows.", "",
          "| set (arm) | boards | pair | compared | missing | verdict flips | (a) | (b) | c1 | c2 | c3 | c5 | boards flipped | "
          "DRC by type differs | DRC report not identical as a set | fab DRC report not identical | unconnected differs | "
          "FILL not identical | rest of out.kicad_pcb not identical as a set |", "|" + "---|" * 19]
    tot = {}
    for s in sets:
        x = S[s]
        arm = ("PW-679 " if s.startswith("pw679") else "PW-M ") + ARM.get(s.rsplit("_", 1)[-1], s)
        for pr in ("R1-R2", "L0-R1", "L0-R2"):
            p = x["pairs"][pr]
            fl = p["verdict_flips"]
            by = {k: sum(1 for v in fl.values() if k in v["flips"]) for k in ("a", "b", "c1", "c2", "c3", "c5")}
            nfill = sum(v for k, v in p["fill_counts"].items() if k != "identical")
            nrest = sum(v for k, v in p["rest_counts"].items() if not str(k).startswith("identical"))
            ndrc = sum(v for k, v in p.get("drc_set_counts", {"n/a": 0}).items() if k != "identical (as a set)")
            nfab = sum(v for k, v in p.get("fab_drc_set_counts", {"n/a": 0}).items() if k != "identical (as a set)")
            row = [arm, x["boards"], pr, p["compared"], len(p["missing"]), len(fl)] + [by[k] for k in ("a", "b", "c1", "c2", "c3", "c5")] + [
                " ".join("%s(%s)" % (i[:4], ",".join(v["flips"])) for i, v in sorted(fl.items())) or "-",
                len(p["differs_drc_by_type"]), ndrc, nfab, len(p["differs_unconnected"]), nfill, nrest]
            md.append("| " + " | ".join(str(c) for c in row) + " |")
            t = tot.setdefault(pr, {"compared": 0, "flips": 0, "a": 0})
            t["compared"] += p["compared"]
            t["flips"] += len(fl)
            t["a"] += by["a"]
    md += ["", "Totals over the six sets: %s" % json.dumps(tot), ""]
    for s in sets:
        x = S[s]
        for pr in ("R1-R2", "L0-R1", "L0-R2"):
            p = x["pairs"][pr]
            det = {k: p.get(k) for k in ("fill_counts", "rest_counts", "drc_set_counts", "fab_drc_set_counts")}
            det["missing"] = p["missing"][:20]
            det["rejudge_rc_not_0"] = x["rejudge_rc_not_0"]
            md.append("- %s %s: %s" % (s, pr, json.dumps(det)))
            for k in ("verdict_flips",):
                for i, v in sorted(p[k].items()):
                    md.append("  - flip %s: %s" % (i, json.dumps(v)[:600]))
            for k in ("differs_drc_by_type", "differs_unconnected", "differs_fab_floor_by_type", "differs_ref_drc_by_type",
                      "fill_differs", "drc_set_differs", "fab_drc_set_differs", "rest_differs"):
                if p.get(k):
                    md.append("  - %s (%d): %s" % (k, len(p[k]), "; ".join("%s %s" % (i[:4], json.dumps(v)[:180]) for i, v in sorted(p[k].items())[:12])))
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    if out_json:
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump({"sets": S, "totals": tot}, f, indent=1)
    print("\n".join(md[:30]))


if __name__ == "__main__":
    main(*sys.argv[1:4])
