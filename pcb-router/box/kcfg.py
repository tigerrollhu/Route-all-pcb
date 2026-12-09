"""kcfg.py: the KiCad config template and a fresh copy per job, one implementation (JUDGE_MERGED.md 3.2, 3.4; owner G).

A template is a directory in XDG_CONFIG_HOME's layout: <template>/kicad/9.0/... . Every job (one board in one arm; a
rerun is a new job) gets two byte copies of it, one for the board's process and one for its judge steps, each with an
empty cache, in a job dir that must not exist yet (no copy is used by two jobs):
  <job>/board/config  <job>/board/cache       <job>/judge/config  <job>/judge/cache
Each copy's listing hash is checked against the template's (and against the expected hash, when given) before the
job starts. The variables (3.4): Linux XDG_CONFIG_HOME = <copy>, XDG_CACHE_HOME = <cache> and (bullet 5, "On every
platform"; 11-17) KICAD_CONFIG_HOME = <copy>/kicad, KICAD_CACHE_HOME = <cache>/kicad, the same folders; Windows
KICAD_CONFIG_HOME = <copy>\\kicad, KICAD_CACHE_HOME = <cache>\\kicad (KiCad appends 9.0 to both); both PCBR_KICAD_JOBDIR =
the side's own folder, <job>/board for the board process and <job>/judge for the judge steps: the folder whose `config`
and `cache` are that side's copy and cache, which kicad_step notes and restores after a failed attempt
(CRASH_RETRY_FABLE §1.6 a, c3, e; coordinator 11-16 18:34; under the job dir, RULES_GAPS 18:36). The paths and hashes
go in the job ledger, never in JENV.json (3.2).

Library tables (JM 3.2 addition, AUDIT_MERGED M54, J-A-26): a template with a footprint or symbol library table that
names a path outside the template is refused (libs_outside / require_libs_inside; job_env, jenv.collect and
harness/kicad_env.private_config's template branch). Every uri of every fp-lib-table / sym-lib-table under it counts as
outside unless it is an absolute path inside the template: a variable, a URL or a relative path (read against the
process's working dir) is outside.

Listing hash (3.2): sha256 over the sorted lines "<relative path, / separated> <sha256 of the file>" of every regular
file under the directory, each line followed by a newline. Standard library only.

Language (RULES_GAPS 11-16 18:18, 18:23): on the PC (Windows) KiCad 9.0.8 takes its language from the config's
system.language, else from the Windows UI language. A Windows job is made only from a template whose
kicad/9.0/kicad_common.json names a language (`template_language`: not absent, empty or "Default"); otherwise
TemplateNamesNoLanguage, before any copy. Each copy's record carries it ("kicad_language", the pin manifest's name),
and every scored row records it as `kicad_language` (env_language). Off the PC the language is PCB_KICAD_LANG's
(harness/kicad_env.py, JENV.json), no check is made here, and kicad_language is null.
"""
import hashlib
import json
import os
import re
import shutil

PER_JOB_KEYS = ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "KICAD_CONFIG_HOME", "KICAD_CACHE_HOME", "PCBR_KICAD_JOBDIR")
NO_LANGUAGE = ("", "default")   # system.language values that name no language (18:23: "Default" follows the UI)


class TemplateNamesNoLanguage(ValueError):
    pass


def config_language(kicad_dir):
    """The language a KiCad config dir (KICAD_CONFIG_HOME's form: <kicad_dir>/9.0/kicad_common.json) names in
    system.language; None when the file is missing or unreadable, the value absent, not a string, empty or "Default"."""
    try:
        with open(os.path.join(kicad_dir, os.environ.get("PCB_KICAD_CFGDIR") or "9.0", "kicad_common.json"),
                  encoding="utf-8-sig") as f:
            lang = (json.load(f).get("system") or {}).get("language")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(lang, str) or lang.strip().lower() in NO_LANGUAGE:
        return None
    return lang


def template_language(template):
    """config_language of a template in XDG layout (<template>/kicad/9.0/kicad_common.json)."""
    return config_language(os.path.join(template, "kicad"))


def env_language(env, is_win=None):
    """The row's `kicad_language` (RULES_GAPS 18:18: the run records the language; the pin manifest's name,
    built.kicad_language): on Windows the language KICAD_CONFIG_HOME's config names (config_language), else None;
    off Windows None (the box's language is JENV.json's, PCB_KICAD_LANG)."""
    is_win = (os.name == "nt") if is_win is None else is_win
    if not is_win or not env.get("KICAD_CONFIG_HOME"):
        return None
    return config_language(env["KICAD_CONFIG_HOME"])


def require_language(template):
    """The template's language, or TemplateNamesNoLanguage (RULES_GAPS 18:18: refused, KiCad not started)."""
    lang = template_language(template)
    if lang is None:
        raise TemplateNamesNoLanguage(
            "config template %s names no language (kicad/9.0/kicad_common.json system.language absent, empty or "
            "\"Default\"): refused on the PC, KiCad is not started (RULES_GAPS 11-16 18:18, 18:23)" % template)
    return lang


LIB_TABLES = ("fp-lib-table", "sym-lib-table")
_URI = re.compile(r'\(uri\s+("(?:[^"\\]|\\.)*"|[^\s()]+)\s*\)')


class TemplateLibOutside(ValueError):
    pass


def _uri_outside(uri, template):
    """True when a library uri names a path outside the template (M54): a variable, a URL, a relative path (read against
    the process's working dir), or an absolute path that does not lie inside the template after normalisation."""
    if "${" in uri or "$(" in uri or "://" in uri:
        return True
    if not os.path.isabs(uri):
        return True
    root = os.path.normcase(os.path.realpath(template))
    p = os.path.normcase(os.path.realpath(uri))
    return not (p == root or p.startswith(root.rstrip(os.sep) + os.sep))


