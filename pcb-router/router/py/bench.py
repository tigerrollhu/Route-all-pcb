"""Board-list runner, per-board table and failure census (ARCH §5.1). Owner: A.

  venv python bench.py run <boards.json> <run_root> [--layers 2] [--only ID,ID] [--limit N] [--redo]
                           [--cmd TEMPLATE] [--threads 4] [--timeout 600] [--fr ROWS.jsonl]
                           [--results DIR] [--title T]
  venv python bench.py tables <run_root> [--boards boards.json] [--layers 2] [--fr ROWS.jsonl]
                           [--results DIR] [--title T]
  venv python bench.py rejudge <run_root> --out DIR [--only ID,ID] [--jobs N] [--pcbr BIN] [--boards Q]
                           judge-only rerun of a finished run (no routing): the judge extras below on
                           each <run_root>\\boards\\<id>\\out.kicad_pcb; rows + TABLE/CENSUS + REJUDGE.json in DIR

run: one board at a time (resume-safe: ids already in <run_root>\\rows.jsonl are skipped unless
--redo; the last row of an id wins). Per board the pipeline command runs with cwd unchanged; its
default is
    "{py}" "{router}\\py\\pipeline.py" "{pcb}" "{dir}" --id {id} --threads {threads}
with {py} = this python, {router} = the router root, {pcb} = the board's original .kicad_pcb,
{dir} = <run_root>\\boards\\<id> (the work dir of API.md), {id}, {threads}. The command must write
{dir}\\row.json (harness\\evaluate.py row + pipeline extras); a row.json older than the start of the
run counts as a crash. On --timeout the whole process tree bench started is killed (taskkill /T).
stdout/stderr of the command go to {dir}\\bench.log.

tables: rows.jsonl -> TABLE.md (per board: complete, excess routing-attributable DRC vs human, vias
vs human, WL vs human like-for-like, time, the four criteria, Freerouting next to it) and CENSUS.md
(each failing board gets exactly one primary cause, first match of: crash, open nets, excess DRC
(type), vias > human, WL > human, time). Copied to --results when given.

Criteria (identical code for our rows and the Freerouting rows):
  C1 complete     unconnected == 0 and no error
  C2 excess DRC   per error type: max(0, routing-attributable ours - human) + max(0, other ours - other
                  human); C2 = total 0 (CAMPAIGN 11-13), by harness\\evaluate.py excess_by_type (judge repo
                  pcb-family\\judge_freeze\\JUDGE_MERGED.md X1.7), plus the four fab types as absolute counts (a
                  signed-off row with no fab_floor output fails as fab_floor_check_error, X1.2). Human counts: the
                  pin's, which the sign-off writes into the row's ref_* fields from the pinned files (JUDGE_MERGED 1.1,
                  1.8); the pin is the one source, with no fallback. A row missing either side's routing split has C2
                  not checked (X1.4). Capped types (KiCad's per-type limit, 199, 499 for clearance and unconnected
                  items; X13) follow X1.5: a capped list is a lower bound, and "capped, not comparable" fails C2.
  C3 vias, WL     vias <= human and WL <= human, like-for-like: ours (trimmed copper, KiCad length, wl_exact_mm)
                  against the human copper trimmed by the same rule (the pin's wl_ref_trim_mm, source pcbr-opt-human,
                  or 0 with source "empty" for a board with no human copper; X2), both compared as printed to
                  0.0001 mm. No pinned trimmed length: C3 not checked (X2.3). Freerouting rows (old rows only,
                  Part 5 A10): their copper ends at pad centres, so their reference is the raw human WL. The raw and
                  centre-terminated ratios are shown too, reported only.
  C5 time         time_s <= 3600 (judge); the M1 target 60 s is reported as its own column.
  D7 field        C3's human WL is wl_ref_trim_mm (row field c3_wl_ref_field); signoff's wl_ref_trim_py_mm (the
                  python in-pad estimate) is reported, never judged (X2.5). h_wl_trim_mm (the same python value) is gone.
  Row fields      augment and rejudge write the row's all4 / c2_drc_clean from evaluate_row (fab types included),
                  and only they do (X15.2); the sign-off and the pipeline write theirs as all4_pipeline /
                  c2_drc_clean_pipeline at the source, and nothing is moved. augment writes the row's list-F kinds
                  (X14.1, row_kinds) and crash (true only when kinds holds crash, X14.2).
                  all4 also needs router_contract_violations == 0 (our vias below their class outside the BGA
                  exemption, fab_floor's via_below_class; our vias in surface pads, fab_floor's via_in_pad,
                  except on a PCBR_VIP row's labelled POFV packages or where the board file declares
                  via-in-pad; its own count, never C2; coordinator 11-15, 1115f); 1115g: via_in_pad counts only
                  type (ii) pads (fab_floor v7, tools\\vip_kind.py); "not checked" (a pre-landing judge report,
                  fab_floor before v7, missing pad geometry, or no fab_floor output) fails all4 too.
                  Columns, never a verdict: via_in_pad_exposed (type (i): exposed / thermal pads of the via's own
                  net; never a failure, by the owner's ruling, RULES_FROZEN.md section 4, 2026-11-16 13:19),
                  via_in_pad_pofv (a PCBR_VIP row's vias in its labelled packages'
                  pads), via_in_pad_declared, vip_row.
                  Disclosure columns, never a verdict: finer_than_human, pair_gap_neck, human_pair_gap_neck,
                  human_via_below_class, human_via_in_pad (with human_via_in_pad_exposed / _other, 1115g; PW-679's
                  human boards: 83 with type (ii), 835 vias), human_impedance_neck / human_fab_by_type (beside our
                  impedance_neck).
                  Tables always use evaluate_row.

Judge extras (PW rows, augment; harness\\evaluate.py judge_extras; not part of the four criteria):
  c2_strict       criterion 2 again on copies of both boards whose .kicad_pro has the five checks the
                  PCBWorld profile ignores (hole_clearance, copper_edge_clearance, annular_width,
                  drill_out_of_range, solder_mask_bridge) at "error": per error type, excess over the human by
                  the C2 rule (X1.7) with capped types by X1.5, as main C2: the cap (KiCad's per-type limit, 199,
                  499 for clearance, X13) binds main C2 and the strict C2 alike; `pcbr check` counts of a capped
                  type are printed only and never decide it (X1.6). c2_strict_verdict pass / fail / not
                  comparable; excess_strict_by_type, c2_strict_detail.
  integrity_ok    footprints (fpid, layer, x, y, orientation, flip) and pads (number, net, position,
                  orientation, attribute, layers, drill, per-layer shape / size / offset) equal to the human
                  board's, matched by reference; zone, rule-area and Edge.Cuts counts equal; min track width >=
                  min(human, board minimum). Details in `integrity`.
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTER = os.path.dirname(HERE)
ROOT = os.path.dirname(ROUTER)
sys.path.insert(0, HERE)

DEFAULT_CMD = '"{py}" "{router}\\py\\pipeline.py" "{pcb}" "{dir}" --id "{id}" --threads {threads}'  # ids may hold spaces (D, 11-14)
DEFAULT_FR = os.path.join(ROOT, "baseline", "fr_pcbworld_rows.jsonl")
M1_TIME = 60.0
JUDGE_TIME = 3600.0


# ----------------------------------------------------------------------------------------------
# io

def _rows_in(path):
    out = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if "id" in r:
                    out.append(r)
    return out


def load_rows(path):
    """-> ({id: row}, ids in order of first appearance). Where an id has more than one row, the FIRST is the row
    (JUDGE_MERGED 5.3, "Where an id has more than one row, the first is the row"; coordinator 11-17 13:1x, a v2 F7 fix:
    the last row used to win). The later rows: later_rows(path)."""
    rows = {}
    order = []
    for r in _rows_in(path):
        if r["id"] not in rows:
            order.append(r["id"])
            rows[r["id"]] = r
    return rows, order


def later_rows(path):
    """-> {id: [every row of the id after its first, in file order]} (JM 5.3: listed, never read as the result)."""
    seen, out = set(), {}
    for r in _rows_in(path):
        if r["id"] in seen:
            out.setdefault(r["id"], []).append(r)
        seen.add(r["id"])
    return out


def load_boards(path, layers=None, only=None, limit=None):
    with open(path, encoding="utf-8") as f:
        boards = json.load(f)
    if layers:
        boards = [b for b in boards if int(b.get("layers", 0)) == layers]
    if only:
        keep = set(only)
        boards = [b for b in boards if b["id"] in keep]
    if limit:
        boards = boards[:limit]
    return boards


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ----------------------------------------------------------------------------------------------
# run

def kill_tree(pid):
    """The timed-out board's process tree, through plat.kill_tree (L21, coordinator 11-17: only processes still ours,
    each checked by creation time just before its stop; it ran its own `taskkill /T /F`)."""
    import plat
    plat.kill_tree(pid)


def run_one(board, run_root, cmd_tmpl, threads, timeout):
    bid = board["id"]
    wd = os.path.join(run_root, "boards", bid)
    os.makedirs(wd, exist_ok=True)
    cmd = cmd_tmpl.format(py=sys.executable, router=ROUTER, pcb=board["pcb"], dir=wd, id=bid, threads=threads)
    t0 = time.time()
    env = dict(os.environ)
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["OMP_NUM_THREADS"] = "1"
    timed_out = False
    with open(os.path.join(wd, "bench.log"), "w", encoding="utf-8", errors="replace") as log:
        log.write("cmd: %s\n" % cmd)
        log.flush()
        p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, shell=False)
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_tree(p.pid)
            try:
                rc = p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                rc = -9
    wall = time.time() - t0
    import kicad_step
    stop = kicad_step.read_stop(wd, t0) if rc == kicad_step.STOP_RC and not timed_out else None
    if stop is not None:   # the board process stopped for its environment (KicadEnvRefused fixes): no row
        raise kicad_step.KicadRunStop(stop.get("stop"), stop.get("text"), stop.get("step"), stop.get("where"))
    rowp = os.path.join(wd, "row.json")
    row = None
    if os.path.exists(rowp) and os.path.getmtime(rowp) >= t0 - 1:
        row = read_json(rowp)
    if row is None:
        tail = ""
        try:
            with open(os.path.join(wd, "bench.log"), encoding="utf-8", errors="replace") as f:
                tail = f.read()[-1500:]
        except OSError:
            pass
        row = no_row(timed_out, rc, tail)   # JUDGE_MERGED X14.a: a timeout is kinds ["timeout"], not a crash
        # crash retry (judge JUDGE_MERGED 2.5; check finding 乙-1): what the board's process did
        kicad_step.dead_row(row, wd, t0, rc, timed_out)   # before it died or was timed out, and `fail`
    row["id"] = bid
    row["bench_rc"] = rc
    row["bench_wall_s"] = round(wall, 2)
    row["bench_timed_out"] = timed_out
    if row.get("time_s") is None:
        # X14.3: a row with no time of its own gets wall time minus the KiCad-lock wait (pipeline.run_one_lockfair's
        # rule; this runner has no lock-wait file of its own, so the wait is the row's lock_wait_s when it has one)
        row["time_s"] = round(wall - (row.get("lock_wait_s") or 0.0), 2)
    for k, v in board.items():
        if k not in row and k != "pcb":
            row[k] = v
    augment(row, wd)
    return row


def no_row(timed_out, rc, tail):
    """The row of a board whose process left no fresh row.json (JUDGE_MERGED X14.1, X14.2; run_one and
    pipeline.run_one_lockfair): killed at the bench timeout, kinds ["timeout"] and crash False; otherwise a crash,
    kinds ["crash"] and crash True. `fail` (2.5) and the KiCad record fields are kicad_step.dead_row's, written right
    after by the caller (crash-retry merge 26a2334)."""
    if timed_out:
        return {"error": "timeout", "tail": tail, "crash": False, "kinds": ["timeout"]}
    return {"error": "crash rc=%s (no fresh row.json)" % rc, "tail": tail, "crash": True, "kinds": ["crash"]}


# ---- list F kinds (JUDGE_MERGED X14.1). The judged measures a row with a result holds (X7.1, X14.1 "missing
# measure"); the validity checker's list (judge repo tools\valid.py MEASURE_KEYS) is the same.
KINDS = ("crash", "error", "timeout", "backstop", "integrity reject", "missing measure", "missing board")
NO_RESULT_KINDS = ("crash", "error", "timeout", "missing board")
FAB_TYPES = ("fab_floor_width", "fab_floor_clearance", "impedance_neck", "pair_neck_mismatch")
MEASURE_KEYS = ("unconnected", "vias", "wl_exact_mm", "time_s", "vias_ref", "wl_ref_trim_mm", "drc_by_type",
                "drc_route_by_type", "ref_drc_by_type", "ref_drc_route_by_type", "router_contract_violations")
OWN_PROCESSES = ("pipeline", "pcbr", "bench", "run_set")   # ours (X14.1); KiCad's are kicad-python / kicad-cli


def bs_stages(r):
    """X5.2: run_set's backstop list, s3_backstop, s5_backstop (tools\\l0_table.py bs_stages)."""
    out = set(r.get("backstop") or [])
    if r.get("s3_backstop"):
        out.add("S3")
    if r.get("s5_backstop"):
        out.add("S5")
    return out


