"""L0 / MERGED.md P2 table (owner: G). Reads the three arms' box sets (rows.jsonl) and writes L0_TABLE.json and
L0_TABLE.md next to them.

  python l0_table.py <runs/box> <out dir> --pw OLD NEW NEWN --pwm OLD NEW NEWN --code <code dir> --d3 <d3.json>
                     [--pwt <q_pwt.json>] [--marked id,...]
                     [--router <commit>] [--judge <commit>] [--script-commit <judge-repo commit of this file>]
                     [--rerun SET=RERUNSET ...]   (boards rerun alone after a wall backstop; their rows replace SET's)
                     [--pin-manifest <REF_PIN_<id>.json>]   (the pin's marks enter the counts: M12 table half, M46)

Printed against the human (AUDIT_MERGED M14): a row with human_ref true or a leak-lifting key set is printed apart
and is in no count. Each set's machine (set.json host, cpus, workers) is printed beside C5 (M16).

Kept in the judge repo as tools/l0_table.py (coordinator 11-14: the script behind L0's headline numbers is committed;
the table header cites the commit actually used).

Per arm and tier (coordinator 11-15, after the independent check results/L0/L0_CHECK.md: membership from the paper's
split files): D3-A / D3-B / D3-C = PCBWorld configs/datasets/d3.json easy / medium / hard `train` (99 / 286 / 292; the
two EXCLUDED boards 0096 and 0170 are in no D3 tier); PW-T = box/q_pwt.json (the paper's test split, d3.json easy /
medium / hard `test`, 119 boards, 0080 included; default <code>/box/q_pwt.json); PW-M = its own run q_pwm; PW-679 =
all 679 boards of q5 (a line names the boards outside the D3 split):
  (a) pass = all4 by the cited judge pack's bench.evaluate_row (c1 complete, c2 excess DRC over the human incl. the
      fab types, c3 vias <= human and WL <= human, c5 time, and the router contract), and the row shows no own-failure
      kind: list F kinds 1-3 and 5-8 (v2 3.2: crash, error, timeout, integrity reject, missing measure, missing board;
      kind 8 is derived by the read-out from both arms). A backstop row (kind 4) is scored like any other (v2 3.3, 3.7;
      JUDGE_MERGED.md X5);
  (b) beats = (a) and vias < human and WL < human, both strict, on the numbers C3 compares (evaluate_row's vias_ref and
      wl_ref_ll);
  c3* = C1 and C2 and C3 by evaluate_row, on a row with no own-failure kind (JUDGE_MERGED X8). It leaves out C5 and the
      router contract; it is a reported measure, never called a pass, printed beside the router-contract failures.
Each of c1 / c2 / c3 / c5 is counted too. This file is the only definition of (a), (b), c3* and the backstop list, and
of v2 1's integer lines go2 / near15 / kill2 / lclause (JUDGE_MERGED 4.1, X6); every table and read-out imports them
from the tools\\ of the judge pack it cites. A row's kinds are its `kinds` field, or for rows from tags without it
(9c73490 and earlier) JUDGE_MERGED 2.8's fixed table (kinds_of). Stale rows (not judged by fab_floor v7 on landing
inputs) are found by the pack's bench.stale_rows; a set with one prints the banner and no all-four, (a) or (b) count
(X9). Each table names the judge pack, this script's commit and sha256, the pin id and the environment id (4.7), and
per board how many DRC exclusions the one project-file function emptied (MERGED.md Q1 1.8). The hard tier has no
integrity check yet (A5): a count over rows without one says "integrity not run".
P2 read-outs: groups from OLD's rows (h_vias == 0; passing exactly on the human via count; FP vip boards (OLD's
board.pcbr); the 10 layer-role boards; the 45 s-rule boards (small tier: 2 layers, <= 600 pads, OLD's S3 vias > human);
boards with a non-guide neck row (NEW's board.pcbr: TRACKRULE rid > 0 for a class not named guide_*); the rest);
2.13 paired statistics on our own numbers (open = KiCad unconnected; cost = WL + 50 mm x vias at equal open);
finer_than_human per arm; S3 attempts and the kept attempt; 2.7's lines on NEW-N against OLD; marked boards split out;
the boards that changed state.
"""
import argparse
import collections
import hashlib
import json
import math
import os
import re
import sys

R1 = ("0567", "0575", "0598", "0620", "0621", "0631", "0657", "0673", "0677", "0678")
# the marked boards of criterion 2's fab types (judge 9f04c87): fab floor applied / designer value stands (mm)
MARK_NOTE = {"0021": "fab floor applied", "0206": "fab floor applied", "0170": "fab floor applied",
             "0420": "designer value stands (0.0762)", "0533": "designer value stands (0.08)",
             "0589": "designer value stands (0.075, in [0.05, 0.0762))", "0678": "designer value stands (0.08)"}


BENCH = None   # the run's own router/py/bench.py (--code), whose evaluate_row is the judge's verdict
# after a VOID look or a look the validity checker fails (AUDIT_MERGED M24, K_A.md:121 added to v2 4.2); readout.py
# prints the same words
LOOK2_AFTER_VOID_OR_INVALID = "the same code, switch setting, boards and lines run again, with no fix, read alone at v1's lines"
# disclosure row fields printed next to finer_than_human when the rows carry them (rows with a nonzero value); fab_floor
# v4 (A's judge package, coordinator 11-15): via_below_class / human_via_below_class / router_contract_violations too;
# fab_floor v4.1 (judge_A_1115d): human_impedance_neck (the human's impedance necks, beside our impedance_neck)
DISCLOSE = ("pair_gap_neck", "human_pair_gap_neck", "via_below_class", "human_via_below_class", "router_contract_violations",
            "human_impedance_neck")


def find_key(x, k):
    if isinstance(x, dict):
        if k in x:
            return x[k]
        for v in x.values():
            r = find_key(v, k)
            if r is not None:
                return r
    elif isinstance(x, list):
        for v in x:
            r = find_key(v, k)
            if r is not None:
                return r
    return None


# ---- JUDGE_MERGED.md (frozen 11-16) definitions: kinds, (a), c3*, the integer lines, A1

# list F kinds (v2 3.2; JUDGE_MERGED X14.1) that are the arm's own failure: every kind but backstop (kind 4)
OWN_FAILURE_KINDS = ("crash", "error", "timeout", "integrity reject", "missing measure", "missing board")
_PROCESS_WORDS = ("pcbr", "pipeline", "bench", "kicad", "ingest", "signoff", "detail", "opt", "route", "python",
                  "run_set", "fab_floor", "judge", "drc", "stats", "s0", "s3", "s5", "s6")
_RC_NEG = re.compile(r"\brc=-\d+")


def _old_failure(r):
    """JUDGE_MERGED 2.8: the failure of a row from a tag without `kinds` (9c73490 and earlier), by the fixed table,
    the first line that applies; None when the row records none."""
    err = r.get("error")
    err = "" if err is None else str(err)
    if r.get("bench_timed_out"):
        return "timeout"
    if err.startswith("crash rc=") and "(no fresh row.json)" in err:
        return "crash"
    if err.startswith("memory cap"):
        return "crash"
    judge_side = err.startswith(("ingest failed rc=", "judge side (S0j, ingest ref) failed rc=", "signoff failed:"))
    if _RC_NEG.search(err) and not judge_side:   # a negative rc of a process of ours (e.g. "detail failed rc=-11")
        return "crash"
    if err.startswith(("ingest failed rc=", "judge side (S0j, ingest ref) failed rc=")):
        return "tool failure"
    if err.startswith("signoff failed:") and any(x in err for x in ("KiCad python", "DRC failed", "stats failed")):
        return "tool failure"
    if r.get("fab_floor_error") or r.get("judge_x_error"):
        return "tool failure"   # in a judge step: the row keeps its routing numbers; C2 fails as fab_floor_check_error
    if err.startswith("run_set:"):
        return "error"
    if err:
        low = err.lower()
        return "error" if any(w in low for w in _PROCESS_WORDS) else "crash"   # v2 3.2, last line
    if r.get("crash"):
        return "crash"
    return None


def kinds_of(r):
    """A row's list-F kinds: its `kinds` field (written with the row, never edited; X14.1), else for rows from tags
    without it the 2.8 table's failure plus backstop (a row with a result and a wall backstop) and integrity reject
    (integrity_ok false). "tool failure" is not a list-F kind (v2 3.4 decides it); it is reported as read."""
    if not r:
        return []
    if isinstance(r.get("kinds"), list):
        return list(r["kinds"])
    out = []
    f = _old_failure(r)
    if f:
        out.append(f)
    if f in (None, "tool failure") and not r.get("error") and bs_stages(r):
        out.append("backstop")
    if r.get("integrity_ok") is False:
        out.append("integrity reject")
    return out


def own_failure(r):
    """The row's own-failure kinds (kinds 1-3 and 5-8), in kinds_of order."""
    return [k for k in kinds_of(r) if k in OWN_FAILURE_KINDS]


def _int(x):
    if isinstance(x, bool) or not isinstance(x, int):
        raise TypeError("W and L are integers, got %r" % (x,))
    return x


def go2(W, L):
    """v2 1's integer form: n >= 1 and d >= 0 and d^2 >= 4n (n = W + L, d = W - L). No square root is tested."""
    n, d = _int(W) + _int(L), W - L
    return n >= 1 and d >= 0 and d * d >= 4 * n


