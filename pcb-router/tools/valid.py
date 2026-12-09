"""valid.py: the validity checker (JUDGE_MERGED.md §5, frozen 11-16 13:57; Part 5 wins). Owner G.

It decides whether a set of rows may be read at all, before the read-out. One verdict: every check printed below is
part of PASS. It exits 1 on FAIL and 0 on PASS, and writes a JSON with each check's result and the sha256 of every
input it covered (5.1). The read-out calls `readout_check(json, the files it reads)` and prints no verdict line when
that says no. Its fixture is tools/fixtures/valid/ (5.2).

  venv python -B -I tools/valid.py --gate GATE.json --json OUT.json

GATE.json (what the gate text states; paths absolute):
  {"gate": name, "judge_packs": R\\design\\JUDGE_PACKS.md, "frozen_v2": true, "fab_floor_version": 7,
   "environment_id": sha256 of JENV.json, "pin": {"id", "manifest": REF_PIN_<id>.json, "manifest_sha256"},
   "readout_code": the judge pack dir whose files the read-out uses, "judge_extras": bool, "caps": {row path: cap},
   "sets": {arm: {"dir", "pack": tag, "queue_sha256", "ids_sha256", "env_pcbr": {every PCBR_ key set},
                  "set_env": set.json's env, "switch": {row path: value}}},
   "comparisons": [{"arms": [arm, arm], "drops": [ids]}],
   "rejudged": [{"dir", "primary": arm, "pack": tag, "fab_floor_version": 7}]}
A row path is dotted ("f.band2"); a missing path reads as None. ids_sha256 = sha256 of the queue's ids in queue order,
each followed by "\\n" (`ids_sha256` below); the ids are the queue file's boards after set.json's layers / only /
only_file / limit, as run_set.load_queue and bench.load_boards take them.

What it reads. A set dir (run_set's layout, also the shared pool's): set.json (queue, queue_sha256, code, env,
env_pcbr, pcbr_sha256, environment_id, pin {id, manifest_sha256}), JENV.json, rows.jsonl, box_done_*.jsonl (the
ledger), box_meta.jsonl (the job ledger: environment_id, kcfg {copy: {path, listing_sha256}}, pin_check {ok}),
boards/<id>/ (the kept copper), and set.json "pool": {"ledger": LEDGER.jsonl} when a pool ran it. A rejudged copy:
RUN.json (set, code, environment_id, pin), JENV.json, runs.jsonl (its jobs, as box_meta), rows.jsonl, DONE.json. The
pack: <code>\\PACKAGE.json. The read-out's code: bench.evaluate_row / stale_rows / human_stats and FAB_TYPES (parsed
from harness\\evaluate.py, not imported). The row of an id is its FIRST in rows.jsonl (JM:330; bench.load_rows), and
each row is paired with the entries of the run that wrote it: the k-th row of an id with its k-th box_done entry and
k-th box_meta line, the first row with the set's first pool end event of that id (L, 11-17, J's scan 39; no entry to
pair with is a FAIL). The read-out's other files are among the inputs too (L17, 11-17, JM:319): each hard-tier row's
judge.json (a row with a result, where it exists) and each arm's kind8_reruns.jsonl, recorded "absent" when it does
not exist. The order is set closed -> kind8 reruns -> valid.py -> read-out: a kind8_reruns.jsonl written after
valid.py makes readout_check FAIL.

Checks (each FAILs on any problem):
  5.1p  one plan gives one run (AUDIT_MERGED M14, final JM 5.1): run_set's plan register as built (the gate's
        "plan_runs", the machine's PLAN_RUNS.jsonl, and each set's own <set>/PLAN_RUNS.jsonl; 01:27 form with run_roots,
        plan_run, arm_of): each set's start (set.json's run_id) names the gate's plan file by sha256 and its plan was
        committed, its later lines resume it; the arms' starts are one run (one plan_run, one first start, the others
        its arms, run_roots = the gate's dirs); an earlier run of the plan on the same board list (another plan_run)
        makes this run "unplanned, not judged" unless every start names, in rerun_of, a FAIL valid.json of that run
  5.3a  each set: the queue file's sha256 = set.json's = the gate's; the id list's sha256 = the gate's; the ids with a
        row = the list less the boards the pin job dropped (manifest header "dropped", M46 U), which have no row (an
        extra id, a board with neither a row nor a kind-7 row, or a row of a pin-dropped board is a FAIL)
  5.3b  each set: rows agree with the ledger: an id has as many rows as ledger entries, in order, with the same error
        state (each earlier row matches a rerun entry); a kind-7 row ("missing board") has no ledger entry and is the
        id's only row; every ledger id has a row. JM:330 (L, 11-17, coordinator 13:1x; F7: the checker read the last
        row): where an id has more than one row the first is the row every check reads; each later row's ledger entry
        names why it was started ("why"); the later rows are listed (valid.json later_rows)
  5.3c  each comparison: the same id set after the drops, the same queue sha256
  5.3d  each set: its ledger is closed: CLOSED.json, written by the close step only when the resume has nothing left
        to start (AUDIT_MERGED M02, user's choice 11-16 17:46 "resume", K_B.md:39 F9: "the read-out and valid.py
        refuse a set whose ledger is not closed"); and (L, M02, v2 F9 / final JM 5.3, from the ledger and the run
        records alone): no VOID.json; the arm's driver starts (pool ledger "run" events) carry one code_id; every driver
        start after the first follows a resume line naming its cause and stop marker; a job started again is listed in
        a resume line's partials (under its own set root when the partial names one), its dir kept. Ledger lines
        without an id (run stop, resume, void) are not jobs
  5.4a  each set and rejudged copy: PACKAGE.json's tag = the gate's; JUDGE_PACKS.md's line for it has the pack's router
        commit, judge commit and dirty files; frozen_v2: built by pack_commit.py, no dirty file, judge from git archive,
        fab_floor 7; every row's code_git / judge_git are the pack's; every row's fab_floor_version is the gate's
  5.4b  code_dirty is false on every row; pcbr_sha256 is set.json's on every row of a set
  5.4c  the read-out's bench.py, signoff.py, evaluate.py, fab_floor.py, l0_table.py have the sha256 that its pack's
        PACKAGE.json lists, and that pack is one the sets cite
  5.4d  one judge pack (F8, AUDIT_MERGED M01): the arms' packs and the packs of the idea's earlier looks (gate
        "idea_looks" [{look, pack, code}]) have one judge commit, and the F8 files byte-equal, or a differing file is
        covered by an F7 entry of JUDGE_PACKS.md ("F7 fixes": its files, its two router commits, both versions reported
        in); a Q2 PASS is not read here (no record form), so it does not cover a difference. Each arm's A3 trim
        fixture (the confirmation register's entries[k].preflight.trim of the arm's pack at the rows' pin_confirm_seq,
        PIN_SCHEMA_AUDIT.md 7, coordinator 01:15; director 18:36): one STAT wl_nm in human mode and our mode, human
        mode ran (STAT mode human) and trimmed (trim_changes >= 1), with the arm's pcbr (pcbr_sha256), on the pinned
        copper in every run of the record (fixture, packs.pack.fixture, packs.v7.fixture = pin1 8058acf's sha256;
        coordinator 02:4x), the same wl_nm in both arms
  5.5a  JENV.json exists; set.json's (RUN.json's) environment id = its sha256 = the gate's; the pin id and manifest
        sha256 = the gate's (and the manifest's own sha256); every job has the environment id and config copies whose
        listing hash is JENV.json's template's; every row's job is in the job ledger
  5.5b  each row with a result: the seven reference values = the pin's for that board; wl_ref_trim_src is
        "pcbr-opt-human" or "empty"; wl_ref_trim_kicad_mm present and = the pin's judged value, ref_marks present and =
        the pin board's marks (M53 / M48, K, coordinator 12:5x). On a board the pin marks "reference unstable" (AUDIT_MERGED M48): the row holds
        ref2_<key> = the pin's checker.judged for every key, and fab_floor_build2 / fab_floor_by_type_build2; the
        pack's evaluate_row gives, for c2, c3 and all4, the stricter of its verdicts on build 1 alone and on build 2
        alone (a black-box test that it read both). "reference unstable, one build" needs one build. Every row with a
        result: ref_register_sets (absent: none) = the confirmation register's value sets of the board at the row's
        pin_confirm_seq, other than the two builds' (K, coordinator 12:2x; M45 / M48); on a board with such sets the
        black box adds each set alone (with build 1's fab output)
  5.5c  no job and no row records a failed pin check, and every job records one
  5.5d  every job records the kicad-cli binary's sha256 and version line (job ledger "kicad_cli" {sha256, version}),
        equal to JENV.json's kicad.cli_sha256 / cli_version (AUDIT_MERGED M15, J_A.md:258)
  5.5e  the confirmation register's state at the look's start (coordinator 18:25; M59, M65; PIN_SCHEMA_AUDIT.md 4.):
        where REF_PIN_<pin id>.confirm.json exists, every row records pin_confirm_seq (J 18:37), one per set, not beyond
        the last entry, and a run whose pack did not build the pin is confirmed for the pin's set among entries 1..seq;
        a pin built by another pack with no register is a FAIL; with no register every row but kind 7 records
        pin_confirm_seq 0 (K, coordinator 12:5x)
  5.5f  the KiCad language (RULES_GAPS 18:18, 18:23; J 22:25): every row but kind 7 records kicad_language, equal to
        the pin manifest's built.kicad_language and to every config copy record of its job (job ledger kcfg
        {copy: {..., kicad_language}}); a language is not empty and not "Default"; off the PC all are null
  5.6a  each arm: set.json's env_pcbr, every row's run_env_pcbr and every job's run record = the gate's PCBR_ keys,
        whole (per-job keys and the path keys PCBR_DATA / PCBR_EXE / PCBR_BOX / PCBR_VENV aside); PCBR_KICAD_JOBDIR
        set on every job (a rejudged copy's too) and inside that job's directory (job ledger job_dir); the path keys
        and PCBR_KICAD_LOCK equal across the arms on each board both ran (run records and rows); no PCBR_TEST_ key
        anywhere on a scored run (AUDIT_MERGED M62, K_B.md:245, J_B.md:195)
  5.6b  each arm: set.json's env = the gate's; each row with a result: the switch paths = the gate's, on this arm
  5.6c  every job (the job ledger's and every row's but kind 7's; a rejudged copy's too) has its run record: an arm's
        boards/<id>/RUNARGS.json, a rejudged copy's <copy>/logs/<id>.RUNARGS.json, or <id>_<gen>.RUNARGS.json by
        RUN.json "picks" (J's form, coordinator 22:55: argv, cmd, cwd, launcher, env_prefix, exe_index, exe / script /
        pcbr {path, sha256}, env, id, slot, timeout_s, job_dir, kcfg, environment_id). The record is its job's: id
        (and gen), argv[exe_index] = exe.path after env_prefix, environment id, job_dir and (arms) the kcfg copies'
        paths = the job ledger's, pcbr sha256 = set.json's (timeout_s is 5.6f's, the copies' hashes 5.5a's). The
        argument lines read from argv[exe_index:], after the board id (and a rejudge_cand job's gen), the paths and
        the arm's declared switch arguments (gate "argv_switch") are taken out, are equal between jobs and arms and to the gate's "argv"; the exe sha256 values are equal, and
        the gate's "exe_sha256" (AUDIT_MERGED M15, K_A.md:145)
  5.6e  no human-informed counted row (AUDIT_MERGED M14, AM:264): unless the gate prints the set apart
        ("human_informed": true; a rejudged copy goes with its primary), every row but kind 7 records human_ref false,
        and no row, set.json or run record sets PCBR_HUMAN_REF, PCBR_ROLE_HUMAN or a key of the read-out code's
        ingest.py LEAK_KEYS (read by ast; no closed list is a FAIL)
  5.6f  how the arms run (AUDIT_MERGED M04, AM:224): the arms' set.json agree in threads, workers, limits, both
        timeouts, from_stage, redo and the memory caps (not run_id: two starts, two run_ids; the one run is the shared
        pool here and the plan's starts in 5.1p); the bench timeout is the gate's "timeout"; every arm ran
        in one shared pool (set.json pool {ledger, workers, job_order}, the same in every arm); the job order lists
        every job once, a board's two jobs back to back with the first arm alternating by board (or equals the gate's
        "job_order"); the pool ledger's first starts follow that order, a board's two jobs on one worker back to back,
        no more workers than set.json's. run_set's own pool (L, M04; set.json pool {ledger <set>/POOL_LEDGER.jsonl,
        workers, job_order [[set dir, id]], driver "run_set"}) is read the same way, an entry's set dir standing for its
        arm; a one-arm run (a table) has one job per board, so nothing is paired or alternated. Two arms run by two
        run_set drivers have two ledgers and fail. The shared pool's resume (L, v2 F9, coordinator 11-17 13:1x: B):
        after each resume event the starts follow the job order; each resumed pair it names has its two jobs (a
        partner rerun, root its own dir under <set>/resume/ with set_root and partner, or a job from fresh) in the
        board's arm order on one worker back to back; the partner reruns are listed (valid.json partner_reruns)
  5.6q  foreign load (L, M05; final RUN_RECORDS rule 6 lines 1-4): every arm job's run record has foreign_load and
        foreign {log, every_s, window_s, pre, samples, broken}; the job's last pre-start sample (FOREIGN.log phase
        "pre", before its start in the pool ledger) is quiet; its in-job samples (phase "run") leave no gap above
        FOREIGN_GAP_S between its start and end; foreign_load / samples / broken equal what they show
  5.7a  each row with a result: the sha256 of the routes and board file the sign-off read (signoff_routes_sha256,
        signoff_board_pcbr_sha256) = those of the files the run kept: kept.routes and kept_board.pcbr (board.pcbr when
        the candidate's board was the same) where a candidate was kept, else opt.routes and board.pcbr
  5.7b  each rejudged copy: DONE.json; RUN.json's set is the primary; its ids = the primary's ids with a result; no
        error row, no skipped row; one fab_floor version, the expected one; each row judged the primary's kept files
        (the 5.7a test against the primary's board dir) and its unconnected, vias, wl_exact_mm = the primary row's
  5.7c  keep manifests (AUDIT_MERGED M36, K_B.md:304; form J 18:37): every job (a rejudged copy's too) has
        boards/<id>/KEEP.json {job, files: [{path, sha256, size}]}; each file's blob <set>/store/<sha256> has that
        sha256 and size; a copy left in the job's directory is that file; a job lists its run record, and an arm's
        job with a result the routes and board the sign-off read (5.7a's files) and pipeline.json
  5.7d  a rejudged copy is made once (AUDIT_MERGED M51, J_A.md:171): JUDGE_PACKS.md's "Rejudged copies" table enters it
        once (rejudged copy, primary set, pack, pin, environment id, entered utc, validity), with the copy's primary,
        pack, pin and environment, before RUN.json's "started"; an earlier copy under the same four that did not fail
        validity makes this one a second copy
  5.8a  each row with a result and no fail record holds the measures (MEASURE_KEYS and the four FAB_TYPES), else it
        carries "missing measure"; under fab_floor 7: fab_inputs "landing", router_contract_checked true,
        router_contract_violations a number, and bench.stale_rows lists nothing (kind-6 rows aside)
  5.8b  no fab_floor_error (and with judge extras no judge_x_error, c2_strict_error, integrity_error) unless the
        row's fail record names that step
  5.8c  evaluate_row raises on no row and returns c1, c2, c3, c5, all4 as booleans on every row
  5.8d  via in pad (AUDIT_MERGED M44, AM:288; PIN_SCHEMA_AUDIT.md 3.1): a row with fab output carries the via_in_pad
        block fab_floor read (row fab_floor.via_in_pad {fp_field, board_setup, switch, labelled_packages}, assumed);
        fp_field and board_setup = the pin's report_blocks.via_in_pad_decl; switch = the arm's declared PCBR_VIP (None
        when none; PCBR_VIP=nofit: switch on with mode "nofit"); every labelled package is a ref of the pin's
        fab_bga_regions
  5.9   every row has kinds (known names) and both KiCad step lists; kinds agree with crash, bench_timed_out, the
        backstop flags, integrity_ok, error and the fail record; a KiCad fail record names a failed step record; no
        step instance (step, where, call_id) started more than 3 times; no step ended failed after fewer than 3
        attempts (AUDIT_MERGED M52 U, user's choice 17:46 item 9; fab_floor's rc 76 after its fab_drc failed 3 times is
        not short). A pack whose kicad_step.py writes call_id needs call_id on every step record. Old records (no
        call_id) on a key two runs in one row write (NOT_SEPARABLE_OLD, two or more records) are listed in the JSON's
        not_separable ("old record: instances not separable") and not counted (R2-21 follow-up, coordinator 02:3x).
        Per arm the failure rows = the ledger's (and the pool ledger's; an end event without root takes the root of
        its start event, as t2r_pool writes them)
  5.11  each row with a result: every gate cap holds (a missing capped value is a FAIL)
5.10 (drops) is a read-out line, not a check here.
"""
import argparse
import ast
import glob
import hashlib
import importlib.util
import json
import os
import sys
import time

CHECKS = ("5.1p", "5.3a", "5.3b", "5.3c", "5.3d", "5.4a", "5.4b", "5.4c", "5.4d", "5.5a", "5.5b", "5.5c", "5.5d", "5.5e", "5.5f", "5.6a", "5.6b", "5.6c", "5.6e", "5.6f", "5.6q", "5.7a", "5.7b", "5.7c", "5.7d",
          "5.8a", "5.8b", "5.8c", "5.8d", "5.9", "5.11")
KINDS = ("crash", "error", "timeout", "backstop", "integrity reject", "missing measure", "missing board")
NO_RESULT = frozenset(("crash", "error", "timeout", "missing board"))
REF_KEYS = ("vias_ref", "wl_ref_mm", "wl_ref_trim_mm", "wl_ref_trim_src", "ref_unconnected", "ref_drc_by_type",
            "ref_drc_route_by_type")
TRIM_SRC = ("pcbr-opt-human", "empty")
# the pin's nine judged keys (pins\pin_tool.py JUDGED_KEYS; a register value set on a row carries these, ref_register_sets)
JUDGED9 = ("vias_ref", "wl_ref_mm", "wl_ref_trim_mm", "wl_ref_trim_src", "ref_unconnected", "ref_drc_by_type",
           "ref_drc_route_by_type", "ref_drc_capped_types", "wl_ref_trim_kicad_mm")
# the judged measures of a row with a result (router bench.py MEASURE_KEYS, the same list; X7.1, X14.1 kind 6)
MEASURE_KEYS = ("unconnected", "vias", "wl_exact_mm", "time_s", "vias_ref", "wl_ref_trim_mm", "drc_by_type",
                "drc_route_by_type", "ref_drc_by_type", "ref_drc_route_by_type", "router_contract_violations")
OWN_NUMBERS = ("unconnected", "vias", "wl_exact_mm")
READOUT_FILES = ("router/py/bench.py", "router/py/signoff.py", "harness/evaluate.py", "tools/fab_floor.py",
                 "tools/l0_table.py")
