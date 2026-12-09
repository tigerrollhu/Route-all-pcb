"""FX-READOUT: tools/readout.py, the v2 look read-out (new, owner J2), against expected.json, written before the code.

  python -I -B tools/fixtures/readout/run_fx.py      exit 0 PASS, 1 FAIL; one line per case

What it fixes (AUDIT_MERGED.md M numbers; the user's U choices of 11-16 17:46):
  arm_state / board_outcome  v2 3.3 / 3.4 per board: own failure, tool failure on all 3 attempts (kind 8), drop, with
                             F10 (M26 D: arm A alone kind 8 = tie, listed, its attempts printed), M25 (a step each arm
                             runs in its own job is that arm's own step), M60 (a timeout row is kind 3 even when its fail
                             names the KiCad step running at the end), M64 (fail or fail_bench), M52 U (records read as
                             they are: a KiCad step failed after fewer than 3 attempts is held, never read as 3)
  look_counts                W / L / T over boards, drops, held boards, kind 8 per arm, F10 ties, M12 U (a board with no
                             like-for-like length: tie only on measures that read wl_ref_trim_mm)
  form1_look1, random_kind8  v2 2.1 look 1 with M26 U (a Kill resting only on arm B's random kind-8 boards reads Between;
                             random = a solo rerun on the same input passed)
  form3_verdict              v2 2.3 with M21 (inert Go printed) and M26 U (G1 failure resting only on random kind 8)
  drop_cap, void_or_kill     v2 3.5 with M08 (distinct ids, per-set caps, Kill kept), M46 U (pin-dropped boards out of N
                             and of the drop count), M12 U (no-length boards count in the drop cap)
  pooled_drops               M09
  after_invalid              M24
  family_count               M18 (idea-log format assumed; see READOUT_BUILD_LOG.md)
  not_separable              R2-21 follow-up (coordinator 02:3x): a step instance is (step, where, call_id); records without
                             call_id whose (step, where) is known to collide and is held by two or more of them are
                             "old record: instances not separable": listed, and a failure there is held
                             (neither kind 8 nor passed)
Every case runs on its own; a missing module or function is that case's FAIL, never a pass.
"""
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, TOOLS)

RESULTS = []
FAB_TYPES = ("fab_floor_width", "fab_floor_clearance", "impedance_neck", "pair_neck_mismatch")


def case(name, fn, want):
    try:
        got = fn()
        ok = got == want
    except Exception as ex:  # noqa: BLE001  (not built yet, or broken: a FAIL)
        got, ok = "raised %r" % (ex,), False
    RESULTS.append((name, ok, got, want))


def ok_step(name, where):
    return {"step": name, "where": where, "ok": True, "failed_s": 0.0,
            "tries": [{"try": 1, "rc": 0, "timeout": False, "s": 1.0, "report": True, "cause": None}]}


def bad_step(name, where, n, cause="exit", shared=False):
    rec = {"step": name, "where": where, "ok": False, "failed_s": float(n),
           "tries": [{"try": k + 1, "rc": 1, "timeout": False, "s": 1.0, "report": False, "cause": cause} for k in range(n)]}
    if shared:
        rec["shared"] = True
    return rec


def fail_rec(name, where, n, process="kicad-python", shared=False):
    f = {"process": process, "where": where, "step": name, "rcs": [1] * n, "cause": "exit", "tries": n}
    if shared:
        f["shared"] = True
    return f


def ev(ok=True, c3=True, c2=True):
    return {"failed": not ok, "c1": ok, "c2": ok and c2, "c3": ok and c3, "c5": ok, "router_ok": ok,
            "all4": ok and c2 and c3, "vias_ref": 6, "wl": 10.0, "wl_ref_ll": 11.0}


def ok_row(bid, vias=5, c3=True, c2=True, kinds=()):
    """A row with a judged result and every judged measure (bench MEASURE_KEYS and the four fab types)."""
    return {"id": bid, "kinds": list(kinds), "crash": False, "unconnected": 0, "vias": vias, "wl_exact_mm": 10.0,
            "time_s": 50.0, "vias_ref": 6, "wl_ref_mm": 12.0, "wl_ref_trim_mm": 11.0, "wl_ref_trim_src": "pcbr-opt-human",
            "drc_by_type": {}, "drc_route_by_type": {}, "ref_drc_by_type": {}, "ref_drc_route_by_type": {},
            "router_contract_violations": 0, "fab_floor_by_type": {t: 0 for t in FAB_TYPES},
            "kicad_steps": [ok_step("apply", "S6"), ok_step("drc", "S6")], "kicad_steps_bench": [ok_step("fab_floor", "bench")],
            "_e": ev(True, c3, c2)}


