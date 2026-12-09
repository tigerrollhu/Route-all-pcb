"""Equivalence test for judge_hard --fromto-false (venv python; one KiCad process at a time).

  python fromto_false_test.py run <slug> <side> <board.kicad_pcb> [--control] [--rewritten-only]
  python fromto_false_test.py report
  python fromto_false_test.py recheck      re-judge the saved reports of every case with the current verdict()
  python fromto_false_test.py compare <orig drc.json> <rewritten drc.json> [<second orig drc.json>]

One case = one board version (side = human | ours): a copy of the board with ref_refill.kicad_pro; the KiCad
side (tools\\fromto_paths_k.py) checks every A.fromTo() pair of hard.kicad_dru on THIS board; the rule file is
rewritten as the judge does (judge_hard.rewrite_fromto: impossible terms -> 0); kicad-cli DRC (harness
evaluate.run_drc, the judge's flags) runs once with the original file and once with the rewritten one. The two
reports must hold the same violations, compared as multisets of (type, severity, sorted item uuids), and the
same number of unconnected entries per net. Which item pair KiCad names for an unconnected edge varies from
run to run (H22: 12 of 406 pairs between two runs of the same file), so pairs are counted but not required
equal. --control: when they differ, the original file is run a second time; the rewrite passes if it agrees
with that second run, or if every violation key where it differs also changes between the two original runs
(KiCad's own run-to-run noise; H22: J5's malformed_courtyard is reported 1, 2 or 3 times per run).
If nothing is rewritten the second DRC is skipped (the file is the original).
The boards are used as they are (no refill): pass judged copies (judge.kicad_pcb) or ref_refill.
Rows: C:\\Users\\notin\\pcb-route-data\\runs\\judge_hard\\fromto_false\\equiv.jsonl.
"""
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "harness"))
import judge_hard as J  # noqa: E402
import evaluate  # noqa: E402
from kicad_env import KICAD_PY, kicad_env  # noqa: E402

WORK = os.path.join(J.DATA, "runs", "judge_hard", "fromto_false")
FT_K = os.path.join(ROOT, "tools", "fromto_paths_k.py")


NET_RE = re.compile(r"\[(.*)\]")


def _net(desc):
    m = NET_RE.search(desc or "")
    return m.group(1) if m else ""


def keys(rep):
    """v: multiset of violations as (type, severity, sorted item uuids); up: multiset of unconnected entries as
    sorted item uuids; un: unconnected entries per net (the net in the first item's description)."""
    v = collections.Counter((x.get("type"), x.get("severity"), tuple(sorted(it.get("uuid", "") for it in x.get("items", []))))
                            for x in rep.get("violations", []))
    up = collections.Counter(tuple(sorted(it.get("uuid", "") for it in x.get("items", []))) for x in rep.get("unconnected_items", []))
    un = collections.Counter(_net((x.get("items") or [{}])[0].get("description")) for x in rep.get("unconnected_items", []))
    return {"v": v, "up": up, "un": un}


def diff(a, b):
    """Differences of two reports: violations only in a / only in b, by type (multisets of type + uuids);
    the keys behind them (`keys`: present in one report only, or in both with another multiplicity);
    unconnected entries per net only in a / only in b; unconnected item pairs that differ (count)."""
    va = {}
    vb = {}
    for k, n in (a["v"] - b["v"]).items():
        va[k[0]] = va.get(k[0], 0) + n
    for k, n in (b["v"] - a["v"]).items():
        vb[k[0]] = vb.get(k[0], 0) + n
    ks = sorted(set(k for k in set(a["v"]) | set(b["v"]) if a["v"][k] != b["v"][k]))
    return {"viol_only_a": va, "viol_only_b": vb, "unconn_net_only_a": dict(a["un"] - b["un"]),
            "unconn_net_only_b": dict(b["un"] - a["un"]), "unconn_pairs_differ": sum((a["up"] - b["up"]).values()),
            "keys": [[k[0], k[1], list(k[2]), a["v"][k], b["v"][k]] for k in ks]}


def agree(d, noisy=()):
    """Equal violations (type + uuids, with multiplicity) and equal unconnected counts per net. Keys in `noisy`
    (violations whose presence or multiplicity also changes between two runs of the same original file) may
    differ."""
    if d["unconn_net_only_a"] or d["unconn_net_only_b"]:
        return False
    nz = set((k[0], k[1], tuple(k[2])) for k in noisy)
    return all((k[0], k[1], tuple(k[2])) in nz for k in d["keys"])


