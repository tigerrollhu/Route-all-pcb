"""judge_fields.py <out dir> <set dir> ...: the judge-side ingest_report.json of every board of each set, checked for the
S0 landing's blocks that fab_floor v4 (1115d) reads (owner G; coordinator 11-15, before the A/B rerun on L1):
fab_rule.class_dru_min_nm, fab_rule.pair_gap_nm, fab_via. The report is the one bench.fab_floor uses: <set>/judge/<id>/
ingest_report.json, else (PCBR_HUMAN_REF=1 arms, judge files in the work dir) <set>/boards/<id>/ingest_report.json.
Writes <out>/FIELDS.json / .md: per set the boards missing each field (and boards without a report). Exit 1 when any
board misses one."""
import json
import os
import sys

FIELDS = (("fab_rule", "class_dru_min_nm"), ("fab_rule", "pair_gap_nm"), (None, "fab_via"))


def report(sd, bid):
    for p in (os.path.join(sd, "judge", bid, "ingest_report.json"), os.path.join(sd, "boards", bid, "ingest_report.json")):
        if os.path.exists(p):
            return p
    return None


def main(argv):
    out, sets = argv[1], argv[2:]
    res, md, bad = {}, ["# Judge-side report fields (class_dru_min_nm, pair_gap_nm, fab_via)", ""], 0
    for sd in sets:
        ids = []
        with open(os.path.join(sd, "rows.jsonl"), encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    i = json.loads(ln)["id"]
                    if i not in ids:
                        ids.append(i)
        miss = {"no report": []}
        miss.update({k: [] for _, k in FIELDS})
        src = {"judge": 0, "boards": 0}
        for bid in ids:
            p = report(sd, bid)
            if not p:
                miss["no report"].append(bid)
                continue
            src["judge" if os.sep + "judge" + os.sep in p else "boards"] += 1
            rep = json.load(open(p, encoding="utf-8"))
            for blk, k in FIELDS:
                d = rep.get(blk) if blk else rep
                if not isinstance(d, dict) or k not in d:
                    miss[k].append(bid)
        n = sum(len(v) for v in miss.values())
        bad += n
        res[os.path.basename(sd)] = {"boards": len(ids), "report_from": src, "missing": miss}
        md.append("- %s: %d boards (reports from judge/ %d, boards/ %d); missing: %s" % (
            os.path.basename(sd), len(ids), src["judge"], src["boards"],
            "; ".join("%s %d (%s)" % (k, len(v), ", ".join(x[:4] for x in v[:20])) for k, v in miss.items() if v) or "none"))
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "FIELDS.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(out, "FIELDS.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
