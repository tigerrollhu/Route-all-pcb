"""PAIRFIRST (rung 4 of the ladder, PCBR_S1D=1, off by default): stage S1d, the unchanged pair router before the array
escapes and S3. Design: design\\NEXT_RUNGS_PAIRS_TUNE_FABLE.md §3 (3.0-3.5) and the director's rulings of 11-18 14:3x / 14:4x
(RA-RG win). Build log: design\\PAIRFIRST_BUILD_LOG.md. Imports nothing from pair_m5.py, groups_first.py or tune_m6.py.

Called by pipeline.run_board only when PCBR_S1D is "1" (stripped); unset or any other value: this module is not imported.

- Stage key: PCBR_C4SPEC_DIR = a spec pack of py\\c4spec.py (RA). The router reads only <key>\\<slug>\\spec.kicad_dru (S0's
  --dru, through spec_dru(); section 0 = the board's own rules, RA (f)) and <key>\\<slug>\\spec_groups.json (the trigger).
- Trigger: the switch, the key, the board in the hard tier (PCBR_TIER_HARD=1's "hard"), and a spec file naming at least
  one pair (a pair group or an intra-pair skew group). Otherwise the record says why and nothing is run or written.
- The stage (run_stage), in order:
  0. The keep rule's baseline (director 11-18 18:2x): `pcbr check <board.pcbr> s1d\\check_base.routes` on the plane
     copper alone (S1p's planes.routes, or no copper), before any pair. Its items are the only ones the check rounds
     ignore. A failed baseline check: no pair router, nothing kept (the stage fails).
  1. `pcbr pair <board.pcbr> <planes.routes or -> s1d\\pairs.raw --report s1d\\pairs.txt --time-limit STAGE_LIMIT_S`
     with PCBR_PAIR_ESC=ball, through the pipeline's runner (leak guard, log), PCBR_HUMAN_REF and the key removed from
     its environment. Ball mode refuses flag-H copper (main.rs:339-344) and takes the plane copper as obstacles
     (pair.rs:4138-4143). The limit is tested before each pair starts (pair.rs:4465-4469); a pair past it gets no
     copper (status `time`) and is S3's. The context switches PCBR_PAIR_CLOSE / PCBR_PAIR_ESC_XSITE pass through.
  2. Keep rule: a pair is kept only when its PAIR line says status=clean and open=0 and `pcbr check` finds no item
     on its copper beyond the baseline (check of plane copper + the live candidates' copper, in rounds; an item not in
     the baseline that names a candidate's track or via drops that candidate, whatever else it names, plane items and
     pads included; a new item naming no candidate item drops the candidates whose pad it names; a new item naming
     no live pair at all, left after the named pairs are out, drops every live candidate; rounds until no new item is
     left, at most CHECK_ROUNDS). Every other pair's copper is dropped.
  3. Kept copper is re-flagged F (s1d\\pairs_kept.routes) and appended to the pre file (s1d\\pre_s1d.routes = planes
     copper + kept pairs). Kept pair nets leave S3's ONLY list (S1p's s3.only.txt, else every net with two or more
     pads); a kept net with a pad its copper does not reach keeps a line with those pads plus one anchor (a reached
     pad on a signal-role layer, the nearest), as PLANEFIRST does for zone nets (s1d\\s1d.only.txt).
  4. Hand-over to ESCFIRST (S1e): on the planner's board copy (s1d\\planner_board.pcbr) the balls of kept pairs leave
     the array's ball list (their PAD net is 0 there: the planner classifies them `nc`, plan_escape.py:695, and they
     stay obstacles) and kept pair copper inside an array box is written as keep-outs (KEEPOUT, flags TV: the
     planner's via-site test reads V keep-outs, plan_escape.py:1211-1221 / :1312-1317; pcbr's realiser T and V).
     The realiser and the checks of S1e get the pair copper through --pre (pre_s1d.routes) on the real board.
     HANDOVER_MODE "free" is ruling RF's stated mode: only pairs with no array end are kept, and no copy is made.
  5. The ONLY edit goes on S3's list after S1e (director 11-18 19:4x, ruling (o1); s3_only): S1e gets arm A's list
     (S1p's s3.only.txt, or none) and so arm A's planes.json and anchor invariant; S1d's edit (kept nets out, anchored
     lines in) is applied to the list S3 gets after S1e: S1e's handed list (its edits first, then S1d's ->
     s1d\\s1d_s3.only.txt), else s1d.only.txt (S1d's edit on that same base). Nets both stages edit: `edit_overlap`.
- Time (code check fix round, director 11-18 19:3x): S1D_STAGE_LIMIT_S bounds the baseline, the pair router and every
  check round; it is tested before each step starts (the pair router's --time-limit is the room left). Every time cut is
  marked (record `time_cuts`, `limit_bit` true): a step the bound stops, our wall kill of a check (`time-check`) or of
  the pair router, and a pair router that ran to its limit by any path (a `time` status, or its own or our seconds at
  the limit), on which every pair that is not clean is marked "possibly cut by time" (`time_cut`, `time_cut_pairs`).
  The keep rule itself never reads the clock.
- A stage error (any exception but Refused) falls back as S1p's and S1e's do: nothing handed over, the board goes on.
- Path guard (RA (c), 14:4x; as s5_tune.guard): every path the stage opens or hands a child must not lie under a folder
  named `constraints` or `judge` or a `<dir>.judge` folder, or in the K9 judge pack (unknown K9 place: refused). A
  refused path makes the stage fail (record `refused`; pipeline.py ends the board with that error); a refused key does
  so on any tier.
- ingest.JUDGE_FILES / JUDGE_DIRS are not changed here (RA (e): a router-wide change, ruled separately).
"""
import collections
import hashlib
import json
import math
import os
import re
import shutil
import time

SWITCH = "PCBR_S1D"
KEY = "PCBR_C4SPEC_DIR"
STAGE_DIR = "s1d"
S1D_STAGE_LIMIT_S = 600.0  # the stage's own bound (director 11-18 19:3x, the design's stage limit): the baseline check, the
                           # pair router and every check round; tested before each step starts (never inside the keep
                           # rule); a step it stops gets no copper and is a time cut (limit_bit). The pair router's
                           # --time-limit is the room left (at most STAGE_LIMIT_S), in whole seconds.
