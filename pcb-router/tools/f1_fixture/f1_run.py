"""F1 judge fixture, the run (design\\FABFLOOR_LEAKWL_FABLE.md section 1, judge d2b2515). Judge fixture; not a reading
of any arm. Runs on the box inside the HT-35 gate's tag tree (router 9c73490, judge 839caa6, clean); box\\run_f1.sh
calls it. Needs KiCad (kicad-cli and the pcbnew python of harness\\kicad_env.py).

  venv python -I f1_run.py --code <tag dir> --out <new dir> [--fixture <f1_fixture dir>]
                           [--expect-router SHA] [--expect-judge SHA] [--expect-fab-version 7]
                           [--groups d75,dunset,x100] [--only CASE,CASE]

Per case of cases.json (make_boards.py), in this order, each input made the way the production judge makes it:
  1. the original board = the case's .kicad_pcb + .kicad_pro, copied to <out>/src/<case>/;
  2. S0j, the judge-side S0 on the original board: router py/ingest.py ingest_side(pcb, <judge dir>, id,
     with_drc=False, mode="ref"), as box/m5c_s0j.py runs it and as ingest_board runs the judge side for a PW row
     (the human DRC, not used by fab_floor, is left out). It writes <out>/run/judge/<case>/ingest_report.json
     (fab_rule, impedance, fab_bga_regions, fab_via): fab_floor's --report;
  3. the routed board = the same file (the fixture's copper is the copper under test), copied to
     <out>/run/boards/<case>/out.kicad_pcb, the work-dir layout bench.judge_dir expects;
  4. fab_floor: router py/bench.py fab_floor(row, wd) with row {"id", "orig": the original board}, the call
     bench.augment makes on every signed-off row: tools/fab_floor.py <out.kicad_pcb> --report <judge
     ingest_report.json> --human <orig> --project <orig stem> (no --router-report: no router S0 here; it only
     exempts via_in_pad). fab_floor's DRC copy and KiCad's report stay in <judge dir>/fab_floor/fab_drc/;
  5. KiCad's own actual: every clearance violation of fab_floor's DRC report (fab_drc/drc.json), and a probe DRC
     (harness evaluate.run_drc) of a copy whose class clearance is raised to bound + 2 um, which reports the pair at
     every deficit: its text actual must equal the intended gap (geometry_ok);
  6. criterion 2 as bench.evaluate_row reads the row (c2, excess_by_type).
No fallbacks: an input that cannot be made (S0j fails, no fab_rule, fab_floor fails or is not the expected version,
no DRC report, a board file whose sha256 differs, a tree that is not the expected tag) stops the run with
<out>/STOP.json and rc 2. Outputs, written case by case: F1_cases.jsonl, F1_cases.tsv; at the end F1_SUMMARY.md /
.json with the verdict on section 1's lines (24 cases + 6 controls; the 15 x100 cases are info only), and ENV.json.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

LABEL = "judge fixture; not a reading of any arm"
HERE = os.path.dirname(os.path.abspath(__file__))
MM = re.compile(r"(-?\d+(?:\.\d+)?)\s*mm")  # tools/fab_floor.py's reading of a KiCad DRC description
KEEP_PCBR = ("PCBR_DATA", "PCBR_BOX", "PCBR_VENV")
PROBE_UP_NM = 2000   # the probe DRC's class clearance: bound + 2 um, so KiCad (epsilon 0.5 um) reports every case
PROBE_TOL_NM = 50    # the probe's text actual (0.1 um steps) within 50 nm of the intended gap
LINES = ("fab_floor_clearance is 0 at 100 and 400 nm and 1 at 600 and 1000 nm, in every case (pair kinds track-track, "
         "track-via on a 45 degree track, track-pad; d = 75 um designer and d unset, floor 88.9 um); any other count "
         "fails. Controls at exactly the bound (0 nm) count 0.")
TSV_COLS = ["case", "line", "kind", "group", "class_clearance_mm", "bound_nm", "deficit_nm", "intended_gap_nm",
            "gap_residual_nm", "kicad_probe_actual_nm", "kicad_judge_drc_actual_nm", "fab_floor_clearance",
            "expected", "result", "evaluate_row_c2", "geometry_ok"]


class Stop(Exception):
    pass


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ------------------------------------------------------------------------------------------------ tree, KiCad, env

class Code:
    """The code tree's modules (router py, harness), imported from that tree only."""

    def __init__(self, code):
        self.code = os.path.abspath(code)
        need = ["router/py/ingest.py", "router/py/bench.py", "router/py/plat.py", "router/py/layer_roles.py",
                "harness/evaluate.py", "harness/kicad_env.py", "harness/kquiet.py", "tools/fab_floor.py",
                "tools/kpcb_lite.py", "tools/vip_kind.py"]
        miss = [p for p in need if not os.path.exists(os.path.join(self.code, *p.split("/")))]
        if miss:
            raise Stop("code tree %s lacks %s" % (self.code, miss))
        src = open(os.path.join(self.code, "tools", "fab_floor.py"), encoding="utf-8").read()
        m = re.search(r"^FAB_FLOOR_VERSION = (\d+)", src, re.M)
        self.fab_version_src = int(m.group(1)) if m else None
        for p in (os.path.join(self.code, "harness"), os.path.join(self.code, "router", "py")):
            if p in sys.path:
                sys.path.remove(p)
            sys.path.insert(0, p)
        import plat
        import kicad_env
        import evaluate
        import ingest
        import bench
        import layer_roles
        self.plat, self.kicad_env, self.evaluate, self.ingest, self.bench, self.layer_roles = (
            plat, kicad_env, evaluate, ingest, bench, layer_roles)
        wrong = {m_.__name__: m_.__file__ for m_ in (plat, kicad_env, evaluate, ingest, bench, layer_roles)
                 if not os.path.abspath(m_.__file__).startswith(self.code + os.sep)}
        if wrong:
            raise Stop("modules imported from outside the code tree: %s" % wrong)
        if ingest.FAB_FLOOR_NM != 88900:
            raise Stop("ingest.FAB_FLOOR_NM is %s, the fixture is built for 88 900" % ingest.FAB_FLOOR_NM)


