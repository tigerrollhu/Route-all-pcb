"""readout.py: the v2 look read-out (ACCEPTANCE_RULES_v2 2.1, 2.3, 3.3-3.6; AUDIT_MERGED.md section 6.1 items 7, 8).
Owner J2. Its fixture is tools/fixtures/readout/ (expected outputs written before this file).

Arm A is the baseline arm, arm B the change. Per board it reads the two arms' final rows (JUDGE_MERGED 2.x: kinds,
fail / fail_bench, the KiCad step records) and gives the board's outcome before any measure:
  own       the row carries an own-failure kind (list F 1-3, 5-7: crash, error, timeout, integrity reject, missing
            measure, missing board); v2 3.3
  tool3     a KiCad step of this arm failed on all 3 attempts (its fail record, `fail` or `fail_bench`, names a failed
            step record; AUDIT_MERGED M64: both fields are read); v2 3.4
  shared3   the same, on a step both arms read (step record "shared": true; M25)
  tool_short  a KiCad step failed after fewer than 3 attempts: JUDGE_MERGED 2.4 was not followed (M52 U, user's choice
            11-16 17:46 item 9: every step is retried 3 times; records are read as they are): the board is held.
            The attempts are a step instance's, (step, where, call_id) (valid.step_key; R2-21 and its follow-up).
  not_separable  the failure is an old record (no call_id) on a step key two runs in one row write, held by two or
            more such records (valid.not_separable; coordinator 02:3x). Its instance's attempts cannot be read, so the
            board is held, neither kind 8 nor passed, and listed "old record: instances not separable".
            A step that ended early for a cause final JM 2.4 names (a put-back that failed, an input that changed;
            coordinator 23:49) is not short: it reads as failed on all its attempts (tool3). The cause is the last
            attempt's stop_cause (router crashretry 8b5570a; coordinator 01:12); a record with no stop_cause
            (before 8b5570a) is read from its after records (valid.ended_early)
  ok        a result (a backstop row and a "capped, not comparable" row included: M61)
  no_row    no row: held
v2 3.3 / 3.4 per board (B against A):
  both results: the measure decides; A own, B result: W; A result, B own: L; both own: T;
  A result, B tool3: L (kind 8 of B); A tool3, B result: T (F10, M26 D: arm B never wins a board on the tool failure
  of arm A's own step), listed, its attempts printed, and it counts in the v2 3.5 drop cap as a dropped board does
  (AUDIT_HELPS_CHECK M25, accepted 11-16 18:2x; U_DECISIONS 18:2x item 9); both tool3, or shared3: drop;
  one own failure against a tool failure: T (3.3).
The definitions of (a), (b), c3*, the integer lines and A1 are l0_table's (JUDGE_MERGED 4.1).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import l0_table as L  # noqa: E402

KICAD_PROCS = ("kicad-python", "kicad-cli")
MAX_TRIES = 3
# v2 4.2 as AUDIT_MERGED M24 adds (K_A.md:121): look 2 after a VOID look or a look the validity checker fails
LOOK2_AFTER_VOID_OR_INVALID = L.LOOK2_AFTER_VOID_OR_INVALID


FAIL_KEYS = ("fail", "fail_bench", "fail_hard")


def fail_records(r):
    """The fail records: the pipeline's `fail`, the bench's `fail_bench` (AUDIT_MERGED M64, J_B.md:211) and judge_hard's
    `fail_hard` at judge.json's top level (coordinator 22:55; RULES_GAPS 22:45, crash-retry patch 07: the hard judge's
    caught KiCad failure, where "hard"; present only on a failure)."""
    out = []
    for key in FAIL_KEYS:
        f = (r or {}).get(key)
        if f:
            out += [x for x in (f if isinstance(f, list) else [f]) if isinstance(x, dict)]
    return out


def kicad_retried(r):
    """RULES_GAPS 22:45 (JUDGE_MERGED 2.6's meaning; judge.json writes no kicad_retried): whether any KiCad step of the
    record was attempted more than once, any(len(tries) > 1) over kicad_steps (and kicad_steps_bench on a row)."""
    return any(len((s or {}).get("tries") or []) > 1 for s in step_records(r))


def step_records(r):
    return [s for s in ((r or {}).get("kicad_steps") or []) + ((r or {}).get("kicad_steps_bench") or []) if isinstance(s, dict)]


def failed_steps(r):
    """The row's failed KiCad step records -> [{"step", "where", "call_id", "tries": [[rc, cause], ...], "shared",
    "early"}].
    - call_id: the record's (J's F7; None on an old record).
    - early: valid.ended_early's cause when the step stopped before its 3rd attempt for a cause final JM 2.4 names (the
      last attempt's stop_cause put_back_failed / input_changed; for a record with no stop_cause, its after records)."""
    import valid as V
    out = []
    for s in step_records(r):
        if s.get("ok") is False:
            out.append({"step": s.get("step"), "where": s.get("where"), "call_id": s.get("call_id"),
                        "tries": [[t.get("rc"), t.get("cause")] for t in (s.get("tries") or [])],
                        "shared": bool(s.get("shared")), "early": V.ended_early(s)})
    return out


def not_separable(r):
    """R2-21 follow-up (coordinator 02:3x): the row's "old record: instances not separable" keys, valid.not_separable
    over its step records -> sorted [[step, where]]."""
    import valid as V
    return V.not_separable(step_records(r))


def kicad_failure(r):
    """The KiCad step failure a fail record names -> (step record summary, the starts of that step instance) or None.
    - The instance is (step, where, call_id) (valid.step_key), its starts counted over all its records in the row
      (R2-18 / R2-21, final JM 2.4 :161).
    - A fail record that carries call_id names the record with that call_id."""
    import valid as V
    fs = failed_steps(r)
    for f in fail_records(r):
        if f.get("process") not in KICAD_PROCS:
            continue
        for s in fs:
            if (s["step"] == f.get("step") and (s["where"] == f.get("where") or f.get("where") is None)
                    and (f.get("call_id") is None or s["call_id"] == f.get("call_id"))):
                # R2-18 / R2-21 (final JM 2.4 :161): the starts of that step instance (valid.step_key) over all its
                # records in the row
                return s, V.step_starts(step_records(r)).get((s["step"], s["where"], s["call_id"]), 0)
        # a fail record whose step record is missing: read its own count (valid.py 5.9 FAILs such a row)
        return {"step": f.get("step"), "where": f.get("where"), "tries": [], "shared": bool(f.get("shared"))}, int(f.get("tries") or 0)
    return None


