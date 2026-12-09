"""q2plan.py (judge repo tools/signoff_retry/q2): the Q2 plan file (SPEC.md section 1, MERGED.md 2.0.1).

  load(path) -> (plan dict, sha256 of the file's bytes); raises PlanError when the plan breaks SPEC.md section 1.
  gate(path, expected_sha256=None, git=None, proof=None) -> record; raises PlanError unless the plan is committed and
      unchanged (the PC: git; the box: a proof made on the PC by make_proof, checked by check_proof; P2 check P14).

Standard library only (the box runs it on its venv python, the PC on the pcb-route venv).
"""
import base64
import collections
import fnmatch
import hashlib
import json
import os
import re
import subprocess

FORMAT = "q2-plan/1"
CLASSES = ("clock", "date", "random_id", "pid")          # 2.2.6 items 1, 2, 4: the closed list's plan-named classes
TARGETS = ("json", "stat", "line_regex", "drc_entry_key", "pcb_uuid")
# R142 U1 (the director RULES_GAPS 11-19 00:4x (a)): an ignore entry's pcb_uuid names the uuid token of .kicad_pcb records
PCB_UUID = "uuid"
NEVER_ENTRY_KEYS = ("severity", "type", "items", "description", "pos", "x", "y", "excluded")
MERGED_SHA = "6ba2510550e34ef5dd58ca2e441f2830aad6dec40b1c9ddbf49a9734e23ca3a3"     # the final text, 11-16 23:50 (Part 4 V1)
A_BOARDS = ("H04", "H07", "H11", "H12", "H14", "H15", "H27", "H37", "H38", "H41")    # 2.1.3 (a), by name
LINE_RECORD = ("*.pcbr", "*.routes")
NEVER_JSON_KEYS = ("board_pcbr_hash",)                                                 # 2.2.8
OPS = ("eq", "ne", "absent", "present", "in")
HOOK_CAUSES = ("signal", "exit", "no_report")            # kicad_step.py's PCBR_TEST_KICAD_PLAN causes
PLANTED = ("pcb_move_1nm", "drc_type_rename", "json_leaf", "line_change", "raw_byte")
COPPER_RECORDS = ("segment", "arc", "via", "zone")      # Part 6 F-12: the copper records of a .kicad_pcb (MERGED:436)
# (a zone counts only as a copper zone: no rule area, a copper layer; q2cmp.copper_zone, Part 7 N5)
JSON_EXCEPT_LIST = ("/board/design_settings/drc_exclusions",)   # Part 7 N16: MERGED:145's list, the only except
SOURCE_RE = re.compile(r"^[^\s:,][^:,]*:\d+(-\d+)?(,\s*([^\s:,][^:,]*:)?\d+(-\d+)?)*$")
CUTS = ("S0", "routing", "sign-off")                     # MERGED 2.0.2 :208 (Part 10, RULES_GAPS 11-17 21:46)
# RS (RULES_GAPS 11-18 01:15, first row, on MERGED:209): a test's rewritten inputs, by name, with the file each is
# staged at; ref_stats.json in a sign-off segment only
REWRITTEN_SET = {"bare.kicad_pro": "bare.kicad_pro", "bare.kicad_dru": "bare.kicad_dru",
                 "ref_stats.json": "ref/ref_stats.json"}
REWRITTEN_SIGNOFF = ("ref_stats.json",)
TOP = ("format", "statement", "frozen_text", "platform", "commits", "changed_files", "changed_functions", "coverage",
       "boards", "board_rule", "segments", "arms", "ignore", "by_design", "checks", "kicad_cli_violations_rc", "planted",
       "earlier_tests", "changed_hunks")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def diff_id(changed_files):
    """Part 4 V9 (2.4.4 'the same diff is never tested again'): a diff's id, the sha256 of its changed files (path, old
    and new sha256) as sorted compact JSON"""
    rows = sorted([[x["path"], x["old_sha256"], x["new_sha256"]] for x in changed_files])
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("utf-8")).hexdigest()
# 2.1.3 (b) (re-check Y11): the 14 boards of box/q_equiv.json, read from its git blob (LF), sha256 below
Q_EQUIV_FILE = "box/q_equiv.json"
Q_EQUIV_SHA = "c46d0d0c3e989fdc652128e94b167dccf4845918c4749bb643812f7aee2e65f1"
Q_EQUIV_IDS = ("0003_kitspace_grove_adaptor", "0018_Hardware_Playground_hy_adapter", "0022_OpenVNAVI_motor unit",
               "0024_memsarray_mems_modules", "0046_mearm-base-pcb_ServoPCB", "0091_rufs_dra818v_breakout_board",
               "0344_mavbridge_mavbridge", "0448_uedaino_uedaino", "0571_Brushless_ESC_Brushless_ESC",
               "0599_RGBMatrixPanelCPLD-PhotonBackpack_RGBMatrixPanel_CPLD", "0511_boatcontrol_CommonCathode60A",
               "0532_rxadc_14_rxadc_14", "0673_kitspace_40-channel-hv-switching-board",
               "H32_allwinner-h616-devboard-ddr3-kononenko-k")
# R36 (re-check Y4): an ignore entry's name says its class. 2.2.7 lets a key in only with the source line that shows it
# is a clock, a date, a random id or a pid; the plan check cannot read that line, so it asks that a name of the entry
# (the JSON key, the STAT key glob or the regex's literal text, by its words) be one of these. Strictest side (v2 F4):
# a clock whose name has none of these words cannot be named and stays compared.
CLASS_WORDS = {
    "clock": ("s", "sec", "secs", "second", "seconds", "ms", "us", "ns", "t", "time", "times", "timer", "timing", "wall",
              "clock", "elapsed", "duration", "dt", "cpu", "ts", "timestamp"),
    "date": ("date", "dates", "datetime", "time", "timestamp", "ts", "day", "stamp", "hms", "utc", "when"),
    "random_id": ("uuid", "uuids", "id", "ids", "guid", "nonce", "rand", "random", "tmp", "temp", "token", "seed"),
    "pid": ("pid", "pids", "ppid", "process", "proc"),
}
WIDE_CLASS = 25        # a class range over more than this many characters (such as [ -~]) can match anything


class PlanError(Exception):
    pass


# ------------------------------------------------------------------------------------------------------------------
# JSON selectors: /key (fnmatch on the key), [*] or [n], /** (any depth). Keys escape "~" as "~0" and "/" as "~1".

def esc(k):
    return str(k).replace("~", "~0").replace("/", "~1")


def unesc(k):
    return k.replace("~1", "/").replace("~0", "~")


def parse_sel(s):
    """'/a/*/b[*]/**/c[3]' -> [('k','a'), ('k','*'), ('k','b'), ('i','*'), ('**',), ('k','c'), ('i',3)]"""
    if not isinstance(s, str) or not (s == "" or s.startswith(("/", "["))):
        raise PlanError("bad JSON selector %r" % (s,))
    out, i = [], 0
    while i < len(s):
        if s[i] == "/":
            j = i + 1
            while j < len(s) and s[j] not in "/[":
                j += 1
            k = s[i + 1:j]
            out.append(("**",) if k == "**" else ("k", unesc(k)))
            i = j
        elif s[i] == "[":
            j = s.find("]", i)
            if j < 0:
                raise PlanError("bad JSON selector %r" % s)
            v = s[i + 1:j]
            if v != "*" and not v.isdigit():
                raise PlanError("bad JSON selector %r" % s)
            out.append(("i", v if v == "*" else int(v)))
            i = j + 1
        else:
            raise PlanError("bad JSON selector %r" % s)
    return out


def parse_path(s):
    """a leaf path as the comparator writes it ('/a/b[0]', '#2/a' for line 2 of a .jsonl) -> segments"""
    pre = None
    if s.startswith("#"):
        j = 1
        while j < len(s) and s[j].isdigit():
            j += 1
        pre, s = int(s[1:j]), s[j:]
    segs = []
    i = 0
    while i < len(s):
        if s[i] == "/":
            j = i + 1
            while j < len(s) and s[j] not in "/[":
                j += 1
            segs.append(("k", unesc(s[i + 1:j])))
            i = j
        else:
            j = s.index("]", i)
            segs.append(("i", int(s[i + 1:j])))
            i = j + 1
    return pre, segs


def sel_match(sel, path):
    """True when the selector matches the whole node path (a list of ('k', key) / ('i', index))."""
    if not sel:
        return not path
    h = sel[0]
    if h[0] == "**":
        return any(sel_match(sel[1:], path[n:]) for n in range(len(path) + 1))
    if not path:
        return False
    p = path[0]
    if h[0] != p[0]:
        return False
    if h[0] == "k":
        ok = fnmatch.fnmatchcase(str(p[1]), h[1])
    else:
        ok = h[1] == "*" or h[1] == p[1]
    return ok and sel_match(sel[1:], path[1:])


def glob_match(pat, path):
    """file glob over 'wd/a/b.json': '**' is any number of folders, '*' and '?' stay inside one name"""
    ps, xs = pat.split("/"), path.split("/")

    def m(i, j):
        if i == len(ps):
            return j == len(xs)
        if ps[i] == "**":
            return any(m(i + 1, n) for n in range(j, len(xs) + 1))
        return j < len(xs) and fnmatch.fnmatchcase(xs[j], ps[i]) and m(i + 1, j + 1)
    return m(0, 0)


def files_match(globs, path):
    return any(glob_match(g, path) for g in globs)


# ------------------------------------------------------------------------------------------------------------------

def _regex(e, where, err):
    r = e.get("regex")
    if r is None:
        return
    try:
        c = re.compile(r)
    except re.error as x:
        err.append("%s: regex %r does not compile: %s" % (where, r, x))
        return
    if c.groups < 1:
        err.append("%s: regex %r has no capture group (only groups are left out)" % (where, r))


try:                                   # Python's own regex parser (3.11+: re._parser; before: sre_parse)
    from re import _parser as _srp, _constants as _src
except ImportError:                    # pragma: no cover
    import sre_parse as _srp
    import sre_constants as _src


