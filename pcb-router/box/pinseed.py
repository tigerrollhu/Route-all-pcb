"""pinseed.py: a scored run reads the human reference from the pin only (JUDGE_MERGED.md 1.1, 1.7, 1.8; owner G).

The pin: files at <data root>\\judge_pins\\<pin id>\\<set>\\<board id>\\ and the manifest R\\pins\\REF_PIN_<pin id>.json
(written by R\\pins\\pin_tool.py). Per board the manifest holds "set", "files" {name: sha256} (the files a verdict
reads, PIN_FILES), "board_files" {".kicad_pcb" / ".kicad_pro" / ".kicad_dru": sha256 or null} and "judged" (the
judged values, named as the row's reference fields).

  preflight(man, root, boards)  before the first row: a missing board, a missing file, a wrong sha256, or a board
                                file that is not the pinned one stops the set (1.8)
  seed(man, man_sha, root, bid, jd, register=None, seq=None)
                                before a board starts: the pinned files are copied into its judge dir and each copy is
                                checked against the manifest (a failure stops that job; the set fails validity, 5.5).
                                The seal also carries what bench.augment writes on the row (AUDIT_MERGED M48 / M53;
                                final JM 1.4, 1.5, 1.8, 1.11): judged (the manifest board's judged values, with
                                wl_ref_trim_kicad_mm), ref2 (the checker's judged values as ref2_<key>, only on a board
                                marked "reference unstable"), marks (the manifest board's), register_sets (the value
                                sets the confirmation register `register` holds for the board in its state after entry
                                `seq`, other than the two builds') and pin_confirm_seq (= seq). ingest_report.build2.json
                                (the checker's report, M48) is a pinned file like the others.
Where a file lands in the judge dir: PLACE (ref_stats.json in ref\\, as signoff.signoff's ref cache), else its name.
The manifest's report block via_in_pad_decl (the board file's own via-in-pad declaration, computed by the pin job;
JUDGE_MERGED 1.2, AUDIT_MERGED M44 D) is written into the judge dir as via_in_pad_decl.json and sealed with the copies;
fab_floor's declared exemptions read it (--vip-decl). A board without the block: preflight and seed refuse it.
own.kicad_pro (harness\\ownpro.py OWN_PRO) is pinned only for a board with no .kicad_pro: the project file KiCad 9.0.8
wrote on its first load of the original (RULES_GAPS.md 11-16 16:5x, reading (iii)); every judge path reads it from the
judge dir through ownpro.own_project.
A new pin (JM 1.9; AUDIT_MERGED M47): moved_values / supersede_check read the previous and the new manifest and the
record REF_PIN_<new id>.supersedes.json beside the new one (supersedes_path; pins\\newpin.py writes it, never changed
once written; its stamp is its own file REF_PIN_<new id>.supersedes.stamp.json, stamp_path, naming its sha256): every moved
board with its values, each covered by a cause of 1.9's closed list (CAUSES), the third being a default flip adopted
through a Form 3 Go; run_set's scored_setup refuses a pin whose record fails.
"""
import ast
import hashlib
import json
import os
import shutil

OWN_PRO = "own.kicad_pro"   # harness/ownpro.py OWN_PRO
PIN_FILES = ("ref_stats.json", "board.pcbr", "human.routes", "human_trim.routes", "human_stats.json", "ingest_report.json",
             OWN_PRO)
PLACE = {"ref_stats.json": os.path.join("ref", "ref_stats.json")}
SEAL = "PIN.json"   # written into the judge dir after a good seed: {pin_id, manifest_sha256, board, files {path: sha256}}
BOARD_EXT = (".kicad_pcb", ".kicad_pro", ".kicad_dru")
VIP_DECL = "via_in_pad_decl"            # the manifest's report block (J3's PIN_SCHEMA_AUDIT.md 3.1; AUDIT_MERGED M44 D)
VIP_DECL_FILE = "via_in_pad_decl.json"  # where seed writes it in the judge dir (fab_floor --vip-decl reads it)
# AUDIT_MERGED M48 / M53 (J3's pins\pin_tool.py names, PIN_SCHEMA_AUDIT.md 3.2-3.4; a packed tree does not import pins\):
JUDGED_KEYS = ("vias_ref", "wl_ref_mm", "wl_ref_trim_mm", "wl_ref_trim_src", "ref_unconnected", "ref_drc_by_type",
               "ref_drc_route_by_type", "ref_drc_capped_types", "wl_ref_trim_kicad_mm")
