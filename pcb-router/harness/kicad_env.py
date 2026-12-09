"""Paths to the KiCad 9.0.8 install and a clean environment for its tools.

Windows (unchanged): the portable install under <data root>\\KiCad9 with its own python.exe.
Linux box (box\\install.sh): KiCad 9.0.8, kicad-cli in /usr/local/bin (built from the 9.0.8 tag) or
/usr/bin (PPA .deb), the pcbnew module in the system python3. Overrides: PCB_KICAD_ROOT, PCB_KICAD_CLI, PCB_KICAD_PY (Linux),
PCB_JAVA, PCB_FREEROUTING_JAR; the data root is router\\py\\plat.py's (env PCBR_DATA).
"""
import os
import sys

_RPY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "router", "py")
if _RPY not in sys.path:
    sys.path.append(_RPY)
try:
    import plat  # noqa: E402  (router\py\plat.py)
    _IS_WIN, _data = plat.IS_WIN, plat.data
except ImportError:  # a router snapshot older than plat.py
    _IS_WIN = os.name == "nt"

    def _data(*parts):
        root = os.environ.get("PCBR_DATA") or (r"C:\Users\notin\pcb-route-data" if _IS_WIN
                                               else os.path.expanduser("~/pcb-route-data"))
        return os.path.join(root, *parts)

if _IS_WIN:
    KICAD_ROOT = os.environ.get("PCB_KICAD_ROOT", _data("KiCad9"))
    KICAD_BIN = os.path.join(KICAD_ROOT, "bin")
    KICAD_CLI = os.path.join(KICAD_BIN, "kicad-cli.exe")
    KICAD_PY = os.path.join(KICAD_BIN, "python.exe")
    JAVA = os.environ.get("PCB_JAVA", r"C:\Program Files\Eclipse Adoptium\jdk-25.0.4.101-hotspot\bin\java.exe")
else:
    # /usr/local: KiCad built from the 9.0.8 tag (install.sh route 3); /usr: the PPA .deb (routes 1, 2)
    _CLI0 = next((p for p in ("/usr/local/bin/kicad-cli", "/usr/bin/kicad-cli") if os.path.exists(p)), "/usr/bin/kicad-cli")
    KICAD_ROOT = os.environ.get("PCB_KICAD_ROOT", os.path.dirname(os.path.dirname(_CLI0)))
    KICAD_BIN = os.path.join(KICAD_ROOT, "bin")
    KICAD_CLI = os.environ.get("PCB_KICAD_CLI", os.path.join(KICAD_BIN, "kicad-cli"))
    KICAD_PY = os.environ.get("PCB_KICAD_PY", "/usr/bin/python3")
    JAVA = os.environ.get("PCB_JAVA", "java")
FREEROUTING_JAR = os.environ.get("PCB_FREEROUTING_JAR", _data("dl", "freerouting", "freerouting-2.5.0.jar"))