def verdict(ka, kb, kc=None):
    """ka, kb, kc: keys() of the original run, the rewritten run and (optional) a second original run.
    same = the rewritten run agrees with an original run, or differs only on violation keys that also change
    between the two original runs (KiCad's run-to-run noise), with equal unconnected counts per net."""
    d = diff(ka, kb)
    out = {"orig_vs_rewritten": d, "same": agree(d), "verdict": "same" if agree(d) else "differs"}
    if out["same"] or kc is None:
        return out
    d_ac, d_cb = diff(ka, kc), diff(kc, kb)
    noisy = d_ac["keys"]
    out["orig_vs_orig2"] = d_ac
    out["orig2_vs_rewritten"] = d_cb
    if agree(d_cb):
        out.update(same=True, verdict="same as the second original run (the first original run differs from both)")
    elif agree(d, noisy) and agree(d_cb, noisy) and not (d_ac["unconn_net_only_a"] or d_ac["unconn_net_only_b"]):
        out.update(same=True, verdict="same except KiCad's run-to-run noise (%d violation keys also change between "
                                      "the two original runs)" % len(noisy))
    return out


def saved_keys(wd):
    """keys() of the saved reports of a case dir: orig, false, and orig2 only if newer than orig."""
    out, mt = {}, {}
    for tag in ("orig", "false", "orig2"):
        d = os.path.join(wd, "drc_" + tag)
        fs = [os.path.join(d, f) for f in os.listdir(d) if f.endswith(".json")] if os.path.isdir(d) else []
        if fs:
            mt[tag] = os.path.getmtime(fs[0])
            out[tag] = keys(json.load(open(fs[0], encoding="utf-8")))
    if "orig2" in out and mt["orig2"] < mt.get("orig", 0):
        del out["orig2"]  # from an earlier run of this case
    return out