MARK_UNSTABLE = "reference unstable"   # pin_tool.MARK_UNSTABLE; "reference unstable, one build" is another mark
BUILD2 = "ingest_report.build2.json"   # pin_tool.BUILD2: the checker's ingest_report.json, pinned beside the builder's


def register_path(manifest_path, pin_id):
    """The confirmation register beside the manifest: REF_PIN_<pin id>.confirm.json (pin_tool.register_path)."""
    return os.path.join(os.path.dirname(os.path.abspath(manifest_path)), "REF_PIN_%s.confirm.json" % pin_id)


def ref2_fields(pb):
    """M48 (pin_tool.ref2_fields): on a board marked "reference unstable", the checker's judged values as
    ref2_<judged key>; {} on any other board."""
    ch = (pb.get("checker") or {}).get("judged")
    if MARK_UNSTABLE not in (pb.get("marks") or []) or not isinstance(ch, dict):
        return {}
    return {"ref2_" + k: ch.get(k) for k in JUDGED_KEYS}


# CAP-L (RULES_GAPS 11-18 01:28, the director's F7 reading of JUDGE_MERGED X13.3): register_sets and moved_values
# compare judged values in harness/evaluate.py's drc_compare_form (every count of a type capped under X13.2 is
# "capped", below its limit a number), as pin_tool's _fold / _vkey and diff do (J3, pin1 bc5523d). Read from this tree's
# evaluate.py by ast, the cap table and the two functions executed alone (evaluate is not imported: it loads kicad_env).
CAP_NAMES = ("ERROR_LIMIT", "EXTENDED_ERROR_LIMIT", "EXTENDED_TYPES", "CAPPED", "type_limit", "drc_compare_form")
EVALUATE_PY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "harness", "evaluate.py")
_CAP = {}


def drc_compare_form(judged):
    if not _CAP:
        p = EVALUATE_PY
        with open(p, encoding="utf-8") as f:
            tree = ast.parse(f.read(), p)
        body = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in CAP_NAMES) or (
            isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in CAP_NAMES for t in n.targets))]
        ns = {}
        exec(compile(ast.Module(body=body, type_ignores=[]), p, "exec"), ns)  # noqa: S102
        miss = [n for n in CAP_NAMES if n not in ns]
        if miss:
            raise ValueError("%s has no %s (CAP-L)" % (p, ", ".join(miss)))
        # check 3 [H1]: pin_tool.drc_limits' check of the table (two positive ints, not bools, and a list of names);
        # anything else fails closed, so no DRC count is compared
        lim, ext, typ = ns["ERROR_LIMIT"], ns["EXTENDED_ERROR_LIMIT"], ns["EXTENDED_TYPES"]
        if (not all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in (lim, ext))
                or not isinstance(typ, (tuple, list)) or not all(isinstance(t, str) for t in typ)):
            raise ValueError("X13's limits in %s are not two positive integers and a list of type names: %r (CAP-L): "
                             "no DRC count is compared" % (p, (lim, ext, typ)))
        _CAP.update(ns)
    return _CAP["drc_compare_form"](judged)


def _moved_form(prev, new, bid, moved_b):
    """check 3 [H2]: a board's moved values {field: [old, new]} as supersede_check compares them with G3's list: each
    judged value in drc_compare_form, put in its own pin's judged values of the board (old in prev's, new in new's), so
    a capped type is the token as moved_values chooses fields; report blocks and "(board)" as they are."""
    if not isinstance(moved_b, dict):
        return moved_b
    ja = (((prev.get("boards") or {}).get(bid) or {}).get("judged")) or {}
    jb = (((new.get("boards") or {}).get(bid) or {}).get("judged")) or {}
    out = {}
    for f, pair in moved_b.items():
        if f in JUDGED_KEYS and isinstance(pair, list) and len(pair) == 2:
            out[f] = [drc_compare_form(dict(ja, **{f: pair[0]})).get(f), drc_compare_form(dict(jb, **{f: pair[1]})).get(f)]
        else:
            out[f] = pair
    return out