def own_row(bid, kind="crash"):
    return {"id": bid, "kinds": [kind], "crash": kind == "crash", "error": "%s (fixture)" % kind, "unconnected": None,
            "kicad_steps": [], "kicad_steps_bench": [], "_e": ev(False)}


def tool_row(bid, name="apply", where="S6", n=3, shared=False):
    """A KiCad step of the pipeline failed on its attempts: no judged result, `fail` names it (JUDGE_MERGED 2.5)."""
    return {"id": bid, "kinds": [], "crash": False, "error": "signoff failed: KiCad python (fixture)", "unconnected": None,
            "fail": fail_rec(name, where, n, shared=shared), "kicad_steps": [bad_step(name, where, n, shared=shared)],
            "kicad_steps_bench": [], "_e": ev(False)}


def fab_tool_row(bid, vias=5):
    """M64: fab_floor's inner DRC failed 3 times; the bench records it in fail_bench (crash-retry patch 03); the row keeps
    its routing numbers and has no fab output."""
    r = ok_row(bid, vias, c2=False)
    r.pop("fab_floor_by_type")
    r["router_contract_violations"] = "not checked"
    r.update(fab_floor_error="KicadStepError('fab_drc') (fixture)", kicad_steps_bench=[bad_step("fab_drc", "bench", 3)],
             fail_bench=fail_rec("fab_drc", "bench", 3, process="kicad-cli"))
    return r


def timeout_row(bid):
    """M60: the bench timeout fired while the sign-off DRC ran; kicad_step.dead_row's fail names that step, which has
    no record of its own (router judgefix kicad_step.py:286-305)."""
    return {"id": bid, "kinds": ["timeout"], "bench_timed_out": True, "crash": False, "error": "bench timeout 900 s",
            "unconnected": None, "fail": {"process": "pipeline", "where": "S6", "step": "drc", "rcs": [None],
                                          "cause": "timeout", "tries": 1},
            "kicad_steps": [ok_step("apply", "S6")], "kicad_steps_bench": [], "_e": ev(False)}


def timeout_row_nokicad(bid):
    """A bench timeout while no KiCad step ran (dead_row's fail step null): an own failure of that arm (kind 3)."""
    r = timeout_row(bid)
    r["fail"] = dict(r["fail"], where="S3", step=None)
    return r


def judge6_row(bid, vias=5):
    """M49 (AUDIT_HELPS_CHECK M49, accepted 18:2x): a signed-off row with no fab output and no fab_floor_error (the bench
    broke between sign-off and fab_floor): kind 6 at the judge's step."""
    r = ok_row(bid, vias, c2=False, kinds=["missing measure"])
    r.pop("fab_floor_by_type")
    r["router_contract_violations"] = "not checked"
    r["kicad_steps_bench"] = []
    return r


def no_length_row(bid, vias):
    """A board the pin marks "no like-for-like length" (S0h left no human_trim.routes): the bench wrote kind 6 because
    wl_ref_trim_mm is missing; every other judged measure is there (M12, U item 3)."""
    r = ok_row(bid, vias, c3=False, kinds=["missing measure"])
    r["wl_ref_trim_mm"] = None
    r["wl_ref_trim_src"] = None
    r["_e"]["wl_ref_ll"] = None
    return r


def early_row(bid, n, last_after):
    """final JM 2.4 / 5.9, U_TEXTS 9-b (coordinator 23:49): S0 pass1 ended early, at attempt n, for a cause 2.4's line
    names (a put-back that failed, an input that changed), recorded as the crash retry writes it (router crashretry
    7449341: the stopping attempt's after, wait_s 0); read under v2 3.4 as failed on all its attempts."""
    r = tool_row(bid, "pass1", "S0", n)
    for t in r["kicad_steps"][0]["tries"][:-1]:
        t["after"] = {"config": "restored: kicad_common.json", "cache": "same", "wait_s": 10}
    r["kicad_steps"][0]["tries"][-1]["after"] = last_after
    return r