def _rx_read(rx):
    """(re-check Y4) the regex as Python parses it: (loose, literal). loose lists what, inside any capture group (named
    ones and groups nested in (?:...) included), can match anything: '.', a negated character or class, a category
    other than \\d, a class range over more than WIDE_CLASS characters. literal is the text the regex matches as is
    outside every capture group (for R36's words)."""
    loose, lit = [], []
    rep = getattr(_src, "POSSESSIVE_REPEAT", None)
    atomic = getattr(_src, "ATOMIC_GROUP", None)

    def walk(p, inside):
        for op, av in p:
            if op is _src.SUBPATTERN:
                walk(av[-1], inside or av[0] is not None)
                lit.append(" ")
            elif op in (_src.MAX_REPEAT, _src.MIN_REPEAT) or (rep is not None and op is rep):
                walk(av[2], inside)
            elif op is _src.BRANCH:
                for b in av[1]:
                    walk(b, inside)
                    lit.append(" ")
            elif op in (_src.ASSERT, _src.ASSERT_NOT):
                walk(av[1], inside)
            elif atomic is not None and op is atomic:
                walk(av, inside)
            elif op is _src.GROUPREF_EXISTS:
                walk(av[1], inside)
                if av[2] is not None:
                    walk(av[2], inside)
            elif op is _src.LITERAL:
                if not inside:
                    lit.append(chr(av))
            elif inside and op is _src.ANY:
                loose.append("'.'")
            elif inside and op is _src.NOT_LITERAL:
                loose.append("a negated character")
            elif inside and op is _src.CATEGORY and av is not _src.CATEGORY_DIGIT:
                loose.append(str(av))
            elif inside and op is _src.IN:
                chars = set()
                for op2, av2 in av:
                    if op2 is _src.NEGATE:
                        loose.append("a negated class")
                    elif op2 is _src.RANGE and av2[1] - av2[0] > WIDE_CLASS:
                        loose.append("the range %r-%r (%d characters)" % (chr(av2[0]), chr(av2[1]), av2[1] - av2[0] + 1))
                    elif op2 is _src.CATEGORY and av2 is not _src.CATEGORY_DIGIT:
                        loose.append(str(av2))
                    elif op2 is _src.RANGE:
                        chars.update(range(av2[0], av2[1] + 1))
                    elif op2 is _src.LITERAL:
                        chars.add(av2)
                    elif op2 is _src.CATEGORY:
                        chars.update(range(48, 58))
                # P2 check P16: the class's whole width counts, not each range alone ([ -9:-ST-mn-~] is all of ASCII)
                if len(chars) > WIDE_CLASS + 1:
                    loose.append("a class of %d characters" % len(chars))
            else:
                lit.append(" ")
    walk(_srp.parse(rx), False)
    return loose, "".join(lit)


# P2 check P16: words that name a count; a key or STAT key holding one is never ignored as a clock, date, id or pid
COUNT_WORDS = {"step", "steps", "count", "counts", "n", "num", "number", "total", "len", "length", "size", "via", "vias",
               "track", "tracks", "net", "nets", "item", "items", "try", "tries", "retries",
               "attempt", "attempts", "row", "rows", "pad", "pads", "segment",
               "segments", "violation", "violations", "unconnected", "opens", "drops", "dropped"}


def _words(text):
    return set(w.lower() for w in re.findall(r"[A-Za-z]+", text or ""))


def _name_rule(e, where, err):
    """R36 (re-check Y4): the entry's last JSON segment is a key, and a name of the entry says its class"""
    words = set(CLASS_WORDS.get(e.get("class")) or ())
    if not words:
        return                                     # the class error is given elsewhere
    names = []
    if "json" in e:
        try:
            sel = parse_sel(e["json"])
        except PlanError:
            return
        if not sel or sel[-1][0] != "k" or not _words(sel[-1][1]):
            err.append("%s: json %r: its last segment must be a key named by words (R36)" % (where, e["json"]))
            return
        names.append(sel[-1][1])
    if "stat" in e:
        names.append(str(e["stat"]))
    if "drc_entry_key" in e:
        names.append(str(e["drc_entry_key"]))
    if "pcb_uuid" in e:
        names.append(str(e["pcb_uuid"]))
    key_names = list(names)             # the key and the STAT key (P16 reads only these for count words)
    for k in ("regex", "line_regex"):
        if isinstance(e.get(k), str):
            try:
                names.append(_rx_read(e[k])[1])
            except re.error:
                pass
    # P2 check P16: a name holding a count word names a count, never a clock, date, id or pid, whatever else it holds
    # (/time_steps). The key and STAT key name the value; a regex's literal text is not read for this
    cw = sorted(set(w for n in key_names for w in _words(n)) & COUNT_WORDS)
    if cw:
        err.append("%s: a name of the entry holds a count word (%s): a count is no clock, date, random id or pid (P2 "
                   "check P16)" % (where, ", ".join(cw)))
        return
    if not any(_words(n) & words for n in names):
        err.append("%s: no name of the entry (its key, STAT key or the regex's literal text) has a word of class %s "
                   "(%s) (R36)" % (where, e.get("class"), ", ".join(sorted(words))))


def _reach(e, where, err, files, line_globs):
    """an ignore entry's reach is bounded (check Y4, re-check Y4): each file glob names a file or a file kind (its last
    part ends in a literal extension); a JSON selector has no /** and ends in a key named by words; a STAT key glob
    starts with a literal; every capture group of a regex (named ones and groups inside (?:...) included) is made of
    literals, \\d and character classes whose ranges span at most 26 characters, with no '.', other categories, or
    negation; a name of the entry says its class (R36). 2.2.8: no key or key glob matching board_pcbr_hash, and no
    line_regex on our line-record text (its SOURCE line is compared). 2.2.9: no exit status, failure kind, step or end
    of the outcome."""
    for g in files:
        if g.startswith("@"):
            continue
        last = g.replace("\\", "/").split("/")[-1]
        if not re.search(r"\.[A-Za-z0-9_]+$", last) or "**" in last:
            err.append("%s: file glob %r reaches every file; name a file or a file kind (reach)" % (where, g))
    if "json" in e:
        if "/**" in e["json"]:
            err.append("%s: json %r reaches any depth (/**); name the key's place (reach)" % (where, e["json"]))
        try:
            sel = parse_sel(e["json"])
        except PlanError:
            sel = []
        keys = [x[1] for x in sel if x[0] == "k"]
        last = sel[-1][1] if sel and sel[-1][0] == "k" else None
        # re-check Y4 (V2): the key itself on the path, or a last-segment glob that matches it (the node removed)
        if any(k in NEVER_JSON_KEYS for k in keys) or (last is not None and any(fnmatch.fnmatchcase(n, last)
                                                                                 for n in NEVER_JSON_KEYS)):
            err.append("%s: %r matches %s, which is compared like any value (2.2.8)" % (
                where, e["json"], "/".join(NEVER_JSON_KEYS)))
        if files == ["@outcome"] and (e["json"] != "/error" or "regex" not in e):
            err.append("%s: the outcome's ended, step, rc and kind are never ignored; only /error with a regex (2.2.9)" % where)
    if "stat" in e and not re.match(r"[A-Za-z0-9_]{2}", e["stat"]):
        err.append("%s: STAT key glob %r must start with the key's name (reach)" % (where, e["stat"]))
    if "line_regex" in e and any(files_match(LINE_RECORD + tuple(line_globs), g) or any(g.endswith(x[1:]) for x in LINE_RECORD)
                                 for g in files if not g.startswith("@")):
        err.append("%s: our line-record text is compared line by line, SOURCE included (2.2.8, 2.2.9): no line_regex "
                   "on it; a routes file's clocks are STAT keys (line-record)" % where)
    for k in ("regex", "line_regex"):
        if not isinstance(e.get(k), str):
            continue
        try:
            loose = _rx_read(e[k])[0]
        except re.error:
            continue                                   # the compile error is given elsewhere
        if loose:
            # re-check Y4 (V3-V5): every capture group, named or nested in (?:...), is read
            err.append("%s: %s %r: a capture group can match anything (%s); use literals and character classes of at "
                       "most %d characters (reach)" % (where, k, e[k], ", ".join(sorted(set(loose))), WIDE_CLASS + 1))
    _name_rule(e, where, err)


def _target(e, where, err, need, ignore=False, line_globs=()):
    t = [k for k in TARGETS if k in e]
    files = e.get("files")
    if not isinstance(files, list) or not files or not all(isinstance(x, str) for x in files):
        err.append("%s: files must be a non-empty list of globs" % where)
        return
    if files == ["@calls"]:
        if t or "regex" not in e:
            err.append("%s: an @calls entry has a regex and no other target" % where)
    elif files == ["@outcome"]:
        if t != ["json"]:
            err.append("%s: an @outcome entry has a json target" % where)
    elif any(x.startswith("@") for x in files):
        err.append("%s: @calls and @outcome stand alone in files" % where)
    elif len(t) > 1 or (need and len(t) != 1):
        err.append("%s: give exactly one target of %s" % (where, "/".join(TARGETS)))
    if "json" in e:
        try:
            parse_sel(e["json"])
        except PlanError as x:
            err.append("%s: %s" % (where, x))
    dk = e.get("drc_entry_key")
    if dk is not None and (dk in NEVER_ENTRY_KEYS[:-1] or (ignore and not str(dk).endswith("uuid"))):
        # 2.2.9, and the director's ruling 11-16: the `excluded` exemption (a by-design removed key) never carries a
        # severity, type, item or position move; those fields are never left out, and an ignore entry may leave out
        # only a random id of an entry
        err.append("%s: drc_entry_key %r is never left out (2.2.9)" % (where, dk))
    if "drc_entry_keys" in e:
        # R143 乙13 (the coordinator 11-19 01:5x): the keys a by-design removed 'excluded' entry takes out of each DRC
        # entry, named in the plan: ["excluded"] or ["excluded", "comment"] (the comment then value checked, R141)
        if ignore or e.get("mode") != "removed" or dk != "excluded" \
                or e.get("drc_entry_keys") not in (["excluded"], ["excluded", "comment"]):
            err.append("%s: drc_entry_keys is a by-design removed 'excluded' entry's, [\"excluded\"] or "
                       "[\"excluded\", \"comment\"] (R143)" % where)
    if "pcb_uuid" in e:
        # R142 U1: the uuid value of .kicad_pcb records as a fresh random id (2.2.6 item 4 via 2.2.7), masked only where
        # the line's old runs differ among themselves on it: an ignore entry of class random_id over .kicad_pcb files only
        if not ignore or e.get("pcb_uuid") != PCB_UUID or e.get("class") != "random_id" or "regex" in e \
                or not all(x.endswith(".kicad_pcb") for x in files):
            err.append("%s: pcb_uuid is an ignore entry's, of class random_id, value %r, over .kicad_pcb files only, "
                       "with no regex (R142)" % (where, PCB_UUID))
    if ignore:
        _reach(e, where, err, files, line_globs)
    if "regex" in e and not ("json" in e or "stat" in e or files == ["@calls"]):
        err.append("%s: regex goes with a json, stat or @calls target" % where)
    for k in ("line_regex",):
        if k in e:
            try:
                c = re.compile(e[k])
                if c.groups < 1:
                    err.append("%s: line_regex has no capture group" % where)
            except re.error as x:
                err.append("%s: line_regex does not compile: %s" % (where, x))
    _regex(e, where, err)