def near15(W, L):
    """not go2, and n >= 5 and d > 0 and 4 d^2 >= 9 n."""
    n, d = _int(W) + _int(L), W - L
    return (not go2(W, L)) and n >= 5 and d > 0 and 4 * d * d >= 9 * n


def kill2(W, L):
    """n >= 1 and d <= 0 and d^2 >= 4n."""
    n, d = _int(W) + _int(L), W - L
    return n >= 1 and d <= 0 and d * d >= 4 * n


def lclause(W, L):
    """4L <= W."""
    return 4 * _int(L) <= _int(W)


# Part 5 A1 as AUDIT_MERGED M58 adds (J_B.md:267): the pin fields that enter each measure's formula (pin_tool diff
# names: JUDGED_KEYS, "report_blocks:<block>"; PIN_SCHEMA_AUDIT.md 3.1, 3.2). C1 (unconnected == 0) and C5 (time) read
# none; C2 the reference DRC counts and the fab-type blocks; C3 the via count and the trimmed length (bench: vias_ref,
# wl_ref_trim_mm unless its src says otherwise, and min with wl_ref_trim_kicad_mm, M53); the router contract (all4's
# router_ok) the fab_via / BGA / via-in-pad blocks. all4, (a), (b) read every field their checks read; c3* reads C1-C3's;
# the raw vias and wl of a look compare the two arms' own numbers and read no pin field.
PIN_C2 = ("ref_drc_by_type", "ref_drc_route_by_type", "ref_drc_capped_types", "report_blocks:fab_rule",
          "report_blocks:impedance")
PIN_C3 = ("vias_ref", "wl_ref_trim_mm", "wl_ref_trim_src", "wl_ref_trim_kicad_mm")
PIN_CONTRACT = ("report_blocks:fab_via", "report_blocks:fab_bga_regions", "report_blocks:via_in_pad_decl")
MEASURE_PIN_FIELDS = {"c1": (), "c2": PIN_C2, "c3": PIN_C3, "c5": (), "all4": PIN_C2 + PIN_C3 + PIN_CONTRACT,
                      "a": PIN_C2 + PIN_C3 + PIN_CONTRACT, "b": PIN_C2 + PIN_C3 + PIN_CONTRACT, "c3s": PIN_C2 + PIN_C3,
                      "vias": (), "wl": ()}


def reads_moved(measure, fields):
    """A1 (M58): a measure reads a moved value on a board when any pin field entering its formula is among `fields`
    (the pin fields that differ between the look's two pins on that board), whichever field decided the W. An unknown
    measure raises."""
    return bool(set(MEASURE_PIN_FIELDS[measure]) & set(fields or ()))


def a1(outcome, reads_moved_value):
    """Part 5 A1: on a board whose judged reference differs between the two pins of a look, a W on a measure that reads
    a moved value counts as T; an L stands."""
    return "T" if (reads_moved_value and outcome == "W") else outcome


def stale_ids(rows_):
    """The rows of a set that the cited pack's bench.stale_rows marks stale (X9.2: the one line, at version 7). A row
    that carries kind 6 (missing measure) is an own failure, never a stale row (AUDIT_MERGED M49, J_A.md:99: in a v7
    pack's own run a signed-off row with no fab output and no fab_floor_error is kind 6, not stale)."""
    st = BENCH.stale_rows(rows_)
    return sorted({i for v in st.values() for i in v if "missing measure" not in kinds_of(rows_.get(i))})