def split_row(bid, n1, n2):
    """R2-18 / R2-21 (coordinator 01:5x, 02:1x; final JM 2.4 :161 "At most 3 starts per step per row, counted over every
    place that retries, inside the step and at the bench"): a step is a step instance, (step, where). fab_floor's inner
    fab_drc failed n1 times in fab_floor's 1st attempt (cut off: process_ended) and n2 times in its 2nd (stop_cause
    row_starts_used), both records where "bench": one step, n1 + n2 starts."""
    r = fab_tool_row(bid)
    a, b = bad_step("fab_drc", "bench", n1), bad_step("fab_drc", "bench", n2)
    a["tries"][-1]["stop_cause"], b["tries"][-1]["stop_cause"] = "process_ended", "row_starts_used"
    outer = bad_step("fab_floor", "bench", 2)
    for t in outer["tries"]:
        t["rc"] = 76
    r.update(kicad_steps_bench=[outer, a, b], fail_bench=fail_rec("fab_drc", "bench", n1 + n2, process="kicad-cli"))
    return r


def repair_row(bid):
    """R2-21: S6's apply failed once and passed on its 2nd attempt; S6 repair 1's apply failed after 1 attempt
    (stop_cause no_rerun). Two steps: the repair's has 1 start (2.4 not followed)."""
    s6 = ok_step("apply", "S6")
    s6["tries"] = [dict(s6["tries"][0], rc=1, report=False, cause="exit"), dict(s6["tries"][0], **{"try": 2})]
    r = tool_row(bid, "apply", "S6 repair 1", 1)
    r["kicad_steps"][0]["tries"][-1]["stop_cause"] = "no_rerun"
    r["kicad_steps"] = [s6] + r["kicad_steps"]
    return r


def stop_row(bid, n, cause, last_after):
    """Coordinator 01:12 (router crashretry 8b5570a, kicad_step.STOP_CAUSES): the attempt after which the failed step ran
    no further attempt carries stop_cause; the read-out reads the stop from it, not from the after records."""
    r = early_row(bid, n, last_after)
    r["kicad_steps"][0]["tries"][-1]["stop_cause"] = cause
    return r


def extra_rec(name, n, ok, stop_cause=None, cid=None, where="bench"):
    """A KiCad step record. If ok, its last attempt passed after n - 1 failed ones. If not ok, its n attempts failed;
    stop_cause sits on the last one. cid: its call_id (J's F7, coordinator 02:3x)."""
    if ok:
        s = ok_step(name, where)
        s["tries"] = [dict(s["tries"][0], **{"try": k + 1, "rc": 1, "report": False, "cause": "exit"}) for k in range(n - 1)] + [
            dict(s["tries"][0], **{"try": n})]
    else:
        s = bad_step(name, where, n)
        if stop_cause:
            s["tries"][-1]["stop_cause"] = stop_cause
    if cid:
        s["call_id"] = cid
    return s


def extras_row(bid, human_n, human_ok, cids, human_cause=None, step="strict_drc"):
    """R2-21 follow-up (coordinator 02:3x): a PW row that keeps its result. evaluate.judge_extras ran `step` on ours
    (passed on its 2nd attempt) and on the human's board (human_n attempts), both at bench; a failed one is named in
    fail_bench. cids: the records carry call_id."""
    r = ok_row(bid)
    o = extra_rec(step, 2, True, cid="x1" if cids else None)
    h = extra_rec(step, human_n, human_ok, human_cause, cid="x2" if cids else None)
    fl = ok_step("fab_floor", "bench")
    if cids:
        fl["call_id"] = "x0"
        for k, s in enumerate(r["kicad_steps"]):
            s["call_id"] = "s%d" % k
    r["kicad_steps_bench"] = [fl, o, h]
    if not human_ok:
        r["fail_bench"] = fail_rec(step, "bench", human_n, process="kicad-cli")
    return r


def split3_cid_row(bid):
    """call_id (02:3x): fab_drc failed once in each of fab_floor's 3 attempts; fab_floor and its inner fab_drc records
    carry fab_floor's call_id: one instance, 3 starts."""
    r = split_row(bid, 1, 1)
    outer, a, b = r["kicad_steps_bench"]
    c3 = bad_step("fab_drc", "bench", 1)
    c3["tries"][-1]["stop_cause"] = "row_starts_used"
    a["tries"][-1]["stop_cause"] = b["tries"][-1]["stop_cause"] = "process_ended"
    outer = bad_step("fab_floor", "bench", 3)
    for t in outer["tries"]:
        t["rc"] = 76
    recs = [outer, a, b, c3]
    for s in recs:
        s["call_id"] = "f1"
    r.update(kicad_steps_bench=recs, fail_bench=fail_rec("fab_drc", "bench", 3, process="kicad-cli"))
    return r