def arm_state(r):
    """-> {"state": own | tool3 | shared3 | tool_short | not_separable | ok | no_row, "own": [kinds], "failed_steps":
    [...]}. not_separable (R2-21 follow-up, coordinator 02:3x): the failure a fail record names is an old record (no
    call_id) on a key of not_separable(r), so its instance's starts cannot be read. Neither kind 8 nor passed: the
    board is held."""
    if r is None:
        return {"state": "no_row", "own": [], "failed_steps": []}
    own = L.own_failure(r)
    fs = failed_steps(r)
    if own:
        return {"state": "own", "own": own, "failed_steps": fs}
    kf = kicad_failure(r)
    if kf is not None:
        s, n = kf
        if s.get("call_id") is None and [s.get("step"), s.get("where")] in not_separable(r):
            return {"state": "not_separable", "own": [], "failed_steps": fs}
        # final JM 2.4 / U_TEXTS 9-b (coordinator 23:49): a step that ended early for a cause 2.4's line names (a put-back
        # that failed, an input that changed) is read under v2 3.4 as failed on all its attempts
        if n < MAX_TRIES and not s.get("early"):
            return {"state": "tool_short", "own": [], "failed_steps": fs}
        return {"state": "shared3" if s.get("shared") else "tool3", "own": [], "failed_steps": fs}
    return {"state": "ok", "own": [], "failed_steps": fs}


def judge_own(r):
    """An own failure caused at the judge's or KiCad's step (AUDIT_HELPS_CHECK, accepted 11-16 18:2x): "M60" a timeout
    row whose fail names the KiCad step running when the bench timeout fired (kicad_step.dead_row's form); "M49" the
    judge's kind 6 (signed off: unconnected recorded; no fab output, no fab_floor_error, no fail record); else None.
    Where only arm A has such a row, the board is a tie on every measure, listed by name (F10's principle); arm B's
    stays B's own failure (kind 3)."""
    if r is None:
        return None
    k = L.kinds_of(r)
    f = r.get("fail") if isinstance(r.get("fail"), dict) else {}
    if "timeout" in k and f.get("step"):
        return "M60"
    # M49: a signed-off row with no fab output and no fab_floor_error (the bench broke between sign-off and fab_floor),
    # carried as kind 6 in a v7 pack's own run
    if ("missing measure" in k and r.get("unconnected") is not None and r.get("fab_floor_by_type") is None
            and not r.get("fab_floor_error") and not fail_records(r)):
        return "M49"
    return None


# a look's measures: the arms' own numbers (lower is better) and evaluate_row's checks (a pass is better); the pin
# fields each reads are l0_table's MEASURE_PIN_FIELDS (A1, M58)
LOWER_BETTER = {"vias": "vias", "wl": "wl_exact_mm"}
PASS_BETTER = ("c1", "c2", "c3", "c5", "all4", "a", "b", "c3s")
TRIM = "wl_ref_trim_mm"


def measure_value(r, measure):
    if measure in LOWER_BETTER:
        return r.get(LOWER_BETTER[measure])
    if measure in ("c1", "c2", "c3", "c5", "all4"):
        return L.crit(r, measure)
    if measure == "a":
        return L.ok(r)
    if measure == "b":
        return L.beats(r)
    if measure == "c3s":
        return L.c3s(r)
    raise KeyError("unknown measure %r" % (measure,))


def compare(a, b, measure):
    """Arm B against arm A on one measure, both rows results -> W | L | T, or hold when a value is missing."""
    va, vb = measure_value(a, measure), measure_value(b, measure)
    if va is None or vb is None:
        return "hold"
    if measure in LOWER_BETTER:
        return "W" if vb < va else ("L" if vb > va else "T")
    return "W" if (vb and not va) else ("L" if (va and not vb) else "T")


def strip_kind6(r):
    """A no-like-for-like-length board's row: the bench's kind 6 for the missing wl_ref_trim_mm taken off (M12 U)."""
    if r is None:
        return None
    return dict(r, kinds=[k for k in L.kinds_of(r) if k != "missing measure"])


def look_counts(A, B, ids, measure, no_length=(), one_build=()):
    """W / L / T of arm B against arm A on one measure over a look's boards (v2 3.3-3.5 with F10 = M26 D, M25, M49 /
    M60 stricter, M52 U, M12 U, M46 one build). A: {id: row}, B: {id: row}.
    - no_length: boards the pin marks "no like-for-like length" (M12 U, user's choice 17:46 item 3): the kind 6 the
      bench wrote for the missing trimmed length is not read as an own failure; on a measure that reads wl_ref_trim_mm
      the board is a tie, every other measure counts as it falls; the board counts in the drop cap.
    - one_build: boards marked "reference unstable, one build" (AUDIT_HELPS_CHECK M46, accepted 18:2x): a W of arm B on
      a measure that reads the reference (any pin field) is a tie.
    -> {W, L, T, n, d, boards {id: W | L | T | drop | hold}, dropped, held, kind8 {A, B}, attempts {id: per arm} (every
    kind 8, M26 D), f10_ties, a_judge_ties (M49 / M60), one_build_ties, listed {id: why}, drop_cap_boards,
    not_separable}.
    not_separable (R2-21 follow-up, coordinator 02:3x): ["<arm> <id>: <step> at <where>"] for each "old record:
    instances not separable" key of a board's row (not_separable(row)), in board order, A before B. It is a mark
    printed in the read-out, not in the table; a failure there holds the board (arm_state)."""
    nl, ob = set(no_length), set(one_build)
    reads = L.MEASURE_PIN_FIELDS[measure]
    out = {"W": 0, "L": 0, "T": 0, "boards": {}, "dropped": [], "held": [], "kind8": {"A": [], "B": []}, "attempts": {},
           "f10_ties": [], "a_judge_ties": [], "one_build_ties": [], "listed": {}, "drop_cap_boards": [],
           "not_separable": []}
    for bid in ids:
        a, b = A.get(bid), B.get(bid)
        for arm, r in (("A", a), ("B", b)):
            if r is not None:
                out["not_separable"] += ["%s %s: %s at %s" % (arm, bid, k[0], k[1]) for k in not_separable(r)]
        if bid in nl:
            a, b = strip_kind6(a), strip_kind6(b)
        bo = board_outcome(a, b)
        o = bo["outcome"]
        if o == "measure":
            o = "T" if (bid in nl and TRIM in reads) else compare(a, b, measure)
        if o == "W" and bid in ob and reads:
            o = "T"
            out["one_build_ties"].append(bid)
        if bo["kind8"]:
            out["kind8"][bo["kind8"]].append(bid)
            out["attempts"][bid] = bo["attempts"]
        if bo["listed"]:
            out["listed"][bid] = bo["listed"]
            (out["f10_ties"] if bo["listed"] == "F10" else out["a_judge_ties"]).append(bid)
        if bo["cap"] or bid in nl:
            out["drop_cap_boards"].append(bid)
        out["boards"][bid] = o
        if o in ("W", "L", "T"):
            out[o] += 1
        elif o == "drop":
            out["dropped"].append(bid)
        else:
            out["held"].append(bid)
    out["n"], out["d"] = out["W"] + out["L"], out["W"] - out["L"]
    out["drop_cap_boards"] = sorted(out["drop_cap_boards"])
    return out


