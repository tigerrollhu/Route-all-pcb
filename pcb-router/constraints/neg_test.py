"""Negative test: lengthen one net of a reconstructed group by (tol + 2 mm) with a sideways detour on its
longest straight segment (net stays connected) and confirm that the matching HT_ rule fires (KiCad DRC
on a copy of the human routing + hard.kicad_dru).

  venv\\Scripts\\python.exe neg_test.py <slug> [<group id>]
    group id = a length group (memNN_*) -> expects HT_<id> skew violations
             = a diff-pair group with intra-pair skew (dpNN_*) -> expects HT_<id>_S skew violations
Writes <board>\\constraints\\neg_<id>\\ (neg.kicad_pcb/.kicad_pro/.kicad_dru, neg_drc.json, neg_result.json).
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, r"D:\fuether\pcb-route\harness")
from kicad_env import KICAD_PY, kicad_env  # noqa: E402
import hardrules as H  # noqa: E402
from run_board import WORK, run_drc  # noqa: E402

slug = sys.argv[1]
cd = os.path.join(WORK, slug, "constraints")
rep = json.load(open(os.path.join(cd, "report.json"), encoding="utf-8"))
nets = json.load(open(os.path.join(cd, "nets.json"), encoding="utf-8"))["nets"]
want = sys.argv[2] if len(sys.argv) > 2 else None
dps = {g["id"]: g for g in rep["dps_rules"]}
if want and want in dps:
    g = dps[want]
    rule = "HT_" + g["id"] + "_S"
    members = [n for p in g["pairs"] for n in p]
    tol = g["tol"]
    label = g["iface"] + " intra-pair skew"
else:
    groups = [x for x in rep["skew_groups"] if x["kind"] in ("lane", "hyperram", "sdram")] or rep["skew_groups"]
    g = next((x for x in groups if x["id"] == want), groups[0]) if want else groups[0]
    rule = "HT_" + g["id"]
    members = g["nets"]
    tol = g["tol"]
    label = g["label"]
cands = [n for n in members if nets[n]["nseg"] > 0 and "DQ" in n.upper() and "DQS" not in n.upper()] or \
        [n for n in members if nets[n]["nseg"] > 0]
victim = max(cands, key=lambda n: nets[n]["len"])
nd = os.path.join(cd, "neg_" + g["id"])
os.makedirs(nd, exist_ok=True)
pcb = os.path.join(nd, "neg.kicad_pcb")
delta = round(tol + 2.0, 3)  # lengthen the victim by tol + 2 mm with a sideways detour (net stays connected)
p = subprocess.run([KICAD_PY, os.path.join(HERE, "neg_edit.py"), os.path.join(cd, "check.kicad_pcb"), pcb, victim,
                    "detour", str(delta)],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", env=kicad_env(), timeout=1800)
print(p.stdout.strip(), p.stderr.strip()[-300:])
shutil.copy(os.path.join(cd, "check.kicad_pro"), os.path.join(nd, "neg.kicad_pro"))
shutil.copy(os.path.join(cd, "hard.kicad_dru"), os.path.join(nd, "neg.kicad_dru"))
r = run_drc(pcb, os.path.join(nd, "neg_drc.json"))
names = [x["name"] for x in H.parse_dru(open(os.path.join(cd, "hard.kicad_dru"), encoding="utf-8").read())]
viol = H.parse_violations(r, names)
hits = [v for v in viol if v["type"] in H.CONSTRAINT_TYPES]
fired = [v for v in hits if v["rule"] == rule]
out = {"slug": slug, "group": g["id"], "label": label, "rule": rule, "tol": tol, "victim": victim, "edit": p.stdout.strip(),
       "fired": len(fired), "constraint_violations": [{"type": v["type"], "rule": v["rule"], "nums": v["nums"], "nets": v["nets"],
                                                      "desc": v["desc"]} for v in hits],
       "by_type": H.by_type_nosev(r), "unconnected": len(r.get("unconnected_items", []))}
json.dump(out, open(os.path.join(nd, "neg_result.json"), "w", encoding="utf-8"), indent=1)
print("group", g["id"], "tol", tol, "victim", victim, "->", rule, "violations:", len(fired),
      "| all constraint violations:", len(hits), "| unconnected:", out["unconnected"])
for v in hits[:12]:
    print("  ", v["type"], v["rule"], v["nums"], v["nets"])
