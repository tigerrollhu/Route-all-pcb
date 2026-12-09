"""q2cmp.py (judge repo tools/signoff_retry/q2): the Q2 comparator (SPEC.md sections 2-4; MERGED.md 2.2-2.5).

  python -I q2cmp.py read --plan <plan.json> --runs <runs dir> --out <reading.json> [--md <reading.md>]
      exit 0 PASS, 1 FAIL or VOID, 2 the plan is refused or the runs cannot be read
  python -I q2cmp.py canon --plan <plan.json> --run <run dir> --out <canon.json>
      the canonical form (every unit) of one run, stored with it for the checker (2.0.5)

It reads run folders only (SPEC.md section 2) and starts no process. Standard library only.
"""
import argparse
import collections
import copy
import fnmatch
import hashlib
import json
import os
import re
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import q2plan  # noqa: E402
from q2plan import esc, files_match, parse_path, parse_sel, sel_match  # noqa: E402

ABSENT = "<absent>"
IGN = "<IGN>"
# 2.2.6 item 2: the HH:MM:SS: prefix KiCad puts on its log lines, removed only at the start of a line (the start of the
# string or right after a newline): C1, the strictest reading (the P2 check; coordinator 11-16 22:18). The same text
# inside a line is compared
HMS_RE = re.compile(r"(?:^|(?<=\n))[0-2][0-9]:[0-5][0-9]:[0-5][0-9]: ")
HMS_RE_B = re.compile(rb"(?:^|(?<=\n))[0-2][0-9]:[0-5][0-9]:[0-5][0-9]: ")
LISTS = ("violations", "unconnected_items", "schematic_parity")
COPPER = ("segment", "via", "arc")
COUNT_KINDS = ("drc-count", "drc-track", "drc-entry", "pcb-rec")        # missing in a run that has the file = 0
LINE_KINDS = ("line", "lines-n", "stat")
# R157 (the director RULES_GAPS 11-20 01:2x (a), 01:3x): on a path whose per-file value is unsettled in the runs the shift
# line is read against, an element is a shift when every clean run of the arm shows a value that at most SHIFT_PRED runs
# of that set show (a DRC entry: its count, 0 included, each run's own; a line, STAT line or the line count: one same
# value, not absent). 0 (RULES_GAPS 11-20 03:0x): the director's (ii) "no run of the set shows it", flipped from (i)'s 1
# ("at most one") by his rule on the measured false-FAIL rate over 1.11's jittering lines (0.12 at 1, 0.025 at 0)
SHIFT_PRED = 0
RUN_KINDS = ("outcome", "calls-n", "call", "frozen", "handoff")
WIN_FAULT = 0xC0000000
# Q2's own fixed ignores (2.2.6 items 3 and 6): (file glob, selector)
BUILTIN_DROP = (("**/stages.json", parse_sel("/*/sig")), ("**/pipeline.json", parse_sel("/stages/*/sig")),
                ("**/pipeline.json", parse_sel("/code")))


def sha(b):
    return hashlib.sha256(b).hexdigest()


