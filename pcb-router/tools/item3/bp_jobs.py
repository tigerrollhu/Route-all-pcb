"""Item 3 BUSPLAN phase A: the jobs, one at a time, each through bp_job.ps1 (quiet check first: by CPU and memory for a
timed step, memory only for an untimed one (coordinator 11-16 14:25 PT); RUNARGS.txt; never killed).
design\\ITEM3_BUILD_BRIEF.md; design\\ITEM3_HARD_FABLE.md 5.2, 5.4, 2.4.
Classes: timed = S1 (ident1, ident1m, ident2), bus_plan.py (leak), S3 (tbp0_s3): each runs under a time limit that
contention could hit. Untimed = cargo build, tune_prep (groups, leak's groups files), bp_ident.py, bp_c0.py.

  venv python -I bp_jobs.py <set> [--only H20,H21] [--dry]

Sets (D = C:\\Users\\notin\\pcb-route-data\\runs\\busplan):
  export      git archive of router py at a commit -> D\\code\\<tag>\\py (frozen code; no run)
  build       cargo build --release --offline --locked of router_busplan\\rs (83cada5's rs) -> D\\exe\\pcbr_83cada5.exe
  ident1      5.2 item 1: switch unset, S1 on the 9 boards with the busplan tree -> D\\ident1\\<H>
  ident1m     the same with master 83cada5's py (a board that differs from its stored row) -> D\\ident1m\\<H>
  ident2      5.2 item 2: PCBR_BUSPLAN = a plan with no MEMBER line, development boards only -> D\\ident2\\<H>
  groups      tune_prep --own --drop-pairs for the development boards -> D\\groups\\<H>\\tune_groups.txt
  leak        5.2 items 3, 4 and the end-to-end fixture: bus_plan.py on H18 (fewest pads of the development boards),
              arms a (as is), b (judge side absent: K9 copy with constraints\\report.json and hard.kicad_dru only, board
              dir copy), c (board dir copy with an altered human.routes), a2 (arm a again) -> D\\leak\\<arm>
  tbp0_read   T-BP0 read-out (bp_c0.py) -> D\\tbp0\\read[_<tag>]; ident_read: bp_ident.py -> D\\ident_read\\<tag>
  tbp0_s3     T-BP0's two S3 set-up calls (H21, H22, PCBR_NECK_FIXED=2; m6_solojob.ps1's call) -> D\\tbp0\\solo\\<H>_n2
Every set refuses a test board where the brief forbids it (design\\ITEM3_BOARDS.md). PC schedule (director 11-16): a
timed set (S1, planner, S3) waits until D:\\fuether\\pcb-family\\PC_TIMED_SLOT.txt's last line reads FREE and the PC is
quiet, appends BUSY BUSPLAN-builder <start PT> <expected end PT>, and appends FREE BUSPLAN-builder <PT> when it ends;
every heavy job also waits inside bp_job.ps1 while another session's BUSY line is last.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

GIT = r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe"
PY = r"C:\Users\notin\pcb-route-data\venv\Scripts\python.exe"
D = r"C:\Users\notin\pcb-route-data\runs\busplan"
M6 = r"C:\Users\notin\pcb-route-data\runs\e1_m6_762180c\e1_m6_762180c\m6"
R = r"C:\Users\notin\pcb-route-data\runs\m6"
K9 = r"C:\Users\notin\pcb-route-data\boards\hardtier_k9"
ROUTER = r"D:\fuether\pcb-route\router"
WT = r"D:\fuether\pcb-route\router_busplan"
HERE = os.path.dirname(os.path.abspath(__file__))
JOB = os.path.join(HERE, "bp_job.ps1")
S3EXE = os.path.join(R, "exe", "pcbr_835c240_lencap.exe")
EXE = os.path.join(D, "exe", "pcbr_83cada5.exe")
CARGO = r"C:\Users\notin\.cargo\bin\cargo.exe"
DEV = ["H01", "H02", "H13", "H15", "H18"]
TEST = ["H20", "H21", "H22", "H07"]
ALL9 = ["H20", "H21", "H22", "H07", "H01", "H02", "H13", "H15", "H18"]
ESC_ENV = {"PCBR_ESC_L0FB": "1", "PCBR_ESC_PULL": "1", "PCBR_ESC_VSIZE": "1", "PCBR_ESC_THERMAL": "0",
           "PCBR_ESC_LAT": "auto", "PCBR_ROLES": "interim"}
UNSET_S1 = ["PCBR_BUSPLAN", "PCBR_HUMAN_REF", "PCBR_ESC_A17", "PCBR_ESC_NETW", "PCBR_ESC_LAYERS", "PCBR_ESC_ROUNDS",
            "PCBR_ESC_DEEPEN", "PCBR_ESC_L0CHK", "PCBR_ESC_STUBH", "PCBR_ESC_EXITW", "PCBR_ESC_R0", "PCBR_ESC_HW",
            "PCBR_ESC_BOXNECK", "PCBR_BGA_MINVIA", "PCBR_ESC_MEMBERS", "PCBR_GROUPS_ONLY", "PCBR_LONGPORT"]
UNSET_S3 = ["PCBR_NECK_FIXED", "PCBR_TUNE_DEBUG", "PCBR_TUNE_DEBUG_NET", "PCBR_GROUPS_TRIM", "PCBR_GROUPS_LANES",
            "PCBR_GROUPS_LANES_DMULT", "PCBR_GROUPS_ROUNDS", "PCBR_ONLY", "PCBR_LENCAP", "PCBR_RESERVE_ORDER",
            "PCBR_TUNE_CLAIM", "PCBR_GROUPS_ONLY", "PCBR_SHORTPORT", "PCBR_LONGPORT", "PCBR_BIG", "PCBR_ATTEMPTS",
            "PCBR_NEGFRAC", "PCBR_MAXITER", "PCBR_NEGONLY", "PCBR_BACKSTOP", "PCBR_WORKSCALE", "PCBR_HUMAN_REF",
            "PCBR_BUSPLAN"]

SLOT = r"D:\fuether\pcb-family\PC_TIMED_SLOT.txt"
QUIET = os.path.join(HERE, "quiet_check.ps1")


def slot_last():
    if not os.path.exists(SLOT):
        return ""
    ls = [l.strip() for l in open(SLOT, encoding="utf-8-sig", errors="replace") if l.strip() and not l.startswith("#")]
    return ls[-1] if ls else ""


def pt(t=None):
    return time.strftime("%Y-%m-%d %H:%M PT", time.localtime(t))


def slot_busy(expected_min, what, dry=False):
    """the director's PC schedule (11-16): before a timed set, wait until the last line reads FREE and the CPU quiet
    check passes, then append `BUSY BUSPLAN-builder <start PT> <expected end PT>` (only when the last line reads FREE)"""
    if dry:
        return
    while True:
        last = slot_last()
        if last.startswith("FREE"):
            rc = subprocess.call(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", QUIET, "-Log",
                                  os.path.join(D, "slot_FOREIGN.log"), "-Label", "before BUSY line (%s)" % what,
                                  "-Exclude", str(os.getpid())], stdout=subprocess.DEVNULL)
            if rc == 0 and slot_last().startswith("FREE"):
                now = time.time()
                line = "BUSY BUSPLAN-builder %s %s" % (pt(now), pt(now + 60 * expected_min))
                with open(SLOT, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
                log("slot: %s (%s)" % (line, what))
                return
            # a failed quiet check: the next one in 10 min (coordinator 11-16 14:25 PT: re-check every 10-15 min)
            time.sleep(600)
            continue
        time.sleep(60)


def slot_free(what, dry=False):
    if dry:
        return
    line = "FREE BUSPLAN-builder %s" % pt()
    with open(SLOT, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    log("slot: %s (%s)" % (line, what))


def rdir(h):
    return next(os.path.join(M6, "router_dirs", d) for d in os.listdir(os.path.join(M6, "router_dirs")) if d.startswith(h + "_"))


def log(s):
    os.makedirs(D, exist_ok=True)
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), s)
    print(line, flush=True)
    with open(os.path.join(D, "jobs.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def job(out, exe, args, env=None, unset=(), label="", timeout_min=30, stdout_name="stdout.txt", stderr_name="stderr.txt",
        cwd="", dry=False, slot="heavy", klass="timed"):
    """klass (coordinator's ruling 11-16 14:25 PT): "timed" = full quiet check (rule 6 CPU guards) before the start;
    "untimed" = memory gates only (no time it records is read by a line, cap or report, and no time limit can cut it
    short). Both wait on another session's BUSY line in PC_TIMED_SLOT.txt."""
    assert klass in ("timed", "untimed")
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", JOB, "-Out", out, "-Exe", exe,
           "-ArgsJson", json.dumps(args), "-EnvJson", json.dumps(env or {}), "-Unset", ",".join(unset), "-Label", label,
           "-TimeoutMin", str(timeout_min), "-StdoutName", stdout_name, "-StderrName", stderr_name, "-Slot", slot,
           "-Class", klass]
    if cwd:
        cmd += ["-Cwd", cwd]
    log("start [%s] %s -> %s" % (klass, label, out))
    if dry:
        log("  dry: %s" % json.dumps(args))
        return 0
    t = time.time()
    rc = subprocess.call(cmd)
    log("end %s rc=%s %.1fs" % (label, rc, time.time() - t))
    return rc