def random_kind8(reruns, kind8_b):
    """M26 U (user's choice 17:46 item 4; coordinator 17:49): arm B's kind-8 boards whose solo rerun on the same input
    passed (the set's kind8_reruns.jsonl, one line per rerun {id, arm, step, where, ok, ...}; J 18:37) -> sorted ids."""
    passed = {x.get("id") for x in reruns or [] if x.get("arm") == "B" and x.get("ok") is True}
    return sorted(i for i in set(kind8_b) if i in passed)


def near_miss(W, L):
    """v2 Form 1 look 1's near miss: n >= 5, d > 0, 4 d^2 >= 9 n (read directly; l0_table.near15 also excludes go2)."""
    n, d = W + L, W - L
    return n >= 5 and d > 0 and 4 * d * d >= 9 * n


def form1_look1(w, l, lclause=False, random_kind8_b=0):
    """v2 2.1 Form 1, look 1 (w = W, l = L of arm B): Kill when n >= 1 and W <= L; Go on go2 (and 4L <= W when the
    gate's L clause applies); near miss; else Between. M26 U: a Kill that would not hold with arm B's random kind-8
    boards (random_kind8_b of the L) taken out reads Between; a random kind 8 never helps toward Go or a near miss."""
    if w + l >= 1 and w <= l:
        lr = l - int(random_kind8_b or 0)
        if random_kind8_b and not (w + lr >= 1 and w <= lr):
            return "Between"
        return "Kill"
    if L.go2(w, l) and (not lclause or L.lclause(w, l)):
        return "Go"
    if near_miss(w, l):
        return "near miss"
    return "Between"


def form3_verdict(g1, g2, g3, g4, switch_ran=None, kinds_first_rows=None, g1_fail_boards=(), random_b=()):
    """v2 2.3 Form 3. g1 / g2 / g3: whether each gate holds; g4 {measure: (W, L)}. A failing G1, G2 or G3 is Kill,
    except (M26 U) a G1 failure resting only on arm B's random kind-8 boards, with G2 and G3 holding: Between, the
    boards listed. A G4 measure on its kill line (n >= 1, d <= 0, d^2 >= 4n) is Kill. G4 holds when W >= L on every
    measure, L = W + 1 allowed on one measure only; otherwise Between. M21 (K_A.md:292): with n = 0 on every G4 measure
    the Go is printed "Go, inert on this set", with the number of boards where the switched code ran and, per kind, B's
    first-row count beside A's. -> {verdict, switch_ran_boards, kinds_first_rows, short_measures, kill_measures,
    g1_random_boards}."""
    out = {"switch_ran_boards": switch_ran, "kinds_first_rows": kinds_first_rows, "short_measures": [],
           "kill_measures": [], "g1_random_boards": []}
    fb, rb = set(g1_fail_boards or ()), set(random_b or ())
    if not g1:
        if fb and fb <= rb and g2 and g3:
            out.update(verdict="Between", g1_random_boards=sorted(fb))
            return out
        out["verdict"] = "Kill"
        return out
    if not (g2 and g3):
        out["verdict"] = "Kill"
        return out
    for m, (w, l) in sorted(g4.items()):
        if L.kill2(w, l):
            out["kill_measures"].append(m)
        elif l == w + 1:
            out["short_measures"].append(m)
        elif l > w:
            out["short_measures"].append(m)
            out.setdefault("over_measures", []).append(m)
    if out["kill_measures"]:
        out["verdict"] = "Kill"
    elif out.get("over_measures") or len(out["short_measures"]) > 1:
        out["verdict"] = "Between"
    elif all(w + l == 0 for w, l in g4.values()):
        out["verdict"] = "Go, inert on this set"
    else:
        out["verdict"] = "Go"
    return out


def family_count(entries, idea):
    """AUDIT_MERGED M18 (K_A.md:252, K-B-36): an idea's family count, taken from the idea log: every tested idea logged
    under the idea's item, every tested idea of an item that an entry of the idea's item names as aiming at the same
    failure (same_failure_items), and every tested idea naming the same family. The idea-log form is assumed: entries
    {idea, item, family, tested, same_failure_items} (line for the coordinator). An idea not in the log raises."""
    me = [e for e in entries if e.get("idea") == idea]
    if not me:
        raise ValueError("idea %r is not in the idea log" % (idea,))
    item, fam = me[0].get("item"), me[0].get("family")
    items = {item} | {x for e in entries if e.get("item") == item for x in (e.get("same_failure_items") or [])}
    ids = {e.get("idea") for e in entries if e.get("tested") is True
           and (e.get("item") in items or (fam is not None and e.get("family") == fam))}
    return len(ids)


