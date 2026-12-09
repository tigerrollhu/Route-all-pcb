"""fromTo stability of the judge rules (venv python; one KiCad process at a time).

KiCad 9.0.8 measures A.fromTo() paths differently from run to run on identical files, so a tolerance read
from one probe run (hardtier\\CONSTRAINTS.md, Method 4) can sit inside KiCad's own spread.

  python fromto_stability.py measure [--only SLUG,..] [--runs 5]
      every board whose hard.kicad_dru has fromTo rules: a probe copy of hard.kicad_dru in which only those
      rules are opened (skew max 0, length min 9999 mm / max 99999 mm; conditions and order unchanged, so
      every net keeps its winning rule) -> kicad-cli DRC `runs` times on one copy of ref_refill.kicad_pcb
      (+ its .kicad_pro); per rule, per run: KiCad's skew / length of every reported net.
      -> runs\\judge_hard\\fromto\\<slug>\\measure.json
  python fromto_stability.py patch [--margin 0.05]
      per fromTo rule: spread = max - min over the runs of the rule's worst |skew| (skew rules) or of each
      net's length (length rules, largest over the nets); a rule with spread > 0 is widened by
      add = ceil(spread + margin) to 0.01 mm (skew max + add; length min - add, max + add); nothing else
      changes. The first patch keeps the old file as hard_v1.kicad_dru and always patches from it.
      -> <board>\\constraints\\hard.kicad_dru, runs\\judge_hard\\fromto\\fromto.json
"""
import argparse
import json
import math
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "harness"))
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
import hardrules as H  # noqa: E402
import evaluate  # noqa: E402
from ingest import free_mem_gb  # noqa: E402

K9 = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
WORK = r"C:\Users\notin\pcb-route-data\runs\judge_hard\fromto"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def rule_blocks(text):
    """[(name, start, end)] of every (rule ...) block, end = start of the next block or EOF."""
    starts = [(m.start(), m.group(1) or m.group(2)) for m in re.finditer(r'\(rule\s+(?:"([^"]+)"|([^\s()]+))', text)]
    out = []
    for i, (s, n) in enumerate(starts):
        e = starts[i + 1][0] if i + 1 < len(starts) else len(text)
        out.append((n, s, e))
    return out


def set_value(block, ctype, key, value):
    pat = re.compile(r"(\(constraint\s+%s\b[^\n]*?\(%s\s+)(-?[\d.]+)(\s*mm\))" % (ctype, key))
    new, n = pat.subn(lambda m: m.group(1) + ("%.4f" % value).rstrip("0").rstrip(".") + m.group(3), block, count=1)
    return new, n


def fromto_rules(text):
    return [r for r in H.parse_dru(text) if "fromTo" in (r["condition"] or "")]


def probe_text(text, rules):
    names = set(r["name"] for r in rules)
    out, last = [], 0
    for n, s, e in rule_blocks(text):
        if n not in names:
            continue
        blk = text[s:e]
        blk, _ = set_value(blk, "skew", "max", 0.0)
        blk, a = set_value(blk, "length", "min", 9999.0)
        if a:
            blk, _ = set_value(blk, "length", "max", 99999.0)
        out.append(text[last:s])
        out.append(blk)
        last = e
    out.append(text[last:])
    return "".join(out)


def boards(only=None):
    res = []
    for s in sorted(os.listdir(K9)):
        if only and s not in only:
            continue
        p = os.path.join(K9, s, "constraints", "hard_v1.kicad_dru")
        if not os.path.exists(p):
            p = os.path.join(K9, s, "constraints", "hard.kicad_dru")
        text = open(p, encoding="utf-8").read()
        rules = fromto_rules(text)
        if rules:
            res.append((s, p, text, rules))
    return res


def source_board(s, source):
    """ref = boards\\hardtier_k9\\<slug>\\ref_refill.kicad_pcb; judged = the positive control's judged copy of it
    (runs\\judge_hard\\pos\\<slug>\\judge.kicad_pcb: ref_refill refilled once more by the judge and saved)."""
    if source == "judged":
        return os.path.join(os.path.dirname(WORK), "pos", s, "judge.kicad_pcb")
    return os.path.join(K9, s, "ref_refill.kicad_pcb")