def _guard():
    """harness/kicad_guard.py, loaded from beside this file, and its state for this process (installed on the first
    call in a process, by this or by a site-packages copy's .pth): JUDGE_MERGED 2.1 "A KiCad launch in the pack that
    does not go through `kicad_step.run` raises a named error before any KiCad process starts" (coordinator 11-17 12:5x
    on J's line 34, option (a); v2 F7 fix, before: no guard). Every importer of this module has the hook."""
    import importlib.util
    mod = sys.modules.get("kicad_guard")
    if mod is None:
        spec = importlib.util.spec_from_file_location(
            "kicad_guard", os.path.join(os.path.dirname(os.path.abspath(__file__)), "kicad_guard.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["kicad_guard"] = mod
        spec.loader.exec_module(mod)
    return mod, mod.install()


_GUARD_MOD, _GUARD = _guard()
KicadLaunchOutsideStep = _GUARD.error   # the class this process's guard raises (catch this one)


# Which KiCad (harness/kicad_versions.py, 12-08): PCB_KICAD_VER unset = the judge 9.0.8, everything as before. A
# non-judge version is chosen by kicad_versions.apply(), which sets PCB_KICAD_ROOT / _CLI / _PY (read above),
# PCB_KICAD_CFGDIR and that version's pinned template; it is refused under PCB_JENV (scored jobs run on the judge only).
KICAD_VER = os.environ.get("PCB_KICAD_VER") or "9.0.8"
IS_JUDGE = KICAD_VER == "9.0.8"
KICAD_VERSION_DIR = os.environ.get("PCB_KICAD_CFGDIR") or ("9.0" if IS_JUDGE else ".".join(KICAD_VER.split(".")[:2]))


def _windows_ui_language():
    try:
        import ctypes
        k = ctypes.windll.kernel32
        lid = k.GetUserDefaultUILanguage()
        buf = ctypes.create_unicode_buffer(85)
        n = k.LCIDToLocaleName(lid, buf, 85, 0)
        return buf.value if n else "langid %d" % lid
    except Exception as e:  # noqa: BLE001
        return "unknown (%r)" % (e,)


def language_now(env=None, is_win=None):
    """The language KiCad runs in under `env` (JUDGE_MERGED 3.2): on the box PCB_KICAD_LANG, LC_ALL and LANG as
    kicad_env() sets them; on the PC the configured language of the config in force (KICAD_CONFIG_HOME, else the
    user's) and the Windows UI language it falls back to."""
    env = dict(os.environ) if env is None else dict(env)
    is_win = _IS_WIN if is_win is None else is_win
    if not is_win:
        if env.get("PCB_KICAD_LANG"):
            env["LC_ALL"] = env["LANG"] = env["PCB_KICAD_LANG"]
        return {"PCB_KICAD_LANG": env.get("PCB_KICAD_LANG"), "LC_ALL": env.get("LC_ALL"), "LANG": env.get("LANG")}
    base = env.get("KICAD_CONFIG_HOME") or os.path.join(env.get("APPDATA", ""), "kicad")
    configured = None
    try:
        import json
        with open(os.path.join(base, KICAD_VERSION_DIR, "kicad_common.json"), encoding="utf-8") as f:
            configured = (json.load(f).get("system") or {}).get("language")
    except (OSError, ValueError):
        pass
    return {"configured": configured, "ui_language": _windows_ui_language()}


class KicadEnvRefused(RuntimeError):
    """kicad_env refuses the KiCad step (its text starts "kicad_env refused"); the crash retry's kicad_step.env_or_stop
    turns it into KicadRunStop("env_refused"): the run stops, no row (coordinator 11-16 23:49)."""


def check_jenv(path, env):
    """JUDGE_MERGED 3.4, 3.6: under PCB_JENV a KiCad step needs its job's config copy and the language JENV.json
    records; otherwise it is refused (KicadEnvRefused, a RuntimeError; coordinator 11-16 23:49: named, so the crash
    retry knows it by its class)."""
    import json
    with open(path, encoding="utf-8") as f:
        want = json.load(f).get("language")
    keys = ("KICAD_CONFIG_HOME",) if _IS_WIN else ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "KICAD_CONFIG_HOME",
                                                    "KICAD_CACHE_HOME")
    missing = [k for k in keys if not env.get(k)]
    if missing:
        raise KicadEnvRefused("kicad_env refused: PCB_JENV is set but %s is not (the step would read the user's own "
                              "KiCad config, not its job's copy; JUDGE_MERGED 3.4)" % ", ".join(missing))
    if not _IS_WIN:   # JM 3.4 bullet 5 on Linux (11-17): the KICAD_* pair names the XDG pair's kicad folders
        for k, x in (("KICAD_CONFIG_HOME", "XDG_CONFIG_HOME"), ("KICAD_CACHE_HOME", "XDG_CACHE_HOME")):
            if os.path.normpath(os.path.abspath(env[k])) != os.path.normpath(os.path.abspath(os.path.join(env[x], "kicad"))):
                raise KicadEnvRefused("kicad_env refused: %s %s is not %s/kicad (%s); a job's two pairs name one folder "
                                      "(JUDGE_MERGED 3.4)" % (k, env[k], x, env[x]))
    now = language_now(env)
    if now != want:
        raise KicadEnvRefused("kicad_env refused: the language in force %r is not JENV.json's %r (%s; JUDGE_MERGED "
                              "3.6)" % (now, want, path))


USER_CONFIG_DIR = os.path.join(os.environ.get("APPDATA", ""), "kicad", KICAD_VERSION_DIR)   # the user's own (PC)


def _user_dirs(env):
    """The user's own KiCad folders on Windows: %APPDATA%\\kicad (config) and %LOCALAPPDATA%\\kicad (cache)."""
    return [os.path.join(env[k], "kicad") for k in ("APPDATA", "LOCALAPPDATA") if env.get(k)]


def _inside(p, dirs):
    p = os.path.normcase(os.path.abspath(p))
    return any(p == os.path.normcase(os.path.abspath(d)) or p.startswith(os.path.normcase(os.path.abspath(d)) + os.sep)
               for d in dirs)


def _kcfg():
    """box/kcfg.py, the one implementation of the template copy, its listing hash and its language."""
    bx = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "box")
    if bx not in sys.path:
        sys.path.insert(0, bx)
    import kcfg
    return kcfg


