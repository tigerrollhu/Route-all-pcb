"""test_q2cmp.py (judge repo tools/signoff_retry/q2): the comparator against its fixtures.

  python -I test_q2cmp.py --work <new dir> [--case <name> ...]

Builds the fixtures with fixtures/make_fixtures.py into <work>/fx, checks their tree sha256 against
fixtures/MANIFEST.json (the committed fixtures), reads every case with q2cmp.read, and checks the reading against
fixtures/EXPECTED.json (written before the comparator). Writes <work>/readings/<case>.json and <work>/RESULTS.json.
Exit 0 when every case holds. Light: pure Python, no program is started besides the fixture builder.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import q2cmp  # noqa: E402
import q2plan  # noqa: E402

FX = os.path.join(HERE, "fixtures")


def check_line(L, S, e, where, msgs):
    def bad(m):
        msgs.append("%s: %s" % (where, m))
    D = L["differences"]
    if "diff" in e:
        want = {u: sorted(r) for u, r in e["diff"].items()}
        have = {u: sorted(d["runs"]) for u, d in D.items()}
        if want != have:
            bad("diff: want %s, have %s" % (want, have))
    for u, r in (e.get("diff_has") or {}).items():
        if u not in D or sorted(D[u]["runs"]) != sorted(r):
            bad("diff_has %s %s: have %s" % (u, r, D.get(u, {}).get("runs")))
    for p, n in (e.get("diff_prefix") or {}).items():
        k = sum(1 for u in D if u.startswith(p))
        if k != n:
            bad("diff_prefix %s: want %d, have %d" % (p, n, k))
    # q2bd fix round (check 乙6): a difference's old values named in full (a {value: count} of that many values)
    for u, n in (e.get("diff_old_full") or {}).items():
        o = (D.get(u) or {}).get("old")
        if not (isinstance(o, dict) and len(o) == n):
            bad("diff_old_full %s: want %d old values named, have %r" % (u, n, o if not isinstance(o, dict) else len(o)))
    if "diff_total" in e and len(D) != e["diff_total"]:
        bad("diff_total: want %d, have %d: %s" % (e["diff_total"], len(D), sorted(D)))
    X = L["excused"]
    for p, n in (e.get("excused_prefix") or {}).items():
        k = sum(1 for u in X if u.startswith(p))
        if k != n:
            bad("excused_prefix %s: want %d, have %d" % (p, n, k))
    if "excused_total" in e and len(X) != e["excused_total"]:
        bad("excused_total: want %d, have %d" % (e["excused_total"], len(X)))
    for u in e.get("shift_has") or []:
        if u not in L["shift"]:
            bad("shift_has %s: shift is %s" % (u, L["shift"]))
    if e.get("shift_none") and L["shift"]:
        bad("shift_none: shift is %s" % L["shift"])
    for u in e.get("unsettled_has") or []:
        if u not in L["unsettled"]:
            bad("unsettled_has %s: unsettled is %s" % (u, L["unsettled"]))
    if e.get("unsettled_none") and L["unsettled"]:
        bad("unsettled_none: unsettled is %s" % L["unsettled"])
    rep = [x["unit"] for x in L["shift_report"]]
    for u in e.get("shift_report_has") or []:
        if u not in rep:
            bad("shift_report_has %s: report is %s" % (u, rep))
    noise = {x["unit"]: x["values"] for x in L["noise"]}
    for u, v in (e.get("noise_has") or {}).items():
        if noise.get(u) != v:
            bad("noise_has %s: want %s, have %s" % (u, v, noise.get(u)))
    for p in e.get("no_unit_prefix") or []:
        hit = [u for u in L["unit_ids"] if u.startswith(p)]
        if hit:
            bad("no_unit_prefix %s: have %s" % (p, hit[:3]))
    for rn, st in (e.get("run_status") or {}).items():
        have = (S["runs"].get(rn) or {}).get("status")
        if have != st:
            bad("run_status %s: want %s, have %s" % (rn, st, have))
    if "crash_touched_n" in e:
        k = sum(1 for r in S["runs"].values() if r["status"] == "crash_touched")
        if k != e["crash_touched_n"]:
            bad("crash_touched_n: want %d, have %d" % (e["crash_touched_n"], k))
    for a, fs in (e.get("counts") or {}).items():
        c = L["counts"].get(a) or {}
        for k, v in fs.items():
            if c.get(k) != v:
                bad("counts %s.%s: want %s, have %s" % (a, k, v, c.get(k)))
    rs = [x["r"] for x in L["reasons"]]
    for r in e.get("reasons_has") or []:
        if r not in rs:
            bad("reasons_has %s: reasons are %s" % (r, sorted(set(rs))))
    for r in e.get("reasons_not") or []:
        if r in rs:
            bad("reasons_not %s: reasons are %s" % (r, sorted(set(rs))))
    if "needs_more_controls" in e and L["needs_more_controls"] != e["needs_more_controls"]:
        bad("needs_more_controls: want %s, have %s" % (e["needs_more_controls"], L["needs_more_controls"]))
    if "u1" in e:
        u = L.get("u1") or {}
        if u.get("old_clean") != e["u1"]["old_clean"] or not u.get("void_without_fail"):
            bad("u1: want old_clean %s and void_without_fail, have %s" % (e["u1"]["old_clean"], u))
        hold = [x for x in u.get("fail_lines") or [] if x.get("r") == e["u1"]["fail_has"]]
        if not hold or ("unit_has" in e["u1"] and not any(x.get("unit") == e["u1"]["unit_has"] for x in hold)):
            bad("u1: want %s on %s, have %s" % (e["u1"]["fail_has"], e["u1"].get("unit_has"), u.get("fail_lines")))
        # N3 / N4 (11-16): each FAIL line is marked with or without evidence, and names its units (kinds, records)
        if "class" in e["u1"] and not any(x.get("class") == e["u1"]["class"] for x in hold):
            bad("u1: want class %r on %s, have %s" % (e["u1"]["class"], e["u1"]["fail_has"], hold))
        if "kinds_has" in e["u1"] and not any(e["u1"]["kinds_has"] in (x.get("kinds") or {}) for x in hold):
            bad("u1: want kind %r named on %s, have %s" % (e["u1"]["kinds_has"], e["u1"]["fail_has"], hold))
        if e["u1"].get("record_has") and not any(x.get("record") for x in hold):
            bad("u1: want the planted record's detail on %s, have %s" % (e["u1"]["fail_has"], hold))
    if "by_design_active_n" in e and len(L.get("by_design_active") or []) != e["by_design_active_n"]:
        bad("by_design_active: want %d, have %s" % (e["by_design_active_n"], L.get("by_design_active")))
    for rn in e.get("info_crash_touched_has") or []:
        if rn not in (L.get("info_crash_touched") or {}):
            bad("info_crash_touched_has %s: have %s" % (rn, sorted(L.get("info_crash_touched") or {})))


def check_selftest(name, exp, cdir, plan, work):
    """Part 5 (final 2.4.5): q2cmp.selftest on another case's runs (fixture_from) with the planted changes exp names;
    the result's ok, per-change detection and missing kinds as exp.selftest says. The planted copies go under
    <work>/selftest/<name>; the fixture's runs are only read"""
    msgs = []
    if not hasattr(q2cmp, "selftest"):
        return ["selftest: the comparator has no 2.4.5 self-test"], None
    plan = dict(plan, planted=exp["selftest"]["planted"])
    r = q2cmp.selftest(plan, os.path.join(cdir, "runs"), os.path.join(work, "selftest", name))
    have = {"ok": r.get("ok"), "detected": [p.get("detected") for p in r.get("planted") or []],
            "missing_kinds": sorted(r.get("missing_kinds") or [])}
    for k, v in exp["selftest"]["want"].items():
        if have.get(k) != v:
            msgs.append("selftest %s: want %s, have %s (%s)" % (k, v, have.get(k), r.get("why")))
    return msgs, {"selftest": r}


