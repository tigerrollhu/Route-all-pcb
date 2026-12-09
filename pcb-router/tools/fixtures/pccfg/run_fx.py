"""FX-PCCFG: harness/kicad_env.py's private KiCad config on the PC against expected.json (written before the code).

  venv python -B -I tools/fixtures/pccfg/run_fx.py [--work DIR]

Light: no KiCad. The user's config folders are fake ones under --work (default a new temp folder); the real
%APPDATA%\\kicad is never read or written by this fixture. Nothing is deleted.
"""
import hashlib
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(R, "harness"))
sys.path.insert(0, os.path.join(R, "box"))
EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
ARGV = sys.argv[1:]
WORK = ARGV[ARGV.index("--work") + 1] if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_pccfg_")
RES = []


def case(name, got, want):
    RES.append((name, got == want, got, want))


def w(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def refused(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return "refused" in str(e) or type(e).__name__ == "KicadEnvRefused"
    return False


try:
    import kicad_env as KE
    import kcfg
except Exception as e:  # noqa: BLE001
    print("FAIL import: %r" % (e,))
    print("FX-PCCFG FAIL: import (work %s)" % WORK)
    sys.exit(1)

APPDATA = os.path.join(WORK, "user", "Roaming")
LOCAL = os.path.join(WORK, "user", "Local")
USERDIRS = [os.path.join(APPDATA, "kicad"), os.path.join(LOCAL, "kicad")]
w(os.path.join(APPDATA, "kicad", "9.0", "kicad_common.json"), '{"system": {"language": "Default"}}\n')
LANG_ZH = "简体中文"   # KiCad 9's label for Simplified Chinese (kicommon.dll's language list)
TPL = os.path.join(WORK, "tpl")   # RULES_GAPS 18:18: a PC template names its language
w(os.path.join(TPL, "kicad", "9.0", "kicad_common.json"), json.dumps({"system": {"language": LANG_ZH}}) + "\n")
ROOT = os.path.join(WORK, "copies")
BASE = {"PATH": "x", "APPDATA": APPDATA, "LOCALAPPDATA": LOCAL}
fn = getattr(KE, "private_config", None)


import inspect  # noqa: E402

HAS_PC_TEMPLATE = bool(fn) and "pc_template" in inspect.signature(fn).parameters


def pc(env, is_win=True, pinned=None):
    """pinned: a scratch template whose own listing hash stands for the pinned one (pc_template), so the cases that
    test a copy, a language or M54 keep testing that; passed only when private_config has the argument (line 24)."""
    kw = {"pc_template": pinned} if (pinned and HAS_PC_TEMPLATE) else {}
    return fn(dict(env), is_win=is_win, user_dirs=USERDIRS, root=ROOT, **kw)


def own(t):
    return (t, kcfg.listing(t)["listing_sha256"])


F = EXP["refusals"]
case("refusal: no config, no template", bool(fn) and refused(lambda: pc(BASE)),
     F["Windows, no config variable and no template: refused"])
case("refusal: config in the user's folder", bool(fn) and refused(lambda: pc(dict(BASE, KICAD_CONFIG_HOME=os.path.join(APPDATA, "kicad"),
                                                                                  KICAD_CACHE_HOME=os.path.join(WORK, "c1")))),
     F["Windows, KICAD_CONFIG_HOME inside the user's %APPDATA%\\kicad: refused"])
case("refusal: cache in the user's folder", bool(fn) and refused(lambda: pc(dict(BASE, KICAD_CONFIG_HOME=os.path.join(WORK, "c2"),
                                                                                 KICAD_CACHE_HOME=os.path.join(LOCAL, "kicad")))),
     F["Windows, KICAD_CACHE_HOME inside the user's %LOCALAPPDATA%\\kicad: refused"])
n_before = len(os.listdir(ROOT)) if os.path.isdir(ROOT) else 0
case("refusal: PCB_JENV without config", bool(fn) and refused(lambda: pc(dict(BASE, PCB_JENV=os.path.join(WORK, "JENV.json"),
                                                                             PCB_KICAD_TEMPLATE=TPL)))
     and (len(os.listdir(ROOT)) if os.path.isdir(ROOT) else 0) == n_before,
     F["Windows under PCB_JENV with no config variable: refused, no copy is made (the job's own copy is required)"])
saved = {k: os.environ.get(k) for k in ("KICAD_CONFIG_HOME", "KICAD_CACHE_HOME", "PCB_KICAD_TEMPLATE", "PCB_JENV")}
for k in saved:
    os.environ.pop(k, None)
try:
    real = refused(KE.kicad_env) if KE._IS_WIN else True
finally:
    for k, v in saved.items():
        if v is not None:
            os.environ[k] = v
case("refusal: kicad_env() itself", real, F["kicad_env() itself on Windows with neither variable nor template: refused"])

C = EXP["copies"]
e1 = e2 = None
try:
    e1 = pc(dict(BASE, PCB_KICAD_TEMPLATE=TPL), pinned=own(TPL))
    e2 = pc(dict(BASE, PCB_KICAD_TEMPLATE=TPL), pinned=own(TPL))
except Exception as e:  # noqa: BLE001
    print("copies raised %r" % (e,))
ok = False
if e1:
    d = e1.get("PCB_KICAD_CFG_COPY") or ""
    cfg, cache = os.path.join(d, "config"), os.path.join(d, "cache")
    ok = (os.path.normcase(e1.get("KICAD_CONFIG_HOME") or "") == os.path.normcase(os.path.join(cfg, "kicad"))
          and os.path.normcase(e1.get("KICAD_CACHE_HOME") or "") == os.path.normcase(os.path.join(cache, "kicad"))
          and kcfg.listing(cfg)["listing_sha256"] == kcfg.listing(TPL)["listing_sha256"]
          and os.path.isdir(cache) and not any(fs for _, _, fs in os.walk(cache)))
case("copies: fresh copy", ok, C["Windows, no config variable, PCB_KICAD_TEMPLATE set: KICAD_CONFIG_HOME = <new dir>\\config\\kicad and KICAD_CACHE_HOME = <new dir>\\cache\\kicad, the copy's listing hash = the template's, the cache empty"])
case("copies: two calls", bool(e1 and e2) and e1.get("KICAD_CONFIG_HOME") != e2.get("KICAD_CONFIG_HOME"),
     C["two calls make two different copies"])
case("copies: recorded", bool(e1) and os.path.isdir(e1.get("PCB_KICAD_CFG_COPY") or "") and
     os.path.normcase(os.path.dirname(e1["PCB_KICAD_CFG_COPY"])) == os.path.normcase(ROOT),
     C["the copy's dir is recorded in PCB_KICAD_CFG_COPY"])

P = EXP["pass_through"]
mine = dict(BASE, KICAD_CONFIG_HOME=os.path.join(WORK, "mine", "config", "kicad"), KICAD_CACHE_HOME=os.path.join(WORK, "mine", "cache", "kicad"))
w(os.path.join(mine["KICAD_CONFIG_HOME"], "9.0", "kicad_common.json"), json.dumps({"system": {"language": LANG_ZH}}) + "\n")
n_before = len(os.listdir(ROOT)) if os.path.isdir(ROOT) else 0
try:
    e3 = pc(mine)
    ok = (e3.get("KICAD_CONFIG_HOME"), e3.get("KICAD_CACHE_HOME")) == (mine["KICAD_CONFIG_HOME"], mine["KICAD_CACHE_HOME"]) \
        and (len(os.listdir(ROOT)) if os.path.isdir(ROOT) else 0) == n_before
except Exception as e:  # noqa: BLE001
    print("pass_through raised %r" % (e,))
    ok = False
case("pass_through: private set", ok, P["Windows, private KICAD_CONFIG_HOME and KICAD_CACHE_HOME set: both unchanged, no copy made"])
# coordinator 01:58 on line 24 (JUDGE_MERGED:246 "a private copy of the pinned template"): the PC template too
PP = EXP["pc pinned template"]
PCH = "de5f9fa030d21d8d93635dac94b22dcd66cbd03736922dc7277de3aff5d2a93a"
PCT = os.path.join(R, "box", "kcfg_templates", "pc_first_908")
pt = getattr(KE, "PC_TEMPLATE", None)
case("PC: PC_TEMPLATE", bool(pt) and os.path.normcase(os.path.abspath(pt[0])) == os.path.normcase(PCT) and pt[1] == PCH
     and kcfg.listing(PCT)["listing_sha256"] == PCH,
     PP["kicad_env.PC_TEMPLATE is box/kcfg_templates/pc_first_908 with listing hash "
        "de5f9fa030d21d8d93635dac94b22dcd66cbd03736922dc7277de3aff5d2a93a, and the folder's listing hash is that"])
PCP = os.path.join(WORK, "pc_pinned_copy")   # the pinned PC template's bytes at another path
if not os.path.exists(PCP):
    kcfg.fresh_copy(PCT, PCP)
ok = False
try:
    e9 = pc(dict(BASE, PCB_KICAD_TEMPLATE=PCP))
    ok = kcfg.listing(os.path.join(e9["PCB_KICAD_CFG_COPY"], "config"))["listing_sha256"] == PCH
except Exception as ex:  # noqa: BLE001
    print("note: pinned PC template copy raised %r" % (ex,))
case("PC: pinned bytes elsewhere copied", ok, PP["Windows, PCB_KICAD_TEMPLATE = the pinned PC template's bytes at another path: copied"])
n_before = len(os.listdir(ROOT)) if os.path.isdir(ROOT) else 0
case("PC: another template refused", bool(fn) and refused(lambda: pc(dict(BASE, PCB_KICAD_TEMPLATE=TPL)))
     and (len(os.listdir(ROOT)) if os.path.isdir(ROOT) else 0) == n_before,
     PP["Windows, PCB_KICAD_TEMPLATE naming a language but not the pinned one: refused, no copy made"])
# coordinator 11-17 01:4x item 2 (JM 3.4 bullet 5 "scored or not"): Linux processes get a private copy too
LX = EXP["linux scored or not"]
HOMEL = os.path.join(WORK, "lhome")
LUSER = [os.path.join(HOMEL, ".config", "kicad"), os.path.join(HOMEL, ".cache", "kicad"),
         os.path.join(HOMEL, ".local", "share", "kicad")]
LROOT = os.path.join(WORK, "lcopies")
BOXT = os.path.join(R, "box", "kcfg_templates", "box_first_908")
BOXH = "9ca2a6d0314ddac816d5355b18cb239cf470a8e331c27167998ee6ca0a165db1"
LBASE = {"PATH": "x", "HOME": HOMEL, "XDG_CONFIG_HOME": "/root/pcbr/xdg/config", "XDG_CACHE_HOME": "/root/pcbr/xdg/cache"}


def plx(env, **kw):
    return fn(dict(env), is_win=False, user_dirs=LUSER, root=LROOT, **kw)


def n_copies():
    return len(os.listdir(LROOT)) if os.path.isdir(LROOT) else 0


def tried(f_):
    try:
        return f_(), None
    except Exception as ex:  # noqa: BLE001
        return None, ex


e5, ex5 = tried(lambda: plx(LBASE))
if ex5:
    print("note: Linux copy raised %r" % (ex5,))
d5 = (e5 or {}).get("PCB_KICAD_CFG_COPY")
ok = bool(d5) and e5.get("XDG_CONFIG_HOME") == os.path.join(d5, "config") and e5.get("XDG_CACHE_HOME") == os.path.join(d5, "cache") \
    and e5.get("KICAD_CONFIG_HOME") == os.path.join(d5, "config", "kicad") and e5.get("KICAD_CACHE_HOME") == os.path.join(d5, "cache", "kicad") \
    and kcfg.listing(os.path.join(d5, "config"))["listing_sha256"] == BOXH and os.path.isdir(os.path.join(d5, "cache", "kicad")) \
    and not os.listdir(os.path.join(d5, "cache", "kicad"))
case("Linux: a copy of the pinned box template", ok,
     LX["Linux, no KICAD_* pair (env.sh's shared XDG_CONFIG_HOME): a fresh copy of the pinned box template; XDG_CONFIG_HOME = "
        "<new dir>/config, XDG_CACHE_HOME = <new dir>/cache, KICAD_CONFIG_HOME = <new dir>/config/kicad, KICAD_CACHE_HOME = "
        "<new dir>/cache/kicad; the copy's listing hash = box_first_908's; the cache empty; PCB_KICAD_CFG_COPY = <new dir>"])
TPLP = os.path.join(WORK, "ltpl_pinned")   # the pinned box template's bytes at another path
if not os.path.exists(TPLP):
    kcfg.fresh_copy(BOXT, TPLP)
e6, ex6 = tried(lambda: plx(dict(LBASE, PCB_KICAD_TEMPLATE=TPLP)))
d6 = (e6 or {}).get("PCB_KICAD_CFG_COPY")
case("Linux: PCB_KICAD_TEMPLATE pinned", bool(d6) and kcfg.listing(os.path.join(d6, "config"))["listing_sha256"] == BOXH,
     LX["Linux, PCB_KICAD_TEMPLATE set to a template with the pinned listing hash (another path): a copy of it"])
n0 = n_copies()
case("Linux: PCB_KICAD_TEMPLATE not pinned", bool(fn) and refused(lambda: plx(dict(LBASE, PCB_KICAD_TEMPLATE=TPL))) and n_copies() == n0,
     LX["Linux, PCB_KICAD_TEMPLATE set to a template that is not the pinned one: refused, no copy made (\"a private copy of "
        "the pinned template\"; added 11-17 01:50 after the code commit 40ddef8 copied any PCB_KICAD_TEMPLATE)"])
mine_l = {"KICAD_CONFIG_HOME": os.path.join(WORK, "ljob", "config", "kicad"), "KICAD_CACHE_HOME": os.path.join(WORK, "ljob", "cache", "kicad"),
          "XDG_CONFIG_HOME": os.path.join(WORK, "ljob", "config"), "XDG_CACHE_HOME": os.path.join(WORK, "ljob", "cache")}
n0 = n_copies()
e7, ex7 = tried(lambda: plx(dict(LBASE, **mine_l)))
case("Linux: a private pair passes", bool(e7) and all(e7.get(k) == v for k, v in mine_l.items()) and "PCB_KICAD_CFG_COPY" not in e7
     and n_copies() == n0, LX["Linux, a private KICAD_* pair set (a job's): passed through, no copy made"])
case("Linux: config in ~/.config/kicad", bool(fn) and refused(lambda: plx(dict(LBASE, KICAD_CONFIG_HOME=os.path.join(LUSER[0], "9.0"),
                                                                              KICAD_CACHE_HOME=os.path.join(WORK, "lc1")))),
     LX["Linux, KICAD_CONFIG_HOME inside ~/.config/kicad: refused"])
case("Linux: cache in ~/.cache/kicad", bool(fn) and refused(lambda: plx(dict(LBASE, KICAD_CONFIG_HOME=os.path.join(WORK, "lc2"),
                                                                             KICAD_CACHE_HOME=LUSER[1]))),
     LX["Linux, KICAD_CACHE_HOME inside ~/.cache/kicad: refused"])
n0 = n_copies()
case("Linux: PCB_JENV without a pair", bool(fn) and refused(lambda: plx(dict(LBASE, PCB_JENV=os.path.join(WORK, "JENV.json"))))
     and n_copies() == n0, LX["Linux under PCB_JENV with no KICAD_* pair: refused, no copy made"])
n0 = n_copies()
old_job = {"PCBR_KICAD_JOBDIR": os.path.join(WORK, "ljob_old", "board"), "XDG_CONFIG_HOME": os.path.join(WORK, "ljob_old", "board", "config"),
           "XDG_CACHE_HOME": os.path.join(WORK, "ljob_old", "board", "cache")}
case("Linux: an old job env (XDG_* only)", bool(fn) and refused(lambda: plx(dict(LBASE, **old_job))) and n_copies() == n0,
     LX["Linux, a job's PCBR_KICAD_JOBDIR set with no KICAD_* pair (a job env made by a kcfg.py before 36f14e6, XDG_* only): "
        "refused, no copy made (added 11-17 01:53, after 640287f: a fresh copy would silently replace the job's own)"])
n0 = n_copies()
ok8 = False
try:
    ok8 = refused(lambda: plx(dict(LBASE), box_template=(BOXT, "0" * 64))) and n_copies() == n0
except Exception as ex:  # noqa: BLE001
    print("note: box_template argument: %r" % (ex,))
case("Linux: pinned template hash differs", ok8,
     LX["Linux, the pinned box template's listing hash is not the pinned one: refused, no copy made"])

# RULES_GAPS 11-16 18:18 / 18:23: on the PC the config every KiCad process starts from names its language
G = EXP["language"]
case("language: template's copy records it", (e1 or {}).get("PCB_KICAD_CFG_LANGUAGE"),
     G["template naming a language: the copy is made and PCB_KICAD_CFG_LANGUAGE records it"])
case("language: pass-through records it", (pc(mine) or {}).get("PCB_KICAD_CFG_LANGUAGE") if fn else None,
     G["private config naming a language: passed through, PCB_KICAD_CFG_LANGUAGE records it"])
for label, text in G["templates naming no language"].items():
    t_ = os.path.join(WORK, "tpl_nolang", label.replace(" ", "_"))
    if text is not None:
        w(os.path.join(t_, "kicad", "9.0", "kicad_common.json"), text)
    else:
        w(os.path.join(t_, "kicad", "9.0", "fp-lib-table"), "(fp_lib_table)\n")
    n_before = len(os.listdir(ROOT)) if os.path.isdir(ROOT) else 0
    case("language: template %s refused, no copy" % label,
         bool(fn) and refused(lambda: pc(dict(BASE, PCB_KICAD_TEMPLATE=t_)))
         and (len(os.listdir(ROOT)) if os.path.isdir(ROOT) else 0) == n_before, True)
    m_ = os.path.join(WORK, "mine_nolang", label.replace(" ", "_"))
    if text is not None:
        w(os.path.join(m_, "config", "kicad", "9.0", "kicad_common.json"), text)
    case("language: private config %s refused" % label,
         bool(fn) and refused(lambda: pc(dict(BASE, KICAD_CONFIG_HOME=os.path.join(m_, "config", "kicad"),
                                              KICAD_CACHE_HOME=os.path.join(m_, "cache", "kicad")))), True)
# Linux copies only the pinned template (5b7b065); box_first_908 itself names "Default" (JUDGE_PACKS.md readings), so a
# copy of it is the Linux case (before 11-17 01:5x: tpl_nolang/Default, which the pinned-template rule refuses)
case("language: Linux unchecked", "PCB_KICAD_CFG_LANGUAGE" not in pc(dict(BASE, PCB_KICAD_TEMPLATE=TPLP), is_win=False)
     if fn else None, G["Linux: no language check"])

# M54 (JM 3.2 addition, J-A-26): a template with a footprint or symbol library table that names a path outside the
# template is refused (kcfg.libs_outside), before the copy is made
M = EXP["M54 library tables"]
t_out = os.path.join(WORK, "tpl_lib_outside")
w(os.path.join(t_out, "kicad", "9.0", "kicad_common.json"), json.dumps({"system": {"language": LANG_ZH}}) + "\n")
w(os.path.join(t_out, "kicad", "9.0", "fp-lib-table"),
  '(fp_lib_table\n  (version 7)\n  (lib (name "Audio_Module")(type "KiCad")(uri "${KICAD9_FOOTPRINT_DIR}/Audio_Module.pretty")'
  '(options "")(descr ""))\n)\n')
n_before = len(os.listdir(ROOT)) if os.path.isdir(ROOT) else 0
case("M54: template naming a library outside it refused, no copy",
     bool(fn) and refused(lambda: pc(dict(BASE, PCB_KICAD_TEMPLATE=t_out), pinned=own(t_out)))
     and (len(os.listdir(ROOT)) if os.path.isdir(ROOT) else 0) == n_before,
     M["Windows: a template whose fp-lib-table names ${KICAD9_FOOTPRINT_DIR}/... is refused, no copy is made"])
t_in = os.path.join(WORK, "tpl_lib_empty")
w(os.path.join(t_in, "kicad", "9.0", "kicad_common.json"), json.dumps({"system": {"language": LANG_ZH}}) + "\n")
w(os.path.join(t_in, "kicad", "9.0", "fp-lib-table"), "(fp_lib_table\n  (version 7)\n)\n")
w(os.path.join(t_in, "kicad", "9.0", "sym-lib-table"), "(sym_lib_table\n  (version 7)\n)\n")
ok = False
try:
    ok = bool(fn) and bool(pc(dict(BASE, PCB_KICAD_TEMPLATE=t_in), pinned=own(t_in)).get("PCB_KICAD_CFG_COPY"))
except Exception as e:  # noqa: BLE001
    print("M54 empty tables raised %r" % (e,))
case("M54: template with empty library tables copied", ok,
     M["Windows: a template whose fp-lib-table and sym-lib-table list no library is copied as before"])

# coordinator 23:49 item 3: check_jenv's refusals are the named KicadEnvRefused (the crash retry's env_or_stop)
CJ = EXP["check_jenv refusals"]


def refusal(fn_):
    try:
        fn_()
    except Exception as e:  # noqa: BLE001
        return [type(e).__name__, isinstance(e, RuntimeError), str(e).startswith("kicad_env refused")]
    return None


cj_jenv = os.path.join(WORK, "cj_JENV.json")
if KE._IS_WIN:   # the PC: the job copy is KICAD_CONFIG_HOME; the language is the configured one of the copy in force
    cj_ok = os.path.join(WORK, "cj_ok", "kicad")
    w(os.path.join(cj_ok, "9.0", "kicad_common.json"), json.dumps({"system": {"language": LANG_ZH}}) + "\n")
    cj_other = os.path.join(WORK, "cj_other", "kicad")
    w(os.path.join(cj_other, "9.0", "kicad_common.json"), json.dumps({"system": {"language": "English"}}) + "\n")
    w(cj_jenv, json.dumps({"language": KE.language_now(dict(BASE, KICAD_CONFIG_HOME=cj_ok), is_win=True)}) + "\n")
    env_ok, env_other = dict(BASE, KICAD_CONFIG_HOME=cj_ok), dict(BASE, KICAD_CONFIG_HOME=cj_other)
else:   # Line 53 (coordinator 11-18 06:2x): Linux's own job copy, the four of the 01:58 rule (the XDG pair and the
    # KICAD_* pair naming its kicad folders), and Linux's language (PCB_KICAD_LANG, LC_ALL, LANG)
    def four(r):
        return {"XDG_CONFIG_HOME": os.path.join(r, "config"), "XDG_CACHE_HOME": os.path.join(r, "cache"),
                "KICAD_CONFIG_HOME": os.path.join(r, "config", "kicad"), "KICAD_CACHE_HOME": os.path.join(r, "cache", "kicad")}
    env_ok = dict(BASE, PCB_KICAD_LANG="C.UTF-8", **four(os.path.join(WORK, "cj_ok_linux")))
    env_other = dict(env_ok, PCB_KICAD_LANG="zh_CN.UTF-8")
    w(cj_jenv, json.dumps({"language": KE.language_now(env_ok, is_win=False)}) + "\n")
case("check_jenv: no job copy under PCB_JENV", refusal(lambda: KE.check_jenv(cj_jenv, dict(BASE))),
     CJ["PCB_JENV set and no KICAD_CONFIG_HOME"])
case("check_jenv: another language", refusal(lambda: KE.check_jenv(cj_jenv, env_other)),
     CJ["another language in force than JENV.json's"])
case("check_jenv: JENV.json's language", refusal(lambda: KE.check_jenv(cj_jenv, env_ok)),
     CJ["JENV.json's language in force"])

U = EXP["user_folder"]
st = getattr(KE, "user_config_state", None)
ch = getattr(KE, "user_config_changes", None)
if st and ch:
    d9 = os.path.join(APPDATA, "kicad", "9.0")
    b = st(d9)
    case("user folder: unchanged", ch(b, st(d9)), U["unchanged folder: no change listed"])
    w(os.path.join(d9, "kicad_common.json"), '{"system": {"language": "zh_CN"}}\n')
    w(os.path.join(d9, "new.json"), "{}\n")
    case("user folder: changed", sorted(ch(b, st(d9))), U["a file rewritten with other bytes and a file added: both listed"])
else:
    case("user folder: unchanged", None, U["unchanged folder: no change listed"])
    case("user folder: changed", None, U["a file rewritten with other bytes and a file added: both listed"])

US = EXP["user_folder full scope"]
ud = getattr(KE, "user_config_dirs", None)


def j(*a):
    return os.path.join(*a)


def full_scope():
    """coordinator 11-17 01:12 item 2: user_config_state() over the user's own KiCad folders (fake ones here)."""
    WU = j(WORK, "uf")
    envw = {"APPDATA": j(WU, "Roaming"), "LOCALAPPDATA": j(WU, "Local"), "USERPROFILE": j(WU, "Profile")}
    want_w = [j(envw["APPDATA"], "kicad"), j(envw["LOCALAPPDATA"], "kicad"), j(envw["USERPROFILE"], "Documents", "KiCad")]
    case("full: user_config_dirs Windows", [os.path.normcase(x) for x in ud(envw, is_win=True)] ==
         [os.path.normcase(x) for x in want_w],
         US["user_config_dirs, Windows: %APPDATA%\\kicad, %LOCALAPPDATA%\\kicad, %USERPROFILE%\\Documents\\KiCad"])
    case("full: user_config_dirs Linux", ud({"HOME": "/root"}, is_win=False) ==
         ["/root/.config/kicad", "/root/.cache/kicad", "/root/.local/share/kicad"],
         US["user_config_dirs, Linux (HOME): ~/.config/kicad, ~/.cache/kicad, ~/.local/share/kicad"])
    w(j(want_w[0], "9.0", "kicad_common.json"), '{"system": {"language": "Default"}}\n')
    w(j(want_w[0], "8.0", "old.json"), "{}\n")
    w(j(want_w[1], "9.0", "x.bin"), "cache\n")

    def S():
        return st(env=envw, is_win=True)
    b = S()

    def key(p):
        return p.replace("\\", "/")
    files = {key(j(want_w[0], "9.0", "kicad_common.json")): j(want_w[0], "9.0", "kicad_common.json"),
             key(j(want_w[0], "8.0", "old.json")): j(want_w[0], "8.0", "old.json"),
             key(j(want_w[1], "9.0", "x.bin")): j(want_w[1], "9.0", "x.bin")}
    ok = all(isinstance(b.get(k), list) and b[k][-1] == hashlib.sha256(open(p, "rb").read()).hexdigest()
             for k, p in files.items()) and b.get(key(want_w[2]) + "/") == "absent"
    case("full: Windows state", ok, US["Windows state: every file of every version under %APPDATA%\\kicad and of the cache, "
                                       "each with its sha256; Documents\\KiCad absent"])
    case("full: unchanged", ch(b, S()) == [], US["unchanged: no change listed"])
    w(j(want_w[0], "8.0", "old.json"), '{"changed": 1}\n')
    case("full: another version changed", ch(b, S()) == [key(j(want_w[0], "8.0", "old.json"))],
         US["a file of another version (%APPDATA%\\kicad\\8.0) changed: listed"])
    b = S()
    w(j(want_w[1], "9.0", "y.bin"), "new\n")
    case("full: cache file added", ch(b, S()) == [key(j(want_w[1], "9.0", "y.bin"))],
         US["a file added to the cache folder: listed"])
    b = S()
    os.makedirs(j(want_w[0], "9.0", "colors"))
    case("full: empty subfolder", ch(b, S()) == [key(j(want_w[0], "9.0", "colors")) + "/"],
         US["a new empty subfolder in a present folder: listed"])
    b = S()
    os.makedirs(want_w[2])
    case("full: absent folder appears", ch(b, S()) == [key(want_w[2]) + "/"],
         US["an absent folder that appears, empty: listed"])
    H = j(WORK, "home")
    w(j(H, ".config", "kicad", "9.0", "kicad.json"), "{}\n")
    os.makedirs(j(H, ".local", "share", "kicad", "9.0"))
    w(j(H, ".local", "share", "kicad", "9.0", "f.txt"), "a\n")
    bl = st(env={"HOME": H}, is_win=False)
    ok = bl.get(key(j(H, ".cache", "kicad")) + "/") == "absent" and isinstance(bl.get(key(j(H, ".config", "kicad", "9.0", "kicad.json"))), list)
    w(j(H, ".local", "share", "kicad", "9.0", "f.txt"), "b\n")
    case("full: Linux", ok and ch(bl, st(env={"HOME": H}, is_win=False)) == [key(j(H, ".local", "share", "kicad", "9.0", "f.txt"))],
         US["Linux state over HOME's three folders, one absent; a file under ~/.local/share/kicad changed: listed"])


n_full = len(RES)
try:
    if not (ud and st and ch):
        raise AttributeError("kicad_env has no user_config_dirs")
    full_scope()
except Exception as ex:  # noqa: BLE001  (before the code: no user_config_dirs, user_config_state takes no env)
    print("note: full scope raised %r" % (ex,))
    done = len(RES) - n_full
    for k_ in [x for x in US if not x.startswith("_")][done:]:
        case("full: " + k_[:60], "not run (%r)" % (ex,), US[k_])

bad = [x for x in RES if not x[1]]
for name, ok, got, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
print("FX-PCCFG %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), WORK))
sys.exit(1 if bad else 0)