def export(commit, tag):
    """frozen copy at a commit, M6's layout (R\\s0\\code): <tag>\\router\\py (git archive of router py) and
    <tag>\\constraints (a copy of the judge-side constraints folder, untracked; tune_prep.py imports hardrules.py
    from <py>\\..\\..\\constraints)"""
    import hashlib
    dst = os.path.join(D, "code", tag)
    if os.path.exists(dst):
        log("export %s exists" % dst)
        return dst
    os.makedirs(os.path.join(dst, "router"))
    tar = os.path.join(D, "code", tag + ".tar")
    subprocess.check_call([GIT, "-C", ROUTER, "archive", "--format=tar", "-o", tar, commit, "py"])
    subprocess.check_call(["tar", "-xf", tar, "-C", os.path.join(dst, "router")])
    src = r"D:\fuether\pcb-route\constraints"
    shutil.copytree(src, os.path.join(dst, "constraints"), ignore=shutil.ignore_patterns("__pycache__", "*.log"))
    hr = hashlib.sha256(open(os.path.join(src, "hardrules.py"), "rb").read()).hexdigest()
    with open(os.path.join(dst, "FROZEN.txt"), "w", encoding="utf-8") as f:
        f.write("router %s py (git archive) in router\\py; constraints copied from %s (hardrules.py sha256 %s) (%s)\n" % (
            commit, src, hr, time.strftime("%Y-%m-%d %H:%M:%S")))
    log("export %s -> %s" % (commit, dst))
    return dst