ERROR_STEPS = {"fab_floor_error": ("fab_floor", "fab_drc"), "judge_x_error": ("strict_drc", "side_ref", "place", "zone_export"),
               "c2_strict_error": ("strict_drc", "side_ref"), "integrity_error": ("place",)}
KICAD_PROCS = ("kicad-python", "kicad-cli")
# F8 (AUDIT_MERGED M01, AM:182): the router files a judging step loads; "the pcbr binary's opt trim" read as its source
# file router/rs/src/opt/trim.rs (J2's reading, approved 18:36)
F8_FILES = ("router/py/bench.py", "router/py/signoff.py", "router/py/ingest.py", "router/py/kicad_step.py",
            "router/py/pcbr_io.py", "router/rs/src/opt/trim.rs")
PER_JOB_KEYS = ("PCBR_KICAD_LOCK", "PCBR_KICAD_JOBDIR")
# A3's trim fixture copper as the pin tool pins it (judge repo pin1 8058acf, pins/pin_tool.py PREFLIGHT_TRIM_SHA256; J3's
# build log line 17; coordinator 02:4x), in the form preflight_trim records it ({file: sha256}, run.fixture)
TRIM_FIXTURE_SHA256 = {"board.pcbr": "014903e4cf50fc6797471f08f18beda4c002853a3f6673544f6145c4abf8057f",
                       "detail.routes": "13f9d7c590c8902e4781d8a8d0d4546433cd8daf3c67ebf0278a6116cdb63f62"}
# M04 (AM:224): what the two arms' set.json agree in (threads, workers, stage limits, both timeouts, from_stage, redo,
# the memory caps; final JM 5.6). Not run_id: the arms are two starts with two run_ids (J's build log, "Field names for
# J2" 2); the one run is the shared pool (5.6f) and the plan's starts (5.1p)
RUN_SAME = ("threads", "workers", "limits", "timeout", "timeout_hard", "from_stage", "redo", "mem_hard_gb", "mem_pw_gb",
            "mem_frac", "mem_action")
# path-valued PCBR_ keys: recorded, out of the gate comparison (JUDGE_MERGED 5.6 as AUDIT_MERGED M62 adds, J_B.md:195)
PATH_KEYS = ("PCBR_DATA", "PCBR_EXE", "PCBR_BOX", "PCBR_VENV")
MAX_STARTS = 3
# M05 (L; RUN_RECORDS rule 6 line 4): the longest time a job may run without an in-job sample: the monitor's 60 s period,
# its 5 s window, and 25 s for a loaded machine
FOREIGN_GAP_S = 90
# L17 (coordinator 11-17; JM:319): an arm's solo kind-8 reruns file at the set root (M26 U; J 18:37), read by the
# read-out; when it does not exist its inputs entry is ABSENT, and one there at the read-out FAILs (written after)
KIND8 = "kind8_reruns.jsonl"
ABSENT = "absent"


def tsec(t):
    """A ledger / FOREIGN.log time ("%Y-%m-%dT%H:%M:%S", optional fraction and Z) -> UTC seconds."""
    import calendar
    return calendar.timegm(time.strptime(str(t)[:19], "%Y-%m-%dT%H:%M:%S"))


def norm(p):
    return os.path.normcase(os.path.abspath(p))


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def ids_sha256(ids):
    return hashlib.sha256("".join(i + "\n" for i in ids).encode("utf-8")).hexdigest()


def get_path(r, dotted):
    cur = r
    for k in dotted.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


def kinds(r):
    k = r.get("kinds")
    return list(k) if isinstance(k, list) else []


def fails(r):
    """The row's fail records: the pipeline's `fail` and the bench's `fail_bench` (crash retry patch 03; JUDGE_MERGED
    2.5, 2.6)."""
    out = []
    for key in ("fail", "fail_bench"):
        f = r.get(key)
        if f:
            out += [x for x in (f if isinstance(f, list) else [f]) if isinstance(x, dict)]
    return out


def kind7(r):
    return "missing board" in kinds(r)


RESTORE_FAILED = "listing hash differs after the restore"   # kicad_step.job_restore's word (router crashretry 7449341)
# kicad_step.STOP_CAUSES (router crashretry 8b5570a) that final JM 2.4's line names: the step is read as failed on all
# its attempts, not "fewer than 3" (coordinator 01:12). The others (no_rerun, tries_used, row_starts_used,
# user_config_changed, process_ended) are not.
EARLY_STOPS = {"put_back_failed": "put-back failed", "input_changed": "input changed"}


def ended_early(s):
    """Final JM 2.4 / 5.9 and U_TEXTS 9-b (coordinator 23:49; RULES_GAPS 18:36 note): a failed step that ended before
    its 3rd attempt for a cause 2.4's line names is read as failed on all its attempts and not "fewer than 3". Returns
    "put-back failed", "input changed" or None.
    From router crashretry 8b5570a on (coordinator 01:12), the attempt after which the failed step ran no further
    attempt carries stop_cause (kicad_step.STOP_CAUSES). The cause is read from the last attempt's stop_cause alone:
    put_back_failed and input_changed are early stops. The after records are not read; after.inputs also lists a
    changed project file outside the watch folders, which stops nothing.
    For old records only (no attempt carries stop_cause, written before 8b5570a), the cause is read from the stopping
    attempt's after records as before: "put-back failed" when after.config / after.cache starts with the restore
    failure (kicad_step.job_restore / pipeline._s0_restore); "input changed" when after.inputs starts "changed:" and
    no wait followed (kicad_step.run's "no further attempt: input changed")."""
    t = (s or {}).get("tries") or []
    last = t[-1] if t and isinstance(t[-1], dict) else {}
    if any(isinstance(x, dict) and "stop_cause" in x for x in t):
        return EARLY_STOPS.get(last.get("stop_cause"))
    af = last.get("after") if isinstance(last.get("after"), dict) else {}
    if any(str(af.get(k) or "").startswith(RESTORE_FAILED) for k in ("config", "cache")):
        return "put-back failed"
    if str(af.get("inputs") or "").startswith("changed:") and af.get("wait_s") == 0:
        return "input changed"
    return None


def step_key(s):
    """A step instance (R2-21, coordinator 02:1x and its follow-up 02:3x; final JM 2.4 :161 with 2.5): (step, where,
    call_id) as the record carries them.
    - call_id (J's F7): one per kicad_step.run call, a string unique in the row over every process. An inner step's
      records (fab_floor's fab_drc, one per fab_floor attempt) carry the outer call's call_id, so they are one instance,
      as kicad_step._starts counts them.
    - A record without call_id (a pack before J's F7) keys (step, where, None), as e9b50d4 read it. S6's apply and S6
      repair 1's apply are then still two steps. Where two runs in one row write one (step, where), see not_separable."""
    return (s.get("step"), s.get("where"), s.get("call_id"))


def step_starts(recs):
    """Final JM 2.4 :161 "At most 3 starts per step per row, counted over every place that retries, inside the step and
    at the bench" (R2-18, R2-21) -> {step_key: the instance's starts}. The starts are its attempts, summed over all its
    records in the row (kicad_steps, kicad_steps_bench, the hard judge's). Readers: 5.9's short-step and more-than-3
    checks, fab_floor's 76 exemption, and the read-out's kicad_failure."""
    out = {}
    for s in recs:
        if isinstance(s, dict) and isinstance(s.get("tries"), list):
            out[step_key(s)] = out.get(step_key(s), 0) + len(s["tries"])
    return out


# R2-21 follow-up (coordinator 02:3x; J2's read of router crashretry 8b5570a and links 1 / 2): (step, where) pairs that
# two runs in one row write:
# - strict_drc and side_ref at bench: evaluate.judge_extras runs them on ours and on the human's board (link1 harness
#   evaluate.py :430 / :432, :438 / :439; the bench context at router_link1 bench.py:527).
# - drc at hard: judge_hard's DRC and its fromTo reruns (tools/judge_hard.py :608, :617).
# - drc at S6 in crashretry 8b5570a alone: the human's DRC (signoff.py:347) and ours (:459).
# Their old records cannot be told apart.
NOT_SEPARABLE_OLD = (("strict_drc", "bench"), ("side_ref", "bench"), ("drc", "hard"), ("drc", "S6"))
NOT_SEPARABLE_MARK = "old record: instances not separable"


def not_separable(recs):
    """-> sorted [[step, where]]: the keys of NOT_SEPARABLE_OLD that two or more of the row's records without call_id
    hold ("old record: instances not separable", coordinator 02:3x).
    - One such record is one kicad_step.run call, so its count is its own.
    - The ordinary sign-off DRC (drc at S6, ours alone in the links) is therefore not marked.
    - Their counts neither pass nor fail the row (5.9). They are listed (valid.json not_separable), and the read-out
      holds a failure there."""
    n = {}
    for s in recs:
        if isinstance(s, dict) and s.get("call_id") is None and (s.get("step"), s.get("where")) in NOT_SEPARABLE_OLD:
            k = (s.get("step"), s.get("where"))
            n[k] = n.get(k, 0) + 1
    return sorted([k[0], k[1]] for k, c in n.items() if c >= 2)


def writes_call_id(code):
    """True when the pack's router/py/kicad_step.py writes call_id: the string literal "call_id" in its code, read by
    ast (docstrings and comments do not count). Such a pack's runs are a new look (coordinator 02:3x: run after the
    judging commit), and every step record of theirs must carry call_id. False when the file has none or cannot be
    read; 5.4c / 5.4d check the pack's files."""
    try:
        with open(os.path.join(code, "router", "py", "kicad_step.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except Exception:  # noqa: BLE001
        return False
    return any(isinstance(x, ast.Constant) and x.value == "call_id" for x in ast.walk(tree))


def hard_tier(r):
    """A hard-tier row, by bench's own test (bench.judge_extras_wanted: "hardtier" in the row's orig): its judge is
    tools\\judge_hard.py, whose record is the board's judge.json."""
    return "hardtier" in str(r.get("orig") or "").lower()


def judge_json_path(d, bid):
    """The hard-tier judge's judge.json of board bid of the set (or rejudged copy) d: the board's judge dir
    <d>\\judge\\<id> (bench.judge_dir / ingest.judge_dir_for, the leak guard's judge side). J2's reading of "the board's
    judge.json" (coordinator 23:3x), to be confirmed by J."""
    return os.path.join(d, "judge", bid, "judge.json")


def first_job(jobs):
    """{id: the id's first job line} of a job ledger (box_meta.jsonl, a rejudged copy's runs.jsonl): run_set writes a
    job's line with its row, so the first line is the first row's job (JM:330; J's scan 39, L 11-17)."""
    out = {}
    for j in jobs or []:
        if isinstance(j, dict):
            out.setdefault(j.get("id"), j)
    return out


def read_judge_json(d, bid):
    """-> (judge.json as a dict, None), or (None, why) when it is missing or unreadable."""
    p = judge_json_path(d, bid)
    try:
        with open(p, encoding="utf-8") as f:
            j = json.load(f)
        if not isinstance(j, dict):
            raise ValueError("not a JSON object")
        return j, None
    except Exception as e:  # noqa: BLE001  (missing or unreadable: the hard judge's record cannot be read)
        return None, "judge.json %s missing or unreadable (%s)" % (p, type(e).__name__)


def hard_record(d, bid):
    """-> (judge.json's kicad_steps, [fail_hard] or [], problems). RULES_GAPS 22:45 (one place): judge_hard's caught
    KiCad failure is judge.json's top-level fail_hard, a 2.5 fail record {process, where "hard", step, rcs, cause,
    tries}, present only when there is one; it is never copied onto the row."""
    j, err = read_judge_json(d, bid)
    if j is None:
        return [], [], ["hard-tier board: %s" % err]
    pr, ks = [], j.get("kicad_steps")
    if not isinstance(ks, list):
        pr.append("hard-tier judge.json has no kicad_steps list")
        ks = []
    fh = j.get("fail_hard")
    out = []
    if fh is not None:
        if not isinstance(fh, dict) or fh.get("where") != "hard" or not fh.get("step"):
            pr.append("judge.json fail_hard is not a fail record at where \"hard\": %r" % (fh,))
        else:
            out = [fh]
            t = fh.get("tries")
            n = len(t) if isinstance(t, list) else t
            early = any(isinstance(s, dict) and s.get("ok") is False and s.get("step") == fh.get("step") and ended_early(s)
                        for s in ks)
            if not isinstance(n, int) or isinstance(n, bool) or (n < MAX_STARTS and not early):
                pr.append("judge.json fail_hard of step %s after %r attempt(s), fewer than %d (JM 2.4; M52 U)" % (
                    fh.get("step"), n, MAX_STARTS))
    failed = sorted({str(s.get("step")) for s in ks if isinstance(s, dict) and s.get("ok") is False})
    if failed and not out:
        pr.append("judge.json: hard step %s failed and judge.json has no fail_hard" % ", ".join(failed))
    return ks, out, pr


def has_result(r):
    return r.get("unconnected") is not None and not (set(kinds(r)) & NO_RESULT)


def bs_stages(r):
    out = set(r.get("backstop") or [])
    if r.get("s3_backstop"):
        out.add("S3")
    if r.get("s5_backstop"):
        out.add("S5")
    return out


def missing_measures(r, fab_types):
    def gone(v):
        return v is None or v == "not checked"
    out = [k for k in MEASURE_KEYS if gone(r.get(k))]
    fab = r.get("fab_floor_by_type")
    if not isinstance(fab, dict):
        out.append("fab_floor_by_type")
    else:
        out += ["fab_floor_by_type." + t for t in fab_types if gone(fab.get(t))]
    return out


def kept_files(bd, r):
    """The copper the run kept (5.7): -> (routes path, board path)."""
    if r.get("kept_gen") not in (None, "base"):
        kb = os.path.join(bd, "kept_board.pcbr")
        return os.path.join(bd, "kept.routes"), (kb if os.path.exists(kb) else os.path.join(bd, "board.pcbr"))
    return os.path.join(bd, "opt.routes"), os.path.join(bd, "board.pcbr")


def queue_ids(cfg):
    """run_set.load_queue / bench.load_boards' ids."""
    with open(cfg["queue"], encoding="utf-8") as f:
        boards = json.load(f)
    if cfg.get("layers"):
        boards = [b for b in boards if int(b.get("layers", 0)) == cfg["layers"]]
    only = None
    if cfg.get("only"):
        only = cfg["only"].split(",")
    if cfg.get("only_file"):
        with open(cfg["only_file"], encoding="utf-8") as f:
            only = (only or []) + [x.strip() for x in f if x.strip() and not x.startswith("#")]
    if only:
        keep = set(only)
        boards = [b for b in boards if b["id"] in keep]
    if cfg.get("limit"):
        boards = boards[:cfg["limit"]]
    return [b["id"] for b in boards]


def parse_packs(text):
    """JUDGE_PACKS.md: every table whose header starts with "tag" -> {tag: {router, judge, dirty, built_by, fab_floor}}."""
    out, cols = {}, None
    for ln in text.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            cols = None
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if cells and cells[0].lower() == "tag":
            cols = [c.lower() for c in cells]
            continue
        if cols is None or set(s) <= set("|-: "):
            continue
        d = dict(zip(cols, cells))
        dirty = d.get("dirty files", "")
        out[d["tag"].strip("`")] = {
            "router": d.get("router commit", "").strip("`"), "judge": d.get("judge commit", "").strip("`"),
            "dirty": sorted(x.strip().strip("`") for x in dirty.split(",") if x.strip() and x.strip().lower() not in ("none", "-")),
            "built_by": d.get("built by", ""), "fab_floor": d.get("fab_floor", "")}
    return out


def parse_tables(text):
    """Every markdown table of a file -> {its first header cell, lower case: [{header cell, lower case: cell}]}."""
    out, cols = {}, None
    for ln in text.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            cols = None
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if cols is None:
            cols = [c.lower() for c in cells]
            out.setdefault(cols[0], [])
            continue
        if set(s) <= set("|-: "):
            continue
        out[cols[0]].append(dict(zip(cols, cells)))
    return out


def cell_list(s):
    return [x.strip().strip("`") for x in str(s or "").split(",") if x.strip() and x.strip().lower() not in ("none", "-")]


def is_path_arg(s):
    s = str(s)
    return "/" in s or "\\" in s or (len(s) > 1 and s[1] == ":")


def argv_core(argv, bid, drop=(), exe_index=None, env_prefix=None):
    """A job's argument line after the board id, the paths (the exe and script included) and the declared switch
    arguments are taken out (AUDIT_MERGED M15, K_A.md:145). The launcher's prefix (`env K=V ...` on posix) is not part
    of it: the line is read from argv[exe_index:] (coordinator 22:55), else after env_prefix when argv starts with it."""
    argv = list(argv or [])
    if isinstance(exe_index, int) and not isinstance(exe_index, bool) and 0 <= exe_index <= len(argv):
        argv = argv[exe_index:]
    elif isinstance(env_prefix, list) and argv[:len(env_prefix)] == env_prefix:
        argv = argv[len(env_prefix):]
    return [str(t) for t in argv if str(t) != bid and not is_path_arg(t) and str(t) not in drop]


def rj_record_path(d, run, bid):
    """A rejudged copy's run record (coordinator 22:55): rejudge_cand's <copy>/logs/<id>_<gen>.RUNARGS.json with gen
    from RUN.json "picks"; rejudge_l0's <copy>/logs/<id>.RUNARGS.json. -> (path, gen or None)."""
    picks = run.get("picks") if isinstance(run.get("picks"), dict) else None
    if picks is not None:
        gen = picks.get(bid)
        return (os.path.join(d, "logs", "%s_%s.RUNARGS.json" % (bid, gen)) if gen is not None else None), gen
    return os.path.join(d, "logs", "%s.RUNARGS.json" % bid), None


def same_commit(full, listed):
    return bool(full) and bool(listed) and len(listed) >= 7 and str(full).startswith(listed)


def fab_types_of(code):
    p = os.path.join(code, "harness", "evaluate.py")
    with open(p, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "FAB_TYPES" for t in node.targets):
            return tuple(ast.literal_eval(node.value))
    raise ValueError("no FAB_TYPES in %s" % p)


def leak_keys_of(code):
    """The closed list LEAK_KEYS of the read-out code's router/py/ingest.py, read by ast (never imported; AUDIT_MERGED
    M14). A literal tuple / list / set, or one wrapped in tuple() / frozenset() / set(). Raises when there is none."""
    p = os.path.join(code, "router", "py", "ingest.py")
    with open(p, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        tgt = node.targets if isinstance(node, ast.Assign) else ([node.target] if isinstance(node, ast.AnnAssign) else [])
        if any(isinstance(t, ast.Name) and t.id == "LEAK_KEYS" for t in tgt) and node.value is not None:
            v = node.value
            if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id in ("tuple", "frozenset", "set", "list") \
                    and len(v.args) == 1:
                v = v.args[0]
            return tuple(str(x) for x in ast.literal_eval(v))
    raise ValueError("no LEAK_KEYS in %s" % p)


# CAP-L (RULES_GAPS 11-18 01:28, the director's F7 reading of JUDGE_MERGED X13.3): 5.5b compares DRC per-type counts
# (the reference values against the pin's, the ref2_ values against the checker build's, the register's sets) in
# harness/evaluate.py's drc_compare_form: every count of a type capped under X13.2 is "capped", below its limit a number.
# Read from this tree's evaluate.py by ast, the cap table and the two functions executed alone (evaluate itself is not
# imported: it loads kicad_env); one definition, the form of J3's pins/pin_tool.py drc_compare_form.
CAP_NAMES = ("ERROR_LIMIT", "EXTENDED_ERROR_LIMIT", "EXTENDED_TYPES", "CAPPED", "type_limit", "drc_compare_form")
EVALUATE_PY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "harness", "evaluate.py")
_CAP = {}


def drc_compare_form(judged):
    if not _CAP:
        p = EVALUATE_PY
        with open(p, encoding="utf-8") as f:
            tree = ast.parse(f.read(), p)
        body = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in CAP_NAMES) or (
            isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in CAP_NAMES for t in n.targets))]
        ns = {}
        exec(compile(ast.Module(body=body, type_ignores=[]), p, "exec"), ns)  # noqa: S102
        miss = [n for n in CAP_NAMES if n not in ns]
        if miss:
            raise ValueError("%s has no %s (CAP-L)" % (p, ", ".join(miss)))
        # check 3 [H1]: pin_tool.drc_limits' check of the table (two positive ints, not bools, and a list of names);
        # anything else fails closed, so no DRC count is compared
        lim, ext, typ = ns["ERROR_LIMIT"], ns["EXTENDED_ERROR_LIMIT"], ns["EXTENDED_TYPES"]
        if (not all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in (lim, ext))
                or not isinstance(typ, (tuple, list)) or not all(isinstance(t, str) for t in typ)):
            raise ValueError("X13's limits in %s are not two positive integers and a list of type names: %r (CAP-L): "
                             "no DRC count is compared" % (p, (lim, ext, typ)))
        _CAP.update(ns)
    return _CAP["drc_compare_form"](judged)


