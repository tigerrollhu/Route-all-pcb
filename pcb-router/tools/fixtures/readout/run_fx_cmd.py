"""FX-READOUT command cases (J2, 11-16): `tools/readout.py look` against expected_cmd.json, written before the code.

  venv python -I -B tools/fixtures/readout/run_fx_cmd.py --work DIR      exit 0 PASS, 1 FAIL; one line per case

The tree (two arms' sets, a stub code package, the pin, a validity file) is written under --work; nothing is deleted.
Every case runs on its own: code not built yet is that case's FAIL, never a pass.
"""
import contextlib
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, TOOLS)

RESULTS = []
FAB_TYPES = ("fab_floor_width", "fab_floor_clearance", "impedance_neck", "pair_neck_mismatch")
HELD = "held for the director (RULES_GAPS 11-16 22:53): in no table until the director rules"
BENCH_STUB = '''"""FX-READOUT command stub of router/py/bench.py: evaluate_row returns the row's _fx_e."""


def evaluate_row(r, hs_dir=None, fr=False, human=None):
    return dict(r["_fx_e"])


def human_stats(wd):
    return {}


def stale_rows(rows):
    return {"before_v7": [], "no_fab": []}
'''


def case(name, fn, want):
    try:
        got = fn()
        ok = got == want
    except BaseException as ex:  # noqa: BLE001  (SystemExit included)
        got, ok = "raised %r" % (ex,), False
    RESULTS.append((name, ok, got, want))