def s1_job(code, h, out, plan=None, dry=False, label=""):
    env = dict(ESC_ENV, PCBR_ESCAPE_EXE=EXE, PCBR_CHECK_EXE=EXE)
    if plan:
        env["PCBR_BUSPLAN"] = plan
    unset = [k for k in UNSET_S1 if not (plan and k == "PCBR_BUSPLAN")]
    return job(out, PY, ["-I", os.path.join(code, "router", "py", "plan_escape.py"), "run", rdir(h), out, "--variant", "strict"],
               env, unset, label or ("S1 %s %s" % (h, os.path.basename(code))), 30, dry=dry)




def leak_arms(code, h, base, arms, dry):
    for arm in arms:
        od = os.path.join(D, "leak", arm)
        bd = base
        env = {}
        if arm in ("b", "c"):
            # a copy of the board dir (S0 762180c, no human.routes) under the same dir name
            bd = os.path.join(D, "leak", "boards_" + arm, os.path.basename(base))
            if not os.path.exists(bd):
                shutil.copytree(base, bd)
            if arm == "c":
                with open(os.path.join(bd, "human.routes"), "w", encoding="ascii", newline="\n") as f:
                    f.write("PCBR-ROUTES 1\nSOURCE 0000000000000000\nSTAGE human\n"
                            "T 1 0 0 100000 - 0 0 1000000 1000000\nEND\n")
            if arm == "b":
                k9b = os.path.join(D, "leak", "k9_b")
                slug = next(d for d in os.listdir(K9) if d.startswith("18_"))
                cdir = os.path.join(k9b, slug, "constraints")
                if not os.path.exists(cdir):
                    os.makedirs(cdir)
                    for fn in ("report.json", "hard.kicad_dru"):
                        shutil.copyfile(os.path.join(K9, slug, "constraints", fn), os.path.join(cdir, fn))
                env["PCBR_TUNE_K9"] = k9b
        # the arm's own groups file (tune_prep --own --drop-pairs), then the planner
        gout = os.path.join(D, "leak", "groups_" + arm)
        job(gout, PY, ["-I", os.path.join(code, "router", "py", "tune_prep.py"), bd, gout, "--own", "--drop-pairs"], env,
            ["PCBR_HUMAN_REF"] + ([] if "PCBR_TUNE_K9" in env else ["PCBR_TUNE_K9"]), "leak %s tune_prep" % arm, 30,
            dry=dry, slot="light", klass="untimed")
        # the S3 set-up calls (K4, K5) come after the compared files (bus_plan.txt, escape.routes): arm a only
        job(od, PY, ["-I", os.path.join(code, "router", "py", "bus_plan.py"), bd, os.path.join(gout, "tune_groups.txt"), od,
                     "--ref", os.path.join(D, "ident1", h), "--s1-exe", EXE, "--s3-exe", S3EXE]
            + ([] if arm == "a" else ["--no-s3"]),
            {"PCBR_ROLES": "interim"}, UNSET_S1, "leak %s bus_plan %s" % (arm, h), 30, dry=dry)


