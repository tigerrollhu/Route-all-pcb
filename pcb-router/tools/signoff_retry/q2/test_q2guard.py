"""test_q2guard.py (judge repo tools/signoff_retry/q2): the KiCad launch guard live where it is not installed (the
coordinator 11-18 16:3x: kit D4, the guard on the box since 15:03). No Python of the PC has the guard; this makes, in
its work folder only, Pythons that have it as the box's do, and runs test_q2drive.py's cases (and test_q2switch.py's
part off) of a q2 folder under them. Nothing outside --work is installed or changed.

  python -I test_q2guard.py --work <new dir> --git <git.exe> --judge <dir> --q2 <q2 dir> [--shape pc|box]
                            [--case <name> ...] [--no-drive] [--off-base <q2 dir> [--off-case <name> ...]]

  <work>/gv     a throwaway Python with its own site-packages and the judge's harness/kicad_guard.py installed there
                (`kicad_guard.py install`: part 1, the audit hook in every process of that Python, -I or not), as
                box/install.sh does for the box's venv; on Windows with pip (ensurepip, offline), whose launcher
                stub the driver puts the recorder in (q2rec.launcher_stub)
  <work>/kroot  a stand-in for KiCad's Python with parts 1 and 2 installed (`install --kicad-python`):
                <kroot>/bin/python(.exe), KiCad's Python to the guard by PCB_KICAD_ROOT=<kroot> (Windows) or
                PCB_KICAD_PY (POSIX), as the box's /usr/bin/python3 is
  --shape pc    gv and kroot made by `python -m venv` (on Windows their python.exe is the venv launcher, as the PC's own
                venv); the cases' base python is the real one (on the PC it is not KiCad's Python)
  --shape box   gv's and kroot's python the base python's own program with no launcher between (Windows: python.exe and
                its DLLs copied, pyvenv.cfg one level up; POSIX: a venv's python already is), and the cases' base
                python (sys._base_executable) kroot's: on the box the venv's base is /usr/bin/python3.12, the program
                the guard names KiCad's Python as /usr/bin/python3. On Windows the guard names it by kroot's 8.3 short
                path and the base is its long path (one program, two written paths), so, as on the box, part 1 lets
                the base start and part 2 ends it. (The driver's own_pids counts a parent of the same program as its
                venv launcher on Windows only, q2drive.py IS_WIN: with no launcher on Windows quiet_pids_base's
                driver_only want does not hold for that reason alone)

First the guard itself: gv's Python has sys.pcb_kicad_guard under -I and refuses a kicad-cli Popen outside allow()
(KicadLaunchOutsideStep; the name alone decides, nothing starts); kroot's python is KiCad's to the guard (kind()) and
ends a start of a script under a pack root (a folder holding PACKAGE.json) without PCBR_KICAD_STEP_CHILD with exit 77,
and runs it with the mark. Then test_q2drive.py of --q2 under gv's Python over --case (default the 26 cases kit D4
failed), env PCBR_Q2_GUARD_LIVE=1 (a PCBR_ key, as the box's env.sh gives every run); with --off-base,
test_q2switch.py --part off of --q2 under gv's Python, --base that folder, over --off-case (default pass_order and
time_limited_n1). Writes <work>/GUARD_LIVE.json; exit 0 when the guard checks hold. The cases' PASS / FAIL are listed,
not judged here: before a fix they are to fail, after it to pass.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
IS_WIN = os.name == "nt"
EXT = ".exe" if IS_WIN else ""
# kit D4 (runs\box\jw6_1118_D4_pull, l1 a3_rows_logs 38.txt): test_q2drive's cases that failed with the guard on
D4_CASES = ("crash_spacer", "driver_kill", "extension_stop_aside", "fallback_stop", "hunk_child", "kill_no_end",
            "kill_two_boards", "lang_config", "own_timeout", "pass_order", "quiet_pids_base", "recorder",
            "segment_env_spacer", "selftest_kicad", "selftest_kind_missing", "selftest_missed", "selftest_zone_copper",
            "single_board_chain", "spacer_crash", "start_cap", "stop_user_config", "stop_user_config_error",
            "tl_keep_error_user_config", "user_cache_written", "user_config_written", "user_docs_written")
OFF_D4 = ("pass_order", "time_limited_n1")
STEP_CHILD = "PCBR_KICAD_STEP_CHILD"
# runs a script as __main__ with sys._base_executable set first (--shape box: the venv's base is KiCad's Python)
RUNNER = ("import runpy, sys\n"
          "base, script = sys.argv[1], sys.argv[2]\n"
          "if base:\n"
          "    sys._base_executable = base\n"
          "sys.argv = [script] + sys.argv[3:]\n"
          "runpy.run_path(script, run_name='__main__')\n")


def run(argv, env=None, cwd=None):
    p = subprocess.run(argv, env=env, cwd=cwd, capture_output=True, text=True, errors="replace",
                       stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout, p.stderr


def clean_env():
    """this process's environment without PCBR_ keys and the mark (the guard checks set their own)"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("PCBR_") and k != STEP_CHILD}
    for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        env[k] = "1"
    return env