def check_case(name, exp, cdir, work=None):
    msgs = []
    try:
        plan, psha = q2plan.load(os.path.join(cdir, "plan.json"))
    except q2plan.PlanError as e:
        if "error" in exp and exp["error"] in str(e):
            return msgs, {"refused": str(e)}
        return ["plan refused: %s" % e], None
    if exp.get("plan_ok"):              # a plan-only case: the plan check must accept it
        return msgs, {"accepted": psha}
    if "selftest" in exp:               # Part 5: the 2.4.5 self-test on another case's runs
        return check_selftest(name, exp, cdir, plan, work)
    # every case but selftest_missing is read with a passing 2.4.5 result: these fixtures test the reading, not 2.4.5
    st = None if exp.get("_selftest") == "none" else {"ok": True, "why": "fixture: the comparator's cases"}
    import inspect
    kw = {k: v for k, v in (("selftest", st), ("plan_sha", psha)) if k in inspect.signature(q2cmp.read).parameters}
    # R157 (the director RULES_GAPS 11-20 01:2x, 03:0x): a case read with the per-element shift's PRED set to the value it
    # names (_pred; q2cmp.SHIFT_PRED, 0 as ruled, 1 option (i)), then set back. A comparator without SHIFT_PRED reads it as is
    pred_was = getattr(q2cmp, "SHIFT_PRED", None)
    if "_pred" in exp and pred_was is not None:
        q2cmp.SHIFT_PRED = exp["_pred"]
    try:
        R = q2cmp.read(plan, os.path.join(cdir, "runs"), **kw)     # (an older comparator, run on the new cases, takes fewer)
    except q2plan.PlanError as e:                 # refused at reading time (e.g. a by-design function file's sha256)
        if "error" in exp and exp["error"] in str(e):
            return msgs, {"refused": str(e)}
        return ["reading refused: %s" % e], None
    finally:
        if pred_was is not None:
            q2cmp.SHIFT_PRED = pred_was
    if "error" in exp:
        return ["plan accepted; want it refused with %r" % exp["error"]], None
    t, te = R["test"], exp.get("test") or {}
    # P2 check P13: a fixture plan's reading is no test: its test verdict is FIXTURE and fixture_verdict holds what the
    # reading gave, which the cases' expectations name
    fx = bool(plan.get("fixture"))
    if fx and t["verdict"] != "FIXTURE":
        msgs.append("P13: a fixture plan's test verdict must be FIXTURE, have %s" % t["verdict"])
    tv = t.get("fixture_verdict") if fx else t["verdict"]
    if "verdict" in te and tv != te["verdict"]:
        msgs.append("test verdict: want %s, have %s" % (te["verdict"], tv))
    if "set_aside" in te and sorted(t["set_aside"]) != sorted(te["set_aside"]):
        msgs.append("set_aside: want %s, have %s" % (te["set_aside"], t["set_aside"]))
    if "forced_verdict" in te and t["forced_verdict"] != te["forced_verdict"]:
        msgs.append("forced_verdict: want %s, have %s" % (te["forced_verdict"], t["forced_verdict"]))
    if "setup_failed" in te and bool(t["setup_failures"]) != te["setup_failed"]:
        msgs.append("setup_failed: want %s, have %s" % (te["setup_failed"], t["setup_failures"]))
    for s in te.get("setup_has") or []:
        if not any(s in x for x in t["setup_failures"]):
            msgs.append("setup_has: want %r in %s" % (s, t["setup_failures"]))
    for f in te.get("not_covered_has") or []:
        if f not in t["not_covered"]:
            msgs.append("not_covered_has %s: have %s" % (f, t["not_covered"]))
    for f in te.get("covered_has") or []:
        if f not in t["covered"]:
            msgs.append("covered_has %s: have %s" % (f, t["covered"]))
    if "struck" in te and sorted(t["struck"]) != sorted(te["struck"]):
        msgs.append("struck: want %s, have %s" % (te["struck"], t["struck"]))
    if "line_has" in te and te["line_has"] not in (t.get("line") or ""):
        msgs.append("verdict line: want %r in %r" % (te["line_has"], t.get("line")))
    # Part 4: any field of the reading by its dotted path (e.g. test.tests_of_change, boards.B1.verdict_new_pin)
    for path, want in (exp.get("fields") or {}).items():
        have = R
        for part in path.split("."):
            # q2bd: a list item by its index (e.g. test.hunks.0.executed)
            if isinstance(have, list) and part.isdigit():
                have = have[int(part)] if int(part) < len(have) else None
            else:
                have = have.get(part) if isinstance(have, dict) else None
        if have != want:
            msgs.append("fields %s: want %r, have %r" % (path, want, have))
    rep = {str(x["entry"]): x for x in R.get("ignore_report") or []}
    for i, prefixes in (te.get("ignore_removed_has") or {}).items():
        got = (rep.get(i) or {}).get("removed") or []
        for p in prefixes:
            if not any(u.startswith(p) for u in got):
                msgs.append("ignore_removed_has %s %s: entry removed %s" % (i, p, got[:5]))
    for bid, be in (exp.get("boards") or {}).items():
        bo = R["boards"].get(bid)
        if not bo:
            msgs.append("%s: no board in the reading" % bid)
            continue
        seg = be.get("seg", "signoff")
        S = bo["segments"].get(seg)
        if not S or "lines" not in S:
            msgs.append("%s: no segment %s" % (bid, seg))
            continue
        if "verdict" in be and bo["verdict"] != be["verdict"]:
            msgs.append("%s verdict: want %s, have %s (reasons %s)" % (
                bid, be["verdict"], bo["verdict"], [x["r"] for x in S["lines"]["new"]["reasons"]][:8]))
        check_line(S["lines"]["new"], S, be, bid, msgs)
        if "forced" in be:
            fe = be["forced"]
            L = S["lines"].get("forced")
            if not L:
                msgs.append("%s: no forced line" % bid)
                continue
            if "verdict" in fe and bo.get("verdict_forced") != fe["verdict"]:
                msgs.append("%s forced verdict: want %s, have %s (reasons %s)" % (
                    bid, fe["verdict"], bo.get("verdict_forced"), [x["r"] for x in L["reasons"]][:8]))
            check_line(L, S, fe, bid + " forced", msgs)
    return msgs, R


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--case", action="append")
    a = ap.parse_args(argv[1:])
    work = os.path.abspath(a.work)
    if os.path.exists(work):
        raise SystemExit("exists: %s" % work)
    os.makedirs(os.path.join(work, "readings"))
    fx = os.path.join(work, "fx")
    man = os.path.join(work, "MANIFEST.json")
    cmd = [sys.executable, "-I", os.path.join(FX, "make_fixtures.py"), fx, "--manifest", man]
    with open(os.path.join(FX, "EXPECTED.json"), encoding="utf-8") as f:
        EXP0 = json.load(f)
    if a.case:
        # a debugging run: the tree cannot match the committed one; a case read on another's runs (fixture_from,
        # Part 5) needs that one built
        only = set(a.case) | set(EXP0[c]["fixture_from"] for c in a.case if isinstance(EXP0.get(c), dict)
                                 and EXP0[c].get("fixture_from"))
        cmd += ["--only", ",".join(sorted(only))]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("fixture builder failed: %s" % (p.stdout + p.stderr))
    with open(os.path.join(FX, "MANIFEST.json"), encoding="utf-8") as f:
        want = json.load(f)
    with open(man, encoding="utf-8") as f:
        have = json.load(f)
    tree_ok = want == have
    print("fixtures: %s (tree %s, committed %s)" % ("same as committed" if tree_ok else "DIFFER FROM COMMITTED",
                                                     have["tree_sha256"][:12], want["tree_sha256"][:12]))
    with open(os.path.join(FX, "EXPECTED.json"), encoding="utf-8") as f:
        EXP = json.load(f)
    res, nfail = {}, 0
    for name in sorted(k for k in EXP if not k.startswith("_")):
        if a.case and name not in a.case:
            continue
        try:
            msgs, R = check_case(name, EXP[name], os.path.join(fx, EXP[name].get("fixture_from", name)), work)
        except Exception as e:  # noqa: BLE001  (a comparator fault is a failed case, with its traceback)
            import traceback
            msgs, R = ["exception: %r" % e, traceback.format_exc()[-2000:]], None
        if R is not None:
            with open(os.path.join(work, "readings", name + ".json"), "w", encoding="utf-8") as f:
                json.dump(R, f, indent=1, ensure_ascii=False)
        res[name] = {"ok": not msgs, "msgs": msgs,
                     "verdict": (R or {}).get("test", {}).get("verdict") if isinstance(R, dict) else None}
        print("%s %s" % ("PASS" if not msgs else "FAIL", name))
        for m in msgs:
            print("   " + m)
        nfail += bool(msgs)
    with open(os.path.join(work, "RESULTS.json"), "w", encoding="utf-8") as f:
        json.dump({"tree_same_as_committed": tree_ok, "cases": res}, f, indent=1)
    print("cases %d, failed %d, fixtures %s" % (len(res), nfail, "committed" if tree_ok else "NOT the committed ones"))
    return 0 if nfail == 0 and tree_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