def dig(obj):
    return sha(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8"))


def jtext(v):
    return json.dumps(v, sort_keys=True, ensure_ascii=False)


def vstr(v):
    return v if isinstance(v, str) else json.dumps(v)


def jload(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


# ------------------------------------------------------------------------------------------------------------------
# Part 8 item 1 (the coordinator 11-17 18:5x; R115): the content store compressed. Every blob is <store>/<sha256>.gz,
# the gzip (level 6) of the bytes whose sha256 is its name: what is kept is unchanged (each distinct file once, under its
# sha256; 2.0.5), only how it is stored. A kept run dir holds its manifests (KEEP.json, CANON.json); its other files are
# read through KEEP.json from their blobs, gunzipped and checked against the sha256 and size KEEP.json names

GZ = ".gz"


class StoreError(ValueError):
    pass


def blob_path(store, h):
    return os.path.join(store, h + GZ)


def store_get(store, h, size=None):
    """the bytes of blob h, gunzipped and checked (sha256, and size when given); StoreError otherwise"""
    import gzip
    import zlib
    p = blob_path(store, h)
    try:
        with open(p, "rb") as f:
            b = gzip.decompress(f.read())
    except OSError as e:
        raise StoreError("blob %s: %s" % (p, e))
    except (EOFError, zlib.error, ValueError) as e:
        raise StoreError("the blob %s holds other bytes (not gzip: %s)" % (p, e))
    if sha(b) != h or (size is not None and len(b) != size):
        raise StoreError("the blob %s holds other bytes (sha256 %s, %d bytes)" % (p, sha(b), len(b)))
    return b


class Kept:
    """a kept dir's KEEP.json: the store it names (store_dir, relative to the dir) and its files by path; sha256, the
    sha256 of KEEP.json's bytes (Part 9 item 2: written once, it names every file of the run by its sha256)"""
    def __init__(self, d, K, sha256=None):
        self.dir = d
        self.sha256 = sha256
        self.store = os.path.normpath(os.path.join(d, *str(K["store_dir"]).split("/")))
        self.files = collections.OrderedDict((f["path"], f) for f in K.get("files") or [])

    def read(self, rel):
        e = self.files.get(rel)
        if e is None:
            raise FileNotFoundError("%s: no file %s in KEEP.json" % (self.dir, rel))
        return store_get(self.store, e["sha256"], e["size"])


def kept_of(d):
    """the dir's Kept when its KEEP.json names a store_dir (the compressed store), else None"""
    try:
        with open(os.path.join(d, "KEEP.json"), "rb") as f:
            b = f.read()
        K = json.loads(b.decode("utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(K, dict) and isinstance(K.get("store_dir"), str):
        return Kept(d, K, sha(b))
    return None


def path_str(path):
    return "".join("/" + esc(x) if t == "k" else "[%d]" % x for t, x in path)


# ------------------------------------------------------------------------------------------------------------------
# by-design function entries (director's ruling 11-16 on MERGED 1.11 against 2.2.6 item 7, option (b)): the old arm's
# copies of the named files go through Q1's function first; the arm read must be byte-equal to that

FUNCS = {}       # dig(entry) -> callable bytes -> bytes


def load_functions(plan, trees):
    """every function entry's file must exist in <trees>/<tree>/<file> with the plan's sha256; then it is imported
    (it only reads bytes). Refused (PlanError) otherwise."""
    import importlib.util
    for i, e in enumerate(plan["by_design"]):
        if e.get("mode") != "function":
            continue
        fn = e["function"]
        p = os.path.join(trees or "", fn["tree"], *fn["file"].split("/"))
        if not trees or not os.path.isfile(p):
            raise q2plan.PlanError("by_design function [%d]: no file %s" % (i, p))
        with open(p, "rb") as f:
            b = f.read()
        if sha(b) != fn["sha256"]:
            raise q2plan.PlanError("by_design function [%d]: %s has sha256 %s, the plan names %s" % (i, p, sha(b), fn["sha256"]))
        spec = importlib.util.spec_from_file_location("q2fn_%s" % sha(b)[:12], p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not callable(getattr(mod, fn["name"], None)):
            raise q2plan.PlanError("by_design function [%d]: %s has no function %s" % (i, p, fn["name"]))
        FUNCS[dig(e)] = getattr(mod, fn["name"])


def apply_function(e, b):
    out = FUNCS[dig(e)](b)
    if isinstance(out, (tuple, list)):          # kpro.project_text returns (bytes, number emptied)
        out = out[0]
    if not isinstance(out, (bytes, bytearray)):
        raise ValueError("by_design function %s returned %s, not bytes" % (e["function"]["name"], type(out).__name__))
    return bytes(out)


# ------------------------------------------------------------------------------------------------------------------
# path tokens (2.2.6 item 5)

class Tokens:
    def __init__(self, tok):
        pairs = set()
        for t, paths in (tok or {}).items():
            for p in paths or []:
                p = p.rstrip("/\\")
                if not p:
                    continue
                for v in {p, p.replace("\\", "/"), p.replace("/", "\\")}:
                    pairs.add((v, t))
        self.s = sorted(pairs, key=lambda x: (-len(x[0]), x[0]))
        bs = set()
        for v, t in self.s:
            bs.add((v.encode("utf-8"), t.encode("utf-8")))
            bs.add((v.replace("\\", "\\\\").encode("utf-8"), t.encode("utf-8")))   # JSON-escaped in raw bytes
        self.b = sorted(bs, key=lambda x: (-len(x[0]), x[0]))

    def str(self, x):
        for a, t in self.s:
            if a in x:
                x = x.replace(a, t)
        return x

    def bytes(self, x):
        for a, t in self.b:
            if a in x:
                x = x.replace(a, t)
        return x


def regex_out(rx, s, repl=IGN):
    """the capture groups of rx inside s become <IGN> (or repl)"""
    def rep(m):
        out, last = [], m.start()
        for g in range(1, (m.re.groups or 0) + 1):
            if m.start(g) < 0:
                continue
            out.append(s[last:m.start(g)])
            out.append(repl)
            last = m.end(g)
        out.append(s[last:m.end()])
        return "".join(out)
    return rx.sub(rep, s)


# ------------------------------------------------------------------------------------------------------------------
# the context of one reading: which keys are left out

REPORT = {}      # entry id -> {"removed": set of unit ids, "bools": n}: what each plan entry left out (check Y4)
_NOTES = threading.local()      # Part 9 item 2: this thread's open captures of note() calls (.caps), one per run's
                                # units being worked out


def note(eid, uid, n_bool=0):
    if eid is None:
        return
    for cap in getattr(_NOTES, "caps", ()):
        cap.append((eid, uid, n_bool))
    r = REPORT.setdefault(eid, {"removed": set(), "bools": 0})
    r["removed"].add(uid)
    r["bools"] += n_bool


def count_bools(x):
    if isinstance(x, bool):
        return 1
    if isinstance(x, dict):
        return sum(count_bools(v) for v in x.values())
    if isinstance(x, list):
        return sum(count_bools(v) for v in x)
    return 0


class Ctx:
    def __init__(self, plan, seg, extra=(), bare=False):
        """bare: no plan entry at all (Q2's own fixed items only), the raw content item 7's activation reads (C14)"""
        self.plan, self.seg = plan, seg
        self.viol_rc = plan["kicad_cli_violations_rc"]["value"]
        self.line_globs = ["**/*.pcbr", "**/*.routes"] + list(plan.get("line_record_globs") or [])
        # q2bd (1.11 round 3): the value_set / order / changed entries are no left-out key; read_line and units_of_file
        # read them (special); a bounded @calls entry leaves whole calls out (bounded), not text
        self.special = [] if bare else [e for e in extra if e.get("mode") in q2plan.BD_MODES_111]
        self.entries = [] if bare else [e for e in plan["ignore"]] + [e for e in extra
                                                                       if e.get("mode") not in q2plan.BD_MODES_111]
        self.bounded = [e for e in self.entries if "calls_per_board_run" in e]
        self.eid = {}
        for i, e in enumerate(plan["ignore"]):
            self.eid[id(e)] = "ignore[%d]" % i
        for e in extra:
            self.eid[id(e)] = "by_design[%d]" % next(i for i, x in enumerate(plan["by_design"]) if x is e)
        self.key = dig([id(plan), seg["name"], [dig(e) for e in extra], bare])
        self._extra, self._bare, self._ckey = list(extra), bare, None
        # R142 U1: {file: the uuid values every clean old run of the line holds} (read_line sets it, with_uuid_keep)
        self.uuid_keep = None
        self.steps = [(s["step"], s["prog"], re.compile(s.get("argv_regex", ""))) for s in seg.get("steps") or []]
        self.drc_boards = seg.get("drc_boards") or {}
        self._sel = {}

    def ckey(self):
        """Part 9 item 2: the context by content (the plan as JSON, the segment, the extra entries, bare), the same for
        every Ctx of one plan and segment; Ctx.key names the plan by id(), which a later plan can reuse. None (no
        cache) when the plan is not JSON"""
        if self._ckey is None:
            try:
                self._ckey = dig([dig(self.plan), self.seg["name"], [dig(e) for e in self._extra], self._bare])
            except (TypeError, ValueError):
                self._ckey = False
        return self._ckey or None

    def with_uuid_keep(self, keep):
        """R142 U1: a copy of this context whose .kicad_pcb uuid values outside keep[f] are masked (its keys by content)"""
        c = copy.copy(self)
        c.uuid_keep = keep
        kd = dig(sorted([f, sorted(v)] for f, v in keep.items()))
        c.key = dig([self.key, kd])
        base = self.ckey()
        c._ckey = dig([base, kd]) if base else False
        c._sel = {}
        return c

    def uuid_entry(self, f):
        """R142 U1: the id of the ignore entry naming the uuid value of f's .kicad_pcb records a fresh random id, or None"""
        for e in self.entries:
            if "pcb_uuid" in e and "mode" not in e and files_match(e["files"], f):
                return self.eid[id(e)]
        return None

    def _e(self, f, kind):
        return [e for e in self.entries if kind in e and files_match(e["files"], f)]

    def json_drop(self, f):
        """[(selector, entry id)]; Q2's own (2.2.6 items 3 and 6) have the id None"""
        out = [(s, None) for g, s in BUILTIN_DROP if q2plan.glob_match(g, f)]
        for e in self._e(f, "json"):
            if "regex" not in e and e.get("mode") != "renamed":
                out.append((parse_sel(e["json"]), self.eid[id(e)]))
        for e in self.entries:
            # the final 1.11 (Part 4 V15): a project copy is compared leaf by leaf and by key order, but the list
            if e.get("mode") == "project_copy" and files_match(e["files"], f):
                out.append((parse_sel(PROJECT_LIST), self.eid[id(e)]))
        return out

    def renames(self, f):
        """the final item 7 (Part 4 V13): [(old pointer, new pointer)] of the active renamed pairs naming f"""
        return [(e["json"], e["new_json"]) for e in self.entries if e.get("mode") == "renamed" and files_match(e["files"], f)]

    def json_regex(self, f):
        return [(parse_sel(e["json"]), re.compile(e["regex"]), self.eid[id(e)]) for e in self._e(f, "json") if "regex" in e]

    def stat_drop(self, f):
        return [(e["stat"], self.eid[id(e)]) for e in self._e(f, "stat") if "regex" not in e]

    def stat_regex(self, f):
        return [(e["stat"], re.compile(e["regex"]), self.eid[id(e)]) for e in self._e(f, "stat") if "regex" in e]

    def line_regex(self, f):
        return [(re.compile(e["line_regex"]), self.eid[id(e)]) for e in self._e(f, "line_regex")]

    def entry_keys(self, f):
        return [(e["drc_entry_key"], self.eid[id(e)]) for e in self._e(f, "drc_entry_key")]

    def comment_entries(self, f):
        """R143 乙13: the ids of the entries naming f whose drc_entry_keys names "comment" (beside "excluded")"""
        return set(self.eid[id(e)] for e in self._e(f, "drc_entry_key") if "comment" in (e.get("drc_entry_keys") or ()))

    def whole_drop(self, f):
        """by-design entries with no target: the whole file is left out (a function entry is not one)"""
        return any(e.get("mode") not in ("function", "project_copy", "renamed") and not any(k in e for k in q2plan.TARGETS)
                   and not e["files"][0].startswith("@") and files_match(e["files"], f) for e in self.entries)

    def func_for(self, f):
        """the active function entry naming f, or None (ruling 11-16 on 1.11, option (b))"""
        for e in self.entries:
            if e.get("mode") == "function" and files_match(e["files"], f):
                return e
        return None

    def calls_regex(self):
        """[(regex, replacement, entry id)]: an ignore entry's groups become <IGN>; a by-design entry's text is removed
        (the other arm has none of it, item 7)"""
        return [(re.compile(e["regex"]), "" if "mode" in e else IGN, self.eid[id(e)])
                for e in self.entries if e["files"] == ["@calls"] and "calls_per_board_run" not in e]

    def order_for(self, f):
        """q2bd item 3: [(JSON pointer, entry id)] of the active order-only entries naming f"""
        return [(p_, self.eid[id(e)]) for e in self.special if e["mode"] == "order" and files_match(e["files"], f)
                for p_ in e["pointers"]]

    def row_ref_for(self, f):
        """G1 (a) (the director RULES_GAPS 11-18 21:5x): [(row path, value-set path, value-set file, entry id)] of the
        active value_set entries whose row_ref names f: those row leaves are read with that value set, not here"""
        out = []
        for e in self.special:
            rr = e.get("row_ref") if e["mode"] == "value_set" else None
            if rr and rr["file"] == f:
                for rp, sp in rr["map"].items():
                    out.append((path_str(parse_sel(rp)), path_str(parse_sel(sp)), e["files"][0], self.eid[id(e)]))
        return out

    def changed_units(self, f):
        """fix round (check 乙2): the active changed entries' unit ids in f (read against the values they name; the
        file's whole digest leaves them out)"""
        return set("json|%s|%s" % (f, path_str(parse_sel(e["json"]))) for e in self.special
                   if e["mode"] == "changed" and e["files"][0] == f)

    def outcome_entries(self):
        return [(parse_sel(e["json"]), re.compile(e["regex"]) if "regex" in e else None, self.eid[id(e)])
                for e in self.entries if e["files"] == ["@outcome"]]

    def step_of(self, prog, argv):
        line = " ".join(argv)
        for st, pg, rx in self.steps:
            if pg == prog and rx.search(line):
                return st
        return "?"


# ------------------------------------------------------------------------------------------------------------------
# board files (2.2.3)

def sexpr_spans(text, start, end):
    """[(i, j)] spans of the parenthesised forms directly inside text[start:end]; None if unbalanced"""
    out, depth, i, s0, in_s = [], 0, start, None, False
    while i < end:
        c = text[i]
        if in_s:
            if c == "\\":
                i += 1
            elif c == '"':
                in_s = False
        elif c == '"':
            in_s = True
        elif c == "(":
            if depth == 0:
                s0 = i
            depth += 1
        elif c == ")":
            depth -= 1
            if depth < 0:
                return None
            if depth == 0:
                out.append((s0, i + 1))
        i += 1
    return None if depth or in_s else out


def form_parts(text):
    """'(head a b (c) (d))' -> (head text before the first child, [child texts])"""
    kids = sexpr_spans(text, 1, len(text) - 1)
    if kids is None:
        return None
    head = text[1:kids[0][0]] if kids else text[1:-1]
    return " ".join(head.split()), [text[a:b] for a, b in kids]


def parse_pcb(text, kid_multiset=None):
    """(root head, [(record head, canonical text)]) or None when the file does not parse as one root form.
    kid_multiset (R148, a list; a U1 masked file): a record (no copper record) whose direct children carry a masked uuid
    has its children read as a multiset (kids_multiset); each such record's name is appended to the list"""
    top = sexpr_spans(text, 0, len(text))
    if not top or len(top) != 1 or text[:top[0][0]].strip() or text[top[0][1]:].strip():
        return None
    r0, r1 = top[0]
    root = text[r0:r1]
    rk = sexpr_spans(root, 1, len(root) - 1)
    if rk is None:
        return None
    head = root[1:rk[0][0]] if rk else root[1:-1]          # the root head as written (check C2)
    recs = []
    for a, b in rk:
        k = root[a:b]
        kp = form_parts(k)
        if kp is None:
            return None
        h = kp[0]
        name = h.split(" ", 1)[0] if h else ""
        if name not in COPPER and kid_multiset is not None:
            k2 = kids_multiset(k)
            if k2 is not None:
                kid_multiset.append(name)
                k = k2
        recs.append((name, copper_canon(k) if name in COPPER else k))
    return head, recs


# R142 U1: a uuid token of a .kicad_pcb record, (uuid "<value>") as KiCad 8/9 write it or (uuid <value>) as 6/7 did
UUID_TOKEN = re.compile(r'(\(uuid[ \t\r\n]+"?)([0-9A-Fa-f-]+)("?[ \t\r\n]*\))')
UUID_MASK = "<RID>"


def uuid_values(text):
    """R142 U1: the uuid values of a .kicad_pcb text"""
    return set(m.group(2) for m in UUID_TOKEN.finditer(text))


def mask_uuids(text, keep, eid, uid):
    """R142 U1 (the director RULES_GAPS 11-19 00:4x (a), under 2.2.6 item 4 via 2.2.7): a uuid value that not every clean
    old run of the line holds (they differ among themselves on it) becomes <RID>; a value they all hold stays (2.2.3);
    the token, its place and every other token stay"""
    n = [0]

    def rep(m):
        if m.group(2) in keep:
            return m.group(0)
        n[0] += 1
        return m.group(1) + UUID_MASK + m.group(3)
    out = UUID_TOKEN.sub(rep, text)
    if n[0]:
        note(eid, uid)
    return out


# R148: a uuid token after mask_uuids, (uuid "<RID>") or (uuid <RID>)
MASKED_TOKEN = re.compile(r'\(uuid[ \t\r\n]+"?' + re.escape(UUID_MASK) + r'"?[ \t\r\n]*\)')


def kids_multiset(k):
    """R148 (the director RULES_GAPS 11-19 02:2x (2), real H14: KiCad 5 boards get fresh children's uuids on every load
    and those children come out in another order): a .kicad_pcb record whose direct children carry a masked uuid (the
    token anywhere inside a child, the record's own uuid child included) has its children read as a multiset: written in
    sorted order, each child's text whole (every token but the masked uuid value compared, each child's count compared);
    the record's head, the white space between children in its places and the text after the last child stay. None
    (the record as written, its child order strict) when no child carries a masked uuid, or when anything but white
    space stands between two children (a bare token keeps its place: strict)"""
    sp = sexpr_spans(k, 1, len(k) - 1)
    if not sp:
        return None
    kd = [k[a:b] for a, b in sp]
    if not any(MASKED_TOKEN.search(c) for c in kd):
        return None
    seps = [k[sp[i][1]:sp[i + 1][0]] for i in range(len(sp) - 1)]
    if any(s.strip() for s in seps):
        return None
    srt = sorted(kd)
    return k[:sp[0][0]] + srt[0] + "".join(s + c for s, c in zip(seps, srt[1:])) + k[sp[-1][1]:]


def copper_canon(k):
    """a segment, via or arc record as written, less its uuid child (with the white space before it); a segment with
    exactly one start and one end has their contents in sorted order (2.2.3; check C2: nothing else is normalised)"""
    spans = sexpr_spans(k, 1, len(k) - 1) or []
    kids = []
    for a, b in spans:
        c = k[a:b]
        kids.append((a, b, c[1:].split(None, 1)[0].rstrip(")") if len(c) > 1 else ""))
    out, last = [], 0
    starts = [x for x in kids if x[2] == "start"]
    ends = [x for x in kids if x[2] == "end"]
    swap = None
    if k[1:].split(None, 1)[0] == "segment" and len(starts) == 1 and len(ends) == 1:
        si = k[starts[0][0] + len("(start"):starts[0][1] - 1]
        ei = k[ends[0][0] + len("(end"):ends[0][1] - 1]
        key = lambda s: ([_num(x) for x in s.split()], s)   # noqa: E731
        if key(ei) < key(si):
            swap = {starts[0][0]: "(start" + ei + ")", ends[0][0]: "(end" + si + ")"}
    for a, b, n in kids:
        if n == "uuid":
            ws = a
            while ws > last and k[ws - 1] in " \t\r\n":
                ws -= 1
            out.append(k[last:ws])
            last = b
            continue
        if swap and a in swap:
            out.append(k[last:a])
            out.append(swap[a])
            last = b
    out.append(k[last:])
    return "".join(out)


def _num(x):
    try:
        return float(x)
    except ValueError:
        return float("inf")


def track_ids(text):
    """uuids of the top-level segment, arc and via records (the board's own tracks; evaluate.py:75)"""
    top = sexpr_spans(text, 0, len(text))
    if not top or len(top) != 1:
        return set()
    parts = form_parts(text[top[0][0]:top[0][1]])
    ids = set()
    for k in (parts[1] if parts else []):
        kp = form_parts(k)
        if not kp or kp[0].split(" ", 1)[0] not in COPPER:
            continue
        for c in kp[1]:
            cp = form_parts(c)
            if cp and cp[0].startswith("uuid "):
                ids.add(cp[0].split(" ", 1)[1].strip('"'))
    return ids


# ------------------------------------------------------------------------------------------------------------------
# one run

class Run:
    def __init__(self, d):
        self.dir = d
        self.kept = kept_of(d)          # Part 8 item 1: a kept run's files are read from the store
        self.info = self.jload_rel("RUN.json")
        if not isinstance(self.info, dict):
            raise ValueError("no RUN.json in %s" % d)
        self.arm, self.k = self.info["arm"], int(self.info["k"])
        self.name = "%s_%d" % (self.arm, self.k)
        self.start = self.info.get("start", 0)
        self.tok = Tokens(self.info.get("tokens"))
        self.files = {}
        for side in ("wd", "jd"):
            rel0 = "/".join(x for x in self.info["dirs"][side].replace("\\", "/").split("/") if x not in ("", "."))
            base = os.path.join(d, *rel0.split("/")) if rel0 else d
            for root, _, names in os.walk(base):
                for n in names:
                    p = os.path.join(root, n)
                    self.files[side + "/" + os.path.relpath(p, base).replace(os.sep, "/")] = p
            if self.kept:
                pre = rel0 + "/" if rel0 else ""
                for rel in self.kept.files:
                    if rel.startswith(pre):
                        self.files.setdefault(side + "/" + rel[len(pre):], os.path.join(d, *rel.split("/")))
        self.rec_bad = []               # P2 check P9: lines of the recorder's list that are not the recorder's own
        self.calls = self._calls()
        self.status = None
        self.crashes = []
        self._units = {}

    def rel(self, p):
        return os.path.relpath(p, self.dir).replace(os.sep, "/")

    def read(self, p):
        """Part 8 item 1: the bytes of the run's file at path p: the file itself while it is there, else its blob"""
        if os.path.isfile(p):
            with open(p, "rb") as f:
                return f.read()
        if self.kept is None:
            raise FileNotFoundError(p)
        return self.kept.read(self.rel(p))

    def exists(self, p):
        return os.path.isfile(p) or bool(self.kept and self.rel(p) in self.kept.files)

    def jload_path(self, p, default=None):
        try:
            return json.loads(self.read(p).decode("utf-8"))
        except (OSError, ValueError):
            return default

    def jload_rel(self, rel, default=None):
        return self.jload_path(os.path.join(self.dir, *rel.split("/")), default)

    def listdir_rel(self, rel):
        """the names in the run's folder rel (a '/' path): those there and those KEEP.json lists right under it"""
        base = os.path.join(self.dir, *rel.split("/"))
        names = set(os.listdir(base)) if os.path.isdir(base) else set()
        if self.kept:
            pre = rel.rstrip("/") + "/"
            names |= set(p[len(pre):].split("/")[0] for p in self.kept.files if p.startswith(pre))
        return sorted(names)

    def _calls(self):
        p = os.path.join(self.dir, "kicad_calls.jsonl")
        out, by = [], {}
        if not self.exists(p):
            return None
        # P2 check P9: every line whole JSON, every end after its start, one start and one end per id, the end's pid the
        # start's; anything else is listed in rec_bad (a set-up failure: the reader cannot tell the recorder's lines)
        import io
        with io.TextIOWrapper(io.BytesIO(self.read(p)), encoding="utf-8", errors="replace") as f:   # as open() reads
            for n, ln in enumerate(f, 1):
                if not ln.strip():
                    continue
                try:
                    e = json.loads(ln)
                except ValueError:
                    self.rec_bad.append("line %d is not whole JSON" % n)
                    continue
                if not isinstance(e, dict) or e.get("ev") not in ("start", "end") or not isinstance(e.get("id"), str):
                    self.rec_bad.append("line %d is no start or end line" % n)
                    continue
                if e["ev"] == "start":
                    if e["id"] in by or not isinstance(e.get("prog"), str):
                        self.rec_bad.append("line %d: a second start for %s, or no program" % (n, e["id"]))
                        continue
                    c = {"id": e["id"], "prog": e["prog"], "argv": list(e.get("argv") or []), "rc": None, "ended": False,
                         "report": None, "s": None, "pid": e.get("pid"), "job": e.get("job", "absent")}
                    out.append(c)
                    by[e["id"]] = c
                    continue
                c = by.get(e["id"])
                if c is None:
                    self.rec_bad.append("line %d: an end with no start (%s)" % (n, e["id"]))
                    continue
                if c["ended"]:
                    self.rec_bad.append("line %d: a second end for %s" % (n, e["id"]))
                    continue
                if e.get("pid") is None or e.get("pid") != c["pid"]:
                    self.rec_bad.append("line %d: the end's pid %r is not its start's %r (%s)" % (n, e.get("pid"), c["pid"], e["id"]))
                c.update(rc=e.get("rc"), ended=True, report=e.get("report"), s=e.get("s"), outside=e.get("outside"))
        return out

    def rel_of(self, path):
        """an absolute path under the run path (after tokens: '<RUN>/...') as wd/... or jd/..., else None"""
        if not path.startswith("<RUN>"):
            return None
        rest = path[len("<RUN>"):].lstrip("/\\").replace("\\", "/")
        for side in ("wd", "jd"):
            pre = self.info["dirs"][side].rstrip("/") + "/"
            if rest.startswith(pre):
                return side + "/" + rest[len(pre):]
        return None


def timeout_records(run, seg):
    """re-check Y7: the code's own records of attempts that its own time limit ended, as a count per plan step, from
    the segment's timeout_records. Form steps: kicad_step records {step, tries: [{timeout: true}, ...]} at file/json,
    one per timed-out try. Form failure: the failure's step and kind at file (@run: RUN.json), one when the kind is the
    plan's timeout_kind. RUN.json's driver fields (driver_killed, and timed_out of the first driver draft) are not
    read here: the driver's wall limit is never our code's time limit."""
    avail = collections.Counter()
    for t in seg.get("timeout_records") or []:
        doc = run.info if t["file"] == "@run" else check_doc(run, t["file"])
        if doc is None:
            continue
        if t["form"] == "steps":
            try:
                recs = pointer(doc, t["json"])
            except (KeyError, IndexError, TypeError):
                continue
            for r in recs if isinstance(recs, list) else []:
                if isinstance(r, dict) and isinstance(r.get("step"), str):
                    avail[r["step"]] += sum(1 for a in r.get("tries") or [] if isinstance(a, dict) and a.get("timeout") is True)
        else:
            try:
                st, kd = pointer(doc, t["step"]), pointer(doc, t["kind"])
            except (KeyError, IndexError, TypeError):
                continue
            if isinstance(st, str) and kd == t["timeout_kind"]:
                avail[st] += 1
    return avail


def timeout_cover(run, seg, steps):
    """re-check Y7, per call: the indexes of the recorded processes (starts with no end, or a signal passed on from
    outside the recorder) that a timed-out attempt of the same plan step covers; each record covers one process, in
    the list's order"""
    avail = timeout_records(run, seg)
    cov = set()
    for i, c in enumerate(run.calls or []):
        if (not c["ended"] or c.get("outside")) and steps[i] is not None and avail[steps[i]] > 0:
            avail[steps[i]] -= 1
            cov.add(i)
    return cov


def crash_of(c, viol_rc, timeout_ok=False, killed=False):
    """2.5.1: the crash status of one recorded process, or None when it is not a crash. A start with no end, or a
    signal passed on from outside the recorder, is our own time limit only when the code's own records show a
    timed-out attempt of that step for it (timeout_ok, per call: re-check Y7); else it is an unknown end, read as a
    crash (2.5.1: a signal our code did not send). In a run the driver's wall limit ended (killed), a start with no
    end is a process that kill ended: a crash of kind driver_killed (P2 check P1)"""
    if not c["ended"] or c.get("outside"):
        if timeout_ok:
            return None
        if not c["ended"] and killed:
            return "driver_killed"
        return ("outside:%s" % c["outside"]) if c["ended"] else "no_end"
    rc = c["rc"]
    if not isinstance(rc, int):
        return "rc=%r" % (rc,)
    if rc < 0 or rc >= WIN_FAULT or rc == 75:
        return "rc=%d" % rc
    if c["prog"] == "kicad-cli":
        # the pass rule: exit 0 or the violations code with a readable report this attempt wrote. P2 check P17 (C5;
        # RULES_GAPS 11-16 18:18): a call that names no report (no -o) fails it; P2 check P10: a report as it was before
        # the call (stale) is none this attempt wrote
        rep = c.get("report")
        st = rep.get("state") if isinstance(rep, dict) else "no_output_arg"
        if rc not in (0, viol_rc):
            return "rc=%d" % rc + (",report=%s" % st if st not in (None, "readable") else "")
        if st != "readable":
            return "rc=%d,report=%s" % (rc, st)
    return None


def call_status(c):
    if c["ended"] and c.get("outside"):
        return "killed_outside:%s" % c["outside"]     # a signal sent to the recorder, passed on (q2rec.py)
    return c["rc"] if c["ended"] else "killed_outside"


def kept_calls(run):
    """the recorder's list less the planted attempts (R26): the list the call units and 2.3.4's condition 4 number"""
    pl = getattr(run, "planted", set())
    return [c for i, c in enumerate(run.calls or []) if i not in pl]


def classify(run, ctx, arm_cfg):
    """status clean | crash_touched | not_counted | driver_killed (2.5.3, 2.5.5; R37); run.crashes =
    [(kind, call)] outside the plant"""
    run.crashes = []
    run.leave_out = []
    run.planted_bad = []
    run.planted = set()
    killed = run.info.get("driver_killed") is True
    if killed and run.arm == "old":
        # R37, its strict half (re-check Y7): a run of the old arm that the driver's own wall limit ended enters no old
        # set and shows no crash kind, so it never widens what the new arm is read against; replaced like a
        # crash-touched run, counted toward the cap
        run.status = "driver_killed"
        return
    # R37 (P2 check P1, 甲): on every other arm the run is read like any run (2.5.2: only a crash takes a run out of the
    # reading). A KiCad process the kill ended is a crash (crash_of, kind driver_killed); with none, the run stays in
    # the reading and its failed outcome is compared
    if run.calls is None:
        run.status = "no_record"
        return
    steps = [ctx.step_of(c["prog"], [run.tok.str(a) for a in c["argv"]]) for c in run.calls]
    cover = timeout_cover(run, ctx.seg, steps)
    tmo_of = lambda i: i in cover    # noqa: E731
    forced = (arm_cfg or {}).get("forced")
    planted = set()
    pattern_ok = True
    if forced:
        for st, seq in forced["calls"].items():
            idx = [i for i, s in enumerate(steps) if s == st]
            if len(idx) != len(seq):
                pattern_ok = False
                continue
            for i, want in zip(idx, seq):
                c = run.calls[i]
                if want == "pass":
                    # check C6: KiCad's Python passes with 0 only; kicad-cli with 0 or 'violations found' and a report
                    ok_rc = (0, ctx.viol_rc) if c["prog"] == "kicad-cli" else (0,)
                    if crash_of(c, ctx.viol_rc, tmo_of(i), killed) is not None or call_status(c) not in ok_rc:
                        pattern_ok = False
                elif c["ended"] and c["rc"] == want:
                    planted.add(i)
                else:
                    pattern_ok = False
        for chk in forced.get("code") or []:
            if not eval_check(run, chk):
                pattern_ok = False
        for ks in forced.get("kicad_steps") or []:
            if not steps_pattern(run, ks):
                pattern_ok = False
        if forced.get("marker") and not marker_pattern(run, forced["marker"]):
            pattern_ok = False
        # R28, confirmed by the director 11-16 (basis 2.5.5): each planted record must match exactly one element, and is
        # then left out. One too many, one too few or other content is not a reason to replace the run: the run counts
        # on its attempts, and the mismatch FAILs the forced line (read like a false check, R29).
        run.leave_out = []
        for pr in forced.get("planted_records") or []:
            hit, n = planted_record(run, pr, forced.get("planted_records"))
            if hit is None:
                run.planted_bad.append({"file": pr["file"], "json": pr["json"], "match": pr["match"], "matched": n})
            else:
                run.leave_out.append(hit)
        if not pattern_ok:
            run.leave_out = []
            run.planted_bad = []
    for i, c in enumerate(run.calls):
        if i in planted:
            continue
        cs = crash_of(c, ctx.viol_rc, tmo_of(i), killed)
        if cs is not None:
            run.crashes.append(("%s|%s|%s" % (c["prog"], steps[i], cs), c, steps[i]))
    run.planted = planted if pattern_ok else set()   # the planted attempts: read by the pattern, not as list units (R26)
    if run.crashes:
        run.status = "crash_touched"
    elif forced and not pattern_ok:
        run.status = "not_counted"
    else:
        run.status = "clean"


def steps_pattern(run, ks):
    """the crash retry's own records (kicad_step.py, JUDGE_MERGED 2.6): in the step-record list at ks.json of ks.file,
    the first record of step ks.step (and ks.where, if given) has exactly two attempts, try 1 with the planted cause and
    try 2 passing (cause null), and no other attempt of any record failed (2.5.5: exactly the pattern)"""
    doc = check_doc(run, ks["file"])
    try:
        recs = pointer(doc, ks["json"]) if doc is not None else None
    except KeyError:
        return False
    if not isinstance(recs, list):
        return False
    first = None
    for i, r in enumerate(recs):
        if isinstance(r, dict) and r.get("step") == ks["step"] and ("where" not in ks or r.get("where") == ks["where"]):
            first = i
            break
    if first is None:
        return False
    t = recs[first].get("tries")
    if not (isinstance(t, list) and len(t) == 2 and isinstance(t[0], dict) and isinstance(t[1], dict)
            and t[0].get("try") == 1 and t[0].get("cause") == ks["cause"]
            and t[1].get("try") == 2 and t[1].get("cause") is None):
        return False
    for i, r in enumerate(recs):
        for j, a in enumerate((r or {}).get("tries") or []):
            if (i, j) != (first, 0) and isinstance(a, dict) and a.get("cause") is not None:
                return False
    return True


def marker_pattern(run, mk):
    """the hook's marker folder (outside wd and jd) holds exactly <step>.try<try>, with that step, try and cause"""
    names = run.listdir_rel(mk["dir"])          # Part 8: the run's own files, there or in the store
    want = "%s.try%d" % (mk["step"], mk["try"])
    if names != [want]:
        return False
    m = run.jload_rel(mk["dir"].rstrip("/") + "/" + want) or {}
    return m.get("step") == mk["step"] and m.get("try") == mk["try"] and m.get("cause") == mk["cause"]


def _el_try(lst, i, step):
    """an element's try (R89): its "try" key, else its place among the list's elements of that step (1-based):
    pipeline.json's log entries carry no try (pipeline.py _run; kicad_step.py's copy of them)"""
    e = lst[i]
    if "try" in e:
        return e["try"]
    return 1 + sum(1 for x in lst[:i] if isinstance(x, dict) and x.get("step") == step)


def _el_cause(e):
    """an element's cause (R89): its "cause" key; else the stand-in's cause argument (kicad_step.plan_cmd's command
    <python> -c <code> <cause> <reports>); else what its rc gives as kicad_step's attempt record reads it (a signal or a
    Windows fault: signal; another non-zero rc: exit); else None"""
    if "cause" in e:
        return e["cause"]
    cmd = e.get("cmd")
    if isinstance(cmd, list) and len(cmd) > 3 and cmd[1] == "-c":
        return cmd[3]
    rc = e.get("rc")
    if isinstance(rc, int) and not isinstance(rc, bool) and rc != 0:
        return "signal" if rc < 0 or rc >= WIN_FAULT else "exit"
    return None


def _el_matches(lst, i, m, with_try=True):
    e = lst[i]
    if not isinstance(e, dict):
        return False
    for k, v in m.items():
        if k == "try":
            if with_try and _el_try(lst, i, m.get("step")) != v:
                return False
        elif k == "cause":
            if _el_cause(e) != v:
                return False
        elif e.get(k) != v:
            return False
    return True


def planted_record(run, pr, prs=()):
    """the one element of the list at pr.json in pr.file that is the planted attempt's own record (R28, R89). The match
    names the planted step, try and cause (MERGED:486) and may name more keys; an element matches when its "step" and
    every other key are the match's, its try (_el_try) is the match's try and its cause (_el_cause) the match's cause.
    Exactly one element must match, and no other element may match all but the try (one extra planted record) unless
    another planted record of the same list names it. Returns ((file, pointer, index) or None, number matched: the
    elements that match all but the try, the named one included)."""
    doc = check_doc(run, pr["file"])
    try:
        lst = pointer(doc, pr["json"]) if doc is not None else None
    except KeyError:
        return None, 0
    if not isinstance(lst, list):
        return None, 0
    hits = [i for i in range(len(lst)) if _el_matches(lst, i, pr["match"])]
    named = set()
    for o in prs or ():
        if o is not pr and o.get("file") == pr["file"] and o.get("json") == pr["json"]:
            named.update(i for i in range(len(lst)) if _el_matches(lst, i, o["match"]))
    like = set(i for i in range(len(lst)) if _el_matches(lst, i, pr["match"], with_try=False)) - named
    n = len(like | set(hits))
    return ((pr["file"], pr["json"], hits[0]) if len(hits) == 1 and like <= set(hits) else None), n


def leave_out(run, f, doc):
    """a forced run's planted records out of a parsed file, before its units (R28)"""
    outs = [(p, i) for ff, p, i in getattr(run, "leave_out", []) if ff == f]
    if not outs:
        return doc
    import copy
    doc = copy.deepcopy(doc)
    for p, i in sorted(outs, key=lambda x: -x[1]):
        lst = pointer(doc, p)
        del lst[i]
    return doc


# ------------------------------------------------------------------------------------------------------------------
# checks (yes/no checks of the plan, forced code patterns, coverage evidence)

def pointer(doc, ptr):
    cur = doc
    for raw in [x for x in ptr.split("/")[1:]] if ptr else []:
        k = q2plan.unesc(raw)
        if isinstance(cur, dict) and k in cur:
            cur = cur[k]
        elif isinstance(cur, list) and k.isdigit() and int(k) < len(cur):
            cur = cur[int(k)]
        else:
            raise KeyError(ptr)
    return cur


def check_doc(run, f):
    if f == "@run":
        return run.info
    if f == "@calls":
        by = collections.OrderedDict()
        steps = run._steps if hasattr(run, "_steps") else None
        for i, c in enumerate(run.calls or []):
            st = steps[i] if steps else "?"
            by.setdefault(st, []).append(c["rc"] if c["ended"] else None)
        return {"n": len(run.calls or []), "by_step": by}
    p = run.files.get(f)
    return run.jload_path(p) if p else None


def _drop_pointer(doc, ptr):
    """doc with the member at the RFC 6901 pointer ptr removed, when it is there (the rest unchanged)"""
    parts = [p.replace("~1", "/").replace("~0", "~") for p in ptr.split("/")[1:]]
    cur = doc
    for p in parts[:-1]:
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        elif isinstance(cur, list) and p.isdigit() and int(p) < len(cur):
            cur = cur[int(p)]
        else:
            return doc
    last = parts[-1] if parts else None
    if isinstance(cur, dict) and last in cur:
        del cur[last]
    elif isinstance(cur, list) and last is not None and last.isdigit() and int(last) < len(cur):
        del cur[int(last)]
    return doc


def eval_check(run, c):
    if c["op"] == "sha256":
        # the final 1.11 (Part 4 V15): the file's raw bytes, by sha256
        p = run.files.get(c["file"])
        if p is None:
            return False
        return sha(run.read(p)) == c["value"]
    if c["op"] == "json_except":
        # Part 6 F-03 (MERGED:145): the file parsed equals the expected JSON with the pointers of except left out of
        # both; compared as canonical JSON text, so true and 1, or 1 and 1.0, are not equal
        import copy
        doc = check_doc(run, c["file"])
        if doc is None:
            return False
        a, b = copy.deepcopy(doc), copy.deepcopy(c["value"])
        for ptr in c.get("except") or []:
            a, b = _drop_pointer(a, ptr), _drop_pointer(b, ptr)
        return jtext(a) == jtext(b)
    doc = check_doc(run, c["file"])
    try:
        v = pointer(doc, c["json"]) if doc is not None else None
        have = doc is not None
    except KeyError:
        have = False
        v = None
    op = c["op"]
    if op == "absent":
        return not have
    if op == "present":
        return have
    if not have:
        return False
    if op == "eq":
        return v == c["value"]
    if op == "ne":
        return v != c["value"]
    return v in c["value"]


# ------------------------------------------------------------------------------------------------------------------
# units of one run (SPEC.md section 3)

def file_kind(f, ctx):
    if files_match(ctx.line_globs, f):
        return "lines"
    if f.endswith(".kicad_pcb"):
        return "pcb"
    if f.endswith((".json", ".kicad_pro", ".kicad_prl")):
        return "json"
    # re-check C3: a .jsonl is none of 2.2.2's named kinds, so it is "any other file": raw bytes after the plan's
    # entries (line_regex); R1's per-line JSON reading is withdrawn
    return "raw"


def is_drc(d):
    return isinstance(d, dict) and (("drc" in str(d.get("$schema", "")))
                                    or ("violations" in d and "unconnected_items" in d and "source" in d))


def strip_uuid(x):
    if isinstance(x, dict):
        return {k: strip_uuid(v) for k, v in x.items() if k != "uuid"}
    if isinstance(x, list):
        return [strip_uuid(v) for v in x]
    return x


class FileUnits:
    """units of one file in one run: .u {id: value}; .kind; .members {digest: text}; .entries (DRC) {digest: n}"""

    def __init__(self):
        self.u = collections.OrderedDict()
        self.kind = None
        self.members = {}
        self.etype = {}         # R143: a DRC entry member's rule type (its "type"), {digest: type}
        self.entries = None
        self.row = None
        self.rref = None        # G1 (a): {row unit id: value} of the leaves a value_set entry's row_ref reads
        self.drc_hc = None
        self.setup = []
        self.kid_ms = None      # R148: the records whose children were read as a multiset (U1 masked .kicad_pcb), count


def _str_leaf(run, s, regs, path, f, uid=None):
    s = run.tok.str(s)
    s = HMS_RE.sub("<HMS>: ", s)
    for sel, rx, eid in regs:
        if any(sel_match(sel, path[:n]) for n in range(len(path) + 1)):
            s2 = regex_out(rx, s)
            if s2 != s:
                note(eid, uid)
            s = s2
    return s


def _num_leaf(x, regs, path, uid):
    """R140: a number leaf's JSON text after the json+regex entries whose selector covers it"""
    s = jtext(x)
    for sel, rx, eid in regs:
        if any(sel_match(sel, path[:n]) for n in range(len(path) + 1)):
            s2 = regex_out(rx, s)
            if s2 != s:
                note(eid, uid)
            s = s2
    return s


def json_walk(run, ctx, f, doc, idp, prefix, fu, order, rowl, root_path=()):
    drops = ctx.json_drop(f)
    regs = ctx.json_regex(f)

    def walk(x, path):
        if path:
            hit = [eid for s, eid in drops if sel_match(s, path)]
            if hit:
                for eid in hit:
                    note(eid, "%s|%s|%s" % (idp, f, prefix + path_str(path)), count_bools(x))
                return
        if isinstance(x, dict):
            if not x:
                leaf("{}", path, None)
            for k, v in x.items():
                walk(v, path + [("k", k)])
        elif isinstance(x, list):
            if not x:
                leaf("[]", path, None)
            for i, v in enumerate(x):
                walk(v, path + [("i", i)])
        else:
            if isinstance(x, str):
                v = jtext(_str_leaf(run, x, regs, path, f, "%s|%s|%s" % (idp, f, prefix + path_str(path))))
            elif isinstance(x, (int, float)) and not isinstance(x, bool) and regs:
                # R140 (the coordinator 11-19 00:4x (1) B): a json+regex entry reads a number leaf's JSON text too; the
                # leaf stays a unit (its presence compared), unquoted (a number's value never equals a string's), its
                # groups out. Changed, it leaves the row's numbers (as a dropped leaf does). Null and bools are not read
                t = _num_leaf(x, regs, path, "%s|%s|%s" % (idp, f, prefix + path_str(path)))
                if t != jtext(x):
                    leaf(t, path, None)
                    return
                v = t
            else:
                v = jtext(x)
            leaf(v, path, x)

    def leaf(v, path, raw):
        ps = prefix + path_str(path)
        fu.u["%s|%s|%s" % (idp, f, ps)] = v
        order.append(ps)
        if rowl is not None and (isinstance(raw, bool) or isinstance(raw, (int, float))):
            rowl.append([ps, raw])
    walk(doc, list(root_path))


PROJECT_LIST = "/board/design_settings/drc_exclusions"


def rename_keys(doc, pairs):
    """the final item 7 (Part 4 V13): a renamed key (new pointer) is put back under its old name, in its place, so the
    pair is compared as one unit under the old name; nothing happens where the new key is absent or the old present"""
    for old, new in pairs:
        po, pn = old.split("/")[1:], new.split("/")[1:]
        obj = doc
        for k in po[:-1]:
            if isinstance(obj, dict) and k in obj:
                obj = obj[k]
            elif isinstance(obj, list) and k.isdigit() and int(k) < len(obj):
                obj = obj[int(k)]
            else:
                obj = None
                break
        if isinstance(obj, dict) and pn[-1] in obj and po[-1] not in obj:
            items = list(obj.items())
            obj.clear()
            for k, v in items:
                obj[po[-1] if k == pn[-1] else k] = v
    return doc


def _ptr_get(doc, ptr):
    """the node at a plain JSON pointer, or None"""
    obj = doc
    for k in ptr.split("/")[1:]:
        k = q2plan.unesc(k)
        if isinstance(obj, dict) and k in obj:
            obj = obj[k]
        elif isinstance(obj, list) and k.isdigit() and int(k) < len(obj):
            obj = obj[int(k)]
        else:
            return None
    return obj


def _rec_in(rec, match, steps):
    """q2bd item 1: a step record of one of the steps (its step at the match pointer)"""
    v = _ptr_get(rec, match) if isinstance(rec, (dict, list)) else None
    return isinstance(v, str) and v in steps


def count_records(run, r, steps):
    """q2bd item 1: how many step records of the steps the run's file holds (a list at r.json, or a .jsonl's lines)"""
    f, match = r["file"], r.get("match", "/step")
    if f not in run.files:
        return 0
    b = run.read(run.files[f])
    if r.get("json"):
        try:
            lst = _ptr_get(json.loads(b.decode("utf-8")), r["json"])
        except ValueError:
            return 0
        return sum(1 for x in lst if _rec_in(x, match, steps)) if isinstance(lst, list) else 0
    n = 0
    for ln in b.decode("utf-8", "surrogateescape").split("\n"):
        try:
            x = json.loads(ln)
        except ValueError:
            continue
        n += _rec_in(x, match, steps)
    return n


def _drop_raw_records(b, drops, f):
    """q2bd item 1: a .jsonl's lines that are the bounded calls' records, left out"""
    rec = [(m_, st, eid) for js, m_, st, eid in drops or [] if not js]
    if not rec:
        return b
    out, gone = [], set()
    for ln in b.split(b"\n"):
        try:
            x = json.loads(ln.decode("utf-8", "surrogateescape"))
        except ValueError:
            x = None
        hit = [eid for m_, st, eid in rec if _rec_in(x, m_, st)]
        if hit:
            gone.update(hit)
            continue
        out.append(ln)
    for eid in gone:
        note(eid, "records|%s" % f)
    return b"\n".join(out)


def _drop_doc_records(doc, drops, f):
    for js, m_, st, eid in drops or []:
        if not js:
            continue
        lst = _ptr_get(doc, js)
        if isinstance(lst, list):
            keep = [x for x in lst if not _rec_in(x, m_, st)]
            if len(keep) != len(lst):
                note(eid, "records|%s|%s" % (f, js))
            lst[:] = keep
    return doc


def _order_doc(doc, ctx, f):
    """q2bd item 3 (order-only): the keys of the objects under the entries' pointers in one order (sorted), so their key
    order is not compared; every value under them still is"""
    for p_, eid in ctx.order_for(f):
        obj = _ptr_get(doc, p_)
        if isinstance(obj, dict):
            items = sorted(obj.items(), key=lambda kv: kv[0])
            if [k for k, _ in items] != list(obj):
                note(eid, "json-order|%s|%s" % (f, p_))
            obj.clear()
            obj.update(items)
    return doc


def units_of_file(run, ctx, f, is_row, drops=None):
    fu = FileUnits()
    b = run.read(run.files[f])
    kind = file_kind(f, ctx)
    fe = ctx.func_for(f)
    if fe is not None:
        # ruling 11-16 (1.11, option (b)): byte-equal to the old arm's copy through Q1's function; no other reduction
        if run.arm == "old":
            b = apply_function(fe, b)
        kind = "raw"
    fu.kind = kind
    if kind in ("json", "jsonl"):
        docs = None
        try:
            text = b.decode("utf-8")
            if kind == "json":
                docs = [_order_doc(_drop_doc_records(rename_keys(leave_out(run, f, json.loads(text)), ctx.renames(f)),
                                                     drops, f), ctx, f)]
            else:
                parts = text.split("\n")
                if parts and parts[-1] == "":
                    parts = parts[:-1]          # the file's final newline
                docs = [json.loads(x) for x in parts]
        except ValueError:                      # not JSON (e.g. a stand-in's "partial"): the whole file, raw
            kind = fu.kind = "raw"
            docs = None
        if docs is not None and kind == "json" and is_drc(docs[0]):
            fu.kind = "drc"
            drc_units(run, ctx, f, docs[0], fu)
            return fu
        if docs is not None:
            order = []
            rowl = [] if is_row else None
            for n, d in enumerate(docs, 1):
                json_walk(run, ctx, f, d, "json", "#%d" % n if kind == "jsonl" else "", fu, order, rowl)
            rr = ctx.row_ref_for(f) if kind == "json" else []
            if rr:
                # G1 (a): the row's ref_* leaves (and their key order, and their part of the row composite) are read
                # with the value set they copy (read_line), not against this line's old rows
                def _under(ps):
                    return next((x for x in rr if ps == x[0] or ps.startswith((x[0] + "/", x[0] + "["))), None)
                fu.rref = collections.OrderedDict()
                for k in [k for k in fu.u if k.startswith("json|")]:
                    x = _under(k.split("|", 2)[2])
                    if x is not None:
                        fu.rref[k] = fu.u.pop(k)
                        note(x[3], k)
                # round 2 (check 乙9): the key-order unit keeps each row pointer's own place (its name, once, where its
                # first leaf stood); only the order inside it leaves with its leaves
                o2, seen_ = [], set()
                for o in order:
                    x = _under(o)
                    if x is None:
                        o2.append(o)
                    elif x[0] not in seen_:
                        seen_.add(x[0])
                        o2.append(x[0])
                order[:] = o2
                if rowl is not None:
                    rowl[:] = [x for x in rowl if _under(x[0]) is None]
            fu.u["json-order|%s" % f] = jtext(order)
            if kind == "jsonl":
                fu.u["jsonl-n|%s" % f] = len(docs)
            if rowl is not None:
                fu.row = jtext(sorted(rowl))
            return fu
    if kind == "pcb":
        try:
            text = run.tok.str(b.decode("utf-8"))
            ue = ctx.uuid_entry(f)
            kms = None
            if ue is not None and ctx.uuid_keep is not None and f in ctx.uuid_keep:
                text = mask_uuids(text, ctx.uuid_keep[f], ue, "pcb-uuid|%s" % f)
                kms = []        # R148: the children of a record holding a masked uuid read as a multiset
            parsed = parse_pcb(text, kms)
        except UnicodeDecodeError:
            parsed = None
        if parsed is not None:
            head, recs = parsed
            if kms is not None:
                fu.kid_ms = len(kms)
            fu.u["pcb-root|%s" % f] = jtext(head)
            cnt = collections.Counter()
            for name, canon in recs:
                d = sha(canon.encode("utf-8"))[:12]
                cnt[(name, d)] += 1
                fu.members[d] = canon
            for (name, d), n in sorted(cnt.items()):
                fu.u["pcb-rec|%s|%s|%s" % (f, name, d)] = n
            return fu
        kind = fu.kind = "raw"
    if kind == "lines":
        text = run.tok.str(b.decode("utf-8", "surrogateescape"))
        lines = text.split("\n")
        lrx = ctx.line_regex(f)
        routes = f.endswith(".routes")
        sdrop, sreg = ctx.stat_drop(f), ctx.stat_regex(f)
        seen = collections.Counter()
        nn = 0
        for ln in lines:
            hit = []
            for rx, eid in lrx:
                l2 = regex_out(rx, ln)
                if l2 != ln:
                    hit.append(eid)
                ln = l2
            if routes and ln.startswith("STAT "):
                parts = ln.split(" ", 2)
                key = parts[1] if len(parts) > 1 else ""
                val = parts[2] if len(parts) > 2 else ""
                seen[key] += 1
                kid = key if seen[key] == 1 else "%s#%d" % (key, seen[key])
                uid = "stat|%s|%s" % (f, kid)
                gone = [eid for g, eid in sdrop if fnmatch.fnmatchcase(key, g)]
                if gone:
                    for eid in gone:
                        note(eid, uid)
                    continue
                for g, rx, eid in sreg:
                    if fnmatch.fnmatchcase(key, g):
                        v2 = regex_out(rx, val)
                        if v2 != val:
                            note(eid, uid)
                        val = v2
                fu.u[uid] = jtext(val)
            else:
                nn += 1
                fu.u["line|%s|%d" % (f, nn)] = jtext(ln)
                for eid in hit:
                    note(eid, "line|%s|%d" % (f, nn))
        fu.u["lines-n|%s" % f] = len(lines)
        return fu
    # any other file: the whole file as raw bytes after the path tokens (and the HMS prefix, line_regex)
    x = run.tok.bytes(_drop_raw_records(b, drops, f))
    x = HMS_RE_B.sub(b"<HMS>: ", x)
    lrx = ctx.line_regex(f)
    if lrx:
        t = x.decode("utf-8", "surrogateescape")
        t = "\n".join(_apply_all(lrx, ln, "raw|%s" % f) for ln in t.split("\n"))
        x = t.encode("utf-8", "surrogateescape")
    fu.u["raw|%s" % f] = sha(x)
    return fu


def _apply_all(rxs, s, uid=None):
    """rxs: [(regex, entry id)] or [(regex, replacement, entry id)]"""
    for t in rxs:
        rx, repl, eid = (t[0], IGN, t[1]) if len(t) == 2 else t
        s2 = regex_out(rx, s, repl)
        if s2 != s:
            note(eid, uid)
        s = s2
    return s


NIL_UUID = "00000000-0000-0000-0000-000000000000"


EXCL_UUID = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")


MULTISET_NOTE = "layer named only in the locale-dependent description, not matched; matched as a multiset"   # R150 (RULES_GAPS 11-19 04:0x)


def exclusion_groups(run, f, brel):
    """R141 U2: the exclusions in the board's .kicad_pro grouped by what a DRC entry carries of them, its type and its
    items' uuids (KiCad's key 'type|x|y|uuid|uuid', a [key, comment] pair or a bare key, whose comment is ""). The board's
    .kicad_pro: the one beside the board the report names (on link 1 the board's own, copied byte for byte; KiCad read
    the exclusions there); none there: no exclusion names any entry.
    R148 (real H37): KiCad 9 writes a layer name after the uuids on some types ('starved_thermal|x|y|uuid|uuid|F.Cu');
    only the key's parts after x|y that are uuids are the items' ids.
    R149 (甲6; the director RULES_GAPS 11-19 03:2x): a group's comments are a multiset; each exclusion is used by one
    entry at most. The key's x|y is the marker's position, which the entry does not carry (its items' positions equal
    it in 0 of 8 excluded entries of H03, 4/10 H43, 4/13 H41, 101/107 H37; H37's two starved_thermal entries carry the
    same items and positions), so no position is in the group. -> ({(type, frozenset of uuids): [comment, ...]}, the
    groups holding more than one exclusion with differing comments, each {type, uuids, comments, note})"""
    own = exclusion_texts(run, f, brel)
    named = [{"type": t, "uuids": sorted(us), "comments": sorted(cs), "note": MULTISET_NOTE}
             for (t, us), cs in sorted(own.items(), key=lambda kv: (kv[0][0], sorted(kv[0][1])))
             if len(cs) > 1 and len(set(cs)) > 1]
    return own, named


def entry_group(e):
    """R149: a DRC entry's exclusion group key, (type, its items' uuids but the nil one); None without any uuid"""
    ids = frozenset(it.get("uuid") for it in e.get("items") or [] if isinstance(it, dict) and isinstance(
        it.get("uuid"), str) and it.get("uuid") and it.get("uuid") != NIL_UUID)
    return (e.get("type"), ids) if ids else None


def exclusion_texts(run, f, brel):
    """R141 U2 / R148: {(type, frozenset of the key's uuid parts): [comment, ...]} of the exclusions in the board's
    .kicad_pro (exclusion_groups)"""
    cand = []
    if brel and brel.endswith(".kicad_pcb"):
        cand.append(brel[:-len(".kicad_pcb")] + ".kicad_pro")
    ex = []
    for p in cand:
        if p in run.files:
            try:
                doc = json.loads(run.read(run.files[p]).decode("utf-8"))
                ex = ((doc.get("board") or {}).get("design_settings") or {}).get("drc_exclusions") or []
            except (ValueError, UnicodeDecodeError, AttributeError):
                ex = []
            break
    groups = collections.OrderedDict()
    for x in ex if isinstance(ex, list) else []:
        k, c = (x[0], x[1]) if isinstance(x, list) and len(x) >= 2 else (x, "")
        if isinstance(k, str) and isinstance(c, str):
            p_ = k.split("|")
            us = frozenset(u for u in p_[3:] if EXCL_UUID.fullmatch(u) and u != NIL_UUID)
            if us:
                groups.setdefault((p_[0], us), []).append(c)
    return groups


def drc_board(run, ctx, f, d):
    if f in ctx.drc_boards:
        return ctx.drc_boards[f]
    src = run.tok.str(str(d.get("source") or ""))
    rel = run.rel_of(src)
    if rel:
        return rel
    base = src.replace("\\", "/").split("/")[-1]
    parts = f.split("/")[:-1]
    while len(parts) >= 1:
        cand = "/".join(parts + [base])
        if cand in run.files:
            return cand
        parts = parts[:-1]
        if len(parts) == 0:
            break
    return None


def drc_units(run, ctx, f, d, fu):
    """2.2.2's DRC form: header leaves but date; lists; counts per (list, severity, type, excluded flag); track-naming
    counts; entries as a multiset (uuid keys out, items sorted)"""
    head = collections.OrderedDict((k, v) for k, v in d.items() if k not in LISTS and k != "date")
    order = []
    json_walk(run, ctx, f, head, "drc-head", "", fu, order, None)
    fu.u["drc-lists|%s" % f] = jtext([k for k in LISTS if k in d])
    brel = drc_board(run, ctx, f, d)
    fu.u["drc-board|%s" % f] = jtext(brel)
    tids = set()
    if brel and brel in run.files:
        import io
        with io.TextIOWrapper(io.BytesIO(run.read(run.files[brel])), encoding="utf-8", errors="replace") as fh:
            tids = track_ids(fh.read())         # as open(..., encoding="utf-8", errors="replace") read it
    else:
        # check Y9: with no board the track-naming counts cannot be formed; that is a set-up failure, not zero counts
        fu.setup.append("DRC report %s: its board (source %r) is not found in the run" % (f, d.get("source")))
    drop = ctx.entry_keys(f)
    drop_keys = [k for k, _ in drop]
    no_exc = "excluded" in drop_keys
    # R141 U2 (the coordinator 11-19 00:4x / 00:5x; the director RULES_GAPS 11-19 00:4x): a by-design entry that removes
    # 'excluded' also removes 'comment' on the same entry (KiCad writes it on every excluded entry), value checked: an
    # old entry carries excluded true and that exclusion's own comment in the board's .kicad_pro (R148: "" only where
    # the entry's own exclusion has it); a new entry carries neither key (read_line: drc-excl). Severity, type, items,
    # position and every count stay compared
    # R143 乙13 (the coordinator 11-19 01:5x): only an entry whose drc_entry_keys names "comment" beside "excluded" does
    # so; an entry naming only "excluded" leaves the comment compared
    xeid = next((eid for k, eid in drop if k == "excluded" and str(eid).startswith("by_design")
                 and eid in ctx.comment_entries(f)), None)
    xst = None
    if xeid is not None:
        drop = drop + [("comment", xeid)]
        drop_keys = drop_keys + ["comment"]
        own, named = exclusion_groups(run, f, brel)
        left = {g: collections.Counter(cs) for g, cs in own.items()}    # R149: each exclusion used once
        xst = {"excluded": 0, "bad": 0, "bad_first": None, "multiset_groups": named}
    cnt, trk, mem = collections.Counter(), collections.Counter(), collections.Counter()
    mtyp = {}
    for L in LISTS:
        if not isinstance(d.get(L), list):
            continue
        for e in d[L]:
            if not isinstance(e, dict):
                mem[jtext([L, e])] += 1
                mtyp[jtext([L, e])] = vstr(None)
                continue
            if xst is not None and ("excluded" in e or "comment" in e):
                # R148 (the director RULES_GAPS 11-19 02:2x (1)): the comment, a parsed JSON string, equals the parsed
                # comment of that entry's own exclusion in the board's .kicad_pro ("" a bare key's); anything else (white
                # space, truncation, an entry no exclusion names, "" included) is a difference. R149 (甲6 (a), RULES_GAPS
                # 11-19 03:2x): per (type, uuid set) group the entries' comments are a sub-multiset of the group's
                # exclusion comments, each exclusion used by one entry at most (the count of differences does not depend
                # on the entries' order: per comment, the entries carrying it beyond the exclusions carrying it)
                c_ = e.get("comment")
                g_ = entry_group(e)
                lc_ = left.get(g_) if g_ is not None else None
                if e.get("excluded") is True and isinstance(c_, str) and lc_ is not None and lc_[c_] > 0:
                    lc_[c_] -= 1
                    xst["excluded"] += 1
                else:
                    xst["bad"] += 1
                    if xst["bad_first"] is None:
                        xst["bad_first"] = jtext({"type": e.get("type"), "excluded": e.get("excluded", ABSENT),
                                                  "comment": e.get("comment", ABSENT),
                                                  "own_exclusion_comments": sorted(own[g_]) if lc_ is not None else
                                                  "no exclusion in the board's .kicad_pro names this entry",
                                                  "comments_left": sorted(lc_.elements()) if lc_ is not None else []})
            for k, eid in drop:
                if k in e:
                    note(eid, "drc-entry-key|%s|%s" % (f, k), count_bools(e[k]) if not eid.startswith("by_design") else 0)
            e2 = strip_uuid({k: v for k, v in e.items() if k not in drop_keys})
            if isinstance(e2.get("items"), list):
                e2["items"] = sorted(e2["items"], key=jtext)
            sev, typ = vstr(e.get("severity")), vstr(e.get("type"))
            exc = "*" if no_exc else json.dumps(e.get("excluded"))
            cnt[(L, sev, typ, exc)] += 1
            # the track-naming count per list, severity and type, and (2.2.2 as written; check R2) per severity and
            # type over every list ('*')
            trk[(L, sev, typ)] += 0
            trk[("*", sev, typ)] += 0
            if any(isinstance(it, dict) and it.get("uuid") in tids for it in e.get("items") or []):
                trk[(L, sev, typ)] += 1
                trk[("*", sev, typ)] += 1
            m_ = run.tok.str(jtext([L, e2]))
            mem[m_] += 1
            mtyp[m_] = typ
    for k, n in sorted(cnt.items()):
        fu.u["drc-count|%s|%s" % (f, "|".join(k))] = n
    for k, n in sorted(trk.items()):
        fu.u["drc-track|%s|%s" % (f, "|".join(k))] = n
    ent = {}
    for m, n in mem.items():
        dd = sha(m.encode("utf-8"))[:16]
        fu.members[dd] = m
        fu.etype[dd] = mtyp[m]
        fu.u["drc-entry|%s|%s" % (f, dd)] = n
        ent[dd] = n
    fu.entries = ent
    if xst is not None:
        fu.u["drc-excl|%s" % f] = jtext(xst)
    fu.drc_hc = dig(sorted((k, v) for k, v in fu.u.items() if not k.startswith(("drc-entry|", "drc-excl|"))))


def unit_file(uid):
    k = uid.split("|", 1)[0]
    if k in RUN_KINDS:
        return None
    return uid.split("|")[1]


def unit_kind(uid):
    return uid.split("|", 1)[0]


UNITS_CACHE = {}     # Part 9 item 2 (R121): units_key(run, ctx) -> (U, aux, the note() calls made working them out)
CACHE_ON = True


def units_key(run, ctx):
    """Part 9 item 2 (R121): the key of a kept run's units in this process: the run's folder, the sha256 of its
    KEEP.json (written once when the run is kept, never again; it names every file the units read, RUN.json and the
    call list among them, by sha256), the context by content (Ctx.ckey), the arm the run is read as (a by-design
    function applies to the old arm's copies) and what classify set on the run that the units read (the planted records
    left out, the planted calls, the steps). None, and the units worked out each time as before Part 9, for a run whose
    folder holds anything but its manifests KEEP.json and CANON.json: one not kept yet, or a copy with a file of its own
    (2.4.5's planted copies), whose bytes KEEP.json does not name"""
    if not CACHE_ON or run.kept is None or not run.kept.sha256:
        return None
    try:
        if not set(os.listdir(run.dir)) <= {"KEEP.json", "CANON.json"}:
            return None
    except OSError:
        return None
    ck = ctx.ckey()
    if ck is None:
        return None
    st = dig([run.arm, sorted([list(x) for x in getattr(run, "leave_out", [])], key=json.dumps),
              sorted(getattr(run, "planted", set())), getattr(run, "_steps", None)])
    return (os.path.normcase(os.path.abspath(run.dir)), run.kept.sha256, ck, st)


def run_units(run, ctx, keep_texts=False):
    """{unit id: value} of one run, plus per-file aux (the per-file values for lines and DRC entries, digests).
    Part 9 item 2 (R121): a kept run's units are worked out once in a process (UNITS_CACHE by units_key); a Run object
    that takes them from there makes the plan entries' notes (REPORT, check Y4) the working out made, as it would have.
    R150 (the per-board reading; the director RULES_GAPS 11-19 03:2x: 'releasing each run's parsed data once its units
    are taken is allowed'): a .kicad_pcb's record texts (aux members) are let go once their digests and counts are
    units; the U1 mask (the uuid values every clean old run holds, read_line, from the files' bytes) and the child
    multiset (parse_pcb) are worked out on the texts before that. A DRC report's members stay (active_by_design's
    drc_entry_key reads them). keep_texts (canon_forms, canon_run: the store's forms): every member kept, no cache"""
    if keep_texts:
        kk = (ctx.key, "keep_texts")
        if kk not in run._units:
            run._units[kk] = _run_units(run, ctx, keep_texts=True)
        return run._units[kk]
    if ctx.key in run._units:
        return run._units[ctx.key]
    ck = units_key(run, ctx)
    if ck is not None and ck in UNITS_CACHE:
        U, aux, notes = UNITS_CACHE[ck]
        for eid, uid, n_bool in notes:
            note(eid, uid, n_bool)
        run._units[ctx.key] = (U, aux)
        return run._units[ctx.key]
    cap = []
    if not hasattr(_NOTES, "caps"):
        _NOTES.caps = []
    _NOTES.caps.append(cap)
    try:
        res = _run_units(run, ctx)
    finally:
        _NOTES.caps.pop()
    if ck is not None:
        UNITS_CACHE[ck] = (res[0], res[1], tuple(cap))
    run._units[ctx.key] = res
    return res


def _run_units(run, ctx, keep_texts=False):
    seg = ctx.seg
    U = collections.OrderedDict()
    aux = {"file": {}, "lines": {}, "entries": {}, "members": {}, "hc": {}, "setup": []}
    # q2bd item 1 (the coordinator 20:0x (1)): a bounded @calls entry leaves out exactly calls_per_board_run calls of
    # its pattern, with their step records, when the run holds exactly that many (and per_call records per call in
    # each named place); otherwise nothing, and the count is read as a yes/no (read_line: FAIL:by_design_count)
    kc = kept_calls(run) if run.calls is not None else []
    skip, drops, bd = set(), {}, collections.OrderedDict()
    for e in ctx.bounded:
        eid = ctx.eid[id(e)]
        rx = re.compile(e["regex"])
        texts = {i: " ".join(run.tok.str(a) for a in c["argv"]) for i, c in enumerate(kc)}
        idx = [i for i in sorted(texts) if rx.search(texts[i])]
        steps = set(e["steps"])
        n = e["calls_per_board_run"]
        recs = collections.OrderedDict()
        ok = len(idx) == n
        # fix round (check 乙1, the coordinator 21:5x): with per_step, each call of the pattern matches exactly one
        # step's regex and each step holds its own n calls and n x per_call records in every named place
        per = None
        if e.get("per_step"):
            per = collections.OrderedDict()
            srx = {s: re.compile(v["regex"]) for s, v in e["per_step"].items()}
            for i in idx:
                hit = [s for s, x in srx.items() if x.search(texts[i])]
                ok = ok and len(hit) == 1
                for s in hit:
                    per.setdefault(s, {"calls": 0, "named": e["per_step"][s]["n"], "records": collections.OrderedDict()})
                    per[s]["calls"] += 1
            for s, v in e["per_step"].items():
                per.setdefault(s, {"calls": 0, "named": v["n"], "records": collections.OrderedDict()})
                ok = ok and per[s]["calls"] == v["n"]
        for r in e.get("records") or []:
            k = r["file"] + (r.get("json") or "")
            recs[k] = count_records(run, r, steps)
            ok = ok and recs[k] == n * r.get("per_call", 1)
            for s, v in (per or {}).items():
                v["records"][k] = count_records(run, r, {s})
                ok = ok and v["records"][k] == v["named"] * r.get("per_call", 1)
        bd[eid] = {"calls": len(idx), "named": n, "records": recs, "ok": ok}
        if per is not None:
            bd[eid]["per_step"] = per
        if ok:
            skip |= set(idx)
            for r in e.get("records") or []:
                drops.setdefault(r["file"], []).append((r.get("json"), r.get("match", "/step"), steps, eid))
            for i in idx:
                note(eid, "calls|%d" % (i + 1))
    aux["bd_calls"] = bd
    aux["calls_num"] = [i for i in range(len(kc)) if i not in skip]
    for f in sorted(run.files):
        if ctx.whole_drop(f):
            continue
        fu = units_of_file(run, ctx, f, is_row=(f == seg.get("row")), drops=drops.get(f))
        U["exists|%s" % f] = True
        U.update(fu.u)
        aux["setup"] += fu.setup
        # fix round (check 乙2): a changed entry's unit is read against the values it names; the file's whole digest
        # (whole|, the hand-off) leaves it out as the universe does
        chu = ctx.changed_units(f)
        fd = dig(sorted((k, v) for k, v in fu.u.items() if k not in chu))
        if fu.rref:
            aux.setdefault("rref", collections.OrderedDict()).update(fu.rref)
        aux["file"][f] = (fu.kind, fd)
        if fu.kid_ms is not None:
            aux.setdefault("kid_ms", {})[f] = fu.kid_ms
        if keep_texts or fu.kind == "drc":        # R150: a .kicad_pcb's record texts let go (run_units)
            aux["members"].update({("%s|%s" % (f, k)): v for k, v in fu.members.items()})
        fu.members = None
        if fu.kind == "lines":
            aux["lines"][f] = fd
        if fu.kind == "drc":
            aux["entries"][f] = dig(sorted(fu.entries.items()))
            aux["hc"][f] = fu.drc_hc
        if fu.row is not None:
            aux["row"] = fu.row
    # run-level units (2.2.1)
    oc = run.info.get("outcome") or {}
    oents = ctx.outcome_entries()
    octx_regs = [(s, rx, eid) for s, rx, eid in oents if rx is not None]
    odrops = [(s, eid) for s, rx, eid in oents if rx is None]
    for fld in ("ended", "step", "rc", "kind", "error"):
        path = [("k", fld)]
        gone = [eid for s, eid in odrops if sel_match(s, path)]
        if gone:                     # a by-design entry only: the plan check refuses an ignore entry here (2.2.9)
            for eid in gone:
                note(eid, "outcome|%s" % fld, count_bools(oc.get(fld)))
            continue
        v = oc.get(fld)
        if isinstance(v, str):
            v = _str_leaf(run, v, octx_regs, path, "@outcome", "outcome|%s" % fld)
        U["outcome|%s" % fld] = jtext(v)
    crx = ctx.calls_regex()
    if run.calls is not None:
        for i, j in enumerate(aux["calls_num"], 1):
            c = kc[j]
            # the argument line as one text (the step patterns read it so too); entries apply to the whole line
            argv = _apply_all(crx, " ".join(run.tok.str(a) for a in c["argv"]), "call|%d" % i)
            rep = (c.get("report") or {}).get("state") if c.get("report") else None
            U["call|%d" % i] = jtext([c["prog"], argv, call_status(c), rep])
        U["calls-n"] = len(aux["calls_num"])
    for fz in run.info.get("frozen") or []:
        ok = fz.get("before") == fz.get("source") and fz.get("after") == fz.get("source")
        U["frozen|%s" % fz["path"]] = "held" if ok else "changed:%s" % fz.get("after")
    return (U, aux)


# ------------------------------------------------------------------------------------------------------------------
# by-design entries (2.2.6 item 7)

def entry_hits(entry, run, ctx_bare):
    """does the run write what the entry names? Read on the run's raw content, before any plan entry (check C14).
    @calls: the regex matches a recorded argument line; @outcome: the field is in the run's outcome (check Y3)."""
    if entry["files"] == ["@calls"]:
        rx = re.compile(entry["regex"])
        return any(rx.search(" ".join(run.tok.str(a) for a in c["argv"])) for c in run.calls or [])
    if entry["files"] == ["@outcome"]:
        sel = parse_sel(entry["json"])
        return any(sel_match(sel, [("k", k)]) for k in (run.info.get("outcome") or {}))
    U, aux = run_units(run, ctx_bare)
    for f in run.files:
        if not files_match(entry["files"], f):
            continue
        if not any(k in entry for k in q2plan.TARGETS):
            return True
        if "json" in entry:
            sel = parse_sel(entry["json"])
            for uid in U:
                if unit_file(uid) != f or unit_kind(uid) not in ("json", "drc-head"):
                    continue
                pre, segs = parse_path(uid.split("|", 2)[2])
                if any(sel_match(sel, segs[:n]) for n in range(1, len(segs) + 1)):
                    return True
        if "stat" in entry:
            for uid in U:
                if unit_file(uid) == f and unit_kind(uid) == "stat" and \
                        fnmatch.fnmatchcase(uid.split("|", 2)[2].split("#")[0], entry["stat"]):
                    return True
        if "drc_entry_key" in entry:
            for kk, m in aux["members"].items():
                if kk.startswith(f + "|"):
                    try:
                        if entry["drc_entry_key"] in (json.loads(m)[1] or {}):
                            return True
                    except (ValueError, IndexError, TypeError):
                        pass
        if "line_regex" in entry:
            return True
    return False


def in_scope(e, seg_name, bid):
    """q2bd (1.11 round 3): an entry bounded to segments and boards applies only on those"""
    return (("segments" not in e or seg_name in e["segments"]) and ("boards" not in e or bid in e["boards"])
            and (e.get("mode") != "changed" or bid in (e.get("values") or {})))


def active_by_design(plan, arm, ctx_bare, old_all, arm_all, seg_name=None, bid=None):
    """2.2.6 item 7: an added entry is active only when every old run lacks it, a removed one only when every run of
    the arm read lacks it (every run, not only the clean ones: check C13)"""
    act = []
    for e in plan["by_design"]:
        if arm not in e["arms"]:
            continue
        if not in_scope(e, seg_name, bid):
            continue
        if e["mode"] in ("function", "project_copy") + q2plan.BD_MODES_111:   # 1.11: always applied on its lines
            act.append(e)
            continue
        if e["mode"] == "renamed":
            # the final item 7 (Part 4 V13): a pair is read as one unit when no old run writes the new name and no run
            # of the arm writes the old one; otherwise both keys are compared as they are
            if not any(entry_hits(dict(e, json=e["new_json"]), r, ctx_bare) for r in old_all) \
                    and not any(entry_hits(e, r, ctx_bare) for r in arm_all):
                act.append(e)
            continue
        side = old_all if e["mode"] == "added" else arm_all
        if not any(entry_hits(e, r, ctx_bare) for r in side):
            act.append(e)
    return act


# ------------------------------------------------------------------------------------------------------------------
# the reading of one board and segment for one arm (SPEC.md section 4)

def needs(plan, seg, arm_names, state, old_clean, ctx_base):
    need = {a: 3 for a in arm_names}
    need["old"] = 10 if seg["kicad"] else 2
    if not seg["kicad"] and len(old_clean) >= 2:
        a, b = run_units(old_clean[0], ctx_base)[0], run_units(old_clean[1], ctx_base)[0]
        if any(a.get(k, ABSENT) != b.get(k, ABSENT) for k in set(a) | set(b)):
            need["old"] = 10
    for a, n in ((state or {}).get("need") or {}).items():
        if a in need:
            need[a] = max(need[a], int(n))
    return need


def value_in(run, U, uid, files_present):
    if uid in U:
        return U[uid]
    f = unit_file(uid)
    k = unit_kind(uid)
    if k == "exists":
        return False
    if f is not None and f not in files_present:
        return None                       # not read in a run without the file (R7)
    return 0 if k in COUNT_KINDS else ABSENT


def read_line(plan, seg, runs, arm, state, ctx_base, parent_old=None, earlier_units=None, fetch=None,
              fetch_parent=None):
    """one arm's line on one board and segment. parent_old: the clean old runs of the oldest kept PASS parent on this
    board and segment (the final 2.3.5, Part 4 V6); earlier_units: the units an earlier FAIL or VOID test of the change
    showed, each with what removes it (the final 2.4.4, Part 4 V9); fetch(segment, arm): the clean runs of that arm in
    another segment on this board (q2bd, a value_set entry's from); fetch_parent(segment, arm): the same in the kept
    PASS parent's runs (fix round 甲2)"""
    parent_old = list(parent_old or [])
    old_all = [r for r in runs if r.arm == "old"]
    arm_all = [r for r in runs if r.arm == arm]
    old_clean = [r for r in old_all if r.status == "clean"]
    arm_clean = [r for r in arm_all if r.status == "clean"]
    bid = runs[0].info.get("board") if runs else None
    act = active_by_design(plan, arm, Ctx(plan, seg, bare=True), old_all, arm_all, seg["name"], bid)
    ctx = Ctx(plan, seg, extra=act) if act else ctx_base
    # R142 U1 (the director RULES_GAPS 11-19 00:4x (a)): in each .kicad_pcb an ignore entry names (pcb_uuid), the uuid
    # values the line's clean old runs differ among themselves on (not held by every one of them) are masked in every run
    # the line reads; a value every clean old run holds is compared (2.2.3). Records and whole files read the masked text
    uuid_info = None
    uk = collections.OrderedDict()
    # R143 乙14 (the coordinator 11-19 01:5x): where the mask does not follow, per file (each place reads strict)
    uuid_gaps = []
    for f in sorted(set(f for r in old_clean + arm_clean for f in r.files if f.endswith(".kicad_pcb")
                        and ctx.uuid_entry(f))):
        if not any(f in o.files for o in old_clean):
            uuid_gaps.append(collections.OrderedDict([
                ("file", f), ("where", "no clean old run of the line holds it: not masked, read strict"),
                ("runs", [r.name for r in arm_clean if f in r.files])]))
    for f in sorted(set(f for r in old_clean for f in r.files if f.endswith(".kicad_pcb") and ctx.uuid_entry(f))):
        sets, bad_ = [], []
        for o in old_clean:
            if f in o.files:
                try:
                    sets.append(uuid_values(o.tok.str(o.read(o.files[f]).decode("utf-8"))))
                except UnicodeDecodeError:
                    bad_.append(o.name)
        if bad_:
            sets = None
            uuid_gaps.append(collections.OrderedDict([
                ("file", f), ("where", "an old run's copy is not UTF-8: not masked, read strict"), ("runs", bad_)]))
        if sets:
            allv = set().union(*sets)
            keep = set.intersection(*sets)
            uk[f] = frozenset(keep)
            uuid_info = uuid_info or collections.OrderedDict()
            uuid_info[f] = {"old_runs": len(sets), "values_kept": len(keep), "values_masked_old": len(allv - keep)}
    if uk:
        ctx = ctx.with_uuid_keep(uk)
    UU = {r.name: run_units(r, ctx) for r in old_clean + arm_clean + parent_old}
    # R148: per masked file, the records whose children were read as a multiset (kids_multiset), per run: the fewest and
    # the most
    for f in uuid_info or {}:
        km = [UU[r.name][1].get("kid_ms", {}).get(f) for r in old_clean + arm_clean]
        km = [x for x in km if x is not None]
        if km:
            uuid_info[f]["records_children_multiset"] = [min(km), max(km)]
    present = {r.name: set(f for f in r.files if not ctx.whole_drop(f)) for r in old_clean + arm_clean + parent_old}
    for f in sorted(set(f for r in old_clean + arm_clean for f in r.files if f.endswith(".kicad_pcb")
                        and ctx.uuid_entry(f))):
        raw_ = [r.name for r in old_clean + arm_clean if (UU[r.name][1]["file"].get(f) or (None,))[0] == "raw"]
        if raw_:
            uuid_gaps.append(collections.OrderedDict([
                ("file", f), ("where", "not read as records (raw fallback): not masked, read strict"), ("runs", raw_)]))

    # composites (2.3.2, 2.3.3, item 15 (b)) and per-file values (2.3.5, 2.3.6)
    allfiles = sorted(set().union(*[present[r.name] for r in old_clean + arm_clean])) if old_clean + arm_clean else []
    comp = {r.name: {} for r in old_clean + arm_clean + parent_old}
    perfile = {r.name: {} for r in old_clean + arm_clean + parent_old}
    for r in old_clean + arm_clean + parent_old:
        U, aux = UU[r.name]
        C = comp[r.name]
        for f in allfiles:
            kind = aux["file"].get(f, (None, None))[0]
            if seg["whole_files"] and kind != "drc" and not (kind is None and _is_drc_somewhere(UU, f)):
                C["whole|%s" % f] = aux["file"][f][1] if f in aux["file"] else ABSENT
            if f in aux["lines"]:
                perfile[r.name]["lines-file|%s" % f] = aux["lines"][f]
            if f in aux["entries"]:
                perfile[r.name]["drc-entries|%s" % f] = aux["entries"][f]
        if seg.get("row"):
            C["row|%s" % seg["row"]] = aux.get("row", ABSENT) if seg["row"] in aux["file"] else ABSENT
        if seg.get("hands_on"):
            hs = []
            for f in sorted(aux["file"]):
                if files_match(seg["hands_on"], f):
                    hs.append([f, aux["hc"][f] if aux["file"][f][0] == "drc" else aux["file"][f][1]])
            C["handoff"] = dig(hs)

    def val(r, uid):
        if uid in comp[r.name]:
            return comp[r.name][uid]
        if uid in perfile[r.name]:
            return perfile[r.name][uid]
        if uid.startswith(("lines-file|", "drc-entries|")):
            return None
        return value_in(r, UU[r.name][0], uid, present[r.name])

    universe = set()
    for r in old_clean + arm_clean:
        universe |= set(UU[r.name][0]) | set(comp[r.name])
    pf_units = set()
    for r in old_clean + arm_clean:
        pf_units |= set(perfile[r.name])
    # q2bd items 2 and 4: a value_set entry's files are read against another segment's runs, not this line's old
    # runs (their presence stays this line's); a changed entry's unit is read against the values it names
    vs_ents = [e for e in act if e["mode"] == "value_set"]
    ch_ents = [e for e in act if e["mode"] == "changed"]
    vs_files = set(f for e in vs_ents for f in e["files"])
    ch_units = {"json|%s|%s" % (e["files"][0], path_str(q2plan.parse_sel(e["json"]))): e for e in ch_ents}
    if vs_files or ch_units:
        universe = set(u for u in universe if u not in ch_units
                       and not (unit_file(u) in vs_files and unit_kind(u) != "exists"))
        pf_units = set(u for u in pf_units if unit_file(u) not in vs_files)
    # R141 U2: each DRC report's excluded / comment check is read against the values the ruling names, not 2.3
    xc_units = sorted(u for u in universe if unit_kind(u) == "drc-excl")
    if xc_units:
        universe = set(u for u in universe if unit_kind(u) != "drc-excl")
    n_old = len(old_clean)

    def old_counter(uid):
        return collections.Counter(v for v in (val(r, uid) for r in old_clean) if v is not None)

    def singletons(c):
        return sum(1 for v, n in c.items() if n == 1)

    oc_cache = {}

    def oc(uid):
        if uid not in oc_cache:
            oc_cache[uid] = old_counter(uid)
        return oc_cache[uid]

    unsettled_pf = {u for u in pf_units if singletons(oc(u)) >= 3}

    def unsettled(uid):
        k = unit_kind(uid)
        if k in LINE_KINDS:
            return ("lines-file|%s" % unit_file(uid)) in unsettled_pf
        if k == "drc-entry":
            return ("drc-entries|%s" % unit_file(uid)) in unsettled_pf
        return singletons(oc(uid)) >= 3

    # same / accepted / difference (2.3.1). With no clean old run the old set is empty, so every new value is a value no
    # old run shows: a line read against old values holds by construction (P2 check P15; RULES_GAPS 11-16 17:06: FAIL,
    # marked "FAIL without evidence: old arm empty" in u1). Check Y5's "nothing is read" is withdrawn
    status = {}       # (uid, run) -> same | accepted | difference
    # R151 (the checker's 乙6): every mapping the reading writes is filled in one order, whatever the process's string
    # hash seed (status, and so excused below, in sorted unit order)
    for uid in sorted(universe):
        c = oc(uid)
        for r in arm_clean:
            v = val(r, uid)
            if v is None:
                continue
            if v in c:
                status[(uid, r.name)] = "same" if len(c) == 1 else "accepted"
            else:
                status[(uid, r.name)] = "difference"
    # the allowance (2.3.4): only an entry of the new run's report that no old run has (count 0 in every clean old run
    # and above 0 in the run; check Y1)
    excused = collections.defaultdict(list)
    for (uid, rn), st in list(status.items()):      # R151: status's own order (sorted units, the arm's runs in turn)
        if st != "difference" or unit_kind(uid) != "drc-entry":
            continue
        r = next(x for x in arm_clean if x.name == rn)
        if not (val(r, uid) or 0) > 0 or any((val(o, uid) or 0) != 0 for o in old_clean):
            continue
        if allowance(uid, r, old_clean, status, universe, comp, perfile, oc, UU, ctx):
            status[(uid, rn)] = "excused"
            excused[uid].append(rn)
    diffs = collections.OrderedDict()
    for uid in sorted(universe):
        rs = [r.name for r in arm_clean if status.get((uid, r.name)) == "difference"]
        if rs:
            # fix round (check 乙6): the old values in full in every reading, the driver's own included (no cap)
            diffs[uid] = {"runs": rs, "unsettled": unsettled(uid),
                          "old": {str(k): n for k, n in oc(uid).items()},
                          "new": {rn: str(val(next(x for x in arm_clean if x.name == rn), uid)) for rn in rs}}
    # q2bd item 2 (the coordinator 20:4x (1)): each value_set file of an arm run against the value set of the entry's
    # from-runs (another segment's clean runs of one arm on this board). 2.3 per unit (a value no such run wrote is a
    # difference; a count missing in a run that has the file is 0); the joint prefixes (1.11:145 'taken together ... one
    # clean run's whole set') as one unit vset-joint|<file>: all of them equal ONE from-run's. A file no from-run wrote
    # has no counterpart: a difference vset-nofile|<file>, each run's sha256 its value (fix round 甲4: the coordinator
    # 21:5x, per the director's 20:1x (1) 'A value no such run wrote is a difference'). 2.3.4's allowance is not read
    # here. Fix round: each unit's status enters `status` (the final 2.4.4's earlier units read it, 甲2); the shift line
    # and item 14's report read the value-set units against the from-runs and the kept PASS parent's from-runs (甲2);
    # G1 (a) (the director RULES_GAPS 11-18 21:5x): an entry's row_ref adds the row leaves that copy the file's values to
    # it, each read against the from-runs' values at the pointer it copies, and all together in the joint unit (the SAME
    # from-run's whole set); 甲3 (ii) (the same ruling): a value-set difference is final at the from-runs, no extra
    # controls are run for it ("final"); 乙5: each file's read-out ("files"). Round 2 (N1 (a), the director RULES_GAPS
    # 11-18 23:0x): the shift and parent lines on old-arm from-sets only; an entry's files together as ONE from-run's
    # whole set (vset-files); a new-arm from-set's reading stated per board ("readout")
    vs_info = None
    # (unit, [arm values], from-run counter, parent from-run counter or None, against, elements or None): 2.3.5, item 14;
    # R157: a per-file value's elements [(unit, [arm values], from-run counter, parent counter)] where it is unsettled
    vs_read = []
    if vs_ents:
        vs_info = {"n_from": [], "against": [], "n_no_counterpart": 0, "no_counterpart": [], "n_absent": 0,
                   "units_read": 0, "files": [], "final": [], "n_excused": 0, "n_excused_runs": 0, "excused": [],
                   "allowance": "2.3.4 read on the DRC entries of a rule type a new-arm from-set's runs differ on, with "
                                "those runs in the old runs' place (R143); not read otherwise"}

        def fu_of(r, f):
            if f not in r.files:
                return None
            fu = units_of_file(r, ctx, f, is_row=False)
            return (dict(fu.u), dig(sorted(fu.entries.items())) if fu.entries is not None else None,
                    dig(sorted(fu.u.items())) if fu.kind == "lines" else None, dict(fu.etype))

        def drc_call(run, f):
            """R143 2.3.4 (4): the recorded argument line (tokenized) of the kicad-cli call that wrote f in the run, every
            call of the run read (a bounded call included); None if no call or two different ones wrote it"""
            got = set()
            for c in kept_calls(run):
                if c.get("prog") != "kicad-cli":
                    continue
                a = [run.tok.str(x) for x in c["argv"]]
                for flag in ("-o", "--output"):
                    if flag in a and a.index(flag) + 1 < len(a) and run.rel_of(a[a.index(flag) + 1]) == f:
                        got.add(tuple(a))
            return next(iter(got)) if len(got) == 1 else None

        def vs_allow(u, r, f, e, fr):
            """R143 (the director RULES_GAPS 11-19 01:3x (i)): 2.3.4's four conditions for a DRC entry of a moved rule
            type that the run has and no from-run has, the from-runs in the old runs' place; (1) holds by the move. The
            failing condition's number, or None"""
            # (2) the report's header and every count same or accepted (per unit, and the counts jointly one run's)
            for (u2, rn), st in status.items():
                if rn == r.name and st == "difference" and unit_file(u2) == f and unit_kind(u2) in (
                        "drc-head", "drc-lists", "drc-count", "drc-track", "drc-board", "exists", "vset-joint"):
                    return "(2) header or count"
            # (4) the argument line of the kicad-cli call that wrote the report: one over the from-runs, the run's equal
            mine = drc_call(r, f)
            if mine is None:
                return "(4) no single recorded call writes the report"
            olds = set(drc_call(o, f) for o in fr if f in o.files)
            if len(olds) != 1 or mine not in olds:
                return "(4) the argument line"
            # (3) every file the DRC read (the board, its .kicad_pro and .kicad_dru) same or accepted: per unit as this
            # line reads them (the board under the U1 mask; the project copy under its by-design rule), and a file this
            # entry's value set does not hold against the from-runs' copies, presence included
            brd = r.rel_of(mine[-1])
            if brd is None or brd not in r.files:
                return "(3) the board"
            stem = brd[:-len(".kicad_pcb")] if brd.endswith(".kicad_pcb") else brd
            for g in (brd, stem + ".kicad_pro", stem + ".kicad_dru"):
                for (u2, rn), st in status.items():
                    if rn == r.name and st == "difference" and unit_file(u2) == g:
                        return "(3) %s" % g
                if g not in e["files"]:
                    def whole(x):
                        return dig(sorted(x[0].items())) if x is not None else ABSENT
                    if whole(fu_of(r, g)) not in set(whole(fu_of(o, g)) for o in fr):
                        return "(3) %s against %d runs" % (g, len(fr))
            return None

        def vin(x, uid):
            if uid in x[0]:
                return x[0][uid]
            return 0 if unit_kind(uid) in COUNT_KINDS else ABSENT

        def under(ps, p):
            return ps == p or ps.startswith((p + "/", p + "["))
        rref = {r.name: (UU[r.name][1].get("rref") or {}) for r in old_clean + arm_clean}
        for e in vs_ents:
            eid = ctx.eid[id(e)]
            src = "%s %s" % (e["from"]["segment"], e["from"]["arm"])
            src_t = "%s/%s" % (e["from"]["segment"], e["from"]["arm"])
            # round 2 (N1 (a), the director RULES_GAPS 11-18 23:0x): a from-set on an old arm keeps the shift line and the
            # parent line (2.3.5 reads old runs, 10+ of them); a from-set on a new arm (the reference segment's new runs,
            # 3 a board) is read for membership only, per unit, per file's joint set and as one whole set (vset-files)
            shift_on = e["from"]["arm"] == "old"
            fr = list(fetch(e["from"]["segment"], e["from"]["arm"]) if fetch else [])
            frp = list(fetch_parent(e["from"]["segment"], e["from"]["arm"]) if fetch_parent and shift_on else [])
            vs_info["n_from"].append(len(fr))
            vs_info["against"].append({"entry": eid, "segment": e["from"]["segment"], "arm": e["from"]["arm"],
                                       "runs": [o.name for o in fr]})
            for f in e["files"]:
                if ctx.uuid_keep is not None and f in ctx.uuid_keep and ctx.uuid_entry(f):
                    uuid_gaps.append(collections.OrderedDict([
                        ("file", f), ("where", "value-set from-runs (%s) masked with this line's keep, not their own" % src_t),
                        ("runs", [o.name for o in fr if f in o.files])]))
            jt = tuple(e.get("joint") or ())
            n_diff = 0
            W = {"from": [collections.OrderedDict() for _ in fr], "parent": [collections.OrderedDict() for _ in frp],
                 "arm": {r.name: collections.OrderedDict() for r in arm_clean}}    # each run's whole file digests
            differ = []       # the units on which the from-runs differ among themselves (the read-out, N1 (a))
            moved = collections.OrderedDict()     # NOISE (b): file -> the DRC entries out of the whole set
            moved_t = collections.OrderedDict()   # R143: file -> [(rule type, units moved)]
            cand = []         # R143: (unit, run, value, from-run counter, unsettled, file, rule type) for 2.3.4
            for fi, f in enumerate(e["files"]):
                fxs = [fu_of(o, f) for o in fr]
                fxp = [fu_of(o, f) for o in frp]
                have = [x for x in fxs if x is not None]
                haveP = [x for x in fxp if x is not None]
                A = [(r, fu_of(r, f)) for r in arm_clean]
                if 0 < len(have) < len(fr):
                    differ.append("exists|%s" % f)
                # G1 (a): the row pointers some run of this line writes, as (row path, value-set path)
                inc = []
                if fi == 0 and e.get("row_ref"):
                    rf = e["row_ref"]["file"]
                    for rp_, sp_ in e["row_ref"]["map"].items():
                        rp, sp = path_str(parse_sel(rp_)), path_str(parse_sel(sp_))
                        if any(under(k.split("|", 2)[2], rp) for r in old_clean + arm_clean for k in rref[r.name]):
                            inc.append((rp, sp))

                def row_of(r):
                    """the run's row leaves under the row pointers, under the value-set ids they copy"""
                    out = {}
                    for k, v in rref[r.name].items():
                        ps = k.split("|", 2)[2]
                        for rp, sp in inc:
                            if under(ps, rp):
                                out["json|%s|%s" % (f, sp + ps[len(rp):])] = v
                                break
                    return out

                def ref_of(x):
                    """a from-run's leaves of the file under the value-set pointers the row copies"""
                    return {k: v for k, v in x[0].items() if k.startswith("json|")
                            and any(under(k.split("|", 2)[2], sp) for _, sp in inc)}

                def row_uid(u):
                    ps = u.split("|", 2)[2]
                    rp, sp = next((rp, sp) for rp, sp in inc if under(ps, sp))
                    return "json|%s|%s" % (rf, rp + ps[len(sp):])
                keys = set()
                for x in have + [x for _, x in A if x is not None]:
                    keys |= set(x[0])
                keys = sorted(keys)
                jkeys = [u for u in keys if jt and u.startswith(jt)]
                R = {r.name: row_of(r) for r in arm_clean} if inc else {}
                S = [ref_of(x) for x in have] if inc else []
                SP = [ref_of(x) for x in haveP] if inc else []
                rkeys = sorted(set().union(*(list(R.values()) + S))) if inc else []

                def jsig(x, rowpart):
                    return dig([[u, vin(x, u)] for u in jkeys] + [["row:" + u, rowpart.get(u, ABSENT)] for u in rkeys])
                cnt = {u: collections.Counter(vin(x, u) for x in have) for u in keys}
                differ += [u for u in keys if len(cnt[u]) > 1]
                # NOISE (b) (the director 11-19 00:3x), per rule type (R143: the director RULES_GAPS 11-19 01:3x (i)): on a
                # new-arm from-set, when its runs differ among themselves on any DRC entry of a rule type, every entry
                # unit of that type (one no run wrote included) leaves the whole set (vset-files below) and is read under
                # 2.3.1 / 2.3.4 / 2.3.6 with the from-runs in the old runs' place (no shift line, no extra controls: 甲3).
                # Every count and header unit, the other files and the entries of a type the runs agree on stay in the
                # whole set and are strict, entry by entry
                tmap = {}
                for x in have + [x for _, x in A if x is not None]:
                    for dd, T in x[3].items():
                        tmap["drc-entry|%s|%s" % (f, dd)] = T
                mtypes = sorted(set(tmap.get(u) for u in keys if not shift_on and unit_kind(u) == "drc-entry"
                                    and len(cnt[u]) > 1), key=str)
                mv = set(u for u in keys if unit_kind(u) == "drc-entry" and tmap.get(u) in mtypes) if mtypes else set()
                if mv:
                    moved[f] = sorted(mv)
                    moved_t[f] = [(T, sum(1 for u in mv if tmap.get(u) == T)) for T in mtypes]

                def whole_of(x):
                    return dig(sorted((k, v) for k, v in x[0].items() if k not in mv)) if x is not None else ABSENT
                for i, x in enumerate(fxs):
                    W["from"][i][f] = whole_of(x)
                for i, x in enumerate(fxp):
                    W["parent"][i][f] = whole_of(x)
                for r, x in A:
                    W["arm"][r.name][f] = whole_of(x)
                vs_info["units_read"] += len(keys) + len(rkeys)
                vs_info["files"].append(collections.OrderedDict([
                    ("entry", eid), ("file", f), ("from", src), ("from_with_file", len(have)), ("units", len(keys)),
                    ("multi_from", sum(1 for u in keys if len(cnt[u]) > 1))] + ([("row_units", len(rkeys))] if inc else [])))
                if not have:
                    for r, x in A:
                        if x is None:
                            vs_info["n_absent"] += 1
                            continue
                        h = sha(r.read(r.files[f]))
                        vs_info["no_counterpart"].append({"entry": eid, "file": f, "run": r.name, "sha256": h})
                        u = "vset-nofile|%s" % f
                        d = diffs.setdefault(u, {"runs": [], "unsettled": False, "old": {}, "new": {}, "against": src,
                                                 "entry": eid})
                        d["runs"].append(r.name)
                        d["new"][r.name] = h
                        status[(u, r.name)] = "difference"
                        n_diff += 1
                    continue
                # the units read per unit: (unit id, {from-run value: count}, {parent from-run value: count} or None)
                pc_ = (lambda vals: collections.Counter(vals)) if frp else (lambda vals: None)
                units = [(u, cnt[u], pc_(vin(x, u) for x in haveP)) for u in keys]
                units += [(row_uid(u), collections.Counter(s.get(u, ABSENT) for s in S),
                           pc_(s.get(u, ABSENT) for s in SP)) for u in rkeys]
                if jkeys or rkeys:
                    units.append(("vset-joint|%s" % f, collections.Counter(jsig(x, S[i] if inc else {})
                                                                           for i, x in enumerate(have)),
                                  pc_(jsig(x, SP[i] if inc else {}) for i, x in enumerate(haveP))))
                rmap_ = {row_uid(u): u for u in rkeys}

                def value(r, x, u):
                    if u.startswith("vset-joint|"):
                        return jsig(x, R.get(r.name, {}))
                    if u in rmap_:
                        return R[r.name].get(rmap_[u], ABSENT)
                    return vin(x, u)
                ent_c = collections.Counter(x[1] for x in have)
                lin_c = collections.Counter(x[2] for x in have)
                for r, x in A:
                    if x is None:
                        vs_info["n_absent"] += 1
                        continue
                    for u, c, _ in units:
                        v = value(r, x, u)
                        if v in c:
                            status[(u, r.name)] = "same" if len(c) == 1 else "accepted"
                            continue
                        status[(u, r.name)] = "difference"
                        k_ = unit_kind(u)
                        uns_ = (singletons(ent_c) >= 3 if k_ == "drc-entry" else singletons(lin_c) >= 3
                                if k_ in LINE_KINDS else singletons(c) >= 3)
                        if u in mv and (v or 0) > 0 and set(c) == {0}:
                            # R143: an entry of a moved type the run has and no from-run has: 2.3.4, after every file
                            cand.append((u, r, v, c, uns_, f, tmap.get(u)))
                            continue
                        d = diffs.setdefault(u, {"runs": [], "unsettled": uns_,
                            "old": {str(k): n for k, n in c.items()}, "new": {}, "against": src, "entry": eid})
                        d["runs"].append(r.name)
                        d["new"][r.name] = str(v)
                        n_diff += 1
                # 2.3.5 and item 14 on the units read per unit and on the per-file values of lines and entries, when
                # every clean run of the arm has the file; an old-arm from-set only (N1 (a))
                if shift_on and arm_clean and all(x is not None for _, x in A):
                    for u, c, cp in units:
                        if unit_kind(u) in LINE_KINDS or unit_kind(u) == "drc-entry":
                            continue
                        vs_read.append((u, [value(r, x, u) for r, x in A], c, cp, src, None))
                    for k_, i_ in (("drc-entries", 1), ("lines-file", 2)):
                        if any(x[i_] is not None for x in have):
                            pfc = collections.Counter(x[i_] for x in have)
                            pfp = collections.Counter(x[i_] for x in haveP) if frp else None
                            # R157 (2): where the per-file value is unsettled in the from-runs or in the parent's
                            # from-runs, the path's elements with their values and their from-run / parent counters
                            els = None
                            if singletons(pfc) >= 3 or (pfp is not None and singletons(pfp) >= 3):
                                eks = ("drc-entry",) if k_ == "drc-entries" else LINE_KINDS
                                els = [(u, [value(r, x, u) for r, x in A], c, cp) for u, c, cp in units
                                       if unit_kind(u) in eks and unit_file(u) == f]
                            vs_read.append(("%s|%s" % (k_, f), [x[i_] for _, x in A], pfc, pfp, src, els))
            # R143 (the director RULES_GAPS 11-19 01:3x (i)): 2.3.4 on each entry of a moved type the run has and no
            # from-run has, once every file of the entry is read; excused, or a difference (2.3.6's VOID band as read)
            for u, r, v, c, uns_, f, T in cand:
                why_ = vs_allow(u, r, f, e, fr)
                if why_ is None:
                    status[(u, r.name)] = "excused"
                    vs_info["excused"].append(collections.OrderedDict([
                        ("unit", u), ("run", r.name), ("type", T), ("against", src), ("entry", eid)]))
                    continue
                d = diffs.setdefault(u, {"runs": [], "unsettled": uns_, "old": {str(k): n for k, n in c.items()},
                                         "new": {}, "against": src, "entry": eid, "allowance": {}})
                d["runs"].append(r.name)
                d["new"][r.name] = str(v)
                d.setdefault("allowance", {})[r.name] = "2.3.4 fails: " + why_
                n_diff += 1
            # R147 (the checker's 乙15): n_excused counts distinct entries; the runs each is excused in are named
            vs_info["n_excused"] = len(set(x["unit"] for x in vs_info["excused"]))
            vs_info["n_excused_runs"] = len(set(x["run"] for x in vs_info["excused"]))
            # round 2 (N1 (a), joint matching: the director 23:0x, the coordinator 23:1x (1)): an entry's files TOGETHER
            # equal the same files of ONE from-run, each whole after the plan's entries, as one set (as G1 (a) for
            # ref_stats and the row): vset-files|<file>+<file>..., over the files some from-run wrote (a file no
            # from-run wrote is vset-nofile above); a run lacking one of them shows it absent
            fw = [f for f in e["files"] if any(w.get(f, ABSENT) != ABSENT for w in W["from"])]
            if len(fw) >= 2 and arm_clean:
                u = "vset-files|%s" % "+".join(fw)

                def fsig(w):
                    return dig([[f, w.get(f, ABSENT)] for f in fw])
                c = collections.Counter(fsig(w) for w in W["from"])
                cp = collections.Counter(fsig(w) for w in W["parent"]) if frp else None
                vals = [fsig(W["arm"][r.name]) for r in arm_clean]
                for r, v in zip(arm_clean, vals):
                    if v in c:
                        status[(u, r.name)] = "same" if len(c) == 1 else "accepted"
                        continue
                    status[(u, r.name)] = "difference"
                    d = diffs.setdefault(u, {"runs": [], "unsettled": singletons(c) >= 3,
                                             "old": {str(k): n for k, n in c.items()}, "new": {}, "against": src,
                                             "entry": eid})
                    d["runs"].append(r.name)
                    d["new"][r.name] = v
                    n_diff += 1
                if shift_on:
                    vs_read.append((u, vals, c, cp, src, None))
            if not shift_on:
                # the coordinator 23:1x (3): per board, the reading of a new-arm from-set, and the units on which its
                # runs differ among themselves; NOISE (b) (00:3x (2)): every unit moved out of the whole set to 2.3;
                # R143 (01:3x (i) 4): each moved rule type named per board, and the entries 2.3.4 excuses
                mvf = [(f, moved[f]) for f in e["files"] if f in moved] if arm_clean else []
                mvl = [u for _, us in mvf for u in us]
                mvt = [collections.OrderedDict([("file", f), ("type", T), ("n", n)])
                       for f, _ in mvf for T, n in moved_t[f]]
                exc_ = [x for x in vs_info["excused"] if x["entry"] == eid]
                exu_ = collections.OrderedDict()
                for x in exc_:
                    exu_.setdefault(x["unit"], []).append(x["run"])
                vs_info.setdefault("readout", []).append(collections.OrderedDict([
                    ("entry", eid), ("from", src), ("n", len(fr)), ("shift_line", False),
                    ("text", "recompute files: membership in %d runs of %s, no shift line" % (len(fr), src_t)),
                    ("n_from_differ", len(differ)), ("from_differ", sorted(differ))]
                    + ([("from_differ_text", "its %d runs of %s differ among themselves on %d unit(s): %s" % (
                        len(fr), src_t, len(differ), ", ".join(sorted(differ))))] if differ else [])
                    + [("n_moved", len(mvl)), ("moved", mvl), ("moved_types", mvt)]
                    + ([("moved_text", "; ".join(
                        "rule type %s of %s: %d DRC entr(ies) out of the whole set (vset-files), read under 2.3.1 / "
                        "2.3.4 / 2.3.6 per unit: %s runs differ: %d runs" % (x["type"], x["file"], x["n"], src_t, len(fr))
                        for x in mvt))] if mvt else [])
                    + [("n_excused", len(exu_)), ("n_excused_runs", len(set(x["run"] for x in exc_)))]
                    + ([("excused_text", "%d DRC entr(ies) no run of %s wrote excused under 2.3.4, in %d run(s): %s" % (
                        len(exu_), src_t, len(set(x["run"] for x in exc_)),
                        "; ".join("%s in %s" % (u, ", ".join(rs)) for u, rs in exu_.items())))] if exc_ else [])))
            if n_diff:
                # check 乙10 (the coordinator 22:5x): the set named as it is
                vs_info["final"].append({"entry": eid, "from": src, "n": len(fr),
                                         "text": "2.3.1 extra controls not run; difference final at %d runs of %s" % (
                                             len(fr), src_t)})
        vs_info["n_no_counterpart"] = len(vs_info["no_counterpart"])
    # q2bd item 4 (the coordinator 20:4x (4)): changed on purpose, value checked. Every clean old run shows the named
    # old value and every clean run of the arm the named new one; any other pair is a difference (no VOID band)
    ch_info = None
    if ch_units:
        ch_info = {"n": len(ch_units), "n_bad_old": 0, "n_bad_new": 0, "units": collections.OrderedDict()}
        for uid, e in sorted(ch_units.items()):
            w = e["values"][bid]
            wo, wn = jtext(w["old"]), jtext(w["new"])
            bad_o = [o.name for o in old_clean if val(o, uid) != wo]
            bad_n = [r.name for r in arm_clean if val(r, uid) != wn]
            ch_info["n_bad_old"] += len(bad_o)
            ch_info["n_bad_new"] += len(bad_n)
            ch_info["units"][uid] = {"entry": ctx.eid[id(e)], "old": w["old"], "new": w["new"], "bad_old": bad_o,
                                     "bad_new": bad_n}
            rs = [r.name for r in arm_clean] if bad_o else bad_n
            if rs:
                diffs[uid] = {"runs": rs, "unsettled": False, "old": {str(k): n for k, n in oc(uid).items()},
                              "new": {r.name: str(val(r, uid)) for r in arm_clean if r.name in rs},
                              "want": {"old": wo, "new": wn}, "entry": ctx.eid[id(e)]}
    # R141 U2 (the director RULES_GAPS 11-19 00:4x): every clean old run's report holds no entry with 'excluded' or
    # 'comment' but excluded true with its own exclusion's comment (R148: parsed, equal), and every clean run of the arm no entry with
    # either key; otherwise a difference (an old run's: every run of the arm), no VOID band
    xc_info = None
    if xc_units:
        xc_info = {"units": collections.OrderedDict(), "n_bad_old": 0, "n_bad_new": 0}
        # R149 (甲6 (b) accepted, the director RULES_GAPS 11-19 03:2x): every group of the old runs' exclusions holding
        # more than one exclusion with differing comments, named (MULTISET_NOTE; R150: the director 04:0x's wording)
        mgs = {}
        for uid in xc_units:
            def xv(r):
                v = val(r, uid)
                try:
                    return json.loads(v) if isinstance(v, str) else None
                except ValueError:
                    return None
            bad_o = [o.name for o in old_clean if val(o, uid) is not None and not (xv(o) and xv(o)["bad"] == 0)]
            bad_n = [r.name for r in arm_clean if val(r, uid) is not None
                     and not (xv(r) and xv(r)["bad"] == 0 and xv(r)["excluded"] == 0)]
            xc_info["n_bad_old"] += len(bad_o)
            xc_info["n_bad_new"] += len(bad_n)
            xc_info["units"][uid] = {"bad_old": bad_o, "bad_new": bad_n}
            for o in old_clean:
                for g in (xv(o) or {}).get("multiset_groups") or []:
                    g2 = dict(g, file=unit_file(uid))
                    mgs.setdefault(jtext(g2), g2)
            rs = [r.name for r in arm_clean] if bad_o else bad_n
            if rs:
                diffs[uid] = {"runs": rs, "unsettled": False, "old": {str(k): n for k, n in oc(uid).items()},
                              "new": {r.name: str(val(r, uid)) for r in arm_clean if r.name in rs},
                              "want": {"old": "every entry with 'excluded' or 'comment': excluded true, comment (a JSON "
                                              "string) equal to the comment of one of its own exclusions in the "
                                              "board's .kicad_pro (\"\" a bare key's; per type and uuid set each "
                                              "exclusion used once, R149)",
                                       "new": "no entry with 'excluded' or 'comment'"}}
        xc_info["multiset_groups"] = [mgs[k] for k in sorted(mgs)]
        xc_info["n_multiset_groups"] = len(mgs)
    if vs_ents or ch_units or xc_units:
        diffs = collections.OrderedDict(sorted(diffs.items()))
    # q2bd item 1: the bounded calls' counts in every clean run of the arm
    bdc = None
    if ctx.bounded:
        bdc = {"runs_ok": 0, "runs_bad": 0, "runs": collections.OrderedDict()}
        for r in arm_clean:
            info = UU[r.name][1].get("bd_calls") or {}
            bdc["runs"][r.name] = info
            bdc["runs_ok" if all(x["ok"] for x in info.values()) else "runs_bad"] += 1
    # shift (2.3.5) and item 14's report, on units read per unit and on the per-file values of lines and entries
    shift_units = [u for u in sorted(universe) if unit_kind(u) not in LINE_KINDS and unit_kind(u) != "drc-entry"]
    shift_units += sorted(pf_units)
    shifts, report = [], []
    # the final 2.3.5 'after the extra controls' (:377) is met by the reading itself: a board is read once its extra
    # controls have ended (:392), the cap included. On a short or empty old arm the shift line is read too; a shift that
    # holds there is marked "FAIL without evidence: old arm short" / "... empty" (2.4.1, :404; u1_readout). Part 6 F-01:
    # R83 (the shift read only once the old arm had its clean runs) is withdrawn.
    # R157 (the director RULES_GAPS 11-19 23:4x (1) (2) (3), 11-20 01:2x (a) (b), 01:3x): (1) a unit that is unsettled
    # (2.3.6: 3 or more runs each showing a value no other shows) in the runs the line is read against is not read for
    # the shift line; :407 governs it. (2) Where that unit is a per-file value, each element of the path is read instead
    # (el_shift, SHIFT_PRED), and (b) an element shift against this line's own old runs asks for 10 more old runs while the
    # line has fewer than 50 clean old runs. (3) Every other unit as before
    shift_nr = []          # the read-out: each unit not read, against which runs, and its per-element reading
    el_mc = [False]        # (b): an element shift against the line's own old runs, below 50 clean old runs
    el_cache = {}

    def el_units(pf):
        """the element units of a per-file value's path, in sorted order: a report's entry units; a lines file's line,
        STAT and line-count units"""
        if not el_cache:
            el_cache[""] = []
            for u in sorted(universe):
                k = unit_kind(u)
                if k == "drc-entry":
                    el_cache.setdefault("drc-entries|%s" % unit_file(u), []).append(u)
                elif k in LINE_KINDS:
                    el_cache.setdefault("lines-file|%s" % unit_file(u), []).append(u)
        return el_cache.get(pf, [])

    def el_shift(u, vs, c):
        """R157 (2): an element on the shift line against the set's counter c. A DRC entry (01:2x (a)): every run of the
        arm has the file and each one's count of the entry (0 included) is a count at most SHIFT_PRED runs of the set
        show. A line, STAT line or the line count (01:3x): every run of the arm shows the one same value, not absent,
        and at most SHIFT_PRED runs of the set show it"""
        if not vs or any(v is None for v in vs):
            return False
        if unit_kind(u) == "drc-entry":
            return all(c.get(v or 0, 0) <= SHIFT_PRED for v in vs)
        return len(set(vs)) == 1 and vs[0] != ABSENT and c.get(vs[0], 0) <= SHIFT_PRED

    def shift_read(uid, vs, c, lst, against, els=None, own=False):
        """one unit on the shift line against the counter c of the set read against; els: a per-file value's elements
        as (unit, the arm's values, the set's counter), else None; own: the set is this line's old runs ((b))"""
        if singletons(c) < 3:
            # the final 2.3.5 (Part 4 V5): every new run shows values that at most one old run shows each (the new runs
            # need not agree on one value)
            if all(c.get(v, 0) <= 1 for v in vs):
                lst.append(uid)
            return
        ro = collections.OrderedDict([("unit", uid), ("against", against)])
        if els is not None:
            hit, n_el = [], 0
            for u, evs, ec in els:
                if any(v is None for v in evs):
                    continue
                n_el += 1
                if el_shift(u, evs, ec):
                    hit.append(u)
            lst.extend(hit)
            pe = collections.OrderedDict([("read", n_el), ("shift", hit), ("pred", SHIFT_PRED)])
            if own:
                pe["more_controls"] = bool(hit) and n_old < 50
                el_mc[0] = el_mc[0] or pe["more_controls"]
            ro["per_element"] = pe
        shift_nr.append(ro)

    for uid in shift_units:
        vs = [val(r, uid) for r in arm_clean]
        if not arm_clean or any(v is None for v in vs):        # P15: an empty old arm shows no value, so a shift holds
            continue
        c = oc(uid)
        n_read = sum(c.values())
        els = None
        if uid in pf_units and singletons(c) >= 3:
            els = [(u, [val(r, u) for r in arm_clean], oc(u)) for u in el_units(uid)]
        shift_read(uid, vs, c, shifts, "old", els, own=True)
        if n_read and all(10 * c.get(v, 0) < n_read for v in vs):
            report.append({"unit": uid, "values": {r.name: str(v) for r, v in zip(arm_clean, vs)},
                           "old_counts": {str(v): c.get(v, 0) for v in dict.fromkeys(vs)}, "old_runs": n_read})
    # the final 2.3.5 (Part 4 V6): the shift line and item 14's report read against the oldest kept PASS parent's old
    # runs too (every unit of this test, read in the parent's runs as in its own: a unit the parent's runs lack shows
    # no value there)
    shifts_parent = []
    if parent_old:
        for uid in shift_units:
            vs = [val(r, uid) for r in arm_clean]
            if not arm_clean or any(v is None for v in vs):
                continue
            pc = collections.Counter(v for v in (val(r, uid) for r in parent_old) if v is not None)
            n_read = sum(pc.values())
            els = None
            if uid in pf_units and singletons(pc) >= 3:         # R157: unsettled in the parent's own old runs (D1)
                els = [(u, [val(r, u) for r in arm_clean],
                        collections.Counter(v for v in (val(r, u) for r in parent_old) if v is not None))
                       for u in el_units(uid)]
            shift_read(uid, vs, pc, shifts_parent, "parent", els)
            if n_read and all(10 * pc.get(v, 0) < n_read for v in vs):
                report.append({"unit": uid, "against": "parent", "values": {r.name: str(v) for r, v in zip(arm_clean, vs)},
                               "old_counts": {str(v): pc.get(v, 0) for v in dict.fromkeys(vs)}, "old_runs": n_read})
    # fix round (check 甲2): the same lines on the value-set units, read against the entry's from-runs and the kept PASS
    # parent's runs of that segment and arm (a unit those runs lack shows no value there)
    for uid, vs, c, cp, src, vels in vs_read:
        for cc, lst, ag, j in ((c, shifts, src, 2), (cp, shifts_parent, "parent " + src, 3)):
            if cc is None:
                continue
            n_read = sum(cc.values())
            # R157: against the same runs (the from-runs; the parent's from-runs), the path's elements where the per-file
            # value is unsettled there. No more controls through (b): more old runs here do not change those sets (R136)
            els = [(x[0], x[1], x[j]) for x in vels] if vels is not None and singletons(cc) >= 3 else None
            shift_read(uid, vs, cc, lst, ag, els)
            if n_read and all(10 * cc.get(v, 0) < n_read for v in vs):
                report.append({"unit": uid, "against": ag, "values": {r.name: str(v) for r, v in zip(arm_clean, vs)},
                               "old_counts": {str(v): cc.get(v, 0) for v in dict.fromkeys(vs)}, "old_runs": n_read})
    # crash units (2.5.4): read on every old run the code ran to an end (clean or crash-touched); an old run the driver's
    # wall limit ended shows no kind (R37's strict half)
    old_kind_runs = [r for r in old_all if r.status in ("clean", "crash_touched")]
    old_kinds = set(k for r in old_kind_runs for k, _, _ in r.crashes)
    unseen = collections.defaultdict(list)
    for r in arm_all:
        for k, _, _ in r.crashes:
            if k not in old_kinds:
                if r.name not in unseen[k]:
                    unseen[k].append(r.name)
    unseen_runs = sorted(set(x for v in unseen.values() for x in v))
    # the final 2.5.4's one judged count line (Part 4 V7): the arm's share of crash-touched starts at least twice the
    # old arm's and at least 3 starts more than the old share would give: VOID ("crash rate moved"); exact in integers
    o_n, o_ct = len(old_all), sum(1 for r in old_all if r.status == "crash_touched")
    a_n, a_ct = len(arm_all), sum(1 for r in arm_all if r.status == "crash_touched")
    if o_n:
        moved = a_ct > 0 and a_ct * o_n >= 2 * o_ct * a_n and a_ct * o_n >= o_ct * a_n + 3 * o_n
    else:
        moved = a_ct >= 3
    crash_rate = {"old": [o_ct, o_n], arm: [a_ct, a_n], "moved": moved}
    # checks of the plan on this arm
    checks = collections.OrderedDict()
    reads_old = set()
    on = {arm: arm_clean, "old": old_clean} if arm == "new" else {arm: arm_clean}   # the identity line also reads old's
    for c in plan["checks"]:
        if c["arm"] not in on or c["segment"] != seg["name"]:
            continue
        b = c.get("boards", "all")
        bid = runs[0].info["board"] if runs else None
        if b != "all" and bid not in b:
            continue
        rs_ = on[c["arm"]]
        if not rs_:
            continue      # check Y5: a check with no clean run to read is not evaluated; the shortfall reads (2.5.3)
        if c["op"] == "one_old_run":
            # the final 1.11 (Part 4 V15): each run's values of the named units, taken together, equal the whole set
            # one clean old run wrote (a value set read as JUDGE_MERGED 1.9 reads one)
            pre = tuple(c["units"])

            def set_of(r):
                return jtext(sorted([u, str(val(r, u))] for u in universe if u.startswith(pre) and val(r, u) is not None))
            olds = set(set_of(o) for o in old_clean)
            checks[c["name"]] = all(set_of(r) in olds for r in rs_)
            reads_old.add(c["name"])
            continue
        if c["arm"] == "old" and c["op"] != "json_except":
            # Part 7 (the Part 6 check N15; MERGED:404): a json_except check compares the old copies with the expected
            # document, not with old values; it cannot hold only because old values are missing: its FAIL is evidence
            reads_old.add(c["name"])
        checks[c["name"]] = all(eval_check(r, c) for r in rs_)
    # run counts (2.1.1, 2.5.3)
    need = needs(plan, seg, [arm], state, old_clean, ctx_base)
    counts = {}
    for a, al, cl in (("old", old_all, old_clean), (arm, arm_all, arm_clean)):
        counts[a] = {"need": need[a], "cap": 3 * need[a], "started": len(al), "clean": len(cl),
                     "short": len(cl) < need[a], "over_cap": len(al) > 3 * need[a]}
    # the line (2.4.1)
    reasons = []
    N = len(arm_clean)
    for uid, d in diffs.items():
        k = len(d["runs"])
        if not d["unsettled"] and k > N / 2.0:
            reasons.append({"r": "FAIL:difference_majority", "unit": uid})
        elif d["unsettled"]:
            reasons.append({"r": "VOID:difference_unsettled", "unit": uid})
        else:
            reasons.append({"r": "VOID:difference_single", "unit": uid})
    for uid in shifts:
        reasons.append({"r": "FAIL:shift", "unit": uid})
    for uid in shifts_parent:
        reasons.append({"r": "FAIL:shift_parent", "unit": uid})
    # the final 2.4.4 (Part 4 V9): a unit an earlier FAIL or VOID test of this change showed, with the plan's statement
    # of what removes it, is a yes/no check with no VOID band: one new run outside the old set FAILs
    for e in earlier_units or []:
        # Part 6 F-10 (MERGED:431, :365): an entry the DRC allowance excuses is still a value no old run has
        rs_ = [r.name for r in arm_clean if status.get((e["unit"], r.name)) in ("difference", "excused")]
        if rs_:
            reasons.append({"r": "FAIL:earlier_unit", "unit": e["unit"], "runs": rs_, "test": e.get("test")})
    for n, ok in checks.items():
        if not ok:
            reasons.append({"r": "FAIL:check_false", "check": n, "reads_old": n in reads_old})
    # q2bd item 1 (the coordinator 20:0x (1)): more or fewer bounded calls (or their records) than named, in any one
    # clean run of the arm: a yes/no reading, no VOID band; it reads no old run (evidence)
    for rn, info in ((bdc or {}).get("runs") or {}).items():
        for eid, x in info.items():
            if not x["ok"]:
                reasons.append({"r": "FAIL:by_design_count", "run": rn, "entry": eid, "calls": x["calls"],
                                "named": x["named"], "records": x["records"]})
    for r in arm_clean:                       # R28 as confirmed 11-16; R29: any one counted run
        for pb in getattr(r, "planted_bad", []):
            reasons.append({"r": "FAIL:planted_records", "run": r.name, "record": pb})
    if counts[arm]["short"] and not counts["old"]["short"]:
        reasons.append({"r": "FAIL:arm_short"})
    if counts["old"]["short"]:
        reasons.append({"r": "VOID:old_short"})
    if len(unseen_runs) >= 2:
        reasons.append({"r": "FAIL:crash_kind", "kinds": dict(unseen)})
    elif len(unseen_runs) == 1:
        reasons.append({"r": "VOID:crash_kind", "kinds": dict(unseen)})
    if crash_rate["moved"]:
        reasons.append({"r": "VOID:crash_rate_moved", "old": crash_rate["old"], "arm": crash_rate[arm]})
    verdict = ("FAIL" if any(x["r"].startswith("FAIL") for x in reasons) else
               "VOID" if reasons else "PASS")
    u1 = u1_readout(reasons, counts, len(old_kind_runs))
    # 2.5.3: crash-touched runs are compared for information only (check C10): per run, the units whose value no clean
    # old run shows; never a reason
    info_ct = collections.OrderedDict()
    for r in old_all + arm_all:
        if r.status != "crash_touched" or not old_clean:
            continue
        Ur = run_units(r, ctx)[0]
        pr = set(f for f in r.files if not ctx.whole_drop(f))
        out_u = [u for u in sorted(universe | set(Ur)) if not u.startswith(("whole|", "row|", "handoff"))
                 and value_in(r, Ur, u, pr) is not None and value_in(r, Ur, u, pr) not in oc(u)]
        info_ct[r.name] = {"arm": r.arm, "units_outside_old_set": len(out_u), "first": out_u[:12]}
    noise = [{"unit": u, "values": {str(k): n for k, n in oc(u).items()}}
             for u in sorted(universe | pf_units) if len(oc(u)) > 1]
    files_ro = collections.OrderedDict()
    for f in allfiles:
        us = [u for u in universe if unit_file(u) == f]
        files_ro[f] = {"units": len(us), "multi_old": sum(1 for u in us if len(oc(u)) > 1)}
    drc_unique = {}
    allr = old_clean + arm_clean
    for f in allfiles:
        ents = [u for u in universe if unit_kind(u) == "drc-entry" and unit_file(u) == f]
        if not ents:
            continue
        per = {}
        for r in allr:
            n = 0
            for u in ents:
                c_ = val(r, u) or 0
                if c_ and all(not (val(x, u) or 0) for x in allr if x is not r):
                    n += c_
            per[r.name] = n
        drc_unique[f] = per
    return {
        "verdict": verdict, "reasons": reasons, "differences": diffs,
        "excused": {u: rs for u, rs in excused.items()}, "shift": shifts, "shift_report": report,
        "shift_parent": shifts_parent, "parent_old_runs": [r.name for r in parent_old],
        "unsettled": sorted([u for u in universe if unit_kind(u) not in LINE_KINDS and unit_kind(u) != "drc-entry"
                             and singletons(oc(u)) >= 3] + sorted(unsettled_pf)),
        "crash_unseen": [{"kind": k, "runs": v} for k, v in sorted(unseen.items())], "crash_rate": crash_rate,
        "checks": checks, "counts": counts,
        # Part 7 (F-15, the Part 6 check: fix now; MERGED:252, :365): an entry the allowance excuses is still a value
        # outside the old set (2.3.1), so it calls for more controls as a difference does. R136: a value-set difference
        # (read against another segment's runs, its "against") does not: more old runs here do not change that set, and
        # the driver's mc_want (no fetch) reads the line without it. R157 (the director RULES_GAPS 11-20 01:2x (b),
        # 01:3x): an element of an unsettled path that is a shift against this line's old runs calls for them too (2.1.1
        # 'on demand'; at 50 the shift is read as it stands)
        "needs_more_controls": bool((any("against" not in d for d in diffs.values()) or excused or unseen_runs
                                     or el_mc[0]) and n_old < 50),
        "by_design_active": [dig(e)[:12] + " " + (e.get("json") or e.get("stat") or ",".join(e["files"])) for e in act],
        "noise": noise, "files": files_ro, "drc_unique_entries": drc_unique,
        "unit_ids": sorted(universe | pf_units),
        "runs_read": {"old": [r.name for r in old_clean], arm: [r.name for r in arm_clean]},
        "u1": u1, "info_crash_touched": info_ct,
        **({"value_set": vs_info} if vs_info is not None else {}),
        **({"changed": ch_info} if ch_info is not None else {}),
        **({"excluded_check": xc_info} if xc_info is not None else {}),
        **({"by_design_calls": bdc} if bdc is not None else {}),
        **({"uuid_masked": uuid_info} if uuid_info is not None else {}),
        **({"uuid_not_masked": sorted(uuid_gaps, key=lambda x: (x["file"], x["where"]))} if uuid_gaps else {}),
        # R157: the units the shift line was not read on (unsettled in the runs read against), with each per-file
        # value's per-element reading; absent when the line has none (its bytes as before)
        **({"shift_unsettled": shift_nr} if shift_nr else {}),
    }


# the final 2.4.1's marks (Part 4 V4): "evidence" when the line does not compare with old values (a planted-record
# mismatch, a forced-arm check, a check that reads no old run); otherwise, with the old arm short, the line may hold only
# because old values are missing: "FAIL without evidence: old arm short" or "... old arm empty" (strict: every such line)
EVIDENCE = "evidence"
NO_EVIDENCE = "FAIL without evidence: old arm empty"
NO_EVIDENCE_SHORT = "FAIL without evidence: old arm short"


def u1_readout(reasons, counts, old_kind_runs):
    """the director's rulings of 2026-11-16, kept in this one place. U1: the old arm short while a FAIL line holds: the
    board FAILs (2.4.1, counted under 2.4.4), and the reading shows beside it the clean old runs reached, that 2.5.3
    alone would read VOID, and which FAIL line holds on which units. N3 (17:06) as the final text MERGED:404 words it:
    the same with no clean old run, and each FAIL line is marked: one that does not compare with old values (a false
    check that reads no old run, a planted record) is "evidence"; every other one, the crash-kind line included (it
    compares with the old runs' kinds; Part 6 F-11), "FAIL without evidence: old arm short" or "... old arm empty".
    The verdict is not split. Such a board is never set aside (set_aside_ok). N4: each line names its units: the unit, the check,
    the crash kinds with their runs, the planted record and how many elements matched. None when the case does not
    arise."""
    c = counts["old"]
    fails = [x for x in reasons if x["r"].startswith("FAIL")]
    if not c["short"] or not fails:
        return None
    lines = []
    for x in fails:
        # MERGED:404 (final): "evidence" when the line does not compare with old values (a planted-record mismatch, a
        # forced-arm check, a check that reads no old run); every other line, the crash-kind line included (it compares
        # with the old runs' kinds; Part 6 F-11, R67 rewritten under M87), "FAIL without evidence: old arm short" or
        # "... old arm empty" (no clean old run). old_kind_runs is kept in the read-out's counts, not in the mark
        if x["r"] in ("FAIL:check_false", "FAIL:planted_records", "FAIL:by_design_count") and not x.get("reads_old"):
            cls = EVIDENCE
        else:
            cls = NO_EVIDENCE_SHORT if c["clean"] else NO_EVIDENCE
        ln = {"r": x["r"], "class": cls}
        for k in ("unit", "check", "run", "kinds", "record"):
            if x.get(k) is not None:
                ln[k] = x[k]
        lines.append(ln)
    return {"old_clean": c["clean"], "old_need": c["need"], "old_started": c["started"], "void_without_fail": True,
            "old_kind_runs": old_kind_runs, "fail_lines": lines,
            "ruling": "final 2.4.1 (the director's U1 and N3 of 11-16): FAIL; counts under 2.4.4; never set aside (2.4.3)"}


def set_aside_ok(reasons):
    """2.4.3 with the U1 ruling: a board may be set aside only when no FAIL line holds on it and every reason is the
    old arm's shortfall"""
    return bool(reasons) and not any(r.startswith("FAIL") for r in reasons) and all(r == "VOID:old_short" for r in reasons)


def _is_drc_somewhere(UU, f):
    return any(UU[n][1]["file"].get(f, (None,))[0] == "drc" for n in UU)


def allowance(uid, r, old_clean, status, universe, comp, perfile, oc, UU, ctx):
    """2.3.4's four conditions for one entry member that no old run has"""
    f = unit_file(uid)
    # (1) the old runs' reports at that path differ from each other in their entries
    if len(oc("drc-entries|%s" % f)) <= 1:
        return False
    # (2) header and counts same or accepted
    for u in universe:
        if unit_file(u) == f and unit_kind(u) in ("drc-head", "drc-lists", "drc-count", "drc-track", "drc-board", "exists"):
            if status.get((u, r.name)) == "difference":
                return False
    # (4) the argument line of the kicad-cli call that wrote the report: one value over the old runs, the run's equal
    def call_for(run):
        out = None
        kc = kept_calls(run)
        num = UU[run.name][1].get("calls_num", list(range(len(kc))))     # q2bd: less the bounded calls left out
        for i, c in enumerate([kc[j] for j in num], 1):      # numbered as the call units are (R26; check Y2)
            if c["prog"] != "kicad-cli":
                continue
            a = [run.tok.str(x) for x in c["argv"]]
            for flag in ("-o", "--output"):
                if flag in a and a.index(flag) + 1 < len(a) and run.rel_of(a[a.index(flag) + 1]) == f:
                    out = (i, a)
        return out
    mine = call_for(r)
    if mine is None:
        return False
    olds = [call_for(o) for o in old_clean]
    if any(x is None for x in olds):
        return False
    lines = set(UU[o.name][0].get("call|%d" % x[0]) for o, x in zip(old_clean, olds))
    if len(lines) != 1 or UU[r.name][0].get("call|%d" % mine[0]) not in lines:
        return False
    # (3) every file the DRC read (the board, its .kicad_pro and .kicad_dru) same or accepted in all its units
    brd = r.rel_of(mine[1][-1])
    if brd is None:
        return False
    stem = brd[:-len(".kicad_pcb")] if brd.endswith(".kicad_pcb") else brd
    read = {brd, stem + ".kicad_pro", stem + ".kicad_dru"}
    for u in universe:
        if unit_file(u) in read and status.get((u, r.name)) == "difference":
            return False
    if "exists|%s" % brd not in UU[r.name][0]:
        return False
    return True


# ------------------------------------------------------------------------------------------------------------------
# the whole reading

def load_runs(bdir):
    rd = os.path.join(bdir, "runs")
    runs = [Run(os.path.join(rd, n)) for n in sorted(os.listdir(rd)) if os.path.isdir(os.path.join(rd, n))]
    runs.sort(key=lambda r: (r.start, r.name))
    return runs


def worst(vs):
    return "FAIL" if "FAIL" in vs else "VOID" if "VOID" in vs else "PASS"


def bind_runs(plan, runs, plan_sha, where):
    """check Y8: every run was made under this plan (its sha256), on its platform (2.6.1) and on its arm's commit
    (2.0.1); refused otherwise"""
    codes = {a["name"]: a["code"] for a in plan["arms"]}
    for r in runs:
        rs = r.info.get("plan_sha256")
        if plan_sha is not None and rs != plan_sha:
            raise q2plan.PlanError("%s %s: recorded plan sha256 %s, not this plan's %s" % (where, r.name, rs, plan_sha))
        if r.info.get("platform") != plan["platform"]:
            raise q2plan.PlanError("%s %s: run on platform %r, the plan's is %r (2.6.1)" % (
                where, r.name, r.info.get("platform"), plan["platform"]))
        want = plan["commits"].get(codes.get(r.arm, ""))
        if r.info.get("commit") != want:
            raise q2plan.PlanError("%s %s: code commit %r, the plan's %s commit is %r" % (
                where, r.name, r.info.get("commit"), codes.get(r.arm), want))


def extension_record(seg, bdir):
    """R150 (q2drive.py reread, the coordinator 04:2x): a board's 2.4.2 extension record in its STATE.json (the driver's
    extend: after_start, the last start number before the extension's runs, and the need after its increments) ->
    {after_start, need_before (the need the first reading read: old less 10 with KiCad, 2 without; each new arm less
    3), queued} or None"""
    st = jload(os.path.join(bdir, "STATE.json"), {}) or {}
    ex = st.get("extension") if isinstance(st, dict) else None
    if not isinstance(ex, dict) or not isinstance(ex.get("after_start"), int) or not isinstance(ex.get("need"), dict):
        return None
    return {"after_start": ex["after_start"], "queued": list(ex.get("queued") or []),
            "need_before": {a: int(n) - ((10 if seg["kicad"] else 2) if a == "old" else 3)
                            for a, n in ex["need"].items()}}


def first_view(runs, rec):
    """R150: the runs (or spacers) the first reading read: those started at or before the extension's after_start"""
    return runs if rec is None else [r for r in runs if isinstance(r.start, int) and r.start <= rec["after_start"]]


def read_board(plan, runs_dir, bid, plan_sha, parent, first=False):
    """Part 10 (the director 21:3x): q2cmp.read's part for one board, its segments, lines and runs, in the driver's
    process or in the board's read worker (q2drive.ReadPool; the plan's entries' notes then go back as the worker's
    REPORT). -> {bo, setup_failures, dropped, system, starts}; starts: each run's last quiet check sample as its RUN.json
    names it (start_load reads them against FOREIGN.log). R150 first (q2drive.py reread's first pass of a 2.4.2
    output): in a segment whose STATE.json holds the board's extension record, only the runs and spacers started at or
    before it, with the need before it (extension_record): what the driver's first reading read"""
    arms = {a["name"]: a for a in plan["arms"]}
    forced_arms = [a for a in arms if arms[a].get("forced")]
    ident_extra = [a for a in arms if a not in ("old", "new") and not arms[a].get("forced")]
    lines = ["new"] + ident_extra + forced_arms
    struck = {(s["board"], s["segment"]): s["by"] for s in plan.get("struck") or []}
    earlier = plan.get("earlier_tests") or []
    b = next(x for x in plan["boards"] if x["id"] == bid)
    sf, dropped, starts = [], [], []
    sysr = {"start_cores": [], "during_cores": [], "busy_cores": []}
    bid = b["id"]
    bo = {"target": b["target"], "segments": collections.OrderedDict(), "struck": [], "struck_kept": []}
    fetched = {}

    def fetch(sg_name, arm_name):
        """q2bd item 2: the clean runs of one arm in another segment on this board (a value_set entry's from), bound
        to the plan and classified as that segment reads them"""
        if (sg_name, arm_name) not in fetched:
            sg = next((s for s in plan["segments"] if s["name"] == sg_name), None)
            out = []
            bd_ = os.path.join(runs_dir, sg_name, bid)
            if sg is not None and not sg.get("skip") and os.path.isdir(os.path.join(bd_, "runs")):
                rs = load_runs(bd_)
                if first:
                    rs = first_view(rs, extension_record(sg, bd_))
                bind_runs(plan, rs, plan_sha, "%s %s" % (bid, sg_name))
                cb = Ctx(plan, sg)
                for r in rs:
                    if r.arm != arm_name:
                        continue
                    r._steps = [cb.step_of(c["prog"], [r.tok.str(a) for a in c["argv"]]) for c in (r.calls or [])]
                    classify(r, cb, arms.get(r.arm))
                    if r.status == "clean":
                        out.append(r)
            fetched[(sg_name, arm_name)] = out
        return fetched[(sg_name, arm_name)]

    def fetch_parent(sg_name, arm_name):
        """fix round (check 甲2): the clean runs of one arm in a segment on this board in the kept PASS parent's runs
        (the final 2.3.5's parent line on a value_set entry's from), classified as the segment reads them"""
        k_ = ("parent", sg_name, arm_name)
        if k_ not in fetched:
            sg = next((s for s in plan["segments"] if s["name"] == sg_name), None)
            out = []
            pb = os.path.join(parent[1], sg_name, bid)
            if sg is not None and os.path.isdir(os.path.join(pb, "runs")):
                cb = Ctx(plan, sg)
                for r in load_runs(pb):
                    if r.arm != arm_name:
                        continue
                    r._steps = [cb.step_of(c["prog"], [r.tok.str(a) for a in c["argv"]]) for c in (r.calls or [])]
                    classify(r, cb, arms.get(r.arm))
                    if r.status == "clean":
                        r.name = "parent/" + r.name
                        out.append(r)
            fetched[k_] = out
        return fetched[k_]
    for seg in plan["segments"]:
        if seg.get("skip"):
            continue
        if (bid, seg["name"]) in struck:
            if (bid, seg["name"]) in q2plan.struck_out(plan):
                bo["struck"].append(seg["name"])
                dropped.append("%s %s" % (bid, seg["name"]))
                continue
            bo["struck_kept"].append(seg["name"])     # another 2.1.3 line, or 2.7.2, keeps it in the test
        bdir = os.path.join(runs_dir, seg["name"], bid)
        if not os.path.isdir(os.path.join(bdir, "runs")):
            bo["segments"][seg["name"]] = {"missing": True}
            sf.append("%s %s: no runs" % (bid, seg["name"]))
            continue
        runs = load_runs(bdir)
        xrec = extension_record(seg, bdir) if first else None     # R150: reread's first pass
        runs = first_view(runs, xrec)
        bind_runs(plan, runs, plan_sha, "%s %s" % (bid, seg["name"]))
        ctx_base = Ctx(plan, seg)
        nopath = [r.name for r in runs if not isinstance(r.info.get("run_path"), str) or not r.info["run_path"]]
        if nopath:              # re-check N8: a run that records no run path cannot show 2.0.4's one fixed path
            sf.append("%s %s: %d run(s) record no run path (%s) (2.0.4)" % (
                bid, seg["name"], len(nopath), ", ".join(nopath[:6])))
        paths = sorted(set(str(r.info.get("run_path")) for r in runs if r.name not in nopath))
        if len(paths) > 1:      # 2.0.4: one fixed run path per board, for both arms (check C11)
            sf.append("%s %s: %d run paths %s, not one fixed path (2.0.4)" % (
                bid, seg["name"], len(paths), paths))
        for r in runs:
            r._steps = [ctx_base.step_of(c["prog"], [r.tok.str(a) for a in c["argv"]]) for c in (r.calls or [])]
            classify(r, ctx_base, arms.get(r.arm))
            system_of(r, sysr)
            q = r.info.get("quiet")
            starts.append({"segment": seg["name"], "board": bid, "run": r.name, "arm": r.arm, "start": r.start,
                           "quiet_last": q[-1] if isinstance(q, list) and q and isinstance(q[-1], dict) else None})
            if r.status == "no_record":
                sf.append("%s %s %s: no recorder list" % (bid, seg["name"], r.name))
            elif not seg["kicad"] and r.calls:
                sf.append("%s %s %s: the plan marks the segment as starting no KiCad process, "
                                             "the recorder lists %d (2.1.1; check C9)" % (bid, seg["name"], r.name, len(r.calls)))
            rewritten = set(seg.get("rewritten_inputs") or [])
            for fz in r.info.get("frozen") or []:
                if not (fz.get("before") == fz.get("source") == fz.get("after")):
                    sf.append("%s %s %s: frozen input %s changed" % (bid, seg["name"], r.name, fz["path"]))
                # the final 2.0.2 (Part 4 V12): the run's staged copy is found unchanged after the run, unless the
                # plan names the input as one the change rewrites on purpose (then it is an output, compared as such)
                nm = str(fz.get("path", "")).replace("\\", "/").split("/")[-1]
                if "staged" in fz and nm not in rewritten and str(fz["staged"]).split("/")[-1] not in rewritten \
                        and fz.get("staged_after") != fz.get("source"):
                    sf.append("%s %s %s: staged copy %s of frozen input %s changed by the run and "
                                                 "not named in rewritten_inputs (2.0.2)" % (
                                                     bid, seg["name"], r.name, fz["staged"], nm))
            if r.info.get("proc_rc") in ((seg.get("run") or {}).get("setup_rc") or []) and not r.info.get("driver_killed"):
                # P2 check P22: the helper said the run could not be set up (q2seg.py's 3: the tree lacks the
                # function or module); not an output two arms can share
                sf.append("%s %s %s: exit %s is in the segment's run.setup_rc: the run could "
                                             "not be set up" % (bid, seg["name"], r.name, r.info.get("proc_rc")))
            for m in r.rec_bad:
                sf.append("%s %s %s: recorder list: %s (P2 check P9)" % (bid, seg["name"], r.name, m))
            if plan["platform"] == "pc":
                # P2 check P11: on the PC the recorder puts each KiCad process in a job of its own, so a kill of the
                # recorder takes KiCad with it; a start line that does not say so is a set-up failure
                for i, c in enumerate(r.calls or []):
                    if c.get("job") is not True:
                        sf.append("%s %s %s: the recorder made no job for KiCad process %d (%s; "
                                                     "start line job %r; P2 check P11)" % (
                                                         bid, seg["name"], r.name, i + 1, c["prog"], c.get("job")))
            tr = r.info.get("tree")
            if isinstance(tr, dict) and tr.get("ended") is False:
                # P2 check P7 (2.0.4: its own process tree; runs of one board never overlap)
                sf.append(
                    "%s %s %s: its process tree had not ended %s s after its main process; the driver ended %s "
                    "(2.0.4)" % (bid, seg["name"], r.name, tr.get("waited_s"),
                                 [x.get("pid") for x in tr.get("left") or [] if isinstance(x, dict)]))
            if r.status == "clean":
                for m in run_units(r, ctx_base)[1]["setup"]:
                    sf.append("%s %s %s: %s" % (bid, seg["name"], r.name, m))
        if seg["kicad"] and runs and not any(r.calls for r in runs):
            # P2 check P20 (乙): 2.1.1 counts by "a segment in which a KiCad process starts"; the plan marks this one
            # so, and no run of the board recorded one (C9 is the other way round): a set-up failure
            sf.append("%s %s: no run recorded a KiCad process; the plan marks the segment as "
                                         "starting KiCad (2.1.1)" % (bid, seg["name"]))
        state = jload(os.path.join(bdir, "STATE.json"), {})
        if xrec is not None:
            state = dict(state, need=xrec["need_before"])       # R150: the need the first reading read
        so = {"runs": collections.OrderedDict((r.name, {"arm": r.arm, "start": r.start, "status": r.status,
                                                        "crashes": [k for k, _, _ in r.crashes]}) for r in runs),
              "crash_touched": [{"run": r.name, "arm": r.arm, "step": st, "status": k.split("|", 2)[2],
                                 "seconds": c.get("s")} for r in runs for k, c, st in r.crashes],
              "crash_counts": {a: sum(1 for r in runs if r.arm == a and r.status == "crash_touched") for a in arms},
              "lines": collections.OrderedDict()}
        spd = os.path.join(bdir, "spacers")
        if os.path.isdir(spd):
            # the final 2.5.3 (Part 4 V3): each spacer run of this board is kept and listed, read as an old run
            # (clean or crash-touched); it enters no old set and no reading
            so["spacers"] = collections.OrderedDict()
            for n in sorted(os.listdir(spd), key=lambda x: (len(x), x)):
                try:
                    sr = Run(os.path.join(spd, n))
                except ValueError:
                    so["spacers"][n] = "no RUN.json"
                    continue
                if not first_view([sr], xrec):
                    continue            # R150: a spacer of the extension, not in the first reading
                sr._steps = [ctx_base.step_of(c["prog"], [sr.tok.str(a) for a in c["argv"]]) for c in (sr.calls or [])]
                classify(sr, ctx_base, arms.get("old"))
                so["spacers"][n] = sr.status
            if xrec is not None and not so["spacers"]:
                del so["spacers"]
        pold = []
        if parent:
            pb = os.path.join(parent[1], seg["name"], bid)
            if os.path.isdir(os.path.join(pb, "runs")):
                for r in load_runs(pb):
                    if r.arm != "old":
                        continue
                    r._steps = [ctx_base.step_of(c["prog"], [r.tok.str(a) for a in c["argv"]]) for c in (r.calls or [])]
                    classify(r, ctx_base, arms.get("old"))
                    if r.status == "clean":
                        r.name = "parent/" + r.name
                        pold.append(r)
        eu = [dict(u, test=e["test"]) for e in earlier if e["verdict"] in ("FAIL", "VOID")
              for u in e.get("units") or [] if u["board"] == bid and u["segment"] == seg["name"]]
        for ln in lines:
            if ln != "new" and seg["name"] not in (arms[ln].get("segments") or [s["name"] for s in plan["segments"]]):
                continue        # a forced arm is read only in the segments it runs in
            ident = not arms[ln].get("forced")
            L = read_line(plan, seg, runs, ln, state, ctx_base, parent_old=pold if ident else None,
                          earlier_units=eu if ident else None, fetch=fetch,   # an arm with no runs here is short
                          fetch_parent=fetch_parent if ident and parent else None)
            so["lines"][ln] = L
            # fix round (甲3 (ii), the director RULES_GAPS 11-18 21:5x): a value-set difference is final at the plan's own
            # from-runs; the board's read-out says so, with their count N
            for x in (L.get("value_set") or {}).get("final") or []:
                bo.setdefault("value_set_final", []).append(collections.OrderedDict([
                    ("segment", seg["name"]), ("line", ln), ("entry", x["entry"]), ("from", x["from"]), ("n", x["n"]),
                    ("text", x["text"])]))
            # round 2 (N1 (a); the coordinator 23:1x (3)): the new-arm from-sets read for membership only, and the units
            # on which their runs differ among themselves
            for x in (L.get("value_set") or {}).get("readout") or []:
                bo.setdefault("value_set_readout", []).append(collections.OrderedDict(
                    [("segment", seg["name"]), ("line", ln)] + list(x.items())))
            for a, c in L["counts"].items():
                if c["over_cap"]:
                    sf.append("%s %s: arm %s started %d runs, over the cap %d" % (
                        bid, seg["name"], a, c["started"], c["cap"]))
        bo["segments"][seg["name"]] = so
    for ln in lines:
        vs = [s["lines"][ln]["verdict"] for s in bo["segments"].values() if "lines" in s and ln in s["lines"]]
        miss = [n for n, s in bo["segments"].items() if s.get("missing")]
        bo["verdict" if ln == "new" else "verdict_" + ln] = worst(vs + (["VOID"] if miss else [])) if vs or miss else None
    return {"bo": bo, "setup_failures": sf, "dropped": dropped, "system": sysr, "starts": starts}


def coverage_board(plan, runs_dir, bid, bo):
    """R150 (C6; the per-board reading, the director RULES_GAPS 11-19 03:2x): each coverage entry naming this board,
    read on this board alone: its line (its arm's, else new) reads PASS and its evidence holds on every run the line read
    of its arm (2.1.4, 2.5.5). The combine marks a function covered from these (and, for a crash path, the forced line's
    verdict). -> {entry index (str): true | false | {"error": ...}}"""
    ev = collections.OrderedDict()
    for i, c in enumerate(plan["coverage"]):
        if c["board"] != bid:
            continue
        so = (bo.get("segments") or {}).get(c["segment"]) or {}
        ln = c["arm"] if c["arm"] in so.get("lines", {}) else "new"
        L = (so.get("lines") or {}).get(ln)
        if not L or L["verdict"] != "PASS":
            ev[str(i)] = False
            continue
        try:
            rd = os.path.join(runs_dir, c["segment"], c["board"])
            runs = {r.name: r for r in load_runs(rd)}
            cl = [runs[n] for n in L["runs_read"].get(c["arm"], [])]
            for r in cl:
                r._steps = [Ctx(plan, next(s for s in plan["segments"] if s["name"] == c["segment"])).step_of(
                    x["prog"], [r.tok.str(a) for a in x["argv"]]) for x in (r.calls or [])]
            ev[str(i)] = bool(cl and all(eval_check(r, c["evidence"]) for r in cl))
        except Exception as e:  # noqa: BLE001  (raised in the combine, where the reading before R150 raised it)
            ev[str(i)] = {"error": "%s: %s" % (type(e).__name__, e)}
    return ev


def board_job(plan, runs_dir, bid, plan_sha, parent, out_path=None, first=False):
    """R150 (the per-board reading; the director RULES_GAPS 11-19 03:2x: 'Each board's reading is a pure function of
    that board's stored runs'): one board's output, its reading (read_board), the plan entries' notes it made (REPORT,
    check Y4), its coverage evidence (C6) and its changed hunks' traced runs (C7), as JSON text (UTF-8). The combine
    (read) reads only these, the same in the driver's own process (driver.read_workers 0) and in a read worker.
    out_path: the text is written there (a new file, then renamed into place) and {path, sha256, bytes} returned;
    else {text}. first: reread's first pass (read_board)"""
    REPORT.clear()
    r = read_board(plan, runs_dir, bid, plan_sha, parent, first=first)
    r["report"] = collections.OrderedDict(
        (eid, {"removed": sorted(v["removed"]), "bools": v["bools"]}) for eid, v in sorted(REPORT.items()))
    REPORT.clear()
    r["coverage"] = coverage_board(plan, runs_dir, bid, r["bo"])
    r["hunks"] = read_hunks(plan, runs_dir, bid)
    r["board"] = bid
    text = json.dumps(r, ensure_ascii=False, separators=(",", ":"))
    if out_path is None:
        return {"text": text}
    b = text.encode("utf-8")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = out_path + ".part"
    with open(tmp, "wb") as f:
        f.write(b)
    os.replace(tmp, out_path)
    return {"path": out_path, "sha256": sha(b), "bytes": len(b)}


def board_output(got):
    """a board_job result -> the board's output, read from its JSON (the combine's only input from a board)"""
    if "text" in got:
        return json.loads(got["text"])
    with open(got["path"], "rb") as f:
        b = f.read()
    if "sha256" in got and sha(b) != got["sha256"]:
        raise RuntimeError("%s: sha256 %s, its board job wrote %s" % (got["path"], sha(b), got["sha256"]))
    return json.loads(b.decode("utf-8"))


def read(plan, runs_dir, selftest=None, trees=None, plan_sha=None, board_reader=None, read_dir=None, reuse=None,
         first=False):
    """trees: the folder holding the test's code trees old/ and new/ (default <runs_dir>/../code, the driver's layout);
    read only for a by-design function entry. plan_sha: the sha256 of the plan's bytes (the gate's); every run must
    record it (check Y8). selftest: the 2.4.5 result; None or any ok other than true makes the test VOID (check Y10).
    R150 (the per-board reading): each board's output (board_job) is made here (board_reader None) or by board_reader
    (q2drive.ReadPool: the board's read worker), written under read_dir/<board>.json when read_dir is given; reuse
    {board: an earlier output's path} takes that output as it is (2.4.2's second reading: a board not extended). The
    rest is the combine, the only step that reads more than one board, and it reads only the boards' outputs (C1-C8).
    first: q2drive.py reread's first pass of a 2.4.2 output (read_board)"""
    REPORT.clear()
    # q2bd item 6 (the director's 19:3x addendum and 20:1x (6); check 丙2): the 1.11 plan's by-design list is the named
    # list, and outside 1.11 the round-3 kinds are refused (check 甲1); the comparator refuses
    # any other entry too, whatever the gate let through
    bad = q2plan.allow_111_errors(plan)
    if bad:
        raise q2plan.PlanError("; ".join(bad))
    if any(e.get("mode") == "function" for e in plan["by_design"]):
        load_functions(plan, trees or os.path.join(os.path.dirname(os.path.abspath(runs_dir)), "code"))
    arms = {a["name"]: a for a in plan["arms"]}
    forced_arms = [a for a in arms if arms[a].get("forced")]
    # the final 1.11 (Part 4 V15): an arm other than old and new with no forced pattern (e.g. a second sign-off arm
    # reading the pin) is an identity line of its own, read against the old runs and counted in the test's verdict
    ident_extra = [a for a in arms if a not in ("old", "new") and not arms[a].get("forced")]
    lines = ["new"] + ident_extra + forced_arms
    struck = {(s["board"], s["segment"]): s["by"] for s in plan.get("struck") or []}
    dropped = []      # struck boards left out of the test (check Y6: in by 2.1.3 (a) alone, not a target)
    out = {"boards": collections.OrderedDict(), "setup_failures": [], "fixture": plan.get("fixture")}
    sysr = {"start_cores": [], "during_cores": [], "busy_cores": []}     # P2 check P5 (rule 6)
    # the final 2.3.5 / 2.4.4 (Part 4 V6, V9): earlier tests on overlapping changed functions. The oldest PASS parent
    # kept on this platform (its runs folder, absolute or relative to this test's output folder, exists) gives old runs
    # for the shift line; an earlier FAIL or VOID test of the change gives its units, or its verdict stands
    earlier = plan.get("earlier_tests") or []
    out_dir = os.path.dirname(os.path.abspath(runs_dir))
    parent = None
    for e in sorted([e for e in earlier if e["verdict"] == "PASS" and e["platform"] == plan["platform"]],
                    key=lambda x: x["t0"]):
        pr = e["runs"] if os.path.isabs(e["runs"]) else os.path.join(out_dir, *e["runs"].replace("\\", "/").split("/"))
        if os.path.isdir(pr):
            parent = (e, pr)
            break
    out["parent"] = {"test": parent[0]["test"], "t0": parent[0]["t0"], "runs": parent[1]} if parent else None
    out["parents_not_kept"] = [e["test"] for e in earlier if e["verdict"] == "PASS" and (not parent or e is not parent[0])
                               and e["t0"] <= (parent[0]["t0"] if parent else "~")]
    # Part 10: one board at a time here, or each in its read worker (board_reader), merged in the plan's board order.
    # R150: each board's output is its JSON (board_job); the combine below reads only those
    reuse = reuse or {}
    calls = [(b["id"], ("read_board", runs_dir, b["id"], plan_sha, parent,
                        os.path.join(read_dir, b["id"] + ".json") if read_dir else None, first))
             for b in plan["boards"] if b["id"] not in reuse]
    if board_reader is None:
        got = [board_job(plan, *args[1:]) for _, args in calls]
    else:
        got = board_reader(plan, calls)
    got = dict(zip([bid for bid, _ in calls], got))
    res = [board_output(got[b["id"]] if b["id"] in got else {"path": reuse[b["id"]]}) for b in plan["boards"]]
    del got
    for r in res:
        for eid, rep in r["report"].items():
            R_ = REPORT.setdefault(eid, {"removed": set(), "bools": 0})
            R_["removed"].update(rep["removed"])
            R_["bools"] += rep["bools"]
    starts = []
    for b, r in zip(plan["boards"], res):
        out["boards"][b["id"]] = r["bo"]
        out["setup_failures"].extend(r["setup_failures"])
        dropped.extend(r["dropped"])
        for k_, v_ in r["system"].items():
            sysr[k_].extend(v_)
        starts.extend(r.get("starts") or [])
    # condition 7 (the director 11-18 09:36): each arm's load at its runs' starts, a record only
    out["start_load"] = start_load(plan, starts, os.path.join(out_dir, "FOREIGN.log"))
    # what each plan entry left out (check Y4), for 2.2.7's checker; an ignore entry that left out a true/false value
    # is a set-up failure (2.2.9: a verdict field is never ignored)
    out["ignore_report"], out["by_design_report"] = [], []
    for eid in sorted(REPORT, key=lambda x: (x.split("[")[0], int(x.split("[")[1].rstrip("]")))):
        kind, i = eid.split("[")[0], int(eid.split("[")[1].rstrip("]"))
        e = plan[kind][i]
        row = {"entry": i, "class": e.get("class") or e.get("mode"), "source": e.get("source"),
               "removed": sorted(REPORT[eid]["removed"]), "bools": REPORT[eid]["bools"]}
        (out["ignore_report"] if kind == "ignore" else out["by_design_report"]).append(row)
        if kind == "ignore" and REPORT[eid]["bools"]:
            out["setup_failures"].append("ignore[%d] left out %d true/false value(s) (2.2.9)" % (i, REPORT[eid]["bools"]))
    out["setup_failures"] = sorted(set(out["setup_failures"]))
    # P2 check P5 (RUN_RECORDS.md rule 6): the read-out states System's cores at the start of the runs (the quiet
    # checks) and during them (the driver's samples at each run's start and end), with the machine's busy cores
    out["system"] = {k: ([min(v), max(v)] if v else None) for k, v in sysr.items()}
    out["system"]["runs"] = len(sysr["during_cores"])
    # the test (2.4.3)
    tests = {}
    for ln in lines:
        key = "verdict" if ln == "new" else "verdict_" + ln
        bv = {bid: bo.get(key) for bid, bo in out["boards"].items() if bo.get(key)}
        qual = []
        for bid, v in bv.items():
            if v != "VOID" or out["boards"][bid]["target"]:
                continue
            rs = [x["r"] for s in out["boards"][bid]["segments"].values() if "lines" in s and ln in s["lines"]
                  for x in s["lines"][ln]["reasons"]]
            if set_aside_ok(rs):
                qual.append(bid)
        aside = qual if len(qual) <= 2 else []
        # check Y10: no self-test result, or one that did not pass, is not a pass (2.4.3, 2.4.5)
        st_fail = bool(out["setup_failures"]) or selftest is None or selftest.get("ok") is not True
        if "FAIL" in bv.values():
            v = "FAIL"
        elif any(v == "VOID" and b not in aside for b, v in bv.items()) or st_fail:
            v = "VOID"
        else:
            v = "PASS"
        tests[ln] = {"verdict": v, "set_aside": aside, "set_aside_qualified": qual, "boards": bv}
    # coverage (2.1.4, 2.5.5); R150 (C6): each entry's evidence from its board's output (coverage_board), a crash path's
    # forced line verdict across the boards here
    fv = worst([tests[a]["verdict"] for a in forced_arms]) if forced_arms else None
    cev = {}
    for r in res:
        for i, v in (r.get("coverage") or {}).items():
            cev[int(i)] = v
    covered, notc = [], []
    for fn in plan["changed_functions"]:
        ok = False
        for i, c in enumerate(plan["coverage"]):
            if c["function"] != fn["name"]:
                continue
            v = cev.get(i, False)
            if isinstance(v, dict):
                raise RuntimeError("coverage[%d] (board %s): its evidence could not be read: %s" % (
                    i, c["board"], v.get("error")))
            if v:
                ok = not fn["crash_path"] or fv == "PASS"
            if ok:
                break
        (covered if ok else notc).append(fn["name"])
    out["test"] = {"verdict": worst([tests[a]["verdict"] for a in ["new"] + ident_extra]),
                   "identity_lines": ["new"] + ident_extra, "set_aside": tests["new"]["set_aside"],
                   "forced_verdict": fv, "lines": tests, "setup_failures": out["setup_failures"],
                   "selftest": selftest, "covered": covered, "not_covered": notc,
                   "struck": sorted(dropped),
                   "struck_kept": sorted("%s %s" % (b, s) for (b, s) in struck if "%s %s" % (b, s) not in dropped)}
    # the final 2.1.4 (Part 4 V14): the changed hunks and their traced runs; a hunk no run executed is listed, and a PASS
    # does not cover it
    hk = sorted((h for r in res for h in r.get("hunks") or []), key=lambda h: h["hunk"])     # R150 (C7)
    if [h["hunk"] for h in hk] != list(range(1, len(plan.get("changed_hunks") or []) + 1)):
        raise q2plan.PlanError("changed_hunks: a hunk's board is not a board of the plan (2.1.4)")
    out["test"]["hunks"] = hk
    out["test"]["hunks_not_executed"] = [h for h in out["test"]["hunks"] if not h["executed"]]
    # the final 2.4.4 (Part 4 V9): every read-out states how many tests the change has had (this one and every earlier
    # FAIL or VOID test of it the plan names); an earlier test named without the statement of what removes its units
    # keeps its verdict for the new diff
    fv_earlier = [e for e in earlier if e["verdict"] in ("FAIL", "VOID")]
    standing = [e for e in fv_earlier if "units" not in e]
    out["test"]["tests_of_change"] = 1 + len(fv_earlier)
    out["test"]["earlier_standing"] = [{"test": e["test"], "verdict": e["verdict"]} for e in standing]
    if standing:
        out["test"]["verdict_of_runs"] = out["test"]["verdict"]
        out["test"]["verdict"] = worst([out["test"]["verdict"]] + [e["verdict"] for e in standing])
    if plan.get("fixture"):
        # P2 check P13: a fixture plan's reading is no test: its verdict field says FIXTURE; what the reading gave is
        # kept as fixture_verdict
        out["test"]["fixture_verdict"] = out["test"]["verdict"]
        out["test"]["verdict"] = "FIXTURE"
    out["test"]["line"] = verdict_line(out)
    return out


def read_hunks(plan, runs_dir, bid=None):
    """the final 2.1.4 (Part 4 V14): per changed hunk i its traced run <runs>/<seg>/<board>/traced/hunk_<i> (kept, in no
    old or new set): a Python hunk is executed when the run's trace.json (q2trace.py, the segment's own process) or one
    of its trace/<pid>.json (q2tracesite.py, Part 5 V14b: the Python processes the segment started) lists a line of
    it; a Rust hunk when its counter check holds on the run. R150 (C7): bid, the hunks of that board only (its part of
    the per-board reading). -> [{hunk, file, lines, lang, board, segment, arm, run, executed, lines_hit, children, ...}]"""
    out = []
    for i, h in enumerate(plan.get("changed_hunks") or [], 1):
        if bid is not None and h["board"] != bid:
            continue
        d = os.path.join(runs_dir, h["segment"], h["board"], "traced", "hunk_%d" % i)
        row = {"hunk": i, "file": h["file"], "lines": h["lines"], "lang": h["lang"], "board": h["board"],
               "segment": h["segment"], "arm": h["arm"], "if_not_run": h.get("if_not_run"), "run": None,
               "executed": False}
        changed = set(h.get("new_lines") or range(h["lines"][0], h["lines"][1] + 1))
        if h.get("new_lines"):
            row["new_lines"] = list(h["new_lines"])
        try:
            tr = Run(d) if os.path.isdir(d) else None       # Part 8: a kept traced run's files are in the store
        except ValueError:
            tr = None
        if tr is None:
            row["why"] = "no traced run"
            out.append(row)
            continue
        row["run"] = "%s/%s/traced/hunk_%d" % (h["segment"], h["board"], i)
        if h["lang"] == "python":
            t = tr.jload_rel("trace.json")
            got = set(x for x in ((t or {}).get("files") or {}).get(h["file"]) or [] if isinstance(x, int))
            # Part 5 V14b: the segment's Python child processes, one <run>/trace/<pid>.json each (q2tracesite.py)
            procs = []
            for n in tr.listdir_rel("trace"):
                pt = tr.jload_rel("trace/" + n) if n.endswith(".json") else None
                if not isinstance(pt, dict):
                    continue
                pl = set(x for x in (pt.get("files") or {}).get(h["file"]) or [] if isinstance(x, int))
                got |= pl
                av = pt.get("argv") or []
                procs.append({"pid": pt.get("pid"), "argv": [str(x) for x in av[:3]], "ended": pt.get("ended"),
                              "main": pt.get("handed_to_q2trace") is True,
                              "lines_hit": sorted(x for x in pl if x in changed)})
            row["children"] = procs
            # q2bd (the coordinator 20:0x item 4): only the hunk's changed new-side lines count; a traced line inside
            # [first, last] that the change did not touch does not (a fixture plan without new_lines: every line)
            row["lines_hit"] = sorted(x for x in got if x in changed)
            row["span_hit"] = sorted(x for x in got if h["lines"][0] <= x <= h["lines"][1])
            row["executed"] = bool(row["lines_hit"])
            if t is None:
                row["why"] = "the traced run wrote no trace.json"
        else:
            try:
                row["executed"] = bool(eval_check(tr, h["counter"]))
            except (ValueError, KeyError) as e:
                row["why"] = "counter not read: %r" % (e,)
        out.append(row)
    return out


# ------------------------------------------------------------------------------------------------------------------
# the planted-change self-test (final 2.4.5; Part 5)

PLANT_FOR_KIND = {"pcb": "pcb_move_1nm", "drc": "drc_type_rename", "json": "json_leaf", "jsonl": "json_leaf",
                  "lines": "line_change"}
PLANT_MARK = "q2planted"
COORD_HEADS = ("start", "end", "at", "xy", "center", "mid")


def _first_leaf(doc, path=()):
    if isinstance(doc, dict):
        for k, v in doc.items():
            r = _first_leaf(v, path + (k,))
            if r is not None:
                return r
        return None
    if isinstance(doc, list):
        for i, v in enumerate(doc):
            r = _first_leaf(v, path + (i,))
            if r is not None:
                return r
        return None
    return path


def _pointer_path(doc, ptr):
    """an RFC 6901 pointer to a leaf of doc -> the path as keys and indexes, or None"""
    if not isinstance(ptr, str) or not ptr.startswith("/"):
        return None
    cur, path = doc, ()
    for p in ptr[1:].split("/"):
        p = p.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict) and p in cur:
            cur, path = cur[p], path + (p,)
        elif isinstance(cur, list) and p.isdigit() and int(p) < len(cur):
            cur, path = cur[int(p)], path + (int(p),)
        else:
            return None
    return None if isinstance(cur, (dict, list)) else path


def copper_zone(rec):
    """Part 7 (the Part 6 check N5; MERGED:436 'one copper record moved 1 nm'): a top-level zone record of a
    .kicad_pcb is a copper zone when it is no rule area (no keepout or rule_area form) and its layer, or one of its
    layers, is a copper layer (a name ending .Cu, or *.Cu)"""
    if re.search(r"\((keepout|rule_area)\b", rec):
        return False
    lay = re.search(r"\((layer|layers)((?:\s+\"[^\"]*\"|\s+[^\s()]+)+)\s*\)", rec)
    if not lay:
        return False
    names = [x.strip('"') for x in re.findall(r"\"[^\"]*\"|[^\s()]+", lay.group(2))]
    return any(n.endswith(".Cu") for n in names)


def _plant(b, e):
    """the planted change of entry e on a file's bytes -> (new bytes, what was changed); ValueError when it cannot be
    made. pcb_move_1nm: the first coordinate number of the first top-level record named e.record, a copper record
    (segment, arc, via, zone; a zone only when copper_zone: no rule area, a copper layer, Part 7 N5; none named: not
    made, Part 6 F-12) moved +0.000001 mm (1 nm); drc_type_rename: the first DRC entry's type + '_q2planted'; json_leaf: the leaf
    at e.json (the first leaf if none is named): a string + '_q2planted', true/false flipped, a number + 1, null a string;
    line_change: line e.line (1 if none) + ' q2planted'; raw_byte: byte e.byte (the middle one if none) XOR 1"""
    import decimal
    k = e["kind"]
    if k == "raw_byte":
        i = int(e.get("byte", len(b) // 2))
        if not 0 <= i < len(b):
            raise ValueError("byte %d outside the file's %d bytes" % (i, len(b)))
        return b[:i] + bytes([b[i] ^ 1]) + b[i + 1:], {"byte": i}
    text = b.decode("utf-8")
    if k == "line_change":
        ls = text.split("\n")
        n = int(e.get("line", 1))
        if not 1 <= n <= len(ls) or (n == len(ls) and ls[-1] == ""):
            raise ValueError("line %d outside the file" % n)
        cr = ls[n - 1].endswith("\r")
        ls[n - 1] = (ls[n - 1][:-1] if cr else ls[n - 1]) + " " + PLANT_MARK + ("\r" if cr else "")
        return "\n".join(ls).encode("utf-8"), {"line": n}
    if k == "pcb_move_1nm":
        if e.get("record") not in q2plan.COPPER_RECORDS:
            # Part 6 F-12 (MERGED:436 "one copper record moved 1 nm"): the entry names the copper record it moves
            raise ValueError("pcb_move_1nm names a copper record (%s), not %r" % (", ".join(q2plan.COPPER_RECORDS),
                                                                                  e.get("record")))
        top = sexpr_spans(text, 0, len(text))
        if not top or len(top) != 1:
            raise ValueError("not one root form")
        r0, r1 = top[0]
        for a, b_ in sexpr_spans(text, r0 + 1, r1 - 1) or []:
            name = text[a + 1:b_].split(None, 1)[0].rstrip(")") if b_ - a > 1 else ""
            if name != e["record"]:
                continue
            if name == "zone" and not copper_zone(text[a:b_]):
                continue    # Part 7 (the Part 6 check N5; MERGED:436 'one copper record'): a rule area or a non-copper zone
            m = re.compile(r"\((%s)\s+(-?[0-9]+(?:\.[0-9]+)?)" % "|".join(COORD_HEADS)).search(text, a, b_)
            if not m:
                continue
            old = m.group(2)
            new = str(decimal.Decimal(old) + decimal.Decimal("0.000001"))
            return (text[:m.start(2)] + new + text[m.end(2):]).encode("utf-8"), {
                "record": name, "at": m.group(1), "from": old, "to": new}
        raise ValueError("no top-level %s record with a coordinate" % e["record"])
    doc = json.loads(text)
    if k == "drc_type_rename":
        for L in LISTS:
            for x in doc.get(L) or [] if isinstance(doc, dict) else []:
                if isinstance(x, dict) and isinstance(x.get("type"), str):
                    old = x["type"]
                    x["type"] = old + "_" + PLANT_MARK
                    return json.dumps(doc, indent=2).encode("utf-8"), {"list": L, "from": old, "to": x["type"]}
        raise ValueError("no DRC entry with a type")
    if k == "json_leaf":
        path = _pointer_path(doc, e["json"]) if e.get("json") else _first_leaf(doc)
        if path is None:
            raise ValueError("no leaf at %r" % e.get("json"))
        cur = doc
        for p in path[:-1]:
            cur = cur[p]
        old = cur[path[-1]] if path else doc
        if isinstance(old, bool):
            new = not old
        elif isinstance(old, (int, float)):
            new = old + 1
        elif isinstance(old, str):
            new = old + "_" + PLANT_MARK
        else:
            new = PLANT_MARK
        if not path:
            doc = new
        else:
            cur[path[-1]] = new
        return json.dumps(doc, indent=1).encode("utf-8"), {"path": list(path), "from": old, "to": new}
    raise ValueError("unknown kind %r" % k)


def _st_runs(plan, runs_dir, first=False):
    """the self-test's reader of one board's runs in one segment, classified, with its STATE.json (each loaded once).
    R150 first: reread's first pass of a 2.4.2 output, the runs and need before the extension (read_board)"""
    arms = {a["name"]: a for a in plan["arms"]}
    segs = {s["name"]: s for s in plan["segments"] if not s.get("skip")}
    loaded = {}

    def board_runs(sg, bid):
        if (sg, bid) not in loaded:
            bdir = os.path.join(runs_dir, sg, bid)
            rs = load_runs(bdir) if os.path.isdir(os.path.join(bdir, "runs")) else []
            xrec = extension_record(segs[sg], bdir) if first and rs else None
            rs = first_view(rs, xrec)
            ctx = Ctx(plan, segs[sg])
            for r in rs:
                r._steps = [ctx.step_of(c["prog"], [r.tok.str(a) for a in c["argv"]]) for c in (r.calls or [])]
                classify(r, ctx, arms.get(r.arm))
            state = jload(os.path.join(bdir, "STATE.json"), {})
            if xrec is not None:
                state = dict(state, need=xrec["need_before"])
            loaded[(sg, bid)] = (rs, ctx, state)
        return loaded[(sg, bid)]
    return board_runs


def _st_row(i, e):
    return {"entry": i, "segment": e.get("segment"), "kind": e.get("kind"), "file": e.get("file"), "board": None,
            "source": None, "copy": None, "planted": None, "detected": False, "differences": [], "why": None}


def selftest_probe(plan, runs_dir, bid, first=False):
    """R150 (C4; the per-board reading): what the self-test's choices need of one board alone: per segment run, its
    first clean old run (the file kinds are read on the plan's first board that has one); per planted entry that may take
    this board (it names none, or this one), its first clean old run holding the entry's file in the entry's segment.
    -> {"board", "olds": {segment: run name | None}, "cand": {entry no. (str): run name | None}}"""
    segs = [s["name"] for s in plan["segments"] if not s.get("skip")]
    board_runs = _st_runs(plan, runs_dir, first)
    olds = collections.OrderedDict()
    for sg in segs:
        rs, _, _ = board_runs(sg, bid)
        o = [r for r in rs if r.arm == "old" and r.status == "clean"]
        olds[sg] = o[0].name if o else None
    cand = collections.OrderedDict()
    for i, e in enumerate(plan.get("planted") or [], 1):
        sg = e.get("segment")
        if sg not in segs or e.get("board") not in (None, bid):
            continue
        rs, _, _ = board_runs(sg, bid)
        c = [r for r in rs if r.arm == "old" and r.status == "clean" and e["file"] in r.files]
        cand[str(i)] = c[0].name if c else None
    return {"board": bid, "olds": olds, "cand": cand}


def selftest_board(plan, runs_dir, work, bid, kinds_segs, entry_nos, first=False):
    """R150 (C4): the self-test's work on one board: the compared file kinds of each segment in kinds_segs (its first
    clean old run's), and each planted entry in entry_nos made on its first clean old run holding the file and read
    against this board's old runs (2.4.5, R20). -> {"board", "kinds": {segment: {board, run, files}}, "rows": {entry no.
    (str): row}}"""
    import shutil
    import stat
    arms = {a["name"]: a for a in plan["arms"]}
    segs = {s["name"]: s for s in plan["segments"] if not s.get("skip")}
    entries = plan.get("planted") or []
    board_runs = _st_runs(plan, runs_dir, first)
    out = {"board": bid, "kinds": collections.OrderedDict(), "rows": collections.OrderedDict()}
    for sg in kinds_segs:
        rs, ctx, _ = board_runs(sg, bid)
        olds = [r for r in rs if r.arm == "old" and r.status == "clean"]
        fk = run_units(olds[0], ctx)[1]["file"]
        kinds = {}
        for f, (kind, _) in sorted(fk.items()):
            if kind in PLANT_FOR_KIND and not ctx.whole_drop(f):
                kinds.setdefault(kind if kind != "jsonl" else "json", f)
        out["kinds"][sg] = {"board": bid, "run": olds[0].name, "files": kinds}
    for i in entry_nos:
        e = entries[i - 1]
        row = _st_row(i, e)
        out["rows"][str(i)] = row
        sg = e.get("segment")
        rs, ctx, state = board_runs(sg, bid)
        cand = [r for r in rs if r.arm == "old" and r.status == "clean" and e["file"] in r.files]
        r0 = cand[0]
        row["board"] = bid
        row["source"] = os.path.relpath(r0.dir, os.path.dirname(os.path.abspath(runs_dir))).replace(os.sep, "/")
        cp = os.path.join(work, "planted_%d" % i)
        rd = os.path.join(cp, "run")
        target = os.path.normcase(os.path.abspath(r0.files[e["file"]]))
        if r0.kept is not None:
            # Part 8 item 1: the source is a kept run (its files in the compressed store): the copy is a view, a KEEP.json
            # naming the source's blobs (the store unchanged), with every file but the planted one; the planted file is
            # a new file of the copy
            trel = r0.rel(r0.files[e["file"]])
            os.makedirs(rd, exist_ok=True)
            K = jload(os.path.join(r0.dir, "KEEP.json")) or {}
            with open(os.path.join(rd, "KEEP.json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(dict(job="2.4.5 planted copy %d, a view of %s" % (i, r0.dir), view_of=K.get("job"),
                               files=[x for x in K.get("files") or [] if x.get("path") != trel],
                               store_dir=os.path.relpath(r0.kept.store, rd).replace(os.sep, "/")), f, indent=1)
                f.write("\n")
        else:
            for root, _, names in os.walk(r0.dir):
                for n in names:
                    s = os.path.join(root, n)
                    d = os.path.join(rd, os.path.relpath(s, r0.dir))
                    os.makedirs(os.path.dirname(d), exist_ok=True)
                    if os.path.normcase(os.path.abspath(s)) == target or (root == r0.dir and n == "KEEP.json"):
                        continue
                    try:
                        os.link(s, d)
                    except OSError:
                        shutil.copy2(s, d)
        dst = os.path.join(rd, os.path.relpath(r0.files[e["file"]], r0.dir))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        b0 = r0.read(r0.files[e["file"]])
        try:
            b1, what = _plant(b0, e)
        except (ValueError, UnicodeDecodeError, KeyError, TypeError) as x:
            row["why"] = "the change could not be made: %s" % (x,)
            with open(dst, "wb") as f:
                f.write(b0)
            what = None
        else:
            with open(dst, "wb") as f:      # a new file: the old run's own file (a store blob) is never written
                f.write(b1)
            os.chmod(dst, stat.S_IREAD | stat.S_IWRITE)
        row["planted"] = what
        # R151 (the checker's 乙1): the copy named from the self-test folder's parent (the driver's <out>, as before;
        # reread's own <out>), so no reading names the folder it was written in
        wbase = os.path.dirname(os.path.abspath(work))
        row["copy"] = os.path.relpath(cp, wbase).replace(os.sep, "/")
        row["copy_file"] = os.path.relpath(dst, wbase).replace(os.sep, "/")
        row["source_file"] = os.path.relpath(r0.files[e["file"]], os.path.dirname(os.path.abspath(runs_dir))).replace(os.sep, "/")
        with open(os.path.join(cp, "PLANTED.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"entry": e, "board": bid, "source": row["source"], "planted": what,
                       "sha256_before": sha(b0), "sha256_after": sha(b1) if what is not None else sha(b0)},
                      f, indent=1, default=str)
            f.write("\n")
        if what is None:
            continue
        pr = Run(rd)
        pr._steps = [ctx.step_of(c["prog"], [pr.tok.str(a) for a in c["argv"]]) for c in (pr.calls or [])]
        classify(pr, ctx, arms.get("old"))
        if pr.status != "clean":
            row["why"] = "the planted copy reads %s, not clean" % pr.status
            continue
        pr.arm, pr.k, pr.name = "planted", i, "planted_%d" % i
        L = read_line(plan, segs[sg], [r for r in rs if r.arm == "old"] + [pr], "planted", state, ctx)
        row["differences"] = list(L["differences"])[:8]
        row["excused"] = sorted(L["excused"])[:8]
        row["detected"] = bool(L["differences"])
        if not row["detected"]:
            row["why"] = "no difference against the %d clean old runs" % len(L["runs_read"]["old"])
    return out


def _st_job(plan, kind, *args):
    if kind == "selftest_probe":
        return selftest_probe(plan, *args)
    if kind == "selftest_board":
        return selftest_board(plan, *args)
    raise ValueError("unknown self-test job %r" % (kind,))


def selftest(plan, runs_dir, work, board_runner=None, first=False):
    """the final 2.4.5: 'Before the verdict is read, a copy of one old run gets one planted change per file kind ...
    Each must come out as a difference. If one does not, the test is VOID.' Per plan.planted entry (R20: one planted copy
    per change, each read alone against the old set): the board it names, else the plan's first board with a clean old
    run in that segment holding the file; its first clean old run is copied to <work>/planted_<i>/run (every file a
    hard link, or a copy where a link cannot be made, but the planted file: a new file), the change made, and the copy
    read as the one run of a line 'planted' against the board's old runs (ignore entries as in every line; no by-design
    entry names that line). Detected = the line shows a difference. Also per segment: every compared file kind its
    clean old runs write (pcb, drc, json / jsonl, lines) has a planted change of its kind. -> {ok, why, planted,
    missing_kinds, kinds}: ok true only when every change is detected and no kind is missing; false otherwise; None
    when the plan plants nothing.
    R150 (C4; the per-board reading): each board's part (selftest_probe, then selftest_board on the boards chosen) is
    made here (board_runner None) or by board_runner (q2drive.ReadPool: the board's read worker), each read back from
    its JSON; the choices (the plan's first board with clean old runs per segment, the first board with a candidate per
    entry) and the result are made here, from those parts only"""
    segs = [s["name"] for s in plan["segments"] if not s.get("skip")]
    entries = plan.get("planted") or []
    bids = [b["id"] for b in plan["boards"]]
    run = board_runner or (lambda plan_, calls: [_st_job(plan_, *a) for _, a in calls])
    res = {"rule": "final 2.4.5", "planted": [], "missing_kinds": [], "kinds": {}, "ok": None, "why": None}
    probes = run(plan, [(bid, ("selftest_probe", runs_dir, bid, first)) for bid in bids])
    P = {bid: json.loads(json.dumps(p, ensure_ascii=False)) for bid, p in zip(bids, probes)}
    kinds_board = collections.OrderedDict()
    for sg in segs:
        kb = next((bid for bid in bids if P[bid]["olds"].get(sg)), None)
        if kb is not None:
            kinds_board[sg] = kb
    entry_board = collections.OrderedDict()
    for i, e in enumerate(entries, 1):
        if e.get("segment") not in segs:
            continue
        b_ = next((bid for bid in bids if e.get("board") in (None, bid) and P[bid]["cand"].get(str(i))), None)
        if b_ is not None:
            entry_board[i] = b_
    jobs = []
    for bid in bids:
        ks = [sg for sg in segs if kinds_board.get(sg) == bid]
        es = [i for i, b_ in entry_board.items() if b_ == bid]
        if ks or es:
            jobs.append((bid, ("selftest_board", runs_dir, work, bid, ks, es, first)))
    O = {}
    for (bid, _), o in zip(jobs, run(plan, jobs) if jobs else []):
        O[bid] = json.loads(json.dumps(o, ensure_ascii=False))
    for sg in segs:
        if sg not in kinds_board:
            continue
        k_ = O[kinds_board[sg]]["kinds"][sg]
        res["kinds"][sg] = k_
        have = set(x["kind"] for x in entries if x.get("segment") == sg)
        for kind, f in sorted(k_["files"].items()):
            if PLANT_FOR_KIND[kind] not in have:
                res["missing_kinds"].append("%s %s" % (sg, kind))
    for i, e in enumerate(entries, 1):
        if i in entry_board:
            res["planted"].append(O[entry_board[i]]["rows"][str(i)])
            continue
        row = _st_row(i, e)
        sg = e.get("segment")
        row["why"] = ("segment %r not run" % sg if sg not in segs else
                      "no clean old run holding %s in segment %s" % (e["file"], sg))
        res["planted"].append(row)
    missed = [r_ for r_ in res["planted"] if not r_["detected"]]
    if not entries:
        res["why"] = "the plan plants no change (2.4.5)"
    elif missed or res["missing_kinds"]:
        res["ok"] = False
        res["why"] = "; ".join(["planted %d (%s %s): %s" % (r_["entry"], r_["kind"], r_["file"], r_["why"]) for r_ in missed]
                               + ["no planted change for file kind %s" % m for m in res["missing_kinds"]])
    else:
        res["ok"] = True
        res["why"] = "%d planted change(s), each a difference; every compared file kind planted" % len(entries)
    return res


SYS_RE = re.compile(r"System\(pid 4\)_cores=(-?[0-9.]+)")


def system_of(r, acc):
    """P2 check P5: a run's System cores at its start (its last quiet check's line) and during it (RUN.json system)"""
    q = r.info.get("quiet") or []
    m = SYS_RE.search(str(q[-1].get("out") or "")) if q and isinstance(q[-1], dict) else None
    if m:
        acc["start_cores"].append(float(m.group(1)))
    s = r.info.get("system") or {}
    if isinstance(s.get("system_cores"), (int, float)):
        acc["during_cores"].append(s["system_cores"])
    if isinstance(s.get("busy_cores"), (int, float)):
        acc["busy_cores"].append(s["busy_cores"])


START_LOAD_HOW = (
    "Condition 7 (the director 11-18 09:36): MERGED 2.1.1 fixes each board's order of arms, so with boards run in "
    "parallel the read-out lists each arm's load at its runs' starts. A run's start sample is its quiet check's last "
    "sample before the run, in FOREIGN.log. The run's RUN.json names that sample (quiet, its last entry); it is taken "
    "only when exactly one line of FOREIGN.log holds it: on the box the check's JSON line (phase pre) equal to the "
    "sample and written before the run started (next_start no later than its start); on the PC the first line of the "
    "check's text (q2quiet.ps1). The value is the 1-minute load (load1, POSIX); where it is None, System's cores; "
    "else the foreign processes' busy cores; else none. A run whose sample is in no such line or in more than one is "
    "listed as unmatched, with why; no match is guessed. A record only: no verdict reads it, and DECISION.json leaves "
    "it out (it depends on N and on the moment)")
START_LOAD_MEASURES = ("load1", "system_cores", "foreign_busy_cores")
FOREIGN_SUM_RE = re.compile(r"foreign_sum_cores=(-?[0-9.]+)")
QUIET_OUT_MAX = 2000        # q2drive.quiet_gate keeps the last 2000 characters of a check's text


def _sample_key(s):
    return json.dumps({k: v for k, v in s.items() if k not in ("phase", "next_start")}, sort_keys=True)


def foreign_log(path):
    """FOREIGN.log -> (pre, text): pre {sample key: [its lines]} of the box check's JSON lines (phase pre), keyed by
    the sample less phase and next_start; text {line: how many times} of every line that is not a JSON object (the
    PC's q2quiet.ps1 blocks), stripped. None when there is no FOREIGN.log. R134: a FOREIGN.log that is there but is no
    file (a folder) or cannot be read or parsed raises; start_load makes it a record error"""
    if not os.path.lexists(path):
        return None
    pre, text = {}, {}
    with open(path, "rb") as f:
        data = f.read()
    for ln in data.decode("utf-8", "replace").splitlines():
        ln = ln.lstrip("\ufeff").strip()        # a BOM: q2quiet.ps1 makes the file on the PC (Add-Content utf8)
        if not ln:
            continue
        d = None
        if ln.startswith("{"):
            try:
                d = json.loads(ln)
            except ValueError:
                d = None
        if isinstance(d, dict):
            if d.get("phase") == "pre":
                pre.setdefault(_sample_key(d), []).append(d)
            continue                    # the monitor's lines during a run (phase run) are no start sample
        text[ln] = text.get(ln, 0) + 1
    return pre, text


def _num_or_none(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def start_sample(st, log):
    """one run's start sample from FOREIGN.log -> ({measure: value}, None), or (None, why it is unmatched)"""
    q = st["quiet_last"]
    if q is None:
        return None, "RUN.json records no quiet check"
    if log is None:
        return None, "no FOREIGN.log"
    pre, text = log
    if "out" in q and "rc" in q:
        # the PC: a program's check (q2quiet.ps1); its first line is the block's first line in FOREIGN.log
        out = str(q.get("out") or "")
        lines = [x.strip() for x in out.splitlines() if x.strip()]
        if not lines or len(out) >= QUIET_OUT_MAX:
            return None, "the run's quiet record holds no whole first line (empty, or cut to %d characters)" % QUIET_OUT_MAX
        n = text.get(lines[0], 0)
        if n != 1:
            return None, "the first line of its last quiet check is in %d lines of FOREIGN.log" % n
        v = {}
        m = SYS_RE.search(lines[0])
        if m and float(m.group(1)) >= 0:        # q2quiet.ps1 writes -1 when it found no System counter
            v["system_cores"] = float(m.group(1))
        m = FOREIGN_SUM_RE.search(lines[0])
        if m:
            v["foreign_busy_cores"] = float(m.group(1))
        return v, None
    hits = pre.get(_sample_key(q), [])
    before = [d for d in hits if isinstance(d.get("next_start"), int) and not isinstance(d.get("next_start"), bool)
              and isinstance(st["start"], int) and d["next_start"] <= st["start"]]
    if len(before) != 1:
        return None, "its last quiet sample is in %d check lines of FOREIGN.log written before the run (%d in all)" % (
            len(before), len(hits))
    d = before[0]
    return {"load1": _num_or_none(d.get("load1")), "system_cores": _num_or_none(d.get("system_cores")),
            "foreign_busy_cores": _num_or_none(d.get("foreign_sum"))}, None


def _median(xs):
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def start_load(plan, starts, log_path):
    """condition 7 (START_LOAD_HOW): per segment and arm, each run's start value, and per measure the count, median
    and max; the runs whose start sample is unmatched, with why. R134 (the check of q2load 9144e8c..12f544b, 甲1; the
    coordinator 11-18 13:4x): any error while reading FOREIGN.log (unreadable, locked, a folder, a line nested past the
    parser's recursion limit) is the record's error, every run is listed unmatched "FOREIGN.log cannot be read: ...", and
    the reading goes on: a record only never stops the read-out"""
    log_error = None
    try:
        log = foreign_log(log_path)
    except Exception as e:  # noqa: BLE001  (R134: a record only; the reading and its verdict go on without it)
        log, log_error = None, ("%s: %s" % (type(e).__name__, e))[:300]
    seg_o = {s["name"]: i for i, s in enumerate(plan["segments"])}
    arm_o = {a["name"]: i for i, a in enumerate(plan["arms"])}
    brd_o = {b["id"]: i for i, b in enumerate(plan["boards"])}
    segs, unmatched = collections.OrderedDict(), []
    for st in sorted(starts, key=lambda x: (seg_o.get(x["segment"], 999), arm_o.get(x["arm"], 999),
                                            brd_o.get(x["board"], 999),
                                            x["start"] if isinstance(x["start"], int) else -1, x["run"])):
        A = segs.setdefault(st["segment"], collections.OrderedDict()).setdefault(
            st["arm"], {"runs": [], "by_measure": collections.OrderedDict(), "no_value": [], "unmatched": []})
        name = "%s %s" % (st["board"], st["run"])
        v, why = (None, "FOREIGN.log cannot be read: %s" % log_error) if log_error else start_sample(st, log)
        if why:
            A["unmatched"].append(name)
            unmatched.append({"segment": st["segment"], "board": st["board"], "run": st["run"], "arm": st["arm"],
                              "start": st["start"], "why": why})
            continue
        m = next((k for k in START_LOAD_MEASURES if v.get(k) is not None), None)
        if m is None:
            A["no_value"].append(name)
            continue
        A["runs"].append({"board": st["board"], "run": st["run"], "start": st["start"], "measure": m, "value": v[m]})
    for arms in segs.values():
        for A in arms.values():
            for m in START_LOAD_MEASURES:
                xs = [x["value"] for x in A["runs"] if x["measure"] == m]
                if xs:
                    A["by_measure"][m] = {"n": len(xs), "median": round(_median(xs), 3), "max": max(xs)}
    rec = {"how": START_LOAD_HOW, "log": "FOREIGN.log" if log is not None or log_error else None, "record_only": True,
           "segments": segs, "unmatched": unmatched}
    if log_error:
        rec["log_error"] = log_error            # R134
    return rec


def start_load_line(sl):
    """the read-out's line for condition 7 (VERDICT.md; DECISION.json leaves it out)"""
    parts = []
    for seg, arms in sl["segments"].items():
        ap = []
        for arm, A in arms.items():
            ms = ["%s n %d, median %s, max %s" % (m, d["n"], d["median"], d["max"]) for m, d in A["by_measure"].items()]
            if A["no_value"]:
                ms.append("none recorded %d" % len(A["no_value"]))
            if A["unmatched"]:
                ms.append("unmatched %d" % len(A["unmatched"]))
            ap.append("%s %s" % (arm, "; ".join(ms) or "no runs"))
        parts.append("%s: %s" % (seg, " | ".join(ap)))
    s = "start load per arm (record only, no verdict reads it; each run's last quiet sample before it, FOREIGN.log%s): %s" % (
        "" if sl["log"] else " absent", "; ".join(parts) or "no runs")
    if sl["unmatched"]:
        by = collections.OrderedDict()
        for u in sl["unmatched"]:
            by.setdefault(u["why"], []).append("%s %s %s" % (u["segment"], u["board"], u["run"]))
        s += "; unmatched runs, not guessed: %s" % "; ".join(
            "%d, %s: %s%s" % (len(v), w, ", ".join(v[:8]), " and %d more" % (len(v) - 8) if len(v) > 8 else "")
            for w, v in by.items())
    return s


DECISION_DROPPED = ("system", "foreign_load", "plan_sha256", "parallel", "start_load", "boards/*/segments/*/runs/*/start",
                    "boards/*/segments/*/crash_touched/*/seconds", "boards/*/segments/*/spacers",
                    "test/hunks/*/children", "test/hunks_not_executed/*/children")


def plan_sha256_serial(plan):
    """the sha256 of the plan's canonical JSON (keys sorted, no spaces, UTF-8) without driver.parallel and (Part 8 item
    3) driver.workers and (Part 10) driver.read_workers and (PACK) driver.store_pack: the plan as it reads with any N,
    any number of worker processes and the forms' chunks stored either way (Part 7 item 6)"""
    p = json.loads(json.dumps(plan))
    (p.get("driver") or {}).pop("parallel", None)
    (p.get("driver") or {}).pop("workers", None)
    (p.get("driver") or {}).pop("read_workers", None)
    (p.get("driver") or {}).pop("read_board_peak_bytes", None)     # R150: P, the read workers' memory gate
    (p.get("driver") or {}).pop("store_pack", None)
    (p.get("driver") or {}).pop("switches", None)       # (L, 11-18) the dormant scheduling switches (q2drive.switch_on)
    return hashlib.sha256(json.dumps(p, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                          .encode("utf-8")).hexdigest()


def decision(res, plan):
    """Part 7 item 6 (the director's fixture; SPEC R104): the decision file DECISION.json, READING.json less what
    records the machine and the moment rather than what was decided: System's cores and the foreign_load runs (rule 6:
    measured), each arm's start load (condition 7, start_load: measured), each run's start number (the order of
    starts across boards), the time a crash came after its step's start, the spacer runs (made when no other board had a run left, which depends on how far the others were) and the
    traced runs' child process ids; the plan's sha256 is replaced by the sha256 of the plan without driver.parallel
    and driver.workers (Part 8 item 3), and the verdict line is made again without the System part and the foreign_load
    line. The same plan run with any N and any driver.workers gives the same file, byte for byte. -> the document"""
    d = json.loads(json.dumps(res))
    # condition 7 (the director 11-18 09:36): each arm's start load (start_load) is measured, a record only
    for k in ("system", "foreign_load", "plan_sha256", "parallel", "start_load"):
        d.pop(k, None)
    # Part 10 C5: the extension's stop text can name the output folder and N; the decision says only that it stopped
    if isinstance(d.get("extension"), dict) and d["extension"].get("stopped"):
        d["extension"]["stopped"] = "the 2.4.2 extension stopped (STOP.json)"
    for bo in (d.get("boards") or {}).values():
        for so in (bo.get("segments") or {}).values():
            for r in (so.get("runs") or {}).values():
                r.pop("start", None)
            for c in so.get("crash_touched") or []:
                c.pop("seconds", None)
            so.pop("spacers", None)
    t = d.get("test") or {}
    for k in ("hunks", "hunks_not_executed"):
        for h in t.get(k) or []:
            h.pop("children", None)
    if t:
        t["line"] = verdict_line(d)
    d["format"] = "q2-decision/1"
    d["plan_sha256_serial"] = plan_sha256_serial(plan)
    d["dropped"] = list(DECISION_DROPPED)
    d["from"] = ("READING.json less the records of the machine and the moment (SPEC R104); the same plan with any "
                 "driver.parallel.n, any driver.workers and any driver.read_workers gives this file byte for byte (Part "
                 "7 item 6, Part 8 item 3, Part 10)")
    return d


def decision_bytes(doc):
    return (json.dumps(doc, sort_keys=True, indent=1, ensure_ascii=False) + "\n").encode("utf-8")


def verdict_line(out):
    t = out["test"]
    parts = ["identity: " + ", ".join("%s %s" % (b, v) for b, v in t["lines"]["new"]["boards"].items())]
    if out.get("fixture"):
        # re-check Y11: a fixture plan may leave out 2.1.3 (b)'s 14 boards; its reading is no test and says so
        parts.insert(0, "FIXTURE PLAN, not a test: %s; the reading gave %s" % (out["fixture"], t.get("fixture_verdict")))
    parts.append("set aside: %s" % (", ".join(t["set_aside"]) or "none"))
    parts.append("test %d of this change" % t.get("tests_of_change", 1))
    if t.get("earlier_standing"):
        parts.append("earlier verdict stands (2.4.4): %s" % ", ".join("%s %s" % (e["test"], e["verdict"])
                                                                         for e in t["earlier_standing"]))
    if out.get("parent"):
        parts.append("shift also read against %s's old runs" % out["parent"]["test"])
    if t["struck"]:
        parts.append("struck, not covered: %s" % ", ".join(t["struck"]))
    if t["not_covered"]:
        parts.append("functions not covered: %s" % ", ".join(t["not_covered"]))
    if t.get("hunks_not_executed"):
        parts.append("changed hunks no traced run executed, not covered by a PASS (2.1.4): %s" % ", ".join(
            "%s:%d-%d (%s)" % (h["file"], h["lines"][0], h["lines"][1], h.get("if_not_run") or "-")
            for h in t["hunks_not_executed"]))
    if t["setup_failures"]:
        parts.append("set-up failures: %d" % len(t["setup_failures"]))
    sy = out.get("system") or {}
    if sy.get("start_cores") or sy.get("during_cores"):
        parts.append("System cores at the start %s, during the runs %s (rule 6)" % (sy.get("start_cores"), sy.get("during_cores")))
    st = t.get("selftest")
    if st is None or st.get("ok") is not True:
        parts.append("2.4.5 self-test: %s" % ("none" if st is None else "not passed (%s)" % st.get("ok")))
    u1 = [b for b, bo in out["boards"].items() for s_ in bo["segments"].values()
          if "lines" in s_ and (s_["lines"].get("new") or {}).get("u1")]
    if u1:
        parts.append("old arm short with a FAIL line (U1 ruling 11-16): %s" % ", ".join(sorted(set(u1))))
    # Part 6 F-14 (MERGED:430 "VOID: neutrality is not shown. It goes to the director as "tool unstable", v2's own word
    # (3.5)"; :149 "the read-out names the VOID boards and says "not shown neutral""): a VOID reading says both
    if (t.get("fixture_verdict") if out.get("fixture") else t["verdict"]) == "VOID":
        vb = sorted(b for b, bo in out["boards"].items()
                    if any(v == "VOID" for k_, v in bo.items() if k_ == "verdict" or k_.startswith("verdict_")))
        parts.append("VOID boards %s: not shown neutral (MERGED:149, :430); to the director as \"tool unstable\" "
                     "(v2 3.5)" % (", ".join(vb) or "none"))
    # Part 10 B4 (1): the read-out names N, segment by segment (DECISION.json leaves it out: the same for any N)
    pn = (out.get("parallel") or {}).get("by_segment")
    if pn:
        parts.append("N per segment: %s" % ", ".join("%s %s" % (k, v) for k, v in pn.items()))
    # Part 10 A1, C5: a test whose 2.4.2 extension did not end says so in its line (DECISION.json's too)
    ext = out.get("extension") or {}
    if ext.get("stopped"):
        parts.append("2.4.2 extension stopped (STOP.json): the first reading is FIRST_READING.json, a record only; "
                     "boards not read: %s" % (", ".join(ext.get("not_read") or []) or "none"))
    s = "**Verdict: %s** (%s)" % (t["verdict"], "; ".join(parts))
    for a, L in t["lines"].items():
        if a == "new":
            continue
        s += "\n**Forced line %s (a recovered run equals a clean run): %s** (%s)" % (
            a, L["verdict"], ", ".join("%s %s" % (b, v) for b, v in L["boards"].items()))
    # condition 7 (the director 11-18 09:36): each arm's start load, a record only (DECISION.json's line leaves it out)
    sl = out.get("start_load")
    if sl and (sl.get("segments") or sl.get("unmatched")):
        s += "\n" + start_load_line(sl)
    return s


def canon_forms(plan, run_dir, segname):
    """2.0.5's canonical forms, per compared file (Part 4 V11, coordinator ruling (a) 11-17): the run's units grouped
    by the file they come from, each with the file's kind, digest and DRC members; the run-level units (outcome, calls,
    frozen inputs, hand-on) as one more form. No form names the run, so two runs with equal files give equal forms;
    the driver stores each form as its own blob. -> {"run", "files": {path: form}, "run_units": form}"""
    seg = next(s for s in plan["segments"] if s["name"] == segname)
    r = Run(run_dir)
    ctx = Ctx(plan, seg)
    r._steps = [ctx.step_of(c["prog"], [r.tok.str(a) for a in c["argv"]]) for c in (r.calls or [])]
    classify(r, ctx, next((a for a in plan["arms"] if a["name"] == r.arm), None))
    U, aux = run_units(r, ctx, keep_texts=True)
    per, run_u = collections.OrderedDict(), collections.OrderedDict()
    for uid, v in U.items():
        try:
            f = unit_file(uid)
        except IndexError:
            f = None
        if f is None:
            run_u[uid] = v
        else:
            per.setdefault(f, collections.OrderedDict())[uid] = v
    files = collections.OrderedDict()
    for f in sorted(set(per) | set(aux["file"])):
        kind, fd = aux["file"].get(f, (None, None))
        files[f] = {"file": f, "kind": kind, "digest": fd, "units": per.get(f, {}),
                    "members": {k: m for k, m in aux["members"].items() if k.startswith(f + "|")}}
    return {"run": r.name, "files": files, "run_units": {"file": "@run", "units": run_u}}


def form_bytes(form):
    """one canonical form's bytes (sorted keys, no spaces, UTF-8): equal forms give equal bytes"""
    return json.dumps(form, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


CHUNKED = ("members", "units")   # the form's sections whose entries are its records (R90)


def form_chunks(form):
    """R90 (Part 6; the coordinator 11-17 after the R85 recount: the canonical form stored per single record): the
    form's bytes (form_bytes) cut at its records. Every entry of its `units` and `members` (a unit of the file; a record
    or DRC entry it counts) is a chunk of its own, '"key":value', with the comma before it when it is not its
    section's first; the text between them (the keys and brackets around the sections, the file, kind and digest) are
    the chunks between. So b"".join(form_chunks(f)) == form_bytes(f), byte for byte, and a record that is the same in two
    runs is the same chunk. -> [bytes]"""
    enc = lambda v: json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)   # noqa: E731
    chunks, buf = [], "{"
    for i, k in enumerate(sorted(form)):
        buf += ("," if i else "") + enc(k) + ":"
        v = form[k]
        if k in CHUNKED and isinstance(v, dict) and v:
            chunks.append(buf + "{")
            for j, kk in enumerate(sorted(v)):
                chunks.append(("," if j else "") + enc(kk) + ":" + enc(v[kk]))
            buf = "}"
        else:
            buf += enc(v)
    chunks.append(buf + "}")
    return [c.encode("utf-8") for c in chunks]


def canon_run(plan, run_dir, segname):
    seg = next(s for s in plan["segments"] if s["name"] == segname)
    r = Run(run_dir)
    ctx = Ctx(plan, seg)
    r._steps = [ctx.step_of(c["prog"], [r.tok.str(a) for a in c["argv"]]) for c in (r.calls or [])]
    classify(r, ctx, next((a for a in plan["arms"] if a["name"] == r.arm), None))
    U, aux = run_units(r, ctx, keep_texts=True)
    return {"run": r.name, "units": U, "members": aux["members"], "files": {f: list(v) for f, v in aux["file"].items()}}


def write_units(res, out):
    """q2bd item 8 (the coordinator 20:4x (8)): every difference unit of every board, segment and line of a reading,
    one per line, nothing cut and no cap: board, segment, line, verdict, unit, runs, unsettled, against, old values,
    new values (tab-separated; the values as JSON). Then every reason and the value-set / changed / bounded-calls
    records of each line, and the set-up failures. -> the number of difference units written"""
    n = 0
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("# board\tsegment\tline\tverdict\tunit\truns\tunsettled\tagainst\told\tnew\n")
        for bid, bo in (res.get("boards") or {}).items():
            for sn, so in (bo.get("segments") or {}).items():
                for ln, L in (so.get("lines") or {}).items():
                    for uid, d in (L.get("differences") or {}).items():
                        f.write("\t".join([bid, sn, ln, str(L.get("verdict")), uid, json.dumps(d.get("runs")),
                                           json.dumps(d.get("unsettled")), str(d.get("against") or "old"),
                                           json.dumps(d.get("old"), ensure_ascii=False),
                                           json.dumps(d.get("new"), ensure_ascii=False)]) + "\n")
                        n += 1
        f.write("# reasons\n")
        for bid, bo in (res.get("boards") or {}).items():
            for sn, so in (bo.get("segments") or {}).items():
                if so.get("missing"):
                    f.write("%s\t%s\tMISSING\n" % (bid, sn))
                for ln, L in (so.get("lines") or {}).items():
                    for x in L.get("reasons") or []:
                        f.write("%s\t%s\t%s\t%s\n" % (bid, sn, ln, json.dumps(x, ensure_ascii=False)))
                    for k in ("value_set", "changed", "by_design_calls", "excused", "checks", "counts", "excluded_check",
                              "uuid_masked", "uuid_not_masked"):
                        if L.get(k):
                            f.write("%s\t%s\t%s\t%s\t%s\n" % (bid, sn, ln, k, json.dumps(L[k], ensure_ascii=False)))
        # fix round (甲3 (ii)): per board, each value-set difference final at the plan's own from-runs
        f.write("# value_set_final\n")
        for bid, bo in (res.get("boards") or {}).items():
            for x in bo.get("value_set_final") or []:
                f.write("%s\t%s\t%s\t%s\t%s\n" % (bid, x["segment"], x["line"], x["from"], x["text"]))
        # round 2 (N1 (a)): per board, each new-arm from-set's reading and where its runs differ among themselves
        f.write("# value_set_readout\n")
        for bid, bo in (res.get("boards") or {}).items():
            for x in bo.get("value_set_readout") or []:
                f.write("%s\t%s\t%s\t%s\t%s%s%s%s\n" % (
                    bid, x["segment"], x["line"], x["from"], x["text"],
                    ("; " + x["from_differ_text"]) if x.get("from_differ_text") else "",
                    ("; moved to 2.3: %s (%s)" % (x["moved_text"], ", ".join(x["moved"]))) if x.get("moved_text") else "",
                    ("; " + x["excused_text"]) if x.get("excused_text") else ""))
        f.write("# setup_failures\n")
        for x in (res.get("test") or {}).get("setup_failures") or res.get("setup_failures") or []:
            f.write(x + "\n")
        f.write("# test\t%s\n" % json.dumps({k: (res.get("test") or {}).get(k) for k in (
            "verdict", "fixture_verdict", "line", "hunks_not_executed", "not_covered")}, ensure_ascii=False))
    return n


def main(argv):
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("read")
    r.add_argument("--plan", required=True)
    r.add_argument("--runs", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--md")
    r.add_argument("--trees", help="folder holding the code trees old/ and new/ (default <runs>/../code)")
    r.add_argument("--plan-sha", help="the plan's sha256 taken from the commit (the box: no git)")
    r.add_argument("--git", help="git.exe: the plan must be committed and unchanged at HEAD (the PC)")
    r.add_argument("--plan-proof", help="the box (no git): the plan's proof made on the PC (q2drive.py plan-proof; P14)")
    r.add_argument("--selftest", help="the 2.4.5 self-test result (JSON with ok true|false); without it the test is VOID")
    r.add_argument("--all-units", help="q2bd item 8: also write every difference unit of every line, whole and uncut, "
                                       "to this file (UTF-8 text, one unit per line); every reading names the old "
                                       "values in full (fix round 乙6)")
    c = sp.add_parser("canon")
    c.add_argument("--plan", required=True)
    c.add_argument("--run", required=True)
    c.add_argument("--out", required=True)
    u = sp.add_parser("units", help="q2bd item 8: every difference unit of a reading, whole and uncut")
    u.add_argument("reading")
    u.add_argument("--out", required=True)
    a = ap.parse_args(argv[1:])
    if a.cmd == "units":
        n = write_units(jload(a.reading), a.out)
        print("units %d -> %s" % (n, a.out))
        return 0
    try:
        plan, psha = q2plan.load(a.plan)
    except q2plan.PlanError as e:
        print("plan refused: %s" % e, file=sys.stderr)
        return 2
    if a.cmd == "canon":
        info = jload(os.path.join(a.run, "RUN.json"), {}) or {}
        res = canon_run(plan, a.run, info.get("segment"))
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, ensure_ascii=False)
        return 0
    try:
        g = q2plan.gate(a.plan, a.plan_sha, a.git,          # check Y8: the reading takes only the committed plan
                        proof=jload(a.plan_proof) if a.plan_proof else None)
        st = jload(a.selftest) if a.selftest else None
        res = read(plan, a.runs, selftest=st, trees=a.trees, plan_sha=g["sha256"])
    except q2plan.PlanError as e:
        print("reading refused: %s" % e, file=sys.stderr)
        return 2
    res["plan_sha256"] = psha
    res["gate"] = g
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)
    if a.all_units:
        print("units %d -> %s" % (write_units(res, a.all_units), a.all_units))
    if a.md:
        with open(a.md, "w", encoding="utf-8") as f:
            f.write(res["test"]["line"] + "\n")
    print(res["test"]["line"])
    if plan.get("fixture"):             # P2 check P13 (R58): a fixture plan's reading is no test: 10 or 11, as q2drive.py
        return 10 if res["test"].get("fixture_verdict") == "PASS" else 11
    return 0 if res["test"]["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