def missing_measures(r):
    """The judged measures that are missing or "not checked" on a row (X7.1: never read as 0)."""
    def gone(v):
        return v is None or v == "not checked"
    out = [k for k in MEASURE_KEYS if gone(r.get(k))]
    fab = r.get("fab_floor_by_type")
    if not isinstance(fab, dict):
        out.append("fab_floor_by_type")
    else:
        out += ["fab_floor_by_type." + t for t in FAB_TYPES if gone(fab.get(t))]
    return out


def row_kinds(r):
    """X14.1: the row's list-F kinds. A row that has `kinds` keeps them (written with the row, never edited).
    Otherwise, from the row's records: timeout when bench_timed_out; from `fail` when its process is ours (crash for a
    signal, for a kill at a stage limit with no result, or for an exit with no report; error for an error exit, a
    Python exception or a failed pin check); none for a KiCad step's failure (v2 3.4 decides it, X14.1); an `error`
    with no `fail` names no process: crash. Then, on a row with a result: backstop (bs_stages), missing measure (a
    judged measure missing and no fail record, `fail` or `fail_bench`); and integrity reject. Rows of tags without
    these records are read by the judge repo's tools\\l0_table.py kinds_of (JUDGE_MERGED 2.8)."""
    if isinstance(r.get("kinds"), list):
        return list(r["kinds"])
    k = set()
    f = r.get("fail") if isinstance(r.get("fail"), dict) else None
    if r.get("bench_timed_out"):
        k.add("timeout")
    elif f is not None:
        if f.get("process") in OWN_PROCESSES:
            k.add("crash" if f.get("cause") in ("signal", "timeout", "no_report") else "error")
    elif r.get("error"):
        k.add("crash")
    result = r.get("unconnected") is not None and not (k & set(NO_RESULT_KINDS))
    if result and bs_stages(r):
        k.add("backstop")
    if r.get("integrity_ok") is False:
        k.add("integrity reject")
    if result and f is None and not r.get("fail_bench") and missing_measures(r):
        k.add("missing measure")
    return [x for x in KINDS if x in k]


def no_result(r):
    """X14.2: the row has no judged result (the test evaluate_row called crash): a crash or timeout row, or an error
    row without an open count. A timeout row fails every criterion."""
    k = set(r.get("kinds") or []) if isinstance(r.get("kinds"), list) else set()
    return bool(r.get("crash") or r.get("bench_timed_out") or (k & {"crash", "timeout", "missing board"})
                or ("error" in r and r.get("unconnected") is None))


class _kicad_lock:
    """The KiCad lock of pipeline.py (PCBR_KICAD_LOCK, default runs\\.kicad_lock_D): the judge extras run
    in the runner's process after the board, one KiCad process at a time."""

    def __init__(self):
        import plat
        self.plat = plat
        self.path = os.environ.get("PCBR_KICAD_LOCK", plat.data("runs", ".kicad_lock_D"))
        self.f = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.f = open(self.path, "a+b")
        while True:
            try:
                self.plat.lock_nb(self.f)
                return self
            except OSError:
                time.sleep(0.2)

    def __exit__(self, *a):
        try:
            self.plat.unlock(self.f)
        finally:
            self.f.close()


def judge_dir(wd):
    """The judge side's directory of a board (leak guard, API.md 2026-11-14): <root>\\judge\\<id> for the work dir
    <root>\\boards\\<id> (ingest.judge_dir_for). Judge outputs go there, never into the router's work dir."""
    from ingest import judge_dir_for
    return judge_dir_for(wd)


PIN_SEAL = "PIN.json"   # signoff.PIN_SEAL: a pinned judge dir (JUDGE_MERGED 1.8)


def pinned(wd):
    """True when the board's judge dir holds the pin's seal."""
    return os.path.exists(os.path.join(judge_dir(wd), PIN_SEAL))


MARK_UNSTABLE = "reference unstable"                # the pin's mark (JUDGE_MERGED 1.5; pins\pin_tool.py)
MARK_ONE_BUILD = "reference unstable, one build"    # the pin's mark (1.11 as AUDIT_MERGED M46 D)
REF_KEYS = ("vias_ref", "wl_ref_mm", "wl_ref_trim_mm", "wl_ref_trim_src", "ref_unconnected", "ref_drc_by_type",
            "ref_drc_route_by_type", "ref_drc_capped_types", "wl_ref_trim_kicad_mm")   # the pin's judged keys, row names


def pin_row_fields(row, seal):
    """AUDIT_MERGED M48 / M53 (JUDGE_MERGED 1.4, 1.5, 1.8, 1.11): from the seal of a pinned judge dir (box\\pinseed.py
    writes it from the manifest and the confirmation register at the run's start), the row's wl_ref_trim_kicad_mm (the
    pinned build's KiCad length of human_trim.routes; None when the seal has none: no like-for-like length), ref2_<key>
    (the second build's judged values, a board marked "reference unstable" only), ref_register_sets (the register's
    further value sets), ref_marks (the manifest board's marks) and pin_confirm_seq. evaluate_row reads them all."""
    judged = seal.get("judged") if isinstance(seal.get("judged"), dict) else {}
    row["wl_ref_trim_kicad_mm"] = judged.get("wl_ref_trim_kicad_mm")
    for k in [k for k in row if k.startswith("ref2_")]:
        row.pop(k)   # a row augmented again carries this seal's
    row.update({k: v for k, v in (seal.get("ref2") or {}).items() if k.startswith("ref2_")})
    row["ref_register_sets"] = [dict(s) for s in (seal.get("register_sets") or []) if isinstance(s, dict)]
    row["ref_marks"] = list(seal.get("marks") or [])
    row["pin_confirm_seq"] = seal.get("pin_confirm_seq")


def human_stats(wd):
    """ingest's human_stats.json: the judge dir's (under a pin, the pinned file and nothing else: JUDGE_MERGED 1.8),
    else, in a judge dir without a seal, (runs before the leak guard) the work dir's."""
    hs = read_json(os.path.join(judge_dir(wd), "human_stats.json"))
    if hs is not None or pinned(wd):
        return hs
    return read_json(os.path.join(wd, "human_stats.json"))


def judge_extras_wanted(row, wd):
    """PW rows with a signed-off board (hard-tier boards have tools\\judge_hard.py). PCBR_JUDGE_EXTRAS=0: off."""
    if os.environ.get("PCBR_JUDGE_EXTRAS", "1") == "0" or no_result(row) or not row.get("orig"):
        return False
    return "hardtier" not in row["orig"].lower() and os.path.exists(os.path.join(wd, "out.kicad_pcb"))


def judge_extras(row, wd, outdir=None, pcbr=None, lock=True):
    """harness\\evaluate.py judge_extras for one row: strict C2, integrity, the D7 field name. The pcbr for
    capped types: `pcbr`, else the one the board ran with (<wd>\\pipeline.json), else the dev build.
    Output dir: `outdir`, else <judge dir>\\judge_x (not the router's work dir)."""
    import plat
    sys.path.insert(0, os.path.join(ROOT, "harness"))
    import evaluate
    if pcbr is None:
        pcbr = (read_json(os.path.join(wd, "pipeline.json")) or {}).get("pcbr")
        if not pcbr or not os.path.exists(pcbr):
            pcbr = os.path.join(ROUTER, "rs", "target", "release", "pcbr" + plat.EXE)
    orig = plat.map_path(row["orig"])
    out = outdir or os.path.join(judge_dir(wd), "judge_x")
    if lock:
        with _kicad_lock():
            return evaluate.judge_extras(os.path.join(wd, "out.kicad_pcb"), orig, out, pcbr=pcbr)
    return evaluate.judge_extras(os.path.join(wd, "out.kicad_pcb"), orig, out, pcbr=pcbr)


def fab_floor_wanted(row, wd):
    """Every row with a signed-off board, PW and hard tier (criterion 2's width checks, MERGED.md 2.15 / P9).
    PCBR_JUDGE_FAB=0: off."""
    if os.environ.get("PCBR_JUDGE_FAB", "1") == "0" or no_result(row):   # X14.2: no judged result, no judge step
        return False
    return os.path.exists(os.path.join(wd, "out.kicad_pcb"))


FAB_STEP = {1: "fab_floor", 2: "fab_floor.build2"}   # JUDGE_MERGED 2.4: an unstable board's two runs are two steps
BUILD2_REPORT = "ingest_report.build2.json"   # the checker's ingest_report.json, pinned beside the builder's (1.4, M48)