# The pinned box template (JUDGE_PACKS.md "KiCad config templates (JM 3.2)", box_first_908): what a Linux process that is
# not a job's starts from (JM 3.4 bullet 5 "scored or not"; coordinator 11-17 01:40 item 2)
BOX_TEMPLATE = (os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "box", "kcfg_templates",
                             "box_first_908"),
                "9ca2a6d0314ddac816d5355b18cb239cf470a8e331c27167998ee6ca0a165db1")
# The pinned PC template (JUDGE_PACKS.md, pc_first_908): on the PC a PCB_KICAD_TEMPLATE is copied only when its listing
# hash is this one (JM 3.4 bullet 5 "a private copy of the pinned template"; coordinator 01:58 on line 24)
PC_TEMPLATE = (os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "box", "kcfg_templates",
                            "pc_first_908"),
               "de5f9fa030d21d8d93635dac94b22dcd66cbd03736922dc7277de3aff5d2a93a")
if not IS_JUDGE:   # a non-judge version's own pinned template (tools/kicad_bump/bump.py made it and wrote its hash)
    if not (os.environ.get("PCB_KICAD_TEMPLATE") and os.environ.get("PCB_KICAD_TEMPLATE_SHA")):
        raise KicadEnvRefused("kicad_env refused: PCB_KICAD_VER %s needs PCB_KICAD_TEMPLATE and PCB_KICAD_TEMPLATE_SHA "
                           "(set by harness/kicad_versions.apply)" % KICAD_VER)
    if os.environ.get("PCB_JENV"):
        raise KicadEnvRefused("kicad_env refused: PCB_KICAD_VER %s under PCB_JENV; scored and pinned jobs run only on the "
                           "judge 9.0.8" % KICAD_VER)
    BOX_TEMPLATE = PC_TEMPLATE = (os.environ["PCB_KICAD_TEMPLATE"], os.environ["PCB_KICAD_TEMPLATE_SHA"])


