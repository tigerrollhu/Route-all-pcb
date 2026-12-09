"""abj_cmp.py: the judge A/B read-out (owner G; coordinator 11-15). L0's six sets rejudged twice by box/rejudge_l0.py,
once with head (router 05a3269 + judge a8d2baa) and once with dev (the same tree with A's judge_A_1115d.tar over it).

  python3 abj_cmp.py <runs/box> <out dir> --head-code H --dev-code D --head-root HR --dev-root DR --sets S ...

Per set and board: head's verdict by head's bench.evaluate_row on head's rejudged row, dev's verdict by dev's
bench.evaluate_row on dev's row (c1, c2, c3, c5, all4, router_ok where the tree has it; pass = all4 and no BACKSTOP /
crash row); fab_floor_by_type's nonzero types on each side; dev's router_contract_violations; the human's fab checks
on dev's side (human_fab_by_type nonzero = the human fails them; human_impedance_neck, human_via_below_class); and
head's rejudge against the set itself (L0's stored rows, head's bench: the noise check, expected 0 changes).
Flips are matched against the coordinator's expected list (EXPECTED below); every other flip is OFF LIST, a finding.
Writes <out>/ABJ.json and ABJ.md.
"""
import argparse
import collections
import importlib.util
import json
import os
import sys

# coordinator 11-15 (A's expected changes): pass flips head -> dev per PW-679 arm (old / new / newn: the set name's
# ending, L0 or L1), by board number; PW-M sets: no flips expected
EXPECTED_PASS_FLIPS = {"new": {"0199": "C2 fail -> pass (impedance_neck 10 -> 0)",
                               "0589": "fail -> pass (fab_floor_clearance 1 -> 0, KiCad DRC epsilon)"},
                       "newn": {"0589": "fail -> pass (fab_floor_clearance 1 -> 0)"},
                       "old": {"0589": "fail -> pass (fab_floor_clearance 1 -> 0)"}}
STAY_FAILING = {"old": ("0021", "0206")}


def arm_of(s):
    import re
    m = re.search(r"(old|newn|new)$", s)
    return m.group(1) if (m and s.startswith("pw679")) else None


def find_key(x, k):
    if isinstance(x, dict):
        if k in x:
            return x[k]
        for v in x.values():
            r = find_key(v, k)
            if r is not None:
                return r
    elif isinstance(x, list):
        for v in x:
            r = find_key(v, k)
            if r is not None:
                return r
    return None


def fab_inputs(r):
    """fab_floor v5's fab_inputs (landing / pre-landing) wherever the row carries it; None for older judges"""
    return find_key(r, "fab_inputs") if r else None


def judge_report(root, s, bid):
    for p in (os.path.join(root, s, "judge", bid, "ingest_report.json"), os.path.join(root, s, "boards", bid, "ingest_report.json")):
        if os.path.exists(p):
            return p
    return None
HUMAN_EXPECTED_FAIL = {"0021": "fab_floor_clearance, implausible settings (fails under both)",
                       "0206": "fab_floor_clearance, implausible settings (fails under both)",
                       "0301": "row 33 (pass -> fail)", "0677": "row 33 (fails under both)"}
KEYS = ("c1", "c2", "c3", "c5", "all4", "router_ok")


