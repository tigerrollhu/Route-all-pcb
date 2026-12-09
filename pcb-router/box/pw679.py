"""PW-679: our rebuild of PCBWorld's D3 boards against the paper's split lists (owner: G). Any python >= 3.8.

  python pw679.py compare --work DIR --d3 d3.json --mm master_metadata.json --out report.json [--md report.md]
  python pw679.py queue   --report report.json --out q5_pcbworld_679.json [--root-pc DIR]
  python pw679.py tiers   --rows rows.jsonl --queue q5_pcbworld_679.json [--census CENSUS.md] [--md out.md]

compare: DIR is prep_pw.py's work dir (v9/_results.json, newdrc/_results.json, make_guide_log.json,
  exacad_sorted/pcb_characteristics_exacad_sorted.csv; board folders optional). The paper's 679 = the
  677 boards of d3.json easy/medium/hard train plus EXCLUDED (build.py drops them from every list).
  Tier by the paper's index: 0001-0100 D3-A, 0101-0387 D3-B, 0388-0679 D3-C. Per paper board:
  reproduced (passes drc_fix_v9 here and has the guide), same index or not, else the step that lost it.
  Extra = passes here, not in the 679.
queue: the reproduced boards in q1/q3 format (id = the paper's NNNN_name, pcb = <root-pc>\\newdrc\\<name>\\
  processed_v9_guide_v3.kicad_pcb, tier easy/medium/hard, split train/excluded, layers from PCBench
  master_metadata), ordered by id.
tiers: four-criteria counts of a run by D3 tier, plus the census cause of each failing board when
  CENSUS.md is given (rows.jsonl of run_set.py / pipeline batch).
"""
import argparse
import collections
import csv
import json
import os
import re
import sys

PREFIX_RE = re.compile(r"^(\d{4})_(.+)$")
EXCLUDED = ("0096_karabas-nano_wifi_revA", "0170_hackaday_esp-14_power_meter__autosave-esp-14")
GUIDE = "processed_v9_guide_v3.kicad_pcb"
TIER_OF = {"easy": "D3-A", "medium": "D3-B", "hard": "D3-C"}


def tier_of_index(i):
    return "D3-A" if i <= 100 else ("D3-B" if i <= 387 else "D3-C")


def _load(p, default=None):
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def paper_boards(d3):
    out = {}
    for t in ("easy", "medium", "hard"):
        for pid in d3[t]["train"]:
            out[pid] = {"tier_name": t, "split": "train"}
    for pid in EXCLUDED:
        i = int(pid[:4])
        out[pid] = {"tier_name": "easy" if i <= 100 else "medium", "split": "excluded"}
    for pid, r in out.items():
        r["name"] = PREFIX_RE.match(pid).group(2)
        r["index"] = int(pid[:4])
        r["tier"] = tier_of_index(r["index"])
    return out


def _mm_layers(mm, name):
    rec = mm.get(name) if isinstance(mm, dict) else None
    return int(rec["layers"]) if isinstance(rec, dict) and rec.get("layers") is not None else None