def _private_config_linux(env, user_dirs, root, box_template):
    """private_config on Linux (JM 3.4 bullet 5: "On every platform, every KiCad process, scored or not, runs with
    KICAD_CONFIG_HOME and KICAD_CACHE_HOME set to a private copy"; coordinator 11-17 01:40 item 2)."""
    dirs = user_config_dirs(env, is_win=False) if user_dirs is None else list(user_dirs)
    cfg, cache = env.get("KICAD_CONFIG_HOME"), env.get("KICAD_CACHE_HOME")
    bad = [k for k, v in (("KICAD_CONFIG_HOME", cfg), ("KICAD_CACHE_HOME", cache)) if v and _inside(v, dirs)]
    if bad:
        raise KicadEnvRefused("kicad_env refused: %s inside the user's own KiCad folders %s (JUDGE_MERGED 3.4: no KiCad "
                              "process uses them)" % (bad, dirs))
    if cfg and cache:
        return env
    if env.get("PCB_JENV"):
        raise KicadEnvRefused("kicad_env refused: PCB_JENV is set but KICAD_CONFIG_HOME / KICAD_CACHE_HOME are not: a "
                              "scored or pinned step runs on its job's own copy (JUDGE_MERGED 3.4)")
    if env.get("PCBR_KICAD_JOBDIR"):   # a job env without its KICAD_* pair: a fresh copy would replace the job's own
        raise KicadEnvRefused("kicad_env refused: PCBR_KICAD_JOBDIR %s is set but KICAD_CONFIG_HOME / KICAD_CACHE_HOME "
                              "are not (a job env made by a box/kcfg.py older than 36f14e6, XDG_* only); the job's copy "
                              "needs both pairs on Linux (JUDGE_MERGED 3.4)" % env["PCBR_KICAD_JOBDIR"])
    kcfg = _kcfg()
    tpl, want = box_template or BOX_TEMPLATE
    tpl = env.get("PCB_KICAD_TEMPLATE") or tpl   # JM 3.4 bullet 5: "a private copy of the pinned template", any path
    try:
        got = kcfg.listing(tpl)["listing_sha256"]
    except ValueError as e:
        raise KicadEnvRefused("kicad_env refused: the box config template %s is missing (%s; JUDGE_MERGED 3.4)" % (tpl, e))
    if got != want:
        raise KicadEnvRefused("kicad_env refused: the box config template %s has listing hash %s, not the pinned %s "
                              "(box_first_908, JUDGE_PACKS.md; JUDGE_MERGED 3.2, 3.4: a private copy of the pinned "
                              "template)" % (tpl, got, want))
    outside = kcfg.libs_outside(tpl)
    if outside:   # JUDGE_MERGED 3.2, AUDIT_MERGED M54
        raise KicadEnvRefused("kicad_env refused: the config template %s has library tables naming paths outside it %s; "
                              "such a template is refused (JUDGE_MERGED 3.2)" % (tpl, outside[:5]))
    import tempfile
    root = root or env.get("PCB_KICAD_CFG_ROOT") or _data("kcfg_auto")
    os.makedirs(root, exist_ok=True)
    d = tempfile.mkdtemp(prefix="k_", dir=root)
    kcfg.fresh_copy(tpl, os.path.join(d, "config"))
    os.makedirs(os.path.join(d, "cache", "kicad"))
    env.update({"XDG_CONFIG_HOME": os.path.join(d, "config"), "XDG_CACHE_HOME": os.path.join(d, "cache"),
                "KICAD_CONFIG_HOME": os.path.join(d, "config", "kicad"), "KICAD_CACHE_HOME": os.path.join(d, "cache", "kicad"),
                "PCB_KICAD_CFG_COPY": d})
    return env