def cap_of(n):
    """v2 3.5 with AUDIT_MERGED M08: the drop cap of a set of n distinct boards, max(2, floor(n / 50)); 1 under 20."""
    return 1 if n < 20 else max(2, n // 50)


def drop_cap(sets, dropped, pin_marked=(), no_length=(), tie_drops=()):
    """v2 3.5 drop cap, per set and over the look (AUDIT_MERGED M08: N counts distinct ids, a drop counts once).
    sets {name: [ids]}; dropped: the boards dropped in the look; pin_marked: boards the pin job dropped (M46 U, user's
    choice 11-16 17:46 item 8: outside N and outside the drop count); no_length: boards with no like-for-like length
    (M12 U: they count in the drop cap); tie_drops: boards tied on arm A's lone kind 8 (F10, AUDIT_HELPS_CHECK M25
    accepted 18:2x) and the M49 / M60 ties (J2's reading, line R2-1): they count as drops.
    -> {"N", "cap", "drops", "over", "per_set": {name: {"N", "cap", "drops", "over"}}}; over: over the look's cap or
    over any set's own."""
    pin = set(pin_marked)
    D = (set(dropped) | set(no_length) | set(tie_drops)) - pin
    per = {}
    for name, ids in sets.items():
        s = set(ids) - pin
        dn = len(D & s)
        per[name] = {"N": len(s), "cap": cap_of(len(s)), "drops": dn, "over": dn > cap_of(len(s))}
    allids = set().union(*[set(v) for v in sets.values()]) - pin if sets else set()
    N = len(allids)
    over = len(D) > cap_of(N) or any(v["over"] for v in per.values())
    return {"N": N, "cap": cap_of(N), "drops": len(D), "over": over, "per_set": per}


def form1_kill_line(W, L):
    """v2 Form 1's Kill line: n >= 1 and W <= L."""
    return W + L >= 1 and W <= L


def void_or_kill(verdict, over, W, L, n_dropped, kill_line=form1_kill_line):
    """v2 3.5 with AUDIT_MERGED M08: a look over the drop cap is VOID, except a Kill whose Kill line still holds with
    every dropped board read as a W of arm B. Under the cap the verdict stands. kill_line(W, L) -> bool is the form's
    line (Form 1's by default)."""
    if not over:
        return verdict
    if verdict == "Kill" and kill_line(W + n_dropped, L):
        return "Kill"
    return "VOID"


def pooled_drops(d1, d2, n1, n2):
    """AUDIT_MERGED M09 with the AUDIT_HELPS_CHECK M09 stricter text (accepted 18:2x): the drops of look 1 and look 2
    pooled once, against look 1's N; each look also against its own cap. A board dropped in look 1 and judged in look 2
    is read both ways (both_ways): as dropped and on look 2's seeds; stricter_verdict picks the verdict."""
    s1, s2 = set(d1), set(d2)
    pooled = sorted(s1 | s2)
    cap = cap_of(n1)
    return {"pooled": pooled, "both_ways": sorted(s1 - s2), "count": len(pooled), "cap": cap, "over": len(pooled) > cap,
            "look1_over": len(s1) > cap_of(n1), "look2_over": len(s2) > cap_of(n2)}


# v2 4.2's order, strictest first (AUDIT_HELPS_CHECK M09): Kill; Between / final between / Form 2's band / not adopted;
# near miss; Go
VERDICT_RANK = {"Kill": 0, "Between": 1, "final between": 1, "Form 2's band": 1, "not adopted": 1, "near miss": 2,
                "Go": 3, "Go, inert on this set": 3}


def stricter_verdict(a, b):
    """The stricter of two readings of one look in v2 4.2's order; equal rank keeps a. An unknown verdict raises."""
    for v in (a, b):
        if v not in VERDICT_RANK:
            raise ValueError("verdict %r is not in v2 4.2's order" % (v,))
    return b if VERDICT_RANK[b] < VERDICT_RANK[a] else a


def after_invalid(reading):
    """A look the validity checker fails (AUDIT_MERGED M24, J_A.md:147): no verdict, recorded as invalid; `reading` (the
    gate's lines on the rows as they stand) is printed under "invalid, for the director", never as a verdict. A Kill
    reading leaves the idea's remaining look only with the director's written line that the cause of the FAIL lay
    outside the arm under test."""
    return {"verdict": None, "status": "invalid", "heading": "invalid, for the director", "reading": reading,
            "director_line_needed": reading == "Kill", "look2": LOOK2_AFTER_VOID_OR_INVALID}


def attempts(r):
    return [{"step": s["step"], "where": s["where"], "tries": s["tries"]} for s in failed_steps(r)]


def board_outcome(a, b):
    """One board, arm B against arm A (v2 3.3 / 3.4 with F10, M25, M52 U, M64).
    -> {"outcome": W | L | T | drop | hold | measure, "kind8": None | "A" | "B", "listed": None | why the tie is printed
    by name, "cap": counts in the v2 3.5 drop cap, "attempts": {"A": [...], "B": [...]}, "states": (A's, B's)}."""
    sa, sb = arm_state(a)["state"], arm_state(b)["state"]
    out = {"outcome": None, "kind8": None, "listed": None, "cap": False,
           "attempts": {"A": attempts(a), "B": attempts(b)}, "states": (sa, sb)}
    if "no_row" in (sa, sb) or "tool_short" in (sa, sb) or "not_separable" in (sa, sb):
        out["outcome"] = "hold"
    elif "shared3" in (sa, sb):
        out.update(outcome="drop", cap=True)
    elif sa == "ok" and sb == "ok":
        out["outcome"] = "measure"
    elif sa == "tool3" and sb == "tool3":
        out.update(outcome="drop", cap=True)
    elif sa == "ok" and sb == "tool3":
        out.update(outcome="L", kind8="B")
    elif sa == "tool3" and sb == "ok":
        out.update(outcome="T", kind8="A", listed="F10", cap=True)
    elif sa == "own" and sb == "ok" and judge_own(a):
        # only arm A has the judge's or KiCad's own-failure row: a tie, listed; read as F10's tie, it counts in the drop
        # cap too (J2's reading, RULES_GAPS line for the director)
        out.update(outcome="T", listed=judge_own(a), cap=True)
    elif sa == "own" and sb == "ok":
        out["outcome"] = "W"
    elif sa == "ok" and sb == "own":
        out["outcome"] = "L"
    else:   # both own, or an own failure against a tool failure (3.3)
        out["outcome"] = "T"
    return out


# ---- the read-out command (coordinator 11-16 23:3x item 2): the pin gives the look's boards, marks, drops and holds

def pin_look(pin, set_name=None):
    """The look's boards from a pin read by l0_table.read_pin (its header lists checked against the board marks): every
    board of the set (the boards' "set"), less the boards the pin job dropped (AUDIT_MERGED M46 U: not in N and not in
    the drop count, listed by name) and the boards held for the director (RULES_GAPS 11-16 22:53: in no table, no count,
    not among the dropped). -> {ids, dropped, held, no_length, one_build, unstable}."""
    sets = sorted({str(s) for s in pin["set_of"].values()})
    if set_name is None and len(sets) > 1:
        raise SystemExit("pin %s holds sets %s: name the look's set (--set)" % (pin["id"], sets))
    in_set = sorted(b for b in pin["boards"] if set_name is None or str(pin["set_of"].get(b)) == set_name)
    if not in_set:
        raise SystemExit("pin %s has no board of set %s" % (pin["id"], set_name))
    keep = lambda v: [b for b in v if b in in_set]   # noqa: E731
    return {"ids": [b for b in in_set if b not in pin["out"]], "dropped": keep(pin["dropped"]), "held": keep(pin["held"]),
            "no_length": keep(pin["nolen"]), "one_build": keep(pin["onebuild"]), "unstable": keep(pin["unstable"])}


# the fields l0_table.rows adds to a row as written (the pack's verdicts, pcbnew connectivity, the pin's marks)
READER_KEYS = ("_e", "_out_unconnected", "_pin")


def load_arm(d, label, unreadable, later_read=None, read=None):
    """An arm's final rows (l0_table.rows: the cited pack's evaluate_row). A hard-tier row with a result (valid.hard_tier,
    bench's own test) carries its judge's record from the board's judge.json (RULES_GAPS 22:45, one place; coordinator
    23:3x): judge.json's kicad_steps join the row's and its fail_hard is read as a fail record (kind 8 at "hard"). When
    that judge.json is missing or unreadable the board has no row here (held) and "<label> <id>" goes to unreadable.
    JM:330 (coordinator 11-17 13:1x, L): each row read is checked against its id's first row in rows.jsonl (the fields
    the reader adds taken off); a row that is not the first goes to later_read as "<label> <id>" (a FAIL).
    L17 (coordinator 11-17; JM:319, JM 5.1): each judge.json opened (one that exists) goes to read, for the checker's
    coverage."""
    import valid as V
    R = L.rows(d)
    firsts = L.raw_rows(d)[0]
    for bid in sorted(R):
        r = R[bid]
        if r is not None and later_read is not None and bid in firsts and \
                {k: v for k, v in r.items() if k not in READER_KEYS} != firsts[bid]:
            later_read.append("%s %s" % (label, bid))
    for bid in sorted(R):
        r = R[bid]
        if not (V.hard_tier(r) and V.has_result(r)):
            continue
        if read is not None and os.path.exists(V.judge_json_path(d, bid)):
            read.append(V.judge_json_path(d, bid))
        j, err = V.read_judge_json(d, bid)
        if j is None:
            unreadable.append("%s %s" % (label, bid))
            R[bid] = None
            continue
        r["kicad_steps"] = list(r.get("kicad_steps") or []) + [s for s in (j.get("kicad_steps") or []) if isinstance(s, dict)]
        if isinstance(j.get("fail_hard"), dict):
            r["fail_hard"] = j["fail_hard"]
    return R


def _jsonl(p):
    import json
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def pool_ledger(dirs):
    """The pool ledgers the arms' set.json name (pool.ledger; run_set and box/pool.py) -> (events of the readable ones in
    order, [ledgers named that do not exist or do not read]). A set with no set.json or no pool block names none."""
    ev, unread, seen = [], [], []
    for d in dirs:
        p = ledger_of(d)
        if not p or p in seen:
            continue
        seen.append(p)
        try:
            ev += _jsonl(p)
        except (OSError, ValueError):
            unread.append(p)
            continue
        if not os.path.exists(p):
            unread.append(p)
    return ev, unread


def ledger_of(d):
    """The pool ledger a set's set.json names (pool.ledger), or None (no set.json, no pool block)."""
    import json
    try:
        with open(os.path.join(d, "set.json"), encoding="utf-8") as f:
            pb = json.load(f).get("pool")
    except (OSError, ValueError, AttributeError):
        return None
    return pb.get("ledger") if isinstance(pb, dict) else None


def ledger_closed(d):
    """JUDGE_MERGED 5.3, JM:329 (coordinator 11-17, L11): "Rows already finished are kept and nobody opens them: the
    read-out and valid.py refuse a set whose ledger is not closed". -> the reasons the set is not closed ([] = closed):
    - the close step ran: CLOSED.json with a close (run_set.close_set; valid 5.3d); no VOID.json; no RUN_STOP.json;
    - the pool ledger its set.json names (run_set's or box/pool.py's) reads; it has no void event for this set, no run_stop
      after its last resume, and every job of this set started after its last resume (every job, when none) has its end
      or abort (or a run_stop) in the ledger. A named ledger that does not read cannot show the set closed."""
    import json
    import valid as V
    out = []
    cp = os.path.join(d, "CLOSED.json")
    if not os.path.exists(cp):
        out.append("no CLOSED.json (the close step has not run)")
    else:
        try:
            with open(cp, encoding="utf-8") as f:
                cl = json.load(f)
            if not (isinstance(cl, dict) and cl.get("closes")):
                out.append("CLOSED.json records no close")
        except (OSError, ValueError) as e:
            out.append("CLOSED.json unreadable (%s)" % type(e).__name__)
    if os.path.exists(os.path.join(d, "VOID.json")):
        out.append("VOID.json (the run is VOID, v2 F9)")
    if os.path.exists(os.path.join(d, "RUN_STOP.json")):
        out.append("RUN_STOP.json (stopped for its environment; it is resumed, v2 F9)")
    p = ledger_of(d)
    if not p:
        return out
    try:
        if not os.path.exists(p):
            raise OSError("missing")
        ev = _jsonl(p)
    except (OSError, ValueError):
        out.append("pool ledger %s not readable: the ledger cannot be shown closed" % p)
        return out
    me = V.norm(d)

    def names(e):   # the set roots an event names: root (a partner rerun's set_root), roots
        rs = [e.get("set_root") if e.get("partner") else e.get("root")] + list(e.get("roots") or [])
        return [V.norm(str(r)) for r in rs if r is not None]
    # this set's events; a run stop stops the whole pool, and an end without a root (t2r_pool's form) is matched by its key
    mine = [e for e in ev if isinstance(e, dict) and (not names(e) or me in names(e) or e.get("event") == "run_stop")]
    if any(e.get("event") == "void" for e in mine):
        out.append("pool ledger %s: a void event (the run is VOID, v2 F9)" % p)
    last = {k: max([i for i, e in enumerate(mine) if e.get("event") == k] or [-1]) for k in ("run_stop", "resume")}
    if last["run_stop"] > last["resume"]:
        out.append("pool ledger %s: a run_stop with no resume after it" % p)

    def key(e):
        return (e.get("q"), e.get("arm"), e.get("id"), e.get("attempt"), bool(e.get("partner")))
    fly = []
    for k in range(last["resume"] + 1, len(mine)):
        e = mine[k]
        if e.get("event") == "start" and me in names(e):
            if not any(y.get("event") in ("end", "abort", "run_stop") and key(y) == key(e) for y in mine[k + 1:]):
                fly.append("%s (%s, attempt %s)" % (e.get("id"), e.get("arm"), e.get("attempt")))
    if fly:
        out.append("pool ledger %s: jobs started after the last resume with no end: %s" % (p, ", ".join(fly)))
    return out


def resumed_pairs(ev, arm_of):
    """v2 F9 in the shared pool (B, coordinator 11-17 13:1x): the pairs the pool ledger's resume events name, for the
    arms of this look -> {id: [[arm, "old" | "new"], ...] in the pair's job order}: "old" the arm's job had ended before
    the stop (its row stands; a partner rerun ran beside the other arm), "new" the arm ran from fresh after the resume.
    A board resumed twice is given as its last resume names it."""
    import valid as V
    out = {}
    for e in ev:
        if e.get("event") != "resume":
            continue
        for p in e.get("pairs") or []:
            arms = [arm_of.get(V.norm(str(j.get("root")))) for j in p.get("jobs") or []]
            if not arms or None in arms:
                continue
            out[p.get("id")] = [[a, "old" if j.get("kind") == "partner" else "new"] for a, j in zip(arms, p["jobs"])]
    return out


def partner_reruns(ev, arm_of):
    """The partner reruns in the pool ledger (start events with partner true, root <set>/resume/<id>.r<k>, set_root the
    arm's set) -> [[arm, id, attempt, end | abort | None, error]] (valid.json partner_reruns' form)."""
    import valid as V

    def arm_at(e):
        r = e.get("set_root") if e.get("partner") else e.get("root")
        return arm_of.get(V.norm(str(r))) if r is not None else None
    out = []
    for k, e in enumerate(ev):
        if e.get("event") == "start" and e.get("partner") and arm_at(e) is not None:
            a = arm_at(e)
            term = next((y for y in ev[k + 1:] if y.get("event") in ("end", "abort") and y.get("partner")
                         and y.get("id") == e.get("id") and y.get("attempt") == e.get("attempt") and arm_at(y) == a), None)
            out.append([a, e.get("id"), e.get("attempt"), term.get("event") if term else None, (term or {}).get("error")])
    return out


def foreign_rows(d, ids):
    """Final RUN_RECORDS rule 6 line 4 ("The read-out lists the marked rows per arm"; coordinator 12:5x, L5): the boards
    of ids whose run record (boards/<id>/RUNARGS.json) is marked foreign_load true -> (marked, unread: no run record, or
    one without a boolean foreign_load)."""
    import json
    marked, unread = [], []
    for b in ids:
        try:
            with open(L.board_file(d, b, "RUNARGS.json"), encoding="utf-8") as f:
                fl = json.load(f).get("foreign_load")
        except (OSError, ValueError, AttributeError):
            fl = None
        if fl is True:
            marked.append(b)
        elif fl is not False:
            unread.append(b)
    return marked, unread


def resumed_md(later, rp, pr, fl, fu, ledger_unread):
    """LOOK.md's lines for the later rows (JM:330), the resumed pairs (JM:329, one line per board), the partner reruns,
    the foreign_load rows per arm (rule 6 line 4) and the pool ledgers not read."""
    per_arm = lambda m: "; ".join("%s %s" % (k, ", ".join(m[k]) or "none") for k in ("A", "B"))   # noqa: E731
    md = ["Later rows, not read (JUDGE_MERGED 5.3, JM:330: where an id has more than one row, the first is the row): %s." % (
        "; ".join("%s %s row %d" % (a, i, n) for a, i, n in later) or "none"), ""]
    if rp:
        md += ["Resumed pairs (v2 F9; the pool ledger's resume events):"]
        md += ["- %s: resumed pair, JM:329: %s" % (b, ", ".join(
            "%s %s" % (a, "the row before the stop" if k == "old" else "the row run from fresh after the resume") for a, k in rp[b]))
            for b in sorted(rp)] + [""]
    else:
        md += ["Resumed pairs (v2 F9; the pool ledger's resume events): none.", ""]
    md += ["Partner reruns (v2 F9, B: their rows in rows_resume.jsonl, never read): %s." % ("; ".join(
        "%s %s attempt %s %s%s" % (a, i, n, t or "no end", " (%s)" % err if err else "") for a, i, n, t, err in pr) or "none"), ""]
    if ledger_unread:
        md += ["Pool ledger not readable, resumed pairs and partner reruns not listed: %s." % "; ".join(ledger_unread), ""]
    md += ["Rows marked foreign_load in their run record (RUN_RECORDS rule 6 line 4), read as they are: %s." % per_arm(fl),
           "Run record missing or without foreign_load: %s." % per_arm(fu), ""]
    return md


HELD_HEADING = ("Held for the director (RULES_GAPS 11-16 22:53), in no table and no count, given whole "
                "(PIN_SCHEMA_AUDIT 3.5):")


def held_lines(held, stopped):
    """Each held board's report as the pin header gives it (own_project_stopped), every failure leaf by leaf with its
    net_classes, no leaf picked out."""
    import json
    md = []
    for b in held:
        e = stopped.get(b)
        if not isinstance(e, dict):
            md.append("- %s: no report in the pin header (own_project_stopped)" % b)
            continue
        md.append("- %s: %s; stop %s" % (b, e.get("status"), json.dumps(e.get("stop"))))
        for f in e.get("failures") or []:
            c = f.get("condition")
            md += ["  - condition %s, leaf %s" % (c, json.dumps(x)) for x in f.get("leaves") or []]
            if "net_classes" in f:
                md.append("  - condition %s, net_classes %s" % (c, json.dumps(f["net_classes"], sort_keys=True)))
            md += ["  - condition %s, %s %s" % (c, k, json.dumps(v, sort_keys=True)) for k, v in sorted(f.items())
                   if k not in ("condition", "leaves", "net_classes")]
        md += ["  - %s %s" % (k, json.dumps(v, sort_keys=True)) for k, v in sorted(e.items()) if k not in ("status", "stop", "failures")]
    return md


def main(argv=None):
    """readout.py look <arm A set> <arm B set> --code <pack> --pin-manifest <REF_PIN_<id>.json> --out <dir>
         [--set NAME] [--measure M] [--lclause] [--valid <valid.py JSON>]
    v2 2.1 Form 1, look 1, on one measure: the boards, marks, drops and holds from the pin; W / L / T by look_counts;
    random kind 8 of arm B from B's kind8_reruns.jsonl (M26 U); the drop cap (M08, M46 U, M12 U, F10); VOID or the
    Kill kept. Writes LOOK.json and LOOK.md; with a validity FAIL (M24) only LOOK.md, under "invalid, for the director",
    and returns 1. Form 3 (its G1-G3 come from the gate) is form3_verdict's, not this command's.
    L (11-17): an id's first row is read (JM:330); a row read that is not its id's first is a FAIL: only LOOK.md, no
    verdict, return 1; later rows, the pool ledger's resumed pairs ("resumed pair, JM:329", one line per board) and
    partner reruns (v2 F9, B; coordinator 13:1x) and the foreign_load rows per arm (RUN_RECORDS rule 6 line 4;
    coordinator 12:5x) are listed. L11 (11-17): a set whose ledger is not closed (ledger_closed) is refused before any row
    is read (JM:329): LOOK.md only, rc 1. L12 (11-17): no verdict without a tools/valid.py PASS file covering the rows,
    set.json, CLOSED.json, the pool ledgers and the run records read (JM 5.1): with no --valid, LOOK.md only with the
    reading as not a verdict, rc 1. L17 (11-17; JM:319): the coverage takes in the hard-tier judge.json files read and
    arm B's kind8_reruns.jsonl (recorded "absent" by valid.py when it does not exist); order: set closed -> kind8
    reruns -> valid.py -> read-out."""
    import argparse
    import hashlib
    import json
    ap = argparse.ArgumentParser(prog="readout.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    lk = sub.add_parser("look")
    lk.add_argument("a", help="arm A's set dir (the baseline)")
    lk.add_argument("b", help="arm B's set dir (the change)")
    lk.add_argument("--code", required=True, help="the judge pack's code dir (router/py/bench.py: evaluate_row)")
    lk.add_argument("--pin-manifest", required=True)
    lk.add_argument("--set", help="the look's set among the pin's (needed when the pin holds more than one)")
    lk.add_argument("--measure", default="a", choices=sorted(L.MEASURE_PIN_FIELDS))
    lk.add_argument("--lclause", action="store_true", help="the gate's L clause applies (4L <= W for Go)")
    lk.add_argument("--valid", help="tools/valid.py's JSON for these rows (JUDGE_MERGED 5.1)")
    lk.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    import bench as _bench
    L.BENCH = _bench
    import valid as V
    pin = L.read_pin(a.pin_manifest)
    pl = pin_look(pin, a.set)
    ids = pl["ids"]
    hs = pin["header"].get("sets") or {}
    n_h = (hs.get(a.set) or {}).get("n") if a.set in hs else (pin["header"].get("n") if len(hs) <= 1 else None)
    if n_h is not None and n_h != len(ids):
        raise SystemExit("pin %s header n %s differs from the look's boards after drops and holds (%d)" % (pin["id"], n_h, len(ids)))
    # JM:329 (coordinator 11-17, L11): a set whose ledger is not closed is refused before any of its rows is read
    nc = [(lab, x) for lab, d in (("A", a.a), ("B", a.b)) for x in ledger_closed(d)]
    if nc:
        os.makedirs(a.out, exist_ok=True)
        md = ["# Look read-out (tools/readout.py look)", "",
              "READ-OUT FAIL (JUDGE_MERGED 5.3, JM:329: the read-out and valid.py refuse a set whose ledger is not "
              "closed); no verdict is printed:"] + ["- %s: %s" % x for x in nc] + [
              "", "No row of either arm was read. Arm A: %s; arm B: %s." % (a.a, a.b)]
        with open(os.path.join(a.out, "LOOK.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(md) + "\n")
        print("\n".join(md))
        return 1
    unread, later_read, jread = [], [], []
    A, B = load_arm(a.a, "A", unread, later_read, jread), load_arm(a.b, "B", unread, later_read, jread)
    later = [["A"] + x for x in L.later_rows(a.a)] + [["B"] + x for x in L.later_rows(a.b)]
    if later_read:   # JM:330 "A later row read as the result is a FAIL" (coordinator 11-17 13:1x)
        os.makedirs(a.out, exist_ok=True)
        md = ["# Look read-out (tools/readout.py look)", "",
              "READ-OUT FAIL: a later row read as the result (JUDGE_MERGED 5.3, JM:330): %s" % "; ".join(later_read), "",
              "No verdict is printed: where an id has more than one row, the first is the row.", "",
              "Later rows: %s." % ("; ".join("%s %s row %d" % (x, i, n) for x, i, n in later) or "none")]
        with open(os.path.join(a.out, "LOOK.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(md) + "\n")
        print("\n".join(md))
        return 1
    # v2 F9 B (coordinator 13:1x): the resumed pairs and partner reruns from the pool ledger; rule 6 line 4 (12:5x, L5)
    arm_of = {V.norm(a.a): "A", V.norm(a.b): "B"}
    pev, ledger_unread = pool_ledger([a.a, a.b])
    rp, pr = resumed_pairs(pev, arm_of), partner_reruns(pev, arm_of)
    fl, fu = {}, {}
    for lab, d, R in (("A", a.a, A), ("B", a.b, B)):
        fl[lab], fu[lab] = foreign_rows(d, [b for b in ids if b in R])
    l_md = resumed_md(later, rp, pr, fl, fu, ledger_unread)
    outside = {lab: sorted(i for i in R if i not in ids) for lab, R in (("A", A), ("B", B))}
    lc = look_counts(A, B, ids, a.measure, no_length=pl["no_length"], one_build=pl["one_build"])
    rk = random_kind8(_jsonl(os.path.join(a.b, "kind8_reruns.jsonl")), lc["kind8"]["B"])
    f1 = form1_look1(lc["W"], lc["L"], lclause=a.lclause, random_kind8_b=len(rk))
    sname = a.set or (sorted({str(s) for s in pin["set_of"].values()}) or ["look"])[0]
    dc = drop_cap({sname: ids}, lc["dropped"], pin_marked=pl["dropped"], no_length=pl["no_length"],
                  tie_drops=lc["f10_ties"] + lc["a_judge_ties"])
    dc["boards"] = lc["drop_cap_boards"]
    verdict = void_or_kill(f1, dc["over"], lc["W"], lc["L"], dc["drops"])
    with open(a.pin_manifest, "rb") as f:
        pin_sha = hashlib.sha256(f.read()).hexdigest()
    jn = lambda v: ", ".join(v) or "none"   # noqa: E731
    pin_md = ["Pin %s: this look's boards %d (set %s); dropped in the pin job, not in N and not in the drop count (v2 3.5, "
              "M46 U): %s; no like-for-like length (M12 U): %s; reference unstable, one build (M46): %s; reference "
              "unstable: %s." % (pin["id"], len(ids), sname, jn(pl["dropped"]), jn(pl["no_length"]), jn(pl["one_build"]),
                                 jn(pl["unstable"])),
              "Manifest %s sha256 %s." % (os.path.basename(a.pin_manifest), pin_sha[:16]), ""]
    # JM 1.5 (AUDIT_MERGED M45; K, coordinator 12:2x): a board a confirmation made unstable is in the register, not in the
    # manifest's header; its rows carry the register's further value sets (ref_register_sets), which evaluate_row reads
    # read from the rows files themselves, so a board held here (no hard-tier judge record) is listed too
    reg_unstable = {lab: sorted({r.get("id") for r in _jsonl(os.path.join(d, "rows.jsonl"))
                                 if isinstance(r, dict) and r.get("ref_register_sets")})
                    for lab, d in (("A", a.a), ("B", a.b))}
    pin_md[-1:-1] = ["Reference unstable by the confirmation register (JUDGE_MERGED 1.5, AUDIT_MERGED M45; rows that carry "
                     "ref_register_sets, every value set read by evaluate_row; K, coordinator 12:2x): %s." % (
                         "; ".join("%s: %s" % (k, ", ".join(v)) for k, v in reg_unstable.items() if v) or "none")]
    stopped = pin["header"].get("own_project_stopped") or {}
    held_md = ([HELD_HEADING] + held_lines(pl["held"], stopped) + [""]) if pl["held"] else []
    hard_md = ["Hard-tier judge record missing or unreadable, board held (RULES_GAPS 22:45; coordinator 23:3x): %s" % jn(unread), ""]
    # JM 5.1: "A file the read-out reads and the checker does not cover makes the result FAIL" (L12, 11-17: the files
    # this read-out reads besides the rows: set.json, CLOSED.json, the pool ledgers, the run records it lists; L17,
    # 11-17, JM:319: the hard-tier judge.json files it opened and arm B's kind8_reruns.jsonl, read whether or not it
    # exists: valid.py records a missing one "absent", and one written after valid.py FAILs. The order is set closed ->
    # kind8 reruns -> valid.py -> read-out)
    reads = [os.path.join(a.a, "rows.jsonl"), os.path.join(a.b, "rows.jsonl")]
    for d in (a.a, a.b):
        reads += [p for p in (os.path.join(d, "set.json"), os.path.join(d, "CLOSED.json"), ledger_of(d)) if p and os.path.exists(p)]
        reads += [p for p in (L.board_file(d, b, "RUNARGS.json") for b in ids) if os.path.exists(p)]
    reads += jread + [os.path.join(a.b, "kind8_reruns.jsonl")]
    reads = list(dict.fromkeys(reads))
    os.makedirs(a.out, exist_ok=True)
    if a.valid:
        vok, vprobs = V.readout_check(a.valid, reads)
    else:
        vok, vprobs = None, []
    if vok is None:   # L12 (coordinator 11-17): a verdict needs tools/valid.py PASS (JM 5.1)
        md = ["# Look read-out (tools/readout.py look)", "",
              "NO VERDICT: no tools/valid.py file given (JUDGE_MERGED 5.1: the checker runs before the read-out; a verdict "
              "needs its PASS).", "",
              "The reading on the rows as they stand, not a verdict: %s (Form 1 look 1, measure %s; W %d, L %d, T %d)." % (
                  verdict, a.measure, lc["W"], lc["L"], lc["T"]), ""] + pin_md + held_md + hard_md + l_md
        with open(os.path.join(a.out, "LOOK.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(md) + "\n")
        print("\n".join(md))
        return 1
    if vok is False:
        inv = after_invalid(verdict)
        md = ["# Look read-out (tools/readout.py look)", "", "VALIDITY FAIL (tools/valid.py file %s, JUDGE_MERGED 5.1): no "
              "verdict is printed." % a.valid, ""] + ["- " + x for x in vprobs] + [
              "", "## invalid, for the director", "",
              "This look has no verdict and is recorded as invalid (AUDIT_MERGED M24, J_A.md:147).", "",
              "The reading on the rows as they stand: %s (Form 1 look 1, measure %s; W %d, L %d, T %d)." % (
                  verdict, a.measure, lc["W"], lc["L"], lc["T"]), ""]
        if inv["director_line_needed"]:
            md += ["That reading is a Kill: the idea's remaining look needs the director's written line that the cause of "
                   "the validity FAIL lay outside the arm under test.", ""]
        md += ["The look after it (K_A.md:121, v2 4.2): %s." % inv["look2"], ""] + pin_md + held_md + hard_md + l_md
        with open(os.path.join(a.out, "LOOK.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(md) + "\n")
        return 1
    validity = ("Validity: tools/valid.py PASS, file %s, covering both arms' rows files, set.json, CLOSED.json, pool "
                "ledgers, run records, hard-tier judge.json files and arm B's kind8_reruns.jsonl (present, or recorded "
                "absent) (%d files)." % (a.valid, len(reads)))
    att = ["%s %s %s at %s %s" % (b, arm, s["step"], s["where"], json.dumps(s["tries"]))
           for b, per in sorted(lc["attempts"].items()) for arm in ("A", "B") for s in per[arm]]
    ph = pin["header"]
    md = ["# Look read-out (tools/readout.py look)", "", validity, "",
          "Verdict (v2 2.1 Form 1 look 1, measure %s): %s" % (a.measure, verdict) + (
              "" if verdict == f1 else " (Form 1 reads %s; over the drop cap, v2 3.5 with M08)" % f1), "",
          "W %d, L %d, T %d (n %d, d %d)" % (lc["W"], lc["L"], lc["T"], lc["n"], lc["d"]), "",
          "Pin fields this measure reads (A1, AUDIT_MERGED M58): %s." % (", ".join(L.MEASURE_PIN_FIELDS[a.measure]) or "none"), "",
          "Random kind 8 of arm B (M26 U, its solo rerun passed): %s" % jn(rk), "",
          "Kind 8 (v2 3.4) with every attempt per arm (M26 D): %s" % ("; ".join(att) or "none"), "",
          "Ties listed by name: F10 %s; arm A's judge failure (M49 / M60) %s; one build (M46) %s." % (
              jn(lc["f10_ties"]), jn(lc["a_judge_ties"]), jn(lc["one_build_ties"])), "",
          "Held in this look (no row, a KiCad step short of 3 attempts, a failed old record whose instances are not "
          "separable, or no hard-tier judge record): %s" % jn(lc["held"]), "",
          "%s (R2-21 follow-up, coordinator 02:3x: records without call_id, a step key known to collide held by two or "
          "more of them; listed apart, not in the table): %s" % (V.NOT_SEPARABLE_MARK, "; ".join(lc["not_separable"]) or "none"), "",
          "Drop cap (v2 3.5 with AUDIT_MERGED M08): N %d, cap %d, drops %d: %s; %s." % (
              dc["N"], dc["cap"], dc["drops"], jn(dc["boards"]), "over" if dc["over"] else "not over"),
          "The pin header's drop_cap is %s for n %s%s." % (ph.get("drop_cap"), ph.get("n"), "" if ph.get("drop_cap") == dc["cap"] else (
              "; this read-out uses v2 3.5 with M08 (1 under 20 boards, else max(2, N // 50))")), ""] + pin_md + held_md + hard_md + l_md
    if any(outside.values()):
        md += ["Rows outside the look's boards, not read: %s." % "; ".join("%s %s" % (k, ", ".join(v)) for k, v in outside.items() if v), ""]
    md += ["Boards: %s." % ", ".join("%s %s" % (b, o) for b, o in sorted(lc["boards"].items()))]
    res = {"look": {"form": 1, "look": 1, "measure": a.measure, "lclause": a.lclause},
           "pin": {"id": pin["id"], "manifest": a.pin_manifest, "sha256": pin_sha}, "set": sname, "ids": ids,
           "pin_dropped": pl["dropped"], "held_for_director": {b: stopped.get(b) for b in pl["held"]},
           "no_length": pl["no_length"], "one_build": pl["one_build"], "unstable": pl["unstable"],
           "register_unstable": reg_unstable, "counts": lc,
           "random_kind8_b": rk, "form1": f1, "verdict": verdict, "drop_cap": dc, "pin_header_drop_cap": ph.get("drop_cap"),
           "hard_judge_unreadable": unread, "rows_outside": outside, "validity": validity,
           "later_rows": later, "resumed_pairs": rp, "partner_reruns": pr, "pool_ledger_unread": ledger_unread,
           "foreign_load": fl, "foreign_load_unread": fu}
    with open(os.path.join(a.out, "LOOK.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    with open(os.path.join(a.out, "LOOK.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