def cmd_compare(a):
    d3 = _load(a.d3)
    mm = _load(a.mm, {}) if a.mm else {}
    paper = paper_boards(d3)
    conv = {r["name"]: r for r in _load(os.path.join(a.work, "v9", "_results.json"), [])}
    drc = {r["name"]: r for r in _load(os.path.join(a.work, "newdrc", "_results.json"), [])}
    guide = {r.get("folder"): r for r in _load(os.path.join(a.work, "make_guide_log.json"), [])}
    ours_idx = {}
    csv_p = os.path.join(a.work, "exacad_sorted", "pcb_characteristics_exacad_sorted.csv")
    stats = {}
    if os.path.exists(csv_p):
        with open(csv_p, encoding="utf-8") as f:
            for i, r in enumerate(csv.DictReader(f), start=1):
                ours_idx[r["sample"]] = i
                stats[r["sample"]] = {k: int(r[k]) for k in ("nets", "components", "pins", "layers")}
    passed = {n for n, r in drc.items() if r.get("status") == "ok"}
    has_guide = {n for n in passed if guide.get(n, {}).get("status") in ("pass", "fail")}
    if os.path.isdir(os.path.join(a.work, "newdrc")):  # folders win over the log when they are there
        has_guide = {n for n in passed if os.path.exists(os.path.join(a.work, "newdrc", n, GUIDE))}
    boards = []
    for pid in sorted(paper):
        r = paper[pid]
        n = r["name"]
        row = {"id": pid, "name": n, "tier": r["tier"], "split": r["split"], "layers": _mm_layers(mm, n)}
        if n in has_guide:
            row["reproduced"] = True
            row["our_index"] = ours_idx.get(n)
            row["same_index"] = ours_idx.get(n) == r["index"]
            row["guide_status"] = guide.get(n, {}).get("status")
        else:
            row["reproduced"] = False
            c = conv.get(n)
            if c is None:
                row["lost_at"], row["why"] = "input", "not in v9/_results.json (not in PCBench PCBs/?)"
            elif c.get("status") != "ok":
                row["lost_at"], row["why"] = "convert_v9", "%s %s" % (c.get("status"), (c.get("error") or "")[-160:])
            elif drc.get(n, {}).get("status") != "ok":
                d = drc.get(n, {})
                types = collections.Counter(v["type"] for v in d.get("violations", []))
                row["lost_at"] = "drc_fix_v9"
                row["why"] = "%s: %s" % (d.get("status", "absent"), ", ".join("%s x%d" % kv for kv in types.most_common()))
                row["drc_violations"] = d.get("violations", [])[:5]
            else:
                g = guide.get(n, {})
                row["lost_at"], row["why"] = "make_guide", "%s %s" % (g.get("status"), g.get("msg"))
        if n in stats:
            row["stats"] = stats[n]
        boards.append(row)
    pnames = {r["name"] for r in paper.values()}
    extra = []
    for n in sorted(passed - pnames):
        extra.append({"name": n, "our_index": ours_idx.get(n), "our_tier": tier_of_index(ours_idx[n]) if n in ours_idx else None,
                      "guide_status": guide.get(n, {}).get("status"), "stats": stats.get(n),
                      "layers": _mm_layers(mm, n)})
    rep = {
        "work": a.work,
        "convert": dict(collections.Counter(r.get("status") for r in conv.values())),
        "drc_fix": dict(collections.Counter(r.get("status") for r in drc.values())),
        "make_guide": dict(collections.Counter(r.get("status") for r in guide.values())),
        "ours_pass": len(passed), "ours_with_guide": len(has_guide), "sorted_rows": len(ours_idx),
        "paper": len(paper),
        "reproduced": sum(1 for b in boards if b["reproduced"]),
        "same_index": sum(1 for b in boards if b.get("same_index")),
        "missing": sum(1 for b in boards if not b["reproduced"]),
        "extra": len(extra),
        "by_tier": {t: {"paper": sum(1 for b in boards if b["tier"] == t),
                        "reproduced": sum(1 for b in boards if b["tier"] == t and b["reproduced"])}
                    for t in ("D3-A", "D3-B", "D3-C")},
        "missing_by_step": dict(collections.Counter(b["lost_at"] for b in boards if not b["reproduced"])),
        "boards": boards,
        "extra_boards": extra,
    }
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=1, ensure_ascii=False)
    if a.md:
        L = ["# PW-679 rebuild vs the paper's d3.json", "",
             "- convert_v9: %s; drc_fix_v9: %s; make_guide: %s" % (rep["convert"], rep["drc_fix"], rep["make_guide"]),
             "- ours: %d pass drc_fix_v9, %d with the guide board, %d sorted rows" % (rep["ours_pass"], rep["ours_with_guide"], rep["sorted_rows"]),
             "- paper 679: reproduced %d (same index %d), missing %d, extra here %d" % (rep["reproduced"], rep["same_index"], rep["missing"], rep["extra"]),
             "- by tier: " + "; ".join("%s %d/%d" % (t, v["reproduced"], v["paper"]) for t, v in rep["by_tier"].items()),
             "", "## Missing (paper board not rebuilt here)", "", "| id | tier | step | why |", "|---|---|---|---|"]
        L += ["| %s | %s | %s | %s |" % (b["id"], b["tier"], b["lost_at"], b["why"].replace("|", "/")) for b in boards if not b["reproduced"]]
        L += ["", "## Extra (passes here, not in the 679)", "", "| name | our index | our tier | pins | layers |", "|---|---|---|---|---|"]
        L += ["| %s | %s | %s | %s | %s |" % (e["name"], e["our_index"], e["our_tier"], (e["stats"] or {}).get("pins"), e["layers"]) for e in extra]
        moved = [b for b in boards if b["reproduced"] and not b["same_index"]]
        L += ["", "## Reproduced with another index: %d boards" % len(moved), ""]
        L += ["- %s -> %s" % (b["id"], b["our_index"]) for b in moved[:40]]
        with open(a.md, "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")
    print(json.dumps({k: rep[k] for k in ("convert", "drc_fix", "make_guide", "ours_pass", "ours_with_guide", "paper",
                                           "reproduced", "same_index", "missing", "extra", "by_tier", "missing_by_step")}))


def cmd_queue(a):
    rep = _load(a.report)
    out = []
    for b in rep["boards"]:
        if not b["reproduced"]:
            continue
        tier_name = {v: k for k, v in TIER_OF.items()}[b["tier"]]
        out.append({"id": b["id"], "pcb": "\\".join([a.root_pc, "newdrc", b["name"], GUIDE]), "tier": tier_name,
                    "split": b["split"], "layers": b["layers"]})
    out.sort(key=lambda r: r["id"])
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    print(json.dumps({"boards": len(out), "missing": rep["missing"], "out": a.out}))