def _check(c, where, err, arms, segs, boards, need_arm=True):
    if not isinstance(c, dict):
        err.append("%s: not an object" % where)
        return
    if need_arm:
        if c.get("arm") not in arms:
            err.append("%s: arm %r is not an arm of the plan" % (where, c.get("arm")))
        if c.get("segment") not in segs:
            err.append("%s: segment %r is not a segment of the plan" % (where, c.get("segment")))
        b = c.get("boards", "all")
        if b != "all" and not (isinstance(b, list) and all(x in boards for x in b)):
            err.append("%s: boards must be 'all' or plan board ids" % where)
    if c.get("op") == "one_old_run":
        # the final 1.11 (Part 4 V15): the arm's values of the named units of one segment, taken together, equal one
        # clean old run's whole set (read per run of the arm on the board's line; it reads old runs)
        if c.get("arm") == "old" or not isinstance(c.get("units"), list) or not c["units"] \
                or not all(isinstance(x, str) and "|" in x for x in c["units"]):
            err.append("%s: op one_old_run names an arm other than old and units (unit-id prefixes, e.g. drc-count|)" % where)
        return
    f = c.get("file")
    if not isinstance(f, str) or not (f in ("@run", "@calls") or f.startswith(("wd/", "jd/"))):
        err.append("%s: file must be wd/..., jd/..., @run or @calls" % where)
    if c.get("op") == "sha256":
        # the final 1.11 (Part 4 V15): the file's bytes, by sha256 (the expected bytes of a project copy)
        if not f or f.startswith("@") or not HEX64.match(str(c.get("value", ""))):
            err.append("%s: op sha256 names a wd/ or jd/ file and its sha256 (value)" % where)
        return
    if c.get("op") == "json_except":
        # Part 6 F-03 (MERGED:145 "Each old-arm copy must equal that as JSON, except for the list"): the file parsed
        # equals value (the expected JSON document) with the pointers of except left out of both
        ex = c.get("except")
        if not f or f.startswith("@") or "value" not in c or not isinstance(ex, list) \
                or not all(isinstance(x, str) and x.startswith("/") for x in ex):
            err.append("%s: op json_except names a wd/ or jd/ file, value (the expected JSON) and except (JSON "
                       "pointers left out of both)" % where)
        elif ex != list(JSON_EXCEPT_LIST):
            # Part 7 (the Part 6 check N16): MERGED:145 'Each old-arm copy must equal that as JSON, except for the list':
            # the one list, the exclusions list of the .kicad_pro
            err.append("%s: op json_except leaves out the list only (MERGED:145 'except for the list'): except must be "
                       "%s, not %s" % (where, list(JSON_EXCEPT_LIST), ex))
        return
    if c.get("op") not in OPS:
        err.append("%s: op must be one of %s" % (where, OPS + ("sha256", "one_old_run", "json_except")))
    if not isinstance(c.get("json"), str) or not (c["json"] == "" or c["json"].startswith("/")):
        err.append("%s: json must be a JSON pointer" % where)
    if c.get("op") in ("eq", "ne", "in") and "value" not in c:
        err.append("%s: op %s needs a value" % (where, c.get("op")))


# ------------------------------------------------------------------------------------------------------------------
# q2bd: the 1.11 plan's by-design kinds of round 3 (the director RULES_GAPS 11-18 20:0x / 20:1x; the coordinator 20:0x
# and 20:4x) and its allow-list

BD_MODES_111 = ("value_set", "order", "changed")
PLAIN_PTR = re.compile(r"(/[^/*\[\]]+)+")


def _plain_files(files):
    return isinstance(files, list) and bool(files) and all(
        isinstance(x, str) and x.startswith(("wd/", "jd/")) and not any(c in x for c in "*?[") for x in files)


def _bd_111(e, where, err, segs, arms, boards):
    """the round 3 kinds: a bounded @calls entry (calls_per_board_run), value_set, order, changed"""
    m, files = e.get("mode"), e.get("files")
    if "calls_per_board_run" in e:
        # item 1: exactly n calls of the pattern per board run of the arm are left out of the numbering and calls-n,
        # with their step records; any other count leaves nothing out and is FAIL:by_design_count
        if m != "added" or files != ["@calls"]:
            err.append("%s: a bounded calls entry (calls_per_board_run) is an added @calls entry" % where)
        else:
            _target(e, where, err, need=False)
        n = e.get("calls_per_board_run")
        if not (isinstance(n, int) and not isinstance(n, bool) and n >= 1):
            err.append("%s: calls_per_board_run is a count of 1 or more" % where)
        if "segments" not in e or "boards" not in e:
            err.append("%s: a bounded calls entry names its segments and boards" % where)
        # the calls' step names as the code's step records name them (kicad_step.py's step, e.g. ref_stats), which
        # the records are matched by; not the plan's own step patterns
        st = e.get("steps")
        if not (isinstance(st, list) and st and all(isinstance(x, str) and x for x in st)):
            err.append("%s: steps names the calls' steps as the code's step records name them" % where)
            st = []
        # fix round (check 乙1, the coordinator 21:5x): per_step {step: {regex, n}} counts the calls per step (each call
        # of the pattern matches one step's regex; n of each), the n's adding up to calls_per_board_run
        ps = e.get("per_step")
        if ps is not None:
            ok = isinstance(ps, dict) and sorted(ps) == sorted(st) and all(
                isinstance(v, dict) and set(v) == {"regex", "n"} and isinstance(v["n"], int)
                and not isinstance(v["n"], bool) and v["n"] >= 1 for v in ps.values())
            if ok:
                for k, v in ps.items():
                    try:
                        re.compile(v["regex"])
                    except (re.error, TypeError) as x:
                        err.append("%s.per_step.%s: regex does not compile: %s" % (where, k, x))
                if sum(v["n"] for v in ps.values()) != n:
                    err.append("%s: per_step's counts add up to calls_per_board_run" % where)
            else:
                err.append("%s: per_step is {step: {regex, n}} for each of steps" % where)
        recs = e.get("records", [])
        if not isinstance(recs, list):
            err.append("%s: records is a list" % where)
            recs = []
        for j, r in enumerate(recs):
            ok = isinstance(r, dict) and _plain_files([r.get("file")]) \
                and (r.get("json") is None or (isinstance(r["json"], str) and PLAIN_PTR.fullmatch(r["json"]))) \
                and isinstance(r.get("match", "/step"), str) and PLAIN_PTR.fullmatch(r.get("match", "/step")) \
                and isinstance(r.get("per_call", 1), int) and not isinstance(r.get("per_call", 1), bool) \
                and r.get("per_call", 1) >= 1
            if not ok:
                err.append("%s.records[%d]: file (wd/ or jd/ path), json (a list's pointer, or none for a .jsonl's "
                           "lines), match (the step's pointer in a record, default /step), per_call (default 1)" % (where, j))
        return
    if any(k in e for k in TARGETS if not (m == "changed" and k == "json")):
        err.append("%s: a %s entry names no target of %s" % (where, m, "/".join(TARGETS)))
    if not _plain_files(files):
        err.append("%s: files are wd/ or jd/ paths, no globs" % where)
        files = []
    if m == "value_set":
        # item 2 (20:4x): the arm's units of the files read against the value set of another segment's runs
        fr = e.get("from")
        if not (isinstance(fr, dict) and fr.get("segment") in segs and fr.get("arm") in arms):
            err.append("%s: from {segment, arm} of the plan" % where)
        elif segs[fr["segment"]].get("skip") or fr["segment"] in (e.get("segments") or []):
            err.append("%s: from names a segment that runs, not one the entry reads" % where)
        if "segments" not in e:
            err.append("%s: a value_set entry names its segments" % where)
        jt = e.get("joint", [])
        if not (isinstance(jt, list) and all(isinstance(x, str) and len(x.split("|")) >= 2 and x.split("|")[1] in files
                                              for x in jt)):
            err.append("%s: joint is a list of unit-id prefixes of its files (kind|file|...)" % where)
        # G1 (a) (the director RULES_GAPS 11-18 21:5x): row_ref {file, map {row pointer: pointer in the entry's one
        # file}}: the row's leaves under those pointers join the joint set (one from-run's), read against the from-runs'
        # values of the mapped pointers
        rr = e.get("row_ref")
        if rr is not None:
            if not (isinstance(rr, dict) and set(rr) == {"file", "map"} and _plain_files([rr["file"]])
                    and rr["file"] not in files and len(files) == 1 and jt
                    and isinstance(rr["map"], dict) and rr["map"]
                    and all(isinstance(k, str) and PLAIN_PTR.fullmatch(k) and isinstance(v, str) and PLAIN_PTR.fullmatch(v)
                            for k, v in rr["map"].items())):
                err.append("%s: row_ref is {file (another wd/ or jd/ file), map {pointer: pointer}} on a value_set entry "
                           "of one file with a joint set" % where)
    elif m == "order":
        # item 3: key order only under the pointers
        pt = e.get("pointers")
        if not (isinstance(pt, list) and pt and all(isinstance(x, str) and PLAIN_PTR.fullmatch(x) for x in pt)):
            err.append("%s: pointers is a list of plain JSON pointers" % where)
    elif m == "changed":
        # item 4: changed on purpose, value checked: old runs show old, the arm's runs new, per board
        if len(files) != 1 or not (isinstance(e.get("json"), str) and PLAIN_PTR.fullmatch(e["json"])):
            err.append("%s: a changed entry names one file and a plain JSON pointer (json)" % where)
        vs = e.get("values")
        if not (isinstance(vs, dict) and vs and all(b in boards and isinstance(v, dict) and set(v) == {"old", "new"}
                                                     and v["old"] != v["new"] for b, v in vs.items())):
            err.append("%s: values {board: {old, new}} for boards of the plan, old and new different" % where)


STATEMENT_111 = "Q2 test 1.11"
# fix round (check 甲1, the coordinator 21:5x): the plan field the generator writes for the 1.11 plan; with the
# statement's prefix it names the plan whose by-design list is the named list below
TEST_111 = ("q2_test", "1.11")
RX111_STATS = r"\S*[\\/]kboard\.py stats \S*[\\/]ref[\\/]ref\.kicad_pcb \S*[\\/]ref[\\/]stats\.json"
RX111_DRC = (r"pcb drc --format json --severity-all --units mm --all-track-errors -o \S*[\\/]ref[\\/]refdrc[\\/]drc\.json"
             r" \S*[\\/]ref[\\/]ref\.kicad_pcb")
RX111 = "^(" + RX111_STATS + "|" + RX111_DRC + ")$"
# check 乙1 (the coordinator 21:5x): exactly 1 ref_stats call (signoff.py:396) and 1 ref_drc call (:399) per board run
PER_STEP_111 = {"ref_stats": {"regex": "^" + RX111_STATS + "$", "n": 1}, "ref_drc": {"regex": "^" + RX111_DRC + "$", "n": 1}}
# G1 (a) (the director RULES_GAPS 11-18 21:5x): the row's ref_* leaves signoff.py:551-553 copies from the recomputed
# reference (ref_fields :435-437), each with the ref_stats.json pointer it comes from
ROW_REF_111 = {"file": "wd/row.json", "map": {"/ref_drc_errors": "/drc_errors", "/ref_drc_by_type": "/drc_by_type",
                                              "/ref_drc_route_by_type": "/drc_route_by_type",
                                              "/ref_drc_capped_types": "/drc_capped_types",
                                              "/ref_unconnected": "/drc_unconnected"}}