STAGE_LIMIT_S = 600.0     # `pcbr pair --time-limit` at most, wall-s inside pcbr, tested before each pair starts (§3.5, est.)
PAIR_WALL_S = STAGE_LIMIT_S + 120.0   # our wall kill of the pair run: a pair started before the limit may run past it (est.)
CHECK_WALL_S = 300.0      # our wall kill of each pcbr check run
CHECK_ROUNDS = 4          # keep-rule check rounds; past them nothing is kept (never expected: dropping copper adds no item)
HANDOVER_MODE = "copy"    # "copy": §3.2 step 4 on the planner's board copy (look 1); "free": ruling RF (free pairs only, no
                          # copy), kept in the code, off by default and not used at look 1 (owner 11-18 18:19, RULES_GAPS)
KO_MARGIN_NM = 1_000_000  # an array box = its S0 `array:` REGION's bounding box grown by this (keep-outs inside it)
KO_FLAGS = "TV"           # keep-out flags: no tracks, no vias (board.rs:1203-1206)
ENV_DROP = ("PCBR_HUMAN_REF", KEY, "PCBR_ROLE_HUMAN")   # removed from the pair router's and the checker's environment
#                                                         (PCBR_ROLE_HUMAN as S1e drops it; code check 丙 (d))
ENV_SET = {"PCBR_PAIR_ESC": "ball"}  # set for the pair router (and harmless for pcbr check)
COPY_TAG = b"# S1DCOPY "
RAW, REPORT, KEPT, PRE, ONLY, PLANNER, RECORD = ("pairs.raw", "pairs.txt", "pairs_kept.routes", "pre_s1d.routes",
                                                 "s1d.only.txt", "planner_board.pcbr", "pairfirst.json")
BASE_ROUTES, BASE_REPORT = "check_base.routes", "check_base.txt"   # the keep rule's baseline: pre alone (D-d)
S3_ONLY = "s1d_s3.only.txt"   # S1d's ONLY edit on S1e's handed list (s3_only; director 11-18 19:4x (o1))
S1E_RECORD = os.path.join("s1e", "escfirst.json")   # S1e's record, read for its applied ONLY edits (edit_overlap only)
FORBIDDEN_PARTS = ("constraints", "judge")


def on():
    """PCBR_S1D=1 (stripped); unset or any other value: off."""
    return os.environ.get(SWITCH, "").strip() == "1"


# ------------------------------------------------------------------ path guard (RA (c))
class Refused(Exception):
    pass


def _k9_root():
    try:
        import ingest
        return ingest.K9_ROOT
    except Exception:  # noqa: BLE001
        return None


def guard(path):
    """`path` back, or Refused when it lies under a `constraints` or `judge` folder, a `<dir>.judge` folder
    (ingest.judge_dir_for's other form), or in the K9 judge pack. Fails closed: when the judge pack's place is unknown
    (`import ingest` failed), every path is refused (code check 丙 (d))."""
    ap = os.path.abspath(str(path))
    parts = [x.lower() for x in re.split(r"[\\/]+", ap) if x]
    for bad in FORBIDDEN_PARTS:
        if bad in parts:
            raise Refused("%s lies under a %s folder" % (ap, bad))
    if any(x.endswith(".judge") for x in parts):
        raise Refused("%s lies under a <dir>.judge folder" % ap)
    k9 = _k9_root()
    if not k9:
        raise Refused("%s: the judge pack's place is unknown (import ingest failed), so no path is let through" % ap)
    a, b = os.path.normcase(ap), os.path.normcase(os.path.abspath(k9))
    if a == b or a.startswith(b.rstrip("\\/") + os.sep):
        raise Refused("%s lies in the judge pack %s" % (ap, k9))
    return path


def guard_argv(cmd):
    for a in cmd:
        s = str(a)
        if os.path.isabs(s) or os.sep in s or "/" in s:
            guard(s)
    return cmd