def drc_s6_twice_row(bid):
    """router crashretry 8b5570a alone: the sign-off's human DRC (signoff.py:347, run_drc's default step drc) and ours
    (:459 -> evaluate.py:212), both drc at S6, both passed; old records (no call_id)."""
    r = ok_row(bid)
    r["kicad_steps"] = [ok_step("apply", "S6"), ok_step("drc", "S6"), ok_step("drc", "S6")]
    return r


def rows_named():
    R = {
        "S1 ok row": ok_row("s"),
        "S2 own crash": own_row("s", "crash"),
        "S3 own missing board (kind 7)": own_row("s", "missing board"),
        "S4 M60 timeout row whose fail names the KiCad step running at the end": timeout_row("s"),
        "S5 M64 fab_drc failed 3 times, recorded in fail_bench": fab_tool_row("s"),
        "S6 S6 apply failed 3 times, recorded in fail": tool_row("s"),
        "S7 M52 U S0 pass1 failed after 1 attempt (JUDGE_MERGED 2.4 not followed)": tool_row("s", "pass1", "S0", 1),
        "S8 shared step failed 3 times": tool_row("s", "ref", "S0j", 3, shared=True),
        "S10 backstop row": dict(ok_row("s", kinds=["backstop"]), s3_backstop=True),
        "S11 M61 capped, not comparable (C2 false, no kind)": dict(ok_row("s", c2=False), c2_not_comparable=["clearance"]),
        "S12 own crash with a KiCad fail record too": dict(own_row("s", "crash"), fail=fail_rec("apply", "S6", 3),
                                                            kicad_steps=[bad_step("apply", "S6", 3)]),
        "S13 M25 S0 pass1 failed 3 times (each arm runs S0 in its own job)": tool_row("s", "pass1", "S0", 3),
        "S14 M49 kind 6 at the judge: signed off, no fab output, no fab_floor_error": judge6_row("s"),
        "S15 timeout with no KiCad step running": timeout_row_nokicad("s"),
        "S16 hard tier: judge_hard's side_ref failed 3 times, caught, recorded in fail_hard": hard_fail_rec("s"),
        "S17 final 2.4: S0 pass1 stopped at its 2nd attempt on a failed put-back": early_row(
            "s", 2, {"config": "listing hash differs after the restore", "cache": "same", "wait_s": 0}),
        "S18 final 2.4: S0 pass1 stopped at its 1st attempt on a changed input": early_row(
            "s", 1, {"moved": [], "inputs": "changed: s.kicad_pcb", "config": "same", "cache": "same", "wait_s": 0}),
        "S19 S0 pass1 failed after 2 attempts, no put-back failure (2.4 not followed)": early_row(
            "s", 2, {"config": "same", "cache": "same", "wait_s": 10}),
        "S20 stop_cause put_back_failed at the 2nd attempt, its after names no restore failure": stop_row(
            "s", 2, "put_back_failed", {"config": "same", "cache": "same", "wait_s": 0}),
        "S21 stop_cause no_rerun at the 1st attempt, after.inputs lists a changed project file": stop_row(
            "s", 1, "no_rerun", {"moved": [], "inputs": "changed: s.kicad_prl", "config": "same", "cache": "same", "wait_s": 0}),
        "S22 stop_cause input_changed at the 1st attempt": stop_row(
            "s", 1, "input_changed", {"moved": [], "inputs": "changed: s.kicad_pcb", "config": "same", "cache": "same", "wait_s": 0}),
        "S23 stop_cause process_ended at the 1st attempt": stop_row(
            "s", 1, "process_ended", {"config": "same", "cache": "same", "wait_s": 0}),
        "S24 R2-18/21 fab_drc failed 2 times in fab_floor's 1st attempt and once in its 2nd: one step, 3 starts": split_row("s", 2, 1),
        "S25 R2-18/21 fab_drc once in each of fab_floor's 2 attempts, labelled row_starts_used: 2 starts": split_row("s", 1, 1),
        "S26 R2-21 S6's apply passed on its 2nd attempt, S6 repair 1's apply failed after 1: the repair's step is short": repair_row("s"),
        "S27 R2-21 follow-up call_id: ours strict_drc passed on its 2nd attempt, the human's failed after 1 (user_config_changed): short": extras_row(
            "s", 1, False, True, "user_config_changed"),
        "S28 R2-21 follow-up old records: the same, no call_id: instances not separable": extras_row(
            "s", 1, False, False, "user_config_changed"),
        "S29 R2-21 follow-up call_id: fab_drc once in each of fab_floor's 3 attempts, one call_id: 3 starts": split3_cid_row("s"),
        "S30 R2-21 follow-up old records: strict_drc on ours and on the human's both passed on their 2nd attempt": extras_row(
            "s", 2, True, False),
        "S31 R2-21 follow-up old records of crashretry 8b5570a: the human's DRC and ours, both drc at S6": drc_s6_twice_row("s"),
    }
    R["S9 no row"] = None
    return R