def cmd_measure(a):
    only = set(a.only.split(",")) if a.only else None
    todo = sorted(boards(only), key=lambda x: os.path.getsize(os.path.join(K9, x[0], "ref_refill.kicad_pcb")))
    for s, dru_path, text, rules in todo:
        wd = os.path.join(WORK, s)
        mj = os.path.join(wd, "measure.json" if a.source == "ref" else "measure_%s.json" % a.source)
        if os.path.exists(mj) and not a.redo:
            continue
        os.makedirs(wd, exist_ok=True)
        ref = source_board(s, a.source)
        if not os.path.exists(ref):
            log("no %s board for %s: %s" % (a.source, s, ref))
            continue
        need = 4.0 + 15.0 * os.path.getsize(ref) / float(1 << 30)
        while free_mem_gb() < need:
            log("  waiting for memory", round(free_mem_gb(), 1), "<", round(need, 1))
            time.sleep(30)
        pb = os.path.join(wd, "probe.kicad_pcb")
        shutil.copy(ref, pb)
        shutil.copy(os.path.join(K9, s, "ref_refill.kicad_pro"), os.path.join(wd, "probe.kicad_pro"))
        with open(os.path.join(wd, "probe.kicad_dru"), "w", encoding="utf-8") as f:
            f.write(probe_text(text, rules))
        names = [r["name"] for r in H.parse_dru(text)]
        kinds = {r["name"]: [c["type"] for c in r["constraints"]] for r in rules}
        runs = []
        for i in range(a.runs):
            t = time.time()
            d = evaluate.run_drc(pb, workdir=os.path.join(wd, "run%d" % i))
            rep = json.load(open(d["report"], encoding="utf-8"))
            viol = H.parse_violations(rep, names)
            per = {}
            for v in viol:
                if v["rule"] not in kinds or v["type"] not in ("skew_out_of_range", "length_out_of_range"):
                    continue
                net = v["nets"][0] if v["nets"] else "?"
                r = per.setdefault(v["rule"], {})
                if v["type"] == "skew_out_of_range" and len(v["nums"]) >= 4:
                    r[net] = {"skew": v["nums"][1], "len": v["nums"][3], "target": v["nums"][2]}
                elif v["type"] == "length_out_of_range" and v["nums"]:
                    r[net] = {"len": v["nums"][-1]}
            counts = {k.split(":", 1)[1]: c for k, c in d["by_type"].items() if "skew" in k or "length_out" in k}
            runs.append({"per_rule": per, "counts": counts, "s": round(time.time() - t, 1)})
            os.remove(d["report"])
            log(s, "run", i, "s", runs[-1]["s"], "reported", {k: len(v) for k, v in per.items()}, counts)
        json.dump({"slug": s, "dru": dru_path, "source": a.source, "board": ref,
                   "rules": {r["name"]: {"constraints": r["constraints"]} for r in rules},
                   "runs": runs}, open(mj, "w", encoding="utf-8"), indent=1)
        for ext in (".kicad_pcb", ".kicad_prl"):
            p = os.path.join(wd, "probe" + ext)
            if os.path.exists(p):
                os.remove(p)


def ceil01(x):
    return math.ceil(round(x * 100.0, 6)) / 100.0


def to_mm(v):
    return float(str(v).replace("mm", ""))