def libs_outside(template):
    """M54 (JM 3.2 addition, J-A-26): every (uri ...) of every footprint or symbol library table under the template
    (any file named fp-lib-table or sym-lib-table) that names a path outside it. -> [[table path relative to the
    template, / separated, uri], ...] in file order; an entry with no uri names no path. An unreadable table counts as
    one entry ([table, "unreadable: ..."])."""
    out = []
    for dp, dn, fn in os.walk(template):
        dn.sort()
        for n in sorted(fn):
            if n not in LIB_TABLES:
                continue
            p = os.path.join(dp, n)
            rel = os.path.relpath(p, template).replace(os.sep, "/")
            try:
                with open(p, encoding="utf-8-sig") as f:
                    text = f.read()
            except (OSError, UnicodeDecodeError) as e:
                out.append([rel, "unreadable: %r" % (e,)])
                continue
            for m in _URI.finditer(text):
                u = m.group(1)
                if u.startswith('"'):
                    u = re.sub(r'\\(.)', r'\1', u[1:-1])
                if u.strip() and _uri_outside(u.strip(), template):
                    out.append([rel, u])
    return out


def require_libs_inside(template):
    """TemplateLibOutside when the template's library tables name a path outside it (JM 3.2: refused)."""
    bad = libs_outside(template)
    if bad:
        raise TemplateLibOutside("config template %s: its library tables name %d path(s) outside it %s; a template with "
                                 "a footprint or symbol library table that names a path outside the template is refused "
                                 "(JUDGE_MERGED 3.2, AUDIT_MERGED M54)" % (template, len(bad), bad[:5]))


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def listing_lines(d):
    out = []
    for dp, dn, fn in os.walk(d):
        dn.sort()
        for n in fn:
            p = os.path.join(dp, n)
            if os.path.isfile(p) and not os.path.islink(p):
                out.append("%s %s" % (os.path.relpath(p, d).replace(os.sep, "/"), sha256_file(p)))
    return sorted(out)


def listing(d):
    """-> {"listing_sha256", "files"} of directory d (3.2's definition)."""
    if not os.path.isdir(d):
        raise ValueError("no directory %s" % d)
    lines = listing_lines(d)
    return {"listing_sha256": hashlib.sha256("".join(x + "\n" for x in lines).encode("utf-8")).hexdigest(),
            "files": len(lines)}


def check(d, want):
    got = listing(d)["listing_sha256"]
    if got != want:
        raise ValueError("config copy %s: listing hash %s, expected %s" % (d, got, want))


def fresh_copy(template, dst):
    """A byte copy of the template at dst (dst must not exist), checked against the template. -> {path, listing_sha256,
    files}."""
    if os.path.exists(dst):
        raise FileExistsError("config copy exists: %s (no copy is used by two jobs)" % dst)
    want = listing(template)
    shutil.copytree(template, dst, symlinks=True)
    got = listing(dst)
    if got != want:
        raise ValueError("config copy %s differs from the template %s: %s / %s" % (dst, template, got, want))
    return dict(got, path=dst)


def env_for(copy, cache, side_dir, is_win):
    """The variables of one side: its copy and cache, and PCBR_KICAD_JOBDIR = side_dir, the folder holding them as
    `config` and `cache` (job_env passes <job>/board or <job>/judge)."""
    if is_win:
        return {"KICAD_CONFIG_HOME": os.path.join(copy, "kicad"), "KICAD_CACHE_HOME": os.path.join(cache, "kicad"),
                "PCBR_KICAD_JOBDIR": side_dir}
    # JM 3.4 bullet 5 ("On every platform ... KICAD_CONFIG_HOME and KICAD_CACHE_HOME set to a private copy"; coordinator
    # 11-17 01:2x, a v2 F7 fix): on Linux both pairs, KICAD_* naming the folders KiCad reads under XDG_* alone
    return {"XDG_CONFIG_HOME": copy, "XDG_CACHE_HOME": cache, "KICAD_CONFIG_HOME": os.path.join(copy, "kicad"),
            "KICAD_CACHE_HOME": os.path.join(cache, "kicad"), "PCBR_KICAD_JOBDIR": side_dir}


def job_env(job_dir, template, want=None, is_win=None):
    """The job's two copies. -> {"job_dir", "kcfg": {"board": rec, "judge": rec}, "env": board process variables,
    "judge_env": judge step variables}. Raises when the job dir exists or a copy's hash is not the template's / want;
    when the template's library tables name a path outside it (TemplateLibOutside, M54, before any dir is made); on
    Windows also when the template names no language (TemplateNamesNoLanguage, before any dir is made), and each
    copy's record then carries "kicad_language"."""
    if is_win is None:
        is_win = os.name == "nt"
    if os.path.exists(job_dir):
        raise FileExistsError("job dir exists: %s (a rerun is a new job)" % job_dir)
    if want is not None:
        check(template, want)
    require_libs_inside(template)   # M54, every platform, before any dir
    lang = require_language(template) if is_win else None
    rec, envs = {}, {}
    for part in ("board", "judge"):
        side = os.path.join(job_dir, part)
        copy, cache = os.path.join(side, "config"), os.path.join(side, "cache")
        rec[part] = fresh_copy(template, copy)
        if want is not None and rec[part]["listing_sha256"] != want:
            raise ValueError("job %s %s copy hash %s, expected %s" % (job_dir, part, rec[part]["listing_sha256"], want))
        if is_win:
            rec[part]["kicad_language"] = lang
        os.makedirs(cache)   # empty; KiCad makes what it needs under it
        envs[part] = env_for(copy, cache, side, is_win)
    return {"job_dir": job_dir, "kcfg": rec, "env": envs["board"], "judge_env": envs["judge"]}