def sha_file(path, algo="sha256"):
    h = hashlib.new(algo)
    with open(guard(path), "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


# ------------------------------------------------------------------ trigger
def slug_candidates(board_id, orig):
    """K9 slugs this board may have (as s5_tune): H24_tinyfpga-ex -> 24_tinyfpga-ex, the id itself, and the folder of the
    original board. The original is never opened."""
    out = []
    c = board_id or ""
    if c[:1] in "Hh" and c[1:3].isdigit():
        out.append(c[1:])
    out.append(c)
    if orig:
        out.append(os.path.basename(os.path.dirname(os.path.abspath(orig))))
    return [x for i, x in enumerate(out) if x and x not in out[:i]]


def _find(key, board_id, orig, name):
    for s in slug_candidates(board_id, orig):
        q = guard(os.path.join(key, s, name))
        if os.path.exists(q):
            return q, s
    return None, None


def spec_dru(board_id, orig):
    """S0's guarded --dru (pipeline.py, before S0, switch on): {path, sha256, slug} of <key>\\<slug>\\spec.kicad_dru, or
    {why} / {why, refused} when there is none. The tier is not known before S0, so this needs only the switch, the key and
    the file (decision D-a of the build log)."""
    key = os.environ.get(KEY, "").strip()
    if not key:
        return {"why": "no key: %s unset" % KEY}
    try:
        guard(key)
        path, slug = _find(key, board_id, orig, "spec.kicad_dru")
        if path is None:
            return {"why": "no spec.kicad_dru under the key for %s" % "/".join(slug_candidates(board_id, orig))}
        return {"path": path, "sha256": sha_file(path), "slug": slug}
    except Refused as e:
        return {"why": "refused: %s" % e, "refused": True}


def triggers(tier, board_id, orig):
    """-> (go, record). Record: the switch, the key, the spec file read (path, sha256, slug), its pair counts, the mode,
    and `why` when the stage does not run (`refused` when the key or a spec path fails the guard)."""
    rec = {"switch": "1", "mode": HANDOVER_MODE}
    key = os.environ.get(KEY, "").strip()
    if not key:
        rec["why"] = "no key: %s unset" % KEY
        return False, rec
    rec["key"] = key
    try:   # the key first, on any tier: a refused key ends the board (D-k; code check 丙 (d))
        guard(key)
    except Refused as e:
        rec.update(why="refused: %s" % e, refused=True)
        return False, rec
    if tier != "hard":
        rec["why"] = "tier %s, not hard" % tier
        return False, rec
    try:
        path, slug = _find(key, board_id, orig, "spec_groups.json")
    except Refused as e:
        rec.update(why="refused: %s" % e, refused=True)
        return False, rec
    if path is None:
        rec["why"] = "no spec_groups.json under the key for %s" % "/".join(slug_candidates(board_id, orig))
        return False, rec
    rec.update(slug=slug, spec=path, spec_sha256=sha_file(path))
    try:
        with open(guard(path), encoding="utf-8") as f:
            spec = json.load(f)
    except (OSError, ValueError) as e:
        rec["why"] = "spec file unreadable: %s" % e
        return False, rec
    pg = sum(len(g.get("pairs") or []) for g in spec.get("pair_groups") or [])
    sg = sum(len(g.get("pairs") or []) for g in spec.get("intra_skew_groups") or [])
    rec.update(spec_pairs=pg, spec_intra_pairs=sg)
    if pg + sg == 0:
        rec["why"] = "no pair in the spec file"
        return False, rec
    return True, rec


# ------------------------------------------------------------------ files of the stage
def _p(wd, name):
    return os.path.join(wd, STAGE_DIR, name)


def _stage_json(wd):
    p = _p(wd, RECORD)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def outputs(wd):
    """The stage's output files (pipeline.py fresh()): pairfirst.json and every file it lists."""
    j = _stage_json(wd)
    outs = [_p(wd, RECORD)]
    if j:
        outs += [os.path.join(wd, v) for k, v in sorted((j.get("files") or {}).items()) if v]
    return outs


def s3_args(wd, base_argv, base_env):
    """After a good stage that kept at least one pair: (argv for S1e's pre and every later `pcbr detail` run, the env
    unchanged, the planner board for S1e or None). Otherwise the base (S1p's) values and None. The env keeps S1p's
    PCBR_ONLY (or none): S1e gets arm A's list and planes.json; S1d's ONLY edit goes on S3's list after S1e (s3_only)."""
    j = _stage_json(wd)
    f = (j or {}).get("files") or {}
    if not j or not (j.get("record") or {}).get("kept") or not f.get("pre"):
        return base_argv, base_env, None
    pb = os.path.join(wd, f["planner_board"]) if f.get("planner_board") else None
    return ["--pre", os.path.join(wd, f["pre"])], base_env, pb


def _same_file(a, b):
    if not a or not b:
        return not a and not b
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def s3_only(wd, board_file, s3_env, base_env):
    """After S1e, for a stage that kept a pair (director 11-18 19:4x (o1)): S1d's ONLY edit (kept nets out, anchored lines
    in) on the list S3 would get now, S1e's edits first. s3_env: the env S3 gets after S1e (s1_escape.s3_args, or the base
    when S1e handed nothing); base_env: the env S1d's stage and S1e got (S1p's PCBR_ONLY, or none).
    - S3 would read the base list itself (S1e off, nothing kept, a fallback, or every S1e edit reverted): s1d.only.txt,
      which is S1d's edit on exactly that list;
    - S3 would read S1e's handed list: s1d\\s1d_s3.only.txt = S1d's edit on it (rewritten only when its bytes change).
    -> (s3_env with PCBR_ONLY = that file, record: base "s1e" / "s1p" / "full", file, sha256, the edit's counts and
    edit_overlap = the nets both stages' edits touch (S1e's applied edits in s1e\\escfirst.json); reported, not scored)."""
    import pcbr_io
    j = _stage_json(wd)
    r, f = j["record"], j["files"]
    kept_nets = set(r["kept_nets"])
    anchored = {int(n): v for n, v in (r.get("anchored") or {}).items()}
    cur, base = s3_env.get("PCBR_ONLY"), base_env.get("PCBR_ONLY")
    info = {"edit_overlap": []}
    if _same_file(cur, base):
        path = guard(os.path.join(wd, f["only"]))
        info.update(base="s1p" if base else "full", lines_removed=r["only"]["lines_removed"],
                    anchored_lines=r["only"]["anchored_lines"])
    else:
        b = pcbr_io.read_board(guard(board_file))
        lines, ost = only_edit(read_only_lines(cur), kept_nets, anchored)
        path = guard(_p(wd, S3_ONLY))
        text = only_text(lines, b, "S1e's list %s, then %d kept pairs' %d nets out%s" % (
            os.path.basename(cur), r["kept"], len(kept_nets), (", %d anchored lines" % len(anchored)) if anchored else ""),
            name=S3_ONLY, check=set(anchored))
        old = open(path, encoding="ascii").read() if os.path.exists(path) else None
        if old != text:
            with open(path, "w", encoding="ascii", newline="\n") as fo:
                fo.write(text)
        info.update(base="s1e", lines_removed=ost["lines_removed"], anchored_lines=ost["anchored_lines"])
        ep = guard(os.path.join(wd, S1E_RECORD))
        if os.path.exists(ep):
            with open(ep, encoding="utf-8") as fe:
                ed = json.load(fe).get("only_edits") or {}
            info["edit_overlap"] = sorted(kept_nets & {e[0] for e in (ed.get("replace") or []) + (ed.get("drop") or [])})
    info.update(file=os.path.relpath(path, wd), sha256=sha_file(path))
    env = dict(s3_env)
    env["PCBR_ONLY"] = path
    return env, info


def pair_env_token(env):
    """The PCBR_PAIR_* context the pair router gets (PCBR_PAIR_ESC=ball included), as a signature token: a work dir is
    never resumed under another pair context."""
    e = child_env(env)
    keys = sorted(k for k in e if k.upper().startswith("PCBR_PAIR_"))
    h = hashlib.sha1(";".join("%s=%s" % (k, e[k]) for k in keys).encode()).hexdigest()[:12]
    return "|penv=" + h


def child_env(env):
    e = dict(env)
    for k in ENV_DROP:
        e.pop(k, None)
    e.update(ENV_SET)
    return e


# ------------------------------------------------------------------ the pair router's report
def parse_report(path):
    """pairs.txt (pair.rs run_standalone): PAIR <p> <n> <pname> <nname> key=value ... -> [dict]; RESULT line."""
    import pcbr_io
    pairs, result = [], ""
    if not os.path.exists(guard(path)):
        return pairs, result
    with open(path, encoding="ascii", errors="replace") as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            if t[0] == "PAIR" and len(t) >= 5:
                kv = dict(x.split("=", 1) for x in t[5:] if "=" in x)
                d = {"p": int(t[1]), "n": int(t[2]), "pname": pcbr_io.dec(t[3]), "nname": pcbr_io.dec(t[4]),
                     "routed": kv.get("routed") == "1", "status": kv.get("status", "?"),
                     "open": int(kv["open"]) if kv.get("open", "").lstrip("-").isdigit() else None}
                for k in ("unc", "skew", "gap_bad", "vias", "esc", "close", "seconds"):
                    if k in kv:
                        d[k] = kv[k]
                pairs.append(d)
            elif t[0] == "RESULT":
                result = line.strip()
    return pairs, result


def is_candidate(pr):
    """the PAIR line half of the keep rule: status=clean, routed, open=0"""
    return pr["routed"] and pr["status"] == "clean" and pr["open"] == 0


# ------------------------------------------------------------------ board facts
def array_facts(b):
    """S0's `array:` REGIONs: {ref: grown bbox}, and the footprint ids whose ref is an array ref."""
    boxes = {}
    for reg in b["regions"]:
        if not reg["name"].startswith("array:"):
            continue
        ref = reg["name"][len("array:"):]
        pts = [pt for poly in reg["polys"] for ring in poly for pt in ring]
        if not pts:
            continue
        x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
        x1, y1 = max(p[0] for p in pts), max(p[1] for p in pts)
        old = boxes.get(ref)
        box = (x0 - KO_MARGIN_NM, y0 - KO_MARGIN_NM, x1 + KO_MARGIN_NM, y1 + KO_MARGIN_NM)
        boxes[ref] = box if old is None else (min(old[0], box[0]), min(old[1], box[1]), max(old[2], box[2]), max(old[3], box[3]))
    afps = {i for i, fp in enumerate(b["fps"]) if fp["ref"] in boxes}
    return boxes, afps


def net_pads(b):
    out = {}
    for i, p in enumerate(b["pads"]):
        if p["net"] > 0:
            out.setdefault(p["net"], []).append(i)
    return out


def _span_layers(b, sid):
    s = b["spans"][sid]
    return list(range(s["top"], s["bot"] + 1))


def reached_pads(b, net, tracks, vias, pads_of):
    """Pads of `net` its copper reaches: a track end on a layer of the pad inside the pad's copper there, or a via whose
    span holds such a layer with its centre inside (KiCad's anchor rule)."""
    out = set()
    for i in pads_of.get(net, []):
        p = b["pads"][i]
        cus = p["cu"]
        hit = False
        for t in tracks:
            if t["net"] != net:
                continue
            for cu in cus:
                if cu["layer"] == t["layer"] and any(_in_cu(cu["shape"], pt) for pt in (t["a"], t["b"])):
                    hit = True
                    break
            if hit:
                break
        if not hit:
            for v in vias:
                if v["net"] != net:
                    continue
                lays = _span_layers(b, v["sid"])
                if any(cu["layer"] in lays and _in_cu(cu["shape"], (v["x"], v["y"])) for cu in cus):
                    hit = True
                    break
        if hit:
            out.add(i)
    return out


def _in_cu(shape, pt):
    import pcbr_io
    return pcbr_io.point_in_shape(shape, pt[0], pt[1], 0.0)


def anchor_for(b, reached, unreached):
    """one anchor: the reached pad on a signal-role layer nearest to an unreached pad (pid ties); None if none qualifies"""
    sig = {L for L, la in enumerate(b["layers"]) if la["role"] == "S"}
    cand = [i for i in sorted(reached) if sig.intersection(b["pads"][i]["layers"])]
    if not cand:
        return None
    pads = b["pads"]
    return min(cand, key=lambda j: (min(math.hypot(pads[j]["x"] - pads[u]["x"], pads[j]["y"] - pads[u]["y"]) for u in unreached), j))


# ------------------------------------------------------------------ routes helpers
def _empty(stage):
    return {"stage": stage, "tracks": [], "vias": [], "open": [], "stats": {}}


def _merge(parts, stage):
    r = _empty(stage)
    for p in parts:
        r["tracks"].extend(p["tracks"])
        r["vias"].extend(p["vias"])
    return r


def reflag(items):
    """F on every item (the S5 and endgame skips, opt\\topo.rs:71-90); other flags kept"""
    out = []
    for it in items:
        f = (it.get("flags") or "").replace("-", "")
        out.append(dict(it, flags=f if "F" in f else f + "F"))
    return out


def read_viol(path):
    v = []
    if os.path.exists(guard(path)):
        with open(path, encoding="ascii", errors="replace") as f:
            for line in f:
                t = line.split()
                if t and t[0] == "VIOL" and len(t) >= 5:
                    v.append((t[1], t[2], t[3], t[4]))
    return v


def attribute(viols, base, n_pre_t, n_pre_v, tracks, vias, pair_of_net, live, pad_net=()):
    """The keep rule's reading of one check of (pre + the live candidates' copper) against the baseline `base` (the
    check of pre alone; director 11-18 18:2x, decision D-d). The union lists pre's items first, so a plane item has
    the same label in both. A VIOL found in the baseline (as a multiset: (kind, a, b, layer)) is ignored. Every other
    VIOL drops each live pair whose track (T<i>, i >= n_pre_t) or via (V<j>, j >= n_pre_v) it names, whatever else it
    names (plane items, pads); a new VIOL naming no candidate item drops each live pair whose pad (PAD<k>) it names; a
    new VIOL naming neither is unattributed.
    -> ({pair key: [viol]}, the number of baseline VIOLs ignored, [unattributed VIOLs])"""
    left = collections.Counter(tuple(b_) for b_ in base)
    hit, una, ign = {}, [], 0
    for v in viols:
        t = tuple(v)
        if left[t] > 0:
            left[t] -= 1
            ign += 1
            continue
        keys = set()
        for lab in (v[1], v[2]):
            m = re.match(r"^([TV])(\d+)$", lab)
            if not m:
                continue
            k = int(m.group(2))
            if m.group(1) == "T" and k >= n_pre_t and k - n_pre_t < len(tracks):
                keys.add(pair_of_net.get(tracks[k - n_pre_t]["net"]))
            elif m.group(1) == "V" and k >= n_pre_v and k - n_pre_v < len(vias):
                keys.add(pair_of_net.get(vias[k - n_pre_v]["net"]))
        keys &= set(live)
        if not keys:
            for lab in (v[1], v[2]):
                m = re.match(r"^PAD(\d+)$", lab)
                if m and int(m.group(1)) < len(pad_net):
                    keys.add(pair_of_net.get(pad_net[int(m.group(1))]))
            keys &= set(live)
        if keys:
            for k in keys:
                hit.setdefault(k, []).append(list(v))
        else:
            una.append(list(v))
    return hit, ign, una


# ------------------------------------------------------------------ ONLY list
def read_only_lines(path):
    """an ONLY file as its lines: [(net, [pid ...]) or (None, comment text)] in file order"""
    out = []
    with open(guard(path), encoding="ascii") as f:
        for ln in f:
            t = ln.split()
            if not t:
                continue
            if t[0].startswith("#"):
                out.append((None, ln.rstrip("\r\n")))
                continue
            if t[0] != "ONLY":
                raise ValueError("%s: %r" % (path, ln))
            out.append((int(t[1]), [int(s) for s in t[2:]]))
    return out


def only_full_lines(b):
    """every net with two or more pads, all its pads (s1_escape.only_full: the identity list of S3 without PCBR_ONLY)"""
    m = {}
    for pid, p in enumerate(b["pads"]):
        if p["net"]:
            m.setdefault(p["net"], []).append(pid)
    return [(n, v) for n, v in sorted(m.items()) if len(v) >= 2]


def only_edit(lines, kept_nets, anchored):
    """drop every line of a kept net; append anchored[net] = [pads] lines. -> (lines, stats)"""
    out, removed = [], 0
    for n, v in lines:
        if n is not None and n in kept_nets:
            removed += 1
            continue
        out.append((n, v))
    for n in sorted(anchored):
        out.append((n, list(anchored[n])))
    return out, {"lines_removed": removed, "nets_removed": len(set(kept_nets) - set(anchored)), "anchored_lines": len(anchored)}


def only_text(lines, b, note, name=ONLY, check=None):
    """the file's text, checked as pcbr reads it (detail.rs read_only: >= 2 pads per line, each a pad of that net) on
    every line, or only on the nets in `check` (S1e's lines name slot pads of its S3 copy, not of the real board)"""
    for n, v in lines:
        if n is None or (check is not None and n not in check):
            continue
        if len(v) < 2 or any(not (0 <= i < len(b["pads"])) or b["pads"][i]["net"] != n for i in v):
            raise ValueError("ONLY line for net %d is not valid: %r" % (n, v))
    text = ["# PAIRFIRST %s (py/s1_pairs.py): %s" % (name, note)]
    text += [v if n is None else "ONLY %d %s" % (n, " ".join(str(i) for i in v)) for n, v in lines]
    return "\n".join(text) + "\n"


def write_only(path, lines, b, note):
    """write and check as pcbr reads it (only_text)"""
    text = only_text(lines, b, note)
    with open(guard(path), "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    return path


# ------------------------------------------------------------------ the planner's board copy (§3.2 step 4)
def _box_hit(box, pts):
    x0, y0, x1, y1 = box
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return not (max(xs) < x0 or min(xs) > x1 or max(ys) < y0 or min(ys) > y1)


def keepout_polys(b, tracks, vias, boxes):
    """KEEPOUT polygons for kept pair copper inside an array box: a track as its rectangle grown by r = w/2 + c along and
    across, a via as the square of half side dia/2 + c, c = max(RULE min_clearance, the item's profile clearance, the
    net class's via-rule clearance) (guidance for the planner's via sites; the realiser and the check with --pre are the
    truth). -> [(layers, ring)]"""
    rules = b["rules"]
    base = rules.get("min_clearance", 0) or 0
    vclr = {}
    for r in b["viarules"]:
        vclr[r["cls"]] = max(vclr.get(r["cls"], 0), r["clr"])
    out = []
    for t in tracks:
        a, c_ = t["a"], t["b"]
        clr = max(base, b["profiles"][t["pid"]]["clr"] if 0 <= t["pid"] < len(b["profiles"]) else 0)
        r = t["width"] / 2.0 + clr
        dx, dy = c_[0] - a[0], c_[1] - a[1]
        L = math.hypot(dx, dy) or 1.0
        ux, uy = dx / L * r, dy / L * r
        nx, ny = -uy, ux
        ring = [(a[0] - ux + nx, a[1] - uy + ny), (c_[0] + ux + nx, c_[1] + uy + ny),
                (c_[0] + ux - nx, c_[1] + uy - ny), (a[0] - ux - nx, a[1] - uy - ny)]
        ring = [(int(round(x)), int(round(y))) for x, y in ring]
        if any(_box_hit(bx, ring) for bx in boxes.values()):
            out.append(([t["layer"]], ring))
    for v in vias:
        cls = b["nets"][v["net"]].get("cls", 0) if 0 <= v["net"] < len(b["nets"]) else 0
        r = int(math.ceil(v["dia"] / 2.0 + max(base, vclr.get(cls, 0))))
        ring = [(v["x"] - r, v["y"] - r), (v["x"] + r, v["y"] - r), (v["x"] + r, v["y"] + r), (v["x"] - r, v["y"] + r)]
        if any(_box_hit(bx, ring) for bx in boxes.values()):
            out.append((_span_layers(b, v["sid"]), ring))
    return out


def make_planner_board(real_board, b, balls, kos, out_path):
    """The planner's copy: the real board's bytes with (1) one tag line after the header, (2) the PAD lines of `balls`
    with net 0, (3) KEEPOUT lines (ids after the board's own, before its first ZONE / THERMAL / CU Z record or END).
    Nothing else changes. -> (copy hash, stats)"""
    import pcbr_io
    with open(guard(real_board), "rb") as f:
        data = f.read()
    eol = b"\r\n" if b"\r\n" in data[:4096] else b"\n"
    lines = data.splitlines(True)
    nl = len(b["layers"])
    nko = len(b["keepouts"])
    balls = set(balls)
    out, header_done, inserted, changed = [], False, False, 0
    ko_lines = [("KEEPOUT %d %s %s 1 %s" % (nko + k, KO_FLAGS, pcbr_io.fmt_layerset(lays, nl), pcbr_io.fmt_ring(ring))).encode("ascii") + eol
                for k, (lays, ring) in enumerate(kos)]
    tag = (COPY_TAG + ("base=%s balls=%d keepouts=%d first_ko=%d" % (pcbr_io.fnv1a64_bytes(data), len(balls), len(kos), nko)).encode("ascii") + eol)
    for raw in lines:
        t = raw.split()
        if t and not t[0].startswith(b"#"):
            if not header_done:
                out.append(raw)
                out.append(tag)
                header_done = True
                continue
            kw = t[0]
            if not inserted and (kw in (b"ZONE", b"THERMAL", b"END") or (kw == b"CU" and len(t) > 1 and t[1] == b"Z")):
                out.extend(ko_lines)
                inserted = True
            if kw == b"PAD" and len(t) > 4 and int(t[1]) in balls:
                t2 = raw.split(b" ")
                t2[4] = b"0"
                raw = b" ".join(t2)
                changed += 1
        out.append(raw)
    if not inserted:
        out.extend(ko_lines)
    new = b"".join(out)
    with open(guard(out_path), "wb") as f:
        f.write(new)
    if changed != len(balls):
        raise ValueError("planner copy: %d of %d ball PAD lines changed" % (changed, len(balls)))
    return pcbr_io.fnv1a64_bytes(new), {"balls_removed": len(balls), "keepouts": len(kos), "keepout_ids_from": nko}


def strip_planner_board(data):
    """the copy back to the real board (tests): tag line out, KEEPOUT ids >= first_ko out; ball nets are not restored"""
    m = re.search(rb"^# S1DCOPY base=\w+ balls=\d+ keepouts=(\d+) first_ko=(\d+)\r?\n", data, re.M)
    first = int(m.group(2))
    out = []
    for raw in data.splitlines(True):
        if raw.startswith(COPY_TAG):
            continue
        t = raw.split()
        if t and t[0] == b"KEEPOUT" and int(t[1]) >= first:
            continue
        out.append(raw)
    return b"".join(out)


# ------------------------------------------------------------------ the stage
def run_stage(wd, board_file, pcbr, env, runner, trig, pre=None, only=None, limit=None):
    """One run of the stage. runner(cmd, timeout, env) -> (rc, out, err, seconds), the pipeline's _run_router; every argv
    passes guard_argv first. pre: S1p's planes.routes or None; only: S1p's s3.only.txt or None. -> record: ok, s (all
    seconds: files, pair router, checks), kept, ..., `refused` (ok False) when a path fails the guard, `fallback` when the
    stage hands nothing over for another reason. Any other exception inside the stage (code check 乙-1) is a stage error:
    ok False, kept 0, nothing handed over (the record file says so), and the board goes on as with the switch off, as
    S1p's and S1e's do; only Refused ends the board (pipeline.py)."""
    t0 = time.time()
    rec = dict(trig)
    rec.update(ran=True, kept=0, ok=False, fallback=None, mode=HANDOVER_MODE, limit_bit=False, time_cuts=[])
    try:
        return _run_stage(wd, board_file, pcbr, env, lambda c, t, e: runner(guard_argv(c), t, e), rec, t0, pre, only,
                          STAGE_LIMIT_S if limit is None else float(limit))
    except Refused as e:
        # every guard test comes before the stage writes anything: nothing is removed or written on a refusal
        rec.update(kept=0, refused=True, ok=False, why="refused: %s" % e, fallback="refused", s=time.time() - t0)
        return rec
    except Exception as e:  # noqa: BLE001
        why = "stage error: %s: %s" % (type(e).__name__, str(e)[:300])
        rec.update(kept=0, ok=False, why=why, fallback=why, s=time.time() - t0, files={})
        for r in rec.get("per_pair") or []:
            if r.get("kept"):
                r.update(kept=False, why="stage error")
        try:   # the record file names no file, so s3_args / outputs hand nothing over
            d = guard(os.path.join(wd, STAGE_DIR))
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, RECORD), "w", encoding="utf-8") as f:
                json.dump({"record": {k: v for k, v in rec.items() if k not in ("s", "files")}, "files": {}}, f, indent=1,
                          default=str)
        except Exception:  # noqa: BLE001
            pass
        return rec