def retried_step(name, where):
    """A KiCad step that crashed once and passed on its rerun (crash-retry records, signoff_kicad_expected RETRIED_R1)."""
    return {"step": name, "where": where, "ok": True, "failed_s": 10.5,
            "tries": [{"try": 1, "rc": -11, "timeout": False, "s": 0.5, "report": False, "cause": "signal"},
                      {"try": 2, "rc": 0, "timeout": False, "s": 0.5, "report": True, "cause": None}]}


def hard_fail_rec(bid):
    """Coordinator 22:55 (RULES_GAPS 22:45, crash-retry patch 07): judge_hard's caught KiCad failure sits at judge.json's
    top level as fail_hard, a 2.5 fail record {process, where "hard", step, rcs, cause, tries}, present only on a
    failure; the step's record is in judge.json's kicad_steps. A hard-tier row with the judge's fields."""
    r = ok_row(bid, c2=False)
    r["kicad_steps"] = r["kicad_steps"] + [bad_step("side_ref", "hard", 3)]
    r["fail_hard"] = {"process": "kicad-python", "where": "hard", "step": "side_ref", "rcs": [1, 1, 1], "cause": "exit",
                      "tries": 3}
    return r


# kicad_retried is derived by the read-out, any(len(r["tries"]) > 1 for r in kicad_steps) (RULES_GAPS 22:45); the
# value each step list had when the code wrote it directly (pipeline.py's row["kicad_retried"], kicad_step.dead_row)
KICAD_RETRIED = {
    "K1 a step crashed once and passed on its rerun (written true)": ([ok_step("apply", "S6"), retried_step("apply", "S6 repair 1")], True),
    "K2 every step passed on its first attempt (written false)": ([ok_step("apply", "S6"), ok_step("drc", "S6")], False),
    "K3 judge_hard's side_ref failed 3 times (written true)": ([ok_step("side", "hard"), bad_step("side_ref", "hard", 3)], True),
    "K4 no step records (written false)": ([], False),
}