def tag_check(code, expect_router, expect_judge):
    """PACKAGE.json of a box tag (box/pack_commit.py): router commit, ONE clean judge commit."""
    p = os.path.join(code, "PACKAGE.json")
    info = {"package_json": os.path.exists(p)}
    if os.path.exists(p):
        k = json.load(open(p, encoding="utf-8"))
        info.update({x: k.get(x) for x in ("tag", "commit", "judge_git", "judge_dirty_files", "judge_trees_equal_commit",
                                           "created_utc")})
    cp = os.path.join(code, "COMPOSITE.txt")
    if os.path.exists(cp):
        info["composite_result"] = next((ln.strip() for ln in open(cp, encoding="utf-8", errors="replace")
                                         if ln.startswith("RESULT:")), None)
    if expect_router or expect_judge:
        bad = []
        if not info["package_json"]:
            bad.append("no PACKAGE.json")
        else:
            if expect_router and not str(info.get("commit") or "").startswith(expect_router):
                bad.append("router commit %s, expected %s" % (info.get("commit"), expect_router))
            if expect_judge and not str(info.get("judge_git") or "").startswith(expect_judge):
                bad.append("judge_git %s, expected %s" % (info.get("judge_git"), expect_judge))
            if info.get("judge_dirty_files") != [] or info.get("judge_trees_equal_commit") is not True:
                bad.append("judge tree not clean (judge_dirty_files %s, judge_trees_equal_commit %s)"
                           % (info.get("judge_dirty_files"), info.get("judge_trees_equal_commit")))
            if info.get("composite_result") != "RESULT: ALL EQUAL":
                bad.append("COMPOSITE.txt %s" % info.get("composite_result"))
        if bad:
            raise Stop("tag check: " + "; ".join(bad))
    return info