def analyse(m):
    out = {}
    nruns = len(m["runs"])
    for name, rd in m["rules"].items():
        cons = {c["type"]: c for c in rd["constraints"]}
        per_runs = [r["per_rule"].get(name, {}) for r in m["runs"]]
        nets = sorted(set(n for pr in per_runs for n in pr))
        res = {"nets_reported": len(nets), "runs": nruns}
        lens = {n: [pr[n]["len"] for pr in per_runs if n in pr] for n in nets}
        missing = {n: nruns - len(v) for n, v in lens.items() if len(v) != nruns}
        len_spread = max([max(v) - min(v) for v in lens.values() if v] or [0.0])
        res["len_spread_mm"] = round(len_spread, 4)
        res["len_spread_net"] = max(lens, key=lambda n: max(lens[n]) - min(lens[n])) if lens else None
        if missing:
            res["nets_missing_in_some_runs"] = missing
        if "skew" in cons:
            worst = [max([abs(pr[n]["skew"]) for n in pr] or [0.0]) for pr in per_runs]
            targets = [sorted(set(round(pr[n]["target"], 4) for n in pr)) for pr in per_runs]
            # Per net (11-14, second round): KiCad picks one of a few from-to paths per run, so one net's
            # |skew| jumps between values (H19 LDM 2.64 / 3.26 / 4.48 mm) while the worst net may stay put (H20:
            # worst DDR3_CLK- 6.0052 in every run, but DDR3_CLK+ moved 5.79-6.03 here and reached 6.09 in a judged
            # run, over the 6.03 tolerance). Bound per net = its largest |skew| + its own spread (max - min);
            # the rule's bound = the largest of those.
            sk = {n: [abs(pr[n]["skew"]) for pr in per_runs if n in pr] for n in nets}
            bound = {n: max(v) + (max(v) - min(v)) for n, v in sk.items() if v and max(v) > min(v)}  # moving nets
            bn = max(bound, key=lambda n: bound[n]) if bound else None
            res.update({"type": "skew", "tol_v1": to_mm(cons["skew"]["max"]), "worst_skew_per_run": worst,
                        "worst_spread_mm": round(max(worst) - min(worst), 4),
                        "max_skew_mm": round(max(worst), 4), "group_max_len_per_run": targets,
                        "bound_net": bn, "bound_mm": round(bound[bn], 4) if bn else 0.0,
                        "spread_mm": round(max(sk[bn]) - min(sk[bn]), 4) if bn else 0.0,
                        "max_net_spread_mm": round(max([max(v) - min(v) for v in sk.values() if v] or [0.0]), 4)})
        else:
            lo_b = {n: min(v) - (max(v) - min(v)) for n, v in lens.items() if v and max(v) > min(v)}
            hi_b = {n: max(v) + (max(v) - min(v)) for n, v in lens.items() if v and max(v) > min(v)}
            res.update({"type": "length", "min_v1": to_mm(cons["length"]["min"]) if "min" in cons["length"] else None,
                        "max_v1": to_mm(cons["length"]["max"]) if "max" in cons["length"] else None,
                        "spread_mm": res["len_spread_mm"],
                        "low_bound_mm": round(min(lo_b.values()), 4) if lo_b else None,
                        "high_bound_mm": round(max(hi_b.values()), 4) if hi_b else None})
        out[name] = res
    return out