SIGNOFF_ONLY, ORDER_SCOPE = "sign-off", "order"
# the named list (the director's 19:3x addendum and 20:1x (6); the coordinator 20:4x): kind, what it names, its source
# line, the scope it may take
ALLOW_111 = [
    {"item": "ref_stats key ref_project_sha256", "kind": "added", "files": ["jd/ref/ref_stats.json"],
     "json": "/ref_project_sha256", "source": "router/py/signoff.py:405"},
    {"item": "ref_stats key ref_project_treatment", "kind": "added", "files": ["jd/ref/ref_stats.json"],
     "json": "/ref_project_treatment", "source": "router/py/signoff.py:406"},
    {"item": "ref_stats key drc_exclusions_emptied", "kind": "added", "files": ["jd/ref/ref_stats.json"],
     "json": "/drc_exclusions_emptied", "source": "router/py/signoff.py:407"},
    {"item": "row key drc_exclusions_emptied", "kind": "added", "files": ["wd/row.json"],
     "json": "/drc_exclusions_emptied", "source": "router/py/signoff.py:554"},
    {"item": "the recompute's two KiCad calls", "kind": "calls", "files": ["@calls"], "regex": RX111,
     "calls_per_board_run": 2, "steps": ["ref_stats", "ref_drc"], "per_step": PER_STEP_111,
     "source": "router/py/signoff.py:396,399", "scope": SIGNOFF_ONLY, "arms": ["new"]},
    {"item": "recompute file ref.kicad_pcb", "kind": "added-file", "files": ["jd/ref/ref.kicad_pcb"],
     "source": "router/py/signoff.py:394", "scope": SIGNOFF_ONLY},
    {"item": "recompute file ref.kicad_pro", "kind": "added-file", "files": ["jd/ref/ref.kicad_pro"],
     "source": "router/py/signoff.py:395", "scope": SIGNOFF_ONLY},
    {"item": "recompute file ref.kicad_dru", "kind": "added-file", "files": ["jd/ref/ref.kicad_dru"],
     "source": "router/py/signoff.py:395", "scope": SIGNOFF_ONLY},
    {"item": "recompute file stats.json", "kind": "added-file", "files": ["jd/ref/stats.json"],
     "source": "router/py/signoff.py:396", "scope": SIGNOFF_ONLY},
    {"item": "recompute file refdrc/drc.json", "kind": "added-file", "files": ["jd/ref/refdrc/drc.json"],
     "source": "router/py/signoff.py:399", "scope": SIGNOFF_ONLY},
    {"item": "the recomputed ref_stats against prime's old runs", "kind": "value_set", "files": ["jd/ref/ref_stats.json"],
     "from": {"segment": "prime", "arm": "old"},
     "joint": ["json|jd/ref/ref_stats.json|", "json-order|jd/ref/ref_stats.json"], "row_ref": ROW_REF_111,
     "source": "router/py/signoff.py:388-411", "scope": SIGNOFF_ONLY, "arms": ["new"]},
    # round 2 (N2, the coordinator 22:5x): both value_set items are the new arm's (its recompute); the new_pin line reads
    # the pin and recomputes nothing (signoff.py:378-385)
    {"item": "the recompute's files against the reference segment's new runs", "kind": "value_set",
     "files": ["jd/ref/ref.kicad_pcb", "jd/ref/stats.json", "jd/ref/refdrc/drc.json"],
     "from": {"segment": "reference", "arm": "new"}, "joint": ["drc-count|jd/ref/refdrc/drc.json|"],
     "source": "router/py/signoff.py:394-399", "scope": SIGNOFF_ONLY, "arms": ["new"]},
    {"item": "the by-type counts' key order", "kind": "order", "files": ["jd/ref/ref_stats.json", "wd/row.json"],
     "pointers": ["/drc_by_type", "/ref_drc_by_type"], "source": "harness/evaluate.py:226-235", "scope": ORDER_SCOPE},
    {"item": "the row's rule-severity project sha256", "kind": "changed", "files": ["wd/row.json"],
     "json": "/drc_rule_severity/pro_sha256", "source": "harness/evaluate.py:116", "scope": "changed"},
    {"item": "1.11:144 the excluded key of DRC entries", "kind": "removed", "files": ["wd/drc/drc.json", "jd/ref/refdrc/drc.json"],
     "drc_entry_key": "excluded", "drc_entry_keys": ["excluded", "comment"], "source": "harness/kpro.py:136-163"},
    {"item": "1.11:144 the project copies", "kind": "project_copy", "source": "harness/kpro.py:179-194"},
]
ALLOW_FIELDS = ("regex", "calls_per_board_run", "steps", "per_step", "from", "joint", "row_ref", "pointers",
                "drc_entry_key", "drc_entry_keys")
# the places of the calls' step records the director named (20:0x (i) 'with its kicad_steps records'): the row's
# kicad_steps (signoff.py:562) and the context's kicad_steps.jsonl (kicad_step.py:1412, :1424). wd/kicad_records.jsonl is
# not among them (check 甲5; the coordinator 22:0x: out until the director rules on the check run)
RECORDS_111 = (("wd/row.json", "/kicad_steps"), ("wd/kicad_steps.jsonl", None))


def _names_111(p):
    """(the q2_test field names 1.11, the statement starts 'Q2 test 1.11')"""
    st = p.get("statement")
    return p.get(TEST_111[0]) == TEST_111[1], isinstance(st, str) and st.startswith(STATEMENT_111)


def is_111(p):
    """the 1.11 plan: not a fixture, q2_test "1.11" and its statement starting 'Q2 test 1.11' (fix round, check 甲1:
    the field the generator writes and the statement name it together)"""
    return not p.get("fixture") and all(_names_111(p))


def kinds_111_errors(p):
    """check 甲1 (the coordinator 21:5x): the round-3 kinds (value_set, order, changed, a bounded @calls entry) are the
    1.11 rulings' only (the director 20:1x (3), (6)): refused in a plan that is neither a fixture nor 1.11's; and the
    field and the statement name the 1.11 plan together or not at all"""
    if p.get("fixture"):
        return []
    err = []
    f_, s_ = _names_111(p)
    if f_ != s_ or (not f_ and isinstance(p.get("statement"), str) and STATEMENT_111 in p["statement"]) \
            or (not f_ and p.get(TEST_111[0]) is not None):
        err.append("%s %r and a statement starting %r name the 1.11 plan together (both or neither; have %s %r, "
                   "statement %r...) (check 甲1, the coordinator 21:5x)" % (
                       TEST_111[0], TEST_111[1], STATEMENT_111, TEST_111[0], p.get(TEST_111[0]),
                       str(p.get("statement"))[:40]))
    if not (f_ and s_):
        for i, e in enumerate(p.get("by_design") or []):
            if isinstance(e, dict) and (e.get("mode") in BD_MODES_111 or "calls_per_board_run" in e):
                err.append("by_design[%d]: kind %s is for the 1.11 plan or a fixture only (%s %r with its statement; the "
                           "director 20:1x (3), (6); the coordinator 21:5x)" % (
                               i, bd_kind(e), TEST_111[0], TEST_111[1]))
    return err


def bd_kind(e):
    if "calls_per_board_run" in e:
        return "calls"
    m = e.get("mode")
    if m == "added" and not any(k in e for k in TARGETS) and "regex" not in e \
            and not any(str(x).startswith("@") for x in e.get("files") or []):
        return "added-file"
    return m


def _bd_where(e):
    """what an entry names, kind aside: the key the allow-list is looked up by"""
    files = tuple(e.get("files") or ())
    if bd_kind(e) == "project_copy":
        return ("project_copy",)
    if files == ("@calls",):
        return ("calls",)
    if "json" in e:
        return ("json", files, e["json"])
    if "drc_entry_key" in e:
        return ("key", e["drc_entry_key"])
    return ("files", tuple(sorted(files)))


def allow_111_errors(p):
    """q2bd item 6 (the director's 19:3x addendum and 20:1x (6); the coordinator 20:4x): for the 1.11 plan, every
    by-design entry is an item of the named list, by kind as well as by what it names, with the item's source line,
    fields and scope; any other is refused. Outside 1.11, kinds_111_errors (check 甲1)"""
    err = kinds_111_errors(p)
    if not is_111(p):
        return err
    segs = {s.get("name"): s for s in p.get("segments") or [] if isinstance(s, dict)}
    d_ids = set(x.get("id") for x in (p.get("board_rule") or {}).get("d") or [] if isinstance(x, dict))
    new_arms = set(a.get("name") for a in p.get("arms") or [] if isinstance(a, dict) and a.get("code") == "new"
                   and not a.get("forced"))
    by_where = {}
    for t in ALLOW_111:
        by_where.setdefault(_bd_where(t) if t["kind"] != "project_copy" else ("project_copy",), []).append(t)
    used = {}
    for i, e in enumerate(p.get("by_design") or []):
        w = "by_design[%d]" % i
        if not isinstance(e, dict):
            continue
        k = bd_kind(e)
        cands = by_where.get(_bd_where(e), [])
        if not cands:
            err.append("%s: %s %s is not on the 1.11 allow-list (the director's 19:3x addendum, 20:1x (6))" % (
                w, k, list(_bd_where(e))[1:] or e.get("files")))
            continue
        same = [t for t in cands if t["kind"] == k]
        if not same:
            err.append("%s: %s is on the 1.11 allow-list as kind %s, given as %s (the director 20:1x (6))" % (
                w, list(_bd_where(e))[1:], "/".join(t["kind"] for t in cands), k))
            continue
        t = same[0]
        if id(t) in used:
            err.append("%s: the 1.11 allow-list item %r is given twice (also by_design[%d])" % (w, t["item"], used[id(t)]))
            continue
        used[id(t)] = i
        bad = [f for f in ALLOW_FIELDS if f in t and e.get(f) != t[f]]
        bad += [f for f in ALLOW_FIELDS if f not in t and f in e]
        if e.get("source") != t["source"]:
            bad.append("source (%s)" % t["source"])
        if "files" in t and list(e.get("files") or []) != t["files"]:
            bad.append("files")
        if t["kind"] == "calls":
            # the calls' step records, in the places the director named (RECORDS_111: signoff.py:562 the row's
            # kicad_steps; kicad_step.py:1412, :1424 the context's kicad_steps.jsonl), each match /step, 1 per call
            # in the row, 2 per call in the .jsonl (a start and an end line per try)
            for r in e.get("records") or []:
                if not isinstance(r, dict) or (r.get("file"), r.get("json")) not in RECORDS_111 \
                        or r.get("match", "/step") != "/step":
                    bad.append("records (%s)" % ", ".join("%s%s" % (f, j or "") for f, j in RECORDS_111))
                    break
        if bad:
            err.append("%s: the 1.11 allow-list item %r differs in %s" % (w, t["item"], ", ".join(bad)))
        if "arms" in t and list(e.get("arms") or []) != t["arms"]:
            # check 乙7 (the director 20:0x: 'new-arm sign-off')
            err.append("%s: the 1.11 allow-list item %r is for arm %s only (have %r)" % (
                w, t["item"], "/".join(t["arms"]), e.get("arms")))
        elif not set(e.get("arms") or []) <= new_arms:
            err.append("%s: arms are the plan's new identity arms (code new, no forced pattern)" % w)
        sc = t.get("scope")
        if sc:
            sg, bs = e.get("segments"), e.get("boards")
            if sc == SIGNOFF_ONLY:
                ok_s = set(n for n, s in segs.items() if s.get("cut") == "sign-off")
            elif sc == "changed":
                ok_s = set(n for n, s in segs.items() if s.get("cut") in ("sign-off", "routing"))
            else:
                ok_s = set(n for n, s in segs.items() if s.get("cut") in ("sign-off", "routing")) | {"prime", "reference"}
            if not (isinstance(sg, list) and sg and set(sg) <= ok_s):
                err.append("%s: the 1.11 allow-list item %r is bounded to segments of %s (have %r)" % (
                    w, t["item"], sorted(ok_s), sg))
            if not (isinstance(bs, list) and bs and set(bs) <= d_ids):
                err.append("%s: the 1.11 allow-list item %r is bounded to class (d) boards (board_rule d)" % (w, t["item"]))
            if t["kind"] == "changed" and not set((e.get("values") or {})) <= set(bs or []):
                err.append("%s: values name boards of the entry's boards only" % w)
    return err


