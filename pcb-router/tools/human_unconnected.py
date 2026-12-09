"""The human boards' own unconnected items (venv python; one KiCad process at a time).

  python human_unconnected.py [SLUG ..] [--route [--relaxed]]   default: every board whose judged human copy has
  unconnected items
  --route: candidates are paths found by tools\\gridroute_k.py (grid search with through vias, per KiCad pair:
  between the two items' clusters), written to runs\\judge_hard\\unconnected\\<slug>_route\\
  --relaxed: the router ignores the board's custom clearance rules (net-class clearances only), written to
  <slug>_route_relaxed\\. A candidate whose only DRC errors are clearance errors under custom rules that the
  human copy itself breaks is routable "at the human's practice".

Per board: tools\\human_unconnected_k.py on the judge's human copy (runs\\judge_hard\\human_cache\\<slug>), then
KiCad DRC (harness\\evaluate.py run_drc, same .kicad_pro + hard.kicad_dru) on the copy with one candidate
connection per unconnected pair. A pair is routable (proven) when its candidate has no error of its own and the
pair is gone from the unconnected list. Writes runs\\judge_hard\\unconnected\\<slug>\\analysis.json and
unconnected.jsonl (one line per board).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "harness"))
import judge_hard as J  # noqa: E402
import evaluate  # noqa: E402
from kicad_env import KICAD_PY, kicad_env  # noqa: E402

WORK = os.path.join(J.DATA, "runs", "judge_hard", "unconnected")
SIDE = os.path.join(ROOT, "tools", "human_unconnected_k.py")


def keepout_block(r):
    """Reasons why a pair cannot be routed by the board's own rule areas: an item (not a zone) that sits in
    keepouts forbidding tracks on every one of its copper layers cannot be left by any track."""
    out = []
    for d_ in r.get("items") or []:
        if d_.get("kind") == "zone":
            continue
        kos = [k for e in r.get("keepouts", []) for k in e.get(d_.get("name"), [])]
        banned = set(l for k in kos if k.get("tracks") for l in k.get("layers", []))
        if d_.get("layers") and set(d_["layers"]) <= banned:
            out.append("%s lies in keepouts that forbid tracks on all its layers (%s)" % (
                d_["name"], ", ".join(sorted(set(k.get("name") or "unnamed" for k in kos if k.get("tracks"))))))
    return out


RULE_RX = re.compile(r"(?:规则|rule) '([^']+)'")


def rule_of(v):
    m = RULE_RX.search(v.get("description") or "")
    return m.group(1) if m else None


def analyse(slug, route=False, relaxed=False):
    cd = os.path.join(J.CACHE, slug)
    wd = os.path.join(WORK, slug + ("_route" if route else "") + ("_relaxed" if relaxed else ""))
    os.makedirs(wd, exist_ok=True)
    cand = os.path.join(wd, "cand.kicad_pcb")
    shutil.copy(os.path.join(cd, "human.kicad_pro"), os.path.join(wd, "cand.kicad_pro"))
    shutil.copy(os.path.join(cd, "human.kicad_dru"), os.path.join(wd, "cand.kicad_dru"))
    out = os.path.join(wd, "rows.json")
    src = os.path.join(cd, "human.kicad_pcb")
    tmp_src = None
    if not os.path.exists(src):  # the cache keeps no board copy (C: space): the same file from the K9 set
        tmp_src = os.path.join(wd, "src.kicad_pcb")
        shutil.copy(os.path.join(J.K9, slug, "ref_refill.kicad_pcb"), tmp_src)
        shutil.copy(os.path.join(cd, "human.kicad_pro"), os.path.join(wd, "src.kicad_pro"))
        shutil.copy(os.path.join(cd, "human.kicad_dru"), os.path.join(wd, "src.kicad_dru"))
        src = tmp_src
    env = kicad_env()
    if relaxed:
        env = dict(env, GR_NO_RULE_CLEARANCE="1")
    with open(os.path.join(wd, "k.stderr.txt"), "w", encoding="utf-8", errors="replace") as fe:
        p = subprocess.run([KICAD_PY, SIDE, src, os.path.join(cd, "drc", "drc.json"),
                            os.path.join(J.K9, slug, "drc.json"), cand, out] + (["--route"] if route else []),
                           stdout=subprocess.PIPE, stderr=fe, env=env, encoding="utf-8", errors="replace",
                           timeout=7200)
    if p.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("analysis failed rc=%s: %s" % (p.returncode, open(os.path.join(wd, "k.stderr.txt"),
                                                                           encoding="utf-8", errors="replace").read()[-600:]))
    data = json.load(open(out, encoding="utf-8"))
    d = evaluate.run_drc(cand, workdir=os.path.join(wd, "drc"))
    rep = json.load(open(d["report"], encoding="utf-8"))

    def errs_by_uuid(rp):
        res = {}
        for v in rp.get("violations", []):
            if v.get("severity") != "error":
                continue
            its = [it.get("uuid") for it in v.get("items", [])]
            for u in its:
                res.setdefault(u, []).append((v.get("type"), tuple(sorted(x for x in its if x != u)), rule_of(v)))
        return res

    viol_by_uuid = errs_by_uuid(rep)
    human_rep = json.load(open(os.path.join(J.CACHE, slug, "drc", "drc.json"), encoding="utf-8"))
    before = {u: [(t, o) for t, o, _ in vs] for u, vs in errs_by_uuid(human_rep).items()}
    # custom rules the human copy itself breaks (error severity), by rule name
    human_breaks = Counter(rule_of(v) for v in human_rep.get("violations", []) if v.get("severity") == "error"
                           and rule_of(v))
    cand_uuids = {}  # part uuid -> its group (the net with --route, where pairs of one net share the net's routes)
    for r in data["rows"]:
        c = r.get("candidate") or {}
        for prt in c.get("parts", []):
            cand_uuids[prt["uuid"]] = c.get("group", r["i"])
    key_of = lambda u: tuple(sorted(it.get("uuid", "") for it in u.get("items", [])))  # noqa: E731
    after_n = Counter(key_of(u) for u in rep.get("unconnected_items", []))
    before_n = Counter(tuple(r.get("key") or sorted(r.get("uuids", []))) for r in data["rows"])
    for r in data["rows"]:
        c = r.get("candidate")
        key = tuple(r.get("key") or sorted(r.get("uuids", [])))
        r["open_after_candidates"] = after_n[key] > 0
        r["same_items_open"] = "%d of %d" % (after_n[key], before_n[key])
        hard_block = [x for x in r.get("reasons", []) if "outside the board outline" in x or "net-tie" in x]
        hard_block += keepout_block(r)
        hard_block += [x[x.index("enclosed:"):] for x in r.get("reasons", []) if x.startswith("router:") and "enclosed:" in x]
        if hard_block:
            r["routable"] = "no"
            r["why"] = "; ".join(hard_block)
        elif not c:
            r["routable"] = "not tested"
            r["why"] = "; ".join(r.get("reasons", [])) or "no candidate"
        else:
            errs = set()
            inter = set()
            rules = Counter()
            grp = c.get("group", r["i"])
            for prt in c["parts"]:
                old = set(before.get(prt["uuid"], [])) if prt["kind"] == "via_to_through" else set()
                for typ, others, rule in viol_by_uuid.get(prt["uuid"], []):
                    if (typ, others) in old:
                        continue
                    errs.add(typ)
                    rules["%s/%s" % (typ, rule or "-")] += 1
                    if any(cand_uuids.get(o, grp) != grp for o in others):
                        inter.add(typ)
            c["errors"] = sorted(errs)
            c["error_rules"] = dict(rules)
            c["errors_with_other_candidates"] = sorted(inter)
            # every error is a custom clearance rule that the human copy itself breaks
            practice = bool(rules) and all(k.startswith("clearance/") and human_breaks.get(k.split("/", 1)[1], 0) > 0
                                           for k in rules)
            if c.get("group") is not None and len(c["parts"]) > 2:
                tl = [p for p in c["parts"] if p["kind"] == "track"]
                what = "routed: %d tracks (%.3f mm, %s) + %d through vias" % (
                    len(tl), sum(p["len_mm"] for p in tl), ",".join(sorted(set(p["layer"] for p in tl))),
                    sum(1 for p in c["parts"] if p["kind"] == "via"))
            else:
                what = " + ".join(("%s on %s %.3f mm" % (p["kind"], p["layer"], p["len_mm"])) if p["kind"] == "track" else
                                  ("blind/micro via %s -> through" % p.get("was", "")) if p["kind"] == "via_to_through" else
                                  "through via" for p in c["parts"])
            if not errs and not r["open_after_candidates"]:
                r["routable"] = "yes"
                r["why"] = "%s: legal, and the pair closes" % what
            elif practice and not r["open_after_candidates"]:
                r["routable"] = "at the human's practice"
                r["why"] = "%s: the pair closes; its only errors are clearance under rule %s, which the human copy " \
                           "itself breaks %s times" % (what, ", ".join(sorted(set(k.split("/", 1)[1] for k in rules))),
                                                       "/".join(str(human_breaks[k.split("/", 1)[1]]) for k in sorted(rules)))
            else:
                r["routable"] = "not proven"
                r["why"] = "%s: %s%s" % (what, ", ".join(sorted(errs)) or "no error of its own",
                                         "" if not r["open_after_candidates"] else
                                         "; still open (%s pairs of these items)" % r["same_items_open"])
        r["cause"] = ("source board (open with the saved fill too)" if r.get("in_saved_fill")
                      else "K9 refill (the saved source fill joins them)")
    # what the saved (source) fill costs under the same K9 rules: errors on zone items, saved fill vs K9 refill
    def zone_errs(p):
        c = Counter()
        rp = json.load(open(p, encoding="utf-8"))
        for v in rp.get("violations", []):
            if v.get("severity") == "error" and any(
                    ("填充区" in it.get("description", "") or "Zone" in it.get("description", "")) for it in v.get("items", [])):
                c[v.get("type")] += 1
        return dict(c)
    data["zone_errors_saved_fill"] = zone_errs(os.path.join(J.K9, slug, "drc.json"))
    data["zone_errors_refill"] = zone_errs(os.path.join(J.CACHE, slug, "drc", "drc.json"))
    data["drc_unconnected_after_candidates"] = len(rep.get("unconnected_items", []))
    data["drc_s"] = d.get("drc_s")
    json.dump(data, open(os.path.join(wd, "analysis.json"), "w", encoding="utf-8"), indent=1)
    for name in ("cand.kicad_pcb", "cand.kicad_prl", "src.kicad_pcb", "src.kicad_prl", "src.kicad_pro", "src.kicad_dru"):
        q = os.path.join(wd, name)
        if os.path.exists(q):
            os.remove(q)
    return data


def main():
    route = "--route" in sys.argv[1:]
    relaxed = "--relaxed" in sys.argv[1:]
    if relaxed and not route:
        raise SystemExit("--relaxed needs --route")
    slugs = [J.resolve_slug(s) for s in sys.argv[1:] if not s.startswith("--")]
    if not slugs:
        for s in sorted(os.listdir(J.CACHE)):
            hj = os.path.join(J.CACHE, s, "human.json")
            if os.path.exists(hj) and json.load(open(hj, encoding="utf-8"))["drc"]["unconnected"] > 0:
                slugs.append(s)
    os.makedirs(WORK, exist_ok=True)
    for s in slugs:
        t = time.time()
        try:
            data = analyse(s, route=route, relaxed=relaxed)
            rows = data["rows"]
            line = {"slug": s, "route": route, "relaxed": relaxed, "pairs": len(rows),
                    "nets": {n: {k: v[k] for k in ("clusters", "kicad_unconnected", "cluster_check")}
                             for n, v in (data.get("nets") or {}).items()},
                    "routable": {k: sum(1 for r in rows if r.get("routable") == k)
                                 for k in ("yes", "at the human's practice", "not proven", "not tested", "no")},
                    "cause": {k: sum(1 for r in rows if r.get("cause") == k) for k in set(r.get("cause") for r in rows)},
                    "unconnected_after_candidates": data["drc_unconnected_after_candidates"], "s": round(time.time() - t, 1)}
        except Exception as e:  # noqa: BLE001
            line = {"slug": s, "error": repr(e)[:600]}
        with open(os.path.join(WORK, "unconnected.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
        print(json.dumps(line), flush=True)


if __name__ == "__main__":
    main()
