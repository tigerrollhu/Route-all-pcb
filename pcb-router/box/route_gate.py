"""Route-file gate between two box sets of the same queue (owner: G): REVIEW_BACKSTOP step 2's gate (coordinator 11-15)
and the PCBR_ROLES landing test (LAYERS_MERGED.md 1.8).

  python3 route_gate.py <ref set dir> <new set dir> <out dir> [--label NAME]

Per board (the union of both sets' rows.jsonl):
  - every router route file of the board dir (*.routes, human*.routes excepted: detail = S3, opt = S5, others S6) is
    compared after the `same` filter of tools/leak_test.py: the SOURCE line (the board.pcbr hash) and STAT lines whose
    key names a time (seconds, wall, batch_makespan*, batch_critical*) dropped, time tokens inside STAT values -> T,
    the two set dirs -> <SET>. A file present on one side only is "missing";
  - the row verdict by the judge's bench.evaluate_row of --code (c1, c2 with the fab-floor types, c3, c5, all4) and
    pass (= (a), tools/l0_table.ok of --code: all4 and no own-failure kind; a backstop row is scored like any other,
    JUDGE_MERGED.md X5); a row's own all4 / c2_drc_clean fields are not read;
  - BACKSTOP: the row flags s3_backstop / s5_backstop, run_set's backstop column, or STAT backstop != 0 in a route file.
    A board with BACKSTOP on either side is "BACKSTOP": never identical, listed with the side and stage.
Verdicts: identical (every route file and every verdict field equal, no BACKSTOP), MOVED (a route file or a verdict
differs; the first differing file, line and both lines are given), BACKSTOP, missing (no row or no route file on a side).
Writes <out>/GATE_<label>.json and GATE_<label>.md; exit 0 only when every board is identical.
"""
import argparse
import json
import os
import re
import sys

STAT_TIME = re.compile(r"^STAT (\S*(seconds|wall)\S*|batch_makespan\S*|batch_critical\S*)( |$)")
TIME_TOK = re.compile(r"\b(seconds|secs|t|t_\w+|wall|wall_s|time|time_s|elapsed|ms)=-?\d+(?:\.\d+)?(?:e-?\d+)?")
STAGE = {"detail": "S3", "opt": "S5"}


def rows(d):
    out = {}
    p = os.path.join(d, "rows.jsonl")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    out[r["id"]] = r
    return out


def route_files(wd):
    try:
        return sorted(n for n in os.listdir(wd) if n.endswith(".routes") and not n.startswith("human"))
    except OSError:
        return []


def norm_routes(path, subs):
    with open(path, "rb") as f:
        t = f.read().decode("utf-8", "replace")
    for a, b in subs:
        t = t.replace(a, b)
    return [TIME_TOK.sub(lambda m: m.group(1) + "=T", ln) if ln.startswith("STAT ") else ln
            for ln in t.split("\n") if not (ln.startswith("SOURCE ") or STAT_TIME.match(ln))]


