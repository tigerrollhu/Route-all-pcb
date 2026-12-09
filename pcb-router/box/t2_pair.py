"""t2_pair.py <off set> <on set> <out.md>: LEAKWL T2's paired per-board read-out beside p5_credit.py (G, 11-15).
Per board in both sets: time_s off / on and their ratio; F's pick (kept_gen) off / on; and the F record guard on EVERY
board of both sets (the checker's caveat, 11-15: PCBR_F_TAU0 takes any value in (0, 1)): row["f"] (= score.Ledger.record
()["f"]) must have tau0 == 0.10 and PCBR_F_TAU0 == 0.10 on both arms; band2 True with band2_p "25" on T2on, and no band2
key on T2off. A board missing from either set, or without an f record, fails too. Any failure: a "F RECORD GUARD FAIL"
block listing every failing board heads the md and stdout, and the exit code is 2 (t2_box.sh then writes the marker
with rc=1). W/L on (a) comes from p5_credit.py --run <on> --base <off> (P5's verdict tool)."""
import collections
import json
import os
import statistics
import sys

TAU0 = 0.10


def rows(s):
    out = {}
    for l in open(os.path.join(s, "rows.jsonl"), encoding="utf-8"):
        if l.strip():
            r = json.loads(l)
            out[r["id"]] = r
    return out


def is_tau(v):
    try:
        return abs(float(v) - TAU0) < 1e-12
    except (TypeError, ValueError):
        return False


def check(f, on):
    """Reasons this row's F record is wrong (empty = right)."""
    if not isinstance(f, dict) or not f:
        return ["no f record"]
    why = []
    if not is_tau(f.get("tau0")):
        why.append("tau0 %r" % f.get("tau0"))
    if not is_tau(f.get("PCBR_F_TAU0")):
        why.append("PCBR_F_TAU0 %r" % f.get("PCBR_F_TAU0"))
    if on:
        if f.get("band2") is not True:
            why.append("band2 %r (want true)" % f.get("band2"))
        if f.get("band2_p") != "25":
            why.append("band2_p %r (want '25')" % f.get("band2_p"))
    else:
        if "band2" in f or "band2_p" in f:
            why.append("band2 %r / band2_p %r on the off arm" % (f.get("band2"), f.get("band2_p")))
    return why


off_s, on_s, md = sys.argv[1], sys.argv[2], sys.argv[3]
A, B = rows(off_s), rows(on_s)
fails = []
for side, R, on in (("T2off", A, False), ("T2on", B, True)):
    for i, r in sorted(R.items()):
        w = check(r.get("f"), on)
        if w:
            fails.append("%s %s: %s" % (side, i, "; ".join(w)))
only = sorted(set(A) ^ set(B))
for i in only:
    fails.append("%s only in %s" % (i, "T2off" if i in A else "T2on"))
ids = sorted(set(A) & set(B))
lines, ratios, picks = [], [], collections.Counter()
for i in ids:
    a, b = A[i], B[i]
    ta, tb = float(a.get("time_s") or 0), float(b.get("time_s") or 0)
    if ta > 0:
        ratios.append(tb / ta)
    ka, kb = a.get("kept_gen"), b.get("kept_gen")
    picks["same pick" if ka == kb else "pick changed"] += 1
    lines.append("| %s | %.1f | %.1f | %s | %s | %s |" % (i[:44], ta, tb, "%.3f" % (tb / ta) if ta > 0 else "-", ka, kb))
sa = sum(float(A[i].get("time_s") or 0) for i in ids)
sb = sum(float(B[i].get("time_s") or 0) for i in ids)
head = ["# T2 paired read-out: %s (off) vs %s (on)" % (os.path.basename(off_s), os.path.basename(on_s)), ""]
if fails:
    head += ["**F RECORD GUARD FAIL: %d problems** (tau0 must be 0.10 on both arms, band2 only on T2on):" % len(fails)]
    head += ["- " + x for x in fails[:200]] + [""]
else:
    head += ["F record guard PASS: tau0 = 0.10 and PCBR_F_TAU0 = 0.10 on all %d + %d rows; band2 true / band2_p 25 on all "
             "T2on rows; no band2 key on any T2off row." % (len(A), len(B)), ""]
out = head + [
    "Boards in both: %d (off %d, on %d)." % (len(ids), len(A), len(B)),
    "Picks: %s." % json.dumps(dict(picks)),
    "Board time: off %.0f s, on %.0f s (on / off %.3f); per-board ratio median %s, max %s." % (
        sa, sb, sb / sa if sa else 0, "%.3f" % statistics.median(ratios) if ratios else "-", "%.3f" % max(ratios) if ratios else "-"),
    "", "| board | time off s | time on s | on / off | kept_gen off | kept_gen on |", "|---|---|---|---|---|---|"] + lines
open(md, "w", encoding="utf-8").write("\n".join(out) + "\n")
print("\n".join(out[:8 + min(len(fails), 20)]))
sys.exit(2 if fails else 0)