def selftest_271(p):
    """R132: the plan is a 2.7.1 self-test's own (MERGED:516 'An identity test with the old code in both arms, on the
    boards of 2.1.3 (a)'): the driver reads it as one (driver.parallel.selftest "this", Part 10 B4), its two commits are
    one (commits old = new) with no changed file, and every board is on line a alone. Only such a plan may leave 2.1.3
    (b) empty without being a fixture"""
    d = p.get("driver") if isinstance(p.get("driver"), dict) else {}
    pa = d.get("parallel") if isinstance(d.get("parallel"), dict) else {}
    cm = p.get("commits") if isinstance(p.get("commits"), dict) else {}
    boards = p.get("boards") if isinstance(p.get("boards"), list) else []
    return (pa.get("selftest") == "this" and isinstance(cm.get("old"), str) and bool(cm["old"])
            and cm.get("new") == cm["old"] and p.get("changed_files") == [] and bool(boards)
            and all(isinstance(b, dict) and b.get("lines") == ["a"] for b in boards))


def validate(p):
    err = []
    if not isinstance(p, dict):
        raise PlanError("the plan is not a JSON object")
    for k in TOP:
        if k not in p:
            err.append("missing key %r" % k)
    if err:
        raise PlanError("; ".join(err))
    if p["format"] != FORMAT:
        err.append("format must be %r" % FORMAT)
    st = p["statement"]
    if not isinstance(st, str) or "identity runs" not in st or "not a look" not in st:
        err.append("statement must say, in words, that these are identity runs and not a look (v2 F1)")
    ft = p["frozen_text"]
    if not isinstance(ft, dict) or ft.get("sha256") != MERGED_SHA or not str(ft.get("path", "")).endswith("MERGED.md"):
        err.append("frozen_text: path of MERGED.md and its frozen sha256 %s (C15)" % MERGED_SHA)
    if p["platform"] not in ("box", "pc"):
        err.append("platform must be box or pc (2.6.1)")
    cm = p["commits"]
    if not isinstance(cm, dict) or not all(isinstance(cm.get(k), str) and cm.get(k) for k in ("repo", "old", "new")) \
            or cm.get("old_is_parent") is not True:
        err.append("commits needs repo, old, new and old_is_parent true (2.0.1: old is the parent of the change)")
    for i, c in enumerate(p["changed_files"]):
        if not isinstance(c, dict) or "path" not in c or "old_sha256" not in c or "new_sha256" not in c:
            err.append("changed_files[%d] needs path, old_sha256, new_sha256" % i)
    arms = {}
    for i, a in enumerate(p["arms"]):
        if not isinstance(a, dict) or not isinstance(a.get("name"), str):
            err.append("arms[%d] needs a name" % i)
            continue
        if a["name"] in arms:
            err.append("arm %r twice" % a["name"])
        arms[a["name"]] = a
        if a.get("code") not in ("old", "new"):
            err.append("arm %r: code must be old or new" % a["name"])
        if not isinstance(a.get("env", {}), dict) or not isinstance(a.get("switches", []), list):
            err.append("arm %r: env is an object and switches a list" % a["name"])
        if a.get("segments") is not None and not isinstance(a["segments"], list):
            err.append("arm %r: segments is a list of segment names" % a["name"])
    if "old" not in arms or arms["old"].get("code") != "old" or arms["old"].get("forced"):
        err.append("one arm named old, on the old code, with no forced pattern")
    if "new" not in arms or arms["new"].get("forced"):
        err.append("one arm named new (the identity line), with no forced pattern")
    segs = {}
    for i, s in enumerate(p["segments"]):
        if not isinstance(s, dict) or not isinstance(s.get("name"), str):
            err.append("segments[%d] needs a name" % i)
            continue
        n = s["name"]
        if n in segs:
            err.append("segment %r twice" % n)
        segs[n] = s
        for k, t in (("kicad", bool), ("whole_files", bool), ("hands_on", list), ("inputs", list), ("steps", list)):
            if not isinstance(s.get(k), t):
                err.append("segment %r: %s must be a %s" % (n, k, t.__name__))
        if s.get("row") is not None and not (isinstance(s["row"], str) and s["row"].startswith(("wd/", "jd/"))):
            err.append("segment %r: row is a wd/ or jd/ path or null" % n)
        for j, st_ in enumerate(s.get("steps") or []):
            if not isinstance(st_, dict) or st_.get("prog") not in ("kicad-cli", "python") or not st_.get("step"):
                err.append("segment %r steps[%d]: step, prog kicad-cli|python, argv_regex" % (n, j))
                continue
            try:
                re.compile(st_.get("argv_regex", ""))
            except re.error as x:
                err.append("segment %r steps[%d]: argv_regex: %s" % (n, j, x))
        for j, inp in enumerate(s.get("inputs") or []):
            # 2.0.2: stored outputs of an earlier run (path and sha256), or the outputs of the first clean old run of
            # the segment before (from {segment, file}; the driver fixes the sha256 when it freezes them, R30)
            stored = isinstance(inp, dict) and "path" in inp and re.fullmatch(r"[0-9a-f]{64}", str(inp.get("sha256", "")))
            chained = isinstance(inp, dict) and isinstance(inp.get("from"), dict) and inp["from"].get("segment") \
                and str(inp["from"].get("file", "")).startswith(("wd/", "jd/"))
            if not (stored or chained):
                err.append("segment %r inputs[%d]: path and sha256, or from {segment, file} (2.0.2)" % (n, j))
        # the final 2.0.2 (Part 4 V12): staged inputs the change rewrites on purpose, by input name (or file name)
        rw = s.get("rewritten_inputs", [])
        names = set()
        for inp in s.get("inputs") or []:
            if isinstance(inp, dict):
                names.add(str(inp.get("name") or ""))
                names.add(str(inp.get("path") or "").replace("\\", "/").split("/")[-1])
        if not isinstance(rw, list) or any(not isinstance(x, str) or x not in names for x in rw):
            err.append("segment %r: rewritten_inputs names inputs of the segment (2.0.2)" % n)
        # RS (RULES_GAPS 11-18 01:15, first row, on MERGED:209; the director 01:0x): a plan that is not a fixture
        # (1.11's, and the 2.7.1 self-test's, which runs S0 and sign-off with the same change) names only these
        # rewritten inputs: bare.kicad_pro, bare.kicad_dru, and ref_stats.json in a sign-off segment only; every input
        # the name hits (by its name, its path's file name or its staged file name, as the driver and the comparator
        # match) is staged at that file
        if not p.get("fixture") and isinstance(rw, list):
            for x in rw:
                if not isinstance(x, str):
                    continue
                want = REWRITTEN_SET.get(x)
                if want is None:
                    err.append("segment %r: rewritten_inputs %r: a test names only %s (RULES_GAPS 11-18 01:15)" % (
                        n, x, ", ".join(sorted(REWRITTEN_SET))))
                    continue
                if x in REWRITTEN_SIGNOFF and s.get("cut") != "sign-off":
                    err.append("segment %r: rewritten_inputs %r: only in a sign-off segment (cut sign-off, RULES_GAPS "
                               "11-18 01:15)" % (n, x))
                for inp in s.get("inputs") or []:
                    if not isinstance(inp, dict):
                        continue
                    to = str(inp.get("to") or "").replace("\\", "/").strip("/")
                    hit = x in (str(inp.get("name") or ""), str(inp.get("path") or "").replace("\\", "/").split("/")[-1],
                                to.split("/")[-1])
                    if hit and not (to == want or to.endswith("/" + want)):
                        err.append("segment %r: rewritten_inputs %r names input %r, staged at %r, not at %s (RULES_GAPS "
                                   "11-18 01:15)" % (n, x, inp.get("name"), inp.get("to"), want))
        # Part 6 F-04 (MERGED:143 'a PCBR_HUMAN_REF=1 arm for S0', :235 'Both arms use the same environment ... except
        # the code tree and the arm's stated switches'): a segment's own switches, set in every run of the segment
        # (old, new, forced, spacer, traced), so a switch such as the human-reference one is read against old runs
        # made with it
        se = s.get("env", {})
        if not isinstance(se, dict) or not all(isinstance(k, str) and k and isinstance(v, str) for k, v in se.items()):
            err.append("segment %r: env is an object of strings, the segment's switches set in every run of it, both "
                       "arms (MERGED:143, :235)" % n)
        # the final 2.0.1 (Part 4 V15): whether the reference is read from a pin or computed in the run
        ref = s.get("reference")
        if not isinstance(ref, dict) or ref.get("how") not in ("pin", "computed", "none") or not ref.get("why"):
            err.append("segment %r: reference {how: pin|computed|none, why} (2.0.1: whether the reference is read from a "
                       "pin or computed in the run)" % n)
        if "timeout_evidence" in s:
            err.append("segment %r: timeout_evidence (one check for the whole run) is replaced by timeout_records, "
                       "read per call (re-check Y7)" % n)
        tr = s.get("timeout_records")
        if tr is not None:
            # re-check Y7: the code's own records of attempts its own time limit ended. Each start with no end (or
            # signal passed on from outside) of plan step S is that limit only when one such record of S is left for
            # it; form steps: kicad_step records {step, tries: [{timeout: true}]} at file/json; form failure: the
            # failure's step and kind at file (@run: RUN.json) and the kind that means the time limit
            if not isinstance(tr, list):
                err.append("segment %r: timeout_records is a list" % n)
                tr = []
            for j, t in enumerate(tr):
                w = "segment %r timeout_records[%d]" % (n, j)
                if not isinstance(t, dict) or t.get("form") not in ("steps", "failure"):
                    err.append("%s: an object with form steps or failure" % w)
                    continue
                f = t.get("file")
                if not isinstance(f, str) or not (f == "@run" or f.startswith(("wd/", "jd/"))):
                    err.append("%s: file is @run, wd/... or jd/..." % w)
                if t["form"] == "steps":
                    if not isinstance(t.get("json"), str) or not t["json"].startswith("/") or f == "@run":
                        err.append("%s: form steps names a wd/ or jd/ file and the JSON pointer of its step records" % w)
                else:
                    if not all(isinstance(t.get(k), str) and t[k].startswith("/") for k in ("step", "kind")) \
                            or not isinstance(t.get("timeout_kind"), str) or not t["timeout_kind"]:
                        err.append("%s: form failure names the JSON pointers step and kind and the timeout_kind" % w)
        sk = s.get("skip")
        if sk is not None and (not isinstance(sk, dict) or not sk.get("why") or not sk.get("source_lines")):
            err.append("segment %r: a skipped segment gives why and source_lines (2.0.2)" % n)
        elif sk is not None and not (isinstance(sk["source_lines"], list) and all(
                isinstance(x, str) and SOURCE_RE.match(x) for x in sk["source_lines"])):
            # Part 10 (RULES_GAPS 11-17 21:46; MERGED:210 'shows with source lines'): each a file:line or file:line-line
            err.append("segment %r: skip.source_lines are source lines, each file:line or file:line-line (2.0.2, "
                       "MERGED:210), have %r" % (n, sk["source_lines"]))
        # Part 10 (MERGED 2.0.2 :208 'a test is cut into S0, routing and sign-off', :210; RULES_GAPS 11-17 21:46): the
        # segment's 2.0.2 cut, if it is one (reference and prime are none)
        if s.get("cut") is not None and s["cut"] not in CUTS:
            err.append("segment %r: cut is one of %s or absent (2.0.2)" % (n, ", ".join(CUTS)))
    # Part 10 (RULES_GAPS 11-17 21:46, MERGED:210): a test has every 2.0.2 segment, run, or skipped with the source lines
    # showing that no process of it reads or runs a changed file (the checker confirms them); a fixture may leave them out
    if not p.get("fixture"):
        have_cuts = set(s.get("cut") for s in segs.values())
        lack = [c_ for c_ in CUTS if c_ not in have_cuts]
        if lack:
            err.append("no segment with cut %s: every 2.0.2 segment (S0, routing, sign-off) runs, or is skipped with "
                       "why and source_lines (MERGED:208, :210; RULES_GAPS 11-17 21:46: the routing segment runs in "
                       "1.11)" % " / ".join(lack))
    boards = {}
    for i, b in enumerate(p["boards"]):
        if not isinstance(b, dict) or not isinstance(b.get("id"), str):
            err.append("boards[%d] needs an id" % i)
            continue
        if b["id"] in boards:
            err.append("board %r twice" % b["id"])
        boards[b["id"]] = b
        if not isinstance(b.get("target"), bool):
            err.append("board %r: target must be true or false" % b["id"])
        if not b.get("lines") or not set(b["lines"]) <= {"a", "b", "c", "d"}:
            err.append("board %r: lines must name the 2.1.3 lines a-d that put it in" % b["id"])
    # 2.1.3's lines, as applied (check Y11): every board named is a board of the plan, each board's lines say where it
    # is named, and (a) is the ten hard-tier boards 2.1.3 names, or empty with the reason the code runs on none
    br = p["board_rule"]
    if not isinstance(br, dict):
        err.append("board_rule is an object (2.1.3)")
        br = {}
    fixture = p.get("fixture")
    if fixture is not None and (not isinstance(fixture, str) or not fixture.strip()):
        err.append("fixture: a fixture plan says in words why it is a fixture and not a test")
        fixture = None

    def _ids(x, where):
        if x is None:
            return []
        if not isinstance(x, list) or not all(isinstance(v, str) for v in x):
            err.append("%s: a list of board ids" % where)
            return []
        return x

    def _objs(x, ln):
        # re-check N5: an item that is not an object is refused by name
        if x is None:
            return []
        if not isinstance(x, list):
            err.append("board_rule %s: a list" % ln)
            return []
        out = []
        for j, v in enumerate(x):
            if isinstance(v, dict):
                out.append(v)
            else:
                err.append("board_rule %s[%d]: not an object" % (ln, j))
        return out
    rb = br.get("b")
    if not isinstance(rb, dict):
        err.append("board_rule b is {file, sha256, ids} (2.1.3 (b))")
        rb = {}
    b_ids = _ids(rb.get("ids"), "board_rule b ids")
    # re-check Y11: 2.1.3 (b) puts the 14 boards of q_equiv.json in every test; only a fixture plan (no test) may leave
    # (b) empty, and its every reading says FIXTURE PLAN. R132 (the coordinator 11-18 13:3x, item 1): (b) is the rule
    # of a test such as 1.11; the 2.7.1 self-test runs the old code in both arms on the boards of 2.1.3 (a) (MERGED:516),
    # so its own plan may leave (b) empty too: the plan the driver reads as a self-test's own (driver.parallel.selftest
    # "this", Part 10 B4), with the old code in both arms (commits old = new, no changed file) and only (a) boards
    if not (fixture and b_ids == []) and not (b_ids == [] and selftest_271(p)) \
            and not (rb.get("file") == Q_EQUIV_FILE and rb.get("sha256") == Q_EQUIV_SHA
                     and sorted(b_ids) == sorted(Q_EQUIV_IDS)):
        err.append("board_rule b must be the %d boards of %s (git blob sha256 %s), each a board of the plan with line "
                   "b (2.1.3 (b))%s" % (len(Q_EQUIV_IDS), Q_EQUIV_FILE, Q_EQUIV_SHA,
                                        "" if fixture else "; only a fixture plan, or a 2.7.1 self-test's own plan "
                                        "(driver.parallel.selftest \"this\", commits old = new, no changed file, every "
                                        "board on line a alone, MERGED:516), may leave it empty"))
    c_items = _objs(br.get("c"), "c")
    for j, c in enumerate(c_items):
        if not isinstance(c.get("tiers"), dict) or not all(isinstance(v, list) and all(isinstance(x, str) for x in v)
                                                            for v in c["tiers"].values()):
            err.append("board_rule c: item %d needs tiers {tier: [board ids]}" % j)
            c["tiers"] = {}
    d_items = _objs(br.get("d"), "d")
    for j, d in enumerate(d_items):
        if not isinstance(d.get("id"), str):
            err.append("board_rule d[%d]: needs an id" % j)
    named = {"a": set(_ids(br.get("a"), "board_rule a")), "b": set(b_ids),
             "c": set(x for c in c_items for ids in c["tiers"].values() for x in ids),
             "d": set(x.get("id") for x in d_items if isinstance(x.get("id"), str))}
    for ln, ids in named.items():
        for x in sorted(ids - set(boards)):
            err.append("board_rule %s names %r, not a board of the plan" % (ln, x))
    for bid, b in boards.items():
        for ln in "abcd":
            if (ln in (b.get("lines") or [])) != (bid in named[ln]):
                err.append("board_rule: board %r lines %s against board_rule %s" % (bid, b.get("lines"), ln))
    if named["a"]:
        if len(named["a"]) != 10 or sorted(x[:3] for x in named["a"]) != sorted(A_BOARDS):
            err.append("board_rule a must be the ten boards of 2.1.3 (a) %s, by name" % (A_BOARDS,))
    elif not br.get("a_why"):
        err.append("board_rule a is empty: give a_why (the code cannot run on a hard-tier board, 2.1.3 (a))")
    n_struck = collections.Counter()
    if not isinstance(p.get("struck") or [], list):
        err.append("struck is a list (2.7.1)")
    for i, s in enumerate(p.get("struck") if isinstance(p.get("struck"), list) else []):
        if not isinstance(s, dict):
            err.append("struck[%d]: not an object" % i)       # re-check N5
            continue
        if s.get("board") not in boards or s.get("segment") not in segs or not s.get("by"):
            err.append("struck[%d]: board, segment and by (the 2.7.1 self-test)" % i)
        elif "a" not in (boards[s["board"]].get("lines") or []):
            err.append("struck[%d]: %s is not a 2.1.3 (a) board; 2.7.1 strikes from (a) only" % (i, s["board"]))
        else:
            n_struck[s["segment"]] += 1
    for sg, n in n_struck.items():
        if n > 5:
            err.append("struck: %d of the ten (a) boards struck in %s; at least five must remain, or the method is not "
                       "in use on this platform and the director is told (2.7.1)" % (n, sg))
    for i, e in enumerate(p["ignore"]):
        where = "ignore[%d]" % i
        if not isinstance(e, dict):
            err.append("%s: not an object" % where)
            continue
        if e.get("class") not in CLASSES:
            err.append("%s: class %r is not in the closed list %s (2.2.6)" % (where, e.get("class"), CLASSES))
        if not isinstance(e.get("source"), str) or not SOURCE_RE.match(e["source"]):
            err.append("%s: source must name the file and line that fill the value (2.2.7), e.g. router/py/signoff.py:554"
                       % where)
        _target(e, where, err, need=True, ignore=True, line_globs=p.get("line_record_globs") or [])
    for i, e in enumerate(p["by_design"]):
        where = "by_design[%d]" % i
        if not isinstance(e, dict):
            err.append("%s: not an object" % where)
            continue
        if e.get("mode") == "function":
            # the final 1.11 (Part 4 V15, audit M73): the comparator does not call the function under check
            err.append("%s: mode function (ruling 11-16 (b)) is withdrawn by the final 1.11: the comparator does not call "
                       "the function; use mode project_copy and a yes/no check (op sha256) on the expected bytes" % where)
        elif e.get("mode") not in ("added", "removed", "renamed", "project_copy") + BD_MODES_111:
            err.append("%s: mode added, removed or renamed (2.2.6 item 7), project_copy (1.11), or value_set, order or "
                       "changed (1.11 round 3)" % where)
        if not isinstance(e.get("arms"), list) or not e["arms"] or not all(a in arms and a != "old" for a in e["arms"]):
            err.append("%s: arms must name arms of the plan other than old" % where)
        if not isinstance(e.get("source"), str) or not SOURCE_RE.match(e["source"]):
            err.append("%s: source must name the file and line" % where)
        # q2bd (1.11 round 3, the coordinator 20:0x / 20:4x): an entry may be bounded to segments and boards of the plan
        for k_, have in (("segments", segs), ("boards", boards)):
            if k_ in e and not (isinstance(e[k_], list) and e[k_] and all(x in have for x in e[k_])):
                err.append("%s: %s is a non-empty list of the plan's %s" % (where, k_, k_))
        if e.get("mode") in BD_MODES_111 or "calls_per_board_run" in e:
            _bd_111(e, where, err, segs, arms, boards)
        elif e.get("mode") == "project_copy":
            # the final 1.11: the old and new project copies are parsed and every leaf and the key order compared but
            # board.design_settings.drc_exclusions; whole project files, no target
            files = e.get("files")
            if any(k in e for k in TARGETS) or not isinstance(files, list) or not files \
                    or any(not isinstance(x, str) or x.startswith("@") for x in files):
                err.append("%s: a project_copy entry names whole files (globs) and no target" % where)
            elif any(not x.replace("\\", "/").split("/")[-1].endswith(".kicad_pro") for x in files):
                # re-check N6: 1.11 names the project copies; such an entry names .kicad_pro files only
                err.append("%s: a project_copy entry names project files (*.kicad_pro) only (1.11)" % where)
        elif e.get("mode") == "renamed":
            # the final item 7 (Part 4 V13): a renamed key is named as a pair and compared as one unit under the old name
            po, pn = str(e.get("json", "")), str(e.get("new_json", ""))
            ok = all(re.fullmatch(r"(/[^/*\[\]]+)+", x) for x in (po, pn)) and po.rsplit("/", 1)[0] == pn.rsplit("/", 1)[0] \
                and po != pn and isinstance(e.get("files"), list) and e["files"] \
                and all(isinstance(x, str) and not x.startswith("@") for x in e["files"])
            if not ok or any(k in e for k in TARGETS if k != "json"):
                err.append("%s: a renamed pair names files and json / new_json, plain pointers to keys of one object "
                           "(2.2.6 item 7)" % where)
        else:
            _target(e, where, err, need=False)
            # the final item 7: an unpaired added or removed key may not be a count, a coordinate, a net or item name,
            # a rule value, an exit status, a failure kind or a verdict field (2.2.9) unless a yes/no check of the plan
            # fixes its value; the plan names that check, or says why the key is none of these (the checker confirms)
            if any(k in e for k in TARGETS) and e.get("mode") in ("added", "removed"):
                chk = e.get("check")
                if chk is not None:
                    if chk not in [c.get("name") for c in p["checks"] if isinstance(c, dict)]:
                        err.append("%s: check %r is not a check of the plan (2.2.6 item 7)" % (where, chk))
                elif not isinstance(e.get("not_2_2_9"), str) or not e["not_2_2_9"].strip():
                    err.append("%s: an unpaired %s key names a yes/no check that fixes its value (check) or says why it "
                               "is none of 2.2.9's classes (not_2_2_9) (2.2.6 item 7)" % (where, e.get("mode")))
    for i, c in enumerate(p["checks"]):
        if not c.get("name"):
            err.append("checks[%d]: needs a name" % i)
        _check(c, "checks[%d]" % i, err, arms, segs, boards)
    fnames = {}
    for i, f in enumerate(p["changed_functions"]):
        if not isinstance(f, dict) or not f.get("name") or not isinstance(f.get("crash_path"), bool):
            err.append("changed_functions[%d]: name and crash_path" % i)
        else:
            fnames[f["name"]] = f
    cov = set()
    for i, c in enumerate(p["coverage"]):
        where = "coverage[%d]" % i
        if c.get("function") not in fnames:
            err.append("%s: function is not in changed_functions" % where)
        if c.get("board") not in boards or c.get("arm") not in arms or c.get("segment") not in segs:
            err.append("%s: board, arm and segment of the plan" % where)
        elif arms[c["arm"]].get("code") != "new":
            err.append("%s: coverage names an arm on the new code (2.1.4; C7)" % where)
        _check(c.get("evidence") or {}, where + ".evidence", err, arms, segs, boards, need_arm=False)
        cov.add(c.get("function"))
    for n in fnames:
        if n not in cov:
            err.append("changed function %r has no board and arm whose run executes it (2.1.4)" % n)
    # the final 2.1.4 (Part 4 V14): every changed hunk is named with a board and an arm whose run executes a changed
    # line of it, shown by one extra traced run (Python: line tracing; Rust: a counter built for the test)
    hk = p["changed_hunks"]
    cpaths = [x.get("path") for x in p["changed_files"] if isinstance(x, dict)]
    if not isinstance(hk, list):
        err.append("changed_hunks: a list, one entry per changed hunk (2.1.4)")
        hk = []
    hunked = set()
    for i, h in enumerate(hk):
        w = "changed_hunks[%d]" % i
        if not isinstance(h, dict):
            err.append("%s: an object" % w)
            continue
        ln = h.get("lines")
        if h.get("file") not in cpaths:
            err.append("%s: file %r is not one of the plan's changed files" % (w, h.get("file")))
        if not (isinstance(ln, list) and len(ln) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in ln)
                and 1 <= ln[0] <= ln[1]):
            err.append("%s: lines [first, last], the hunk's lines in the new file" % w)
        if h.get("lang") not in ("python", "rust"):
            err.append("%s: lang python (line tracing) or rust (a counter built for the test)" % w)
        if h.get("board") not in boards or h.get("segment") not in segs or h.get("arm") not in arms:
            err.append("%s: board, segment and arm of the plan" % w)
        elif arms[h["arm"]].get("code") != "new" or arms[h["arm"]].get("forced"):
            err.append("%s: the arm is a new arm (the new code, no forced pattern; 2.1.4)" % w)
        elif segs[h["segment"]].get("skip"):
            err.append("%s: segment %r is skipped" % (w, h["segment"]))
        if not isinstance(h.get("if_not_run"), str) or not h["if_not_run"].strip():
            err.append("%s: if_not_run: how it is known where the hunk cannot run, should no run execute it (2.1.4)" % w)
        if h.get("lang") == "rust":
            _check(h.get("counter") or {}, w + ".counter", err, arms, segs, boards, need_arm=False)
        # q2bd (the coordinator 20:0x item 4): the hunk's changed new-side lines; a hunk counts as executed only when a
        # traced line is one of them. A fixture may leave them out (then every line of [first, last] counts)
        nl = h.get("new_lines")
        if nl is None:
            if not p.get("fixture"):
                err.append("%s: new_lines, the hunk's changed new-side lines (a hunk is executed only on one of them)" % w)
        elif not (isinstance(nl, list) and nl and all(isinstance(x, int) and not isinstance(x, bool) for x in nl)
                  and nl == sorted(set(nl)) and isinstance(ln, list) and len(ln) == 2
                  and all(ln[0] <= x <= ln[1] for x in nl)):
            err.append("%s: new_lines is a sorted list of line numbers inside lines [first, last]" % w)
        hunked.add(h.get("file"))
    if not p.get("fixture"):
        for c in cpaths:
            if str(c).endswith((".py", ".rs")) and c not in hunked:
                err.append("changed file %r names no changed hunk (2.1.4: every changed hunk with a traced run)" % c)
    # the final 2.3.5 and 2.4.4 (Part 4 V6, V9): earlier tests on overlapping changed functions
    et = p["earlier_tests"]
    if not isinstance(et, list):
        err.append("earlier_tests: a list (empty when no earlier test touched these functions)")
        et = []
    my_diff = diff_id(p["changed_files"]) if all(isinstance(x, dict) and {"path", "old_sha256", "new_sha256"} <= set(x)
                                                   for x in p["changed_files"]) else None
    for i, e in enumerate(et):
        w = "earlier_tests[%d]" % i
        if not isinstance(e, dict) or not e.get("test") or e.get("verdict") not in ("PASS", "FAIL", "VOID") \
                or e.get("platform") not in ("box", "pc") or not isinstance(e.get("functions"), list) \
                or not HEX64.match(str(e.get("plan_sha256", ""))) or not HEX64.match(str(e.get("changed_files_sha256", ""))):
            err.append("%s: test, plan_sha256, verdict PASS|FAIL|VOID, platform, functions, changed_files_sha256 "
                       "(2.3.5, 2.4.4)" % w)
            continue
        if not set(e["functions"]) & set(fnames):
            err.append("%s: its changed functions do not overlap this plan's; only an overlapping test is named (2.4.4)" % w)
        if my_diff and e["changed_files_sha256"] == my_diff:
            err.append("%s: the same diff is never tested again (2.4.4): %s read %s" % (w, e["test"], e["verdict"]))
        if e["verdict"] == "PASS":
            if not isinstance(e.get("runs"), str) or not e["runs"] or not isinstance(e.get("t0"), str) or not e["t0"]:
                err.append("%s: a PASS parent names its kept runs folder and its start time t0 (2.3.5)" % w)
        elif "units" in e:
            if not isinstance(e["units"], list) or not e["units"]:
                err.append("%s.units: the units the earlier test showed, each with what removes it (2.4.4)" % w)
            for j, u in enumerate(e["units"] if isinstance(e["units"], list) else []):
                if not isinstance(u, dict) or u.get("board") not in boards or u.get("segment") not in segs \
                        or not isinstance(u.get("unit"), str) or not u["unit"] \
                        or not SOURCE_RE.match(str(u.get("removed_by", ""))):
                    err.append("%s.units[%d]: board and segment of the plan, unit, removed_by (source lines)" % (w, j))
    for a in arms.values():
        for s in a.get("segments") or []:
            if s not in segs:
                err.append("arm %r: segment %r is not a segment of the plan" % (a["name"], s))
        if a["name"] in ("old", "new") and a.get("segments") is not None:
            err.append("arm %r runs in every segment; segments is for forced arms" % a["name"])
        fz = a.get("forced")
        if fz is None:
            continue
        if a.get("code") != "new":
            err.append("arm %r: a forced arm runs the new code with a test hook (2.5.5; C8)" % a["name"])
        if not isinstance(fz, dict) or not isinstance(fz.get("calls"), dict) or not isinstance(fz.get("code", []), list):
            err.append("arm %r: forced needs calls {step: [rc|pass]} and code [checks]" % a["name"])
            continue
        for stp, seq in fz["calls"].items():
            if not isinstance(seq, list) or not seq or not all(x == "pass" or (isinstance(x, int) and not isinstance(x, bool)) for x in seq):
                err.append("arm %r: forced calls[%r] is a list of exit codes and 'pass'" % (a["name"], stp))
        for j, c in enumerate(fz.get("code", [])):
            _check(c, "arm %r forced.code[%d]" % (a["name"], j), err, arms, segs, boards, need_arm=False)
        w = "arm %r forced" % a["name"]
        for j, ks in enumerate(fz.get("kicad_steps") or []):
            if not isinstance(ks, dict) or not str(ks.get("file", "")).startswith(("wd/", "jd/")) \
                    or not isinstance(ks.get("json"), str) or not ks.get("step") or ks.get("cause") not in HOOK_CAUSES:
                err.append("%s.kicad_steps[%d]: file wd/|jd/, json pointer, step, cause %s" % (w, j, HOOK_CAUSES))
        mk = fz.get("marker")
        if mk is not None and (not isinstance(mk, dict) or not mk.get("dir") or mk["dir"].split("/")[0] in ("boards", "judge")
                               or not mk.get("step") or not isinstance(mk.get("try"), int) or mk.get("cause") not in HOOK_CAUSES):
            err.append("%s.marker: dir (outside wd and jd), step, try, cause" % w)
        for j, pr in enumerate(fz.get("planted_records") or []):
            if not isinstance(pr, dict) or not str(pr.get("file", "")).startswith(("wd/", "jd/")) \
                    or not isinstance(pr.get("json"), str) or not isinstance(pr.get("match"), dict) or not pr["match"]:
                err.append("%s.planted_records[%d]: file, json pointer to a list, match {key: value}" % (w, j))
            elif not pr["match"].get("step") or not isinstance(pr["match"].get("try"), int) \
                    or isinstance(pr["match"].get("try"), bool) or pr["match"].get("cause") not in HOOK_CAUSES:
                # MERGED:486 (Part 6 F-02, R89): the match names the planted step, try and cause
                err.append("%s.planted_records[%d]: match names the planted step, try and cause %s" % (w, j, HOOK_CAUSES))
        env = a.get("env") or {}
        if "PCBR_TEST_KICAD_PLAN" in env:
            items = str(env["PCBR_TEST_KICAD_PLAN"]).split(",")
            t = items[0].split(":")
            if len(items) != 1 or len(t) != 3 or t[1] not in HOOK_CAUSES or t[2] != "1":
                err.append("%s: PCBR_TEST_KICAD_PLAN is one <step>:<cause>:1 (one failure, once)" % w)
            fo = str(env.get("PCBR_TEST_KICAD_FAIL", ""))
            if not fo.startswith("<RUN>/") or fo.split("/")[1] in ("boards", "judge", ""):
                err.append("%s: PCBR_TEST_KICAD_FAIL is a fresh folder in the run dir, outside wd and jd (<RUN>/<name>)" % w)
            ks0 = (fz.get("kicad_steps") or [{}])[0]
            if len(t) == 3 and (ks0.get("step") != t[0] or ks0.get("cause") != t[1]
                                or not mk or mk.get("step") != t[0] or mk.get("cause") != t[1]):
                err.append("%s: kicad_steps[0] and marker must name the planted step and cause %s:%s" % (w, t[0], t[1]))
            for j, pr in enumerate(fz.get("planted_records") or []):
                m = pr.get("match") if isinstance(pr, dict) else None
                if len(t) == 3 and isinstance(m, dict) and (m.get("step") != t[0] or m.get("cause") != t[1]
                                                            or (isinstance(mk, dict) and m.get("try") != mk.get("try"))):
                    err.append("%s: planted_records[%d] must name the planted step and cause %s:%s (and the marker's try)"
                               % (w, j, t[0], t[1]))
    v = p["kicad_cli_violations_rc"]
    if not isinstance(v, dict) or not isinstance(v.get("value"), int) or not v.get("source"):
        err.append("kicad_cli_violations_rc needs value and source (2.5.1)")
    for i, x in enumerate(p["planted"]):
        if not isinstance(x, dict) or x.get("kind") not in PLANTED or x.get("segment") not in segs or not x.get("file"):
            err.append("planted[%d]: segment, kind (%s) and file (2.4.5)" % (i, "/".join(PLANTED)))
        elif x["kind"] == "pcb_move_1nm" and x.get("record") not in COPPER_RECORDS:
            # Part 6 F-12 (MERGED:436 "one copper record moved 1 nm"; R87's "any if none" withdrawn)
            err.append("planted[%d]: pcb_move_1nm names a copper record (record: %s), not %r (2.4.5)" % (
                i, ", ".join(COPPER_RECORDS), x.get("record")))
    # q2bd item 6 (the director's 19:3x addendum and 20:1x (6); check 丙2): the 1.11 plan's by-design list is the named
    # list; outside 1.11 the round-3 kinds are refused (check 甲1)
    err += allow_111_errors(p)
    err += read_peak_errors(p)
    if err:
        raise PlanError("; ".join(err))