def kicad_missing(code):
    """None when the tree's KiCad paths (harness kicad_env.py) exist, else the reason. Starts no process."""
    try:
        sys.path.insert(0, os.path.join(code, "router", "py"))
        sys.path.insert(0, os.path.join(code, "harness"))
        import kicad_env
    except Exception as ex:  # noqa: BLE001
        return "harness kicad_env not importable: %r" % (ex,)
    for p in (kicad_env.KICAD_CLI, kicad_env.KICAD_PY):
        if not os.path.exists(p):
            return "no %s" % p
    return None


def kstep_run(C, step, cmd):
    """One KiCad start through the tree's router kicad_step.run (JUDGE_MERGED 2.1: a start outside it raises
    KicadLaunchOutsideStep; coordinator 11-17 12:5x on J's line 34; v2 F7 fix, before: subprocess.run), its records
    in a new temp folder's kicad_steps.jsonl. -> (rc, stdout, stderr): rc 0 on a pass, else the last start's."""
    import tempfile
    import kicad_step   # the tree's (Code put its router\\py first on sys.path)
    d = tempfile.mkdtemp(prefix="f1_kicad_")
    with kicad_step.context("f1", log=os.path.join(d, "kicad_steps.jsonl")):
        try:
            so, se = kicad_step.run(step, list(cmd), reports=[], timeout=300, env=C.kicad_env.kicad_env())
            return 0, so or "", se or ""
        except kicad_step.KicadStepError as e:
            last = ((e.record or {}).get("tries") or [{}])[-1]
            return (last.get("rc") if last.get("rc") is not None else -1), "", str(e)


def kicad_versions(C):
    ke = C.kicad_env
    out = {"kicad_cli": ke.KICAD_CLI, "kicad_py": ke.KICAD_PY}
    rc, so, se = kstep_run(C, "f1_cli_version", [ke.KICAD_CLI, "version"])
    if rc != 0:
        raise Stop("kicad-cli version rc=%s: %s" % (rc, (so + se)[-400:]))
    out["kicad_cli_version"] = so.strip()
    q = ("import sys; sys.path.insert(0, %r); import kquiet, pcbnew; "  # kquiet before pcbnew, as fab_floor.py
         "v = pcbnew.GetBuildVersion() if hasattr(pcbnew, 'GetBuildVersion') else pcbnew.Version(); "
         "sys.stdout.write('\\nPCBNEW ' + str(v) + '\\n')" % os.path.join(C.code, "harness"))
    rc, so, se = kstep_run(C, "f1_pcbnew_version", [ke.KICAD_PY, "-c", q])
    v = [ln for ln in so.splitlines() if ln.startswith("PCBNEW ")]
    if rc != 0 or not v:
        raise Stop("KiCad python has no pcbnew (rc=%s): %s" % (rc, (so + se)[-400:]))
    out["pcbnew_version"] = v[-1][7:]
    out["kicad_lang"] = os.environ.get("PCB_KICAD_LANG")
    return out


def env_setup(out):
    """The gate driver's clean PCBR_* environment (every PCBR_* switch unset; PCBR_DATA / PCBR_BOX / PCBR_VENV kept),
    a KiCad lock and, on Linux, a private copy of the KiCad config dir (as box/m5c_s0j.py and run_set.py give each
    worker)."""
    dropped = sorted(k for k in os.environ if k.startswith("PCBR_") and k not in KEEP_PCBR)
    for k in dropped:
        os.environ.pop(k)
    os.environ["PCBR_KICAD_LOCK"] = os.path.join(out, "kicad.lock")
    os.environ["OMP_NUM_THREADS"] = os.environ["OPENBLAS_NUM_THREADS"] = "1"
    info = {"pcbr_env_dropped": dropped, "pcbr_env_kept": {k: os.environ.get(k) for k in KEEP_PCBR}}
    if os.name != "nt":
        src = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "kicad")
        cfg = os.path.join(out, "kcfg", "config")
        os.makedirs(cfg, exist_ok=True)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(cfg, "kicad"))
        os.environ["XDG_CONFIG_HOME"] = cfg
        os.environ["XDG_CACHE_HOME"] = os.path.join(out, "kcfg", "cache")
        # Line 53 (coordinator 11-18 06:2x): both pairs name this copy. An inherited KICAD_CONFIG_HOME /
        # KICAD_CACHE_HOME (the A3 pre-flight's job pair) would name another folder, and kicad_env refuses a job whose
        # two pairs name two folders (JUDGE_MERGED 3.4)
        os.environ["KICAD_CONFIG_HOME"] = os.path.join(cfg, "kicad")
        os.environ["KICAD_CACHE_HOME"] = os.path.join(out, "kcfg", "cache", "kicad")
        info["kicad_config_copied_from"] = src if os.path.isdir(src) else None
    return info