def fab_floor(row, wd, outdir=None, lock=True, build=1):
    """`build` 2 (AUDIT_MERGED M48; final JUDGE_MERGED 1.5, 2.4): the run with the second build's pinned report
    (<judge dir>\\ingest_report.build2.json; none is an error), KiCad step fab_floor.build2, output <judge
    dir>\\fab_floor_build2 -> {fab_floor_build2: detail, fab_floor_by_type_build2: by_type} only; the router contract and
    the columns are build 1's. Build 1:
    harness\\evaluate.py fab_floor_check for one row -> row fields: fab_floor_by_type (C2 types fab_floor_width,
    fab_floor_clearance, impedance_neck, pair_neck_mismatch), fab_floor (detail), router_contract_by_type
    ({"via_below_class": n, "via_in_pad": n} on our board: fails the row on its own, never C2; coordinator 11-15,
    1115f; 1115g: via_in_pad = type (ii) pads only), via_in_pad_exposed (type (i), 1115g) / via_in_pad_pofv /
    via_in_pad_declared / vip_row (columns), human_via_in_pad / _exposed / _other (disclosure),
    via_below_class, human_via_below_class, impedance_neck / human_impedance_neck and human_fab_by_type (ours
    beside the human's), ours_min_track_nm, human_min_track_nm, finer_than_human, pair_gap_neck,
    human_pair_gap_neck (outputs only, never in a verdict; coordinator 11-15 for the pair gap, the human's vias and
    the human's width checks). The judge report is the judge side's ingest_report.json (BGA regions, impedance
    nets and class widths from the board files). fab_floor (detail) also records what the via-in-pad exemptions read
    (AUDIT_MERGED M44 D): via_in_pad (the router report's block), via_in_pad_report {path, sha256}, via_in_pad_pin
    (the pin's declaration {fp_field, board_setup}; under a pin the declared exemptions are the pin's)."""
    import plat
    sys.path.insert(0, os.path.join(ROOT, "harness"))
    import evaluate
    jd = judge_dir(wd)
    if build not in FAB_STEP:
        raise ValueError("fab_floor build %r (1 or 2)" % (build,))
    if build == 2:   # the second build's report: the pinned file only, never another source (1.5, 1.8)
        rep = os.path.join(jd, BUILD2_REPORT)
        if not os.path.exists(rep):
            raise RuntimeError("no pinned %s in %s (the second build's report, AUDIT_MERGED M48)" % (BUILD2_REPORT, jd))
    else:
        rep = os.path.join(jd, "ingest_report.json")   # under a pin, the pinned file only (JUDGE_MERGED 1.8)
    if build == 1 and not os.path.exists(rep) and not pinned(wd) and os.path.exists(os.path.join(wd, "human_stats.json")):
        rep = os.path.join(wd, "ingest_report.json")  # a run from before the leak guard: S0 read the human board there
    if not os.path.exists(rep):
        raise RuntimeError("no judge-side ingest_report.json in %s" % jd)
    orig = plat.map_path(row["orig"]) if row.get("orig") else None
    human = orig if orig and os.path.exists(orig) else None
    project = os.path.splitext(orig)[0] if (orig and os.path.exists(os.path.splitext(orig)[0] + ".kicad_pro")) else None
    out = outdir or os.path.join(jd, "fab_floor" if build == 1 else "fab_floor_build2")
    if orig and project is None:
        # a board with no .kicad_pro: its own project file is the judge dir's pinned own.kicad_pro (RULES_GAPS.md 11-16
        # 16:5x, reading (iii)); fab_floor's clearance DRC takes it from a stem whose .kicad_pro is the function's file of
        # it and whose .kicad_dru is the board's own (none: none), as for any other board (harness\kpro.py)
        import kpro
        pdir = os.path.join(out, "project")
        os.makedirs(pdir, exist_ok=True)
        kpro.write_board_files(os.path.splitext(orig)[0], pdir, "board", judge_dir=jd)
        project = os.path.join(pdir, "board")
    # the router's own S0 report (read only): its via_in_pad block says whether this is a PCBR_VIP row (fab_floor's
    # via_in_pad_pofv exemptions; coordinator 11-15, 1115f). Which footprints the board file declares via-in-pad for
    # comes, under a pin, from the pin: the judge dir's via_in_pad_decl.json (box/pinseed.py writes and seals it);
    # a pinned judge dir without it is an error, so the row fails as fab_floor_check_error (AUDIT_MERGED M44 D,
    # JUDGE_MERGED 1.2 / 1.10). Unpinned: the router report's declarations, as before.
    rrep = os.path.join(wd, "ingest_report.json")
    rrep = rrep if os.path.exists(rrep) else None
    vdecl = None
    if pinned(wd):
        vdecl = os.path.join(jd, "via_in_pad_decl.json")
        if not os.path.exists(vdecl):
            raise RuntimeError("pinned judge dir %s has no via_in_pad_decl.json (the pin's via-in-pad declaration, "
                               "AUDIT_MERGED M44 D)" % jd)
    kw = {"human": human, "project": project, "router_report": rrep, "vip_decl": vdecl}
    if build == 2:   # the step's own name (2.4); build 1 keeps fab_floor_check's default step "fab_floor"
        kw["step"] = FAB_STEP[2]
    if lock:
        with _kicad_lock():
            x = evaluate.fab_floor_check(os.path.join(wd, "out.kicad_pcb"), rep, out, **kw)
    else:
        x = evaluate.fab_floor_check(os.path.join(wd, "out.kicad_pcb"), rep, out, **kw)
    detail = {k: x.get(k) for k in ("fab_floor_version", "floor_nm", "floor_bga_nm", "bga_regions", "impedance_nets",
                                    "pairs", "examples", "clearance_drc", "pair_gap", "router_contract",
                                    "human_via_below_class_examples", "human_via_in_pad_examples",
                                    "human_via_in_pad_by_fp")}
    # what the via-in-pad exemptions read (M44 D; JUDGE_MERGED 5.8 in valid.py): the router report's block, that
    # report's {path, sha256}, the pin's {fp_field, board_setup}
    detail.update({"via_in_pad": x.get("via_in_pad_block"), "via_in_pad_report": x.get("via_in_pad_report"),
                   "via_in_pad_pin": x.get("via_in_pad_pin")})
    if build == 2:
        return {"fab_floor_build2": detail, "fab_floor_by_type_build2": x.get("by_type")}
    rc = x.get("router_contract")
    return {"fab_floor_by_type": x.get("by_type"), "fab_floor": detail, "ours_min_track_nm": x.get("ours_min_track_nm"),
            "human_min_track_nm": x.get("human_min_track_nm"), "finer_than_human": x.get("finer_than_human"),
            "pair_gap_neck": x.get("pair_gap_neck"), "human_pair_gap_neck": x.get("human_pair_gap_neck"),
            "router_contract_by_type": ({"via_below_class": rc.get("via_below_class"), "via_in_pad": rc.get("via_in_pad")}
                                        if rc else None),
            "router_contract_checked": rc.get("checked", True) if rc else None,
            "router_contract_why": rc.get("why") if rc else None,
            "fab_inputs": x.get("fab_inputs"), "fab_inputs_missing": x.get("fab_inputs_missing"),
            "via_below_class": x.get("via_below_class"), "human_via_below_class": x.get("human_via_below_class"),
            "via_in_pad": x.get("via_in_pad"), "via_in_pad_pofv": x.get("via_in_pad_pofv"),
            "via_in_pad_declared": x.get("via_in_pad_declared"), "vip_row": x.get("vip_row"),
            "via_in_pad_exposed": x.get("via_in_pad_exposed"),
            "human_via_in_pad": x.get("human_via_in_pad"),
            "human_via_in_pad_exposed": x.get("human_via_in_pad_exposed"),
            "human_via_in_pad_other": x.get("human_via_in_pad_other"),
            "impedance_neck": (x.get("by_type") or {}).get("impedance_neck"),
            "human_impedance_neck": x.get("human_impedance_neck"), "human_fab_by_type": x.get("human_fab_by_type")}


KICAD_CLI_STEPS = ("drc", "ref_drc", "strict_drc", "fab_drc")   # kicad-cli `pcb drc`; every other step is KiCad's python


def _bench_fail(e):
    """fail_bench of an exception a bench step raised: the KiCad step's failure record (KicadStepError.fail; after
    fab_floor's status 76 fab_drc's over its every run, evaluate.fab_floor_check), else the bench's own (process bench)"""
    f = getattr(e, "fail", None)
    if isinstance(f, dict):
        return dict(f)
    return {"process": "bench", "where": "bench", "step": None, "rcs": [], "cause": "error", "tries": 0}


