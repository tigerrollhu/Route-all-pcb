"""ht35_probe2.py: the box's one full-pipeline HT row (e1h37_4307add_r2) in detail, and the 35 HT boards' sources on the
box (G, read-only): row keys about the judge (fab_floor, drc, c2, signoff, judge_*), pipeline stages with seconds, errors /
notes; every q2_hard10 + q4_hard_rest board's pcb mapped by the tag's plat.map_path, its .kicad_dru / .kicad_pro, and its
K9 folder (ref_refill.kicad_pcb, report.json, hard.kicad_dru); judge_hard.py's K9 constant under the tag."""
import glob
import json
import os
import sys

T = "/root/pcbr/code/f8a1aa4-L0-202611150747"
sys.path.insert(0, T + "/router/py")
import plat  # noqa: E402

R = "/root/pcbr/data/runs/box"
for s in ("e1h37_4307add_r2",):
    d = os.path.join(R, s)
    rows = [json.loads(l) for l in open(os.path.join(d, "rows.jsonl")) if l.strip()]
    r = rows[0]
    print("== %s row %s" % (s, r["id"]))
    ks = sorted(r)
    print("   keys (%d): %s" % (len(ks), [k for k in ks if any(x in k.lower() for x in ("fab", "drc", "c2", "sign", "judge", "trim", "ref", "c1", "c3", "c5", "all4", "unconn"))]))
    for k in ("all4", "c1_complete", "c2_drc_clean", "c3_vias_wl", "unconnected", "vias", "vias_ref", "wl_mm", "wl_ref_mm", "wl_ref_trim_mm",
              "wl_ref_trim_src", "fab_floor_version", "judge_git", "error", "notes", "time_s"):
        if k in r:
            print("   %s = %s" % (k, json.dumps(r[k])[:200]))
    for k, v in (r.get("pipeline") or {}).items():
        print("   pipeline %s: %s" % (k, json.dumps(v)[:180]))
    for e in ("ENV.txt", "RUN.txt"):
        p = os.path.join(d, e)
        if os.path.exists(p):
            print("   %s: %s" % (e, open(p).read()[:600].replace("\n", " | ")))
qs = []
for qn in ("q2_hard10", "q4_hard_rest"):
    qs += json.load(open(os.path.join(T, "baseline", qn + ".json")))
print("\n== %d HT boards; plat.data() = %s" % (len(qs), plat.data()))
k9 = plat.data("boards", "hardtier_k9")
miss = []
for b in qs:
    p = plat.map_path(b["pcb"])
    d = os.path.dirname(p)
    ok = os.path.exists(p)
    dru = glob.glob(os.path.join(d, "*.kicad_dru"))
    pro = glob.glob(os.path.join(d, "*.kicad_pro"))
    kd = [x for x in glob.glob(os.path.join(k9, "*")) if os.path.basename(x).startswith(b["id"].split("_", 1)[1][:12]) or os.path.basename(x) == os.path.basename(d)]
    kf = sorted(os.listdir(kd[0])) if kd else []
    line = "   %s pcb %s dru %d pro %d k9 %s %s" % (b["id"][:28], "ok" if ok else "MISSING", len(dru), len(pro),
                                                 os.path.basename(kd[0]) if kd else "-", [f for f in kf if f in ("ref_refill.kicad_pcb", "report.json", "hard.kicad_dru")])
    print(line)
    if not ok or not dru:
        miss.append(b["id"])
print("   missing pcb or dru: %s" % miss)
jh = open(os.path.join(T, "tools", "judge_hard.py")).read()
print("\n== judge_hard.py K9 / DATA lines under the tag:", [l for l in jh.splitlines() if l.startswith(("K9", "DATA", "PCBR_ROOT", "CACHE"))])