# ------------------------------------------------------------------------------------------------ one case

def drc_clearance(report_path, items):
    """KiCad DRC report -> its clearance violations: text actual and rule (nm), the fixture item names."""
    rep = json.load(open(report_path, encoding="utf-8"))
    by_uuid = {u: n for n, u in items.items()}
    out = []
    for v in rep.get("violations", []):
        if v.get("type") != "clearance":
            continue
        nums = [float(x) for x in MM.findall(v.get("description", ""))]
        out.append({"actual_nm": int(round(nums[-1] * 1e6)) if nums else None,
                    "rule_nm": int(round(nums[0] * 1e6)) if len(nums) > 1 else None,
                    "items": [by_uuid.get(str(it.get("uuid")), str(it.get("uuid"))) for it in v.get("items", [])],
                    "severity": v.get("severity"), "description": v.get("description")})
    return out


def kicad_eps(board_pcbr):
    """RULE kicad_eps / eps of a board.pcbr (ingest.py: GetDRCEpsilon() of the KiCad that ran S0)."""
    out = {}
    if os.path.exists(board_pcbr):
        with open(board_pcbr, encoding="utf-8", errors="replace") as f:
            for ln in f:
                t = ln.split()
                if len(t) == 3 and t[0] == "RULE" and t[1] in ("kicad_eps", "eps"):
                    out[t[1]] = int(t[2])
    return out