def private_config(env, is_win=None, user_dirs=None, root=None, box_template=None, pc_template=None):
    """Windows (the director's 11-16 17:2x PC rule; JUDGE_MERGED 3.4): every KiCad process runs on a private
    KICAD_CONFIG_HOME and KICAD_CACHE_HOME, never on the user's own %APPDATA%\\kicad / %LOCALAPPDATA%\\kicad.
      - both set, neither inside the user's folders: passed through (box/kcfg.py's per-job copies, or a caller's own);
      - either inside the user's folders: refused;
      - unset under PCB_JENV (a scored or pinned job): refused; the job's own copy is required (3.4);
      - unset otherwise: a fresh copy of PCB_KICAD_TEMPLATE (a template in XDG layout, <template>\\kicad\\9.0\\...,
        box/kcfg.py's rule) in a new dir under `root` (PCB_KICAD_CFG_ROOT, default <data root>\\kcfg_auto), checked
        against the template's listing hash, with an empty cache; KICAD_CONFIG_HOME = <dir>\\config\\kicad,
        KICAD_CACHE_HOME = <dir>\\cache\\kicad, the dir in PCB_KICAD_CFG_COPY; no template: refused. The template's
        listing hash must be the pinned PC template's (PC_TEMPLATE, pc_first_908; `pc_template` = (path, hash) for
        tests), else refused, after the language and M54 checks (JM 3.4 bullet 5 "a private copy of the pinned
        template"; coordinator 01:58 on line 24; before: any template naming a language was copied).
    Language (RULES_GAPS 11-16 18:18, 18:23): the config a process gets must name its language (kcfg.config_language
    of KICAD_CONFIG_HOME; kcfg.template_language of the template, checked before the copy is made); otherwise refused,
    and KiCad is not started. The language is recorded in PCB_KICAD_CFG_LANGUAGE (a PCB_KICAD key: run records keep it).
    A template whose footprint or symbol library table names a path outside it is refused before the copy
    (kcfg.libs_outside; JUDGE_MERGED 3.2, AUDIT_MERGED M54).
    Linux (JM 3.4 bullet 5 "scored or not"; coordinator 11-17 01:40 item 2; before: env returned unchanged, so a
    process that was not a job's ran on env.sh's shared XDG_CONFIG_HOME /root/pcbr/xdg/config):
      - KICAD_CONFIG_HOME or KICAD_CACHE_HOME inside the user's ~/.config/kicad, ~/.cache/kicad, ~/.local/share/kicad
        (user_config_dirs): refused;
      - both set: passed through (box/kcfg.py's per-job pairs, or a caller's own);
      - unset under PCB_JENV, or with a job's PCBR_KICAD_JOBDIR set (a job env of a kcfg.py before 36f14e6): refused,
        no copy;
      - unset otherwise: a fresh copy of PCB_KICAD_TEMPLATE, else of the pinned box template BOX_TEMPLATE
        (box_first_908); either is refused unless its listing hash is the pinned one ("a private copy of the pinned
        template"; 40ddef8 had copied any PCB_KICAD_TEMPLATE), under `root` as on Windows, with an empty
        cache; XDG_CONFIG_HOME = <dir>/config, XDG_CACHE_HOME = <dir>/cache, KICAD_CONFIG_HOME = <dir>/config/kicad,
        KICAD_CACHE_HOME = <dir>/cache/kicad, the dir in PCB_KICAD_CFG_COPY. No language check (the box's language
        is PCB_KICAD_LANG's); M54's library-table check as on Windows.
    -> env (a new dict)."""
    env = dict(env)
    is_win = _IS_WIN if is_win is None else is_win
    if not is_win:
        return _private_config_linux(env, user_dirs, root, box_template)
    dirs = _user_dirs(env) if user_dirs is None else list(user_dirs)
    cfg, cache = env.get("KICAD_CONFIG_HOME"), env.get("KICAD_CACHE_HOME")
    bad = [k for k, v in (("KICAD_CONFIG_HOME", cfg), ("KICAD_CACHE_HOME", cache)) if v and _inside(v, dirs)]
    if bad:
        raise KicadEnvRefused("kicad_env refused: %s inside the user's own KiCad folders %s (director 11-16 17:2x: no "
                              "KiCad process on the PC may use or write them)" % (bad, dirs))
    no_lang = ("names no language (9.0\\kicad_common.json system.language absent, empty or \"Default\"); on the PC "
               "every KiCad process starts from a config template that names it (RULES_GAPS 11-16 18:18, 18:23)")
    if cfg and cache:
        lang = _kcfg().config_language(cfg)
        if lang is None:
            raise KicadEnvRefused("kicad_env refused: the private KiCad config %s %s" % (cfg, no_lang))
        env["PCB_KICAD_CFG_LANGUAGE"] = lang
        return env
    if env.get("PCB_JENV"):
        raise KicadEnvRefused("kicad_env refused: PCB_JENV is set but KICAD_CONFIG_HOME / KICAD_CACHE_HOME are not: a "
                              "scored or pinned step runs on its job's own copy (JUDGE_MERGED 3.4)")
    tpl = env.get("PCB_KICAD_TEMPLATE")
    if not tpl:
        raise KicadEnvRefused("kicad_env refused: on the PC every KiCad process needs a private KICAD_CONFIG_HOME and "
                              "KICAD_CACHE_HOME, or PCB_KICAD_TEMPLATE to copy one from (director 11-16 17:2x; "
                              "JUDGE_MERGED 3.4); neither is set")
    import tempfile
    kcfg = _kcfg()
    lang = kcfg.template_language(tpl)
    if lang is None:
        raise KicadEnvRefused("kicad_env refused: the config template %s %s" % (tpl, no_lang))
    outside = kcfg.libs_outside(tpl)
    if outside:   # JUDGE_MERGED 3.2, AUDIT_MERGED M54
        raise KicadEnvRefused("kicad_env refused: the config template %s has library tables naming paths outside it %s; "
                              "such a template is refused (JUDGE_MERGED 3.2)" % (tpl, outside[:5]))
    want = (pc_template or PC_TEMPLATE)[1]   # JM 3.4 bullet 5: "a private copy of the pinned template" (line 24)
    got = kcfg.listing(tpl)["listing_sha256"]
    if got != want:
        raise KicadEnvRefused("kicad_env refused: the config template %s has listing hash %s, not the pinned PC "
                              "template's %s (pc_first_908, JUDGE_PACKS.md; JUDGE_MERGED 3.2, 3.4: a private copy of the "
                              "pinned template)" % (tpl, got, want))
    root = root or env.get("PCB_KICAD_CFG_ROOT") or _data("kcfg_auto")
    os.makedirs(root, exist_ok=True)
    d = tempfile.mkdtemp(prefix="k_", dir=root)
    kcfg.fresh_copy(tpl, os.path.join(d, "config"))
    os.makedirs(os.path.join(d, "cache", "kicad"))
    env.update({"KICAD_CONFIG_HOME": os.path.join(d, "config", "kicad"), "KICAD_CACHE_HOME": os.path.join(d, "cache", "kicad"),
                "PCB_KICAD_CFG_COPY": d, "PCB_KICAD_CFG_LANGUAGE": lang})
    return env