def register_sets(register, seq, bid, pb):
    """M45 / M48 (pin_tool._fold and register_state, 4.): the judged value sets of board `bid` that the register's
    confirmed entries 1..seq added, in order, each once, other than the two builds' (the manifest's judged and, on a
    board marked unstable, the checker's); [] without a register. Only an entry whose result is "confirmed" adds values
    (PIN_SCHEMA_AUDIT reading 14). CAP-L: "once" and "other than" in drc_compare_form, the first raw set of each form
    kept (an overshoot of a capped type alone adds no set)."""
    if not register:
        return []
    entries = [e for e in (register.get("entries") or []) if isinstance(e, dict)]
    if seq is None:
        seq = len(entries)
    def norm(j):
        return {k: j.get(k) for k in JUDGED_KEYS} if isinstance(j, dict) else None
    have = [norm(pb.get("judged"))]
    if MARK_UNSTABLE in (pb.get("marks") or []):
        have.append(norm((pb.get("checker") or {}).get("judged")))
    seen = [drc_compare_form(j) for j in have]
    out = []
    for e in entries:
        if not isinstance(e.get("seq"), int) or e["seq"] > seq or e.get("result") != "confirmed":
            continue
        for v in (e.get("register_add") or {}).get(bid) or []:
            j = norm((v or {}).get("judged"))
            if j is not None and drc_compare_form(j) not in seen:
                seen.append(drc_compare_form(j))
                out.append(j)
    return out


# --- A new pin and its cause (final JM 1.9; AUDIT_MERGED M47, K, coordinator 13:2x) ---------------------------------
# "A difference makes a new pin only when its cause is one of these, named per board" and "A new pin gets a new id. It
# lists every board whose judged values moved from the previous pin, with the cause." The list is the record
# REF_PIN_<new id>.supersedes.json beside the new manifest (pins\newpin.py writes it; the manifest is never rewritten).
REPORT_BLOCKS = ("fab_bga_regions", "fab_rule", "fab_via", "impedance", "via_in_pad_decl")   # pin_tool.REPORT_BLOCKS
SUPERSEDES_FORMAT = 1
# 1.9's closed list: three causes of a difference and the events that make a new pin directly
CAUSES = {
    "f7_fix": "an F7 fix under 7.2's conditions of the code that computes the reference, in its own commit",
    "trim_rule": "a change of the in-pad trim rule that S5 applies to our copper (D7)",
    "default_flip": "a default flip of a key of 1.6, adopted through a Form 3 Go (G3 passed) and the owner's yes",
    "board_file": "a board file changes (an event that makes a new pin directly)",
    "environment": "the environment changes (3.6; an event that makes a new pin directly)",
    "item1_treatment": "item 1's project-file treatment is ruled (an event that makes a new pin directly)",
}
STAMP_TO = ("director", "owner")
STAMP_FORMAT = 1


def supersedes_path(manifest_path, pin_id):
    """The new pin's supersedes record beside its manifest: REF_PIN_<pin id>.supersedes.json."""
    return os.path.join(os.path.dirname(os.path.abspath(manifest_path)), "REF_PIN_%s.supersedes.json" % pin_id)


def stamp_path(manifest_path, pin_id):
    """The record's stamp, its own file beside it (coordinator after M47, K-L17: the record is never changed once
    written, the stamp included): REF_PIN_<pin id>.supersedes.stamp.json, written once."""
    return os.path.join(os.path.dirname(os.path.abspath(manifest_path)), "REF_PIN_%s.supersedes.stamp.json" % pin_id)


