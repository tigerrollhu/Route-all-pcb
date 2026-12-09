"""M6 item 11 revision 3 step 1, ALONE: writes the step's queue jobs as .hold files (nothing starts until they are
renamed to .job; the coordinator releases them). Spec: results\\M6\\ITEM11_STEP1_SPEC.md.

  venv python m6_alone_jobs.py [--write]

Jobs (R = runs\\m6, queue R\\queue, name order = run order; 18NNN sorts before the held H07 jobs 19NN):
- 18000_a1_build: quiet PC, then m6_build3.ps1 on R\\src_4cebf9f_alone\\rs -> R\\exe\\pcbr_4cebf9f_alone.exe, its SHA256
  in R\\exe\\pcbr_4cebf9f_alone.exe.sha256.txt;
- 18001_a1_ident_pw: quiet PC, then tools\\pair_b\\detail_seq.ps1 (S3, both switches unset) PW01-PW11 + H24, exe
  pcbr_4cebf9f.exe against pcbr_4cebf9f_alone.exe -> R\\alone\\ident_pw (+ .log);
- 18002-18005_a1_replay_<H>_s0: m6_alonejob.ps1 -Arm replay, the whole stage at 240 s, PCBR_GROUPS_ONLY unset ->
  R\\alone\\replay\\<H>_s0 (compared with R\\s0\\<H>_s0 by tools\\m6_identity.py --tvo);
- 18100-18219_a1_<H>_s<k>_<group>_<arm>: the 120 runs, seed by seed, board by board (H20, H21, H22, H07), group by
  group, arm S then arm F -> R\\alone\\<H>_s<k>_<group>_<arm>. Arm S's limit = 240 x the group's members / all members
  of step 0's groups file, to 0.001 s; arm F's = 240.
Every run job is -Heavy (quiet PC) and -Watch (overlap.txt). The plan is also written to R\\alone\\jobs.json.
--solo: only the step 2 SOLO probe's jobs (coordinator 11-15: after the 120 runs, before every H07 job):
18300-18305_a2_solo_<H>_n<level>, H20 then H07, PCBR_NECK_FIXED unset, 1, 2 (m6_solojob.ps1 -> R\\solo\\<H>_n<level>;
read by m6_solo_read.py); plan in R\\solo\\jobs.json.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "router", "py"))
import groups_first  # noqa: E402

R = r"C:\Users\notin\pcb-route-data\runs\m6"
Q = os.path.join(R, "queue")
CODE = os.path.join(R, "alone", "code")
T = os.path.join(CODE, "tools", "m6_item11")
EXE = os.path.join(R, "exe", "pcbr_4cebf9f_alone.exe")
BOARDS = ["H20", "H21", "H22", "H07"]
PW = ("@('PW01|C:\\Users\\notin\\pcb-route-data\\runs\\c_busoracle\\base\\0300_type5_type5\\board.pcbr|30',"
      "'PW02|C:\\Users\\notin\\pcb-route-data\\runs\\c_busoracle\\base\\0440_Starling_Starling_V1\\board.pcbr|30',"
      "'PW03|C:\\Users\\notin\\pcb-route-data\\runs\\c_busoracle\\base\\0455_STM32F373_LQFP48_STM32_LQFP48\\board.pcbr|30',"
      "'PW04|C:\\Users\\notin\\pcb-route-data\\runs\\c_busoracle\\base\\0503_WS2811LEDMatrix_matrixcontrol\\board.pcbr|30',"
      "'PW05|C:\\Users\\notin\\pcb-route-data\\runs\\c_busoracle\\base\\0513_esp32-ethernet_esp32-ethernet\\board.pcbr|30',"
      "'PW06|C:\\Users\\notin\\pcb-route-data\\runs\\c_busoracle\\base\\0533_headstage-adapter_headstage adapter\\board.pcbr|30',"
      "'PW07|C:\\Users\\notin\\pcb-route-data\\runs\\c_busoracle\\base\\0559_Biscay_Blueeye_sipm-fpga\\board.pcbr|30',"
      "'PW08|C:\\Users\\notin\\pcb-route-data\\runs\\c_busoracle\\base\\0583_elec-power-bms_OSBMS Balancer Rev1\\board.pcbr|30',"
      "'PW09|C:\\Users\\notin\\pcb-route-data\\runs\\c_busoracle\\base\\0608_cdi-tach_cdi-tach\\board.pcbr|30',"
      "'PW10|C:\\Users\\notin\\pcb-route-data\\runs\\c_busoracle\\base\\0613_Teensy-3.5-Breakout-Boaard_TeensyMegaIoShield\\board.pcbr|30',"
      "'PW11|C:\\Users\\notin\\pcb-route-data\\runs\\h_via\\p6\\stored\\0219\\board.pcbr|30',"
      "'H24|C:\\Users\\notin\\pcb-route-data\\runs\\e0check\\run\\one_merged\\H24_tinyfpga-ex\\board.pcbr|30')")
STOPF = os.path.join(Q, "STOP_MEMORY.txt")
# the block's quiet rule (coordinator / director 11-15 ~22:25, jobs 18000-18305 only): free >= 4 GB, commit headroom
# >= 6 GB, no other heavy process, no stop file; the CLEAR line (free, headroom) goes to R\alone\<job>.quiet.txt, and
# a watcher (m6_overlapwatch.ps1 -StopFile) runs beside the job: R\alone\<job>.overlap.txt
QUIET = ("$w = ''; while (($w = & powershell -NoProfile -ExecutionPolicy Bypass -File '%s\\m6_waitfree.ps1' -MaxSec 1800 -Step 30 -MinFreeGB 4 "
         "-MinCommitGB 6 -StopFile '%s') -notmatch 'CLEAR') { }; Set-Content -Path '%s\\alone\\{job}.quiet.txt' -Value $w -Encoding ascii; "
         "$null = Start-Process -FilePath powershell -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File','%s\\m6_overlapwatch.ps1',"
         "'-Log','%s\\alone\\{job}.overlap.txt','-ParentPid',$PID,'-StopFile','%s') -WindowStyle Hidden -PassThru" % (T, STOPF, R, T, R, STOPF))
CLEAR_ENV = ("foreach ($k in 'PCBR_LONGPORT','PCBR_BIG','PCBR_SHORTPORT','PCBR_GROUPS_ONLY','PCBR_NECK_FIXED','PCBR_SEED0','PCBR_DEBUG',"
             "'PCBR_ROLES','PCBR_ONLY','PCBR_LENCAP') { Remove-Item \"Env:$k\" -ErrorAction SilentlyContinue }")


def run_job(h, s, gid, arm, t, out):
    g = " -Group '%s'" % gid if gid else ""
    return ("& '%s\\m6_alonejob.ps1' -Board %s -Out '%s' -Seed %d%s -S3Time %s -Arm %s -Code '%s' -Pcbr '%s' -Heavy -Watch; exit $LASTEXITCODE"
            % (T, h, out, s, g, t, arm, CODE, EXE))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--solo", action="store_true")
    ap.add_argument("--rewrite", default="", help="comma list of job names: rewrite those .hold files (block quiet rule)")
    a = ap.parse_args()
    if a.solo:
        return solo(a.write)
    jobs = []
    # 18000_a1_build was released at 22:20 with the 8 GB rule and stopped in its quiet wait (22:2x, nothing built);
    # 18000b is the same build under the block's rule
    jobs.append(("18000b_a1_build", "%s; & '%s\\m6_build3.ps1' -Src '%s\\src_4cebf9f_alone\\rs' -Out 'pcbr_4cebf9f_alone.exe' -Log '%s\\build_alone.log' "
                 "*> '%s\\build_alone.out'; if (Test-Path '%s') { (Get-FileHash '%s' -Algorithm SHA256).Hash | Set-Content -Path '%s.sha256.txt' -Encoding ascii }"
                 % (QUIET.replace("{job}", "18000b_a1_build"), T, R, R, R, EXE, EXE, EXE), {"kind": "build"}))
    jobs.append(("18001_a1_ident_pw", "%s; %s; & 'D:\\fuether\\pcb-route\\tools\\pair_b\\detail_seq.ps1' -ExeA '%s\\exe\\pcbr_4cebf9f.exe' -ExeB '%s' "
                 "-Out '%s\\alone\\ident_pw' -Jobs %s *> '%s\\alone\\ident_pw.log'" % (QUIET.replace("{job}", "18001_a1_ident_pw"), CLEAR_ENV, R, EXE, R, PW, R),
                 {"kind": "ident_pw"}))
    for i, h in enumerate(BOARDS):
        out = os.path.join(R, "alone", "replay", "%s_s0" % h)
        jobs.append(("1800%d_a1_replay_%s_s0" % (i + 2, h), run_job(h, 0, "", "replay", "240", out),
                     {"kind": "replay", "board": h, "seed": 0, "s3_time": "240", "out": out}))
    k = 0
    for s in range(4):
        for h in BOARDS:
            rules, groups = groups_first.read_groups(os.path.join(R, "s0", "%s_s%d" % (h, s), "tune_groups.txt"))
            n_all = len(set(n for r in rules for n in r["nets"]))
            for g in groups:
                if not g["nets"]:
                    continue
                for arm in ("S", "F"):
                    t = "%.3f" % (240.0 * len(g["nets"]) / n_all) if arm == "S" else "240"
                    name = "%s_s%d_%s_%s" % (h, s, g["id"], arm)
                    out = os.path.join(R, "alone", name)
                    jobs.append(("%d_a1_%s" % (18100 + k, name), run_job(h, s, g["id"], arm, t, out),
                                 {"kind": "run", "board": h, "seed": s, "group": g["id"], "arm": arm, "members": len(g["nets"]),
                                  "members_all": n_all, "s3_time": t, "out": out}))
                    k += 1
    print("%d jobs (%d runs)" % (len(jobs), k))
    for n, c, m in jobs[:7] + jobs[-2:]:
        print(n, json.dumps(m))
    if a.rewrite:
        # 11-15 22:2x: rewrite the named .hold files (not released, never started) under the block's quiet rule; the
        # earlier text is kept as <name>.hold.prev_2225
        names = set(a.rewrite.split(","))
        for n, c, m in jobs:
            if n not in names:
                continue
            p = os.path.join(Q, n + ".hold")
            if os.path.exists(os.path.join(Q, n + ".job")) or os.path.exists(os.path.join(Q, n + ".done")):
                raise SystemExit("released or run: " + n)
            if os.path.exists(p):
                os.replace(p, p + ".prev_2225")
            with open(p, "w", encoding="ascii", newline="\r\n") as f:
                f.write(c + "\n")
            print("rewritten", p)
        with open(os.path.join(R, "alone", "jobs_2225.json"), "w", encoding="utf-8") as f:
            json.dump([dict(m, name=n, cmd=c) for n, c, m in jobs], f, indent=1)
    if a.write:
        os.makedirs(os.path.join(R, "alone"), exist_ok=True)
        for n, c, m in jobs:
            p = os.path.join(Q, n + ".hold")
            if os.path.exists(p) or os.path.exists(os.path.join(Q, n + ".job")) or os.path.exists(os.path.join(Q, n + ".done")):
                raise SystemExit("exists: " + p)
        for n, c, m in jobs:
            with open(os.path.join(Q, n + ".hold"), "w", encoding="ascii", newline="\r\n") as f:
                f.write(c + "\n")
        with open(os.path.join(R, "alone", "jobs.json"), "w", encoding="utf-8") as f:
            json.dump([dict(m, name=n, cmd=c) for n, c, m in jobs], f, indent=1)
        print("written to %s as .hold" % Q)
    return 0


def solo(write):
    jobs, k = [], 0
    for h in ("H20", "H07"):
        for lv in ("unset", "1", "2"):
            out = os.path.join(R, "solo", "%s_n%s" % (h, lv))
            neck = "" if lv == "unset" else " -Neck %s" % lv
            c = "& '%s\\m6_solojob.ps1' -Board %s -Out '%s'%s -Heavy -Watch; exit $LASTEXITCODE" % (T, h, out, neck)
            jobs.append(("%d_a2_solo_%s_n%s" % (18300 + k, h, lv), c, {"kind": "solo", "board": h, "neck_fixed": lv, "out": out}))
            k += 1
    for n, c, m in jobs:
        print(n, c)
    if write:
        os.makedirs(os.path.join(R, "solo"), exist_ok=True)
        for n, c, m in jobs:
            if any(os.path.exists(os.path.join(Q, n + x)) for x in (".hold", ".job", ".done")):
                raise SystemExit("exists: " + n)
        for n, c, m in jobs:
            with open(os.path.join(Q, n + ".hold"), "w", encoding="ascii", newline="\r\n") as f:
                f.write(c + "\n")
        with open(os.path.join(R, "solo", "jobs.json"), "w", encoding="utf-8") as f:
            json.dump([dict(m, name=n, cmd=c) for n, c, m in jobs], f, indent=1)
        print("written to %s as .hold" % Q)
    return 0


if __name__ == "__main__":
    main()
