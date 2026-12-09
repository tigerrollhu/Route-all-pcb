"""The one project-file function (D:\\fuether\\pcb-family\\judge_freeze\\MERGED.md, Q1 1.2; frozen 11-16 14:15).

Every KiCad process of the sign-off, the judge and S0 loads the board's own .kicad_pro through `write_project`:
  - a byte copy, when board.design_settings.drc_exclusions is absent or empty;
  - otherwise the same JSON with that one value set to [], and nothing else changed (the bytes outside that value
    are the source's bytes).
The .kicad_dru is never edited by this rule (Q1 1.2): `copy_rule_file` copies it byte for byte, and removes a stale
copy when the board has none (Q1 1.5). Strip's own first load of the original is the one exception (Q1 1.3).
`exclusions` is the per-board count a read-out discloses (Q1 1.8): the length of the list in the board's own file.

The board's own .kicad_pro (`own_project`): <board stem>.kicad_pro; a board with none (the 7 hard-tier KiCad 5 boards
H14-H18, H22, H24, whose net classes sit inside the .kicad_pcb) has as its own the project file KiCad 9.0.8 writes on
its first load of the original .kicad_pcb (RULES_GAPS.md 11-16 16:5x, reading (iii) of v2 §1 and Q1 lines 2-3): made
once per board (`python ownpro.py own`, KiCad's Python, also reachable as `python kpro.py own`; the pin tool runs it
twice and pins it as own.kicad_pro), seeded into the judge dir with the pin, and read from there by every judge path
through `write_board_files(..., judge_dir)`. Which file that is, and the checks before it is used, are link 1's
(harness\\ownpro.py: only the seven boards, its drc_exclusions an empty list; NoOwnProject, NotSevenBoard,
OwnProjectExclusions otherwise, the director's ruling (a) of 11-16); this function then writes its file of it, which on
the seven equals its bytes (FX-SEVEN). No path loads such a board without its own rules.

Standard library only: KiCad's Python imports it too (router\\py\\ingest.py, signoff.py). It lives in the judge
pack's harness\\ tree; the router reaches it through <root>\\harness on sys.path. `kicad_write_own` alone imports
pcbnew, inside the function.
"""
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ownpro  # noqa: E402  (link 1: the own project file of a board with none, RULES_GAPS 11-16 16:5x (iii))
from ownpro import OWN_PRO, OWN_READING, NoOwnProject, OwnProjectRefused, kicad_write_own, own_project  # noqa: E402,F401

TREATMENT = "MERGED.md Q1 1.2 (harness/kpro.py): board.design_settings.drc_exclusions emptied, else a byte copy"
PATH = ("board", "design_settings", "drc_exclusions")
_BOM = b"\xef\xbb\xbf"


def sha256_file(path):
    """sha256 of a file, or None when it does not exist."""
    if not path or not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _list_of(obj):
    """The exclusion list of a parsed .kicad_pro: None when absent, else the list (null counts as empty)."""
    cur = obj
    for k in PATH:
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    if cur is None:
        return []
    if not isinstance(cur, list):
        raise ValueError("drc_exclusions is a %s, not a list" % type(cur).__name__)
    return cur


# --- a minimal JSON scanner that gives the span of one value, so every other byte stays as it is

def _ws(s, i):
    while i < len(s) and s[i] in " \t\r\n":
        i += 1
    return i


def _string_end(s, i):
    j = i + 1
    while True:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == '"':
            return j + 1
        j += 1


def _value_end(s, i):
    c = s[i]
    if c == '"':
        return _string_end(s, i)
    if c in "{[":
        depth, j = 0, i
        while True:
            c = s[j]
            if c == '"':
                j = _string_end(s, j)
                continue
            if c in "{[":
                depth += 1
            elif c in "}]":
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
    j = i
    while j < len(s) and s[j] not in ",}] \t\r\n":
        j += 1
    return j


def _member_span(s, i, key):
    """Object at s[i] == '{': the span (start, end) of the value of `key` (its last occurrence, as json.loads takes),
    or None."""
    if s[i] != "{":
        return None
    j = _ws(s, i + 1)
    found = None
    if s[j] == "}":
        return None
    while True:
        ke = _string_end(s, j)
        k = json.loads(s[j:ke])
        j = _ws(s, ke)
        if s[j] != ":":
            raise ValueError("bad JSON object at %d" % j)
        vs = _ws(s, j + 1)
        ve = _value_end(s, vs)
        if k == key:
            found = (vs, ve)
        j = _ws(s, ve)
        if s[j] == ",":
            j = _ws(s, j + 1)
            continue
        if s[j] == "}":
            return found
        raise ValueError("bad JSON object at %d" % j)