def stamp_problems(stamp, rec, rec_sha256):
    """The stamp {format, pin_id, record, record_sha256, to, reported_utc, note, time_utc} against the record it stamps
    (rec_sha256: the sha256 of the record file's bytes). -> [problems]"""
    if not isinstance(stamp, dict):
        return ["the stamp is not a JSON object"]
    probs = []
    if stamp.get("format") != STAMP_FORMAT:
        probs.append("the stamp is not format %d" % STAMP_FORMAT)
    if stamp.get("pin_id") != (rec or {}).get("pin_id"):
        probs.append("the stamp is for pin %r, the record for pin %r" % (stamp.get("pin_id"), (rec or {}).get("pin_id")))
    if not rec_sha256 or stamp.get("record_sha256") != rec_sha256:
        probs.append("the stamp's record_sha256 %r is not the record's %r: the record changed after the stamp, or the "
                     "stamp is for another record (the record is never changed once written)" % (
                         stamp.get("record_sha256"), rec_sha256))
    to = stamp.get("to") if isinstance(stamp.get("to"), list) else []
    if not all(t in to for t in STAMP_TO):
        probs.append("the stamp names %r, not both the director and the owner %s" % (to, list(STAMP_TO)))
    for f, what in (("reported_utc", "when the moved boards went to the director and the owner"),
                    ("time_utc", "when the stamp was written")):
        if not (isinstance(stamp.get(f), str) and stamp[f].strip()):
            probs.append("the stamp has no %s (%s)" % (f, what))
    return probs


def moved_values(prev, new):
    """1.9: every board whose judged values (or report blocks) moved from the previous pin to the new one ->
    {board: {field: [old, new]}}; a report block as "report_blocks:<block>"; a board in one pin only:
    {"(board)": [in prev, in new]} (the builders' values, as pin_tool.diff compares them). CAP-L: a field moved when
    its drc_compare_form differs (pin_tool.diff, pin1 bc5523d: an overshoot of a capped type alone moves nothing); the
    values listed are the raw ones."""
    out = {}
    pa, pb = prev.get("boards") or {}, new.get("boards") or {}
    for bid in sorted(set(pa) | set(pb)):
        if bid not in pa or bid not in pb:
            out[bid] = {"(board)": [bid in pa, bid in pb]}
            continue
        ja, jb = pa[bid].get("judged") or {}, pb[bid].get("judged") or {}
        fa, fb = drc_compare_form(ja), drc_compare_form(jb)
        d = {k: [ja.get(k), jb.get(k)] for k in JUDGED_KEYS if fa.get(k) != fb.get(k)}
        ra, rb = pa[bid].get("report_blocks") or {}, pb[bid].get("report_blocks") or {}
        d.update({"report_blocks:" + k: [ra.get(k), rb.get(k)] for k in REPORT_BLOCKS if ra.get(k) != rb.get(k)})
        if d:
            out[bid] = d
    return out


def _built(m):
    return m.get("built") or {}


def _need(c, keys, probs, i):
    for k in keys:
        if not (isinstance(c.get(k), str) and c[k].strip()):
            probs.append("cause %d (%s): %s is not named (JM 1.9 / 7.2)" % (i, c.get("cause"), k))


