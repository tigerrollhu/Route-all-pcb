"""FX-VALID (JUDGE_MERGED 5.2): tools/valid.py against expected.json, which was written before the checker.

  venv python -B -I tools/fixtures/valid/run_fx.py [--work DIR]

Per case it builds one clean look in its own folder under --work (default: a new temp folder; nothing is deleted):
  pack/            a stub judge pack: PACKAGE.json and the files the read-out uses (5.4) and the F8 files (AUDIT_MERGED
                   M01, AM:182: router/py bench.py, signoff.py, ingest.py with LEAK_KEYS, kicad_step.py, pcbr_io.py and
                   router/rs/src/opt/trim.rs), router/py/bench.py with stale_rows (the logic of router bench.py 83cada5),
                   evaluate_row and human_stats
  JUDGE_PACKS.md   the register with the pack's line and the "Rejudged copies" table (M51, AM:704)
  plans/TABLE_PLAN.md  the table plan; set.json carries plan and plan_sha256
  runs/PLAN_RUNS.jsonl  the machine's plan register in run_set's form (M14, final JM 5.1; J's build log "Field names for
                   J2" 2 "As built", judge link 1 box/run_set.py plan_line): one start line per arm, each also in the
                   arm's own <set>/PLAN_RUNS.jsonl
  queue.json       3 boards b1, b2, b3
  pins/REF_PIN_P1.json  the pin's manifest (judged values per board)
  A/ B/            the off arm and the on arm, run_set's layout: set.json (with threads, workers, limits, timeouts,
                   from_stage, redo, memory caps and "pool": {ledger, workers, job_order}; M04, AM:224), CLOSED.json
                   (M02, AM:196), JENV.json (with kicad.cli_sha256; M15), rows.jsonl, box_done_R1.jsonl, box_meta.jsonl
                   (job_dir, kicad_cli {sha256, version}), boards/<id>/ copper (b2 kept a candidate in both arms:
                   kept.routes, kept_board.pcbr), RUNARGS.json (the run record, RUN_RECORDS rules 1-3; M15, M62) and
                   KEEP.json (the job's keep manifest; M36, AM:663)
  pool/LEDGER.jsonl  the one pool both arms ran in (t2r_pool's events; end events also carry root here), one worker,
                   a board's two jobs back to back, the first arm alternating by board
  RJ/              a rejudged copy of A that judged the kept copper: RUN.json (with started), JENV.json, runs.jsonl,
                   rows.jsonl, DONE.json
  gate.json        what the gate states
then changes one thing (CASES, and BUILD_OPTS for the cases whose change is a file never written) and runs
valid.main(["--gate", gate, "--json", out]). The verdict, the exact set of failing checks and the exit code must equal
expected.json. The read-out cases call valid.readout_check. Each audit case's name starts with its id, M number and
the AUDIT_MERGED line it rests on; the fields it reads that other builders write are listed in
D:\\fuether\\pcb-route\\design\\READOUT_BUILD_LOG.md ("assumed").
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

R40, J40 = "a" * 40, "b" * 40
TAG = "aaaaaaa-202611161500"
R40B, J40B, TAGB = "e" * 40, "1" * 40, "eeeeeee-202611161600"
R40L1, TAGL1 = "2" * 40, "2222222-202611151200"
PCBR = "c" * 64
TPL = "d" * 64
PY, PYSHA = "/usr/bin/python3", "f" * 64
KSHA, KVER = "9" * 64, "9.0.8"
PCBR_BIN = "/opt/pcbr/pcbr"
FAB_TYPES = ("fab_floor_width", "fab_floor_clearance", "impedance_neck", "pair_neck_mismatch")
IDS = ("b1", "b2", "b3")
VIAS = {"b1": 4, "b2": 3, "b3": 6}
REF = {"b1": {"vias_ref": 5, "wl_ref_mm": 120.0, "wl_ref_trim_mm": 110.0, "wl_ref_trim_src": "pcbr-opt-human",
              "ref_unconnected": 0, "ref_drc_by_type": {"error:clearance": 1}, "ref_drc_route_by_type": {"error:clearance": 0}},
       "b2": {"vias_ref": 4, "wl_ref_mm": 110.5, "wl_ref_trim_mm": 104.0, "wl_ref_trim_src": "pcbr-opt-human",
              "ref_unconnected": 0, "ref_drc_by_type": {}, "ref_drc_route_by_type": {}},
       "b3": {"vias_ref": 0, "wl_ref_mm": 0.0, "wl_ref_trim_mm": 0.0, "wl_ref_trim_src": "empty",
              "ref_unconnected": 2, "ref_drc_by_type": {}, "ref_drc_route_by_type": {}}}
# M53 (K, coordinator 12:5x): the pin's KiCad length of human_trim.routes, a judged value the row carries (bench.augment)
for _b, _v in (("b1", 110.0), ("b2", 104.0), ("b3", 0.0)):
    REF[_b]["wl_ref_trim_kicad_mm"] = _v
# M48: the checker's build of b2 when a case marks it "reference unstable" (only the trimmed length differs)
CHK_B2 = dict(REF["b2"], wl_ref_trim_mm=103.0)
# a board's two jobs on one worker back to back, the first arm alternating by board (M04, AM:224)
JOB_ORDER = [["A", "b1"], ["B", "b1"], ["B", "b2"], ["A", "b2"], ["A", "b3"], ["B", "b3"]]
# the gate's argument line after the board id and the paths are taken out (M15, AM:564, K_A.md:145)
GATE_ARGV = ["--id", "--threads", "4", "--pcbr"]
LEAK_STUB = '# stub ingest\nLEAK_KEYS = ("PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN", "PCBR_HREF_VIAS")\n'

BENCH_STUB = '''"""Stub bench for FX-VALID: stale_rows is router bench.py 83cada5's logic; evaluate_row returns booleans."""


def stale_rows(rows):
    out = {"before_v4": [], "before_v6": [], "before_v7": [], "pre_landing": [], "no_fab": []}
    for bid, r in rows.items():
        if r.get("crash") or ("error" in r and r.get("unconnected") is None):
            continue
        if r.get("fab_inputs") == "pre-landing":
            out["pre_landing"].append(bid)
        elif r.get("fab_floor_by_type") is not None:
            v = (r.get("fab_floor") or {}).get("fab_floor_version")
            if v is None or int(v) < 4:
                out["before_v4"].append(bid)
            elif int(v) < 6:
                out["before_v6"].append(bid)
            elif int(v) < 7:
                out["before_v7"].append(bid)
        elif not r.get("fab_floor_error"):
            out["no_fab"].append(bid)
    return out


def human_stats(wd):
    return None


def evaluate_row(r, hs_dir=None, fr=False, human=None):
    e = {"failed": bool(r.get("crash")) or ("error" in r and r.get("unconnected") is None)}
    ok = not e["failed"]
    e["c1"] = ok and r.get("unconnected") == 0
    e["c2"] = e["c3"] = e["c5"] = ok
    __C3__
    e["all4"] = bool(e["c1"] and e["c2"] and e["c3"] and e["c5"])
    return e