def run_case(C, c, fx, out, expect_fab_version):
    t0 = time.time()
    case = c["case"]
    # 1. the original board
    sd = os.path.join(out, "src", case)
    os.makedirs(sd)
    src_pcb, src_pro = os.path.join(sd, case + ".kicad_pcb"), os.path.join(sd, case + ".kicad_pro")
    shutil.copyfile(os.path.join(fx, c["pcb"]), src_pcb)
    shutil.copyfile(os.path.join(fx, c["pro"]), src_pro)
    if sha(src_pcb) != c["pcb_sha256"] or sha(src_pro) != c["pro_sha256"]:
        raise Stop("%s: copied board files differ from cases.json sha256" % case)
    wd = os.path.join(out, "run", "boards", case)
    jd = C.ingest.judge_dir_for(wd)
    os.makedirs(wd)
    # 2. S0j on the original board (judge side, no human DRC)
    st = C.ingest.ingest_side(src_pcb, jd, case, timeout=900, with_drc=False, dru=None, mode="ref")
    if not st.get("ok"):
        raise Stop("%s: S0j (ingest ref) failed: %s | %s" % (case, st.get("error"), st.get("tail")))
    rp = os.path.join(jd, "ingest_report.json")
    if not os.path.exists(rp):
        raise Stop("%s: S0j wrote no ingest_report.json" % case)
    rep = json.load(open(rp, encoding="utf-8"))
    fr = rep.get("fab_rule")
    if not fr:
        raise Stop("%s: the judge report has no fab_rule block" % case)
    # 3. the routed board
    shutil.copyfile(src_pcb, os.path.join(wd, "out.kicad_pcb"))
    # 4. fab_floor, bench's own call
    row = {"id": case, "orig": src_pcb}
    try:
        fab = C.bench.fab_floor(row, wd, lock=False)
    except Exception as ex:  # noqa: BLE001
        raise Stop("%s: bench.fab_floor failed: %r" % (case, ex))
    ffv = (fab.get("fab_floor") or {}).get("fab_floor_version")
    if expect_fab_version is not None and ffv != expect_fab_version:
        raise Stop("%s: fab_floor_version %s, expected %s" % (case, ffv, expect_fab_version))
    by = fab.get("fab_floor_by_type") or {}
    if "fab_floor_clearance" not in by:
        raise Stop("%s: fab_floor output has no fab_floor_clearance (its DRC did not run)" % case)
    drc_p = os.path.join(jd, "fab_floor", "fab_drc", "drc.json")
    if not os.path.exists(drc_p):
        raise Stop("%s: no fab_floor DRC report %s" % (case, drc_p))
    # 5. KiCad's own actual: the judge DRC's report, and the probe at bound + 2 um
    jv = drc_clearance(drc_p, c["items"])
    pdir = os.path.join(out, "probe", case)
    os.makedirs(pdir)
    ppcb = os.path.join(pdir, "probe.kicad_pcb")
    shutil.copyfile(src_pcb, ppcb)
    pj = json.load(open(src_pro, encoding="utf-8"))
    probe_clr = c["bound_nm"] + PROBE_UP_NM
    for cl in pj["net_settings"]["classes"]:
        cl["clearance"] = probe_clr / 1e6
    pj["board"]["design_settings"]["rule_severities"]["clearance"] = "error"
    pj["meta"]["filename"] = "probe.kicad_pro"
    with open(os.path.join(pdir, "probe.kicad_pro"), "w", encoding="utf-8") as f:
        json.dump(pj, f, indent=2)
    try:
        pr = C.evaluate.run_drc(ppcb, workdir=pdir)
    except Exception as ex:  # noqa: BLE001
        raise Stop("%s: probe DRC failed: %r" % (case, ex))
    pv = drc_clearance(pr["report"], c["items"])
    near = sorted(c["near_pair"])
    # KiCad prints mm to 4 decimals (0.1 um); its integer distance may differ from ours by a nm: within 50 nm
    p_ok = (len(pv) == 1 and sorted(pv[0]["items"]) == near and pv[0]["actual_nm"] is not None
            and abs(pv[0]["actual_nm"] - c["intended_gap_nm"]) <= PROBE_TOL_NM and pv[0]["rule_nm"] == probe_clr)
    j_ok = all(sorted(v["items"]) == near for v in jv)
    # 6. criterion 2 as evaluate_row reads the row
    row.update(fab)
    e = C.bench.evaluate_row(row)
    got = by.get("fab_floor_clearance")
    exp = c["expected_fab_floor_clearance"]
    if c["line"] in ("section 1", "control"):
        result = "PASS" if got == exp else "FAIL"
    else:
        result = "INFO"
    eps = kicad_eps(os.path.join(jd, "board.pcbr"))
    ff = fab.get("fab_floor") or {}
    rec = {"case": case, "label": LABEL, "line": c["line"], "group": c["group"], "kind": c["kind"],
           "kind_desc": c["kind_desc"], "class_clearance_mm": c["class_clearance_mm"], "bound_nm": c["bound_nm"],
           "deficit_nm": c["deficit_nm"], "intended_gap_nm": c["intended_gap_nm"], "gap_exact_nm": c["gap_exact_nm"],
           "gap_residual_nm": c["gap_residual_nm"], "fab_floor_clearance": got, "expected": exp, "result": result,
           "code_reading_prediction": c.get("code_reading_prediction"),
           "info_matches_code_reading": (got == c.get("code_reading_prediction")) if c["line"] == "info" else None,
           "geometry_ok": bool(p_ok and j_ok),
           "kicad_probe": {"class_clearance_nm": probe_clr, "clearance_violations": len(pv), "violations": pv,
                           "pair_ok": p_ok},
           "kicad_judge_drc": {"clearance_violations": len(jv), "violations": jv, "all_on_near_pair": j_ok},
           "fab_floor_by_type": by, "fab_floor_version": ffv, "fab_inputs": fab.get("fab_inputs"),
           "fab_inputs_missing": fab.get("fab_inputs_missing"), "clearance_drc": ff.get("clearance_drc"),
           "fab_floor_clearance_examples": (ff.get("examples") or {}).get("fab_floor_clearance"),
           "evaluate_row": {"c2": e.get("c2"), "excess_by_type": e.get("excess_by_type"), "fab_by_type": e.get("fab_by_type")},
           "s0j": {"ok": st.get("ok"), "s": st.get("s"), "warnings": (st.get("warnings") or [])[:5],
                   "class_clearance_nm": fr.get("class_clearance_nm"), "board_min_clearance_nm": fr.get("board_min_clearance_nm"),
                   "implausible_settings": fr.get("implausible_settings"), "bga_regions": len(rep.get("fab_bga_regions") or []),
                   "net_class": fr.get("net_class"), "rule_eps": eps},
           "wall_s": round(time.time() - t0, 1)}
    return rec