def supersede_check(prev, new, rec, stamp=None, rec_sha256=None):
    """JM 1.9 on a new pin `new` after `prev`, with its record `rec` ({format, pin_id, manifest, manifest_sha256, set,
    prev {pin_id, manifest, manifest_sha256}, causes [...], moved, time_utc}) and, when there is one, the record's stamp
    `stamp` (its own file, stamp_path; rec_sha256: the sha256 of the record file's bytes, which the stamp names).
    -> {ok, problems, moved, covered, stamp_needed, to_director}. Every problem stops the pin's use; "the pack changed
    the judge" names a move no cause of the closed list covers (v2 §F6). A stamp present is checked whether or not
    the record needs one; a record that carries a stamp inside it is refused (the record is never changed once written).
    Causes (each a dict with "cause" in CAUSES):
      f7_fix {commit, line (the frozen line it implements), fresh_check (7.2's fresh checker), boards}
      trim_rule {commit, boards}
      default_flip {key (a 1.6 key: in the pins' built.ref_env_keys), value, gate, g3_passed true, owner_yes,
                    g3_list {board: {field: [old, new]}}, second_pin (the gate's second pin id, or null)}:
        with a second pin: the new pin is it, built with {key: value} set (1.10), and its moved boards and values are
        exactly g3_list; without one (a gate that computed the reference in its run): the new pin is made under 1.9 with
        no switch set, a move outside g3_list means the pack changed the judge, and the record is stamped (stamp file
        naming the record's sha256, the director and the owner, reported_utc) before its first scored use (the moved
        boards beside G3's list); check 3 [H2]: the moved values and G3's are compared in drc_compare_form (_moved_form;
        RULES_GAPS 11-18 01:28), G3's list in its own format
      board_file {boards} (each named board's board files differ between the pins)
      environment (built.environment_id differs; covers every board)
      item1_treatment (built.treatment differs; covers every board)"""
    probs, covered, to_dir = [], {}, {}
    stamp_needed = False
    moved = moved_values(prev, new)
    if not isinstance(rec, dict) or rec.get("format") != SUPERSEDES_FORMAT:
        probs.append("the supersedes record is not format %d" % SUPERSEDES_FORMAT)
        rec = rec if isinstance(rec, dict) else {}
    if new.get("pin_id") == prev.get("pin_id"):
        probs.append("the new pin has the previous pin's id %r (JM 1.9: a new pin gets a new id)" % new.get("pin_id"))
    if rec.get("pin_id") != new.get("pin_id") or (rec.get("prev") or {}).get("pin_id") != prev.get("pin_id"):
        probs.append("the record names pins %r after %r, the manifests %r after %r" % (
            rec.get("pin_id"), (rec.get("prev") or {}).get("pin_id"), new.get("pin_id"), prev.get("pin_id")))
    if new.get("set") != prev.get("set") or rec.get("set") != new.get("set"):
        probs.append("the pins are of the set %r and %r (record %r): a new pin replaces a pin of its own set (1.7)" % (
            prev.get("set"), new.get("set"), rec.get("set")))
    if json.loads(json.dumps(rec.get("moved"))) != json.loads(json.dumps(moved)):
        probs.append("the record's moved boards are not the boards whose values moved between the two manifests "
                     "(JM 1.9: it lists every board whose judged values moved)")
    keys = set(_built(prev).get("ref_env_keys") or []) | set(_built(new).get("ref_env_keys") or [])
    causes = rec.get("causes")
    if not isinstance(causes, list) or not causes:
        probs.append("the record names no cause (JM 1.9)")
        causes = []
    for i, c in enumerate(causes):
        if not isinstance(c, dict) or c.get("cause") not in CAUSES:
            probs.append("cause %d %r is not in 1.9's closed list %s" % (i, (c or {}).get("cause") if isinstance(
                c, dict) else c, sorted(CAUSES)))
            continue
        k = c["cause"]
        if k in ("f7_fix", "trim_rule", "board_file"):
            if k == "f7_fix":
                _need(c, ("commit", "line", "fresh_check"), probs, i)
            elif k == "trim_rule":
                _need(c, ("commit",), probs, i)
            bl = c.get("boards")
            if not isinstance(bl, list) or not bl:
                probs.append("cause %d (%s) names no board (JM 1.9: named per board)" % (i, k))
                bl = []
            if k == "board_file":
                for b in bl:
                    fa = ((prev.get("boards") or {}).get(b) or {}).get("board_files")
                    fb = ((new.get("boards") or {}).get(b) or {}).get("board_files")
                    if fa is None or fb is None or fa == fb:
                        probs.append("cause %d (board_file): the board files of %s did not change between the pins" % (i, b))
            for b in bl:
                covered.setdefault(b, []).append(i)
        elif k in ("environment", "item1_treatment"):
            f = "environment_id" if k == "environment" else "treatment"
            if _built(prev).get(f) == _built(new).get(f):
                probs.append("cause %d (%s): built.%s is %r in both pins (no %s change)" % (
                    i, k, f, _built(new).get(f), "environment" if k == "environment" else "treatment"))
            for b in moved:
                covered.setdefault(b, []).append(i)
        else:   # default_flip (M47)
            if c.get("key") not in keys:
                probs.append("cause %d (default_flip): %r is not a key of 1.6 (built.ref_env_keys)" % (i, c.get("key")))
            if c.get("g3_passed") is not True:
                probs.append("cause %d (default_flip): no Form 3 Go with G3 passed" % i)
            _need(c, ("gate", "owner_yes"), probs, i)   # owner_yes: where the owner's yes is recorded
            g3 =c.get("g3_list") if isinstance(c.get("g3_list"), dict) else {}
            g3n = json.loads(json.dumps(g3))
            sp = c.get("second_pin")
            if sp is not None:
                if sp != new.get("pin_id"):
                    probs.append("cause %d (default_flip): the gate's second pin is %r, not this pin %r" % (
                        i, sp, new.get("pin_id")))
                if _built(new).get("switches") != {c.get("key"): c.get("value")}:
                    probs.append("cause %d (default_flip): the second pin was built with switches %r, not the flipped "
                                 "switch {%r: %r} (1.10)" % (i, _built(new).get("switches"), c.get("key"), c.get("value")))
                mv = json.loads(json.dumps(moved))
                for b in sorted(set(mv) | set(g3n)):
                    if b not in g3n:
                        probs.append("board %s moved and G3 did not list it: the pack changed the judge (JM 1.9)" % b)
                    elif b not in mv:
                        probs.append("board %s is in G3's list and did not move in the new pin (JM 1.9: exactly "
                                     "those G3 listed)" % b)
                    elif _moved_form(prev, new, b, mv[b]) != _moved_form(prev, new, b, g3n[b]):   # [H2]: compare form
                        probs.append("board %s moved to %r, G3 listed %r (JM 1.9: the values G3 listed)" % (
                            b, mv[b], g3n[b]))
                    else:
                        covered.setdefault(b, []).append(i)
            else:
                stamp_needed = True
                if _built(new).get("switches"):
                    probs.append("cause %d (default_flip, no second pin): the new pin is made under 1.9 with no switch "
                                 "set, not %r" % (i, _built(new).get("switches")))
                for b in moved:
                    if b in g3n:
                        covered.setdefault(b, []).append(i)
                        if _moved_form(prev, new, b, json.loads(json.dumps(moved[b]))) != _moved_form(
                                prev, new, b, g3n[b]):   # [H2]: compare form; the director gets the raw values
                            to_dir[b] = {"pin": moved[b], "g3": g3n[b]}
                    else:
                        probs.append("board %s moved outside G3's list: the pack changed the judge (JM 1.9)" % b)
    for b in sorted(moved):
        if b not in covered:
            probs.append("board %s moved with no cause of 1.9's closed list covering it: the pack changed the judge "
                         "(v2 §F6)" % b)
    if "stamp" in rec:
        probs.append("the record carries a stamp inside it: a stamp is its own file REF_PIN_<pin id>.supersedes.stamp"
                     ".json, and the record is never changed once written")
    if stamp is not None:
        probs.extend(stamp_problems(stamp, rec, rec_sha256))
    elif stamp_needed:
        probs.append("default flip with no second pin: the moved boards have not gone to the director and the owner "
                     "beside G3's list (no stamp; JM 1.9: before the pin's first scored use)")
    return {"ok": not probs, "problems": probs, "moved": moved, "covered": covered, "stamp_needed": stamp_needed,
            "to_director": to_dir}


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def load(path):
    """-> (manifest, its sha256)."""
    with open(path, "rb") as f:
        b = f.read()
    return json.loads(b.decode("utf-8")), hashlib.sha256(b).hexdigest()