def _clear(wd):
    d = os.path.join(wd, STAGE_DIR)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)


def _run_stage(wd, board_file, pcbr, env, runner, rec, t0, pre, only, limit):
    import pcbr_io
    guard(wd)
    guard(board_file)
    for x in (pre, only, rec.get("spec")):
        if x:
            guard(x)
    _clear(wd)
    d = guard(os.path.join(wd, STAGE_DIR))
    os.makedirs(d, exist_ok=True)
    p = lambda n: guard(os.path.join(d, n))  # noqa: E731
    rel = lambda n: os.path.relpath(p(n), wd)  # noqa: E731

    def done(ok, why, files=None):
        rec.update(ok=ok, why=why, s=time.time() - t0)
        if why != "kept" and rec.get("fallback") is None:
            rec["fallback"] = why
        j = {"record": {k: v for k, v in rec.items() if k != "s"}, "files": files or {}}
        with open(p(RECORD), "w", encoding="utf-8") as f:
            json.dump(j, f, indent=1)
        rec["files"] = files or {}
        return rec

    env_c = child_env(env)
    rec["env_dropped"] = sorted(k for k in ENV_DROP if k in env)
    rec["pair_env"] = {k: env_c[k] for k in sorted(env_c) if k.upper().startswith("PCBR_PAIR_")}
    rec["limit_s"] = limit
    rec["stage_limit_s"] = S1D_STAGE_LIMIT_S

    def room():   # the stage bound's room left (S1D_STAGE_LIMIT_S), tested before each step starts, never in the keep rule
        return S1D_STAGE_LIMIT_S - (time.time() - t0)

    def cut(step, why):   # a time cut (code check 甲-1 / 甲-2, director 19:3x): marked and counted, limit_bit set
        rec["time_cuts"].append({"step": step, "why": why})
        rec["limit_bit"] = True

    h_board = pcbr_io.fnv1a64_file(board_file)
    pre_r = _merge([pcbr_io.read_routes(guard(pre))], "pre") if pre else _empty("pre")
    # 0. the keep rule's baseline (director 11-18 18:2x, D-d): `pcbr check` of the plane copper alone (pre, or no copper),
    # before any pair; the check rounds ignore exactly its items. No baseline: no pair router, nothing kept.
    if room() <= 0:
        cut("baseline", "stage-limit")
        return done(False, "stage limit (%g s) reached before the baseline check" % S1D_STAGE_LIMIT_S)
    tb = time.time()
    pcbr_io.write_routes(p(BASE_ROUTES), _merge([pre_r], "s1d-base"), h_board)
    brc = runner([pcbr, "check", board_file, p(BASE_ROUTES), "--report", p(BASE_REPORT)], CHECK_WALL_S, env_c)
    base_v = read_viol(p(BASE_REPORT)) if brc[0] in (0, 1) and os.path.exists(p(BASE_REPORT)) else None
    rec["check_base"] = {"rc": brc[0], "items": None if base_v is None else len(base_v), "s": round(time.time() - tb, 3),
                         "err": (brc[2] or "")[-300:] if base_v is None else ""}
    if base_v is None:
        if brc[2] == "timeout":
            cut("baseline", "time-check")
            return done(False, "baseline check killed at %.0f s (wall): time cut" % CHECK_WALL_S)
        return done(False, "baseline check %s rc=%s: %s" % ("killed" if brc[0] < 0 else "failed", brc[0], (brc[2] or "")[-300:]))
    # 1. the pair router: --time-limit = the stage's room left, at most `limit`, in whole seconds
    pair_limit = float(min(limit, math.floor(room())))
    rec["pair_limit_s"] = pair_limit
    if pair_limit < 1:
        cut("pair", "stage-limit")
        return done(False, "stage limit (%g s) reached before pcbr pair" % S1D_STAGE_LIMIT_S)
    wall = pair_limit + (PAIR_WALL_S - STAGE_LIMIT_S)
    rec["wall_s"] = wall
    cmd = [pcbr, "pair", board_file, pre if pre else "-", p(RAW), "--report", p(REPORT), "--time-limit", "%g" % pair_limit]
    rc, out, err, dt = runner(cmd, wall, env_c)
    rec.update(pair_rc=rc, pair_s=round(dt, 3), pair_result=next((l for l in (out or "").splitlines() if l.startswith("RESULT")), ""))
    pairs, result = parse_report(p(REPORT))
    rec["report_result"] = result
    st = {}
    for pr in pairs:
        s_ = pr["status"].split(":")[0]
        st[s_] = st.get(s_, 0) + 1
    rec.update(pairs=sum(1 for pr in pairs if pr["status"] != "nothing"), status=st,
               clean=sum(1 for pr in pairs if pr["status"] == "clean"))
    if err == "timeout":
        cut("pair", "wall")
        return done(False, "pair router killed at %.0f s (wall): time cut" % wall)
    if rc not in (0, 1) or not os.path.exists(p(RAW)):
        return done(False, "pair router rc=%s: %s" % (rc, (err or "")[-300:]))
    raw = pcbr_io.read_routes(p(RAW))
    # 甲-1: the router ran to its limit by any path: a `time` status (pass 0, pair.rs:4465-4469), or its own seconds or ours
    # at the limit (pass 1 keeps pass 0's result for a retry it skips, :4466-4469; the closure post-pass stops,
    # pair_close.rs:413-415). Every pair not clean on such a row is marked "possibly cut by time" below.
    try:
        rep_s = float((raw.get("stats") or {}).get("seconds"))
    except (TypeError, ValueError):
        rep_s = None
    rec["pair_reported_s"] = rep_s
    hit_limit = (any(pr["status"].startswith("time") for pr in pairs) or dt >= pair_limit
                 or (rep_s is not None and rep_s >= pair_limit))
    if hit_limit:
        cut("pair", "limit")
    b = pcbr_io.read_board(guard(board_file))
    boxes, afps = array_facts(b)
    pads_of = net_pads(b)
    pad_net = [pd["net"] for pd in b["pads"]]
    # 2. the keep rule
    by_key = {}
    rows = []
    for pr in pairs:
        if pr["status"] == "nothing":
            continue
        k = "%d/%d" % (pr["p"], pr["n"])
        arr_end = any(b["pads"][i]["fp"] in afps for n in (pr["p"], pr["n"]) for i in pads_of.get(n, []))
        row = {"pair": k, "pname": pr["pname"], "nname": pr["nname"], "status": pr["status"], "open": pr["open"],
               "routed": pr["routed"], "array_end": arr_end, "kept": False, "why": None}
        if not pr["routed"]:
            row["why"] = "time" if pr["status"].startswith("time") else "not routed"
        elif pr["status"] != "clean":
            row["why"] = "dirty"
        elif pr["open"] != 0:
            row["why"] = "open"
        elif HANDOVER_MODE == "free" and arr_end:
            row["why"] = "array-end (RF mode)"
        if hit_limit and pr["status"] != "clean":
            row["time_cut"] = "possible"   # 甲-1: with more seconds this pair might have been laid or closed clean
        rows.append(row)
        by_key[k] = (pr, row)
    rec["time_cut_pairs"] = sum(1 for r in rows if r.get("time_cut"))
    pair_of_net = {}
    for k, (pr, row) in by_key.items():
        pair_of_net[pr["p"]] = k
        pair_of_net[pr["n"]] = k
    rec["items_outside_pairs"] = sum(1 for x in raw["tracks"] + raw["vias"] if x["net"] not in pair_of_net)
    rec["arcs_dropped"] = len(raw.get("arcs") or [])
    cand = [k for k, (pr, row) in by_key.items() if row["why"] is None]
    copper = {k: ([t for t in raw["tracks"] if pair_of_net.get(t["net"]) == k],
                  [v for v in raw["vias"] if pair_of_net.get(v["net"]) == k]) for k in by_key}
    # ONLY anchors (a kept net with a pad its copper does not reach), before the check: no anchor -> not kept
    anchored = {}
    unreached_total = 0
    for k in list(cand):
        pr, row = by_key[k]
        ts, vs = copper[k]
        for n in (pr["p"], pr["n"]):
            got = reached_pads(b, n, ts, vs, pads_of)
            miss = [i for i in pads_of.get(n, []) if i not in got]
            if miss:
                unreached_total += len(miss)
                a = anchor_for(b, got, miss)
                if a is None:
                    row["why"] = "no-anchor"
                    cand.remove(k)
                    anchored = {x: y for x, y in anchored.items() if x not in (pr["p"], pr["n"])}
                    break
                anchored[n] = sorted(set(miss) | {a})
    rec["pads_unreached_geom"] = unreached_total   # expected 0: open=0 says every pad of both nets is joined
    rec["candidates"] = len(cand)
    rounds = []
    tc = time.time()
    if cand:
        live = list(cand)
        for rnd in range(CHECK_ROUNDS):
            if room() <= 0:   # the stage bound, before the round starts: the live candidates get no copper (time cut)
                cut("check r%d" % rnd, "stage-limit")
                rounds.append({"round": rnd, "rc": None, "stopped": "stage-limit", "candidates": len(live)})
                for k in live:
                    by_key[k][1]["why"] = "time-stage"
                live = []
                break
            ts = [t for k in live for t in copper[k][0]]
            vs = [v for k in live for v in copper[k][1]]
            union = _merge([pre_r, {"tracks": ts, "vias": vs}], "s1d-check")
            up = p("check_union_r%d.routes" % rnd)
            pcbr_io.write_routes(up, union, h_board)
            cp = p("check_r%d.txt" % rnd)
            crc = runner([pcbr, "check", board_file, up, "--report", cp], CHECK_WALL_S, env_c)
            if crc[0] not in (0, 1) or not os.path.exists(cp):
                # 甲-2: our wall kill (err "timeout") is a time cut; rc < 0 otherwise is a kill (e.g. a SIGKILL), else an error
                err_ = (crc[2] or "")[-300:]
                why_ = "time-check" if crc[2] == "timeout" else ("check killed" if (crc[0] or 0) < 0 else "check error")
                rounds.append({"round": rnd, "rc": crc[0], "error": True, "err": err_, "why": why_,
                               "time_cut": why_ == "time-check", "candidates": len(live)})
                if why_ == "time-check":
                    cut("check r%d" % rnd, "time-check")
                for k in live:
                    by_key[k][1]["why"] = why_
                live = []
                break
            hit, ign, una = attribute(read_viol(cp), base_v, len(pre_r["tracks"]), len(pre_r["vias"]), ts, vs, pair_of_net,
                                      live, pad_net)
            rounds.append({"round": rnd, "rc": crc[0], "candidates": len(live), "named": len(hit), "baseline": ign,
                           "unattributed": len(una)})
            if hit:   # the named pairs out; the rest are checked again (an unattributed item may go with them)
                for k in hit:
                    by_key[k][1]["why"] = "check"
                    by_key[k][1]["check_first"] = hit[k][:3]
                live = [k for k in live if k not in hit]
                if not live:
                    break
                continue
            if una:   # a new item that names no live pair's copper or pad: only baseline items are ignored, so none is kept
                for k in live:
                    by_key[k][1]["why"] = "check-unattributed"
                    by_key[k][1]["check_first"] = una[:3]
                live = []
            break
        else:
            live = []
            for k in cand:
                if by_key[k][1]["why"] is None:
                    by_key[k][1]["why"] = "check rounds"
        kept = [k for k in live if by_key[k][1]["why"] is None]
    else:
        kept = []
    rec["check_rounds"] = rounds
    rec["check_s"] = round(time.time() - tc + rec["check_base"]["s"], 3)   # the rounds and the baseline
    rec["check_baseline_items"] = len(base_v)
    rec["check_unattributed"] = rounds[-1].get("unattributed") if rounds else None
    for k in kept:
        by_key[k][1].update(kept=True, why="kept")
    dropped = {}
    for pr, row in by_key.values():
        if not row["kept"]:
            dropped[row["why"]] = dropped.get(row["why"], 0) + 1
    rec.update(kept=len(kept), dropped=dropped, per_pair=rows)
    kept_nets = sorted({n for k in kept for n in (by_key[k][0]["p"], by_key[k][0]["n"])})
    rec["kept_nets"] = kept_nets
    if not kept:
        return done(True, "nothing kept", {"raw": rel(RAW), "report": rel(REPORT)})
    # 3. kept copper, F, into the pre file; the ONLY list
    kt = reflag([t for k in kept for t in copper[k][0]])
    kv = reflag([v for k in kept for v in copper[k][1]])
    pcbr_io.write_routes(p(KEPT), {"stage": "pair", "tracks": kt, "vias": kv, "open": [], "stats": {}}, h_board)
    pcbr_io.write_routes(p(PRE), _merge([pre_r, {"tracks": kt, "vias": kv}], "pre"), h_board)
    rec["kept_items"] = {"tracks": len(kt), "vias": len(kv)}
    anchored = {n: v for n, v in anchored.items() if n in kept_nets}
    base_lines = read_only_lines(only) if only else only_full_lines(b)
    lines, ost = only_edit(base_lines, set(kept_nets), anchored)
    write_only(p(ONLY), lines, b, "%s, %d kept pairs: their %d nets out%s" % (
        "S1p's s3.only.txt" if only else "every net with two or more pads", len(kept), len(kept_nets),
        (", %d anchored lines" % len(anchored)) if anchored else ""))
    ost["base"] = "s1p" if only else "full"
    rec["only"] = ost
    rec["anchored"] = {str(n): v for n, v in sorted(anchored.items())}   # s3_only applies the same edit after S1e
    files = {"raw": rel(RAW), "report": rel(REPORT), "kept_routes": rel(KEPT), "pre": rel(PRE), "only": rel(ONLY),
             "planner_board": None}
    # 4. the hand-over to S1e: the planner's copy
    ho = {"mode": HANDOVER_MODE, "balls_removed": 0, "keepouts": 0, "arrays_touched": []}
    if HANDOVER_MODE == "copy":
        balls = sorted(i for n in kept_nets for i in pads_of.get(n, []) if b["pads"][i]["fp"] in afps)
        kos = keepout_polys(b, kt, kv, boxes)
        if balls or kos:
            h_copy, st_ = make_planner_board(board_file, b, balls, kos, p(PLANNER))
            ho.update(st_)
            ho["copy_hash"] = h_copy
            ho["arrays_touched"] = sorted({b["fps"][b["pads"][i]["fp"]]["ref"] for i in balls})
            files["planner_board"] = rel(PLANNER)
    rec["hand_over"] = ho
    return done(True, "kept", files)


def missing_kept(wd, routes_path):
    """kept pair items (pairs_kept.routes) not in a later routes file (detail.routes / opt.routes), as multisets; None when
    the stage kept nothing"""
    import pcbr_io
    from collections import Counter
    kp = os.path.join(wd, STAGE_DIR, KEPT)
    if not os.path.exists(kp) or not os.path.exists(routes_path):
        return None
    key_t = lambda t: ("T", t["net"], t["layer"], t["width"]) + tuple(sorted([tuple(t["a"]), tuple(t["b"])]))  # noqa: E731
    key_v = lambda v: ("V", v["net"], v["sid"], v["x"], v["y"], v["dia"], v["drill"])  # noqa: E731
    k = pcbr_io.read_routes(kp)
    r = pcbr_io.read_routes(routes_path)
    want = Counter([key_t(t) for t in k["tracks"]] + [key_v(v) for v in k["vias"]])
    have = Counter([key_t(t) for t in r["tracks"]] + [key_v(v) for v in r["vias"]])
    return sum((want - have).values())