# ------------------------------------------------------------------------------------------------ summary

def tsv_row(r):
    def first_actual(d):
        v = [x["actual_nm"] for x in d["violations"]]
        return ",".join(str(x) for x in v) if v else "none"
    vals = {"case": r["case"], "line": r["line"], "kind": r["kind"], "group": r["group"],
            "class_clearance_mm": r["class_clearance_mm"], "bound_nm": r["bound_nm"], "deficit_nm": r["deficit_nm"],
            "intended_gap_nm": r["intended_gap_nm"], "gap_residual_nm": r["gap_residual_nm"],
            "kicad_probe_actual_nm": first_actual(r["kicad_probe"]),
            "kicad_judge_drc_actual_nm": first_actual(r["kicad_judge_drc"]),
            "fab_floor_clearance": r["fab_floor_clearance"], "expected": "" if r["expected"] is None else r["expected"],
            "result": r["result"], "evaluate_row_c2": r["evaluate_row"]["c2"], "geometry_ok": r["geometry_ok"]}
    return "\t".join(str(vals[k]) for k in TSV_COLS)


def verdict(rows, want_cases):
    scored = [r for r in rows if r["line"] in ("section 1", "control")]
    want = [c for c in want_cases if c["line"] in ("section 1", "control")]
    if len(scored) != 30 or len(want) != 30:
        return "PARTIAL", "%d of the 30 section-1 cases and controls ran: not a reading of the lines" % len(scored)
    geo = [r["case"] for r in scored if not r["geometry_ok"]]
    if geo:
        return "VOID", ("KiCad did not confirm the fixture geometry on %s (probe actual / pair): the counts are not "
                        "read against the lines" % ", ".join(geo))
    bad = [r for r in scored if r["result"] != "PASS"]
    if bad:
        return "FAIL", "; ".join("%s counted %s, line %s" % (r["case"], r["fab_floor_clearance"], r["expected"]) for r in bad)
    return "PASS", ("fab_floor_clearance 0 at 100 and 400 nm and 1 at 600 and 1000 nm in all 24 cases; the 6 controls "
                    "count 0")