def cmd_patch(a):
    summary = {}
    for s, dru_path, text, rules in boards():
        mj = os.path.join(WORK, s, "measure.json")
        if not os.path.exists(mj):
            log("no measurement for", s)
            continue
        m = json.load(open(mj, encoding="utf-8"))
        # runs on the judged copy (measure_judged.json) pool with the runs on ref_refill
        mj2 = os.path.join(WORK, s, "measure_judged.json")
        if os.path.exists(mj2):
            m2 = json.load(open(mj2, encoding="utf-8"))
            m = dict(m, runs=m["runs"] + m2["runs"], sources={"ref": len(m["runs"]), "judged": len(m2["runs"])})
        else:
            m = dict(m, sources={"ref": len(m["runs"])})
        an = analyse(m)
        for r in an.values():
            r["sources"] = m["sources"]
        cd = os.path.join(K9, s, "constraints")
        v1 = os.path.join(cd, "hard_v1.kicad_dru")
        if not os.path.exists(v1):
            shutil.copy(os.path.join(cd, "hard.kicad_dru"), v1)
        text = open(v1, encoding="utf-8").read()
        out, last = [], 0
        changed = {}
        for n, st, e in rule_blocks(text):
            if n not in an:
                continue
            r = an[n]
            blk = text[st:e]
            k = 0
            if r["type"] == "skew":
                # widen only when a moving net's bound (its max |skew| + its spread) + margin passes the tolerance
                need = r["bound_mm"] + a.margin if r["bound_net"] else 0.0
                if need <= r["tol_v1"]:
                    r["add_mm"] = 0.0
                    continue
                new = ceil01(need)
                r["add_mm"] = round(new - r["tol_v1"], 4)
                blk, k = set_value(blk, "skew", "max", new)
                r["tol_new"] = new
            else:
                lo_new = hi_new = None
                if r["min_v1"] is not None and r["low_bound_mm"] is not None and r["low_bound_mm"] - a.margin < r["min_v1"]:
                    lo_new = math.floor(round((r["low_bound_mm"] - a.margin) * 100.0, 6)) / 100.0
                if r["max_v1"] is not None and r["high_bound_mm"] is not None and r["high_bound_mm"] + a.margin > r["max_v1"]:
                    hi_new = ceil01(r["high_bound_mm"] + a.margin)
                if lo_new is None and hi_new is None:
                    r["add_mm"] = 0.0
                    continue
                r["add_mm"] = round(max(r["min_v1"] - lo_new if lo_new is not None else 0.0,
                                        hi_new - r["max_v1"] if hi_new is not None else 0.0), 4)
                if lo_new is not None:
                    r["min_new"] = lo_new
                    blk, k1 = set_value(blk, "length", "min", lo_new)
                    k += k1
                if hi_new is not None:
                    r["max_new"] = hi_new
                    blk, k2 = set_value(blk, "length", "max", hi_new)
                    k += k2
            if not k:
                raise SystemExit("%s: could not patch rule %s" % (s, n))
            out.append(text[last:st])
            out.append(blk)
            last = e
            changed[n] = r["add_mm"]
        out.append(text[last:])
        new_text = "".join(out)
        hdr = ("# fromTo stability patch (%s, constraints\\fromto_stability.py): rules widened by KiCad's run-to-run "
               "spread over %d DRC runs + %.2f mm margin: %s\n" % (time.strftime("%Y-%m-%d"), len(m["runs"]), a.margin,
                                                                 ", ".join("%s +%.2f mm" % kv for kv in changed.items()) or "none"))
        hp = os.path.join(cd, "hard.kicad_dru")
        old = open(hp, encoding="utf-8").read() if os.path.exists(hp) else None
        if a.dry:
            for n2, r2 in sorted(an.items()):
                if r2["type"] == "skew":
                    print("%-38s %-16s tol %6.2f max %8.4f bound %8.4f (%s, spread %.4f) add %.2f -> %s" % (
                        s, n2, r2["tol_v1"], r2["max_skew_mm"], r2["bound_mm"], r2["bound_net"], r2["spread_mm"],
                        r2.get("add_mm", 0), r2.get("tol_new", "same")))
                else:
                    print("%-38s %-16s window %s-%s bounds %s-%s add %.2f -> %s-%s" % (
                        s, n2[:16], r2["min_v1"], r2["max_v1"], r2["low_bound_mm"], r2["high_bound_mm"], r2.get("add_mm", 0),
                        r2.get("min_new", "same"), r2.get("max_new", "same")))
            print("   file would %s" % ("change" if old != hdr + new_text else "stay"))
            continue
        if old != hdr + new_text:  # unchanged files keep their time stamp (the judge's human cache key)
            with open(hp, "w", encoding="utf-8") as f:
                f.write(hdr + new_text)
        # the patched file must parse to the same rules, names and conditions
        a_r, b_r = H.parse_dru(text), H.parse_dru(new_text)
        assert [(r["name"], r["condition"]) for r in a_r] == [(r["name"], r["condition"]) for r in b_r], s
        summary[s] = an
        log(s, "widened", changed or "none")
    if a.dry:
        return
    with open(os.path.join(WORK, "fromto.json"), "w", encoding="utf-8") as f:
        json.dump({"margin_mm": a.margin, "boards": summary}, f, indent=1)


MD = os.path.join(ROOT, "hardtier", "CONSTRAINTS.md")
MD_HEAD = "## 2026-11-14: fromTo stability patch"


