"""FX-REMEASURE-BOX: the pin tool's JM 3.6 remeasure (pins/pin_tool.py PackSteps.remeasure -> remeasure_child, as
build and confirm call it through check_env) on the box's layout, against expected.json, written before the fix
(director 11-20 04:1x). Needs KiCad: every measurement starts kicad-cli and KiCad's Python through the pack's
kicad_step, on remeasure_env's private copy of the platform's pinned template; one KiCad process at a time.

  venv python -B -I tools/fixtures/remeasure_box/run_fx.py --judge <judge repo> --pack <pack dir> [--work DIR]

The layout is the box's (box pin.sh: t/judge, t/router and t/pack side by side; the judge checkout has no router/):
<work>/t/judge is a copy of the judge repo's pins, box and harness, with no router/ in it; <work>/t/pack is a copy of
the pack given, a judge pack (every file its PACKAGE.json lists, checked with the tool's pack_info). JENV.json is
measured first, as box/jenv.py write measures it (jenv.collect with the pack's kicad_step and harness kicad_env's
KiCad programs, this process's variables), in a child under the tool's remeasure_env.
  (i)   that JENV.json: PackSteps(<t/pack>).remeasure gives []
  (ii)  that JENV.json with kicad.cli_version changed: ["kicad.cli_version"]
  (iii) a copy of the pack whose router/py/kicad_step.py is not the file its PACKAGE.json lists: refused, one
        difference ("measurement refused")
Round 2 (director 11-20 05:4x): the job's kicad-cli record (PackSteps.kicad_cli -> kicad_cli_child, the same rule),
through job_kicad_cli under a job's env (step_env with kcfg.job_env's judge copy and PCB_JENV), as run_board calls it:
  (iv)  the pack: no exception, the record is JENV.json's kicad-cli (path, sha256, version)
  (v)   the changed copy of (iii): a refused record (no sha256, no version), and job_kicad_cli raises EnvChanged
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = []
SKIP = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".git")
# box/jenv.py write's measurement (jenv.collect), in a child: the given pack's router/py first, then the judge's box
MEASURE_CHILD = ("import json, sys\np = json.loads(sys.stdin.read())\n"
                 "sys.path.insert(0, p['pack_py'])\nimport kicad_step  # noqa: F401\n"
                 "sys.path.insert(0, p['box'])\nimport jenv\nimport kicad_env\n"
                 "print(json.dumps(jenv.collect(p['template'], p['platform'], kicad_env.KICAD_CLI, kicad_env.KICAD_PY, "
                 "env=p['env']), sort_keys=True))\n")


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def arg(argv, key):
    return os.path.abspath(argv[argv.index(key) + 1]) if key in argv else None


def wjson(path, data):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
    return path


def main(argv):
    with open(os.path.join(HERE, "expected.json"), encoding="utf-8") as f:
        C = json.load(f)["cases"]
    judge, pack, work = arg(argv, "--judge"), arg(argv, "--pack"), arg(argv, "--work")
    if not judge or not pack:
        raise ValueError("--judge <judge repo> and --pack <pack dir> are both needed")
    if work:
        os.makedirs(work)
    else:
        work = tempfile.mkdtemp(prefix="fx_remeasure_box_")
    t = os.path.join(work, "t")
    tj, tp = os.path.join(t, "judge"), os.path.join(t, "pack")
    for d in ("pins", "box", "harness"):
        shutil.copytree(os.path.join(judge, d), os.path.join(tj, d), ignore=SKIP)
    shutil.copytree(pack, tp, ignore=SKIP)
    if os.path.exists(os.path.join(tj, "router")):
        raise RuntimeError("%s has a router/: not the box's layout" % tj)
    sys.path.insert(0, os.path.join(tj, "pins"))
    import pin_tool
    info = pin_tool.pack_info(tp)   # a judge pack: every file its PACKAGE.json lists is there with its sha256
    tpl = os.path.join(tj, "box", "kcfg_templates", "pc_first_908" if os.name == "nt" else "box_first_908")
    print("note: tool %s, pack %s (%s, %d files checked), template %s, judge router/ %s"
          % (pin_tool.__file__, tp, info["package_sha256"], info["files_checked"], tpl,
             os.path.exists(os.path.join(tj, "router"))))

    # JENV.json of this machine, now (box/jenv.py write's measurement), in a child under the tool's remeasure_env
    menv, _ = pin_tool.remeasure_env(tpl)
    r = subprocess.run([sys.executable, "-I", "-B", "-c", MEASURE_CHILD], env=menv,
                       input=json.dumps({"pack_py": os.path.join(tp, "router", "py"), "box": os.path.join(tj, "box"),
                                         "template": tpl, "platform": "fx-remeasure-box", "env": dict(os.environ)}),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
    try:
        j0 = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise RuntimeError("no JENV.json measured (rc %s): %s" % (r.returncode, (r.stderr or "")[-1500:]))
    jenv0 = wjson(os.path.join(work, "JENV.json"), j0)
    j1 = json.loads(json.dumps(j0))
    j1["kicad"]["cli_version"] = "fx: not the version this kicad-cli prints"
    jenv1 = wjson(os.path.join(work, "JENV_cli_version_changed.json"), j1)
    print("note: measured kicad-cli %s (%s), KiCad Python %s"
          % (j0["kicad"].get("kicad_cli"), j0["kicad"].get("cli_version"), j0["kicad"].get("kicad_py")))
    pcbr = os.path.join(work, "no_pcbr")   # PackSteps names one; the remeasure never starts it

    d = pin_tool.check_env(pin_tool.PackSteps(tp, pcbr), jenv0, tpl)
    case("(i) same environment", d, C["(i) the same environment, on the box's layout (the judge checkout with no "
                                       "router/, the pack apart): PackSteps.remeasure gives no difference"])
    d = pin_tool.check_env(pin_tool.PackSteps(tp, pcbr), jenv1, tpl)
    case("(ii) changed item", d, C["(ii) JENV.json's kicad.cli_version changed: that item, and only it, differs"])

    bad = os.path.join(t, "pack_kstep_changed")
    shutil.copytree(tp, bad, ignore=SKIP)
    with open(os.path.join(bad, "router", "py", "kicad_step.py"), "a", encoding="utf-8", newline="\n") as f:
        f.write("# FX-REMEASURE-BOX: changed; not the file this pack's PACKAGE.json lists\n")
    try:
        pin_tool.pack_info(bad)
        why = "pack_info passed"
    except pin_tool.PackChanged as e:
        why = str(e)[:300]
    print("note: the changed copy %s: %s" % (bad, why))
    d = pin_tool.check_env(pin_tool.PackSteps(bad, pcbr), jenv0, tpl)
    print("note: (iii) gave %s" % (d,))
    case("(iii) kicad_step not the pack's", {"differences": len(d), "refused": bool(d) and all(
        str(x).startswith("measurement refused") and "kicad_step" in str(x) for x in d)},
        C["(iii) a pack whose router/py/kicad_step.py is not the file its PACKAGE.json lists: refused, one difference"])

    # round 2: the job's kicad-cli record, under a job's env as run_board makes it (step_env, kcfg.job_env, PCB_JENV)
    def kcli(pk, name):
        steps = pin_tool.PackSteps(pk, pcbr)
        _, _, want = pin_tool.read_jenv(jenv0, tpl)
        job = pin_tool.kcfg.job_env(os.path.join(work, "job_" + name), tpl, want)
        env = pin_tool.step_env(dict(os.environ), steps.ref_env_keys, jenv0, job["judge_env"], {})
        try:
            rec = pin_tool.job_kicad_cli(steps, jenv0, env)
            return "no exception", rec, rec
        except pin_tool.EnvChanged as e:   # the record it refused, again (a refused record starts no KiCad)
            return "EnvChanged", str(e)[:300], steps.kicad_cli(env)
    k = j0["kicad"]
    raised, rec, _ = kcli(tp, "kcli")
    print("note: (iv) gave %s %s" % (raised, rec))
    case("(iv) the job's kicad-cli record", {"raised": raised, "the record is JENV.json's kicad-cli": isinstance(rec, dict)
                                             and [rec.get("path"), rec.get("sha256"), rec.get("version")]
                                             == [k.get("kicad_cli"), k.get("cli_sha256"), k.get("cli_version")]},
         C["(iv) the job's kicad-cli record on the box's layout (PackSteps.kicad_cli through job_kicad_cli, under a job's "
           "env): no exception, the record is JENV.json's kicad-cli (path, sha256, version)"])
    raised, why, rec = kcli(bad, "kcli_bad")
    print("note: (v) gave %s %s; the record %s" % (raised, why, rec))
    case("(v) kicad-cli child, kicad_step not the pack's", {
        "refused record": isinstance(rec, dict) and rec.get("sha256") is None and rec.get("version") is None
        and "refused" in str(rec.get("error")) and "kicad_step" in str(rec.get("error")), "job_kicad_cli": raised},
         C["(v) the kicad-cli child with the pack of (iii): a refused record (no sha256, no version), and job_kicad_cli "
           "stops the job (EnvChanged)"])

    bad_n = [x for x in RESULTS if not x[1]]
    for name, ok, g, w in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (g, w)))
    print("FX-REMEASURE-BOX %s: %d cases, %d failed (judge %s, pack %s, work %s)"
          % ("PASS" if not bad_n else "FAIL", len(RESULTS), len(bad_n), judge, pack, work))
    return 1 if bad_n else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-REMEASURE-BOX FAIL: %r" % (ex,))
        sys.exit(1)