def read_peak_errors(p):
    """R151 (the checker's 甲6 (1); the director RULES_GAPS 11-19, the P row): P, driver.read_board_peak_bytes, the
    largest per-board peak memory of a read worker in bytes (from a measurement of the code that will run, scaled per
    board to its runs, with a floor; the k rule 64 GiB + k x 1.5 x P), is required by the 1.11 plan and by any plan with
    driver.read_workers > 0, and is a whole number >= 1 wherever it is given"""
    d = p.get("driver") if isinstance(p.get("driver"), dict) else {}
    rk = d.get("read_workers", 0)
    err = []
    if "read_board_peak_bytes" in d:
        v = d["read_board_peak_bytes"]
        if not (isinstance(v, int) and not isinstance(v, bool) and v >= 1):
            err.append("driver.read_board_peak_bytes: P, a whole number of bytes >= 1 (R151; R150's k rule)")
    elif is_111(p) or (isinstance(rk, int) and not isinstance(rk, bool) and rk > 0):
        err.append("driver.read_board_peak_bytes: P is required %s (R151; the director RULES_GAPS 11-19, the P row: "
                   "the k rule 64 GiB + k x 1.5 x P)" % ("by the 1.11 plan" if is_111(p) else
                                                         "with driver.read_workers %d > 0" % rk))
    return err