def write_summary(out, rows, want_cases, env, stopped=None):
    v, why = ("STOPPED", "no verdict: %s" % stopped) if stopped else verdict(rows, want_cases)
    info = [r for r in rows if r["line"] == "info"]
    eps = sorted({json.dumps(r["s0j"]["rule_eps"], sort_keys=True) for r in rows})
    s = {"label": LABEL, "verdict": v, "why": why, "lines": LINES, "env": env, "rule_eps_seen": [json.loads(x) for x in eps],
         "cases_run": len(rows), "results": {r["case"]: r["result"] for r in rows},
         "info_x100": {r["case"]: {"fab_floor_clearance": r["fab_floor_clearance"],
                                   "code_reading_prediction": r["code_reading_prediction"]} for r in info},
         "t": now()}
    with open(os.path.join(out, "F1_SUMMARY.json"), "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    tg = env.get("tag") or {}
    kv = env.get("kicad") or {}
    L = ["# F1 judge fixture: does fab_floor v7 count a clearance shortfall under 0.5 um?", "",
         "**Label:** %s." % LABEL, "",
         "- Source: design/FABFLOOR_LEAKWL_FABLE.md section 1 (judge d2b2515). Lines, fixed there: %s" % LINES,
         "- Tree: %s (tag %s, router %s, judge %s, judge clean %s); fab_floor v%s (source); KiCad %s (pcbnew %s, "
         "language %s); DRC epsilon from the judge-side S0 board.pcbr: %s."
         % (env.get("code"), tg.get("tag"), tg.get("commit"), tg.get("judge_git"), tg.get("judge_trees_equal_commit"),
            env.get("fab_floor_version_src"), kv.get("kicad_cli_version"), kv.get("pcbnew_version"), kv.get("kicad_lang"),
            ", ".join(eps) or "none"),
         "- Inputs per case: S0j (ingest_side ref, no human DRC) on the case board -> judge ingest_report.json; "
         "bench.fab_floor on the same board as out.kicad_pcb (--report, --human, --project = the case board); "
         "KiCad's actual from fab_floor's own DRC report and from a probe DRC at bound + 2 um.", "",
         "**Verdict: %s.** %s" % (v, why), "",
         "| case | line | deficit nm | intended gap nm | KiCad probe actual nm | judge DRC hits (actual nm) | "
         "fab_floor_clearance | line value | result | C2 (evaluate_row) | geometry ok |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        pa = ",".join(str(x["actual_nm"]) for x in r["kicad_probe"]["violations"]) or "none"
        ja = ",".join(str(x["actual_nm"]) for x in r["kicad_judge_drc"]["violations"])
        L.append("| %s | %s | %d | %d%s | %s | %d%s | %s | %s | %s | %s | %s |" % (
            r["case"], r["line"], r["deficit_nm"], r["intended_gap_nm"],
            "" if r["kind"] != "tv45" else " (+%s)" % r["gap_residual_nm"].rstrip("0"), pa,
            r["kicad_judge_drc"]["clearance_violations"], " (%s)" % ja if ja else "", r["fab_floor_clearance"],
            "-" if r["expected"] is None else r["expected"], r["result"], r["evaluate_row"]["c2"], r["geometry_ok"]))
    if info:
        L += ["", "**x100, info only (outside section 1's lines; d = 0.1 mm, above the floor; bound min(d, F) = 88.9 um):** "
              "fab_floor_clearance by deficit 0 / 100 / 400 / 600 / 1000 nm:"]
        for k in ("tt", "tv45", "tp"):
            rr = sorted((r for r in info if r["kind"] == k), key=lambda r: r["deficit_nm"])
            if rr:
                L.append("- %s: %s (code reading: %s)" % (k, " / ".join(str(r["fab_floor_clearance"]) for r in rr),
                                                          " / ".join(str(r["code_reading_prediction"]) for r in rr)))
    if stopped:
        L += ["", "STOPPED: %s" % stopped]
    with open(os.path.join(out, "F1_SUMMARY.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return s


# ------------------------------------------------------------------------------------------------ run

def run(code, fixture, out, groups=None, only=None, expect_router=None, expect_judge=None, expect_fab_version=None):
    """The whole fixture -> the summary dict. Raises Stop (after writing STOP.json and a STOPPED summary)."""
    out = os.path.abspath(out)
    if os.path.exists(out) and os.listdir(out):
        raise Stop("out dir %s exists and is not empty" % out)
    os.makedirs(out, exist_ok=True)
    rows, env, cases = [], {"code": os.path.abspath(code), "fixture": os.path.abspath(fixture), "start": now(),
                            "label": LABEL}, []
    try:
        env["tag"] = tag_check(code, expect_router, expect_judge)
        env["env"] = env_setup(out)
        C = Code(code)
        env["fab_floor_version_src"] = C.fab_version_src
        if expect_fab_version is not None and C.fab_version_src != expect_fab_version:
            raise Stop("tools/fab_floor.py FAB_FLOOR_VERSION = %s, expected %s" % (C.fab_version_src, expect_fab_version))
        env["layer_roles_mode"] = C.layer_roles.mode()
        env["kicad"] = kicad_versions(C)
        meta = json.load(open(os.path.join(fixture, "cases.json"), encoding="utf-8"))
        cases = [c for c in meta["cases"] if (not groups or c["group"] in groups) and (not only or c["case"] in only)]
        if not cases:
            raise Stop("no case selected")
        for c in cases:
            for k in ("pcb", "pro"):
                if sha(os.path.join(fixture, c[k])) != c[k + "_sha256"]:
                    raise Stop("%s: %s differs from cases.json sha256" % (c["case"], c[k]))
        with open(os.path.join(out, "ENV.json"), "w", encoding="utf-8") as f:
            json.dump(env, f, indent=1)
        jl, tl = os.path.join(out, "F1_cases.jsonl"), os.path.join(out, "F1_cases.tsv")
        with open(tl, "w", encoding="utf-8") as f:
            f.write("\t".join(TSV_COLS) + "\n")
        for i, c in enumerate(cases):
            r = run_case(C, c, fixture, out, expect_fab_version)
            rows.append(r)
            with open(jl, "a", encoding="utf-8") as f:
                f.write(json.dumps(r) + "\n")
            with open(tl, "a", encoding="utf-8") as f:
                f.write(tsv_row(r) + "\n")
            print("%s %2d/%d %-18s gap %6d fab_floor_clearance %s expected %s %s geometry_ok %s (%.1f s)" % (
                now(), i + 1, len(cases), c["case"], c["intended_gap_nm"], r["fab_floor_clearance"],
                "-" if r["expected"] is None else r["expected"], r["result"], r["geometry_ok"], r["wall_s"]), flush=True)
    except Stop as ex:
        env["stopped"] = str(ex)
        env["end"] = now()
        with open(os.path.join(out, "STOP.json"), "w", encoding="utf-8") as f:
            json.dump({"stopped": str(ex), "cases_done": len(rows), "t": now()}, f, indent=1)
        with open(os.path.join(out, "ENV.json"), "w", encoding="utf-8") as f:
            json.dump(env, f, indent=1)
        write_summary(out, rows, cases, env, stopped=str(ex))
        raise
    env["end"] = now()
    with open(os.path.join(out, "ENV.json"), "w", encoding="utf-8") as f:
        json.dump(env, f, indent=1)
    s = write_summary(out, rows, cases, env)
    s["rows"] = rows
    return s


def main(argv):
    ap = argparse.ArgumentParser(prog="f1_run.py")
    ap.add_argument("--code", required=True, help="the code tree (a box tag dir: router/, harness/, tools/)")
    ap.add_argument("--out", required=True, help="a new output dir")
    ap.add_argument("--fixture", default=HERE)
    ap.add_argument("--expect-router", default=None)
    ap.add_argument("--expect-judge", default=None)
    ap.add_argument("--expect-fab-version", type=int, default=None)
    ap.add_argument("--groups", default=None, help="comma list of d75, dunset, x100 (default all)")
    ap.add_argument("--only", default=None, help="comma list of case names (a smoke run; no verdict)")
    a = ap.parse_args(argv)
    try:
        s = run(a.code, a.fixture, a.out, groups=a.groups.split(",") if a.groups else None,
                only=a.only.split(",") if a.only else None, expect_router=a.expect_router,
                expect_judge=a.expect_judge, expect_fab_version=a.expect_fab_version)
    except Stop as ex:
        print("STOP: %s" % ex, flush=True)
        return 2
    print("Verdict: %s. %s" % (s["verdict"], s["why"]), flush=True)
    return 0 if s["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