def user_config_dirs(env=None, is_win=None):
    """The user's own KiCad folders (JM 3.4 "on every platform", "the user's own KiCad folders"; coordinator 11-17
    01:12): Windows %APPDATA%\\kicad (every version), %LOCALAPPDATA%\\kicad, %USERPROFILE%\\Documents\\KiCad; Linux
    ~/.config/kicad, ~/.cache/kicad, ~/.local/share/kicad (HOME). A folder whose base variable is unset is left out."""
    env = os.environ if env is None else env
    is_win = _IS_WIN if is_win is None else is_win
    if is_win:
        parts = (("APPDATA", ("kicad",)), ("LOCALAPPDATA", ("kicad",)), ("USERPROFILE", ("Documents", "KiCad")))
        return [os.path.join(env[k], *p) for k, p in parts if env.get(k)]
    home = env.get("HOME")
    if not home:
        return []
    return ["/".join([home.rstrip("/"), ".config", "kicad"]), "/".join([home.rstrip("/"), ".cache", "kicad"]),
            "/".join([home.rstrip("/"), ".local", "share", "kicad"])]


def _file_entry(p):
    import hashlib
    try:
        st = os.stat(p)
        with open(p, "rb") as f:
            return [st.st_size, st.st_mtime_ns, hashlib.sha256(f.read()).hexdigest()]
    except OSError as e:
        return ["unreadable", repr(e)]


def user_config_state(d=None, env=None, is_win=None, dirs=None):
    """The state of the user's own KiCad folders. Read only.
      - user_config_state(d): one folder, as before: {relative path: [size, mtime_ns, sha256]} of every file; {} when
        it does not exist.
      - user_config_state() (the default; JM 3.4, coordinator 11-17 01:12): every folder of user_config_dirs(env,
        is_win) (or `dirs`), keys with / separators: "<folder>/" -> "folder" or "absent" (a folder that appears later is
        a change), "<folder>/<sub>/" -> "folder" for every subfolder, "<folder>/<file>" -> [size, mtime_ns, sha256]."""
    if d is not None:
        out = {}
        for dp, dn, fn in os.walk(d):
            dn.sort()
            for n in sorted(fn):
                p = os.path.join(dp, n)
                out[os.path.relpath(p, d).replace(os.sep, "/")] = _file_entry(p)
        return out
    out = {}
    for top in (user_config_dirs(env, is_win) if dirs is None else dirs):
        k = top.replace("\\", "/").rstrip("/")
        if not os.path.isdir(top):
            out[k + "/"] = "absent"
            continue
        out[k + "/"] = "folder"
        for dp, dn, fn in os.walk(top):
            dn.sort()
            for n in dn:
                out[k + "/" + os.path.relpath(os.path.join(dp, n), top).replace(os.sep, "/") + "/"] = "folder"
            for n in sorted(fn):
                p = os.path.join(dp, n)
                out[k + "/" + os.path.relpath(p, top).replace(os.sep, "/")] = _file_entry(p)
    return out


def user_config_changes(before, after):
    """The files of the user's folder that were added, removed or changed (size, mtime or bytes) between two states."""
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