def struck_out(plan):
    """2.7.1 strikes a board from 2.1.3 (a) only (check Y6): a struck (board, segment) leaves the test only when line
    (a) alone puts the board in and it is not a target board. The driver and the comparator both use this."""
    by = {b["id"]: b for b in plan["boards"]}
    return {(s["board"], s["segment"]) for s in plan.get("struck") or []
            if list(by[s["board"]]["lines"]) == ["a"] and not by[s["board"]]["target"]}


def load(path):
    with open(path, "rb") as f:
        b = f.read()
    try:
        p = json.loads(b.decode("utf-8"))
    except ValueError as e:
        raise PlanError("the plan is not JSON: %s" % e)
    validate(p)
    return p, hashlib.sha256(b).hexdigest()


def package_of(path):
    """the PACKAGE.json of the code package (box/pack.py: written at the package root) that holds path, or None"""
    d = os.path.dirname(os.path.abspath(path)) if not os.path.isdir(path) else os.path.abspath(path)
    while True:
        p = os.path.join(d, "PACKAGE.json")
        if os.path.isfile(p):
            return p
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


PROOF_FORMAT = "q2-plan-proof/1"


def _git_id(kind, raw):
    """git's object id of an object of this kind and these bytes (sha1 of '<kind> <length>\\0' and the bytes)"""
    return hashlib.sha1(("%s %d\0" % (kind, len(raw))).encode("ascii") + raw).hexdigest()


