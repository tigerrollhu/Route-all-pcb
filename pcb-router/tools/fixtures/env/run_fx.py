"""FX-ENV (JUDGE_MERGED 3.1-3.6, A4): box/kcfg.py, box/jenv.py and harness/kicad_env.py's language check against
expected.json (written before the code). No KiCad process: jenv's probes get a fake runner, and kicad_env is only asked
for its environment.

  venv python -B -I tools/fixtures/env/run_fx.py [--work DIR]      (default: a new temp folder; nothing is deleted)
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, "box"))
sys.path.insert(0, os.path.join(ROOT, "harness"))
RESULTS = []
LANG_ZH = "简体中文"   # KiCad 9's label for Simplified Chinese (kicommon.dll's language list)


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def wtext(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
        return False
    except Exception:  # noqa: BLE001
        return True


def main(argv):
    work = argv[argv.index("--work") + 1] if "--work" in argv else tempfile.mkdtemp(prefix="fx_env_")
    os.makedirs(work, exist_ok=True)
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    import kcfg
    import jenv
    import kicad_env
    tpl = os.path.join(work, "template")
    wtext(os.path.join(tpl, "kicad", "9.0", "kicad_common.json"), '{"system": {"language": "Default"}}\n')
    wtext(os.path.join(tpl, "kicad", "9.0", "fp-lib-table"), "(fp_lib_table)\n")
    K = exp["kcfg"]
    L = kcfg.listing(tpl)
    case("kcfg template listing sha256", L["listing_sha256"], K["template listing sha256"])
    case("kcfg template files", L["files"], K["template files"])
    c1 = kcfg.fresh_copy(tpl, os.path.join(work, "copy1"))
    case("kcfg fresh copy has the template's hash", c1["listing_sha256"] == L["listing_sha256"], K["fresh copy has the template's hash"])
    case("kcfg a second copy into the same dir is refused", raises(kcfg.fresh_copy, tpl, os.path.join(work, "copy1")),
         K["a second copy into the same dir is refused"])
    wtext(os.path.join(work, "copy1", "kicad", "9.0", "fp-lib-table"), "(fp_lib_table (lib x))\n")
    case("kcfg a copy changed after copying fails the check", raises(kcfg.check, os.path.join(work, "copy1"), L["listing_sha256"]),
         K["a copy changed after copying fails the check"])
    # RULES_GAPS 11-16 18:18 / 18:23: on the PC (Windows) a template must name its language (system.language, not
    # "Default"); the Windows job is made from such a template, the POSIX one from `tpl` ("Default": no check off the PC)
    tplw = os.path.join(work, "template_w")
    wtext(os.path.join(tplw, "kicad", "9.0", "kicad_common.json"), json.dumps({"system": {"language": LANG_ZH}}) + "\n")
    wtext(os.path.join(tplw, "kicad", "9.0", "fp-lib-table"), "(fp_lib_table)\n")
    Lw = kcfg.listing(tplw)
    G = exp["kcfg_language"]
    jw_none = os.path.join(work, "jobs", "A", "b0")
    case("kcfg Windows job: a template naming no language is refused, no job dir made",
         raises(kcfg.job_env, jw_none, tpl, L["listing_sha256"], is_win=True) and not os.path.exists(jw_none),
         G["Windows job: a template naming no language (Default) is refused, no job dir made"])
    jp = kcfg.job_env(os.path.join(work, "jobs", "A", "b1"), tpl, L["listing_sha256"], is_win=False)
    jw = kcfg.job_env(os.path.join(work, "jobs", "A", "b2"), tplw, Lw["listing_sha256"], is_win=True)
    # coordinator 22:23: one name with the pin's manifest (J3: built.kicad_language): "kicad_language"
    case("kcfg Windows job records the language", [jw["kcfg"][x].get("kicad_language") for x in ("board", "judge")],
         G["Windows job records the language of each copy"])
    case("kcfg POSIX job: no language check, none recorded", [jp["kcfg"][x].get("kicad_language") for x in ("board", "judge")],
         G["POSIX job: no language check, none recorded"])
    el = getattr(kcfg, "env_language", None)
    case("kcfg env_language (the row's kicad_language)",
         [el(jw["judge_env"], is_win=True), el(jp["judge_env"], is_win=False), el({}, is_win=True)] if el else None,
         G["env_language: a Windows job's judge env, a POSIX job's, a Windows env with no KICAD_CONFIG_HOME"])
    tl = {}
    for name, text in G["template_language of kicad_common.json"].items():
        d_ = os.path.join(work, "tl", str(len(tl)))
        if text is not None:
            wtext(os.path.join(d_, "kicad", "9.0", "kicad_common.json"), text)
        else:
            os.makedirs(os.path.join(d_, "kicad", "9.0"), exist_ok=True)
        tl[name] = kcfg.template_language(d_)
    case("kcfg template_language", tl, G["template_language gives"])
    want_h = {id(jp): L["listing_sha256"], id(jw): Lw["listing_sha256"]}
    dirs_ok = all(os.path.isdir(os.path.join(j["job_dir"], x, "cache")) and not os.listdir(os.path.join(j["job_dir"], x, "cache"))
                  and j["kcfg"][x]["listing_sha256"] == want_h[id(j)] for j in (jp, jw) for x in ("board", "judge"))
    case("kcfg job dirs: board and judge copies, each with an empty cache", dirs_ok, K["job dirs: board and judge copies, each with an empty cache"])
    case("kcfg POSIX env keys", sorted(jp["env"]), K["POSIX env keys"])
    case("kcfg Windows env keys", sorted(jw["env"]), K["Windows env keys"])
    case("kcfg Windows KICAD_CONFIG_HOME is the copy's kicad dir",
         os.path.normcase(jw["env"]["KICAD_CONFIG_HOME"]) == os.path.normcase(os.path.join(jw["kcfg"]["board"]["path"], "kicad")),
         K["Windows KICAD_CONFIG_HOME is the copy's kicad dir"])
    case("kcfg two jobs never share a copy", raises(kcfg.job_env, os.path.join(work, "jobs", "A", "b1"), tpl, L["listing_sha256"], is_win=False),
         K["two jobs never share a copy"])
    # coordinator 18:34 (乙): kicad_step checks and restores <PCBR_KICAD_JOBDIR>\config and \cache after a failed attempt
    # (CRASH_RETRY_FABLE 1.6 a, c3, e), so each side's PCBR_KICAD_JOBDIR is that side's own folder, holding its copy and
    # its cache; RULES_GAPS 18:36 (M62): it equals the job's job_dir or lies under it
    side_ok = layout_ok = under_ok = True
    for j in (jp, jw):
        jroot = os.path.normcase(os.path.abspath(j["job_dir"]))
        for key, part in (("env", "board"), ("judge_env", "judge")):
            v = j[key]
            jd_ = v["PCBR_KICAD_JOBDIR"]
            side_ok = side_ok and os.path.normcase(jd_) == os.path.normcase(os.path.join(j["job_dir"], part))
            cfg_, cache_ = os.path.join(jd_, "config"), os.path.join(jd_, "cache")
            if "KICAD_CONFIG_HOME" in v:
                want = (os.path.join(cfg_, "kicad"), os.path.join(cache_, "kicad"))
                got = (v["KICAD_CONFIG_HOME"], v["KICAD_CACHE_HOME"])
            else:
                want, got = (cfg_, cache_), (v["XDG_CONFIG_HOME"], v["XDG_CACHE_HOME"])
            layout_ok = layout_ok and (os.path.isdir(cfg_) and os.path.isdir(cache_)
                                       and [os.path.normcase(x) for x in got] == [os.path.normcase(x) for x in want]
                                       and kcfg.listing(cfg_)["listing_sha256"] == want_h[id(j)])
            a = os.path.normcase(os.path.abspath(jd_))
            under_ok = under_ok and (a == jroot or a.startswith(jroot + os.sep))
    case("kcfg each side's PCBR_KICAD_JOBDIR is its own folder", side_ok,
         K["each side's PCBR_KICAD_JOBDIR is its own folder (<job>/board, <job>/judge)"])
    case("kcfg <JOBDIR>/config and <JOBDIR>/cache are the side's copy and cache", layout_ok,
         K["<JOBDIR>/config and <JOBDIR>/cache are the side's copy and cache"])
    case("kcfg PCBR_KICAD_JOBDIR equals the job dir or lies under it", under_ok,
         K["PCBR_KICAD_JOBDIR equals the job dir or lies under it"])
    # M54 (JM 3.2 addition, J-A-26): "A template with a footprint or symbol library table that names a path outside the
    # template is refused." kcfg.libs_outside(template) -> [[table, uri], ...] (every fp-lib-table / sym-lib-table under
    # the template); job_env refuses such a template on every platform, before any dir
    M54 = exp["kcfg_libs (M54)"]
    lo = getattr(kcfg, "libs_outside", None)
    out_dir = os.path.join(work, "elsewhere").replace("\\", "/")

    def lib_tpl(n, files):
        d_ = os.path.join(work, "libs", "t%d" % n)
        wtext(os.path.join(d_, "kicad", "9.0", "kicad_common.json"), json.dumps({"system": {"language": LANG_ZH}}) + "\n")
        for rel, text in files.items():
            wtext(os.path.join(d_, "kicad", "9.0", rel), text.replace("@TPL@", d_.replace("\\", "/")).replace("@OUT@", out_dir))
        return d_

    def back(d_, pairs):
        return [[t, u.replace(d_.replace("\\", "/"), "@TPL@").replace(out_dir, "@OUT@")] for t, u in pairs]
    got, tpls = {}, {}
    for name, files in M54["templates"].items():
        tpls[name] = lib_tpl(len(tpls), files)
        if lo:
            try:
                got[name] = back(tpls[name], lo(tpls[name]))
            except Exception as e:  # noqa: BLE001
                got[name] = "raised %r" % (e,)
    case("kcfg libs_outside", got if lo else None, M54["libs_outside gives"])
    t_bad = tpls["KiCad's default form: ${KICAD9_FOOTPRINT_DIR}"]
    jb = [os.path.join(work, "jobs", "L", "p"), os.path.join(work, "jobs", "L", "w")]
    case("kcfg job_env refuses a template naming a library outside it (POSIX, Windows), no job dir",
         [raises(kcfg.job_env, jb[0], t_bad, kcfg.listing(t_bad)["listing_sha256"], is_win=False) and not os.path.exists(jb[0]),
          raises(kcfg.job_env, jb[1], t_bad, kcfg.listing(t_bad)["listing_sha256"], is_win=True) and not os.path.exists(jb[1])],
         M54["job_env refuses it on POSIX and on Windows, before any dir"])
    t_ok = tpls["an absolute path inside the template"]
    case("kcfg job_env takes a template whose table names a path inside it",
         not raises(kcfg.job_env, os.path.join(work, "jobs", "L", "ok"), t_ok, kcfg.listing(t_ok)["listing_sha256"], is_win=False),
         M54["job_env takes a template whose tables name only paths inside it"])
    case("kcfg TemplateLibOutside is a ValueError", isinstance(getattr(kcfg, "TemplateLibOutside", None), type)
         and issubclass(kcfg.TemplateLibOutside, ValueError), M54["the refusal is kcfg.TemplateLibOutside, a ValueError"])
    # jenv
    J = exp["jenv"]
    cli = os.path.join(work, "bin", "kicad-cli")
    wtext(cli, "fake kicad-cli\n")

    def fake(cmd):
        s = " ".join(cmd)
        if "version" in cmd:
            return "9.0.8\n"
        if "pcbnew" in s:
            return "(9.0.8)\n"
        if "sys" in s:
            return "3.11.5 (fake)\n"
        raise AssertionError(cmd)
    env = {"KICAD9_FOOTPRINT_DIR": "/usr/share/kicad/footprints", "PCB_KICAD_LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
           "LANG": "C.UTF-8", "PCBR_KICAD_THREADS": "1", "PCBR_SEED0": "1", "KICAD_CONFIG_HOME": "/job/x",
           "KICAD_CACHE_HOME": "/job/y", "XDG_CONFIG_HOME": "/job/z", "HOME": "/root"}
    d1 = jenv.collect(tpl, "fixture-box", cli, "/usr/bin/python3", env=env, run=fake, is_win=False)
    case("jenv top keys", sorted(d1), J["top keys"])
    case("jenv env keeps the prefixes", sorted(d1["env"]), J["env keeps the prefixes KICAD, PCB_KICAD, LC_, LANG"])
    case("jenv env has no PCBR_ key and no per-job path",
         not any(k.startswith("PCBR_") or k in ("KICAD_CONFIG_HOME", "KICAD_CACHE_HOME", "XDG_CONFIG_HOME") for k in d1["env"]),
         J["env has no PCBR_ key and no per-job path"])
    case("jenv kicad block", sorted(d1["kicad"]), J["kicad block"])
    case("jenv python block", sorted(d1["python"]), J["python block"])
    # M15 (AUDIT_MERGED M15, JM 3.2 addition): the prefixes LD_ and DISPLAY, the sha256 of every preload library, the
    # number of online CPUs; all in the id
    M = exp["jenv_m15"]
    lib1, lib2 = os.path.join(work, "lib", "shim1.so"), os.path.join(work, "lib", "shim2.so")
    wtext(lib1, "shim one\n")
    wtext(lib2, "shim two\n")
    pre = os.path.join(work, "etc", "ld.so.preload")
    wtext(pre, "%s\n" % lib1)
    env15 = dict(env, LD_PRELOAD=lib2, LD_LIBRARY_PATH="/opt/k", DISPLAY=":0")

    def c15(e, pf):
        return jenv.collect(tpl, "fixture-box", cli, "/usr/bin/python3", env=e, run=fake, is_win=False, preload_file=pf)
    d15 = c15(env15, pre)
    case("jenv M15 top keys", sorted(d15), M["top keys"])
    case("jenv M15 env keeps LD_ and DISPLAY", sorted(k for k in d15["env"] if k.startswith(("LD_", "DISPLAY"))),
         M["env keeps LD_ and DISPLAY"])
    case("jenv M15 preload", d15.get("preload") == {"LD_PRELOAD": [{"path": lib2, "sha256": kcfg.sha256_file(lib2)}],
                                                    "ld.so.preload": [{"path": lib1, "sha256": kcfg.sha256_file(lib1)}]},
         M["preload: each library of LD_PRELOAD and of ld.so.preload with its sha256"])
    case("jenv M15 online cpus", d15.get("online_cpus") == jenv.online_cpus() and isinstance(d15.get("online_cpus"), int)
         and d15["online_cpus"] >= 1, M["online_cpus: the machine's online CPU count"])
    i15 = jenv.write(os.path.join(work, "j15a", "JENV.json"), d15)
    wtext(lib2, "shim two, rebuilt\n")
    i15b = jenv.write(os.path.join(work, "j15b", "JENV.json"), c15(env15, pre))
    case("jenv M15 a preload library changed: a new id", i15b != i15, M["a preload library's bytes changed: a new id"])
    case("jenv M15 no preload", c15(env, os.path.join(work, "etc", "none")).get("preload"), M["no preload: empty lists"])
    case("jenv M15 a preload library that is missing",
         c15(dict(env, LD_PRELOAD=os.pathsep.join((lib1, os.path.join(work, "lib", "gone.so")))), os.path.join(work, "etc", "none")).get("preload"),
         {"LD_PRELOAD": [{"path": lib1, "sha256": kcfg.sha256_file(lib1)}, {"path": os.path.join(work, "lib", "gone.so"), "sha256": None}],
          "ld.so.preload": []} if M["a missing library is listed with sha256 null"] else None)
    m15 = exp["run_record_env of an M15 sample"]
    case("run_record_env of an M15 sample", sorted(jenv.run_record_env(m15["in"])), m15["out"])
    # M15 (JM:234 addition, J-A-31): at a set's start the driver measures every item of 3.2 again and refuses to start
    # when one differs from JENV.json; each job records the kicad-cli binary's sha256 and version line
    R15 = exp["jenv_m15_remeasure"]
    rm = getattr(jenv, "remeasure", None)
    tplr = os.path.join(work, "template_r")
    wtext(os.path.join(tplr, "kicad", "9.0", "kicad_common.json"), '{"system": {"language": "Default"}}\n')
    pfr = os.path.join(work, "etc", "none")
    dr = jenv.collect(tplr, "fixture-box", cli, "/usr/bin/python3", env=env, run=fake, is_win=False, preload_file=pfr)

    def fake2(cmd):
        return "9.0.9\n" if "version" in cmd else fake(cmd)
    got = None
    if rm:
        got = {"same machine": rm(dr, env=env, run=fake, is_win=False, preload_file=pfr),
               "another LC_ALL": rm(dr, env=dict(env, LC_ALL="en_US.UTF-8"), run=fake, is_win=False, preload_file=pfr),
               "another kicad-cli version": rm(dr, env=env, run=fake2, is_win=False, preload_file=pfr),
               "a preload library added": rm(dr, env=dict(env, LD_PRELOAD=lib1), run=fake, is_win=False, preload_file=pfr)}
        wtext(os.path.join(tplr, "kicad", "9.0", "fp-lib-table"), "(fp_lib_table)\n")
        got["a template file added"] = rm(dr, env=env, run=fake, is_win=False, preload_file=pfr)
    case("jenv remeasure", got, R15["remeasure gives the items that differ"])
    if rm:
        tplr2 = os.path.join(work, "template_r2")
        kcfg.fresh_copy(tplr, tplr2)
        dr2 = jenv.collect(tplr, "fixture-box", cli, "/usr/bin/python3", env=env, run=fake, is_win=False, preload_file=pfr)
        case("jenv remeasure, template elsewhere", rm(dr2, template=tplr2, env=env, run=fake, is_win=False, preload_file=pfr),
             R15["the template elsewhere with the same bytes (path is not an item)"])
    kr = getattr(jenv, "kicad_cli_record", None)
    case("jenv kicad_cli_record", kr(cli, run=fake) == {"path": cli, "sha256": kcfg.sha256_file(cli), "version": "9.0.8"} if kr else None,
         R15["kicad_cli_record: path, sha256 of the binary, the version line"])
    # M15 part c (RUN_RECORDS.md rules 1-3; JM 5.6 M15 addition; JM 3.4: the copy's path and hash in the job's run
    # record): jenv.run_record / split_cmdline / write_run_record
    RC = exp["run_record (M15 part c)"]
    rr, sc, wr = (getattr(jenv, n, None) for n in ("run_record", "split_cmdline", "write_run_record"))
    bd_ = os.path.join(work, "bin")
    fenv, fpy, fpl, fpcbr = (os.path.join(bd_, n) for n in ("env", "python3", "pipeline.py", "pcbr"))
    for p_, s_ in ((fenv, "env stand-in\n"), (fpy, "python stand-in\n"), (fpl, "pipeline stand-in\n"), (fpcbr, "pcbr stand-in\n")):
        wtext(p_, s_)
    H = kcfg.sha256_file
    W1 = RC["a job line with an env prefix"]
    argv1 = [fenv, "PCBR_KICAD_LOCK=/r/locks/w0.lock", "XDG_CONFIG_HOME=/r/kcfg/b1/board/config", fpy, fpl,
             "/q/b1.kicad_pcb", "/r/boards/b1", "--id", "b1", "--threads", "4", "--pcbr", fpcbr, "--limits", "S6=60"]
    base1 = {"PATH": "/usr/bin:/bin", "OMP_NUM_THREADS": "1", "PCBR_KICAD_LOCK": "/old.lock", "API_TOKEN": "secret",
             "HOME": "/root", "PCBR_SEED0": "1"}
    got = None
    if rr:
        r1 = rr(list(argv1), cwd="/r", env=base1, cmd="the line", extra={"id": "b1"})
        got = {"keys": sorted(r1), "argv as started": r1.get("argv") == argv1, "cmd": r1.get("cmd"), "cwd": r1.get("cwd"),
               "launcher: env's path and sha256": r1.get("launcher") == {"path": fenv, "sha256": H(fenv)},
               "env_prefix": r1.get("env_prefix"), "exe_index": r1.get("exe_index"),
               "exe: python's path and sha256": r1.get("exe") == {"path": fpy, "sha256": H(fpy)},
               "script: pipeline.py's path and sha256": r1.get("script") == {"path": fpl, "sha256": H(fpl)},
               "pcbr: the --pcbr binary's path and sha256": r1.get("pcbr") == {"path": fpcbr, "sha256": H(fpcbr)},
               "env": r1.get("env"), "extra id": r1.get("id")}
    case("run_record: a job line with an env prefix", got, W1)
    got = None
    if rr:
        r2 = rr([fpy, "-B", fpl, "one", "--id", "b2"], cwd=work, env={"PATH": bd_})
        got = {"launcher": r2.get("launcher"), "env_prefix": r2.get("env_prefix"), "exe_index": r2.get("exe_index"),
               "exe: path and sha256": r2.get("exe") == {"path": fpy, "sha256": H(fpy)},
               "script after a flag": r2.get("script") == {"path": fpl, "sha256": H(fpl)}, "pcbr": r2.get("pcbr")}
    case("run_record: a line with no prefix", got, RC["a line with no prefix"])
    got = None
    if rr:
        r3 = rr(["no-such-program-x", "gone.py"], cwd=work, env={"PATH": bd_})
        got = {"exe": r3.get("exe"), "script": r3.get("script")}
    case("run_record: a program and a script that cannot be found", got, RC["a program and a script that cannot be found"])
    for k_, c_ in enumerate(RC["a command string is split as its program reads it"]):
        case("split_cmdline %d (is_win %s)" % (k_, c_["is_win"]), sc(c_["in"], is_win=c_["is_win"]) if sc else None, c_["out"])
    got = None
    if rr:
        line = '"%s" "%s" --id b3' % (fpy, fpl)
        r4 = rr(line, cwd=work, env={}, is_win=os.name == "nt")
        got = r4.get("argv") == [fpy, fpl, "--id", "b3"] and r4.get("cmd") == line and r4.get("exe") == {"path": fpy, "sha256": H(fpy)}
    case("run_record: a command string given as argv", got, RC["a command string given as argv: split, cmd kept, exe found"])
    got = None
    if rr and wr:
        rp_ = os.path.join(work, "rr", "boards", "b1", "RUNARGS.json")
        wr(rp_, r1)
        with open(rp_, encoding="utf-8") as f:
            got = json.load(f) == r1
    case("write_run_record: reads back", got, RC["write_run_record: the file reads back as the record"])
    # M54: no JENV.json is written for a template that names a library outside it
    case("jenv collect refuses a template naming a library outside it",
         raises(jenv.collect, t_bad, "fixture-box", cli, "/usr/bin/python3", env=env, run=fake, is_win=False),
         M54["jenv.collect refuses such a template (no JENV.json for it)"])
    p1, p2 =os.path.join(work, "j1", "JENV.json"), os.path.join(work, "j2", "JENV.json")
    id1 = jenv.write(p1, d1)
    id2 = jenv.write(p2, jenv.collect(tpl, "fixture-box", cli, "/usr/bin/python3", env=env, run=fake, is_win=False))
    case("jenv written twice: same bytes, same id", id1 == id2 and open(p1, "rb").read() == open(p2, "rb").read(),
         J["written twice: same bytes, same id"])
    case("jenv the id is the sha256 of the file", id1 == kcfg.sha256_file(p1), J["the id is the sha256 of the file"])
    tpl2 = os.path.join(work, "template2")
    wtext(os.path.join(tpl2, "kicad", "9.0", "kicad_common.json"), '{"system": {"language": "Default"}}\n')
    wtext(os.path.join(tpl2, "kicad", "9.0", "fp-lib-table"), "(fp_lib_table (lib y))\n")
    id3 = jenv.write(os.path.join(work, "j3", "JENV.json"), jenv.collect(tpl2, "fixture-box", cli, "/usr/bin/python3", env=env, run=fake, is_win=False))
    case("jenv a template file changed: a new id", id3 != id1, J["a template file changed: a new id"])
    case("run_record_prefixes (A4)", sorted(jenv.RUN_RECORD_PREFIXES), exp["run_record_prefixes (RUN_RECORDS rule 3 + A4)"])
    s = exp["run_record_env of a sample"]
    case("run_record_env of a sample", sorted(jenv.run_record_env(s["in"])), s["out"])
    # kicad_env
    E = exp["kicad_env"]
    case("kicad_env POSIX language from PCB_KICAD_LANG", kicad_env.language_now({"PCB_KICAD_LANG": "C.UTF-8", "LANG": "x"}, is_win=False),
         E["POSIX language from PCB_KICAD_LANG"])
    # Line 53 (coordinator 11-18 06:2x): every job key is taken out first, the A3 pre-flight's own job pair and
    # PCBR_KICAD_JOBDIR included, so these cases see only what they set
    saved = {k: os.environ.get(k) for k in ("PCB_JENV", "KICAD_CONFIG_HOME", "XDG_CONFIG_HOME", "PCB_KICAD_LANG",
                                             "KICAD_CACHE_HOME", "PCB_KICAD_TEMPLATE", "XDG_CACHE_HOME",
                                             "PCBR_KICAD_JOBDIR")}
    try:
        for k in saved:
            os.environ.pop(k, None)
        # the platform's own job: the Windows-shaped jw on the PC, the POSIX jp on Linux (run_fx.py's jw / jp above;
        # Line 53 fix 2, coordinator 11-18 08:0x: before, Linux read jw's env, which has no XDG pair, KeyError on the box)
        job = jw if kicad_env._IS_WIN else jp
        jw_kc = os.path.join(job["kcfg"]["board"]["path"], "kicad") if kicad_env._IS_WIN else job["kcfg"]["board"]["path"]
        cfg_key = "KICAD_CONFIG_HOME" if kicad_env._IS_WIN else "XDG_CONFIG_HOME"
        # the job config: on the PC the job's private KICAD_* pair; on Linux the job's four (its XDG pair and the
        # KICAD_* pair naming that pair's kicad folders, the 01:58 rule; Line 53)
        job_keys = ("KICAD_CONFIG_HOME", "KICAD_CACHE_HOME") if kicad_env._IS_WIN else (
            "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "KICAD_CONFIG_HOME", "KICAD_CACHE_HOME")
        if kicad_env._IS_WIN:   # the director's 11-16 17:2x PC rule (kicad_env.private_config): the job's private pair
            os.environ["KICAD_CONFIG_HOME"], os.environ["KICAD_CACHE_HOME"] = jw_kc, job["env"]["KICAD_CACHE_HOME"]
        case("kicad_env no PCB_JENV: no check", not raises(kicad_env.kicad_env), E["no PCB_JENV: no check"])
        os.environ[cfg_key] = jw_kc
        if not kicad_env._IS_WIN:
            for k in job_keys:
                os.environ[k] = job["env"][k]
        lang = kicad_env.language_now(dict(os.environ))
        good, other = os.path.join(work, "jl", "good.json"), os.path.join(work, "jl", "other.json")
        jenv.write(good, {"language": lang})
        jenv.write(other, {"language": dict(lang, **{list(lang)[0]: "xx-XX"})})
        os.environ["PCB_JENV"] = good
        case("kicad_env PCB_JENV, same language, job config set: runs", not raises(kicad_env.kicad_env),
             E["PCB_JENV, same language, job config set: runs"])
        os.environ["PCB_JENV"] = other
        case("kicad_env PCB_JENV, another language: refused", raises(kicad_env.kicad_env), E["PCB_JENV, another language: refused"])
        os.environ["PCB_JENV"] = good
        for k in job_keys:   # no job config variable at all (on the PC the pair, on Linux the four)
            os.environ.pop(k, None)
        case("kicad_env PCB_JENV, no job config variable: refused", raises(kicad_env.kicad_env),
             E["PCB_JENV, no job config variable: refused"])
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    linux_kicad_home(exp["kcfg_linux_kicad_home"], jp, kicad_env, jenv, work)
    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-ENV %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad), work))
    return 1 if bad else 0


def linux_kicad_home(X, jp, kicad_env, jenv, work):
    """JM 3.4 bullet 5 on Linux (coordinator 11-17 01:2x item 1): the job's KICAD_* pair is its XDG_* pair's kicad
    folders, and a pinned step needs all four (check_jenv run with kicad_env._IS_WIN set False)."""
    def same(a, b):
        return bool(a) and bool(b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    ok = all(same(e.get("KICAD_CONFIG_HOME"), os.path.join(e.get("XDG_CONFIG_HOME") or "", "kicad"))
             and same(e.get("KICAD_CACHE_HOME"), os.path.join(e.get("XDG_CACHE_HOME") or "", "kicad"))
             for e in (jp["env"], jp["judge_env"]))
    case("Linux: the job's KICAD_* pair", ok,
         X["POSIX job: KICAD_CONFIG_HOME = <XDG_CONFIG_HOME>/kicad and KICAD_CACHE_HOME = <XDG_CACHE_HOME>/kicad, in the "
           "board env and the judge env"])
    base = {"PCB_KICAD_LANG": "zh_CN.UTF-8", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
    xdg = {"XDG_CONFIG_HOME": os.path.join(work, "lx", "config"), "XDG_CACHE_HOME": os.path.join(work, "lx", "cache")}
    kh = {"KICAD_CONFIG_HOME": os.path.join(xdg["XDG_CONFIG_HOME"], "kicad"),
          "KICAD_CACHE_HOME": os.path.join(xdg["XDG_CACHE_HOME"], "kicad")}
    good = os.path.join(work, "lx", "JENV.json")
    saved = kicad_env._IS_WIN
    try:
        kicad_env._IS_WIN = False
        jenv.write(good, {"language": kicad_env.language_now(dict(base), is_win=False)})

        def runs(env):
            try:
                kicad_env.check_jenv(good, env)
                return True
            except kicad_env.KicadEnvRefused:
                return False
        case("Linux check_jenv: all four", runs(dict(base, **xdg, **kh)), X["POSIX check_jenv: the four variables set and agreeing: runs"])
        case("Linux check_jenv: XDG only", not runs(dict(base, **xdg)), X["POSIX check_jenv: XDG_* set, KICAD_* not: refused"])
        case("Linux check_jenv: KICAD_CONFIG_HOME elsewhere",
             not runs(dict(base, **xdg, **dict(kh, KICAD_CONFIG_HOME=os.path.join(work, "lx", "other", "kicad")))),
             X["POSIX check_jenv: KICAD_CONFIG_HOME is not <XDG_CONFIG_HOME>/kicad: refused"])
        case("Linux check_jenv: no KICAD_CACHE_HOME",
             not runs(dict(base, **xdg, KICAD_CONFIG_HOME=kh["KICAD_CONFIG_HOME"])),
             X["POSIX check_jenv: KICAD_CACHE_HOME missing: refused"])
    finally:
        kicad_env._IS_WIN = saved


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-ENV FAIL: %r" % (ex,))
        sys.exit(1)