def project_text(data):
    """bytes of a .kicad_pro -> (bytes the function writes, number of exclusions emptied). Raises ValueError on a file
    that is not JSON."""
    try:
        obj = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as ex:
        raise ValueError("not a readable .kicad_pro: %s" % ex)
    lst = _list_of(obj)
    if not lst:
        return data, 0
    bom = data.startswith(_BOM)
    s = data[len(_BOM):].decode("utf-8") if bom else data.decode("utf-8")
    i = _ws(s, 0)
    span = None
    for k in PATH:
        span = _member_span(s, i, k)
        if span is None:
            raise ValueError("drc_exclusions not found by the scanner")
        i = span[0]
    out = s[:span[0]] + "[]" + s[span[1]:]
    want = json.loads(s)
    want["board"]["design_settings"]["drc_exclusions"] = []
    if json.loads(out) != want:
        raise ValueError("the emptied file does not equal the source with the one list emptied")
    return (_BOM if bom else b"") + out.encode("utf-8"), len(lst)


def project_bytes(data):
    """bytes of a .kicad_pro -> the bytes project_text writes (its first value). The project-file function link 2's pack
    states for the pin tool (harness/ownpro.py PROJECT_FUNCTION; check 2ed9f9f F17: pin_tool.pack_function and
    PackSteps.function take bytes to bytes; coordinator 11-18 Line 43). Called only there, never in a run."""
    return project_text(data)[0]


def function_sha256(src_pro):
    """sha256 of the file the function makes from src_pro (what a stored reference records, Q1 1.3); None without
    src_pro."""
    if not src_pro or not os.path.exists(src_pro):
        return None
    with open(src_pro, "rb") as f:
        return hashlib.sha256(project_text(f.read())[0]).hexdigest()


def write_project(src_pro, dst_pro):
    """The function's file at dst_pro from the board's own src_pro. -> exclusions emptied (0: a byte copy). With no
    src_pro, any dst_pro is removed (the file is fresh on every use) and None is returned."""
    if not src_pro or not os.path.exists(src_pro):
        if os.path.exists(dst_pro):
            os.remove(dst_pro)
        return None
    with open(src_pro, "rb") as f:
        data = f.read()
    out, n = project_text(data)
    tmp = dst_pro + ".kpro_tmp"
    with open(tmp, "wb") as f:
        f.write(out)
    os.replace(tmp, dst_pro)
    return n


def copy_rule_file(src_dru, dst_dru):
    """The board's own .kicad_dru, byte for byte (never edited by Q1). No src_dru: any dst_dru is removed (Q1 1.5).
    -> True when copied."""
    if src_dru and os.path.exists(src_dru):
        with open(src_dru, "rb") as f:
            data = f.read()
        tmp = dst_dru + ".kpro_tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, dst_dru)
        return True
    if os.path.exists(dst_dru):
        os.remove(dst_dru)
    return False


def _own_of_stem(stem, judge_dir):
    """ownpro.own_project of the board <stem>.kicad_pcb (link 1's rule and checks)."""
    return own_project(stem + ".kicad_pcb", judge_dir)


def write_board_files(src_stem, dst_dir, dst_stem, judge_dir=None):
    """<dst_dir>\\<dst_stem>.kicad_pro through the function from the board's own .kicad_pro (own_project: <src_stem>.
    kicad_pro, else, on one of the seven, <judge_dir>\\own.kicad_pro), and .kicad_dru as a byte copy of
    <src_stem>.kicad_dru (removed when the board has none, Q1 1.5). A board own_project refuses (NoOwnProject,
    NotSevenBoard, OwnProjectExclusions): that error, with no .kicad_pro left at the destination.
    -> {"exclusions_emptied": n, "pro_sha256", "dru": bool, "project_source": path}."""
    pro = os.path.join(dst_dir, dst_stem + ".kicad_pro")
    try:
        src = _own_of_stem(src_stem, judge_dir)
    except OwnProjectRefused:
        if os.path.exists(pro):
            os.remove(pro)
        raise
    n = write_project(src, pro)
    dru = copy_rule_file(src_stem + ".kicad_dru", os.path.join(dst_dir, dst_stem + ".kicad_dru"))
    return {"exclusions_emptied": n, "pro_sha256": sha256_file(pro), "dru": dru, "project_source": src}


def exclusions(src_pro):
    """Q1 1.8: the length of the exclusion list in the board's own file (0 when absent or empty); None without a file
    or when it cannot be read."""
    if not src_pro or not os.path.exists(src_pro):
        return None
    try:
        with open(src_pro, "rb") as f:
            lst = _list_of(json.loads(f.read().decode("utf-8-sig")))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return len(lst or [])


if __name__ == "__main__":
    # KiCad's Python: python kpro.py own <original .kicad_pcb> <outdir>  (one JSON line on stdout; ownpro's
    # kicad_write_own, the same as `python ownpro.py own`)
    if len(sys.argv) == 4 and sys.argv[1] == "own":
        print(json.dumps(kicad_write_own(os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[3]))))
        sys.stdout.flush()
        sys.exit(0)
    sys.stderr.write("usage: python kpro.py own <original .kicad_pcb> <outdir>\n")
    sys.exit(2)