def cmd_md(a):
    """Append (or replace) the dated section in hardtier\\CONSTRAINTS.md from fromto.json + the pos control."""
    fj = json.load(open(os.path.join(WORK, "fromto.json"), encoding="utf-8"))
    L = [MD_HEAD, ""]
    w = L.append
    nb = len(fj["boards"])
    nr = sum(len(v) for v in fj["boards"].values())
    nw = sum(1 for v in fj["boards"].values() for r in v.values() if r.get("add_mm"))
    w("KiCad 9.0.8 does not measure `A.fromTo()` paths the same way twice: on identical files the reported path "
      "lengths move between DRC runs, so a tolerance read from one probe run (Method 4: human rounded up by "
      "0.01 mm) can sit inside KiCad's own spread, and the judged human board then fails c4 in some runs and not in "
      "others (results\\JUDGE_HARD.md, Findings).")
    w("")
    w("Procedure (`constraints\\fromto_stability.py`): for each of the %d boards whose `hard.kicad_dru` has rules with "
      "`A.fromTo()` (%d rules), a probe copy of the rule file opens only those rules (skew max 0; length min 9999 mm / "
      "max 99999 mm; conditions and order unchanged, so every net keeps its winning rule), and kicad-cli DRC runs "
      "%s times on one copy of `ref_refill.kicad_pcb` with its `.kicad_pro`. Per run, rule and net: KiCad's |skew| "
      "(skew rules) or length (length rules). KiCad picks one of a few from-to paths per run, so one net's value "
      "jumps between a few levels (H19 /FPGA-DDR3L/LDM: 2.64, 3.26, 4.48 mm skew in 5 runs) while the group's worst "
      "net can stay put; the spread is therefore taken per net. For each net that moves, spread = its max - min over "
      "the runs and bound = its max + its spread (skew) or min - spread / max + spread (length). A rule is widened "
      "only when a bound + %.2f mm margin passes its tolerance; the new value is that bound + margin, rounded "
      "outward to 0.01 mm. Added = new - old. Nothing else changes; the patched file is checked to parse to the same "
      "rule names and conditions. The old file is kept as `<board>\\constraints\\hard_v1.kicad_dru`, and the new "
      "`hard.kicad_dru` starts with a `# fromTo stability patch` comment line naming each widened rule and the mm "
      "added. Rules widened: %d of %d. Data: `C:\\Users\\notin\\pcb-route-data\\runs\\judge_hard\\fromto\\` "
      "(`<slug>\\measure.json`, `measure_judged.json`, `fromto.json`)."
      % (nb, nr, a.runs_label or "5", fj["margin_mm"], nw, nr))
    w("")
    w("First round (11-14 07:10) widened by the spread of the group's worst |skew| per run instead. The positive "
      "control then still hit H20 HT_mem02_ca in 1 of 3 runs (DDR3_CLK+ skew 6.0909 mm against 6.03: in the 5 probe "
      "runs the worst net, DDR3_CLK-, stayed at 6.0052 while CLK+ moved 5.79-5.90). That is why the spread is now "
      "per net.")
    w("")
    jud = sorted(s for s, v in fj["boards"].items() if any((r.get("sources") or {}).get("judged") for r in v.values()))
    if jud:
        w("Second round: the positive control below runs the DRC 3 times on the judge's copy of the board "
          "(`ref_refill` refilled once more by the judge and saved). Where a fromTo rule still hit in some of those "
          "runs (%s), the same probe ran 5 more times on that judged copy, and those runs are pooled with the "
          "ref_refill runs before the spread is taken (column `runs`: ref + judged)." % ", ".join(jud))
        w("")
    w("| board | rule | type | runs | v1 tolerance mm | worst |skew| per run mm (min - max) | largest per-net spread mm | bound mm (net) | added mm | new tolerance mm |")
    w("|---|---|---|---|---|---|---|---|---|---|")
    for s in sorted(fj["boards"]):
        for n, r in sorted(fj["boards"][s].items()):
            src = r.get("sources") or {"ref": r.get("runs")}
            runs = "%d" % src.get("ref", 0) + (" + %d" % src["judged"] if src.get("judged") else "")
            add = "%.2f" % r["add_mm"] if r.get("add_mm") else "0"
            if r["type"] == "skew":
                wv = r["worst_skew_per_run"]
                w("| %s | %s | skew | %s | %.2f | %.4f - %.4f | %.4f | %s | %s | %s |" % (
                    s, n, runs, r["tol_v1"], min(wv), max(wv), r.get("max_net_spread_mm", r["spread_mm"]),
                    ("%.4f (%s)" % (r["bound_mm"], r["bound_net"])) if r.get("bound_net") else "no net moved", add,
                    "%.2f" % r["tol_new"] if "tol_new" in r else "unchanged"))
            else:
                v1 = "%s - %s" % (r.get("min_v1"), r.get("max_v1"))
                new = "%s - %s" % (r.get("min_new", r.get("min_v1")), r.get("max_new", r.get("max_v1"))) \
                    if r.get("add_mm") else "unchanged"
                if not r["nets_reported"]:
                    seen, bnd = "no net (a later rule wins for every net)", "-"
                else:
                    seen = "%d nets" % r["nets_reported"]
                    bnd = ("%s - %s" % (r.get("low_bound_mm"), r.get("high_bound_mm"))) if r.get("low_bound_mm") is not None \
                        else "no net moved"
                w("| %s | %s | length window | %s | %s | %s | %.4f (%s) | %s | %s | %s |" % (
                    s, n, runs, v1, seen, r["spread_mm"], r.get("len_spread_net") or "-", bnd, add, new))
    w("")
    pp = os.path.join(os.path.dirname(WORK), "pos", "pos.jsonl")
    pos = {}
    if os.path.exists(pp):
        for line in open(pp, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                ver = int(str(r.get("judge") or "v0").rsplit("v", 1)[-1] or 0)
                if (ver >= 4 and "error" not in r) or a.any_pos:
                    pos[r["slug"]] = r
    if pos:
        ft = sorted(fj["boards"])
        c4ok = [s for s, r in pos.items() if r.get("c4") is True]
        w("Positive control with the patched rules (`tools\\judge_hard_runs.py pos --redo`, judge v4, every DRC of a "
          "fromTo board run 3 times on each side): the human `ref_refill` judged against itself is c4 = pass on "
          "%d of %d boards%s." % (len(c4ok), len(pos), "" if len(c4ok) == len(pos) else
                                  " (not pass: %s)" % ", ".join("%s %s" % (s, pos[s].get("c4")) for s in sorted(pos)
                                                               if s not in c4ok)))
        w("")
        w("| board (fromTo rules) | c4 | DRC runs | c4 hits per run | unstable hits |")
        w("|---|---|---|---|---|")
        for s in ft:
            r = pos.get(s)
            if not r:
                w("| %s | not run |  |  |  |" % s)
                continue
            w("| %s | %s | %s | %s | %s |" % (s, r.get("c4"), r.get("c4_runs"), r.get("c4_hits_per_run"),
                                            len(r.get("c4_unstable") or []) or "none"))
        w("")
    text = open(MD, encoding="utf-8").read()
    i = text.find(MD_HEAD)
    if i >= 0:
        j = text.find("\n## ", i + len(MD_HEAD))
        text = text[:i] + text[j + 1:] if j >= 0 else text[:i]
    text = text.rstrip("\n") + "\n\n" + "\n".join(L).rstrip("\n") + "\n"
    with open(MD, "w", encoding="utf-8") as f:
        f.write(text)
    print("wrote section", len(L), "lines to", MD)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("measure", "patch", "md"))
    ap.add_argument("--runs-label", default=None)
    ap.add_argument("--any-pos", action="store_true", help="md: use pos rows of any judge version")
    ap.add_argument("--dry", action="store_true", help="patch: print the new values, write nothing")
    ap.add_argument("--source", choices=("ref", "judged"), default="ref",
                    help="measure: ref_refill (default) or the positive control's judged copy")
    ap.add_argument("--only")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--margin", type=float, default=0.05)
    a = ap.parse_args()
    {"measure": cmd_measure, "patch": cmd_patch, "md": cmd_md}[a.cmd](a)


if __name__ == "__main__":
    main()