def wtext(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def wjson(p, obj):
    wtext(p, json.dumps(obj, indent=1) + "\n")


def wjsonl(p, recs):
    wtext(p, "".join(json.dumps(r) + "\n" for r in recs))


def ok_step(name, where):
    return {"step": name, "where": where, "ok": True, "failed_s": 0.0,
            "tries": [{"try": 1, "rc": 0, "timeout": False, "s": 1.0, "report": True, "cause": None}]}


def bad_step(name, where, n):
    return {"step": name, "where": where, "ok": False, "failed_s": float(n),
            "tries": [{"try": k + 1, "rc": 1, "timeout": False, "s": 1.0, "report": False, "cause": "exit"} for k in range(n)]}


def row(bid, a_pass=True, no_length=False, hard=False):
    e = {"c1": True, "c2": True, "c3": a_pass and not no_length, "c5": True, "all4": a_pass and not no_length,
         "router_ok": True, "vias_ref": 6, "wl": 10.0, "wl_ref_ll": None if no_length else 11.0}
    return {"id": bid, "orig": ("x/hardtier_k9/%s/tuned.kicad_pcb" if hard else "x/%s.kicad_pcb") % bid,
            "kinds": ["missing measure"] if no_length else [], "crash": False, "unconnected": 0, "vias": 5,
            "wl_exact_mm": 10.0, "wl_ref_trim_mm": None if no_length else 11.0, "fab_floor_by_type": {t: 0 for t in FAB_TYPES},
            "kicad_steps": [ok_step("apply", "S6")], "kicad_steps_bench": [ok_step("fab_floor", "bench")], "_fx_e": e}


def pin(held_in_header=True):
    judged = {"vias_ref": 6, "wl_ref_trim_mm": 11.0, "wl_ref_trim_src": "pcbr-opt-human"}
    marks = {"h04": ["reference unstable"], "h05": ["no like-for-like length"], "h06": ["reference unstable, one build"]}
    boards = {"h%02d" % k: {"set": "ht", "judged": judged, "marks": marks.get("h%02d" % k, [])} for k in range(1, 7)}
    boards["h05"]["judged"] = dict(judged, wl_ref_trim_mm=None, wl_ref_trim_src=None)
    reason = "tool failure: a KiCad step failed on all 3 attempts in each of 3 jobs (last: drc)"
    boards["h07"] = {"set": "ht", "judged": None, "marks": ["tool failure"], "drop": {"reason": reason, "jobs": 3, "kind": "tool failure"}}
    boards["h08"] = {"set": "ht", "judged": None, "marks": ["own project check failed"], "drop": None,
                     "held": {"kind": "own project", "jobs": 1, "status": HELD, "reason": "own project check failed: condition 2"}}
    stopped = {"h08": {"status": HELD, "stop": None, "failures": [
        {"condition": "2", "leaves": [["GND", "clearance_nm", 200000, 150000], ["VCC", "track_width_nm", 250000, 200000]],
         "net_classes": {"GND": {"alone": "Default", "beside": "Power"}}}]}}
    header = {"boards": 7, "unstable": 1, "unstable_ids": ["h04"], "dropped": ["h07"], "no_like_for_like_length": ["h05"],
              "unstable_one_build": ["h06"], "dropped_count": 1, "n": 6, "drop_cap": 2, "drops": {"h07": reason},
              "held_for_director": ["h08"] if held_in_header else [], "own_project_stopped": stopped,
              "sets": {"ht": {"boards": 7, "dropped_count": 1, "n": 6, "drop_cap": 2}}}
    return {"pin_id": "PY", "format": 2, "set": "ht", "header": header, "boards": boards}


def closed(sd):
    """The set's close step ran (run_set.close_set's CLOSED.json)."""
    wjson(os.path.join(sd, "CLOSED.json"), {"closes": [{"t": "2026-11-17T00:00:00Z", "written": []}]})


KIND8 = "kind8_reruns.jsonl"
ABSENT = "absent"   # L17 (coordinator 11-17): valid.py's inputs entry for a kind8_reruns.jsonl that does not exist


def valid_file(work, name, dirs, extra=(), verdict="PASS", rows_only=False, drop=(), kind8_absent=True):
    """A tools/valid.py JSON (L, 11-17): every check ok (verdict PASS) or the first failing, inputs the sha256 of every
    file under the set dirs and of extra (rows_only: of the rows files only, the read-out's coverage before L12), less
    the paths in drop. L17 (11-17): a set dir with no kind8_reruns.jsonl has it recorded "absent", as valid.py records
    it (kind8_absent False: not recorded, the form before L17)."""
    import valid as VA
    files = list(extra)
    absent = []
    for d in dirs:
        if rows_only:
            files.append(os.path.join(d, "rows.jsonl"))
            continue
        for r, _, fs in os.walk(d):
            files += [os.path.join(r, f) for f in fs]
        if kind8_absent and not os.path.exists(os.path.join(d, KIND8)):
            absent.append(os.path.join(d, KIND8))
    dn = {VA.norm(x) for x in drop}
    inputs = {VA.norm(x): VA.sha256_file(x) for x in files if VA.norm(x) not in dn}
    inputs.update({VA.norm(x): ABSENT for x in absent if VA.norm(x) not in dn})
    p = os.path.join(work, "valid_%s.json" % name)
    wjson(p, {"verdict": verdict, "checks": {c: {"ok": verdict == "PASS" or c != VA.CHECKS[0], "problems": []}
                                             for c in VA.CHECKS},
              "inputs": inputs})
    return p


def build(work):
    code = os.path.join(work, "code")
    wtext(os.path.join(code, "router", "py", "bench.py"), BENCH_STUB)
    # R2-21 follow-up (coordinator 02:3x): A's h04 has old records (no call_id) of the judge extra strict_drc on ours and
    # on the human's board, both at bench and both passed: listed "old record: instances not separable", its outcome kept
    a4 = row("h04")
    a4["kicad_steps_bench"] = a4["kicad_steps_bench"] + [ok_step("strict_drc", "bench"), ok_step("strict_drc", "bench")]
    A = [row("h01", a_pass=False), row("h02", hard=True), row("h03"), a4, row("h05", no_length=True),
         row("h06", a_pass=False)]
    b3 = row("h03", hard=True)
    B = [row("h01"), row("h02"), b3, row("h04"), row("h05", no_length=True), row("h06")]
    sa, sb, sb2 = (os.path.join(work, "sets", x) for x in ("A", "B", "B2"))
    # K (coordinator 12:2x; M45 / M48): h02 is a board a confirmation made unstable; both arms' rows carry its register set
    for r in (A[1], B[1]):
        r["ref_register_sets"] = [{"vias_ref": 6, "wl_ref_trim_mm": 10.5, "wl_ref_trim_src": "pcbr-opt-human"}]
    for sd, rows in ((sa, A), (sb, B), (sb2, B)):
        wjsonl(os.path.join(sd, "rows.jsonl"), rows)
        closed(sd)   # L (11-17, coordinator L11): the read-out refuses a set whose ledger is not closed (JM:329)
    hard = {"all4": True, "c1": True, "c2": False, "c4": True, "c5": True,
            "kicad_steps": [ok_step("side", "hard"), bad_step("side_ref", "hard", 3)],
            "fail_hard": {"process": "kicad-python", "where": "hard", "step": "side_ref", "rcs": [1, 1, 1], "cause": "exit",
                          "tries": 3}}
    for sd in (sb, sb2):
        wjson(os.path.join(sd, "judge", "h03", "judge.json"), hard)
    # M26 U: B's solo rerun of h03 on the same input passed (J 18:37: kind8_reruns.jsonl at the set root); B2 has none
    wjsonl(os.path.join(sb, "kind8_reruns.jsonl"), [{"id": "h03", "arm": "B", "step": "side_ref", "where": "hard", "ok": True,
                                                     "tries": 1}])
    pins = os.path.join(work, "pins")
    wjson(os.path.join(pins, "REF_PIN_PY.json"), pin())
    wjson(os.path.join(pins, "REF_PIN_PY_bad.json"), pin(held_in_header=False))
    return code, sa, sb, sb2, pins


def build_l(work):
    """L's tree (11-17; coordinator 12:5x L5 and 13:1x B): two arms of the pin's set ht run by the shared pool and resumed.
    - Later rows (JM:330): A's h02 has a second row (A fails), B's h04 a second row (B fails); the first rows are read.
    - The pool ledger (set.json pool.ledger): one resume event naming two cut pairs: h03 (A's job ended: A's partner
      rerun, then B from fresh) and h06 (order B then A; B's job ended: B's partner rerun, which aborts, then A from
      fresh). The partner reruns' events have root <set>/resume/<id>.r1, set_root the set, partner true.
    - Run records (boards/<id>/RUNARGS.json): A h01 and B h05 marked foreign_load true; A h02's has no foreign_load,
      B h06 has none; every other false (RUN_RECORDS rule 6 line 4).
    - LC: the same rows, set.json naming a pool ledger that does not exist.
    - Every set closed (CLOSED.json) except where a variant says (L11, coordinator 11-17: JM:329 "the read-out and
      valid.py refuse a set whose ledger is not closed"): variants (the same rows, their own ledger in the same form):
      nc A has no CLOSED.json; ncl B's CLOSED.json records no close; void A has VOID.json; stop B has RUN_STOP.json;
      lstop the ledger ends at its run_stop (no resume); lfly the ledger's last job after the resume has no end; lvoid
      the ledger has a void event."""
    sa, sb = os.path.join(work, "sets_l", "A"), os.path.join(work, "sets_l", "B")
    A = [row("h01", a_pass=False), row("h02"), row("h03"), row("h04"), row("h05", no_length=True),
         row("h06", a_pass=False), row("h02", a_pass=False)]
    B = [row("h01"), row("h02"), row("h03"), row("h04"), row("h05", no_length=True), row("h06"), row("h04", a_pass=False)]
    led = os.path.join(work, "pool_l", "LEDGER.jsonl")

    def job_order(sa, sb):
        order = []
        for k, b in enumerate(["h01", "h02", "h03", "h04", "h05", "h06"]):
            order += [[sa, b], [sb, b]] if k % 2 == 0 else [[sb, b], [sa, b]]
        return order
    order = job_order(sa, sb)
    for sd, rows, marked, unread in ((sa, A, "h01", "h02"), (sb, B, "h05", "h06")):
        wjsonl(os.path.join(sd, "rows.jsonl"), rows)
        closed(sd)
        wjson(os.path.join(sd, "set.json"), {"pool": {"driver": "pool", "ledger": led, "workers": 2, "job_order": order}})
        for b in ("h01", "h02", "h03", "h04", "h05", "h06"):
            if sd == sb and b == unread:
                continue
            ra = {"id": b, "foreign_load": b == marked, "foreign": {"log": "FOREIGN.log", "samples": 1, "broken": int(b == marked)}}
            if b == unread:
                ra.pop("foreign_load")
            wjson(os.path.join(sd, "boards", b, "RUNARGS.json"), ra)

    def ledger(sa, sb):
        def ev(event, arm, b, att, root, **kw):   # two workers: h03's pair on worker 1, the rest on worker 0
            return dict({"run_id": "PL", "event": event, "q": "ht", "arm": arm, "id": b, "attempt": att,
                         "slot": 1 if b == "h03" else 0, "root": root}, **kw)
        E = [{"run_id": "PL", "event": "run", "roots": [sa, sb], "workers": 2}]
        for k, (sd, b) in enumerate(job_order(sa, sb)):
            arm = "off" if sd == sa else "on"
            E.append(ev("start", arm, b, 1, sd))
            if b in ("h03", "h06") and k % 2 == 1:
                continue   # the pair's second job was cut
            E.append(ev("end", arm, b, 1, sd))
        E.append({"run_id": "PL", "event": "run_stop", "why": "fixture"})
        pairs = [{"q": "ht", "id": "h03", "jobs": [{"arm": "off", "root": sa, "kind": "partner"}, {"arm": "on", "root": sb, "kind": "fresh"}]},
                 {"q": "ht", "id": "h06", "jobs": [{"arm": "on", "root": sb, "kind": "partner"}, {"arm": "off", "root": sa, "kind": "fresh"}]}]
        E.append({"run_id": "PL", "event": "resume", "cause": "fixture: the session ended", "stop": {"marker": "RUN_STOP"},
                  "roots": [sa, sb], "partials": [], "pairs": pairs})
        E.append({"run_id": "PL", "event": "run", "roots": [sa, sb], "workers": 2, "resume": True})
        for b, first, second in (("h03", sa, sb), ("h06", sb, sa)):
            fa, s2 = ("off" if first == sa else "on"), ("off" if second == sa else "on")
            pr = os.path.join(first, "resume", "%s.r1" % b)
            E.append(ev("start", fa, b, 2, pr, set_root=first, partner=True))
            E.append(ev("end", fa, b, 2, pr, set_root=first, partner=True) if b == "h03" else
                     ev("abort", fa, b, 2, pr, set_root=first, partner=True, error="fixture: the partner rerun failed"))
            E.append(ev("start", s2, b, 2, second))
            E.append(ev("end", s2, b, 2, second))
        return E
    wjsonl(led, ledger(sa, sb))
    ca, cb = os.path.join(work, "sets_l", "CA"), os.path.join(work, "sets_l", "CB")
    for sd, rows in ((ca, A), (cb, B)):
        wjsonl(os.path.join(sd, "rows.jsonl"), rows)
        closed(sd)
        wjson(os.path.join(sd, "set.json"), {"pool": {"driver": "pool", "ledger": os.path.join(work, "pool_l", "MISSING.jsonl")}})
    var = {}
    for name in ("nc", "ncl", "void", "stop", "lstop", "lfly", "lvoid"):
        va, vb = os.path.join(work, "sets_l", name + "_A"), os.path.join(work, "sets_l", name + "_B")
        vl = os.path.join(work, "pool_l", "LEDGER_%s.jsonl" % name)
        E = ledger(va, vb)
        if name == "lstop":
            E = E[:next(k for k, e in enumerate(E) if e["event"] == "run_stop") + 1]
        elif name == "lfly":
            E = E[:-1]
        elif name == "lvoid":
            E.append({"run_id": "PL", "event": "void", "roots": [va, vb], "diff": ["fixture"]})
        wjsonl(vl, E)
        for sd, rows in ((va, A), (vb, B)):
            wjsonl(os.path.join(sd, "rows.jsonl"), rows)
            wjson(os.path.join(sd, "set.json"), {"pool": {"driver": "pool", "ledger": vl, "workers": 2,
                                                          "job_order": job_order(va, vb)}})
            if not (name == "nc" and sd == va):
                closed(sd)
        if name == "ncl":
            wjson(os.path.join(vb, "CLOSED.json"), {})
        elif name == "void":
            wjson(os.path.join(va, "VOID.json"), {"diff": ["fixture"]})
        elif name == "stop":
            wjson(os.path.join(vb, "RUN_STOP.json"), {"rc": 79, "stop": "fixture"})
        var[name] = (va, vb)
    return sa, sb, ca, cb, var


def last_row_reader(orig):
    """The reader before JM:330's F7 fix (the last row of an id wins), over l0_table.rows's own fields."""
    def rows(d, pin=None):
        import l0_table as LT
        R = orig(d, pin)
        last = {}
        with open(os.path.join(d, "rows.jsonl"), encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    last[r["id"]] = r
        for i in list(R):
            if i in last:
                R[i] = dict(last[i], _e=LT.BENCH.evaluate_row(last[i]), _out_unconnected=None)
        return R
    return rows


def run_look(argv):
    import readout as RO
    out = argv[argv.index("--out") + 1]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        rc = RO.main(argv)
    js = md = None
    if os.path.exists(os.path.join(out, "LOOK.json")):
        js = json.load(open(os.path.join(out, "LOOK.json"), encoding="utf-8"))
    if os.path.exists(os.path.join(out, "LOOK.md")):
        md = open(os.path.join(out, "LOOK.md"), encoding="utf-8").read()
    return rc, js, md


def got_of(js, key):
    if key == "held_for_director":
        return sorted(js["held_for_director"])
    if key in ("boards", "W", "L", "T", "n", "d", "kind8", "one_build_ties", "not_separable"):
        return js["counts"][key]
    if key == "attempts_h03_B":
        return js["counts"]["attempts"]["h03"]["B"]
    if key == "drop_cap":
        return {k: js["drop_cap"][k] for k in ("N", "cap", "drops", "over")}
    if key == "pool_ledger_unread_n":
        return len(js["pool_ledger_unread"])
    return js[key]


def e2e(label, E, run):
    box = {}

    def get():
        if "r" not in box:
            try:
                box["r"] = run()
            except BaseException as ex:  # noqa: BLE001
                box["r"] = ex
        if isinstance(box["r"], BaseException):
            raise box["r"]
        return box["r"]
    if "raises" in E:
        def raised():
            try:
                run()
            except BaseException as ex:  # noqa: BLE001
                return type(ex).__name__
            return None
        case("%s raises" % label, raised, E["raises"])
        return
    case("%s return code" % label, lambda: get()[0], E["rc"])
    if E.get("json") is False:
        case("%s writes no LOOK.json" % label, lambda: get()[1] is None, True)
    for k, v in (E.get("want") or {}).items():
        case("%s %s" % (label, k), lambda k=k: got_of(get()[1], k), v)
    for s in E.get("md_contains", []):
        case("%s md contains %r" % (label, s), lambda s=s: s in (get()[2] or ""), True)
    for s in E.get("md_lacks", []):
        case("%s md lacks %r" % (label, s), lambda s=s: s not in (get()[2] or "x" + s), True)


def main(argv):
    work = argv[argv.index("--work") + 1]
    if os.path.exists(work):
        raise SystemExit("exists %s (give a new --work)" % work)
    exp = json.load(open(os.path.join(HERE, "expected_cmd.json"), encoding="utf-8"))
    code, sa, sb, sb2, pins = build(work)
    base = lambda b, name, p="REF_PIN_PY.json": ["look", sa, b, "--code", code, "--pin-manifest", os.path.join(pins, p),  # noqa: E731
                                                 "--set", "ht", "--measure", "a", "--out", os.path.join(work, "out", name)]
    # L12 (coordinator 11-17): a verdict needs tools/valid.py PASS (JM 5.1), so the two verdict cases get a PASS file
    e2e("cmd", exp["cmd"], lambda: run_look(base(sb, "cmd") + ["--valid", valid_file(work, "cmd", [sa, sb])]))
    e2e("cmd no rerun (B2)", exp["cmd_norerun"],
        lambda: run_look(base(sb2, "norerun") + ["--valid", valid_file(work, "norerun", [sa, sb2])]))

    def invalid():
        import valid as VA
        reads = [os.path.join(sa, "rows.jsonl"), os.path.join(sb, "rows.jsonl")]
        vf = os.path.join(work, "valid_fail.json")
        wjson(vf, {"verdict": "FAIL", "checks": {c: {"ok": c != VA.CHECKS[0], "problems": [] if c != VA.CHECKS[0] else ["fixture"]}
                                                 for c in VA.CHECKS},
                   "inputs": {VA.norm(x): VA.sha256_file(x) for x in reads}})
        return run_look(base(sb, "invalid") + ["--valid", vf])
    e2e("cmd invalid (M24)", exp["cmd_invalid"], invalid)
    e2e("cmd pin header and marks disagree", exp["cmd_bad_pin"], lambda: run_look(base(sb, "badpin", "REF_PIN_PY_bad.json")))
    # L (11-17): JM:330 first row, later rows listed, a later row read FAILs; v2 F9 B resumed pairs and partner reruns
    # listed (coordinator 13:1x); foreign_load rows per arm (RUN_RECORDS rule 6 line 4; coordinator 12:5x, L5)
    la, lb, lca, lcb, var = build_l(work)
    lbase = lambda x, y, name: ["look", x, y, "--code", code, "--pin-manifest", os.path.join(pins, "REF_PIN_PY.json"),  # noqa: E731
                                "--set", "ht", "--measure", "a", "--out", os.path.join(work, "out", name)]
    lled = [os.path.join(work, "pool_l", "LEDGER.jsonl")]
    e2e("L cmd resumed look", exp["L_cmd_resumed"],
        lambda: run_look(lbase(la, lb, "l_resumed") + ["--valid", valid_file(work, "l_resumed", [la, lb], lled)]))

    def old_reader():
        import l0_table as LT
        orig = LT.rows
        LT.rows = last_row_reader(orig)
        try:
            return run_look(lbase(la, lb, "l_lastrow"))
        finally:
            LT.rows = orig
    e2e("L cmd a later row read", exp["L_cmd_later_read"], old_reader)
    e2e("L cmd pool ledger missing", exp["L_cmd_no_ledger"], lambda: run_look(lbase(lca, lcb, "l_noledger")))
    # L11 (coordinator 11-17): JM:329 "the read-out and valid.py refuse a set whose ledger is not closed"
    for name in ("nc", "ncl", "void", "stop", "lstop", "lfly", "lvoid"):
        va, vb = var[name]
        vl = [os.path.join(work, "pool_l", "LEDGER_%s.jsonl" % name)]
        e2e("L cmd not closed %s" % name, exp["L_cmd_not_closed_%s" % name],
            lambda va=va, vb=vb, vl=vl, name=name: run_look(lbase(va, vb, "l_nc_" + name) + [
                "--valid", valid_file(work, "l_nc_" + name, [va, vb], vl)]))
    # L12 (coordinator 11-17): a scored read-out gives no verdict when valid.json is missing, unreadable or FAIL, and
    # FAILs when a file it reads is not among the checker's inputs (JM 5.1)
    e2e("L cmd no --valid", exp["L_cmd_valid_none"], lambda: run_look(lbase(la, lb, "l_v_none")))
    e2e("L cmd --valid file missing", exp["L_cmd_valid_missing"],
        lambda: run_look(lbase(la, lb, "l_v_missing") + ["--valid", os.path.join(work, "valid_absent.json")]))

    def vtext(name, text):
        p = os.path.join(work, "valid_%s.json" % name)
        wtext(p, text)
        return p
    e2e("L cmd --valid not JSON", exp["L_cmd_valid_unreadable"],
        lambda: run_look(lbase(la, lb, "l_v_bad") + ["--valid", vtext("bad", "not json\n")]))
    e2e("L cmd --valid a JSON list", exp["L_cmd_valid_list"],
        lambda: run_look(lbase(la, lb, "l_v_list") + ["--valid", vtext("list", "[]\n")]))
    e2e("L cmd --valid FAIL", exp["L_cmd_valid_fail"],
        lambda: run_look(lbase(la, lb, "l_v_fail") + ["--valid", valid_file(work, "l_v_fail", [la, lb], lled, verdict="FAIL")]))
    e2e("L cmd --valid PASS covering the rows files only", exp["L_cmd_valid_rows_only"],
        lambda: run_look(lbase(la, lb, "l_v_rows") + ["--valid", valid_file(work, "l_v_rows", [la, lb], rows_only=True)]))
    # L17 (coordinator 11-17; JM:319, JM 5.1): the hard-tier judge.json files and arm B's kind8_reruns.jsonl the read-out
    # reads are among valid.py's inputs (a missing kind8_reruns.jsonl recorded "absent"); order: closed -> kind8 ->
    # valid -> read-out
    import shutil
    jb = os.path.join(sb, "judge", "h03", "judge.json")
    e2e("L17 cmd B's judge.json not covered", exp["L17_cmd_judge_uncovered"],
        lambda: run_look(base(sb, "l17_judge") + ["--valid", valid_file(work, "l17_judge", [sa, sb], drop=[jb])]))
    e2e("L17 cmd B's kind8_reruns.jsonl not covered", exp["L17_cmd_kind8_uncovered"],
        lambda: run_look(base(sb, "l17_k8") + ["--valid", valid_file(work, "l17_k8", [sa, sb], drop=[os.path.join(sb, KIND8)])]))
    e2e("L17 cmd B2 has no kind8_reruns.jsonl, the PASS file does not record it absent", exp["L17_cmd_kind8_absent_unrecorded"],
        lambda: run_look(base(sb2, "l17_k8_unrec") + ["--valid", valid_file(work, "l17_k8_unrec", [sa, sb2], kind8_absent=False)]))
    e2e("L17 cmd B2 has no kind8_reruns.jsonl, recorded absent (a verdict)", exp["L17_cmd_kind8_absent_recorded"],
        lambda: run_look(base(sb2, "l17_k8_abs") + ["--valid", valid_file(work, "l17_k8_abs", [sa, sb2])]))

    def k8_late():
        sb3 = os.path.join(work, "sets", "B3")
        shutil.copytree(sb2, sb3)
        vf = valid_file(work, "l17_k8_late", [sa, sb3])
        wjsonl(os.path.join(sb3, KIND8), [{"id": "h03", "arm": "B", "step": "side_ref", "where": "hard", "ok": True, "tries": 1}])
        return run_look(base(sb3, "l17_k8_late") + ["--valid", vf])
    e2e("L17 cmd kind8_reruns.jsonl written after the check", exp["L17_cmd_kind8_after_check"], k8_late)

    def judge_changed():
        sb4 = os.path.join(work, "sets", "B4")
        shutil.copytree(sb, sb4)
        vf = valid_file(work, "l17_judge_chg", [sa, sb4])
        p = os.path.join(sb4, "judge", "h03", "judge.json")
        j = json.load(open(p, encoding="utf-8"))
        j["fail_hard"]["tries"] = 1
        wjson(p, j)
        return run_look(base(sb4, "l17_judge_chg") + ["--valid", vf])
    e2e("L17 cmd B's judge.json changed after the check", exp["L17_cmd_judge_changed"], judge_changed)
    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-READOUT command %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad), work))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-READOUT command FAIL: %r" % (ex,))
        sys.exit(1)