def make_python(d, bindir, shape, pip=False):
    """a Python with its own site-packages in d -> its program at d/bindir/python(.exe). pip: with pip (ensurepip,
    offline): on Windows the driver installs the recorder inside pip's own launcher stub (q2rec.launcher_stub, distlib
    t64.exe of the running Python's pip)"""
    want = os.path.join(d, bindir, "python" + EXT)
    if IS_WIN and shape == "box":
        base = getattr(sys, "_base_executable", None) or sys.executable
        bdir = os.path.dirname(base)
        os.makedirs(os.path.join(d, bindir))
        os.makedirs(os.path.join(d, "Lib", "site-packages"))
        shutil.copyfile(base, want)
        for f in glob.glob(os.path.join(bdir, "*.dll")):
            shutil.copyfile(f, os.path.join(d, bindir, os.path.basename(f)))
        with open(os.path.join(d, "pyvenv.cfg"), "w", encoding="utf-8", newline="\n") as f:
            f.write("home = %s\ninclude-system-site-packages = false\nversion = %d.%d.%d\n"
                    % ((bdir,) + tuple(sys.version_info[:3])))
        if pip:
            rc, out, err = run([want, "-I", "-m", "ensurepip"], env=clean_env())
            if rc != 0:
                raise SystemExit("ensurepip %s: %s" % (d, (out + err)[-600:]))
        return want
    rc, out, err = run([sys.executable, "-I", "-m", "venv"] + ([] if pip else ["--without-pip"]) + [d])
    if rc != 0:
        raise SystemExit("venv %s: %s" % (d, (out + err)[-600:]))
    py = os.path.join(d, "Scripts" if IS_WIN else "bin", "python" + EXT)
    if os.path.normcase(py) != os.path.normcase(want):
        # Windows: the venv launcher finds pyvenv.cfg one level up from <d>\bin as from <d>\Scripts
        os.makedirs(os.path.dirname(want), exist_ok=True)
        shutil.copyfile(py, want)
    return want


def short_path(p):
    """p by its 8.3 short name (Windows), or p itself when the volume keeps none"""
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetShortPathNameW(p, buf, 32768)
    return buf.value if 0 < n < 32768 else p