'''
# M48 (AM:691): an evaluate_row that reads both builds' trimmed length (C3 against the smaller), and one that reads
# only the first build's
C3_BOTH = ('t1 = r.get("wl_ref_trim_mm")\n'
           '    t2 = r.get("ref2_wl_ref_trim_mm", t1)\n'
           '    if ok and isinstance(t1, (int, float)) and isinstance(t2, (int, float)):\n'
           '        e["c3"] = r.get("wl_exact_mm", 0) <= min(t1, t2)')
C3_ONE = ('t1 = r.get("wl_ref_trim_mm")\n'
          '    if ok and isinstance(t1, (int, float)):\n'
          '        e["c3"] = r.get("wl_exact_mm", 0) <= t1')


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def wtext(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def wjson(p, obj):
    wtext(p, json.dumps(obj, indent=1) + "\n")


def rjson(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def wjsonl(p, recs):
    wtext(p, "".join(json.dumps(r) + "\n" for r in recs))


def rjsonl(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def pack_texts(c3_line="pass"):
    return {"router/py/bench.py": BENCH_STUB.replace("__C3__", c3_line),
            "router/py/signoff.py": "# stub signoff\n",
            "harness/evaluate.py": "# stub evaluate\nFAB_TYPES = %r\n" % (FAB_TYPES,),
            "tools/fab_floor.py": "# stub fab_floor\n",
            "tools/l0_table.py": "# stub l0_table\n",
            "router/py/ingest.py": LEAK_STUB,
            "router/py/kicad_step.py": "# stub kicad_step\n",
            "router/py/pcbr_io.py": "# stub pcbr_io\n",
            "router/rs/src/opt/trim.rs": "// stub opt trim\n",
            "router/py/pipeline.py": "# stub pipeline\n"}


def write_pack(w, c3_line="pass", name="pack", tag=TAG, commit=R40, judge=J40, texts=None):
    pk = os.path.join(w, name)
    t = pack_texts(c3_line)
    t.update(texts or {})
    for rel, s in t.items():
        wtext(os.path.join(pk, *rel.split("/")), s)
    files = {rel: sha(os.path.join(pk, *rel.split("/"))) for rel in sorted(t)}
    wjson(os.path.join(pk, "PACKAGE.json"), {"tag": tag, "commit": commit, "judge_git": judge, "judge_dirty_files": [],
                                             "judge_from": "git archive %s -- harness tools box" % judge,
                                             "judge_trees_equal_commit": True, "files": files})
    return pk


def pack_line(tag, router, judge, dirty="none"):
    return "| %s | %s | %s | %s | pack_commit.py | 7 | - / - | fixture |" % (tag, router, judge, dirty)


def packs_md(c, dirty="none"):
    out = ["# Judge packs (fixture)", "", "## Packs",
           "| tag | router commit | judge commit | dirty files | built by | fab_floor | judging-code commit (judge repo / router) | note |",
           "|---|---|---|---|---|---|---|---|", pack_line(TAG, R40, J40, dirty)]
    out += [pack_line(*p) for p in c["extra_packs"]]
    out += ["", "## Rejudged copies",
            "| rejudged copy | primary set | pack | pin | environment id | entered utc | validity |",
            "|---|---|---|---|---|---|---|"]
    out += ["| %s |" % " | ".join(x) for x in c["rj_reg"]]
    if c["f7"]:
        out += ["", "## F7 fixes", "| fix | from router commit | to router commit | files | both versions reported in |",
                "|---|---|---|---|---|"]
        out += ["| %s |" % " | ".join(x) for x in c["f7"]]
    return "\n".join(out) + "\n"


def write_packs_md(c, dirty="none"):
    wtext(c["packs_md"], packs_md(c, dirty))


def kstep(step="apply", where="S6", n=1):
    return {"step": step, "where": where, "ok": True, "failed_s": 0.0,
            "tries": [{"try": k + 1, "rc": 0, "timeout": False, "s": 1.0, "report": True, "cause": None} for k in range(n)]}


def bad_step(step, where, rcs, causes=None):
    causes = causes or ["exit"] * len(rcs)
    return {"step": step, "where": where, "ok": False, "failed_s": float(len(rcs)),
            "tries": [{"try": k + 1, "rc": rc, "timeout": False, "s": 1.0, "report": False, "cause": cz}
                      for k, (rc, cz) in enumerate(zip(rcs, causes))]}


def lock_path(w):
    return os.path.join(w, "pool", "locks", "w0.lock")


def job_dir(sd, bid):
    return os.path.join(sd, "kcfg", bid)


def a_row(arm, bid, sd):
    on = arm == "B"
    kept = bid == "b2"
    w = os.path.dirname(sd)
    bd = os.path.join(sd, "boards", bid)
    rp = os.path.join(bd, "kept.routes" if kept else "opt.routes")
    bp = os.path.join(bd, "kept_board.pcbr")
    if not (kept and os.path.exists(bp)):
        bp = os.path.join(bd, "board.pcbr")
    r = {"id": bid, "orig": "x/%s.kicad_pcb" % bid, "unconnected": 0, "vias": VIAS[bid], "wl_exact_mm": 100.1234 + VIAS[bid],
         "wl_mm": 100.1 + VIAS[bid], "time_s": 50.0, "t_det_s": 40.0,
         "drc_by_type": {}, "drc_route_by_type": {},
         "fab_floor": {"fab_floor_version": 7, "via_in_pad": vip_block()}, "fab_floor_by_type": {t: 0 for t in FAB_TYPES},
         "fab_inputs": "landing", "kicad_language": KLANG,
         "router_contract_checked": True, "router_contract_violations": 0,
         "kinds": [], "crash": False, "backstop": [], "kicad_steps": [kstep("apply"), kstep("drc")],
         "kicad_steps_bench": [kstep("fab_floor", "bench")],
         "code_git": R40, "code_tag": TAG, "judge_git": J40, "code_dirty": False, "judge_dirty": False,
         "pcbr_sha256": PCBR, "run_env": dict(SET_ENV[arm]),
         "run_env_pcbr": dict(ENV_PCBR[arm], PCBR_KICAD_LOCK=lock_path(w), PCBR_KICAD_JOBDIR=job_dir(sd, bid)),
         "human_ref": False, "ref_marks": [], "pin_confirm_seq": 0,   # bench.augment from the seal (M48, K 12:5x)
         "f": {"tau0": 0.1, "band2": on}, "kept_gen": "G_VIA" if kept else None, "kept_dir": "cand\\G_VIA" if kept else None,
         "signoff_routes_sha256": sha(rp), "signoff_board_pcbr_sha256": sha(bp)}
    r.update(REF[bid])
    return r


def no_result(r, error, kinds, **kw):
    """r turned into a row without a result (an error, timeout or KiCad-step failure row)."""
    for k in ("fab_floor", "fab_floor_by_type", "fab_inputs", "router_contract_checked", "signoff_routes_sha256",
              "signoff_board_pcbr_sha256"):
        r.pop(k, None)
    r.update(unconnected=None, vias=None, wl_exact_mm=None, wl_mm=None, time_s=None, t_det_s=None, error=error,
             kinds=kinds, router_contract_violations="not checked", kicad_steps_bench=[])
    r.update(kw)
    return r


ENV_PCBR = {"A": {"PCBR_SEED0": "1", "PCBR_F_TAU0": "0.10"},
            "B": {"PCBR_SEED0": "1", "PCBR_F_TAU0": "0.10", "PCBR_F_BAND2": "1"}}
SET_ENV = ENV_PCBR
SWITCH = {"A": {"f.band2": False, "f.tau0": 0.1}, "B": {"f.band2": True, "f.tau0": 0.1}}


ENV_PREFIX = ["env", "OMP_NUM_THREADS=1", "OPENBLAS_NUM_THREADS=1"]   # posix: argv starts with `env K=V ...`
SCRIPT_SHA = "5" * 64


def runargs(w, arm, bid, sd, pk, eid=None):
    """The job's run record in J's form (coordinator 22:55; judge 6d20f9c / a7d854a, router b715993 / f689566): run_set
    writes boards/<id>/RUNARGS.json {argv as started (on posix led by `env K=V ...`), cmd, cwd, launcher, env_prefix,
    exe_index, exe / script / pcbr {path, sha256}, env (RR rule 3 prefixes), id, slot, timeout_s, job_dir, kcfg,
    environment_id}."""
    script = os.path.join(pk, "router", "py", "pipeline.py")
    core = [PY, script, "x/%s.kicad_pcb" % bid, os.path.join(sd, "boards", bid), "--id", bid, "--threads", "4",
            "--pcbr", PCBR_BIN]
    argv = ENV_PREFIX + core
    m = meta(sd, bid, eid)
    return {"argv": argv, "cmd": " ".join(argv), "cwd": sd, "launcher": "env", "env_prefix": list(ENV_PREFIX),
            "exe_index": len(ENV_PREFIX), "exe": {"path": PY, "sha256": PYSHA}, "script": {"path": script, "sha256": SCRIPT_SHA},
            "pcbr": {"path": PCBR_BIN, "sha256": PCBR},
            "env": dict(ENV_PCBR[arm], PCBR_KICAD_LOCK=lock_path(w), PCBR_KICAD_JOBDIR=job_dir(sd, bid), PCBR_DATA="/data",
                        OMP_NUM_THREADS="1", PATH="/usr/bin:/bin"),
            "id": bid, "slot": 0, "timeout_s": 900, "job_dir": m["job_dir"],
            "kcfg": {k: {"path": v["path"], "listing_sha256": v["listing_sha256"]} for k, v in m["kcfg"].items()},
            "environment_id": eid,
            # M05 (L, RUN_RECORDS rule 6 line 4): the mark at run time; the samples are in the arm's FOREIGN.log
            "foreign_load": False, "foreign": dict(FOREIGN_BLOCK)}


# M05 (L; final RUN_RECORDS rule 6 lines 2-4; judge l1 box/run_set.py): each job's pre-start sample (quiet) in the arm's
# FOREIGN.log; the look's jobs are 60 s long (write_pool), shorter than one monitor period, so no in-job sample
FOREIGN_PRE_T = "2026-11-16T11:59:00Z"
FOREIGN_BLOCK = {"log": "FOREIGN.log", "every_s": 60.0, "window_s": 5.0, "pre": {"t": FOREIGN_PRE_T, "ok": True},
                 "samples": 0, "broken": 0}


def fline(bid, phase, t, ok=True, run_id="R1"):
    return {"t": t, "window_s": 5.0, "platform": "posix", "ok": ok, "broken": [] if ok else ["sum"],
            "foreign_sum": 0.2 if ok else 2.4, "max_single": 0.1, "system_cores": None, "load1": 0.3, "own": 3,
            "top": [], "phase": phase, "id": bid, "slot": 0, "run_id": run_id}


def rj_runargs(rj, a_dir, pk, bid, eid, gen=None):
    """A rejudged copy's run record (coordinator 22:55): rejudge_l0's at <out>/logs/<id>.RUNARGS.json, rejudge_cand's
    at <out>/logs/<id>_<gen>.RUNARGS.json (gen in RUN.json "picks"); each carries id (cand also gen)."""
    script = os.path.join(pk, "box", "rejudge_cand.py" if gen else "rejudge_l0.py")
    argv = ENV_PREFIX + [PY, script, "--set", a_dir, "--id", bid] + (["--gen", gen] if gen else [])
    r = {"argv": argv, "cmd": " ".join(argv), "cwd": rj, "launcher": "env", "env_prefix": list(ENV_PREFIX),
         "exe_index": len(ENV_PREFIX), "exe": {"path": PY, "sha256": PYSHA}, "script": {"path": script, "sha256": SCRIPT_SHA},
         "env": {"PCBR_DATA": "/data", "PCBR_KICAD_JOBDIR": job_dir(rj, bid), "OMP_NUM_THREADS": "1", "PATH": "/usr/bin:/bin"},
         "id": bid, "job_dir": job_dir(rj, bid), "environment_id": eid}
    if gen:
        r["gen"] = gen
    return r


def rj_runargs_path(rj, bid, gen=None):
    return os.path.join(rj, "logs", "%s_%s.RUNARGS.json" % (bid, gen) if gen else "%s.RUNARGS.json" % bid)


def kept_names(bd, bid):
    if bid == "b2":
        return ["kept.routes", "kept_board.pcbr" if os.path.exists(os.path.join(bd, "kept_board.pcbr")) else "board.pcbr"]
    return ["opt.routes", "board.pcbr"]


def keep_entry(sd, bd, n):
    """One kept file: its blob in the set's content store <set>/store/<sha256> (one copy per sha256)."""
    p = os.path.join(bd, n)
    h = sha(p)
    blob = os.path.join(sd, "store", h)
    if not os.path.exists(blob):
        os.makedirs(os.path.dirname(blob), exist_ok=True)
        with open(p, "rb") as f, open(blob, "wb") as g:
            g.write(f.read())
    return {"path": n, "sha256": h, "size": os.path.getsize(p)}


def write_keep(sd, bid, names=None):
    """The job's keep manifest (M36, AM:663, K_B.md:304; form confirmed by J 18:37: boards/<id>/KEEP.json
    {"job", "files": [{path, sha256, size}]}, blobs in <set>/store/<sha256>): KiCad report, project copy, the routes and
    board the sign-off read, pipeline.json, the log and the run record."""
    bd = os.path.join(sd, "boards", bid)
    if names is None:
        names = ["drc.json", "bare.kicad_pro"] + kept_names(bd, bid) + ["pipeline.json", "pipeline.log"]
    if os.path.exists(os.path.join(bd, "RUNARGS.json")) and "RUNARGS.json" not in names:
        names = names + ["RUNARGS.json"]
    wjson(os.path.join(bd, "KEEP.json"), {"job": bid, "files": [keep_entry(sd, bd, n) for n in names]})


def refresh_keep(sd, bid):
    p = os.path.join(sd, "boards", bid, "KEEP.json")
    if not os.path.exists(p):
        return
    k = rjson(p)
    bd = os.path.join(sd, "boards", bid)
    k["files"] = [keep_entry(sd, bd, e["path"]) for e in k["files"]]
    wjson(p, k)


# M44 (AM:288; PIN_SCHEMA_AUDIT.md 3.1): the pin's via-in-pad declaration per board, and the block of the router report
# that fab_floor read, on the row (assumed place: row fab_floor.via_in_pad {fp_field, board_setup, switch,
# labelled_packages})
VIP_DECL = {"fp_field": ["U1"], "board_setup": {"filling": False, "capping": False, "filled_capped": False},
            "fab_bga_regions": ["U1", "U2"]}


def vip_block(switch=None):
    return {"fp_field": list(VIP_DECL["fp_field"]), "board_setup": dict(VIP_DECL["board_setup"]), "switch": switch,
            "labelled_packages": ["U1"]}


KLANG = "en"   # the pinned template's language (PIN_SCHEMA_AUDIT.md 7a built.kicad_language; RULES_GAPS 18:18, 18:23)
TRIM_NM = 103123400   # the A3 trim fixture's STAT wl_nm (director 18:36, F8): one copper, human mode and our mode


# A3's trim fixture copper as the pin tool pins it (pin1 8058acf, pins/pin_tool.py PREFLIGHT_TRIM_SHA256; J3's build log
# line 17; coordinator 02:4x): {file: sha256} as preflight_trim records it (run.fixture)
PIN_FIX = {"board.pcbr": "014903e4cf50fc6797471f08f18beda4c002853a3f6673544f6145c4abf8057f",
           "detail.routes": "13f9d7c590c8902e4781d8a8d0d4546433cd8daf3c67ebf0278a6116cdb63f62"}


def trim_pre(human=TRIM_NM, ours=TRIM_NM, mode="human", changes=2, pcbr=PCBR, fixture=PIN_FIX, v7_fixture=PIN_FIX):
    """The A3 trim fixture's record as J3's PIN_SCHEMA_AUDIT.md 7 gives it (coordinator 01:15): a confirmation entry's
    preflight.trim {ok, packs {pack|v7: {human, ours: STAT dicts, error, pcbr_sha256, fixture}}, wl_nm {pack|v7:
    [human, ours]}, trim_changes {pack|v7: n}, problems, pcbr_sha256, fixture}. The pin tool writes no
    <set>/TRIM_FIXTURE.json.
    - pcbr_sha256: R2-19 (b) (coordinator 01:5x), named by J3 (coordinator 02:4x). The top-level one is this arm's run
      (packs.pack's); packs.v7's is the v7 pack's. pcbr None: the field is absent.
    - fixture: {board.pcbr, detail.routes: sha256}, the copper each run used (pin_tool preflight_trim; coordinator
      02:4x). The top-level one is this arm's run; packs.pack.fixture is the same; packs.v7.fixture is v7_fixture.
      None: the field is absent."""
    def stats(m, wl, tc):
        return {"mode": m, "trim_changes": tc, "wl_nm": wl, "wl_center_nm": wl}

    def fx(f):
        return {} if f is None else {"fixture": dict(f)}
    return dict({"pcbr_sha256": pcbr} if pcbr is not None else {}, **fx(fixture), **{"ok": human == ours and mode == "human" and changes >= 1,
            "packs": {"pack": dict({"human": stats(mode, human, changes), "ours": dict(stats("ours", ours, 0), log0="pull=0c"),
                                    "error": None, "pcbr_sha256": pcbr}, **fx(fixture)),
                      "v7": dict({"human": stats("human", TRIM_NM, 2), "ours": dict(stats("ours", TRIM_NM, 0), log0="pull=0c"),
                                  "error": None, "pcbr_sha256": "7" * 64}, **fx(v7_fixture))},
            "wl_nm": {"pack": [human, ours], "v7": [TRIM_NM, TRIM_NM]}, "trim_changes": {"pack": changes, "v7": 2},
            "problems": []})


def preflight(trim):
    return {"a3": {"ok": True, "names": [], "differ": []}, "trim": trim, "fixtures": {}, "problems": [],
            "ok": bool(trim) and trim.get("ok", False)}


def finish(c, opts=None):
    """After the case's change, unless the case wrote its own register or opts has "no_register": the confirmation
    register REF_PIN_P1.confirm.json with one confirmed entry for set "q" per pack the arms and the rejudged copy ran
    (PIN_SCHEMA_AUDIT.md 4), each with its A3 pre-flight (c["trim"][pack dir]: a preflight.trim dict, None for none;
    default trim_pre()), and every row of A, B and RJ records the register's last seq (pin_confirm_seq)."""
    reg = os.path.join(c["w"], "pins", "REF_PIN_P1.confirm.json")
    if (opts or {}).get("no_register") or os.path.exists(reg):
        return
    packs = []
    for s in ("A", "B"):
        d = rjson(os.path.join(c[s], "set.json"))["code"]
        if d not in packs:
            packs.append(d)
    d = rjson(os.path.join(c["RJ"], "RUN.json"))["code"]
    if d not in packs:
        packs.append(d)
    ents, conf = [], []
    for k, d in enumerate(packs):
        pkg = rjson(os.path.join(d, "PACKAGE.json"))
        psha = sha(os.path.join(d, "PACKAGE.json"))
        tr = c["trim"].get(d, trim_pre()) if "trim" in c else trim_pre()
        ents.append({"seq": k + 1, "prev_sha256": None if k == 0 else "%064x" % k, "set": "q",
                     "pack": {"tag": pkg.get("tag"), "package_sha256": psha, "commit": pkg.get("commit"),
                              "judge_git": pkg.get("judge_git"), "dir": d},
                     "result": "confirmed", "preflight": preflight(tr), "boards": {}, "differs": {}})
        conf.append({"set": "q", "package_sha256": psha, "tag": pkg.get("tag"), "seq": k + 1})
    wjson(reg, {"format": 1, "pin_id": "P1", "manifest": c["manifest"], "manifest_sha256": sha(c["manifest"]),
                "entries": ents, "boards": {}, "confirmed": conf})
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), setk(pin_confirm_seq=len(ents)))


def write_pool(c, order=None, slot_of=None, end_root=True, errors=None, no_end=(), skip=()):
    """The pool ledger (t2r_pool's events: start with root, end with rc / recorded / error)."""
    ev, t = [], 0
    for arm, bid in (order or JOB_ORDER):
        if (arm, bid) in skip or bid in c["pin_dropped"]:
            continue
        slot = (slot_of or {}).get((arm, bid), 0)
        t += 1
        ev.append({"event": "start", "q": "q", "arm": arm, "id": bid, "attempt": 0, "slot": slot, "root": c[arm],
                   "t": "2026-11-16T12:%02d:00Z" % t})
        if (arm, bid) in no_end:
            continue
        t += 1
        e = {"event": "end", "q": "q", "arm": arm, "id": bid, "attempt": 0, "slot": slot, "rc": 0, "recorded": True,
             "error": (errors or {}).get((arm, bid)), "t": "2026-11-16T12:%02d:00Z" % t}
        if end_root:
            e["root"] = c[arm]
        ev.append(e)
    wjsonl(c["pool"], ev)


HELD_STATUS = "held for the director (RULES_GAPS 11-16 22:53): in no table until the director rules"


def held_board(boards, header, held):
    """Boards §5.4 stopped (PIN_SCHEMA_AUDIT.md 3.3, 3.5; pin_tool.header): mark "own project check failed", `held`, no
    drop; in the header only held_for_director and own_project_stopped (not in boards, dropped or n)."""
    for i in held:
        boards[i].update(judged=None, marks=["own project check failed"], drop=None,
                         held={"kind": "own project", "jobs": 1, "status": HELD_STATUS, "reason": "condition 2"})
    nb = 3 - len(held)
    nd = len(header.get("dropped") or [])
    header.update(boards=nb, held_for_director=list(held), n=nb - nd, dropped_count=nd, drop_cap=max(2, (nb - nd) // 50),
                  own_project_stopped={i: {"status": HELD_STATUS, "stop": None, "failures": [
                      {"condition": "2", "leaves": [["GND", "clearance_nm", 200000, 150000]],
                       "net_classes": {"GND": {"alone": "Default", "beside": "Power"}}}]} for i in held})


def c_held_has_row(c):
    edit_manifest(c, lambda man: held_board(man["boards"], man["header"], ["b3"]))


def build(w, opts=None):
    """The clean look under w; -> ctx (paths). opts: {"open": [arms without CLOSED.json], "no_runargs": [[arm, id]],
    "no_keep": [[arm, id]], "no_kept_board": [arms], "pin_dropped": [ids], "pin_held": [ids]}."""
    opts = opts or {}
    dropped = list(opts.get("pin_dropped", ()))
    # RULES_GAPS 11-16 22:53 (PIN_SCHEMA_AUDIT.md 3.5): a board held for the director has no row and no job either
    held = list(opts.get("pin_held", ()))
    ids = [i for i in IDS if i not in dropped and i not in held]
    pk = write_pack(w)
    q = os.path.join(w, "queue.json")
    wjson(q, [{"id": i, "pcb": "x/%s.kicad_pcb" % i, "layers": 2} for i in IDS])
    ids_sha = hashlib.sha256(("\n".join(IDS) + "\n").encode("utf-8")).hexdigest()
    man = os.path.join(w, "pins", "REF_PIN_P1.json")
    boards = {i: {"set": "q", "judged": REF[i], "marks": [], "report_blocks": {"via_in_pad_decl": dict(VIP_DECL)}}
              for i in IDS}
    header = {"boards": 3, "unstable": 0, "unstable_ids": [], "dropped": [], "no_like_for_like_length": []}
    if dropped:
        # M46 (AM:313-314, U item 8; J3's PIN_SCHEMA_AUDIT.md 2.1 / 3.3): a board dropped in the pin job
        for i in dropped:
            boards[i].update(judged=None, marks=["tool failure"],
                             drop={"reason": "tool failure: a KiCad step failed on all 3 attempts in each of 3 jobs (last: drc)", "jobs": 3})
        header.update(dropped=dropped, dropped_count=len(dropped), n=3 - len(dropped), drop_cap=max(2, (3 - len(dropped)) // 50),
                      drops={i: boards[i]["drop"]["reason"] for i in dropped})
    if held:
        held_board(boards, header, held)
    wjson(man, {"pin_id": "P1", "format": 2, "set": "q", "built": {"kicad_language": KLANG}, "header": header,
                "boards": boards})
    msha = sha(man)
    jenv = {"kicad": {"cli_version": KVER, "cli_sha256": KSHA}, "platform": "fixture", "language": {"LANG": "C.UTF-8"},
            "kicad_config_template": {"path": "/tpl/config", "listing_sha256": TPL}}
    plan = os.path.join(w, "plans", "TABLE_PLAN.md")
    wtext(plan, "# table plan (fixture)\nboards: q (3); pack %s; pin P1; one run.\n" % TAG)
    ctx = {"w": w, "pack": pk, "queue": q, "manifest": man, "pool": os.path.join(w, "pool", "LEDGER.jsonl"),
           "packs_md": os.path.join(w, "JUDGE_PACKS.md"), "plan_runs": os.path.join(w, "runs", "PLAN_RUNS.jsonl"),
           "plan": plan, "ids_sha": ids_sha,
           "extra_packs": [], "f7": [], "rj_reg": [], "pin_dropped": dropped + held, "trim": {}}
    order = [x for x in JOB_ORDER if x[1] not in dropped and x[1] not in held]
    eid = None
    for arm in ("A", "B"):
        sd = os.path.join(w, arm)
        ctx[arm] = sd
        wjson(os.path.join(sd, "JENV.json"), jenv)
        eid = sha(os.path.join(sd, "JENV.json"))
        for i in ids:
            bd = os.path.join(sd, "boards", i)
            wtext(os.path.join(bd, "opt.routes"), "routes base %s\n" % i)
            wtext(os.path.join(bd, "board.pcbr"), "board %s\n" % i)
            if i == "b2":
                wtext(os.path.join(bd, "kept.routes"), "routes kept %s\n" % i)
                if arm not in opts.get("no_kept_board", ()):
                    wtext(os.path.join(bd, "kept_board.pcbr"), "board kept %s\n" % i)
            wjson(os.path.join(bd, "pipeline.json"), {"id": i, "stages": ["S0", "S6"]})
            wjson(os.path.join(bd, "drc.json"), {"violations": []})
            wtext(os.path.join(bd, "bare.kicad_pro"), "{}\n")
            wtext(os.path.join(bd, "pipeline.log"), "log %s %s\n" % (arm, i))
        wjson(os.path.join(sd, "set.json"), {
            "queue": q, "queue_sha256": sha(q), "layers": None, "only": None, "only_file": None, "limit": None,
            "code": pk, "commit": R40, "tag": TAG, "env": dict(SET_ENV[arm]), "env_pcbr": dict(ENV_PCBR[arm]),
            "pcbr_sha256": PCBR, "run_id": RUN_IDS[arm], "environment_id": eid, "pin": {"id": "P1", "manifest_sha256": msha},
            "run_roots": roots_of(os.path.join(w, "A"), os.path.join(w, "B")),
            "timeout": 900, "timeout_hard": 3600, "threads": 4, "workers": 1, "limits": None, "from_stage": None,
            "redo": False, "mem_hard_gb": 6, "mem_pw_gb": 2, "mem_frac": 0.85, "mem_action": "kill",
            "host": "fx-box", "cpus": 8, "plan": plan, "plan_sha256": sha(plan),
            "pool": {"ledger": ctx["pool"], "workers": 1, "job_order": order}})
        if arm not in opts.get("open", ()):
            wjson(os.path.join(sd, "CLOSED.json"), {"closes": [{"t": "2026-11-16T12:59:00Z", "written": []}]})
        wjsonl(os.path.join(sd, "rows.jsonl"), [a_row(arm, i, sd) for i in ids])
        wjsonl(os.path.join(sd, "box_done_R1.jsonl"), [{"id": i, "t": "2026-11-16T12:00:00Z", "error": None,
                                                         "mem_killed": False, "timed_out": False} for i in ids])
        wjsonl(os.path.join(sd, "box_meta.jsonl"), [meta(sd, i, eid) for i in ids])
        wjsonl(os.path.join(sd, "FOREIGN.log"), [fline(i, "pre", FOREIGN_PRE_T, run_id=RUN_IDS[arm]) for i in ids])
        for i in ids:
            if [arm, i] not in opts.get("no_runargs", ()):
                wjson(os.path.join(sd, "boards", i, "RUNARGS.json"), runargs(w, arm, i, sd, pk, eid))
            if [arm, i] not in opts.get("no_keep", ()):
                write_keep(sd, i)
    write_pool(ctx)
    rj = os.path.join(w, "RJ")
    ctx["RJ"] = rj
    wjson(os.path.join(rj, "JENV.json"), jenv)
    wjson(os.path.join(rj, "RUN.json"), {"set": ctx["A"], "code": pk, "environment_id": eid, "started": "2026-11-16T12:40:00Z",
                                         "pin": {"id": "P1", "manifest_sha256": msha}})
    wjsonl(os.path.join(rj, "runs.jsonl"), [dict(meta(rj, i, eid), rc=0) for i in ids])
    rows = []
    for i in ids:
        r = a_row("A", i, ctx["A"])
        r["rejudge"] = {"set": ctx["A"], "code": pk, "copper": "kept.routes" if i == "b2" else "opt.routes",
                        "board": "kept_board.pcbr" if i == "b2" else "board.pcbr"}
        rows.append(r)
    wjsonl(os.path.join(rj, "rows.jsonl"), rows)
    wjson(os.path.join(rj, "DONE.json"), {"t": "2026-11-16T13:00:00Z", "boards": len(ids)})
    # the rejudged copy's jobs: run record and keep manifest too (coordinator 18:35 item 4; M51 does not exempt them)
    for i in ids:
        bd = os.path.join(rj, "boards", i)
        wjson(os.path.join(bd, "drc.json"), {"violations": []})
        wtext(os.path.join(bd, "rejudge.log"), "rejudge %s\n" % i)
        if ["RJ", i] not in opts.get("no_runargs", ()):
            wjson(rj_runargs_path(rj, i), rj_runargs(rj, ctx["A"], pk, i, eid))
        if ["RJ", i] not in opts.get("no_keep", ()):
            write_keep(rj, i, ["drc.json", "rejudge.log"])
    ctx["eid"] = eid
    ctx["rj_reg"] = [[rj, ctx["A"], TAG, "P1", eid, "2026-11-16T12:30:00Z", "-"]]
    write_packs_md(ctx)
    # M14 (final JM 5.1): run_set's plan register as built (J's build log, "Field names for J2" 2, As built; judge link 1
    # box/run_set.py plan_line / plan_write): each start appends its line to the machine's <data root>/runs/PLAN_RUNS.jsonl
    # and to <set root>/PLAN_RUNS.jsonl; the two arms are two starts (two lines, one per root) of one run (01:27, R2-15:
    # A's start is the run's first, run_roots both dirs; B's joins it, arm_of naming A's start, plan_run A's run_id)
    ctx["q"] = q
    lines = run_lines(ctx, [("A", ctx["A"]), ("B", ctx["B"])], RUN_IDS, "2026-11-16T11:00:0")
    wjsonl(ctx["plan_runs"], lines)
    for arm, ln in zip(("A", "B"), lines):
        wjsonl(os.path.join(ctx[arm], "PLAN_RUNS.jsonl"), [ln])
    gate = {"gate": "FX-VALID", "judge_packs": ctx["packs_md"], "frozen_v2": True,
            "fab_floor_version": 7, "environment_id": eid,
            "pin": {"id": "P1", "manifest": man, "manifest_sha256": msha}, "readout_code": pk, "judge_extras": False,
            "caps": {"t_det_s": 600}, "timeout": 900, "argv": GATE_ARGV, "exe_sha256": PYSHA,
            "idea_looks": [], "plan_runs": ctx["plan_runs"], "plan": plan,
            "sets": {arm: {"dir": ctx[arm], "pack": TAG, "queue_sha256": sha(q), "ids_sha256": ids_sha,
                           "env_pcbr": dict(ENV_PCBR[arm]), "set_env": dict(SET_ENV[arm]), "switch": dict(SWITCH[arm])}
                     for arm in ("A", "B")},
            "comparisons": [{"arms": ["A", "B"], "drops": []}],
            "rejudged": [{"dir": rj, "primary": "A", "pack": TAG, "fab_floor_version": 7}]}
    ctx["gate"] = os.path.join(w, "gate.json")
    wjson(ctx["gate"], gate)
    return ctx


def meta(sd, i, eid):
    kc = job_dir(sd, i)
    # each config copy's record carries its language (J via coordinator 22:25: key "kicad_language"; null off the PC)
    return {"id": i, "slot": 0, "environment_id": eid, "job_dir": kc,
            "kcfg": {"board": {"path": os.path.join(kc, "board", "config"), "listing_sha256": TPL, "kicad_language": KLANG},
                     "judge": {"path": os.path.join(kc, "judge", "config"), "listing_sha256": TPL, "kicad_language": KLANG}},
            "kicad_cli": {"sha256": KSHA, "version": KVER},
            "pin_check": {"ok": True, "files": 6}}


# ---- one change per case

def edit_jsonl(p, fn):
    recs = rjsonl(p)
    out = []
    for r in recs:
        r2 = fn(r)
        if r2 is not None:
            out.append(r2)
    wjsonl(p, out)


def edit_json(p, fn):
    obj = rjson(p)
    fn(obj)
    wjson(p, obj)


def on_id(bid, fn):
    def g(r):
        if r.get("id") != bid:
            return r
        return fn(r)
    return g


def drop_id(bid):
    return lambda r: None if r.get("id") == bid else r


def setk(**kv):
    def g(r):
        r.update(kv)
        return r
    return g


def edit_runargs(c, arm, bid, fn):
    p = os.path.join(c[arm], "boards", bid, "RUNARGS.json")
    edit_json(p, fn)
    refresh_keep(c[arm], bid)


def edit_manifest(c, fn):
    edit_json(c["manifest"], fn)
    h = sha(c["manifest"])
    edit_json(c["gate"], lambda g: g["pin"].update(manifest_sha256=h))
    for p in (os.path.join(c["A"], "set.json"), os.path.join(c["B"], "set.json"), os.path.join(c["RJ"], "RUN.json")):
        edit_json(p, lambda s: s["pin"].update(manifest_sha256=h))


def noop(c):
    return None


def c_kind7(c):
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b3", lambda r: {
        "id": "b3", "kinds": ["missing board"], "error": "missing board (close step): the run's ledger never finished it",
        "crash": False, "kicad_steps": [], "kicad_steps_bench": []}))
    edit_jsonl(os.path.join(c["B"], "box_done_R1.jsonl"), drop_id("b3"))
    edit_jsonl(os.path.join(c["B"], "box_meta.jsonl"), drop_id("b3"))
    write_pool(c, no_end=[("B", "b3")])   # the pool started the job and never finished it


def c_kind6(c):
    def f(r):
        r.pop("fab_floor", None)
        r.pop("fab_floor_by_type", None)
        r["kinds"] = ["missing measure"]
        return r
    for s in ("A", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), on_id("b3", f))


def c_ids_sha(c):
    edit_json(c["gate"], lambda g: g["sets"]["A"].update(ids_sha256="0" * 64))


def c_no_row(c):
    for p in ("rows.jsonl", "box_done_R1.jsonl", "box_meta.jsonl"):
        edit_jsonl(os.path.join(c["A"], p), drop_id("b3"))
    for p in ("rows.jsonl", "runs.jsonl"):
        edit_jsonl(os.path.join(c["RJ"], p), drop_id("b3"))
    edit_json(c["gate"], lambda g: g["comparisons"][0].update(drops=["b3"]))


def c_no_ledger(c):
    edit_jsonl(os.path.join(c["A"], "box_done_R1.jsonl"), drop_id("b1"))


def c_queues(c):
    qb = os.path.join(c["w"], "queueB.json")
    wtext(qb, json.dumps([{"id": i, "pcb": "x/%s.kicad_pcb" % i, "layers": 2} for i in IDS]) + "\n")
    edit_json(os.path.join(c["B"], "set.json"), lambda s: s.update(queue=qb, queue_sha256=sha(qb)))
    edit_json(c["gate"], lambda g: g["sets"]["B"].update(queue_sha256=sha(qb)))


def c_packs_dirty(c):
    write_packs_md(c, dirty="tools/x.py")


def c_code_dirty(c):
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b1", setk(code_dirty=True)))


def c_readout_file(c):
    with open(os.path.join(c["pack"], "tools", "l0_table.py"), "a", encoding="utf-8", newline="\n") as f:
        f.write("# changed after packing\n")


def c_kcfg(c):
    def f(m):
        m["kcfg"]["board"]["listing_sha256"] = "e" * 64
        return m
    edit_jsonl(os.path.join(c["A"], "box_meta.jsonl"), on_id("b2", f))


def c_vias_ref(c):
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b1", setk(vias_ref=6)))


def c_pin_check(c):
    edit_jsonl(os.path.join(c["A"], "box_meta.jsonl"), on_id("b1", setk(
        pin_check={"ok": False, "problem": "sha256 of human.routes differs from the manifest"})))


def c_env_pcbr(c):
    edit_json(os.path.join(c["B"], "set.json"), lambda s: s["env_pcbr"].update(PCBR_X="1"))


def c_switch(c):
    def f(r):
        r["f"]["band2"] = True
        return r
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b1", f))


def c_copper(c):
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b1", setk(
        signoff_routes_sha256=hashlib.sha256(b"other routes").hexdigest())))


def c_rejudge_base(c):
    bd = os.path.join(c["A"], "boards", "b2")

    def f(r):
        r["rejudge"].update(copper="opt.routes", board="board.pcbr")
        r["signoff_routes_sha256"] = sha(os.path.join(bd, "opt.routes"))
        r["signoff_board_pcbr_sha256"] = sha(os.path.join(bd, "board.pcbr"))
        r["vias"] = 7
        return r
    edit_jsonl(os.path.join(c["RJ"], "rows.jsonl"), on_id("b2", f))


def c_split(c):
    def f(r):
        r.pop("drc_route_by_type")
        return r
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", f))


def c_fab_error(c):
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b2", setk(fab_floor_error="RuntimeError('x')")))


def fab_fail(r, outer_76=False):
    """bench.augment's form of a fab_floor that failed after its last attempt (crash retry patch 03, fixed patch 01):
    fail_bench and the failed step records in kicad_steps_bench, fab_floor_error, no fab output, router contract
    "not checked"."""
    recs = [bad_step("fab_drc", "bench", [1, 1, 1])]
    if outer_76:
        recs = [bad_step("fab_floor", "bench", [76])] + recs
    for k in ("fab_floor_by_type", "fab_floor", "fab_inputs", "router_contract_checked"):
        r.pop(k, None)
    r.update(fab_floor_error="KicadStepError('fab_drc')", kicad_steps_bench=recs, router_contract_violations="not checked",
             fail_bench={"process": "kicad-cli", "where": "bench", "step": "fab_drc", "rcs": [1, 1, 1],
                         "cause": "exit", "tries": 3})
    return r


def c_fab_fail_bench(c):
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b2", fab_fail))


def c_eval_none(c):
    write_pack(c["w"], c3_line='if r.get("id") == "b2":\n        e["c3"] = None')


def c_backstop(c):
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", setk(kinds=["backstop"])))


def c_tries(c):
    def f(r):
        r["kicad_steps"][0] = kstep("apply", "S6", 4)
        return r
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", f))


def c_cap(c):
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b2", setk(t_det_s=700.0)))


# ---- audit cases (AUDIT_MERGED.md; J2's READOUT_BUILD_LOG.md map)

# M01 one judge pack (F8, AM:182)
def use_pack_b(c, texts=None, judge=J40):
    pkb = write_pack(c["w"], name="packB", tag=TAGB, commit=R40B, judge=judge, texts=texts)
    c["extra_packs"].append((TAGB, R40B, judge))
    write_packs_md(c)
    edit_json(os.path.join(c["B"], "set.json"), lambda s: s.update(code=pkb, commit=R40B, tag=TAGB))
    edit_json(c["gate"], lambda g: g["sets"]["B"].update(pack=TAGB))
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), setk(code_git=R40B, code_tag=TAGB, judge_git=judge))
    def f(a):
        a["argv"][a["exe_index"] + 1] = os.path.join(pkb, "router", "py", "pipeline.py")
        a["script"]["path"] = a["argv"][a["exe_index"] + 1]
        a["cmd"] = " ".join(a["argv"])
    for i in IDS:
        edit_runargs(c, "B", i, f)
    return pkb


def c_m01_signoff(c):
    use_pack_b(c, {"router/py/signoff.py": "# stub signoff, changed by the idea\n"})


def c_m01_non_f8(c):
    use_pack_b(c, {"router/py/pipeline.py": "# stub pipeline, the idea's own change\n"})


def c_m01_judge(c):
    use_pack_b(c, judge=J40B)


def c_m01_look1(c):
    pl1 = write_pack(c["w"], name="pack_look1", tag=TAGL1, commit=R40L1,
                     texts={"router/py/ingest.py": LEAK_STUB + "NECK_TOL_MIN_NM = 1\n"})
    edit_json(c["gate"], lambda g: g.update(idea_looks=[{"look": 1, "pack": TAGL1, "code": pl1}]))


def c_m01_f7(c):
    use_pack_b(c, {"router/py/signoff.py": "# stub signoff, changed by the idea\n"})
    c["f7"].append(("F7-fx", R40[:7], R40B[:7], "router/py/signoff.py", "design/F7_FX.md"))
    write_packs_md(c)


# M15 run records and kicad-cli (AM:564; K_A.md:145, J_A.md:258)
def c_m15_kcli(c):
    edit_jsonl(os.path.join(c["B"], "box_meta.jsonl"), on_id("b1", setk(kicad_cli={"sha256": "8" * 64, "version": KVER})))


def c_m15_argv_b(c):
    edit_runargs(c, "B", "b1", lambda a: a["argv"].extend(["--time-limit", "0"]))


def c_m15_argv_gate(c):
    for arm in ("A", "B"):
        for i in IDS:
            edit_runargs(c, arm, i, lambda a: a["argv"].extend(["--limits", "S6=60"]))


def c_m15_exe(c):
    edit_runargs(c, "B", "b1", lambda a: a["exe"].update(sha256="0" * 64))


# M62 PCBR_ keys on the run records (AM:748; K_B.md:245, J_B.md:195)
def c_m62_record_key(c):
    edit_runargs(c, "A", "b3", lambda a: a["env"].update(PCBR_SEED1="2"))


def c_m62_jobdir(c):
    other = job_dir(c["B"], "b1")
    edit_runargs(c, "B", "b2", lambda a: a["env"].update(PCBR_KICAD_JOBDIR=other))

    def f(r):
        r["run_env_pcbr"]["PCBR_KICAD_JOBDIR"] = other
        return r
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b2", f))


def c_m62_data(c):
    edit_runargs(c, "B", "b1", lambda a: a["env"].update(PCBR_DATA="/data2"))


def declare(c, arm, k, v):
    """k=v declared and run on one arm: gate, set.json, every row (and RJ's rows for A), every run record."""
    def g(gate):
        gate["sets"][arm]["env_pcbr"][k] = v
        gate["sets"][arm]["set_env"][k] = v
    edit_json(c["gate"], g)

    def s(cfg):
        cfg["env_pcbr"][k] = v
        cfg["env"][k] = v
    edit_json(os.path.join(c[arm], "set.json"), s)

    def r(row):
        if isinstance(row.get("run_env_pcbr"), dict):
            row["run_env_pcbr"][k] = v
        if isinstance(row.get("run_env"), dict):
            row["run_env"][k] = v
        return row
    edit_jsonl(os.path.join(c[arm], "rows.jsonl"), r)
    if arm == "A":
        edit_jsonl(os.path.join(c["RJ"], "rows.jsonl"), r)
    for i in IDS:
        edit_runargs(c, arm, i, lambda a: a["env"].update({k: v}))


def c_m62_test_key(c):
    for arm in ("A", "B"):
        declare(c, arm, "PCBR_TEST_FAST", "1")


def c_m62_data_on_rows(c):
    def f(r):
        r["run_env_pcbr"]["PCBR_DATA"] = "/data"
        return r
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), f)


# M14 human-informed rows and the table plan (AM:263-264; J_A.md:75)
def c_m14_human_ref(c):
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", setk(human_ref=True)))


def c_m14_human_key(c):
    declare(c, "A", "PCBR_HUMAN_REF", "1")


def c_m14_leak_key(c):
    declare(c, "B", "PCBR_HREF_VIAS", "1")


def c_m14_no_list(c):
    write_pack(c["w"], texts={"router/py/ingest.py": "# stub ingest without the closed list\n"})


def c_m14_apart(c):
    declare(c, "A", "PCBR_HUMAN_REF", "1")
    edit_json(c["gate"], lambda g: g["sets"]["A"].update(human_informed=True))


RUN_IDS = {"A": "R1a", "B": "R1b"}   # two starts, two run_ids (run_set: run_id = the start's time)


def roots_of(*dirs):
    """run_roots as run_set.run_roots_of records them: absolute, one each, sorted (case-blind on Windows)."""
    return sorted((os.path.abspath(d) for d in dirs), key=os.path.normcase)


def plan_line(c, arm, t, resume=False, run_id=None, root=None, rerun_of=None, commit="c" * 40, roots=None,
              plan_run=None, arm_of=None, old=False):
    """One line of run_set's plan register as built 01:27 (J's build log, "Field names for J2" 2; judge link 1 bf905be
    box/run_set.py plan_line): run_roots, plan_run, arm_of. old: a line from before 01:27 (none of the three)."""
    x = {"kind": "start", "t": t, "host": "fx-box", "plan": c["plan"], "plan_sha256": sha(c["plan"]), "plan_commit": commit,
         "run_id": run_id or RUN_IDS[arm], "root": root or c[arm], "resume": resume, "pack": {"commit": R40, "tag": TAG},
         "pcbr_sha256": PCBR, "queue_sha256": sha(c["q"]), "ids_sha256": c["ids_sha"], "environment_id": c["eid"],
         "pin": "P1", "rerun_of": rerun_of}
    if not old:
        x.update(run_roots=roots if roots is not None else roots_of(c["A"], c["B"]),
                 plan_run=plan_run or x["run_id"], arm_of=arm_of)
    return x


def run_lines(c, dirs, ids, t0, rerun_of=None, roots=None, old=False):
    """One run's starts, as run_set start --run-root (each arm) or plan_run_lines (the shared pool) write them: the first
    arm's line is the run's first start (plan_run = its run_id, arm_of null), each other arm's names it in arm_of;
    rerun_of is the run's, on every start. dirs / ids: [(arm, dir)], {arm: run_id}; t0 "...T11:00:0" (+ k s)."""
    roots = roots if roots is not None else roots_of(*[d for _, d in dirs])
    out = []
    for k, (arm, d) in enumerate(dirs):
        f = out[0] if out else None
        out.append(plan_line(c, arm, "%s%d.000Z" % (t0, k), run_id=ids[arm], root=d, rerun_of=rerun_of, roots=roots,
                             plan_run=f.get("plan_run", f["run_id"]) if f else ids[arm],
                             arm_of={"run_id": f["run_id"], "root": f["root"], "t": f["t"]} if f else None, old=old))
    return out


def add_lines(c, lines, own=()):
    """Append lines to the machine register and, for each arm in own, to that arm's own copy."""
    wjsonl(c["plan_runs"], rjsonl(c["plan_runs"]) + lines)
    for arm in own:
        p = os.path.join(c[arm], "PLAN_RUNS.jsonl")
        wjsonl(p, rjsonl(p) + [x for x in lines if x["root"] == c[arm]])


def rows_of(d):
    return os.path.normcase(os.path.abspath(os.path.join(d, "rows.jsonl")))


def earlier_run(c, verdict=None, name="0", hh="10", rerun_of=None, ids=None, covers=None, old=False, same_dirs=False):
    """An earlier run of the same plan in the machine register: roots A<name>, B<name> (same_dirs: this run's A and B,
    a --restart), run ids R<name>a / R<name>b, at hh:00 UTC; old: lines from before 01:27 (each line a run of its own).
    With a verdict, its valid.json (covered_rows: its two rows files, or covers) -> rerun_of naming it as run_set
    01:27 writes it: the latest run's first start (old lines: arm B's line, a run of its own)."""
    w = c["w"]
    a0, b0 = (c["A"], c["B"]) if same_dirs else (os.path.join(w, "A" + name), os.path.join(w, "B" + name))
    lines = run_lines(c, [("A", a0), ("B", b0)], {"A": "R%sa" % name, "B": "R%sb" % name}, "2026-11-16T%s:00:0" % hh,
                      rerun_of=rerun_of, old=old)
    if ids:
        for x in lines:
            x["ids_sha256"] = ids
    wjsonl(c["plan_runs"], sorted(lines + rjsonl(c["plan_runs"]), key=lambda x: x["t"]))
    if same_dirs:
        for arm, x in zip(("A", "B"), lines):
            p = os.path.join(c[arm], "PLAN_RUNS.jsonl")
            wjsonl(p, sorted([x] + rjsonl(p), key=lambda y: y["t"]))
    if verdict is None:
        return None
    vj = os.path.join(w, "checks", "valid_R%s.json" % name)
    wjson(vj, {"verdict": verdict, "checks": {}, "covered_rows": covers or [rows_of(a0), rows_of(b0)], "inputs": {}})
    f = lines[-1] if old else lines[0]
    return {"run_id": f["run_id"], "root": f["root"], "plan_run": f["run_id"] if old else f["plan_run"],
            "run_roots": [f["root"]] if old else f["run_roots"], "valid_json": vj, "valid_sha256": sha(vj),
            "cause": "fixture: run R%s failed validity" % name}


def set_rerun_of(c, rr, arms=("A", "B")):
    """This run's starts (machine register and own copies) carry the run's rerun_of: the first start's --rerun-of, copied
    to the arms that join it (run_set 01:27)."""
    def f(x):
        if x.get("root") in [c[a] for a in arms] and x.get("run_id") in [RUN_IDS[a] for a in arms]:
            x["rerun_of"] = rr
        return x
    edit_jsonl(c["plan_runs"], f)
    for arm in ("A", "B"):
        edit_jsonl(os.path.join(c[arm], "PLAN_RUNS.jsonl"), f)


def c_m14_second_run(c):
    earlier_run(c)


def c_m14_not_in_plan(c):
    edit_jsonl(c["plan_runs"], lambda x: None if x.get("root") == c["B"] else x)
    wtext(os.path.join(c["B"], "PLAN_RUNS.jsonl"), "")


def c_m14_first_failed(c):
    set_rerun_of(c, earlier_run(c, "FAIL"))


def c_m14_rerun_pass(c):
    set_rerun_of(c, earlier_run(c, "PASS"))


def c_m14_plan_changed(c):
    with open(c["plan"], "a", encoding="utf-8", newline="\n") as f:
        f.write("an edit after the start\n")


def c_m14_restart_same_root(c):
    add_lines(c, [plan_line(c, "B", "2026-11-16T11:30:00.000Z", run_id="R1c")], own=("B",))


def c_m14_resume(c):
    add_lines(c, [plan_line(c, "B", "2026-11-16T11:30:00.000Z", resume=True, plan_run=RUN_IDS["A"],
                            arm_of={"run_id": RUN_IDS["A"], "root": c["A"], "t": "2026-11-16T11:00:00.000Z"})], own=("B",))


def c_m14_uncommitted(c):
    def f(x):
        if x.get("root") == c["A"]:
            x["plan_commit"] = None
        return x
    edit_jsonl(c["plan_runs"], f)
    edit_jsonl(os.path.join(c["A"], "PLAN_RUNS.jsonl"), f)


def c_m14_no_own_copy(c):
    wtext(os.path.join(c["A"], "PLAN_RUNS.jsonl"), "")


def c_m14_other_boards(c):
    earlier_run(c, ids="0" * 64)


def c_m14_third_run(c):
    set_rerun_of(c, earlier_run(c, "FAIL", rerun_of=earlier_run(c, "FAIL", name="00", hh="09")))


def c_m14_foreign_valid(c):
    set_rerun_of(c, earlier_run(c, "FAIL", covers=[rows_of(os.path.join(c["w"], "X"))]))


def c_m14_no_plan(c):
    edit_json(c["gate"], lambda g: g.pop("plan"))


# R2-15 (J 01:32, judge link 1 bf905be): the arms are one run by plan_run and arm_of; a run's dirs are its first
# start's run_roots; every start of a later run carries the run's rerun_of
def edit_own_and_machine(c, arm, fn):
    def g(x):
        if x.get("root") == c[arm] and x.get("run_id") == RUN_IDS[arm]:
            fn(x)
        return x
    edit_jsonl(c["plan_runs"], g)
    edit_jsonl(os.path.join(c[arm], "PLAN_RUNS.jsonl"), g)


def c_arms_two_runs(c):
    edit_own_and_machine(c, "B", lambda x: x.update(plan_run=RUN_IDS["B"], arm_of=None))


def c_arm_of_other(c):
    edit_own_and_machine(c, "B", lambda x: x.update(arm_of={"run_id": "R9", "root": c["A"], "t": "2026-11-16T10:59:00.000Z"}))


def c_roots_third(c):
    r = roots_of(c["A"], c["B"], os.path.join(c["w"], "C"))
    for arm in ("A", "B"):
        edit_own_and_machine(c, arm, lambda x: x.update(run_roots=r))


def c_lines_old(c):
    for arm in ("A", "B"):
        edit_own_and_machine(c, arm, lambda x: [x.pop(k) for k in ("run_roots", "plan_run", "arm_of")])


def c_rerun_old_lines(c):
    set_rerun_of(c, earlier_run(c, "FAIL", old=True))


def c_rerun_same_dirs(c):
    set_rerun_of(c, earlier_run(c, "FAIL", same_dirs=True))


def c_rerun_arm_lacks(c):
    set_rerun_of(c, earlier_run(c, "FAIL"), arms=("A",))


def c_m04_two_run_ids(c):
    """J (build log, "Field names for J2" 2 "As built"): two arms started by two `start` calls have two run_ids; the run
    is the set of dirs. Arm B as run_set writes it: its own run_id in set.json and in its start line."""
    edit_json(os.path.join(c["B"], "set.json"), lambda s: s.update(run_id="R2"))

    def g(x):
        if x.get("root") == c["B"]:
            x["run_id"] = "R2"
        return x
    edit_jsonl(c["plan_runs"], g)
    edit_jsonl(os.path.join(c["B"], "PLAN_RUNS.jsonl"), g)


# M04 how the arms run (AM:224)
def c_m04_threads(c):
    edit_json(os.path.join(c["B"], "set.json"), lambda s: s.update(threads=8))


def c_m04_timeout(c):
    for arm in ("A", "B"):
        edit_json(os.path.join(c[arm], "set.json"), lambda s: s.update(timeout=1200))


def c_m04_slot(c):
    write_pool(c, slot_of={("B", "b2"): 1})


ORDER_SAME_FIRST = [["A", "b1"], ["B", "b1"], ["A", "b2"], ["B", "b2"], ["A", "b3"], ["B", "b3"]]
ORDER_SWAPPED = [["A", "b1"], ["B", "b1"], ["B", "b3"], ["A", "b3"], ["A", "b2"], ["B", "b2"]]


def c_m04_not_alternating(c):
    for arm in ("A", "B"):
        edit_json(os.path.join(c[arm], "set.json"), lambda s: s["pool"].update(job_order=ORDER_SAME_FIRST))
    write_pool(c, order=ORDER_SAME_FIRST)


def c_m04_own_run(c):
    # run_set's own run writes "pool" with ledger null (J 18:37)
    edit_json(os.path.join(c["B"], "set.json"), lambda s: s.update(pool={"ledger": None, "workers": 1, "job_order": [
        ["B", i] for i in IDS]}))
    write_pool(c, skip=[("B", i) for i in IDS])


def c_m04_order(c):
    for arm in ("A", "B"):
        edit_json(os.path.join(c[arm], "set.json"), lambda s: s["pool"].update(job_order=ORDER_SWAPPED))


# M36 keep manifests (AM:663; K_B.md:304)
def c_m36_changed(c):
    k = rjson(os.path.join(c["A"], "boards", "b1", "KEEP.json"))
    e = [x for x in k["files"] if x["path"] == "drc.json"][0]
    wjson(os.path.join(c["A"], "store", e["sha256"]), {"violations": [{"type": "clearance"}]})


def c_m36_no_routes(c):
    edit_json(os.path.join(c["A"], "boards", "b1", "KEEP.json"),
              lambda k: k.update(files=[x for x in k["files"] if x["path"] != "opt.routes"]))


# the rejudged copy's jobs (coordinator 18:35 item 4): run record (5.6c) and keep manifest (5.7c) checked as the arms'


# M44 (AM:288): the via_in_pad block fab_floor read against the pin's declaration (5.8d)
def c_m44_fp(c):
    def f(r):
        r["fab_floor"]["via_in_pad"]["fp_field"] = ["U1", "U3"]
        return r
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", f))


def c_m44_switch(c):
    def f(r):
        r["fab_floor"]["via_in_pad"]["switch"] = "1"
        return r
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b2", f))


def c_m44_package(c):
    def f(r):
        r["fab_floor"]["via_in_pad"]["labelled_packages"] = ["U1", "U9"]
        return r
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b3", f))


def c_m44_none(c):
    def f(r):
        r["fab_floor"].pop("via_in_pad")
        return r
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b2", f))


# user ruling 11-20 (VIP_NOFIT_RULE_20261120.md section 6; review 乙-7): PCBR_VIP=nofit is the switch on, mode "nofit"
def _vip_nofit(r):
    blk = (r.get("fab_floor") or {}).get("via_in_pad") if isinstance(r.get("fab_floor"), dict) else None
    if isinstance(blk, dict):
        blk["switch"] = True
        blk["mode"] = "nofit"
    return r


def c_vip_nofit(c):
    for arm in ("A", "B"):
        declare(c, arm, "PCBR_VIP", "nofit")
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), _vip_nofit)


def c_vip_nofit_no_mode(c):
    c_vip_nofit(c)

    def f(r):
        r["fab_floor"]["via_in_pad"].pop("mode")
        return r
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", f))


# the KiCad language (RULES_GAPS 18:18, 18:23; PIN_SCHEMA_AUDIT.md 7a; coordinator 18:35 item 6) (5.5f)
def c_lang_missing(c):
    def f(r):
        r.pop("kicad_language")
        return r
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b2", f))


def c_lang_default(c):
    edit_manifest(c, lambda man: man["built"].update(kicad_language="Default"))
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), setk(kicad_language="Default"))


def c_lang_other(c):
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b3", setk(kicad_language="zh_CN")))


def lang_null(c, copies=True):
    """Off the PC (J via coordinator 22:25): the pin's built.kicad_language, every row's kicad_language and (copies)
    every config copy record's kicad_language are null."""
    edit_manifest(c, lambda man: man["built"].update(kicad_language=None))
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), setk(kicad_language=None))
    if copies:
        def f(m):
            for v in m["kcfg"].values():
                v["kicad_language"] = None
            return m
        for p in (os.path.join(c["A"], "box_meta.jsonl"), os.path.join(c["B"], "box_meta.jsonl"), os.path.join(c["RJ"], "runs.jsonl")):
            edit_jsonl(p, f)


# M15 c in J's form (coordinator 22:55)
PICKS = {"b1": "G0", "b2": "G_VIA", "b3": "G0"}


def c_m15_cand(c):
    """A rejudge_cand copy: RUN.json "picks" {id: gen}; its records at logs/<id>_<gen>.RUNARGS.json with id and gen."""
    edit_json(os.path.join(c["RJ"], "RUN.json"), lambda r: r.update(picks=dict(PICKS)))
    for i in IDS:
        wjson(rj_runargs_path(c["RJ"], i, PICKS[i]), rj_runargs(c["RJ"], c["A"], c["pack"], i, c["eid"], PICKS[i]))


def c_m15_rec_id(c):
    edit_runargs(c, "A", "b1", lambda a: a.update(id="b9"))


def c_m15_rec_pcbr(c):
    edit_runargs(c, "B", "b2", lambda a: a["pcbr"].update(sha256="0" * 64))


def c_m15_exe_index(c):
    edit_runargs(c, "B", "b3", lambda a: a.update(exe_index=0))


def c_lang_off_pc(c):
    lang_null(c)


def c_lang_null_on_pc(c):
    lang_null(c, copies=False)


# F8 trim fixture (director 18:36): both arms' A3 trim fixture gives one STAT wl_nm, human mode and our mode (5.4d).
# Its record (coordinator 01:15; PIN_SCHEMA_AUDIT.md 7): the confirmation register's entry of the arm's pack,
# preflight.trim, at the rows' pin_confirm_seq. Arm B runs pack B (a change outside the F8 files, as V03), confirmed
# with its own A3 result.
def c_trim_arms(c):
    c["trim"][use_pack_b(c, {"router/py/pipeline.py": "# stub pipeline, the idea's own change\n"})] = trim_pre(TRIM_NM + 100, TRIM_NM + 100)


def c_trim_none(c):
    c["trim"][use_pack_b(c, {"router/py/pipeline.py": "# stub pipeline, the idea's own change\n"})] = None


def c_trim_modes(c):
    c["trim"][use_pack_b(c, {"router/py/pipeline.py": "# stub pipeline, the idea's own change\n"})] = trim_pre(TRIM_NM, TRIM_NM + 100)


def c_trim_not_human(c):
    c["trim"][c["pack"]] = trim_pre(mode="ours")


def c_trim_no_change(c):
    c["trim"][c["pack"]] = trim_pre(changes=0)


def c_trim_no_pcbr(c):
    c["trim"][c["pack"]] = trim_pre(pcbr=None)


def c_trim_other_pcbr(c):
    c["trim"][c["pack"]] = trim_pre(pcbr="e" * 64)


# coordinator 02:4x (J3 confirmed): beside each run's pcbr_sha256 in preflight.trim is `fixture` {board.pcbr,
# detail.routes: sha256}, the copper the run used. Strict reading: this arm's run and both packs' runs used the pinned
# copper (pin1 8058acf PREFLIGHT_TRIM_SHA256). A missing record or another sha256 FAILs 5.4d.
def c_fix_other_board(c):
    c["trim"][c["pack"]] = trim_pre(fixture=dict(PIN_FIX, **{"board.pcbr": "8" * 64}))


def c_fix_none(c):
    c["trim"][c["pack"]] = trim_pre(fixture=None)


def c_fix_v7_routes(c):
    c["trim"][c["pack"]] = trim_pre(v7_fixture=dict(PIN_FIX, **{"detail.routes": "6" * 64}))


def trim_reconfirmed(c, rows_seq):
    """The pack confirmed twice for set "q": entry 1 with a good A3 result, entry 2 whose human and our modes differ."""
    pkg = rjson(os.path.join(c["pack"], "PACKAGE.json"))
    psha = sha(os.path.join(c["pack"], "PACKAGE.json"))
    ents = [{"seq": k + 1, "prev_sha256": None if k == 0 else "%064x" % k, "set": "q",
             "pack": {"tag": TAG, "package_sha256": psha, "commit": pkg["commit"], "judge_git": pkg["judge_git"], "dir": c["pack"]},
             "result": "confirmed", "preflight": preflight(tr), "boards": {}, "differs": {}}
            for k, tr in enumerate((trim_pre(), trim_pre(TRIM_NM, TRIM_NM + 100)))]
    wjson(os.path.join(c["w"], "pins", "REF_PIN_P1.confirm.json"),
          {"format": 1, "pin_id": "P1", "manifest": c["manifest"], "manifest_sha256": sha(c["manifest"]), "entries": ents,
           "boards": {}, "confirmed": [{"set": "q", "package_sha256": psha, "tag": TAG, "seq": k} for k in (1, 2)]})
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), setk(pin_confirm_seq=rows_seq))


def c_trim_seq1(c):
    trim_reconfirmed(c, 1)


def c_trim_seq2(c):
    trim_reconfirmed(c, 2)


# M48 unstable boards (AM:691; J_A.md:91, J_B.md:227)
def make_unstable(c, ref2=True, fab2=True, c3_line=None):
    def m(man):
        b = man["boards"]["b2"]
        b["marks"] = ["reference unstable"]
        b["checker"] = {"judged": dict(CHK_B2), "report_blocks": None, "marks": []}
        man["header"].update(unstable=1, unstable_ids=["b2"])
    edit_manifest(c, m)

    def f(r):
        r["ref_marks"] = ["reference unstable"]   # the manifest board's marks, as bench.augment writes them (K 12:5x)
        if ref2:
            r.update({"ref2_" + k: v for k, v in CHK_B2.items()})
        if fab2:
            r["fab_floor_build2"] = {"fab_floor_version": 7}
            r["fab_floor_by_type_build2"] = {t: 0 for t in FAB_TYPES}
            r["kicad_steps_bench"] = r["kicad_steps_bench"] + [kstep("fab_floor.build2", "bench")]
        return r
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), on_id("b2", f))
    if c3_line:
        write_pack(c["w"], c3_line=c3_line)


def c_m48_none(c):
    make_unstable(c, ref2=False, fab2=False)


def c_m48_no_fab2(c):
    make_unstable(c, ref2=True, fab2=False)


def c_m48_both(c):
    make_unstable(c, c3_line=C3_BOTH)


def c_m48_eval_one(c):
    make_unstable(c, c3_line=C3_ONE)


# M51 rejudged copies (AM:704; J_A.md:171)
def c_m51_unregistered(c):
    c["rj_reg"] = []
    write_packs_md(c)


def c_m51_late(c):
    c["rj_reg"][0][5] = "2026-11-16T12:50:00Z"
    write_packs_md(c)


def rj_before(c, validity):
    c["rj_reg"].insert(0, [os.path.join(c["w"], "RJ0"), c["A"], TAG, "P1", c["eid"], "2026-11-16T12:10:00Z", validity])
    write_packs_md(c)


def c_m51_second(c):
    rj_before(c, "PASS")


def c_m51_first_failed(c):
    rj_before(c, "FAIL")


# M52 U (AM:706-711, U item 9), M60, M61, M63 controls
def c_m52_short(c):
    def f(r):
        return no_result(r, "KicadStepError('pass1')", [],
                         fail={"process": "kicad-python", "where": "S0", "step": "pass1", "rcs": [1], "cause": "exit",
                               "tries": 1},
                         kicad_steps=[bad_step("pass1", "S0", [1])])
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b1", f))
    edit_jsonl(os.path.join(c["A"], "box_done_R1.jsonl"), on_id("b1", setk(error="KicadStepError('pass1')")))
    write_pool(c, errors={("A", "b1"): "KicadStepError('pass1')"})
    for p in ("rows.jsonl", "runs.jsonl"):
        edit_jsonl(os.path.join(c["RJ"], p), drop_id("b1"))
    edit_json(os.path.join(c["RJ"], "DONE.json"), lambda d: d.update(boards=2))


# final JM 2.4 / 5.9 and U_TEXTS 9-b (coordinator 23:49; RULES_GAPS 18:36 note): a step that ended early for a cause
# 2.4's line names, a put-back that failed or an input that changed, is read as failed on all its attempts and is not
# "fewer than 3". The records as the crash retry writes them (router crashretry 7449341): the attempt that stopped has
# after {config / cache "listing hash differs after the restore", wait_s 0} (pipeline._s0_restore, kicad_step.job_restore)
# or after {inputs "changed: <names>", wait_s 0} (kicad_step.run: "no further attempt: input changed").
def early_step(rcs, last_after, stop_cause=None):
    """stop_cause (coordinator 01:12; router crashretry 8b5570a, kicad_step.STOP_CAUSES): on the attempt after which the
    failed step ran no further attempt, on no other attempt. None: a record from before 8b5570a."""
    s = bad_step("pass1", "S0", rcs, ["signal"] * len(rcs))
    for t in s["tries"][:-1]:
        t["after"] = {"config": "restored: kicad_common.json", "cache": "same", "wait_s": 10}
    s["tries"][-1]["after"] = last_after
    if stop_cause:
        s["tries"][-1]["stop_cause"] = stop_cause
    return s


def short_row(c, step_rec):
    n = len(step_rec["tries"])

    def f(r):
        return no_result(r, "KicadStepError('pass1')", [],
                         fail={"process": "kicad-python", "where": "S0", "step": "pass1", "rcs": [-11] * n, "cause": "signal",
                               "tries": n},
                         kicad_steps=[step_rec])
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b1", f))
    edit_jsonl(os.path.join(c["A"], "box_done_R1.jsonl"), on_id("b1", setk(error="KicadStepError('pass1')")))
    write_pool(c, errors={("A", "b1"): "KicadStepError('pass1')"})
    for p in ("rows.jsonl", "runs.jsonl"):
        edit_jsonl(os.path.join(c["RJ"], p), drop_id("b1"))
    edit_json(os.path.join(c["RJ"], "DONE.json"), lambda d: d.update(boards=2))


def c_early_restore(c):
    short_row(c, early_step([-11, -11], {"config": "listing hash differs after the restore", "cache": "same", "wait_s": 0}))


def c_early_none(c):
    short_row(c, early_step([-11, -11], {"config": "same", "cache": "same", "wait_s": 10}))


def c_early_input(c):
    short_row(c, early_step([-11], {"moved": [], "inputs": "changed: b1.kicad_pcb", "config": "same", "cache": "same", "wait_s": 0}))


# stop_cause (coordinator 01:12; router crashretry 8b5570a): valid reads why a failed step stopped from its last
# attempt's stop_cause; put_back_failed and input_changed are not "fewer than 3". The after records are not read for it
# (after.inputs also lists a changed project file outside the watch folders, which stops nothing).
def c_sc_put_back(c):
    short_row(c, early_step([-11, -11], {"config": "same", "cache": "same", "wait_s": 0}, "put_back_failed"))


def c_sc_no_rerun(c):
    short_row(c, early_step([-11], {"moved": [], "inputs": "changed: b1.kicad_prl", "config": "same", "cache": "same",
                                    "wait_s": 0}, "no_rerun"))


def c_sc_input(c):
    short_row(c, early_step([-11], {"moved": [], "inputs": "changed: b1.kicad_pcb", "config": "same", "cache": "same",
                                    "wait_s": 0}, "input_changed"))


def c_sc_process_ended(c):
    short_row(c, early_step([-11], {"config": "same", "cache": "same", "wait_s": 0}, "process_ended"))


# R2-18 / R2-21 (coordinator 01:5x and 02:1x; final JM 2.4 :161 "At most 3 starts per step per row, counted over every
# place that retries, inside the step and at the bench"; 2.5: each sign-off, S0 and the bench its own steps): a step
# is a step instance, keyed by (step, where) as the records carry them. S6's apply and S6 repair 1's apply are two
# steps; fab_floor's inner fab_drc is one step over fab_floor's attempts at the bench (its records labelled with the
# caller's where "bench", counted in one records file by kicad_step._starts). A failed instance is short when its starts
# over all its records are fewer than 3; more than 3 is "started more than 3 times". stop_cause is not a count.
def drc_split(c, runs, causes, cid=None):
    """B's b2: fab_floor ran len(runs) attempts at the bench, each failing with 76 after its inner fab_drc's attempts
    runs[k] (one fab_drc record per fab_floor attempt, all where "bench"); causes[k]: the stop_cause on each record's
    last attempt. cid: fab_floor's call_id, which its inner fab_drc records carry too (J's F7, coordinator 02:3x)."""
    recs = [bad_step("fab_floor", "bench", [76] * len(runs))]
    for n, cz in zip(runs, causes):
        s = bad_step("fab_drc", "bench", [1] * n)
        s["tries"][-1]["stop_cause"] = cz
        recs.append(s)
    recs[0]["tries"][-1]["stop_cause"] = "tries_used" if len(runs) >= 3 else "no_rerun"
    if cid:
        for s in recs:
            s["call_id"] = cid
    tot = sum(runs)

    def f(r):
        r = fab_fail(r)
        r.update(kicad_steps_bench=recs, fail_bench={"process": "kicad-cli", "where": "bench", "step": "fab_drc",
                                                     "rcs": [1] * tot, "cause": "exit", "tries": tot})
        return r
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b2", f))


def c_row_starts_three(c):
    drc_split(c, [2, 1], ["process_ended", "row_starts_used"])


def c_row_starts_two(c):
    drc_split(c, [1, 1], ["process_ended", "row_starts_used"])


def c_row_starts_four(c):
    drc_split(c, [3, 1], ["tries_used", "row_starts_used"])


def c_repair_apply_short(c):
    """A's b1: S6's apply failed once and passed on its 2nd attempt; S6 repair 1's apply failed on its 1st attempt and
    ran no further attempt (stop_cause no_rerun). Two steps: the repair's has 1 start."""
    s6 = kstep("apply", "S6", 2)
    s6["tries"][0].update(rc=1, report=False, cause="exit")
    rep = bad_step("apply", "S6 repair 1", [1])
    rep["tries"][-1]["stop_cause"] = "no_rerun"

    def f(r):
        return no_result(r, "KicadStepError('apply')", [],
                         fail={"process": "kicad-python", "where": "S6 repair 1", "step": "apply", "rcs": [1], "cause": "exit",
                               "tries": 1},
                         kicad_steps=[kstep("pass1", "S0"), s6, rep])
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b1", f))
    edit_jsonl(os.path.join(c["A"], "box_done_R1.jsonl"), on_id("b1", setk(error="KicadStepError('apply')")))
    write_pool(c, errors={("A", "b1"): "KicadStepError('apply')"})
    for p in ("rows.jsonl", "runs.jsonl"):
        edit_jsonl(os.path.join(c["RJ"], p), drop_id("b1"))
    edit_json(os.path.join(c["RJ"], "DONE.json"), lambda d: d.update(boards=2))


def c_m52_fab76(c):
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", lambda r: fab_fail(r, outer_76=True)))


def c_m60_timeout(c):
    def f(r):
        return no_result(r, "bench timeout after 900 s", ["timeout"], bench_timed_out=True,
                         fail={"process": "pipeline", "where": "S6", "step": "apply", "rcs": [None], "cause": "timeout",
                               "tries": 1},
                         kicad_steps=[kstep("pass1", "S0")])
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b3", f))
    edit_jsonl(os.path.join(c["B"], "box_done_R1.jsonl"), on_id("b3", setk(error="timeout", timed_out=True)))
    write_pool(c, errors={("B", "b3"): "timeout"})


def c_m61_kind6_full(c):
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", setk(kinds=["missing measure"])))


# M48 with M46 D: a board marked "reference unstable, one build" carries no ref2_* (PIN_SCHEMA_AUDIT.md 3.3)
def c_m48_one_build(c):
    def m(man):
        man["boards"]["b2"]["marks"] = ["reference unstable, one build"]
        man["header"]["unstable_one_build"] = ["b2"]
    edit_manifest(c, m)
    for s in ("A", "B", "RJ"):   # the manifest board's marks on its rows, as bench.augment writes them (K 12:5x)
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), on_id("b2", setk(ref_marks=["reference unstable, one build"])))


# The confirmation register's state fixed at the look's start (coordinator 18:25: the row records the register seq,
# valid.py checks the row against that seq's state, a later confirmation never changes an existing row's verdict;
# M59 AM:736, M65 AM:759; register form PIN_SCHEMA_AUDIT.md 4.). The pin was built by another pack (TAG0), so the
# run's pack must be confirmed for set "q" at the row's seq. Row field assumed: pin_confirm_seq.
TAG0 = "0000000-202611141200"


def register(c, entries, rows_seq):
    edit_manifest(c, lambda man: man.setdefault("built", {}).update(pack={"tag": TAG0}, set="q"))
    pkg = sha(os.path.join(c["pack"], "PACKAGE.json"))
    ents, conf, boards = [], [], {}
    for k, (tag, result) in enumerate(entries):
        e = {"seq": k + 1, "prev_sha256": None if k == 0 else "%064x" % k, "set": "q",
             "pack": {"tag": tag, "package_sha256": pkg if tag == TAG else "3" * 64, "commit": R40 if tag == TAG else R40B,
                      "judge_git": J40, "dir": c["pack"] if tag == TAG else os.path.join(c["w"], "packB")},
             "result": result, "differs": {"b2": ["wl_ref_trim_mm"]} if result == "differs" else {},
             "preflight": preflight(trim_pre())}
        ents.append(e)
        if result == "confirmed":
            conf.append({"set": "q", "package_sha256": e["pack"]["package_sha256"], "tag": tag, "seq": k + 1})
        elif result == "differs":
            # M45's extra runs accepted: b2 becomes a register board with two value sets from this seq on
            boards["b2"] = {"marks": ["reference unstable"], "entries": [k + 1],
                            "values": [{"judged": REF["b2"], "report_blocks": None, "sources": ["builder"]},
                                       {"judged": CHK_B2, "report_blocks": None, "sources": ["confirmation %d" % (k + 1)]}]}
    wjson(os.path.join(c["w"], "pins", "REF_PIN_P1.confirm.json"),
          {"format": 1, "pin_id": "P1", "manifest": c["manifest"], "manifest_sha256": sha(c["manifest"]),
           "entries": ents, "boards": boards, "confirmed": conf})
    for s in ("A", "B", "RJ"):
        if rows_seq is not None:
            edit_jsonl(os.path.join(c[s], "rows.jsonl"), setk(pin_confirm_seq=rows_seq))
        else:   # the rows record no seq (the base rows' 0 taken off; K 12:5x)
            edit_jsonl(os.path.join(c[s], "rows.jsonl"), lambda r: dict((k, v) for k, v in r.items() if k != "pin_confirm_seq"))


def c_reg_confirmed(c):
    register(c, [(TAG, "confirmed")], 1)


def c_reg_not_yet(c):
    register(c, [(TAG, "pre-flight failed"), (TAG, "confirmed")], 1)


def c_reg_no_seq(c):
    register(c, [(TAG, "confirmed")], None)


def c_reg_later(c):
    register(c, [(TAG, "confirmed"), (TAGB, "differs")], 1)


def c_reg_future_seq(c):
    register(c, [(TAG, "confirmed")], 2)


# The register's further value sets on the rows (K, coordinator 12:2x: row field ref_register_sets, AUDIT_MERGED M45 /
# M48; JM 1.5, 1.8: a row passes C2 / C3 on a register board only against every value the register records). The
# register's sets are folded from its confirmed entries' register_add up to the rows' seq (PIN_SCHEMA_AUDIT.md 4.,
# reading 14), the two builds' excluded, each with the pin's nine judged keys.
JUDGED9 = ("vias_ref", "wl_ref_mm", "wl_ref_trim_mm", "wl_ref_trim_src", "ref_unconnected", "ref_drc_by_type",
           "ref_drc_route_by_type", "ref_drc_capped_types", "wl_ref_trim_kicad_mm")
REG_B2 = dict(REF["b2"], wl_ref_trim_mm=103.0)   # b2's wl_exact_mm 103.1234: this set alone fails C3
C3_ALL = ('t1 = r.get("wl_ref_trim_mm")\n'
          '    ts = [t1, r.get("ref2_wl_ref_trim_mm", t1)] + [s.get("wl_ref_trim_mm") for s in r.get("ref_register_sets") or []]\n'
          '    if ok and all(isinstance(t, (int, float)) for t in ts):\n'
          '        e["c3"] = r.get("wl_exact_mm", 0) <= min(ts)')


def reg_sets(c, entries, rows_seq, carry, c3_line):
    """entries: [(tag, result, register_add)]; the rows of b2 carry `carry` (judged dicts) as ref_register_sets."""
    write_pack(c["w"], c3_line=c3_line)
    edit_manifest(c, lambda man: man.setdefault("built", {}).update(pack={"tag": TAG0}, set="q"))
    pkg = sha(os.path.join(c["pack"], "PACKAGE.json"))
    ents, conf = [], []
    for k, (tag, result, add) in enumerate(entries):
        e = {"seq": k + 1, "prev_sha256": None if k == 0 else "%064x" % k, "set": "q",
             "pack": {"tag": tag, "package_sha256": pkg if tag == TAG else "3" * 64, "commit": R40 if tag == TAG else R40B,
                      "judge_git": J40, "dir": c["pack"] if tag == TAG else os.path.join(c["w"], "packB")},
             "result": result, "differs": {"b2": ["wl_ref_trim_mm"]} if result != "confirmed" else {},
             "preflight": preflight(trim_pre()), "register_add": add}
        ents.append(e)
        if result == "confirmed":
            conf.append({"set": "q", "package_sha256": e["pack"]["package_sha256"], "tag": tag, "seq": k + 1})
    wjson(os.path.join(c["w"], "pins", "REF_PIN_P1.confirm.json"),
          {"format": 1, "pin_id": "P1", "manifest": c["manifest"], "manifest_sha256": sha(c["manifest"]),
           "entries": ents, "boards": {}, "confirmed": conf})
    sets = [{k: s.get(k) for k in JUDGED9} for s in carry]
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), setk(pin_confirm_seq=rows_seq))
        if carry:
            edit_jsonl(os.path.join(c[s], "rows.jsonl"), on_id("b2", setk(ref_register_sets=sets)))


def reg_val(j, src):
    return {"judged": dict(j), "report_blocks": None, "sources": [src]}


def c_regset_ok(c):
    reg_sets(c, [(TAG, "confirmed", {"b2": [reg_val(REF["b2"], "builder"), reg_val(REG_B2, "run 1")]})], 1, [REG_B2], C3_ALL)


def c_regset_missing(c):
    reg_sets(c, [(TAG, "confirmed", {"b2": [reg_val(REF["b2"], "builder"), reg_val(REG_B2, "run 1")]})], 1, [], C3_ALL)


def c_regset_unconfirmed(c):
    reg_sets(c, [(TAG, "confirmed", {}), (TAGB, "differs", {"b2": [reg_val(REG_B2, "run 1")]})], 2, [REG_B2], C3_ALL)


def c_regset_eval_one(c):
    reg_sets(c, [(TAG, "confirmed", {"b2": [reg_val(REG_B2, "run 1")]})], 1, [REG_B2], C3_ONE)


# The pin fields bench.augment writes on every scored row with a result (K, coordinator 12:5x; M48 / M53, JM 1.4, 1.8):
# wl_ref_trim_kicad_mm = the pin's judged value, ref_marks = the manifest board's marks (5.5b); pin_confirm_seq on every
# row, 0 when there is no register (5.5e)
def drop_key(key, arm="B", bid="b1"):
    def f(r):
        r.pop(key, None)
        return r
    return f


def c_kicad_len_missing(c):
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", drop_key("wl_ref_trim_kicad_mm")))


def c_kicad_len_other(c):
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b1", setk(wl_ref_trim_kicad_mm=111.0)))


def c_marks_missing(c):
    edit_jsonl(os.path.join(c["RJ"], "rows.jsonl"), on_id("b3", drop_key("ref_marks")))


def c_marks_other(c):
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b2", setk(ref_marks=["reference unstable"])))


def c_noreg_seq_missing(c):
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b2", drop_key("pin_confirm_seq")))


def c_noreg_seq_two(c):
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), setk(pin_confirm_seq=2))


# 5.9's pool reading in t2r_pool's form (JUDGE_MERGED 5.9 "and the pool ledger's"; M04 AM:224)
def c_pool_t2r(c):
    def f(r):
        return no_result(r, "pipeline exit 1", ["error"], kicad_steps=[kstep("pass1", "S0")])
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", f))
    edit_jsonl(os.path.join(c["B"], "box_done_R1.jsonl"), on_id("b1", setk(error="pipeline exit 1")))
    write_pool(c, end_root=False, errors={("B", "b1"): "pipeline exit 1"})


# 5.9 on the hard tier (coordinator 23:3x, RULES_GAPS 22:45 "one place"): judge_hard's caught KiCad failure is only in
# the board's judge.json (top-level fail_hard, a 2.5 fail record {process, where "hard", step, rcs, cause, tries}; its
# step records are judge.json's kicad_steps), never copied onto the row. valid.py reads it for a hard-tier row (bench's
# own test, judge_extras_wanted: "hardtier" in the row's orig) at the board's judge dir <set>\judge\<id>\judge.json
# (bench.judge_dir, the leak guard's judge side; the place is J2's reading, to be confirmed). A hard-tier row with a
# result whose judge.json is missing or unreadable FAILs; a row with no result (the judge never ran) is asked for none.
HARD_ORIG = "x/hardtier_k9/%s/tuned.kicad_pcb"


def hard_fail(n, step="side_ref"):
    return {"process": "kicad-python", "where": "hard", "step": step, "rcs": [1] * n, "cause": "exit", "tries": n}


def hard_json(steps=None, fail_hard=None):
    j = {"all4": True, "c1": True, "c2": True, "c4": True, "c5": True,
         "kicad_steps": steps if steps is not None else [kstep("side_ref", "hard"), kstep("drc", "hard")]}
    if fail_hard is not None:
        j["fail_hard"] = fail_hard
    return j


def hard_tier(c, judge=None, raw=None, arm="B", bid="b1"):
    edit_jsonl(os.path.join(c[arm], "rows.jsonl"), on_id(bid, setk(orig=HARD_ORIG % bid)))
    p = os.path.join(c[arm], "judge", bid, "judge.json")
    if raw is not None:
        wtext(p, raw)
    elif judge is not None:
        wjson(p, judge)


def c_hard_clean(c):
    hard_tier(c, hard_json())


def c_hard_no_json(c):
    hard_tier(c)


def c_hard_bad_json(c):
    hard_tier(c, raw="{\"kicad_steps\": [")


def c_hard_short(c):
    hard_tier(c, hard_json(steps=[bad_step("side_ref", "hard", [1])], fail_hard=hard_fail(1)))


def c_hard_three(c):
    hard_tier(c, hard_json(steps=[bad_step("side_ref", "hard", [1, 1, 1])], fail_hard=hard_fail(3)))


def c_hard_no_step(c):
    hard_tier(c, hard_json(fail_hard=hard_fail(3)))


def c_hard_no_fail(c):
    hard_tier(c, hard_json(steps=[bad_step("side_ref", "hard", [1, 1, 1])]))


def c_hard_no_result(c):
    def f(r):
        return no_result(r, "pipeline exit 1", ["error"], orig=HARD_ORIG % "b1", kicad_steps=[kstep("pass1", "S0")])
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", f))
    edit_jsonl(os.path.join(c["B"], "box_done_R1.jsonl"), on_id("b1", setk(error="pipeline exit 1")))
    write_pool(c, errors={("B", "b1"): "pipeline exit 1"})


# R2-21 follow-up (coordinator 02:3x). J's F7 gives every kicad_step.run call a call_id: a string, unique in the row over
# every process; an inner step carries its outer call's call_id; it is in the step record and the start / end lines.
# The step instance is (step, where, call_id). A look whose pack's kicad_step.py writes call_id needs it on every step
# record. Records without call_id (an older pack) are read as before. The exception is a step key known to collide:
# two runs in one row under one (step, where). The known keys are strict_drc and side_ref at bench (ours and the
# human's), drc at hard (the judge's DRC and its fromTo reruns), and drc at S6 in router crashretry 8b5570a (the
# human's DRC and ours). When two or more such records hold one of these keys, the key is listed as "old record:
# instances not separable" (valid.json not_separable). Its count neither passes nor fails the row.
CALL_ID_STUB = ("# stub kicad_step (J's F7, coordinator 02:3x): every step record and start / end line carries call_id\n"
                "def record(step, where, cid):\n    return {\"step\": step, \"where\": where, \"call_id\": cid}\n")


def new_look(c):
    """The pack's kicad_step.py writes call_id. Every step record of every row of A, B and the rejudged copy carries
    one, unique in its row."""
    write_pack(c["w"], texts={"router/py/kicad_step.py": CALL_ID_STUB})

    def f(r):
        for key in ("kicad_steps", "kicad_steps_bench"):
            for k, s in enumerate(r.get(key) or []):
                s.setdefault("call_id", "%s.%s.%d" % (r.get("id"), key, k))
        return r
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), f)


def retried(step, where, tries, ok=True, stop_cause=None, cid=None):
    """A KiCad step record. If ok, its last attempt passed after tries - 1 failed ones. If not ok, all its attempts
    failed; stop_cause sits on the last one."""
    if ok:
        s = kstep(step, where, tries)
        for t in s["tries"][:-1]:
            t.update(rc=1, report=False, cause="exit")
    else:
        s = bad_step(step, where, [1] * tries)
        if stop_cause:
            s["tries"][-1]["stop_cause"] = stop_cause
    if cid:
        s["call_id"] = cid
    return s


def extras_pair(c, ours, human, cids=False, step="strict_drc"):
    """B's b1 (a PW row that keeps its result). kicad_steps_bench holds fab_floor, then the judge extra `step` on ours
    and on the human's board (evaluate.judge_extras :430 / :432 for strict_drc, :438 / :439 for side_ref). ours and
    human are (tries, ok[, stop_cause]). A failed one is named in fail_bench."""
    o = retried(step, "bench", *ours, cid="b1.x.1" if cids else None)
    h = retried(step, "bench", *human, cid="b1.x.2" if cids else None)
    fl = kstep("fab_floor", "bench")
    if cids:
        fl["call_id"] = "b1.x.0"

    def f(r):
        r["kicad_steps_bench"] = [fl, o, h]
        bad = [s for s in (o, h) if not s["ok"]]
        if bad:
            n = len(bad[0]["tries"])
            r["fail_bench"] = {"process": "kicad-cli" if step == "strict_drc" else "kicad-python", "where": "bench",
                               "step": step, "rcs": [1] * n, "cause": "exit", "tries": n}
        return r
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b1", f))


def c_cid_short(c):
    new_look(c)
    extras_pair(c, (2, True), (1, False, "user_config_changed"), cids=True)


def c_cid_two_each(c):
    new_look(c)
    extras_pair(c, (2, True), (2, True), cids=True)


def c_cid_fab_drc(c):
    new_look(c)
    drc_split(c, [1, 1, 1], ["process_ended", "process_ended", "row_starts_used"], cid="b2.bench.0")


def c_cid_missing(c):
    new_look(c)

    def f(r):
        r["kicad_steps"][1].pop("call_id", None)
        return r
    edit_jsonl(os.path.join(c["B"], "rows.jsonl"), on_id("b3", f))


def c_old_short(c):
    extras_pair(c, (2, True), (1, False, "user_config_changed"))


def c_old_side_two_each(c):
    extras_pair(c, (2, True), (2, True), step="side_ref")


def c_old_drc_s6(c):
    """router crashretry 8b5570a alone: the sign-off runs the human's DRC (signoff.py:347, run_drc's default step drc)
    and ours (:459 -> evaluate.py:212), both at S6; each passed on its 2nd attempt."""
    edit_jsonl(os.path.join(c["A"], "rows.jsonl"), on_id("b1", setk(kicad_steps=[
        kstep("apply"), retried("drc", "S6", 2), retried("drc", "S6", 2)])))


def c_old_drc_hard(c):
    """judge_hard's DRC on ours (:608) and a fromTo rerun (:617), both at hard; each passed on its 2nd attempt."""
    hard_tier(c, hard_json(steps=[kstep("side_ref", "hard"), retried("drc", "hard", 2), retried("drc", "hard", 2)]))


# ---- L item 1 (11-17): M04 run_set's own pool ledger, M02 v2 F9 resume / VOID, M05 rule 6 samples (judge l1 box/run_set.py)
CODE_ID = {"commit": R40, "tag": TAG, "code_py_hash": "abc123", "code_parts": {"router/py": "1" * 64}, "package_sha256": "2" * 64,
           "pcbr_sha256": PCBR, "environment_id": None, "pin": {"id": "P1", "manifest_sha256": None}, "template_sha256": TPL}


def ev_run(c, root, t, resume=False, code_id=None, run_id="R1a"):
    return {"event": "run", "run_id": run_id, "root": root, "t": t, "resume": resume,
            "code_id": dict(code_id or CODE_ID, environment_id=c["eid"]), "workers": 1, "pid": 4242}


def ev_job(kind, root, bid, t, attempt=0, slot=0, run_id="R1a", **kw):
    e = {"event": kind, "run_id": run_id, "arm": root, "root": root, "id": bid, "attempt": attempt, "slot": slot, "t": t}
    if kind == "end":
        e.update(recorded=True, error=None, kinds=[])
    e.update(kw)
    return e


def one_arm(c, workers=1, events=None):
    """The look turned into a one-arm table run in run_set's form (L, M04): the gate names arm A only; its start is the
    run's only one (run_roots [A]); set.json pool {ledger A/POOL_LEDGER.jsonl, workers, job_order [[A, id]], driver
    run_set}; the pool ledger in run_set's events (run, start, end, all with root)."""
    a = c["A"]
    edit_json(c["gate"], lambda g: (g["sets"].pop("B"), g.update(comparisons=[])))
    ln = plan_line(c, "A", "2026-11-16T11:00:00.000Z", roots=roots_of(a))
    wjsonl(c["plan_runs"], [ln])
    wjsonl(os.path.join(a, "PLAN_RUNS.jsonl"), [ln])
    led = os.path.join(a, "POOL_LEDGER.jsonl")
    edit_json(os.path.join(a, "set.json"), lambda s: s.update(run_roots=roots_of(a), pool={
        "ledger": led, "workers": workers, "job_order": [[a, i] for i in IDS], "driver": "run_set"}))
    if events is None:
        events = [ev_run(c, a, "2026-11-16T12:00:30Z")]
        for k, i in enumerate(IDS):
            events += [ev_job("start", a, i, "2026-11-16T12:%02d:00Z" % (2 * k + 1)),
                       ev_job("end", a, i, "2026-11-16T12:%02d:00Z" % (2 * k + 2))]
    wjsonl(led, events)
    return led


def c_l_one_arm(c):
    one_arm(c)


def c_l_one_arm_order(c):
    led = one_arm(c)
    ev = rjsonl(led)
    st = [e for e in ev if e["event"] == "start"]
    st[0]["id"], st[1]["id"] = st[1]["id"], st[0]["id"]   # b2 started before b1
    for e in ev:
        if e["event"] == "end" and e["id"] in ("b1", "b2"):
            e["id"] = {"b1": "b2", "b2": "b1"}[e["id"]]
    wjsonl(led, ev)


def c_l_one_arm_workers(c):
    led = one_arm(c)
    edit_jsonl(led, lambda e: dict(e, slot=1) if e.get("id") == "b3" else e)


def c_l_two_own_runs(c):
    for arm in ("A", "B"):
        d = c[arm]
        led = os.path.join(d, "POOL_LEDGER.jsonl")
        edit_json(os.path.join(d, "set.json"), lambda s: s.update(pool={
            "ledger": led, "workers": 1, "job_order": [[d, i] for i in IDS], "driver": "run_set"}))
        ev = [ev_run(c, d, "2026-11-16T12:00:30Z", run_id=RUN_IDS[arm])]
        for k, i in enumerate(IDS):
            ev += [ev_job("start", d, i, "2026-11-16T12:%02d:00Z" % (2 * k + 1), run_id=RUN_IDS[arm]),
                   ev_job("end", d, i, "2026-11-16T12:%02d:00Z" % (2 * k + 2), run_id=RUN_IDS[arm])]
        wjsonl(led, ev)


def resumed(c, cause="the box rebooted (fixture)", code_b=None, list_b2=True):
    """A one-arm run stopped while b2 was in flight and resumed (v2 F9): b1 done; b2's first start had no end; the stop
    marker; a resume line (ledger, no id; pool ledger) naming its cause and b2's partial dir (kept); b2 run again from
    fresh (attempt 1); b3."""
    a = c["A"]
    part = os.path.join(a, "partial", "b2.r1", "board")
    wtext(os.path.join(part, "pipeline.log"), "partial b2\n")
    rl = {"run_id": "R1a", "event": "resume", "t": "2026-11-16T12:10:00Z", "cause": cause,
          "stop": {"marker": "DIED", "record": None},
          "partials": [{"id": "b2", "from": [os.path.join(a, "boards", "b2")], "to": [part]} if list_b2 else {"id": "bX", "from": [], "to": []}]}
    ev = [ev_run(c, a, "2026-11-16T12:00:30Z"),
          ev_job("start", a, "b1", "2026-11-16T12:01:00Z"), ev_job("end", a, "b1", "2026-11-16T12:02:00Z"),
          ev_job("start", a, "b2", "2026-11-16T12:03:00Z"),
          dict(rl, root=a),
          ev_run(c, a, "2026-11-16T12:10:30Z", resume=True, code_id=code_b),
          ev_job("start", a, "b2", "2026-11-16T12:11:00Z", attempt=1), ev_job("end", a, "b2", "2026-11-16T12:12:00Z", attempt=1),
          ev_job("start", a, "b3", "2026-11-16T12:13:00Z"), ev_job("end", a, "b3", "2026-11-16T12:14:00Z")]
    one_arm(c, events=ev)
    p = os.path.join(a, "box_done_R1.jsonl")
    led = rjsonl(p)
    wjsonl(p, led[:1] + [rl] + led[1:])   # the resume line has no id
    # the resumed b2's pre-start sample, as the driver writes it before the job's second start
    p = os.path.join(a, "FOREIGN.log")
    wjsonl(p, rjsonl(p) + [fline("b2", "pre", "2026-11-16T12:10:50Z", run_id="R1a")])


def c_l_resumed(c):
    resumed(c)


def c_l_void(c):
    wjson(os.path.join(c["B"], "VOID.json"), {"t": "2026-11-16T12:30:00Z", "run_id": "R1b", "diff": ["pcbr_sha256"],
                                              "counts_as_a_look": True})


def c_l_resume_no_cause(c):
    resumed(c, cause="")


def c_l_resume_code_changed(c):
    resumed(c, code_b=dict(CODE_ID, code_py_hash="def456"))


def c_l_started_twice_unlisted(c):
    resumed(c, list_b2=False)


def c_l_ledger_no_id(c):
    p = os.path.join(c["B"], "box_done_R1.jsonl")
    led = rjsonl(p)
    wjsonl(p, led[:1] + [{"run_id": "R1b", "run_stop": {"stop": "env_refused", "board": "b2"}, "t": "2026-11-16T12:03:30Z"}] + led[1:])


def c_l_no_mark(c):
    edit_runargs(c, "A", "b1", lambda r: r.pop("foreign_load"))


def broken_in_job(c, mark):
    p = os.path.join(c["A"], "FOREIGN.log")
    wjsonl(p, rjsonl(p) + [fline("b1", "run", "2026-11-16T12:01:30Z", ok=False, run_id=RUN_IDS["A"])])
    if mark:
        edit_runargs(c, "A", "b1", lambda r: (r.update(foreign_load=True), r["foreign"].update(samples=1, broken=1)))


def c_l_broken_unmarked(c):
    broken_in_job(c, False)


def c_l_broken_marked(c):
    broken_in_job(c, True)


def c_l_started_loud(c):
    edit_jsonl(os.path.join(c["A"], "FOREIGN.log"), lambda x: dict(x, ok=False, broken=["single"]) if x.get("id") == "b1" else x)


def c_l_no_monitor(c):
    edit_jsonl(c["pool"], lambda e: dict(e, t="2026-11-16T12:59:00Z") if (e.get("event"), e.get("arm"), e.get("id")) == ("end", "A", "b1") else e)


# ---- L item 3 (11-17): the shared pool's resume (v2 F9; coordinator 13:1x: B with the finished arm's partner rerun in
# its own files, JM:329 / :332 / :349) and the first row (JM:330)
def pool_resumed(c, mode="ok"):
    """The look stopped while A's b2 (b2's second job; B's b2, the first, has its row) was in flight, and resumed by
    box/pool.py: one resume event (cause, stop, partials with their set root, pairs), a run event; B's partner rerun of
    b2 under B/resume/b2.r1 (its events: root that dir, set_root B, partner true), then A's b2 from fresh on the same
    worker, then b3. Modes: ok; gap (A's b3 between the pair's two jobs); slots (the partner on worker 1); swapped (A's
    b2 before the partner); late (b3's two jobs before the pair); wrong_root (A's partial listed under B's root);
    abort (the partner rerun ended without a row)."""
    A, B = c["A"], c["B"]
    part = os.path.join(A, "partial", "b2.r1", "board")
    wtext(os.path.join(part, "pipeline.log"), "partial b2\n")
    pdir = os.path.join(B, "resume", "b2.r1")
    wtext(os.path.join(pdir, "boards", "b2", "pipeline.log"), "partner b2\n")
    roots = roots_of(A, B)
    clock = [0]

    def t():
        clock[0] += 1
        return "2026-11-16T12:%02d:00Z" % clock[0]

    def job(arm, bid, attempt=0, slot=0, partner=False, kind="end"):
        where = {"root": pdir, "set_root": B, "partner": True} if partner else {"root": c[arm]}
        s = dict({"event": "start", "run_id": "R1a", "q": "q", "arm": arm, "id": bid, "attempt": attempt, "slot": slot,
                  "t": t()}, **where)
        e = dict({"event": kind, "run_id": "R1a", "q": "q", "arm": arm, "id": bid, "attempt": attempt, "slot": slot,
                  "rc": 0 if kind == "end" else 9, "recorded": kind == "end", "error": None, "t": t()}, **where)
        return [s, e]
    ev = [{"event": "run", "run_id": "R1a", "roots": roots, "t": "2026-11-16T12:00:30Z", "resume": False,
           "code_id": dict(CODE_ID, environment_id=c["eid"]), "workers": 2, "pid": 4242}]
    ev += job("A", "b1") + job("B", "b1") + job("B", "b2") + job("A", "b2")[:1]
    clock[0] = 9
    ev.append({"event": "resume", "run_id": "R1a", "roots": roots, "cause": "the box rebooted (fixture)",
               "stop": {"marker": "DIED", "record": None}, "t": t(),
               "partials": [{"id": "b2", "root": B if mode == "wrong_root" else A, "from": [os.path.join(A, "boards", "b2")],
                             "to": [part]}],
               "pairs": [{"q": "q", "id": "b2", "jobs": [{"arm": "B", "root": B, "kind": "partner"},
                                                         {"arm": "A", "root": A, "kind": "fresh"}]}]})
    ev.append({"event": "run", "run_id": "R1a", "roots": roots, "t": "2026-11-16T12:10:30Z", "resume": True,
               "code_id": dict(CODE_ID, environment_id=c["eid"]), "workers": 2, "pid": 4343})
    partner = job("B", "b2", attempt=1, slot=1 if mode == "slots" else 0, partner=True,
                  kind="abort" if mode == "abort" else "end")
    fresh = job("A", "b2", attempt=1)
    b3 = job("A", "b3") + job("B", "b3")
    if mode == "late":
        rest = b3 + partner + fresh
    elif mode == "swapped":
        rest = fresh + partner + b3
    elif mode == "gap":
        rest = partner + job("A", "b3") + fresh + job("B", "b3")
    else:
        rest = partner + fresh + b3
    clock[0] = 10
    for e in rest:   # times in the order written
        e["t"] = t()
    ev += rest
    wjsonl(c["pool"], ev)
    for arm in ("A", "B"):
        edit_json(os.path.join(c[arm], "set.json"), lambda s: s["pool"].update(workers=2))


def c_l_pool_resumed(c):
    pool_resumed(c)


def c_l_pool_resumed_gap(c):
    pool_resumed(c, "gap")


def c_l_pool_resumed_slots(c):
    pool_resumed(c, "slots")


def c_l_pool_resumed_swapped(c):
    pool_resumed(c, "swapped")


def c_l_pool_resumed_late(c):
    pool_resumed(c, "late")


def c_l_pool_resumed_wrong_root(c):
    pool_resumed(c, "wrong_root")


def c_l_pool_resumed_abort(c):
    pool_resumed(c, "abort")


def later_row(c, first_dirty=False, later_dirty=False, why=True):
    """JM:330: A's b1 gets a second row (a copy of the first) and a second ledger entry; the ledger entry names why the
    job was started again (`why`), or not."""
    p = os.path.join(c["A"], "rows.jsonl")
    rows = rjsonl(p)
    first = [r for r in rows if r.get("id") == "b1"][0]
    later = dict(first, code_dirty=later_dirty)
    if first_dirty:
        rows = [dict(r, code_dirty=True) if r.get("id") == "b1" else r for r in rows]
    wjsonl(p, rows + [later])
    lp = os.path.join(c["A"], "box_done_R1.jsonl")
    e = {"id": "b1", "t": "2026-11-16T12:40:00Z", "error": None, "mem_killed": False, "timed_out": False}
    if why:
        e["why"] = "started again: the fixture's stand-in for a ledger entry that names its cause"
    wjsonl(lp, rjsonl(lp) + [e])


def c_l_later_row(c):
    later_row(c, later_dirty=True)


def c_l_later_row_no_why(c):
    later_row(c, why=False)


def c_l_first_row_dirty(c):
    later_row(c, first_dirty=True)


def redo_b1(c, later_error=None, pool=False, pool_first_error=None, meta_lang=None):
    """J's scan 39 (coordinator 11-17): A's b1 run again into the same set: a later row (an error row when later_error)
    and its box_done entry naming why with the same error. pool: the pool ledger gets the later job's start / end
    (attempt 1, error later_error). pool_first_error: the first job's pool end records that error. meta_lang: the later
    job's box_meta line, its own job dir and config copies in that language. The first row is the row (JM:330); each
    row pairs with the entries of the run that wrote it (the first row with the first)."""
    p = os.path.join(c["A"], "rows.jsonl")
    rows = rjsonl(p)
    first = [r for r in rows if r.get("id") == "b1"][0]
    later = dict(first) if later_error is None else no_result(dict(first), later_error, [])
    wjsonl(p, rows + [later])
    lp = os.path.join(c["A"], "box_done_R1.jsonl")
    wjsonl(lp, rjsonl(lp) + [{"id": "b1", "t": "2026-11-16T12:40:00Z", "error": later_error, "mem_killed": False,
                              "timed_out": False, "why": "started again: the fixture's stand-in for a redo's cause"}])
    if pool or pool_first_error is not None:
        ev = rjsonl(c["pool"])
        if pool_first_error is not None:
            ev = [dict(e, error=pool_first_error) if (e.get("event"), e.get("arm"), e.get("id")) == ("end", "A", "b1") else e
                  for e in ev]
        if pool:   # 5.3d: a job started again is listed in a resume line's partials, its dir kept
            kept = os.path.join(c["A"], "partial", "b1.r1", "board")
            os.makedirs(kept, exist_ok=True)
            ev += [{"event": "resume", "t": "2026-11-16T12:49:00Z", "cause": "fixture: the job run again", "root": c["A"],
                    "stop": {"marker": "STOPPED"}, "partials": [{"id": "b1", "root": c["A"], "from": [], "to": [kept]}]},
                   {"event": "start", "q": "q", "arm": "A", "id": "b1", "attempt": 1, "slot": 0, "root": c["A"],
                    "t": "2026-11-16T12:50:00Z"},
                   {"event": "end", "q": "q", "arm": "A", "id": "b1", "attempt": 1, "slot": 0, "rc": 0, "recorded": True,
                    "error": later_error, "root": c["A"], "t": "2026-11-16T12:51:00Z"}]
        wjsonl(c["pool"], ev)
    if meta_lang:
        mp = os.path.join(c["A"], "box_meta.jsonl")
        m = meta(c["A"], "b1", c["eid"])
        m["job_dir"] = m["job_dir"] + ".r1"
        m["kcfg"] = {k: dict(v, path=v["path"].replace(job_dir(c["A"], "b1"), m["job_dir"]), kicad_language=meta_lang)
                     for k, v in m["kcfg"].items()}
        wjsonl(mp, rjsonl(mp) + [m])


def c_l_redo_box_done(c):
    redo_b1(c, later_error="bench timeout after 900 s")


def c_l_redo_pool(c):
    redo_b1(c, later_error="bench timeout after 900 s", pool=True)


def c_l_redo_meta(c):
    redo_b1(c, meta_lang="de")


def c_l_redo_pool_first_unmatched(c):
    redo_b1(c, pool=True, pool_first_error="fixture: the first job's end records an error, its row none")


def c_l_row_no_pool_end(c):
    write_pool(c, no_end=[("A", "b3")])


def c_l_kind8_file(c):
    """L17 (coordinator 11-17): B's solo kind-8 reruns file at the set root (M26 U; J 18:37), written before valid.py."""
    wjsonl(os.path.join(c["B"], "kind8_reruns.jsonl"),
           [{"id": "b1", "arm": "B", "step": "drc", "where": "hard", "ok": True, "tries": 1}])


# CAP-L (RULES_GAPS 11-18 01:28; coordinator 01:3x-01:5x): wherever the judge compares DRC per-type counts for equality,
# every count of a type capped under X13.2 compares as "capped" (KiCad 9.0.8's multithreaded DRC overshoots a capped type
# by timing: H24 hole_clearance 244-252); a type below its limit compares by its exact number. 5.5b's places: a row's
# reference values against the pin's judged (1.8 / 5.5), the ref2_ values against the checker build's (1.5), and the
# register's sets folded (M45 / M48), in the form of J3's pins/pin_tool.py drc_compare_form (pin1 bc5523d).
def cap_drc(by, route, **kw):
    return dict(kw, ref_drc_by_type=by, ref_drc_route_by_type=route)


def cap_b1(c, pin, rows):
    """b1's pin judged DRC lists = pin (by, route); the rows' of each arm in `rows` {arm: (by, route)}."""
    edit_manifest(c, lambda man: man["boards"]["b1"]["judged"].update(cap_drc(*pin)))
    for s, v in rows.items():
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), on_id("b1", setk(**cap_drc(*v))))


def hole(n, route=None, clearance=None):
    by = {"error:hole_clearance": n} if clearance is None else {"error:clearance": clearance, "error:hole_clearance": n}
    rt = {} if route is None else ({"error:hole_clearance": route} if clearance is None
                                   else {"error:clearance": clearance, "error:hole_clearance": route})
    return by, rt


def c_cap_ref_equal(c):
    cap_b1(c, hole(244, 40, 1), {"A": hole(249, 42, 1), "B": hole(246, 41, 1), "RJ": hole(250, 44, 1)})


def c_cap_ref_below(c):
    p = ({"error:clearance": 250}, {"error:clearance": 0})
    cap_b1(c, p, {"A": ({"error:clearance": 251}, {"error:clearance": 0}), "B": p, "RJ": p})


def c_cap_ref_198(c):
    cap_b1(c, hole(199, None, 1), {"A": hole(198, None, 1), "B": hole(199, None, 1), "RJ": hole(199, None, 1)})


def c_cap_unstable(c):
    make_unstable(c, c3_line=C3_BOTH)

    def m(man):
        b = man["boards"]["b2"]
        b["judged"].update(cap_drc(*hole(244, 30)))
        b["checker"]["judged"].update(cap_drc(*hole(248, 30)))
    edit_manifest(c, m)
    by2, rt2 = hole(250, 33)
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), on_id("b2", setk(
            **cap_drc(*hole(244, 30)), ref2_ref_drc_by_type=by2, ref2_ref_drc_route_by_type=rt2)))


def c_cap_register(c):
    j0 = dict(REF["b2"], **cap_drc(*hole(244, 30, 35)))
    edit_manifest(c, lambda man: man["boards"]["b2"]["judged"].update(cap_drc(*hole(244, 30, 35))))
    for s in ("A", "B", "RJ"):
        edit_jsonl(os.path.join(c[s], "rows.jsonl"), on_id("b2", setk(**cap_drc(*hole(244, 30, 35)))))
    over = dict(j0, **cap_drc(*hole(249, 31, 35)))    # the builder's but for the overshoot: no set of its own
    below = dict(j0, **cap_drc(*hole(246, 32, 34)))   # clearance 34 against 35: a set
    below2 = dict(j0, **cap_drc(*hole(250, 30, 34)))  # that set but for the overshoot: folds into it
    reg_sets(c, [(TAG, "confirmed", {"b2": [reg_val(j0, "builder"), reg_val(over, "run 1"), reg_val(below, "run 2"),
                                            reg_val(below2, "run 3")]})], 1, [below], C3_ALL)


CASES = {
    "clean": None,
    "kind 7 row from the close step (missing board, counted, not a FAIL)": c_kind7,
    "kind 6 row (missing measure carried as a kind, counted, not a FAIL)": c_kind6,
    "5.3a gate's id-list sha256 differs": c_ids_sha,
    "5.3a a board with neither a row nor a kind-7 row": c_no_row,
    "5.3b a row with no ledger entry": c_no_ledger,
    "5.3c the arms' queue files differ": c_queues,
    "5.4a JUDGE_PACKS.md lists a dirty file the pack does not": c_packs_dirty,
    "5.4b code_dirty true on one row": c_code_dirty,
    "5.4c the read-out's l0_table.py is not the pack's": c_readout_file,
    "5.5a one job's config copy hash is not the template's": c_kcfg,
    "5.5b one row's vias_ref is not the pin's": c_vias_ref,
    "5.5c a pin check failed during the run": c_pin_check,
    "5.6a the on arm ran with an undeclared PCBR_ key": c_env_pcbr,
    "5.6b the switch recorded on the off arm": c_switch,
    "5.7a the sign-off read routes the run did not keep": c_copper,
    "5.7b rejudge of the base copper on a board that kept a candidate": c_rejudge_base,
    "5.8a a result row lacks the DRC split and carries no missing-measure kind": c_split,
    "5.8b fab_floor_error with no fail record": c_fab_error,
    "5.8 a fab_floor failure recorded in fail_bench (no fab output, no missing-measure kind)": c_fab_fail_bench,
    "5.8c evaluate_row returns None for c3": c_eval_none,
    "5.9 a backstop kind with no backstop flag": c_backstop,
    "5.9 a KiCad step started 4 times": c_tries,
    "5.11 t_det_s above the gate's cap": c_cap,
    # audit cases
    "V01 M02 AM:196 arm B's ledger is not closed (no CLOSED.json)": noop,
    "V02 M01 AM:182 arm B's pack differs from A's in an F8 file (signoff.py)": c_m01_signoff,
    "V03 M01 AM:182 arm B's pack differs only outside the F8 files (pipeline.py)": c_m01_non_f8,
    "V04 M01 AM:182 arm B's pack has another judge commit": c_m01_judge,
    "V05 M01 AM:182 the idea's look 1 ran a pack whose ingest.py differs": c_m01_look1,
    "V06 M01 AM:182 an F8 file differs under an F7 entry in JUDGE_PACKS.md": c_m01_f7,
    "V07 M15 AM:564 one job's kicad-cli sha256 is not JENV.json's": c_m15_kcli,
    "V08 M15 AM:564 one job has no run record": noop,
    "V09 M15 AM:564 one job of arm B ran with an extra argument": c_m15_argv_b,
    "V10 M15 AM:564 both arms ran an argument the gate does not state": c_m15_argv_gate,
    "V11 M15 AM:564 one job's exe sha256 differs": c_m15_exe,
    "V12 M62 AM:748 one run record carries a PCBR_ key no row and no gate declares": c_m62_record_key,
    "V13 M62 AM:748 PCBR_KICAD_JOBDIR points into another job's directory": c_m62_jobdir,
    "V14 M62 AM:748 PCBR_DATA differs between a board's two jobs": c_m62_data,
    "V15 M62 AM:748 a PCBR_TEST_ key declared and run on both arms": c_m62_test_key,
    "V16 M62 AM:748 rows record the path key PCBR_DATA, equal in both arms (not a FAIL)": c_m62_data_on_rows,
    "V17 M14 AM:264 a row with human_ref true": c_m14_human_ref,
    "V18 M14 AM:264 arm A declared and ran PCBR_HUMAN_REF": c_m14_human_key,
    "V19 M14 AM:264 arm B declared and ran a key of ingest.LEAK_KEYS": c_m14_leak_key,
    "V20 M14 AM:264 the read-out's ingest.py has no LEAK_KEYS list": c_m14_no_list,
    "V21 M14 AM:264 PCBR_HUMAN_REF on arm A, the gate prints set A apart (not a FAIL)": c_m14_apart,
    "V22 M14 final JM 5.1 the plan already ran on these boards (other set roots) and this run names no rerun_of": c_m14_second_run,
    "V23 M14 final JM 5.1 arm B's start is in neither plan register": c_m14_not_in_plan,
    "V24 M14 final JM 5.1 this run's starts name the earlier run's FAIL valid.json in rerun_of (not a FAIL)": c_m14_first_failed,
    "V25 M04 AM:224 the arms' set.json differ in threads": c_m04_threads,
    "V26 M04 AM:224 the bench timeout is not the gate's": c_m04_timeout,
    "V27 M04 AM:224 a board's two jobs ran on different workers": c_m04_slot,
    "V28 M04 AM:224 the first arm does not alternate by board": c_m04_not_alternating,
    "V29 M04 AM:224 arm B ran outside the shared pool": c_m04_own_run,
    "V30 M04 AM:224 the pool ledger's job order is not set.json's": c_m04_order,
    "V31 M36 AM:663 one job has no keep manifest": noop,
    "V32 M36 AM:663 a kept file is not the one its manifest lists": c_m36_changed,
    "V33 M36 AM:663 a keep manifest lacks the routes the sign-off read": c_m36_no_routes,
    "V34 M48 AM:691 an unstable board's rows carry only the first build": c_m48_none,
    "V35 M48 AM:691 an unstable board's rows lack the second fab_floor output": c_m48_no_fab2,
    "V36 M48 AM:691 both builds on the rows, evaluate_row reads both (not a FAIL)": c_m48_both,
    "V37 M48 AM:691 both builds on the rows, evaluate_row reads only the first": c_m48_eval_one,
    "V38 M51 AM:704 the rejudged copy is not entered in JUDGE_PACKS.md": c_m51_unregistered,
    "V39 M51 AM:704 the rejudged copy was entered after it started": c_m51_late,
    "V40 M51 AM:704 a second rejudged copy under the same set, pack, pin and environment": c_m51_second,
    "V41 M51 AM:704 the earlier copy failed validity (not a FAIL)": c_m51_first_failed,
    "V42 M52 AM:709 U9 a KiCad step failed after 1 attempt": c_m52_short,
    "V43 M52 AM:709 U9 fab_floor's 76 after fab_drc's 3 attempts (not a FAIL)": c_m52_fab76,
    "V44 M60 AM:740 a timeout row whose fail names the running KiCad step (not a FAIL)": c_m60_timeout,
    "V45 M63 AM:750 the kept candidate's board was the base board's: no kept_board.pcbr (not a FAIL)": noop,
    "V46 M61 AM:744 a missing-measure kind on a row with every measure": c_m61_kind6_full,
    "V47 M04 AM:224 5.9 the pool ledger in t2r_pool's form (no root on end events) with one error row": c_pool_t2r,
    "V48 M46 AM:314 U8 a board the pin job dropped has no row in either arm (not a FAIL)": noop,
    "V49 M48 AM:691 a board marked reference unstable, one build: no ref2_* on its rows (not a FAIL)": c_m48_one_build,
    "V50 M59/M65 AM:736/759 rows judged at register seq 1, where the run's pack is confirmed (not a FAIL)": c_reg_confirmed,
    "V51 M59/M65 AM:736/759 rows judged at register seq 1, where the run's pack was not yet confirmed": c_reg_not_yet,
    "V52 M59/M65 AM:736/759 a register exists and the rows record no seq": c_reg_no_seq,
    "V53 M59/M65 AM:736/759 a later confirmation (seq 2) marks b2 unstable; rows judged at seq 1 stand (not a FAIL)": c_reg_later,
    "V54 M59/M65 AM:736/759 rows record seq 2, the register has only seq 1": c_reg_future_seq,
    "V55 M15/M51 AM:564/704 one job of the rejudged copy has no run record": noop,
    "V56 M36/M51 AM:663/704 one job of the rejudged copy has no keep manifest": noop,
    "V57 M44 AM:288 the via_in_pad block fab_floor read declares another footprint than the pin": c_m44_fp,
    "V58 M44 AM:288 the block's switch is not the arm's declared PCBR_VIP": c_m44_switch,
    "V59 M44 AM:288 a labelled package is not a ref of the pin's fab_bga_regions": c_m44_package,
    "V60 M44 AM:288 a row with fab output carries no via_in_pad block": c_m44_none,
    "V61 RULES_GAPS 18:18 a row records no KiCad language": c_lang_missing,
    "V62 RULES_GAPS 18:23 the pinned template and the rows say Default (no language)": c_lang_default,
    "V63 RULES_GAPS 18:18 a row's KiCad language is not the pinned template's": c_lang_other,
    "V64 M01 AM:182 F8 (director 18:36) the arms' A3 trim fixture gives different STAT wl_nm": c_trim_arms,
    "V65 M01 AM:182 F8 (director 18:36) arm B has no A3 trim fixture record": c_trim_none,
    "V66 M01 AM:182 F8 (director 18:36) arm B's trim fixture differs between human mode and our mode": c_trim_modes,
    "V67 RULES_GAPS 18:18 / J 22:25 off the PC the pin, the rows and the config copies record no language (not a FAIL)": c_lang_off_pc,
    "V68 RULES_GAPS 18:18 / J 22:25 the pin and the rows record no language, the job's config copies name one (on the PC)": c_lang_null_on_pc,
    "V69 M15 c (22:55) a rejudge_cand copy: records at logs/<id>_<gen>.RUNARGS.json by RUN.json's picks (not a FAIL)": c_m15_cand,
    "V70 M15 c (22:55) a run record's id is not its board's": c_m15_rec_id,
    "V71 M15 c (22:55) a run record's pcbr sha256 is not set.json's": c_m15_rec_pcbr,
    "V72 M15 c (22:55) a run record's exe_index does not point at its exe": c_m15_exe_index,
    "V73 M52 U / RULES_GAPS 22:45 a hard-tier board's judge.json with passing steps and no fail_hard (not a FAIL)": c_hard_clean,
    "V74 M52 U / RULES_GAPS 22:45 a hard-tier board with a result has no judge.json": c_hard_no_json,
    "V75 M52 U / RULES_GAPS 22:45 a hard-tier board's judge.json cannot be read": c_hard_bad_json,
    "V76 M52 U / RULES_GAPS 22:45 judge.json's fail_hard: a hard-judge KiCad step failed after 1 attempt": c_hard_short,
    "V77 M52 U / RULES_GAPS 22:45 judge.json's fail_hard after 3 attempts, its step record failed 3 times (not a FAIL)": c_hard_three,
    "V78 M52 U / RULES_GAPS 22:45 judge.json's fail_hard names no failed step record": c_hard_no_step,
    "V79 M52 U / RULES_GAPS 22:45 judge.json has a failed hard step and no fail_hard": c_hard_no_fail,
    "V80 M52 U / RULES_GAPS 22:45 a hard-tier row with no result and no judge.json (the judge never ran; not a FAIL)": c_hard_no_result,
    "V81 RULES_GAPS 22:53 a board held for the director has no row in either arm (not a FAIL)": noop,
    "V82 RULES_GAPS 22:53 a board held for the director has a row": c_held_has_row,
    "V83 final JM 2.4 / 5.9 (coordinator 23:49) a KiCad step stopped at its 2nd attempt on a failed put-back (not a FAIL)": c_early_restore,
    "V84 final JM 2.4 / 5.9 (coordinator 23:49) a KiCad step failed after 2 attempts with no put-back failure": c_early_none,
    "V85 final JM 2.4 / 5.9 a KiCad step stopped at its 1st attempt on a changed input (not a FAIL)": c_early_input,
    "V86 M14 final JM 5.1 rerun_of names the earlier run's valid.json, whose verdict is PASS": c_m14_rerun_pass,
    "V87 M14 final JM 5.1 the plan file changed after the starts": c_m14_plan_changed,
    "V88 M14 final JM 5.1 arm B's set started again under the plan (a later start, not a resume, another run_id)": c_m14_restart_same_root,
    "V89 M14 final JM 5.1 arm B resumed (a later resume line with set.json's run_id; not a FAIL)": c_m14_resume,
    "V90 M14 final JM 5.1 the plan was not committed at arm A's start (plan_commit null)": c_m14_uncommitted,
    "V91 M14 final JM 5.1 arm A's own PLAN_RUNS.jsonl lacks its start": c_m14_no_own_copy,
    "V92 M14 final JM 5.1 the plan ran earlier on another board list (not a FAIL)": c_m14_other_boards,
    "V93 M14 final JM 5.1 a third run: two earlier runs failed, each start names the run before (not a FAIL)": c_m14_third_run,
    "V94 M14 final JM 5.1 rerun_of names a FAIL valid.json that checked other rows than the earlier run's": c_m14_foreign_valid,
    "V95 M14 final JM 5.1 the gate names no plan file": c_m14_no_plan,
    "V96 M04 final JM 5.6 the arms were started by two starts, two run_ids (not a FAIL)": c_m04_two_run_ids,
    "V97 final JM 2.4 / 5.9 stop_cause put_back_failed at the 2nd attempt, its after names no restore failure (not a FAIL)": c_sc_put_back,
    "V98 final JM 2.4 / 5.9 stop_cause no_rerun at the 1st attempt, after.inputs lists a changed project file": c_sc_no_rerun,
    "V99 final JM 2.4 / 5.9 stop_cause input_changed at the 1st attempt (not a FAIL)": c_sc_input,
    "V100 final JM 2.4 / 5.9 stop_cause process_ended at the 1st attempt": c_sc_process_ended,
    "V101 M01 F8 PIN_SCHEMA_AUDIT 7 (coordinator 01:15) the A3 record's human-mode run reports STAT mode ours": c_trim_not_human,
    "V102 M01 F8 PIN_SCHEMA_AUDIT 7 (coordinator 01:15) the A3 record's human mode changed nothing (STAT trim_changes 0)": c_trim_no_change,
    "V103 M01 F8 PIN_SCHEMA_AUDIT 7 (coordinator 01:15) rows at seq 1 read entry 1's A3 record; a later re-confirmation's differs (not a FAIL)": c_trim_seq1,
    "V104 M01 F8 PIN_SCHEMA_AUDIT 7 (coordinator 01:15) rows at seq 2 read the re-confirmation's A3 record, whose modes differ": c_trim_seq2,
    "V105 M01 F8 PIN_SCHEMA_AUDIT 7 (coordinator 01:15) there is no confirmation register, so no A3 record": noop,
    "V106 M14 R2-15 (J 01:32) the earlier failed run's lines are from before 01:27, each a run of its own; its valid.json covers both (not a FAIL)": c_rerun_old_lines,
    "V107 M14 R2-15 (J 01:32) arm B's start is not an arm of A's run (its own plan_run, arm_of null): two runs": c_arms_two_runs,
    "V108 M14 R2-15 (J 01:32) arm B's arm_of names another start than the run's first": c_arm_of_other,
    "V109 M14 R2-15 (J 01:32) the run's starts declare a third set dir the gate does not name": c_roots_third,
    "V110 M14 R2-15 (J 01:32) the arms' starts are from before 01:27 (no plan_run): each a run of its own": c_lines_old,
    "V111 M14 R2-15 (J 01:32) a rerun in the same set dirs (--restart) after the failed run there (not a FAIL)": c_rerun_same_dirs,
    "V112 M14 R2-15 (J 01:32) arm B's start does not carry the run's rerun_of": c_rerun_arm_lacks,
    "V113 final JM 2.4 / 5.9 R2-18/21 fab_drc failed 2 times in fab_floor's 1st attempt and once in its 2nd: one step, 3 starts (not a FAIL)": c_row_starts_three,
    "V114 final JM 2.4 / 5.9 R2-18/21 fab_drc once in each of fab_floor's 2 attempts, labelled row_starts_used: 2 starts": c_row_starts_two,
    "V115 M01 F8 R2-19 (b) the A3 record names no pcbr_sha256": c_trim_no_pcbr,
    "V116 M01 F8 R2-19 (b) the A3 record's pcbr_sha256 is not the arm's set.json pcbr_sha256": c_trim_other_pcbr,
    "V117 final JM 2.4 / 5.9 R2-21 S6's apply passed on its 2nd attempt, S6 repair 1's apply failed after 1 (no_rerun): two steps, the repair's short": c_repair_apply_short,
    "V118 final JM 2.4 / 5.9 R2-21 fab_drc 3 times in fab_floor's 1st attempt and once in its 2nd: one step started 4 times": c_row_starts_four,
    "V119 final JM 2.4 / 5.9 R2-21 follow-up (02:3x) call_id: ours strict_drc passed on its 2nd attempt, the human's failed after 1 (user_config_changed): the human's instance is short": c_cid_short,
    "V120 final JM 2.4 / 5.9 R2-21 follow-up (02:3x) call_id: strict_drc on ours and on the human's each passed on its 2nd attempt, 2 starts each (not a FAIL)": c_cid_two_each,
    "V121 final JM 2.4 / 5.9 R2-21 follow-up (02:3x) call_id: fab_drc once in each of fab_floor's 3 attempts, all with fab_floor's call_id: 3 starts (not a FAIL)": c_cid_fab_drc,
    "V122 final JM 2.4 / 5.9 R2-21 follow-up (02:3x) the pack's kicad_step writes call_id and one step record has none": c_cid_missing,
    "V123 final JM 2.4 / 5.9 R2-21 follow-up (02:3x) old records: the human's strict_drc failed after 1, ours passed after 2: not separable, listed (not a FAIL)": c_old_short,
    "V124 final JM 2.4 / 5.9 R2-21 follow-up (02:3x) old records: side_ref on ours and on the human's each passed on its 2nd attempt: not separable, listed (not a FAIL)": c_old_side_two_each,
    "V125 final JM 2.4 / 5.9 R2-21 follow-up (02:3x) old records of crashretry 8b5570a: the human's DRC and ours, both drc at S6, each 2 attempts: not separable, listed (not a FAIL)": c_old_drc_s6,
    "V126 final JM 2.4 / 5.9 R2-21 follow-up (02:3x) old records: judge_hard's DRC and a fromTo rerun, both drc at hard, each 2 attempts: not separable, listed (not a FAIL)": c_old_drc_hard,
    "V127 M01 F8 (coordinator 02:4x) the A3 record's fixture copper of this arm's run: board.pcbr is not the pinned sha256": c_fix_other_board,
    "V128 M01 F8 (coordinator 02:4x) the A3 record names no fixture copper for this arm's run": c_fix_none,
    "V129 M01 F8 (coordinator 02:4x) the A3 record's v7 run used other copper: detail.routes is not the pinned sha256": c_fix_v7_routes,
    "V130 M45/M48 (K, coordinator 12:2x) a confirmed register set of b2 at the rows' seq: the rows carry it in ref_register_sets and evaluate_row reads it (not a FAIL)": c_regset_ok,
    "V131 M45/M48 (K, coordinator 12:2x) the register holds a set of b2 at the rows' seq and the rows lack ref_register_sets": c_regset_missing,
    "V132 M45/M48 (K, coordinator 12:2x) the rows carry a set that only an entry not confirmed added": c_regset_unconfirmed,
    "V133 M45/M48 (K, coordinator 12:2x) the rows carry the register set and evaluate_row reads only the first build": c_regset_eval_one,
    "V134 M53 (K, coordinator 12:5x) a row with a result has no wl_ref_trim_kicad_mm": c_kicad_len_missing,
    "V135 M53 (K, coordinator 12:5x) a row's wl_ref_trim_kicad_mm is not the pin's": c_kicad_len_other,
    "V136 M48 (K, coordinator 12:5x) a row with a result has no ref_marks": c_marks_missing,
    "V137 M48 (K, coordinator 12:5x) a row's ref_marks are not the manifest board's": c_marks_other,
    "V138 M48/M59 (K, coordinator 12:5x) no register and a row records no pin_confirm_seq": c_noreg_seq_missing,
    "V139 M48/M59 (K, coordinator 12:5x) no register and the rows record pin_confirm_seq 2": c_noreg_seq_two,
    "V200 M04 (L) a one-arm table run in run_set's form: its own pool ledger, job order [set dir, id] (not a FAIL)": c_l_one_arm,
    "V201 M04 (L) one-arm run_set run: the pool ledger's starts are not set.json's job order": c_l_one_arm_order,
    "V202 M04 (L) one-arm run_set run: the pool ledger shows 2 workers, set.json 1": c_l_one_arm_workers,
    "V203 M04 (L) each arm run by its own run_set driver: two pool ledgers, each job order its own arm's": c_l_two_own_runs,
    "V204 M02 (L) v2 F9 a one-arm run stopped with b2 in flight and resumed: cause named, b2's partial dir aside and listed (not a FAIL)": c_l_resumed,
    "V205 M02 (L) v2 F9 arm B's run is VOID (VOID.json)": c_l_void,
    "V206 M02 (L) v2 F9 the resume line names no cause": c_l_resume_no_cause,
    "V207 M02 (L) v2 F9 the resumed driver ran other code (its run event's code_id differs)": c_l_resume_code_changed,
    "V208 M02 (L) v2 F9 b2 started again with no resume line listing its partial dir": c_l_started_twice_unlisted,
    "V209 M02 (L) the ledger holds a line without an id (a run stop line; not a FAIL)": c_l_ledger_no_id,
    "V210 M05 (L) rule 6 a job's run record has no foreign_load": c_l_no_mark,
    "V211 M05 (L) rule 6 a sample during the job broke a guard, the run record says foreign_load false": c_l_broken_unmarked,
    "V212 M05 (L) rule 6 a sample during the job broke a guard, marked foreign_load true (not a FAIL)": c_l_broken_marked,
    "V213 M05 (L) rule 6 a job started while its pre-start sample was broken": c_l_started_loud,
    "V214 M05 (L) rule 6 a job ran 58 minutes with no in-job sample (no monitor)": c_l_no_monitor,
    "V215 F9 (L) the shared pool resumed: B's b2 partner rerun then A's b2 from fresh, back to back on one worker (not a FAIL; the partner rerun listed)": c_l_pool_resumed,
    "V216 F9 (L) the resumed pair is not back to back: A's b3 ran on the worker between the partner rerun and A's b2": c_l_pool_resumed_gap,
    "V217 F9 (L) the resumed pair ran on two workers": c_l_pool_resumed_slots,
    "V218 F9 (L) the resumed pair in the wrong arm order (A's b2 before B's partner rerun)": c_l_pool_resumed_swapped,
    "V219 F9 (L) after the resume b3's jobs started before the resumed b2 pair (not the job order)": c_l_pool_resumed_late,
    "V220 F9 (L) A's b2 started again, its partial dir listed under B's root only": c_l_pool_resumed_wrong_root,
    "V221 F9 (L) the resumed pair's partner rerun ended without a row (not a FAIL; listed)": c_l_pool_resumed_abort,
    "V222 JM:330 (L) A's b1 has a later row (code_dirty) whose ledger entry names why: the first row is read (not a FAIL; listed)": c_l_later_row,
    "V223 JM:330 (L) A's b1 has a later row whose ledger entry names no why": c_l_later_row_no_why,
    "V224 JM:330 (L) A's b1's first row has code_dirty, its later row (with why) not: the first is read": c_l_first_row_dirty,
    "V225 JM:330 (L, scan 39) A's b1 run again, its later row an error row: 5.9 pairs the first row with the first box_done entry": c_l_redo_box_done,
    "V226 JM:330 (L, scan 39) the same with the later job in the pool ledger: 5.9 pairs the first row with the first pool end": c_l_redo_pool,
    "V227 JM:330 (L, scan 39) A's b1 run again with its own job dir and config copies in another language: box_meta's first job is the first row's": c_l_redo_meta,
    "V228 JM:330 (L, scan 39) A's b1's first pool end records an error, its first row none (the later end matches the row)": c_l_redo_pool_first_unmatched,
    "V229 JM:330 (L, scan 39) A's b3 has a row and no end in the pool ledger": c_l_row_no_pool_end,
    "V230 M26 U (L17) arm B has a kind8_reruns.jsonl (not a FAIL)": c_l_kind8_file,
    "V300 CAP-L (RULES_GAPS 11-18 01:28) b1's hole_clearance capped: pin 244, rows 249 / 246 / 250, route counts overshooting too (not a FAIL)": c_cap_ref_equal,
    "V301 CAP-L unstable b2's hole_clearance capped: the checker build 248, the rows' ref2_ 250 (not a FAIL)": c_cap_unstable,
    "V302 CAP-L b1's clearance 250 in the pin (limit 499, below it), a row's 251": c_cap_ref_below,
    "V303 CAP-L b1's hole_clearance 199 in the pin (capped), a row's 198 (not capped)": c_cap_ref_198,
    "V304 CAP-L the register adds b2 sets that differ from the builder's, or from each other, only by a capped overshoot, and one with clearance 34 against 35: the rows carry that one set (not a FAIL)": c_cap_register,
    "V310 乙-7 user ruling 11-20: both arms declare PCBR_VIP=nofit, every via_in_pad block has switch on, mode nofit (not a FAIL)": c_vip_nofit,
    "V311 乙-7 user ruling 11-20: PCBR_VIP=nofit declared, one row's via_in_pad block has no mode": c_vip_nofit_no_mode,
}
BUILD_OPTS = {
    "V01 M02 AM:196 arm B's ledger is not closed (no CLOSED.json)": {"open": ["B"]},
    "V08 M15 AM:564 one job has no run record": {"no_runargs": [["A", "b2"]]},
    "V31 M36 AM:663 one job has no keep manifest": {"no_keep": [["B", "b3"]]},
    "V45 M63 AM:750 the kept candidate's board was the base board's: no kept_board.pcbr (not a FAIL)": {"no_kept_board": ["B"]},
    "V48 M46 AM:314 U8 a board the pin job dropped has no row in either arm (not a FAIL)": {"pin_dropped": ["b3"]},
    "V55 M15/M51 AM:564/704 one job of the rejudged copy has no run record": {"no_runargs": [["RJ", "b1"]]},
    "V56 M36/M51 AM:663/704 one job of the rejudged copy has no keep manifest": {"no_keep": [["RJ", "b2"]]},
    "V105 M01 F8 PIN_SCHEMA_AUDIT 7 (coordinator 01:15) there is no confirmation register, so no A3 record": {"no_register": True},
    "V138 M48/M59 (K, coordinator 12:5x) no register and a row records no pin_confirm_seq": {"no_register": True},
    "V139 M48/M59 (K, coordinator 12:5x) no register and the rows record pin_confirm_seq 2": {"no_register": True},
    "V81 RULES_GAPS 22:53 a board held for the director has no row in either arm (not a FAIL)": {"pin_held": ["b3"]},
}


def main(argv):
    work = argv[argv.index("--work") + 1] if "--work" in argv else tempfile.mkdtemp(prefix="fx_valid_")
    os.makedirs(work, exist_ok=True)
    import valid
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    res = []
    if set(CASES) != set(exp["cases"]):
        res.append(("case list", False, sorted(set(CASES) ^ set(exp["cases"])), []))
    outs = {}
    for k, (name, fn) in enumerate(CASES.items()):
        w = os.path.join(work, "c%02d" % k)
        if os.path.exists(w):
            raise SystemExit("exists " + w + " (give a new --work)")
        c = build(w, BUILD_OPTS.get(name))
        if fn:
            fn(c)
        finish(c, BUILD_OPTS.get(name))
        out = os.path.join(w, "valid.json")
        rc = valid.main(["--gate", c["gate"], "--json", out])
        v = rjson(out)
        got_fail = sorted(k2 for k2, x in v["checks"].items() if not x["ok"])
        want = exp["cases"].get(name, {})
        # R2-21 follow-up (02:3x): the rows listed "old record: instances not separable" (none unless the case says)
        ns = v.get("not_separable", [])
        # L (11-17, JM:330 and the pool's resume, coordinator 13:1x): the later rows and the partner reruns listed
        lists = {k: v.get(k, []) for k in ("later_rows", "partner_reruns")}
        ok = (v["verdict"] == want.get("verdict") and got_fail == sorted(want.get("fail", []))
              and rc == exp["exit_codes"][v["verdict"]] and ns == want.get("not_separable", [])
              and all(lists[k] == want.get(k, []) for k in lists))
        got_v = {"verdict": v["verdict"], "fail": got_fail, "rc": rc, "not_separable": ns}
        got_v.update({k: x for k, x in lists.items() if x or want.get(k)})
        res.append((name, ok, got_v, want))
        if not ok:
            for k2 in got_fail:
                print("   %s: %s" % (k2, v["checks"][k2]["problems"][:3]))
        outs[name] = (c, out)
    c, out = outs["clean"]
    reads = [os.path.join(c[s], "rows.jsonl") for s in ("A", "B", "RJ")]
    er = exp["readout"]
    other = os.path.join(c["w"], "other_rows.jsonl")
    shutil.copyfile(reads[0], other)
    got = {"R1 PASS file, every rows file read is covered": valid.readout_check(out, reads)[0],
           "R2 a rows file the checker did not cover": valid.readout_check(out, reads + [other])[0],
           "R3 the checker's file says FAIL": valid.readout_check(outs["5.4b code_dirty true on one row"][1], [
               os.path.join(outs["5.4b code_dirty true on one row"][0][s], "rows.jsonl") for s in ("A", "B", "RJ")])[0]}
    with open(reads[1], "a", encoding="utf-8", newline="\n") as f:
        f.write("\n")
    got["R4 a covered rows file changed after the check"] = valid.readout_check(out, reads)[0]
    # L17 (coordinator 11-17; JM:319, JM 5.1): the hard-tier judge.json files and each arm's kind8_reruns.jsonl are among
    # the inputs (sha256; a kind8_reruns.jsonl that does not exist recorded "absent"); one written after the check FAILs
    k8 = os.path.join(c["B"], "kind8_reruns.jsonl")
    got["R6 (L17) arm B has no kind8_reruns.jsonl and the checker recorded it absent: the read-out may read it"] = \
        valid.readout_check(out, [k8])[0]
    got["R10 (L17) the inputs record the missing kind8_reruns.jsonl as \"absent\""] = \
        (rjson(out).get("inputs") or {}).get(valid.norm(k8)) == "absent"
    wjsonl(k8, [{"id": "b1", "arm": "B", "step": "drc", "where": "hard", "ok": True, "tries": 1}])
    got["R8 (L17) kind8_reruns.jsonl written after the check (recorded absent)"] = valid.readout_check(out, [k8])[0]
    hc, hout = outs["V73 M52 U / RULES_GAPS 22:45 a hard-tier board's judge.json with passing steps and no fail_hard (not a FAIL)"]
    jp = os.path.join(hc["B"], "judge", "b1", "judge.json")
    got["R5 (L17) a hard-tier board's judge.json is among the checker's inputs"] = valid.readout_check(hout, [jp])[0]
    kc, kout = outs["V230 M26 U (L17) arm B has a kind8_reruns.jsonl (not a FAIL)"]
    got["R7 (L17) arm B's kind8_reruns.jsonl present at the check is covered"] = \
        valid.readout_check(kout, [os.path.join(kc["B"], "kind8_reruns.jsonl")])[0]
    with open(jp, "a", encoding="utf-8", newline="\n") as f:
        f.write("\n")
    got["R9 (L17) a covered judge.json changed after the check"] = valid.readout_check(hout, [jp])[0]
    for name, want in er.items():
        res.append((name, got.get(name) == want, got.get(name), want))
    bad = [r for r in res if not r[1]]
    for name, ok, g, wnt in res:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (g, wnt)))
    print("FX-VALID %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(res), len(bad), work))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-VALID FAIL: %r" % (ex,))
        sys.exit(1)
