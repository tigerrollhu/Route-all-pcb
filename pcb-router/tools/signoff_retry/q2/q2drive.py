"""q2drive.py (judge repo tools/signoff_retry/q2): the Q2 identity-test driver (MERGED.md Q2 2.0-2.6; SPEC.md section 6).

  python -I q2drive.py run --plan <plan.json> --out <new dir> --old-tree <dir> --new-tree <dir>
        [--plan-sha <sha256 taken from the commit>] [--git <git exe>] [--fixture] [--boards B1,B2] [--segments S0,signoff]
      exit 0 PASS, 1 FAIL or VOID, 2 STOP (a set-up check refused the start or stopped the runs)

What it does, in order (every step is written to <out>/LOG.txt; nothing is ever deleted):
  1. The plan gate (2.0.1): the plan is committed and unchanged (git on the PC; on the box the sha256 taken from the
     commit), it validates (q2plan.py), it is for this platform (2.6.1), and it has the driver's keys (SPEC.md 6).
  2. The code trees (2.0.4): <out>/code/old and <out>/code/new are byte copies of --old-tree and --new-tree; they must
     differ in exactly the plan's changed files, with the plan's sha256 on each side.
  3. The recorder (2.2.4): <out>/rec (q2rec.py install), the same bytes for both arms.
  4. Per segment in plan order (skipped segments aside): the frozen inputs (2.0.2) are copied to
     <out>/frozen/<segment>/<board>/<name> and checked against their sha256 (the plan's, or, for an input taken from
     the first clean old run of the segment before, the sha256 fixed when it is frozen, FROZEN.json, R30).
  5. The runs (2.1.1, 2.5.3): per board the order three old, one of each new arm, three old, one, three old, one,
     one old (a segment with no KiCad process: old, new, old, new, new), boards taken in turn. A run that is not clean
     (crash-touched, or a forced run that is not counted) is replaced by a fresh run of the same arm, started only
     after a run of another board has finished; at most 3 x the clean runs an arm needs are started. When every board
     has its runs, each board is read (q2cmp.read_line) and 10 more old runs are made while a difference or an unseen
     crash kind stands, up to 50 old runs (2.1.1); a no-KiCad segment whose first two old runs differ goes to 10.
  6. One run (2.0.4, 2.0.5): a fresh run dir at one fixed path per segment and board (<out>/runs/<seg>/<board>/w),
     the same for both arms; fresh copies of the staged inputs; a fresh copy of the KiCad config template and an empty
     cache dir; the recorder; the plan's, the segment's (Part 6 F-04: in every run of the segment, both arms) and the
     arm's environment; RUNARGS.json (RUN_RECORDS.md rule 1); the process
     at below-normal priority under the driver's wall limit (the segment's timeout_s). That limit is the driver's, never
     the code under test's (re-check Y7): when it runs out the process tree is killed and RUN.json says
     driver_killed. Such a run is read like any run (2.5.2; R37, the P2 check's P1): a KiCad process the kill ended is a
     crash (crash-touched, replaced); with none it stays in the reading; on the old arm it enters no old set and is
     replaced (counted toward the cap). The code's own time limits are read per call from its own records (the plan's timeout_records).
     The run's whole process tree (a job object on Windows; the driver as child subreaper on POSIX) must end before
     the run dir is renamed: what is left driver.tree_wait_s after the main process is ended by the driver and the
     run is a set-up failure (P2 check P7); after any end by the driver the tree must be gone within
     driver.kill_wait_s, else the test stops (P23). Then
     the frozen inputs checked after it; RUN.json; the run dir renamed to runs/<arm>_<k>; the run read (its status);
     then its post job: CANON.json, the canonical form of every compared file (2.0.5), and its keeping in the
     compressed content store (Part 8 items 1-3: in a worker process, driver.workers, while the next run goes on).
     Rule 6 (Part 6 F-08): before the run the quiet check (the PC: q2quiet.ps1;
     the box: box/quiet.py's sample until one is quiet), during it a monitor started with the process that samples
     box/quiet.py every 60 s over 5 s and marks the run foreign_load in RUN.json when a guard was broken; the read-out
     lists the marked runs per arm and reads them as they are.
  A plan with the key "fixture" (a fixture, not a test; it may leave out 2.1.3 (b)'s boards) runs only with --fixture,
  and --fixture runs only such a plan.
  KiCad's language and config are pinned by the plan (LANG_CFG_CHECK, coordinator 11-16 17:43; JUDGE_MERGED 3.2, 3.4):
  driver.kicad_lang is passed as PCB_KICAD_LANG (inherited PCB_KICAD_* are dropped), which harness kicad_env.py hands
  to every KiCad process (LANG and LC_ALL on the box). On the PC it is KiCad's own system.language label, byte-equal
  to the template's, else KiCad is not started (Part 4 V16, ruling (c)); every run gets a fresh copy of the pinned template
  (driver.kicad_config, checked by tree sha256, in XDG_CONFIG_HOME's layout) at <run>/kicad/config and an empty cache
  at <run>/kicad/cache, passed by box/kcfg.py's per-job keys (P2 check P2; Part 6 F-05: the judge repo's own env_for,
  J's, from 36f14e6): on every platform KICAD_CONFIG_HOME = <run>/kicad/config/kicad and KICAD_CACHE_HOME =
  <run>/kicad/cache/kicad, on the box also XDG_CONFIG_HOME and XDG_CACHE_HOME = <run>/kicad/config and
  <run>/kicad/cache, on both PCBR_KICAD_JOBDIR = <run>/kicad; inherited values of these keys are
  dropped and no arm may set them; the user's own KiCad folders (Part 6 F-06: every folder of the judge repo's
  harness/kicad_env.py user_config_dirs, read by its user_config_state, J's) are read at the start and after every
  run, and the test stops if any file changed (JM:246; the director: no KiCad process uses or writes them).
  7. The reading (q2cmp.read) -> READING.json and VERDICT.md.
Standard library only. It reads the code trees and never changes them.
"""
import argparse
import collections
import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import q2cmp  # noqa: E402
import q2plan  # noqa: E402
import q2rec  # noqa: E402
import q2restore  # noqa: E402  (Part 6: the pull list, R91)

IS_WIN = os.name == "nt"
PLATFORM = "pc" if IS_WIN else "box"
PY = sys.executable
BELOW_NORMAL = 0x00004000
CREATE_SUSPENDED = 0x00000004
DEFAULT_TIMEOUT = 3600
# RUN_RECORDS.md rule 3's prefixes, and JUDGE_MERGED A4's (RULES_FROZEN.md section 4, 13:57): PCB_KICAD, PCB_JAVA, XDG_,
# LC_ and LANG. "PCB_" covers PCB_KICAD_ROOT / _CLI / _PY (they point KiCad at the recorder) and PCB_JAVA.
REC_PREFIXES = ("PCBR_", "S5U_", "KICAD", "JAVA", "PYTHON", "OMP_", "OPENBLAS_", "RAYON_", "MKL_", "CARGO_", "RUSTUP_",
                "PCB_", "XDG_", "LC_", "LANG")
KEEP_PCBR = ("PCBR_DATA", "PCBR_BOX", "PCBR_VENV")
# P2 check P21 (丙): on the real path (a plan without "fixture") the PC's rule 6 check and System sample are the
# committed q2quiet.ps1 beside this driver (hashed with it, R43), run by Windows PowerShell (<PS>); no other program
PS = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
QUIET_ARGV = ["<PS>", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "<Q2>\\q2quiet.ps1", "-Exclude", "<DRIVER_PIDS>",
              "-Log", "<OUT>\\FOREIGN.log"]
SAMPLE_ARGV = ["<PS>", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "<Q2>\\q2quiet.ps1", "-Sample"]
# P2 check P2 (乙): box/kcfg.py's per-job keys (PER_JOB_KEYS) and, per platform, the values its env_for gives them. The
# template is in XDG_CONFIG_HOME's layout (<template>/kicad/9.0/...); each run gets one byte copy of it at
# <run>/kicad/config and an empty cache at <run>/kicad/cache; PCBR_KICAD_JOBDIR is the run's own <run>/kicad (the
# coordinator 22:18: the job dir points at that side's own folder). The plan's kicad_config.env must be exactly the
# platform's set; no inherited value and no arm may set any of these keys
KCFG_KEYS = ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "KICAD_CONFIG_HOME", "KICAD_CACHE_HOME", "PCBR_KICAD_JOBDIR")
# Part 7 (the Part 6 check N4): the variables box/jenv.py records as JENV items (jenv.py ENV_PREFIXES, judge 9da3122
# :39); no switch may set one
JENV_ENV_PREFIXES = ("KICAD", "PCB_KICAD", "LC_", "LANG", "LD_", "DISPLAY")
# Part 10 A2 (RULES_GAPS 11-17 20:46): the keys a switch (an arm's, a segment's or a changed hunk's env) may set
SWITCH_ALLOWED = ("PCBR_",)
# Part 10 B2 (RULES_GAPS 11-17 20:46, 16:49): off the PC, N > 1 waits for box/quiet.py's own-tree walk to tell reused
# pids apart by start time (J's half; the driver's kill_run / posix_left do from Part 10). False until it lands
# (L, 11-18: both halves are in: box/quiet.py 39ef268 on link1 and link2, L's b35f5bc and J's 0944aab / 889735c, and
# the driver's Part 10; test_q2switch.py part c shows both on a stand-in Linux /proc.) True by RULES_GAPS 11-18 09:23
# condition 3 (the coordinator 09:2x): that fixture, test_q2switch sw_c_quiet with box/quiet.py 39ef268, passed on the
# box on both final heads (kit D3: judge 2fe51e6 link 1, 732dc62 link 2), as quietproc's T2 did (kit D2). Off the PC N
# > 1 is still refused unless the plan turns a switch ON (parallel_gate), so a plan with none runs as before
BOX_QUIET_START_TIME = True
# The director 11-18 01:5x, the coordinator 01:3x (L): switches for parallel runs, OFF unless the plan names one in
# driver.switches with a ruling id SWITCH_RULINGS lists for it (validate_driver refuses any other). OFF reads nothing new
# and writes nothing new. The user's yes (11-18 09:21) is RULES_GAPS 11-18 09:23: B4 and W1 lifted for 1.11 and its Q2
# self-test, under caps (SWITCH_CAPS) and with n_across_boards only together with post_off_inline.
#   n_across_boards   N > 1 across boards in every segment, the time_limited ones too (RULES_GAPS 11-17 20:46 part (3)
#                     and the coordinator 22:0x's N = 1 for a test lifted), within parallel_gate's bounds; a board's
#                     runs never overlap (drive); the PC's one KiCad process still holds. With it (the coordinator
#                     11-18 12:0x): driver.parallel.n_by_segment {segment: N, 1 to SWITCH_CAPS n} (a segment not
#                     named at driver.parallel.n); every segment at N > 1 with its own busy cores (busy_per_segment
#                     ON); W >= 1; each run's own KiCad lock, PCBR_KICAD_LOCK = <its run dir>/.kicad_lock (run_one)
#   post_off_inline   a time_limited segment's post jobs go to the W workers (RULES_GAPS 11-18 00:10 (1), W1, lifted)
#   busy_per_segment  driver.parallel.busy_by_segment: each segment's own measured busy cores in the CPU bound
SWITCH_RULING = "RULES_GAPS 11-18 09:23"
SWITCH_RULINGS = {"n_across_boards": (SWITCH_RULING,), "post_off_inline": (SWITCH_RULING,),
                  "busy_per_segment": (SWITCH_RULING,)}
# RULES_GAPS 11-18 09:23 (the coordinator 09:2x): with any switch ON, N <= 8 in every segment (condition 1, what D's
# load batch measured) and W <= 2 (D measured W 2); parallel_gate's CPU bound with each segment's busy cores on top
SWITCH_CAPS = {"n": 8, "workers": 2}


def switch_on(plan, name):
    """the switch name is ON: the plan names it with a ruling SWITCH_RULINGS lists for it"""
    r = ((plan.get("driver") or {}).get("switches") or {}).get(name)
    return r is not None and r in SWITCH_RULINGS.get(name, ())


def switches_on(plan):
    """the switches the plan turns ON (switch_on), sorted"""
    return sorted(k for k in SWITCH_RULINGS if switch_on(plan, k))
# Part 6 F-05 (JM:246 "On every platform, every KiCad process we start, scored or not, has KICAD_CONFIG_HOME and
# KICAD_CACHE_HOME set to a private copy of the pinned template"; box/kcfg.py env_for from 36f14e6): on the box both
# pairs, the KICAD_* pair naming the XDG pair's kicad folders. The table is what the plan declares; each run's keys are
# the judge repo's env_for itself (judge_code), and the two must agree (kcfg_check)
KCFG_ENV = {"pc": {"KICAD_CONFIG_HOME": "<KCONFIG>", "KICAD_CACHE_HOME": "<KCACHE>", "PCBR_KICAD_JOBDIR": "<KJOB>"},
            "box": {"XDG_CONFIG_HOME": "<KXDG_CONFIG>", "XDG_CACHE_HOME": "<KXDG_CACHE>", "KICAD_CONFIG_HOME": "<KCONFIG>",
                    "KICAD_CACHE_HOME": "<KCACHE>", "PCBR_KICAD_JOBDIR": "<KJOB>"}}
# Part 6 (F-05 to F-08; the coordinator 11-17 13:18: "能复用 link1 现成代码的就复用，别另写一套"): the judge repo's own
# files the driver runs, J's and L's, named by sha256 in the plan (driver.judge_code). On the real path they are the
# files of the judge repo the driver sits in (three folders up), of the driver's own commit
JUDGE_FILES = ("box/kcfg.py", "box/quiet.py", "box/jenv.py", "box/pinseed.py", "harness/kicad_env.py",
               "harness/kicad_guard.py")
JUDGE_ROOT = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
# P2 check P4 (乙; 2.7.1 'the board list is then frozen with the driver's commit'): the driver's own files, recorded by
# sha256 with their commit at every start; a test does not start when they are not a commit
DRIVER_FILES = ("q2drive.py", "q2cmp.py", "q2plan.py", "q2rec.py", "q2seg.py", "q2quiet.ps1", "q2trace.py",
                "q2tracesite.py", "q2restore.py",      # Part 6: q2restore.py, the checker's restore tool and pull list
                "q2pin.py")                            # Part 7 (P6 check N1, N2): judge scripts with the pinned router
# what the driver itself writes in a run dir: no work or judge dir, marker folder or staged input may sit there
DRIVER_NAMES = ("RUN.json", "RUNARGS.json", "kicad_calls.jsonl", "proc.out", "proc.err", "kicad", "CANON.json", "trace.json")
PY_FLAGS_WITH_ARG = ("-X", "-W")


def py_split(argv):
    """Part 4 V14: a segment command of the form <python> [flags] <script> args -> (flags, index of the script), else
    None (-m, -c and stdin are not traced). <python> is <PY> or a program named python / python3 / python3.N"""
    if not argv:
        return None
    exe = str(argv[0])
    if exe != "<PY>" and not re.fullmatch(r"python(3(\.\d+)?)?(\.exe)?", os.path.basename(exe).lower()):
        return None
    i, flags = 1, []
    while i < len(argv) and str(argv[i]).startswith("-"):
        a = str(argv[i])
        if a in ("-m", "-c", "-") or a.startswith(("-m", "-c")):
            return None
        flags.append(a)
        if a in PY_FLAGS_WITH_ARG:
            if i + 1 >= len(argv):
                return None
            flags.append(str(argv[i + 1]))
            i += 2
            continue
        i += 1
    return (flags, i) if i < len(argv) else None


class Stop(Exception):
    pass


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def jdump(p, d):
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
        f.write("\n")


def jload(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def rec_env(env):
    return {k: v for k, v in sorted(env.items()) if k.startswith(REC_PREFIXES) or k.endswith("_NUM_THREADS")
            or k in ("PATH", "Q2TRACE", "TEMP", "TMP", "TMPDIR")}      # Part 10 C6: the run's own temp folder


# ------------------------------------------------------------------------------------------------------------------
# the plan's driver keys (SPEC.md section 6)

def validate_driver(plan):
    err = []
    d = plan.get("driver")
    if not isinstance(d, dict):
        raise Stop("the plan has no driver section (SPEC.md 6)")
    if not isinstance(d.get("real_kicad"), dict) or set(d["real_kicad"]) != {"kicad-cli", "python"} or \
            not all(isinstance(v, list) and v and all(isinstance(x, str) for x in v) for v in d["real_kicad"].values()):
        err.append("driver.real_kicad: {kicad-cli: [argv prefix], python: [argv prefix]}")
    if not isinstance(d.get("env", {}), dict):
        err.append("driver.env is an object")
    # Part 5 (final 2.0.4: 'The plan records both ids'): the template id (box/kcfg.py's listing hash) and the JENV id
    if not re.fullmatch(r"[0-9a-f]{64}", str((d.get("kicad_config") or {}).get("template_id", ""))):
        err.append("driver.kicad_config.template_id: the template's listing hash (box/kcfg.py, JUDGE_MERGED 3.2; final "
                   "2.0.4)")
    jv = d.get("jenv")
    if not isinstance(jv, dict) or not isinstance(jv.get("path"), str) or not os.path.isfile(jv["path"]) \
            or not re.fullmatch(r"[0-9a-f]{64}", str(jv.get("id", ""))):
        err.append("driver.jenv: {path: the pinned environment's JENV.json, id: its sha256, the environment id "
                   "(box/jenv.py, JUDGE_MERGED 3.1)}; final 2.0.4")
    if "fixture_free_bytes_extension" in d:
        # Part 5 V10b, Part 6 R92: a fixture plan's test value for the free space the disk gate reads during the extension
        v = d["fixture_free_bytes_extension"]
        if not plan.get("fixture") or not isinstance(v, int) or isinstance(v, bool) or v < 0:
            err.append("driver.fixture_free_bytes_extension: a fixture plan's test value only, a whole number of bytes")
    # LANG_CFG_CHECK (coordinator 11-16 17:43; JUDGE_MERGED 3.2, 3.4; the director: no KiCad process on the PC uses or
    # writes the user's config): the plan pins KiCad's language and its private config template
    lang = d.get("kicad_lang")
    if plan["platform"] == "pc":
        # Part 4 V16 (coordinator ruling (c), 11-17; R61 with no label table): on the PC KiCad's language is the
        # template's system.language; the plan writes that label itself (e.g. 简体中文), checked byte-equal at the gate
        if not isinstance(lang, str) or not lang.strip() or lang.strip().lower() == "default":
            err.append("driver.kicad_lang: on the PC KiCad's own system.language label, byte-equal to the pinned "
                       "template's (e.g. 简体中文; never Default)")
    elif not isinstance(lang, str) or not re.fullmatch(r"[A-Za-z]{1,8}(_[A-Za-z]{2})?(\.[A-Za-z0-9-]+)?", lang):
        err.append("driver.kicad_lang: on the box the locale every KiCad process runs in (passed as PCB_KICAD_LANG; "
                   "harness kicad_env.py sets LANG and LC_ALL from it), e.g. zh_CN.UTF-8 as the production box")
    # Part 6 F-07 (MERGED:232; JUDGE_MERGED 3.7): the pre-flight that measures JENV.json's items again; on the real path
    # the judge repo's box/jenv.py check (JENV_CHECK_ARGV), a fixture plan may name a stand-in
    pf = d.get("preflight")
    if not isinstance(pf, dict) or not isinstance(pf.get("jenv_argv"), list) or not pf["jenv_argv"] or \
            not all(isinstance(x, str) for x in pf["jenv_argv"]):
        err.append("driver.preflight: {jenv_argv}: JUDGE_MERGED 3.7's pre-flight, %s on the real path (MERGED:232)"
                   % json.dumps(JENV_CHECK_ARGV))
    elif not plan.get("fixture") and pf["jenv_argv"] != JENV_CHECK_ARGV:
        err.append("driver.preflight.jenv_argv must be %s on the real path: the judge repo's box/jenv.py check, no other "
                   "program (MERGED:232; as P2 check P21)" % json.dumps(JENV_CHECK_ARGV))
    # Part 6 F-07 (JUDGE_MERGED 1.8): a segment that reads the pin names it, so that 1.8's pre-flight can run
    for seg in plan["segments"]:
        ref = seg.get("reference") or {}
        pin = ref.get("pin")
        if ref.get("how") == "pin" and (not isinstance(pin, dict) or not isinstance(pin.get("manifest"), str)
                                        or not os.path.isfile(pin["manifest"])
                                        or not re.fullmatch(r"[0-9a-f]{64}", str(pin.get("manifest_sha256", "")))
                                        or not isinstance(pin.get("root"), str) or not os.path.isdir(pin["root"])
                                        or not isinstance(pin.get("board_input", ""), str)):
            err.append("segment %r: reference.pin {manifest, manifest_sha256, root[, board_input]}: the pin the segment "
                       "reads, for JUDGE_MERGED 1.8's pre-flight (box/pinseed.py preflight; MERGED:232)" % seg["name"])
    jc = d.get("judge_code")
    if not isinstance(jc, dict) or not isinstance(jc.get("root"), str) or not os.path.isdir(jc["root"]) \
            or not isinstance(jc.get("sha256"), dict) or sorted(jc["sha256"]) != sorted(JUDGE_FILES) \
            or not all(re.fullmatch(r"[0-9a-f]{64}", str(v)) for v in jc["sha256"].values()):
        err.append("driver.judge_code: {root: the judge repo, sha256: {%s: sha256}}: the judge repo's code the driver "
                   "runs (box/kcfg.py env_for, box/quiet.py, box/jenv.py, box/pinseed.py, harness/kicad_env.py; Part 6)"
                   % ", ".join(JUDGE_FILES))
    elif not plan.get("fixture") and os.path.normcase(os.path.abspath(jc["root"])) != os.path.normcase(JUDGE_ROOT):
        err.append("driver.judge_code.root %s: on the real path the judge repo the driver sits in, %s (its files are of "
                   "the driver's commit)" % (jc["root"], JUDGE_ROOT))
    kc = d.get("kicad_config")
    want_env = KCFG_ENV.get(plan["platform"])
    if not isinstance(kc, dict) or kc.get("env") != want_env \
            or not isinstance(kc.get("template"), str) or not os.path.isdir(kc["template"]) \
            or not re.fullmatch(r"[0-9a-f]{64}", str(kc.get("template_sha256", ""))):
        err.append("driver.kicad_config: {template: the pinned template folder (XDG_CONFIG_HOME's layout, "
                   "<template>/kicad/9.0/), template_sha256: its tree sha256, env: %s exactly (box/kcfg.py's per-job "
                   "keys: a fresh copy of the template and an empty cache per run, 2.0.4; P2 check P2)}: never the "
                   "user's config or cache" % json.dumps(want_env))
    elif not os.path.isdir(os.path.join(kc["template"], "kicad")):
        err.append("driver.kicad_config.template %s is not in XDG_CONFIG_HOME's layout (no kicad folder; box/kcfg.py)"
                   % kc["template"])
    for s in d.get("stubs") or []:
        if not isinstance(s, dict) or not re.fullmatch(r"[A-Za-z0-9_]+", str(s.get("name", ""))) or not isinstance(s.get("rc"), int):
            err.append("driver.stubs: [{name, rc, message}]")
    tr = d.get("trees")
    if not isinstance(tr, dict) or not all(re.fullmatch(r"[0-9a-f]{64}", str(tr.get(k, ""))) for k in ("old", "new")):
        err.append("driver.trees: {old, new} tree sha256 of each code tree (tree_sha256; 2.0.1 binds each arm to its "
                   "commit, 2.0.4 checks the trees by hash)")
    qc = d.get("quiet_check")
    # Part 6 F-08 (RUN_RECORDS.md rule 6 line 3, the box: 'Before each timed job the driver records the 1-minute load
    # and every process outside its own tree above 0.5 core, and does not start while one exists or while the two guards
    # above fail'): a quiet check on both platforms; with argv a program (the PC: q2quiet.ps1), without argv the samples
    # of the monitor's sampler (box/quiet.py's sample, L's), until one is quiet. The box's real path names no argv
    if not isinstance(qc, dict) or not _num_pos(qc.get("max_wait_s")) or not _num_pos(qc.get("every_s")) or \
            ("argv" in qc and (not isinstance(qc["argv"], list) or not qc["argv"]
                               or not all(isinstance(x, str) for x in qc["argv"]))) or \
            (plan["platform"] == "pc" and "argv" not in qc and not plan.get("fixture")) or \
            (plan["platform"] == "box" and "argv" in qc and not plan.get("fixture")):
        err.append("driver.quiet_check: {argv, max_wait_s, every_s} on the PC (q2quiet.ps1), {max_wait_s, every_s} on "
                   "the box (box/quiet.py's sample until one is quiet); every run starts only when the rule 6 quiet "
                   "check passes (2.0.4; RUN_RECORDS.md rule 6, line 3 on the box)")
    # Part 6 F-08 (rule 6 lines 2 and 4: 'the mean over one window of 5 s', 'During a timed step the same sample is
    # taken every 60 s by a monitor started with the job'; every run is timed, line 1: the driver's wall limit can cut
    # it short): the monitor's cadence and window; its sampler is the judge repo's box/quiet.py (L's interface,
    # sample(window_s, own_pid)); a fixture plan may name a stand-in module and a faster cadence
    mo = d.get("monitor")
    if not isinstance(mo, dict) or not _num_pos(mo.get("every_s")) or not _num_pos(mo.get("window_s")) or \
            ("sampler" in mo and (not plan.get("fixture") or not isinstance(mo["sampler"], str)
                                  or not os.path.isfile(mo["sampler"]))):
        err.append("driver.monitor: {every_s, window_s} (rule 6 lines 2 and 4: a sample of box/quiet.py every 60 s over "
                   "a 5 s window during each run; a fixture plan may add sampler, a stand-in module's path)")
    elif not plan.get("fixture") and (mo["every_s"] != 60 or mo["window_s"] != 5):
        err.append("driver.monitor: every_s 60 and window_s 5 on the real path (rule 6 lines 2 and 4), not %s / %s" % (
            mo["every_s"], mo["window_s"]))
    ss = d.get("system_sample")
    if plan["platform"] == "pc" or ss is not None:
        # P2 check P5 (rule 6: every read-out states System's cores at the start and during the run)
        if not isinstance(ss, dict) or not isinstance(ss.get("argv"), list) or not ss["argv"] or \
                not all(isinstance(x, str) for x in ss["argv"]):
            err.append("driver.system_sample: {argv}; on the PC System's cores are sampled at each run's start and "
                       "end (RUN_RECORDS.md rule 6: the read-out states them during the run; P2 check P5)")
    if plan["platform"] == "pc" and not plan.get("fixture"):
        if (qc or {}).get("argv") != QUIET_ARGV:
            err.append("driver.quiet_check.argv must be %s on the real path: the committed q2quiet.ps1 beside the "
                       "driver, no other program (P2 check P21)" % json.dumps(QUIET_ARGV))
        if (ss or {}).get("argv") != SAMPLE_ARGV:
            err.append("driver.system_sample.argv must be %s on the real path (P2 check P21)" % json.dumps(SAMPLE_ARGV))
    fl = d.get("disk_floor_gb", 10)
    if not isinstance(fl, (int, float)) or isinstance(fl, bool) or fl < 0 or (fl < 10 and not plan.get("fixture")):
        err.append("driver.disk_floor_gb: free space kept under the output besides the next run's estimate, at least 10 "
                   "(GB; coordinator 11-16 22:18); only a fixture plan may name less")
    if "fixture_max_starts" in d and (not plan.get("fixture") or not isinstance(d["fixture_max_starts"], int)
                                      or isinstance(d["fixture_max_starts"], bool) or d["fixture_max_starts"] < 1):
        err.append("driver.fixture_max_starts: a fixture plan's cap on the starts per board and segment (a disk or "
                   "time measurement, no test); a positive whole number, and only in a fixture plan")
    names = [s["name"] for s in plan["segments"]]
    sides = {}
    for seg in plan["segments"]:
        if seg.get("skip"):
            continue
        r = seg.get("run")
        if not isinstance(r, dict) or not isinstance(r.get("argv"), list) or not r["argv"]:
            err.append("segment %r: run.argv" % seg["name"])
            continue
        sr = r.get("setup_rc", [])
        if not isinstance(sr, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in sr):
            err.append("segment %r: run.setup_rc is a list of exit codes" % seg["name"])
        elif any(str(x).replace("\\", "/").endswith("q2seg.py") for x in r["argv"]) and 3 not in sr:
            err.append("segment %r: runs q2seg.py, so run.setup_rc must hold 3 (q2seg.py: the tree lacks the function "
                       "or module; P2 check P22)" % seg["name"])
        dirs = r.get("dirs") or {}
        if not all(isinstance(dirs.get(k), str) and dirs[k] for k in ("wd", "jd")):
            err.append("segment %r: run.dirs {wd, jd} (run-relative, may hold <BOARD>)" % seg["name"])
            continue
        parts = {k: dirs[k].replace("\\", "/").strip("/").split("/") for k in ("wd", "jd")}
        for k, ps in parts.items():
            if dirs[k].startswith(("/", "\\")) or re.match(r"[A-Za-z]:", dirs[k]) or any(x in ("", ".", "..") for x in ps) \
                    or ps[0] in DRIVER_NAMES:
                err.append("segment %r: run.dirs.%s %r is a folder inside the run dir, not '.', '..' or a name the "
                           "driver writes %s" % (seg["name"], k, dirs[k], DRIVER_NAMES))
        a_, b_ = parts["wd"], parts["jd"]
        if a_[:len(b_)] == b_ or b_[:len(a_)] == a_:
            err.append("segment %r: wd and jd are two folders, neither inside the other" % seg["name"])
        sides[seg["name"]] = (a_[0], b_[0])
        for inp in seg.get("inputs") or []:
            if not inp.get("name") or not inp.get("board"):
                err.append("segment %r: every input has board and name (driver)" % seg["name"])
            if inp.get("board") == "*" and "from" not in inp:
                err.append("segment %r: board '*' only for an input taken from the segment before" % seg["name"])
            f = inp.get("from")
            if f and f.get("segment") not in names[:names.index(seg["name"])]:
                err.append("segment %r input %r: from names an earlier segment" % (seg["name"], inp.get("name")))
            to = inp.get("to")
            if to is not None and (not isinstance(to, str) or to.startswith(("/", "\\")) or ".." in to.replace("\\", "/").split("/")
                                   or to.replace("\\", "/").split("/")[0] in DRIVER_NAMES):
                err.append("segment %r input %r: to is a path inside the run dir" % (seg["name"], inp.get("name")))
        # the final 2.0.2 (Part 4 V12): an input the change rewrites on purpose is compared as an output of the run
        # (2.2), so its staged copy sits inside wd or jd, where the comparator reads files
        for nm in seg.get("rewritten_inputs") or []:
            hits = [i for i in seg.get("inputs") or [] if nm in (i.get("name"), str(i.get("to") or "").replace("\\", "/").split("/")[-1])]
            for i in hits:
                tp = str(i.get("to") or "").replace("\\", "/").strip("/").split("/")
                if not i.get("to") or not any(tp[:len(parts[k])] == parts[k] and len(tp) > len(parts[k]) for k in ("wd", "jd")):
                    err.append("segment %r: rewritten input %r is compared as an output, so its staged copy (to %r) sits "
                               "inside wd or jd (the final 2.0.2)" % (seg["name"], nm, i.get("to")))
    # a forced arm's marker folder and PCBR_TEST_KICAD_FAIL sit in the run dir outside wd and jd of every segment the arm
    # runs in (2.5.5; the plan check knows only the default names)
    for a in plan["arms"]:
        fz = a.get("forced")
        if not fz:
            continue
        own = [s for s in (a.get("segments") or names) if s in sides]
        tops = []
        if fz.get("marker"):
            tops.append(str(fz["marker"].get("dir") or "").replace("\\", "/").split("/")[0])
        fo = str((a.get("env") or {}).get("PCBR_TEST_KICAD_FAIL", ""))
        if fo:
            tops.append(fo.replace("\\", "/").split("/")[1] if fo.startswith("<RUN>/") else "")
        for t in tops:
            if t in DRIVER_NAMES or any(t in sides[s] for s in own) or t in ("", ".", ".."):
                err.append("arm %r: marker folder / PCBR_TEST_KICAD_FAIL %r must be a fresh folder of the run dir, outside "
                           "wd and jd and the driver's names" % (a["name"], t))
    # the final 2.1.4 (Part 4 V14): a Python hunk's traced run wraps the segment's own command in q2trace.py, so the
    # segment runs <python> [flags] <script>; a Rust hunk's traced run may set env (its counter's switch), never a
    # pinned key
    segd = {s["name"]: s for s in plan["segments"]}
    for i, h in enumerate(plan.get("changed_hunks") or []):
        s = segd.get(h.get("segment")) or {}
        if h.get("lang") == "python" and py_split((s.get("run") or {}).get("argv") or []) is None:
            err.append("changed_hunks[%d]: segment %r does not run <python> [flags] <script>, so no line tracer can wrap "
                       "it (2.1.4)" % (i, h.get("segment")))
        he = h.get("env") or {}
        if not isinstance(he, dict) or any(k_ in ("PCB_KICAD_LANG", "LANG", "LC_ALL") + KCFG_KEYS or k_.startswith("LC_")
                                           for k_ in he):
            err.append("changed_hunks[%d]: env is an object and sets no pinned key" % i)
    # Part 7 item 2 (the director 16:4x; the coordinator): N, the boards run at once, is written in the plan and so fixed
    # before the first run, with the figures it is checked against at the gate (parallel_gate)
    pa = d.get("parallel")
    if not isinstance(pa, dict) or not all(_whole_pos(pa.get(k_)) for k_ in ("n", "peak_run_bytes")) \
            or not isinstance(pa.get("peak_from"), str) or not pa["peak_from"].strip():
        err.append("driver.parallel: {n: the boards run at once (1: one at a time), peak_run_bytes: one run's measured "
                   "peak memory, peak_from: where it was measured[, busy_cores_per_run, busy_from]}, whole numbers >= 1 "
                   "(Part 7 item 2; Part 8 item 4)")
    elif "threads_per_run" in pa:
        # Part 8 item 4 (the coordinator 11-17 18:5x; R118): the CPU bound takes one run's measured busy cores, not
        # KiCad's thread pool; the old key is refused, not passed over
        err.append("driver.parallel.threads_per_run is no longer read (Part 8 item 4): the CPU bound is one run's "
                   "measured busy cores, busy_cores_per_run, named from a BUSY.json the driver wrote (busy_from)")
    elif ("busy_cores_per_run" in pa) != ("busy_from" in pa) or (
            "busy_from" in pa and (not _whole_pos(pa.get("busy_cores_per_run")) or not isinstance(pa["busy_from"], dict)
                                   or not isinstance(pa["busy_from"].get("path"), str)
                                   or not re.fullmatch(r"[0-9a-f]{64}", str(pa["busy_from"].get("sha256", ""))))):
        err.append("driver.parallel: busy_cores_per_run (a whole number >= 1) and busy_from {path, sha256} (the BUSY.json "
                   "it is taken from) come together (Part 8 item 4)")
    if isinstance(pa, dict) and ("basis" in pa or "load_cell" in pa):
        err.append(TOP_BASIS_ERR)               # R155 (甲1): the mean basis is a busy_by_segment entry's only
    # the switches (SWITCH_RULINGS; the director 11-18 01:5x): a plan names one only with a ruling that allows it
    sws = d.get("switches")
    if sws is not None:
        if not isinstance(sws, dict) or not sws or any(k not in SWITCH_RULINGS or not isinstance(v, str)
                                                      for k, v in sws.items()):
            err.append("driver.switches: {switch: the ruling id that allows it}, switches %s (the director 11-18 "
                       "01:5x)" % ", ".join(sorted(SWITCH_RULINGS)))
        else:
            for k, v in sorted(sws.items()):
                if v not in SWITCH_RULINGS[k]:
                    err.append("driver.switches.%s: ruling %r turns no switch ON (the rulings that do: %s); the switch "
                               "stays OFF until a ruling lists it" % (k, v, ", ".join(SWITCH_RULINGS[k]) or "none yet"))
    on_ = switches_on(plan)
    if on_:
        # RULES_GAPS 11-18 09:23 (the coordinator 09:2x): the caps with any switch ON, and n_across_boards only with
        # post_off_inline (no inline post job of a time_limited segment while other boards' runs are in flight)
        if isinstance(pa, dict) and _whole_pos(pa.get("n")) and pa["n"] > SWITCH_CAPS["n"]:
            err.append("driver.parallel.n %d is above %d: with a switch ON (%s) N is at most %d in every segment "
                       "(RULES_GAPS 11-18 09:23 condition 1)" % (pa["n"], SWITCH_CAPS["n"], ", ".join(on_),
                                                                 SWITCH_CAPS["n"]))
        w_ = d.get("workers", 1)
        if isinstance(w_, int) and not isinstance(w_, bool) and w_ > SWITCH_CAPS["workers"]:
            err.append("driver.workers %d is above %d: with a switch ON (%s) W is at most %d (RULES_GAPS 11-18 09:23)"
                       % (w_, SWITCH_CAPS["workers"], ", ".join(on_), SWITCH_CAPS["workers"]))
        if "n_across_boards" in on_ and "post_off_inline" not in on_:
            err.append("driver.switches: n_across_boards is ON only with post_off_inline ON in the same plan (RULES_GAPS "
                       "11-18 09:23): a time_limited segment's post jobs go to the workers, none inline while other "
                       "boards' runs are in flight")
        if "n_across_boards" in on_ and isinstance(w_, int) and not isinstance(w_, bool) and w_ < 1:
            # the coordinator 11-18 12:0x (the checker's 乙2): with W 0 the post jobs run in the driver's own process
            # (Post.submit) while other boards' runs are in flight
            err.append("driver.workers %d: with n_across_boards ON W is at least 1 (the post jobs in a worker process, "
                       "none in the driver's own while other boards' runs are in flight; the coordinator 11-18 12:0x)"
                       % w_)
        if "n_across_boards" in on_ and isinstance(pa, dict) and _whole_pos(pa.get("n")):
            # the coordinator 11-18 12:0x (the checker's 乙5): every segment run at N > 1 is checked against its own
            # measured busy cores (busy_per_segment, busy_by_segment), never the plan's one value (prime's 76 cores
            # passing at N 8 on S0's)
            nb_ = pa.get("n_by_segment") if isinstance(pa.get("n_by_segment"), dict) else {}
            own_ = pa.get("busy_by_segment") if "busy_per_segment" in on_ and isinstance(pa.get("busy_by_segment"),
                                                                                         dict) else {}
            lack = [s.get("name") for s in plan["segments"] if not s.get("skip") and s.get("name") not in own_
                    and (nb_[s["name"]] if _whole_pos(nb_.get(s.get("name"))) else pa["n"]) > 1]
            if lack:
                err.append("driver.parallel.busy_by_segment: with n_across_boards ON every segment run at N > 1 is "
                           "checked against its own measured busy cores (busy_per_segment ON, an entry of its own; the "
                           "coordinator 11-18 12:0x): %s has none" % ", ".join(str(x) for x in lack))
    if isinstance(pa, dict) and "n_by_segment" in pa:
        # the coordinator 11-18 12:0x (the checker's 乙4): N per segment, read only with n_across_boards ON; a segment
        # not named runs at driver.parallel.n; the self-test's segments still equal its N (parallel_gate)
        nb, names = pa["n_by_segment"], {s.get("name") for s in plan["segments"]}
        if not switch_on(plan, "n_across_boards"):
            err.append("driver.parallel.n_by_segment is read only with the switch n_across_boards ON (driver.switches)")
        elif not isinstance(nb, dict) or not nb or any(k_ not in names or not _whole_pos(v_) or v_ > SWITCH_CAPS["n"]
                                                       for k_, v_ in nb.items()):
            err.append("driver.parallel.n_by_segment: {segment of the plan: N, a whole number from 1 to %d}; a segment "
                       "not named runs at driver.parallel.n (n_across_boards; the coordinator 11-18 12:0x)"
                       % SWITCH_CAPS["n"])
    if isinstance(pa, dict) and "busy_by_segment" in pa:
        bs, names = pa["busy_by_segment"], {s.get("name") for s in plan["segments"]}
        if not switch_on(plan, "busy_per_segment"):
            err.append("driver.parallel.busy_by_segment is read only with the switch busy_per_segment ON "
                       "(driver.switches)")
        elif not isinstance(bs, dict) or not bs or any(
                k_ not in names or not isinstance(v_, dict) or not _whole_pos(v_.get("busy_cores_per_run"))
                or not isinstance(v_.get("busy_from"), dict) or not isinstance(v_["busy_from"].get("path"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", str(v_["busy_from"].get("sha256", ""))) for k_, v_ in bs.items()):
            err.append("driver.parallel.busy_by_segment: {segment of the plan: {busy_cores_per_run (a whole number >= "
                       "1), busy_from {path, sha256}}} (busy_per_segment)")
        else:
            err.extend(busy_basis_errors(plan, pa, bs))
    if "fixture_machine" in d:
        fm = d["fixture_machine"]
        if plan.get("fixture") and isinstance(fm, dict) and "memory_files" in fm and not fixture_machine_ok(fm):
            err.append(FIXTURE_MEMORY_FILES_ERR)
        elif not plan.get("fixture") or not fixture_machine_ok(fm):
            err.append("driver.fixture_machine: a fixture plan's test value only, {cores, mem_available_bytes} in place "
                       "of the machine's; the real path reads the machine (Part 7 item 2)")
    # Part 8 item 3 (R117): the worker processes of the runs' post jobs (default 1; 0: in the driver's own process)
    if "workers" in d and not (isinstance(d["workers"], int) and not isinstance(d["workers"], bool) and d["workers"] >= 0):
        err.append("driver.workers: the worker processes of the runs' post jobs, a whole number >= 0 (0: in the driver's "
                   "own process; Part 8 item 3)")
    # Part 10: the reading per board in k worker processes (default 0: in the driver's own process)
    if "read_workers" in d and not (isinstance(d["read_workers"], int) and not isinstance(d["read_workers"], bool)
                                    and d["read_workers"] >= 0):
        err.append("driver.read_workers: the reading's worker processes, a whole number >= 0 (0: in the driver's own "
                   "process; Part 10)")
    # R150: P, the largest per-board peak memory of a read worker the plan expects (from a measurement, with margin)
    if "read_board_peak_bytes" in d and not _whole_pos(d["read_board_peak_bytes"]):
        err.append("driver.read_board_peak_bytes: P, a read worker's largest per-board peak memory in bytes, a whole "
                   "number >= 1 (R150's k rule)")
    if "fixture_post_sleep_s" in d:
        fs_ = d["fixture_post_sleep_s"]
        if not plan.get("fixture") or not isinstance(fs_, (int, float)) or isinstance(fs_, bool) or fs_ < 0:
            err.append("driver.fixture_post_sleep_s: a fixture plan's test value only, seconds >= 0 each post job waits "
                       "first (Part 8 item 3)")
    if "fixture_fs" in d:
        ff = d["fixture_fs"]
        if not plan.get("fixture") or not isinstance(ff, dict) or set(ff) != {"frsize", "free_inodes"} \
                or not _whole_pos(ff["frsize"]) or not isinstance(ff["free_inodes"], int) \
                or isinstance(ff["free_inodes"], bool) or ff["free_inodes"] < 0:
            err.append("driver.fixture_fs: a fixture plan's test value only, {frsize, free_inodes} in place of the "
                       "output's file system; the real path reads it (Part 9 item 1, R120)")
    # PACK (the coordinator 11-18 01:1x): the runs' new chunks in packs, for every plan; false (each chunk a <sha256>.gz
    # blob, as before PACK) is a fixture plan's test value only
    if "store_pack" in d and (not plan.get("fixture") or not isinstance(d["store_pack"], bool)):
        err.append("driver.store_pack: a fixture plan's test value only, true or false (false: each chunk and chunk list "
                   "a <sha256>.gz blob, as before PACK); every other plan stores them in packs (PACK)")
    if d.get("store_pack", True) is not False:
        try:
            import sqlite3  # noqa: F401
        except ImportError as e:
            err.append("PACK: the pack index is a SQLite database and this Python's sqlite3 does not import: %s" % e)
    for k in ("tree_wait_s", "kill_wait_s"):
        if k in d and not _num_pos(d[k]):
            err.append("driver.%s: seconds > 0 (P2 check P7, P23)" % k)
    for prog, argv in (d.get("real_kicad") or {}).items():
        if isinstance(argv, list) and argv and not os.path.isfile(str(argv[0])):
            err.append("driver.real_kicad.%s: %s is not a file" % (prog, argv[0]))
    for a in plan["arms"]:
        pinned = sorted(k for k in (a.get("env") or {}) if k in ("PCB_KICAD_LANG", "LANG", "LC_ALL") + KCFG_KEYS
                        or k.startswith("LC_"))
        if pinned:
            err.append("arm %r: env %s is part of the pinned environment, the same in every arm (driver.kicad_lang, "
                       "driver.kicad_config)" % (a["name"], pinned))
    # Part 7 (the Part 6 check N4; MERGED:232 'every item of JENV.json are the pinned environment's'; R94 rewritten): no
    # switch of an arm, a segment or a changed hunk sets a variable box/jenv.py records as a JENV item (its ENV_PREFIXES):
    # the 3.7 pre-flight measures the environment every run shares, without switches, and would not see it. Refused (the
    # strict side of 'refuse or compare')
    sw = [("arm %r" % a["name"], a.get("env")) for a in plan["arms"]] + \
         [("segment %r" % s["name"], s.get("env")) for s in plan["segments"]] + \
         [("changed_hunks[%d]" % i, h.get("env")) for i, h in enumerate(plan.get("changed_hunks") or [])]
    for where, e_ in sw:
        bad_ = sorted(k for k in (e_ if isinstance(e_, dict) else {}) if k.startswith(JENV_ENV_PREFIXES))
        if bad_:
            err.append("%s: env %s sets a variable box/jenv.py records as a JENV item (ENV_PREFIXES %s); every JENV "
                       "item is the pinned environment's and the 3.7 pre-flight runs without switches (MERGED:232; "
                       "R94)" % (where, bad_, ", ".join(JENV_ENV_PREFIXES)))
        # Part 10 A2 (RULES_GAPS 11-17 20:46; MERGED:232): a switch may set only keys on an allow-list that cannot
        # reach KiCad, the router's own PCBR_* keys; any other (PYTHONUSERBASE, PYTHONPLATLIBDIR, APPDATA, HOME, ...)
        # could move what KiCad's python loads, unseen by the 3.7 pre-flight. A new key goes to the coordinator first
        other_ = sorted(k for k in (e_ if isinstance(e_, dict) else {}) if not k.startswith(SWITCH_ALLOWED))
        if other_:
            err.append("%s: env %s: a switch may set only %s keys (Part 10 A2, RULES_GAPS 11-17 20:46: keys that "
                       "cannot reach KiCad; a new key goes to the coordinator first)" % (
                           where, other_, "/".join(p_ + "*" for p_ in SWITCH_ALLOWED)))
    # Part 10 B4 (RULES_GAPS 11-17 20:46; MERGED:238): a real plan says of every segment whether its outputs depend on a
    # time limit (time_limited; such a segment runs at N = 1), and names its 2.7.1 self-test (driver.parallel.selftest:
    # "this" for the self-test's own plan, else the self-test's GATE.json by path and sha256), whose N per segment a
    # test's must equal
    for s in plan["segments"]:
        if "time_limited" in s and not isinstance(s["time_limited"], bool):
            err.append("segment %r: time_limited is true or false (Part 10 B4)" % s["name"])
        elif "time_limited" not in s and not plan.get("fixture"):
            err.append("segment %r: time_limited (true or false): whether its outputs depend on a time limit; such a "
                       "segment runs at N = 1 (Part 10 B4, MERGED:238)" % s["name"])
        if "selftest_segment" in s and not (isinstance(s["selftest_segment"], str) and s["selftest_segment"]):
            err.append("segment %r: selftest_segment names the self-test's segment it mirrors (Part 10 B4)" % s["name"])
    st_ = (pa or {}).get("selftest") if isinstance(pa, dict) else None
    if st_ is None and not plan.get("fixture"):
        err.append("driver.parallel.selftest: \"this\" (the plan is a 2.7.1 self-test's own) or {path, sha256} (the "
                   "self-test's GATE.json): a test's N equals its self-test's, segment by segment (Part 10 B4)")
    elif st_ is not None and st_ != "this" and not (
            isinstance(st_, dict) and isinstance(st_.get("path"), str)
            and re.fullmatch(r"[0-9a-f]{64}", str(st_.get("sha256", "")))):
        err.append("driver.parallel.selftest: \"this\" or {path, sha256} (Part 10 B4)")
    if "fixture_extension_error" in d and (not plan.get("fixture") or d["fixture_extension_error"] is not True):
        err.append("driver.fixture_extension_error: a fixture plan's test value only, true (Part 10 B1)")
    # Part 7 (the Part 6 check N17; JUDGE_MERGED 1.8): an arm that reads the pin names it, for 1.8's pre-flight
    for a in plan["arms"]:
        pin = a.get("pin")
        if pin is not None and (not isinstance(pin, dict) or not isinstance(pin.get("manifest"), str)
                                or not os.path.isfile(pin["manifest"])
                                or not re.fullmatch(r"[0-9a-f]{64}", str(pin.get("manifest_sha256", "")))
                                or not isinstance(pin.get("root"), str) or not os.path.isdir(pin["root"])
                                or not isinstance(pin.get("board_input", ""), str)):
            err.append("arm %r: pin {manifest, manifest_sha256, root[, board_input]}: the pin the arm reads, for "
                       "JUDGE_MERGED 1.8's pre-flight (box/pinseed.py preflight; Part 7, N17)" % a["name"])
    for seg in plan["segments"]:
        # Part 6 F-04: a segment's env is its own switch, never a key of the pinned environment or the driver's own
        se = seg.get("env") or {}
        pinned = sorted(k for k in (se if isinstance(se, dict) else {}) if k in ("PCB_KICAD_LANG", "LANG", "LC_ALL")
                        + KCFG_KEYS or k.startswith("LC_") or k in (q2rec.ENV_LOG, "Q2_FIXTURE", "Q2TRACE")
                        or k.startswith(("PCB_KICAD_", "PCB_JAVA")))
        if pinned:
            err.append("segment %r: env %s is part of the pinned environment or the driver's own keys, the same in "
                       "every segment (driver.kicad_lang, driver.kicad_config, the recorder)" % (seg["name"], pinned))
    if err:
        raise Stop("plan driver keys: " + "; ".join(err))


def _num_pos(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0


def _whole_pos(x):
    return isinstance(x, int) and not isinstance(x, bool) and x >= 1


PC_CAP_BYTES = 26 * 10 ** 9      # the user's cap for our work on the PC (26 GB)


MEM_FILES = collections.OrderedDict([("meminfo", "/proc/meminfo"), ("memory.max", "/sys/fs/cgroup/memory.max"),
                                     ("memory.current", "/sys/fs/cgroup/memory.current"),
                                     ("memory.stat", "/sys/fs/cgroup/memory.stat")])
FIXTURE_MEMORY_FILES_ERR = ("driver.fixture_machine.memory_files: {meminfo, memory.max, memory.current, memory.stat}, "
                            "each the text of that file (/proc/meminfo, the cgroup v2 files): a fixture plan's stand-in "
                            "for the machine's memory files, in place of mem_available_bytes (R153)")


def fixture_memory_files_ok(fm):
    """R153: driver.fixture_machine's memory_files (in place of mem_available_bytes) is {meminfo, memory.max,
    memory.current, memory.stat}, each a text (the file's content)"""
    if "memory_files" not in fm:
        return True
    mf = fm["memory_files"]
    return isinstance(mf, dict) and set(mf) == set(MEM_FILES) and all(isinstance(v, str) for v in mf.values())


def fixture_machine_ok(fm):
    """driver.fixture_machine: {cores, mem_available_bytes}, whole numbers >= 1 (Part 7 item 2), or R153's {cores,
    memory_files} (fixture_memory_files_ok)"""
    return isinstance(fm, dict) and set(fm) in ({"cores", "mem_available_bytes"}, {"cores", "memory_files"}) and \
        _whole_pos(fm["cores"]) and (_whole_pos(fm["mem_available_bytes"]) if "mem_available_bytes" in fm
                                     else fixture_memory_files_ok(fm))


def mem_parts_from(texts):
    """R153 (the coordinator 11-19 09:2x, 09:5x, 10:0x; the director 09:5x, 10:0x): the available memory from the texts
    of /proc/meminfo and the cgroup v2 memory.max, memory.current and memory.stat (a text None: the file could not be
    read): the least of MemAvailable and memory.max less (memory.current less memory.stat's inactive_file). The inactive
    file pages, the page cache the kernel reclaims first, count as available; active_file does not. With no
    inactive_file the cgroup term is memory.max less memory.current, R100's. -> {MemAvailable (bytes: meminfo's kB x
    1024), memory.max (None: no file, or "max", no limit), memory.current, inactive_file (bytes), figure (the one the
    gates use), figure_r100 (the least of MemAvailable and memory.max less memory.current, R100's measure: for the
    record)}"""
    def num(t):
        try:
            return int(str(t).strip())
        except (TypeError, ValueError):
            return None
    avail = None
    for ln in (texts.get("meminfo") or "").splitlines():
        if ln.startswith("MemAvailable:"):
            try:
                avail = int(ln.split()[1]) * 1024
            except (IndexError, ValueError):
                avail = None
            break
    lim = num(texts.get("memory.max"))          # "max" (no limit) and an unreadable file: None
    cur = num(texts.get("memory.current"))
    inact = None
    for ln in (texts.get("memory.stat") or "").splitlines():
        f = ln.split()
        if len(f) == 2 and f[0] == "inactive_file":
            inact = num(f[1])
            break
    # R154 (the R153 checker's 丙E1): inactive_file within [0, memory.current], so the cgroup term is never above
    # memory.max at one instant however the files' reads interleave with the cgroup's growth (the value read kept)
    inact_read = inact
    if inact is not None and cur is not None:
        inact = max(0, min(inact, cur))
    r100_cg = lim - cur if lim is not None and cur is not None else None
    cg = lim - (cur - inact) if r100_cg is not None and inact is not None else r100_cg
    vals = [x for x in (avail, cg) if x is not None]
    vals_r100 = [x for x in (avail, r100_cg) if x is not None]
    parts = collections.OrderedDict([("MemAvailable", avail), ("memory.max", lim), ("memory.current", cur),
                                     ("inactive_file", inact), ("figure", min(vals) if vals else None),
                                     ("figure_r100", min(vals_r100) if vals_r100 else None)])
    if inact_read != inact:
        parts["inactive_file_read"] = inact_read
    return parts


def read_mem_now(T):
    """R153: the available memory the read side checks (R150's k rule in read_gate and read_start, ReadPool's hand-out
    check): machine_now's figure, and its parts when it was made of them (POSIX, or a fixture plan's
    driver.fixture_machine.memory_files). -> (bytes, mem_parts or None)"""
    m = machine_now(T)
    return m["mem_available_bytes"], m.get("mem_parts")


def machine_now(T):
    """Part 7 item 2: the cores and the available memory the gates check against (parallel_gate before the first run;
    R150's k rule and the hand-out check of the reading). A fixture plan may name them (driver.fixture_machine); else
    Windows: the logical processors (os.cpu_count) and GlobalMemoryStatusEx's available physical memory (its standby
    cache counted); POSIX: os.cpu_count, the affinity mask and the cgroup v2 cpu.max quota (the fewest), and R153's
    measure (mem_parts_from): the least of MemAvailable and the cgroup v2 memory.max less (memory.current less
    memory.stat's inactive_file); R100 took memory.max less memory.current. -> {cores, mem_available_bytes, how}, with
    mem_parts (the raw parts and the figure) when the figure was made of them: POSIX, or a fixture machine's
    memory_files (R153: {cores, memory_files} in place of {cores, mem_available_bytes})"""
    fm = (T.plan.get("driver") or {}).get("fixture_machine")    # (R150 reread: a comparator fixture names no driver)
    if fm is not None:
        if isinstance(fm.get("memory_files"), dict):
            parts = mem_parts_from(fm["memory_files"])
            if parts["figure"] is None:
                raise Stop("the available memory cannot be read from driver.fixture_machine.memory_files (R153)")
            return {"cores": fm["cores"], "mem_available_bytes": parts["figure"],
                    "how": "driver.fixture_machine (a fixture plan's test value): memory_files, R153's measure",
                    "mem_parts": parts}
        return {"cores": fm["cores"], "mem_available_bytes": fm["mem_available_bytes"],
                "how": "driver.fixture_machine (a fixture plan's test value)"}
    cores, how = os.cpu_count() or 1, ["os.cpu_count %s" % os.cpu_count()]
    if IS_WIN:
        import ctypes

        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
                        ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
                        ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
                        ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
                        ("ullAvailExtendedVirtual", ctypes.c_uint64)]
        ms = MS()
        ms.dwLength = ctypes.sizeof(MS)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
            raise Stop("GlobalMemoryStatusEx failed: the available memory cannot be read (Part 7 item 2)")
        mem = int(ms.ullAvailPhys)
        how.append("GlobalMemoryStatusEx ullAvailPhys")
        return {"cores": cores, "mem_available_bytes": mem, "how": "; ".join(how)}
    try:
        aff = len(os.sched_getaffinity(0))
        how.append("affinity %d" % aff)
        cores = min(cores, aff)
    except (AttributeError, OSError):
        pass
    try:
        q_, per = open("/sys/fs/cgroup/cpu.max").read().split()[:2]
        if q_ != "max":
            how.append("cgroup cpu.max %s/%s" % (q_, per))
            cores = min(cores, max(1, int(int(q_) // int(per))))
    except (OSError, ValueError):
        pass
    # R153: the four files read once (memory.stat added); the cgroup term counts inactive_file as available. R154
    # (丙E1): memory.stat is read before memory.current, so growth between the two reads only lowers the term
    texts = collections.OrderedDict()
    for name in ("meminfo", "memory.max", "memory.stat", "memory.current"):
        try:
            with open(MEM_FILES[name]) as f:
                texts[name] = f.read()
        except OSError:
            texts[name] = None
    parts = mem_parts_from(texts)
    if parts["MemAvailable"] is not None:
        how.append("MemAvailable")
    if parts["memory.max"] is not None and parts["memory.current"] is not None:
        how.append("cgroup memory.max %d less (memory.current %d less memory.stat inactive_file %s) (R153)" % (
            parts["memory.max"], parts["memory.current"],
            "%d" % parts["inactive_file"] if parts["inactive_file"] is not None else "unread: 0"))
    mem = parts["figure"]
    if mem is None:
        raise Stop("the available memory cannot be read (/proc/meminfo MemAvailable; Part 7 item 2)")
    return {"cores": cores, "mem_available_bytes": int(mem), "how": "; ".join(how), "mem_parts": parts}


def workers_gate(T):
    """Part 8 item 3 (R117): W, the worker processes of the runs' post jobs (driver.workers, default 1; 0: the post jobs
    in the driver's own process). On the PC's real path W <= 1: the user's rule allows two heavy Python processes, the
    driver and one worker. -> GATE.json's workers record"""
    W = T.plan["driver"].get("workers", 1)
    k = T.plan["driver"].get("read_workers", 0)
    if PLATFORM == "pc" and not T.plan.get("fixture") and W > 1:
        raise Stop("driver.workers %d: on the PC the user's rule allows two heavy Python processes, the driver and one "
                   "worker, so driver.workers is 0 or 1 on the PC's real path (Part 8 item 3)" % W)
    if PLATFORM == "pc" and not T.plan.get("fixture") and W + k > 1:
        raise Stop("driver.workers %d and driver.read_workers %d: on the PC the user's rule allows two heavy Python "
                   "processes, the driver and one more (Part 10)" % (W, k))
    # Parts 8-10 check W1 (RULES_GAPS 11-18 00:10 (1)): a time_limited segment's post jobs run in the driver's own
    # process after each run, before the next starts (Post.submit); the read workers read only when no run is in flight
    off_inline = switch_on(T.plan, "post_off_inline")      # a switch (SWITCH_RULINGS): W1 lifted when ON
    tl = [s["name"] for s in T.plan.get("segments") or [] if not s.get("skip") and s.get("time_limited")
          and not off_inline]
    rec = {"n": W, "read_k": k, "start": "multiprocessing spawn" if W else None, "post_between_runs": tl,
            "how": "Part 8 item 3: each run's CANON.json (its canonical forms and their chunks) and its keeping, in %s%s" % (
                "%d worker process%s while the next run goes on (at most %d jobs waiting)" % (W, "es" if W > 1 else "",
                                                                                            2 * W)
                if W else "the driver's own process when the run has ended",
                "; in the time_limited segments %s in the driver's own process after each run, before the next run "
                "starts, so no post job runs while a run is in flight (Parts 8-10 check W1; RULES_GAPS 11-18 00:10)" % (
                    ", ".join(tl)) if tl and W else "")}
    if off_inline:
        rec["switches"] = {"post_off_inline": T.plan["driver"]["switches"]["post_off_inline"]}
    return rec


def hand_out_order(plan, frozen_roots=()):
    """R151 (the coordinator 11-19 06:4x): the read workers' hand-out order, slowest first by a plain predictor, a sort
    key and not a model: the board's source .kicad_pcb bytes (the largest of its .kicad_pcb inputs with a path: the
    file at the path, else its frozen copy under one of frozen_roots/<segment>/<board>/<name>) x its planned runs (2.1.1's
    first set, base_order, in each segment the board runs in), descending, ties in the plan's order. A size that cannot
    be read is null and keys 0. -> [{board, pcb_bytes, planned_runs, key}] in that order"""
    struck = q2plan.struck_out(plan)
    rows = []
    for i, b in enumerate(plan["boards"]):
        bid, pcb, runs = b["id"], None, 0
        for seg in plan["segments"]:
            if seg.get("skip") or (bid, seg["name"]) in struck:
                continue
            arms = [a["name"] for a in plan["arms"] if a["name"] != "old"
                    and (a.get("segments") is None or seg["name"] in a["segments"])]
            runs += len(base_order(seg, arms))
            for inp in seg.get("inputs") or []:
                if inp.get("board") != bid or "path" not in inp or \
                        not str(inp.get("to") or inp["path"] or "").lower().endswith(".kicad_pcb"):
                    continue
                for p in [inp["path"]] + [os.path.join(r, seg["name"], bid, str(inp.get("name"))) for r in frozen_roots]:
                    try:
                        pcb = max(pcb or 0, os.path.getsize(p))
                        break
                    except (OSError, TypeError, ValueError):
                        continue
        rows.append((i, bid, pcb, runs))
    rows.sort(key=lambda x: (-((x[2] or 0) * x[3]), x[0]))
    return [collections.OrderedDict([("board", bid), ("pcb_bytes", pcb), ("planned_runs", runs),
                                     ("key", (pcb or 0) * runs)]) for _, bid, pcb, runs in rows]


HAND_OUT_HOW = ("R151 (the coordinator 11-19 06:4x): with k > 0 every map's jobs are handed out in this order, slowest "
                "first, each to the first free worker; the key is the board's source .kicad_pcb bytes x its planned "
                "runs (2.1.1's first set per segment), descending, ties in the plan's order; the results are merged in "
                "the plan's board order. At k 0 the jobs run one at a time in the driver's own process in the plan's "
                "order")


def read_gate(T, k, P, frozen_roots=()):
    """R150's k rule (the director RULES_GAPS 11-19 03:2x: 'k is set from W-R5f's measured per-board peak RSS, with
    margin'; the coordinator 03:5x): with k read workers and P (driver.read_board_peak_bytes) the available memory at the
    start is 64 GiB + k x 1.5 x P or more, else the test stops before anything is read (no verdict); each board's job then
    starts only while 1.5 x P is available (ReadPool). Without P, or with k 0, no memory check. The cores are
    parallel_gate's (it counts k). -> GATE.json's read_workers record (its rereads filled as workers die, its
    reading_starts as each reading pass starts: read_start, R151; hand_out: the hand-out order, hand_out_order, R151).
    With k 0 and no P the record is today's, {k, how} (Parts 8-10's switch-off guard, sw_off: GATE.json as the base's):
    no memory is checked, and a death in the driver's own process (a MemoryError, R151) adds rereads only then.
    R153 (the coordinator 11-19 09:2x, 09:5x; the director 09:5x): the figure is machine_now's, R153's measure (the
    cgroup term counts memory.stat's inactive_file as available); when it was made of parts (POSIX, or a fixture
    machine's memory_files) the record's mem_parts keeps them (MemAvailable, memory.max, memory.current, inactive_file,
    figure, figure_r100)"""
    if not k and P is None:
        return collections.OrderedDict([("k", 0), ("how", "in the driver's own process")])
    mem, parts = read_mem_now(T)
    rec = collections.OrderedDict([
        ("k", k), ("how", "Part 10, R150-R151: one job per worker at a time (more controls, the self-test and the "
                          "reading), each to the first free worker in the hand-out order, its units cache let go when "
                          "it ends; each board's output under read/<pass>/<board>.json, the combine reads only those"
                   if k else
                   "in the driver's own process; each board's output under read/<pass>/<board>.json, the combine reads "
                   "only those (R150)"),
        ("board_peak_bytes", P), ("mem_available_bytes", mem), ("mem_floor_bytes", READ_MEM_FLOOR), ("rereads", []),
        ("reading_starts", []),
        ("hand_out", collections.OrderedDict([("how", HAND_OUT_HOW),
                                              ("boards", hand_out_order(T.plan, frozen_roots))]))])
    if parts is not None:
        rec["mem_parts"] = parts
    if k and P is not None and mem < READ_MEM_FLOOR + k * 1.5 * P:
        e = Stop("the reading's k rule (R150): %d read workers x 1.5 x driver.read_board_peak_bytes %d + 64 GiB = %d "
                 "bytes, above the %d bytes available now" % (k, P, int(READ_MEM_FLOOR + k * 1.5 * P), mem))
        e.memory = mem_stop_record("read_gate", int(READ_MEM_FLOOR + k * 1.5 * P), mem, parts, k=k, board_peak_bytes=P)
        raise e
    return rec


def mem_stop_record(gate, need, mem, parts, **kv):
    """R154 (the R153 checker's 乙E1, the coordinator 11-19 10:5x): a memory gate's stop at a test's start (read_gate's
    k rule, parallel_gate's 0.7 x the available memory) leaves its figures in STOP.json memory (cmd_run, cmd_reread):
    the gate, the bytes it needed, the figure, and its parts (None: not made of parts, Windows or {cores,
    mem_available_bytes})"""
    return collections.OrderedDict([("gate", gate)] + sorted(kv.items()) + [
        ("need_bytes", need), ("mem_available_bytes", mem), ("mem_parts", parts)])


def read_start(T, k, P, rec, which, write=None):
    """R151 (the checker's 甲6 (2)): R150's k rule again as each reading pass starts (first: the self-test and the
    first reading; second: the reading after 2.4.2's extension): with k > 0 and P, 64 GiB + k x 1.5 x P available,
    waited for up to 600 s (every 5 s), else the test stops with no verdict (ReadStop). Each check is an item {pass,
    mem_available_bytes, need_bytes, waited_s, t} of rec["reading_starts"] (GATE.json's read_workers; REREAD.json's at
    reread), written (write) before a stop. With k 0 or no P nothing is checked. R153: machine_now's figure, R153's
    measure (read_mem_now); an item whose figure was made of parts keeps them (mem_parts: MemAvailable, memory.max,
    memory.current, inactive_file, the figure used, figure_r100)"""
    if not k or P is None:
        return
    need, t0 = READ_MEM_FLOOR + k * 1.5 * P, time.time()
    while True:
        mem, parts = read_mem_now(T)
        if mem >= need or time.time() - t0 > 600:
            break
        time.sleep(5)
    item = collections.OrderedDict([
        ("pass", which), ("mem_available_bytes", mem), ("need_bytes", int(need)),
        ("waited_s", round(time.time() - t0, 1)), ("t", utc())])
    if parts is not None:
        item["mem_parts"] = parts
    rec.setdefault("reading_starts", []).append(item)
    if write:
        write()
    if mem < need:
        raise ReadStop("the reading's k rule (R150) as the %s reading starts: %d read workers x 1.5 x "
                       "driver.read_board_peak_bytes %d + 64 GiB = %d bytes, above the %d bytes available after 600 s "
                       "(R151)" % (which, k, P, int(need), mem))


def busy_basis_errors(plan, pa, bs):
    """R154 (the director 11-19 10:2x, 10:3x): a busy_by_segment entry may name basis "mean" (busy_measured: the
    time-weighted mean of the named q2-busy/2 BUSY.json's windows in place of the largest peak) only on a segment marked
    time_limited, with load_cell {name, n, source}: the measured load cell that allows the segment's N, its N (n) at
    least the segment's N (driver.parallel.n_by_segment's, else driver.parallel.n; with n_across_boards OFF a
    time_limited segment runs at 1), source where it was measured. basis "max" is the largest peak, as before; load_cell
    goes with basis mean only. -> [error]"""
    err = []
    segs = {s.get("name"): s for s in plan.get("segments") or []}
    nb = pa.get("n_by_segment") if isinstance(pa.get("n_by_segment"), dict) else {}
    on_a = switch_on(plan, "n_across_boards")
    for sn, v in sorted(bs.items()):
        basis = v.get("basis", "max")
        if basis not in ("max", "mean"):
            err.append("driver.parallel.busy_by_segment.%s.basis: \"max\" (the largest peak) or \"mean\" (R154)" % sn)
            continue
        if basis == "max":
            if "load_cell" in v:
                err.append("driver.parallel.busy_by_segment.%s.load_cell goes with basis mean only (R154)" % sn)
            continue
        seg = segs.get(sn) or {}
        if not seg.get("time_limited"):
            err.append("driver.parallel.busy_by_segment.%s: basis mean only on a segment marked time_limited (the "
                       "director 11-19 10:3x, R154)" % sn)
        lc = v.get("load_cell")
        if not isinstance(lc, dict) or set(lc) != {"name", "n", "source"} or not _whole_pos(lc.get("n")) or \
                not all(isinstance(lc.get(k_), str) and lc[k_].strip() for k_ in ("name", "source")):
            err.append("driver.parallel.busy_by_segment.%s: basis mean names load_cell {name, n, source}: the measured "
                       "load cell that allows the segment's N (R154)" % sn)
            continue
        n_seg = nb.get(sn, pa.get("n")) if on_a else (1 if seg.get("time_limited") else pa.get("n"))
        if _whole_pos(n_seg) and n_seg > lc["n"]:
            err.append("driver.parallel.busy_by_segment.%s: the segment runs at N %d, above N %d of its load cell %s "
                       "(%s; R154)" % (sn, n_seg, lc["n"], lc["name"], lc["source"]))
    return err


BUSY_FORMATS = ("q2-busy/1", "q2-busy/2")
BUSY_KEYS = ("peak_cores", "peak_ceil", "windows", "list", "walls_s")
BUSY_HOW = ("each run's RUN.json busy (Part 8 item 4): back-to-back 5 s windows from its start, its process tree's "
            "processor time over wall time, the peak rounded up; runs and spacer runs (the runs that may run at once under "
            "N; 2.1.4's traced runs run alone, after the segment's runs, and are not listed); R154 (q2-busy/2): each run's "
            "windows too, list (busy cores) and walls_s (each window's wall), for the time-weighted mean")


def busy_add(busy_runs, seg, bid, name, busy):
    """Part 8 item 4; R154: one run's entry of BUSY.json, keyed <segment>/<board>/<run dir name>, from its RUN.json
    busy record (the driver after each run that is not traced; busy-collect from a stored runs folder)"""
    busy_runs["%s/%s/%s" % (seg, bid, name)] = {k_: busy[k_] for k_ in BUSY_KEYS}


def busy_doc(busy_runs, platform, plan_sha, t):
    """Part 8 item 4; R154: BUSY.json, format q2-busy/2 (the driver at the end of a test; busy-collect)"""
    return {"format": "q2-busy/2", "platform": platform, "window_s": BUSY_WINDOW_S, "runs": dict(sorted(busy_runs.items())),
            "max_ceil": max(v["peak_ceil"] for v in busy_runs.values()), "plan_sha256": plan_sha, "t": t,
            "how": BUSY_HOW}


def cmd_busy_collect(a):
    """R154 (the coordinator 11-19 10:4x): BUSY.json from a driver output's stored runs folder (<out>/runs), with the
    driver's own writer (busy_add, busy_doc): every run dir runs/<segment>/<board>/{runs,spacers}/<name> whose RUN.json
    (in place, or through its KEEP.json from the store) has a busy record; traced runs (traced/hunk_<i>) are left out, as
    the driver leaves them out. Nothing under --runs is written. -> 0, or exit 2 with the reason"""
    if os.path.exists(a.out):
        print("STOP the output exists: %s" % a.out, file=sys.stderr)
        return 2
    runs_dir = os.path.abspath(a.runs)
    busy_runs, plats, pshas, skipped = {}, set(), set(), []
    for seg in sorted(os.listdir(runs_dir)) if os.path.isdir(runs_dir) else []:
        for bid in sorted(os.listdir(os.path.join(runs_dir, seg))):
            for sub in ("runs", "spacers"):
                sd = os.path.join(runs_dir, seg, bid, sub)
                if not os.path.isdir(sd):
                    continue
                for name in sorted(os.listdir(sd)):
                    d = os.path.join(sd, name)
                    if not os.path.isdir(d):
                        continue
                    try:
                        if os.path.isfile(os.path.join(d, "RUN.json")):
                            with open(os.path.join(d, "RUN.json"), "rb") as f:
                                b = f.read()
                        else:
                            kp = q2cmp.kept_of(d)
                            if kp is None:
                                skipped.append("%s/%s/%s/%s: no RUN.json, no KEEP.json" % (seg, bid, sub, name))
                                continue
                            b = kp.read("RUN.json")
                        info = json.loads(b.decode("utf-8"))
                    except (OSError, ValueError, q2cmp.StoreError) as e:
                        print("STOP %s/%s/%s/%s: RUN.json cannot be read: %s" % (seg, bid, sub, name, e), file=sys.stderr)
                        return 2
                    if info.get("traced") or not isinstance(info.get("busy"), dict):
                        skipped.append("%s/%s/%s/%s: %s" % (seg, bid, sub, name, "traced" if info.get("traced")
                                                            else "no busy record"))
                        continue
                    busy_add(busy_runs, seg, bid, name, info["busy"])
                    plats.add(info.get("platform"))
                    pshas.add(info.get("plan_sha256"))
    if not busy_runs or len(plats) != 1 or len(pshas) != 1:
        print("STOP busy-collect: %d runs with a busy record, platforms %s, plan_sha256s %s (one of each wanted)" % (
            len(busy_runs), sorted(map(str, plats)), sorted(map(str, pshas))), file=sys.stderr)
        return 2
    doc = busy_doc(busy_runs, plats.pop(), pshas.pop(), utc())
    jdump(a.out, doc)
    print("busy-collect: %d runs, max_ceil %d, platform %s -> %s%s" % (
        len(busy_runs), doc["max_ceil"], doc["platform"], a.out, "; left out: %s" % "; ".join(skipped) if skipped else ""))
    return 0


def busy_mean(runs):
    """R154: the time-weighted mean busy cores of each run over its whole span, sum(list x walls_s) / sum(walls_s)
    (its 5 s windows from the run's start to its end), the largest of them, and the pooled mean of all windows. R155
    (the R154 checker's 甲2): the largest is returned unrounded, for the ceiling; the record's figures (per, pooled)
    are rounded to 4 places"""
    per, raw, s_all, w_all, n_all = collections.OrderedDict(), {}, 0.0, 0.0, 0
    for key, r in sorted(runs.items()):
        s = sum(c * w for c, w in zip(r["list"], r["walls_s"]))
        w = sum(r["walls_s"])
        raw[key] = s / w if w > 0 else 0.0
        per[key] = {"mean": round(raw[key], 4), "windows": len(r["list"]), "span_s": round(w, 2)}
        s_all, w_all, n_all = s_all + s, w_all + w, n_all + len(r["list"])
    top = max(raw, key=lambda k_: (raw[k_], k_))
    return raw[top], top, per, {"mean": round(s_all / w_all, 4) if w_all > 0 else 0.0, "windows": n_all,
                                "span_s": round(w_all, 2)}


TOP_BASIS_ERR = ("driver.parallel: basis and load_cell belong to a busy_by_segment entry only (basis mean on a "
                 "time_limited segment within its load cell); driver.parallel's own busy_cores_per_run is held to the "
                 "largest peak (R155, the R154 checker's 甲1)")


def busy_measured(pa, entry=False):
    """Part 8 item 4 (R118): the measurement driver.parallel names: busy_from {path, sha256} is a BUSY.json this driver
    wrote (format q2-busy/1 or q2-busy/2) on this platform, read by its sha256; its max_ceil is the largest of its runs'
    peaks; and busy_cores_per_run is that or more. -> the record GATE.json keeps, or None when the plan names none.
    R154 (the director 11-19 10:2x, 10:3x; the coordinator 10:4x): format q2-busy/2 keeps each run's windows (list,
    walls_s). A busy_by_segment entry with basis "mean" (a time_limited segment whose N is within a named load cell,
    validate_driver) is held to the time-weighted mean instead of the largest peak: busy_cores_per_run >= ceil of the
    largest of the runs' means over their whole span (busy_mean), computed here from the named, sha256-checked
    BUSY.json; the record keeps the max, the mean and how it was computed. A mean basis needs q2-busy/2.
    R155 (the R154 checker's 甲1, 甲2): entry is True for a busy_by_segment entry only; driver.parallel's own (entry
    False) naming basis or load_cell stops (TOP_BASIS_ERR); the ceiling takes the unrounded mean"""
    if not entry and ("basis" in pa or "load_cell" in pa):
        raise Stop(TOP_BASIS_ERR)
    if "busy_from" not in pa:
        return None
    bf, bc = pa["busy_from"], pa["busy_cores_per_run"]
    try:
        with open(bf["path"], "rb") as f:
            b = f.read()
    except OSError as e:
        raise Stop("driver.parallel.busy_from %s cannot be read: %s (Part 8 item 4)" % (bf["path"], e))
    if hashlib.sha256(b).hexdigest() != bf["sha256"]:
        raise Stop("driver.parallel.busy_from %s has sha256 %s, the plan names %s (Part 8 item 4)" % (
            bf["path"], hashlib.sha256(b).hexdigest(), bf["sha256"]))
    try:
        B = json.loads(b.decode("utf-8"))
    except ValueError as e:
        raise Stop("driver.parallel.busy_from %s is not JSON: %s (Part 8 item 4)" % (bf["path"], e))
    runs = B.get("runs") if isinstance(B, dict) else None
    ceils = [r.get("peak_ceil") for r in (runs or {}).values() if isinstance(r, dict)]
    if not isinstance(B, dict) or B.get("format") not in BUSY_FORMATS or not runs or \
            not all(_whole_pos(c) for c in ceils) or B.get("max_ceil") != max(ceils) or B.get("window_s") != BUSY_WINDOW_S:
        raise Stop("driver.parallel.busy_from %s is not a BUSY.json of this driver (format q2-busy/1 or q2-busy/2, "
                   "window_s %d, runs with peak_ceil, max_ceil their largest) (Part 8 item 4)" % (bf["path"],
                                                                                                BUSY_WINDOW_S))
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0      # noqa: E731
    if B["format"] == "q2-busy/2" and not all(
            isinstance(r.get("list"), list) and isinstance(r.get("walls_s"), list)
            and len(r["list"]) == len(r["walls_s"]) == r.get("windows") and all(map(num, r["list"] + r["walls_s"]))
            for r in runs.values()):
        raise Stop("driver.parallel.busy_from %s: format q2-busy/2 keeps each run's windows, list and walls_s, as many as "
                   "its windows (R154)" % bf["path"])
    if B.get("platform") != PLATFORM:
        raise Stop("driver.parallel.busy_from %s was measured on platform %s; this driver runs on platform %s: the busy "
                   "cores are measured on the same platform (Part 8 item 4)" % (bf["path"], B.get("platform"), PLATFORM))
    rec = {"busy_cores_per_run": bc, "path": os.path.abspath(bf["path"]), "sha256": bf["sha256"],
           "max_ceil": B["max_ceil"], "runs": len(runs), "platform": B["platform"]}
    if pa.get("basis", "max") != "mean":
        if bc < B["max_ceil"]:
            raise Stop("driver.parallel.busy_cores_per_run %d is below the largest peak %d of the measurement it names "
                       "(%s; Part 8 item 4)" % (bc, B["max_ceil"], bf["path"]))
        return rec
    if B["format"] != "q2-busy/2":
        raise Stop("driver.parallel.busy_by_segment basis mean: busy_from %s is %s, with no windows to take the mean of "
                   "(q2-busy/2 keeps them; busy-collect rebuilds it from the stored runs; R154)" % (bf["path"], B["format"]))
    mean, top, per, pooled = busy_mean(runs)
    need = max(1, int(-(-mean // 1)))           # rounded up, as BusyMeter's peak_ceil; R155: the unrounded mean
    if bc < need:
        raise Stop("driver.parallel.busy_cores_per_run %d is below ceil(%s) = %d, the largest time-weighted mean busy "
                   "cores of the measurement it names (run %s; %s; basis mean, R154)" % (bc, round(mean, 7), need, top,
                                                                                        bf["path"]))
    rec.update(basis="mean", mean=round(mean, 4), mean_ceil=need, mean_run=top, load_cell=pa.get("load_cell"),
               mean_how={"how": "each run's time-weighted mean over its whole span, sum(list x walls_s) / sum(walls_s) "
                                "of its 5 s windows from its start to its end; the largest of the runs' means, rounded "
                                "up (R154)", "runs": per, "pooled": pooled})
    return rec


def parallel_gate(T):
    """Part 7 item 2 (the director 16:4x; the coordinator): N, the boards run at once, from the plan, checked once before
    the first run against the machine. Part 8 item 4 (the coordinator 11-17 18:5x, R118: 'KiCad threads per run' read
    anew): N x one run's measured busy cores (busy_cores_per_run: the peak over 5 s windows of one run's processor time,
    rounded up, from a BUSY.json the driver wrote on this platform, busy_from) + W (the post jobs' worker processes, one
    core each; Part 8 item 3) <= the cores less 2; with no measurement N is 1. N x one run's measured peak memory <= 0.7
    x the available memory; on the PC N x the peak also <= 26 GB (the user's cap) and, on the real path, N = 1
    (PC_HEAVY_SLOT.txt: 'KiCad: at most one process'). R100: the bounds choose an N above 1; N = 1 is the driver one
    board at a time, as before Part 7, and is not refused. -> GATE.json's parallel record"""
    pa = T.plan["driver"]["parallel"]
    n, pk = pa["n"], pa["peak_run_bytes"]
    on_a, on_d = switch_on(T.plan, "n_across_boards"), switch_on(T.plan, "busy_per_segment")    # the switches
    # the coordinator 11-18 12:0x (the checker's 乙4): with n_across_boards ON a segment may name its own N
    # (driver.parallel.n_by_segment); the memory bounds take the largest. OFF: not read, n_hi is n
    nb = dict(pa.get("n_by_segment") or {}) if on_a else {}
    n_hi = max([n] + list(nb.values()))
    busy = busy_measured(pa)
    if n > 1 and busy is None:
        raise Stop("driver.parallel: N %d needs one run's measured busy cores (busy_cores_per_run, from busy_from: a "
                   "BUSY.json the driver wrote on this platform); with no measurement N is 1 (Part 8 item 4)" % n)
    mc = machine_now(T)
    th = busy["busy_cores_per_run"] if busy else None
    W = T.workers["n"]
    rec = {"n": n, "busy_cores_per_run": th, "busy_from": busy, "peak_run_bytes": pk, "peak_from": pa["peak_from"],
           "cores": mc["cores"], "mem_available_bytes": mc["mem_available_bytes"], "machine_how": mc["how"],
           "platform": PLATFORM, "workers": W,
           "rule": "Part 8 item 4: N x busy_cores_per_run (one run's measured busy cores, BUSY.json of this platform) + "
                   "W (the post jobs' worker processes, Part 8 item 3) <= cores - 2, no measurement: N = 1; Part 7 item "
                   "2: N x peak_run_bytes <= 0.7 x available memory; on the PC N x peak_run_bytes <= 26 GB and, on the "
                   "real path, N = 1 (PC_HEAVY_SLOT.txt); N = 1 is always allowed (R100)"}
    if mc.get("mem_parts") is not None:
        # R153 (the director 11-19 10:0x): the available memory is R153's measure; its parts are recorded with it, once
        # per test, so both arms' runs start under the same record
        rec["mem_parts"] = mc["mem_parts"]
    why = []
    if n_hi > 1:
        if n > 1 and not on_d and n * th + W > mc["cores"] - 2:      # busy_per_segment ON: per segment, below
            why.append("N %d x %d busy cores per run + %d worker processes = %d is above the cores less 2 (%d - 2 = "
                       "%d)" % (n, th, W, n * th + W, mc["cores"], mc["cores"] - 2))
        if n_hi * pk > 0.7 * mc["mem_available_bytes"]:
            why.append("N %d x %d bytes peak per run = %.2f GB is above 0.7 x the available memory (%.2f GB)" % (
                n_hi, pk, n_hi * pk / 1e9, 0.7 * mc["mem_available_bytes"] / 1e9))
        if PLATFORM == "pc" and n_hi * pk > PC_CAP_BYTES:
            why.append("N %d x %d bytes peak per run = %.2f GB is above the PC's 26 GB" % (n_hi, pk, n_hi * pk / 1e9))
        if PLATFORM == "pc" and not T.plan.get("fixture"):
            why.append("on the PC PC_HEAVY_SLOT.txt allows one KiCad process ('KiCad: at most one process'): N is 1 "
                       "on the PC's real path")
    # Part 10 (the coordinator 21:3x): the reading's k worker processes count with the runs and the post workers
    rk = (T.workers or {}).get("read_k", 0)
    if rk and not on_d:
        slot = n * (th or 1)
        if slot + W + rk > mc["cores"] - 2:
            why.append("N %d x %d busy cores per run + %d worker processes + driver.read_workers %d = %d is above the "
                       "cores less 2 (%d - 2 = %d; Part 10)" % (n, th or 1, W, rk, slot + W + rk, mc["cores"],
                                                               mc["cores"] - 2))
    rec["read_workers"] = rk
    # Part 10 B4 (RULES_GAPS 11-17 20:46; MERGED:238): N per segment. A segment whose outputs depend on a time limit
    # (time_limited) runs at N = 1, in the self-test and in the test (load in old runs could widen the old set and hide
    # a new-arm difference); the others at n. A test's N per segment equals its 2.7.1 self-test's (selftest_segment, or
    # the same name), read from the self-test's GATE.json by its sha256
    segs = [s for s in T.plan.get("segments") or [] if not s.get("skip")]
    by_seg = collections.OrderedDict((s["name"], nb.get(s["name"], n) if on_a else 1 if s.get("time_limited") else n)
                                     for s in segs)
    rec["by_segment"] = by_seg
    if nb:
        rec["n_by_segment"] = nb        # the plan's own N per segment (n_across_boards ON; 12:0x); OFF: not written
    st = pa.get("selftest")
    if isinstance(st, dict):
        try:
            with open(st["path"], "rb") as f:
                sb = f.read()
        except OSError as e:
            raise Stop("driver.parallel.selftest %s cannot be read: %s (Part 10 B4)" % (st["path"], e))
        if hashlib.sha256(sb).hexdigest() != st["sha256"]:
            raise Stop("driver.parallel.selftest %s has sha256 %s, the plan names %s (Part 10 B4)" % (
                st["path"], hashlib.sha256(sb).hexdigest(), st["sha256"]))
        try:
            sg_ = json.loads(sb.decode("utf-8"))
            sbs = (sg_.get("parallel") or {}).get("by_segment")
        except (ValueError, AttributeError):
            sg_, sbs = None, None
        if not isinstance(sbs, dict):
            raise Stop("driver.parallel.selftest %s is not a self-test's GATE.json with parallel.by_segment (Part 10 "
                       "B4)" % st["path"])
        # Parts 8-10 check W1 (RULES_GAPS 11-18 00:10 (2)): a test's driver.workers and driver.read_workers equal its
        # self-test's, read from the self-test's GATE.json workers record
        sw = sg_.get("workers")
        n0 = lambda x: isinstance(x, int) and not isinstance(x, bool) and x >= 0       # noqa: E731
        if not isinstance(sw, dict) or not n0(sw.get("n")) or not n0(sw.get("read_k")):
            raise Stop("driver.parallel.selftest %s names no workers {n, read_k} (its driver.workers and "
                       "driver.read_workers): a test's W and k equal its self-test's (Parts 8-10 check W1; RULES_GAPS "
                       "11-18 00:10)" % st["path"])
        if sw["n"] != W:
            why.append("driver.workers %d differs from its self-test's %d: a test's W equals its self-test's (Parts 8-10 "
                       "check W1; RULES_GAPS 11-18 00:10)" % (W, sw["n"]))
        if sw["read_k"] != rk:
            why.append("driver.read_workers %d differs from its self-test's %d: a test's k equals its self-test's (Parts "
                       "8-10 check W1; RULES_GAPS 11-18 00:10)" % (rk, sw["read_k"]))
        n_from = collections.OrderedDict()
        for s in segs:
            sn = s.get("selftest_segment") or s["name"]
            if sn not in sbs:
                # RULES_GAPS 11-17 21:46 (prime): a segment the self-test does not run has no self-test N to match; it
                # runs at N = 1. With n_across_boards ON (the coordinator 11-18 09:3x; RULES_GAPS 11-18 09:23 lifts B4,
                # and this rule has the same effect on S0href, reference and routing) it takes the plan's N, its own
                # in driver.parallel.n_by_segment or driver.parallel.n (12:0x), under the caps (SWITCH_CAPS, below) and
                # its own CPU bound
                if on_a:
                    n_from[s["name"]] = "n_by_segment" if s["name"] in nb else "plan"
                else:
                    by_seg[s["name"]] = 1
                    n_from[s["name"]] = "1 (not in the self-test)"
                continue
            n_from[s["name"]] = "self-test"
            if sbs.get(sn) != by_seg[s["name"]]:
                why.append("segment %s runs at N %d, its self-test's segment %s ran at %s: a test's N equals its "
                           "self-test's, segment by segment (Part 10 B4; RULES_GAPS 11-17 20:46)" % (
                               s["name"], by_seg[s["name"]], sn, sbs.get(sn, "none (not in the self-test)")))
        rec["selftest"] = {"path": os.path.abspath(st["path"]), "sha256": st["sha256"], "by_segment": sbs,
                           "workers": {"n": sw["n"], "read_k": sw["read_k"]}}
        if switches_on(T.plan):
            rec["n_from"] = n_from      # where each segment's N came from (the coordinator 11-18 09:3x); OFF: not written
    else:
        rec["selftest"] = st
    if switches_on(T.plan):
        # RULES_GAPS 11-18 09:23 (the coordinator 09:2x): the caps with a switch ON, here too (validate_driver refuses
        # them before the gate; a segment the self-test does not run takes the plan's N under them)
        for sn, ns in by_seg.items():
            if ns > SWITCH_CAPS["n"]:
                why.append("segment %s: N %d is above %d with a switch ON (RULES_GAPS 11-18 09:23 condition 1)" % (
                    sn, ns, SWITCH_CAPS["n"]))
        if W > SWITCH_CAPS["workers"]:
            why.append("driver.workers %d is above %d with a switch ON (RULES_GAPS 11-18 09:23)" % (
                W, SWITCH_CAPS["workers"]))
    if on_a:
        # the coordinator 11-18 12:0x (the checker's 乙5): with n_across_boards ON every segment run at N > 1 is checked
        # against its own measured busy cores (busy_per_segment ON, busy_by_segment), here too (validate_driver refuses
        # the plan before the gate)
        own_n = set(pa.get("busy_by_segment") or {}) if on_d else set()
        for sn, ns in by_seg.items():
            if ns > 1 and sn not in own_n:
                why.append("segment %s runs at N %d with n_across_boards ON but has no measured busy cores of its own "
                           "(driver.parallel.busy_by_segment, busy_per_segment ON; the coordinator 11-18 12:0x)" % (
                               sn, ns))
    if on_d:
        # the switch busy_per_segment (the coordinator 11-18 01:3x): each segment run at N > 1 against its own
        # measured busy cores (driver.parallel.busy_by_segment, each checked as busy_from is), else the plan's one value
        own_b = collections.OrderedDict()
        for sn, v in (pa.get("busy_by_segment") or {}).items():
            try:
                own_b[sn] = busy_measured(v, entry=True)
            except Stop as e:
                raise Stop("driver.parallel.busy_by_segment.%s: %s" % (sn, e))
        for sn, ns in by_seg.items():
            b_ = own_b[sn]["busy_cores_per_run"] if sn in own_b else th
            # R151 (the checker's 甲6 (3)): the k read workers count in every segment, N 1 included (no measurement: 1
            # busy core per run, as without the switch); N > 1 with no measurement is refused above (12:0x)
            if ((ns > 1 and b_ is not None) or rk) and ns * (b_ or 1) + W + rk > mc["cores"] - 2:
                why.append("segment %s: N %d x %d busy cores per run + %d worker processes + driver.read_workers %d = %d "
                           "is above the cores less 2 (%d - 2 = %d; busy_per_segment)" % (
                               sn, ns, b_ or 1, W, rk, ns * (b_ or 1) + W + rk, mc["cores"], mc["cores"] - 2))
        if own_b:
            rec["busy_by_segment"] = own_b
    sw_on = {k: T.plan["driver"]["switches"][k] for k in ("n_across_boards", "busy_per_segment") if switch_on(T.plan, k)}
    if sw_on:
        rec["switches"] = sw_on
    eff = max(by_seg.values()) if by_seg else n
    rec["n_most"] = eff
    # RULES_GAPS 11-17 21:46 (every 1.11 segment but prime is time-limited, and prime has no self-test N) with the
    # coordinator 22:0x: a plan that is not a fixture runs at N = 1 in every segment (n_across_boards ON lifts it)
    if eff > 1 and not T.plan.get("fixture") and not on_a:
        why.append("a test runs at N = 1 in every segment (RULES_GAPS 11-17 21:46; the coordinator 22:0x); this plan "
                   "has N %s" % dict(by_seg))
    # Part 10 B2 (RULES_GAPS 11-17 20:46 with 16:49: the driver's own tree told apart from reused pids by process
    # start time): off the PC, N > 1 waits for box/quiet.py's own-tree walk to do so (BOX_QUIET_START_TIME), and then
    # (RULES_GAPS 11-18 09:23) is the switches' only: a plan with no switch ON stays at N = 1 off the PC, refused in
    # the same words as before the ruling (with no switch named, nothing changes). A test with no switch ON is refused
    # above already (22:0x), so this names a fixture's
    off_pc = ("off the PC N is 1 until box/quiet.py's own-tree walk tells reused pids apart by start time, as the "
              "driver's kill_run and posix_left do (Part 10 B2; RULES_GAPS 11-17 20:46, 16:49)")
    if eff > 1 and PLATFORM != "pc" and not BOX_QUIET_START_TIME:
        why.append(off_pc)
    elif eff > 1 and PLATFORM != "pc" and not switches_on(T.plan) and T.plan.get("fixture"):
        why.append(off_pc)
    rec["ok"] = not why
    if why:
        e = Stop("driver.parallel: %s (Part 7 item 2; machine: %s)" % ("; ".join(why), mc["how"]))
        if n_hi > 1 and n_hi * pk > 0.7 * mc["mem_available_bytes"]:       # R154 (乙E1): the memory refusal's figures
            e.memory = mem_stop_record("parallel_gate", int(-(-n_hi * pk // 0.7)), mc["mem_available_bytes"],
                                       mc.get("mem_parts"), n_most=n_hi, peak_run_bytes=pk)
        raise e
    return rec


# Part 6 F-06 (JM:246 "The user's own KiCad folders are never read or written; after each run their files are compared
# with the recorded sha256, and a difference stops further KiCad starts until the director clears it"): J's own
# functions in the judge repo's harness/kicad_env.py (user_config_dirs: on the PC %APPDATA%\kicad, %LOCALAPPDATA%\kicad,
# %USERPROFILE%\Documents\KiCad; on Linux ~/.config/kicad, ~/.cache/kicad, ~/.local/share/kicad; user_config_state;
# user_config_changes), run in a Python process of their own: importing kicad_env installs the KiCad launch guard and
# reads router code, which the driver's own process must not take on
# Part 7 (the Part 6 check N2): kicad_env imports router plat from the router folder beside harness/, which no plan
# pins; the pinned old code tree's router/py comes first on sys.path, and a module loaded from the unpinned folder makes
# the check fail (exit 3). argv: harness folder, the pinned router py folder, the unpinned router folder[, start file]
USER_KICAD_CODE = (
    "import json, os, sys\n"
    "sys.path.insert(0, sys.argv[2])\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import kicad_env\n"
    "bad = os.path.normcase(os.path.abspath(sys.argv[3])) + os.sep\n"
    "loose = sorted(n for n, m in list(sys.modules.items()) if getattr(m, '__file__', None)\n"
    "               and os.path.normcase(os.path.abspath(m.__file__)).startswith(bad))\n"
    "if loose:\n"
    "    sys.stdout.write(json.dumps({'unpinned': loose}))\n"
    "    sys.exit(3)\n"
    "start = None\n"
    "if len(sys.argv) > 4:\n"
    "    with open(sys.argv[4], encoding='utf-8') as f:\n"
    "        start = json.load(f)['state']\n"
    "now = kicad_env.user_config_state()\n"
    "pl = sys.modules.get('plat')\n"
    "out = {'dirs': kicad_env.user_config_dirs(), 'state': now,\n"
    "       'changes': None if start is None else kicad_env.user_config_changes(start, now),\n"
    "       'plat': getattr(pl, '__file__', None)}\n"
    "sys.stdout.write(json.dumps(out, sort_keys=True))\n")


def user_kicad(T, start=None):
    """Part 6 F-06: the user's own KiCad folders by J's harness/kicad_env.py (USER_KICAD_CODE), read only; start: the
    file of the state at the test's start, whose changes are then named. -> {dirs, state, changes}"""
    for r in ("harness/kicad_env.py", "harness/kicad_guard.py"):
        p = os.path.join(T.judge["root"], *r.split("/"))
        if sha_file(p) != T.judge["sha256"][r]:
            raise Stop("driver.judge_code: %s changed since the start (Part 6)" % p)
    argv = [PY, "-I", "-B", "-c", USER_KICAD_CODE, os.path.join(T.judge["root"], "harness"), T.router_py,
            os.path.join(T.judge["root"], "router")] + ([start] if start else [])
    p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=T.out,
                       stdin=subprocess.DEVNULL)
    try:
        d = json.loads(p.stdout)
        if p.returncode != 0 or not isinstance(d.get("state"), dict) or not isinstance(d.get("dirs"), list):
            raise ValueError(d)
    except ValueError as e:
        raise Stop("the user's KiCad folders could not be read by the judge repo's harness/kicad_env.py (rc %s: %s; %r): "
                   "the check JM:246 asks after every run cannot be made (Part 6 F-06)" % (
                       p.returncode, (p.stdout + p.stderr).strip()[-400:], e))
    return d


def check_user_config(T, where):
    """the director (11-16), JM:246: no KiCad process may use or write the user's own KiCad folders; after every run
    their files are compared with the state at the start (size, mtime, sha256: J's user_config_changes); a difference
    stops the test"""
    now = user_kicad(T, T.user_cfg_file)
    if now["changes"]:
        raise Stop("the user's KiCad config folders %s changed during %s: %s (JM:246: no KiCad process may use or write "
                   "them; the director, 11-16; Part 6 F-06)" % (now["dirs"], where, now["changes"][:10]))


def stop_user_config(T):
    """G1 (the diff-only check 2 of 70e7b86..d26e554; JM:246 'after each run their files are compared'): a test that
    stops after a run started (T.start_no) may stop before run_one's compare (the kill wait, end_tree, keeping, RUN.json,
    a worker's error, ...). cmd_run's stop then compares the user's KiCad folders with USER_KICAD_START.json, as
    check_user_config does, and the result goes to STOP.json user_config: compared, changed, the folders that changed
    and the changes. A compare that cannot be made is recorded (compared false, the error), and the test still stops.
    None before any run started"""
    if T is None or not T.start_no or not getattr(T, "user_cfg_file", None):
        return None
    rec = {"after_starts": T.start_no, "start_file": os.path.basename(T.user_cfg_file)}
    try:
        now = user_kicad(T, T.user_cfg_file)
        ch = [str(c_) for c_ in (now["changes"] or [])]
        keys = [(d, str(d).replace("\\", "/").rstrip("/") + "/") for d in now["dirs"]]
        rec.update(compared=True, changed=bool(ch), dirs=now["dirs"],
                   changed_dirs=[d for d, k_ in keys if any(c_.startswith(k_) for c_ in ch)],
                   changes=ch[:50], n_changes=len(ch))
    except Exception as e:  # noqa: BLE001  (the compare's own failure is recorded; the stop goes on)
        rec.update(compared=False, error=str(e) if isinstance(e, Stop) else repr(e))
    return rec


def stop_compare(T, out, rec):
    """G1: after STOP.json holds the stop's record (rec), once a run started the user-folder compare (stop_user_config)
    and STOP.json written again with it as user_config (a compare that does not return leaves the stop recorded).
    -> the compare's record or None"""
    u = stop_user_config(T)
    if u is not None:
        rec["user_config"] = u
        jdump(os.path.join(out, "STOP.json"), rec)
        T.log("STOP user folders (JM:246):", "changed %s %s" % (u["changed_dirs"], u["changes"][:10]) if u.get("changed")
              else "unchanged" if u.get("compared") else "not compared: %s" % u.get("error"))
    return u


def files_self(git, paths):
    """P2 check P4, for any of the judge repo's files: paths {name: absolute path}, all in the repo (or package) the
    driver sits in. With git (the PC): each file tracked, with no change against HEAD (git status, git's own reading of
    line ends), the commit is HEAD. Without git (the box): each file listed with the same sha256 in the PACKAGE.json of
    the package tree the driver sits in (box/pack.py) and not among its judge_dirty_files; the commit is its judge_git.
    -> {sha256, commit, clean, dirty, how}"""
    files = {n: sha_file(p) for n, p in paths.items()}
    rec = {"sha256": files, "commit": None, "clean": False, "dirty": [], "how": None}
    if git:
        where = {"cwd": HERE}

        def g(*a):
            return subprocess.run([git, "-C", where["cwd"]] + list(a), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
        top = g("rev-parse", "--show-toplevel")
        if top.returncode != 0:
            rec.update(how="git", dirty=["not in a git repository: %s" % top.stderr.strip()[:300]])
            return rec
        root = top.stdout.strip()
        where["cwd"] = root             # the paths below are the repo's own (relative to its top)
        for n, p in paths.items():
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if g("ls-files", "--error-unmatch", "--", rel).returncode != 0:
                rec["dirty"].append("%s: not tracked" % n)
                continue
            st = g("status", "--porcelain", "--", rel).stdout.strip()
            if st:
                rec["dirty"].append("%s: %s" % (n, st))
        rec.update(commit=g("rev-parse", "HEAD").stdout.strip() or None, how="git")
        if not rec["commit"]:
            rec["dirty"].append("no HEAD commit")
        rec["clean"] = not rec["dirty"]
        return rec
    pkg = q2plan.package_of(HERE)
    if pkg is None:
        rec.update(how="none", dirty=["no git and no PACKAGE.json above %s" % HERE])
        return rec
    with open(pkg, "rb") as f:
        pb = f.read()
    P = json.loads(pb.decode("utf-8"))
    rels = {n: os.path.relpath(p, os.path.dirname(pkg)).replace(os.sep, "/") for n, p in paths.items()}
    for n in paths:
        if (P.get("files") or {}).get(rels[n]) != files[n]:
            rec["dirty"].append("%s: not the file PACKAGE.json lists" % n)
    jd = P.get("judge_dirty_files")
    if not isinstance(jd, list):
        rec["dirty"].append("PACKAGE.json has no judge_dirty_files")
    else:
        for line in jd:
            if any(str(line).rstrip().endswith(r) for r in rels.values()):
                rec["dirty"].append("packed with a change not committed: %s" % str(line).strip())
    if not P.get("judge_git"):
        rec["dirty"].append("PACKAGE.json names no judge commit")
    rec.update(commit=P.get("judge_git"), how="PACKAGE.json", package=pkg, package_sha256=hashlib.sha256(pb).hexdigest(),
               clean=False)
    rec["clean"] = not rec["dirty"]
    return rec


def driver_self(git):
    """P2 check P4: the driver's own files by sha256 and the commit they are, read by the driver itself (files_self).
    -> {dir, sha256, commit, clean, dirty, how}"""
    rec = files_self(git, {n: os.path.join(HERE, n) for n in DRIVER_FILES})
    rec["dir"] = HERE
    return rec


def judge_self(T, git):
    """Part 6 (F-05 to F-08): the judge repo's files the driver runs (driver.judge_code), each with the plan's sha256;
    on the real path they are the judge repo the driver sits in (validate_driver) and of the driver's own commit, clean
    (files_self, as the driver's own files). -> the record GATE.json and the read-out keep"""
    jc = T.plan["driver"]["judge_code"]
    paths = {r: os.path.join(jc["root"], *r.split("/")) for r in JUDGE_FILES}
    miss = [r for r, p in paths.items() if not os.path.isfile(p)]
    if miss:
        raise Stop("driver.judge_code: the judge repo %s has no %s (Part 6)" % (jc["root"], miss))
    have = {r: sha_file(p) for r, p in paths.items()}
    bad = sorted(r for r in JUDGE_FILES if have[r] != jc["sha256"][r])
    if bad:
        raise Stop("driver.judge_code: %s in %s do not have the plan's sha256 (%s): the judge code the driver runs is "
                   "named by the plan (Part 6)" % (bad, jc["root"], {r: have[r] for r in bad}))
    rec = {"root": os.path.abspath(jc["root"]), "sha256": have, "fixture": bool(T.plan.get("fixture"))}
    if not T.plan.get("fixture"):
        s = files_self(git, paths)
        if not s["clean"] or s["commit"] != T.driver.get("commit"):
            raise Stop("driver.judge_code: the judge files are not the driver's own commit %s, clean (%s; commit %s)" % (
                T.driver.get("commit"), "; ".join(s["dirty"]) or "clean", s["commit"]))
        rec.update(commit=s["commit"], how=s["how"], clean=True)
    return rec


def judge_module(T, rel):
    """one of the judge repo's Python files (driver.judge_code), loaded from its own path once its sha256 is checked
    again; only files whose import changes nothing (box/kcfg.py, box/quiet.py, box/pinseed.py: the standard library
    only). harness/kicad_env.py installs the KiCad launch guard and imports router code when imported, so it runs in a
    process of its own (user_kicad)"""
    if rel in T.judge_mods:
        return T.judge_mods[rel]
    import importlib.util
    p = os.path.join(T.judge["root"], *rel.split("/"))
    if sha_file(p) != T.judge["sha256"][rel]:
        raise Stop("driver.judge_code: %s changed since the start (sha256 %s, the plan's %s)" % (
            p, sha_file(p), T.judge["sha256"][rel]))
    spec = importlib.util.spec_from_file_location("q2judge_" + re.sub(r"\W", "_", rel), p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    T.judge_mods[rel] = mod
    return mod


def kcfg_tokens(kjob):
    """the per-job tokens of one run (or the pre-flight) whose kicad folder is kjob: box/kcfg.py's layout, the copy at
    <kjob>/config and the cache at <kjob>/cache"""
    return {"<KJOB>": kjob, "<KXDG_CONFIG>": os.path.join(kjob, "config"), "<KXDG_CACHE>": os.path.join(kjob, "cache"),
            "<KCONFIG>": os.path.join(kjob, "config", "kicad"), "<KCACHE>": os.path.join(kjob, "cache", "kicad")}


def kcfg_env(T, kjob):
    """Part 6 F-05: one run's per-job keys, the judge repo's box/kcfg.py env_for(copy, cache, kjob, this platform), J's
    own function (the coordinator: the box env as link 1's kcfg.env_for from 36f14e6); they must be the plan's
    kicad_config.env resolved for the run, else the test stops (the plan declares what env_for gives, no other)"""
    tk = kcfg_tokens(kjob)
    got = judge_module(T, "box/kcfg.py").env_for(tk["<KXDG_CONFIG>"], tk["<KXDG_CACHE>"], kjob, IS_WIN)
    want = {k: tok(str(v), tk) for k, v in T.plan["driver"]["kicad_config"]["env"].items()}
    if got != want:
        d = sorted(k for k in set(got) | set(want) if got.get(k) != want.get(k))
        raise Stop("the judge repo's box/kcfg.py env_for gives per-job keys other than the plan's kicad_config.env (%s): "
                   "differ in %s (Part 6 F-05; JM:246)" % (os.path.join(T.judge["root"], "box", "kcfg.py"), d))
    return got


def check_stored_inputs(plan, sel_s):
    """2.0.2: every stored input of every segment that will run is there with the plan's sha256 before any run"""
    for seg in plan["segments"]:
        if seg.get("skip") or (sel_s and seg["name"] not in sel_s):
            continue
        for inp in seg.get("inputs") or []:
            if "from" in inp:
                continue
            if not os.path.isfile(inp["path"]):
                raise Stop("%s %s: input %s missing: %s (checked before any run)" % (seg["name"], inp["board"], inp["name"], inp["path"]))
            s = sha_file(inp["path"])
            if s != inp["sha256"]:
                raise Stop("%s %s: input %s has sha256 %s, the plan names %s (checked before any run)" % (
                    seg["name"], inp["board"], inp["name"], s, inp["sha256"]))


def template_language(t):
    """P2 check P18 (RULES_GAPS 11-16 18:18, 18:23; JUDGE_MERGED 3.2 'the configured language on the PC'): on the PC
    KiCad's language is the template's system.language (kicad/9.0/kicad_common.json, box/kcfg.py's layout); with none,
    or "Default", KiCad takes the Windows UI language, which no plan pins. Then KiCad is not started. -> the language"""
    p = os.path.join(t, "kicad", "9.0", "kicad_common.json")
    d = jload(p)
    lang = ((d.get("system") or {}).get("language")) if isinstance(d, dict) and isinstance(d.get("system"), dict) else None
    if not isinstance(lang, str) or not lang.strip() or lang.strip().lower() == "default":
        raise Stop("on the PC KiCad's language is the template's system.language (%s), and it names none (%r; \"Default\" "
                   "is the Windows UI language): KiCad is not started (P2 check P18)" % (p, lang))
    return lang


def platform_ok(plan):
    if plan["platform"] != PLATFORM:
        raise Stop("the plan is for %s; this is the %s (2.6.1: one test, one platform)" % (plan["platform"], PLATFORM))


# ------------------------------------------------------------------------------------------------------------------
# code trees (2.0.4: the new tree is the old tree with only the changed files replaced, checked by hash)

def _is_link(p):
    return os.path.islink(p) or bool(getattr(os.path, "isjunction", lambda x: False)(p))


def links_in(t):
    """P2 check P12: the symbolic links and junctions under t, files and folders, never followed: [(path, target)]"""
    out = []
    for root, dirs, files in os.walk(t):
        for n in sorted(dirs + files):
            p = os.path.join(root, n)
            if _is_link(p):
                try:
                    tgt = os.readlink(p)
                except OSError as e:
                    tgt = "(unreadable: %s)" % e
                out.append((os.path.relpath(p, t).replace(os.sep, "/"), tgt))
        dirs[:] = [x for x in dirs if not _is_link(os.path.join(root, x))]
    return out


def no_links(t, what):
    """P2 check P12 (2.0.4 'checked by hash'): what a link points to is outside every hash, so a code tree or the
    config template that holds one is refused (box/pack.py's packages hold none)"""
    L = links_in(t)
    if L:
        raise Stop("%s %s holds links, whose targets no hash covers (P2 check P12): %s" % (
            what, t, "; ".join("%s -> %s" % x for x in L[:5])))


PKG = "PACKAGE.json"        # box/pack.py code writes it at a package's root: commit, judge_git, files by sha256


def tree_hashes(t):
    """{path: sha256} of a tree's files ('/' paths; __pycache__ and .git folders left out; the package's own
    PACKAGE.json at the root left out: it describes the tree, P2 check P3)"""
    out = {}
    for root, dirs, files in os.walk(t):
        dirs[:] = [x for x in dirs if x not in ("__pycache__", ".git") and not _is_link(os.path.join(root, x))]
        for f in files:
            p = os.path.join(root, f)
            rel = os.path.relpath(p, t).replace(os.sep, "/")
            if rel == PKG:
                continue
            if _is_link(p):
                out[rel] = "link:" + os.readlink(p)       # P2 check P12: never skipped (no_links refuses one first)
                continue
            out[rel] = sha_file(p)
    return out


def tree_sha256(hashes):
    """one tree's hash (the plan's driver.trees): sha256 over the sorted lines '<sha256>  <path>\\n' of its files
    (tree_hashes: '/' paths, __pycache__ and .git folders and symbolic links left out)"""
    return hashlib.sha256("".join("%s  %s\n" % (hashes[k], k) for k in sorted(hashes)).encode("utf-8")).hexdigest()


# R135 (J, the coordinator 11-18 20:2x): JUDGE_MERGED :26 and X10.1 (:690-693): from the freeze on, a scored run's pack
# is built only by box/pack_commit.py. Its PACKAGE.json (:125-128) has no packed_by and no not_for_scored_run; its
# COMPOSITE.txt (:113-124) sits at the package root outside the files list. Code reads that file
# (tools/f1_fixture/f1_run.py:114-131; box/l0/roles_ht35*.sh, t2win.sh, p5_box.sh, t2_box.sh, t2q_box.sh), so it is bound
# to PACKAGE.json and the tree: every line pack_commit.py writes from what they hold is rebuilt here byte for byte; the
# three parts they do not hold (git status of the judge trees at pack time, the *.sh files whose CRs were stripped,
# which working-copy files git tracks) are checked for their exact form and counts; nothing else is allowed.
PC_JUDGE_TREES = ("harness", "tools", "box")          # pack_commit.py:30
PC_WC_TREES = ("baseline", "constraints")             # pack_commit.py:31
COMPOSITE = "COMPOSITE.txt"


def pack_commit_shape(P):
    """R135: P is the PACKAGE.json box/pack_commit.py writes (:125-128): no packed_by (box/pack.py writes one), judge_from
    'git archive <judge_git> -- harness tools box', judge_dirty_files [], judge_trees_equal_commit true, and the list
    ignored_by_git_from_working_copy"""
    jg = P.get("judge_git")
    wc = P.get("ignored_by_git_from_working_copy")
    return ("packed_by" not in P and isinstance(jg, str) and re.fullmatch(r"[0-9a-f]{40}", jg) is not None
            and P.get("judge_from") == "git archive %s -- %s" % (jg, " ".join(PC_JUDGE_TREES))
            and P.get("judge_dirty_files") == [] and P.get("judge_trees_equal_commit") is True
            and isinstance(wc, list) and all(isinstance(x, str) for x in wc) and isinstance(P.get("files"), dict))


def pack_record(src):
    """R135: {COMPOSITE.txt} when the code tree src is a package box/pack_commit.py made with its COMPOSITE.txt at the
    root outside the files list (the package's own record, as PACKAGE.json is), else an empty set"""
    P = jload(os.path.join(src, PKG))
    if (isinstance(P, dict) and pack_commit_shape(P) and COMPOSITE not in P["files"]
            and os.path.isfile(os.path.join(src, COMPOSITE)) and not _is_link(os.path.join(src, COMPOSITE))):
        return {COMPOSITE}
    return set()


def composite_problem(src, P):
    """R135: None when <src>/COMPOSITE.txt is what box/pack_commit.py (:113-124) writes for the PACKAGE.json P (all judge
    trees equal to its commit) and this tree, else the first thing that differs"""
    import ast
    try:
        with open(os.path.join(src, COMPOSITE), "rb") as f:
            text = f.read().decode("utf-8")
    except (OSError, UnicodeDecodeError) as e:
        return "unreadable: %s" % e
    if not text.endswith("\n"):
        return "no newline at its end"
    L = text[:-1].split("\n")
    files, jg = P["files"], P["judge_git"]
    want = ["code package %s: router %s, judge %s (git archive of %s), built %s by box/pack_commit.py" % (
                P.get("tag"), P.get("commit"), jg, ", ".join(PC_JUDGE_TREES), P.get("created_utc")),
            "== judge trees against `git ls-tree -r %s` (git blob id of every packed file)" % jg[:12]]
    for t in PC_JUDGE_TREES:
        n = sum(1 for p in files if p.startswith(t + "/"))
        want.append("%s: packed %d, ls-tree %d" % (t, n, n))
    want += ["blob ids differing: 0 []", "in ls-tree, not packed: 0 []"]

    def line(i):
        return L[i] if i < len(L) else None
    for i, w in enumerate(want):
        if line(i) != w:
            return "line %d is %r, not %r" % (i + 1, line(i), w)
    i = len(want)
    m = re.fullmatch(r"\*\.sh with CR in the commit \(CR stripped\): (\d+) (\[.*\])", line(i) or "")
    cr = None
    if m:
        try:
            cr = ast.literal_eval(m.group(2))
        except (ValueError, SyntaxError):
            cr = None
    if (not m or not isinstance(cr, list) or len(cr) != min(int(m.group(1)), 20)
            or "*.sh with CR in the commit (CR stripped): %d %s" % (int(m.group(1)), cr) != line(i)
            or not all(isinstance(x, str) and x.endswith(".sh") and x in files
                       and x.split("/", 1)[0] in PC_JUDGE_TREES for x in cr)):
        return "line %d is %r, not the *.sh CR list pack_commit.py writes (packed *.sh files of %s)" % (
            i + 1, line(i), ", ".join(PC_JUDGE_TREES))
    if line(i + 1) != "RESULT: ALL EQUAL":
        return "line %d is %r, not 'RESULT: ALL EQUAL' (PACKAGE.json judge_trees_equal_commit true)" % (i + 2, line(i + 1))
    i += 2
    m = re.fullmatch(r"== working tree under %s at pack time \(NOT packed\): (\d+) entries" % "/".join(PC_JUDGE_TREES),
                     line(i) or "")
    if not m:
        return "line %d is %r, not the working tree's header" % (i + 1, line(i))
    nd = int(m.group(1))
    for j in range(i + 1, i + 1 + nd):
        if line(j) is None or not line(j).startswith("  ") or len(line(j)) < 3:
            return "line %d is %r, not one of the %d working-tree entries" % (j + 1, line(j), nd)
    i += 1 + nd
    wc = P["ignored_by_git_from_working_copy"]
    m = re.fullmatch(r"== %s: ignored by the judge repo's \.gitignore \(tracked: (\d+) files\), packed from the "
                     r"working copy: %d files \(sha256 size path\):" % (re.escape("/, ".join(PC_WC_TREES) + "/"), len(wc)),
                     line(i) or "")
    if not m:
        return "line %d is %r, not the working-copy header for its %d files" % (i + 1, line(i), len(wc))
    tracked = 0
    for k, r in enumerate(wc):
        p = os.path.join(src, *r.split("/"))
        if r not in files or not os.path.isfile(p):
            return "working-copy file %s is not a file of the package" % r
        base = "  %s %d %s" % (files[r], os.path.getsize(p), r)
        got = line(i + 1 + k)
        if got not in (base, base + " (tracked)"):
            return "line %d is %r, not %r" % (i + 2 + k, got, base)
        tracked += got.endswith(" (tracked)")
    if tracked != int(m.group(1)):
        return "the working-copy header says %s tracked, %d lines say (tracked)" % (m.group(1), tracked)
    if len(L) != i + 1 + len(wc):
        return "%d lines after the working-copy section (nothing follows it): %r" % (len(L) - i - 1 - len(wc),
                                                                                     line(i + 1 + len(wc)))
    return None


def tree_commit(T, name, src, hashes):
    """P2 check P3 (乙; 2.0.1 the plan names the old and new commits; 2.4.4 'this change'): which commit a code tree
    is, read from the tree itself. The tree is a package (box/pack.py code): its files are exactly the ones its
    PACKAGE.json lists, by sha256; the commit is PACKAGE.json's `commit` (the router, packed by git archive) or, for a
    plan whose commits are the judge repo's, its `judge_git`, packed with no change not committed
    (judge_dirty_files empty). It must be the plan's commit for that arm's code. -> the record RUN.json carries"""
    pk = os.path.join(src, PKG)
    P = jload(pk)
    if not isinstance(P, dict) or not isinstance(P.get("files"), dict):
        raise Stop("the %s code tree %s has no PACKAGE.json with its files (box/pack.py code writes it): nothing shows "
                   "the tree is a commit (2.0.1; P2 check P3)" % (name, src))
    files = P["files"]
    changed = sorted(k for k in set(files) & set(hashes) if files[k] != hashes[k])
    extra, missing = sorted(set(hashes) - set(files)), sorted(set(files) - set(hashes))
    if COMPOSITE in extra and pack_record(src):
        # R135: box/pack_commit.py's own record at the root, outside its files list: bound to PACKAGE.json and the tree
        why = composite_problem(src, P)
        if why:
            raise Stop("the %s code tree %s: its %s is not what box/pack_commit.py writes for its PACKAGE.json and "
                       "files (:113-124; R135): %s" % (name, src, COMPOSITE, why))
        extra.remove(COMPOSITE)
    if changed or extra or missing:
        raise Stop("the %s code tree %s is not the files its PACKAGE.json lists, so not its commit (P2 check P3): "
                   "changed %s, not listed %s, missing %s" % (name, src, changed[:5], extra[:5], missing[:5]))
    # Part 7 (the Part 6 check N14): link1's box/pack.py marks a package made from a dirty judge tree
    # (not_for_scored_run true, judge_trees_equal_commit false); such a tree is no test's code (JUDGE_MERGED X10.1)
    # Part 10 C3 (R109): box/pack.py writes both marks; a package without either is refused like one marked.
    # R135: box/pack_commit.py, the only builder of a scored run's pack (X10.1), writes no not_for_scored_run: its
    # package may leave the field out; true is refused from either builder
    if P.get("not_for_scored_run") is not False and not ("not_for_scored_run" not in P and pack_commit_shape(P)):
        raise Stop("the %s code tree %s has PACKAGE.json not_for_scored_run %s (box/pack.py writes false for a scored "
                   "run's code; true, or missing from a package not box/pack_commit.py's (R135): no test's code; "
                   "JUDGE_MERGED X10.1; Part 7, N14; Part 10 C3)" % (
                       name, src, json.dumps(P.get("not_for_scored_run", "missing"))))
    if P.get("judge_trees_equal_commit") is not True:
        raise Stop("the %s code tree %s has PACKAGE.json judge_trees_equal_commit %s: its judge part is not shown to be "
                   "its commit's bytes (box/pack.py; JUDGE_MERGED X10.1; Part 7, N14; Part 10 C3)" % (
                       name, src, json.dumps(P.get("judge_trees_equal_commit", "missing"))))
    repo = T.plan["commits"]["repo"]
    if repo == "judge":
        c, how = P.get("judge_git"), "PACKAGE.json judge_git"
        if P.get("judge_dirty_files") != []:
            raise Stop("the %s code tree %s was packed with judge changes not committed (judge_dirty_files %s): it is no "
                       "commit of the judge repo (P2 check P3)" % (name, src, P.get("judge_dirty_files")))
    else:
        c, how = P.get("commit"), "PACKAGE.json commit"
    want = T.plan["commits"][name]
    if not isinstance(c, str) or c != want:
        raise Stop("the %s code tree %s is commit %s (%s); the plan's %s commit is %s (P2 check P3)" % (
            name, src, c, how, name, want))
    return {"commit": c, "how": how, "package_sha256": sha_file(pk), "tag": P.get("tag"),
            "judge_git": P.get("judge_git"), "router_commit": P.get("commit"),
            "not_for_scored_run": P.get("not_for_scored_run"), "judge_trees_equal_commit": P.get("judge_trees_equal_commit")}


def build_trees(T, old_src, new_src):
    trees = {}
    for name, src in (("old", old_src), ("new", new_src)):
        no_links(src, "the %s code tree" % name)
        dst = os.path.join(T.out, "code", name)
        shutil.copytree(src, dst, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        trees[name] = dst
    h = {n: tree_hashes(t) for n, t in trees.items()}
    ts = {n: tree_sha256(h[n]) for n in h}
    # R135: box/pack_commit.py's COMPOSITE.txt is its package's record, as PACKAGE.json is, not code: no changed file of
    # the plan (each arm's is bound to its own PACKAGE.json and files in tree_commit below)
    prec = {n: pack_record(old_src if n == "old" else new_src) for n in h}
    skip = {COMPOSITE} if all(COMPOSITE in prec[n] or COMPOSITE not in h[n] for n in h) else set()
    diff = sorted(k for k in set(h["old"]) | set(h["new"]) if h["old"].get(k) != h["new"].get(k) and k not in skip)
    want = {c["path"]: (c["old_sha256"], c["new_sha256"]) for c in T.plan["changed_files"]}
    if diff != sorted(want):
        raise Stop("code trees differ in %s; the plan's changed files are %s" % (diff, sorted(want)))
    for k in diff:
        if (h["old"].get(k), h["new"].get(k)) != want[k]:
            raise Stop("changed file %s: sha256 old %s new %s, the plan names %s" % (k, h["old"].get(k), h["new"].get(k), want[k]))
    # 2.0.1 / check Y8: each arm runs the bytes the plan names for its commit (driver.trees)
    for n in ("old", "new"):
        if ts[n] != T.plan["driver"]["trees"][n]:
            raise Stop("the %s code tree %s has tree sha256 %s, the plan names %s (driver.trees)" % (
                n, os.path.abspath(old_src if n == "old" else new_src), ts[n], T.plan["driver"]["trees"][n]))
    # P2 check P3: each tree is the plan's commit for its arm, read from the tree (RUN.json's commit is this one)
    T.commits = {n: tree_commit(T, n, old_src if n == "old" else new_src, h[n]) for n in ("old", "new")}
    rec = {"old_src": os.path.abspath(old_src), "new_src": os.path.abspath(new_src), "files": len(h["old"]), "differ": diff,
           "tree_sha256": ts, "sha256": {n: {k: h[n].get(k) for k in diff} for n in h}, "commits": T.commits}
    jdump(os.path.join(T.out, "TREES.json"), dict(rec, all_sha256=h))
    return trees, rec


# ------------------------------------------------------------------------------------------------------------------
# stubs (a program the plan names that only exits, e.g. a pcbr that stops pipeline.py after S0)

def make_stub(T, s):
    d = os.path.join(T.out, "stubs")
    os.makedirs(d, exist_ok=True)
    src = ("import sys\nsys.stderr.write(%r + chr(10))\nsys.exit(%d)\n" % (s.get("message") or "q2 stub %s" % s["name"], s["rc"])).encode()
    if IS_WIN:
        import io
        import zipfile
        _, stub, _ = q2rec.launcher_stub()
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr(zipfile.ZipInfo("__main__.py", date_time=(1980, 1, 1, 0, 0, 0)), src)
        p = os.path.join(d, s["name"] + ".exe")
        body = stub + ('#!"%s" -I\r\n' % PY).encode("utf-8") + z.getvalue()
    else:
        p = os.path.join(d, s["name"])
        body = ("#!%s -I\n" % PY).encode("utf-8") + src
    with open(p, "wb") as f:
        f.write(body)
    if not IS_WIN:
        os.chmod(p, 0o755)
    return p


# ------------------------------------------------------------------------------------------------------------------
# the test

class Test:
    def __init__(self, plan, out):
        self.plan, self.out = plan, out
        self.arms = {a["name"]: a for a in plan["arms"]}
        self.seg = {s["name"]: s for s in plan["segments"]}
        self.start_no = 0
        self.judge = None         # Part 6: judge_self's record of the judge repo's files (driver.judge_code)
        self.judge_mods = {}      # the judge repo's modules loaded (judge_module)
        import threading
        self.flock = threading.Lock()       # Part 6 F-08: FOREIGN.log's appends (the monitor's thread and the gate)
        # Part 7: the runs of several boards at once, each in a thread of its own; what they share is held under locks
        self.lk = threading.RLock()         # start numbers, LOG.txt, SCHEDULE.jsonl, disk_peak
        self.store_lock = threading.Lock()  # the content store's blobs (keep_run, store_blob)
        self.par = None                     # GATE.json's parallel record (parallel_gate)
        self.par_n = 1
        self.sub_no = 0                     # runs handed to a worker, in order (2.5.3 in time; drive)
        self.jobs = {}                      # start number -> the job of a run in flight (Windows; <DRIVER_PIDS>)
        # Part 10 A4 (JUDGE_MERGED 3.4 :246; RULES_GAPS 11-17 20:46): the first stop, set under lk by the thread that
        # meets it before its error is queued and read under lk before every launch; the runs the stop ended
        self.stop_flag, self.halted = None, set()
        self.job_start = {}                 # Part 10 B2, POSIX: a run's main pid -> its /proc starttime
        # Part 8 item 3: the runs' post jobs (Post; driver.workers) and each run's status, read before its post job
        self.post, self.workers, self.run_status, self.fixture_run = None, None, {}, False
        self.readers = None                 # Part 10: the read workers (ReadPool; driver.read_workers k > 0)
        self.busy = {}                     # Part 8 item 4: "seg/board/run" -> its busy cores (BUSY.json)
        self.sampler, self.sampler_rec, self.own_pid = None, None, os.getpid()
        self.disk_peak = {}       # (seg, board) -> the largest run dir a run of it left (bytes; the free-space gate)
        self.max_starts = None    # driver.fixture_max_starts, a fixture plan run with --fixture only
        self.stubs = {}
        self.segboards = {}       # segment name -> its Board objects (Part 4 V8: 2.4.2's extension)
        self.frozen = {}          # (seg, board, name) -> {"path", "sha256", "source"}
        self.logf = open(os.path.join(out, "LOG.txt"), "a", encoding="utf-8")
        self.sched = open(os.path.join(out, "SCHEDULE.jsonl"), "a", encoding="utf-8")

    def log(self, *a):
        with self.lk:
            line = "%s %s" % (utc(), " ".join(str(x) for x in a))
            print(line, flush=True)
            self.logf.write(line + "\n")
            self.logf.flush()

    def ev(self, **kw):
        with self.lk:
            kw["t"] = utc()
            self.sched.write(json.dumps(kw) + "\n")
            self.sched.flush()

    def start_ev(self, **kw):
        """Part 7: the next start number and its SCHEDULE.jsonl line, as one step (runs of several boards start at once)"""
        with self.lk:
            self.start_no += 1
            self.ev(**collections.OrderedDict((k_, self.start_no if k_ == "start" else v) for k_, v in kw.items()))
            return self.start_no

    def arms_in(self, seg):
        out = []
        for a in self.plan["arms"]:
            if a["name"] == "old":
                continue
            if a.get("segments") is not None and seg["name"] not in a["segments"]:
                continue
            out.append(a["name"])
        return out


def base_order(seg, new_arms):
    """2.1.1's order for one board"""
    if seg["kicad"]:
        pat = ["old"] * 3 + ["N"] + ["old"] * 3 + ["N"] + ["old"] * 3 + ["N"] + ["old"]
    else:
        pat = ["old", "N", "old", "N", "N"]
    out = []
    for x in pat:
        out.extend(new_arms if x == "N" else ["old"])
    return out


def tok(s, m):
    for k in sorted(m, key=len, reverse=True):
        s = s.replace(k, m[k])
    return s


# ------------------------------------------------------------------------------------------------------------------
# what is kept (2.0.5; coordinator 11-16 22:18; JUDGE_MERGED 5.1 'a content store (one blob per sha256, one manifest
# per job) is allowed'; final audit M36 / M89): every byte stays, each distinct file body once

GZ_LEVEL = 6                    # Part 8 item 1: the store's gzip level (the coordinator measured gzip -6)
STORE_FORM = "store/<sha256>.gz: gzip -%d (mtime 0) of the bytes whose sha256 names it" % GZ_LEVEL
KEEP_MANIFESTS = ("CANON.json",)   # Part 8: a kept run dir keeps its manifests in place; they are not store files
_tmp_no = [0]


def kept_json(d, rel, default=None):
    """a kept dir's JSON file: the file itself while it is there, else its blob through d's KEEP.json (Part 8)"""
    p = os.path.join(d, *rel.split("/"))
    if os.path.isfile(p):
        return jload(p, default)
    k = q2cmp.kept_of(d)
    try:
        return json.loads(k.read(rel).decode("utf-8")) if k else default
    except (OSError, ValueError):
        return default


def store_put(T, data, h=None):
    """Part 8 item 1 (R115): bytes into the content store once as <out>/store/<sha256>.gz, the gzip (level 6, mtime 0)
    of the bytes, read-only. The compressed bytes are checked (gunzipped, sha256) before the blob is put in place; the
    blob is made by a hard link of a temporary file (or a rename), so a second process storing the same bytes at the
    same moment finds it made (Part 8 item 3: the worker processes keep runs at once). -> (stored bytes of the blob,
    bytes newly stored: 0 when the blob was there)"""
    import gzip
    h = h or hashlib.sha256(data).hexdigest()
    store = os.path.join(T.out, "store")
    p = os.path.join(store, h + q2cmp.GZ)
    if os.path.exists(p):
        return os.path.getsize(p), 0
    os.makedirs(store, exist_ok=True)
    z = gzip.compress(data, compresslevel=GZ_LEVEL, mtime=0)
    if hashlib.sha256(gzip.decompress(z)).hexdigest() != h:
        raise Stop("store: the gzip of blob %s does not give its bytes back" % h)
    with T.store_lock:
        _tmp_no[0] += 1
        tmp = os.path.join(store, "%s.part%d_%d" % (h, os.getpid(), _tmp_no[0]))
    with open(tmp, "wb") as f:
        f.write(z)
    made = False
    try:
        os.link(tmp, p)             # fails when the blob is there (another process made it a moment ago)
        made = True
    except FileExistsError:
        pass
    except OSError:
        try:
            os.rename(tmp, p)
            made = True
        except FileExistsError:
            pass
    if os.path.exists(tmp):
        os.remove(tmp)              # still writable: the blob is made read-only below, after its other name is gone
    if not os.path.exists(p):
        raise Stop("store: blob %s could not be made" % p)
    if made:
        os.chmod(p, stat.S_IREAD)
    return os.path.getsize(p), (len(z) if made else 0)


def keep_run(T, d, job, remove=True):
    """the content store (Part 8 item 1, R115: compressed): every file under d (a run dir, the code trees, the frozen
    inputs, the self-test's copies) is stored once as <out>/store/<sha256>.gz (store_put); equal files take their
    bytes once. Then d/KEEP.json {job, files: [{path, sha256, size, stored}], store_dir, store, by, ...} is written once
    and made read-only. remove (a kept run): each file is taken out of the run dir once its blob is in place, so the
    run dir keeps its manifests only (KEEP.json, and CANON.json, which is not a store file); its files are read
    through KEEP.json (q2cmp.Run, q2restore.py restore-run). The code trees and the frozen inputs keep their files in
    place too (the runs start their code there and copy the inputs). -> {run_bytes, stored_bytes, files}"""
    store = os.path.join(T.out, "store")
    os.makedirs(store, exist_ok=True)
    files, run_bytes, stored, gone = [], 0, 0, []
    for root, dirs, fs in os.walk(d):
        dirs.sort()
        for n in sorted(fs):
            p = os.path.join(root, n)
            rel = os.path.relpath(p, d).replace(os.sep, "/")
            if rel == "KEEP.json" or (remove and rel in KEEP_MANIFESTS):
                continue
            if _is_link(p):
                raise Stop("%s: %s is a link; the store keeps files (P2 check P12)" % (job, rel))
            with open(p, "rb") as f:
                data = f.read()
            h, size = hashlib.sha256(data).hexdigest(), len(data)
            run_bytes += size
            blob_bytes, new = store_put(T, data, h)
            stored += new
            files.append({"path": rel, "sha256": h, "size": size, "stored": blob_bytes})
            if remove:
                gone.append(p)
    keep = {"job": job, "files": files, "t": utc(), "run_bytes": run_bytes, "stored_bytes": stored,
            "store": STORE_FORM, "store_dir": os.path.relpath(store, d).replace(os.sep, "/"),
            "in_place": not remove,
            "by": {"pid": os.getpid(), "worker": bool(getattr(T, "is_worker", False))}}
    kp = os.path.join(d, "KEEP.json")
    if os.path.exists(kp):
        raise Stop("%s: KEEP.json exists already (it is written once)" % job)
    jdump(kp, keep)
    os.chmod(kp, stat.S_IREAD)
    for p in gone:                  # every blob is in place and KEEP.json written: the run dir's own copies go
        os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
        os.remove(p)
    if remove:
        for root, dirs, fs in os.walk(d, topdown=False):
            if root != d and not os.listdir(root):
                os.rmdir(root)
    return {"run_bytes": run_bytes, "stored_bytes": stored, "files": len(files)}


def store_blob(T, data):
    """bytes into the content store once (store_put). -> ({sha256, size, stored}, bytes newly stored)"""
    h = hashlib.sha256(data).hexdigest()
    sb, new = store_put(T, data, h)
    return {"sha256": h, "size": len(data), "stored": sb}, new


def store_form(T, form, pk=None):
    """R90: one canonical form into the content store per record (q2cmp.form_chunks), each chunk a blob stored once.
    Part 8 item 2 (R116; the coordinator 11-17 18:5x, the Q2 log's :457): the ordered chunk list is a blob of its own,
    the chunk sha256s each followed by a newline (ASCII), stored once like any blob (a run whose form is the same as an
    earlier run's names the same list). PACK: pk, the run's Packer: the chunks and the list go to the run's pack
    (its bytes counted when the pack is written); None (driver.store_pack false, a fixture plan's): each a
    <sha256>.gz blob, as before PACK. -> ({sha256, size, chunk_list: {sha256, n}}, bytes newly stored); sha256 and
    size are the whole form's, taken over the chunks in order (they are form_bytes(form), byte for byte)"""
    h, size, chunks, new = hashlib.sha256(), 0, [], 0
    for c in q2cmp.form_chunks(form):
        if pk is None:
            e, n = store_blob(T, c)
            chunks.append(e["sha256"])
            new += n
        else:
            chunks.append(pk.put(c))
        h.update(c)
        size += len(c)
    lb = "".join(x + "\n" for x in chunks).encode("ascii")
    if pk is None:
        le, n = store_blob(T, lb)
        ls = le["sha256"]
    else:
        ls, n = pk.put(lb), 0
    return {"sha256": h.hexdigest(), "size": size, "chunk_list": {"sha256": ls, "n": len(chunks)}}, new + n


# ------------------------------------------------------------------------------------------------------------------
# PACK (the coordinator 11-18 01:1x: "A run's new chunks are stored in pack files, with an index mapping each sha256 to
# (pack, offset, length). Every read verifies the sha256. It must be lossless, and no compared value may change"): the
# chunks and chunk lists of a run's canonical forms that the store holds nowhere yet go to one pack per run, each blob
# one gzip member of its bytes (as a <sha256>.gz blob would hold them); the index is one SQLite database of the store
# (Python's sqlite3), a row per blob, so a test of millions of chunks needs no index held in memory and its writers in
# several processes are kept one at a time by SQLite's own lock (released by the system if a process ends). The kept
# runs' files stay <sha256>.gz blobs (the comparator reads those, never a pack). q2restore.py reads a blob from
# <sha256>.gz when there, else from its pack through the index, and checks its sha256 and size either way

PACK_DIR = "packs"
PACK_DB = "index.sqlite"
PACK_FORMAT = "q2-pack/1"
PACK_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL)",
    # a pack: <id>.pack, id the sha256 of its bytes; n its members
    "CREATE TABLE IF NOT EXISTS packs(no INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, bytes INTEGER NOT NULL, "
    "n INTEGER NOT NULL, job TEXT NOT NULL)",
    # a blob: its sha256 (32 bytes) -> its pack, the member's offset and length there, and the blob's own size
    "CREATE TABLE IF NOT EXISTS blobs(sha BLOB PRIMARY KEY, pack INTEGER NOT NULL REFERENCES packs(no), "
    "off INTEGER NOT NULL, len INTEGER NOT NULL, size INTEGER NOT NULL) WITHOUT ROWID")
PACK_FORM = ("store/packs/<id>.pack: a run's new chunks and chunk lists, each one gzip member (-%d, mtime 0) of its "
             "bytes, one after another, <id> the sha256 of the pack's bytes, written once, read-only; store/packs/%s "
             "(SQLite, format %s): packs(no, id, bytes, n, job), blobs(sha256 -> pack, offset, length, size), a pack's "
             "rows committed only after it is on disk and read back; the kept files %s" % (
                 GZ_LEVEL, PACK_DB, PACK_FORMAT, STORE_FORM))
PACK_WAIT_S = 600               # SQLite's busy wait: a pack is written in seconds


def store_pack_on(plan):
    """PACK is on for every plan; driver.store_pack false (a fixture plan's only) stores each chunk as before"""
    return plan["driver"].get("store_pack", True) is not False


def _gz_member(z):
    """the bytes of z when z is one whole gzip member, else None"""
    import zlib
    d = zlib.decompressobj(31)
    try:
        b = d.decompress(z) + d.flush()
    except zlib.error:
        return None
    return b if d.eof and not d.unused_data else None


def _place(tmp, dst):
    """tmp put in place as dst, never over a file there (a hard link, else a rename after a look)"""
    try:
        os.link(tmp, dst)
    except FileExistsError:
        raise Stop("store: %s exists already; a pack is written once (PACK)" % dst)
    except OSError:
        if os.path.exists(dst):
            raise Stop("store: %s exists already; a pack is written once (PACK)" % dst)
        os.rename(tmp, dst)
        return
    os.remove(tmp)


def pack_open(pd):
    """the store's pack index (SQLite), made when it is not there, its format checked. -> a connection in autocommit
    mode (each write in an explicit BEGIN IMMEDIATE ... COMMIT)"""
    import sqlite3
    os.makedirs(pd, exist_ok=True)
    con = sqlite3.connect(os.path.join(pd, PACK_DB), timeout=PACK_WAIT_S, isolation_level=None)
    try:
        con.execute("BEGIN IMMEDIATE")
        try:
            for s in PACK_SCHEMA:
                con.execute(s)
            con.execute("INSERT OR IGNORE INTO meta(k, v) VALUES ('format', ?)", (PACK_FORMAT,))
            fmt = con.execute("SELECT v FROM meta WHERE k = 'format'").fetchone()
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    except BaseException:
        con.close()
        raise
    if fmt != (PACK_FORMAT,):
        con.close()
        raise Stop("store: the pack index %s is format %r, not %s (PACK)" % (os.path.join(pd, PACK_DB), fmt,
                                                                             PACK_FORMAT))
    return con


class Packer:
    """PACK: one run's new blobs (its forms' chunks and chunk lists) into one pack. put() hashes a blob and, when the
    store holds it neither as <sha256>.gz nor in the index (nor in this pack), writes it as one gzip member (checked:
    gunzipped, sha256) to a temporary file of the run's own. close() then, in one write transaction of the index
    (BEGIN IMMEDIATE: one writer at a time, across the driver's threads and processes), leaves out every blob another
    run stored meanwhile, so a blob is stored once; writes the pack; reads it back from disk member by member (each one
    whole gzip member, gunzipped, its sha256 and size checked); names it by the sha256 of its bytes and puts it in place
    read-only; inserts its rows and commits. A blob is in the index only once its member is on disk and checked; when
    anything fails the transaction is rolled back and the pack, which no row names, removed. A run with no new blob
    writes no pack. -> close(): the pack's bytes"""

    def __init__(self, T, job):
        self.T, self.job = T, job
        self.store = os.path.join(T.out, "store")
        self.pd = os.path.join(self.store, PACK_DIR)
        self.ent = collections.OrderedDict()        # sha256 -> [offset in the temporary file, length, size]
        self.tmp, self.fh, self.pos = None, None, 0
        self.con = pack_open(self.pd)

    def stored(self, h):
        return os.path.exists(os.path.join(self.store, h + q2cmp.GZ)) or self.con.execute(
            "SELECT 1 FROM blobs WHERE sha = ?", (bytes.fromhex(h),)).fetchone() is not None

    def put(self, data):
        h = hashlib.sha256(data).hexdigest()
        if h in self.ent or self.stored(h):
            return h
        import gzip
        z = gzip.compress(data, compresslevel=GZ_LEVEL, mtime=0)
        if _gz_member(z) != data:
            raise Stop("store: the gzip of blob %s does not give its bytes back (PACK)" % h)
        if self.fh is None:
            with self.T.store_lock:
                _tmp_no[0] += 1
                self.tmp = os.path.join(self.pd, "run%d_%d.part" % (os.getpid(), _tmp_no[0]))
            self.fh = open(self.tmp, "wb")
        self.fh.write(z)
        self.ent[h] = [self.pos, len(z), len(data)]
        self.pos += len(z)
        return h

    def abort(self):
        """the temporary files gone and the index closed (after close(), or in its place when the run's forms fail)"""
        if self.fh is not None:
            self.fh.close()
            self.fh = None
        for p in (self.tmp, self.tmp and self.tmp + ".pk"):
            if p and os.path.exists(p):
                os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
                os.remove(p)
        if self.con is not None:
            self.con.close()
            self.con = None

    def close(self):
        if self.fh is None:
            return 0
        self.fh.close()
        self.fh = None
        con, fin, placed = self.con, self.tmp + ".pk", None
        con.execute("BEGIN IMMEDIATE")
        try:
            keep = [(h, e) for h, e in self.ent.items() if not self.stored(h)]
            if not keep:
                con.execute("ROLLBACK")
                return 0
            ent, pos, hw = collections.OrderedDict(), 0, hashlib.sha256()
            with open(self.tmp, "rb") as fi, open(fin, "wb") as fo:
                for h, (o, ln, size) in keep:
                    fi.seek(o)
                    z = fi.read(ln)
                    if len(z) != ln:
                        raise Stop("store: the run's temporary pack %s is short at blob %s (PACK)" % (self.tmp, h))
                    fo.write(z)
                    hw.update(z)
                    ent[h] = (pos, ln, size)
                    pos += ln
                fo.flush()
                os.fsync(fo.fileno())
            hr = hashlib.sha256()
            with open(fin, "rb") as fi:             # read back from disk: every member gives its blob's bytes
                for h, (o, ln, size) in ent.items():
                    z = fi.read(ln)
                    hr.update(z)
                    b = _gz_member(z) if len(z) == ln else None
                    if b is None or len(b) != size or hashlib.sha256(b).hexdigest() != h:
                        raise Stop("store: the pack written for %s does not give blob %s back at %d+%d (PACK)" % (
                            self.job, h, o, ln))
                if fi.read(1):
                    raise Stop("store: the pack written for %s is longer than its members (PACK)" % self.job)
            pid = hr.hexdigest()
            if pid != hw.hexdigest():
                raise Stop("store: the pack written for %s reads back as other bytes (PACK)" % self.job)
            if con.execute("SELECT 1 FROM packs WHERE id = ?", (pid,)).fetchone() is not None:
                raise Stop("store: the index has a pack %s already (PACK)" % pid)
            pp = os.path.join(self.pd, pid + ".pack")
            _place(fin, pp)
            placed = pp
            os.chmod(pp, stat.S_IREAD)
            no = con.execute("INSERT INTO packs(id, bytes, n, job) VALUES (?, ?, ?, ?)",
                             (pid, pos, len(ent), self.job)).lastrowid
            con.executemany("INSERT INTO blobs(sha, pack, off, len, size) VALUES (?, ?, ?, ?, ?)",
                            ((bytes.fromhex(h), no, o, ln, size) for h, (o, ln, size) in ent.items()))
            con.execute("COMMIT")
            placed = None
            return pos
        except BaseException:
            try:
                con.execute("ROLLBACK")
            except Exception:  # noqa: BLE001  (no transaction left to roll back)
                pass
            if placed is not None and os.path.exists(placed):
                os.chmod(placed, stat.S_IREAD | stat.S_IWRITE)
                os.remove(placed)       # no row names it: the store is as before the run's pack
            raise


def canon_manifest(T, plan, run_dir, segname, job=None):
    """2.0.5 (Part 4 V11, coordinator ruling (a) 11-17; Part 6 R90, the coordinator 11-17 after the R85 recount): each
    compared file's canonical form, and the run-level units', is stored per record: its chunks (q2cmp.form_chunks) are
    blobs of the content store, each stored once; CANON.json is the run's manifest: per file the whole form's sha256
    and size and (Part 8 item 2, R116) its chunk list's blob. q2restore.py joins them back and checks the sha256. The
    per-file blobs of q2-canon/2, the whole-file CANON.json before them and the inline chunk lists of q2-canon/3 are
    void. PACK: the run's new chunks and lists go to its pack (Packer), written before CANON.json names them; the
    manifest itself is the same but for stored_new_bytes and store"""
    F = q2cmp.canon_forms(plan, run_dir, segname)
    on = store_pack_on(plan)
    db_err = ()
    if on:
        import sqlite3
        db_err = sqlite3.Error
    files, new, pk = {}, 0, None
    try:
        pk = Packer(T, job or os.path.basename(run_dir)) if on else None
        for f, form in F["files"].items():
            e, n = store_form(T, form, pk)
            files[f] = dict(e, kind=form["kind"], digest=form["digest"])
            new += n
        ru, n = store_form(T, F["run_units"], pk)
        new += n
        if pk is not None:
            new += pk.close()
    except db_err as e:
        raise Stop("store: the pack index %s: %r (PACK)" % (os.path.join(T.out, "store", PACK_DIR, PACK_DB), e))
    finally:
        if pk is not None:
            pk.abort()
    return {"format": "q2-canon/4", "run": F["run"], "files": files, "run_units": ru, "stored_new_bytes": new,
            "store": PACK_FORM if pk is not None else STORE_FORM,
            "chunk_list": "a blob: the chunk sha256s in order, each followed by a newline",
            "form": "q2cmp.canon_forms, q2cmp.form_bytes; chunks q2cmp.form_chunks",
            "restore": "q2restore.py restore --canon <this file> --store <out>/store --to <dir>"}


# ------------------------------------------------------------------------------------------------------------------
# Part 8 item 3 (the coordinator 11-17 18:5x; R117): a run's post job (its CANON.json, the canonical forms and their
# chunks, and its keeping) goes to worker processes (multiprocessing, spawn), so the driver's own work overlaps the next
# run's KiCad; driver.workers 0 does it in the driver's own process, at once, as before Part 8. The run is read (its
# status, its bytes) from its own files before the job is handed out, so nothing the driver decides waits for the job

class _WorkerTest:
    """what canon_manifest and keep_run need of the Test, in a worker process"""
    def __init__(self, out):
        import threading
        self.out = out
        self.store_lock = threading.Lock()
        self.is_worker = True


_WORKER = {}


def _worker_init(out, plan, code_dir):
    """a worker process's start: the output folder, the plan and (a by_design function entry) the functions, loaded from
    the kept code trees and checked by sha256 as the driver does (q2cmp.load_functions)"""
    _WORKER["T"], _WORKER["plan"] = _WorkerTest(out), plan
    if any(e.get("mode") == "function" for e in plan.get("by_design") or []):
        q2cmp.load_functions(plan, code_dir)


def post_work(T, plan, final, seg_name, job, canon, sleep_s=0):
    """one run's post job: CANON.json (canon: a run of an arm, not a spacer or traced run; a form that cannot be made
    gives a CANON.json naming the error, as before Part 8), then keep_run. PACK: the store's own failure (a Stop: a
    blob that does not read back, the pack index) stops the test, as keep_run's does. -> keep_run's record with by
    {pid, worker}"""
    if sleep_s:
        time.sleep(sleep_s)             # driver.fixture_post_sleep_s, a fixture plan's only
    if canon:
        try:
            C = canon_manifest(T, plan, final, seg_name, job)
        except Stop:
            raise
        except Exception as e:  # noqa: BLE001  (kept; the reading reads the files themselves)
            C = {"format": "q2-canon/4", "error": repr(e)}
        jdump(os.path.join(final, "CANON.json"), C)
    kept = keep_run(T, final, job)
    kept["by"] = {"pid": os.getpid(), "worker": bool(getattr(T, "is_worker", False))}
    return kept


def _post_in_worker(final, seg_name, job, canon, sleep_s):
    """a worker's entry: ("ok", record) or ("error", message, traceback, is a Stop); nothing is raised across"""
    try:
        return ("ok", post_work(_WORKER["T"], _WORKER["plan"], final, seg_name, job, canon, sleep_s))
    except BaseException as e:  # noqa: BLE001  (handed to the driver, which stops the test)
        import traceback
        return ("error", str(e) if isinstance(e, Stop) else repr(e), traceback.format_exc(), isinstance(e, Stop))


class Post:
    """Part 8 item 3 (R117): the runs' post jobs. W = driver.workers: 0, each job in the driver's own process when its run
    has ended (as before Part 8); W >= 1, in W worker processes, the run's thread going on at once; at most 2 x W jobs
    wait, else the run's thread waits for one to end. Each job that ends is one "kept" line of SCHEDULE.jsonl (its run's
    start number) and of LOG.txt. wait_all: every job handed out has ended (the barrier before anything reads the kept
    runs: more controls, the frozen inputs of the next segment, the self-test and the reading, the pull list). Parts 8-10
    check W1: a time_limited segment's jobs run as with W = 0 (between)"""

    def __init__(self, T, W):
        import threading
        self.T, self.W = T, W
        self.pending, self.errors = [], []
        self.cv = threading.Condition()
        self.ex = None
        if W:
            import concurrent.futures
            import multiprocessing
            self.ex = concurrent.futures.ProcessPoolExecutor(
                max_workers=W, mp_context=multiprocessing.get_context("spawn"), initializer=_worker_init,
                initargs=(T.out, T.plan, os.path.join(T.out, "code")))

    def sleep_s(self):
        return float(self.T.plan["driver"].get("fixture_post_sleep_s", 0)) if self.T.fixture_run else 0.0

    def between(self, seg_name):
        """Parts 8-10 check W1 (RULES_GAPS 11-18 00:10 (1); MERGED:238 read through 20:46 and 21:17): a time_limited
        segment's post jobs run as with W = 0, in the driver's own process in the run's thread before it returns; the
        segment runs at N = 1 (parallel_gate) and the next run is handed out only when this one has returned, so a post
        job of the segment runs only while no run of the test is in flight, and the in-flight peak does not grow.
        Every segment ends with the barrier (drive), so no job of an earlier segment is left in a worker. The
        switch post_off_inline (SWITCH_RULINGS) ON: never, the segment's jobs go to the workers as the others'"""
        return bool((self.T.seg.get(seg_name) or {}).get("time_limited")) and \
            not switch_on(self.T.plan, "post_off_inline")

    def submit(self, rec, final, seg_name, job, canon):
        """-> None, or the error of a job run in the driver's own process. F1 (the diff-only check of
        3396704..70e7b86; JM:246): such an error is recorded as a worker's is (self.errors) and handed back, not raised
        here, so run_one makes its after-run checks first, the user-folder compare among them, and raises it after"""
        if not self.W or self.between(seg_name):
            try:
                self.done(rec, post_work(self.T, self.T.plan, final, seg_name, job, canon, self.sleep_s()))
            except Exception as e:  # noqa: BLE001  (run_one raises it after its after-run checks)
                import traceback
                with self.cv:
                    self.errors.append(dict(rec, why=str(e) if isinstance(e, Stop) else repr(e),
                                            traceback=traceback.format_exc(), stop=isinstance(e, Stop)))
                return e
            return None
        with self.cv:
            while len(self.pending) >= 2 * self.W:
                self.cv.wait()
            fut = self.ex.submit(_post_in_worker, final, seg_name, job, canon, self.sleep_s())
            self.pending.append(fut)
        fut.add_done_callback(lambda f: self._ended(f, rec))
        return None

    def _ended(self, f, rec):
        try:
            r = f.result()
        except BaseException as e:  # noqa: BLE001  (the pool broke: a worker ended without its result)
            r = ("error", "a worker process ended without its result: %r" % (e,), "", False)
        if r[0] == "ok":
            try:
                self.done(rec, r[1])
            except BaseException as e:  # noqa: BLE001
                r = ("error", repr(e), "", False)
        with self.cv:
            if r[0] != "ok":
                self.errors.append(dict(rec, why=r[1], traceback=r[2], stop=r[3]))
            self.pending.remove(f)
            self.cv.notify_all()

    def done(self, rec, kept):
        T = self.T
        T.ev(ev="kept", seg=rec["seg"], board=rec["board"], arm=rec["arm"], k=rec["k"], start=rec["start"],
             dir=rec["dir"], files=kept["files"], run_bytes=kept["run_bytes"], stored_bytes=kept["stored_bytes"],
             by=kept["by"])
        T.log(rec["seg"], rec["board"], rec["dir"].rsplit("/", 1)[-1], "kept: %d files, %d bytes, %d new in the store "
              "(%s %d)" % (kept["files"], kept["run_bytes"], kept["stored_bytes"],
                           "worker" if kept["by"]["worker"] else "driver", kept["by"]["pid"]))

    def wait_all(self):
        with self.cv:
            while self.pending:
                self.cv.wait()

    def raise_first(self):
        if self.errors:
            e = self.errors[0]
            msg = "%s %s %s: the run's post job (CANON.json, the keeping; Part 8 item 3) failed: %s" % (
                e["seg"], e["board"], e["dir"], e["why"])
            if e["stop"]:
                raise Stop(msg)
            raise RuntimeError(msg + "\n" + e["traceback"])

    def drain(self):
        """the barrier: every job ended; a job that failed stops the test"""
        self.wait_all()
        self.raise_first()

    def close(self):
        self.wait_all()
        if self.ex is not None:
            self.ex.shutdown(wait=True)
            self.ex = None


# Part 10 (the director 21:3x; the coordinator 22:0x): the reading per board in k worker processes (driver.read_workers,
# default 0: in the driver's own process). They read only when no run is in flight (more controls wait for that; the
# reading comes after the runs), and they count in parallel_gate's CPU bound. The results are merged in the plan's board
# order. R151 (the director RULES_GAPS 11-19 03:2x's form, chosen at 06:0x; the checker's 甲6 (4) on R150): a job's
# units cache (q2cmp.UNITS_CACHE) is let go when the job ends, so a worker never holds two boards' units; a job goes
# to the first free worker (no board is tied to a worker: nothing is kept between jobs), so two slow boards never wait
# on one worker while another is free

_READER = {}


def _reader_init(out, plan, code_dir):
    """a read worker's start: the output folder, the plan and (a by_design function entry) the functions"""
    _READER["out"], _READER["plan"], _READER["code_dir"] = out, plan, code_dir
    if any(e.get("mode") == "function" for e in plan.get("by_design") or []):
        q2cmp.load_functions(plan, code_dir)


def peak_rss_kb(now=False):
    """this process's peak resident memory so far, KiB (Windows: PeakWorkingSetSize; POSIX: ru_maxrss); None unread.
    now: the resident memory at this moment instead (Windows: WorkingSetSize; POSIX: /proc/self/statm's resident)"""
    try:
        if now and not IS_WIN:
            with open("/proc/self/statm") as f:
                return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") // 1024
        if IS_WIN:
            import ctypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", ctypes.c_uint32), ("PageFaultCount", ctypes.c_uint32)] + [
                    (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                                   "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                                   "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
            k32, ps = ctypes.windll.kernel32, ctypes.windll.psapi
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            ps.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(PMC), ctypes.c_uint32]
            m = PMC()
            m.cb = ctypes.sizeof(PMC)
            if not ps.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(m), m.cb):
                return None
            return int((m.WorkingSetSize if now else m.PeakWorkingSetSize) // 1024)
        import resource
        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    except Exception:  # noqa: BLE001  (a record only)
        return None


def _release_units():
    """R151 (03:2x's form, chosen at 06:0x): the units cache let go at a job's end. -> the entries let go"""
    import gc
    n = len(q2cmp.UNITS_CACHE)
    q2cmp.UNITS_CACHE.clear()
    gc.collect()
    return n


def _reader_call(job):
    """a read worker's entry, and at k 0 the driver's own (R151: the same code, so a MemoryError is a death at k 0 as at
    k > 0): ("ok", result, {wall_s, peak_rss_kb, pid, cache_entries_at_start, cache_entries_released,
    rss_after_release_kb}), ("dead", why) for a MemoryError (the worker is replaced: R150's dead-worker rule) or
    ("error", message, traceback, is a Stop); nothing is raised across. At k 0 an interrupt or an exit goes up, and
    any other error is ("raise", the error), which map raises as it was (the driver's own process, as before R151).
    The job's units cache is let go at its end, whatever the end (R151). job: (args, {"kill": the test hook
    Q2DRIVE_TEST_READ_KILL on this attempt, "error": the test hook Q2DRIVE_TEST_READ_ERROR on this job})"""
    args, meta = job
    t0 = time.time()
    at_start = len(q2cmp.UNITS_CACHE)
    orig = q2cmp.run_units
    res = None
    try:
        P, out = _READER["plan"], _READER["out"]
        if meta.get("error"):
            # R151's test hook (a fixture plan only): the job's own code raises, at k 0 and k > 0 alike
            raise ValueError("Q2DRIVE_TEST_READ_ERROR: an error in the read job %s of board %s (a fixture plan's test "
                             "hook)" % (args[0], meta["error"]))
        if args[0] == "mc_want":
            r = mc_want(P, out, *args[1:])
        elif args[0] == "read_board":
            if meta.get("kill"):
                # R150's test hook (a fixture plan only): the worker ends hard right after the board's first run's units
                # are taken, before the board's output is written
                def killing(*a, **kw):
                    orig(*a, **kw)
                    os._exit(9)
                q2cmp.run_units = killing
            r = q2cmp.board_job(P, *args[1:])
        elif args[0] in ("selftest_probe", "selftest_board"):
            r = q2cmp._st_job(P, *args)
        else:
            raise ValueError("unknown read job %r" % (args[0],))
        res = ("ok", r, {"wall_s": round(time.time() - t0, 3), "peak_rss_kb": peak_rss_kb(), "pid": os.getpid(),
                         "cache_entries_at_start": at_start})
    except MemoryError:
        res = ("dead", "MemoryError in the read %s (pid %d)" % (
            "job in the driver's own process" if _READER.get("local") else "worker", os.getpid()))
    except BaseException as e:  # noqa: BLE001  (handed to the driver, which stops the test)
        if _READER.get("local"):
            if not isinstance(e, Exception):
                raise
            res = ("raise", e)          # k 0: the job's own error goes up as it is (as before R151), map raises it
        else:
            import traceback
            # R152 (the checker's 乙D1 on a5052df): a q2plan.PlanError (bind_runs: a run made under another plan, platform
            # or commit) goes across as a Stop does, so it ends the test with exit 2 at k > 0 as at k 0
            stopish = isinstance(e, (Stop, q2plan.PlanError))
            res = ("error", str(e) if stopish else repr(e), traceback.format_exc(), stopish)
    finally:
        q2cmp.run_units = orig          # the kill hook's patch never outlives its job (the checker's 丙2)
        released = _release_units()
    if res[0] == "ok":
        res[2]["cache_entries_released"] = released
        res[2]["rss_after_release_kb"] = peak_rss_kb(now=True)
    return res


class ReadStop(Stop):
    """R151: the reading's own means failed (a worker dead three times, too little memory for a job or for k at a
    reading's start, a job with no result): the test stops with no verdict, never VOID, never A1's FIRST_READING way"""


class ReadWorkerDied(ReadStop):
    """R150: a board's read worker died on its third attempt: the test stops with no verdict"""


def _selftest_not_void():
    import concurrent.futures
    return (Stop, MemoryError, concurrent.futures.BrokenExecutor)


# R151 (the checker's 甲1): what the 2.4.5 self-test's handler lets go up (a stop, ReadWorkerDied and ReadPool's memory
# gate included; memory; a broken worker pool): never "the self-test did not run" (VOID). Neither is a read job's own
# error (read_job_error; the coordinator 06:4x). Any other error of the self-test's own code (its combine, in the
# driver's process) still reads VOID
SELFTEST_NOT_VOID = _selftest_not_void()


def read_job_error(e):
    """R151 (the coordinator 11-19 06:4x): e is a read job's own error (ReadPool.map marks it: q2_read_job, the job
    and board), raised as it was at k 0 and as the read worker's message at k > 0. It is never a verdict: the
    self-test's handler does not make it VOID, the 2.4.2 extension's does not take A1's way (no FIRST_READING.json), and
    the test ends as any stop or error, with no READING.json, DECISION.json, VERDICT.md or FIRST_READING.json"""
    return getattr(e, "q2_read_job", None) is not None


READ_MEM_FLOOR = 64 * 2 ** 30        # R150's k rule: the memory left beside the k read workers (64 GiB)


def read_kill_spec(plan, fixture_run):
    """R150's test hook Q2DRIVE_TEST_READ_KILL='<board id>:<n>' (a fixture plan only): -> (board id, n) or None"""
    v = os.environ.get("Q2DRIVE_TEST_READ_KILL")
    if not v or not fixture_run or not plan.get("fixture"):
        return None
    bid, _, n = v.rpartition(":")
    return (bid, int(n)) if bid and n.isdigit() else None


def reread_fixture_errors(plan):
    """R152 (the checker's 丙D1 on a5052df): validate_driver's rule for the fixture keys, as reread reads them: every
    driver.fixture_* key is a fixture plan's test value only, refused in a plan that is not a fixture
    (driver.fixture_machine feeds machine_now and so the k rule; driver.fixture_max_starts exempts reread's A1 check of
    VOID boards); fixture_machine is {cores, mem_available_bytes}, whole numbers >= 1, or R153's {cores, memory_files}
    (fixture_machine_ok), and fixture_max_starts a whole number >= 1, as validate_driver has them. The rest of validate_driver checks the machine a run starts on (KiCad,
    JENV, the pins, the judge code, the monitor), which a reading of stored runs does not use. -> [error]"""
    d = plan.get("driver") if isinstance(plan.get("driver"), dict) else {}
    err = []
    fx = sorted(k_ for k_ in d if k_.startswith("fixture_"))
    if fx and not plan.get("fixture"):
        err.append("driver.%s: a fixture plan's test value only (validate_driver), in a plan that is not a fixture "
                   "(R152)" % ", driver.".join(fx))
    if "fixture_machine" in d:
        fm = d["fixture_machine"]
        if isinstance(fm, dict) and "memory_files" in fm and not fixture_machine_ok(fm):
            err.append(FIXTURE_MEMORY_FILES_ERR)
        elif not fixture_machine_ok(fm):
            err.append("driver.fixture_machine: {cores, mem_available_bytes}, whole numbers >= 1 (validate_driver; R152)")
    if "fixture_max_starts" in d and not _whole_pos(d["fixture_max_starts"]):
        err.append("driver.fixture_max_starts: a positive whole number (validate_driver; R152)")
    return err


def read_error_spec(plan, fixture_run):
    """R151's test hook Q2DRIVE_TEST_READ_ERROR='<job>:<board id>' (a fixture plan only; job mc_want, selftest_probe,
    selftest_board or read_board): that job of that board raises in its own code on every attempt, at k 0 and k > 0
    alike. -> (job, board id) or None"""
    v = os.environ.get("Q2DRIVE_TEST_READ_ERROR")
    if not v or not fixture_run or not plan.get("fixture"):
        return None
    job, _, bid = v.partition(":")
    return (job, bid) if job and bid else None


class _LocalEx:
    """R151: k 0's executor, the driver's own process: submit runs the job at once (_reader_call, as a worker runs it)
    and hands back its finished future"""

    def submit(self, fn, job):
        import concurrent.futures as cf
        f = cf.Future()
        try:
            f.set_result(fn(job))
        except Exception as e:  # noqa: BLE001  (_reader_call raises nothing but an interrupt or an exit at k 0)
            f.set_exception(e)
        return f

    def shutdown(self, wait=True):
        pass


class ReadPool:
    """Part 10: k single-process executors (spawn); map runs one job per board and returns the results in the order
    given, one for every call.
    R150 (the per-board reading; the director RULES_GAPS 11-19 03:2x, the coordinator 03:5x): one job per worker at a
    time. A worker that dies (its process ended without a result, or a MemoryError) never makes a verdict: its board is
    read again in a fresh worker while the others go on; a second death, read again alone; a third, the test stops
    (ReadWorkerDied), no verdict. Each death is a line of the log and an item of on_death. P
    (driver.read_board_peak_bytes): a job starts only while the available memory is 1.5 x P or more.
    R151 (the checker's 甲1-3, 甲6 (4), 乙4 on R150): k 0 runs the same code in the driver's own process (_LocalEx; a
    MemoryError there is a death as in a worker; "a fresh worker" is the cache let go; no memory gate, no kill hook); a
    job goes to the first free worker, in the order given; every third attempt waits in a queue of its own and is read
    alone: every job in flight ends first, nothing else starts until it has ended, and it passes the memory gate as any
    job; a worker found dead when a job is handed to it (it died between jobs) is a death of that job's attempt; the
    job's units cache is let go when it ends (_reader_call). The coordinator 06:4x: with k > 0 the jobs are handed out
    in order (the boards' ids, slowest first: hand_out_order), ties and boards not named in the order given; a job's
    own error stops the test, marked q2_read_job (read_job_error), never a verdict"""

    def __init__(self, T, k, P=None, log=None, on_death=None, kill=None, code_dir=None, order=None, error=None):
        self.k, self.plan_ref, self.T, self.P = k, T.plan, T, P
        self.local = not k
        self.n_slots = k or 1
        self.initargs = (T.out, T.plan, code_dir or os.path.join(T.out, "code"))
        self.log = log or (lambda *a: None)
        self.on_death = on_death or (lambda item: None)
        self.kill = None if self.local else kill        # (board id, n): the test hook (k > 0 only)
        self.error = error                              # (job, board id): the test hook Q2DRIVE_TEST_READ_ERROR
        self.rank = {} if self.local else {b: i for i, b in enumerate(order or [])}
        self.read_attempts = collections.Counter()      # read_board jobs started per board, the whole test
        self.stats = collections.OrderedDict()           # (job, board) -> [{attempt, slot, wall_s, peak_rss_kb, pid, ...}]
        if self.local:
            # k 0: the driver's own process reads (its functions were loaded by the caller)
            _READER.update(out=T.out, plan=T.plan, code_dir=self.initargs[2], local=True)
        self.ex = [self._new() for _ in range(self.n_slots)]

    def _new(self):
        if self.local:
            return _LocalEx()
        import concurrent.futures
        import multiprocessing
        return concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"),
                                                      initializer=_reader_init, initargs=self.initargs)

    def _replace(self, s):
        try:
            self.ex[s].shutdown(wait=True)
        except Exception:  # noqa: BLE001  (a broken executor)
            pass
        if self.local:
            _release_units()
        self.ex[s] = self._new()

    def _mem_ok(self):
        # R153: machine_now's figure, R153's measure (memory.stat's inactive_file counted as available)
        return self.local or self.P is None or read_mem_now(self.T)[0] >= 1.5 * self.P

    def _submit(self, s, job, busy):
        """-> None when handed out, else why the worker was found dead (乙4)"""
        import concurrent.futures as cf
        n, bid, args, att, alone = job
        kill = False
        if args[0] == "read_board":
            self.read_attempts[bid] += 1
            kill = bool(self.kill and self.kill[0] == bid and self.read_attempts[bid] <= self.kill[1])
        err = bid if self.error and tuple(self.error) == (args[0], bid) else None
        try:
            f = self.ex[s].submit(_reader_call, (args, {"kill": kill, "error": err}))
        except cf.BrokenExecutor as e:
            return "the read worker had died while idle, before this job was handed to it: %r" % (e,)
        busy[s] = (f, n, bid, args, att, alone)
        return None

    def _died(self, s, job, why, todo, alone_q):
        """a death of job's attempt in slot s: the worker replaced, the item recorded, the job queued again (a second
        death: alone) or the test stopped (a third)"""
        n, bid, args, att, _ = job
        self._replace(s)
        nxt = "stop" if att >= 3 else "re-read alone" if att == 2 else "re-read"
        item = collections.OrderedDict([("job", args[0]), ("board", bid), ("attempt", att), ("why", why),
                                        ("next", nxt), ("t", utc())])
        self.log("read worker died: %s board %s attempt %d (%s); %s" % (args[0], bid, att, why, nxt))
        self.on_death(item)
        if att >= 3:
            raise ReadWorkerDied("board %s: its read worker died on 3 attempts at %s (%s): a dead worker is never a "
                                 "verdict (R150; the director RULES_GAPS 11-19 03:2x)" % (bid, args[0], why))
        if att + 1 == 3:
            alone_q.append((n, bid, args, 3, True))
        else:
            todo.appendleft((n, bid, args, att + 1, False))

    def map(self, calls):
        """calls: [(board id, args)] -> [result] in the same order, one for every call (R151: never a missing one);
        a job that failed stops the test"""
        import concurrent.futures as cf
        # the coordinator 06:4x: handed out slowest first (k > 0: self.rank, hand_out_order), ties in the order given
        todo = collections.deque(sorted(((n, bid, args, 1, False) for n, (bid, args) in enumerate(calls)),
                                        key=lambda j: (self.rank.get(j[1], len(self.rank)), j[0])))
        alone_q = collections.deque()        # third attempts, each read alone in turn (甲2, 甲3)
        res, got, busy, short_since = [None] * len(calls), set(), {}, None
        while alone_q or busy or todo:
            moved = False
            if alone_q:
                # a third attempt: every job in flight ends first and nothing else starts until it has ended; it passes
                # the memory gate as any job
                if not busy and self._mem_ok():
                    job = alone_q.popleft()
                    why = self._submit(0, job, busy)
                    if why is not None:
                        self._died(0, job, why, todo, alone_q)
                    moved = True
            elif not any(b_[5] for b_ in busy.values()):
                for s in range(self.n_slots):
                    if s in busy or not todo:
                        continue
                    if not self._mem_ok():
                        break
                    job = todo.popleft()
                    why = self._submit(s, job, busy)
                    if why is not None:
                        self._died(s, job, why, todo, alone_q)      # 乙4: a worker that died between jobs
                    moved = True
            if not busy:
                if moved:
                    continue
                # the memory gate holds every job and none is in flight: wait for memory, 10 minutes at most
                short_since = short_since or time.time()
                if time.time() - short_since > 600:
                    raise ReadStop("the reading: the available memory stayed below 1.5 x driver.read_board_peak_bytes "
                                   "(%d) for 600 s with no read job in flight (R150)" % self.P)
                time.sleep(5)
                continue
            short_since = None
            done, _ = cf.wait([b_[0] for b_ in busy.values()], timeout=5, return_when=cf.FIRST_COMPLETED)
            for s in [s for s, b_ in busy.items() if b_[0] in done]:
                f, n, bid, args, att, alone = busy.pop(s)
                try:
                    r = f.result()
                except BaseException as e:  # noqa: BLE001  (the worker ended without its result)
                    r = ("dead", "the read worker ended without its result: %r" % (e,))
                if r[0] == "dead":
                    self._died(s, (n, bid, args, att, alone), r[1], todo, alone_q)
                    continue
                if r[0] != "ok":
                    if r[0] == "raise":
                        e = r[1]                # k 0: the job's own error, as it was raised in this process
                    else:
                        msg = "%s: the reading's %s in its read worker (Part 10) failed: %s" % (bid, args[0], r[1])
                        e = Stop(msg) if r[3] else RuntimeError(msg + "\n" + r[2])
                    try:
                        e.q2_read_job = (args[0], bid)      # read_job_error: never a verdict (the coordinator 06:4x)
                    except (AttributeError, TypeError):
                        e = RuntimeError("%s: the reading's %s failed: %r" % (bid, args[0], e))
                        e.q2_read_job = (args[0], bid)
                    raise e
                res[n] = r[1]
                got.add(n)
                self.stats.setdefault((args[0], bid), []).append(dict(r[2], attempt=att, slot=s))
        miss = [calls[n][0] for n in range(len(calls)) if n not in got]
        if miss:
            raise ReadStop("the reading: no result for board(s) %s of %d jobs (R151: every board ends with its result "
                           "or a stop)" % (miss, len(calls)))
        return res

    def read_boards(self, plan, calls):
        """q2cmp.read's board_reader and q2cmp.selftest's board_runner: the plan must be the one the workers hold"""
        if plan is not self.plan_ref:
            raise RuntimeError("ReadPool: q2cmp.read with a plan other than the test's")
        return self.map(calls)

    def close(self):
        for e in self.ex:
            e.shutdown(wait=True)
        self.ex = []


def disk_gate(T, seg, bid):
    """before each run (coordinator 11-16 22:18): free space under the output below the floor (driver.disk_floor_gb,
    10 GB unless a fixture plan names less) plus the next run's estimate stops the test (STOP.json). The estimate is
    the largest run dir an earlier run of this board and segment left, else 4 x its frozen inputs and the config
    template. -> the record kept in RUN.json"""
    floor = float(T.plan["driver"].get("disk_floor_gb", 10)) * 1e9
    est = T.disk_peak.get((seg["name"], bid))
    how = "the largest earlier run of this board and segment"
    if est is None:
        ins = sum(os.path.getsize(fz["path"]) for (sg, b, _), fz in T.frozen.items()
                  if sg == seg["name"] and b == bid and os.path.exists(fz["path"]))
        tpl = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(T.plan["driver"]["kicad_config"]["template"])
                  for f in fs)
        est, how = 4 * (ins + tpl), "4 x the frozen inputs and the config template (no earlier run)"
    free = shutil.disk_usage(T.out).free
    fx = T.plan["driver"].get("fixture_free_bytes_extension")
    if getattr(T, "in_extension", False) and fx is not None and T.plan.get("fixture"):
        free = fx                   # a fixture plan's test value of the free space read during the extension (R92)
    # Part 7: up to N runs are in flight at once, each may leave a run dir of the estimate's size: the gate asks for N
    # of them above the floor (N = 1: as before)
    n = T.par_n
    rec = {"free_bytes": free, "floor_bytes": int(floor), "estimate_bytes": int(est), "estimate_from": how,
           "runs_at_once": n}
    if free < floor + n * est:
        raise Stop("disk: %.2f GB free under %s, below the floor %.2f GB plus %sthe next run's estimate %.2f GB (%s; "
                   "coordinator 11-16 22:18)%s" % (
                       free / 1e9, T.out, floor / 1e9, "N = %d x " % n if n > 1 else "", est / 1e9, how,
                       "; during the 2.4.2 extension: the test stops, no board is left unextended or read without it "
                       "(MERGED:416 'it is not a choice'; R92)" if getattr(T, "in_extension", False) else ""))
    return rec


def listing_sha256(d):
    """box/kcfg.py's listing hash (JUDGE_MERGED 3.2; JUDGE_PACKS.md): sha256 over the sorted lines '<relative path, /
    separated> <sha256 of the file>' of every regular file under d, each followed by a newline -> (hash, files)"""
    lines = []
    for r, ds, fs in os.walk(d):
        ds.sort()
        for n in fs:
            p = os.path.join(r, n)
            if os.path.isfile(p) and not os.path.islink(p):
                lines.append("%s %s" % (os.path.relpath(p, d).replace(os.sep, "/"), sha_file(p)))
    return hashlib.sha256("".join(x + "\n" for x in sorted(lines)).encode("utf-8")).hexdigest(), len(lines)


def check_ids(plan):
    """Part 5 (final 2.0.4: 'The template and every item of JENV.json are the pinned environment's, except the KiCad
    program paths, which point at the recorder. The plan records both ids.'): before any run, the plan's template id is
    its template's listing hash, its JENV id is JENV.json's sha256 (box/jenv.py's environment id), and JENV.json pins
    that template, the plan's language (PC: the configured label; box: PCB_KICAD_LANG) and the real kicad-cli the
    recorder runs (sha256). JENV.json's other items are compared by JUDGE_MERGED 1.8 and 3.7's pre-flights. -> the
    record GATE.json and the read-out keep"""
    d = plan["driver"]
    kc, jv = d["kicad_config"], d["jenv"]
    lsha, n = listing_sha256(kc["template"])
    if lsha != kc["template_id"]:
        raise Stop("driver.kicad_config.template_id %s is not the template's listing hash %s (%s; box/kcfg.py; final "
                   "2.0.4)" % (kc["template_id"], lsha, kc["template"]))
    with open(jv["path"], "rb") as f:
        b = f.read()
    jid = hashlib.sha256(b).hexdigest()
    if jid != jv["id"]:
        raise Stop("the plan's JENV id %s is not the sha256 of %s, %s (box/jenv.py's environment id; final 2.0.4)" % (
            jv["id"], jv["path"], jid))
    try:
        J = json.loads(b.decode("utf-8"))
    except ValueError as e:
        raise Stop("%s is not JSON: %s" % (jv["path"], e))
    jt = (J.get("kicad_config_template") or {}).get("listing_sha256")
    if jt != lsha:
        raise Stop("JENV.json's kicad_config_template has listing hash %s, the plan's template %s: the template is not the "
                   "pinned environment's (final 2.0.4)" % (jt, lsha))
    lang = (J.get("language") or {}).get("configured" if PLATFORM == "pc" else "PCB_KICAD_LANG")
    if lang != d["kicad_lang"]:
        raise Stop("JENV.json's language %r is not the plan's kicad_lang %r (final 2.0.4)" % (lang, d["kicad_lang"]))
    cli = d["real_kicad"]["kicad-cli"][0]
    cs = sha_file(cli) if os.path.isfile(cli) else None
    if (J.get("kicad") or {}).get("cli_sha256") != cs:
        raise Stop("JENV.json's kicad.cli_sha256 %s is not that of the real kicad-cli the recorder runs, %s (%s; final "
                   "2.0.4)" % ((J.get("kicad") or {}).get("cli_sha256"), cs, cli))
    return {"template_id": lsha, "template_files": n, "jenv_id": jid, "jenv_path": os.path.abspath(jv["path"]),
            "compared": ["template_id = the template's listing hash", "jenv_id = JENV.json's sha256",
                         "JENV.json kicad_config_template.listing_sha256", "JENV.json language", "JENV.json kicad.cli_sha256"],
            "not_compared": "JENV.json's other items here: they are compared by JUDGE_MERGED 3.7's pre-flight (box/jenv.py "
                            "check) before the first run, PREFLIGHT.json (Part 6 F-07); the KiCad program paths point at "
                            "the recorder (2.0.4)"}


ON_DEMAND_CAP = 50        # 2.1.1: more old runs on demand only while the old need is below 50 (more_controls)


def planned_runs(plan):
    """Part 6 V10 (R92; final 2.0.5 with 2.4.2 :416 'The extension is made for every VOID board of every test, once ...
    it is not a choice'; coordinator 11-17 13:18, R85 withdrawn): the runs the plan's expected bytes count, but its
    spacer runs. Per board and segment: the old arm up to 2.1.1's on-demand cap (50 clean runs) and one extension (2.4.2,
    R81: 10 old in a KiCad segment, 2 without), and each new arm 3 and 3 more in the extension; plus one traced run per
    changed hunk (2.1.4). Every board counts its extension, since any board may read VOID. Replacements of runs that are
    not clean are not counted (2.5.3's caps; R77's count is withdrawn). -> {"per_board_segment", "traced", "least"}"""
    struck = q2plan.struck_out(plan)
    n = 0
    for seg in plan["segments"]:
        if seg.get("skip"):
            continue
        boards = [b["id"] for b in plan["boards"] if (b["id"], seg["name"]) not in struck]
        arms = [a for a in plan["arms"] if a["name"] != "old" and (a.get("segments") is None or seg["name"] in a["segments"])]
        n += len(boards) * (ON_DEMAND_CAP + (10 if seg["kicad"] else 2) + 6 * len(arms))
    t = len(plan.get("changed_hunks") or [])
    return {"per_board_segment": n, "traced": t, "least": n + t}


def fs_reading(T):
    """Part 9 item 1 (RULES_GAPS 11-17 20:41; R120): the file system under the output (the store's folder,
    <out>/store, is on it): its allocation unit and its free inodes. POSIX: statvfs f_frsize (f_bsize when 0), f_favail
    and f_files (f_files 0: the file system counts no inodes, not checked); Windows: the cluster (GetDiskFreeSpaceW:
    sectors per cluster x bytes per sector) and no inode table (not checked). An unreadable unit is 4096. A fixture
    plan's driver.fixture_fs stands in. -> {"unit", "how", "free_inodes", "total_inodes", "inodes_how"}"""
    fx = T.plan["driver"].get("fixture_fs") if T.fixture_run else None
    if fx:
        return {"unit": fx["frsize"], "how": "driver.fixture_fs (a fixture plan's)", "free_inodes": fx["free_inodes"],
                "total_inodes": None, "inodes_how": "driver.fixture_fs (a fixture plan's)"}
    d = os.path.abspath(T.out)
    r = {"unit": 4096, "how": None, "free_inodes": None, "total_inodes": None, "inodes_how": None}
    if hasattr(os, "statvfs"):
        try:
            v = os.statvfs(d)
        except OSError as e:
            r.update(how="statvfs unreadable (%s): 4096" % e, inodes_how="statvfs unreadable: not checked")
            return r
        if v.f_frsize or v.f_bsize:
            r.update(unit=int(v.f_frsize or v.f_bsize), how="statvfs f_frsize %d, f_bsize %d" % (v.f_frsize, v.f_bsize))
        else:
            r["how"] = "statvfs gives no unit: 4096"
        if v.f_files:
            r.update(free_inodes=int(v.f_favail), total_inodes=int(v.f_files), inodes_how="statvfs f_favail, f_files")
        else:
            r["inodes_how"] = "statvfs f_files 0 (the file system counts no inodes): not checked"
        return r
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    vol = ctypes.create_unicode_buffer(1024)
    spc, bps, fc, tc = (wintypes.DWORD() for _ in range(4))
    if k32.GetVolumePathNameW(d, vol, 1024) and k32.GetDiskFreeSpaceW(vol.value, ctypes.byref(spc), ctypes.byref(bps),
                                                                         ctypes.byref(fc), ctypes.byref(tc)) \
            and spc.value * bps.value > 0:
        r.update(unit=spc.value * bps.value, how="GetDiskFreeSpaceW(%s): %d sectors per cluster x %d bytes" % (
            vol.value, spc.value, bps.value))
    else:
        r["how"] = "GetDiskFreeSpaceW unreadable (error %d): 4096" % k32.GetLastError()
    r["inodes_how"] = "Windows: no fixed inode table, not checked"
    return r


def run_on_disk(d, unit):
    """R120: a run folder's bytes on disk, each file rounded up to the allocation unit (at least one unit), and its
    files -> (bytes, files)"""
    b = n = 0
    for root, _dirs, fs in os.walk(d):
        for f in fs:
            sz = os.path.getsize(os.path.join(root, f))
            b += max(1, -(-sz // unit)) * unit
            n += 1
    return b, n


def eb_kinds(T, eb):
    """R119 (the director 19:2x through the coordinator, Part 8; 2.0.5's 1.5 x margin is real only when the estimate
    takes the low end): per kind of file in files, its compression ratio is the LOWEST raw / stored of its samples
    (compression[kind].samples, measured on stored real outputs with gzip -6 as the store), not an average and not a
    round figure; a kind with no sample counts uncompressed (ratio 1). The plan states each kind's ratio, which must be
    that lowest (to 3 decimals); a sample file that is on this machine is measured again and must give the plan's raw
    and stored sizes. MED (RULES_GAPS 11-18 01:15, second row, with 11-17 22:15): the MEDIAN of the samples' ratios
    replaces the lowest. R120 (Part 9): each file's expected stored size is ceil(raw / ratio) rounded up to the
    allocation unit eb["alloc_unit"] (at least one unit: a blob is never empty, gzip's header alone is 20 bytes).
    -> {"kinds", "files", "files_bytes", "unused_kinds"}"""
    import gzip
    import math
    import statistics
    comp = eb["compression"]
    unit = eb["alloc_unit"]
    raw_by_kind = collections.OrderedDict()
    for fe in eb["files"]:
        raw_by_kind[fe["kind"]] = raw_by_kind.get(fe["kind"], 0) + fe["raw_bytes"] * fe["count"]
    kinds = {}
    for k, raw in sorted(raw_by_kind.items()):
        c = comp.get(k) or {}
        rows = []
        for s in c.get("samples") or []:
            row = {"file": s["file"], "raw_bytes": s["raw_bytes"], "stored_bytes": s["stored_bytes"],
                   "ratio": s["raw_bytes"] / float(s["stored_bytes"]), "checked": False}
            if os.path.isfile(s["file"]):
                with open(s["file"], "rb") as f:
                    data = f.read()
                got = (len(data), len(gzip.compress(data, compresslevel=GZ_LEVEL, mtime=0)))
                if got != (s["raw_bytes"], s["stored_bytes"]):
                    raise Stop("driver.expected_bytes.compression[%r] sample %s: on this machine it is %d bytes raw and "
                               "%d stored (gzip -%d, as the store), the plan says %d and %d (R119)" % (
                                   k, s["file"], got[0], got[1], GZ_LEVEL, s["raw_bytes"], s["stored_bytes"]))
                row["checked"] = True
            rows.append(row)
        low = min(rows, key=lambda r_: r_["ratio"]) if rows else None
        # MED (RULES_GAPS 11-18 01:15, second row, with 11-17 22:15; the director 01:0x): the MEDIAN of the samples'
        # ratios (of an even count, the mean of the middle two), not the lowest; no sample: 1
        ratio = statistics.median([r_["ratio"] for r_ in rows]) if rows else 1.0
        stated = c.get("ratio", 1.0 if not rows else None)
        if stated is None or abs(stated - ratio) > 0.0005:
            raise Stop("driver.expected_bytes.compression[%r].ratio %s is not the median ratio measured on its %d "
                       "samples, %.3f (MED, RULES_GAPS 11-18 01:15: the median of the samples' ratios, not the lowest, "
                       "an average or a round figure; no sample: 1)" % (k, stated, len(rows), ratio))
        kinds[k] = {"raw_bytes": raw, "ratio": round(ratio, 4), "ratio_exact": ratio, "stored_bytes": 0,
                    "on_disk_bytes": 0, "files": 0, "n_samples": len(rows), "estimator": "median",
                    "lowest": low["file"] if low else None,
                    "samples": [dict(r_, ratio=round(r_["ratio"], 4)) for r_ in rows]}
    files, total = [], 0
    for fe in eb["files"]:
        kv = kinds[fe["kind"]]
        stored = int(math.ceil(fe["raw_bytes"] / kv["ratio_exact"]))
        on_disk = max(1, -(-stored // unit)) * unit
        files.append({"kind": fe["kind"], "raw_bytes": fe["raw_bytes"], "count": fe["count"], "ratio": kv["ratio"],
                      "stored_bytes": stored, "on_disk_bytes": on_disk, "total_bytes": on_disk * fe["count"]})
        kv["stored_bytes"] += stored * fe["count"]
        kv["on_disk_bytes"] += on_disk * fe["count"]
        kv["files"] += fe["count"]
        total += on_disk * fe["count"]
    for k, v in sorted(kinds.items()):
        v.pop("ratio_exact")
        T.log("expected bytes, kind %s: %d files, %d raw, ratio %s (%s), %d stored, %d on disk at the allocation unit "
              "%d; samples: %s" % (
                  k, v["files"], v["raw_bytes"], v["ratio"], "the median of %d" % v["n_samples"] if v["n_samples"]
                  else "no sample: 1", v["stored_bytes"], v["on_disk_bytes"], unit,
                  "; ".join("%s %d -> %d (%s%s)" % (s["file"], s["raw_bytes"], s["stored_bytes"], s["ratio"],
                                                    ", measured again" if s["checked"] else "")
                            for s in v["samples"]) or "none"))
    for fe in files:
        T.log("expected bytes, files %s: %d x %d raw, %d stored, %d on disk each: %d" % (
            fe["kind"], fe["count"], fe["raw_bytes"], fe["stored_bytes"], fe["on_disk_bytes"], fe["total_bytes"]))
    return {"kinds": kinds, "files": files, "files_bytes": total, "unused_kinds": sorted(set(comp) - set(kinds))}


KEPT_RAW_KINDS = ("frozen_input", "selftest_copy")


def eb_kept_raw(T, eb, unit):
    """Parts 8-10 check E1 (the coordinator 11-18 00:1x; MERGED:243, RULES_GAPS 11-17 20:41: bytes on disk count):
    what the driver itself keeps raw on disk outside the store. Every frozen input with a path (freeze_inputs copies it
    to <out>/frozen/<segment>/<board>/<name>, kept in place by keep_run(remove=False)) is counted here: its size
    rounded up to the allocation unit, once per board it applies to ("*": every board of the plan), in every segment
    not skipped. An input taken from an earlier segment's run is not on disk before the runs: the plan's files name
    the kind frozen_input, at least one file per such input and board; and the 2.4.5 self-test copies (<out>/selftest,
    kept in place) the kind selftest_copy, at least one file per planted change. Both kinds are kept raw, so they
    count at ratio 1: a compression entry for either is refused. Their blobs in the store are the plan's files as any
    stored file. -> (the frozen record, the self-test copies record)"""
    boards = [b["id"] for b in T.plan.get("boards") or []]
    fb = ff = n_from = 0
    for s in T.plan.get("segments") or []:
        if s.get("skip"):
            continue
        for inp in s.get("inputs") or []:
            nb = len(boards) if inp.get("board") == "*" else (1 if inp.get("board") in boards else 0)
            if not nb:
                continue
            if "from" in inp:
                n_from += nb
                continue
            try:
                sz = os.path.getsize(inp["path"])
            except (OSError, KeyError, TypeError):
                continue                # freeze_inputs stops on it before its segment's runs
            fb += max(1, -(-sz // unit)) * unit * nb
            ff += nb
    named = collections.Counter()
    for fe in eb["files"]:
        named[fe["kind"]] += fe["count"]
    for k in KEPT_RAW_KINDS:
        if k in eb["compression"]:
            raise Stop("driver.expected_bytes.compression[%r]: the frozen inputs and the self-test copies are kept raw on "
                       "disk (<out>/frozen and <out>/selftest, kept in place), so the kinds frozen_input and "
                       "selftest_copy count at ratio 1: no compression entry (Parts 8-10 check E1)" % k)
    n_pl = len(T.plan.get("planted") or [])
    if named["frozen_input"] < n_from:
        raise Stop("driver.expected_bytes.files names %d file(s) of the kind frozen_input; the plan takes %d input(s) "
                   "from an earlier segment's run (per board), each frozen raw under <out>/frozen before its segment "
                   "runs: at least one file each (Parts 8-10 check E1)" % (named["frozen_input"], n_from))
    if named["selftest_copy"] < n_pl:
        raise Stop("driver.expected_bytes.files names %d file(s) of the kind selftest_copy; the plan plants %d "
                   "change(s), each a copy kept raw under <out>/selftest (2.4.5): at least one file each (Parts 8-10 "
                   "check E1)" % (named["selftest_copy"], n_pl))
    fz = {"bytes": fb, "files": ff, "inputs": ff, "from_inputs": n_from, "from_named": named["frozen_input"],
          "how": "Parts 8-10 check E1: each frozen input with a path, its size rounded up to the allocation unit %d, "
                 "once per board; inputs taken from a run are the plan's files of the kind frozen_input" % unit}
    st = {"planted": n_pl, "named": named["selftest_copy"],
          "how": "Parts 8-10 check E1: the 2.4.5 self-test copies, the plan's files of the kind selftest_copy"}
    T.log("expected bytes, kept raw outside the store (E1): %d frozen input(s) with a path, %d bytes on disk in %d files "
          "at the unit %d; %d taken from an earlier segment's run (files name frozen_input %d); %d planted change(s) "
          "(files name selftest_copy %d)" % (ff, fb, ff, unit, n_from, named["frozen_input"], n_pl,
                                             named["selftest_copy"]))
    return fz, st


def expected_bytes_gate(T):
    """Part 4 V10, Part 6 V10 (final 2.0.5: 'before the first run the plan states the expected bytes and the free
    space, and the driver refuses to start below 1.5 times that'; 2.4.2 :416; R92): driver.expected_bytes {bytes,
    free_bytes, runs, spacer_runs, how, estimate, files, compression, alloc_unit, inflight_run}: the bytes of `runs`
    runs, which count per
    board and segment the old arm's on-demand cap and one extension and each new arm's 3 + 3 (planned_runs), 2.1.4's
    traced runs and spacer_runs of 2.5.3's spacer runs; the part scaled by board size named in estimate. R119 (Part 8):
    each kind's measured compression ratio, the median since MED (eb_kinds). R120 (Part 9 item 1, RULES_GAPS 11-17
    20:41: the margin guards disk space, so bytes on disk count): files [{kind, raw_bytes, count}], each file's
    ceil(raw / ratio) rounded up to the allocation unit alloc_unit (the plan's, from statvfs f_frsize of the store's folder at plan time, 4096 when
    unreadable; refused below the unit read now, fs_reading); plus inflight_run {bytes, files, from}, the largest
    measured run not yet kept, x (N + 2W) (N runs at once, 2W runs waiting for or in the W worker processes); bytes is
    at least the sum. Parts 8-10 check E1: plus what the driver keeps raw outside the store (eb_kept_raw: the frozen
    inputs with a path, counted here; those taken from a run and the self-test copies, the plan's files). Free inodes
    below 1.5 x the expected files (the files' count, the frozen inputs counted here and the in-flight files x (N + 2W))
    are refused too. The plan's free space and the free space read now under the output must both be at least 1.5 x
    bytes. -> the record GATE.json keeps"""
    eb = T.plan["driver"].get("expected_bytes")
    if isinstance(eb, dict) and "raw_by_kind" in eb:
        raise Stop("driver.expected_bytes.raw_by_kind (Part 8's shape, raw bytes per kind with no file sizes) is replaced "
                   "by files [{kind, raw_bytes, count}]: each file is rounded up to the allocation unit (R120)")
    ok_int = lambda x: isinstance(x, int) and not isinstance(x, bool) and x > 0        # noqa: E731
    ok_n0 = lambda x: isinstance(x, int) and not isinstance(x, bool) and x >= 0        # noqa: E731
    ok_comp = lambda c: isinstance(c, dict) and all(                                    # noqa: E731
        isinstance(v, dict) and isinstance(v.get("samples", []), list)
        and (not v.get("samples") or (isinstance(v.get("ratio"), (int, float)) and not isinstance(v["ratio"], bool)))
        and all(isinstance(s, dict) and isinstance(s.get("file"), str) and ok_int(s.get("raw_bytes"))
                and ok_int(s.get("stored_bytes")) for s in v.get("samples", []))
        for v in c.values())
    if not isinstance(eb, dict) or not all(ok_int(eb.get(k)) for k in ("bytes", "free_bytes", "runs")) \
            or not ok_n0(eb.get("spacer_runs")) \
            or not all(isinstance(eb.get(k), str) and eb[k].strip() for k in ("how", "estimate")) \
            or not isinstance(eb.get("files"), list) or not eb["files"] \
            or not all(isinstance(fe, dict) and set(fe) == {"kind", "raw_bytes", "count"} and isinstance(fe["kind"], str)
                       and fe["kind"] and ok_n0(fe["raw_bytes"]) and ok_int(fe["count"]) for fe in eb["files"]) \
            or not ok_int(eb.get("alloc_unit")) \
            or not (isinstance(eb.get("inflight_run"), dict) and ok_int(eb["inflight_run"].get("bytes"))
                    and ok_int(eb["inflight_run"].get("files")) and isinstance(eb["inflight_run"].get("from"), str)
                    and eb["inflight_run"]["from"].strip()) \
            or not ok_comp(eb.get("compression")):
        raise Stop("driver.expected_bytes: {bytes, free_bytes, runs, spacer_runs, how, estimate, files, compression, "
                   "alloc_unit, inflight_run}: the bytes the runs would keep, the free space when the plan was made, "
                   "the runs (per board and segment 2.1.1's on-demand cap and one 2.4.2 extension, 2.1.4's traced runs "
                   "and spacer_runs of 2.5.3's spacer runs, 0 or more), how the bytes were counted, and which part "
                   "scales with board size (an estimate); final 2.0.5, 2.4.2. R119: compression {kind: {ratio, samples: "
                   "[{file, raw_bytes, stored_bytes}]}} (no sample: ratio 1). R120: files [{kind, raw_bytes, count}], "
                   "alloc_unit (bytes), inflight_run {bytes, files, from} (the largest measured run not yet kept)")
    br = planned_runs(T.plan)
    least = br["least"] + eb["spacer_runs"]
    fsr = fs_reading(T)
    unit = eb["alloc_unit"]
    T.log("expected bytes: allocation unit %d (the plan's); read under the output: %d (%s)" % (unit, fsr["unit"],
                                                                                              fsr["how"]))
    if unit < fsr["unit"]:
        raise Stop("driver.expected_bytes.alloc_unit %d is below the allocation unit read under the output, %d (%s): "
                   "each small file would count too little (R120)" % (unit, fsr["unit"], fsr["how"]))
    ek = eb_kinds(T, eb)
    fz, stc = eb_kept_raw(T, eb, unit)
    W = T.workers["n"] if isinstance(T.workers, dict) else 1
    N = T.par_n
    ir = eb["inflight_run"]
    times = N + 2 * W
    infl = {"bytes": ir["bytes"], "files": ir["files"], "from": ir["from"], "n": N, "w": W, "times": times,
            "bytes_total": ir["bytes"] * times, "files_total": ir["files"] * times, "measured_again": None}
    if os.path.isdir(ir["from"]):
        mb, mf = run_on_disk(ir["from"], unit)
        infl["measured_again"] = {"bytes": mb, "files": mf}
        if ir["bytes"] < mb or ir["files"] < mf:
            raise Stop("driver.expected_bytes.inflight_run: %s is on this machine, %d bytes on disk at the unit %d in %d "
                       "files; the plan says %d bytes, %d files (R120)" % (ir["from"], mb, unit, mf, ir["bytes"],
                                                                           ir["files"]))
    computed = ek["files_bytes"] + fz["bytes"] + infl["bytes_total"]
    exp_files = sum(fe["count"] for fe in eb["files"]) + fz["files"] + infl["files_total"]
    need_inodes = -(-3 * exp_files // 2)
    T.log("expected bytes, in flight: the largest run not yet kept, %d bytes on disk in %d files (%s), x (N %d + 2 x W "
          "%d) = %d: %d bytes, %d files" % (ir["bytes"], ir["files"], ir["from"], N, W, times, infl["bytes_total"],
                                           infl["files_total"]))
    T.log("expected bytes: %d (the files %d + the frozen inputs kept raw %d + in flight %d), %d files; inodes: %s free, "
          "%d needed (1.5 x; %s)" % (computed, ek["files_bytes"], fz["bytes"], infl["bytes_total"], exp_files,
                                     fsr["free_inodes"], need_inodes, fsr["inodes_how"]))
    free = shutil.disk_usage(T.out).free
    rec = {"plan": eb, "runs_per_board_segment": br["per_board_segment"], "runs_traced": br["traced"],
           "runs_least": least, "free_bytes_now": free, "need_free_bytes": int(1.5 * eb["bytes"]), "ok": False,
           "kinds": ek["kinds"], "unused_kinds": ek["unused_kinds"], "alloc_unit": unit,
           "alloc_unit_read": {"unit": fsr["unit"], "how": fsr["how"]}, "files": ek["files"],
           "files_bytes": ek["files_bytes"], "frozen": fz, "selftest_copies": stc, "inflight": infl,
           "computed_bytes": computed, "expected_files": exp_files,
           "inodes": {"free": fsr["free_inodes"], "total": fsr["total_inodes"], "need": need_inodes,
                      "checked": fsr["free_inodes"] is not None, "how": fsr["inodes_how"]},
           "rule": "per board and segment: old up to the on-demand cap %d plus one extension (10 old, 2 without "
                   "KiCad), 3 + 3 per new arm (MERGED:416: every board's extension counts); traced runs; spacer runs. "
                   "R119 (MED), R120: bytes >= the sum over files of ceil(raw / the kind's median measured ratio; no "
                   "sample: 1) rounded up to the allocation unit, plus the largest run not yet kept x (N + 2W); free inodes >= "
                   "1.5 x the expected files. Parts 8-10 check E1: plus the frozen inputs with a path kept raw, each "
                   "rounded up to the unit once per board; inputs taken from a run (frozen_input) and the self-test "
                   "copies (selftest_copy) are kinds of the plan's files, kept raw" % ON_DEMAND_CAP}
    if eb["bytes"] < ek["files_bytes"]:
        raise Stop("driver.expected_bytes.bytes %d is below %d, each file's raw size over its kind's median measured "
                   "compression ratio (no sample: 1), rounded up to the allocation unit %d: %s (R119 as MED reads it, "
                   "R120)" % (
                       eb["bytes"], ek["files_bytes"], unit, "; ".join(
                           "%s %d x %d raw / %s -> %d on disk" % (fe["kind"], fe["count"], fe["raw_bytes"], fe["ratio"],
                                                                 fe["on_disk_bytes"]) for fe in ek["files"])))
    if eb["bytes"] < ek["files_bytes"] + fz["bytes"]:
        raise Stop("driver.expected_bytes.bytes %d is below %d: the files' %d plus the frozen inputs the driver keeps "
                   "raw under <out>/frozen, %d bytes on disk in %d files (each input with a path rounded up to the "
                   "allocation unit %d, once per board; Parts 8-10 check E1)" % (
                       eb["bytes"], ek["files_bytes"] + fz["bytes"], ek["files_bytes"], fz["bytes"], fz["files"], unit))
    if eb["bytes"] < computed:
        raise Stop("driver.expected_bytes.bytes %d is below %d: the files' %d, the frozen inputs kept raw %d (Parts 8-10 "
                   "check E1) and the largest run not yet kept in flight, %d bytes x (N %d + 2 x W %d) = %d (R120)" % (
                       eb["bytes"], computed, ek["files_bytes"], fz["bytes"], ir["bytes"], N, W, infl["bytes_total"]))
    if fsr["free_inodes"] is not None and fsr["free_inodes"] < 1.5 * exp_files:
        raise Stop("%d free inodes under the output, below 1.5 x the %d expected files (%d): the driver does not "
                   "start (R120)" % (fsr["free_inodes"], exp_files, need_inodes))
    if eb["runs"] < least:
        raise Stop("driver.expected_bytes.runs %d is below %d: per board and segment 2.1.1's on-demand cap (%d old), "
                   "one extension (2.4.2, MERGED:416 'it is not a choice': 10 old, 2 without KiCad) and 3 + 3 per new "
                   "arm, %d in all; plus %d traced runs (2.1.4) and the plan's %d spacer runs (2.5.3) (final 2.0.5)" % (
                       eb["runs"], least, ON_DEMAND_CAP, br["per_board_segment"], br["traced"], eb["spacer_runs"]))
    if eb["free_bytes"] < 1.5 * eb["bytes"]:
        raise Stop("the plan states %d bytes free, below 1.5 x its expected bytes %d (final 2.0.5)" % (
            eb["free_bytes"], eb["bytes"]))
    if free < 1.5 * eb["bytes"]:
        raise Stop("%d bytes free under %s, below 1.5 x the plan's expected bytes %d: the driver does not start (final "
                   "2.0.5)" % (free, T.out, eb["bytes"]))
    rec["ok"] = True
    return rec


def freeze_inputs(T, seg, bid):
    """2.0.2: byte copies of a segment's inputs for one board, checked by sha256"""
    d = os.path.join(T.out, "frozen", seg["name"], bid)
    os.makedirs(d, exist_ok=True)
    rows = []
    for inp in seg.get("inputs") or []:
        if inp["board"] not in (bid, "*"):
            continue
        dst = os.path.join(d, inp["name"])
        if "from" in inp:
            src_seg, f = inp["from"]["segment"], inp["from"]["file"]
            bdir = os.path.join(T.out, "runs", src_seg, bid)
            runs = q2cmp.load_runs(bdir) if os.path.isdir(os.path.join(bdir, "runs")) else []
            ctx = q2cmp.Ctx(T.plan, T.seg[src_seg])
            first = None
            for r in runs:
                if r.arm != "old":
                    continue
                q2cmp.classify(r, ctx, T.arms["old"])
                if r.status == "clean":
                    first = r
                    break
            if first is None or f not in first.files:
                raise Stop("%s %s: no clean old run of %s with %s to freeze %s from" % (seg["name"], bid, src_seg, f, inp["name"]))
            # Part 8 item 1: the source is a kept file, read from its blob (gunzipped, its sha256 checked); the frozen
            # copy and the runs' copies of it stay writable, as the copies of every other input are
            with open(dst, "wb") as fo:
                fo.write(first.read(first.files[f]))
            os.chmod(dst, stat.S_IREAD | stat.S_IWRITE)
            s = sha_file(dst)
            src = {"run": os.path.relpath(first.dir, T.out).replace(os.sep, "/"), "file": f}
        else:
            if not os.path.isfile(inp["path"]):
                raise Stop("%s %s: input %s missing: %s" % (seg["name"], bid, inp["name"], inp["path"]))
            shutil.copy2(inp["path"], dst)
            s = sha_file(dst)
            if s != inp["sha256"]:
                raise Stop("%s %s: input %s has sha256 %s, the plan names %s" % (seg["name"], bid, inp["name"], s, inp["sha256"]))
            src = {"path": inp["path"]}
        T.frozen[(seg["name"], bid, inp["name"])] = {"path": dst, "sha256": s, "source": src, "to": inp.get("to")}
        rows.append({"segment": seg["name"], "board": bid, "name": inp["name"], "path": dst, "sha256": s, "source": src,
                     "to": inp.get("to")})
    fz = jload(os.path.join(T.out, "FROZEN.json"), []) or []
    jdump(os.path.join(T.out, "FROZEN.json"), fz + rows)


def descendants(pid):
    out = []
    try:
        for tid in os.listdir("/proc/%d/task" % pid):
            with open("/proc/%d/task/%s/children" % (pid, tid)) as f:
                for c in f.read().split():
                    out.append(int(c))
                    out.extend(descendants(int(c)))
    except OSError:
        pass
    return out


# a run's process tree (2.0.4: its own process tree; runs of one board never overlap; P2 check P7, P23)

class WinJob:
    """Windows: the run's whole process tree in one job object. The run's main process is created suspended, put in
    the job and then resumed, so every process it starts is in the job; the job lets none break away and is killed
    when the driver ends (JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE). The driver lists its live processes and ends them at
    once (TerminateJobObject)"""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.c, self.w = ctypes, wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p)
        k.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        k.QueryInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                                ctypes.c_void_p)
        k.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        k.TerminateJobObject.argtypes = (wintypes.HANDLE, ctypes.c_uint)
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.k = k
        self.h = k.CreateJobObjectW(None, None)
        if not self.h:
            raise Stop("CreateJobObject failed (%d)" % ctypes.get_last_error())

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Ext(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]
        info = Ext()
        info.Basic.LimitFlags = 0x2000          # KILL_ON_JOB_CLOSE; no BREAKAWAY_OK: no process leaves the job
        if not k.SetInformationJobObject(self.h, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise Stop("SetInformationJobObject failed (%d)" % ctypes.get_last_error())

    def assign(self, handle):
        if not self.k.AssignProcessToJobObject(self.h, handle):
            raise Stop("AssignProcessToJobObject failed (%d)" % self.c.get_last_error())

    def pids(self):
        c, w = self.c, self.w
        n = 64
        while True:
            class Lst(c.Structure):
                _fields_ = [("Assigned", w.DWORD), ("InList", w.DWORD), ("Ids", c.c_size_t * n)]
            lst = Lst()
            ok = self.k.QueryInformationJobObject(self.h, 3, c.byref(lst), c.sizeof(lst), None)
            if ok and lst.Assigned <= n:
                return [int(lst.Ids[i]) for i in range(lst.InList)]
            if not ok and c.get_last_error() != 234:            # ERROR_MORE_DATA
                raise Stop("QueryInformationJobObject failed (%d)" % c.get_last_error())
            n *= 4

    def cpu_100ns(self):
        """Part 8 item 4: the processor time of every process the job has held, live or ended (and of the jobs nested
        in it, whose processes are its own too): JOBOBJECT_BASIC_ACCOUNTING_INFORMATION TotalUserTime +
        TotalKernelTime, in 100 ns"""
        c, w = self.c, self.w

        class Acct(c.Structure):
            _fields_ = [("TotalUserTime", c.c_int64), ("TotalKernelTime", c.c_int64),
                        ("ThisPeriodTotalUserTime", c.c_int64), ("ThisPeriodTotalKernelTime", c.c_int64),
                        ("TotalPageFaultCount", w.DWORD), ("TotalProcesses", w.DWORD), ("ActiveProcesses", w.DWORD),
                        ("TotalTerminatedProcesses", w.DWORD)]
        a = Acct()
        if not self.k.QueryInformationJobObject(self.h, 1, c.byref(a), c.sizeof(a), None):
            raise Stop("QueryInformationJobObject (accounting) failed (%d)" % c.get_last_error())
        return int(a.TotalUserTime) + int(a.TotalKernelTime)

    def terminate(self):
        self.k.TerminateJobObject(self.h, 1)

    def close(self):
        if self.h:
            self.k.CloseHandle(self.h)
            self.h = None


def _job_pids(job):
    """the live processes of a run's job, or none when the job is already closed or cannot be read"""
    try:
        return job.pids() if job.h else []
    except Stop:
        return []


def resume(p):
    """the run's main process, created suspended and put in its job, starts"""
    import ctypes
    nt = ctypes.WinDLL("ntdll")
    nt.NtResumeProcess.argtypes = (ctypes.c_void_p,)
    st = nt.NtResumeProcess(ctypes.c_void_p(int(p._handle)))
    if st != 0:
        raise Stop("NtResumeProcess failed (0x%x)" % (st & 0xFFFFFFFF))


def set_subreaper():
    """POSIX: the driver adopts every process a run leaves (PR_SET_CHILD_SUBREAPER), a new session included, so the
    rest of a run's tree stays findable among the driver's own descendants"""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0) != 0:
        raise Stop("PR_SET_CHILD_SUBREAPER failed (errno %d; P2 check P7)" % ctypes.get_errno())


def _proc_stat(pid):
    """POSIX: (state, session id, start time) of a process from /proc/<pid>/stat (fields 3, 6 and 22; the start time in
    clock ticks after boot, which tells a pid given again from its first owner), or None"""
    try:
        with open("/proc/%d/stat" % pid) as f:
            x = f.read().rsplit(")", 1)[1].split()
        return x[0], int(x[3]), int(x[19])
    except (OSError, IndexError, ValueError):
        return None


def _proc_starttime(pid):
    st = _proc_stat(pid)
    return st[2] if st else None


def posix_kill_same(pid, starttime):
    """Part 10 B2 (RULES_GAPS 11-17 20:46, 16:49): SIGKILL to pid only when it is still the process listed, its start
    time unchanged (a pid that ended and was given to another process since is left alone). -> sent or not"""
    if starttime is None or _proc_starttime(pid) != starttime:
        return False
    try:
        os.kill(pid, signal.SIGKILL)
        return True
    except OSError:
        return False


def posix_left(T, sid, with_start=False):
    """POSIX: the processes of the run whose session is sid (start_new_session: the run's main pid) still alive among
    the driver's descendants (set_subreaper keeps what a run leaves there). Part 7: runs of several boards are in
    flight at once, so a run's processes are those of its own session; a descendant in a session of none of the runs in
    flight and not the driver's (a process that left its run's session) is taken as this run's (the strict side). Ended
    processes are reaped first, only zombies outside the driver's own session and not a run's main process (each
    run's Popen waits for its own; the driver's helpers, in its own session, are waited for by subprocess). Part 10 B2:
    a process that started before the run's main process is not the run's (a pid given again, or another run's that
    left its session earlier); with_start: [(pid, start time)], for posix_kill_same"""
    me = os.getsid(0)
    with T.lk:
        flying = set(v for v in T.jobs.values() if isinstance(v, int))
        t0 = T.job_start.get(sid)
    for c in descendants(os.getpid()):
        st = _proc_stat(c)
        if st and st[0] == "Z" and st[1] != me and c not in flying:
            try:
                os.waitpid(c, os.WNOHANG)
            except ChildProcessError:
                pass
    out = []
    for c in descendants(os.getpid()):
        st = _proc_stat(c)
        if not st or st[0] == "Z":
            continue
        if st[1] == sid or (st[1] != me and st[1] not in flying):
            if t0 is not None and st[2] < t0:
                continue                # Part 10 B2: older than the run: not the run's
            out.append((c, st[2]) if with_start else c)
    return out


def image_of(pid):
    """a process's program file, or None"""
    if not IS_WIN:
        try:
            return os.readlink("/proc/%d/exe" % pid)
        except OSError:
            return None
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD))
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    h = k.OpenProcess(0x1000, False, int(pid))              # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(32768)
        n = wintypes.DWORD(32768)
        return buf.value if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else None
    finally:
        k.CloseHandle(h)


def kill_run(T, job, p):
    """the driver ends the run's whole tree: its job (Windows), or every process of it (POSIX)"""
    if T.test_nokill:
        # P2 check P23's fixture: a kill that did not take (honoured for a fixture plan run with --fixture only)
        T.log("test hook Q2DRIVE_TEST_NOKILL: the kill is left out")
        return
    if IS_WIN:
        job.terminate()
    else:
        # Part 7: this run's processes only (its session); Part 10 B2: each still the process listed (its start time)
        for c, t in reversed(posix_left(T, p.pid, with_start=True)):
            posix_kill_same(c, t)
        try:
            p.kill()                    # Popen's own child, not reaped yet: its pid cannot have been given again
        except OSError:
            pass


def halt_flight(T, e):
    """Part 10 A4 (JUDGE_MERGED 3.4 :246 'a difference stops further KiCad starts'; RULES_GAPS 11-17 20:46: that covers
    the runs already in flight): the first stop is set under T.lk (by the run thread that meets it, before its error is
    queued, or by the main thread), and every run in flight is ended at once by the driver, under T.lk (its job; POSIX:
    its session's processes, each by its start time, and its main process). Each such run is then kept, marked
    ended_by_stop (run_one). Idempotent"""
    with T.lk:
        if T.stop_flag is None:
            T.stop_flag = e
        for s_, h in list(T.jobs.items()):
            if s_ in T.halted:
                continue
            T.halted.add(s_)
            if T.test_nokill:
                continue
            try:
                if IS_WIN:
                    h.terminate()
                else:
                    for c, t in reversed(posix_left(T, h, with_start=True)):
                        posix_kill_same(c, t)
                    posix_kill_same(h, T.job_start.get(h))
            except Exception as x:  # noqa: BLE001  (the run's own end_tree still waits for its tree, bounded)
                T.log("stop: ending the run of start %s failed: %r" % (s_, x))
            T.log("stop: the run of start %s in flight is ended by the driver (Part 10 A4)" % s_)


def end_tree(T, job, p, killed):
    """P2 check P7 (2.0.4): the run's whole tree has ended before its dir is renamed and the next run of the board
    starts at the same path. After the main process ends the rest of the tree gets driver.tree_wait_s (default 30)
    to end by itself; what is left then is ended by the driver and the run's tree is recorded as not ended (the
    comparator: a set-up failure). After any end by the driver the tree must be gone within driver.kill_wait_s
    (default 60), else the test stops. -> RUN.json tree"""
    d = T.plan["driver"]
    left_fn = job.pids if IS_WIN else (lambda: posix_left(T, p.pid))
    t0 = time.time()
    left = left_fn()
    while left and not killed and time.time() - t0 < d.get("tree_wait_s", 30):
        time.sleep(0.1)
        left = left_fn()
    rec = {"how": "job" if IS_WIN else "subreaper", "waited_s": round(time.time() - t0, 2), "ended": not left,
           "left": [{"pid": x, "image": image_of(x)} for x in left]}
    if left:
        if not killed:
            T.log("the run's tree did not end in %s s after its main process: ending %s" % (d.get("tree_wait_s", 30),
                                                                                        rec["left"]))
            kill_run(T, job, p)
        t1 = time.time()
        while left_fn() and time.time() - t1 < d.get("kill_wait_s", 60):
            time.sleep(0.1)
        still = left_fn()
        if still:
            raise Stop("the run's process tree did not end %s s after the driver ended it: %s (P2 check P7, P23)" % (
                d.get("kill_wait_s", 60), [{"pid": x, "image": image_of(x)} for x in still]))
    return rec


def own_pids():
    """P2 check P19 (rule 6: 'a process outside our own run' is foreign): our own processes are the driver and, only
    when it runs from a venv (sys.prefix is not sys.base_prefix) and its parent's program is that venv's python (the
    venv's launcher on Windows, which starts the driver and nothing else), that launcher. Any other parent (a shell,
    whose other children would then be exempt from rule 6) is foreign"""
    pids = [os.getpid()]
    pp = os.getppid()
    if IS_WIN and sys.prefix != sys.base_prefix:
        img = image_of(pp)
        if img and os.path.normcase(os.path.abspath(img)) == os.path.normcase(os.path.abspath(sys.executable)):
            pids.append(pp)
    return pids


def load_sampler(T):
    """Part 6 F-08: the rule 6 sampler, sample(window_s, own_pid) (L's box/quiet.py at judge l1 68582a9): the judge
    repo's box/quiet.py (driver.judge_code), or the stand-in module a fixture plan names (driver.monitor.sampler).
    -> (the function, {path, sha256})"""
    p = T.plan["driver"]["monitor"].get("sampler")
    if not p:
        mod = judge_module(T, "box/quiet.py")
        return mod.sample, {"path": os.path.join(T.judge["root"], "box", "quiet.py"), "sha256": T.judge["sha256"]["box/quiet.py"]}
    import importlib.util
    spec = importlib.util.spec_from_file_location("q2fixture_sampler", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.sample, {"path": os.path.abspath(p), "sha256": sha_file(p), "fixture": True}


def foreign_line(T, s, phase, where):
    """rule 6 line 2 ('the window's start time goes into FOREIGN.log'): one sample as a JSON line of <out>/FOREIGN.log"""
    with T.flock:
        with open(os.path.join(T.out, "FOREIGN.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(s, phase=phase, **where), sort_keys=True) + "\n")


class Monitor:
    """Part 6 F-08 (RUN_RECORDS.md rule 6 line 4): 'During a timed step the same sample is taken every 60 s by a monitor
    started with the job. A step during which a guard was broken keeps its row and is marked foreign_load in its run
    record at run time; nobody adds or removes a mark later.' Started with the run's process; one sample of the
    sampler (window driver.monitor.window_s, our own tree from this driver's pid) every driver.monitor.every_s seconds
    until the run's tree has ended; each sample a line of FOREIGN.log. -> stop(): the record RUN.json keeps"""
    def __init__(self, T, where):
        import threading
        self.T, self.where = T, where
        mo = T.plan["driver"]["monitor"]
        self.every, self.window = mo["every_s"], mo["window_s"]
        self.got, self.errors = [], []
        self.ev = threading.Event()
        self.th = threading.Thread(target=self.loop, daemon=True)
        self.t0 = utc()

    def loop(self):
        # Part 7 (the Part 6 check N9): the first sample when the run starts, then one every every_s seconds, so a run
        # shorter than every_s has a sample during it too
        while True:
            try:
                s = self.T.sampler(self.window, self.T.own_pid)
            except Exception as e:  # noqa: BLE001  (a sample that fails is kept and stops the test after the run)
                self.errors.append({"t": utc(), "error": repr(e)})
            else:
                foreign_line(self.T, s, "run", self.where)
                self.got.append(s)
            if self.ev.wait(self.every):
                break

    def start(self):
        self.th.start()
        return self

    def stop(self):
        self.ev.set()
        self.th.join()
        broken = [s for s in self.got if not s.get("ok")]
        return {"every_s": self.every, "window_s": self.window, "sampler": self.T.sampler_rec, "own_pid": self.T.own_pid,
                "from": self.t0, "to": utc(), "samples": len(self.got), "broken": len(broken), "errors": self.errors,
                "log": "FOREIGN.log", "list": self.got}


BUSY_WINDOW_S = 5         # Part 8 item 4: RUN_RECORDS rule 6's window
BUSY_TICK_S = 0.5


def _posix_cpu(sid, seen, lost):
    """POSIX (Part 8 item 4): the processor time so far of the run whose session is sid, in clock ticks. Every live
    process of the session among the driver's descendants counts its own time and its waited-for children's
    (utime + stime + cutime + cstime of /proc/<pid>/stat); a live process's live children count on their own, so at one
    moment nothing counts twice. A process that has gone counts on in its parent's cutime when the parent is a live
    process of the run; otherwise (the run's main process, waited for by the driver; a process the driver adopted as
    subreaper) its last seen time is kept in lost. seen: {(pid, start): (ppid, ticks)}, lost: [ticks]; updated"""
    now = {}
    for c in [x for x in descendants(os.getpid())]:
        try:
            with open("/proc/%d/stat" % c) as f:
                x = f.read().rsplit(")", 1)[1].split()
        except OSError:
            continue
        if x[0] == "Z" or int(x[3]) != sid:
            continue
        # fields after the name: state ppid pgrp session ... utime(12) stime(13) cutime(14) cstime(15) ... start(20)
        now[(c, int(x[19]))] = (int(x[1]), int(x[11]) + int(x[12]) + int(x[13]) + int(x[14]))
    live = set(p for p, _ in now)
    for key, (ppid, ticks) in list(seen.items()):
        if key not in now:
            if ppid not in live:
                lost[0] += ticks
            del seen[key]
    seen.update(now)
    return lost[0] + sum(t for _, t in now.values())


class BusyMeter:
    """Part 8 item 4 (the coordinator 11-17 18:5x; R118): one run's busy cores, measured as RUN_RECORDS rule 6 does:
    back-to-back 5 s windows from the run's start, each the processor time its whole process tree used in the window
    over the window's wall time; the peak over the windows, rounded up (at least 1), is what driver.parallel's CPU
    bound takes (busy_cores_per_run, from BUSY.json). Windows: the run's job's accounting (TotalUserTime +
    TotalKernelTime), which keeps the time of processes that have ended. POSIX: the run's session (_posix_cpu), read
    every 0.5 s; a process that ends between two reads and was not waited for by a process of the run loses its time
    since the last read. The last window counts when it is 1 s or longer, or when it is the only one.
    -> stop(): RUN.json's busy record"""
    def __init__(self, job, sid):
        import threading
        self.job, self.sid = job, sid
        self.seen, self.lost = {}, [0]
        self.tck = 1e7 if IS_WIN else float(os.sysconf("SC_CLK_TCK"))
        self.wins, self.errors = [], []
        self.ev = threading.Event()
        self.th = threading.Thread(target=self.loop, daemon=True)

    def cpu(self):
        return (self.job.cpu_100ns() if IS_WIN else _posix_cpu(self.sid, self.seen, self.lost)) / self.tck

    def loop(self):
        try:
            t0, c0 = time.time(), self.cpu()
            while not self.ev.wait(BUSY_TICK_S):
                t, c = time.time(), self.cpu()
                if t - t0 >= BUSY_WINDOW_S:
                    self.wins.append((t - t0, c - c0))
                    t0, c0 = t, c
            t, c = time.time(), self.cpu()
            if t - t0 >= 1.0 or not self.wins:
                self.wins.append((t - t0, c - c0))
        except Exception as e:  # noqa: BLE001  (named in RUN.json; the measurement is then short)
            self.errors.append(repr(e))

    def start(self):
        self.th.start()
        return self

    def stop(self):
        self.ev.set()
        self.th.join()
        cores = [max(0.0, c) / s if s > 0 else 0.0 for s, c in self.wins]
        peak = round(max(cores), 3) if cores else None
        how = ("Windows: the run's job's accounting (TotalUserTime + TotalKernelTime) " if IS_WIN else
               "POSIX: /proc utime + stime + cutime + cstime of the run's session, read every %s s; a process not "
               "waited for by a process of the run loses its time since the last read " % BUSY_TICK_S) + \
            "(Part 8 item 4; RUN_RECORDS rule 6's 5 s windows, by processor time)"
        return {"window_s": BUSY_WINDOW_S, "peak_cores": peak,
                "peak_ceil": max(1, int(-(-peak // 1))) if peak is not None else None,
                "windows": len(cores), "list": [round(x, 3) for x in cores],
                "walls_s": [round(s, 2) for s, _ in self.wins], "how": how, "errors": self.errors}


def quiet_gate(T):
    """2.0.4 / RUN_RECORDS.md rule 6: a run starts only when the quiet check passes. The plan's driver.quiet_check
    names the check: with argv a program (q2quiet.ps1 on the PC), run until it passes; without argv (the box, rule 6
    line 3; Part 6 F-08) one sample of the monitor's sampler (box/quiet.py's sample: the 1-minute load, the processes
    outside our tree, the guards) until one is quiet, each a line of FOREIGN.log. Every every_s seconds, for at most
    max_wait_s, else the test stops. Tokens: <OUT>, <Q2>, <PY>, <DRIVER_PIDS> (this driver and its parent, our own
    processes). -> the list of checks made (each {t, rc, out}, or the samples), kept in the run's RUN.json"""
    qc = T.plan["driver"].get("quiet_check")
    if not qc:
        return None
    if "argv" not in qc:
        t0 = time.time()
        done = []
        while True:
            s = T.sampler(T.plan["driver"]["monitor"]["window_s"], T.own_pid)
            foreign_line(T, s, "pre", {"next_start": T.start_no + 1})
            done.append(s)
            if s.get("ok"):
                return done
            if time.time() - t0 + qc["every_s"] > qc["max_wait_s"]:
                jdump(os.path.join(T.out, "QUIET_LAST.json"), done)
                raise Stop("the quiet check (box/quiet.py's sample, rule 6 line 3) did not pass within %s s (%d samples; "
                           "last: broken %s, load1 %s, top %s)" % (qc["max_wait_s"], len(done), s.get("broken"),
                                                                   s.get("load1"), (s.get("top") or [])[:3]))
            time.sleep(qc["every_s"])
    t0 = time.time()
    done = []
    while True:
        # Part 7 item 5 (RUN_RECORDS rule 6 item 3: the driver's own workers are not foreign): our own processes are the
        # driver, its launcher and their descendants (the check walks them, guarded by creation time) and every process
        # in the job of a run in flight (Windows: a KiCad process whose recorder has ended has no parent of ours left)
        with T.lk:                  # a job is closed under the same lock (run_one)
            extra = sorted(set(x for j in T.jobs.values() if not isinstance(j, int) for x in _job_pids(j))
                           - set(T.own_pids))
        m = {"<OUT>": T.out, "<Q2>": HERE, "<PY>": PY, "<PS>": PS,
             "<DRIVER_PIDS>": ",".join(str(x) for x in list(T.own_pids) + extra)}
        argv = [tok(str(x), m) for x in qc["argv"]]
        with T.flock:               # Part 7: the check appends to FOREIGN.log; one check at a time, no monitor line within
            p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL)
        done.append({"t": utc(), "rc": p.returncode, "out": (p.stdout + p.stderr).strip()[-2000:]})
        # Part 10 C7 (the Part 7 check W20): a job pid passed as ours that left its job while the check ran may have
        # been freed and reused by a foreign process; a pass with such a pid is not taken, and the check runs again
        taken = True
        if extra:
            with T.lk:
                still = set(x for j in T.jobs.values() if not isinstance(j, int) for x in _job_pids(j))
            gone = sorted(set(extra) - still)
            if gone:
                done[-1]["not_taken"] = "job pids %s left their job during the check (Part 10 C7)" % gone
                taken = False
        if p.returncode == 0 and taken:
            return done
        if time.time() - t0 + qc["every_s"] > qc["max_wait_s"]:
            jdump(os.path.join(T.out, "QUIET_LAST.json"), done)
            raise Stop("the quiet check did not pass within %s s (%d checks; rule 6; last: %s)" % (
                qc["max_wait_s"], len(done), done[-1]["out"][-300:]))
        time.sleep(qc["every_s"])


def system_sample(T):
    """P2 check P5 (RUN_RECORDS.md rule 6): one sample of System's (pid 4) and Idle's processor time, by the plan's
    driver.system_sample (q2quiet.ps1 -Sample on the PC): {t_100ns, system_100ns, idle_100ns, ncpu}, or None when the
    plan names none (the box). A sample that fails stops the test: the read-out must state it"""
    ss = T.plan["driver"].get("system_sample")
    if not ss:
        return None
    m = {"<OUT>": T.out, "<Q2>": HERE, "<PY>": PY, "<PS>": PS}
    argv = [tok(str(x), m) for x in ss["argv"]]
    p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    try:
        d = json.loads(p.stdout.strip().splitlines()[-1])
        if not all(isinstance(d.get(k), (int, float)) for k in ("t_100ns", "system_100ns", "idle_100ns", "ncpu")):
            raise ValueError(d)
    except (ValueError, IndexError) as e:
        raise Stop("the System sample (driver.system_sample) failed, rc %s: %s (%r)" % (
            p.returncode, (p.stdout + p.stderr).strip()[-300:], e))
    return d


def system_cores(a, b):
    """System's cores and the machine's busy cores between two samples (processor time / wall time)"""
    if not a or not b or b["t_100ns"] <= a["t_100ns"]:
        return {"start": a, "end": b, "system_cores": None, "busy_cores": None}
    dt = float(b["t_100ns"] - a["t_100ns"])
    return {"start": a, "end": b, "system_cores": round((b["system_100ns"] - a["system_100ns"]) / dt, 3),
            "busy_cores": round(b["ncpu"] - (b["idle_100ns"] - a["idle_100ns"]) / dt, 3)}


def foreign_listing(out):
    """Part 6 F-08: {arm: ["seg/board/run", ...]} of the kept runs whose RUN.json is marked foreign_load (spacer runs
    under "spacer", traced runs under "<arm> (traced)"); arms with no marked run are left out"""
    res = {}
    base = os.path.join(out, "runs")
    for seg in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        for b in sorted(os.listdir(os.path.join(base, seg))):
            for sub in ("runs", "spacers", "traced"):
                d = os.path.join(base, seg, b, sub)
                for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
                    info = kept_json(os.path.join(d, n), "RUN.json")       # Part 8: from the store when kept
                    if info.get("foreign_load") is True:
                        a = str(info.get("arm")) + (" (traced)" if sub == "traced" else "")
                        res.setdefault(a, []).append("%s/%s/%s" % (seg, b, n))
    return res


def rename_kept(src, dst):
    """the run dir to its kept name; on Windows a handle of a process that was just killed can hold it a moment"""
    for i in range(50):
        try:
            os.rename(src, dst)
            return
        except OSError as e:
            if i == 49:
                raise Stop("run dir %s could not be renamed to %s: %s" % (src, dst, e))
            time.sleep(0.2)


def read_ptr(rdir, dirs, f, ptr):
    side, rel = f.split("/", 1)
    p = os.path.join(rdir, *dirs[side].split("/"), *rel.split("/"))
    d = jload(p)
    if d is None:
        return None
    try:
        return q2cmp.pointer(d, ptr)
    except KeyError:
        return None


def env_pre(T, m):
    """the environment every run shares, first part (2.0.4: the same for both arms but the code tree and the arm's
    stated switches): the inherited one without PCBR_* (but KEEP_PCBR), PCB_KICAD_* and the per-job keys; the plan's
    env; the per-job keys (box/kcfg.py env_for, Part 6 F-05); the plan's language; Q2_FIXTURE for a fixture run"""
    env = {k_: v for k_, v in os.environ.items()
           if not (k_.startswith("PCBR_") and k_ not in KEEP_PCBR) and not k_.startswith("PCB_KICAD_")
           and k_ not in KCFG_KEYS}
    for k_, v in (T.plan["driver"].get("env") or {}).items():
        env[k_] = tok(str(v), m)
    # Part 6 F-05: the per-job keys are the judge repo's box/kcfg.py env_for (J's), equal to the plan's kicad_config.env
    env.update(kcfg_env(T, m["<KJOB>"]))
    # the plan's language, never an inherited one (every inherited PCB_KICAD_* was dropped above): harness kicad_env.py
    # hands it to every KiCad process, as LANG and LC_ALL on the box (LANG_CFG_CHECK; JUDGE_MERGED 3.2)
    env["PCB_KICAD_LANG"] = T.plan["driver"]["kicad_lang"]
    # P2 check P11: the recorder's test hook (Q2REC_TEST_NOJOB) is read only under Q2_FIXTURE=1, set for a fixture plan
    # run with --fixture only
    env.pop("Q2_FIXTURE", None)
    if T.fixture_run:
        env["Q2_FIXTURE"] = "1"
    return env


def env_post(T, env, calls):
    """the shared environment, last part (after the segment's and the arm's switches): one thread each, the KiCad
    program paths pointing at the recorder, the recorder's log, no child-process tracer"""
    env.setdefault("OMP_NUM_THREADS", "1")
    env.setdefault("OPENBLAS_NUM_THREADS", "1")
    env.setdefault("MKL_NUM_THREADS", "1")
    if IS_WIN:
        env["PCB_KICAD_ROOT"] = T.rec_dir
    else:
        env["PCB_KICAD_CLI"] = os.path.join(T.rec_dir, "bin", "kicad-cli")
        env["PCB_KICAD_PY"] = os.path.join(T.rec_dir, "bin", "python")
    env[q2rec.ENV_LOG] = calls
    env.pop("Q2TRACE", None)        # Part 5 V14b: the child-process tracer is never on in a compared run
    return env


# Part 6 F-07 (MERGED:232 "The template and every item of JENV.json are the pinned environment's, except the KiCad
# program paths, which point at the recorder ... The pre-flights of JUDGE_MERGED 1.8 and 3.7 compare the items other
# than those paths"): the 3.7 pre-flight is the judge repo's box/jenv.py check (AUDIT_MERGED M15's remeasure, J's) on
# the plan's JENV.json and template; the items it may find differing are the KiCad program paths only
JENV_CHECK_ARGV = ["<PY>", "-I", "-B", "<JUDGE>/box/jenv.py", "check", "<JENV>", "--template", "<TEMPLATE>"]
PROGRAM_PATH_ITEMS = ("kicad.kicad_cli", "kicad.kicad_py", "env.PCB_KICAD_ROOT", "env.PCB_KICAD_CLI", "env.PCB_KICAD_PY")


def preflights(T, segs, boards_of):
    """Part 6 F-07, before the first run (MERGED:232): (1) JUDGE_MERGED 3.7: driver.preflight.jenv_argv (the real path:
    box/jenv.py check) run once in the environment every run shares (env_pre / env_post: the plan's language, the KiCad
    program paths at the recorder), on a fresh copy of the template of its own (<out>/preflight/kicad, env_for's keys);
    every item it finds differing other than the KiCad program paths (PROGRAM_PATH_ITEMS) stops the test. (2) JUDGE_MERGED
    1.8: for each segment that reads the pin (reference.how pin), box/pinseed.py preflight (J's) on the manifest the
    plan names (its sha256 checked) and the segment's boards: a missing board, a missing file, a wrong sha256 stops the
    test. -> the record PREFLIGHT.json keeps (written before a stop too)"""
    d = T.plan["driver"]
    pdir = os.path.join(T.out, "preflight")
    kjob = os.path.join(pdir, "kicad")
    tk = kcfg_tokens(kjob)
    os.makedirs(pdir)
    shutil.copytree(d["kicad_config"]["template"], tk["<KXDG_CONFIG>"], symlinks=True)
    os.makedirs(tk["<KXDG_CACHE>"])
    calls = os.path.join(pdir, "kicad_calls.jsonl")
    open(calls, "w").close()
    m = {"<PY>": PY, "<Q2>": HERE, "<OUT>": T.out, "<JUDGE>": T.judge["root"], "<JENV>": d["jenv"]["path"],
         "<TEMPLATE>": d["kicad_config"]["template"]}
    m.update(tk)
    env = env_post(T, env_pre(T, m), calls)
    # Part 7 (the Part 6 check N13): box/jenv.py keeps its own KiCad steps' records in a temp folder; the pre-flight's
    # temp folder is <out>/preflight/tmp, so they are kept with the test
    tmp = os.path.join(pdir, "tmp")
    os.makedirs(tmp)
    for k_ in ("TMP", "TEMP", "TMPDIR"):
        env[k_] = tmp
    argv = [tok(str(x), m) for x in d["preflight"]["jenv_argv"]]
    # Part 7 (the Part 6 check N12, R95): a judge file the pre-flight runs is checked against the plan's sha256 right
    # before it runs
    for r_ in JUDGE_FILES:
        jp = os.path.normcase(os.path.abspath(os.path.join(T.judge["root"], *r_.split("/"))))
        if any(os.path.normcase(os.path.abspath(x)) == jp for x in argv if x.endswith(".py")) and \
                sha_file(jp) != T.judge["sha256"][r_]:
            raise Stop("driver.judge_code: %s changed since the start (R95)" % jp)
    # Part 7 (N1, N2): the script runs through q2pin.py with the pinned old code tree's router/py on sys.path; router
    # code from the folder beside the judge code (pinned by no plan) makes it fail
    si = next((i for i, x in enumerate(argv) if x.endswith(".py")), None)
    run_argv = argv if si is None else (argv[:si] + [os.path.join(HERE, "q2pin.py"), T.router_py,
                                                     os.path.join(T.judge["root"], "router")] + argv[si:])
    P = {"t": utc(), "rule": "MERGED:232; JUDGE_MERGED 1.8, 3.7 (Part 6 F-07)"}
    p = subprocess.run(run_argv, env=env, cwd=pdir, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       stdin=subprocess.DEVNULL)
    jv = {"argv": argv, "run_argv": run_argv, "rc": p.returncode, "out": (p.stdout + p.stderr).strip()[-3000:],
          "env": rec_env(env), "program_paths": list(PROGRAM_PATH_ITEMS), "tmp": "preflight/tmp",
          "router_py": T.router_py}
    try:
        r = json.loads(p.stdout.strip().splitlines()[-1])
        differ = r["differ"]
        if not isinstance(differ, list) or p.returncode not in (0, 1) or bool(differ) != (p.returncode == 1):
            raise ValueError(r)
    except (ValueError, IndexError, KeyError, TypeError) as e:
        P["jenv"] = jv
        jdump(os.path.join(T.out, "PREFLIGHT.json"), P)
        raise Stop("the pre-flight of JUDGE_MERGED 3.7 (%s) gave no reading (rc %s: %s; %r): no run starts without it "
                   "(MERGED:232; Part 6 F-07)" % (argv[3] if len(argv) > 3 else argv, p.returncode, jv["out"][-300:], e))
    jv.update(differ=differ, excused=sorted(x for x in differ if x in PROGRAM_PATH_ITEMS),
              other=sorted(x for x in differ if x not in PROGRAM_PATH_ITEMS))
    P["jenv"] = jv
    if jv["other"]:
        jdump(os.path.join(T.out, "PREFLIGHT.json"), P)
        raise Stop("the pre-flight of JUDGE_MERGED 3.7 (box/jenv.py check) finds items of JENV.json %s other than the "
                   "KiCad program paths differing: %s (MERGED:232; Part 6 F-07)" % (d["jenv"]["path"], jv["other"]))
    P["pin"] = {}
    # the pins read: a segment whose reference is the pin, and (Part 7, the Part 6 check N17) an arm that names the pin
    # it reads (arm pin; 1.11's second sign-off arm), in every segment it runs in
    reads = [(seg["name"], seg, (seg.get("reference") or {}).get("pin")) for seg in segs
             if (seg.get("reference") or {}).get("how") == "pin"]
    for a_ in T.plan["arms"]:
        if a_.get("pin"):
            reads += [("%s (arm %s)" % (seg["name"], a_["name"]), seg, a_["pin"]) for seg in segs
                      if a_.get("segments") is None or seg["name"] in a_["segments"]]
    for key, seg, pin in reads:
        pinseed = judge_module(T, "box/pinseed.py")
        man, msha = pinseed.load(pin["manifest"])
        bl = []
        for b in boards_of(seg):
            e = {"id": b}
            if pin.get("board_input"):
                hit = [i for i in seg.get("inputs") or [] if i.get("board") == b and i.get("name") == pin["board_input"]
                       and i.get("path")]
                if hit:
                    e["pcb"] = hit[0]["path"]
            bl.append(e)
        probs = (["the manifest %s has sha256 %s, the plan names %s" % (pin["manifest"], msha, pin["manifest_sha256"])]
                 if msha != pin["manifest_sha256"] else pinseed.preflight(man, pin["root"], bl))
        P["pin"][key] = {"manifest": pin["manifest"], "manifest_sha256": msha, "root": pin["root"],
                         "boards": bl, "problems": probs, "how": "box/pinseed.py preflight (J's)"}
        if probs:
            jdump(os.path.join(T.out, "PREFLIGHT.json"), P)
            raise Stop("the pre-flight of JUDGE_MERGED 1.8 (box/pinseed.py preflight) for segment %s: %s (before the "
                       "first row a missing board, a missing file or a wrong sha256 stops the set; MERGED:232; Part 6 "
                       "F-07)" % (key, probs[:5]))
    jdump(os.path.join(T.out, "PREFLIGHT.json"), P)
    return P


def run_one(T, seg, bid, arm, k, spacer=False, traced=None):
    """one fresh run (2.0.4); returns the final run dir. traced (Part 4 V14, 2.1.4): (i, hunk): the extra, uncompared
    run of the new arm for changed hunk i, kept under traced/hunk_<i>, with line tracing (Python) or the hunk's env
    (Rust: its counter)"""
    plan, out = T.plan, T.out
    bdir = os.path.join(out, "runs", seg["name"], bid)
    w = os.path.join(bdir, "w")
    if os.path.exists(w):
        raise Stop("run path exists (a run was not renamed): %s" % w)
    disk = disk_gate(T, seg, bid)  # free space for the run (coordinator 11-16 22:18), before anything of it is made
    quiet = quiet_gate(T)          # rule 6, before anything of the run is made
    os.makedirs(w)
    code = T.trees[T.arms[arm]["code"] if not spacer else "old"]
    run = seg["run"]
    dirs = {s: tok(run["dirs"][s], {"<BOARD>": bid}) for s in ("wd", "jd")}
    m = {"<RUN>": w, "<WD>": os.path.join(w, *dirs["wd"].split("/")), "<JD>": os.path.join(w, *dirs["jd"].split("/")),
         "<BOARD>": bid, "<CODE>": code, "<PY>": PY, "<Q2>": HERE, "<SEG>": seg["name"]}
    # P2: box/kcfg.py's layout; the copy at <run>/kicad/config, the cache at <run>/kicad/cache
    m.update(kcfg_tokens(os.path.join(w, "kicad")))
    for (sg, b, name), fz in T.frozen.items():
        if sg == seg["name"] and b == bid:
            m["<IN:%s>" % name] = fz["path"] if not fz["to"] else os.path.join(w, *tok(fz["to"], {"<BOARD>": bid}).split("/"))
    for name, p in T.stubs.items():
        m["<STUB:%s>" % name] = p
    # frozen inputs: checked before, staged as fresh copies
    frozen = []
    staged_dst = {}                 # Part 4 V12: frozen entry index -> its staged copy in the run dir
    for (sg, b, name), fz in sorted(T.frozen.items()):
        if sg != seg["name"] or b != bid:
            continue
        before = sha_file(fz["path"]) if os.path.exists(fz["path"]) else None
        frozen.append({"path": "frozen/%s/%s/%s" % (sg, b, name), "source": fz["sha256"], "before": before})
        if before != fz["sha256"]:
            raise Stop("%s %s: frozen input %s changed before %s_%d (sha256 %s, frozen %s)" % (sg, b, name, arm, k, before, fz["sha256"]))
        if fz["to"]:
            rel = tok(fz["to"], {"<BOARD>": bid}).replace("\\", "/")
            dst = os.path.join(w, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(fz["path"], dst)
            frozen[-1]["staged"] = rel
            staged_dst[len(frozen) - 1] = (dst, name)
    staged = sorted(os.path.relpath(os.path.join(r, f), w).replace(os.sep, "/") for r, _, fs in os.walk(w) for f in fs)
    # KiCad config: a fresh copy of one template, and an empty cache (2.0.4)
    kc = plan["driver"].get("kicad_config") or {}
    shutil.copytree(kc["template"], m["<KXDG_CONFIG>"], symlinks=True)
    copy_sha = tree_sha256(tree_hashes(m["<KXDG_CONFIG>"]))
    if copy_sha != kc["template_sha256"]:
        raise Stop("%s %s %s_%d: the config copy has tree sha256 %s, the template %s (box/kcfg.py fresh_copy)" % (
            seg["name"], bid, arm, k, copy_sha, kc["template_sha256"]))
    os.makedirs(m["<KXDG_CACHE>"])          # empty; KiCad makes what it needs under it
    calls = os.path.join(w, "kicad_calls.jsonl")
    open(calls, "w").close()
    # the environment: the same for both arms but the code tree and the arm's stated switches (2.0.4)
    env = env_pre(T, m)
    # Part 6 F-04 (MERGED:143, :235): the segment's own switches, in every run of the segment (old, new, forced,
    # spacer, traced), after the plan's env and before the arm's
    seg_env = {k_: tok(str(v), m) for k_, v in (seg.get("env") or {}).items()}
    env.update(seg_env)
    if not spacer:
        for k_, v in (T.arms[arm].get("env") or {}).items():
            env[k_] = tok(str(v), m)
    env_post(T, env, calls)
    # Part 10 C6: each run its own temp folder, inside its run folder (outside wd and jd: kept, not compared), so runs
    # in flight at once share none
    tmp_ = os.path.join(w, "tmp")
    os.makedirs(tmp_, exist_ok=True)
    for k_ in ("TEMP", "TMP", "TMPDIR"):
        env[k_] = tmp_
    argv = [tok(str(a), m) for a in run["argv"]]
    if traced:
        hi, hh = traced
        if hh["lang"] == "python":
            flags, si = py_split(run["argv"])
            flags = [tok(str(a), m) for a in flags]
            argv = [argv[0]] + flags + [os.path.join(HERE, "q2trace.py"), "--code", code, "--file", hh["file"],
                                        "--out", os.path.join(w, "trace.json")] + \
                (["--isolated"] if "-I" in flags else []) + ["--"] + argv[si:]
            # Part 5 V14b: the Python processes the segment starts are traced by the folder's sitecustomize, each
            # into <run>/trace/<pid>.json (q2tracesite.py); the recorder hands the folder on to KiCad's python
            env["PYTHONPATH"] = T.trace_site + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
            env["Q2TRACE"] = json.dumps({"site": T.trace_site, "out": os.path.join(w, "trace"), "code": code,
                                         "files": [hh["file"]]}, sort_keys=True)
        for k_, v in (hh.get("env") or {}).items():
            env[k_] = tok(str(v), m)
    if switch_on(plan, "n_across_boards"):
        # RULES_GAPS 11-17 21:46 row 3 (2) (the coordinator 11-18 12:0x; CHECK chk_l57 甲1): with runs of other boards
        # in flight at once, each run takes its own KiCad lock in its own run dir (outside wd and jd), never the
        # router's one <PCBR_DATA>/runs/.kicad_lock_D (pipeline.py:170): no run waits on another's KiCad steps, which
        # the driver's wall limit would count and lock_wait_s would show. Set last, by the driver. OFF: not set
        env["PCBR_KICAD_LOCK"] = os.path.join(w, ".kicad_lock")
    cwd = tok(run.get("cwd") or "<RUN>", m)
    exe = argv[0]
    runargs = {"argv": argv, "cwd": cwd, "exe": exe, "exe_sha256": sha_file(exe) if os.path.isfile(exe) else None,
               "script": argv[1] if len(argv) > 1 and argv[1].endswith(".py") else None,
               "script_sha256": sha_file(argv[1]) if len(argv) > 1 and argv[1].endswith(".py") and os.path.isfile(argv[1]) else None,
               "env": rec_env(env), "timeout_s": run.get("timeout_s", plan["driver"].get("timeout_s", DEFAULT_TIMEOUT)),
               "board": bid, "segment": seg["name"], "arm": arm, "k": k, "spacer": spacer, "t": utc(),
               "segment_env": seg_env}
    jdump(os.path.join(w, "RUNARGS.json"), runargs)
    # fresh: before the process starts the run dir holds only what the driver put there
    have = sorted(os.path.relpath(os.path.join(r, f), w).replace(os.sep, "/") for r, _, fs in os.walk(w) for f in fs)
    extra = [x for x in have if x not in staged and x not in ("kicad_calls.jsonl", "RUNARGS.json")
             and not x.startswith("kicad/config/")]
    if extra:
        raise Stop("run dir %s is not fresh: %s" % (w, extra[:10]))
    sys0 = system_sample(T)         # P2 check P5: System's cores during the run, from here to the end
    start = T.start_ev(ev="start", seg=seg["name"], board=bid, arm=arm, k=k, start=None, spacer=spacer,
                       traced=bool(traced))
    t0 = time.time()
    timeout = runargs["timeout_s"]
    with open(os.path.join(w, "proc.out"), "w", encoding="utf-8") as fo, open(os.path.join(w, "proc.err"), "w", encoding="utf-8") as fe:
        # P2 check P7 (2.0.4: its own process tree): Windows, the whole tree in one job (created suspended, put in the
        # job, resumed); POSIX, a new session, the driver adopting what the run leaves (set_subreaper)
        kw = {"creationflags": BELOW_NORMAL | CREATE_SUSPENDED} if IS_WIN else {"start_new_session": True}
        p = subprocess.Popen(argv, env=env, cwd=cwd, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL, **kw)
        job = None
        if IS_WIN:
            try:
                job = WinJob()
                job.assign(int(p._handle))
                with T.lk:
                    T.jobs[start] = job     # Part 7 item 5: its processes are our own for the other runs' quiet checks
                resume(p)
            except Stop:
                p.kill()
                p.wait()
                with T.lk:
                    T.jobs.pop(start, None)
                raise
        else:
            with T.lk:
                T.jobs[start] = p.pid       # POSIX: the run's session (start_new_session: its id is the main pid)
                T.job_start[p.pid] = _proc_starttime(p.pid)     # Part 10 B2
        # Part 10 A4: a stop met by another run after this one was handed out ends this one at once too
        with T.lk:
            stopping = T.stop_flag is not None
        if stopping:
            halt_flight(T, T.stop_flag)
        # Part 6 F-08 (rule 6 line 4): the monitor, started with the run, sampling until the run's tree has ended
        mon = Monitor(T, {"seg": seg["name"], "board": bid, "arm": arm if not spacer else "spacer", "k": k,
                          "start": start, "traced": bool(traced)}).start()
        meter = BusyMeter(job, p.pid).start()       # Part 8 item 4: the run's busy cores, from its start
        killed = False
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            killed = True               # the driver's own wall limit (re-check Y7): never the code's time limit
            kill_run(T, job, p)
            try:
                # P2 check P23: never an unbounded wait; a tree that does not end after the kill stops the test
                rc = p.wait(timeout=T.plan["driver"].get("kill_wait_s", 60))
            except subprocess.TimeoutExpired:
                raise Stop("%s %s %s_%d: the run's main process did not end %s s after the driver's kill (P2 check P23)"
                           % (seg["name"], bid, arm, k, T.plan["driver"].get("kill_wait_s", 60)))
        t_main = time.time()
        with T.lk:
            ended_by_stop = start in T.halted       # Part 10 A4: ended by the driver on a stop of the test
        killed = killed or ended_by_stop
        try:
            tree = end_tree(T, job, p, killed)
        finally:
            foreign = mon.stop()
            busy = meter.stop()         # the tree has ended (or the stop goes up): the last window, before the job closes
            with T.lk:
                T.jobs.pop(start, None)
                if not IS_WIN:
                    T.job_start.pop(p.pid, None)
        if job:
            with T.lk:
                job.close()
    wall = round(t_main - t0, 2)
    sysc = system_cores(sys0, system_sample(T)) if sys0 is not None else None
    # frozen inputs after the run (2.0.2)
    for fr in frozen:
        sg, b, name = fr["path"].split("/")[1:]
        pth = T.frozen[(sg, b, name)]["path"]
        fr["after"] = sha_file(pth) if os.path.exists(pth) else None
    # the final 2.0.2 (Part 4 V12): each staged copy is found unchanged after the run, unless the plan names the input
    # as one the change rewrites on purpose (rewritten_inputs; staged in wd or jd, so compared as an output)
    rewritten = set(seg.get("rewritten_inputs") or [])
    staged_bad = []
    for i, (dst, name) in sorted(staged_dst.items()):
        fr = frozen[i]
        fr["staged_after"] = sha_file(dst) if os.path.isfile(dst) else None
        fr["rewritten"] = name in rewritten or fr["staged"].split("/")[-1] in rewritten
        if fr["staged_after"] != fr["source"] and not fr["rewritten"]:
            staged_bad.append("%s (input %s)" % (fr["staged"], name))
    # the outcome (2.2.1, 2.5.6)
    oc = run.get("outcome") or {}
    info = {"board": bid, "segment": seg["name"], "arm": arm if not spacer else "spacer", "k": k, "start": start,
            "run_path": w, "tokens": {"<RUN>": [w], "<CODE>": [code]}, "dirs": dirs, "outcome": None,
            "frozen": frozen, "env": rec_env(env), "segment_env": seg_env, "wall_s": wall, "proc_rc": rc,
            "driver_killed": killed,
            # Part 10 A4: ended at once by the driver because the test stopped (JM:246), kept as it stands
            "ended_by_stop": ended_by_stop,
            # check Y8: the run is bound to the plan it was made under, its platform and its arm's code commit
            "plan_sha256": T.psha, "platform": plan["platform"],
            "commit": T.commits[T.arms[arm]["code"] if not spacer else "old"]["commit"],
            "code": T.commits[T.arms[arm]["code"] if not spacer else "old"],      # P2 check P3: read from the tree
            "quiet": quiet, "kicad_config": {"copy": "kicad/config", "tree_sha256": copy_sha, "cache": "kicad/cache"},
            "system": sysc, "tree": tree, "disk": disk,
            # Part 6 F-08 (rule 6 line 4): marked at run time, here, before the run is kept; read as it is
            "foreign_load": foreign["broken"] > 0, "foreign": foreign,
            "busy": busy}                   # Part 8 item 4 (R118): the run's busy cores, 5 s windows
    if traced:
        info["traced"] = {"hunk": traced[0], "file": traced[1]["file"], "lines": traced[1]["lines"],
                          "lang": traced[1]["lang"], "uncompared": True}
        if traced[1]["lang"] == "python":
            info["traced"]["children"] = {"how": "PYTHONPATH sitecustomize (q2tracesite.py)", "site": T.trace_site,
                                          "site_sha256": T.trace_site_sha, "out": "trace"}
    jdump(os.path.join(w, "RUN.json"), info)
    r = q2cmp.Run(w)
    ok = (not killed) and rc in (oc.get("rc_ok") or [0]) and all(q2cmp.eval_check(r, c) for c in oc.get("ok") or [])
    fld = {x: (read_ptr(w, dirs, oc[x]["file"], oc[x]["json"]) if isinstance(oc.get(x), dict) else None)
           for x in ("step", "kind", "error")}
    info["outcome"] = {"ended": "normally" if ok else "failed", "step": None if (ok or killed) else fld["step"], "rc": rc,
                       "kind": None if ok else ("driver_killed" if killed else fld["kind"]),
                       "error": None if ok else ("the driver's wall limit %s s" % timeout if killed else fld["error"])}
    jdump(os.path.join(w, "RUN.json"), info)
    fb = os.path.join(T.rec_dir, "fallback_calls.jsonl")
    lost = os.path.exists(fb) and os.path.getsize(fb) > 0      # a KiCad process this run's list does not hold
    if spacer:
        n = len(os.listdir(os.path.join(bdir, "spacers"))) + 1 if os.path.isdir(os.path.join(bdir, "spacers")) else 1
        final = os.path.join(bdir, "spacers", "spacer_%d" % n)
    elif traced:
        final = os.path.join(bdir, "traced", "hunk_%d" % traced[0])      # in no old or new set (2.1.4)
    else:
        final = os.path.join(bdir, "runs", "%s_%d" % (arm, k))
    os.makedirs(os.path.dirname(final), exist_ok=True)
    if os.path.exists(final):
        raise Stop("exists: %s" % final)
    rename_kept(w, final)
    T.ev(ev="end", seg=seg["name"], board=bid, arm=arm, k=k, start=start, rc=rc, driver_killed=killed, wall_s=wall,
         dir=os.path.relpath(final, out).replace(os.sep, "/"))
    changed = [fr["path"] for fr in frozen if fr["after"] != fr["source"]]
    # Part 8 item 3 (R117): the run read now from its own files, before its post job is handed out: its status (the
    # drive's settle and the spacers take it from here) and its bytes (the free-space gate; the files keep_run keeps)
    st, st_err = None, None
    if not traced:
        try:
            st = run_status(T, seg, final, arm)
        except Exception as e:  # noqa: BLE001  (raised once the run is handed to its keeping)
            st_err = e
    run_bytes = sum(os.path.getsize(os.path.join(r_, f_)) for r_, _, fs_ in os.walk(final) for f_ in fs_)
    rel_final = os.path.relpath(final, out).replace(os.sep, "/")
    with T.lk:
        T.disk_peak[(seg["name"], bid)] = max(T.disk_peak.get((seg["name"], bid), 0), run_bytes)
        if st is not None:
            T.run_status[final] = st
        if not traced:              # Part 8 item 4: BUSY.json lists the runs that may run at once under N
            busy_add(T.busy, seg["name"], bid, os.path.basename(final), busy)
    post_err = T.post.submit({"seg": seg["name"], "board": bid, "arm": arm if not spacer else "spacer", "k": k,
                              "start": start, "dir": rel_final}, final, seg["name"], rel_final, not spacer and not traced)
    # F1 (the diff-only check of 3396704..70e7b86; JUDGE_MERGED 3.4 :246 'after each run the user folder is compared'):
    # the compare comes first, whatever else this run met; a post job that failed in the driver's own process is
    # raised last
    check_user_config(T, "%s %s %s_%d" % (seg["name"], bid, arm if not spacer else "spacer", k))
    if st_err is not None:
        raise st_err
    if lost:
        raise Stop("%s %s %s_%d: the recorder wrote to its fallback log (a KiCad process whose env lost %s): %s" % (
            seg["name"], bid, arm, k, q2rec.ENV_LOG, fb))
    if foreign["errors"]:
        raise Stop("%s %s %s_%d: the rule 6 monitor could not sample during the run (%s): a run without its monitor is "
                   "not made (RUN_RECORDS.md rule 6 line 4; Part 6 F-08)" % (
                       seg["name"], bid, arm if not spacer else "spacer", k, foreign["errors"][:2]))
    if changed:
        raise Stop("%s %s %s_%d: frozen input changed by the run: %s (2.0.2; a set-up failure)" % (seg["name"], bid, arm, k, changed))
    if staged_bad:
        raise Stop("%s %s %s_%d: staged copy changed by the run and not named in the segment's rewritten_inputs: %s "
                   "(the final 2.0.2; a set-up failure)" % (seg["name"], bid, arm if not spacer else "spacer", k, staged_bad))
    if post_err is not None:
        raise post_err
    return final


# ------------------------------------------------------------------------------------------------------------------
# the runs of one segment (2.1.1, 2.5.3)

class Board:
    def __init__(self, bid, seg, arms_here):
        self.id = bid
        self.queue = base_order(seg, arms_here)
        self.need = {a: 3 for a in arms_here}
        self.need["old"] = 10 if seg["kicad"] else 2
        self.started = collections.Counter()
        self.blocked = False
        self.wait_after = 0         # Part 7: blocked until a run of another board handed out after this number ends
        self.rounds = []
        self.notes = []
        self.pooled = 0             # Part 4 V8 (2.4.2): 1 once the board's extension is pooled with its first runs
        self.extension = None


def run_status(T, seg, d, arm):
    """one run read as its arm (a spacer as an old run), from its files: {status, rc, crashes, wall}. Part 8 item 3:
    run_one reads it before the run's post job is handed out; settle and spacer_status take it from there"""
    r = q2cmp.Run(d)
    ctx = q2cmp.Ctx(T.plan, seg)
    r._steps = [ctx.step_of(c["prog"], [r.tok.str(a) for a in c["argv"]]) for c in (r.calls or [])]
    q2cmp.classify(r, ctx, T.arms.get(arm))
    return {"status": r.status, "rc": r.info.get("proc_rc"), "crashes": [x[0] for x in r.crashes],
            "wall": r.info.get("wall_s")}


def spacer_status(T, seg, d):
    """a spacer run read as an old run (crash-touched or clean; 2.5.3): it enters no old set and no reading"""
    with T.lk:
        return T.run_status.pop(d)["status"]


def write_state(T, seg, B):
    jdump(os.path.join(T.out, "runs", seg["name"], B.id, "STATE.json"),
          {"need": dict(B.need), "pooled": B.pooled, "rounds": B.rounds, "started": dict(B.started), "notes": B.notes,
           "extension": B.extension})


def mc_want(plan, out, seg_name, bid, need, pooled, arms_here):
    """more_controls' reading of one board, which changes nothing (Part 10: in the board's read worker when
    driver.read_workers k > 0, else here). -> (the old need it calls for, the clean old runs)"""
    seg = next(s for s in plan["segments"] if s["name"] == seg_name)
    arms = {a["name"]: a for a in plan["arms"]}
    bdir = os.path.join(out, "runs", seg_name, bid)
    runs = q2cmp.load_runs(bdir) if os.path.isdir(os.path.join(bdir, "runs")) else []
    ctx = q2cmp.Ctx(plan, seg)
    for r in runs:
        r._steps = [ctx.step_of(c["prog"], [r.tok.str(a) for a in c["argv"]]) for c in (r.calls or [])]
        q2cmp.classify(r, ctx, arms.get(r.arm))
    old_clean = [r for r in runs if r.arm == "old" and r.status == "clean"]
    want = q2cmp.needs(plan, seg, arms_here, {"need": need}, old_clean, ctx)["old"]
    state = {"need": dict(need), "pooled": pooled}
    if want <= need["old"]:
        for a in arms_here:
            L = q2cmp.read_line(plan, seg, runs, a, state, ctx)
            if L["needs_more_controls"] and need["old"] < 50:
                want = min(50, need["old"] + 10)
                break
    return want, len(old_clean)


def more_controls_all(T, seg, Bs, arms_here):
    """2.1.1's more controls for every board of the segment, read first (each board's in its read worker when
    driver.read_workers k > 0: Part 10) and then applied in the boards' order, as one board after the other did before
    (a board's want reads its own runs and need only). -> the old runs queued per board"""
    if T.max_starts:
        return [0 for _ in Bs]      # a fixture plan's measurement cap: no more controls are queued
    calls = [(B.id, ("mc_want", seg["name"], B.id, dict(B.need), B.pooled, list(arms_here))) for B in Bs]
    if T.readers is not None:
        wants = T.readers.map(calls)
    else:
        wants = [mc_want(T.plan, T.out, *args[1:]) for _, args in calls]
    return [more_controls(T, seg, B, want, n_clean) for B, (want, n_clean) in zip(Bs, wants)]


def more_controls(T, seg, B, want, n_clean):
    """2.1.1: 10 more clean old runs while a difference or an unseen crash kind stands, up to 50; a no-KiCad segment
    whose first two old runs differ goes to 10 (want: mc_want's). -> number of old runs queued"""
    if want <= B.need["old"]:
        return 0
    B.need["old"] = want
    B.rounds.append({"need_old": want, "after_start": T.start_no})
    n = max(0, want - n_clean)
    cap_left = 3 * want - B.started["old"]
    n = min(n, cap_left)
    B.queue.extend(["old"] * n)
    write_state(T, seg, B)
    T.log(seg["name"], B.id, "more controls: old need", want, "queued", n)
    return n


def run_segment(T, seg, boards):
    arms_here = T.arms_in(seg)
    Bs = [Board(b, seg, arms_here) for b in boards]
    for B in Bs:
        os.makedirs(os.path.join(T.out, "runs", seg["name"], B.id, "runs"), exist_ok=True)
        write_state(T, seg, B)
    T.segboards[seg["name"]] = Bs          # Part 4 V8: kept for 2.4.2's extension
    drive(T, seg, Bs, arms_here)
    # the final 2.1.4 (Part 4 V14): one extra, uncompared run of the new arm per changed hunk named on this segment
    ids = [B.id for B in Bs]
    for i, h in enumerate(T.plan.get("changed_hunks") or [], 1):
        if h["segment"] == seg["name"] and h["board"] in ids:
            T.log(seg["name"], h["board"], "traced run of hunk", i, h["file"], h["lines"], h["lang"], "arm", h["arm"])
            try:
                run_one(T, seg, h["board"], h["arm"], i, traced=(i, h))
            except BaseException:
                T.post.wait_all()   # Part 8 item 3: the run is kept before the stop goes up
                raise
    T.post.drain()
    return Bs


def extend(T, seg, void_boards):
    """the final 2.4.2 (M72; Part 4 V8): the extension is made for every VOID board, once, before the verdict: one more
    full set of runs under 2.1.1 in each of the board's segments (2.1.1's order: 10 old and 3 of each new arm with
    KiCad, old, new, old, new, new without), pooled with the runs already made; the old arm's on-demand controls go on
    only while its need is below 50 (more_controls). -> the boards extended in this segment"""
    Bs = T.segboards.get(seg["name"]) or []
    arms_here = T.arms_in(seg)
    ext = [B for B in Bs if B.id in void_boards]
    for B in ext:
        B.need["old"] += 10 if seg["kicad"] else 2
        for a in arms_here:
            B.need[a] += 3
        B.queue = base_order(seg, arms_here)
        B.blocked = False
        B.pooled = 1
        B.extension = {"after_start": T.start_no, "need": dict(B.need), "queued": list(B.queue)}
        B.notes.append("2.4.2 extension: the board read VOID; one more full set under 2.1.1, pooled")
        write_state(T, seg, B)
        T.log(seg["name"], B.id, "2.4.2 extension: need", dict(B.need), "queued", len(B.queue))
    if ext:
        drive(T, seg, Bs, arms_here)
    return [B.id for B in ext]


def drive(T, seg, Bs, arms_here):
    """2.1.1's order for the boards of one segment, boards in turn (2.5.3's replacements and spacers; more controls).
    Part 7 (the director 16:4x; the coordinator items 1 and 4): up to N boards (driver.parallel.n) have a run in flight
    at once, each run in a worker thread of its own; a board never has two (2.0.4 :230 'Runs of one board never
    overlap'; each board its own fixed path). The main thread hands out the runs in the same turn as before and reads
    each run when it has ended. 2.5.3, read the strictest way (R102): a crash-touched run's replacement starts only
    after a run of another board that was handed out after the crash-touched run had ended has itself ended; a spacer
    is such a run. A spacer is made only when no run is in flight and none can start; more controls are queued only
    when no run is in flight and no board has runs left. With N = 1 this is the order of the driver before Part 7, run
    for run. A stop in one run hands out nothing more: the runs in flight end and are kept, then the first stop is
    raised (R105)"""
    import queue as queue_
    import threading
    N = (T.par.get("by_segment") or {}).get(seg["name"], T.par_n)      # Part 10 B4: N per segment
    turn = 0
    flight = {}                     # board id -> {"sub", "arm", "k", "th"}: the board's run in flight
    doneq = queue_.Queue()
    errs = []

    def launch(B, arm, k):
        """the one place a run of the drive is handed out (Part 10: the stop flag is read here, under T.lk). -> handed
        out or not"""
        with T.lk:
            if T.stop_flag is not None:
                return False            # Part 10 A4: the test is stopping; nothing more is handed out
            T.sub_no += 1
            rec = {"sub": T.sub_no, "arm": arm, "k": k}

        def work():
            try:
                doneq.put((B, rec, run_one(T, seg, B.id, arm, k), None))
            except BaseException as e:  # noqa: BLE001  (handed to the main thread, which stops the test)
                # Part 10 A4: the stop flag is set under T.lk and the runs in flight are ended before the error is
                # queued, so no launch after this one sees no stop
                halt_flight(T, e)
                doneq.put((B, rec, None, e))
        rec["th"] = threading.Thread(target=work, name="q2run %s %s %s_%d" % (seg["name"], B.id, arm, k), daemon=True)
        flight[B.id] = rec
        rec["th"].start()
        return True

    def ended():
        """the next run that has ended, out of flight: (board, its record, its final dir or None, its stop or None)"""
        B, rec, final, e = doneq.get()
        rec["th"].join()
        del flight[B.id]
        return B, rec, final, e

    def settle():
        """one run that has ended, read: the boards it lets go on, then its own board's next step"""
        B, rec, final, e = ended()
        if e is not None:
            errs.append(e)
            return
        if errs:
            return                  # a stop is pending: the run is kept, nothing more is decided
        for x in Bs:
            # 2.5.3 in time: a run of another board, handed out after x's crash-touched run had ended, has ended
            if x is not B and x.blocked and rec["sub"] > x.wait_after:
                x.blocked = False
        arm, k = rec["arm"], rec["k"]
        cap = 3 * B.need[arm]
        with T.lk:
            st = T.run_status.pop(final)        # Part 8 item 3: read by run_one before the run's post job
        T.log(seg["name"], B.id, "%s_%d" % (arm, k), st["status"], "rc", st["rc"],
              "crashes", st["crashes"] or "-", "%.1f s" % (st["wall"] or 0))
        if st["status"] != "clean":
            if B.started[arm] < cap:
                B.queue.insert(0, arm)          # replaced by a fresh run, after a run of another board (2.5.3)
                B.blocked = True
                with T.lk:
                    B.wait_after = T.sub_no     # the runs handed out from now on start after this one ended
            else:
                B.notes.append("%s: cap of %d starts reached (2.5.3)" % (arm, cap))
        write_state(T, seg, B)

    try:
        while True:
            while flight and not doneq.empty():
                settle()
            with T.lk:
                stopping = T.stop_flag is not None
            if errs or T.post.errors or stopping:
                # a stop in a run, or a run's post job that failed (Part 8 item 3): nothing more is handed out; Part 10
                # A4: the runs in flight are ended at once (kept, marked ended_by_stop) and then settled
                halt_flight(T, errs[0] if errs else (T.stop_flag or Stop("a run's post job failed (Part 8 item 3)")))
                while flight:
                    settle()
                T.post.wait_all()
                if errs:
                    raise errs[0]
                T.post.raise_first()
            cand = [B for B in Bs if B.queue and not B.blocked and B.id not in flight]
            if cand and len(flight) < N:
                cand.sort(key=lambda x: (Bs.index(x) - turn) % len(Bs))
                B = cand[0]
                turn = (Bs.index(B) + 1) % len(Bs)
                if T.max_starts and sum(B.started.values()) >= T.max_starts:
                    # a fixture plan's measurement cap (driver.fixture_max_starts): no test, its reading says FIXTURE
                    B.notes.append("fixture_max_starts %d reached; queue %s not started" % (T.max_starts, B.queue))
                    T.log(seg["name"], B.id, "fixture_max_starts", T.max_starts, "reached: not started", B.queue)
                    B.queue = []
                    write_state(T, seg, B)
                    continue
                arm = B.queue.pop(0)
                cap = 3 * B.need[arm]
                if B.started[arm] >= cap:
                    B.notes.append("%s: cap of %d starts reached (2.5.3)" % (arm, cap))
                    T.log(seg["name"], B.id, arm, "cap reached:", cap)
                    write_state(T, seg, B)
                    continue
                if not launch(B, arm, B.started[arm] + 1):
                    B.queue.insert(0, arm)      # Part 10 A4: not handed out (stopping); the loop raises the stop
                    continue
                B.started[arm] += 1
                continue
            if flight:
                settle()
                continue
            # no run in flight and none can start
            waiting = [B for B in Bs if B.queue]
            if not waiting:
                T.post.drain()      # Part 8 item 3: more controls read every kept run of the boards
                if sum(more_controls_all(T, seg, Bs, arms_here)) == 0:
                    break
                continue
            B = waiting[0]
            others = [x for x in Bs if x is not B]
            if not others:
                # R35: 2.5.3 lets a replacement start only after a run of another board; with one board in the segment
                # the replacement (the head of the queue) is not started and its arm stays short; the rest of 2.1.1's
                # order runs as planned
                B.notes.append("replacement of %s not started: no other board in the segment to run in between (2.5.3)" % B.queue[0])
                T.log(seg["name"], B.id, "replacement of", B.queue[0], "not started: no other board; the arm stays short")
                B.queue.pop(0)
                B.blocked = False
                write_state(T, seg, B)
                continue
            # the final 2.5.3 (M74; Part 4 V3): one extra clean old-code run of the plan's first other board (Bs keep
            # the plan's order). A spacer that is not clean is no spacer: another is made, at most 3; with none clean
            # the replacement is not started and its arm stays short. Part 7: no run is in flight, so the spacer starts
            # after every crash-touched run has ended; a clean one lets every waiting board but its own go on
            sp = others[0]
            clean = False
            for _ in range(3):
                T.log(seg["name"], B.id, "spacer: an old-code run of", sp.id, "between a crash-touched run and its replacement")
                with T.lk:
                    T.sub_no += 1
                fin = run_one(T, seg, sp.id, "old", 0, spacer=True)
                st = spacer_status(T, seg, fin)
                B.notes.append("spacer %s on %s before a replacement (no other board had runs left): %s" % (
                    os.path.basename(fin), sp.id, st))
                if st == "clean":
                    clean = True
                    break
            if not clean:
                B.notes.append("replacement of %s not started: no clean spacer in 3 (2.5.3)" % B.queue[0])
                T.log(seg["name"], B.id, "replacement of", B.queue[0], "not started: no clean spacer in 3")
                B.queue.pop(0)
            B.blocked = False
            if clean:
                for x in waiting[1:]:
                    if x is not sp and x.blocked:
                        x.blocked = False
                        x.notes.append("spacer %s on %s before a replacement (no other board had runs left): clean" % (
                            os.path.basename(fin), sp.id))
                        write_state(T, seg, x)
            write_state(T, seg, B)
            continue
    except BaseException:
        while flight:               # the runs in flight end and are kept before the stop goes up (R105)
            ended()
        T.post.wait_all()           # Part 8 item 3: and their post jobs
        raise
    T.post.drain()                  # Part 8 item 3: every run of the segment kept before anything reads them
    return Bs


# ------------------------------------------------------------------------------------------------------------------

def write_reading(T, res, plan, psha):
    """the reading's records, written: READING.json (with what the driver adds to q2cmp.read's result), the decision
    file DECISION.json (Part 7 item 6, R104) and VERDICT.md. Part 7 (the Part 6 check N8): also the first reading
    when the 2.4.2 extension stopped"""
    out = T.out
    res["plan_sha256"] = psha
    res["ids"] = T.ids                      # Part 5 (final 2.0.4): the plan's two ids, as checked at the gate
    res["judge_code"] = T.judge              # Part 6: the judge repo's code the driver ran, by sha256
    res["preflight"] = {"jenv": {k_: T.preflight["jenv"].get(k_) for k_ in ("differ", "excused", "other")},
                        "pin": {k_: v["problems"] for k_, v in T.preflight["pin"].items()},
                        "record": "PREFLIGHT.json"}      # Part 6 F-07
    # Part 6 F-08 (rule 6 line 4: 'The read-out lists the marked rows per arm. A marked row is read as it is'): the
    # runs marked foreign_load at run time, per arm; the reading above read them as they are
    res["foreign_load"] = foreign_listing(out)
    # Part 10 B4 (1): the read-out names N per segment (and the self-test it equals); DECISION.json leaves it out
    res["parallel"] = {"by_segment": dict(T.par.get("by_segment") or {}), "n": T.par.get("n"),
                       "selftest": T.par.get("selftest")}
    res["test"]["line"] = q2cmp.verdict_line(res)
    res["test"]["line"] += "\nforeign_load runs (RUN_RECORDS rule 6 line 4; read as they are): %s" % (
        "; ".join("%s: %s" % (k_, ", ".join(v)) for k_, v in sorted(res["foreign_load"].items())) or "none")
    # P2 check P4: the reading says which driver (and so which comparator) made it
    res["driver"] = {k: T.driver.get(k) for k in ("sha256", "commit", "clean", "how")}
    write_reading_files(out, res, plan)
    T.log("reading:", res["test"]["line"].replace("\n", " | "))


def write_reading_files(out, res, plan):
    """READING.json, DECISION.json and VERDICT.md (the driver's and q2drive.py reread's writer)"""
    jdump(os.path.join(out, "READING.json"), res)
    # Part 7 item 6 (R104): the decision file, READING.json less the records of the machine and the moment
    with open(os.path.join(out, "DECISION.json"), "wb") as f:
        f.write(q2cmp.decision_bytes(q2cmp.decision(res, plan)))
    with open(os.path.join(out, "VERDICT.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write(res["test"]["line"] + "\n")


def read_jobs(pool):
    """R151: a ReadPool's job records per board: {board: {job: [attempt records], read_attempts: n}}"""
    out = collections.OrderedDict()
    for (job, bid), xs in pool.stats.items():
        out.setdefault(bid, collections.OrderedDict())[job] = xs
    for bid, n in pool.read_attempts.items():
        out.setdefault(bid, collections.OrderedDict())["read_attempts"] = n
    return out


def read_death(T, item):
    """R150: a read worker's death, an item of GATE.json read_workers.rereads (GATE.json written again with it)"""
    T.read_gate.setdefault("rereads", []).append(item)
    if getattr(T, "gate_rec", None) is not None:
        jdump(os.path.join(T.out, "GATE.json"), T.gate_rec)


class RereadT:
    """R150, q2drive.py reread: what ReadPool needs of a test (the plan, the output folder, machine_now's plan)"""

    def __init__(self, plan, out):
        self.plan, self.out = plan, out
        self.logf = os.path.join(out, "LOG.txt")

    def log(self, *a):
        line = "%s %s" % (utc(), " ".join(str(x) for x in a))
        with open(self.logf, "a", encoding="utf-8", newline="\n") as f:
            f.write(line + "\n")
        print(line, flush=True)


def stored_extension(plan, runs_dir):
    """R150 (q2drive.py reread; the coordinator 04:2x, 04:3x): the 2.4.2 extension the stored runs hold, per segment the
    boards whose STATE.json holds an extension record, and every sign that it ended part-way (Part 10 A1): the driver's
    FIRST_READING.json or STOP.json beside the runs, an extended board short of a run its record queued (per arm, the
    runs started after the record's after_start), an extended board with no record in a segment it has runs in.
    -> (OrderedDict {segment: [board ids]}, [board ids, plan order], [signs])"""
    out_dir = os.path.dirname(os.path.abspath(runs_dir))
    segs, signs = collections.OrderedDict(), []
    for seg in plan["segments"]:
        if seg.get("skip"):
            continue
        for b in plan["boards"]:
            bdir = os.path.join(runs_dir, seg["name"], b["id"])
            if not os.path.isdir(os.path.join(bdir, "runs")):
                continue
            rec = q2cmp.extension_record(seg, bdir)
            if rec is None:
                continue
            segs.setdefault(seg["name"], []).append(b["id"])
            after = collections.Counter(r.arm for r in q2cmp.load_runs(bdir)
                                        if isinstance(r.start, int) and r.start > rec["after_start"])
            short = {x: n - after[x] for x, n in collections.Counter(rec["queued"]).items() if after[x] < n}
            if short:
                signs.append("%s %s: the extension record queued %s; runs started after it lack %s" % (
                    seg["name"], b["id"], dict(collections.Counter(rec["queued"])), short))
    ext = [b["id"] for b in plan["boards"] if any(b["id"] in v for v in segs.values())]
    for seg in plan["segments"]:
        if seg.get("skip"):
            continue
        for bid in ext:
            if os.path.isdir(os.path.join(runs_dir, seg["name"], bid, "runs")) and bid not in segs.get(seg["name"], []):
                signs.append("%s %s: extended in another segment, no extension record here" % (seg["name"], bid))
    # R151 (the checker's 甲4): these signs are read with or without a record (an A1 stop may come before extend()
    # writes one): the driver's FIRST_READING.json or STOP.json beside the runs, or its reading of a stopped extension
    for n in ("FIRST_READING.json", "STOP.json"):
        if os.path.lexists(os.path.join(out_dir, n)):
            signs.append("%s beside the runs: the driver did not end its reading (a stop, or a 2.4.2 extension that did "
                         "not end)" % n)
    rd = os.path.join(out_dir, "READING.json")
    if os.path.lexists(rd):
        try:
            stopped = ((jload(rd) or {}).get("extension") or {}).get("stopped")
        except (OSError, ValueError, AttributeError) as e:
            stopped = "READING.json beside the runs cannot be read: %s" % (e,)
        if stopped:
            signs.append("READING.json beside the runs reads a 2.4.2 extension that stopped (%s)" % (stopped,))
    return segs, ext, signs


def cmd_reread(a):
    """R150 (the coordinator 03:5x; the interface sent to J): the reading of a driver output's stored runs again, as the
    driver reads them after its runs: the 2.4.5 self-test (per board) into <out>/selftest, each board's output under
    <out>/read/<pass>/<board>.json (ReadPool: k 0 in this process, k > 0 in k read workers, a dead worker's board read
    again), the combine, and READING.json, DECISION.json and VERDICT.md by the driver's writer; a 2.4.2 output in its
    two passes, FIRST_READING.json written with them once both have ended (R151). REREAD.json and LOG.txt are records
    (times, pids), not compared. Exit 0 / 1 (a test PASS / not), 10 / 11 (a fixture plan), 2 (a stop: STOP.json, no
    reading), 3 (an unexpected error)"""
    out = os.path.abspath(a.out)
    if os.path.exists(out):
        print("exists: %s" % out, file=sys.stderr)
        return 2
    os.makedirs(out)
    T, pool, rc, t0 = None, None, 2, time.time()
    rec = collections.OrderedDict([("format", "q2-reread/1"), ("plan", os.path.abspath(a.plan)),
                                   ("runs", os.path.abspath(a.runs)), ("k", a.read_workers), ("t0", utc())])
    try:
        plan, psha = q2plan.load(a.plan)
        rec["plan_sha256"] = psha
        if a.plan_sha or a.plan_proof:
            g = q2plan.gate(a.plan, expected_sha256=a.plan_sha, git=None,
                            proof=jload(a.plan_proof) if a.plan_proof else None)
            if g["sha256"] != psha:
                raise Stop("the plan changed between the gate (%s) and its reading (%s)" % (g["sha256"], psha))
            bind = psha
        else:
            bind = None         # a diagnostic re-read: the runs are bound by platform and commits only
        rec["runs_bound_to_plan_sha256"] = bind
        T = RereadT(plan, out)
        # R152 (the checker's 丙D1 on a5052df): the driver's rule for the fixture keys reread reads (validate_driver)
        fx_err = reread_fixture_errors(plan)
        if fx_err:
            raise Stop("; ".join(fx_err))
        k = a.read_workers
        if k < 0:
            raise Stop("--read-workers: a whole number >= 0")
        P = a.read_board_peak_bytes
        if P is not None and P < 1:
            raise Stop("--read-board-peak-bytes: P, a whole number of bytes >= 1 (R151; the checker's 丙3)")
        # R152 (the checker's 甲D1 on a5052df): P is the plan's driver.read_board_peak_bytes unless the flag names one;
        # the flag may only raise it
        P_plan = (plan.get("driver") or {}).get("read_board_peak_bytes")
        if P is not None and P_plan is not None and P < P_plan:
            raise Stop("--read-board-peak-bytes %d is below the plan's driver.read_board_peak_bytes %d: the flag may "
                       "only raise P (R152)" % (P, P_plan))
        rec["board_peak_bytes_from"] = ("--read-board-peak-bytes" if P is not None else
                                        "the plan's driver.read_board_peak_bytes" if P_plan is not None else None)
        P = P if P is not None else P_plan
        # R151 (the checker's 甲6 (3)): the cores bound here too: the k read workers within the cores less 2
        cores = machine_now(T)["cores"]
        if k > cores - 2:
            raise Stop("--read-workers %d is above the cores less 2 (%d - 2 = %d; Part 10, R151)" % (k, cores, cores - 2))
        if k > 0 and P is None:
            raise Stop("--read-workers %d with no P: neither --read-board-peak-bytes nor the plan's "
                       "driver.read_board_peak_bytes names one, and R150's k rule needs it (R152)" % k)
        # the hand-out order (R151, 06:4x): the plan's source paths, else the driver's frozen copies beside the runs
        rec["read_gate"] = read_gate(T, k, P, frozen_roots=[os.path.join(os.path.dirname(os.path.abspath(a.runs)),
                                                                         "frozen")])
        rec["read_gate"]["rereads"] = rec["rereads"] = []
        trees = os.path.abspath(a.trees) if a.trees else os.path.join(os.path.dirname(os.path.abspath(a.runs)), "code")
        if any(e.get("mode") == "function" for e in plan.get("by_design") or []):
            q2cmp.load_functions(plan, trees)
        kill, err_hook = read_kill_spec(plan, True), read_error_spec(plan, True)
        T.log("reread: plan", a.plan, psha, "runs", a.runs, "k", k, "P", P, "bound to", bind or "platform and commits")

        def died(item):
            rec["rereads"].append(item)
            jdump(os.path.join(out, "REREAD.json"), rec)
        # R151: k 0 reads through the same ReadPool code in this process (_LocalEx)
        pool = ReadPool(T, k, P=P, log=T.log, on_death=died, kill=kill, code_dir=trees, error=err_hook,
                        order=[x["board"] for x in (rec["read_gate"].get("hand_out") or {}).get("boards") or []])
        if kill and k:
            T.log("test hook Q2DRIVE_TEST_READ_KILL: board %s's read worker ends on its first %d reading attempts" % kill)
        elif kill:
            T.log("test hook Q2DRIVE_TEST_READ_KILL: --read-workers 0, no read worker: not applied")
        if err_hook:
            T.log("test hook Q2DRIVE_TEST_READ_ERROR: the read job %s of board %s raises" % err_hook)
        rb = pool.read_boards
        runs = os.path.abspath(a.runs)
        # the coordinator 04:2x / 04:3x: a 2.4.2 output is read in its two passes; a part-way extension (A1) is refused
        ext_segs, ext_b, signs = stored_extension(plan, runs)
        rec["extension"] = {"segments": ext_segs, "boards": ext_b}
        if signs:
            raise Stop("the stored runs hold a reading the driver did not end (Part 10 A1): %s. reread does not make "
                       "a reading the driver never made (the coordinator 04:3x; R151)" % "; ".join(signs))
        two = bool(ext_b)
        T.log("reread: %s" % ("2.4.2 output, two passes; extended boards %s" % ext_b if two else "one pass"))
        read_start(T, k, P, rec["read_gate"], "first", write=lambda: jdump(os.path.join(out, "REREAD.json"), rec))
        try:
            selftest = q2cmp.selftest(plan, runs, os.path.join(out, "selftest"), board_runner=rb, first=two)
        except SELFTEST_NOT_VOID:
            raise                   # R151 (甲1): a stop stays a stop, no verdict
        except Exception as e:  # noqa: BLE001  (as the driver: a self-test that cannot run is no pass)
            if read_job_error(e):
                raise               # R151 (06:4x): a read job's own error is never a verdict
            selftest = {"ok": None, "why": "the 2.4.5 self-test did not run: %r" % (e,), "planted": []}
        T.log("2.4.5 self-test:", selftest.get("ok"), selftest.get("why"))
        rd1 = os.path.join(out, "read", "first")
        res = q2cmp.read(plan, runs, selftest=selftest, trees=trees, plan_sha=bind, board_reader=rb, read_dir=rd1,
                         first=two)
        res["plan_sha256"] = psha
        void_b = [bid for bid, bo in res["boards"].items()
                  if any(v == "VOID" for k_, v in bo.items() if k_ == "verdict" or k_.startswith("verdict_"))]
        if not two and void_b and not (plan.get("driver") or {}).get("fixture_max_starts"):
            # R151 (the checker's 甲4): the driver extends every VOID board before its verdict (2.4.2) unless a fixture
            # plan's measurement cap holds it (driver.fixture_max_starts); VOID boards with no extension record are an
            # extension that did not start or whose record was never written (A1)
            raise Stop("the first pass reads VOID boards %s and the stored runs hold no 2.4.2 extension record: the "
                       "driver extends every VOID board before its verdict, so its extension did not start or did not "
                       "end (Part 10 A1; R151). reread does not make a reading the driver never made" % void_b)
        first_rec = None
        if two:
            # the driver's 2.4.2 (cmd_run): the VOID boards of the first reading are the extended ones
            if sorted(void_b) != sorted(ext_b):
                raise Stop("the first pass's VOID boards %s are not the boards the stored runs extended %s: the stored "
                           "runs do not reproduce the driver's 2.4.2 extension" % (void_b, ext_b))
            first = {bid: {k_: v for k_, v in res["boards"][bid].items() if k_ == "verdict" or k_.startswith("verdict_")}
                     for bid in void_b}
            res["test"]["line"] = q2cmp.verdict_line(res)
            res["record_only"] = "FIRST_READING.json (q2drive.py reread): the first pass of a 2.4.2 output"
            first_rec = res
            read_start(T, k, P, rec["read_gate"], "second", write=lambda: jdump(os.path.join(out, "REREAD.json"), rec))
            res = q2cmp.read(plan, runs, selftest=selftest, trees=trees, plan_sha=bind, board_reader=rb,
                             read_dir=os.path.join(out, "read", "second"),
                             reuse={b["id"]: os.path.join(rd1, b["id"] + ".json") for b in plan["boards"]
                                    if b["id"] not in void_b})
            res["plan_sha256"] = psha
            res["extension"] = {"boards": void_b, "segments": ext_segs, "first_reading": first,
                                "rule": "final 2.4.2 :416: one more full set under 2.1.1 for every VOID board, once, "
                                        "pooled, read once; it is not a choice: a disk gate that fails during it stops "
                                        "the test (R92)"}
        res["test"]["line"] = q2cmp.verdict_line(res)
        # R151 (the checker's 甲5): FIRST_READING.json only once the second pass has ended, with the others
        if first_rec is not None:
            jdump(os.path.join(out, "FIRST_READING.json"), first_rec)
        write_reading_files(out, res, plan)
        T.log("reading:", res["test"]["line"].replace("\n", " | "))
        if plan.get("fixture"):
            rc = 10 if res["test"].get("fixture_verdict") == "PASS" else 11
        else:
            rc = 0 if res["test"]["verdict"] == "PASS" else 1
    except (Stop, q2plan.PlanError) as e:
        srec = {"stop": str(e), "t": utc()}
        if getattr(e, "memory", None) is not None:
            srec["memory"] = e.memory           # R154 (乙E1): a memory gate's figures and parts
        jdump(os.path.join(out, "STOP.json"), srec)
        if T:
            T.log("STOP", e)
        else:
            print("STOP", e, file=sys.stderr)
        rc = 2
    except Exception as e:  # noqa: BLE001
        import traceback
        jdump(os.path.join(out, "STOP.json"), {"stop": "unexpected error: %r" % (e,), "traceback": traceback.format_exc(),
                                               "t": utc()})
        if T:
            T.log("STOP unexpected error", repr(e))
        rc = 3
    if pool is not None:
        try:
            pool.close()
        except Exception as e:  # noqa: BLE001
            T.log("read workers not closed:", repr(e))
    rec["boards"] = read_jobs(pool) if pool is not None else collections.OrderedDict()
    rec["exit"], rec["wall_s"], rec["t1"] = rc, round(time.time() - t0, 1), utc()
    rec["peak_rss_kb_here"] = peak_rss_kb()
    jdump(os.path.join(out, "REREAD.json"), rec)
    return rc


def extension_stopped(T, res, plan, psha, void_b, first, e):
    """Part 10 A1, B1 (RULES_GAPS 11-17 20:46): the 2.4.2 extension did not end (a stop or any error). The first
    reading is written as a record only, <out>/FIRST_READING.json, its test verdict taken out (first_test_verdict keeps
    what it was, for the record). When a board FAILed in it on any line, the test is FAIL: READING.json, DECISION.json
    and VERDICT.md are written from it with only the FAIL boards, nothing set aside, the test FAIL and the line saying
    the extension stopped. Else nothing of the three is written: the test has no verdict"""
    import copy
    why = "the 2.4.2 extension stopped: %s" % (e if isinstance(e, Stop) else "%s: %s" % (type(e).__name__, e))
    rec = copy.deepcopy(res)
    rec["extension"] = {"boards": void_b, "stopped": why, "first_reading": first,
                        "rule": "Part 10 A1 (MERGED:416, :424, :429): a record only; the test's verdict is FAIL when a "
                                "board FAILed here, else none"}
    rec["test"]["first_test_verdict"] = rec["test"].pop("verdict", None)
    rec["test"]["verdict"] = None
    rec["test"].pop("line", None)
    rec["test"]["record_only"] = "FIRST_READING.json: the reading before the 2.4.2 extension, which did not end"
    jdump(os.path.join(T.out, "FIRST_READING.json"), rec)
    vk = lambda bo: [v for k_, v in bo.items() if k_ == "verdict" or k_.startswith("verdict_")]   # noqa: E731
    fails = [bid for bid, bo in res["boards"].items() if "FAIL" in vk(bo)]
    T.log("2.4.2 extension stopped; FIRST_READING.json written; boards FAILed in it:", fails or "none")
    if not fails:
        T.log("no board FAILed in the first reading: the test has no verdict (no READING.json, DECISION.json or "
              "VERDICT.md; Part 10 A1)")
        return
    res["boards"] = collections.OrderedDict((b, bo) for b, bo in res["boards"].items() if b in fails)
    for bo in res["boards"].values():
        for k_ in [k_ for k_ in bo if (k_ == "verdict" or k_.startswith("verdict_")) and bo[k_] != "FAIL"]:
            bo[k_] = None               # a FAIL board's other lines were not extended either: no PASS or VOID
    for ln, t_ in (res["test"].get("lines") or {}).items():
        t_["boards"] = {b: v for b, v in (t_.get("boards") or {}).items() if b in fails}
        t_["set_aside"], t_["set_aside_qualified"] = [], []
        if t_.get("verdict") is not None:
            t_["verdict"] = "FAIL" if "FAIL" in t_["boards"].values() else None
    res["test"]["set_aside"] = []
    res["test"]["verdict"] = "FAIL"
    if plan.get("fixture"):
        res["test"]["fixture_verdict"], res["test"]["verdict"] = "FAIL", "FIXTURE"
    res["extension"] = {"boards": void_b, "stopped": why, "first_reading": first, "not_read": [
        b for b in void_b if b not in fails], "rule": "Part 10 A1 (MERGED:416, :424, :429): the extension did not end; "
                                                     "a FAIL stands, so the test is FAIL; the boards not FAILed are not "
                                                     "read; nothing set aside"}
    res["test"]["line"] = q2cmp.verdict_line(res)
    write_reading(T, res, plan, psha)


def cmd_run(a):
    out = os.path.abspath(a.out)
    if os.path.exists(out):
        raise SystemExit("exists: %s" % out)
    os.makedirs(out)
    rc = 2
    T = None
    try:
        if PLATFORM == "pc" and not a.git:
            # 2.0.1: on the PC the driver reads the commit itself (the plan is tracked, unchanged, equal to HEAD's blob);
            # a sha256 given by hand is the box's way only
            raise Stop("on the PC the plan gate needs --git (the plan must be shown committed and unchanged at HEAD)")
        # P2 check P4: which driver runs, by its own files and their commit; a driver that is not a commit is refused
        drv = driver_self(a.git)
        if not drv["clean"]:
            raise Stop("the driver files are not one commit (%s): 2.7.1 freezes the board list with the driver's "
                       "commit, so the driver must be named by one" % "; ".join(drv["dirty"]))
        # P2 check P14: without git (the box) the plan gate needs the proof made on the PC (plan-proof below)
        g = q2plan.gate(a.plan, expected_sha256=a.plan_sha, git=a.git,
                        proof=jload(a.plan_proof) if a.plan_proof else None)
        plan, psha = q2plan.load(a.plan)
        if psha != g["sha256"]:
            raise Stop("the plan changed between the gate (%s) and its reading (%s)" % (g["sha256"], psha))
        # re-check Y11: a fixture plan (no test; it may leave out 2.1.3 (b)'s boards) runs only on purpose
        if plan.get("fixture") and not a.fixture:
            raise Stop("the plan is a fixture plan (%s); it runs only with --fixture, and its reading is no test"
                       % plan["fixture"])
        if a.fixture and not plan.get("fixture"):
            raise Stop("--fixture given, but the plan is not a fixture plan")
        shutil.copy2(a.plan, os.path.join(out, "PLAN.json"))
        T = Test(plan, out)
        T.psha = psha
        T.own_pids = own_pids()
        T.test_nokill = bool(a.fixture and plan.get("fixture") and os.environ.get("Q2DRIVE_TEST_NOKILL") == "1")
        if a.fixture and plan.get("fixture"):
            T.max_starts = (plan.get("driver") or {}).get("fixture_max_starts")
        T.fixture_run = bool(a.fixture and plan.get("fixture"))
        T.driver = drv
        T.log("driver", drv["commit"], drv["how"], drv["sha256"])
        T.log("plan", a.plan, "sha256", psha, "gate", g["how"], g.get("commit"))
        platform_ok(plan)
        validate_driver(plan)
        # Part 8 item 3: W, the post jobs' worker processes; Part 7 item 2: N, from the plan, checked against the
        # machine once, before anything of the runs is made
        T.workers = workers_gate(T)
        T.log("workers (Part 8 item 3):", T.workers["n"], T.workers["how"])
        T.read_gate = read_gate(T, T.workers["read_k"], plan["driver"].get("read_board_peak_bytes"),   # R150
                                frozen_roots=[os.path.join(out, "frozen")])
        if "board_peak_bytes" in T.read_gate:
            T.log("read workers (Part 10, R150): k", T.read_gate["k"], "P", T.read_gate["board_peak_bytes"],
                  "available", T.read_gate["mem_available_bytes"])
        else:
            T.log("read workers (Part 10, R150): k", T.read_gate["k"], T.read_gate["how"])
        T.par = parallel_gate(T)
        T.par_n = T.par["n_most"]               # Part 10 B4: the most boards at once in any segment
        T.log("parallel (Part 7): N", T.par_n, "boards at once;", T.par["busy_cores_per_run"], "busy cores per run "
              "(Part 8 item 4: %s) and" % ("%s, sha256 %s" % (T.par["busy_from"]["path"], T.par["busy_from"]["sha256"])
                                          if T.par["busy_from"] else "no measurement"),
              T.par["peak_run_bytes"], "bytes peak per run (%s); machine: %d cores, %d bytes available (%s)" % (
                  T.par["peak_from"], T.par["cores"], T.par["mem_available_bytes"], T.par["machine_how"]))
        # Part 6 (F-05 to F-08): the judge repo's code the driver runs, by the plan's sha256 (the real path: the
        # driver's own commit); F-05: each run's per-job keys are its box/kcfg.py env_for, checked against the plan now
        T.judge = judge_self(T, a.git)
        T.kcfg_keys = sorted(kcfg_env(T, os.path.join(out, "kcfg_check")))
        T.log("judge code", T.judge["root"], T.judge.get("commit"), T.judge["sha256"], "; per-job keys (box/kcfg.py "
              "env_for)", T.kcfg_keys)
        # Part 6 F-08: the rule 6 sampler (box/quiet.py's sample, L's) for the monitor of every run and the box's check
        T.sampler, T.sampler_rec = load_sampler(T)
        T.log("rule 6 sampler", T.sampler_rec, "monitor every", plan["driver"]["monitor"]["every_s"], "s, window",
              plan["driver"]["monitor"]["window_s"], "s; own tree from pid", T.own_pid)
        if not IS_WIN:
            set_subreaper()             # P2 check P7: what a run leaves stays among the driver's descendants
        kc = plan["driver"]["kicad_config"]
        no_links(kc["template"], "driver.kicad_config.template")
        tsha = tree_sha256(tree_hashes(kc["template"]))
        if tsha != kc["template_sha256"]:
            raise Stop("driver.kicad_config.template %s has tree sha256 %s, the plan names %s (the pinned template)" % (
                kc["template"], tsha, kc["template_sha256"]))
        T.kicad_template_language = None
        if PLATFORM == "pc":
            T.kicad_template_language = template_language(kc["template"])
            # Part 4 V16 (ruling (c)): the plan's label passes only byte-equal to the template's; else KiCad is not started
            if plan["driver"]["kicad_lang"].encode("utf-8") != T.kicad_template_language.encode("utf-8"):
                raise Stop("driver.kicad_lang %r is not byte-equal to the template's system.language label %r: on the PC "
                           "the plan writes KiCad's own label (coordinator ruling (c), 11-17); KiCad is not started" % (
                               plan["driver"]["kicad_lang"], T.kicad_template_language))
        T.ids = check_ids(plan)                  # Part 5 (final 2.0.4): the template id and the JENV id
        T.log("2.0.4 ids: template", T.ids["template_id"], "JENV", T.ids["jenv_id"], T.ids["jenv_path"])
        # the code trees, checked against the plan; Part 7 (the Part 6 check N1, N2): before the user-folder check and
        # the pre-flights, which take router code from the old tree's router/py (pinned by driver.trees), never from
        # the router folder beside the judge code
        T.trees, tr = build_trees(T, a.old_tree, a.new_tree)
        T.log("trees: %d files, differ %s, tree sha256 %s" % (tr["files"], tr["differ"], tr["tree_sha256"]))
        kc_ = keep_run(T, os.path.join(out, "code"), "code", remove=False)
        T.log("code trees kept: %d files, %d bytes, %d in the store" % (kc_["files"], kc_["run_bytes"], kc_["stored_bytes"]))
        T.router_py = os.path.join(T.trees["old"], "router", "py")
        # the user's own KiCad folders, checked after every run (the director, 11-16; JM:246; Part 6 F-06: every folder
        # of J's harness/kicad_env.py user_config_dirs, by J's user_config_state); the state at the start is kept
        uk = user_kicad(T)
        T.user_cfg_file = os.path.join(out, "USER_KICAD_START.json")
        jdump(T.user_cfg_file, {"dirs": uk["dirs"], "state": uk["state"], "t": utc(),
                                "how": "the judge repo's harness/kicad_env.py user_config_state (JM:246; Part 6 F-06)"})
        T.user_cfg = {"dirs": uk["dirs"], "entries": len(uk["state"]), "state_file": "USER_KICAD_START.json",
                      "state_sha256": sha_file(T.user_cfg_file)}
        tpl_ = os.path.normcase(os.path.abspath(kc["template"])) + os.sep
        for ud in uk["dirs"]:
            if tpl_.startswith(os.path.normcase(os.path.abspath(ud)) + os.sep):
                raise Stop("driver.kicad_config.template %s is inside the user's own KiCad folder %s (JM:246)" % (
                    kc["template"], ud))
        T.log("KiCad language", plan["driver"]["kicad_lang"], "config template", kc["template"], tsha,
              "user's KiCad folders", uk["dirs"], len(uk["state"]), "entries")
        eb = expected_bytes_gate(T)             # Part 4 V10: before anything of the runs is written
        T.log("expected bytes", eb["plan"]["bytes"], "for", eb["plan"]["runs"], "runs (on-demand cap and extension per "
              "board and segment", eb["runs_per_board_segment"], "+ traced", eb["runs_traced"], "+ spacers",
              eb["plan"]["spacer_runs"], "); free now", eb["free_bytes_now"])
        T.gate_rec = dict(g, plan=os.path.abspath(a.plan), argv=sys.argv, python=PY,
                                                   python_sha256=sha_file(PY), platform=PLATFORM, t0=utc(),
                                                   kicad_lang=plan["driver"]["kicad_lang"],
                                                   kicad_config_template={"path": kc["template"], "tree_sha256": tsha},
                                                   kicad_template_language=T.kicad_template_language,
                                                   user_kicad_config=T.user_cfg, driver=T.driver, own_pids=T.own_pids,
                                                   expected_bytes=eb, ids=T.ids, judge_code=T.judge,
                                                   kcfg_keys=T.kcfg_keys,
                                                   monitor=dict(plan["driver"]["monitor"], sampler=T.sampler_rec),
                                                   parallel=T.par, workers=T.workers,
                                                   store={"pack": store_pack_on(plan), "form": (
                                                       PACK_FORM if store_pack_on(plan) else STORE_FORM)},
                                                   read_workers=T.read_gate)
        jdump(os.path.join(out, "GATE.json"), T.gate_rec)
        sel_b = [x for x in (a.boards or "").split(",") if x]
        sel_s = [x for x in (a.segments or "").split(",") if x]
        check_stored_inputs(plan, sel_s)
        if any(e.get("mode") == "function" for e in plan["by_design"]):
            q2cmp.load_functions(plan, os.path.join(out, "code"))     # refused here, before any run, on a wrong sha256
        T.rec_dir = os.path.join(out, "rec")
        rec = q2rec.install(T.rec_dir, plan["driver"]["real_kicad"], PY)
        # the real programs behind the recorder, by sha256 (the self-tests name the exes they ran)
        rec["real_sha256"] = {p: sha_file(v[0]) for p, v in plan["driver"]["real_kicad"].items() if os.path.isfile(v[0])}
        jdump(os.path.join(out, "REC.json"), rec)
        # Part 5 V14b (2.1.4): the traced runs' child-process tracer, a folder outside every code tree holding only
        # sitecustomize.py (this driver's q2tracesite.py, byte for byte); named by PYTHONPATH in traced runs only
        T.trace_site = os.path.join(out, "trace_site")
        os.makedirs(T.trace_site)
        shutil.copyfile(os.path.join(HERE, "q2tracesite.py"), os.path.join(T.trace_site, "sitecustomize.py"))
        T.trace_site_sha = sha_file(os.path.join(T.trace_site, "sitecustomize.py"))
        if T.trace_site_sha != T.driver["sha256"].get("q2tracesite.py"):
            raise Stop("trace_site/sitecustomize.py is not the driver's q2tracesite.py")
        for s in plan["driver"].get("stubs") or []:
            T.stubs[s["name"]] = make_stub(T, s)
        struck = q2plan.struck_out(plan)          # check Y6: the comparator's rule, from one place
        # Part 6 F-07 (MERGED:232): JUDGE_MERGED 3.7's and 1.8's pre-flights, before the first run
        # Part 7 (the Part 6 check N13): the pre-flight may start KiCad to measure; the user's folders are compared
        # right after it, before any run (JM:246). Part 10 B3 (RULES_GAPS 11-17 20:46): in a finally, so a pre-flight
        # that stops is compared too, and a difference is named in that stop
        try:
            T.preflight = preflights(
                T, [s for s in plan["segments"] if not s.get("skip") and not (sel_s and s["name"] not in sel_s)],
                lambda s: [b["id"] for b in plan["boards"] if (not sel_b or b["id"] in sel_b)
                           and (b["id"], s["name"]) not in struck])
        except BaseException as e:
            try:
                check_user_config(T, "the pre-flight (JUDGE_MERGED 3.7, 1.8)")
            except Stop as u:
                raise Stop("the pre-flight stopped: %s; and %s" % (e, u)) from e
            raise
        check_user_config(T, "the pre-flight (JUDGE_MERGED 3.7, 1.8)")
        T.log("pre-flights (JUDGE_MERGED 3.7, 1.8): JENV items differing", T.preflight["jenv"]["differ"], "excused "
              "(KiCad program paths)", T.preflight["jenv"]["excused"], "; pin", {k_: v["problems"] for k_, v in
                                                                                 T.preflight["pin"].items()})
        T.post = Post(T, T.workers["n"])        # Part 8 item 3: the runs' post jobs (after the code trees are kept)
        kill = read_kill_spec(plan, T.fixture_run)
        # Part 10: the reading per board in k worker processes; R150: a dead worker's board read again (ReadPool);
        # R151: at k 0 the same ReadPool code in the driver's own process
        err_hook = read_error_spec(plan, T.fixture_run)
        T.readers = ReadPool(T, T.workers["read_k"], P=plan["driver"].get("read_board_peak_bytes"), log=T.log,
                             on_death=lambda it: read_death(T, it), kill=kill, error=err_hook,
                             order=[x["board"] for x in (T.read_gate.get("hand_out") or {}).get("boards") or []])
        if kill and T.workers["read_k"]:
            T.log("test hook Q2DRIVE_TEST_READ_KILL: board %s's read worker ends on its first %d reading attempts" % kill)
        elif kill:
            T.log("test hook Q2DRIVE_TEST_READ_KILL: driver.read_workers 0, no read worker: not applied")
        if err_hook:
            T.log("test hook Q2DRIVE_TEST_READ_ERROR: the read job %s of board %s raises" % err_hook)
        run_segs = []
        for seg in plan["segments"]:
            if seg.get("skip") or (sel_s and seg["name"] not in sel_s):
                T.log("segment", seg["name"], "not run", "(skip: %s)" % seg["skip"]["why"] if seg.get("skip") else "(not selected)")
                continue
            boards = [b["id"] for b in plan["boards"] if (not sel_b or b["id"] in sel_b)
                      and (b["id"], seg["name"]) not in struck]
            for bid in boards:
                freeze_inputs(T, seg, bid)
            T.log("segment", seg["name"], "boards", boards)
            run_segment(T, seg, boards)
            run_segs.append(seg)
        # the final 2.4.5 (Part 5): before the verdict is read, one planted copy of an old run per planted change, each
        # read alone against the board's old runs; kept under <out>/selftest. Any result but ok true makes the test VOID
        T.post.drain()                          # Part 8 item 3: every run kept before the self-test and the reading
        rb = T.readers.read_boards
        rk_, rp_ = T.workers["read_k"], plan["driver"].get("read_board_peak_bytes")
        # R151 (the checker's 甲6 (2)): the k rule again as the reading starts
        read_start(T, rk_, rp_, T.read_gate, "first", write=lambda: jdump(os.path.join(out, "GATE.json"), T.gate_rec))
        try:
            # R150 (C4): each board's part in its read worker (k > 0) or here, the choices and the result from those
            selftest = q2cmp.selftest(plan, os.path.join(out, "runs"), os.path.join(out, "selftest"), board_runner=rb)
        except SELFTEST_NOT_VOID:
            raise                               # R150-R151 (甲1): a stop stays a stop, no verdict, VOID included
        except Exception as e:  # noqa: BLE001  (a self-test that cannot run is no pass: the test reads VOID)
            if read_job_error(e):
                raise                           # R151 (06:4x): a read job's own error is never a verdict
            selftest = {"ok": None, "why": "the 2.4.5 self-test did not run: %r" % (e,), "planted": []}
        T.log("2.4.5 self-test:", selftest.get("ok"), selftest.get("why"))
        if os.path.isdir(os.path.join(out, "selftest")):
            keep_run(T, os.path.join(out, "selftest"), "selftest", remove=False)
        rd1 = os.path.join(out, "read", "first")
        res = q2cmp.read(plan, os.path.join(out, "runs"), selftest=selftest, trees=os.path.join(out, "code"),
                         plan_sha=psha, board_reader=rb, read_dir=rd1)
        # the final 2.4.2 (M72; Part 4 V8): every VOID board (on any of its lines) gets its one extension before the
        # verdict is written, and the pooled runs are read once. Not for a fixture plan's measurement cap
        void_b = [bid for bid, bo in res["boards"].items()
                  if any(v == "VOID" for k_, v in bo.items() if k_ == "verdict" or k_.startswith("verdict_"))]
        if void_b and not T.max_starts:
            T.log("2.4.2: VOID boards after the first reading", void_b, "- one extension each, pooled")
            # Part 6 V10 / F-09 (R92; MERGED:416 'it is not a choice'): every VOID board is extended; the extension's
            # runs meet the disk gate before each run like any run, and when the space is short the test stops there
            first = {bid: {k_: v for k_, v in res["boards"][bid].items() if k_ == "verdict" or k_.startswith("verdict_")}
                     for bid in void_b}
            T.log("2.4.2: the first reading's verdicts of those boards", first)
            T.in_extension = True
            try:
                if plan["driver"].get("fixture_extension_error") and T.fixture_run:
                    raise OSError("fixture_extension_error: an error as the 2.4.2 extension starts (a fixture plan's "
                                  "test hook, Part 10 B1)")
                done = {s["name"]: extend(T, s, void_b) for s in run_segs}
            except ReadStop:
                raise                   # R150-R151: the reading's own means failing are never a verdict; not A1's way
            except Exception as e:  # noqa: BLE001  (Part 10 B1: any error, not only a stop, takes A1's way, then goes up)
                if read_job_error(e):
                    raise               # R151 (06:4x): a read job's own error (more controls) is never a verdict
                                        # either: not A1's way, no FIRST_READING.json
                # Part 10 A1 (RULES_GAPS 11-17 20:46; MERGED:416, :424, :429; R92 rewritten again): the extension did
                # not end, so the first reading is a record only (FIRST_READING.json). A board that FAILed in it makes
                # the test FAIL (:429, a FAIL stands): READING.json, DECISION.json and VERDICT.md say FAIL, with the
                # FAIL boards only and nothing set aside. Else the test has no verdict: none of the three is written,
                # no PASS, no VOID. The error is then recorded as any (STOP.json; exit 2 for a stop, 3 otherwise)
                extension_stopped(T, res, plan, psha, void_b, first, e)
                raise
            T.in_extension = False
            read_start(T, rk_, rp_, T.read_gate, "second", write=lambda: jdump(os.path.join(out, "GATE.json"), T.gate_rec))
            # R150 (C10): the second reading reads the extended boards again; every other board's first output stands
            res = q2cmp.read(plan, os.path.join(out, "runs"), selftest=selftest, trees=os.path.join(out, "code"),
                             plan_sha=psha, board_reader=rb, read_dir=os.path.join(out, "read", "second"),
                             reuse={b["id"]: os.path.join(rd1, b["id"] + ".json") for b in plan["boards"]
                                    if b["id"] not in void_b})
            res["extension"] = {"boards": void_b, "segments": done, "first_reading": first,
                                "rule": "final 2.4.2 :416: one more full set under 2.1.1 for every VOID board, once, "
                                        "pooled, read once; it is not a choice: a disk gate that fails during it stops "
                                        "the test (R92)"}
        write_reading(T, res, plan, psha)
        if os.path.isdir(os.path.join(out, "frozen")):
            keep_run(T, os.path.join(out, "frozen"), "frozen", remove=False)
        # P2 check P13: a fixture plan's reading is no test: exit 10 (its reading PASS) or 11; a test exits 0 or 1
        if plan.get("fixture"):
            rc = 10 if res["test"].get("fixture_verdict") == "PASS" else 11
        else:
            rc = 0 if res["test"]["verdict"] == "PASS" else 1
    except (Stop, q2plan.PlanError) as e:
        srec = {"stop": str(e), "t": utc()}
        if getattr(e, "memory", None) is not None:
            srec["memory"] = e.memory           # R154 (乙E1): a memory gate's figures and parts
        jdump(os.path.join(out, "STOP.json"), srec)
        if T:
            T.log("STOP", e)
        else:
            print("STOP", e, file=sys.stderr)
        stop_compare(T, out, srec)      # G1 (JM:246): once a run started, STOP.json user_config
        rc = 2
    except Exception as e:  # noqa: BLE001  (P2 check P8: an error the driver does not foresee is no FAIL or VOID)
        import traceback
        srec = {"stop": "unexpected error: %r" % (e,), "traceback": traceback.format_exc(), "t": utc()}
        jdump(os.path.join(out, "STOP.json"), srec)
        if T:
            T.log("STOP unexpected error", repr(e))
        else:
            print("STOP unexpected error", repr(e), file=sys.stderr)
        stop_compare(T, out, srec)      # G1, as above (a worker's error, BrokenProcessPool, comes here)
        rc = 3
    # Part 8 item 3: every post job ended and the worker processes gone before the records of the end are written; a
    # job that failed after the last barrier is named in LOG.txt (the reading, if written, read only kept runs)
    if T is not None and T.post is not None:
        try:
            T.post.close()
            for e in T.post.errors:
                T.log("post job failed:", e["seg"], e["board"], e["dir"], e["why"])
        except Exception as e:  # noqa: BLE001
            T.log("post jobs not closed:", repr(e))
    if T is not None and getattr(T, "readers", None) is not None:
        try:
            T.readers.close()                   # Part 10: the read workers gone
        except Exception as e:  # noqa: BLE001
            T.log("read workers not closed:", repr(e))
        # R151 (甲6 (4)): each read job's record, the units cache let go at its end; with k > 0 or P (not sw_off's k 0)
        if "board_peak_bytes" in (getattr(T, "read_gate", None) or {}):
            try:
                jdump(os.path.join(out, "READ_JOBS.json"), collections.OrderedDict([
                    ("format", "q2-read-jobs/1"), ("k", T.read_gate["k"]), ("boards", read_jobs(T.readers)),
                    ("how", "per board and job, each attempt that ended with a result: {attempt, slot, pid, wall_s, "
                            "peak_rss_kb (the process's peak so far), cache_entries_at_start, cache_entries_released, "
                            "rss_after_release_kb}; read_attempts: read_board jobs started (R151)")]))
            except Exception as e:  # noqa: BLE001  (a record only)
                T.log("READ_JOBS.json not written:", repr(e))
    # Part 8 item 4 (R118): every run's busy cores and the largest peak, for a later plan's driver.parallel (busy_from);
    # a stop included, once runs were made
    if T is not None and T.busy:
        try:
            jdump(os.path.join(out, "BUSY.json"), busy_doc(T.busy, PLATFORM, getattr(T, "psha", None), utc()))
            T.log("BUSY.json: %d runs, largest peak %d busy cores" % (
                len(T.busy), max(v["peak_ceil"] for v in T.busy.values())))
        except Exception as e:  # noqa: BLE001
            T.log("BUSY.json not written:", repr(e))
    # Part 6 R91 (final 2.0.5 "Pulled"; the coordinator's item 3): the pull list, at the end, once runs were kept (a stop
    # included: what was kept is pulled as well)
    if os.path.isdir(os.path.join(out, "runs")):
        try:
            P = q2restore.write_pull(out)
            if T:
                T.log("PULL.json:", P["counts"], P["bytes"], "bytes")
        except Exception as e:  # noqa: BLE001  (the reading stands; the pull list can be made again by q2restore.py)
            if T:
                T.log("PULL.json not written:", repr(e))
    return rc


def main(argv):
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("run")
    for k in ("--plan", "--out", "--old-tree", "--new-tree"):
        r.add_argument(k, required=True)
    r.add_argument("--plan-sha")
    r.add_argument("--plan-proof", help="the box (no git): the plan's proof, made on the PC by plan-proof (P2 check P14)")
    r.add_argument("--git")
    r.add_argument("--fixture", action="store_true", help="run a fixture plan (key 'fixture'); its reading is no test")
    r.add_argument("--boards")
    r.add_argument("--segments")
    pp = sp.add_parser("plan-proof", help="on the PC: write the proof that the plan is committed, for the box's gate")
    pp.add_argument("--plan", required=True)
    pp.add_argument("--git", required=True)
    pp.add_argument("--out", required=True)
    rr = sp.add_parser("reread", help="R150: read a driver output's stored runs again, single-process (k 0) or per board "
                                      "in k read workers; READING.json, DECISION.json, VERDICT.md as the driver writes them")
    for k in ("--plan", "--runs", "--out"):
        rr.add_argument(k, required=True)
    rr.add_argument("--read-workers", type=int, required=True)
    rr.add_argument("--plan-sha")
    rr.add_argument("--plan-proof")
    rr.add_argument("--trees", help="the code trees old/ and new/ (default <runs>/../code)")
    rr.add_argument("--read-board-peak-bytes", type=int)
    bc = sp.add_parser("busy-collect", help="R154: BUSY.json (q2-busy/2) from a driver output's stored runs folder "
                                            "(<out>/runs), with the driver's own writer; reads only")
    bc.add_argument("--runs", required=True)
    bc.add_argument("--out", required=True)
    a = ap.parse_args(argv[1:])
    if a.cmd == "reread":
        return cmd_reread(a)
    if a.cmd == "busy-collect":
        return cmd_busy_collect(a)
    if a.cmd == "plan-proof":
        if os.path.exists(a.out):
            raise SystemExit("exists: %s" % a.out)
        try:
            proof = q2plan.make_proof(a.plan, a.git)
        except q2plan.PlanError as e:
            print("STOP", e, file=sys.stderr)
            return 2
        jdump(a.out, proof)
        print("plan proof: commit %s, path %s, %d objects -> %s" % (proof["commit"], proof["path"], len(proof["objects"]), a.out))
        return 0
    return cmd_run(a)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