def guard_checks(work, gpy, kpy, guard, kenv, kpy_named):
    """the guard as the cases meet it -> ({name: {ok, ...}}, all ok)"""
    res = {}
    rc, out, err = run([gpy, "-I", "-c", "import sys; print(type(getattr(sys, 'pcb_kicad_guard', None)).__name__)"],
                       env=clean_env())
    res["gv_loaded"] = {"ok": out.strip() == "_State", "out": (out + err).strip()[-300:]}
    code = ("import subprocess\n"
            "try:\n"
            "    subprocess.run(['kicad-cli', '--version'])\n"
            "    print('started')\n"
            "except Exception as e:\n"
            "    print(type(e).__name__)\n")
    rc, out, err = run([gpy, "-I", "-c", code], env=clean_env())
    res["gv_refuses_cli"] = {"ok": out.strip() == "KicadLaunchOutsideStep", "out": (out + err).strip()[-300:]}
    code = "import pcb_kicad_guard as g, sys; print(g.kind(sys.argv[1]))"
    rc, out, err = run([gpy, "-I", "-c", code, kpy_named], env=dict(clean_env(), **kenv))
    res["kroot_is_kicad_python"] = {"ok": out.strip() == "kicad-python", "named": kpy_named,
                                    "out": (out + err).strip()[-300:]}
    if kpy_named != kpy:
        # --shape box: the guard names KiCad's Python by one path, the base python is the same program by another (the
        # box: /usr/bin/python3 named, /usr/bin/python3.12 the venv's base), so part 1 lets the base start and part 2
        # ends it with exit 77 (kit D4)
        rc, out, err = run([gpy, "-I", "-c", code, kpy], env=dict(clean_env(), **kenv))
        res["base_named_otherwise"] = {"ok": out.strip() == "None" and os.path.normcase(os.path.realpath(kpy))
                                       == os.path.normcase(os.path.realpath(kpy_named)), "base": kpy,
                                       "out": (out + err).strip()[-300:]}
    pk = os.path.join(work, "pack_like")
    os.makedirs(pk)
    with open(os.path.join(pk, "PACKAGE.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write("{}\n")
    s = os.path.join(pk, "s.py")
    with open(s, "w", encoding="utf-8", newline="\n") as f:
        f.write("print('ran')\n")
    rc, out, err = run([kpy, "-I", s], env=dict(clean_env(), **kenv))
    res["kroot_refuses_unmarked"] = {"ok": rc == 77 and "KicadLaunchOutsideStep" in err and "ran" not in out,
                                     "rc": rc, "out": (out + err).strip()[-300:]}
    rc, out, err = run([kpy, "-I", s], env=dict(clean_env(), **kenv, **{STEP_CHILD: "q2guard-check"}))
    res["kroot_runs_marked"] = {"ok": rc == 0 and out.strip() == "ran", "rc": rc, "out": (out + err).strip()[-300:]}
    rc, out, err = run([kpy, "-I", guard, "check"], env=dict(clean_env(), **kenv, **{STEP_CHILD: "q2guard-check"}))
    res["kroot_copy_same"] = {"ok": rc == 0, "out": (out + err).strip()[-300:]}
    rc, out, err = run([gpy, "-I", guard, "check"], env=clean_env())
    res["gv_copy_same"] = {"ok": rc == 0, "out": (out + err).strip()[-300:]}
    return res, all(v["ok"] for v in res.values())


def cases_of(results, key="cases"):
    out = {}
    for n, r in sorted(((results or {}).get(key) or {}).items()):
        out[n] = {"ok": r.get("ok"), "msgs": [m[:400] for m in (r.get("msgs") or [])[:4]]}
    return out


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--git", required=True)
    ap.add_argument("--judge", required=True, help="the folder holding the judge files (harness/kicad_guard.py)")
    ap.add_argument("--q2", required=True, help="the q2 folder whose test_q2drive.py / test_q2switch.py run")
    ap.add_argument("--shape", choices=("pc", "box"), default="pc")
    ap.add_argument("--case", action="append")
    ap.add_argument("--no-drive", action="store_true")
    ap.add_argument("--off-base", help="test_q2switch --part off's --base (a q2 folder)")
    ap.add_argument("--off-case", action="append")
    a = ap.parse_args(argv[1:])
    work = os.path.abspath(a.work)
    if os.path.exists(work):
        raise SystemExit("exists: %s" % work)
    os.makedirs(work)
    q2, judge = os.path.abspath(a.q2), os.path.abspath(a.judge)
    guard = os.path.join(judge, "harness", "kicad_guard.py")
    gpy = make_python(os.path.join(work, "gv"), "Scripts" if IS_WIN else "bin", a.shape, pip=IS_WIN)
    kroot = os.path.join(work, "kroot")
    kpy = make_python(kroot, "bin", a.shape)
    # --shape box on Windows: KiCad's Python named by kroot's short path, the base python (sys._base_executable) by
    # the long one: one program, two written paths, as the box's /usr/bin/python3 and /usr/bin/python3.12
    kname = short_path(kroot) if (IS_WIN and a.shape == "box") else kroot
    kpy_named = os.path.join(kname, "bin", "python" + EXT) if IS_WIN else kpy
    kenv = {"PCB_KICAD_ROOT": kname} if IS_WIN else {"PCB_KICAD_PY": kpy}
    inst = {}
    for nm, py, extra in (("gv", gpy, []), ("kroot", kpy, ["--kicad-python"])):
        rc, out, err = run([py, "-I", guard, "install"] + extra, env=clean_env())
        inst[nm] = {"rc": rc, "out": (out + err).strip()[-600:]}
        if rc != 0:
            raise SystemExit("install %s: %s" % (nm, inst[nm]))
    checks, ok = guard_checks(work, gpy, kpy, guard, kenv, kpy_named)
    rep = {"shape": a.shape, "q2": q2, "judge": judge, "guard_sha256": None, "gv": gpy, "kroot": kpy, "kenv": kenv,
           "install": inst, "guard_checks": checks, "guard_ok": ok}
    try:
        import hashlib
        with open(guard, "rb") as f:
            rep["guard_sha256"] = hashlib.sha256(f.read()).hexdigest()
    except OSError:
        pass
    env = dict(os.environ)
    for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        env[k] = "1"
    env["PCBR_Q2_GUARD_LIVE"] = "1"
    env.pop(STEP_CHILD, None)
    if a.shape == "box":
        env.update(kenv)
    if not a.no_drive:
        cases = a.case or list(D4_CASES)
        dw = os.path.join(work, "drive")
        cmd = [gpy, "-I", "-B", "-c", RUNNER, kpy if a.shape == "box" else "", os.path.join(q2, "test_q2drive.py"),
               "--work", dw, "--git", a.git, "--judge", judge]
        for c in cases:
            cmd += ["--case", c]
        with open(dw + ".log", "w", encoding="utf-8") as fo:
            rc = subprocess.run(cmd, stdout=fo, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env).returncode
        try:
            with open(os.path.join(dw, "RESULTS.json"), encoding="utf-8") as f:
                R = json.load(f)
        except (OSError, ValueError):
            R = {}
        got = cases_of(R)
        rep["drive"] = {"rc": rc, "asked": cases, "passed": sorted(n for n, r in got.items() if r["ok"]),
                        "failed": sorted(n for n, r in got.items() if not r["ok"]),
                        "not_run": sorted(set(cases) - set(got)), "cases": got}
    if a.off_base:
        ow = os.path.join(work, "off")
        cmd = [gpy, "-I", "-B", os.path.join(q2, "test_q2switch.py"), "--work", ow, "--git", a.git, "--judge", judge,
               "--part", "off", "--base", os.path.abspath(a.off_base)]
        for c in (a.off_case or list(OFF_D4)):
            cmd += ["--case", c]
        with open(ow + ".log", "w", encoding="utf-8") as fo:
            rc = subprocess.run(cmd, stdout=fo, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env).returncode
        try:
            with open(os.path.join(ow, "RESULTS_SWITCH.json"), encoding="utf-8") as f:
                R = json.load(f)
        except (OSError, ValueError):
            R = {}
        rep["off"] = {"rc": rc, "cases": cases_of(R)}
        so = ((R.get("cases") or {}).get("sw_off") or {}).get("got") or {}
        rep["off"]["per_case"] = {n: {k: g.get(k) for k in ("ok_all", "decision_same", "known_b", "differ")}
                                  for n, g in (so.get("cases") or {}).items()}
        rep["off"]["base_fakeseg"] = so.get("base_fakeseg")
    with open(os.path.join(work, "GUARD_LIVE.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(rep, f, indent=1, sort_keys=True)
        f.write("\n")
    d = rep.get("drive") or {}
    print("guard %s; drive: %d passed, %d failed %s; off: %s" % (
        "ok" if ok else "NOT LIVE: %s" % [k for k, v in checks.items() if not v["ok"]],
        len(d.get("passed", [])), len(d.get("failed", [])), d.get("failed", []),
        {n: r["ok"] for n, r in ((rep.get("off") or {}).get("cases") or {}).items()}), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