def augment(row, wd):
    """Human numbers from ingest's human_stats.json (judge dir); our centre-terminated WL if the row lacks it; the
    judge extras (strict C2, integrity) on PW rows; criterion 2's width checks (fab_floor) on every signed-off row.
    D7 (criterion 3's like-for-like human WL) is the row's
    wl_ref_trim_mm (signoff: pcbr opt in human mode, wl_ref_trim_src), named in c3_wl_ref_field; the python
    in-pad estimate stays as signoff's wl_ref_trim_py_mm (informational), so h_wl_trim_mm is no longer written.
    Last, the row's verdict fields all4 and c2_drc_clean are set from evaluate_row (JUDGE_MERGED X15.2: written here
    only; the sign-off's and the pipeline's own stay under all4_pipeline / c2_drc_clean_pipeline as they wrote them),
    then the row's list-F kinds (X14.1, row_kinds) and crash (X14.2: true only when kinds holds crash).
    Under a pin (JUDGE_MERGED 1.8) the judge dir's files are checked against the seal first; a failed check is
    recorded in pin_check (ok false: the set fails validity, 5.5) and no judge step reads the files."""
    pin_bad = False
    seal = None
    if pinned(wd):
        import signoff
        seal, probs = signoff.pin_check(judge_dir(wd))
        if probs:
            pin_bad = True
            pc = dict(row.get("pin_check") or {})
            pc.update(ok=False, problems=list(pc.get("problems") or []) + ["bench: " + p for p in probs])
            row["pin_check"] = pc
    if isinstance(seal, dict) and not pin_bad:
        pin_row_fields(row, seal)
    hs = (human_stats(wd) or {}) if not pin_bad else {}
    row.setdefault("connections", hs.get("connections"))
    if hs:
        row["h_unconnected"] = hs.get("unconnected")
        row["h_vias"] = hs.get("vias")
        row["h_wl_mm"] = hs.get("wirelength_mm")
        row["h_wl_center_mm"] = hs.get("wl_center_mm")
        for k in ("drc_by_type", "drc_route_by_type", "drc_errors"):
            if k in hs:
                row["h_" + k] = hs[k]
    if row.get("wl_center_mm") is None and not no_result(row):
        rp = None
        for name in ("opt.routes", "detail.routes"):
            if os.path.exists(os.path.join(wd, name)):
                rp = os.path.join(wd, name)
                break
        if rp and os.path.exists(os.path.join(wd, "board.pcbr")):
            try:
                import pcbr_io
                b = pcbr_io.read_board(os.path.join(wd, "board.pcbr"))
                m = pcbr_io.routes_wl_metrics(b, pcbr_io.read_routes(rp))
                row["wl_center_mm"] = round(m["wl_center"] * 1e-6, 3)
                row["wl_center_src"] = "pcbr_io:" + os.path.basename(rp)
            except Exception as e:  # noqa: BLE001
                row["wl_center_err"] = repr(e)
    if "wl_ref_trim_mm" in row:
        row["c3_wl_ref_field"] = "wl_ref_trim_mm"
    # the bench's KiCad steps (crash retry; JUDGE_MERGED 2.5 / 2.6): their records in kicad_steps_bench, on every row
    # the bench augments, in start order (fab_floor's inner fab_drc runs after fab_floor's own record). fail_bench (the
    # design's kicad_fail_bench, named as 2.6 names kicad_fail `fail`) is the failure record of the first bench step
    # that failed: a judge extra's KiCad step that judge_extras caught itself (its *_error field keeps the text), else
    # the exception a step raised (fab_floor's own record's; after fab_floor's status 76 fab_drc's over its every run,
    # with the first failed attempt's cause: design 1.8, ruling 2), else the bench's own error (process bench). It is
    # cleared first, so a row augmented again carries this augment's (check 丙-4). The row keeps its numbers: C2 fails
    # as fab_floor_check_error, as before. The log: <judge dir>\kicad_steps.jsonl. (Crash-retry patch 03, fixed
    # version, judge master eeb673c, by hand inside the pin-checked augment: a failed pin check runs no judge step.)
    import kicad_step
    row.pop("fail_bench", None)
    fails = []
    with kicad_step.context("bench", log=os.path.join(judge_dir(wd), "kicad_steps.jsonl")) as bsteps:
        if judge_extras_wanted(row, wd) and not pin_bad:
            try:
                row.update(judge_extras(row, wd))
            except Exception as e:  # noqa: BLE001  (the row is kept; the extras are informational)
                row["judge_x_error"] = repr(e)[:600]
                fails.append(_bench_fail(e))
            fails[:0] = [kicad_step.fail_record(r, "kicad-cli" if r.get("step") in KICAD_CLI_STEPS else "kicad-python")
                         for r in bsteps if not r.get("ok")][:1]
        for k in ("fab_floor_build2", "fab_floor_by_type_build2", "fab_floor_build2_error"):
            row.pop(k, None)   # a row augmented again carries this augment's second run only
        if pin_bad:
            row["fab_floor_error"] = "pin check failed: no judge step reads the judge dir (JUDGE_MERGED 1.8)"
        elif fab_floor_wanted(row, wd):
            try:
                row.update(fab_floor(row, wd))
            except Exception as e:  # noqa: BLE001  (C2 then fails with fab_floor_check_error: never a silent pass)
                row["fab_floor_error"] = repr(e)[:600]
                fails.append(_bench_fail(e))
            # M48 (JUDGE_MERGED 1.5, 2.4): on a board the pin marks "reference unstable" fab_floor runs again with the
            # second build's report, its own step fab_floor.build2; not on "reference unstable, one build" (1.11: once)
            if MARK_UNSTABLE in (row.get("ref_marks") or []):
                try:
                    row.update(fab_floor(row, wd, build=2))
                except Exception as e:  # noqa: BLE001  (C2 then fails with fab_floor_check_error on build 2's set)
                    row["fab_floor_build2_error"] = repr(e)[:600]
                    fails.append(_bench_fail(e))
    row["kicad_steps_bench"] = list(bsteps)
    if fails:
        row["fail_bench"] = fails[0]
    set_verdict_fields(row, evaluate_row(row, human=hs))
    row["kinds"] = row_kinds(row)
    row["crash"] = "crash" in row["kinds"]


def set_verdict_fields(row, e):
    """JUDGE_MERGED X15.2: the row's all4 / c2_drc_clean are written here only, from evaluate_row's verdicts `e`.
    The sign-off's and the pipeline's own values stay under all4_pipeline / c2_drc_clean_pipeline as they wrote them:
    nothing is moved. router_contract_violations = evaluate_row's own count (our vias below their class outside the
    BGA exemption, via_in_pad on type (ii) pads), separate from C2; "not checked" when it was not checked."""
    row["all4"] = bool(e["all4"])
    row["c2_drc_clean"] = bool(e["c2"])
    row["router_contract_violations"] = e["router_contract"] if e["router_contract_checked"] is True else "not checked"