def default_root(man, data_root):
    return os.path.join(data_root, "judge_pins", man["pin_id"])


def board_dir(man, root, bid):
    return os.path.join(root, man["boards"][bid]["set"], bid)


def check_board(man, root, bid, pcb=None):
    pb = (man.get("boards") or {}).get(bid)
    if not pb:
        return ["%s: not in pin %s" % (bid, man.get("pin_id"))]
    out = []
    d = os.path.join(root, pb["set"], bid)
    for name, want in sorted((pb.get("files") or {}).items()):
        p = os.path.join(d, name)
        if not os.path.exists(p):
            out.append("%s: pinned file %s missing" % (bid, p))
        elif sha256_file(p) != want:
            out.append("%s: pinned file %s sha256 differs from the manifest" % (bid, p))
    if not pb.get("files"):
        out.append("%s: the manifest lists no file" % bid)
    if not isinstance((pb.get("report_blocks") or {}).get(VIP_DECL), dict):
        out.append("%s: the pin has no %s report block (the board file's via-in-pad declaration, JUDGE_MERGED 1.2; "
                   "AUDIT_MERGED M44 D)" % (bid, VIP_DECL))
    if pcb:
        stem = os.path.splitext(pcb)[0]
        for ext in BOARD_EXT:
            want = (pb.get("board_files") or {}).get(ext)
            p = stem + ext
            got = sha256_file(p) if os.path.exists(p) else None
            if got != want:
                out.append("%s: board file %s sha256 %s, pinned %s (a changed board file needs a new pin, 1.9)" % (bid, p, got, want))
    return out