def main():
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    try:
        import readout as RO
    except Exception as ex:  # noqa: BLE001
        RO = None
        print("import readout: %r" % (ex,))

    def need():
        if RO is None:
            raise ImportError("no tools/readout.py")
        return RO
    R = rows_named()
    for name, want in exp["arm_state"].items():
        case("arm_state %s" % name, lambda n=name: need().arm_state(R[n])["state"], want)
    for name, spec in exp["board_outcome"].items():
        a, b = R[spec["A"]], R[spec["B"]]
        ks = [k for k in ("outcome", "kind8", "listed", "cap") if k in spec]
        want = {k: spec[k] for k in ks}
        case("board_outcome %s" % name, lambda a=a, b=b, ks=ks: {k: need().board_outcome(a, b)[k] for k in ks}, want)
        if "attempts" in spec:
            case("board_outcome %s attempts" % name, lambda a=a, b=b: need().board_outcome(a, b)["attempts"], spec["attempts"])
    # look counts: ten boards
    # R2-21 follow-up (coordinator 02:3x): readout.not_separable(row) -> the step keys [step, where] of a row's records
    # without call_id that are known to collide and are held by two or more such records ("old record: instances not
    # separable")
    for name, (rn, want) in exp["not_separable"].items():
        case("not_separable %s" % name, lambda rn=rn: need().not_separable(R[rn]), want)
    A = {"c01": ok_row("c01", 5), "c02": ok_row("c02", 4), "c03": ok_row("c03", 5), "c04": own_row("c04"),
         "c05": ok_row("c05", 5), "c06": ok_row("c06", 5), "c07": tool_row("c07"), "c08": tool_row("c08"),
         "c09": ok_row("c09", 5), "c10": no_length_row("c10", 5), "c11": timeout_row("c11"), "c12": judge6_row("c12"),
         "c13": extras_row("c13", 2, True, False), "c14": ok_row("c14", 5)}
    B = {"c01": ok_row("c01", 4), "c02": ok_row("c02", 6, c3=False), "c03": ok_row("c03", 5), "c04": ok_row("c04", 5),
         "c05": own_row("c05", "timeout"), "c06": tool_row("c06"), "c07": ok_row("c07", 5), "c08": tool_row("c08"),
         "c09": tool_row("c09", "pass1", "S0", 1), "c10": no_length_row("c10", 4), "c11": ok_row("c11", 5),
         "c12": ok_row("c12", 5), "c13": ok_row("c13", 5), "c14": extras_row("c14", 1, False, False, "user_config_changed")}
    ids10 = ["c%02d" % k for k in range(1, 11)]
    keys = ("W", "L", "T", "n", "d", "dropped", "held", "kind8", "f10_ties", "a_judge_ties", "one_build_ties",
            "drop_cap_boards", "boards")
    for name, spec in exp["look_counts"].items():
        ks = keys + (("not_separable",) if "not_separable" in spec["want"] else ())
        case("look_counts %s" % name, lambda s=spec, ks=ks: {k: v for k, v in need().look_counts(
            A, B, s.get("ids", ids10), s["measure"], no_length=s["no_length"], one_build=s.get("one_build", [])).items()
            if k in ks}, spec["want"])
    for name, (W, L, lc, rk, want) in exp["form1_look1"].items():
        case("form1_look1 %s" % name, lambda W=W, L=L, lc=lc, rk=rk: need().form1_look1(W, L, lclause=lc, random_kind8_b=rk), want)
    rk = exp["random_kind8"]
    case("random_kind8 RK1", lambda: need().random_kind8(rk["reruns"], rk["kind8_b"]), rk["want"])
    for name, spec in exp["form3_verdict"].items():
        inp = spec["in"]
        case("form3_verdict %s" % name, lambda i=inp, w=spec["want"]: {k: v for k, v in need().form3_verdict(
            i["g1"], i["g2"], i["g3"], {m: tuple(x) for m, x in i["g4"].items()}, switch_ran=i.get("switch_ran"),
            kinds_first_rows=i.get("kinds_first_rows"), g1_fail_boards=i.get("g1_fail_boards", []),
            random_b=i.get("random_b", [])).items() if k in w}, spec["want"])
    sets = {"HT": ["h%02d" % k for k in range(1, 36)], "PW": ["p%03d" % k for k in range(1, 101)],
            "S": ["s%02d" % k for k in range(1, 11)], "PWM": ["p%03d" % k for k in range(1, 37)]}
    for name, spec in exp["drop_cap"].items():
        case("drop_cap %s" % name, lambda s=spec: need().drop_cap({n: sets[n] for n in s["sets"]}, s["dropped"],
                                                               pin_marked=s.get("pin_marked", []),
                                                               no_length=s.get("no_length", []),
                                                               tie_drops=s.get("tie_drops", [])), spec["want"])
    for name, (verdict, over, W, L, nd, want) in exp["void_or_kill"].items():
        case("void_or_kill %s" % name, lambda v=verdict, o=over, W=W, L=L, nd=nd: need().void_or_kill(v, o, W, L, nd), want)
    for name, (d1, d2, n1, n2, want) in exp["pooled_drops"].items():
        case("pooled_drops %s" % name, lambda d1=d1, d2=d2, n1=n1, n2=n2: need().pooled_drops(d1, d2, n1, n2), want)
    for name, (v1, v2, want) in exp["stricter_verdict"].items():
        case("stricter_verdict %s" % name, lambda v1=v1, v2=v2: need().stricter_verdict(v1, v2), want)
    for name, (reading, want) in exp["after_invalid"].items():
        case("after_invalid %s" % name, lambda r=reading: need().after_invalid(r), want)
    case("LOOK2_AFTER_VOID_OR_INVALID", lambda: need().LOOK2_AFTER_VOID_OR_INVALID, exp["look2_after_void_or_invalid"])
    fc = exp["family_count"]
    case("family_count FC1", lambda: need().family_count(fc["entries"], fc["idea"]), fc["want"])
    for name, (steps, written) in KICAD_RETRIED.items():
        case("kicad_retried %s" % name, lambda s=steps: need().kicad_retried({"kicad_steps": s}), written)
    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-READOUT %s: %d cases, %d failed" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as ex:  # noqa: BLE001
        traceback.print_exc()
        print("FX-READOUT FAIL: %r" % (ex,))
        sys.exit(1)