def drc_exclusions_emptied(pcb):
    """MERGED.md Q1 1.8: the length of the exclusion list in the board's own project file (None: no file)."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "harness"))
    import kpro
    return kpro.exclusions(os.path.splitext(pcb)[0] + ".kicad_pro")


def nc_cause(r):
    """The cause of a row whose C2 is "capped, not comparable" (X1.5, AUDIT_MERGED M50: evaluate_row's cause, J's code;
    or its list of not-comparable types when its cause names another failure first), else None. Printed only."""
    e = (r or {}).get("_e") or {}
    c = e.get("cause")
    if isinstance(c, str) and "not comparable" in c:
        return c
    nc = e.get("not_comparable") or e.get("c2_not_comparable")
    if isinstance(nc, list) and nc:
        return "capped, not comparable (%s)" % ", ".join(str(t) for t in nc)
    return None


def set_cfg(d):
    """A set's set.json (run_set start: the run's arguments and host facts), {} when the set has none."""
    p = os.path.join(d, "set.json")
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f) or {}


def machine(cfg):
    """AUDIT_MERGED M16 (AM:567-571, K_B.md:261, into JM 4.7): the machine a set ran on, from its set.json (run_set
    start writes host, cpus and the run's workers); a missing field is None."""
    return {"host": cfg.get("host"), "cpus": cfg.get("cpus"), "workers": cfg.get("workers")}


def machine_text(m):
    if all(v is None for v in m.values()):
        return "machine not recorded (no set.json host facts)"
    return "%s, %s cores, %s workers" % tuple("?" if m[k] is None else m[k] for k in ("host", "cpus", "workers"))


def host_label(m):
    return "?" if m.get("host") is None else str(m["host"])


def leak_keys(code):
    """AUDIT_MERGED M14 (AM:264, into JM 5.6): the leak-lifting keys, PCBR_HUMAN_REF, PCBR_ROLE_HUMAN and every key of
    the cited code's closed list LEAK_KEYS in router/py/ingest.py (read by ast, valid.py's leak_keys_of, never imported).
    -> (keys, note); note is None, or says the code has no such list (then only the two named keys are read)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import valid as _valid
    try:
        return set(_valid.HUMAN_KEYS) | set(_valid.leak_keys_of(code)), None
    except Exception as e:  # noqa: BLE001
        return set(_valid.HUMAN_KEYS), ("the cited code's router/py/ingest.py has no closed LEAK_KEYS list (%s): only %s "
                                        "are read" % (type(e).__name__, ", ".join(_valid.HUMAN_KEYS)))


def env_leak(d, leak):
    return sorted(k for k in d if k in leak) if isinstance(d, dict) else []


# the pin tool's board marks (pins/pin_tool.py MARK_*; PIN_SCHEMA_AUDIT.md 2.1, 3.3)
MARK_UNSTABLE = "reference unstable"
MARK_NO_LENGTH = "no like-for-like length"
MARK_TOOL = "tool failure"
MARK_ONE_BUILD = "reference unstable, one build"
MARK_OWN = "own project check failed"
# what a table reads on a marked board: M12 table (AM:551, JM 1.11) never passed; M46 / AUDIT_HELPS_CHECK (final text,
# U_TEXTS 落点 8) no row passes C2 or C3 on a one-build board, counted as not passed in every pass count
PIN_NEVER = {MARK_NO_LENGTH: ("all4", "c3"), MARK_ONE_BUILD: ("all4", "c2", "c3")}


def read_pin(path):
    """A reference pin manifest (--pin-manifest) for the table: AUDIT_MERGED M12 table half (AM:551), M46 D and U
    (AM:313-314, user 17:46 item 8), RULES_GAPS 22:53. The lists are computed from the board marks as pin_tool.header
    computes them and must equal the header's (a difference refuses the table). -> {id, sha256, header, marks, held,
    dropped, nolen, onebuild, unstable, never: {board: verdict keys never true}, out: boards in no count}."""
    with open(path, "rb") as f:
        raw = f.read()
    m = json.loads(raw.decode("utf-8"))
    h = m.get("header") or {}
    B = m.get("boards") or {}
    held = sorted(b for b, pb in B.items() if MARK_OWN in ((pb or {}).get("marks") or []))
    bs = {b: (pb or {}) for b, pb in B.items() if b not in held}
    ids = lambda mark: sorted(b for b, pb in bs.items() if mark in (pb.get("marks") or []))  # noqa: E731
    got = {"held_for_director": held, "dropped": sorted(b for b, pb in bs.items() if pb.get("drop") or MARK_TOOL in (pb.get("marks") or [])),
           "no_like_for_like_length": ids(MARK_NO_LENGTH), "unstable_one_build": ids(MARK_ONE_BUILD),
           "unstable_ids": ids(MARK_UNSTABLE)}
    bad = ["header %s %s, board marks %s" % (k, sorted(h[k] or []), v) for k, v in got.items() if k in h and sorted(h[k] or []) != v]
    if bad:
        raise SystemExit("pin manifest %s: header and board marks disagree: %s" % (path, "; ".join(bad)))
    marks = {}
    for b, pb in sorted(bs.items()):
        for x in pb.get("marks") or []:
            marks.setdefault(x, []).append(b)
    never = {}
    for mark, keys in PIN_NEVER.items():
        for b in ids(mark):
            never[b] = tuple(sorted(set(never.get(b, ())) | set(keys)))
    return {"id": m.get("pin_id"), "sha256": hashlib.sha256(raw).hexdigest(), "path": path, "header": h, "marks": marks,
            "held": held, "dropped": got["dropped"], "nolen": got["no_like_for_like_length"],
            "onebuild": got["unstable_one_build"], "unstable": got["unstable_ids"], "never": never,
            "out": set(held) | set(got["dropped"]), "boards": set(B),
            "set_of": {b: (pb or {}).get("set", m.get("set")) for b, pb in B.items()}}


def rows(d, pin=None):
    """{id: row} of a set, each with `_e` (the pack's evaluate_row). With a pin (read_pin): a board dropped in the pin
    job or held for the director has no row here (in no count); on a no-like-for-like-length board and a one-build
    board the verdicts PIN_NEVER names are false (`_pin` names the marks).
    Where an id has more than one row, the first is the row (JUDGE_MERGED 5.3, JM:330; coordinator 11-17 13:1x, a v2 F7
    fix of the last-row reading); later_rows(d) lists the rest."""
    out = {}
    p = os.path.join(d, "rows.jsonl")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    if r["id"] not in out:   # the first row of a board is its row (JM:330)
                        out[r["id"]] = r
    if pin:
        out = {i: r for i, r in out.items() if i not in pin["out"]}
    for i, r in out.items():
        # the verdicts: the cited judge pack's bench.evaluate_row (JUDGE_MERGED 4.2); a row's own all4 / c*_ fields
        # are never counted
        if BENCH is None:
            raise SystemExit("no judge pack loaded (--code)")
        r["_e"] = BENCH.evaluate_row(r, human=BENCH.human_stats(os.path.join(d, "boards", i)) or {})
        # pcbnew connectivity on our saved output (harness/kboard.py stats, the counter of the bare board's row field
        # connections); kicad-cli DRC's unconnected_items (row field unconnected) stops at 499
        try:
            with open(board_file(d, i, "out_stats.json"), encoding="utf-8") as f:
                r["_out_unconnected"] = json.load(f).get("unconnected")
        except (OSError, ValueError):
            r["_out_unconnected"] = None
        if pin and i in pin["never"]:
            r["_e"] = dict(r["_e"], **{k: False for k in pin["never"][i]})
            r["_pin"] = [x for x in (MARK_NO_LENGTH, MARK_ONE_BUILD) if i in (pin["nolen"] if x == MARK_NO_LENGTH else pin["onebuild"])]
    return out


def raw_rows(d):
    """(firsts {id: the id's first row as written}, later [[id, n]]: every later row of an id with its row number n for
    that id, in file order) of a set's rows.jsonl (JM:330)."""
    firsts, later, n = {}, [], {}
    p = os.path.join(d, "rows.jsonl")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    i = r.get("id")
                    n[i] = n.get(i, 0) + 1
                    if i in firsts:
                        later.append([i, n[i]])
                    else:
                        firsts[i] = r
    return firsts, later


def later_rows(d):
    """JM:330: the rows after an id's first in a set's rows.jsonl, [[id, n]] (not read; listed)."""
    return raw_rows(d)[1]


def unrouted(r):
    """(open connections on our output, source). pcbnew connectivity of out_stats.json when present (same counter as
    the denominator), else the row's DRC count; 'drc capped' marks a DRC count at kicad-cli's 499 limit (a lower bound)."""
    u = r.get("_out_unconnected")
    if u is not None:
        return int(u), "out_stats"
    if r.get("unconnected") is None:
        return None, None
    capped = "unconnected_items" in (r.get("drc_capped_types") or [])
    return int(r["unconnected"]), "drc capped" if capped else "drc"


def bs_stages(r):
    """Stages that ended on a wall backstop: run_set's `backstop` column (STAT backstop in the final route files) and
    the pipeline's row flags s3_backstop / s5_backstop (any S3 / S5 run of the board, S2's cut included; REVIEW_BACKSTOP
    step 2). A row with any is a BACKSTOP row (list F kind 4): a result, scored like any other row on every measure (v2 3.3,
    3.7; JUDGE_MERGED.md X5). It counts in G1 of a Form 3 gate and in the reported backstop measure; every table prints,
    per arm, the backstop rows, their ids and how many are inside (a)."""
    if not r:
        return []
    s = set(r.get("backstop") or [])
    if r.get("s3_backstop"):
        s.add("S3")
    if r.get("s5_backstop"):
        s.add("S5")
    return sorted(s)


def signoff_field(r, f):
    """the sign-off's own value of row field f: the `_pipeline` name only (JUDGE_MERGED 4.2, X15.2; the row's all4 /
    c2_drc_clean are written only by bench.set_verdict_fields). It feeds printed comparison columns only; no count
    reads it. None when the row has no such field."""
    return r.get(f + "_pipeline")


def router_contract_fail(r):
    """fab_floor v4 (coordinator 11-15): True when the row fails the router contract (evaluate_row's router_ok false,
    else the row field router_contract_violations > 0), None when neither the verdict nor the row carries it"""
    if not r:
        return None
    e = r.get("_e")
    if e is not None and "router_ok" in e:
        return not e["router_ok"]
    if "router_contract_violations" in r:
        return bool(r.get("router_contract_violations"))
    return None


def drc_only_clean(r):
    """criterion 2 on the DRC excess alone, without the fab-floor types: the sign-off's c2_drc_clean"""
    return signoff_field(r, "c2_drc_clean")


def crit(r, k):
    """criterion k of a row (c1 / c2 / c3 / c5 / all4) by the cited judge pack's bench.evaluate_row (rows() sets `_e`;
    JUDGE_MERGED 4.2). No row: False. A row without a verdict raises: no count reads a row's own fields."""
    if not r:
        return False
    e = r.get("_e")
    if e is None:
        raise ValueError("row %s has no evaluate_row verdict (_e)" % r.get("id"))
    return bool(e.get(k))


def ok(r):
    """(a): all4 and no own-failure kind (4.3)."""
    return bool(r) and crit(r, "all4") and not own_failure(r)


def c3s(r):
    """c3* (X8): C1 and C2 and C3 by evaluate_row, on a row with no own-failure kind. Never called a pass."""
    return bool(r) and crit(r, "c1") and crit(r, "c2") and crit(r, "c3") and not own_failure(r)


def wl_ref(r):
    f = r.get("c3_wl_ref_field") or "wl_ref_mm"
    return r.get(f) if r.get(f) is not None else r.get("wl_ref_mm")


def beats(r):
    if not ok(r):
        return False
    e = r.get("_e")
    if e is not None:   # the numbers criterion 3 compares (evaluate_row: vias against vias_ref, wl against wl_ref_ll)
        v, vh, w, wh = r.get("vias"), e.get("vias_ref"), e.get("wl"), e.get("wl_ref_ll")
    else:
        v, vh, w, wh = r.get("vias"), r.get("h_vias", r.get("vias_ref")), r.get("wl_mm"), wl_ref(r)
    return None not in (v, vh, w, wh) and v < vh and w < wh


def board_file(setdir, bid, name="board.pcbr"):
    return os.path.join(setdir, "boards", bid, name)


def fp_vip(path):
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            return any(ln.startswith("FP ") and ln.split()[-1] == "1" for ln in f)
    except OSError:
        return None


def nonguide_neck(path):
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            lines = f.read().split("\n")
    except OSError:
        return None
    cls = {ln.split()[1]: ln.split(None, 2)[2] if len(ln.split()) > 2 else "" for ln in lines if ln.startswith("CLASS ")}
    for ln in lines:
        t = ln.split()
        if ln.startswith("TRACKRULE ") and len(t) > 3 and t[3] != "0" and not cls.get(t[1], "").startswith("guide_"):
            return True
    return False


def s3_vias(r):
    try:
        return int((r.get("detail_stats") or {}).get("vias"))
    except (TypeError, ValueError):
        return None


def attempts(r):
    d = r.get("detail_stats") or {}
    return d.get("attempts"), d.get("best_attempt")


def open_drc(r):
    """the row's kicad-cli DRC unconnected_items count (stops at 499): the alternative open count of the definitions"""
    return None if r.get("unconnected") is None else int(r["unconnected"])


def paired(a, b, ids, wl_key="wl_mm", open_src="pcbnew", cc=False):
    """b = the arm with the change, a = without. Our own numbers only. The table's definition: open = pcbnew's count
    (unrouted()), cost = wl_mm + 50 mm x vias, z = (cheaper - dearer) / sqrt(cheaper + dearer), ties dropped, no
    continuity correction. wl_key / open_src="drc" / cc=True: the alternatives the header states."""
    more = fewer = 0
    worst = (0, None)
    better = worse = 0
    left_out = {}   # X7: a board whose number the statistic needs is left out and listed (a missing count is None)
    for i in ids:
        x, y = a.get(i), b.get(i)
        if not x or not y or x.get("crash") or y.get("crash"):
            left_out[i] = "no row" if not (x and y) else "crash row"
            continue   # a backstop row is scored like any other (X5): it is compared
        if open_src == "drc":
            ox, oy = open_drc(x), open_drc(y)
        else:
            ox, oy = unrouted(x)[0], unrouted(y)[0]
        if ox is None or oy is None:
            left_out[i] = "open count missing"
            continue
        if oy > ox:
            more += 1
            if oy - ox > worst[0]:
                worst = (oy - ox, i)
        elif oy < ox:
            fewer += 1
        else:
            miss = [k for k, s in ((wl_key, x), ("vias", x), (wl_key, y), ("vias", y)) if s.get(k) is None]
            if miss:
                left_out[i] = "missing %s" % ", ".join(sorted(set(miss)))
                continue
            cx = x[wl_key] + 50.0 * x["vias"]
            cy = y[wl_key] + 50.0 * y["vias"]
            if cy < cx - 1e-9:
                better += 1
            elif cy > cx + 1e-9:
                worse += 1
    n = better + worse
    if cc:
        d = abs(better - worse) - 1.0
        z = (math.copysign(max(d, 0.0), better - worse) / math.sqrt(n)) if n else 0.0
    else:
        z = (better - worse) / math.sqrt(n) if n else 0.0
    return {"boards_more_open": more, "boards_fewer_open": fewer, "worst_open_increase": worst[0], "worst_board": worst[1],
            "equal_open_cost_better": better, "equal_open_cost_worse": worse, "sign_z": round(z, 2),
            "rule_open": more <= fewer, "rule_no_board_worse_10": worst[0] <= 10,
            "rule_z2": go2(better, worse),   # X6: the integer form; z stays a printed number
            "left_out": left_out}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("out")
    ap.add_argument("--pw", nargs=3, required=True, metavar=("OLD", "NEW", "NEWN"))
    ap.add_argument("--pwm", nargs=3, metavar=("OLD", "NEW", "NEWN"))
    ap.add_argument("--code", required=True)
    ap.add_argument("--d3", required=True, help="PCBWorld configs/datasets/d3.json: D3-A / B / C = easy / medium / hard train")
    ap.add_argument("--pwt", help="PW-T list (default <code>/box/q_pwt.json, the paper's test split)")
    ap.add_argument("--marked", default="")
    ap.add_argument("--router", default="?", help="router commit of the arms (printed in the header)")
    ap.add_argument("--judge", default="?", help="judge commit of the arms (printed in the header)")
    ap.add_argument("--script-commit", default="?", help="judge-repo commit holding this script (tools/l0_table.py)")
    ap.add_argument("--rerun", action="append", default=[], metavar="SET=RERUNSET",
                    help="rows of RERUNSET (a board rerun alone, same arm and env, after a wall backstop) replace "
                         "SET's rows of the same boards; repeatable")
    # JUDGE_MERGED 4.7: every table names the judge pack (its JUDGE_PACKS.md line or tag), the pin and the environment
    ap.add_argument("--pack", default="?", help="the judge pack (tag, or its line in design/JUDGE_PACKS.md)")
    ap.add_argument("--pin", default="?", help="the reference pin id (and manifest sha256)")
    ap.add_argument("--pin-manifest", help="the pin's REF_PIN_<id>.json: its marks enter the table (AUDIT_MERGED M12 table "
                                           "half, M46 D and U): dropped and held boards in no count, no-like-for-like-"
                                           "length boards never passed, one-build boards never pass C2 or C3")
    ap.add_argument("--env-id", default="?", help="the environment id (sha256 of JENV.json)")
    ap.add_argument("--valid", help="tools/valid.py's JSON for these rows (JUDGE_MERGED 5.1): with it, no verdict line "
                                    "is printed unless it says PASS and covers every rows file this table reads")
    a = ap.parse_args(argv)   # --row-fields is gone (JUDGE_MERGED 4.2): verdicts come from the pack's evaluate_row only
    read = [os.path.join(a.runs, s, "rows.jsonl") for s in list(a.pw) + list(a.pwm or [])]
    read += [os.path.join(a.runs, x.split("=", 1)[1], "rows.jsonl") for x in a.rerun]
    validity = "Validity: no tools/valid.py file given (JUDGE_MERGED 5.1); this is not a scored read-out."
    invalid = None   # M24: on a validity FAIL the lines are still computed on the rows as they stand, never a verdict
    if a.valid:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import valid as _valid
        vok, vprobs = _valid.readout_check(a.valid, read)
        if not vok:
            invalid = list(vprobs)
        else:
            with open(a.valid, "rb") as f:
                validity = "Validity: tools/valid.py PASS, file %s (sha256 %s), covering every rows file read here." % (
                    a.valid, hashlib.sha256(f.read()).hexdigest()[:16])
    global BENCH
    sys.path.insert(0, os.path.join(a.code, "router", "py"))
    import bench as _bench
    BENCH = _bench
    with open(os.path.abspath(__file__), "rb") as f:
        script_sha = hashlib.sha256(f.read()).hexdigest()[:16]
    arms = ("OLD", "NEW", "NEW-N")
    pin = read_pin(a.pin_manifest) if a.pin_manifest else None
    if pin and a.pin != "?" and a.pin.split()[0] != pin["id"]:
        raise SystemExit("--pin %s is not the manifest's pin_id %s" % (a.pin, pin["id"]))
    if pin and a.pin == "?":
        a.pin = "%s (manifest sha256 %s)" % (pin["id"], pin["sha256"][:16])
    P = {k: rows(os.path.join(a.runs, s), pin) for k, s in zip(arms, a.pw)}
    M = {k: rows(os.path.join(a.runs, s), pin) for k, s in zip(arms, a.pwm)} if a.pwm else {}
    # wall backstop (coordinator 11-15): every row of every arm in both sets that ended S3 / S5 on the wall backstop,
    # as run; a board rerun alone (--rerun) takes the rerun's row
    sets_arms = [("PW-679", k, s, P) for k, s in zip(arms, a.pw)] + ([("PW-M", k, s, M) for k, s in zip(arms, a.pwm)] if a.pwm else [])
    # M14 (JM 5.6, AUDIT_MERGED AM:264): this table is printed against the human, so a row with human_ref true or a
    # leak-lifting key set (on the row, or in its set's set.json env) is printed apart, "human-informed, not a result",
    # and enters no count, no (a) / (b) / all4 / c3* count and no number against the human
    leak, leak_note = leak_keys(a.code)
    set_leak = {}

    def why_human(r, sname):
        if not r:
            return []
        if sname not in set_leak:
            c = set_cfg(os.path.join(a.runs, sname))
            set_leak[sname] = ["set.json %s %s" % (src, x) for src in ("env_pcbr", "env") for x in env_leak(c.get(src), leak)]
        w = list(set_leak[sname]) + (["human_ref true"] if r.get("human_ref") is True else [])
        return w + ["%s %s" % (src, x) for src in ("run_env_pcbr", "run_env") for x in env_leak(r.get(src), leak)]

    def pass_or_apart(r, sname):
        return "human-informed, not a result" if why_human(r, sname) else ok(r)
    backstop = {"%s %s" % (t, k): {i: bs_stages(r) for i, r in D[k].items() if bs_stages(r)} for t, k, s, D in sets_arms}
    rr = dict(x.split("=", 1) for x in a.rerun)
    reruns = {}
    for t, k, s, D in sets_arms:
        if s in rr:
            R2 = rows(os.path.join(a.runs, rr[s]), pin)
            reruns["%s %s" % (t, k)] = {"set": s, "rerun_set": rr[s], "boards": {
                i: {"main_backstop": bs_stages(D[k].get(i)), "rerun_backstop": bs_stages(R2[i]),
                    "main_pass": pass_or_apart(D[k].get(i), s), "rerun_pass": pass_or_apart(R2[i], rr[s])} for i in sorted(R2)}}
            D[k].update(R2)
    no_rerun = {key: sorted(set(v) - set((reruns.get(key) or {}).get("boards", {}))) for key, v in backstop.items()}
    # X9: stale rows by the pack's bench.stale_rows; a set with one gets the banner and no all-four, (a) or (b) count
    stale = {"%s %s" % (t, k): stale_ids(D[k]) for t, k, s, D in sets_arms}
    human, human_why, no_human_ref = {}, {}, {}
    for t, k, s, D in sets_arms:
        key = "%s %s" % (t, k)
        rb = (reruns.get(key) or {}).get("boards", {})
        ws = {i: why_human(r, rr[s] if i in rb else s) for i, r in D[k].items()}
        human[key] = sorted(i for i, w in ws.items() if w)
        human_why[key] = {i: ws[i] for i in human[key]}
        for i in human[key]:
            D[k].pop(i)
        # a row without the field is counted here; valid.py 5.6e fails a scored set with one (human_ref must be false)
        no_human_ref[key] = sorted(i for i, r in D[k].items() if "human_ref" not in r)
    stale_arm = {("P", k): bool(stale.get("PW-679 %s" % k)) for k in arms}
    stale_arm.update({("M", k): bool(stale.get("PW-M %s" % k)) for k in arms} if a.pwm else {})
    def sha16(p):
        with open(p, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()[:16]
        rp = os.path.relpath(p, a.code) if os.path.abspath(p).startswith(os.path.abspath(a.code)) else None
        return "%s sha256" % ("<code>/" + rp.replace(os.sep, "/") if rp else "/".join(os.path.abspath(p).replace(os.sep, "/").split("/")[-4:])) + " " + h
    q5p = os.path.join(a.code, "baseline", "q5_pcbworld_679.json")
    pwtp = a.pwt or os.path.join(a.code, "box", "q_pwt.json")
    with open(q5p, encoding="utf-8") as f:
        q5 = json.load(f)
    with open(pwtp, encoding="utf-8") as f:
        pwt = {x["id"] for x in json.load(f)}
    with open(a.d3, encoding="utf-8") as f:
        d3 = json.load(f)
    allid = sorted(x["id"] for x in q5)
    d3t = {t: set(d3[t]["train"]) for t in ("easy", "medium", "hard")}
    for t, s in d3t.items():
        if s - set(allid):
            raise SystemExit("d3.json %s train has boards outside q5: %s" % (t, sorted(s - set(allid))[:5]))
    if pwt - set(allid):
        raise SystemExit("PW-T list has boards outside q5: %s" % sorted(pwt - set(allid))[:5])
    pin_n = None
    if pin:
        # M46 U (user 17:46 item 8): a board dropped in the pin job is in no board count and not in the drop count;
        # RULES_GAPS 22:53: a board held for the director is in no table. Every other board of q5 has a pin entry.
        miss = sorted(set(allid) - pin["boards"])
        if miss:
            raise SystemExit("pin %s has no entry for %d boards of q5: %s" % (pin["id"], len(miss), miss[:5]))
        allid = [i for i in allid if i not in pin["out"]]
        hs = pin["header"].get("sets") or {}
        names = sorted({str(pin["set_of"].get(i)) for i in allid})
        if len(names) == 1 and names[0] in hs:
            pin_n = hs[names[0]].get("n")
        elif len(hs) <= 1:
            pin_n = pin["header"].get("n")
        if pin_n is not None and pin_n != len(allid):
            raise SystemExit("pin %s header n %s differs from q5's boards after the pin's drops and holds (%d)" % (
                pin["id"], pin_n, len(allid)))
    outside = sorted(set(allid) - set().union(*d3t.values()))
    marked = [m for m in a.marked.split(",") if m]
    mk = {i for i in allid if i[:4] in marked}
    tiers = {"D3-A (easy)": [i for i in allid if i in d3t["easy"]], "D3-B (medium)": [i for i in allid if i in d3t["medium"]],
             "D3-C (hard)": [i for i in allid if i in d3t["hard"]], "PW-T": [i for i in allid if i in pwt], "PW-679": allid}
    # MERGED.md Q1 1.8: per board, how many exclusions the one project-file function empties (the board's own file)
    q5dir = os.path.dirname(os.path.abspath(q5p))
    excl = {}
    for x in q5:
        pcb = x.get("pcb")
        if pcb:
            try:
                import plat as _plat
                pcb = _plat.map_path(pcb)
            except ImportError:
                pass
            if not os.path.isabs(pcb):
                pcb = os.path.normpath(os.path.join(q5dir, pcb))
        excl[x["id"]] = drc_exclusions_emptied(pcb) if pcb else None
    res = {"provenance": {"router": a.router, "judge": a.judge, "pack": a.pack, "pin": a.pin, "environment_id": a.env_id,
                          "table_script": "tools/l0_table.py @ %s" % a.script_commit,
                          "table_script_sha256_16": script_sha,
                          "membership": {"q5 (PW-679)": sha16(q5p), "PW-T": sha16(pwtp),
                                         "D3 tiers (easy / medium / hard train)": sha16(a.d3)}},
           "outside_d3_split": outside,
           "sets": {"PW-679": dict(zip(arms, a.pw)), "PW-M": dict(zip(arms, a.pwm)) if a.pwm else None}, "marked": sorted(mk),
           "wall_backstop_as_run": backstop, "reruns": reruns, "backstop_without_rerun": no_rerun,
           "stale": stale, "drc_exclusions_emptied": excl,
           "tiers": {}, "criteria": {}}
    # M16 (JM 4.7): every table prints the machine's name, its core count and the worker layout beside C5; C5, the
    # timeout rows and the backstop rows are that machine's time, and every count containing C5 names the platform
    mach = {k: machine(set_cfg(os.path.join(a.runs, s))) for k, s in zip(arms, a.pw)}
    mach_m = {k: machine(set_cfg(os.path.join(a.runs, s))) for k, s in zip(arms, a.pwm)} if a.pwm else None
    mach_r = {x: machine(set_cfg(os.path.join(a.runs, x.split("=", 1)[1]))) for x in a.rerun}
    res["machine"] = mach
    if mach_m is not None:
        res["machine_pwm"] = mach_m
    if mach_r:
        res["machine_rerun"] = mach_r
    mach_of = {"PW-679": mach, "PW-M (own run)": mach_m or mach}
    res["human_informed"] = human
    res["human_informed_why"] = human_why
    res["leak_keys"] = {"keys": sorted(leak), "note": leak_note}
    res["human_ref_missing"] = no_human_ref
    if pin:
        res["provenance"]["pin_manifest"] = "%s sha256 %s" % (os.path.basename(pin["path"]), pin["sha256"][:16])
        # held boards are in no table, so no list here (RULES_GAPS 22:53)
        res["pin_marks"] = pin["marks"]
        res["pin_header"] = {k: pin["header"].get(k) for k in ("boards", "dropped_count", "n", "drop_cap", "drops")}
        # JM 1.5 (AUDIT_MERGED M45; K, coordinator 12:2x): a board a confirmation made unstable is in the register, not in
        # the manifest's header; its rows carry the register's further value sets (ref_register_sets), which
        # evaluate_row reads. Listed by name per set, from the rows file itself (a row printed apart is listed too).
        def reg_ids(sname):
            p = os.path.join(a.runs, sname, "rows.jsonl")
            out = set()
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    for ln in f:
                        if ln.strip():
                            r = json.loads(ln)
                            if r.get("ref_register_sets"):
                                out.add(r.get("id"))
            return sorted(out)
        res["register_unstable"] = {"%s %s" % (t, k): reg_ids(s) for t, k, s, D in sets_arms}

    def count(R, ids, is_stale=False):
        c = collections.Counter()
        for i in ids:
            r = R.get(i)
            c["rows"] += 1 if r else 0
            c["a_pass"] += ok(r)
            c["b_beats"] += beats(r)
            c["c3star"] += c3s(r)
            c["backstop_in_a"] += bool(ok(r) and bs_stages(r))
            # A5: the integrity check (kind 5) has not run on a row without integrity_ok (the hard tier)
            c["integrity_not_run"] += bool(r and r.get("integrity_ok") is None and not own_failure(r))
            for k, ck in (("c1_complete", "c1"), ("c2_drc_clean", "c2"), ("c3_vias_wl", "c3"), ("c5_time", "c5")):
                c[k] += crit(r, ck)
            # criterion 2 failed only by the fab-floor types (the sign-off's c2_drc_clean says clean: drc_only_clean)
            c["c2_fails_by_fab_types_only"] += bool(r and r.get("_e") is not None and drc_only_clean(r) and not crit(r, "c2")
                                                    and MARK_ONE_BUILD not in (r.get("_pin") or []))
            c["pin_never_passed"] += bool(r and r.get("_pin"))
            c["backstop_or_crash"] += bool(r and (bs_stages(r) or r.get("crash")))
            c["backstop"] += bool(bs_stages(r))
            c["finer_than_human"] += bool(r and r.get("finer_than_human"))
            # disclosure only, never in a verdict (A's judge, coordinator 11-15: pair_gap_neck left criterion 2's types);
            # counted only on rows that carry the fields, so tables of older rows are unchanged
            for k in DISCLOSE:
                if r and k in r:
                    c[k] += bool(r.get(k))
            # fab_floor v4: via_below_class on our board is the router contract, not a criterion-2 type; all4 needs
            # router_ok. A failing count of its own, next to criterion 2, on rows whose verdict or fields carry it
            rc = router_contract_fail(r)
            if rc is not None:
                c["router_contract_fail"] += rc
            # the industry's metric: connections routed per 100, KiCad's (pcbnew) connectivity count on the bare board
            # (row field connections) and on our output (out_stats.json, see unrouted()); a board without a row or
            # without the two numbers is left out of the sum and counted in conn_rows_missing
            u, src = unrouted(r) if r else (None, None)
            if r and r.get("connections") is not None and u is not None:
                c["conn_total"] += int(r["connections"])
                c["conn_unrouted"] += min(u, int(r["connections"]))
                c["conn_src_" + src.replace(" ", "_")] += 1
                if src == "out_stats" and r.get("unconnected") is not None and int(r["unconnected"]) != u:
                    c["conn_drc_differs"] += 1
            else:
                c["conn_rows_missing"] += 1
        d = dict(c, boards=len(ids))
        for k in ("rows", "a_pass", "b_beats", "c3star", "backstop_in_a"):
            d.setdefault(k, 0)
        d["routed_per_100"] = round(100.0 * (d.get("conn_total", 0) - d.get("conn_unrouted", 0)) / d["conn_total"], 2) if d.get("conn_total") else None
        if is_stale:   # X9.3: a stale row is neither a pass nor a failure, so the set prints no all-four / (a) / (b) count
            for k in ("a_pass", "b_beats", "c3star", "backstop_in_a"):
                d[k] = None
        return d
    for t, ids in tiers.items():
        res["tiers"][t] = {k: count(P[k], ids, stale_arm[("P", k)]) for k in arms}
        res["tiers"][t + " without marked"] = {k: count(P[k], [i for i in ids if i not in mk], stale_arm[("P", k)]) for k in arms}
    if M:
        mid = sorted(set().union(*[set(M[k]) for k in arms]))
        res["tiers"]["PW-M (own run)"] = {k: count(M[k], mid, stale_arm[("M", k)]) for k in arms}
    res["backstop_in_a"] = {"%s %s" % (t, k): (None if stale_arm[("P" if t == "PW-679" else "M", k)] else
                                                 sum(1 for i in backstop["%s %s" % (t, k)] if ok(D[k].get(i))))
                            for t, k, s, D in sets_arms}
    # groups from OLD's rows (board files of OLD / NEW for vip and necks)
    old_dir, new_dir = (os.path.join(a.runs, s) for s in (a.pw[0], a.pw[1]))
    O = P["OLD"]
    g = collections.OrderedDict()
    g["human via count 0"] = [i for i in allid if O.get(i) and O[i].get("h_vias") == 0]
    g["passing exactly on the human via count"] = [i for i in allid if ok(O.get(i)) and O[i].get("vias") == O[i].get("h_vias")]
    g["via-in-pad (FP vip, OLD's board.pcbr)"] = [i for i in allid if fp_vip(board_file(old_dir, i))]
    g["layer-role (R1)"] = [i for i in allid if i[:4] in R1]
    g["45 s rule (R10)"] = [i for i in allid if O.get(i) and O[i].get("layers") == 2 and (O[i].get("pads") or 0) <= 600
                           and s3_vias(O[i]) is not None and O[i].get("h_vias") is not None and s3_vias(O[i]) > O[i]["h_vias"]]
    g["non-guide neck row (NEW's board.pcbr)"] = [i for i in allid if nonguide_neck(board_file(new_dir, i))]
    used = set().union(*[set(v) for v in g.values()])
    g["rest"] = [i for i in allid if i not in used]
    # a backstop row is scored like any other (X5): the leak / neck groups compare it; an arm whose set has a stale row
    # gives no pass count (X9.3)
    def passes(k, ids):
        return None if stale_arm[("P", k)] else sum(ok(P[k].get(i)) for i in ids)

    def moved(x, y, ids):   # (lost, gained) from arm x to arm y; None when either set has a stale row
        if stale_arm[("P", x)] or stale_arm[("P", y)]:
            return None, None
        return (sorted(i for i in ids if ok(P[x].get(i)) and not ok(P[y].get(i))),
                sorted(i for i in ids if ok(P[y].get(i)) and not ok(P[x].get(i))))
    res["groups"] = {}
    for name, ids in g.items():
        (ll, lg), (nl, ng) = moved("OLD", "NEW-N", ids), moved("NEW-N", "NEW", ids)
        res["groups"][name] = {"boards": len(ids), "pass": {k: passes(k, ids) for k in arms},
                               "leak OLD->NEW-N": {"lost": None if ll is None else len(ll), "gained": None if lg is None else len(lg)},
                               "necks NEW-N->NEW": {"lost": None if nl is None else len(nl), "gained": None if ng is None else len(ng)}}
    res["paired"] = {"leak: NEW-N (with) vs OLD (without)": paired(P["OLD"], P["NEW-N"], allid),
                     "necks: NEW (with) vs NEW-N (without)": paired(P["NEW-N"], P["NEW"], allid)}
    if M:
        res["paired_pwm"] = {"leak": paired(M["OLD"], M["NEW-N"], mid), "necks": paired(M["NEW-N"], M["NEW"], mid)}
    # the definitions the header states (coordinator 11-15, from L0_CHECK.md's definition gaps): each alternative
    # recomputed here, and whether it changes a rule outcome
    comps = [("PW-679 leak", P["OLD"], P["NEW-N"], allid), ("PW-679 necks", P["NEW-N"], P["NEW"], allid)]
    if M:
        comps += [("PW-M leak", M["OLD"], M["NEW-N"], mid), ("PW-M necks", M["NEW-N"], M["NEW"], mid)]
    rk = ("rule_open", "rule_no_board_worse_10", "rule_z2")
    alt = {}
    for name, A, B, ids in comps:
        base = paired(A, B, ids)
        v = {"table (wl_mm, pcbnew open, no correction)": base,
             "wl_exact_mm": paired(A, B, ids, wl_key="wl_exact_mm"),
             "DRC open count": paired(A, B, ids, open_src="drc"),
             "continuity correction": paired(A, B, ids, cc=True)}
        alt[name] = {"z": {k: x["sign_z"] for k, x in v.items()},
                     "counts": {k: "%d more / %d fewer open; %d cheaper / %d dearer" % (
                         x["boards_more_open"], x["boards_fewer_open"], x["equal_open_cost_better"], x["equal_open_cost_worse"])
                         for k, x in v.items()},
                     "rule_outcome_changed": sorted(k for k, x in v.items() if any(x[r] != base[r] for r in rk))}
    res["definitions"] = {
        "paired_alternatives": alt,
        "open_pcbnew_vs_drc_differs": {"%s %s" % (t, k): {i: {"pcbnew (out_stats)": r.get("_out_unconnected"), "DRC": r.get("unconnected"),
                                                              "C": r.get("connections")}
                                                          for i, r in sorted(D[k].items())
                                                          if r.get("_out_unconnected") is not None and r.get("unconnected") is not None
                                                          and int(r["unconnected"]) != int(r["_out_unconnected"])}
                                       for t, k, s, D in sets_arms},
        "R1": list(R1), "R10_45s_boards": len(g["45 s rule (R10)"]), "R10_45s_MERGED_P2": 56}
    res["definitions"]["any_rule_outcome_changed"] = sorted("%s: %s" % (n, ", ".join(v["rule_outcome_changed"]))
                                                            for n, v in alt.items() if v["rule_outcome_changed"])
    # S3 attempts
    res["s3_attempts"] = {k: {"attempts": dict(collections.Counter(str(attempts(r)[0]) for r in P[k].values())),
                              "kept": dict(collections.Counter(str(attempts(r)[1]) for r in P[k].values()))} for k in arms}
    # 2.7 lines
    o, n = res["tiers"]["PW-679"]["OLD"]["a_pass"], res["tiers"]["PW-679"]["NEW-N"]["a_pass"]
    hi27 = ["PW-679 %s %s" % (k, ", ".join(human["PW-679 %s" % k])) for k in ("OLD", "NEW-N") if human["PW-679 %s" % k]]
    if o is None or n is None:
        verdict = "stale rows in a compared set: no line is read (X9.3)"
    elif hi27:
        # M14: these rows are in no count, and a line read on the rest would compare a different board set; no line
        verdict = "human-informed rows in a compared set (%s): no line is read (JUDGE_MERGED 5.6, AUDIT_MERGED M14)" % (
            "; ".join(hi27))
    else:
        verdict = ("no measurable loss" if n >= o - 14 else
                   ("measured loss" if n >= o - 37 else "below OLD - 37: stop, the number goes to the user first"))
    res["lines_2_7"] = {"OLD": o, "NEW-N": n, "verdict": verdict}
    (ll, lg), (nl, ng) = moved("OLD", "NEW-N", allid), moved("NEW-N", "NEW", allid)
    res["changed_state"] = {"leak OLD->NEW-N": {"lost": ll, "gained": lg}, "necks NEW-N->NEW": {"lost": nl, "gained": ng}}
    # rows that criterion 2 fails on the fab-floor types alone (the row's own c2_drc_clean says clean), per set and arm,
    # with the nonzero fab types; and whether the row would pass all four without them
    res["c2_fab_only_rows"] = {}
    for t, k, s, D in sets_arms:
        lst = {}
        for i, r in sorted(D[k].items()):
            if MARK_ONE_BUILD in (r.get("_pin") or []):   # its C2 is false by the pin's mark, not by the fab types
                continue
            if r.get("_e") is not None and drc_only_clean(r) and not crit(r, "c2"):
                lst[i] = {"fab_types": {x: v for x, v in (r.get("fab_floor_by_type") or {}).items() if v},
                          "fab_floor_error": r.get("fab_floor_error"),
                          "would_pass_without": bool(r.get("_e")["c1"] and r["_e"]["c3"] and r["_e"]["c5"] and not own_failure(r))}
        res["c2_fab_only_rows"]["%s %s" % (t, k)] = lst
    # X1.5 with AUDIT_MERGED M50 (J_A.md:123): a type capped on our board that the board's own rules can give severity
    # error is "capped, not comparable"; evaluate_row names it (J's code). A C2 failure with its cause, never kind 6 (M61)
    res["c2_not_comparable"] = {"%s %s" % (t, k): {i: c for i, c in ((i, nc_cause(r)) for i, r in sorted(D[k].items())) if c}
                                for t, k, s, D in sets_arms}
    res["marked_rows"] = {i: dict({k: {"pass": ok(P[k].get(i)), "c2": crit(P[k].get(i), "c2"),
                                       "fab": (P[k].get(i) or {}).get("fab_floor_by_type")} for k in arms},
                                  note=MARK_NOTE.get(i[:4], "")) for i in sorted(mk)}
    os.makedirs(a.out, exist_ok=True)
    hmd = ["Human-informed, not a result (JUDGE_MERGED 5.6): %s." % (
        "; ".join("%s %s" % (key, ", ".join(v)) for key, v in human.items() if v) or "none"), ""]
    if any(human.values()):
        hmd += ["Why (AUDIT_MERGED M14; leak-lifting keys read: %s): %s. These rows are in no count of this table." % (
            ", ".join(sorted(leak)), "; ".join("%s %s" % (key, ", ".join("%s %s" % (i, " + ".join(w)) for i, w in v.items()))
                                               for key, v in human_why.items() if v)), ""]
    if leak_note:
        hmd += ["Leak-lifting keys: %s." % leak_note, ""]
    if any(no_human_ref.values()):
        hmd += ["Rows without a human_ref field, counted here; tools/valid.py 5.6e fails a scored set with one: %s." % (
            "; ".join("%s %s" % (key, ", ".join(v)) for key, v in no_human_ref.items() if v)), ""]
    if invalid is not None:
        # M24 (J_A.md:147): no verdict, recorded as invalid; the gate's lines on the rows as they stand, under the heading
        # "invalid, for the director"; no table and no L0_TABLE.json (nothing a reader could take for a scored read-out)
        md = ["# L0 table (MERGED.md P2)", "", "VALIDITY FAIL (tools/valid.py file %s, JUDGE_MERGED 5.1): no verdict "
              "line is printed." % a.valid, ""] + ["- " + x for x in invalid] + [
              "", "## invalid, for the director", "",
              "This look has no verdict and is recorded as invalid (AUDIT_MERGED M24, J_A.md:147). The gate's lines, "
              "computed on the rows as they stand, are printed for the director, never as a verdict.", "",
              "2.7 lines on the rows as they stand: OLD (a) %s, NEW-N (a) %s (machines, M16: OLD %s; NEW-N %s); they "
              "would read: %s." % ("stale" if o is None else o, "stale" if n is None else n, machine_text(mach["OLD"]),
                                    machine_text(mach["NEW-N"]), verdict), ""] + hmd
        if verdict.startswith("below"):
            md += ["That reading is the stop line: the idea's remaining look needs the director's written line that the "
                   "cause of the validity FAIL lay outside the arm under test; without it the idea has no look left.", ""]
        md += ["The look after it (K_A.md:121, v2 4.2): %s. These rows are kept and listed, enter no count, and are not "
               "used to change the code." % LOOK2_AFTER_VOID_OR_INVALID]
        with open(os.path.join(a.out, "L0_TABLE.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(md) + "\n")
        print("\n".join(md))
        return 1
    with open(os.path.join(a.out, "L0_TABLE.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    # X9 (JUDGE_MERGED): stale rows by the cited pack's bench.stale_rows (not judged by fab_floor v7 on landing inputs);
    # a set with one prints this banner and no all-four, (a) or (b) count
    per_set = [(s, len(stale["%s %s" % (t, k)]), len(D[k])) for t, k, s, D in sets_arms]
    n_all, m_all = sum(x[1] for x in per_set), sum(x[2] for x in per_set)
    banner = ["**%d of %d rows are stale (not judged by fab_floor v7 on landing inputs, bench.stale_rows of the cited "
              "pack): those sets print no all-four, (a) or (b) count; read them with the bench of the pack that judged "
              "them.** (per set: %s)" % (n_all, m_all, "; ".join("%s %d / %d" % x for x in per_set if x[1]))] if n_all else []
    res["stale_banner"] = banner
    with open(os.path.join(a.out, "L0_TABLE.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    nz = {i: n for i, n in excl.items() if n}
    md = ["# L0 table (MERGED.md P2)", ""] + [x for b in banner for x in (b, "")] + [
          "Judge pack %s; pin %s; environment %s (JUDGE_MERGED 4.7)." % (a.pack, a.pin, a.env_id), "", validity, "",
          "Commits: router %s, judge %s, table script tools/l0_table.py at judge-repo commit %s (sha256 %s)." % (
              a.router, a.judge, a.script_commit, script_sha), "",
          "DRC exclusions emptied (MERGED.md Q1 1.8, the length of the list in the board's own project file; reported, "
          "never judged): %s; 0 on the other %d boards%s." % (
              ", ".join("%s %d" % kv for kv in sorted(nz.items())) or "none",
              sum(1 for n in excl.values() if n == 0),
              (", no project file on %d" % sum(1 for n in excl.values() if n is None)) if any(n is None for n in excl.values()) else ""),
          "The designer's DRC exclusions were removed from the project file for both boards. Every violation KiCad lists "
          "is counted on both, and the number removed is shown per board.", "",
          "sets: %s" % json.dumps(res["sets"]), "",
          "Mode: every arm is fully automatic (no human copper kept). No assisted row is in L0. A row that read the "
          "human's numbers (human_ref true, or a leak-lifting key set) is printed apart below and is in no count "
          "(JUDGE_MERGED 5.6, AUDIT_MERGED M14).", ""] + hmd
    if pin:
        jn = lambda v: ", ".join(v) or "none"   # noqa: E731
        ph = pin["header"]
        md += ["Pin marks (JUDGE_MERGED 1.5, 1.11; pin %s): dropped in the pin job, in no board count and not in the drop "
               "count (v2 3.5): %s; no like-for-like length, in the board count and never passed: %s; reference unstable: "
               "%s; reference unstable, one build, never passes C2 or C3: %s." % (
                   pin["id"], jn(pin["dropped"]), jn(pin["nolen"]), jn(pin["unstable"]), jn(pin["onebuild"])), "",
               "Pin header (AUDIT_MERGED M12, M46): boards %s, dropped_count %s, n %s (PW-679 boards here: %d), drop_cap %s; "
               "drops: %s. Manifest %s." % (ph.get("boards"), ph.get("dropped_count"), ph.get("n"), len(allid), ph.get("drop_cap"),
                                           "; ".join("%s %s" % kv for kv in sorted((ph.get("drops") or {}).items())) or "none",
                                           res["provenance"]["pin_manifest"]), ""]
        ru = "; ".join("%s: %s" % (k, ", ".join(v)) for k, v in res["register_unstable"].items() if v) or "none"
        md += ["Reference unstable by the confirmation register (JUDGE_MERGED 1.5, AUDIT_MERGED M45; rows that carry "
               "ref_register_sets, every value set read by evaluate_row; K, coordinator 12:2x): %s." % ru, ""]
        other = {k: v for k, v in pin["marks"].items() if k not in (MARK_UNSTABLE, MARK_NO_LENGTH, MARK_TOOL, MARK_ONE_BUILD)}
        if other:
            md += ["Other pin marks: %s." % "; ".join("%s: %s" % (k, ", ".join(v)) for k, v in sorted(other.items())), ""]
        if pin["held"]:
            md += ["Boards held for the director (RULES_GAPS 11-16 22:53) are in no table until the director rules.", ""]
    mline = "Machine (C5, the timeout rows and the backstop rows are that machine's time): %s." % "; ".join(
        "%s %s" % (k, machine_text(mach[k])) for k in arms)
    if mach_m is not None:
        mline += " PW-M (own run): %s." % "; ".join("%s %s" % (k, machine_text(mach_m[k])) for k in arms)
    for x, m in mach_r.items():
        mline += " Rerun %s: %s." % (x, machine_text(m))
    md += [mline + " A time on a PC is stated only from rows run on the PC (JUDGE_MERGED 4.7, AUDIT_MERGED M16).", ""]
    alt = res["definitions"]["paired_alternatives"]
    order = [n for n in ("PW-679 leak", "PW-679 necks", "PW-M leak", "PW-M necks") if n in alt]
    zs = lambda key: " / ".join("%.2f" % alt[n]["z"][key] for n in order)   # noqa: E731
    dd = res["definitions"]["open_pcbnew_vs_drc_differs"]
    ddb = sorted({i for v in dd.values() for i in v})
    md += ["Tier membership (coordinator 11-15, the paper's split files): D3-A / D3-B / D3-C = d3.json easy / medium / hard "
           "`train` (%d / %d / %d boards); PW-T = %s (%d boards, the paper's test split, d3.json `test`); PW-679 = all %d "
           "boards of q5. Files: %s." % (len(tiers["D3-A (easy)"]), len(tiers["D3-B (medium)"]), len(tiers["D3-C (hard)"]),
                                        os.path.basename(pwtp), len(tiers["PW-T"]), len(allid), json.dumps(res["provenance"]["membership"])), "",
           "Boards of PW-679 outside the paper's D3 split (in no D3 tier): %s." % (", ".join(outside) or "none"), "",
           "Definitions (each with what the independent check measured, results\\L0\\L0_CHECK.md, judge-repo 45a1b3a; "
           "z in the order %s; this script recomputes every alternative):" % " / ".join(order),
           "- Sign test (2.13): cost = wl_mm + 50 mm x vias at equal open count. With wl_exact_mm (criterion 3's field) "
           "z is %s (check: 8.02 / 4.51 / 1.09 / -0.71); the table's z is %s." % (zs("wl_exact_mm"), zs("table (wl_mm, pcbnew open, no correction)")),
           "- Open counts: pcbnew's (out_stats.json unconnected, the counter of the denominator C). They differ from "
           "kicad-cli DRC's unconnected_items, which stops at 499, only on %s (%s). With DRC's count z is %s (check: "
           "8.13 / 4.38 on PW-679)." % (", ".join(b[:4] for b in ddb) or "no board",
                                         "; ".join("%s: %s" % (k, ", ".join("%s pcbnew %s, DRC %s, C %s" % (i[:4], x["pcbnew (out_stats)"], x["DRC"], x["C"])
                                                                            for i, x in v.items())) for k, v in dd.items() if v) or "-",
                                         zs("DRC open count")),
           "- No continuity correction is applied. With one z is %s (check: 8.03 / 4.39 / 0.67 / -0.35)." % zs("continuity correction"),
           "- The R1 layer-role list is hardcoded in this script (%s), not read from a separate source." % " ".join(R1),
           "- The 45 s rule group has %d boards by this script's rule (2 layers, <= 600 pads, OLD's S3 vias > human), "
           "against %d in MERGED P2." % (res["definitions"]["R10_45s_boards"], res["definitions"]["R10_45s_MERGED_P2"]),
           "- Rule outcomes (2.13: open, no board worse by more than 10, z >= 2) under each alternative: %s." % (
               "none changes" if not res["definitions"]["any_rule_outcome_changed"] else
               "CHANGED: " + "; ".join(res["definitions"]["any_rule_outcome_changed"])), "",
           "Connections routed per 100 = 100 x (C - U) / C, summed over the tier's boards. C = connections to make: KiCad's "
          "(pcbnew) unconnected count on the bare board, all copper removed (harness/kboard.py stats, "
          "GetUnconnectedCount(False); row field connections). U = connections still open on our output: the same "
          "counter on our saved output board (out_stats.json), capped at C per board. It equals kicad-cli DRC's "
          "unconnected_items (row field unconnected) except where DRC stops at its 499-item limit; counts of each source "
          "and of disagreements are in the criteria table (conn_src_*, conn_drc_differs). Boards without the two numbers "
          "are left out of both sums and counted in conn_rows_missing. The 2.13 paired statistics read the same U.", "",
          "| tier | boards | %s | %s | OLD routed/100 | NEW routed/100 | NEW-N routed/100 |" % (
              " | ".join("%s (a, %s)" % (k, host_label(mach[k])) for k in arms),
              " | ".join("%s (b, %s)" % (k, host_label(mach[k])) for k in arms)),
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    def cell(x):
        return "stale" if x is None else str(x)
    for t, v in res["tiers"].items():
        tl = t
        if t == "PW-M (own run)" and mach_m != mach:   # the column hosts are PW-679's; this row names its own
            tl = "%s (on %s)" % (t, "; ".join("%s %s" % (k, host_label(mach_m[k])) for k in arms))
        md.append("| %s | %d | %s |" % (tl, v["OLD"]["boards"], " | ".join(
            [cell(v[k]["a_pass"]) for k in arms] + [cell(v[k]["b_beats"]) for k in arms] + [str(v[k]["routed_per_100"]) for k in arms])))
    md += ["", "(a) all four criteria (C1, C2 with the fab types, C3, C5 and the router contract) and no own-failure kind "
           "(list F kinds 1-3 and 5-8); a backstop row is scored like any other (v2 3.3). (b) (a) and vias < human and WL < "
           "human, strictly. c3* (C1, C2, C3, no own-failure kind) is a reported measure, never a pass. Verdicts: the judge's "
           "bench.evaluate_row from the cited code package (%s); (b) compares vias with vias_ref and wl with wl_ref_ll, the "
           "numbers criterion 3 compares. \"stale\": the set has stale rows (banner above)." % a.code]
    md += ["", "Pin fields each measure reads (Part 5 A1, AUDIT_MERGED M58): %s." % "; ".join(
        "%s: %s" % (m, ", ".join(f) or "none") for m, f in MEASURE_PIN_FIELDS.items())]
    for sname in [s for s in ("PW-679", "PW-M (own run)") if s in res["tiers"]]:
        md += ["", "| criterion, %s | %s |" % (sname, " | ".join("%s (%s)" % (k, host_label(mach_of[sname][k])) for k in arms)),
               "|---|---|---|---|"]
        disc = tuple(x for x in DISCLOSE if any(x in res["tiers"][sname][k] for k in arms))
        rcf = ("router_contract_fail",) if any("router_contract_fail" in res["tiers"][sname][k] for k in arms) else ()
        for c in ("c1_complete", "c2_drc_clean") + rcf + ("c2_fails_by_fab_types_only", "c3_vias_wl", "c5_time", "c3star",
                  "backstop", "backstop_in_a", "backstop_or_crash", "integrity_not_run", "finer_than_human") + disc + (
                  ("pin_never_passed",) if pin else ()) + ("rows",
                  "conn_total", "conn_unrouted", "conn_rows_missing", "conn_src_out_stats", "conn_src_drc",
                  "conn_src_drc_capped", "conn_drc_differs"):
            md.append("| %s | %s |" % (c, " | ".join(cell(res["tiers"][sname][k].get(c, 0)) for k in arms)))
        md += ["", "c3star: rows with C1, C2 and C3 and no own-failure kind (a reported measure, never called a pass; it "
               "leaves out C5 and the router contract, whose failures are router_contract_fail). backstop_in_a: backstop "
               "rows inside the (a) count. integrity_not_run: rows without an integrity check (A5: the hard tier until the "
               "check runs there); an (a) count over such rows is printed with \"integrity not run\"." + (
                   " pin_never_passed: rows on a board the pin marks no like-for-like length or reference unstable, one "
                   "build (never passed; the latter never passes C2 or C3)." if pin else "")]
        if rcf:
            md += ["", "router_contract_fail: rows failing the router contract (fab_floor v4: a via below its class on our "
                   "board, outside the BGA fan-out exemption; evaluate_row's router_ok false). It is not a criterion-2 type; "
                   "all four needs router_ok. via_below_class / human_via_below_class / router_contract_violations above are "
                   "disclosure counts (rows with a nonzero value)."]
    md += ["", "Wall backstop (S3 / S5 ended on the wall backstop; the one place where load can change a result): a row "
           "with STAT backstop in its route files or the row flag s3_backstop / s5_backstop (S2's cut included) is a "
           "BACKSTOP row (list F kind 4): a result, scored like any other row on every measure, compared in the paired "
           "statistics and the changed-state lists (v2 3.3, 3.7; JUDGE_MERGED X5). It counts in G1 of a Form 3 gate and "
           "in this reported measure. A board rerun alone (--rerun) takes the rerun's row.", "",
           "| set, arm (machine whose time it is, M16) | backstop rows as run (ids) | inside (a) | rerun set | rerun: still on the backstop / pass |",
           "|---|---|---|---|---|"]
    for key, v in backstop.items():
        rk = reruns.get(key) or {}
        st, ak = key.rsplit(" ", 1)
        md.append("| %s (%s) | %d: %s | %s | %s | %s |" % (
            key, host_label(mach_of["PW-679" if st == "PW-679" else "PW-M (own run)"][ak]), len(v), ", ".join("%s (%s)" % (i[:4], "+".join(s)) for i, s in sorted(v.items())) or "none",
            cell(res["backstop_in_a"].get(key)),
            rk.get("rerun_set", "-"), ", ".join("%s: %s / %s" % (i[:4], "+".join(b["rerun_backstop"] or []) or "no", b["rerun_pass"])
                                                 for i, b in sorted(rk.get("boards", {}).items())) or "-"))
    if any(no_rerun.values()):
        md.append("")
        md.append("Not rerun (rows scored as they are): %s" % json.dumps({k: v for k, v in no_rerun.items() if v}))
    md += ["", "Rows that criterion 2 fails on the fab-floor types alone (row field c2_drc_clean true; evaluate_row adds "
           "fab_floor_by_type), per set and arm: board, nonzero types, and whether all four would pass without them.", "",
           "| set, arm | rows | boards (types; passes all four without them) |", "|---|---|---|"]
    for key, lst in res["c2_fab_only_rows"].items():
        md.append("| %s | %d | %s |" % (key, len(lst), "; ".join(
            "%s (%s%s; %s)" % (i[:4], ", ".join("%s %d" % kv for kv in sorted(v["fab_types"].items())),
                               (" fab_floor_error" if v["fab_floor_error"] else ""), "yes" if v["would_pass_without"] else "no")
            for i, v in lst.items()) or "-"))
    md += ["", "C2 not comparable (JUDGE_MERGED X1.5 with AUDIT_MERGED M50: a C2 failure with its cause, never kind 6): %s." % (
        "; ".join("%s %s %s" % (key, i, c) for key, v in res["c2_not_comparable"].items() for i, c in v.items()) or "none")]
    md += ["", "| group (from OLD's rows) | boards | %s | leak lost / gained | necks lost / gained |" % " | ".join(
        "%s (%s)" % (k, host_label(mach[k])) for k in arms),
           "|---|---|---|---|---|---|---|"]
    for name, v in res["groups"].items():
        md.append("| %s | %d | %s | %s / %s | %s / %s |" % (name, v["boards"], " | ".join(cell(v["pass"][k]) for k in arms),
                  v["leak OLD->NEW-N"]["lost"], v["leak OLD->NEW-N"]["gained"], v["necks NEW-N->NEW"]["lost"], v["necks NEW-N->NEW"]["gained"]))
    md += ["", "2.13 paired statistics (our own numbers):"]
    for k, v in res["paired"].items():
        md.append("- PW-679, %s: %s" % (k, json.dumps(v)))
    for k, v in (res.get("paired_pwm") or {}).items():
        md.append("- PW-M (own run), %s: %s" % (k, json.dumps(v)))
    md += ["", "2.7 lines (machines, M16: OLD %s; NEW-N %s): %s" % (machine_text(mach["OLD"]), machine_text(mach["NEW-N"]),
                                                                    json.dumps(res["lines_2_7"])), "", "S3 attempts / kept: %s" % json.dumps(res["s3_attempts"]), "",
           "Marked boards: %s" % json.dumps(res["marked_rows"]), "", "Changed state: %s" % json.dumps(res["changed_state"])]
    with open(os.path.join(a.out, "L0_TABLE.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md[:40]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