def preflight(man, root, boards):
    """boards: [{"id", "pcb"}] -> problems (empty: the set may start)."""
    out = []
    for b in boards:
        out += check_board(man, root, b["id"], b.get("pcb"))
    return out


def seed(man, man_sha, root, bid, judge_dir, register=None, seq=None):
    """Copy the board's pinned files into judge_dir and check each copy. -> {"ok", "pin_id", "manifest_sha256",
    "files", "problems"}. `register`: the confirmation register (REF_PIN_<pin id>.confirm.json, loaded) or None;
    `seq`: its state at the look's start (run_set's pin_confirm_seq). The seal's judged / ref2 / marks / register_sets /
    pin_confirm_seq are what bench.augment writes on the row (M48 / M53); signoff.pin_check reads only `files`."""
    rec = {"ok": False, "pin_id": man.get("pin_id"), "manifest_sha256": man_sha, "files": 0, "problems": []}
    pb = (man.get("boards") or {}).get(bid)
    if not pb or not pb.get("files"):
        rec["problems"].append("%s: not in the pin or no file listed" % bid)
        return rec
    src = os.path.join(root, pb["set"], bid)
    placed = {}
    seal = os.path.join(judge_dir, SEAL)
    if os.path.exists(seal):   # a job's judge dir is seeded once; an old seal never stands for new files
        os.remove(seal)
    for name, want in sorted(pb["files"].items()):
        dst = os.path.join(judge_dir, PLACE.get(name, name))
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(os.path.join(src, name), dst)
            got = sha256_file(dst)
        except OSError as e:
            rec["problems"].append("%s: %s: %r" % (bid, name, e))
            continue
        if got != want:
            rec["problems"].append("%s: %s copied with sha256 %s, manifest %s" % (bid, name, got, want))
        else:
            rec["files"] += 1
            placed[PLACE.get(name, name).replace(os.sep, "/")] = got
    # M44 D: the board file's via-in-pad declaration, from the manifest, into the judge dir (fab_floor --vip-decl);
    # sealed with the copies, so the pipeline's seal check covers it
    decl = (pb.get("report_blocks") or {}).get(VIP_DECL)
    if not isinstance(decl, dict):
        rec["problems"].append("%s: the pin has no %s report block (JUDGE_MERGED 1.2; AUDIT_MERGED M44 D)" % (bid, VIP_DECL))
    else:
        dst = os.path.join(judge_dir, VIP_DECL_FILE)
        try:
            with open(dst + ".tmp", "w", encoding="utf-8") as f:
                json.dump(decl, f, indent=1, sort_keys=True)
            os.replace(dst + ".tmp", dst)
            placed[VIP_DECL_FILE] = sha256_file(dst)
        except OSError as e:
            rec["problems"].append("%s: %s: %r" % (bid, VIP_DECL_FILE, e))
    rec["ok"] = not rec["problems"]
    if rec["ok"]:   # the seal the pipeline checks before its judge side (router py/pipeline.py _pin_check)
        tmp = os.path.join(judge_dir, SEAL + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"pin_id": man.get("pin_id"), "manifest_sha256": man_sha, "board": bid, "files": placed,
                       "judged": pb.get("judged"), "ref2": ref2_fields(pb), "marks": list(pb.get("marks") or []),
                       "register_sets": register_sets(register, seq, bid, pb), "pin_confirm_seq": seq}, f, indent=1)
        os.replace(tmp, os.path.join(judge_dir, SEAL))
    return rec