def cmd_recheck():
    """Re-judge every case from its saved reports with verdict() (the latest equiv.jsonl row of each case
    gets a recheck row appended)."""
    rows = {}
    for l in open(os.path.join(WORK, "equiv.jsonl"), encoding="utf-8"):
        if l.strip():
            r = json.loads(l)
            rows[(r["slug"], r["side"])] = r
    for (s, side), r in sorted(rows.items()):
        if r.get("identical_text"):
            continue
        ks = saved_keys(os.path.join(WORK, "%s_%s" % (s[:2], side)))
        if "orig" not in ks or "false" not in ks:
            continue
        v = verdict(ks["orig"], ks["false"], ks.get("orig2"))
        nr = dict(r, recheck=time.strftime("%Y-%m-%d %H:%M"), **v)
        with open(os.path.join(WORK, "equiv.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(nr) + "\n")
        print("%-40s %-6s %s" % (s, side, v["verdict"]))


def drc(board, wd, tag, text):
    with open(os.path.splitext(board)[0] + ".kicad_dru", "w", encoding="utf-8") as f:
        f.write(text)
    t = time.time()
    d = evaluate.run_drc(board, workdir=os.path.join(wd, "drc_" + tag))
    s = round(time.time() - t, 1)
    rep = json.load(open(d["report"], encoding="utf-8"))
    by = {k: v for k, v in d["by_type"].items()}
    return rep, {"s": s, "violations": len(rep.get("violations", [])), "unconnected": len(rep.get("unconnected_items", [])),
                 "by_type": by}


def cmd_run(slug, side, board, control=False, rewritten_only=False):
    slug = J.resolve_slug(slug)
    kd = os.path.join(J.K9, slug)
    wd = os.path.join(WORK, "%s_%s" % (slug[:2], side))
    os.makedirs(wd, exist_ok=True)
    x = os.path.join(wd, "x.kicad_pcb")
    shutil.copy(board, x)
    shutil.copy(os.path.join(kd, "ref_refill.kicad_pro"), os.path.join(wd, "x.kicad_pro"))
    dru = os.path.join(kd, "constraints", "hard.kicad_dru")
    text = open(dru, encoding="utf-8").read()
    terms = J.fromto_terms(text)
    row = {"slug": slug, "side": side, "board": board, "terms": len(terms), "t": time.strftime("%Y-%m-%d %H:%M")}
    tj = os.path.join(wd, "terms.json")
    json.dump(terms, open(tj, "w", encoding="utf-8"))
    fj = os.path.join(wd, "fromto.json")
    t = time.time()
    with open(os.path.join(wd, "k.stderr.txt"), "w", encoding="utf-8", errors="replace") as fe:
        p = subprocess.run([KICAD_PY, FT_K, x, tj, fj], stdout=subprocess.PIPE, stderr=fe, env=kicad_env(),
                           encoding="utf-8", errors="replace", timeout=3600)
    if p.returncode != 0 or not os.path.exists(fj):
        raise RuntimeError("fromto_paths_k failed rc=%s %s" % (p.returncode, open(os.path.join(wd, "k.stderr.txt"),
                                                                                encoding="utf-8", errors="replace").read()[-600:]))
    ft = json.load(open(fj, encoding="utf-8"))
    row["check_s"] = round(time.time() - t, 1)
    row["check"] = [{k: r.get(k) for k in ("from", "to", "possible", "from_pads", "to_pads",
                                           "from_pads_sharing_a_net_with_to", "qualifying", "error")} for r in ft["terms"]]
    impossible = set((r["from"], r["to"]) for r in ft["terms"] if not r.get("possible", True))
    new_text, changed = J.rewrite_fromto(text, impossible)
    row["rules_rewritten"] = changed
    open(os.path.join(wd, "rewritten.kicad_dru"), "w", encoding="utf-8").write(new_text)
    print(time.strftime("%H:%M:%S"), slug, side, "terms", len(terms), "impossible", len(impossible), "rules rewritten",
          len(changed), flush=True)
    row["identical_text"] = new_text == text
    if rewritten_only and new_text != text:  # the original-DRU half runs elsewhere (G's box, 11-14)
        rep_b, mb = drc(x, wd, "false", new_text)
        print(time.strftime("%H:%M:%S"), "  rewritten DRC", mb["s"], "s", mb["violations"], "violations", flush=True)
        row.update({"rewritten": mb, "rewritten_only": True, "verdict": "rewritten half only",
                    "rewritten_report": [os.path.join(wd, "drc_false", f) for f in os.listdir(os.path.join(wd, "drc_false"))
                                         if f.endswith(".json")]})
    elif new_text == text:  # nothing rewritten on this board: the judge would use the original file as it is
        row.update({"orig": {"s": 0.0, "skipped": "identical rule file"}, "rewritten": {"s": 0.0, "skipped": "identical rule file"},
                    "same": True, "verdict": "nothing rewritten (identical rule file, no DRC needed)"})
        print(time.strftime("%H:%M:%S"), "  rewritten file identical to the original: no DRC", flush=True)
    else:
        rep_a, ma = drc(x, wd, "orig", text)
        print(time.strftime("%H:%M:%S"), "  original DRC", ma["s"], "s", ma["violations"], "violations", flush=True)
        row["orig"] = ma
        rep_b, mb = drc(x, wd, "false", new_text)
        print(time.strftime("%H:%M:%S"), "  rewritten DRC", mb["s"], "s", mb["violations"], "violations", flush=True)
        row["rewritten"] = mb
        ka, kb = keys(rep_a), keys(rep_b)
        kc = None
        if control and not agree(diff(ka, kb)):
            rep_c, mc = drc(x, wd, "orig2", text)
            kc = keys(rep_c)
            row["control_orig2"] = mc
        row.update(verdict(ka, kb, kc))
    for ext in (".kicad_pcb", ".kicad_prl"):
        q = os.path.join(wd, "x" + ext)
        if os.path.exists(q):
            os.remove(q)
    with open(os.path.join(WORK, "equiv.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps({k: row.get(k) for k in ("slug", "side", "rules_rewritten", "same", "verdict", "orig_vs_rewritten")}),
          flush=True)
    return row


def cmd_report():
    rows = {}
    for l in open(os.path.join(WORK, "equiv.jsonl"), encoding="utf-8"):
        if l.strip():
            r = json.loads(l)
            rows[(r["slug"], r["side"])] = r
    for (s, side), r in sorted(rows.items()):
        print("%-40s %-6s rewritten %-3d same %-5s orig %7.1f s  rewritten %7.1f s  %s" % (
            s, side, len(r["rules_rewritten"]), r.get("same"), r.get("orig", {}).get("s", 0.0),
            r.get("rewritten", {}).get("s", 0.0), r.get("verdict", "")))


def main():
    os.makedirs(WORK, exist_ok=True)
    if sys.argv[1] == "run":
        cmd_run(sys.argv[2], sys.argv[3], sys.argv[4], control="--control" in sys.argv,
                rewritten_only="--rewritten-only" in sys.argv)
    elif sys.argv[1] == "report":
        cmd_report()
    elif sys.argv[1] == "recheck":
        cmd_recheck()
    elif sys.argv[1] == "compare":  # compare <orig drc.json> <rewritten drc.json> [<second orig drc.json>]
        ld = lambda p: keys(json.load(open(p, encoding="utf-8")))  # noqa: E731
        kc = ld(sys.argv[4]) if len(sys.argv) > 4 else None
        print(json.dumps(verdict(ld(sys.argv[2]), ld(sys.argv[3]), kc), indent=1))


if __name__ == "__main__":
    main()