def stat_backstop(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            if ln.startswith("STAT backstop "):
                v = ln.split()
                return len(v) > 2 and v[2] not in ("0", "0.0")
    return False


def backstop(r, wd):
    s = set((r or {}).get("backstop") or [])
    if (r or {}).get("s3_backstop"):
        s.add("S3")
    if (r or {}).get("s5_backstop"):
        s.add("S5")
    for n in route_files(wd):
        if stat_backstop(os.path.join(wd, n)):
            s.add(STAGE.get(n[:-7], n[:-7]))
    return sorted(s)


L0 = None      # tools/l0_table.py of --code: the one definition of (a)
BENCH = None   # bench.py of --code: evaluate_row is the judge's verdict (criterion 2 with the fab-floor types)


def verdicts(r, wd):
    """c1 / c2 / c3 / c5 / all4 by the judge's bench.evaluate_row (a row's own all4 / c2_drc_clean fields predate
    criterion 2's fab-floor types)"""
    if not r:
        return {}
    e = BENCH.evaluate_row(r, human=BENCH.human_stats(wd) or {})
    return {k: bool(e.get(k)) for k in ("c1", "c2", "c3", "c5", "all4")}


def passed(r, bs, v):
    """(a) by the one definition (tools/l0_table.py of --code, JUDGE_MERGED 4.1, X5): all4 and no own-failure kind.
    s (the backstop stages) no longer fails the row; it is reported."""
    return bool(r) and bool(v.get("all4")) and not L0.own_failure(r)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("ref")
    ap.add_argument("new")
    ap.add_argument("out")
    ap.add_argument("--label", default="gate")
    ap.add_argument("--code", help="code package whose router/py/bench.py judges both sides (default: the new set's "
                                   "set.json code)")
    ap.add_argument("--ids", help="only these boards (one id per line): a rerun set against a full set")
    a = ap.parse_args(argv)
    want = None
    if a.ids:
        with open(a.ids, encoding="utf-8") as f:
            want = {x.strip() for x in f if x.strip()}
    ref, new = os.path.abspath(a.ref), os.path.abspath(a.new)
    global BENCH
    code = a.code
    if not code:
        with open(os.path.join(new, "set.json"), encoding="utf-8") as f:
            code = json.load(f)["code"]
    sys.path.insert(0, os.path.join(code, "router", "py"))
    import bench as _bench
    BENCH = _bench
    global L0
    sys.path.insert(0, os.path.join(code, "tools"))
    import l0_table as _l0   # the one definition of (a) (JUDGE_MERGED 4.1)
    L0 = _l0
    subs = [(ref, "<SET>"), (new, "<SET>")]
    RA, RB = rows(ref), rows(new)
    res, count = {}, {"identical": 0, "MOVED": 0, "BACKSTOP": 0, "missing": 0}
    flags = {"ref": {"S3": 0, "S5": 0}, "new": {"S3": 0, "S5": 0}}
    for bid in sorted(i for i in set(RA) | set(RB) if want is None or i in want):
        wa, wb = os.path.join(ref, "boards", bid), os.path.join(new, "boards", bid)
        ra, rb = RA.get(bid), RB.get(bid)
        ba, bb = backstop(ra, wa), backstop(rb, wb)
        for side, bs in (("ref", ba), ("new", bb)):
            for s in bs:
                if s in flags[side]:
                    flags[side][s] += 1
        e = {"backstop": {"ref": ba, "new": bb}}
        fa, fb = route_files(wa), route_files(wb)
        e["files"] = sorted(set(fa) | set(fb))
        diffs, miss = [], [n + " only in " + ("ref" if n in fa else "new") for n in e["files"] if (n in fa) != (n in fb)]
        for n in e["files"]:
            if n in fa and n in fb:
                la, lb = norm_routes(os.path.join(wa, n), subs), norm_routes(os.path.join(wb, n), subs)
                if la != lb:
                    k = next((i for i, (x, y) in enumerate(zip(la, lb)) if x != y), min(len(la), len(lb)))
                    diffs.append({"file": n, "line_after_filter": k + 1, "ref": (la[k] if k < len(la) else "(end)")[:200],
                                  "new": (lb[k] if k < len(lb) else "(end)")[:200], "lines": [len(la), len(lb)]})
        pa_, pb_ = os.path.join(wa, "board.pcbr"), os.path.join(wb, "board.pcbr")
        if os.path.exists(pa_) and os.path.exists(pb_):
            with open(pa_, "rb") as f1, open(pb_, "rb") as f2:
                e["board_pcbr_raw_identical"] = f1.read() == f2.read()
        else:
            e["board_pcbr_raw_identical"] = None
        va, vb = verdicts(ra, wa), verdicts(rb, wb)
        vd = {k: [va.get(k), vb.get(k)] for k in ("c1", "c2", "c3", "c5", "all4") if va.get(k) != vb.get(k)}
        pa, pb = passed(ra, ba, va), passed(rb, bb, vb)
        if pa != pb:
            vd["pass"] = [pa, pb]
        e.update({"differing_files": diffs, "missing": miss, "verdict_changes": vd})
        if not ra or not rb or not (fa or fb):
            v = "missing"
        elif ba or bb:
            v = "BACKSTOP"
        elif diffs or miss or vd:
            v = "MOVED"
        else:
            v = "identical"
        e["verdict"] = v
        count[v] += 1
        res[bid] = e
    n = len(res)
    out = {"label": a.label, "ref": ref, "new": new, "boards": n, "count": count, "flags": flags,
           "moved": sorted(b for b, e in res.items() if e["verdict"] == "MOVED"),
           "backstop": sorted(b for b, e in res.items() if e["verdict"] == "BACKSTOP"),
           "missing": sorted(b for b, e in res.items() if e["verdict"] == "missing"),
           "verdict_changed": sorted(b for b, e in res.items() if e["verdict_changes"]),
           "board_pcbr": {"raw_identical": sum(e["board_pcbr_raw_identical"] is True for e in res.values()),
                          "differs": sorted(b for b, e in res.items() if e["board_pcbr_raw_identical"] is False),
                          "missing": sum(e["board_pcbr_raw_identical"] is None for e in res.values())},
           "per_board": res}
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "GATE_%s.json" % a.label), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    md = ["# Route gate %s" % a.label, "", "ref: %s" % ref, "new: %s" % new, "",
          "Every router .routes file per board after the `same` filter (SOURCE and time STAT lines dropped, time tokens "
          "-> T, set dirs -> <SET>); row verdicts all4 / c1 / c2 / c3 / c5 / pass; BACKSTOP = row flag or STAT backstop "
          "!= 0 on either side (never identical).", "",
          "Boards %d: identical %d, MOVED %d, BACKSTOP %d, missing %d. Verdict changed on %d. Flags (rows with S3 / S5 "
          "backstop): ref %s, new %s." % (n, count["identical"], count["MOVED"], count["BACKSTOP"], count["missing"],
                                          len(out["verdict_changed"]), json.dumps(flags["ref"]), json.dumps(flags["new"])),
          "board.pcbr (S0, reported, not part of the verdict): raw identical %d, differs %d%s, missing %d." % (
              out["board_pcbr"]["raw_identical"], len(out["board_pcbr"]["differs"]),
              (" (" + ", ".join(x[:4] for x in out["board_pcbr"]["differs"][:40]) + ")") if out["board_pcbr"]["differs"] else "",
              out["board_pcbr"]["missing"]), ""]
    for b in out["moved"] + out["backstop"] + out["missing"]:
        e = res[b]
        d = e["differing_files"][0] if e["differing_files"] else None
        md.append("- %s: %s%s%s%s" % (b, e["verdict"],
                                      (", %s line %d: `%s` vs `%s`" % (d["file"], d["line_after_filter"], d["ref"], d["new"])) if d else "",
                                      (", missing: " + "; ".join(e["missing"])) if e["missing"] else "",
                                      (", verdict: " + json.dumps(e["verdict_changes"])) if e["verdict_changes"] else "")
                  + ((", backstop: " + json.dumps(e["backstop"])) if e["verdict"] == "BACKSTOP" else ""))
    with open(os.path.join(a.out, "GATE_%s.md" % a.label), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:12]))
    return 0 if count["identical"] == n and n else 1


if __name__ == "__main__":
    raise SystemExit(main())
