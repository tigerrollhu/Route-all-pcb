"""jenv.py: writes JENV.json, the pinned judge environment (JUDGE_MERGED.md 3.1-3.3, 3.5; owner G).

  python jenv.py write --out <set dir>\\JENV.json --template <config template> --platform NAME
                       [--kicad-cli PATH] [--kicad-py PATH]
  python jenv.py id <JENV.json>          prints the environment id (the file's sha256)
  python jenv.py check <JENV.json> [--template DIR]   measures every 3.2 item again (M15): the items that differ;
                                         exit 1 when any does

JENV.json holds what lies outside our own code and is the same for every job (3.2): kicad {cli_version (what
`kicad-cli version` prints), pcbnew_version (pcbnew's build version string), cli_sha256, kicad_cli, kicad_py};
platform (the box image or the PC, by name); language (harness/kicad_env.language_now: PCB_KICAD_LANG, LC_ALL, LANG on
the box; on the PC the configured language of the template and the Windows UI language); kicad_config_template {path,
listing_sha256, files} (box/kcfg.py's listing hash); python {venv, kicad}; env: every variable with the prefixes
KICAD, PCB_KICAD, LC_, LANG, LD_, DISPLAY; preload {LD_PRELOAD, ld.so.preload}: each library they name, with its
sha256 (null when missing); online_cpus (AUDIT_MERGED M15, JM 3.2: all of these are in the id). Not in it (3.2, 3.3):
any PCBR_ key, the per-job paths (kcfg.PER_JOB_KEYS), the judge pack, the pin, the board set, the pcbr binary, and no
time stamp, so the same environment always gives the same file. The file is written with sorted keys; its sha256 is
the environment id. It is written next to set.json before the first board (3.5).

RUN_RECORD_PREFIXES / run_record_env: the variables a run record keeps (RUN_RECORDS.md rule 3 with its CARGO_ and
RUSTUP_, plus A4's PCB_KICAD, PCB_JAVA, XDG_, LC_, LANG and RF 4's ledger line of M15: LD_, DISPLAY, PLACE_, _JAVA,
JDK_, TZ, TMP, TEMP, TMPDIR, APPDATA, USERPROFILE; every *_NUM_THREADS and PATH).
run_record / write_run_record / split_cmdline: one process's run record (RUN_RECORDS.md rules 1-3, AUDIT_MERGED M15,
JM 5.6): argv as started, cwd, the exe, script and --pcbr binary with their sha256, an `env K=V` prefix, and the env by
run_record_env; run_set writes it per job as boards/<id>/RUNARGS.json, the rejudge drivers as logs/<id>.RUNARGS.json.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "harness"))
import kcfg  # noqa: E402

ENV_PREFIXES = ("KICAD", "PCB_KICAD", "LC_", "LANG", "LD_", "DISPLAY")
RUN_RECORD_PREFIXES = ("PCBR_", "S5U_", "KICAD", "JAVA", "PYTHON", "OMP_", "OPENBLAS_", "RAYON_", "MKL_",
                       "CARGO_", "RUSTUP_",
                       "PCB_KICAD", "PCB_JAVA", "XDG_", "LC_", "LANG",
                       "LD_", "DISPLAY", "PLACE_", "_JAVA", "JDK_", "TZ", "TMP", "TEMP", "TMPDIR", "APPDATA", "USERPROFILE")
LD_SO_PRELOAD = "/etc/ld.so.preload"


def run_record_env(env=None):
    env = os.environ if env is None else env
    return {k: v for k, v in env.items() if k.startswith(RUN_RECORD_PREFIXES) or k.endswith("_NUM_THREADS") or k == "PATH"}


def split_cmdline(cmd, is_win=None):
    """The argument vector a command string gives its program. Windows: the C runtime's rules (CommandLineToArgvW):
    whitespace outside quotes separates; 2n backslashes before a quote give n and the quote toggles quoting; 2n+1
    give n and a literal quote; other backslashes are literal; the program name ends at its closing quote or at
    whitespace. Elsewhere: shlex.split (plat.argv's rule)."""
    is_win = (os.name == "nt") if is_win is None else is_win
    if not is_win:
        import shlex
        return shlex.split(cmd)
    out, i, n = [], 0, len(cmd)
    while i < n and cmd[i] in " \t":
        i += 1
    if i < n:   # the program name
        if cmd[i] == '"':
            j = cmd.find('"', i + 1)
            j = n if j < 0 else j
            out.append(cmd[i + 1:j])
            i = j + 1
        else:
            j = i
            while j < n and cmd[j] not in " \t":
                j += 1
            out.append(cmd[i:j])
            i = j
    while True:
        while i < n and cmd[i] in " \t":
            i += 1
        if i >= n:
            return out
        arg, quoted = [], False
        while i < n and (quoted or cmd[i] not in " \t"):
            if cmd[i] == "\\":
                j = i
                while j < n and cmd[j] == "\\":
                    j += 1
                k = j - i
                if j < n and cmd[j] == '"':
                    arg.append("\\" * (k // 2))
                    if k % 2:
                        arg.append('"')
                    else:
                        quoted = not quoted
                    i = j + 1
                else:
                    arg.append("\\" * k)
                    i = j
            elif cmd[i] == '"':
                quoted = not quoted
                i += 1
            else:
                arg.append(cmd[i])
                i += 1
        out.append("".join(arg))


def _file_rec(path, cwd=None, env=None, search=False):
    """{path, sha256} of a program or file named on a command line: a bare program name is looked up on the PATH the
    process gets; a relative path is read against cwd; sha256 null when nothing is there."""
    import shutil
    p = path
    if search and not os.path.dirname(path):
        pth = next((v for k, v in (env or {}).items() if k.upper() == "PATH"), None)
        p = shutil.which(path, path=pth) or path
    full = p if os.path.isabs(p) or not cwd else os.path.join(cwd, p)
    return {"path": p, "sha256": kcfg.sha256_file(full) if os.path.isfile(full) else None}


def run_record(argv, cwd=None, env=None, cmd=None, extra=None, is_win=None):
    """RUN_RECORDS.md rules 1-3 (AUDIT_MERGED M15, JM 5.6; JM 3.4 puts the job's config copies in it through extra):
    one process's run record, made before it starts. -> {argv (as started; a command string is split by
    split_cmdline and kept as cmd), cmd, cwd, launcher {path, sha256} and env_prefix {K: V} (an `env K=V ...` prefix,
    else null and {}), exe_index (argv's index of the program run), exe {path, sha256}, script {path, sha256} (the
    first .py argument after the exe, else null), pcbr {path, sha256} (the --pcbr argument, else null), env
    (run_record_env of the process's variables, the prefix's assignments applied)} with extra's keys added."""
    if isinstance(argv, str):
        cmd = argv if cmd is None else cmd
        argv = split_cmdline(argv, is_win)
    argv = [str(a) for a in argv]
    env = dict(env if env is not None else os.environ)
    launcher, prefix, k = None, {}, 0
    if argv and os.path.basename(argv[0]).lower() in ("env", "env.exe"):
        launcher = _file_rec(argv[0], cwd, env, search=True)
        k = 1
        while k < len(argv) and "=" in argv[k] and not argv[k].startswith("-"):
            key, val = argv[k].split("=", 1)
            prefix[key] = val
            k += 1
    env.update(prefix)
    exe = _file_rec(argv[k], cwd, env, search=True) if k < len(argv) else None
    script = next((_file_rec(a, cwd) for a in argv[k + 1:] if a.lower().endswith(".py")), None)
    pcbr = None
    for i, a in enumerate(argv[k + 1:], k + 1):
        if a == "--pcbr" and i + 1 < len(argv):
            pcbr = _file_rec(argv[i + 1], cwd)
            break
        if a.startswith("--pcbr="):
            pcbr = _file_rec(a.split("=", 1)[1], cwd)
            break
    rec = {"argv": argv, "cmd": cmd, "cwd": cwd, "launcher": launcher, "env_prefix": prefix,
           "exe_index": k if k < len(argv) else None, "exe": exe, "script": script, "pcbr": pcbr,
           "env": dict(sorted(run_record_env(env).items()))}
    rec.update(extra or {})
    return rec


def write_run_record(path, rec):
    """The record as JSON at path (RUNARGS.json), written whole (a temp file, then replaced)."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    os.replace(tmp, path)
    return path


def online_cpus():
    """The machine's online CPU count (POSIX sysconf SC_NPROCESSORS_ONLN, else os.cpu_count())."""
    try:
        n = os.sysconf("SC_NPROCESSORS_ONLN")
        if isinstance(n, int) and n > 0:
            return n
    except (AttributeError, ValueError, OSError):
        pass
    return os.cpu_count()


def _libs(names):
    return [{"path": p, "sha256": kcfg.sha256_file(p) if os.path.isfile(p) else None} for p in names]


def preload(env, preload_file):
    """M15: every library the dynamic loader preloads: LD_PRELOAD's entries (separated by os.pathsep, ':' on the box,
    or by spaces) and the whitespace-separated entries of preload_file (ld.so.preload; None: none), each with its
    sha256."""
    lp = [x for x in (env.get("LD_PRELOAD") or "").replace(os.pathsep, " ").split() if x]
    fl = []
    if preload_file and os.path.isfile(preload_file):
        with open(preload_file, encoding="utf-8", errors="replace") as f:
            fl = f.read().split()
    return {"LD_PRELOAD": _libs(lp), "ld.so.preload": _libs(fl)}


_LOGDIR = []   # this process's folder for the records of its KiCad steps (one temp folder)


def _kstep():
    """router kicad_step: one on sys.path already, else the pack's router\\py beside box\\"""
    try:
        import kicad_step
    except ImportError:
        sys.path.append(os.path.normpath(os.path.join(HERE, "..", "router", "py")))
        import kicad_step
    return kicad_step


def kstep_run(step, cmd, env):
    """One KiCad start as a router kicad_step.run step (JUDGE_MERGED 2.1: a start outside it raises
    KicadLaunchOutsideStep; coordinator 11-17 12:5x on J's line 34, N13 brought before the pin; v2 F7 fix, before:
    subprocess.run): up to 3 starts whatever the cause (2.4), its records in this process's temp folder
    (kicad_steps.jsonl). -> its stdout; a failed step raises kicad_step.KicadStepError, as check=True did."""
    import tempfile
    ks = _kstep()
    if not _LOGDIR:
        _LOGDIR.append(tempfile.mkdtemp(prefix="jenv_kicad_"))
    with ks.context("jenv", log=os.path.join(_LOGDIR[0], "kicad_steps.jsonl")):
        out, _ = ks.run(step, list(cmd), reports=[], timeout=300, env=env)
    return out


def _run(cmd):
    import kicad_env
    return kstep_run("jenv_measure", cmd, kicad_env.kicad_env())


def collect(template, platform, kicad_cli, kicad_py, env=None, run=None, is_win=None, preload_file="default"):
    import kicad_env
    kcfg.require_libs_inside(template)   # M54 (JM 3.2): such a template is refused, no JENV.json names it
    env = dict(os.environ) if env is None else dict(env)
    run = run or _run
    is_win = (os.name == "nt") if is_win is None else is_win
    if preload_file == "default":
        preload_file = None if is_win else LD_SO_PRELOAD
    lang_env = dict(env)
    if is_win:   # the language KiCad reads from the template (every job's copy has its bytes)
        lang_env["KICAD_CONFIG_HOME"] = os.path.join(template, "kicad")
    return {
        "kicad": {"cli_version": run([kicad_cli, "version"]).strip(),
                  "pcbnew_version": run([kicad_py, "-c", "import pcbnew; print(pcbnew.GetBuildVersion())"]).strip(),
                  "cli_sha256": kcfg.sha256_file(kicad_cli), "kicad_cli": kicad_cli, "kicad_py": kicad_py},
        "platform": platform,
        "language": kicad_env.language_now(lang_env, is_win=is_win),
        "kicad_config_template": dict(kcfg.listing(template), path=template),
        "python": {"venv": sys.version, "kicad": run([kicad_py, "-c", "import sys; print(sys.version)"]).strip()},
        "env": {k: v for k, v in sorted(env.items()) if k.startswith(ENV_PREFIXES) and k not in kcfg.PER_JOB_KEYS},
        "preload": preload(env, preload_file),
        "online_cpus": online_cpus(),
    }


NOT_ITEMS = ("kicad_config_template.path",)   # where the template sits is not a 3.2 item; its listing hash is


def differences(a, b, pre=""):
    """The dotted keys at which two JENV dicts differ (a dict compared key by key, anything else as a whole)."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            out += differences(a.get(k), b.get(k), "%s%s." % (pre, k))
        return out
    return [] if a == b else [pre[:-1]]


def remeasure(j, template=None, env=None, run=None, is_win=None, preload_file="default"):
    """AUDIT_MERGED M15 (JM:234, J-A-31): every item of 3.2 measured again on this machine with JENV.json's own
    KiCad programs and template (or `template`, a copy with the same bytes elsewhere) -> the dotted items that differ
    from JENV.json j ([]: the same environment). A measurement that fails is itself a difference."""
    k = j.get("kicad") or {}
    tpl = template or (j.get("kicad_config_template") or {}).get("path")
    try:
        now = collect(tpl, j.get("platform"), k.get("kicad_cli"), k.get("kicad_py"), env=env, run=run, is_win=is_win,
                      preload_file=preload_file)
    except Exception as e:  # noqa: BLE001
        return ["measurement failed: %r" % (e,)]
    return [d for d in differences(j, now) if d not in NOT_ITEMS]


def kicad_cli_record(cli, run=None, env=None):
    """M15: the job ledger's kicad_cli: {path, sha256 of the binary, version line (`kicad-cli version`)}. With `env`
    (the job's own variables: its config copy) the version runs under it; else under harness kicad_env(). Either way
    as the kicad_step.run step kicad_cli_record (kstep_run; JUDGE_MERGED 2.1, N13)."""
    if run is None:
        import kicad_env as _ke
        # a job's pair passes as it is; no pair: a private copy (JM 3.4 bullet 5, line 25)
        env = _ke.private_config(env) if env is not None else _ke.kicad_env()

        def run(cmd):
            return kstep_run("kicad_cli_record", cmd, env)
    return {"path": cli, "sha256": kcfg.sha256_file(cli), "version": run([cli, "version"]).strip()}


def write(path, data):
    """-> the environment id (sha256 of the bytes written)."""
    b = (json.dumps(data, indent=1, sort_keys=True) + "\n").encode("utf-8")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(b)
    os.replace(tmp, path)
    return hashlib.sha256(b).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jenv.py")
    sub = ap.add_subparsers(dest="mode")
    w = sub.add_parser("write")
    w.add_argument("--out", required=True)
    w.add_argument("--template", required=True)
    w.add_argument("--platform", required=True)
    w.add_argument("--kicad-cli")
    w.add_argument("--kicad-py")
    i = sub.add_parser("id")
    i.add_argument("path")
    c = sub.add_parser("check")
    c.add_argument("path")
    c.add_argument("--template")
    a = ap.parse_args(argv)
    if a.mode == "check":
        with open(a.path, encoding="utf-8") as f:
            diff = remeasure(json.load(f), template=os.path.abspath(a.template) if a.template else None)
        print(json.dumps({"jenv": os.path.abspath(a.path), "differ": diff}))
        return 1 if diff else 0
    if a.mode == "write":
        import kicad_env
        d = collect(os.path.abspath(a.template), a.platform, a.kicad_cli or kicad_env.KICAD_CLI, a.kicad_py or kicad_env.KICAD_PY)
        print(json.dumps({"jenv": os.path.abspath(a.out), "environment_id": write(a.out, d)}))
        return 0
    if a.mode == "id":
        print(kcfg.sha256_file(a.path))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