def _census(path):
    """id -> primary cause from bench.py's CENSUS.md ("### <cause> (n)" then "- <id>: ..."), our section only."""
    out = {}
    if not path or not os.path.exists(path):
        return out
    cause, ours = None, False
    for line in open(path, encoding="utf-8"):
        s = line.rstrip("\n")
        if s.startswith("## "):
            ours = s[3:].lower().startswith("ours")
        elif s.startswith("### "):
            cause = re.sub(r"\s*\(\d+\)\s*$", "", s[4:]).strip()
        elif ours and cause and s.startswith("- "):
            bid = s[2:].split(": ", 1)[0].strip()
            out.setdefault(bid, cause)
    return out


def cmd_tiers(a):
    q = {b["id"]: b for b in _load(a.queue)}
    rows = {}
    for line in open(a.rows, encoding="utf-8"):
        if line.strip():
            r = json.loads(line)
            rows[r["id"]] = r
    cen = _census(a.census)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from run_set import backstops  # noqa: E402
    for i, r in rows.items():
        if r.get("backstop") is None:  # rows written before run_set recorded it: read the work dir
            r["backstop"] = backstops(os.path.join(os.path.dirname(os.path.abspath(a.rows)), "boards", i))
        r["not_reproducible"] = any(s in ("S3", "S5") for s in r["backstop"])
    keys = ("c1_complete", "c2_drc_clean", "c3_vias_wl", "c5_time", "all4")
    tab = collections.OrderedDict()
    for t in ("D3-A", "D3-B", "D3-C", "all"):
        ids = [i for i, b in q.items() if t == "all" or TIER_OF[b["tier"]] == t]
        got = [rows[i] for i in ids if i in rows]
        tab[t] = {"queue": len(ids), "rows": len(got), **{k: sum(1 for r in got if r.get(k)) for k in keys},
                  "backstop": sum(1 for r in got if r["not_reproducible"]),
                  "all4_counted": sum(1 for r in got if r.get("all4") and not r["not_reproducible"]),
                  "errors": sum(1 for r in got if r.get("error"))}
        for k in ("excluded",):
            tab[t]["of_which_" + k] = sum(1 for i in ids if q[i]["split"] == k)
    fails = collections.defaultdict(collections.Counter)
    fail_ids = collections.defaultdict(list)
    for i, b in q.items():
        r = rows.get(i)
        if r is None or not r.get("all4") or r["not_reproducible"]:
            c = "missing row" if r is None else (cen.get(i, "?") if not r.get("all4") else "not reproducible (backstop)")
            fails[TIER_OF[b["tier"]]][c] += 1
            fail_ids[TIER_OF[b["tier"]]].append((i, c, "+".join(r["backstop"]) if r else ""))
    res = {"tiers": tab, "fail_causes": {t: dict(c.most_common()) for t, c in fails.items()}}
    print(json.dumps(res, indent=1))
    if a.md:
        L = ["| tier | boards | rows | C1 complete | C2 DRC | C3 vias+WL | C5 time | all four | backstop (not reproducible) | all four counted | % counted |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
        for t, v in tab.items():
            L.append("| %s | %d | %d | %d | %d | %d | %d | %d | %d | %d | %.1f |" % (
                t, v["queue"], v["rows"], v["c1_complete"], v["c2_drc_clean"], v["c3_vias_wl"], v["c5_time"], v["all4"],
                v["backstop"], v["all4_counted"], 100.0 * v["all4_counted"] / max(1, v["queue"])))
        L += ["", "Failing boards by primary cause (CENSUS.md; a board whose S3 or S5 backstop fired counts as failed):", ""]
        for t in ("D3-A", "D3-B", "D3-C"):
            L.append("- %s: %s" % (t, ", ".join("%s %d" % kv for kv in fails[t].most_common()) or "none"))
        L += ["", "| board | tier | primary cause | backstop |", "|---|---|---|---|"]
        for t in ("D3-A", "D3-B", "D3-C"):
            L += ["| %s | %s | %s | %s |" % (i, t, c, bs or "-") for i, c, bs in fail_ids[t]]
        with open(a.md, "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")


def main(argv):
    ap = argparse.ArgumentParser(prog="pw679.py")
    sub = ap.add_subparsers(dest="mode")
    c = sub.add_parser("compare")
    c.add_argument("--work", required=True)
    c.add_argument("--d3", required=True)
    c.add_argument("--mm")
    c.add_argument("--out", required=True)
    c.add_argument("--md")
    q = sub.add_parser("queue")
    q.add_argument("--report", required=True)
    q.add_argument("--out", required=True)
    q.add_argument("--root-pc", default=r"C:\Users\notin\pcb-route-data\boards\pcbworld_full")
    t = sub.add_parser("tiers")
    t.add_argument("--rows", required=True)
    t.add_argument("--queue", required=True)
    t.add_argument("--census")
    t.add_argument("--md")
    a = ap.parse_args(argv)
    if a.mode == "compare":
        return cmd_compare(a)
    if a.mode == "queue":
        return cmd_queue(a)
    if a.mode == "tiers":
        return cmd_tiers(a)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) or 0)
