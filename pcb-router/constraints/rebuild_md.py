"""Rewrite hardtier/CONSTRAINTS.md from every board's constraints/report.json (header + sections in
board-number order, plus a summary table). No KiCad needed.

  venv\\Scripts\\python.exe rebuild_md.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mdwriter  # noqa: E402

WORK = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"


def main():
    reps = []
    for s in sorted(os.listdir(WORK)):
        p = os.path.join(WORK, s, "constraints", "report.json")
        if os.path.exists(p):
            reps.append(json.load(open(p, encoding="utf-8")))
    reps.sort(key=lambda r: (r.get("n") or 99, r["slug"]))
    if os.path.exists(mdwriter.MD):
        os.remove(mdwriter.MD)
    with open(mdwriter.MD, "w", encoding="utf-8") as f:
        f.write(mdwriter.header())
        f.write(summary(reps))
    for r in reps:
        mdwriter.append_board(r)
    print("boards", len(reps))


def summary(reps):
    L = ["### Summary", "",
         "| # | board | own length/skew rules | tuning windows (nets) | length groups | diff-pair groups (pairs) | intra-skew groups | own rules widened | validation |",
         "|---|---|---|---|---|---|---|---|---|"]
    for r in reps:
        own_ls = sum(1 for x in r["own_rules"] if set(x["types"]) & {"length", "skew"})
        v = r["validation"]
        verdict = mdwriter.verdict_of(r)[0].strip("*")
        L.append("| %s | %s | %d | %d | %d | %d (%d) | %d | %d | %s, rounds %s |" % (
            r.get("n"), r.get("board"), own_ls, sum(len(g["nets"]) for g in r["len_rules"]), len(r["skew_groups"]),
            len(r["dp_rules"]), sum(len(g["pairs"]) for g in r["dp_rules"]), len(r["dps_rules"]),
            len(r["own_widened"]), verdict, v["iters"]))
    L += ["", "### Where the human routing needed a tolerance beyond the spec value (tol = human rounded up)", "",
          "Counts are groups whose final tolerance exceeds the spec floor: length-group skew, intra-pair skew, uncoupled length",
          "> 5 mm, coupled-gap window wider than nominal +/-10 %, tuning-pattern window widened; plus own rules widened.", "",
          "| # | board | skew groups | intra-pair | uncoupled | gap window | tuning windows | own rules widened | largest skew-group ratio tol/spec |",
          "|---|---|---|---|---|---|---|---|---|"]
    tot = [0] * 10
    for r in reps:
        sk = [g for g in r["skew_groups"] if g["tol"] > g["spec"] + 1e-9]
        dps = [g for g in r["dps_rules"] if g["tol"] > g["spec"] + 1e-9]
        un = [g for g in r["dp_rules"] if g["U"] > 5.0 + 1e-9]
        gp = [g for g in r["dp_rules"] if g["lo"] < g["spec_lo"] - 1e-9 or g["hi"] > g["spec_hi"] + 1e-9]
        ln = [g for g in r["len_rules"] if g["window"][0] < g["tmin"] - 1e-9 or g["window"][1] > g["tmax"] + 1e-9]
        w = max(sk, key=lambda g: g["tol"] / g["spec"], default=None)
        vals = [len(sk), len(r["skew_groups"]), len(dps), len(r["dps_rules"]), len(un), len(r["dp_rules"]), len(gp),
                len(r["dp_rules"]), len(ln), len(r["len_rules"])]
        tot = [a + b for a, b in zip(tot, vals)]
        L.append("| %s | %s | %d/%d | %d/%d | %d/%d | %d/%d | %d/%d | %d | %s |" % tuple(
            [r.get("n"), r.get("board")] + vals + [len(r["own_widened"]),
                                                   ("%s: %.2f / %.2f mm" % (w["label"], w["tol"], w["spec"])) if w else "-"]))
    L.append("| | **total** | %d/%d | %d/%d | %d/%d | %d/%d | %d/%d | | |" % tuple(tot))
    L += ["", "### Negative tests (a rule bites)", "",
          "`neg_test.py` + `neg_edit.py`: copy of the human routing where one group member's longest straight segment is replaced",
          "by a sideways detour that adds (tol + 2 mm) of length (net stays connected), judged with the board's `hard.kicad_dru`.", ""]
    for r in reps:
        cd = os.path.join(WORK, r["slug"], "constraints")
        for d in sorted(os.listdir(cd)):
            p = os.path.join(cd, d, "neg_result.json")
            if not (d.startswith("neg") and os.path.exists(p)):
                continue
            n = json.load(open(p, encoding="utf-8"))
            byrule = {}
            for v in n["constraint_violations"]:
                byrule[(v["type"], v["rule"])] = byrule.get((v["type"], v["rule"]), 0) + 1
            side = {k: n["by_type"].get(k, 0) for k in ("shorting_items", "tracks_crossing") if n["by_type"].get(k)}
            L.append("- %s, %s (`%s`, tol %.3f mm): %s. Expected rule `%s` fired %d time(s); all constraint violations: %s.%s"
                     % (r.get("board"), n["label"], n["group"], n["tol"], n["edit"], n["rule"], n["fired"],
                        "; ".join("%s x%d (%s)" % (t, c, ru) for (t, ru), c in sorted(byrule.items())) or "none",
                        (" The detour also crossed other copper (%s); constraint hits on other nets of the group can be"
                         " side effects of those shorts on KiCad's from-to paths." % side) if side else ""))
    L += ["", ""]
    return "\n".join(L)


if __name__ == "__main__":
    main()