def tbp0_s3(boards, dry):
    for h in boards:
        s0 = os.path.join(R, "s0", "%s_s0" % h)
        out = os.path.join(D, "tbp0", "solo", "%s_n2" % h)
        env = {"PCBR_DEBUG": "1", "PCBR_ROLES": "interim", "PCBR_SEED0": "0", "PCBR_ONLY": os.path.join(s0, "only_1.txt"),
               "PCBR_LENCAP": os.path.join(R, "s5", "lencap", "%s.lencap.txt" % h), "PCBR_NECK_FIXED": "2"}
        job(out, S3EXE, ["detail", os.path.join(s0, "board_s3.pcbr"), os.path.join(out, "s3_1.routes"), "--threads", "2",
                         "--time-limit", "240", "--pre", os.path.join(s0, "pre_s3.routes")],
            env, [k for k in UNSET_S3 if k not in env], "T-BP0 S3 set-up %s neck 2" % h, 30, "s3_1.out", "s3_1.log", dry=dry)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("set")
    ap.add_argument("--only", default="")
    ap.add_argument("--commit", default="")
    ap.add_argument("--tag", default="")
    ap.add_argument("--code", default="", help="frozen code dir (D\\code\\<tag>) for S1 / planner jobs")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)
    only = [x for x in a.only.split(",") if x]
    s = a.set
    code = a.code
    if s == "export":
        export(a.commit, a.tag)
        return 0
    if s == "build":
        # heavy, not timed: waits while the PC slot reads BUSY (bp_job.ps1), writes no BUSY line
        out = os.path.join(D, "build_83cada5" + ("_" + a.tag if a.tag else ""))
        tgt = r"C:\Users\notin\pcb-route-data\code\target_busplan_83cada5"
        rc = job(out, CARGO, ["build", "--release", "--offline", "--locked", "-j", "4", "--manifest-path",
                              os.path.join(WT, "rs", "Cargo.toml")], {"CARGO_TARGET_DIR": tgt, "CARGO_BUILD_JOBS": "4"},
                 [], "cargo build busplan rs (83cada5 rs tree)", 60, cwd=os.path.join(WT, "rs"), dry=a.dry, klass="untimed")
        if rc == 0 and not a.dry:
            os.makedirs(os.path.dirname(EXE), exist_ok=True)
            if os.path.exists(EXE):
                raise SystemExit("%s exists" % EXE)
            shutil.copyfile(os.path.join(tgt, "release", "pcbr.exe"), EXE)
            import hashlib
            hh = hashlib.sha256(open(EXE, "rb").read()).hexdigest()
            with open(EXE + ".sha256.txt", "w", encoding="ascii") as f:
                f.write("%s  pcbr_83cada5.exe (router_busplan rs at busplan, rs tree = master 83cada5)\n" % hh)
            log("exe %s sha256 %s" % (EXE, hh))
        return rc
    # timed sets: one BUSY line before the set (when the slot reads FREE and the PC is quiet), FREE after it
    if s in ("ident1", "ident1m"):
        boards = only or ALL9
        slot_busy(4 * len(boards), s, a.dry)
        try:
            for h in boards:
                s1_job(code, h, os.path.join(D, s, h), dry=a.dry,
                       label="%s S1 switch unset %s (%s)" % (s, h, os.path.basename(code)))
        finally:
            slot_free(s, a.dry)
        return 0
    if s == "ident2":
        plan = os.path.join(D, "ident2", "empty_plan.txt")
        os.makedirs(os.path.dirname(plan), exist_ok=True)
        if not os.path.exists(plan):
            with open(plan, "w", encoding="ascii", newline="\n") as f:
                f.write("PCBR-BUSPLAN 1\n# 5.2 item 2: a plan with no MEMBER line\nEND\n")
        boards = only or DEV
        if set(boards) & set(TEST):
            raise SystemExit("ident2 does not run on a test board (brief: an empty plan still sets the switch)")
        slot_busy(4 * len(boards), s, a.dry)
        try:
            for h in boards:
                s1_job(code, h, os.path.join(D, "ident2", h), plan=plan, dry=a.dry, label="ident2 S1 empty plan %s" % h)
        finally:
            slot_free(s, a.dry)
        return 0
    if s == "groups":
        boards = only or DEV
        if set(boards) & set(TEST):
            raise SystemExit("groups: the test boards' groups files are the stored ones (R\\s0\\<H>_s0)")
        for h in boards:
            out = os.path.join(D, "groups", h)
            job(out, PY, ["-I", os.path.join(code, "router", "py", "tune_prep.py"), rdir(h), out, "--own", "--drop-pairs"],
                {}, ["PCBR_HUMAN_REF", "PCBR_TUNE_K9"], "tune_prep --own --drop-pairs %s" % h, 30, dry=a.dry, slot="light",
                klass="untimed")
        return 0
    if s == "leak":
        h = "H18"
        arms = only or ["a", "b", "c", "a2"]
        slot_busy(sum(25 if x == "a" else 15 for x in arms), s, a.dry)
        try:
            leak_arms(code, h, rdir(h), arms, a.dry)
        finally:
            slot_free(s, a.dry)
        return 0
    if s == "tbp0_s3":
        boards = only or ["H21", "H22"]
        slot_busy(6 * len(boards), s, a.dry)
        try:
            tbp0_s3(boards, a.dry)
        finally:
            slot_free(s, a.dry)
        return 0
    if s == "tbp0_read":
        out = os.path.join(D, "tbp0", "read" + (a.tag and "_" + a.tag))
        return job(out, PY, ["-I", os.path.join(HERE, "bp_c0.py"), "--code", os.path.join(code, "router", "py"), "--out", out],
                   {}, ["PCBR_HUMAN_REF", "PCBR_BUSPLAN"], "T-BP0 read-out (bp_c0.py)", 30, dry=a.dry, slot="light",
                   klass="untimed")
    if s == "ident_read":
        what = a.tag.split("_")[0]                 # --tag ident1 | ident1_2 | ident2 | leak ...
        out = os.path.join(D, "ident_read", a.tag)
        return job(out, PY, ["-I", os.path.join(HERE, "bp_ident.py"), what, "--out", os.path.join(out, "ident.json")],
                   {}, [], "identity read %s (bp_ident.py)" % what, 30, dry=a.dry, slot="light", klass="untimed")
    raise SystemExit("unknown set %s" % s)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