def kicad_env():
    env = dict(os.environ)
    # keep the venv's Python from leaking into KiCad's interpreter
    for k in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        env.pop(k, None)
    env["PATH"] = KICAD_BIN + os.pathsep + env.get("PATH", "")
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["OMP_NUM_THREADS"] = "1"
    if not _IS_WIN and os.environ.get("PCB_KICAD_LANG"):
        # the PC's KiCad speaks its Windows UI language (zh-CN); DRC descriptions are parsed for net names
        env["LC_ALL"] = env["LANG"] = os.environ["PCB_KICAD_LANG"]
    # every variable passes through, the per-job KICAD_CONFIG_HOME / KICAD_CACHE_HOME (Windows) and XDG_* (Linux) of
    # box/kcfg.py included; under a pinned environment (PCB_JENV = its JENV.json) a step is refused unless it runs on
    # its job's config copy in JENV.json's language. On every platform every process gets a private config or is
    # refused (private_config; director 11-16 17:2x; on Linux JM 3.4 bullet 5 "scored or not", 11-17)
    env = private_config(env)
    if not IS_JUDGE:   # a non-judge KiCad: its API changes patched back to 9.0.8's forms (harness/kcompat_site)
        env["PYTHONPATH"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kcompat_site")
    if os.environ.get("PCB_JENV"):
        check_jenv(os.environ["PCB_JENV"], env)
    return env


def main(argv=None):
    """`python kicad_env.py run -- <command> [args...]`: the command on kicad_env()'s environment, so a shell script
    starts KiCad only on a private copy of the pinned template (JM 3.4 bullet 5; coordinator 11-17 01:58 on J's line
    25: box/box.sh, box/install.sh and every .sh under box/ start KiCad through it, FX-KSTART). Its rc; a refusal of
    kicad_env() prints the reason and gives 78 (the command is not run); anything else gives 2.
    A command that starts a KiCad program (kicad_guard.launched: the program itself, or a launcher such as timeout
    whose words name one) runs as one router kicad_step.run step, `kicad_env_run`, with every exit status taken as
    the command's (a crash, a signal or our own time limit is started again, at most 3 starts; JUDGE_MERGED 2.1, 2.4;
    coordinator 11-17 12:5x, v2 F7 fix, before: subprocess.call), its output printed when it ends, its records in a
    new temp folder's kicad_steps.jsonl; without router kicad_step beside harness/ it gives 78. Any other command
    runs as before."""
    import subprocess
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) < 3 or a[:2] != ["run", "--"]:
        sys.stderr.write("usage: kicad_env.py run -- <command> [args...]\n")
        return 2
    try:
        env = kicad_env()
    except KicadEnvRefused as e:
        sys.stderr.write("%s\n" % e)
        sys.stderr.flush()
        return 78
    if not _GUARD_MOD.launched(a[2:], env):
        return subprocess.call(a[2:], env=env)
    try:
        import kicad_step
    except ImportError as e:
        sys.stderr.write("kicad_env refused: %s starts KiCad and router kicad_step is not importable (%r; JUDGE_MERGED 2.1)\n"
                         % (a[2], e))
        sys.stderr.flush()
        return 78
    import tempfile

    class _AnyRc:   # every exit status is the command's own: no rerun on it
        def __contains__(self, rc):
            return True
    d = tempfile.mkdtemp(prefix="kicad_env_run_")
    with kicad_step.context("kicad_env", log=os.path.join(d, "kicad_steps.jsonl")) as steps:
        try:
            out, err = kicad_step.run("kicad_env_run", a[2:], reports=[], env=env, ok_rcs=_AnyRc())
        except kicad_step.KicadStepError as e:
            sys.stderr.write("%s\n" % e)
            sys.stderr.flush()
            last = ((e.record or {}).get("tries") or [{}])[-1]
            return last.get("rc") if isinstance(last.get("rc"), int) else 1
    sys.stdout.write(out or "")
    sys.stdout.flush()
    sys.stderr.write(err or "")
    sys.stderr.flush()
    tries = (steps[-1].get("tries") if steps else None) or [{}]
    rc = tries[-1].get("rc")
    return rc if isinstance(rc, int) else 0


if __name__ == "__main__":
    sys.exit(main())