def cmd_run(a):
    boards = load_boards(a.boards, a.layers, a.only.split(",") if a.only else None, a.limit)
    if a.timeout is None:   # X14.3: the defaults' one place is pipeline.py
        import pipeline
        a.timeout = pipeline.default_timeout(boards)
    os.makedirs(a.run_root, exist_ok=True)
    rows_path = os.path.join(a.run_root, "rows.jsonl")
    done, _ = load_rows(rows_path)
    for b in boards:
        if b["id"] in done and not a.redo:
            continue
        row = run_one(b, a.run_root, a.cmd, a.threads, a.timeout)
        with open(rows_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        e = evaluate_row(row, hs_dir=os.path.join(a.run_root, "boards", b["id"]))
        print(json.dumps({"id": b["id"], "all4": e["all4"], "c1": e["c1"], "excess": e["excess"],
                          "vias": row.get("vias"), "vias_ref": e["vias_ref"], "wl": row.get("wl_mm"),
                          "wl_ref_ll": e["wl_ref_ll"], "time_s": row.get("time_s"), "cause": e["cause"],
                          "error": row.get("error")}), flush=True)
    write_tables(a.run_root, a.boards, a.layers, a.fr, a.results, a.title)
    return 0


# ----------------------------------------------------------------------------------------------
# criteria

def _excess_types_fr(by_type, route_by_type, ref_by_type, ref_route_by_type):
    """The Freerouting baseline rows' old reading only (JUDGE_MERGED Part 5 A10: no scored table uses it; it stays to
    read old rows): per error type, routing excess + non-routing excess over the human board, with the old total-count
    fallback when a split is unknown. Our rows never use it (X1.7: evaluate.excess_by_type)."""
    out = {}
    by_type = by_type or {}
    for k, v in by_type.items():
        if not k.startswith("error:"):
            continue
        if route_by_type is not None and ref_route_by_type is not None:
            r = (route_by_type or {}).get(k, 0)
            R = (ref_route_by_type or {}).get(k, 0)
            ex = max(0, r - R) + max(0, (v - r) - ((ref_by_type or {}).get(k, 0) - R))
        else:
            ex = max(0, v - (ref_by_type or {}).get(k, 0))
        if ex:
            out[k.split(":", 1)[1]] = ex
    return out


TRIM_SOURCES = ("pcbr-opt-human", "empty")   # X2.1 / X2.4: the only sources of a judged wl_ref_trim_mm


def _evaluate():
    sys.path.insert(0, os.path.join(ROOT, "harness"))
    import evaluate
    return evaluate


def ref_sets(r):
    """AUDIT_MERGED M48 / M45 (JUDGE_MERGED 1.5, 1.8): the row's reference value sets, in order, as (name, values,
    fab_floor_by_type): build 1 = the row's own reference fields (REF_KEYS present on the row) with fab_floor_by_type;
    build 2 = the ref2_* fields, when the row has any, with fab_floor_by_type_build2; then each of ref_register_sets
    (the confirmation register's further sets) with build 1's fab output (fab_floor reads no register value)."""
    out = [("build 1", {k: r[k] for k in REF_KEYS if k in r}, r.get("fab_floor_by_type"))]
    if any(k.startswith("ref2_") for k in r):
        out.append(("build 2", {k: r["ref2_" + k] for k in REF_KEYS if ("ref2_" + k) in r}, r.get("fab_floor_by_type_build2")))
    for i, s in enumerate(r.get("ref_register_sets") or []):
        out.append(("register %d" % (i + 1), {k: s[k] for k in REF_KEYS if k in s} if isinstance(s, dict) else {},
                    r.get("fab_floor_by_type")))
    return out


def _ll(s):
    """C3's human length of one value set (X2.1, M53 / JUDGE_MERGED 1.4): wl_ref_trim_mm of a judged source, and when the
    set has wl_ref_trim_kicad_mm, the smaller of the two; that key present and None: no like-for-like length (None)."""
    t = s.get("wl_ref_trim_mm") if s.get("wl_ref_trim_src") in TRIM_SOURCES else None
    if t is None:
        return None
    if "wl_ref_trim_kicad_mm" in s:
        k = s["wl_ref_trim_kicad_mm"]
        return None if k is None else min(t, k)
    return t


def _c2_part(r, s, fab, failed, fab_detail=None):
    """C2 of the row against one value set: X1.7's excess_by_type on our counts and the set's (a missing count is never
    an empty list, X7.1, X1.4), plus the four fab types of that set's fab output (X1.2: none on a row with a result
    fails as fab_floor_check_error). `fab_detail`: that fab output's detail (row fab_floor, or fab_floor_build2 for build
    2): X1.5 third bullet / X13 (a v7 fix): fab_floor's own clearance list capped (clearance_drc.capped, the one table)
    with no counted hit is "capped, not comparable"; with a counted hit the type fails as counted.
    -> (excess_by_type, split_missing, not_comparable, capped, fab_missing)"""
    # M50 / X1.5: the rules beside our board at its DRC (evaluate.score's drc_rule_severity; absent: not recorded, which
    # excess_by_type reads strictly), for a type capped on our board with no error listed
    ours = {"by_type": r.get("drc_by_type"), "route_by_type": r.get("drc_route_by_type"),
            "rule_severity": r.get("drc_rule_severity")}
    hum = {"by_type": s.get("ref_drc_by_type"), "route_by_type": s.get("ref_drc_route_by_type")}
    for side in (ours, hum):
        if side["by_type"] is None:
            side["route_by_type"] = None
    x = _evaluate().excess_by_type(ours, hum)
    ex = dict(x["excess_by_type"])
    fab_missing = []
    if fab is not None and "via_below_class" in fab:   # fab_floor v3: the router contract's count now (build 1's)
        fab = {k: v for k, v in fab.items() if k != "via_below_class"}
    if fab is not None:
        for k, v in fab.items():
            if v:
                ex[k] = ex.get(k, 0) + v
        fab_missing = [t for t in FAB_TYPES if fab.get(t) is None]
    elif not failed:
        ex["fab_floor_check_error"] = 1   # X1.2: a signed-off row with no fab output, fab_floor_error set or not
    nc = list(x["not_comparable"])
    cd = (fab_detail or {}).get("clearance_drc") if isinstance(fab_detail, dict) else None
    if fab is not None and isinstance(cd, dict) and cd.get("capped") is True and fab.get("fab_floor_clearance") == 0:
        nc.append("fab_floor_clearance")   # X1.5: capped with no counted hit
    return ex, x["split_missing"], nc, x["capped"], fab_missing


def _set_verdicts(r, s, part, failed):
    """by_set's entry of one value set: its C2 and C3 parts alone."""
    ex, sm, nc, fm = part
    checked = (not failed) and not sm and not fm
    excess = sum(ex.values()) if checked else None
    ll, vr = _ll(s), s.get("vias_ref")
    wl = r.get("wl_exact_mm")
    return {"c2": bool(checked and excess == 0 and not nc),
            "c3_vias": (not failed) and r.get("vias") is not None and vr is not None and r["vias"] <= vr,
            "c3_wl": (not failed) and wl is not None and ll is not None and round(wl, 4) <= round(ll, 4) + 1e-6,
            "excess": excess, "wl_ref_ll": ll, "vias_ref": vr}


def evaluate_row(r, hs_dir=None, fr=False, human=None):
    """Uniform criteria for one row (pcb-family\\judge_freeze\\JUDGE_MERGED.md X1, X2, X7, X13, X14, X15).
    Our rows: the reference is the row's own reference fields, which the sign-off wrote from the pinned files (1.8); no
    criterion falls back on human_stats, h_* fields or the Freerouting row (1.3, X1.4, X2.3). `human` (human_stats)
    feeds only the reported centre-terminated ratio. C2 = evaluate.excess_by_type (X1.7: always computed from the
    counts, never the row's stored excess_by_type; capped types by X1.5 / X13 from the counts and the one cap table)
    plus the four fab types as absolute counts; a row with a result and no fab_floor output fails C2 as
    fab_floor_check_error (X1.2); a missing split or count leaves C2 not checked (X1.4). C3 = vias <= vias_ref and
    wl_exact_mm <= wl_ref_trim_mm (source pcbr-opt-human or empty), both as printed to 0.0001 mm (X2.2). `failed`
    (X14.2): no judged result (a crash, a timeout, or an error row without an open count), with the row's kinds
    beside it. `fr`: a Freerouting baseline row, read as before (A10: old rows only).
    Every value set of the reference (AUDIT_MERGED M48, M45; JUDGE_MERGED 1.5, 1.8; ref_sets): build 1 (the row's own
    reference fields, fab_floor_by_type), build 2 (ref2_*, with fab_floor_by_type_build2; a row with ref2_* and no second
    fab output fails C2 as fab_floor_check_error) and each of ref_register_sets (with build 1's fab output). C2 and C3
    hold only when they hold against every set: excess_by_type is the per-type maximum, not_comparable the union,
    vias_ref and wl_ref_ll the minima ((b) reads them); by_set gives each set's verdicts. C3's human length of one set
    (M53, JUDGE_MERGED 1.4) is the smaller of wl_ref_trim_mm and the pin's KiCad length wl_ref_trim_kicad_mm; that key
    present and null is no like-for-like length (C3 not checked); a row without the key (a dev or old row) reads
    wl_ref_trim_mm alone. A row the pin marks "reference unstable, one build" passes neither C2 nor C3 (1.11); a row
    marked "reference unstable" without ref2_* has C2 and C3 not checked (its second build's values are missing)."""
    human = human or {}
    e = {"failed": no_result(r), "kinds": row_kinds(r)}
    unc = r.get("unconnected")
    e["unconnected"] = unc
    e["c1"] = (not e["failed"]) and unc == 0
    split_missing, not_comparable, fab_missing = False, [], []
    sets = [] if fr else ref_sets(r)
    per = []   # each set's C2 part: (excess_by_type, split_missing, not_comparable, fab_missing)
    if fr:
        ref_by = r.get("ref_drc_by_type")
        ref_route = r.get("ref_drc_route_by_type")
        if ref_by is None:
            ref_by = r.get("h_drc_by_type", human.get("drc_by_type"))
        if ref_route is None:
            ref_route = r.get("h_drc_route_by_type", human.get("drc_route_by_type"))
        ex = _excess_types_fr(r.get("drc_by_type"), r.get("drc_route_by_type"), ref_by, ref_route)
        capped = None
    else:
        capped = None
        for i, (name, s, sfab) in enumerate(sets):
            # the fab output's detail of this set (X1.5 / X13: its clearance cap flag): build 2's own, else build 1's
            det = r.get("fab_floor_build2") if name == "build 2" else r.get("fab_floor")
            ex_s, sm_s, nc_s, cap_s, fm_s = _c2_part(r, s, sfab, e["failed"], det)
            per.append((ex_s, sm_s, nc_s, fm_s))
            if i == 0:
                capped = cap_s
        # every set must pass (M48): per type the largest excess, every type not comparable in some set
        ex = {}
        for ex_s, sm_s, nc_s, fm_s in per:
            for k, v in ex_s.items():
                ex[k] = max(ex.get(k, 0), v)
            split_missing = split_missing or sm_s
            not_comparable += [t for t in nc_s if t not in not_comparable]
            fab_missing += [t for t in fm_s if t not in fab_missing]
    # criterion 2's width checks (user ruling 11-14, MERGED.md 2.15 / P9; X1.2): absolute, each its own type, in
    # _c2_part per value set (build 1's output, build 2's for the second build). finer_than_human never enters a verdict.
    fab = r.get("fab_floor_by_type")
    rcv = dict(r.get("router_contract_by_type") or {})
    if fab is not None and "via_below_class" in fab:
        # a row judged by fab_floor v3 (via_below_class was a C2 type): the count is the router contract's now
        fab = {k: v for k, v in fab.items() if k != "via_below_class"}
        rcv.setdefault("via_below_class", r["fab_floor_by_type"]["via_below_class"])
    if fr:
        if fab is not None:
            for k, v in fab.items():
                if v:
                    ex[k] = ex.get(k, 0) + v
        elif r.get("fab_floor_error"):
            ex["fab_floor_check_error"] = 1
    e["fab_by_type"] = fab
    e["finer_than_human"] = r.get("finer_than_human")
    e["excess_by_type"] = ex
    e["c2_split_missing"] = split_missing
    e["c2_not_comparable"] = not_comparable
    e["c2_fab_missing"] = fab_missing
    e["capped_types"] = capped
    e["c2_checked"] = (not e["failed"]) and not split_missing and not fab_missing
    e["excess"] = sum(ex.values()) if e["c2_checked"] else None
    e["c2"] = e["c2_checked"] and e["excess"] == 0 and not not_comparable
    # router contract (coordinator 11-15; user rule 11-14): our vias below their class's via outside the BGA
    # exemption fail the row on their own, with their own count; never C2, never a pass
    # A judge report without the via block (S0 before 05a3269, fab_floor's fab_inputs "pre-landing") or a row without
    # fab_floor output leaves the contract "not checked": router_contract None, never 0, and the row fails all4
    # (coordinator 11-15: a contract we could not verify is never claimed as a pass)
    # 1115f (coordinator 11-15): via_in_pad joins the contract; a row judged before fab_floor v6 has not checked it,
    # so its contract is "not checked" (fab_floor before v6), never a pass
    # 1115g (coordinator 11-15): via_in_pad counts only type (ii) pads (fab_floor v7; a via in an exposed / thermal
    # pad of its own net is the column via_in_pad_exposed); a v6 row's via_in_pad holds both types, so a row judged
    # before fab_floor v7 is stale: "not checked" (fab_floor before v7), rejudge it (the strict rule, no special case)
    rcv0 = dict(rcv)
    if rcv and "via_in_pad" not in rcv:
        rcv["via_in_pad"] = None
    ffv = (r.get("fab_floor") or {}).get("fab_floor_version")
    v7 = ffv is not None and int(ffv) >= 7
    e["router_contract_by_type"] = rcv
    if fr:  # a Freerouting baseline row: the contract binds our router only (user rule 11-14), so it does not apply
        e["router_contract_checked"], e["router_contract"], e["router_ok"] = "n/a", None, not e["failed"]
        e["router_unchecked_why"] = None
    else:
        e["router_contract_checked"] = (bool(rcv) and all(v is not None for v in rcv.values())
                                        and r.get("router_contract_checked") is not False and v7)
        e["router_contract"] = sum(int(v) for v in rcv.values()) if e["router_contract_checked"] else None
        e["router_ok"] = (not e["failed"]) and e["router_contract_checked"] and e["router_contract"] == 0
        if e["router_contract_checked"]:
            why = None
        elif not rcv0:
            why = "fab_floor before v4" if r.get("fab_floor_by_type") is not None else "no fab output"
        elif r.get("fab_inputs") == "pre-landing" or rcv0.get("via_below_class", 0) is None:
            why = "pre-landing inputs"
        elif "via_in_pad" not in rcv0:
            why = "fab_floor before v6"
        elif not v7:
            why = "fab_floor before v7"
        elif rcv0.get("via_in_pad") is None:
            why = "pad geometry missing"
        else:
            why = "not checked"
        e["router_unchecked_why"] = why
    e["via_in_pad_exposed"] = r.get("via_in_pad_exposed")
    e["via_in_pad_pofv"] = r.get("via_in_pad_pofv")
    e["via_in_pad_declared"] = r.get("via_in_pad_declared")
    e["vip_row"] = r.get("vip_row")
    e["fab_inputs"] = r.get("fab_inputs")
    if fr:
        vias_ref = r.get("vias_ref", r.get("h_vias", human.get("vias")))
        wl_raw = r.get("wl_ref_mm", r.get("h_wl_mm", human.get("wirelength_mm")))
        wl_ll = wl_raw
        wl = r.get("wl_exact_mm", r.get("wl_mm"))
    else:
        # X2: vias_ref and the trimmed human length are the pin's (the row's fields from the sign-off); no fallback to
        # h_vias, human_stats, the python estimate or the raw length; our length is wl_exact_mm only (X7.1). Every value
        # set (M48): the smallest vias_ref and the smallest like-for-like length (M53: min with KiCad's); None in any set
        # leaves C3 not checked
        vrs = [s.get("vias_ref") for _, s, _ in sets]
        vias_ref = None if (not vrs or any(v is None for v in vrs)) else min(vrs)
        lls = [_ll(s) for _, s, _ in sets]
        wl_ll = None if (not lls or any(v is None for v in lls)) else min(lls)
        wl_raw = r.get("wl_ref_mm")
        wl = r.get("wl_exact_mm")
    e["vias_ref"] = vias_ref
    e["wl_ref_raw"] = wl_raw
    e["wl_ref_ll"] = wl_ll
    e["wl"] = wl
    e["c3_vias"] = (not e["failed"]) and r.get("vias") is not None and vias_ref is not None and r["vias"] <= vias_ref
    if fr:
        e["c3_wl"] = (not e["failed"]) and wl is not None and wl_ll is not None and wl <= wl_ll + 1e-6
    else:   # X2.2: compared as printed, both to 0.0001 mm; 1e-6 mm is a float guard only
        e["c3_wl"] = ((not e["failed"]) and wl is not None and wl_ll is not None
                      and round(wl, 4) <= round(wl_ll, 4) + 1e-6)
    e["c3"] = e["c3_vias"] and e["c3_wl"]
    marks = [] if fr else [m for m in (r.get("ref_marks") or []) if isinstance(m, str)]
    e["ref_unstable"] = [m for m in marks if m.startswith(MARK_UNSTABLE)]
    e["ref_sets"] = 1 if fr else len(sets)
    e["by_set"] = [] if fr else [_set_verdicts(r, s, p, e["failed"]) for (_, s, _), p in zip(sets, per)]
    # 1.11 (M46 D): on a board marked "reference unstable, one build" no row passes C2 or C3. 1.5 / 1.8: a row of a board
    # marked "reference unstable" passes only against every value; without the second build's values it cannot
    e["ref_one_build"] = MARK_ONE_BUILD in marks
    e["ref2_missing"] = MARK_UNSTABLE in marks and not any(k.startswith("ref2_") for k in r)
    if e["ref_one_build"] or e["ref2_missing"]:
        e["c2"] = False
        e["c3"] = False
    e["wl_ratio"] = (wl / wl_ll) if (wl is not None and wl_ll) else None
    e["wl_ratio_raw"] = (wl / wl_raw) if (wl is not None and wl_raw) else None
    hc = r.get("h_wl_center_mm", human.get("wl_center_mm", wl_raw))
    wc = r.get("wl_center_mm") if not fr else wl
    e["wl_ratio_center"] = (wc / hc) if (wc is not None and hc) else None
    t = r.get("time_s")
    e["time_s"] = t
    e["c5"] = (not e["failed"]) and t is not None and t <= JUDGE_TIME
    e["m1_time"] = t is not None and t <= M1_TIME
    e["all4"] = bool(e["c1"] and e["c2"] and e["c3"] and e["c5"] and e["router_ok"])
    e["cause"] = census_cause(e)
    return e


def census_cause(e):
    """One primary cause per failing row. A row with no judged result gives its kind (X14.b: crash, timeout, error
    or missing board; "crash" when the row has none of them); C2's cause names the type (X1.5)."""
    if e["all4"]:
        return None
    if e["failed"]:
        k = [x for x in (e.get("kinds") or []) if x in NO_RESULT_KINDS]
        return k[0] if k else "crash"
    if not e["c1"]:
        return "open nets"
    if e.get("ref_one_build"):   # JUDGE_MERGED 1.11 (M46 D): no C2, no C3 on this board
        return "reference unstable, one build"
    if e.get("ref2_missing"):    # 1.5 / 1.8 (M48): a row of an unstable board without the second build's values
        return "reference unstable: the second build's values are missing"
    if not e["c2"]:
        if e.get("c2_split_missing"):
            return "C2 not checked (routing split missing)"
        if e.get("c2_fab_missing"):
            return "C2 not checked (fab types missing: %s)" % ", ".join(e["c2_fab_missing"])
        if e["excess_by_type"]:
            worst = max(e["excess_by_type"].items(), key=lambda kv: kv[1])[0]
            return "excess DRC (%s)" % worst
        if e.get("c2_not_comparable"):
            return "capped, not comparable (%s)" % ", ".join(e["c2_not_comparable"])
        return "excess DRC (?)"
    if not e.get("router_ok", True):
        if e.get("router_unchecked_why"):
            return "router contract not checked (%s)" % e["router_unchecked_why"]
        return "router contract (%s)" % ", ".join(k for k, v in sorted(e["router_contract_by_type"].items()) if v)
    if not e["c3_vias"]:
        return "vias > human" if e.get("vias_ref") is not None else "C3 not checked (no vias_ref)"
    if not e["c3_wl"]:
        return "WL > human" if e.get("wl_ref_ll") is not None else "C3 not checked (no pinned trimmed length)"
    if not e["c5"]:
        return "time"
    return "crash"


# ----------------------------------------------------------------------------------------------
# tables

def _yn(v):
    return "y" if v else "-"


def _f(v, nd=2):
    return "" if v is None else ("%.*f" % (nd, v))


def short(bid, n=34):
    return bid if len(bid) <= n else bid[:n - 1] + "~"


def extras_summary(rows, ids, ev):
    """Counts of the judge extras over the rows that have them (None if no row has them)."""
    xs = [b for b in ids if b in rows and "judge_x_version" in rows[b]]
    if not xs:
        return None
    sv = {}
    for b in xs:
        v = rows[b].get("c2_strict_verdict") or "error"
        sv[v] = sv.get(v, 0) + 1
    strict_fail = [b for b in xs if rows[b].get("c2_strict") is not True]
    all4 = [b for b in xs if ev.get(b, {}).get("all4")]
    all4_strict = [b for b in all4 if rows[b].get("c2_strict") is True]
    ig_ok = [b for b in xs if rows[b].get("integrity_ok") is True]
    ig_bad = [b for b in xs if rows[b].get("integrity_ok") is not True]
    line = ("Judge extras (A, 11-14; %d rows): strict C2 (the five checks the board's .kicad_pro ignores - "
            "%s - set to error on both boards; per-type excess over the human, capped types by pcbr counts) %s; "
            "all four with strict C2 %d of %d all-four rows. Integrity (footprints and pads by reference, zones, "
            "Edge.Cuts, min track width): ok %d, not ok %d. C3's human WL (D7) = wl_ref_trim_mm."
            % (len(xs), ", ".join(("hole_clearance", "copper_edge_clearance", "annular_width", "drill_out_of_range",
                                   "solder_mask_bridge")),
               ", ".join("%s %d" % (k, v) for k, v in sorted(sv.items())), len(all4_strict), len(all4),
               len(ig_ok), len(ig_bad)))
    return {"line": line, "rows": len(xs), "strict_verdicts": sv, "strict_fail": strict_fail, "all4": len(all4),
            "all4_strict": len(all4_strict), "all4_strict_lost": [b for b in all4 if b not in all4_strict],
            "integrity_ok": len(ig_ok), "integrity_bad": ig_bad}


def stale_rows(rows):
    """Rows whose all4 is not comparable under today's evaluate_row (coordinator 11-15): fab_floor output before v4
    (no router contract), v4-v5 (router contract without via_in_pad, 1115f), v6 (via_in_pad without the pad-type
    split, 1115g), fab_inputs pre-landing, or no fab_floor output on a row that did not crash.
    JUDGE_MERGED X9.1 (the one line, X9.2): a row with a judged result is stale when its fab_floor output has no
    fab_floor_version or one below 7, or a fab_inputs that is not "landing" (pre_landing: any other value, absent
    included); or when it has no fab_floor output and no fab_floor_error. A row with fab_floor_error is a judge-step
    tool failure, not stale. Failure rows (no_result) are not stale.
    -> {"before_v4": [ids], "before_v6": [ids], "before_v7": [ids], "pre_landing": [ids], "no_fab": [ids]}."""
    out = {"before_v4": [], "before_v6": [], "before_v7": [], "pre_landing": [], "no_fab": []}
    for bid, r in rows.items():
        if no_result(r):
            continue
        if r.get("fab_floor_by_type") is not None:
            v = (r.get("fab_floor") or {}).get("fab_floor_version")
            if v is None or int(v) < 4:
                out["before_v4"].append(bid)
            elif int(v) < 6:
                out["before_v6"].append(bid)
            elif int(v) < 7:
                out["before_v7"].append(bid)
            elif r.get("fab_inputs") != "landing":
                out["pre_landing"].append(bid)
        elif r.get("fab_inputs") == "pre-landing":
            out["pre_landing"].append(bid)
        elif not r.get("fab_floor_error"):
            out["no_fab"].append(bid)
    return out


def stale_banner(rows, label):
    """The one-line banner over a table of stale rows (None when every row was judged under fab_floor v7+ on
    landing inputs)."""
    st = stale_rows(rows)
    n = sum(len(v) for v in st.values())
    if not n:
        return None
    return ("**%d of %d rows judged before fab_floor v7 / on pre-landing inputs: all4 not comparable; rejudge "
            "(bench.py rejudge) or read with the bench of the commit that judged them.** Set %s: before v4 %d, "
            "v4-v5 (router contract without via_in_pad) %d, v6 (via_in_pad without the pad-type split) %d, "
            "pre-landing inputs %d, no fab_floor output %d."
            % (n, len(rows), label, len(st["before_v4"]), len(st["before_v6"]), len(st["before_v7"]),
               len(st["pre_landing"]), len(st["no_fab"])))


def write_tables(run_root, boards_path=None, layers=None, fr_path=None, results=None, title=None):
    rows, order = load_rows(os.path.join(run_root, "rows.jsonl"))
    ids = order
    if boards_path and os.path.exists(boards_path):
        ids = [b["id"] for b in load_boards(boards_path, layers)]
    fr_rows = {}
    fr_path = fr_path or DEFAULT_FR
    if fr_path and os.path.exists(fr_path):
        fr_rows, _ = load_rows(fr_path)
    title = title or os.path.basename(os.path.normpath(run_root))
    ev = {}
    fev = {}
    for bid in ids:
        hs = human_stats(os.path.join(run_root, "boards", bid)) or {}
        if bid in rows:
            ev[bid] = evaluate_row(rows[bid], human=hs)
        if bid in fr_rows:
            fev[bid] = evaluate_row(fr_rows[bid], fr=True, human=hs)
    n_all = len(ids)
    have = [b for b in ids if b in ev]

    def summary(E, set_ids, label):
        n = len(set_ids)
        es = [E[b] for b in set_ids if b in E]
        comp = [e for e in es if e["c1"]]
        r = {"label": label, "boards": n, "rows": len(es),
             "complete": sum(1 for e in es if e["c1"]),
             "c2": sum(1 for e in es if e["c2"]),
             "c3_of_complete": sum(1 for e in comp if e["c3"]),
             "vias_ok_of_complete": sum(1 for e in comp if e["c3_vias"]),
             "wl_ok_of_complete": sum(1 for e in comp if e["c3_wl"]),
             "all4": sum(1 for e in es if e["all4"]),
             "m1_time": sum(1 for e in es if e["m1_time"]),
             # X14.b: rows with no judged result, counted per kind (crash / timeout / error / missing board)
             "failed": {k: sum(1 for e in es if e["failed"] and census_cause(e) == k) for k in NO_RESULT_KINDS},
             "n_complete": len(comp)}
        ratios = [e["wl_ratio"] for e in comp if e["wl_ratio"]]
        r["wl_ratio_median"] = statistics.median(ratios) if ratios else None
        cr = [e["wl_ratio_center"] for e in comp if e["wl_ratio_center"]]
        r["wl_center_ratio_median"] = statistics.median(cr) if cr else None
        ts = [e["time_s"] for e in es if e["time_s"] is not None]
        r["time_median"] = statistics.median(ts) if ts else None
        r["time_max"] = max(ts) if ts else None
        r["time_total"] = sum(ts) if ts else None
        return r

    S = summary(ev, ids, "ours")
    F = summary(fev, ids, "Freerouting 2.5.0")
    L = []
    w = L.append
    banner = stale_banner({b: rows[b] for b in have}, title)
    stale = banner is not None   # X9.3: a set with a stale row prints the banner and no all-four count

    def n4(v):
        return "n/a (stale rows, X9.3)" if stale else str(v)
    if banner:
        print(banner, flush=True)
        w(banner)
        w("")
    w("# %s: per-board table" % title)
    w("")
    w("Generated %s by `router\\py\\bench.py` from `%s` (%d of %d boards have a row). Freerouting: `%s`."
      % (time.strftime("%Y-%m-%d %H:%M"), os.path.join(run_root, "rows.jsonl"), len(have), n_all, fr_path))
    w("")
    w("Criteria: C1 complete; C2 no error type with more items than the human board (routing-attributable "
      "and other items counted separately); C3 vias <= human and WL <= human like-for-like (ours: trimmed "
      "copper vs the human copper trimmed by the same in-pad rule; Freerouting: raw vs raw); C5 time <= 1 h. "
      "WL ratio = ours / human like-for-like; ctr = centre-terminated ours / centre-terminated human.")
    w("")
    w("| | boards | rows | complete | C2 | C3 of complete (vias / WL) | all four | <= 60 s | no result: crash / timeout / error / missing board | WL ratio median | ctr ratio median | time median / max / total s |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for s in (S, F):
        w("| %s | %d | %d | %d | %d | %d of %d (%d / %d) | **%s** | %d | %s | %s | %s | %s / %s / %s |" % (
            s["label"], s["boards"], s["rows"], s["complete"], s["c2"], s["c3_of_complete"], s["n_complete"],
            s["vias_ok_of_complete"], s["wl_ok_of_complete"], n4(s["all4"]), s["m1_time"],
            " / ".join(str(s["failed"][k]) for k in NO_RESULT_KINDS),
            _f(s["wl_ratio_median"], 3), _f(s["wl_center_ratio_median"], 3), _f(s["time_median"], 1),
            _f(s["time_max"], 1), _f(s["time_total"], 0)))
    w("")
    # X5.1 / X5.d: a backstop row is a result, scored like any other row; the count, the ids and how many are inside
    # all four are printed
    bsr = [b for b in have if bs_stages(rows[b])]
    w("Backstop rows (JUDGE_MERGED X5.1: results, scored like any other row): %d (%s); inside all four: %s."
      % (len(bsr), ", ".join(bsr) or "none", n4(sum(1 for b in bsr if ev[b]["all4"]))))
    w("")
    # MERGED.md Q1 1.8: per board, how many DRC exclusions the one project-file function emptied (reported, never
    # judged); the column "excl" below
    excl = {b: exclusions_emptied(rows[b]) for b in have}
    w("DRC exclusions emptied (MERGED.md Q1 1.8; the length of the list in the board's own project file, reported, "
      "never judged): %s. The designer's DRC exclusions were removed from the project file for both boards. Every "
      "violation KiCad lists is counted on both, and the number removed is shown per board."
      % (", ".join("%s %s" % (b, excl[b]) for b in have if excl[b]) or "none on these boards"))
    w("")
    if n_all and not stale:
        w("M1 targets (ARCH 5.2): complete >= 90 %% (%d of %d: %s); zero excess DRC >= 97 %% (%d: %s); vias and WL "
          "<= human on >= 85 %% of complete (%d of %d: %s); all four >= 75 %% (%d: %s); <= 60 s per board (%d of %d)."
          % (S["complete"], n_all, "met" if S["complete"] >= 0.9 * n_all else "not met",
             S["c2"], "met" if S["c2"] >= 0.97 * n_all else "not met",
             S["c3_of_complete"], S["n_complete"],
             "met" if S["n_complete"] and S["c3_of_complete"] >= 0.85 * S["n_complete"] else "not met",
             S["all4"], "met" if S["all4"] >= 0.75 * n_all else "not met", S["m1_time"], n_all))
        w("")
    X = extras_summary(rows, have, ev)
    if X:
        w(X["line"])
        w("")
    w("| board | pads | conn | excl | open | excess DRC | vias / human | WL mm | human LL | ratio | ctr | time s | C1 | C2 | C3 | C5 | all4 | FR open | FR excess | FR vias | FR ratio | FR all4 |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for bid in ids:
        r = rows.get(bid)
        e = ev.get(bid)
        fr = fr_rows.get(bid)
        fe = fev.get(bid)
        pads = (r or {}).get("pads") or (fr or {}).get("pads")
        conn = (r or {}).get("connections") or (fr or {}).get("connections")
        hs_u = (r or {}).get("h_unconnected")
        if hs_u is None:
            hs_u = (human_stats(os.path.join(run_root, "boards", bid)) or {}).get("unconnected")
        if conn is not None and hs_u:
            conn = "%s (human open %s)" % (conn, hs_u)
        if e is None:
            cells = ["not run"] + [""] * 12
        elif e["failed"]:
            cells = [e["cause"], str(r.get("error", ""))[:40].replace("|", "/").replace("\n", " "), "", "", "", "", "",
                     _f(e["time_s"], 1), "-", "-", "-", "-", "-"]
        else:
            if e["excess"] is None:
                exs = "not checked"
            else:
                exs = "%d" % e["excess"]
                if e["excess"]:
                    exs += " (%s)" % ", ".join("%s %d" % (k, v) for k, v in sorted(e["excess_by_type"].items()))
            if e.get("c2_not_comparable"):
                exs += "; capped, not comparable: %s" % ", ".join(e["c2_not_comparable"])
            cells = [str(e["unconnected"]), exs, "%s / %s" % (r.get("vias"), e["vias_ref"]), _f(e["wl"], 1),
                     _f(e["wl_ref_ll"], 1), _f(e["wl_ratio"], 3), _f(e["wl_ratio_center"], 3), _f(e["time_s"], 1),
                     _yn(e["c1"]), _yn(e["c2"]), _yn(e["c3"]), _yn(e["c5"]), "**y**" if e["all4"] else "-"]
        if fe is None:
            fcells = ["", "", "", "", ""]
        elif fe["failed"]:
            fcells = [fe["cause"], "", "", "", "-"]
        else:
            fcells = [str(fe["unconnected"]), str(fe["excess"]), "%s / %s" % (fr.get("vias"), fe["vias_ref"]),
                      _f(fe["wl_ratio"], 3), "y" if fe["all4"] else "-"]
        ex_b = excl.get(bid) if e is not None else None
        w("| %s | %s | %s | %s | %s | %s |" % (short(bid), pads if pads is not None else "", conn if conn is not None else "",
                                             "" if ex_b is None else ex_b, " | ".join(cells), " | ".join(fcells)))
    table = "\n".join(L) + "\n"

    # census
    C = []
    c = C.append
    if banner:
        c(banner)
        c("")
    c("# %s: failure census" % title)
    c("")
    c("Each board that misses any of C1, C2, C3, C5 gets exactly one primary cause, the first of: crash, "
      "open nets, excess DRC (type with the largest excess), vias > human, WL > human (like-for-like), time.")
    c("")
    for label, E in (("ours", ev), ("Freerouting 2.5.0", fev)):
        causes = {}
        for bid in ids:
            e = E.get(bid)
            if e is None:
                continue
            if e["cause"]:
                causes.setdefault(e["cause"], []).append(bid)
        nfail = sum(len(v) for v in causes.values())
        c("## %s: %d failing of %d with a row" % (label, nfail, sum(1 for b in ids if b in E)))
        c("")
        c("| primary cause | boards | share of failing |")
        c("|---|---|---|")
        for k, v in sorted(causes.items(), key=lambda kv: -len(kv[1])):
            c("| %s | %d | %.0f %% |" % (k, len(v), 100.0 * len(v) / max(1, nfail)))
        c("")
        if label == "ours":
            for k, v in sorted(causes.items(), key=lambda kv: -len(kv[1])):
                c("### %s (%d)" % (k, len(v)))
                c("")
                for bid in v:
                    e = E[bid]
                    r = rows[bid]
                    det = []
                    if e["failed"]:
                        det.append(str(r.get("error", ""))[:120])
                    else:
                        det.append("open %s" % e["unconnected"])
                        if e["excess"]:
                            det.append("excess %s" % e["excess_by_type"])
                        det.append("vias %s/%s" % (r.get("vias"), e["vias_ref"]))
                        det.append("WL ratio %s" % _f(e["wl_ratio"], 3))
                        det.append("%s s" % _f(e["time_s"], 1))
                    fe = fev.get(bid)
                    if fe is not None:
                        det.append("FR: %s" % ("all four" if fe["all4"] else (fe["cause"] or "")))
                    c("- %s: %s" % (bid, "; ".join(det).replace("\n", " ")))
                c("")
    if X:
        c("## judge extras (strict C2, integrity)")
        c("")
        c(X["line"])
        c("")
        for bid in X["strict_fail"]:
            r = rows[bid]
            c("- strict C2 %s: %s; excess %s%s" % (r.get("c2_strict_verdict"), bid, r.get("excess_strict_by_type"),
                                                   "" if ev[bid]["all4"] else " (already failing: %s)" % ev[bid]["cause"]))
        for bid in X["integrity_bad"]:
            ig = rows[bid].get("integrity") or {}
            c("- integrity: %s: %s" % (bid, rows[bid].get("integrity_error") or json.dumps(
                {k: ig.get(k) for k in ("fp_changed", "pad_changed", "fps", "pads", "zones", "edge_items", "width_ok",
                                        "min_track_nm", "board_min_track_nm")})))
        c("")
    both = [b for b in ids if b in ev and b in fev]
    if both and not stale:   # X9.3: no all-four count in a set with a stale row
        c("## ours vs Freerouting on the same boards (%d)" % len(both))
        c("")
        c("| | FR all four | FR not |")
        c("|---|---|---|")
        a1 = sum(1 for b in both if ev[b]["all4"] and fev[b]["all4"])
        a2 = sum(1 for b in both if ev[b]["all4"] and not fev[b]["all4"])
        a3 = sum(1 for b in both if not ev[b]["all4"] and fev[b]["all4"])
        a4 = sum(1 for b in both if not ev[b]["all4"] and not fev[b]["all4"])
        c("| ours all four | %d | %d |" % (a1, a2))
        c("| ours not | %d | %d |" % (a3, a4))
        c("")
        lost = [b for b in both if fev[b]["all4"] and not ev[b]["all4"]]
        if lost:
            c("Boards Freerouting passes and we do not: " + ", ".join("%s (%s)" % (b, ev[b]["cause"]) for b in lost))
            c("")
    later = later_rows(os.path.join(run_root, "rows.jsonl"))
    if later:   # JM 5.3: listed, not read (the table above reads each id's first row)
        c("## later rows (not read: where an id has more than one row, the first is the row; JUDGE_MERGED 5.3)")
        c("")
        for bid in sorted(later):
            c("- %s: %d later row(s); kinds %s" % (bid, len(later[bid]), [r.get("kinds") for r in later[bid]]))
        c("")
    census = "\n".join(C) + "\n"
    for d in [run_root] + ([results] if results else []):
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "TABLE.md"), "w", encoding="utf-8") as f:
            f.write(table)
        with open(os.path.join(d, "CENSUS.md"), "w", encoding="utf-8") as f:
            f.write(census)
        if d != run_root:
            src = os.path.join(run_root, "rows.jsonl")
            if os.path.exists(src):
                with open(src, "rb") as fi, open(os.path.join(d, "rows.jsonl"), "wb") as fo:
                    fo.write(fi.read())
    print("tables: ours all4 %s / %d, complete %d; FR all4 %d" % (n4(S["all4"]), n_all, S["complete"], F["all4"]))
    return S, F


def exclusions_emptied(r):
    """MERGED.md Q1 1.8: the row's drc_exclusions_emptied (the sign-off's), else the length of the list in the board's
    own project file (harness\\kpro.py exclusions); None when neither is known."""
    if r.get("drc_exclusions_emptied") is not None:
        return r["drc_exclusions_emptied"]
    if not r.get("orig"):
        return None
    sys.path.insert(0, os.path.join(ROOT, "harness"))
    try:
        import kpro
        import plat
    except ImportError:
        return None
    return kpro.exclusions(os.path.splitext(plat.map_path(r["orig"]))[0] + ".kicad_pro")


# ----------------------------------------------------------------------------------------------
# judge-only rerun (no routing): the judge extras on a finished run's out.kicad_pcb files

def cmd_rejudge_one(a):
    rows, _ = load_rows(os.path.join(a.run_root, "rows.jsonl"))
    row = rows[a.id]
    wd = os.path.join(a.run_root, "boards", a.id)
    od = os.path.join(a.out, "boards", a.id)
    os.makedirs(od, exist_ok=True)
    if no_result(row) or not row.get("orig") or not os.path.exists(os.path.join(wd, "out.kicad_pcb")):
        res = {"judge_x_error": "no signed-off board (no judged result or no out.kicad_pcb)"}
    else:
        res = judge_extras(row, wd, outdir=os.path.join(od, "judge_x"), pcbr=a.pcbr, lock=True)
    if fab_floor_wanted(row, wd):  # criterion 2's width checks (MERGED.md 2.15 / P9), output under --out
        try:
            res.update(fab_floor(row, wd, outdir=os.path.join(od, "fab_floor"), lock=True))
        except Exception as e:  # noqa: BLE001
            res["fab_floor_error"] = repr(e)[:600]
    with open(os.path.join(od, "judge_x.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({"id": a.id, "c2_strict": res.get("c2_strict_verdict"), "integrity_ok": res.get("integrity_ok"),
                      "s": res.get("judge_x_s"), "error": res.get("judge_x_error") or res.get("c2_strict_error")
                      or res.get("integrity_error")}), flush=True)
    return 0