def _tree_entries(raw):
    """a git tree object's entries: {name: (mode, object id)}; PlanError when the bytes are no tree"""
    out, i = {}, 0
    try:
        while i < len(raw):
            sp = raw.index(b" ", i)
            nul = raw.index(b"\0", sp)
            if nul + 21 > len(raw):
                raise ValueError("short entry")
            out[raw[sp + 1:nul].decode("utf-8")] = (raw[i:sp].decode("ascii"), raw[nul + 1:nul + 21].hex())
            i = nul + 21
    except ValueError as e:
        raise PlanError("plan proof: a tree object that is no git tree (%s)" % e)
    return out


def make_proof(path, git):
    """P2 check P14: on the PC (git), the proof that the plan's bytes are committed: HEAD's commit object and the tree
    objects from its root down to the plan's path, each with its object id. The plan must pass gate(git=...) first.
    -> {"format", "commit", "path", "objects": [{"type", "id", "raw_b64"}]}"""
    g = gate(path, git=git)
    d = os.path.dirname(os.path.abspath(path))
    top = subprocess.run([git, "-C", d, "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
    rel = os.path.relpath(os.path.abspath(path), top).replace(os.sep, "/")

    def raw(kind, oid):
        p = subprocess.run([git, "-C", d, "cat-file", kind, oid], capture_output=True)
        if p.returncode != 0:
            raise PlanError("git cat-file %s %s: %s" % (kind, oid, p.stderr.decode("utf-8", "replace").strip()))
        return p.stdout
    c = raw("commit", g["commit"])
    objs = [{"type": "commit", "id": g["commit"], "raw_b64": base64.b64encode(c).decode("ascii")}]
    cur = c.split(b"\n", 1)[0].split(b" ")[1].decode("ascii")
    for name in rel.split("/"):
        t = raw("tree", cur)
        objs.append({"type": "tree", "id": cur, "raw_b64": base64.b64encode(t).decode("ascii")})
        cur = _tree_entries(t)[name][1]
    proof = {"format": PROOF_FORMAT, "commit": g["commit"], "path": rel, "objects": objs}
    with open(path, "rb") as f:
        check_proof(f.read(), proof)
    return proof


def check_proof(b, proof):
    """P2 check P14 (2.0.1 'committed before the first run', where there is no git): the proof's first object is a
    commit whose bytes hash to its id; its tree, and each tree after it, hash to the id the object before names; each
    names the next part of the path (a folder, mode 40000; the last a file, mode 100644 or 100755), and the last id is
    the blob of these bytes, exactly. -> the commit id; PlanError otherwise"""
    if not isinstance(proof, dict) or proof.get("format") != PROOF_FORMAT:
        raise PlanError("plan proof: not a %s proof" % PROOF_FORMAT)
    parts = str(proof.get("path") or "").split("/")
    objs = proof.get("objects")
    if not parts[-1] or not isinstance(objs, list) or len(objs) != 1 + len(parts):
        raise PlanError("plan proof: a commit and one tree per part of the path %r are needed" % proof.get("path"))
    try:
        raws = [base64.b64decode(o["raw_b64"], validate=True) for o in objs]
    except (KeyError, TypeError, ValueError) as e:
        raise PlanError("plan proof: an object without its bytes (%r)" % (e,))
    c = objs[0]
    if c.get("type") != "commit" or c.get("id") != proof.get("commit") or _git_id("commit", raws[0]) != c.get("id"):
        raise PlanError("plan proof: the commit object's bytes do not hash to the commit %s" % proof.get("commit"))
    first = raws[0].split(b"\n", 1)[0].split(b" ")
    if len(first) != 2 or first[0] != b"tree":
        raise PlanError("plan proof: the commit object names no tree")
    want = first[1].decode("ascii", "replace")
    for i, name in enumerate(parts):
        o, r = objs[1 + i], raws[1 + i]
        if o.get("type") != "tree" or o.get("id") != want or _git_id("tree", r) != want:
            raise PlanError("plan proof: tree %d (%s) does not hash to the id %s the object before names" % (
                i + 1, "/".join(parts[:i]) or "the root", want))
        ent = _tree_entries(r).get(name)
        last = i == len(parts) - 1
        if ent is None or (last and ent[0] not in ("100644", "100755")) or (not last and ent[0] != "40000"):
            raise PlanError("plan proof: %s is not a %s in its tree" % ("/".join(parts[:i + 1]), "file" if last else "folder"))
        want = ent[1]
    if _git_id("blob", b) != want:
        raise PlanError("plan proof: the plan's bytes are not the blob %s committed at %s in %s" % (
            want, proof["path"], proof["commit"]))
    return proof["commit"]


def gate(path, expected_sha256=None, git=None, proof=None):
    """2.0.1: the driver starts only on a committed plan, unchanged. With `git` (the PC): the file is tracked, has no
    change against HEAD, and its bytes equal HEAD's blob. Without git (the box): a proof made on the PC (make_proof)
    whose objects chain from the commit to these bytes (check_proof; P2 check P14); expected_sha256, when given, must
    equal too. Returns {"sha256", "commit", "how"}."""
    with open(path, "rb") as f:
        b = f.read()
    s = hashlib.sha256(b).hexdigest()
    if expected_sha256 is not None and s != expected_sha256:
        raise PlanError("plan sha256 %s differs from the committed %s" % (s, expected_sha256))
    if git:
        d = os.path.dirname(os.path.abspath(path))
        top = subprocess.run([git, "-C", d, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        if top.returncode != 0:
            raise PlanError("plan is not in a git repository: %s" % top.stderr.strip())
        rel = os.path.relpath(os.path.abspath(path), top.stdout.strip()).replace(os.sep, "/")
        r = subprocess.run([git, "-C", d, "ls-files", "--error-unmatch", "--", rel], capture_output=True, text=True)
        if r.returncode != 0:
            raise PlanError("plan is not committed (not tracked): %s" % rel)
        r = subprocess.run([git, "-C", d, "status", "--porcelain", "--", rel], capture_output=True, text=True)
        if r.stdout.strip():
            raise PlanError("plan has changes not committed: %s" % r.stdout.strip())
        head = subprocess.run([git, "-C", d, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        blob = subprocess.run([git, "-C", d, "show", "HEAD:" + rel], capture_output=True)
        if blob.returncode != 0 or hashlib.sha256(blob.stdout).hexdigest() != s:
            raise PlanError("plan bytes differ from the committed blob at HEAD %s" % head)
        return {"sha256": s, "commit": head, "how": "git"}
    # P2 check P14: a sha256 given by hand names no commit; without git only the proof shows the plan committed
    if proof is None:
        raise PlanError("no git and no plan proof (q2drive.py plan-proof, made on the PC): the plan is not shown to be "
                        "committed (2.0.1; P2 check P14)")
    return {"sha256": s, "commit": check_proof(b, proof), "how": "proof", "proof_path": proof.get("path")}