HUMAN_KEYS = ("PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN")


_N = [0]


def load_bench(code):
    for p in (os.path.join(code, "harness"), os.path.join(code, "router", "py")):
        if p not in sys.path:
            sys.path.insert(0, p)
    _N[0] += 1
    spec = importlib.util.spec_from_file_location("valid_bench_%d" % _N[0], os.path.join(code, "router", "py", "bench.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Checker:
    def __init__(self, gate_path):
        self.gate_path = gate_path
        self.p = {c: [] for c in CHECKS}
        self.inputs = {}
        self.covered_rows = []
        self.not_sep = []   # 5.9's "old record: instances not separable" rows (R2-21 follow-up), listed apart
        self.later_rows = []       # JM:330: rows after an id's first, listed (L, 11-17)
        self.partner_reruns = []   # the shared pool's resumed pairs: partner reruns, listed (L, 11-17, coordinator 13:1x)

    def bad(self, c, msg):
        self.p[c].append(msg)

    def sha(self, path):
        h = sha256_file(path)
        self.inputs[norm(path)] = h
        return h

    def json(self, path):
        self.sha(path)
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def jsonl(self, path):
        self.sha(path)
        out = []
        with open(path, encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    out.append(json.loads(ln))
        return out

    def text(self, path):
        self.sha(path)
        with open(path, encoding="utf-8") as f:
            return f.read()

    def guard(self, check, what, fn, *a):
        try:
            return fn(*a)
        except Exception as e:  # noqa: BLE001  (an unreadable input is that check's FAIL)
            self.bad(check, "%s: %r" % (what, e))
            return None

    def first_rows(self, lab, st):
        """JM:330 (coordinator 11-17 13:1x, a v2 F7 fix of the last-row reading): where an id has more than one row the
        first is the row (st["final"]); every later row is kept in st["later"] and listed in valid.json later_rows
        [label, id, its row number for that id]."""
        st["later"] = {}
        n = {}
        for r in st["recs"]:
            i = r.get("id")
            n[i] = n.get(i, 0) + 1
            if i not in st["final"]:
                st["order"].append(i)
                st["final"][i] = r
            else:
                st["later"].setdefault(i, []).append(r)
                self.later_rows.append([lab, i, n[i]])

    # ---- loading
    def load(self):
        self.later_rows = []
        g = self.json(self.gate_path)
        self.g = g
        self.packs, self.tables = {}, {}
        try:
            txt = self.text(g["judge_packs"])
            self.packs = parse_packs(txt)
            self.tables = parse_tables(txt)
        except Exception as e:  # noqa: BLE001
            self.bad("5.4a", "JUDGE_PACKS.md unreadable: %r" % (e,))
        self.man = self.guard("5.5a", "pin manifest", self.json, g["pin"]["manifest"]) or {}
        if self.man and self.inputs.get(norm(g["pin"]["manifest"])) != g["pin"].get("manifest_sha256"):
            self.bad("5.5a", "the manifest's sha256 %s is not the gate's %s" % (
                self.inputs.get(norm(g["pin"]["manifest"])), g["pin"].get("manifest_sha256")))
        self.code = g["readout_code"]
        self.fab_types = self.guard("5.8a", "FAB_TYPES of the read-out's evaluate.py", fab_types_of, self.code) or ()
        self.bench = self.guard("5.8c", "the read-out's bench.py", load_bench, self.code)
        self.sets = {}
        for arm, s in g["sets"].items():
            d = s["dir"]
            st = {"arm": arm, "dir": d, "gate": s, "cfg": {}, "recs": [], "final": {}, "order": []}
            st["cfg"] = self.guard("5.3a", "%s set.json" % arm, self.json, os.path.join(d, "set.json")) or {}
            rp = os.path.join(d, "rows.jsonl")
            st["recs"] = self.guard("5.3a", "%s rows.jsonl" % arm, self.jsonl, rp) or []
            self.covered_rows.append(norm(rp))
            self.first_rows(arm, st)
            st["jobs"] = self.guard("5.5a", "%s box_meta.jsonl" % arm, self.jsonl, os.path.join(d, "box_meta.jsonl")) or []
            led, other = {}, []
            for p in sorted(glob.glob(os.path.join(d, "box_done_*.jsonl"))):
                for e in self.guard("5.3b", "%s ledger %s" % (arm, p), self.jsonl, p) or []:
                    if e.get("id") is None:   # a run stop, resume or void line (run_set; L, M02): not a finished job
                        other.append(e)
                        continue
                    led.setdefault(e.get("id"), []).append(e)
            st["ledger"], st["ledger_other"] = led, other
            self.sets[arm] = st
        self.rj = []
        for x in g.get("rejudged") or []:
            d = x["dir"]
            st = {"dir": d, "gate": x, "final": {}, "order": []}
            rp = os.path.join(d, "rows.jsonl")
            st["recs"] = self.guard("5.7b", "rejudged rows.jsonl %s" % d, self.jsonl, rp) or []
            self.covered_rows.append(norm(rp))
            self.first_rows("rejudged %s" % d, st)
            st["run"] = self.guard("5.7b", "RUN.json %s" % d, self.json, os.path.join(d, "RUN.json")) or {}
            st["jobs"] = self.guard("5.5a", "runs.jsonl %s" % d, self.jsonl, os.path.join(d, "runs.jsonl")) or []
            self.rj.append(st)
        # every job's run record (AUDIT_MERGED M15): an arm's at boards/<id>/RUNARGS.json (run_set), a rejudged copy's
        # under its logs/ (coordinator 22:55)
        self.runargs = {}
        runs = {"rejudged %s" % st["dir"]: st["run"] for st in self.rj}
        for lab, d, ids in self.job_lists():
            for bid in ids:
                if lab in runs:
                    p, _ = rj_record_path(d, runs[lab], bid)
                else:
                    p = os.path.join(d, "boards", bid, "RUNARGS.json")
                self.runargs[(lab, bid)] = self.guard("5.6c", "%s: %s run record" % (lab, bid), self.json, p) \
                    if p and os.path.exists(p) else None
        # L17 (coordinator 11-17; JM:319, JM 5.1 "A file the read-out reads and the checker does not cover makes the
        # result FAIL"): each hard-tier row's judge.json (a row with a result: 5.9 and the read-out open it) and each
        # arm's kind8_reruns.jsonl, recorded ABSENT when it does not exist
        for lab, d, rows, _, _ in self.all_rows():
            for bid, r in rows.items():
                p = judge_json_path(d, bid)
                if isinstance(r, dict) and hard_tier(r) and has_result(r) and os.path.exists(p):
                    self.guard("5.9", "%s: %s judge.json" % (lab, bid), self.sha, p)
        for arm, st in self.sets.items():
            p = os.path.join(st["dir"], KIND8)
            if os.path.exists(p):
                self.guard("5.9", "%s %s" % (arm, KIND8), self.sha, p)
            else:
                self.inputs[norm(p)] = ABSENT

    def job_lists(self):
        """-> [(label, dir, the job ids: the job ledger's and every row's but a kind-7 row's)]."""
        out = []
        for arm, st in self.sets.items():
            ids = [j.get("id") for j in st["jobs"]] + [i for i, r in st["final"].items() if not kind7(r)]
            out.append((arm, st["dir"], [i for i in dict.fromkeys(ids) if i is not None]))
        for st in self.rj:
            ids = [j.get("id") for j in st["jobs"]] + list(st["final"])
            out.append(("rejudged %s" % st["dir"], st["dir"], [i for i in dict.fromkeys(ids) if i is not None]))
        return out

    def pin_dropped(self):
        """The boards the pin job dropped (manifest header "dropped"; JUDGE_MERGED 1.5 with AUDIT_MERGED M46)."""
        return set(((self.man or {}).get("header") or {}).get("dropped") or [])

    def pin_held(self):
        """The boards held for the director (RULES_GAPS 11-16 22:53; PIN_SCHEMA_AUDIT.md 3.5: manifest header
        "held_for_director"): in no table, no row, no count, not among the dropped."""
        return set(((self.man or {}).get("header") or {}).get("held_for_director") or [])

    # ---- 5.3
    def c53(self):
        for arm, st in self.sets.items():
            cfg, gs = st["cfg"], st["gate"]
            if not cfg:
                continue
            try:
                qh = self.sha(cfg["queue"])
                if not (qh == cfg.get("queue_sha256") == gs.get("queue_sha256")):
                    self.bad("5.3a", "%s: queue sha256 file %s, set.json %s, gate %s" % (arm, qh, cfg.get("queue_sha256"), gs.get("queue_sha256")))
                ids = queue_ids(cfg)
            except Exception as e:  # noqa: BLE001
                self.bad("5.3a", "%s: queue unreadable: %r" % (arm, e))
                continue
            if ids_sha256(ids) != gs.get("ids_sha256"):
                self.bad("5.3a", "%s: id list sha256 %s, gate %s" % (arm, ids_sha256(ids), gs.get("ids_sha256")))
            have = set(st["final"])
            for i in sorted(have - set(ids)):
                self.bad("5.3a", "%s: extra id %s (not in the queue's list)" % (arm, i))
            # a board the pin job dropped (manifest header "dropped", AUDIT_MERGED M46 U: not in N) has no row
            pin_dropped, pin_held = self.pin_dropped(), self.pin_held()
            for i in [x for x in ids if x not in have and x not in pin_dropped and x not in pin_held]:
                self.bad("5.3a", "%s: %s has neither a row nor a kind-7 row" % (arm, i))
            for i in sorted(have & pin_dropped):
                self.bad("5.3a", "%s: %s has a row, but the pin job dropped it" % (arm, i))
            for i in sorted(have & pin_held):
                self.bad("5.3a", "%s: %s has a row, but the pin holds it for the director (RULES_GAPS 22:53)" % (arm, i))
        # M02 (F9, the user's "resume"): a set whose ledger is not closed is refused
        for arm, st in self.sets.items():
            cp = os.path.join(st["dir"], "CLOSED.json")
            if not os.path.exists(cp):
                self.bad("5.3d", "%s: the ledger is not closed (no CLOSED.json)" % arm)
                continue
            cl = self.guard("5.3d", "%s CLOSED.json" % arm, self.json, cp)
            if cl is not None and not (isinstance(cl, dict) and cl.get("closes")):
                self.bad("5.3d", "%s: CLOSED.json records no close %r" % (arm, cl))
        self.c53d_f9()

    def pool_events(self, st):
        """The pool ledger's events of this arm (set.json pool.ledger; root, or roots listing, the arm's dir); [] when none."""
        led = (st["cfg"].get("pool") or {}).get("ledger") if isinstance(st["cfg"].get("pool"), dict) else None
        if not led or not os.path.exists(str(led)):
            return []
        me = norm(st["dir"])
        out = []
        for e in self.guard("5.3d", "pool ledger %s" % led, self.jsonl, led) or []:
            roots = [e.get("root")] + list(e.get("roots") or [])
            if any(r is not None and norm(str(r)) == me for r in roots):
                out.append(e)
        return out

    def c53d_f9(self):
        """M02 (L; final JM 5.3 "An interrupted run", v2 F9), from the ledger and the run records alone: the run is not
        VOID (VOID.json); the driver's run events (pool ledger "run") of the arm carry one code identity (code, pack,
        pin, environment unchanged between the run before a stop and its resume); every driver start after the first
        follows a resume line naming its cause and the stop's marker; a job started again is listed in a resume line
        (partials) after its earlier start, with a kept dir."""
        for arm, st in self.sets.items():
            vp = os.path.join(st["dir"], "VOID.json")
            if os.path.exists(vp):
                v = self.guard("5.3d", "%s VOID.json" % arm, self.json, vp) or {}
                self.bad("5.3d", "%s: the run is VOID (v2 F9; it counts as a look): %s" % (arm, v.get("diff") or v))
            ev = self.pool_events(st)
            runs = [e for e in ev if e.get("event") == "run"]
            ids = {json.dumps(e.get("code_id"), sort_keys=True) for e in runs}
            if len(ids) > 1:
                self.bad("5.3d", "%s: the driver's starts ran under %d code identities (v2 F9: the code, pack, pin and "
                                 "environment do not change between the run before the stop and the resume)" % (arm, len(ids)))
            seen_run, resume_since, listed = 0, None, {}
            starts = {}
            for e in ev:
                k = e.get("event")
                if k == "run":
                    seen_run += 1
                    if seen_run > 1:
                        if resume_since is None:
                            self.bad("5.3d", "%s: driver start %d at %s follows no resume line" % (arm, seen_run, e.get("t")))
                        elif not (resume_since.get("cause") or "").strip() or not (resume_since.get("stop") or {}).get("marker"):
                            self.bad("5.3d", "%s: the resume line at %s names no cause or no stop marker" % (arm, resume_since.get("t")))
                    resume_since = None
                elif k == "resume":
                    resume_since = e
                    for p in e.get("partials") or []:   # the shared pool names each partial's set root (L, 13:1x)
                        if p.get("root") is None or norm(str(p["root"])) == norm(st["dir"]):
                            listed.setdefault(p.get("id"), []).append(p)
                elif k == "start":
                    i = e.get("id")
                    if starts.get(i):
                        ok = [p for p in listed.get(i, []) if p.get("to") and all(os.path.exists(str(x)) for x in p["to"])]
                        if len(ok) < starts[i]:
                            self.bad("5.3d", "%s: %s started again at %s with no resume line listing its partial dir "
                                             "(kept aside, v2 F9)" % (arm, i, e.get("t")))
                    starts[i] = starts.get(i, 0) + 1
        for arm, st in self.sets.items():
            led = st["ledger"]
            per = {}
            for r in st["recs"]:
                per.setdefault(r.get("id"), []).append(r)
            for i, rs in per.items():
                le = led.get(i, [])
                if kind7(st["final"][i]):
                    if le or len(rs) != 1:
                        self.bad("5.3b", "%s: %s: kind-7 row with %d ledger entries and %d rows" % (arm, i, len(le), len(rs)))
                    continue
                if len(rs) != len(le):
                    self.bad("5.3b", "%s: %s: %d rows, %d ledger entries" % (arm, i, len(rs), len(le)))
                    continue
                for k, (r, e) in enumerate(zip(rs, le)):
                    if bool(r.get("error")) != bool(e.get("error")):
                        self.bad("5.3b", "%s: %s: row %d error %r, ledger entry %d error %r" % (arm, i, k + 1, r.get("error"), k + 1, e.get("error")))
                    # JM:330: "every later row matches a ledger entry that names why it was started"
                    if k >= 1 and not (isinstance(e.get("why"), str) and e["why"].strip()):
                        self.bad("5.3b", "%s: %s: later row %d (the first row is the row, JM:330) matches a ledger entry "
                                         "that names no why it was started" % (arm, i, k + 1))
            for i in sorted(set(led) - set(per)):
                self.bad("5.3b", "%s: ledger id %s has no row" % (arm, i))
        for c in self.g.get("comparisons") or []:
            a, b = c["arms"]
            sa, sb = self.sets.get(a), self.sets.get(b)
            if not sa or not sb:
                self.bad("5.3c", "comparison %s: arm missing" % (c["arms"],))
                continue
            drops = set(c.get("drops") or [])
            ia, ib = set(sa["final"]) - drops, set(sb["final"]) - drops
            if ia != ib:
                self.bad("5.3c", "%s / %s: id sets differ after the drops: %s" % (a, b, sorted(ia ^ ib)))
            if sa["cfg"].get("queue_sha256") != sb["cfg"].get("queue_sha256"):
                self.bad("5.3c", "%s / %s: queue sha256 %s / %s" % (a, b, sa["cfg"].get("queue_sha256"), sb["cfg"].get("queue_sha256")))

    # ---- 5.4
    def pack_of(self, label, code, want_tag, ffv, rows):
        try:
            pkg = self.json(os.path.join(code, "PACKAGE.json"))
        except Exception as e:  # noqa: BLE001
            self.bad("5.4a", "%s: no PACKAGE.json in %s: %r" % (label, code, e))
            return None
        if pkg.get("tag") != want_tag:
            self.bad("5.4a", "%s: pack tag %r, gate %r" % (label, pkg.get("tag"), want_tag))
        ent = self.packs.get(pkg.get("tag"))
        if ent is None:
            self.bad("5.4a", "%s: tag %r not in JUDGE_PACKS.md" % (label, pkg.get("tag")))
        else:
            if not same_commit(pkg.get("commit"), ent["router"]):
                self.bad("5.4a", "%s: router commit %s, JUDGE_PACKS.md %s" % (label, pkg.get("commit"), ent["router"]))
            if not same_commit(pkg.get("judge_git"), ent["judge"]):
                self.bad("5.4a", "%s: judge commit %s, JUDGE_PACKS.md %s" % (label, pkg.get("judge_git"), ent["judge"]))
            if sorted(pkg.get("judge_dirty_files") or []) != ent["dirty"]:
                self.bad("5.4a", "%s: dirty files %s, JUDGE_PACKS.md %s" % (label, pkg.get("judge_dirty_files"), ent["dirty"]))
            if self.g.get("frozen_v2"):
                if "pack_commit.py" not in ent["built_by"] or ent["dirty"] or ent["fab_floor"].strip() != "7":
                    self.bad("5.4a", "%s: frozen v2 needs pack_commit.py, no dirty file, fab_floor 7: %s" % (label, ent))
        if self.g.get("frozen_v2"):
            if pkg.get("judge_dirty_files") != [] or not str(pkg.get("judge_from", "")).startswith("git archive") \
                    or pkg.get("judge_trees_equal_commit") is not True or ffv != 7:
                self.bad("5.4a", "%s: frozen v2: PACKAGE.json judge_dirty_files %r, judge_from %r, judge_trees_equal_commit %r, "
                                 "fab_floor %r" % (label, pkg.get("judge_dirty_files"), pkg.get("judge_from"),
                                                   pkg.get("judge_trees_equal_commit"), ffv))
        for bid, r in rows.items():
            if kind7(r):
                continue
            if r.get("code_git") != pkg.get("commit") or r.get("judge_git") != pkg.get("judge_git"):
                self.bad("5.4a", "%s: %s: row code_git %s / judge_git %s, pack %s / %s" % (
                    label, bid, r.get("code_git"), r.get("judge_git"), pkg.get("commit"), pkg.get("judge_git")))
            ff = r.get("fab_floor")
            if isinstance(ff, dict) and ff.get("fab_floor_version") != ffv:
                self.bad("5.4a", "%s: %s: fab_floor_version %r, gate %r" % (label, bid, ff.get("fab_floor_version"), ffv))
            if r.get("code_dirty") is not False:
                self.bad("5.4b", "%s: %s: code_dirty %r" % (label, bid, r.get("code_dirty")))
        return pkg

    def c54(self):
        ffv = self.g.get("fab_floor_version")
        tags = set()
        for arm, st in self.sets.items():
            tags.add(st["gate"].get("pack"))
            if st["cfg"]:
                self.pack_of(arm, st["cfg"].get("code"), st["gate"].get("pack"), ffv, st["final"])
            for bid, r in st["final"].items():
                if not kind7(r) and r.get("pcbr_sha256") != st["cfg"].get("pcbr_sha256"):
                    self.bad("5.4b", "%s: %s: pcbr_sha256 %s, set.json %s" % (arm, bid, r.get("pcbr_sha256"), st["cfg"].get("pcbr_sha256")))
        for st in self.rj:
            tags.add(st["gate"].get("pack"))
            self.pack_of("rejudged %s" % st["dir"], st["run"].get("code"), st["gate"].get("pack"),
                         st["gate"].get("fab_floor_version"), st["final"])
        try:
            pkg = self.json(os.path.join(self.code, "PACKAGE.json"))
            if pkg.get("tag") not in tags:
                self.bad("5.4c", "the read-out's pack %r is none of the gate's %s" % (pkg.get("tag"), sorted(tags)))
            for rel in READOUT_FILES:
                h = self.sha(os.path.join(self.code, *rel.split("/")))
                if h != (pkg.get("files") or {}).get(rel):
                    self.bad("5.4c", "%s: sha256 %s, PACKAGE.json %s" % (rel, h, (pkg.get("files") or {}).get(rel)))
        except Exception as e:  # noqa: BLE001
            self.bad("5.4c", "read-out code %s: %r" % (self.code, e))

    def f7_covers(self, rel, c1, c2):
        """An F7 entry of JUDGE_PACKS.md covers file rel between router commits c1 and c2 (either order)."""
        for e in self.tables.get("fix") or []:
            fr, to = e.get("from router commit", "").strip("`"), e.get("to router commit", "").strip("`")
            if rel not in cell_list(e.get("files")) or not cell_list(e.get("both versions reported in")):
                continue
            if (same_commit(c1, fr) and same_commit(c2, to)) or (same_commit(c2, fr) and same_commit(c1, to)):
                return True
        return False

    def c54d(self):
        """F8 (M01): one judge commit, the F8 files byte-equal between the arms and the idea's looks unless an F7
        entry; the A3 trim fixture of each arm."""
        info = {}
        packs = [(arm, st["cfg"].get("code")) for arm, st in self.sets.items() if st["cfg"]]
        packs += [("look %s (%s)" % (x.get("look"), x.get("pack")), x.get("code")) for x in self.g.get("idea_looks") or []]
        for lab, code in packs:
            try:
                pkg = self.json(os.path.join(code, "PACKAGE.json"))
            except Exception as e:  # noqa: BLE001
                self.bad("5.4d", "%s: PACKAGE.json of %s unreadable: %r" % (lab, code, e))
                continue
            files = {}
            for rel in F8_FILES:
                p = os.path.join(code, *rel.split("/"))
                files[rel] = self.sha(p) if os.path.isfile(p) else None
                if files[rel] is None:
                    self.bad("5.4d", "%s: F8 file %s is not in the pack %s" % (lab, rel, code))
            info[lab] = (pkg, files)
        labs = list(info)
        for k, la in enumerate(labs):
            for lb in labs[k + 1:]:
                (pa, fa), (pb, fb) = info[la], info[lb]
                if pa.get("judge_git") != pb.get("judge_git"):
                    self.bad("5.4d", "%s / %s: judge commit %s / %s" % (la, lb, pa.get("judge_git"), pb.get("judge_git")))
                for rel in F8_FILES:
                    if fa[rel] and fb[rel] and fa[rel] != fb[rel] and not self.f7_covers(rel, pa.get("commit"), pb.get("commit")):
                        self.bad("5.4d", "%s / %s: F8 file %s differs (router %s / %s) and no F7 entry covers it" % (
                            la, lb, rel, pa.get("commit"), pb.get("commit")))
        self.c54d_trim()

    def c54d_trim(self):
        """F8 (M01; director 18:36): each arm's A3 trim fixture gives one STAT wl_nm in human mode and in our mode, the
        same in both arms. The record is J3's (PIN_SCHEMA_AUDIT.md 7, coordinator 01:15). The confirmation register
        REF_PIN_<pin id>.confirm.json beside the pin's manifest holds it in entries[k].preflight.trim.
        - entries[k] is chosen by the arm's rows' pin_confirm_seq: the latest entry with seq <= it, result
          "confirmed", set = the pin's set, pack.package_sha256 = the arm's PACKAGE.json.
        - Its fields: wl_nm.pack = [human, ours] are one int (the frozen text); packs.pack.human.mode is "human" and
          trim_changes.pack >= 1 (J3's reading 13: human mode ran, and trimmed); pcbr_sha256 is the arm's set.json
          pcbr_sha256 (R2-19 (b), coordinator 01:5x: the fixture ran this arm's pcbr; the name confirmed by J3,
          coordinator 02:4x).
        - The copper (coordinator 02:4x, strict reading): fixture, packs.pack.fixture and packs.v7.fixture
          ({board.pcbr, detail.routes: sha256}) all equal TRIM_FIXTURE_SHA256, the pinned copper.
        A pack with no such entry has no A3 result."""
        g = self.g
        reg_path = os.path.join(os.path.dirname(g["pin"]["manifest"]), "REF_PIN_%s.confirm.json" % g["pin"].get("id"))
        if not os.path.exists(reg_path):
            self.bad("5.4d", "no confirmation register %s: no A3 trim fixture record (PIN_SCHEMA_AUDIT.md 7)" % reg_path)
            return
        reg = self.guard("5.4d", "the confirmation register %s" % reg_path, self.json, reg_path)
        if not isinstance(reg, dict):
            return
        entries = [e for e in (reg.get("entries") or []) if isinstance(e, dict)]
        man = self.man or {}
        set_name = man.get("set") or (man.get("built") or {}).get("set")

        def num(x):
            return isinstance(x, int) and not isinstance(x, bool)

        def sub(d, *ks):
            for k in ks:
                d = d.get(k) if isinstance(d, dict) else None
            return d
        trims = {}
        for arm, st in self.sets.items():
            if not st["cfg"]:
                continue
            try:
                psha = sha256_file(os.path.join(st["cfg"].get("code"), "PACKAGE.json"))
            except Exception as e:  # noqa: BLE001
                self.bad("5.4d", "%s: the run's PACKAGE.json is unreadable: %r" % (arm, e))
                continue
            seqs = {r.get("pin_confirm_seq") for r in st["final"].values() if isinstance(r, dict) and not kind7(r)}
            if not seqs or any(not num(s) for s in seqs):
                self.bad("5.4d", "%s: rows without a register seq (pin_confirm_seq %s): the A3 record is chosen by it" % (
                    arm, sorted(map(repr, seqs))))
            for s in sorted(x for x in seqs if num(x)):
                es = [e for e in entries if num(e.get("seq")) and e["seq"] <= s and e.get("result") == "confirmed"
                      and e.get("set") == set_name and sub(e, "pack", "package_sha256") == psha]
                if not es:
                    self.bad("5.4d", "%s: the arm's pack has no confirmed entry for set %r at register seq %d: no A3 trim "
                                     "fixture record (PIN_SCHEMA_AUDIT.md 7)" % (arm, set_name, s))
                    continue
                e = max(es, key=lambda x: x["seq"])
                t = sub(e, "preflight", "trim")
                if not isinstance(t, dict):
                    self.bad("5.4d", "%s: register entry %d has no preflight.trim (the A3 trim fixture record)" % (arm, e["seq"]))
                    continue
                wl = sub(t, "wl_nm", "pack")
                hw, ow = wl if isinstance(wl, list) and len(wl) == 2 else (None, None)
                if not num(hw) or hw != ow:
                    self.bad("5.4d", "%s: register entry %d: trim fixture STAT wl_nm human mode %r, our mode %r" % (arm, e["seq"], hw, ow))
                if sub(t, "packs", "pack", "human", "mode") != "human":
                    self.bad("5.4d", "%s: register entry %d: the human-mode run's STAT mode is %r, not human" % (
                        arm, e["seq"], sub(t, "packs", "pack", "human", "mode")))
                tc = sub(t, "trim_changes", "pack")
                if not num(tc) or tc < 1:
                    self.bad("5.4d", "%s: register entry %d: human mode's STAT trim_changes %r (the trim changed nothing)" % (
                        arm, e["seq"], tc))
                # R2-19 (b) (coordinator 01:5x): the fixture ran this arm's pcbr (field pcbr_sha256, J3 adds it)
                if not isinstance(t.get("pcbr_sha256"), str) or t.get("pcbr_sha256") != st["cfg"].get("pcbr_sha256"):
                    self.bad("5.4d", "%s: register entry %d: the A3 trim fixture ran pcbr %r, the arm's set.json names %r" % (
                        arm, e["seq"], t.get("pcbr_sha256"), st["cfg"].get("pcbr_sha256")))
                # coordinator 02:4x (J3): every run of the record used the pinned copper (strict reading: this arm's
                # run, and each pack's)
                for where, fx in (("this arm's run", t.get("fixture")), ("packs.pack", sub(t, "packs", "pack", "fixture")),
                                  ("packs.v7", sub(t, "packs", "v7", "fixture"))):
                    if fx != TRIM_FIXTURE_SHA256:
                        self.bad("5.4d", "%s: register entry %d: the A3 trim fixture copper of %s is %r, not the pinned %r "
                                         "(pin1 8058acf PREFLIGHT_TRIM_SHA256)" % (arm, e["seq"], where, fx, TRIM_FIXTURE_SHA256))
                trims.setdefault(arm, set()).add(hw)
        if len({json.dumps(sorted(v, key=repr)) for v in trims.values()}) > 1:
            self.bad("5.4d", "the arms' A3 trim fixtures give different STAT wl_nm: %s" % {a: sorted(v, key=repr) for a, v in trims.items()})

    # ---- 5.5
    def env_of(self, label, d, rec, jobs, rows):
        g = self.g
        try:
            jenv = self.json(os.path.join(d, "JENV.json"))
            eid = self.inputs[norm(os.path.join(d, "JENV.json"))]
        except Exception as e:  # noqa: BLE001
            self.bad("5.5a", "%s: no JENV.json: %r" % (label, e))
            return
        if not (rec.get("environment_id") == eid == g.get("environment_id")):
            self.bad("5.5a", "%s: environment id recorded %s, JENV.json %s, gate %s" % (label, rec.get("environment_id"), eid, g.get("environment_id")))
        pin = rec.get("pin") or {}
        if pin.get("id") != g["pin"].get("id") or pin.get("manifest_sha256") != g["pin"].get("manifest_sha256"):
            self.bad("5.5a", "%s: pin %s, gate %s / %s" % (label, pin, g["pin"].get("id"), g["pin"].get("manifest_sha256")))
        tpl = (jenv.get("kicad_config_template") or {}).get("listing_sha256")
        seen = set()
        for j in jobs:
            seen.add(j.get("id"))
            if j.get("environment_id") != eid:
                self.bad("5.5a", "%s: job %s environment id %s" % (label, j.get("id"), j.get("environment_id")))
            kc = j.get("kcfg")
            if not isinstance(kc, dict) or not kc:
                self.bad("5.5a", "%s: job %s has no config copy record" % (label, j.get("id")))
            else:
                for k, v in kc.items():
                    if not tpl or (v or {}).get("listing_sha256") != tpl:
                        self.bad("5.5a", "%s: job %s copy %s listing hash %s, template %s" % (label, j.get("id"), k, (v or {}).get("listing_sha256"), tpl))
            ra = self.runargs.get((label, j.get("id")))
            if isinstance(ra, dict) and isinstance(ra.get("kcfg"), dict):
                for k, v in ra["kcfg"].items():
                    if not tpl or (v or {}).get("listing_sha256") != tpl:
                        self.bad("5.5a", "%s: job %s run record copy %s listing hash %s, template %s" % (
                            label, j.get("id"), k, (v or {}).get("listing_sha256"), tpl))
            pc = j.get("pin_check")
            if not isinstance(pc, dict) or pc.get("ok") is not True:
                self.bad("5.5c", "%s: job %s pin check %r" % (label, j.get("id"), pc))
            # M15 (J_A.md:258): each job records the kicad-cli binary's sha256 and version line; = JENV.json's
            kc = j.get("kicad_cli") if isinstance(j.get("kicad_cli"), dict) else {}
            jk = jenv.get("kicad") or {}
            if not kc.get("sha256") or kc.get("sha256") != jk.get("cli_sha256") or kc.get("version") != jk.get("cli_version"):
                self.bad("5.5d", "%s: job %s kicad-cli %r, JENV.json sha256 %s version %r" % (
                    label, j.get("id"), j.get("kicad_cli"), jk.get("cli_sha256"), jk.get("cli_version")))
        for bid, r in rows.items():
            if not kind7(r) and bid not in seen:
                self.bad("5.5a", "%s: %s has no job in the job ledger" % (label, bid))
            pc = r.get("pin_check")
            if isinstance(pc, dict) and pc.get("ok") is False:
                self.bad("5.5c", "%s: %s: row records a failed pin check %r" % (label, bid, pc))
            if has_result(r) and bid not in self.pin_dropped() | self.pin_held():   # such a row is 5.3a's FAIL
                pb = (self.man.get("boards") or {}).get(bid)
                if not pb:
                    self.bad("5.5b", "%s: %s not in the pin" % (label, bid))
                    continue
                jv = pb.get("judged") or {}
                rf, jf = drc_compare_form(r), drc_compare_form(jv)   # CAP-L: a capped type's counts compare as "capped"
                for k in REF_KEYS:
                    if rf.get(k) != jf.get(k) or k not in jv:
                        self.bad("5.5b", "%s: %s: %s %r, pin %r" % (label, bid, k, r.get(k), jv.get(k)))
                if r.get("wl_ref_trim_src") not in TRIM_SRC:
                    self.bad("5.5b", "%s: %s: wl_ref_trim_src %r" % (label, bid, r.get("wl_ref_trim_src")))
                # M53 / M48 (K, coordinator 12:5x; JM 1.4, 1.8): the pin fields bench.augment writes from the seal. The
                # pin's KiCad length of human_trim.routes (C3 takes the smaller), on the row and in the pin's judged
                # values, equal; the manifest board's marks, equal (evaluate_row reads them: one build, unstable)
                if "wl_ref_trim_kicad_mm" not in r or "wl_ref_trim_kicad_mm" not in jv \
                        or r.get("wl_ref_trim_kicad_mm") != jv.get("wl_ref_trim_kicad_mm"):
                    self.bad("5.5b", "%s: %s: wl_ref_trim_kicad_mm %s, pin %s" % (
                        label, bid, repr(r["wl_ref_trim_kicad_mm"]) if "wl_ref_trim_kicad_mm" in r else "absent",
                        repr(jv["wl_ref_trim_kicad_mm"]) if "wl_ref_trim_kicad_mm" in jv else "absent"))
                if not isinstance(r.get("ref_marks"), list) or r["ref_marks"] != list(pb.get("marks") or []):
                    self.bad("5.5b", "%s: %s: ref_marks %r, the pin board's marks %r" % (
                        label, bid, r.get("ref_marks", "absent"), pb.get("marks") or []))

    def c55b_unstable(self):
        """M48 (J_A.md:91, J_B.md:227): on a board the pin marks "reference unstable" every row with a result holds
        both builds' reference values (ref2_<key> = the manifest's checker.judged) and both fab_floor outputs
        (fab_floor_build2, fab_floor_by_type_build2), and evaluate_row read both: for c2, c3 and all4 its verdict on the
        row is the stricter of its verdicts on build 1 alone and on build 2 alone. A board marked "reference unstable,
        one build" has one build (AUDIT_HELPS_CHECK M46; the read-out never passes C2 or C3 on it).
        The register's further value sets (K, coordinator 12:2x; M45 / M48, JM 1.5 / 1.8): every row with a result
        carries in ref_register_sets exactly the sets the register's confirmed entries up to its pin_confirm_seq gave the
        board, the two builds' excluded (absent read as none); on a board with such sets, or marked unstable, evaluate_row
        on the row is the stricter of its verdicts on each value set alone (build 1, build 2, each register set with
        build 1's fab output; no set alone carries ref2_*, *_build2, ref_register_sets or ref_marks)."""
        boards = self.man.get("boards") or {}
        b = self.bench
        reg = self.register_entries()
        for lab, d, rows, _, _ in self.all_rows():
            for bid, r in rows.items():
                pb = boards.get(bid) or {}
                if not has_result(r):
                    continue
                unstable = "reference unstable" in (pb.get("marks") or [])
                # the register's further value sets (K, coordinator 12:2x; M45 / M48, JM 1.5 / 1.8): the row's
                # ref_register_sets (absent: none) = the sets the register's confirmed entries up to the row's
                # pin_confirm_seq added for the board, the two builds' excluded, in order, each once
                want_sets = self.register_sets(reg, r.get("pin_confirm_seq"), bid, pb, unstable)
                got_sets = r.get("ref_register_sets", [])
                if got_sets != want_sets:
                    self.bad("5.5b", "%s: %s: ref_register_sets %s, the register at seq %r holds %s" % (
                        lab, bid, json.dumps(got_sets)[:200], r.get("pin_confirm_seq"), json.dumps(want_sets)[:200]))
                if not unstable and not want_sets:
                    continue
                miss, two = [], None
                if unstable:
                    chk = ((pb.get("checker") or {}).get("judged")) or {}
                    if not chk:
                        self.bad("5.5b", "%s: %s: the pin marks it unstable but holds no checker build" % (lab, bid))
                        continue
                    miss = [k for k in chk if ("ref2_" + k) not in r]
                    # CAP-L: the second build's values in drc_compare_form (a capped type's counts compare as "capped")
                    f2 = drc_compare_form({k: r["ref2_" + k] for k in chk if ("ref2_" + k) in r})
                    fc = drc_compare_form(chk)
                    bad2 = [k for k in chk if ("ref2_" + k) in r and f2.get(k) != fc.get(k)]
                    if miss:
                        self.bad("5.5b", "%s: %s: unstable board, the row lacks the second build's %s" % (lab, bid, ["ref2_" + k for k in miss]))
                    if bad2:
                        self.bad("5.5b", "%s: %s: ref2_ values are not the pin checker build's: %s" % (lab, bid, bad2))
                    if not isinstance(r.get("fab_floor_build2"), dict) or not isinstance(r.get("fab_floor_by_type_build2"), dict):
                        self.bad("5.5b", "%s: %s: unstable board, the row lacks the second fab_floor output" % (lab, bid))
                    if miss or not isinstance(r.get("fab_floor_by_type_build2"), dict):
                        continue
                if b is None:
                    continue
                # each value set alone: no ref2_*, no *_build2, no register sets and no marks on it
                one = {k: v for k, v in r.items() if not k.startswith("ref2_") and not k.endswith("_build2")
                       and k not in ("ref_register_sets", "ref_marks")}
                alone = [("build 1", one)]
                if unstable:
                    two = dict(one)
                    two.update({k: r["ref2_" + k] for k in chk})
                    two["fab_floor"], two["fab_floor_by_type"] = r.get("fab_floor_build2"), r.get("fab_floor_by_type_build2")
                    alone.append(("build 2", two))
                for i, s in enumerate(want_sets):   # with build 1's fab output (fab_floor reads no register value)
                    x = {k: v for k, v in one.items() if k not in JUDGED9}
                    x.update(s)
                    alone.append(("register set %d" % (i + 1), x))
                try:
                    hs = b.human_stats(os.path.join(d, "boards", bid)) if hasattr(b, "human_stats") else None
                    e = b.evaluate_row(r, human=hs or {})
                    es = [(n, b.evaluate_row(x, human=hs or {})) for n, x in alone]
                except Exception as ex:  # noqa: BLE001
                    self.bad("5.5b", "%s: %s: evaluate_row on the value sets raised %r" % (lab, bid, ex))
                    continue
                for k in ("c2", "c3", "all4"):
                    if e.get(k) != all(bool(x.get(k)) for _, x in es):
                        self.bad("5.5b", "%s: %s: evaluate_row %s = %r on the row, %s alone: it did not read every value "
                                         "set" % (lab, bid, k, e.get(k), ", ".join("%r on %s" % (x.get(k), n) for n, x in es)))

    def register_entries(self):
        """The confirmation register's entries (REF_PIN_<pin id>.confirm.json beside the manifest; [] when there is none
        or it cannot be read: 5.5e reports that)."""
        g = self.g
        p = os.path.join(os.path.dirname(g["pin"]["manifest"]), "REF_PIN_%s.confirm.json" % g["pin"].get("id"))
        if not os.path.exists(p):
            return []
        try:
            with open(p, encoding="utf-8") as f:
                return [e for e in (json.load(f).get("entries") or []) if isinstance(e, dict)]
        except Exception:  # noqa: BLE001
            return []

    @staticmethod
    def register_sets(entries, seq, bid, pb, unstable):
        """The board's value sets in the register's state after entry `seq`, folded from the entries (never from the
        file's top-level summary): every judged set a confirmed entry's register_add gave the board (an entry that is
        not confirmed adds none, PIN_SCHEMA_AUDIT reading 14), in order, each once, with the nine judged keys, other
        than the manifest's judged and, on a board marked unstable, the checker's. CAP-L (pin_tool._fold / _vkey, pin1
        bc5523d): "once" and "other than" in drc_compare_form, the first raw set of each form kept (an overshoot of a
        capped type alone adds no set)."""
        if not isinstance(seq, int) or isinstance(seq, bool):
            seq = 0

        def norm(j):
            return {k: j.get(k) for k in JUDGED9} if isinstance(j, dict) else None
        have = [norm(pb.get("judged"))] + ([norm((pb.get("checker") or {}).get("judged"))] if unstable else [])
        seen = [drc_compare_form(j) for j in have]
        out = []
        for e in entries:
            if not isinstance(e.get("seq"), int) or e["seq"] > seq or e.get("result") != "confirmed":
                continue
            for v in ((e.get("register_add") or {}).get(bid) or []):
                j = norm((v or {}).get("judged"))
                if j is not None and drc_compare_form(j) not in seen:
                    seen.append(drc_compare_form(j))
                    out.append(j)
        return out

    def c55f(self):
        """The KiCad language (RULES_GAPS 18:18, 18:23; PIN_SCHEMA_AUDIT.md 7a; J via coordinator 22:25): every row
        records kicad_language, equal to the pin manifest's built.kicad_language and to its job's config copy records'
        kicad_language (the row's comes from the job's judge copy). On the PC it is a language: not empty, not
        "Default"; off the PC all of them are null."""
        built = (self.man or {}).get("built") or {}
        if "kicad_language" not in built:
            self.bad("5.5f", "the pin manifest records no built.kicad_language")
        want = built.get("kicad_language")
        if want is not None and (not isinstance(want, str) or want.strip().lower() in ("", "default")):
            self.bad("5.5f", "the pin's built.kicad_language %r names no language" % (want,))
        groups = [(arm, st["jobs"], st["final"]) for arm, st in self.sets.items()]
        groups += [("rejudged %s" % st["dir"], st["jobs"], st["final"]) for st in self.rj]
        for lab, jobs, rows in groups:
            jl = first_job(jobs)   # the first row's job (J's scan 39; was the id's last job)
            for bid, r in rows.items():
                if kind7(r):
                    continue
                if "kicad_language" not in r:
                    self.bad("5.5f", "%s: %s: the row records no kicad_language" % (lab, bid))
                    continue
                v = r.get("kicad_language")
                if v != want:
                    self.bad("5.5f", "%s: %s: kicad_language %r, the pin's %r" % (lab, bid, v, want))
                if v is not None and (not isinstance(v, str) or v.strip().lower() in ("", "default")):
                    self.bad("5.5f", "%s: %s: kicad_language %r names no language" % (lab, bid, v))
                kc = (jl.get(bid) or {}).get("kcfg")
                if not isinstance(kc, dict) or not kc:
                    continue   # 5.5a FAILs a job without config copy records
                for name, rec in kc.items():
                    if not isinstance(rec, dict) or "kicad_language" not in rec:
                        self.bad("5.5f", "%s: job %s config copy %s records no kicad_language" % (lab, bid, name))
                    elif rec.get("kicad_language") != v:
                        self.bad("5.5f", "%s: %s: config copy %s kicad_language %r, the row's %r" % (
                            lab, bid, name, rec.get("kicad_language"), v))

    def c55e(self):
        """The confirmation register's state fixed at the look's start (coordinator 18:25; M59 AM:736, M65 AM:759;
        register REF_PIN_<pin id>.confirm.json beside the manifest, PIN_SCHEMA_AUDIT.md 4.): where a register exists,
        every row records the register seq its look started at (row "pin_confirm_seq", J 18:37), one seq per set, not
        beyond the register's last entry; a run whose pack is not the pack that built the pin must be confirmed for the
        pin's set among entries 1..seq (folded from the entries, never from the file's top-level summary). A later
        confirmation never changes an existing row's verdict."""
        g = self.g
        reg_path = os.path.join(os.path.dirname(g["pin"]["manifest"]), "REF_PIN_%s.confirm.json" % g["pin"].get("id"))
        built = (self.man or {}).get("built") or {}
        bpack = built.get("pack") if isinstance(built.get("pack"), dict) else {}
        set_name = (self.man or {}).get("set") or built.get("set")
        reg = None
        if os.path.exists(reg_path):
            reg = self.guard("5.5e", "the confirmation register %s" % reg_path, self.json, reg_path)
            if not isinstance(reg, dict):
                return
        entries = (reg or {}).get("entries") or []
        last = max([e.get("seq") for e in entries if isinstance(e.get("seq"), int)] or [0])
        groups = [(arm, st["cfg"].get("code"), st["final"]) for arm, st in self.sets.items() if st["cfg"]]
        groups += [("rejudged %s" % st["dir"], st["run"].get("code"), st["final"]) for st in self.rj]
        for lab, code, rows in groups:
            try:
                psha = sha256_file(os.path.join(code, "PACKAGE.json"))
            except Exception as e:  # noqa: BLE001
                self.bad("5.5e", "%s: the run's PACKAGE.json is unreadable: %r" % (lab, e))
                continue
            own = bool(bpack) and bpack.get("package_sha256") == psha
            if reg is None:
                if bpack and not own:
                    self.bad("5.5e", "%s: the pin was built by pack %s, the run's is another, and there is no "
                                     "confirmation register" % (lab, bpack.get("tag")))
                # K, coordinator 12:5x (M48 / M59): every row records the register's state at the look's start; with no
                # register that is seq 0 (run_set pin_register)
                for bid, r in rows.items():
                    if kind7(r):
                        continue
                    s = r.get("pin_confirm_seq")
                    if s != 0 or isinstance(s, bool):
                        self.bad("5.5e", "%s: %s: no confirmation register, the row records pin_confirm_seq %s (want 0)" % (
                            lab, bid, repr(s) if "pin_confirm_seq" in r else "absent"))
                continue
            seqs = {}
            for bid, r in rows.items():
                if kind7(r):
                    continue
                s = r.get("pin_confirm_seq")
                if not isinstance(s, int) or isinstance(s, bool) or s < 0:
                    self.bad("5.5e", "%s: %s records no register seq (pin_confirm_seq %r)" % (lab, bid, s))
                    continue
                seqs.setdefault(s, []).append(bid)
            if len(seqs) > 1:
                self.bad("5.5e", "%s: rows record more than one register seq: %s" % (lab, sorted(seqs)))
            for s in sorted(seqs):
                if s > last:
                    self.bad("5.5e", "%s: rows record register seq %d, the register's last is %d" % (lab, s, last))
                    continue
                if own:
                    continue
                ok = any(isinstance(e.get("seq"), int) and e["seq"] <= s and e.get("result") == "confirmed"
                         and e.get("set") == set_name and (e.get("pack") or {}).get("package_sha256") == psha for e in entries)
                if not ok:
                    self.bad("5.5e", "%s: the run's pack is not confirmed for set %r at register seq %d" % (lab, set_name, s))

    def c55(self):
        for arm, st in self.sets.items():
            if st["cfg"]:
                self.env_of(arm, st["dir"], st["cfg"], st["jobs"], st["final"])
        for st in self.rj:
            self.env_of("rejudged %s" % st["dir"], st["dir"], st["run"], st["jobs"], st["final"])

    # ---- 5.6
    def c56(self):
        def strip(d):
            return {k: v for k, v in (d or {}).items() if k not in PER_JOB_KEYS and k not in PATH_KEYS}
        for arm, st in self.sets.items():
            gs, cfg = st["gate"], st["cfg"]
            want = strip(gs.get("env_pcbr"))
            if "env_pcbr" not in cfg or strip(cfg.get("env_pcbr")) != want:
                self.bad("5.6a", "%s: set.json env_pcbr %r, gate %r" % (arm, cfg.get("env_pcbr"), want))
            if (cfg.get("env") or {}) != (gs.get("set_env") or {}):
                self.bad("5.6b", "%s: set.json env %r, gate %r" % (arm, cfg.get("env"), gs.get("set_env")))
            for bid, r in st["final"].items():
                if kind7(r):
                    continue
                if "run_env_pcbr" not in r or strip(r.get("run_env_pcbr")) != want:
                    self.bad("5.6a", "%s: %s: run_env_pcbr %r" % (arm, bid, r.get("run_env_pcbr")))
                if has_result(r):
                    for p, v in (gs.get("switch") or {}).items():
                        if get_path(r, p) != v:
                            self.bad("5.6b", "%s: %s: %s = %r, gate %r" % (arm, bid, p, get_path(r, p), v))

    def c56a_jobs(self):
        """M62 (K_B.md:245, J_B.md:195): the PCBR_ comparison on every job's run record; PCBR_KICAD_JOBDIR set on
        every job, inside that job's directory; the path keys equal across the arms per board; no PCBR_TEST_ key."""
        def inside(p, d):
            if not p or not d:
                return False
            p, d = norm(str(p)), norm(str(d))
            return p == d or p.startswith(d.rstrip("\\/") + os.sep)
        paths = {}
        for lab, d, ids in self.job_lists():
            is_arm = lab in self.sets
            jobs = self.sets[lab]["jobs"] if is_arm else [st for st in self.rj if "rejudged %s" % st["dir"] == lab][0]["jobs"]
            jd = {i: j.get("job_dir") for i, j in first_job(jobs).items()}   # the first row's job (was the last)
            want = {k: v for k, v in (self.sets[lab]["gate"].get("env_pcbr") or {}).items()
                    if k not in PER_JOB_KEYS and k not in PATH_KEYS} if is_arm else None
            for bid in ids:
                ra = self.runargs.get((lab, bid))
                env = ra.get("env") if isinstance(ra, dict) and isinstance(ra.get("env"), dict) else None
                if env is None:
                    continue   # 5.6c FAILs a missing or malformed record
                pc = {k: v for k, v in env.items() if str(k).startswith("PCBR_")}
                if want is not None:
                    got = {k: v for k, v in pc.items() if k not in PER_JOB_KEYS and k not in PATH_KEYS}
                    if got != want:
                        self.bad("5.6a", "%s: job %s run record PCBR_ keys %r, gate %r" % (lab, bid, got, want))
                if not inside(pc.get("PCBR_KICAD_JOBDIR"), jd.get(bid)):
                    self.bad("5.6a", "%s: job %s PCBR_KICAD_JOBDIR %r is not inside its job directory %r" % (
                        lab, bid, pc.get("PCBR_KICAD_JOBDIR"), jd.get(bid)))
                r = (self.sets[lab]["final"] if is_arm else {}).get(bid) or {}
                rj = (r.get("run_env_pcbr") or {}).get("PCBR_KICAD_JOBDIR") if isinstance(r.get("run_env_pcbr"), dict) else None
                if rj is not None and not inside(rj, jd.get(bid)):
                    self.bad("5.6a", "%s: %s row PCBR_KICAD_JOBDIR %r is not inside its job directory %r" % (lab, bid, rj, jd.get(bid)))
                if is_arm:
                    paths.setdefault((bid, "run record"), {})[lab] = pc
                    if isinstance(r.get("run_env_pcbr"), dict) and not kind7(r):
                        paths.setdefault((bid, "row"), {})[lab] = r["run_env_pcbr"]
        # the path keys (and the one worker's lock) are equal across the arms on a board both arms ran
        for (bid, src), per in sorted(paths.items()):
            if len(per) < 2:
                continue
            for k in PATH_KEYS + ("PCBR_KICAD_LOCK",):
                vals = {a: e.get(k) for a, e in per.items()}
                if any(v is not None for v in vals.values()) and len(set(map(str, vals.values()))) > 1:
                    self.bad("5.6a", "%s: %s %s differs between the arms: %r" % (bid, src, k, vals))
        # any PCBR_TEST_ key on a scored run: gate, set.json, rows, run records
        seen = set()
        for arm, st in self.sets.items():
            for src, e in [("gate", st["gate"].get("env_pcbr")), ("set.json", st["cfg"].get("env_pcbr"))] + \
                    [("row %s" % i, r.get("run_env_pcbr")) for i, r in st["final"].items()]:
                for k in (e or {}) if isinstance(e, dict) else {}:
                    if str(k).startswith("PCBR_TEST_"):
                        seen.add("%s %s %s" % (arm, src, k))
        for (lab, bid), ra in self.runargs.items():
            for k in ((ra or {}).get("env") or {}) if isinstance((ra or {}).get("env"), dict) else {}:
                if str(k).startswith("PCBR_TEST_"):
                    seen.add("%s job %s %s" % (lab, bid, k))
        for x in sorted(seen):
            self.bad("5.6a", "a PCBR_TEST_ key on a scored run: %s" % x)

    def c56e(self):
        """M14 (AUDIT_MERGED AM:264): in a set printed against the human or used in a claim, every counted row has
        human_ref false and no leak-lifting key set (PCBR_HUMAN_REF, PCBR_ROLE_HUMAN and every key of ingest.py's
        closed LEAK_KEYS), unless the gate prints that set apart ("human_informed": true)."""
        try:
            leak = set(HUMAN_KEYS) | set(leak_keys_of(self.code))
        except Exception as e:  # noqa: BLE001
            self.bad("5.6e", "the read-out code's ingest.py has no closed LEAK_KEYS list: %r" % (e,))
            leak = set(HUMAN_KEYS)
        def keys(d):
            return sorted(k for k in (d or {}) if k in leak) if isinstance(d, dict) else []
        groups = [(arm, st["gate"].get("human_informed") is True, st["cfg"], st["final"]) for arm, st in self.sets.items()]
        groups += [("rejudged %s" % st["dir"], (self.sets.get(st["gate"].get("primary")) or {}).get("gate", {}).get("human_informed") is True,
                    {}, st["final"]) for st in self.rj]
        for lab, apart, cfg, rows in groups:
            if apart:
                continue
            for src in ("env_pcbr", "env"):
                if keys(cfg.get(src)):
                    self.bad("5.6e", "%s: set.json %s sets %s" % (lab, src, keys(cfg.get(src))))
            for bid, r in rows.items():
                if kind7(r):
                    continue
                if r.get("human_ref") is not False:
                    self.bad("5.6e", "%s: %s: human_ref %r (a counted row must record false)" % (lab, bid, r.get("human_ref")))
                for src in ("run_env_pcbr", "run_env"):
                    if keys(r.get(src)):
                        self.bad("5.6e", "%s: %s: %s sets %s" % (lab, bid, src, keys(r.get(src))))
            for (l2, bid), ra in self.runargs.items():
                if l2 == lab and isinstance(ra, dict) and keys(ra.get("env")):
                    self.bad("5.6e", "%s: job %s run record sets %s" % (lab, bid, keys(ra.get("env"))))

    def c51p(self):
        """M14 (AUDIT_MERGED M14; final JM 5.1 "A table run has a plan": one plan gives one run; a second run of the
        same plan is "unplanned, not judged" unless the first failed validity, and then both are kept and the cause is
        named; 5.6 "Both arms of every look are run in one run").
        The register is run_set's as built 01:27 (J's build log, "Field names for J2" 2 "As built 01:27"; judge link 1
        bf905be box/run_set.py plan_line / plan_run_lines / plan_write; R2-15). Every `start --plan` (or the shared pool,
        for all arms at once) appends one line to the machine's <data root>/runs/PLAN_RUNS.jsonl (the gate's
        "plan_runs") and to <root>/PLAN_RUNS.jsonl:
            {kind, t, host, plan, plan_sha256, plan_commit, run_id, root, resume, pack, pcbr_sha256, queue_sha256,
             ids_sha256, environment_id, pin, rerun_of, run_roots, plan_run, arm_of}
        Per set dir:
        - its lines (root = the dir, either register) are all in its own copy;
        - the set's start is its one non-resume line with set.json's run_id, and a plan_commit is on it ("committed
          before its first row");
        - every later line of the dir resumes it: resume true, the same run_id, plan_run, arm_of and run_roots;
        - the start and its resumes name the gate's plan file by sha256 (set.json's plan_sha256 too) and the dir's id
          list by ids_sha256.
        The arms are one run:
        - their starts share one plan_run;
        - exactly one of them is the run's first start (arm_of null, run_id = plan_run), and each other names it in
          arm_of {run_id, root, t};
        - every start's run_roots are the gate's set dirs.
        Earlier runs: the runs of the plan on the board list are its non-resume lines grouped by plan_run, and a line
        without plan_run (before 01:27) is a run of its own. A run's dirs are its first start's run_roots. An earlier run
        is another group whose first start is before this run's; it may sit in the same dirs (a --restart). When there is
        one:
        - the first start's rerun_of names the latest earlier run (its first start's run_id and root, and its plan_run);
        - every arm's start carries that rerun_of;
        - the named valid.json (sha256 = valid_sha256, verdict FAIL) has the named run's rows.jsonl files in covered_rows;
        - every earlier run is covered by such a FAIL valid.json, followed back through the earlier runs' own
          rerun_of."""
        g = self.g
        reg, plan = g.get("plan_runs"), g.get("plan")
        if not reg or not plan:
            self.bad("5.1p", "the gate names no %s" % " and no ".join(
                n for n, v in (("plan register (plan_runs)", reg), ("plan file (plan)", plan)) if not v))
            return
        psha = self.guard("5.1p", "the plan file %s" % plan, self.sha, plan)
        machine = self.guard("5.1p", "the machine's plan register %s" % reg, self.jsonl, reg)
        if psha is None or machine is None:
            return

        def root(x):
            return norm(x["root"]) if isinstance(x.get("root"), str) else None

        def key(x):
            return json.dumps(x, sort_keys=True)

        def tkey(x):
            return x.get("t") if isinstance(x.get("t"), str) else ""
        lines, seen, own = [], set(), {}

        def add(xs):
            for x in xs:
                if isinstance(x, dict) and key(x) not in seen:
                    seen.add(key(x))
                    lines.append(x)
        add(machine)
        for arm, st in self.sets.items():
            op = os.path.join(st["dir"], "PLAN_RUNS.jsonl")
            own[arm] = self.guard("5.1p", "%s: the set's own plan register %s" % (arm, op), self.jsonl, op)
            add(own[arm] or [])
        mine = {norm(st["dir"]) for st in self.sets.values()}

        def prun(x):   # a line's run of the plan (R2-15): plan_run; a line from before 01:27 is a run of its own
            return x.get("plan_run") or x.get("run_id")

        def dirs(x):   # a run's set dirs: its first start's run_roots; a line from before 01:27: its root
            rr = x.get("run_roots")
            if isinstance(rr, list) and rr:
                return {norm(r) for r in rr if isinstance(r, str)}
            return {root(x)} - {None}

        def rows_in(ds, cov):
            return bool(ds) and all(norm(os.path.join(r, "rows.jsonl")) in cov for r in ds)
        starts, isha = {}, {}
        for arm, st in self.sets.items():
            d, cfg = norm(st["dir"]), st["cfg"]
            if cfg.get("plan_sha256") != psha:
                self.bad("5.1p", "%s: set.json plan_sha256 %r, the plan file %s is %s" % (arm, cfg.get("plan_sha256"), plan, psha))
            try:
                isha[arm] = ids_sha256(queue_ids(cfg))
            except Exception:  # noqa: BLE001  (an unreadable queue is 5.3a's FAIL)
                isha[arm] = None
            xs = sorted((x for x in lines if root(x) == d), key=tkey)
            if own[arm] is not None:
                ok = {key(x) for x in own[arm] if isinstance(x, dict)}
                for x in machine:
                    if isinstance(x, dict) and root(x) == d and key(x) not in ok:
                        self.bad("5.1p", "%s: the start at %s (run %r) is in the machine register, not in the set's own "
                                         "PLAN_RUNS.jsonl" % (arm, x.get("t"), x.get("run_id")))
            ss = [x for x in xs if not x.get("resume") and x.get("run_id") == cfg.get("run_id")]
            if len(ss) != 1:
                self.bad("5.1p", "%s: %d starts of set.json's run %r in %s in the plan registers (want 1; none: the set "
                                 "did not start under the plan)" % (arm, len(ss), cfg.get("run_id"), st["dir"]))
                if not ss:
                    continue
            s = starts[arm] = ss[0]
            later = xs[xs.index(s) + 1:]
            for x in [s] + later:
                if not tkey(x):
                    self.bad("5.1p", "%s: a start (run %r) records no time t" % (arm, x.get("run_id")))
                if x.get("plan_sha256") != psha:
                    self.bad("5.1p", "%s: the start at %s names plan sha256 %r, the plan file %s is %s" % (
                        arm, x.get("t"), x.get("plan_sha256"), plan, psha))
                if isha[arm] is not None and x.get("ids_sha256") != isha[arm]:
                    self.bad("5.1p", "%s: the start at %s names id list sha256 %r, the set's is %s" % (
                        arm, x.get("t"), x.get("ids_sha256"), isha[arm]))
            if not isinstance(s.get("plan_commit"), str) or not s.get("plan_commit"):
                self.bad("5.1p", "%s: the plan was not committed as it stood at the set's start (%s, plan_commit %r; "
                                 "JM 5.1 'committed before its first row')" % (arm, s.get("t"), s.get("plan_commit")))
            for x in later:
                if (x.get("resume") is not True or x.get("run_id") != s.get("run_id") or prun(x) != prun(s)
                        or x.get("arm_of") != s.get("arm_of") or dirs(x) != dirs(s)):
                    self.bad("5.1p", "%s: a later start (%s, run %r, resume %r, plan_run %r) is not a resume of the set's "
                                     "run %r: a second run of the plan in this set" % (
                                         arm, x.get("t"), x.get("run_id"), x.get("resume"), x.get("plan_run"), s.get("run_id")))
        if not starts:
            return
        # the arms are one run (R2-15): one plan_run, one first start, the others its arms, the gate's dirs declared
        runs = {arm: prun(s) for arm, s in starts.items()}
        if len(set(runs.values())) != 1 or None in runs.values():
            self.bad("5.1p", "the arms' starts are not one run: plan_run %s (a start without plan_run, written before "
                             "R2-15, is a run of its own; JM 5.6 'Both arms of every look are run in one run')" % runs)
            return
        P = next(iter(runs.values()))
        fs = [s for s in starts.values() if s.get("arm_of") is None and s.get("run_id") == P]
        if len(fs) != 1:
            self.bad("5.1p", "run %r has %d first starts among the arms (arm_of null, run_id = plan_run; want 1)" % (P, len(fs)))
            return
        F = fs[0]
        for arm, s in starts.items():
            ao = s.get("arm_of")
            if s is not F and not (isinstance(ao, dict) and ao.get("run_id") == F.get("run_id") and ao.get("t") == F.get("t")
                                   and isinstance(ao.get("root"), str) and norm(ao["root"]) == root(F)):
                self.bad("5.1p", "%s: its start's arm_of %r does not name the run's first start (run %r in %s, %s)" % (
                    arm, ao, F.get("run_id"), F.get("root"), F.get("t")))
            if dirs(s) != mine:
                self.bad("5.1p", "%s: its start declares the run's set dirs %s; the gate's are %s" % (arm, sorted(dirs(s)), sorted(mine)))
        t0 = tkey(F) or "~"
        # earlier runs of the plan on this board list: the other runs (by plan_run) whose first start is before F
        ids = {v for v in isha.values() if v is not None}
        groups = {}
        for x in lines:
            if not x.get("resume") and x.get("plan_sha256") == psha and x.get("ids_sha256") in ids and prun(x) != P:
                groups.setdefault(prun(x), []).append(x)
        earlier = {}
        for k, xs in groups.items():
            xs.sort(key=tkey)
            if not tkey(xs[0]) or tkey(xs[0]) < t0:
                earlier[k] = xs
        if not earlier:
            return
        last = max(earlier, key=lambda k: tkey(earlier[k][0]))
        lf = earlier[last][0]
        ro = F.get("rerun_of")
        if not isinstance(ro, dict):
            self.bad("5.1p", "the plan already ran on this board list (run %r, first start %s in %s, %s) and this run's "
                             "first start names no rerun_of: 'unplanned, not judged' (JM 5.1)" % (last, lf.get("run_id"), lf.get("root"), lf.get("t")))
            return
        if ro.get("run_id") != lf.get("run_id") or root(ro) != root(lf) or ("plan_run" in ro and ro.get("plan_run") != last):
            self.bad("5.1p", "rerun_of names run %r (start %r in %r); the plan's latest earlier run is %r (first start %r in %s)" % (
                ro.get("plan_run"), ro.get("run_id"), ro.get("root"), last, lf.get("run_id"), lf.get("root")))
        for arm, s in starts.items():
            if key({"r": s.get("rerun_of")}) != key({"r": ro}):
                self.bad("5.1p", "%s: its start does not carry the run's rerun_of (every start of a rerun names the failed run)" % arm)
        covered, done, todo = set(), set(), [("this run", ro)]
        while todo:
            who, r = todo.pop()
            vj = r.get("valid_json")
            if not isinstance(vj, str) or not vj:
                self.bad("5.1p", "%s: rerun_of names no valid.json" % who)
                continue
            if norm(vj) in done:
                continue
            done.add(norm(vj))
            v = self.guard("5.1p", "%s: rerun_of's valid.json %s" % (who, vj), self.json, vj)
            if v is None:
                continue
            if self.inputs.get(norm(vj)) != r.get("valid_sha256"):
                self.bad("5.1p", "%s: the valid.json %s has sha256 %s, rerun_of says %r" % (
                    who, vj, self.inputs.get(norm(vj)), r.get("valid_sha256")))
                continue
            if not isinstance(v, dict) or v.get("verdict") != "FAIL":
                self.bad("5.1p", "%s: rerun_of's valid.json %s says %r: the earlier run did not fail validity, so this run "
                                 "is 'unplanned, not judged' (JM 5.1)" % (who, vj, v.get("verdict") if isinstance(v, dict) else v))
                continue
            cov = {norm(p) for p in (v.get("covered_rows") or []) if isinstance(p, str)}
            k = r.get("plan_run") or r.get("run_id")
            if not rows_in(dirs(earlier[k][0]) if k in earlier else {root(r)} - {None}, cov):
                self.bad("5.1p", "%s: rerun_of's valid.json %s did not check the rows of run %r (start %r in %r)" % (
                    who, vj, k, r.get("run_id"), r.get("root")))
                continue
            for k2, xs in earlier.items():
                if k2 not in covered and rows_in(dirs(xs[0]), cov):
                    covered.add(k2)
                    if isinstance(xs[0].get("rerun_of"), dict):
                        todo.append(("run %s" % k2, xs[0]["rerun_of"]))
        for k in sorted(set(earlier) - covered, key=str):
            self.bad("5.1p", "the plan's earlier run %r (first start %s in %s) is not shown to have failed validity: no "
                             "FAIL valid.json named through rerun_of checked its rows" % (k, earlier[k][0].get("run_id"), earlier[k][0].get("root")))

    def c56f(self):
        """M04 (AM:224, "How the arms run"): one run, one pool: a board's two jobs on the same worker back to back, the
        first arm alternating by board (or the gate's "job_order"); the arms' set.json agree in RUN_SAME; the bench
        timeout is the gate's; set.json's pool records the ledger, the worker count and the job order, and the ledger
        matches them."""
        sts = [(arm, st) for arm, st in self.sets.items() if st["cfg"]]
        if not sts:
            return
        for k in RUN_SAME:
            vals = {arm: st["cfg"].get(k, "<absent>") for arm, st in sts}
            if len({json.dumps(v, sort_keys=True) for v in vals.values()}) > 1:
                self.bad("5.6f", "set.json %s differs between the arms: %r" % (k, vals))
        if "timeout" not in self.g:
            self.bad("5.6f", "the gate states no bench timeout")
        for arm, st in sts:
            if "timeout" in self.g and st["cfg"].get("timeout") != self.g.get("timeout"):
                self.bad("5.6f", "%s: bench timeout %r, gate %r" % (arm, st["cfg"].get("timeout"), self.g.get("timeout")))
            # each job ran under one of its set's timeouts (run record timeout_s, coordinator 22:55)
            for (lab, bid), ra in self.runargs.items():
                if lab == arm and isinstance(ra, dict) and ra.get("timeout_s") not in (st["cfg"].get("timeout"), st["cfg"].get("timeout_hard")):
                    self.bad("5.6f", "%s: job %s timeout_s %r, set.json %r / %r" % (
                        arm, bid, ra.get("timeout_s"), st["cfg"].get("timeout"), st["cfg"].get("timeout_hard")))
        pools = {arm: st["cfg"].get("pool") if isinstance(st["cfg"].get("pool"), dict) else {} for arm, st in sts}
        for arm, p in pools.items():
            if not p.get("ledger"):
                self.bad("5.6f", "%s: ran outside a shared pool (set.json pool.ledger %r)" % (arm, p.get("ledger")))
        for k in ("ledger", "workers", "job_order"):
            vals = {arm: p.get(k) for arm, p in pools.items()}
            if len({json.dumps(v if k != "ledger" or v is None else norm(str(v))) for v in vals.values()}) > 1:
                self.bad("5.6f", "set.json pool.%s differs between the arms: %r" % (k, vals))
        p0 = pools[sts[0][0]]
        # an entry names its arm by the gate's label (the shared pool) or by the arm's set dir (run_set's own pool; L, M04)
        lab_of = {arm: arm for arm, _ in sts}
        lab_of.update({norm(st["dir"]): arm for arm, st in sts})

        def arm_label(x):
            return lab_of.get(x) or lab_of.get(norm(str(x))) or x
        order = [(arm_label(x[0]), x[1]) for x in (p0.get("job_order") or []) if isinstance(x, (list, tuple)) and len(x) == 2]
        if len(order) != len(p0.get("job_order") or []):
            self.bad("5.6f", "the job order has entries that are not [arm, id]")
        if self.g.get("job_order") is not None and order != [(arm_label(x[0]), x[1]) for x in self.g["job_order"]]:
            self.bad("5.6f", "set.json job order is not the gate's")
        # the jobs of the run: every arm's every board, each once, in the order
        want = {(lab, i) for lab, _, ids in self.job_lists() if lab in pools for i in ids}
        if len(set(order)) != len(order):
            self.bad("5.6f", "the job order lists a job twice")
        miss = sorted(want - set(order))
        if miss:
            self.bad("5.6f", "jobs not in the job order: %s" % miss)
        if self.g.get("job_order") is None and len(sts) > 1:   # one arm (a table): one job per board, nothing to pair
            boards, firsts = [], []
            for k in range(0, len(order), 2):
                pair = order[k:k + 2]
                if len(pair) != 2 or pair[0][1] != pair[1][1] or pair[0][0] == pair[1][0]:
                    self.bad("5.6f", "a board's two jobs are not back to back in the job order at %s" % (pair,))
                    break
                boards.append(pair[0][1])
                firsts.append(pair[0][0])
            for k in range(1, len(firsts)):
                if firsts[k] == firsts[k - 1]:
                    self.bad("5.6f", "the first arm does not alternate by board: %s and %s both start with %s" % (
                        boards[k - 1], boards[k], firsts[k]))
                    break
        led = p0.get("ledger")
        if not led or not os.path.exists(str(led)):
            if led:
                self.bad("5.6f", "pool ledger %s missing" % led)
            return
        ev = self.guard("5.6f", "pool ledger %s" % led, self.jsonl, led) or []
        arm_of = {norm(st["dir"]): arm for arm, st in sts}
        roots, starts = {}, []
        for e in ev:
            if e.get("event") == "start":
                roots[(e.get("q"), e.get("arm"), e.get("id"), e.get("attempt"))] = e.get("root")
                arm = arm_of.get(norm(str(e.get("root"))))
                if arm is None:
                    continue
                if not any(s[0] == arm and s[1] == e.get("id") for s in starts):
                    starts.append((arm, e.get("id"), e.get("slot")))
        if [(a, i) for a, i, _ in starts] != order:
            self.bad("5.6f", "the pool ledger's job order %s is not set.json's %s" % ([(a, i) for a, i, _ in starts], order))
        slots = {}
        for a, i, s in starts:
            slots.setdefault(i, {})[a] = s
        for i, per in sorted(slots.items()):
            if len(set(per.values())) > 1:
                self.bad("5.6f", "%s: the board's two jobs ran on different workers %r" % (i, per))
        nw = len({s for _, _, s in starts})
        if isinstance(p0.get("workers"), int) and nw > p0["workers"]:
            self.bad("5.6f", "the pool ran %d workers, set.json says %d" % (nw, p0["workers"]))
        per_slot = {}
        for a, i, s in starts:
            per_slot.setdefault(s, []).append(i)
        for s, seq in per_slot.items():
            for i in set(seq):
                at = [k for k, x in enumerate(seq) if x == i]
                if len(at) == 2 and at[1] != at[0] + 1:
                    self.bad("5.6f", "%s: the board's two jobs are not back to back on worker %s" % (i, s))
        self.c56f_resumed(ev, order, arm_of)

    def c56f_resumed(self, ev, order, arm_of):
        """v2 F9 in the shared pool (L; coordinator 11-17 13:1x: B; JM:329 "run again from fresh, both arms of its board
        back to back", :349): after each resume event of the pool ledger the starts follow the job order (the whole
        order, 5.6); each resumed pair the event names (jobs [first, second] in the board's arm order, kind partner or
        fresh) has its two jobs after it, in that order and of those kinds (a partner rerun: root = its own dir, set_root
        and partner true), on one worker back to back (between them on that worker only the first job's end or abort).
        Lists the partner reruns (valid.json partner_reruns: [arm, id, attempt, end | abort | None, error])."""
        def arm_at(e):
            r = e.get("set_root") if e.get("partner") else e.get("root")
            return arm_of.get(norm(str(r))) if r is not None else None
        self.partner_reruns = []
        for k, e in enumerate(ev):
            if e.get("event") == "start" and e.get("partner") and arm_at(e) is not None:
                a = arm_at(e)
                term = next((y for y in ev[k + 1:] if y.get("event") in ("end", "abort") and y.get("partner")
                             and y.get("id") == e.get("id") and y.get("attempt") == e.get("attempt") and arm_at(y) == a), None)
                self.partner_reruns.append([a, e.get("id"), e.get("attempt"), term.get("event") if term else None,
                                            (term or {}).get("error")])
        res = [k for k, e in enumerate(ev) if e.get("event") == "resume"]
        for n, k in enumerate(res):
            seg = ev[k + 1:res[n + 1] if n + 1 < len(res) else len(ev)]
            seq = [(arm_at(e), e.get("id")) for e in seg if e.get("event") == "start" and arm_at(e) is not None]
            want = [x for x in order if x in set(seq)]
            if seq != want:
                self.bad("5.6f", "after the resume at %s the starts %s are not in the job order %s" % (ev[k].get("t"), seq, want))
            for p in ev[k].get("pairs") or []:
                bid = p.get("id")
                jobs = p.get("jobs") or []
                arms = [arm_of.get(norm(str(j.get("root")))) for j in jobs]
                planned = [a for a, i in order if i == bid]
                if arms != planned:
                    self.bad("5.6f", "resumed pair %s: the resume names arms %s, the job order %s" % (bid, arms, planned))
                    continue
                ss = [(m, e) for m, e in enumerate(seg) if e.get("event") == "start" and e.get("id") == bid and arm_at(e) in arms]
                kinds = [j.get("kind") == "partner" for j in jobs]
                if [arm_at(e) for _, e in ss] != planned or [bool(e.get("partner")) for _, e in ss] != kinds:
                    self.bad("5.6f", "resumed pair %s: its starts after the resume %s, not %s in that order (partner %s)" % (
                        bid, [(arm_at(e), bool(e.get("partner"))) for _, e in ss], planned, kinds))
                    continue
                (m0, s0), (m1, s1) = ss
                if s0.get("slot") != s1.get("slot"):
                    self.bad("5.6f", "resumed pair %s: its two jobs ran on workers %s and %s" % (bid, s0.get("slot"), s1.get("slot")))
                    continue
                mid = [e for e in seg[m0 + 1:m1] if e.get("slot") == s0.get("slot") and e.get("event") in ("start", "end", "abort")]
                if [e.get("event") for e in mid] not in (["end"], ["abort"]) or mid[0].get("id") != bid:
                    self.bad("5.6f", "resumed pair %s: its two jobs are not back to back on worker %s (between them: %s)" % (
                        bid, s0.get("slot"), [(e.get("event"), arm_at(e), e.get("id")) for e in mid]))

    def c56q(self):
        """M05 (L; final RUN_RECORDS rule 6 lines 1-4): every arm job is timed (a bench timeout). Its run record has
        foreign_load (bool) and foreign {log, ..., samples, broken}; its last pre-start sample (FOREIGN.log, phase "pre",
        before its start in the pool ledger) is quiet (it did not start while a guard was broken); its in-job samples
        (phase "run", between its start and end) leave no gap above FOREIGN_GAP_S (the monitor ran); foreign_load is
        true exactly when one of them broke a guard, and samples / broken count them. A rejudged copy is not read here."""
        logs = {}

        def lines(p):
            if p not in logs:
                logs[p] = self.guard("5.6q", "FOREIGN.log %s" % p, self.jsonl, p) if os.path.exists(p) else None
            return logs[p]
        for arm, st in self.sets.items():
            led = (st["cfg"].get("pool") or {}).get("ledger") if isinstance(st["cfg"].get("pool"), dict) else None
            pev = (self.guard("5.6q", "pool ledger %s" % led, self.jsonl, led) or []) if led and os.path.exists(str(led)) else []
            me = norm(st["dir"])
            for lab, _, ids in self.job_lists():
                if lab != arm:
                    continue
                for bid in ids:
                    ra = self.runargs.get((arm, bid))
                    if not isinstance(ra, dict):
                        continue   # 5.6c fails a job without its record
                    fb = ra.get("foreign")
                    if not isinstance(ra.get("foreign_load"), bool) or not isinstance(fb, dict):
                        self.bad("5.6q", "%s: %s: the run record has no foreign_load / foreign (rule 6 line 4)" % (arm, bid))
                        continue
                    lp = str(fb.get("log") or "")
                    lp = lp if os.path.isabs(lp) else os.path.join(st["dir"], lp)
                    ls = [x for x in (lines(lp) or []) if isinstance(x, dict) and x.get("id") == bid]
                    s = e = None
                    for k, x in enumerate(pev):
                        if x.get("event") == "start" and x.get("id") == bid and norm(str(x.get("root") or "")) == me:
                            s, e = x, None
                            key = (x.get("q"), x.get("arm"), x.get("attempt"))
                            for y in pev[k + 1:]:
                                if y.get("event") == "end" and y.get("id") == bid and (y.get("q"), y.get("arm"), y.get("attempt")) == key:
                                    e = y
                                    break
                    ts = tsec(s.get("t")) if s else None
                    te = tsec(e.get("t")) if e else None
                    pre = [x for x in ls if x.get("phase") == "pre" and (ts is None or tsec(x.get("t")) <= ts)]
                    if not pre:
                        self.bad("5.6q", "%s: %s: no pre-start sample in %s" % (arm, bid, lp))
                    elif not pre[-1].get("ok"):
                        self.bad("5.6q", "%s: %s: started after a sample with a broken guard %s (rule 6)" % (arm, bid, pre[-1].get("broken")))
                    run = sorted((x for x in ls if x.get("phase") == "run" and (ts is None or tsec(x.get("t")) >= ts)
                                  and (te is None or tsec(x.get("t")) <= te)), key=lambda x: tsec(x.get("t")))
                    if ts is not None and te is not None:
                        pts = [ts] + [tsec(x.get("t")) for x in run] + [te]
                        gap = max(b - a for a, b in zip(pts, pts[1:]))
                        if gap > FOREIGN_GAP_S:
                            self.bad("5.6q", "%s: %s: %d s without a sample while the job ran (the monitor samples every "
                                             "60 s; rule 6 line 4)" % (arm, bid, gap))
                    nb = sum(1 for x in run if not x.get("ok"))
                    if ra["foreign_load"] != (nb > 0) or fb.get("samples") != len(run) or fb.get("broken") != nb:
                        self.bad("5.6q", "%s: %s: run record foreign_load %r (samples %r, broken %r), the samples show %d, "
                                         "%d broken" % (arm, bid, ra["foreign_load"], fb.get("samples"), fb.get("broken"), len(run), nb))

    def c56c(self):
        """M15 (K_A.md:145): every job of a scored set has its run record; between the arms and against the gate the
        argument lines are equal after the board id, the paths and the declared switch are taken out; the exe sha256
        values are equal (and the gate's when it states one). A rejudged copy's jobs: a record each, one argument line
        among them, the same exe."""
        gate_argv = self.g.get("argv")
        gexe = self.g.get("exe_sha256")
        rjs = {"rejudged %s" % st["dir"]: st for st in self.rj}
        for lab, d, ids in self.job_lists():
            is_arm = lab in self.sets
            if is_arm:
                cfg, jobs = self.sets[lab]["cfg"], self.sets[lab]["jobs"]
                eid = cfg.get("environment_id")
            else:
                cfg, jobs = {}, rjs[lab]["jobs"]
                eid = rjs[lab]["run"].get("environment_id")
            jl = first_job(jobs)   # the first row's job (J's scan 39; was the id's last job)
            drop = [str(x) for x in ((self.sets[lab]["gate"].get("argv_switch") if is_arm else None) or [])]
            cores, exes = {}, {}
            for bid in ids:
                ra = self.runargs.get((lab, bid))
                if ra is None:
                    where = "boards/%s/RUNARGS.json" % bid if is_arm else "logs/ (%s)" % (rj_record_path(d, rjs[lab]["run"], bid)[0],)
                    self.bad("5.6c", "%s: job %s has no run record (%s)" % (lab, bid, where))
                    continue
                exe = ra.get("exe") if isinstance(ra.get("exe"), dict) else {}
                xi = ra.get("exe_index")
                if not isinstance(ra.get("argv"), list) or not isinstance(ra.get("env"), dict) or not exe.get("sha256") \
                        or "cwd" not in ra or not isinstance(xi, int) or isinstance(xi, bool):
                    self.bad("5.6c", "%s: job %s run record lacks argv / cwd / exe.sha256 / env / exe_index" % (lab, bid))
                    continue
                # the record itself (J's form, coordinator 22:55)
                pr = []
                if ra.get("id") != bid:
                    pr.append("id %r" % (ra.get("id"),))
                if not (0 <= xi < len(ra["argv"])) or ra["argv"][xi] != exe.get("path"):
                    pr.append("exe_index %r does not point at its exe %r" % (xi, exe.get("path")))
                elif isinstance(ra.get("env_prefix"), list) and ra["argv"][:xi] != ra["env_prefix"]:
                    pr.append("argv before exe_index %r is not env_prefix %r" % (ra["argv"][:xi], ra["env_prefix"]))
                if not isinstance(ra.get("script"), dict) or not ra["script"].get("sha256"):
                    pr.append("no script {path, sha256}")
                if not is_arm and rjs[lab]["run"].get("picks") is not None and ra.get("gen") != rj_record_path(d, rjs[lab]["run"], bid)[1]:
                    pr.append("gen %r, RUN.json picks %r" % (ra.get("gen"), rj_record_path(d, rjs[lab]["run"], bid)[1]))
                if is_arm or "environment_id" in ra:
                    if ra.get("environment_id") != eid:
                        pr.append("environment_id %r, the set's %r" % (ra.get("environment_id"), eid))
                if (is_arm or "job_dir" in ra) and jl.get(bid) is not None:
                    if norm(str(ra.get("job_dir"))) != norm(str(jl[bid].get("job_dir"))):
                        pr.append("job_dir %r, the job ledger's %r" % (ra.get("job_dir"), jl[bid].get("job_dir")))
                if is_arm:
                    pc = ra.get("pcbr") if isinstance(ra.get("pcbr"), dict) else {}
                    if pc.get("sha256") != cfg.get("pcbr_sha256"):
                        pr.append("pcbr sha256 %r, set.json %r" % (pc.get("sha256"), cfg.get("pcbr_sha256")))
                    # the copies by name and path (their listing hashes against the template are 5.5a's)
                    lk = (jl.get(bid) or {}).get("kcfg") if isinstance((jl.get(bid) or {}).get("kcfg"), dict) else {}
                    rk = ra.get("kcfg") if isinstance(ra.get("kcfg"), dict) else {}
                    want_k = {k: norm(str((v or {}).get("path"))) for k, v in lk.items()}
                    got_k = {k: norm(str((v or {}).get("path"))) for k, v in rk.items()}
                    if got_k != want_k:
                        pr.append("kcfg copies %r, the job ledger's %r" % (rk, lk))
                for x in pr:
                    self.bad("5.6c", "%s: job %s run record: %s" % (lab, bid, x))
                # a rejudge_cand job's gen is its board's pick, taken out like the board id
                gen = [str(ra["gen"])] if ra.get("gen") is not None else []
                cores[bid] = argv_core(ra["argv"], bid, drop + gen, exe_index=xi, env_prefix=ra.get("env_prefix"))
                exes[bid] = exe["sha256"]
                if gexe and exe["sha256"] != gexe:
                    self.bad("5.6c", "%s: job %s exe sha256 %s, gate %s" % (lab, bid, exe["sha256"], gexe))
                if is_arm and gate_argv is not None and cores[bid] != [str(x) for x in gate_argv]:
                    self.bad("5.6c", "%s: job %s argument line %s, gate %s" % (lab, bid, cores[bid], gate_argv))
            if len({tuple(v) for v in cores.values()}) > 1:
                self.bad("5.6c", "%s: argument lines differ between jobs: %s" % (lab, cores))
            if len(set(exes.values())) > 1:
                self.bad("5.6c", "%s: exe sha256 differs between jobs: %s" % (lab, exes))
            if is_arm:
                self.sets[lab]["argv_cores"], self.sets[lab]["exes"] = cores, exes
        arms = [a for a in self.sets if "argv_cores" in self.sets[a]]
        for k, a in enumerate(arms):
            for b in arms[k + 1:]:
                for bid in sorted(set(self.sets[a]["argv_cores"]) & set(self.sets[b]["argv_cores"])):
                    if self.sets[a]["argv_cores"][bid] != self.sets[b]["argv_cores"][bid]:
                        self.bad("5.6c", "%s / %s: %s argument lines %s / %s" % (a, b, bid, self.sets[a]["argv_cores"][bid],
                                                                              self.sets[b]["argv_cores"][bid]))
                    if self.sets[a]["exes"][bid] != self.sets[b]["exes"][bid]:
                        self.bad("5.6c", "%s / %s: %s exe sha256 %s / %s" % (a, b, bid, self.sets[a]["exes"][bid], self.sets[b]["exes"][bid]))

    # ---- 5.7
    def copper(self, check, label, bd, r, r_kept):
        rp, bp = kept_files(bd, r_kept)
        for key, p in (("signoff_routes_sha256", rp), ("signoff_board_pcbr_sha256", bp)):
            try:
                h = self.sha(p)
            except OSError as e:
                self.bad(check, "%s: %s unreadable: %r" % (label, p, e))
                continue
            if r.get(key) != h:
                self.bad(check, "%s: %s %s, the kept %s %s" % (label, key, r.get(key), os.path.basename(p), h))

    def c57c(self):
        """M36 (K_B.md:304): every job of a scored set (a rejudged copy's too) has its keep manifest
        boards/<id>/KEEP.json {job, files: [{path, sha256, size}]}; each listed file's blob <set>/store/<sha256> has
        that sha256 and size, and a copy left in the job's directory is that file; a job whose row has a result lists
        the routes and board the sign-off read and pipeline.json; every job lists its run record."""
        for lab, d, ids in self.job_lists():
            rows = self.sets[lab]["final"] if lab in self.sets else [st for st in self.rj if "rejudged %s" % st["dir"] == lab][0]["final"]
            for bid in ids:
                bd = os.path.join(d, "boards", bid)
                kp = os.path.join(bd, "KEEP.json")
                if not os.path.exists(kp):
                    self.bad("5.7c", "%s: job %s has no keep manifest (boards/%s/KEEP.json)" % (lab, bid, bid))
                    continue
                k = self.guard("5.7c", "%s: %s keep manifest" % (lab, bid), self.json, kp)
                if not isinstance(k, dict) or "job" not in k or not isinstance(k.get("files"), list):
                    self.bad("5.7c", "%s: job %s keep manifest is not {job, files: [...]}" % (lab, bid))
                    continue
                names = set()
                for e in k["files"]:
                    if not isinstance(e, dict) or not e.get("path") or not e.get("sha256"):
                        self.bad("5.7c", "%s: job %s keep manifest entry %r" % (lab, bid, e))
                        continue
                    names.add(str(e["path"]).replace("\\", "/"))
                    blob = os.path.join(d, "store", str(e["sha256"]))
                    if not os.path.isfile(blob):
                        self.bad("5.7c", "%s: job %s kept file %s has no blob in the store" % (lab, bid, e["path"]))
                    else:
                        h = self.sha(blob)
                        if h != e["sha256"] or (e.get("size") is not None and os.path.getsize(blob) != e.get("size")):
                            self.bad("5.7c", "%s: job %s kept file %s: the store holds sha256 %s size %d, the manifest %s / %r" % (
                                lab, bid, e["path"], h, os.path.getsize(blob), e["sha256"], e.get("size")))
                    wp = os.path.join(bd, *str(e["path"]).replace("\\", "/").split("/"))
                    if os.path.isfile(wp) and sha256_file(wp) != e["sha256"]:
                        self.bad("5.7c", "%s: job %s %s in the job directory is not the file its manifest lists" % (lab, bid, e["path"]))
                # an arm job's run record when it has one (a job without one is 5.6c's FAIL); a rejudged copy's record
                # sits in its logs/, outside the job's directory (coordinator 22:55): not asked of its manifest here
                need = ["RUNARGS.json"] if lab in self.sets and self.runargs.get((lab, bid)) is not None else []
                r = rows.get(bid) or {}
                if has_result(r):
                    need += [os.path.basename(p) for p in kept_files(bd, r)] if lab in self.sets else []
                    need += ["pipeline.json"] if lab in self.sets else []
                for n in need:
                    if n not in names:
                        self.bad("5.7c", "%s: job %s keep manifest does not list %s" % (lab, bid, n))

    def c57d(self):
        """M51 (J_A.md:171): a rejudged copy is entered in JUDGE_PACKS.md's "Rejudged copies" table (rejudged copy,
        primary set, pack, pin, environment id, entered utc, validity) before it starts (RUN.json "started"), once;
        a second copy under the same primary set, pack, pin and environment is unplanned unless every earlier one
        failed validity."""
        reg = self.tables.get("rejudged copy") or []
        def four(e):
            return (norm(e.get("primary set", "").strip("`")), e.get("pack", "").strip("`"), e.get("pin", "").strip("`"),
                    e.get("environment id", "").strip("`"))
        for st in self.rj:
            lab = "rejudged %s" % st["dir"]
            mine = [e for e in reg if norm(e.get("rejudged copy", "").strip("`")) == norm(st["dir"])]
            if len(mine) != 1:
                self.bad("5.7d", "%s: entered %d times in JUDGE_PACKS.md's Rejudged copies (want 1)" % (lab, len(mine)))
                continue
            e = mine[0]
            prim = self.sets.get(st["gate"].get("primary")) or {}
            want = (norm(prim.get("dir", "")), st["gate"].get("pack"), self.g["pin"].get("id"), st["run"].get("environment_id"))
            if four(e) != want:
                self.bad("5.7d", "%s: entry (primary, pack, pin, environment) %s, the copy's %s" % (lab, four(e), want))
            started, entered = str(st["run"].get("started") or ""), e.get("entered utc", "").strip("`")
            if not started or not entered or not entered < started:
                self.bad("5.7d", "%s: entered %r, started %r: it must be entered before it starts" % (lab, entered, started))
            for x in reg:
                if x is e or four(x) != four(e):
                    continue
                if x.get("entered utc", "").strip("`") < entered and x.get("validity", "").strip("`") != "FAIL":
                    self.bad("5.7d", "%s: a second rejudged copy under the same set, pack, pin and environment (%s, validity %r)" % (
                        lab, x.get("rejudged copy"), x.get("validity")))

    def c57(self):
        for arm, st in self.sets.items():
            for bid, r in st["final"].items():
                if has_result(r):
                    self.copper("5.7a", "%s: %s" % (arm, bid), os.path.join(st["dir"], "boards", bid), r, r)
        for st in self.rj:
            x = st["gate"]
            lab = "rejudged %s" % st["dir"]
            prim = self.sets.get(x.get("primary"))
            if not prim:
                self.bad("5.7b", "%s: primary %r is not a set of the gate" % (lab, x.get("primary")))
                continue
            if not os.path.exists(os.path.join(st["dir"], "DONE.json")):
                self.bad("5.7b", "%s: no DONE.json" % lab)
            else:
                self.sha(os.path.join(st["dir"], "DONE.json"))
            if norm(str(st["run"].get("set"))) != norm(prim["dir"]):
                self.bad("5.7b", "%s: RUN.json set %r is not the primary %r" % (lab, st["run"].get("set"), prim["dir"]))
            want = {i for i, r in prim["final"].items() if has_result(r)}
            if set(st["final"]) != want:
                self.bad("5.7b", "%s: ids differ from the primary's ids with a result: %s" % (lab, sorted(set(st["final"]) ^ want)))
            ffv = {}
            for bid, r in st["final"].items():
                if r.get("error"):
                    self.bad("5.7b", "%s: %s: error row %r" % (lab, bid, str(r.get("error"))[:120]))
                if r.get("rejudge_skip"):
                    self.bad("5.7b", "%s: %s: skipped row %r" % (lab, bid, r.get("rejudge_skip")))
                ff = r.get("fab_floor")
                if isinstance(ff, dict):
                    k = str(ff.get("fab_floor_version"))
                    ffv[k] = ffv.get(k, 0) + 1
                rj = r.get("rejudge") if isinstance(r.get("rejudge"), dict) else {}
                if norm(str(rj.get("set"))) != norm(prim["dir"]):
                    self.bad("5.7b", "%s: %s: rejudge.set %r" % (lab, bid, rj.get("set")))
                p0 = prim["final"].get(bid)
                if p0 is None:
                    continue
                self.copper("5.7b", "%s: %s" % (lab, bid), os.path.join(prim["dir"], "boards", bid), r, p0)
                for k in OWN_NUMBERS:
                    if r.get(k) != p0.get(k) or r.get(k) is None:
                        self.bad("5.7b", "%s: %s: %s %r, the primary row's %r" % (lab, bid, k, r.get(k), p0.get(k)))
            if list(ffv) != [str(x.get("fab_floor_version"))]:
                self.bad("5.7b", "%s: fab_floor versions %s, expected only %s" % (lab, ffv, x.get("fab_floor_version")))

    # ---- 5.8, 5.9, 5.11 (rows of every set and rejudged copy)
    def all_rows(self):
        for arm, st in self.sets.items():
            yield arm, st["dir"], st["final"], self.g.get("fab_floor_version"), True
        for st in self.rj:
            yield "rejudged %s" % st["dir"], st["dir"], st["final"], st["gate"].get("fab_floor_version"), False

    def c58(self):
        extras = ("fab_floor_error",) + (("judge_x_error", "c2_strict_error", "integrity_error") if self.g.get("judge_extras") else ())
        b = self.bench
        if b is not None:
            try:
                b.evaluate_row(None)
                self.bad("5.8c", "evaluate_row(None) did not raise")
            except Exception:  # noqa: BLE001
                pass
        for lab, d, rows, ffv, _ in self.all_rows():
            fresh = {}
            for bid, r in rows.items():
                steps = {f.get("step") for f in fails(r)}
                for k in extras:
                    if r.get(k) and not (steps & set(ERROR_STEPS[k])):
                        self.bad("5.8b", "%s: %s: %s with no fail record of %s" % (lab, bid, k, "/".join(ERROR_STEPS[k])))
                if b is not None:
                    try:
                        hs = b.human_stats(os.path.join(d, "boards", bid)) if hasattr(b, "human_stats") else None
                        e = b.evaluate_row(r, human=hs or {})
                        nb = [k for k in ("c1", "c2", "c3", "c5", "all4") if not isinstance(e.get(k), bool)]
                        if nb:
                            self.bad("5.8c", "%s: %s: evaluate_row gives %s" % (lab, bid, {k: e.get(k) for k in nb}))
                    except Exception as ex:  # noqa: BLE001
                        self.bad("5.8c", "%s: %s: evaluate_row raised %r" % (lab, bid, ex))
                if not has_result(r):
                    continue
                k6 = "missing measure" in kinds(r)
                if not fails(r):
                    miss = missing_measures(r, self.fab_types)
                    if miss and not k6:
                        self.bad("5.8a", "%s: %s: missing %s and no missing-measure kind" % (lab, bid, miss))
                if k6:
                    continue
                fresh[bid] = r
                if ffv == 7 and not fails(r):
                    if r.get("fab_inputs") != "landing" or r.get("router_contract_checked") is not True \
                            or not isinstance(r.get("router_contract_violations"), int) or isinstance(r.get("router_contract_violations"), bool):
                        self.bad("5.8a", "%s: %s: fab_inputs %r, router_contract_checked %r, router_contract_violations %r" % (
                            lab, bid, r.get("fab_inputs"), r.get("router_contract_checked"), r.get("router_contract_violations")))
            if ffv == 7 and b is not None:
                try:
                    st = b.stale_rows(fresh)
                    hit = {k: v for k, v in st.items() if v}
                    if hit:
                        self.bad("5.8a", "%s: bench.stale_rows lists %s" % (lab, hit))
                except Exception as ex:  # noqa: BLE001
                    self.bad("5.8a", "%s: stale_rows raised %r" % (lab, ex))

    def c58d(self):
        """M44 (AM:288; PIN_SCHEMA_AUDIT.md 3.1): a row with fab output carries the via_in_pad block fab_floor read
        (row fab_floor.via_in_pad {fp_field, board_setup, switch, labelled_packages}, assumed place); its fp_field and
        board_setup equal the pin's declaration (board report_blocks.via_in_pad_decl), its switch is the arm's declared
        PCBR_VIP (None when the arm declares none; PCBR_VIP=nofit, user ruling 11-20: switch on with mode "nofit"), its
        labelled packages are refs of the pin's fab_bga_regions."""
        boards = self.man.get("boards") or {}
        for lab, d, rows, _, is_set in self.all_rows():
            if is_set:
                arm = lab
            else:
                arm = [st for st in self.rj if "rejudged %s" % st["dir"] == lab][0]["gate"].get("primary")
            vip = ((((self.sets.get(arm) or {}).get("gate") or {}).get("env_pcbr")) or {}).get("PCBR_VIP")
            for bid, r in rows.items():
                ff = r.get("fab_floor")
                if not has_result(r) or not isinstance(ff, dict) or r.get("fab_floor_by_type") is None:
                    continue
                blk = ff.get("via_in_pad")
                decl = (((boards.get(bid) or {}).get("report_blocks") or {}).get("via_in_pad_decl")) or None
                if not isinstance(blk, dict):
                    self.bad("5.8d", "%s: %s: fab output with no via_in_pad block" % (lab, bid))
                    continue
                if not isinstance(decl, dict):
                    self.bad("5.8d", "%s: %s: the pin declares no via_in_pad (report_blocks.via_in_pad_decl)" % (lab, bid))
                    continue
                if sorted(map(str, blk.get("fp_field") or [])) != sorted(map(str, decl.get("fp_field") or [])):
                    self.bad("5.8d", "%s: %s: via_in_pad fp_field %r, the pin's %r" % (lab, bid, blk.get("fp_field"), decl.get("fp_field")))
                if blk.get("board_setup") != decl.get("board_setup"):
                    self.bad("5.8d", "%s: %s: via_in_pad board_setup %r, the pin's %r" % (lab, bid, blk.get("board_setup"), decl.get("board_setup")))
                if vip == "nofit":   # user ruling 11-20 (VIP_NOFIT_RULE_20261120.md section 6): switch on, mode "nofit"
                    if not blk.get("switch") or blk.get("mode") != "nofit":
                        self.bad("5.8d", "%s: %s: via_in_pad switch %r mode %r, the arm declared PCBR_VIP 'nofit' (switch "
                                         "on, mode 'nofit')" % (lab, bid, blk.get("switch"), blk.get("mode")))
                elif blk.get("switch") != vip:
                    self.bad("5.8d", "%s: %s: via_in_pad switch %r, the arm declared PCBR_VIP %r" % (lab, bid, blk.get("switch"), vip))
                extra = sorted(set(map(str, blk.get("labelled_packages") or [])) - set(map(str, decl.get("fab_bga_regions") or [])))
                if extra:
                    self.bad("5.8d", "%s: %s: labelled packages %s are not refs of the pin's fab_bga_regions" % (lab, bid, extra))

    def code_of(self, lab):
        """The pack code dir an arm's (set.json "code") or a rejudged copy's (RUN.json "code") rows were made with."""
        if lab in self.sets:
            return self.sets[lab]["cfg"].get("code")
        return next((st["run"].get("code") for st in self.rj if "rejudged %s" % st["dir"] == lab and st.get("run")), None)

    def c59(self):
        for lab, d, rows, ffv, is_set in self.all_rows():
            # R2-21 follow-up (02:3x): a pack whose kicad_step writes call_id made a new look, so call_id is required
            new = writes_call_id(self.code_of(lab))
            for bid, r in rows.items():
                kk = r.get("kinds")
                if not isinstance(kk, list):
                    self.bad("5.9", "%s: %s: no kinds list" % (lab, bid))
                    continue
                pr = []
                unk = [k for k in kk if k not in KINDS]
                if unk:
                    pr.append("unknown kinds %s" % unk)
                res = has_result(r)   # an open count and no no-result kind (bench.row_kinds, run_set.finish_kinds)
                if bool(r.get("crash")) != ("crash" in kk):
                    pr.append("crash %r vs kinds" % r.get("crash"))
                if bool(r.get("bench_timed_out")) != ("timeout" in kk):
                    pr.append("bench_timed_out %r vs kinds" % r.get("bench_timed_out"))
                if ("backstop" in kk) != (res and bool(bs_stages(r))):
                    pr.append("backstop flags %s vs kinds" % sorted(bs_stages(r)))
                if ("integrity reject" in kk) != (r.get("integrity_ok") is False):
                    pr.append("integrity_ok %r vs kinds" % r.get("integrity_ok"))
                if "error" in kk and not r.get("error"):
                    pr.append("kind error with no error text")
                if r.get("error") and not (set(kk) & NO_RESULT) and not fails(r):
                    pr.append("error text with no failure kind and no fail record")
                if "missing measure" in kk and (not res or fails(r) or not missing_measures(r, self.fab_types)):
                    pr.append("missing measure on a row without a result, with a fail record or with every measure")
                if "missing board" in kk and r.get("unconnected") is not None:
                    pr.append("missing board on a row with a result")
                ks, kb = r.get("kicad_steps"), r.get("kicad_steps_bench")
                if not isinstance(ks, list) or not isinstance(kb, list):
                    pr.append("KiCad step records missing (kicad_steps %s, kicad_steps_bench %s)" % (type(ks).__name__, type(kb).__name__))
                    ks, kb = ks if isinstance(ks, list) else [], kb if isinstance(kb, list) else []
                # a hard-tier row with a result: its judge (judge_hard) ran, and its KiCad steps and caught failure are
                # read from the board's judge.json (coordinator 23:3x); a row with no result is asked for none
                kh, fh = [], []
                if hard_tier(r) and res:
                    kh, fh, hp = hard_record(d, bid)
                    pr += hp
                ks = ks + kh
                for s in ks + kb:
                    t = s.get("tries") if isinstance(s, dict) else None
                    if not isinstance(t, list) or not t:
                        pr.append("step record without tries: %r" % (s,))
                    if new and isinstance(s, dict) and not (isinstance(s.get("call_id"), str) and s["call_id"]):
                        pr.append("step %s at %s has no call_id; the pack's kicad_step.py writes it (R2-21 follow-up)" % (
                            s.get("step"), s.get("where")))
                # R2-21 follow-up (02:3x): old records on a key two runs in one row write cannot be counted per instance:
                # listed apart, neither passed nor failed on their count
                ns = {tuple(k) for k in not_separable(ks + kb)}
                for k in sorted(ns):
                    self.not_sep.append("%s: %s: %s at %s" % (lab, bid, k[0], k[1]))
                unsep = lambda key: key[2] is None and (key[0], key[1]) in ns   # noqa: E731
                # final JM 2.4 :161 (R2-18, R2-21): the starts of each step instance (step_key), over all its records
                starts = step_starts(ks + kb)
                for key, n in starts.items():
                    if n > MAX_STARTS and not unsep(key):
                        pr.append("step %s at %s%s started %d times" % (
                            key[0], key[1], "" if key[2] is None else " (call_id %s)" % key[2], n))
                # M52 U (user's choice 17:46 item 9): every KiCad step is retried 3 times; a step that ended failed after
                # fewer attempts breaks JM 2.4 (the read-out holds the board). fab_floor's own 76 after its inner
                # fab_drc failed 3 times (its instance's starts) is that failure passed up, not a short step.
                drc3 = any(isinstance(s, dict) and s.get("step") == "fab_drc" and s.get("ok") is False
                           and starts.get(step_key(s), 0) >= MAX_STARTS for s in ks + kb)
                for s in ks + kb:
                    if not isinstance(s, dict) or s.get("ok") is not False:
                        continue
                    t = s.get("tries") or []
                    # a stop_cause row_starts_used is not a count: the instance's starts are
                    n = starts.get(step_key(s), 0)
                    if n >= MAX_STARTS or ended_early(s) or unsep(step_key(s)):   # final JM 2.4 / 5.9: an early stop 2.4 names
                        continue
                    if s.get("step") == "fab_floor" and drc3 and all(isinstance(x, dict) and x.get("rc") == 76 for x in t):
                        continue
                    pr.append("step %s at %s%s failed after %d attempt(s) here, %d start(s) of that step instance in the "
                              "row, fewer than %d (JM 2.4; M52 U)" % (
                                  s.get("step"), s.get("where"),
                                  "" if s.get("call_id") is None else " (call_id %s)" % s.get("call_id"), len(t), n, MAX_STARTS))
                for f in fails(r) + fh:
                    if f.get("process") in KICAD_PROCS and not any(
                            isinstance(s, dict) and s.get("step") == f.get("step") and s.get("ok") is False for s in ks + kb):
                        pr.append("fail record of %s names no failed step record" % f.get("step"))
                for x in pr:
                    self.bad("5.9", "%s: %s: %s" % (lab, bid, x))
            if not is_set:
                continue
            st = self.sets[lab]
            nrow = sum(1 for r in rows.values() if not kind7(r) and r.get("error"))
            led = st.get("ledger") or {}
            # J's scan 39 (L 11-17): the first row pairs with the id's first box_done entry (was es[-1], the last)
            nled = sum(1 for i, es in led.items() if es and es[0].get("error") and not kind7(rows.get(i) or {}))
            if nrow != nled:
                self.bad("5.9", "%s: failure rows %d, ledger %d" % (lab, nrow, nled))
            pool = (st["cfg"].get("pool") or {}).get("ledger")
            if pool:
                try:
                    ev = self.jsonl(pool)
                    first = {}
                    # t2r_pool's end events carry no root: the start event of the same (q, arm, id, attempt) has it
                    roots = {}
                    for e in ev:
                        key = (e.get("q"), e.get("arm"), e.get("id"), e.get("attempt"))
                        if e.get("event") == "start":
                            roots[key] = e.get("root")
                        elif e.get("event") == "end":
                            root = e.get("root") if e.get("root") is not None else roots.get(key)
                            if root is not None and norm(str(root)) == norm(st["dir"]):
                                first.setdefault(e.get("id"), e)   # the first row's run (was the last end, J's scan 39)
                    failed = lambda e: bool(e.get("error")) or not e.get("recorded", True)   # noqa: E731
                    npool = sum(1 for e in first.values() if failed(e))
                    if npool != nrow:
                        self.bad("5.9", "%s: failure rows %d, pool ledger %d" % (lab, nrow, npool))
                    for bid, r in sorted(rows.items()):
                        if kind7(r):
                            continue
                        e = first.get(bid)
                        if e is None:
                            self.bad("5.9", "%s: %s: the row has no end event in the pool ledger %s (no run to pair it "
                                            "with)" % (lab, bid, pool))
                        elif failed(e) != bool(r.get("error")):
                            self.bad("5.9", "%s: %s: the first row's error %r, the first pool end of the id %r (recorded "
                                            "%r): the row does not match the run that wrote it" % (
                                                lab, bid, r.get("error"), e.get("error"), e.get("recorded", True)))
                except Exception as e:  # noqa: BLE001
                    self.bad("5.9", "%s: pool ledger %s unreadable: %r" % (lab, pool, e))

    def c511(self):
        caps = self.g.get("caps") or {}
        for arm, st in self.sets.items():
            for bid, r in st["final"].items():
                if not has_result(r):
                    continue
                for p, cap in caps.items():
                    v = get_path(r, p)
                    if not isinstance(v, (int, float)) or isinstance(v, bool) or v > cap:
                        self.bad("5.11", "%s: %s: %s = %r, cap %r" % (arm, bid, p, v, cap))

    def run(self):
        self.load()
        steps = [(self.c53, "5.3a"), (self.c54, "5.4a"), (self.c54d, "5.4d"), (self.c55, "5.5a"), (self.c55b_unstable, "5.5b"), (self.c55e, "5.5e"), (self.c55f, "5.5f"), (self.c56, "5.6a"),
                 (self.c56a_jobs, "5.6a"), (self.c56c, "5.6c"), (self.c56e, "5.6e"), (self.c56f, "5.6f"), (self.c56q, "5.6q"), (self.c51p, "5.1p"),
                 (self.c57, "5.7a"), (self.c57c, "5.7c"), (self.c57d, "5.7d"), (self.c58, "5.8a"), (self.c58d, "5.8d"), (self.c59, "5.9"), (self.c511, "5.11")]
        for fn, check in steps:
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                self.bad(check, "checker step %s raised %r" % (fn.__name__, e))
        ok = not any(self.p.values())
        me = os.path.abspath(__file__)
        return {"verdict": "PASS" if ok else "FAIL", "gate": norm(self.gate_path), "gate_sha256": self.inputs.get(norm(self.gate_path)),
                "valid_py_sha256": sha256_file(me), "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "checks": {c: {"ok": not self.p[c], "problems": self.p[c]} for c in CHECKS},
                "not_separable": self.not_sep, "later_rows": self.later_rows, "partner_reruns": self.partner_reruns,
                "covered_rows": self.covered_rows, "inputs": self.inputs}


def readout_check(valid_json, paths):
    """For the read-out (5.1): -> (ok, problems). ok only when the checker's file says PASS on every check and every
    file the read-out reads is among its inputs with the same sha256 now; one recorded ABSENT must still not exist
    (L17, 11-17, JM:319: a kind8_reruns.jsonl written after valid.py FAILs)."""
    try:
        with open(valid_json, encoding="utf-8") as f:
            v = json.load(f)
    except Exception as e:  # noqa: BLE001
        return False, ["validity file %s unreadable: %r" % (valid_json, e)]
    # L12 (11-17): a file that reads but is not the checker's JSON object gives no verdict either (it raised before)
    if not isinstance(v, dict) or not isinstance(v.get("checks") or {}, dict) or not isinstance(v.get("inputs") or {}, dict):
        return False, ["validity file %s is not a JSON object of the checker's form" % valid_json]
    probs = []
    if v.get("verdict") != "PASS" or any(not (isinstance(x, dict) and x.get("ok")) for x in (v.get("checks") or {}).values()) \
            or set(v.get("checks") or {}) != set(CHECKS):
        probs.append("the checker's verdict is %r" % v.get("verdict"))
    inp = v.get("inputs") or {}
    for p in paths:
        k = norm(p)
        if k not in inp:
            probs.append("%s was not covered by the checker" % p)
            continue
        if inp[k] == ABSENT:
            if os.path.exists(p):
                probs.append("%s was absent when the checker ran and exists now (written after the check)" % p)
            continue
        try:
            if sha256_file(p) != inp[k]:
                probs.append("%s changed after the check" % p)
        except OSError as e:
            probs.append("%s unreadable: %r" % (p, e))
    return not probs, probs


def main(argv=None):
    ap = argparse.ArgumentParser(prog="valid.py")
    ap.add_argument("--gate", required=True)
    ap.add_argument("--json", required=True)
    a = ap.parse_args(argv)
    res = Checker(os.path.abspath(a.gate)).run()
    tmp = a.json + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    os.replace(tmp, a.json)
    for c in CHECKS:
        x = res["checks"][c]
        print("%-5s %s%s" % (c, "PASS" if x["ok"] else "FAIL", "" if x["ok"] else ": %d problems; %s" % (
            len(x["problems"]), " | ".join(x["problems"][:5]))))
    print("VALID %s (%d inputs covered) -> %s" % (res["verdict"], len(res["inputs"]), a.json))
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
