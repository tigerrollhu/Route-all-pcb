"""Print one status line per board from constraints/report.json (no KiCad).

  venv\\Scripts\\python.exe status.py
"""
import json
import os

WORK = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
tot = {"boards": 0, "skew": 0, "skew_nets": 0, "dp": 0, "pairs": 0, "dps": 0, "len": 0, "len_nets": 0, "pass": 0}
for s in sorted(os.listdir(WORK)):
    p = os.path.join(WORK, s, "constraints", "report.json")
    if not os.path.exists(p):
        print("%-45s NO REPORT" % s)
        continue
    r = json.load(open(p, encoding="utf-8"))
    v = r["validation"]
    ok = all(x == 0 for x in v["new_type_counts"].values()) and not v["other_type_diffs"] \
        and v["unconnected"] == v.get("baseline_unconnected")
    mixed = [x["name"] for x in r["own_rules"] if x["name"] in r["own_promoted"]
             and len(set(x["types"]) & {"length", "skew"}) + bool(set(x["types"]) & {"diff_pair_gap", "diff_pair_uncoupled"}) > 1]
    amb = sum(1 for n in r["notes"] if n.startswith("AMBIGUOUS"))
    tot["boards"] += 1
    tot["skew"] += len(r["skew_groups"])
    tot["skew_nets"] += sum(len(g["nets"]) for g in r["skew_groups"])
    tot["dp"] += len(r["dp_rules"])
    tot["pairs"] += sum(len(g["pairs"]) for g in r["dp_rules"])
    tot["dps"] += len(r["dps_rules"])
    tot["len"] += len(r["len_rules"])
    tot["len_nets"] += sum(len(g["nets"]) for g in r["len_rules"])
    tot["pass"] += ok
    print("%-45s skew %2d dp %2d/%3dp dps %2d len %2d own %d/%d widened %d %s iters %s amb %d %s %s" % (
        s, len(r["skew_groups"]), len(r["dp_rules"]), sum(len(g["pairs"]) for g in r["dp_rules"]), len(r["dps_rules"]),
        len(r["len_rules"]), len(r["own_promoted"]), len(r["own_rules"]), len(r["own_widened"]),
        "PASS" if ok else "CHECK", v["iters"], amb, ("MIXED " + ",".join(mixed)) if mixed else "",
        "" if ok else str({k: x for k, x in v["new_type_counts"].items() if x}) + " other " + str(v["other_type_diffs"])))
print(tot)