def cmd_rejudge(a):
    """Every row of <run_root>\\rows.jsonl (or --only): one `rejudge-one` process per board, --jobs at a time
    (POSIX: each job with its own KiCad lock and config dir, as box\\run_set.py's workers; Windows: the one
    KiCad lock). Writes <out>\\rows.jsonl (the run's rows + the new fields; h_wl_trim_mm dropped), TABLE.md,
    CENSUS.md and REJUDGE.json (counts). The run root itself is only read.
    KiCad config (JUDGE_MERGED 3.4): with --kcfg-template, every board is a job with its own fresh byte copy of the
    template and an empty cache (judge repo box\\kcfg.py job_env, the judge steps' copy; the listing hash checked against
    the template's), and <out>\\JOBS.jsonl records each job's copy and hash. Without it the live config is used, as
    before, and REJUDGE.json says the copy is not for a scored read-out."""
    import shutil
    import threading
    import plat
    rows, order = load_rows(os.path.join(a.run_root, "rows.jsonl"))
    ids = [b for b in order if not a.only or b in set(a.only.split(","))]
    os.makedirs(a.out, exist_ok=True)
    jobs = max(1, a.jobs)
    slots = list(range(jobs))
    lock = threading.Lock()
    sem = threading.Semaphore(jobs)
    src_cfg = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "kicad")
    kcfg = None
    if a.kcfg_template:
        sys.path.insert(0, os.path.join(ROOT, "box"))
        import kcfg
        tpl_hash = kcfg.listing(a.kcfg_template)["listing_sha256"]
    t0 = time.time()

    def run(bid):
        with sem:
            with lock:
                k = slots.pop()
            try:
                env = dict(os.environ)
                if not plat.IS_WIN:
                    env["PCBR_KICAD_LOCK"] = os.path.join(a.out, "locks", "j%d.lock" % k)
                if kcfg is not None:   # 3.4: a fresh copy per job, the hash checked; the ledger line per job
                    je = kcfg.job_env(os.path.join(a.out, "jobs", bid), a.kcfg_template, want=tpl_hash)
                    env.update(je["judge_env"])
                    with lock:
                        with open(os.path.join(a.out, "JOBS.jsonl"), "a", encoding="utf-8") as jf:
                            jf.write(json.dumps({"id": bid, "kcfg": {"judge": je["kcfg"]["judge"]},
                                                 "template": os.path.abspath(a.kcfg_template),
                                                 "template_listing_sha256": tpl_hash}) + "\n")
                elif not plat.IS_WIN:
                    kc = os.path.join(a.out, "kcfg", "j%d" % k)
                    env["XDG_CONFIG_HOME"], env["XDG_CACHE_HOME"] = os.path.join(kc, "config"), os.path.join(kc, "cache")
                    with lock:
                        os.makedirs(os.path.join(kc, "cache"), exist_ok=True)
                        if os.path.isdir(src_cfg) and not os.path.isdir(os.path.join(kc, "config", "kicad")):
                            shutil.copytree(src_cfg, os.path.join(kc, "config", "kicad"))
                od = os.path.join(a.out, "boards", bid)
                os.makedirs(od, exist_ok=True)
                cmd = [sys.executable, os.path.abspath(__file__), "rejudge-one", a.run_root, "--out", a.out, "--id", bid]
                if a.pcbr:
                    cmd += ["--pcbr", a.pcbr]
                with open(os.path.join(od, "rejudge.log"), "w", encoding="utf-8", errors="replace") as lf:
                    try:
                        p = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, timeout=a.timeout)
                        rc = p.returncode
                    except subprocess.TimeoutExpired:
                        rc = "timeout"
                print(json.dumps({"id": bid, "rc": rc}), flush=True)
            finally:
                with lock:
                    slots.append(k)

    ts = [threading.Thread(target=run, args=(b,)) for b in ids]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    with open(os.path.join(a.out, "rows.jsonl"), "w", encoding="utf-8") as f:
        for bid in order:
            if bid not in ids:
                continue
            r = dict(rows[bid])
            r.pop("h_wl_trim_mm", None)
            if "wl_ref_trim_mm" in r:
                r["c3_wl_ref_field"] = "wl_ref_trim_mm"
            x = read_json(os.path.join(a.out, "boards", bid, "judge_x.json"))
            r.update(x if x is not None else {"judge_x_error": "rejudge-one wrote no judge_x.json"})
            set_verdict_fields(r, evaluate_row(r, human=human_stats(os.path.join(a.run_root, "boards", bid)) or {}))
            f.write(json.dumps(r) + "\n")
            for hs in (os.path.join(judge_dir(os.path.join(a.run_root, "boards", bid)), "human_stats.json"),
                       os.path.join(a.run_root, "boards", bid, "human_stats.json")):
                if os.path.exists(hs):  # to the judge dir of --out, where human_stats() reads it
                    jd_out = judge_dir(os.path.join(a.out, "boards", bid))
                    os.makedirs(jd_out, exist_ok=True)
                    shutil.copyfile(hs, os.path.join(jd_out, "human_stats.json"))
                    break
    write_tables(a.out, a.boards, None, a.fr, None, a.title or (os.path.basename(os.path.normpath(a.run_root)) + " (rejudged)"))
    rows2, _ = load_rows(os.path.join(a.out, "rows.jsonl"))
    ev = {b: evaluate_row(rows2[b]) for b in rows2}
    X = extras_summary(rows2, list(rows2), ev) or {}
    X.update({"kcfg": ({"template": os.path.abspath(a.kcfg_template), "listing_sha256": tpl_hash, "jobs": "JOBS.jsonl"}
                       if kcfg is not None else "live config (not for a scored read-out, JUDGE_MERGED 3.4)")})
    X.update({"run_root": os.path.abspath(a.run_root), "boards": len(ids), "wall_s": round(time.time() - t0, 1),
              "t": time.strftime("%Y-%m-%dT%H:%M:%S"), "judge_x_errors": sorted(
                  b for b in rows2 if rows2[b].get("judge_x_error") or rows2[b].get("c2_strict_error")
                  or rows2[b].get("integrity_error"))})
    with open(os.path.join(a.out, "REJUDGE.json"), "w", encoding="utf-8") as f:
        json.dump(X, f, indent=1)
    print(X.get("line"))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="bench.py")
    sub = ap.add_subparsers(dest="mode")
    r = sub.add_parser("run")
    r.add_argument("boards")
    r.add_argument("run_root")
    r.add_argument("--layers", type=int, default=None)
    r.add_argument("--only", default=None)
    r.add_argument("--limit", type=int, default=None)
    r.add_argument("--redo", action="store_true")
    r.add_argument("--cmd", default=DEFAULT_CMD)
    r.add_argument("--threads", type=int, default=4)
    r.add_argument("--timeout", type=int, default=None,
                   help="per-board timeout, s (default pipeline.default_timeout: HT_TIMEOUT for a set with hard-tier "
                        "boards, else PW_TIMEOUT; JUDGE_MERGED X14.3)")
    r.add_argument("--fr", default=DEFAULT_FR)
    r.add_argument("--results", default=None)
    r.add_argument("--title", default=None)
    t = sub.add_parser("tables")
    t.add_argument("run_root")
    t.add_argument("--boards", default=None)
    t.add_argument("--layers", type=int, default=None)
    t.add_argument("--fr", default=DEFAULT_FR)
    t.add_argument("--results", default=None)
    t.add_argument("--title", default=None)
    j = sub.add_parser("rejudge")
    j.add_argument("run_root")
    j.add_argument("--out", required=True)
    j.add_argument("--only", default=None)
    j.add_argument("--jobs", type=int, default=1)
    j.add_argument("--pcbr", default=None)
    j.add_argument("--timeout", type=int, default=3600)
    j.add_argument("--kcfg-template", default=None, help="KiCad config template: a fresh copy per job (JUDGE_MERGED 3.4)")
    j.add_argument("--boards", default=None)
    j.add_argument("--fr", default=DEFAULT_FR)
    j.add_argument("--title", default=None)
    j1 = sub.add_parser("rejudge-one")
    j1.add_argument("run_root")
    j1.add_argument("--out", required=True)
    j1.add_argument("--id", required=True)
    j1.add_argument("--pcbr", default=None)
    a = ap.parse_args(argv[1:])
    if a.mode == "run":
        import kicad_step
        try:
            return cmd_run(a)
        except kicad_step.KicadRunStop as e:   # an environment refusal: the run stops, no row (KicadEnvRefused fixes)
            with open(os.path.join(a.run_root, "RUN_STOP.json"), "w", encoding="utf-8") as f:
                json.dump({"stop": dict(e.record(), t=round(time.time(), 3)), "rows_not_written": []}, f, indent=1)
            print(json.dumps({"run_stop": e.record()}), flush=True)
            return kicad_step.STOP_RC
    if a.mode == "rejudge":
        return cmd_rejudge(a)
    if a.mode == "rejudge-one":
        return cmd_rejudge_one(a)
    if a.mode == "tables":
        write_tables(a.run_root, a.boards, a.layers, a.fr, a.results, a.title)
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