def load_bench(code, name):
    rp = os.path.join(code, "router", "py")
    sys.path.insert(0, rp)
    sys.path.insert(0, os.path.join(code, "harness"))
    spec = importlib.util.spec_from_file_location(name, os.path.join(rp, "bench.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    sys.path.remove(rp)
    sys.path.remove(os.path.join(code, "harness"))
    return m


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


def bs(r):
    return bool(r) and bool(r.get("backstop") or r.get("s3_backstop") or r.get("s5_backstop"))


def verdict(B, r, wd):
    if not r or r.get("rejudge_skip"):
        return None
    e = B.evaluate_row(r, human=B.human_stats(wd) or {})
    v = {k: bool(e[k]) for k in KEYS if k in e}
    v["pass"] = bool(e.get("all4")) and not bs(r) and not r.get("crash")
    v["cause"] = e.get("cause")
    return v


def nz(d):
    return {k: v for k, v in (d or {}).items() if v}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("out")
    ap.add_argument("--head-code", required=True)
    ap.add_argument("--dev-code", required=True)
    ap.add_argument("--head-root", required=True)
    ap.add_argument("--dev-root", required=True)
    ap.add_argument("--sets", nargs="+", required=True)
    ap.add_argument("--dev-label", default="judge_A_1115d.tar")
    a = ap.parse_args(argv)
    BH, BD = load_bench(a.head_code, "bench_head"), load_bench(a.dev_code, "bench_dev")
    res = {"head_code": a.head_code, "dev_code": a.dev_code, "sets": {}}
    md = ["# Judge A/B: head (router 05a3269 + judge a8d2baa) against dev (+ %s)" % a.dev_label, "",
          "head: %s; dev: %s. Rows: box/rejudge_l0.py on each set's stored copper, each side judged by its own tree's "
          "bench.evaluate_row; pass = all4 and no BACKSTOP / crash row. router_contract_violations is a real count only "
          "on a board whose judge-side ingest_report.json carries the fab_via block (05a3269's S0 landing); on a board "
          "without it the 0 is vacuous (nothing to count against), not a pass." % (a.head_code, a.dev_code), ""]
    humans = collections.defaultdict(dict)
    for s in a.sets:
        L, H, D = rows(os.path.join(a.runs, s)), rows(os.path.join(a.head_root, s)), rows(os.path.join(a.dev_root, s))
        ids = sorted(set(L) | set(H) | set(D))
        flips, noise, rcv, missing, per = [], [], [], [], {}
        cnt = {"head": collections.Counter(), "dev": collections.Counter()}
        exp_tab = EXPECTED_PASS_FLIPS.get(arm_of(s)) or {}
        via_real, via_vacuous, stale, not_checked = 0, [], [], []
        for i in ids:
            # fab_floor v5 (1115e): a dev row whose fab inputs say pre-landing names a stale judge-side report
            # (coordinator 11-15): listed, not counted
            fi = fab_inputs(D.get(i))
            if fi is not None and "pre" in str(fi).lower():
                stale.append({"id": i, "fab_inputs": fi, "fab_inputs_missing": find_key(D.get(i), "fab_inputs_missing")})
                continue
            rcv_d = (D.get(i) or {}).get("router_contract_violations")
            if isinstance(rcv_d, str):
                not_checked.append(i)
            jr = judge_report(a.dev_root, s, i)
            try:
                has_via = bool(jr) and "fab_via" in json.load(open(jr, encoding="utf-8"))
            except (OSError, ValueError):
                has_via = False
            if has_via:
                via_real += 1
            else:
                via_vacuous.append(i)
            vh = verdict(BH, H.get(i), os.path.join(a.head_root, s, "boards", i))
            vd = verdict(BD, D.get(i), os.path.join(a.dev_root, s, "boards", i))
            vl = verdict(BH, L.get(i), os.path.join(a.runs, s, "boards", i))
            if vh is None or vd is None:
                missing.append(i)
                continue
            for side, v in (("head", vh), ("dev", vd)):
                for k in ("c1", "c2", "c3", "c5", "all4", "pass"):
                    cnt[side][k] += v.get(k, False)
                if "router_ok" in v:
                    cnt[side]["router_ok false"] += not v["router_ok"]
            rh, rd = H[i], D[i]
            x = {"head": vh, "dev": vd, "fab_head": nz(rh.get("fab_floor_by_type")), "fab_dev": nz(rd.get("fab_floor_by_type")),
                 "router_contract_violations": rd.get("router_contract_violations"),
                 "human_fab_by_type": nz(rd.get("human_fab_by_type")), "human_impedance_neck": rd.get("human_impedance_neck"),
                 "human_via_below_class": rd.get("human_via_below_class"), "via_below_class": rd.get("via_below_class")}
            per[i] = x
            ch = {k: [vh.get(k), vd.get(k)] for k in ("c1", "c2", "c3", "c5", "all4", "pass") if vh.get(k) != vd.get(k)}
            if ch:
                exp = exp_tab.get(i[:4])
                flips.append({"id": i, "changes": ch, "expected": exp, "fab_head": x["fab_head"], "fab_dev": x["fab_dev"],
                              "cause_head": vh.get("cause"), "cause_dev": vd.get("cause")})
            if vl is not None:
                nch = {k: [vl.get(k), vh.get(k)] for k in ("c1", "c2", "c3", "c5", "all4", "pass") if vl.get(k) != vh.get(k)}
                if nch:
                    noise.append({"id": i, "changes": nch})
            if rd.get("router_contract_violations") and not isinstance(rd.get("router_contract_violations"), str):
                rcv.append({"id": i, "router_contract_violations": rd.get("router_contract_violations"),
                            "by_type": rd.get("router_contract_by_type")})
            if x["human_fab_by_type"]:
                humans[i][s] = x["human_fab_by_type"]
        exp_here = exp_tab
        got = {f["id"][:4] for f in flips if "pass" in f["changes"]}
        r = {"boards": len(ids), "missing": missing, "counts": {k: dict(v) for k, v in cnt.items()}, "flips": flips,
             "off_list": [f for f in flips if not f["expected"] or set(f["changes"]) - {"c2", "all4", "pass"}],
             "expected_not_seen": sorted(set(exp_here) - got),
             "stay_failing_check": {b: per.get(next((i for i in per if i[:4] == b), ""), {}).get("dev", {}).get("pass")
                                    for b in STAY_FAILING.get(arm_of(s), ())},
             "router_contract_real_boards": via_real, "router_contract_vacuous_boards": via_vacuous,
             "stale_pre_landing_not_counted": stale, "router_contract_not_checked": not_checked,
             "head_vs_set (noise check)": noise, "router_contract_violations_nonzero": rcv, "per_board": per}
        res["sets"][s] = r
        md += ["## %s" % s, "",
               "Boards %d (missing / skipped on a side: %d). head: %s. dev: %s." % (
                   len(ids), len(missing), json.dumps(dict(cnt["head"])), json.dumps(dict(cnt["dev"]))),
               "Flips head -> dev: %d; off the expected list: %d; expected but not seen: %s." % (
                   len(flips), len(r["off_list"]), ", ".join(r["expected_not_seen"]) or "none"),
               "router_contract_violations nonzero on dev: %s; a real count on %d boards (judge-side report with fab_via), "
               "VACUOUS on %d (no fab_via block: the 0 is not a pass)%s." % (
                   ", ".join("%s (%s)" % (x["id"][:4], x["router_contract_violations"]) for x in rcv) or "none", via_real,
                   len(via_vacuous), (": " + ", ".join(x[:4] for x in via_vacuous[:30])) if 0 < len(via_vacuous) < len(ids) else ""),
               "head's rejudge against the set's stored rows (noise check, expected none): %s." % (
                   "; ".join("%s %s" % (x["id"][:4], json.dumps(x["changes"])) for x in noise) or "none")]
        md.append("Rows naming a stale (pre-landing) judge-side report on dev, listed and not counted: %s. "
                  "router_contract \"not checked\" on dev: %s." % (
                      "; ".join("%s (%s, missing %s)" % (x["id"][:4], x["fab_inputs"], x["fab_inputs_missing"]) for x in stale) or "none",
                      ", ".join(x[:4] for x in not_checked) or "none"))
        if STAY_FAILING.get(arm_of(s)):
            md.append("Stay failing under dev (pass false expected): %s." % json.dumps(r["stay_failing_check"]))
        for f in flips:
            md.append("- %s %s: %s; fab head %s -> dev %s; cause %s -> %s" % (
                "expected" if (f["expected"] and f not in r["off_list"]) else "OFF LIST", f["id"][:40], json.dumps(f["changes"]),
                json.dumps(f["fab_head"]), json.dumps(f["fab_dev"]), f["cause_head"], f["cause_dev"]) + (" [%s]" % f["expected"] if f["expected"] else ""))
        md.append("")
    hf = {i[:4] for i in humans}
    res["humans_failing_fab_on_dev"] = {i: v for i, v in sorted(humans.items())}
    res["humans_expected"] = HUMAN_EXPECTED_FAIL
    res["humans_off_list"] = sorted(hf - set(HUMAN_EXPECTED_FAIL))
    res["humans_expected_not_seen"] = sorted(set(HUMAN_EXPECTED_FAIL) - hf)
    md += ["## PW humans, disclosure: dev's human_fab_by_type (width checks on the human board; no DRC part; head's judge "
           "has no human fab check). The humans' verdicts under both judges (DRC part included) are the positive control, "
           "box/abj_humans.py -> HUMANS.md", "",
           "Failing on dev: %s." % ("; ".join("%s %s" % (i[:4], json.dumps(sorted({k for v in d.values() for k in v}))) for i, d in sorted(humans.items())) or "none"),
           "Expected: %s. Off the list: %s. Expected but not seen: %s." % (
               ", ".join(sorted(HUMAN_EXPECTED_FAIL)), ", ".join(res["humans_off_list"]) or "none", ", ".join(res["humans_expected_not_seen"]) or "none")]
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "ABJ.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(a.out, "ABJ.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
