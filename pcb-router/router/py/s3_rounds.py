"""S3R (PCBR_S3R=1): residue rounds after S3 (design\\G_SYNTH_20261120.md row 4; G_DIRECTION_A_FABLE.md 3.3 part B,
3.7, 3.8; G_CROSS_B_on_A.md 4.2 amendment (b)). pipeline.py calls run() once, after S3's record, inside S3's "not fresh"
branch; with the switch unset this module is never imported.

Round 1 is S3 itself (with PCBR_OPEN_ALL=1: one more STAT line, the same copper). Each further round k = 2, 3 freezes
everything that is not residue (every F item, and every item of a net outside the residue, flag F added in the --pre
file only) and routes the residue nets alone, from their round-1 ONLY lines, on the board file round 1 read. A round
is accepted only when it added copper of residue nets only, kept every frozen item, completed a residue net and lowered
the residue's open connections; then detail.routes is replaced by the composition (frozen items as they were, the
round's new items, OPEN lines merged, round 1's STAT lines unchanged plus the s3r_* STATs). A rejected or killed round
leaves detail.routes untouched and ends the rounds. Zone nets (NET kind Z) are never in a residue.

Files (all under <wd>\\s3r, cleared when the block starts): pre_r<k>.routes, only_r<k>.txt, detail_r<k>.routes, and
round 1's detail.routes kept once as detail_r1.routes when a round is accepted.

GIVEBACK (rung H, PCBR_S3R_GIVEBACK=1 with PCBR_S3R=1; run(giveback=True); off: none of it runs or is read): one more
round after k = 2, 3 (accepted or not), on a board where S1e's BALL (PCBR_S1E_BALL=1) handed over escapes of arrays not
kept whole. Candidates: the OPEN nets of the current detail.routes that are not zone nets, any reason (walled too), with
a slot pad of a BALL array (escfirst.json per_array: kept false, ball_kept true; the slot's footprint ESCSLOT:<ref> on
the S3 copy) in their round-1 ONLY lines; no BIG_PADS skip. Each such slot goes back to its ball (slots.json slot_of,
inverted) in the net's ONLY lines, and the ball's escape copper leaves the round's --pre file: the net's items of
s1e\\escapes_kept.routes that join the ball to its slot (FORMAT.md §2: nodes (layer, point) at track ends and via
centres on every span layer, pad copper; gb_removal), an item on the way of a ball of the net that is not given back
kept. Everything else is frozen (flag F): every item of the other nets, every zone-net item, every F item that is not
given back. The round is S3R's (same board file, env, room check, round_tl of the candidate count) and is accepted only
when judge() passes, the F items of its output are the pre file's (multiset), and the composition removes exactly the
given-back items; then detail.routes is composed as a round's (STAT s3r_giveback added). Files: s3r\\pre_gb.routes,
only_gb.txt, detail_gb.routes. Record: rec["giveback"].

RESERVE (PCBR_S3R_RESERVE=1 with PCBR_S3R=1; run(reserve=True); off: none of it runs, s3_reserve and s3_rsv_guard are
never imported, every output as before; reserve_round, helpers in s3_reserve.py, the pour guard in s3_rsv_guard.py): the
opening half of the layer rule approved on 11-14 (design\\unified\\LAYERS_MERGED.md 1.4 / 1.5, trigger 3 read at the end
of the ordinary rounds), one more entry after the rounds k = 2, 3 (.. 8 with UNTIL) and before GIVEBACK (the escapes are
still in place). Plane: s3_reserve.pick (the first layer of the board's reserve order that a via span reaches from every
routing layer); none: no entry. Listed nets Q (s3_reserve.select_q): the OPEN nets of the current detail.routes, any
reason, not kind Z, no zone on the plane, not PROTECT when the plane is R2 / R3, in round 1's ONLY list, less the big and
nearly done. The round reads s3r\\board_rsv.pcbr, the board round 1 read with the plane's LAYER role P -> S and nothing
else (its LCLASS class stays R1 / R2 / R3, so the checker holds the plane closed outside the logged openings); its --pre
file s3r\\pre_rsv.routes freezes everything outside Q (as a round) and carries the round's LOPEN lines: `LOPEN <layer> -`
on R1; on R2 / R3 one region per open connection of a Q net (the gcells its box crosses and their eight neighbours).
pcbr loads them into the checker before S3 sets up, so the search never steps on the plane outside them. Env: round 1's,
the round keys, PCBR_BIG=0 (the sequential search, no S2: the listed nets search the plane themselves; PCBR_BATCH /
PCBR_GLOBAL / PCBR_OPEN_PLANES dropped); --time-limit round_tl(|Q|), less when the room check needs it (the room leaves
GIVEBACK's own when GIVEBACK is on and has candidates). Verdict: judge() (LOPEN records allowed), the output's LOPEN lines
the pre file's, the F items the pre file's (multiset), no new track on the plane outside the regions or (R2 / R3) of a
PROTECT net, the cap (R2 / R3: per Q net, track chains on the plane <= its open connections at the trigger), then the
pour guard (s3_rsv_guard.guard: every pad / via of the plane's zone nets joined to its zone stays joined, by
plan_planes' fill model). Accepted: detail.routes composed as a round's, SOURCE the real board's, the LOPEN lines kept
(written before OPEN, as routes.rs does), STAT s3r_reserve <layer>; GIVEBACK after it carries the LOPEN lines and the
STAT into its own composition. Rejected: detail.routes untouched. Later stages read the real board file (the plane is
role P there: they place nothing new on it) with the LOPEN lines in the routes (`pcbr opt` under PCBR_S5_KEEPNECK=1,
`pcbr check` and the repair loop's `pcbr opt` load them). Files: s3r\\board_rsv.pcbr, pre_rsv.routes, only_rsv.txt,
detail_rsv.routes. Record: rec["reserve"]."""
import glob
import json
import os
import shutil
import time
from collections import Counter

import pcbr_io

S3R_DIR = "s3r"
S3R_ROUNDS = 2            # extra rounds at most (k = 2, 3)
S3R_S_PER_NET = 1.5       # work-s per residue net
S3R_TL = 495.0            # a round's --time-limit at most (work-s); half the hard tier's S3 limit of 990
# PCBR_S3R_SPN / PCBR_S3R_TL (12-08; unset: 1.5 / 495 as before): every round_tl's per-net work-s and cap. Lane rn4 on
# MRR: a round at 1.5 work-s per net runs ONE S3 iteration (pass 0 eats the budget), so no round negotiates
try:
    S3R_S_PER_NET = float(os.environ.get("PCBR_S3R_SPN", "").strip() or S3R_S_PER_NET)
    S3R_TL = float(os.environ.get("PCBR_S3R_TL", "").strip() or S3R_TL)
except ValueError:
    pass
S3R_TL_MIN = 60.0         # and at least
S3R_NEGFRAC = "0.5"       # PCBR_NEGFRAC of a round
S3R_RESERVE = 1300.0      # s left for S5 and S6 (S5's wall kill 240 x 4 + 60 = 1020, + 280 for S6 and glue)
S3R_MIN_AVAIL = 120.0     # no round with less room than this
S3R_EST = 1.3             # a round's wall estimate: S3R_EST x round 1's wall x tl_k / tl_1
S3R_BACKSTOP = 0.75       # PCBR_BACKSTOP = max(1, S3R_BACKSTOP x avail / tl_k): S3's own clean stop before the kill
S3RU_MAX_K = 8            # UNTIL (run(until=True)): the last round is k = 8
S3RU_C_ABS = 8            # UNTIL: round k + 1 (k >= 3) runs only if round k completed >= max(S3RU_C_ABS,
S3RU_C_REL = 0.15         #   S3RU_C_REL x the nets it planned); else it is kept and marked low-gain
S3RU_MIN_RES = 20         # UNTIL: no round k >= 4 on a residue under this (few)
BIG_PADS = 6              # "big and nearly done": >= BIG_PADS pads and oc x 3 <= pads - 1 -> left frozen
REASONS = ("time", "open", "strict-fail")
UNCONN = ("blocked", "no-access")   # join only when fully unconnected (B's amendment b)
NO_ROUND_RECORDS = ("VFLASH", "LOPEN", "ARC")
S1E_DIR = "s1e"           # GIVEBACK: S1e's stage dir (s1_escape.STAGE_DIR), read only
SLOT_FP = "ESCSLOT:"      # GIVEBACK: the S3 copy's slot footprint of one array (s1_escape.SLOT_FP_REF + its ref)


class _StatLines(list):
    """STAT lines as (key, raw value) pairs, duplicates and order kept; pcbr_io.write_routes reads .items()."""

    def items(self):
        return iter(self)


def _raw(path):
    with open(path, encoding="ascii", errors="replace") as f:
        return f.read().splitlines()


def stat_lines(path):
    """The routes file's STAT lines as (key, raw value text), in file order."""
    out = _StatLines()
    for ln in _raw(path):
        if ln.startswith("STAT "):
            t = ln.split(" ", 2)
            out.append((t[1], t[2] if len(t) > 2 else ""))
    return out


def records(path, kinds):
    """How many lines of the routes file start with one of `kinds`."""
    return sum(1 for ln in _raw(path) if ln.split(" ", 1)[0] in kinds)


def open_conn_all(path):
    """STAT open_conn_all (detail.rs, PCBR_OPEN_ALL=1) as {net: open connections}; None when the file has no such line."""
    v = None
    for k, x in stat_lines(path):
        if k == "open_conn_all":
            v = x.strip()
    if v is None:
        return None
    oc = {}
    if v and v != "-":
        for tok in v.split(","):
            n, c = tok.split(":")
            oc[int(n)] = int(c)
    return oc


def scan_board(path):
    """{net: kind} and {net: [pad id, ...]} from a board.pcbr's NET and PAD lines (FORMAT.md: NET <nid> <name> <cid>
    <vcap> <kind>; PAD <pid> <fid> <num> <net> ...)."""
    kinds, pads = {}, {}
    for _, t in pcbr_io._lines(path):
        if t[0] == "NET" and len(t) >= 6:
            kinds[int(t[1])] = t[5]
        elif t[0] == "PAD" and len(t) >= 5:
            pads.setdefault(int(t[4]), []).append(int(t[1]))
    return kinds, pads


def only_lines(path):
    """An ONLY file's lines by net, {net: [raw line, ...]} in file order, and {net: [pad id, ...]}."""
    lines, pads = {}, {}
    for ln in _raw(path):
        t = ln.split()
        if not t or t[0].startswith("#") or t[0] != "ONLY":
            continue
        n = int(t[1])
        lines.setdefault(n, []).append(ln)
        e = pads.setdefault(n, [])
        for s in t[2:]:
            if int(s) not in e:
                e.append(int(s))
    return lines, pads


def select_residue(opens, oc, kinds, npads, only_nets=None):
    """The residue of a round: OPEN nets that are not zone nets (kind Z), in round 1's ONLY list when there is one, and
    either of reason time / open / strict-fail and not big and nearly done (>= BIG_PADS pads, oc x 3 <= pads - 1), or of
    reason blocked / no-access and fully unconnected (two pads, or oc >= pads - 1). `walled` and any other reason never
    join. -> (residue nets in OPEN order, nets left out as big and nearly done)"""
    res, big = [], 0
    for n, why in opens:
        if kinds.get(n) == "Z" or (only_nets is not None and n not in only_nets) or n in res:
            continue
        p, c = npads.get(n, 0), oc.get(n, 0)
        if why in REASONS:
            if p >= BIG_PADS and c * 3 <= p - 1:
                big += 1
                continue
            res.append(n)
        elif why in UNCONN and (p == 2 or c >= p - 1):
            res.append(n)
    return res, big


def frozen(items, res):
    """Items with flag F, or of a net outside the residue."""
    return [x for x in items if "F" in (x.get("flags") or "") or x["net"] not in res]


def as_fixed(x):
    """An item with flag F added (- -> F, N -> FN); F items unchanged."""
    f = x.get("flags") or ""
    return x if "F" in f else dict(x, flags="F" + f)


def round_tl(n_res):
    return min(S3R_TL, max(S3R_TL_MIN, S3R_S_PER_NET * n_res))


def _source_of(path):
    for ln in _raw(path):
        if ln.startswith("SOURCE "):
            return ln.split()[1].lower()
    return None


def _write_routes(path, routes, source_hash, lopen=None):
    """pcbr_io.write_routes, and with `lopen` (RESERVE's `LOPEN ...` lines; None or [] for every other caller: the plain
    call, byte for byte) those lines before the first OPEN / STAT / END record, as routes.rs writes them. Both ways the
    file appears in one os.replace."""
    if not lopen:
        pcbr_io.write_routes(path, routes, source_hash)
        return
    tmp = path + ".lopen.tmp"
    pcbr_io.write_routes(tmp, routes, source_hash)
    with open(tmp, encoding="ascii") as f:
        ls = f.read().splitlines()
    i = next(k for k, ln in enumerate(ls) if ln.split(" ", 1)[0] in ("OPEN", "STAT", "END"))
    with open(tmp, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(ls[:i] + list(lopen) + ls[i:]) + "\n")
    os.replace(tmp, path)


def judge(out, res, n_pre, oc, rc, err, restore_err, records_ok=()):
    """Step 9 of the design: -> (why or None, the round's routes, its open_conn_all, completed, oc_before, oc_after).
    records_ok: record kinds of NO_ROUND_RECORDS the round may write (RESERVE: LOPEN; () for every other round)."""
    if err == "timeout":
        return "killed", None, None, 0, None, None
    if rc not in (0, 1) or not os.path.exists(out):
        return "rc", None, None, 0, None, None
    if restore_err:
        return "restore", None, None, 0, None, None
    try:
        r = pcbr_io.read_routes(out)
    except ValueError:
        return "rc", None, None, 0, None, None
    if records_ok:
        allowed = records(out, records_ok)
        if records(out, tuple(k for k in NO_ROUND_RECORDS if k not in records_ok)) or r["unknown"] - allowed:
            return "records", r, None, 0, None, None
    elif records(out, NO_ROUND_RECORDS) or r["unknown"]:
        return "records", r, None, 0, None, None
    rs = set(res)
    if any(x["net"] not in rs for x in r["tracks"] + r["vias"] if "F" not in (x.get("flags") or "")):
        return "foreign-copper", r, None, 0, None, None
    if sum(1 for x in r["tracks"] + r["vias"] if "F" in (x.get("flags") or "")) != n_pre:
        return "f-count", r, None, 0, None, None
    oca = open_conn_all(out)
    still = {n for n, _ in r["open"]}
    completed = sum(1 for n in res if n not in still)
    before = sum(oc.get(n, 0) for n in res)
    if oca is None:
        return "no-gain", r, None, completed, before, None
    after = sum(c for n, c in oca.items() if n in rs)
    if completed < 1 or not after < before:
        return "no-gain", r, oca, completed, before, after
    return None, r, oca, completed, before, after


def skip_reason(det, tier, ok, s1e_errs, vcap):
    """The design's B2: why no round runs (None: rounds may run)."""
    if tier != "hard":
        return "tier"
    if not ok:
        return "s3-not-ok"
    if s1e_errs:
        return "s1e-error"
    if vcap:
        return "vcap"
    if open_conn_all(det) is None:
        return "no-open-conn-all"
    if records(det, NO_ROUND_RECORDS):
        return "records"
    return None


# ------------------------------------------------------------------------------------------------ GIVEBACK

def _tkey(t):
    a, b = tuple(t["a"]), tuple(t["b"])
    if b < a:
        a, b = b, a
    return ("T", t["net"], t["layer"], t.get("pid", -1), t["width"], t.get("flags") or "", a, b)


def _vkey(v):
    return ("V", v["net"], v["sid"], v["x"], v["y"], v["dia"], v["drill"], v.get("flags") or "")


def item_key(x):
    """A routes item as a hashable key (a track's ends in order; flags included)."""
    return _vkey(x) if "sid" in x else _tkey(x)


def gb_board(b3, refs):
    """One pass over the S3 copy `b3`: its SPAN records, the footprints of the arrays `refs`, their slot footprints
    (ESCSLOT:<ref>) and those footprints' pads with their copper. -> {"spans": {sid: (top, bot)}, "slot_ref": {slot pad:
    array ref}, "pads": {pid: {"net", "x", "y", "cu": [(layer, shape)]}}}"""
    spans, fps, slot_fp, pads, slot_ref = {}, set(), {}, {}, {}
    for ln, t in pcbr_io._lines(b3):
        k = t[0]
        if k == "SPAN" and len(t) >= 4:
            a, b = int(t[2]), int(t[3])
            spans[int(t[1])] = (min(a, b), max(a, b))
        elif k == "FP" and len(t) >= 3:
            ref = pcbr_io.dec(t[2])
            if ref.startswith(SLOT_FP) and ref[len(SLOT_FP):] in refs:
                slot_fp[int(t[1])] = ref[len(SLOT_FP):]
            elif ref in refs:
                fps.add(int(t[1]))
        elif k == "PAD" and len(t) >= 7:
            fid = int(t[2])
            if fid in fps or fid in slot_fp:
                pads[int(t[1])] = {"net": int(t[4]), "x": int(t[5]), "y": int(t[6]), "cu": []}
                if fid in slot_fp:
                    slot_ref[int(t[1])] = slot_fp[fid]
        elif k == "CU" and len(t) >= 8 and t[1] == "P" and int(t[2]) in pads:
            c = pcbr_io._Cur(t, ln)
            c.i = 7
            pads[int(t[2])]["cu"].append((int(t[3]), c.shape()))
    return {"spans": spans, "slot_ref": slot_ref, "pads": pads}


def _nodes(x, spans):
    """FORMAT.md §2 nodes of an item: (layer, x, y) at a track's two ends; a via's centre on every layer of its span."""
    if "sid" in x:
        top, bot = spans[x["sid"]]
        return {(L, x["x"], x["y"]) for L in range(top, bot + 1)}
    return {(x["layer"],) + tuple(x["a"]), (x["layer"],) + tuple(x["b"])}


def _touches(nodes, pad):
    """A node of the item lies inside the pad's copper on that layer."""
    return any(L == lc and pcbr_io.point_in_shape(s, px, py) for (L, px, py) in nodes for lc, s in pad["cu"])


def _reach(adj, seeds, allowed=None):
    seen = {i for i in seeds if allowed is None or i in allowed}
    st = sorted(seen)
    while st:
        i = st.pop()
        for j in adj[i]:
            if j not in seen and (allowed is None or j in allowed):
                seen.add(j)
                st.append(j)
    return seen


def _path(adj, src, dst):
    """The items of one shortest item path from `src` to `dst` (BFS in index order), or None."""
    if not src or not dst:
        return None
    par = {i: None for i in sorted(src)}
    q = sorted(src)
    k = 0
    while k < len(q):
        i = q[k]
        k += 1
        if i in dst:
            out = set()
            while i is not None:
                out.add(i)
                i = par[i]
            return out
        for j in sorted(adj[i]):
            if j not in par:
                par[j] = i
                q.append(j)
    return None


def gb_removal(items, spans, pads, back, keep):
    """The items of one net's kept escape copper (`items`) that go back. back / keep: [(ball pad, slot pad)] of the balls
    given back / not given back (pads[pid]["cu"]: their copper). Connectivity as FORMAT.md §2 (_nodes, _touches). A
    ball's way: the items of a shortest item path from an item touching the ball's copper to one touching its slot's
    (no such path: every item joined to either). Gone: the ways of `back` less every item on a way of `keep` (shared,
    kept); then every piece of the given-back balls' copper that is left joined neither to a kept way nor to a `keep`
    ball or slot (a stub). -> (sorted indices gone, items shared and kept, balls of `back` with no copper found)"""
    nodes = [_nodes(x, spans) for x in items]
    at = {}
    for i, ns in enumerate(nodes):
        for nd in ns:
            at.setdefault(nd, []).append(i)
    adj = [set() for _ in items]
    for ids in at.values():
        for i in ids:
            adj[i].update(j for j in ids if j != i)
    none = {"cu": []}

    def touching(pid):
        return {i for i, ns in enumerate(nodes) if _touches(ns, pads.get(pid, none))}

    def way(b, s):
        tb, ts = touching(b), touching(s)
        p = _path(adj, tb, ts)
        return (p if p is not None else _reach(adj, tb | ts)), tb | ts

    ways_k, anchors = set(), set()
    for b, s in keep:
        w, a = way(b, s)
        ways_k |= w
        anchors |= a
    ways_b, comp_b, unjoined = set(), set(), 0
    for b, s in back:
        w, a = way(b, s)
        if not a:
            unjoined += 1
            continue
        ways_b |= w
        comp_b |= _reach(adj, a)
    gone = ways_b - ways_k
    rest = comp_b - gone
    kept_any = ways_k | anchors
    done = set()
    for i in sorted(rest):
        if i in done:
            continue
        piece = _reach(adj, {i}, rest)
        done |= piece
        if not piece & kept_any:
            gone |= piece
    return sorted(gone), len(ways_b & ways_k), unjoined


def gb_plan(wd, b3, board_file, cur, olines, kinds):
    """GIVEBACK's candidates and what goes back; nothing is written. olines: round 1's ONLY lines by net (None: round 1
    had no ONLY file). -> dict: why (None, or no-ball / none / escape-missing: no round), ball_arrays, cands (nets, OPEN
    order), walled (candidates OPEN walled), lines {net: its ONLY lines, each BALL slot replaced by its ball}, swaps
    [(net, slot, ball)], dup (slots not given back: the ball is already listed), remove (Counter of item keys that leave
    the pre file), tracks / vias (their counts), shared (escape items kept: on the way of a ball not given back),
    unjoined (balls given back with no escape copper found)."""
    g = {"why": None, "ball_arrays": 0, "cands": [], "walled": 0, "lines": {}, "swaps": [], "dup": 0,
         "remove": Counter(), "tracks": 0, "vias": 0, "shared": 0, "unjoined": 0}
    sd = os.path.join(wd, S1E_DIR)
    pe, ps, pk = (os.path.join(sd, n) for n in ("escfirst.json", "slots.json", "escapes_kept.routes"))
    same = os.path.normcase(os.path.abspath(b3)) == os.path.normcase(os.path.abspath(board_file))
    if olines is None or same or not (os.path.exists(pe) and os.path.exists(ps)):
        g["why"] = "no-ball"
        return g
    with open(pe, encoding="utf-8") as f:
        pa = ((json.load(f).get("record") or {}).get("per_array")) or []
    ball_refs = {a["ref"] for a in pa if not a.get("kept") and a.get("ball_kept")}
    g["ball_arrays"] = len(ball_refs)
    with open(ps, encoding="utf-8") as f:
        ss = json.load(f)
    slot_ball = {int(s): int(b) for b, s in (ss.get("slot_of") or {}).items()}
    bd = gb_board(b3, {a["ref"] for a in pa if a.get("kept") or a.get("ball_kept")}) if ball_refs else None
    bslots = {s for s, ref in bd["slot_ref"].items() if ref in ball_refs and s in slot_ball} if bd else set()
    if not bslots:
        g["why"] = "no-ball"
        return g
    give, seen = {}, set()
    for n, why in cur["open"]:
        if n in seen or kinds.get(n) == "Z" or n not in olines:
            continue
        seen.add(n)
        pins = list(dict.fromkeys(int(s) for ln in olines[n] for s in ln.split()[2:]))
        gs = []
        for s in pins:
            if s in bslots:
                if slot_ball[s] in pins:   # the swap would merge two listed pins: the count would change by it alone
                    g["dup"] += 1
                else:
                    gs.append(s)
        if gs:
            give[n] = gs
            g["cands"].append(n)
            g["walled"] += why == "walled"
    if not g["cands"]:
        g["why"] = "none"
        return g
    for n in g["cands"]:
        m = {str(s): str(slot_ball[s]) for s in give[n]}
        g["lines"][n] = [" ".join(t[:2] + [m.get(x, x) for x in t[2:]]) if any(x in m for x in t[2:]) else ln
                         for ln, t in ((ln, ln.split()) for ln in olines[n])]
        g["swaps"] += [(n, s, slot_ball[s]) for s in give[n]]
    esc = pcbr_io.read_routes(pk) if os.path.exists(pk) else {"tracks": [], "vias": []}
    by = {}
    for x in esc["tracks"] + esc["vias"]:
        if x["net"] in give:
            by.setdefault(x["net"], []).append(x)
    ball_net = {int(b): v[0] for b, v in (ss.get("balls") or {}).items()}
    for n in g["cands"]:
        items = by.get(n, [])
        back = [(slot_ball[s], s) for s in give[n]]
        keep = [(b, s) for s, b in sorted(slot_ball.items()) if ball_net.get(b) == n and s not in give[n]]
        gone, sh, uj = gb_removal(items, bd["spans"], bd["pads"], back, keep)
        for i in gone:
            g["remove"][item_key(items[i])] += 1
            g["vias" if "sid" in items[i] else "tracks"] += 1
        g["shared"] += sh
        g["unjoined"] += uj
    have = Counter(item_key(x) for x in cur["tracks"] + cur["vias"] if "F" in (x.get("flags") or ""))
    if g["remove"] - have:   # an escape item to give back is not F copper of the current detail.routes
        g["why"] = "escape-missing"
    return g


def giveback_round(wd, d, pcbr, threads, b3, board_file, env1, cur, oc, olines, kinds, r1_stats, accepted, work,
                   backstop, src_pre, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout, run_router, s3_source,
                   s1e_errs, log):
    """GIVEBACK's round (after k = 2, 3). cur / oc: the current detail.routes and its open connections by net (oc is
    updated in place when the round is accepted). -> (record, cur, work, backstop): cur changes only when the round is
    accepted (then detail.routes is rewritten: a .tmp, then os.replace, as a round's compose); work and backstop take
    the round's work seconds and backstop flag whenever it ran, as the rounds k = 2, 3 do."""
    t_gb = time.time()
    det = os.path.join(wd, "detail.routes")
    pl = gb_plan(wd, b3, board_file, cur, olines, kinds)
    g = {"ran": False, "accepted": False, "why": pl["why"], "ball_arrays": pl["ball_arrays"],
         "candidates": len(pl["cands"]), "walled": pl["walled"], "balls": len(pl["swaps"]),
         "items_removed": pl["tracks"] + pl["vias"], "tracks_removed": pl["tracks"], "vias_removed": pl["vias"],
         "shared_kept": pl["shared"], "unjoined": pl["unjoined"], "dup": pl["dup"], "completed": 0,
         "oc_before": None, "oc_after": None}

    def out(*state):
        g["seconds"] = round(time.time() - t_gb, 3)
        return (g,) + (state or (cur, work, backstop))
    if pl["vias"]:
        # VIPNOFIT (a board with VIPIN records only): given-back vias centred on a listed ball (S3 places class vias, so
        # it cannot rebuild an in-pad VIPIN via: H_VIPNOFIT_ROUTER_FABLE.md section 7, risk 8)
        import nofit_list
        cen = nofit_list.listed_ball_centres(board_file)
        if cen:
            rm_ = Counter(pl["remove"])
            gone_v = []
            for x in cur["vias"]:
                k_ = item_key(x)
                if rm_[k_] > 0:
                    rm_[k_] -= 1
                    gone_v.append(x)
            g["vip_nofit_vias_removed"] = len(nofit_list.centred_list(cen, gone_v))
    if pl["why"]:
        return out()
    cands = pl["cands"]
    cs = set(cands)
    g["oc_before"] = sum(oc.get(n, 0) for n in cands)
    tl = round_tl(len(cands))
    now = time.time()
    elapsed = max(now - t_start, t_board + (now - t0))
    avail = ht_timeout - S3R_RESERVE - elapsed
    est = S3R_EST * wall_1 * tl / tl_1
    g.update(tl=tl, avail_s=round(avail, 1), est_s=round(est, 1))
    if avail < max(S3R_MIN_AVAIL, est):
        g["why"] = "no-room"
        return out()
    g["ran"] = True
    rm = Counter(pl["remove"])
    pre = ([], [])
    for kind, src in ((0, cur["tracks"]), (1, cur["vias"])):
        for x in frozen(src, cs):
            k = item_key(x)
            if rm[k] > 0:
                rm[k] -= 1
                continue
            pre[kind].append(as_fixed(x))
    pre_k = os.path.join(d, "pre_gb.routes")
    pcbr_io.write_routes(pre_k, {"stage": "pre", "tracks": pre[0], "vias": pre[1], "open": [], "stats": {}}, src_pre)
    only_k = os.path.join(d, "only_gb.txt")
    with open(only_k, "w", encoding="ascii", newline="\n") as f:
        for n in cands:
            for ln in pl["lines"][n]:
                f.write(ln + "\n")
    out_k = os.path.join(d, "detail_gb.routes")
    cmd = [pcbr, "detail", b3, out_k, "--threads", str(threads), "--time-limit", str(tl), "--pre", pre_k]
    env = dict(env1, PCBR_ONLY=only_k, PCBR_OPEN_ALL="1", PCBR_NEGFRAC=S3R_NEGFRAC,
               PCBR_BACKSTOP="%.3f" % max(1.0, S3R_BACKSTOP * avail / tl))
    rc, _, err, dt = run_router(cmd, avail, env, log, wd)
    n0 = len(s1e_errs)
    s3_source(out_k, b3, board_file)
    restore_err = s1e_errs[n0:]
    del s1e_errs[n0:]
    ws, bs = None, backstop
    if os.path.exists(out_k):
        for key, x in stat_lines(out_k):
            if key == "seconds_work":
                ws = float(x)
            elif key == "backstop" and x.strip() not in ("", "0"):
                bs = 1
    if err == "timeout":
        bs = 1
    g.update(rc=rc, wall_s=round(dt, 1), work_s=ws)
    if restore_err:
        g["restore_error"] = restore_err[0]
    n_pre = len(pre[0]) + len(pre[1])
    why, r, oca, completed, before, after = judge(out_k, cands, n_pre, oc, rc, err, restore_err)
    g.update(completed=completed, oc_after=after, why=why)
    if why is None and (Counter(item_key(x) for x in r["tracks"] + r["vias"] if "F" in (x.get("flags") or ""))
                        != Counter(item_key(x) for x in pre[0] + pre[1])):
        why = g["why"] = "frozen-changed"   # an F item of the pre file changed, or one came back
    if why:
        return out(cur, work + (ws or 0.0), bs)
    # ---- compose: the frozen items as they are in cur less the given-back ones, the round's own items, OPEN merged
    rm = Counter(pl["remove"])
    keep = ([], [])
    for kind, src in ((0, cur["tracks"]), (1, cur["vias"])):
        for x in frozen(src, cs):
            k = item_key(x)
            if rm[k] > 0:
                rm[k] -= 1
                continue
            keep[kind].append(x)
    tracks = keep[0] + [x for x in r["tracks"] if "F" not in (x.get("flags") or "")]
    vias = keep[1] + [x for x in r["vias"] if "F" not in (x.get("flags") or "")]
    f_cur = Counter(item_key(x) for x in cur["tracks"] + cur["vias"] if "F" in (x.get("flags") or ""))
    f_new = Counter(item_key(x) for x in tracks + vias if "F" in (x.get("flags") or ""))
    if f_cur - f_new != pl["remove"] or f_new - f_cur:
        g["why"] = "removed-mismatch"   # the composition would remove other fixed copper than the given-back escapes
        return out(cur, work + (ws or 0.0), bs)
    opens = sorted([o for o in cur["open"] if o[0] not in cs] + [o for o in r["open"] if o[0] in cs], key=lambda o: o[0])
    for n in cands:
        oc.pop(n, None)
        if oca.get(n):
            oc[n] = oca[n]
    work += ws or 0.0
    stats = _StatLines(r1_stats)
    # RESERVE accepted before this round (cur's "lopen" / "rsv_stats", absent otherwise): its LOPEN lines and STAT go on
    stats += ([("s3r_rounds", str(accepted)), ("s3r_giveback", str(len(pl["swaps"])))] + list(cur.get("rsv_stats") or [])
              + [("s3r_nets_open", str(len(opens))), ("s3r_open_connections", str(sum(oc.values()))),
                 ("s3r_seconds_work", "%.3f" % work), ("s3r_backstop", str(bs))])
    keep1 = os.path.join(d, "detail_r1.routes")
    if not os.path.exists(keep1):
        shutil.copyfile(det, keep1)
    _write_routes(det, {"stage": cur.get("stage") or "detail", "tracks": tracks, "vias": vias, "open": opens,
                        "stats": stats}, real_hash, cur.get("lopen"))   # a .tmp, then os.replace
    g["accepted"] = True
    return out(dict({"stage": cur.get("stage"), "tracks": tracks, "vias": vias, "open": opens},
                    **{k: cur[k] for k in ("lopen", "rsv_stats") if k in cur}), work, bs)


# ------------------------------------------------------------------------------------------------ UNWALL

UW_NEAR = 600_000   # UNWALL: an escape item of another net within this edge distance (nm) of a dead pad's centre (WALL_NEAR)
UW_GROUPS = 6       # UNWALL: rounds at most (one per footprint group, most walled nets first)
UW_ARRAY_PADS = 25  # UNWALL: a dead pad on a footprint with at least this many pads groups by its footprint, else "-"
UW_NET_ROUNDS = 40  # UNWALL per net (after the group rounds): rounds at most, one walled net and its own neighbours each


def _pad_scan(b3):
    """{pad id: (net, x, y, footprint ref, footprint pad count)} from the S3 copy's FP / PAD lines."""
    fref, pads, npf = {}, {}, Counter()
    for _, t in pcbr_io._lines(b3):
        if t[0] == "FP" and len(t) >= 3:
            fref[int(t[1])] = pcbr_io.dec(t[2])
        elif t[0] == "PAD" and len(t) >= 7:
            pads[int(t[1])] = (int(t[4]), int(t[5]), int(t[6]), int(t[2]))
            npf[int(t[2])] += 1
    return {p: (n, x, y, fref.get(f, "?"), npf[f]) for p, (n, x, y, f) in pads.items()}


def _edge_d(px, py, x):
    """Distance from (px, py) to an item's copper edge (a track: its centre line less half its width; a via: its centre
    less half its diameter); negative inside."""
    if "sid" in x:
        return ((px - x["x"]) ** 2 + (py - x["y"]) ** 2) ** 0.5 - x["dia"] / 2.0
    (ax, ay), (bx, by) = x["a"], x["b"]
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / float(L)))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5 - x["width"] / 2.0


def _ball_ways(items, spans, pads, pairs):
    """{(ball, slot): the item indices of its way} for `pairs` over one net's escape items, as gb_removal finds a way (a
    shortest item path from an item touching the ball's copper to one touching its slot's; none: every item joined to
    either)."""
    nodes = [_nodes(x, spans) for x in items]
    at = {}
    for i, ns in enumerate(nodes):
        for nd in ns:
            at.setdefault(nd, []).append(i)
    adj = [set() for _ in items]
    for ids in at.values():
        for i in ids:
            adj[i].update(j for j in ids if j != i)
    none = {"cu": []}
    out = {}
    for b, s in pairs:
        tb = {i for i, ns in enumerate(nodes) if _touches(ns, pads.get(b, none))}
        ts = {i for i, ns in enumerate(nodes) if _touches(ns, pads.get(s, none))}
        p = _path(adj, tb, ts)
        out[(b, s)] = p if p is not None else _reach(adj, tb | ts)
    return out


def _uw_static(wd, b3):
    """uw_plan's inputs that no round changes: S1e's per_array, slots.json's maps, the S3 copy's array pads / spans /
    every pad, the kept escape copper. None when S1e's files are not there."""
    sd = os.path.join(wd, S1E_DIR)
    pe, ps, pk = (os.path.join(sd, n) for n in ("escfirst.json", "slots.json", "escapes_kept.routes"))
    if not (os.path.exists(pe) and os.path.exists(ps) and os.path.exists(pk)):
        return None
    with open(pe, encoding="utf-8") as f:
        pa = ((json.load(f).get("record") or {}).get("per_array")) or []
    with open(ps, encoding="utf-8") as f:
        ss = json.load(f)
    return {"slot_ball": {int(s): int(b) for b, s in (ss.get("slot_of") or {}).items()},
            "ball_net": {int(b): v[0] for b, v in (ss.get("balls") or {}).items()},
            "bd": gb_board(b3, {a["ref"] for a in pa if a.get("kept") or a.get("ball_kept")}),
            "ps": _pad_scan(b3), "esc": pcbr_io.read_routes(pk)}


def uw_plan(wd, b3, cur, olines, kinds, r1_stats, swapped=(), nets=None, static=None):
    """UNWALL's rounds; nothing is written. A walled net (OPEN reason walled, not kind Z, on round 1's ONLY list) whose
    dead pin group round 1 logged (STAT wall_<i> = net,pad,pops,nf,nz) is walled in by fixed copper S3 cannot move; the
    S1e escape items of other signal nets (kept escape copper, F in cur) within UW_NEAR of the dead pad are given back:
    each such item's ball (the ball whose way holds it, as gb_removal finds ways; slot on the net's ONLY lines) goes back
    to its ball in the net's lines and its escape way leaves the round's --pre file (gb_removal, the net's other balls
    kept). One round per group: the dead pad's footprint when it has >= UW_ARRAY_PADS pads, else "-"; groups in order of
    walled nets (most first), at most UW_GROUPS; a net is in one group only. A group's candidates: its walled nets with a
    hit, then the neighbour nets with a ball given back. swapped: (net, slot, ball) of an accepted GIVEBACK (its swaps
    hold for the lines from then on). nets: only these walled nets, one group keyed "n<net>" per net (the per-net
    rounds); static: _uw_static's dict (None: read here). -> dict: why (None, or no-s1e / none / no-log / no-hit), walled,
    logged, hit_pads, groups [{key, cands, walled, neighbours, lines, swaps, remove, tracks, vias, shared, why (None /
    escape-missing)}]."""
    out = {"why": None, "walled": 0, "logged": 0, "hit_pads": 0, "groups": []}
    st = static if static is not None else (_uw_static(wd, b3) if olines is not None else None)
    if olines is None or st is None:
        out["why"] = "no-s1e"
        return out
    wl = list(dict.fromkeys(n for n, why in cur["open"] if why == "walled" and kinds.get(n) != "Z" and n in olines
                            and (nets is None or n in nets)))
    out["walled"] = len(wl)
    if not wl:
        out["why"] = "none"
        return out
    lines = {n: list(v) for n, v in olines.items()}
    for n, s, b in swapped:
        if n in lines:
            lines[n] = [" ".join(t[:2] + [str(b) if x == str(s) else x for x in t[2:]])
                        for t in (ln.split() for ln in lines[n])]
    ws = set(wl)
    dead = []
    for k, v in r1_stats:
        if k.startswith("wall_") and k[5:].isdigit():
            p = v.strip().split(",")
            if len(p) == 5 and int(p[0]) in ws:
                dead.append((int(p[0]), int(p[1])))
    out["logged"] = len(dead)
    if not dead:
        out["why"] = "no-log"
        return out
    slot_ball, ball_net, bd, ps_, esc = st["slot_ball"], st["ball_net"], st["bd"], st["ps"], st["esc"]
    fcur = Counter(item_key(x) for x in cur["tracks"] + cur["vias"] if "F" in (x.get("flags") or ""))
    by = {}
    for x in esc["tracks"] + esc["vias"]:
        if kinds.get(x["net"]) != "Z" and x["net"] in lines and fcur[item_key(x)] > 0:
            by.setdefault(x["net"], []).append(x)
    hits = {}
    for n, pad in dead:
        if pad not in ps_:
            continue
        _pn, px, py, ref, npf = ps_[pad]
        gk = ("n%d" % n) if nets is not None else ref if npf >= UW_ARRAY_PADS else "-"
        hit = False
        for m, items in by.items():
            if m == n:
                continue
            for i, x in enumerate(items):
                if _edge_d(px, py, x) <= UW_NEAR:
                    hits.setdefault(gk, {"w": [], "m": {}})["m"].setdefault(m, set()).add(i)
                    hit = True
        if hit:
            hits[gk]["w"].append(n)
            out["hit_pads"] += 1
    if not hits:
        out["why"] = "no-hit"
        return out
    used = set()
    for gk, h in sorted(hits.items(), key=lambda kv: (-len(set(kv[1]["w"])), str(kv[0]))):
        if len(out["groups"]) >= UW_GROUPS:
            break
        W = [n for n in dict.fromkeys(h["w"]) if n not in used]
        g = {"key": gk, "cands": [], "walled": 0, "neighbours": 0, "lines": {}, "swaps": [], "remove": Counter(),
             "tracks": 0, "vias": 0, "shared": 0, "why": None}
        give = {}
        for m in sorted(h["m"]):
            if m in used or m in W:
                continue
            items = by[m]
            pins = list(dict.fromkeys(int(s) for ln in lines[m] for s in ln.split()[2:]))
            pairs = [(slot_ball[s], s) for s in pins if s in slot_ball and s in bd["slot_ref"]]
            if not pairs:
                continue
            ways = _ball_ways(items, bd["spans"], bd["pads"], pairs)
            back = [(b, s) for (b, s) in pairs if ways[(b, s)] & h["m"][m] and b not in pins]
            if not back:
                continue
            keep = [(b, s) for s, b in sorted(slot_ball.items()) if ball_net.get(b) == m and (b, s) not in back]
            gone, sh, _uj = gb_removal(items, bd["spans"], bd["pads"], back, keep)
            for i in gone:
                g["remove"][item_key(items[i])] += 1
                g["vias" if "sid" in items[i] else "tracks"] += 1
            g["shared"] += sh
            give[m] = back
        if not give:
            continue
        mg = sorted(give)
        g["cands"] = W + mg
        g["walled"], g["neighbours"] = len(W), len(mg)
        for n in W:
            g["lines"][n] = list(lines[n])
        for m in mg:
            mp = {str(s): str(b) for b, s in give[m]}
            g["lines"][m] = [" ".join(t[:2] + [mp.get(x, x) for x in t[2:]]) for t in (ln.split() for ln in lines[m])]
            g["swaps"] += [(m, s, b) for b, s in give[m]]
        if g["remove"] - fcur:
            g["why"] = "escape-missing"
        used |= set(g["cands"])
        out["groups"].append(g)
    if not out["groups"]:
        out["why"] = "no-hit"
    return out


def unwall_round(wd, d, pcbr, threads, b3, board_file, env1, cur, oc, pl, gi, kinds, stats_pre, work, backstop,
                 src_pre, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout, run_router, s3_source, s1e_errs,
                 log, stat_key="s3r_unwall"):
    """One UNWALL round (uw_plan's group pl, index gi): GIVEBACK's round with the group's candidates, lines and removal
    (files s3r\\pre_uw<gi>.routes, only_uw<gi>.txt, detail_uw<gi>.routes); accepted as GIVEBACK's (judge, the F items
    the pre file's, the composition removes exactly the group's items), then detail.routes is composed with STATs
    stats_pre (round 1's and the S3r STATs so far) + s3r_unwall + the S3r totals. -> (record, cur, work, backstop)."""
    t_r = time.time()
    det = os.path.join(wd, "detail.routes")
    g = {"key": pl["key"], "ran": False, "accepted": False, "why": pl["why"], "candidates": len(pl["cands"]),
         "walled": pl["walled"], "neighbours": pl["neighbours"], "balls": len(pl["swaps"]),
         "items_removed": pl["tracks"] + pl["vias"], "shared_kept": pl["shared"], "completed": 0,
         "oc_before": None, "oc_after": None}

    def out(*state):
        g["seconds"] = round(time.time() - t_r, 3)
        return (g,) + (state or (cur, work, backstop))
    if pl["why"]:
        return out()
    cands = pl["cands"]
    cs = set(cands)
    g["oc_before"] = sum(oc.get(n, 0) for n in cands)
    tl = pl.get("tl") or round_tl(len(cands))   # RIPNEAR's plan sets its own (rn_tl); UNWALL's none
    now = time.time()
    elapsed = max(now - t_start, t_board + (now - t0))
    avail = ht_timeout - S3R_RESERVE - elapsed
    est = S3R_EST * wall_1 * tl / tl_1
    g.update(tl=tl, avail_s=round(avail, 1), est_s=round(est, 1))
    if avail < max(S3R_MIN_AVAIL, est):
        g["why"] = "no-room"
        return out()
    g["ran"] = True
    rm = Counter(pl["remove"])
    pre = ([], [])
    for kind, src in ((0, cur["tracks"]), (1, cur["vias"])):
        for x in frozen(src, cs):
            k = item_key(x)
            if rm[k] > 0:
                rm[k] -= 1
                continue
            pre[kind].append(as_fixed(x))
    pre_k = os.path.join(d, "pre_uw%s.routes" % gi)
    pcbr_io.write_routes(pre_k, {"stage": "pre", "tracks": pre[0], "vias": pre[1], "open": [], "stats": {}}, src_pre)
    only_k = os.path.join(d, "only_uw%s.txt" % gi)
    with open(only_k, "w", encoding="ascii", newline="\n") as f:
        for n in cands:
            for ln in pl["lines"][n]:
                f.write(ln + "\n")
    out_k = os.path.join(d, "detail_uw%s.routes" % gi)
    cmd = [pcbr, "detail", b3, out_k, "--threads", str(threads), "--time-limit", str(tl), "--pre", pre_k]
    env = dict(env1, PCBR_ONLY=only_k, PCBR_OPEN_ALL="1", PCBR_NEGFRAC=S3R_NEGFRAC,
               PCBR_BACKSTOP="%.3f" % max(1.0, S3R_BACKSTOP * avail / tl))
    rc, _, err, dt = run_router(cmd, avail, env, log, wd)
    n0 = len(s1e_errs)
    s3_source(out_k, b3, board_file)
    restore_err = s1e_errs[n0:]
    del s1e_errs[n0:]
    ws, bs = None, backstop
    if os.path.exists(out_k):
        for key, x in stat_lines(out_k):
            if key == "seconds_work":
                ws = float(x)
            elif key == "backstop" and x.strip() not in ("", "0"):
                bs = 1
    if err == "timeout":
        bs = 1
    g.update(rc=rc, wall_s=round(dt, 1), work_s=ws)
    if restore_err:
        g["restore_error"] = restore_err[0]
    n_pre = len(pre[0]) + len(pre[1])
    why, r, oca, completed, before, after = judge(out_k, cands, n_pre, oc, rc, err, restore_err)
    g.update(completed=completed, oc_after=after, why=why)
    if why is None and (Counter(item_key(x) for x in r["tracks"] + r["vias"] if "F" in (x.get("flags") or ""))
                        != Counter(item_key(x) for x in pre[0] + pre[1])):
        why = g["why"] = "frozen-changed"
    if why:
        return out(cur, work + (ws or 0.0), bs)
    rm = Counter(pl["remove"])
    keep = ([], [])
    for kind, src in ((0, cur["tracks"]), (1, cur["vias"])):
        for x in frozen(src, cs):
            k = item_key(x)
            if rm[k] > 0:
                rm[k] -= 1
                continue
            keep[kind].append(x)
    tracks = keep[0] + [x for x in r["tracks"] if "F" not in (x.get("flags") or "")]
    vias = keep[1] + [x for x in r["vias"] if "F" not in (x.get("flags") or "")]
    f_cur = Counter(item_key(x) for x in cur["tracks"] + cur["vias"] if "F" in (x.get("flags") or ""))
    f_new = Counter(item_key(x) for x in tracks + vias if "F" in (x.get("flags") or ""))
    if f_cur - f_new != pl["remove"] or f_new - f_cur:
        g["why"] = "removed-mismatch"
        return out(cur, work + (ws or 0.0), bs)
    opens = sorted([o for o in cur["open"] if o[0] not in cs] + [o for o in r["open"] if o[0] in cs], key=lambda o: o[0])
    for n in cands:
        oc.pop(n, None)
        if oca.get(n):
            oc[n] = oca[n]
    work += ws or 0.0
    stats = _StatLines(stats_pre)
    stats += [(stat_key, "%d" % pl.get("stat_n", len(pl["swaps"]))), ("s3r_nets_open", str(len(opens))),
              ("s3r_open_connections", str(sum(oc.values()))), ("s3r_seconds_work", "%.3f" % work),
              ("s3r_backstop", str(bs))]
    keep1 = os.path.join(d, "detail_r1.routes")
    if not os.path.exists(keep1):
        shutil.copyfile(det, keep1)
    _write_routes(det, {"stage": cur.get("stage") or "detail", "tracks": tracks, "vias": vias, "open": opens,
                        "stats": stats}, real_hash, cur.get("lopen"))
    g["accepted"] = True
    return out(dict({"stage": cur.get("stage"), "tracks": tracks, "vias": vias, "open": opens},
                    **{k: cur[k] for k in ("lopen", "rsv_stats") if k in cur}), work, bs)


def unwall_rounds(wd, d, pcbr, threads, b3, board_file, env1, cur, oc, olines, kinds, r1_stats, stats_pre, swapped,
                  work, backstop, src_pre, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout, run_router,
                  s3_source, s1e_errs, log):
    """UNWALL (PCBR_S3R_UNWALL=1 with PCBR_S3R=1; run(unwall=True)): after GIVEBACK, one round per uw_plan group, each
    on detail.routes as the rounds before it left it (the plan is made once, on the state before the first round; a
    group whose removal is no longer F copper of the current detail.routes is skipped: escape-missing). A round that
    finds no room ends them. Mode (PCBR_S3R_UNWALL_MODE, stripped: g = the group rounds only, n = the per-net rounds
    only, anything else = gn, both): after the group rounds, per-net rounds (at most UW_NET_ROUNDS, in OPEN order): each
    walled net still open, planned alone on the state as it stands (uw_plan nets={net}; the swaps of every accepted round
    so far carried), files s3r\\*_uwn<i>; a net is tried once. -> (record, cur, work, backstop)."""
    t_u = time.time()
    mode = os.environ.get("PCBR_S3R_UNWALL_MODE", "").strip()
    mode = mode if mode in ("g", "n") else "gn"
    static = _uw_static(wd, b3) if olines is not None else None
    pl = uw_plan(wd, b3, cur, olines, kinds, r1_stats, swapped, static=static)
    u = {"why": pl["why"], "mode": mode, "walled": pl["walled"], "logged": pl["logged"], "hit_pads": pl["hit_pads"],
         "groups": len(pl["groups"]), "rounds": [], "accepted": 0, "net_rounds": [], "net_accepted": 0}
    st_pre = list(stats_pre)
    sw_all = list(swapped)
    stop = False
    for gi, grp in enumerate(pl["groups"] if "g" in mode else []):
        fcur = Counter(item_key(x) for x in cur["tracks"] + cur["vias"] if "F" in (x.get("flags") or ""))
        if grp["why"] is None and grp["remove"] - fcur:
            grp = dict(grp, why="escape-missing")
        rr, cur, work, backstop = unwall_round(
            wd, d, pcbr, threads, b3, board_file, env1, cur, oc, grp, gi, kinds, st_pre, work, backstop, src_pre,
            real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout, run_router, s3_source, s1e_errs, log)
        u["rounds"].append(rr)
        if rr.get("accepted"):
            u["accepted"] += 1
            sw_all += grp["swaps"]
            st_pre = list(stats_pre) + [("s3r_unwall_rounds", str(u["accepted"]))]
        if rr.get("why") == "no-room":
            stop = True
            break
    if "n" in mode and not stop and pl["why"] in (None, "no-hit"):
        tried, k = set(), 0
        while k < UW_NET_ROUNDS:
            wl = [n for n, why in cur["open"] if why == "walled" and kinds.get(n) != "Z" and n in olines
                  and n not in tried]
            if not wl:
                break
            n = wl[0]
            tried.add(n)
            p1 = uw_plan(wd, b3, cur, olines, kinds, r1_stats, tuple(sw_all), nets={n}, static=static)
            if p1["why"] or not p1["groups"]:
                continue
            grp = p1["groups"][0]
            rr, cur, work, backstop = unwall_round(
                wd, d, pcbr, threads, b3, board_file, env1, cur, oc, grp, "n%d" % k, kinds, st_pre, work, backstop,
                src_pre, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout, run_router, s3_source, s1e_errs, log)
            k += 1
            u["net_rounds"].append({x: rr.get(x) for x in ("key", "accepted", "why", "candidates", "neighbours",
                                                           "items_removed", "completed", "oc_before", "oc_after",
                                                           "wall_s")})
            if rr.get("accepted"):
                u["net_accepted"] += 1
                sw_all += grp["swaps"]
                st_pre = list(stats_pre) + [("s3r_unwall_rounds", str(u["accepted"] + u["net_accepted"]))]
            if rr.get("why") == "no-room":
                break
    u["seconds"] = round(time.time() - t_u, 3)
    return u, cur, work, backstop


# ------------------------------------------------------------------------------------------------ RIPNEAR

# RIPNEAR (PCBR_S3R_RIPNEAR=<rounds>, with PCBR_S3R=1; 12-08): the last S3r entry. The rounds before it freeze every net
# outside their candidates, so a net they leave open is boxed in by the S3 copper of its neighbours (MRR H01: 20 dead
# groups at S3's set-up, 192 nets `walled` after GIVEBACK; round k = 2 on 368 residue nets alone made oc 465 -> 480).
# A RIPNEAR round takes open nets (not kind Z, on round 1's ONLY list, no dead group in round 1: those are walled by
# fixed copper) with the S3 copper (no flag F) of other signal nets within RN_NEAR of their probe pads (the dead pads the
# latest S3r round output logged for the net, else every pin of its lines), and routes the open nets and those
# neighbours together (the neighbours' S3 copper leaves the --pre file; every F item stays). Kept as UNWALL's round:
# only when the candidates' open connections fall. The neighbours' lines carry every ball given back so far (rn_swaps).
def _rn_env(name, default, cast=int):
    try:
        v = os.environ.get(name, "").strip()
        return cast(v) if v else default
    except ValueError:
        return default


# lane 12-08 (rn4, MRR state): at round_tl's 1.5 work-s per net a round of 136 nets ran ONE S3 iteration (pass 0 ate
# its 195 work-s) and every round lost; RN_SPN work-s per candidate (PCBR_S3R_RN_SPN), at most RN_TL_MAX
RN_NEAR = _rn_env("PCBR_S3R_RN_NEAR_UM", 800) * 1000    # nm, edge distance from a probe pad centre
RN_MAX_NB = _rn_env("PCBR_S3R_RN_NB", 8)                 # neighbour nets per open net at most (most items near first)
RN_MAX_OPEN = _rn_env("PCBR_S3R_RN_OPEN", 40)            # open nets per round at most
RN_MAX_CANDS = _rn_env("PCBR_S3R_RN_CANDS", 160)         # candidates (open nets + neighbours) per round at most
RN_SPN = _rn_env("PCBR_S3R_RN_SPN", 1.5, float)          # work-s per candidate (1.5: round_tl's)
RN_TL_MAX = _rn_env("PCBR_S3R_RN_TL_MAX", S3R_TL, float)  # a round's --time-limit at most
RN_CELL = 1_000_000    # nm, the item grid's cell


def rn_tl(n):
    """A RIPNEAR round's --time-limit for n candidates."""
    return min(RN_TL_MAX, max(S3R_TL_MIN, RN_SPN * n))


def rn_rounds_env():
    """PCBR_S3R_RIPNEAR's rounds (0: off)."""
    try:
        return max(0, int(os.environ.get("PCBR_S3R_RIPNEAR", "0").strip() or "0"))
    except ValueError:
        return 0


def _bbox(x):
    if "sid" in x:
        r = x["dia"] / 2.0
        return x["x"] - r, x["y"] - r, x["x"] + r, x["y"] + r
    (ax, ay), (bx, by) = x["a"], x["b"]
    w = x["width"] / 2.0
    return min(ax, bx) - w, min(ay, by) - w, max(ax, bx) + w, max(ay, by) + w


def rn_wall_pads(d, r1_stats):
    """({net: [dead pad, ...]} from the wall_ STAT lines of the S3r round outputs under d (detail_*.routes but
    detail_r1; for a net the latest file that logged it wins), the nets with a dead pin group in round 1)."""
    r1 = set()
    for k, v in r1_stats:
        if k.startswith("wall_") and k[5:].isdigit():
            p = v.strip().split(",")
            if len(p) == 5:
                r1.add(int(p[0]))
    dead = {}
    fs = sorted((f for f in glob.glob(os.path.join(d, "detail_*.routes"))
                 if os.path.basename(f) != "detail_r1.routes"), key=lambda f: (os.path.getmtime(f), f))
    for f in fs:
        per = {}
        for k, v in stat_lines(f):
            if k.startswith("wall_") and k[5:].isdigit():
                p = v.strip().split(",")
                if len(p) == 5:
                    per.setdefault(int(p[0]), []).append(int(p[1]))
        dead.update(per)
    return dead, r1


def rn_swaps(nets, olines, cur, st):
    """(net, slot, ball) for every slot on the ONLY lines of `nets` (a slot of an array gb_board knows) whose escape way
    (the net's kept escape items, as gb_removal finds ways) has lost an item from cur's F items: GIVEBACK or UNWALL gave
    that ball back, so the net's pin is the ball now."""
    if st is None:
        return []
    slot_ball, bd, esc = st["slot_ball"], st["bd"], st["esc"]
    ns = set(nets)
    fcur = Counter(item_key(x) for x in cur["tracks"] + cur["vias"] if "F" in (x.get("flags") or ""))
    by = {}
    for x in esc["tracks"] + esc["vias"]:
        if x["net"] in ns:
            by.setdefault(x["net"], []).append(x)
    out = []
    for n in nets:
        pins = list(dict.fromkeys(int(s) for ln in olines.get(n, []) for s in ln.split()[2:]))
        pairs = [(slot_ball[s], s) for s in pins if s in slot_ball and s in bd["slot_ref"]]
        items = by.get(n, [])
        if not pairs or not items:
            continue
        ways = _ball_ways(items, bd["spans"], bd["pads"], pairs)
        for b, s in pairs:
            w = ways[(b, s)]
            if w and any(fcur[item_key(items[i])] <= 0 for i in w):
                out.append((n, s, b))
    return out


def _swap_lines(lines, swaps):
    mp = {}
    for n, s, b in swaps:
        mp.setdefault(n, {})[str(s)] = str(b)
    out = {}
    for n, ls in lines.items():
        m = mp.get(n)
        out[n] = list(ls) if not m else [" ".join(t[:2] + [m.get(x, x) for x in t[2:]]) for t in (ln.split() for ln in ls)]
    return out


def rn_plan(cur, olines, kinds, oc, ps_, dead, r1w, tried, st):
    """The next RIPNEAR round on the state `cur`; nothing is written. -> dict: why (None / none / no-hit), opens (the
    open nets that could join), group (None, or UNWALL's group shape: key, cands, walled = open nets, neighbours, lines,
    swaps [] (no new ball goes back), remove (empty), stat_n, tracks, vias, shared, why, opens [the round's open nets])."""
    out = {"why": None, "opens": 0, "group": None}
    opens = list(dict.fromkeys(n for n, _w in cur["open"] if kinds.get(n) != "Z" and n in olines and n not in r1w
                               and n not in tried))
    out["opens"] = len(opens)
    if not opens:
        out["why"] = "none"
        return out
    opens.sort(key=lambda n: (-oc.get(n, 0), n))
    grid, items = {}, []
    for x in cur["tracks"] + cur["vias"]:
        if "F" in (x.get("flags") or "") or kinds.get(x["net"]) == "Z" or x["net"] not in olines:
            continue
        i = len(items)
        items.append(x)
        x0, y0, x1, y1 = _bbox(x)
        for gx in range(int(x0 // RN_CELL), int(x1 // RN_CELL) + 1):
            for gy in range(int(y0 // RN_CELL), int(y1 // RN_CELL) + 1):
                grid.setdefault((gx, gy), []).append(i)
    sel, nbs, used = [], [], set()
    for n in opens:
        if len(sel) >= RN_MAX_OPEN:
            break
        probe = dead.get(n) or list(dict.fromkeys(int(s) for ln in olines[n] for s in ln.split()[2:]))
        cnt = Counter()
        for pad in probe:
            if pad not in ps_:
                continue
            _pn, px, py = ps_[pad][:3]
            seen = set()
            for gx in range(int((px - RN_NEAR) // RN_CELL), int((px + RN_NEAR) // RN_CELL) + 1):
                for gy in range(int((py - RN_NEAR) // RN_CELL), int((py + RN_NEAR) // RN_CELL) + 1):
                    for i in grid.get((gx, gy), ()):
                        if i in seen:
                            continue
                        seen.add(i)
                        x = items[i]
                        if x["net"] != n and _edge_d(px, py, x) <= RN_NEAR:
                            cnt[x["net"]] += 1
        nb = [m for m, _c in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:RN_MAX_NB]]
        if not nb:
            continue
        new = [m for m in nb if m not in used and m not in sel and m != n]
        if sel and len(sel) + len(nbs) + 1 + len(new) > RN_MAX_CANDS:
            continue
        sel.append(n)
        used.add(n)
        for m in new:
            nbs.append(m)
            used.add(m)
    if not sel:
        out["why"] = "no-hit"
        return out
    nbs = [m for m in nbs if m not in sel]
    cands = sel + nbs
    sw = rn_swaps(cands, olines, cur, st)
    lines = _swap_lines({n: olines[n] for n in cands}, sw)
    out["group"] = {"key": "rn", "cands": cands, "walled": len(sel), "neighbours": len(nbs), "lines": lines,
                    "swaps": [], "remove": Counter(), "stat_n": len(cands), "tracks": 0, "vias": 0, "shared": 0,
                    "why": None, "opens": sel, "carried_swaps": len(sw), "tl": rn_tl(len(cands))}
    return out


def ripnear_rounds(wd, d, pcbr, threads, b3, board_file, env1, cur, oc, olines, kinds, r1_stats, rounds, work,
                   backstop, src_pre, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout, run_router, s3_source,
                   s1e_errs, log, static=None):
    """RIPNEAR's rounds (at most `rounds`), each planned by rn_plan on detail.routes as the rounds before it left it and
    run as UNWALL's round (files s3r\\*_uwrn<i>; STAT s3r_ripnear = its candidates, s3r_ripnear_rounds = accepted so
    far). An open net joins one round only. A round that finds no room ends them. -> (record, cur, work, backstop)."""
    t_r = time.time()
    u = {"why": None, "rounds": [], "accepted": 0}
    if olines is None:
        u.update(why="no-only", seconds=0.0)
        return u, cur, work, backstop
    st = static if static is not None else _uw_static(wd, b3)
    ps_ = _pad_scan(b3)
    dead, r1w = rn_wall_pads(d, r1_stats)
    u.update(r1_walled=len(r1w), logged=len(dead))
    tried = set()
    for i in range(rounds):
        cur_stats = [kv for kv in stat_lines(os.path.join(wd, "detail.routes"))
                     if kv[0] not in ("s3r_nets_open", "s3r_open_connections", "s3r_seconds_work", "s3r_backstop",
                                      "s3r_ripnear", "s3r_ripnear_rounds")]
        st_pre = cur_stats + [("s3r_ripnear_rounds", str(u["accepted"]))]
        pl = rn_plan(cur, olines, kinds, oc, ps_, dead, r1w, tried, st)
        if pl["group"] is None:
            u["why"] = pl["why"]
            break
        grp = pl["group"]
        tried.update(grp["opens"])
        rr, cur, work, backstop = unwall_round(
            wd, d, pcbr, threads, b3, board_file, env1, cur, oc, grp, "rn%d" % i, kinds, st_pre, work, backstop,
            src_pre, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout, run_router, s3_source, s1e_errs, log,
            stat_key="s3r_ripnear")
        rr.update(opens_left=pl["opens"], carried_swaps=grp["carried_swaps"])
        u["rounds"].append({k: rr.get(k) for k in ("key", "ran", "accepted", "why", "candidates", "walled",
                                                   "neighbours", "completed", "oc_before", "oc_after", "tl",
                                                   "wall_s", "opens_left", "carried_swaps")})
        if rr.get("accepted"):
            u["accepted"] += 1
            dead, _r1 = rn_wall_pads(d, r1_stats)
        if rr.get("why") == "no-room":
            u["why"] = "no-room"
            break
    u["seconds"] = round(time.time() - t_r, 3)
    return u, cur, work, backstop


# ------------------------------------------------------------------------------------------------ RESERVE

RSV_RECORDS_OK = ("LOPEN",)   # the one NO_ROUND_RECORDS kind RESERVE's round writes (its --pre file's, passed through)


def _flagged(x):
    return "F" in (x.get("flags") or "")


def _gb_room(wd, b3, board_file, cur, olines, kinds, wall_1, tl_1):
    """GIVEBACK's room, which RESERVE leaves when GIVEBACK is on: the room check of GIVEBACK's round for the candidates
    gb_plan finds now (0 when it would not run: no-ball / none / escape-missing); on an error UNTIL's bound (gb_room_s:
    every open non-zone net of round 1's list)."""
    try:
        pl = gb_plan(wd, b3, board_file, cur, olines, kinds)
        n = 0 if pl["why"] else len(pl["cands"])
    except Exception as ex:  # noqa: BLE001
        if type(ex).__name__ == "LeakError":
            raise
        n = len({x for x, _ in cur["open"] if kinds.get(x) != "Z" and (olines is None or x in olines)})
    return max(S3R_MIN_AVAIL, S3R_EST * wall_1 * round_tl(n) / tl_1) if n else 0.0


def reserve_round(wd, d, pcbr, threads, b3, env1, cur, oc, olines, npads, bpads, kinds, r1_stats, accepted, work,
                  backstop, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout, run_router, gb_room, log,
                  drop=None, force_rip=False, skip_layers=(), plane_k=1):
    """RESERVE's entry (after the rounds, before GIVEBACK; the module docstring). RETRY (12-06): a round refused for the
    cap or outside-region is run once more without the nets that broke the limit (drop: those nets stay as they are,
    their regions are not opened; the files of the second try end in 2), the first try's record as the record's "first";
    the record's seconds are both tries'. cur / oc: the current detail.routes and
    its open connections by net (oc is updated in place when the round is accepted); olines: round 1's ONLY lines by net
    (None: no ONLY file); npads: {net: pads} as the rounds use it; bpads: the board's pads by net; gb_room: the seconds
    left for GIVEBACK. -> (record, cur, work, backstop): cur changes only when the round is accepted (detail.routes
    rewritten: a .tmp, then os.replace; cur then carries "lopen" and "rsv_stats" for GIVEBACK)."""
    import s3_reserve as RV
    t_rv = time.time()
    det = os.path.join(wd, "detail.routes")
    g = {"ran": False, "accepted": False, "why": None}

    def out(*state):
        g["seconds"] = round(time.time() - t_rv, 3)
        return (g,) + (state or (cur, work, backstop))
    if os.environ.get("PCBR_S5_KEEPNECK", "").strip() != "1":
        # S5 reads LOPEN only with its KEEPNECK loader (rs\src\opt\mod.rs load_as_written); its other loader would drop
        # the openings, count every plane track as a closed_plane conflict and return its input
        g["why"] = "s5-keepneck-off"
        return out()
    sc = RV.scan_roles(b3)
    pk = RV.pick(sc, skip=tuple(skip_layers))
    g.update(layer=pk["layer"], layer_class=pk["class"], order=pk["order"], unreached=pk["unreached"])
    if pk["why"]:
        g["why"] = pk["why"]
        return out()
    L, whole = pk["layer"], pk["class"] == "R1"
    prot = None if whole else set(sc["layer_roles"].get("protected") or [])
    board = pcbr_io.read_board(b3)
    zone_l = {z["net"] for z in board["zones"] if z["net"] > 0 and L in z["layers"]}
    q, why_of, ex = RV.select_q(cur["open"], oc, kinds, zone_l, prot, None if olines is None else set(olines), npads,
                                BIG_PADS)
    if drop:   # RETRY: the nets the first try broke a limit with stay as they are
        q = [n for n in q if n not in drop]
        g["dropped"] = sorted(drop)
    qs = set(q)
    sfx = ("p%d" % plane_k if plane_k > 1 else "") + ("r" if force_rip else "") + ("2" if drop else "")
    g.update(protect=None if prot is None else len(prot), q=len(q), q_walled=sum(1 for n in q if why_of[n] == "walled"),
             q_reasons=dict(Counter(why_of.values())), left_out=dict(ex), open_before=len(cur["open"]),
             oc_board_before=sum(oc.values()), oc_before=sum(oc.get(n, 0) for n in q), completed=0, oc_after=None)
    if not q:
        g["why"] = "none"
        return out()
    # ---- the openings: the whole plane (R1), else one region per open connection of a listed net
    if whole:
        regs = None
        g["regions"] = {"regions": "whole"}
    else:
        pins = {n: ([int(s) for ln in olines[n] for s in ln.split()[2:]] if olines is not None else list(bpads.get(n, [])))
                for n in q}
        items = {n: ([], []) for n in q}
        for t in cur["tracks"]:
            if t["net"] in qs:
                items[t["net"]][0].append(t)
        for v in cur["vias"]:
            if v["net"] in qs:
                items[v["net"]][1].append(v)
        regs, _, g["regions"] = RV.regions_for(board, q, pins, items, oc)
        if not regs:
            g["why"] = "no-region"
            return out()
    lopen = RV.lopen_lines(L, regs)
    # ---- the clock: S3R's room test, as a round, less GIVEBACK's room
    now = time.time()
    elapsed = max(now - t_start, t_board + (now - t0))
    avail = ht_timeout - S3R_RESERVE - elapsed
    room = avail - gb_room
    tl = RV.room_tl(round_tl(len(q)), room, wall_1, tl_1, S3R_EST)
    est = S3R_EST * wall_1 * tl / tl_1
    g.update(tl=tl, avail_s=round(avail, 1), gb_room_s=round(gb_room, 1), est_s=round(est, 1))
    if tl < S3R_TL_MIN or room < max(S3R_MIN_AVAIL, est):
        g["why"] = "no-room"
        return out()
    # ---- the round's board: one token changed (LAYER role P -> S); its class stays reserve
    cp = os.path.join(d, RV.COPY_NAME)
    try:
        g["copy"] = RV.make_copy(b3, cp, L)
    except RV.CopyRefused as ex_:
        g.update(why="copy-refused", copy_error=str(ex_)[:300])
        return out()
    if not RV.copy_check(b3, cp, L):
        g["why"] = "copy-check"
        return out()
    g["ran"] = True
    # KEEP (PCBR_S3R_RSV_KEEP=1, 12-06): the listed nets keep their copper (in --pre as F, with PCBR_S3_FIXJOIN=1 so
    # S3 joins their pin groups through it and plans only the open connections the regions were drawn for); off: their
    # free copper is taken out and the nets are planned again (as before)
    keep = os.environ.get("PCBR_S3R_RSV_KEEP", "").strip() == "1" and not force_rip
    g["keep"] = keep
    base_t = list(cur["tracks"]) if keep else frozen(cur["tracks"], qs)
    base_v = list(cur["vias"]) if keep else frozen(cur["vias"], qs)
    pre = [as_fixed(x) for x in base_t], [as_fixed(x) for x in base_v]
    pre_k = os.path.join(d, "pre_rsv%s.routes" % sfx)
    _write_routes(pre_k, {"stage": "pre", "tracks": pre[0], "vias": pre[1], "open": [], "stats": {}},
                  pcbr_io.fnv1a64_file(cp).lower(), lopen)
    only_k = os.path.join(d, "only_rsv%s.txt" % sfx)
    with open(only_k, "w", encoding="ascii", newline="\n") as f:
        for n in q:
            for ln in (olines[n] if olines is not None else ["ONLY %d %s" % (n, " ".join(str(p) for p in bpads[n]))]):
                f.write(ln + "\n")
    out_k = os.path.join(d, "detail_rsv%s.routes" % sfx)
    cmd = [pcbr, "detail", cp, out_k, "--threads", str(threads), "--time-limit", str(tl), "--pre", pre_k]
    env = {k: v for k, v in env1.items() if k not in RV.DROP_ENV}
    g["env_dropped"] = sorted(k for k in env1 if k in RV.DROP_ENV)
    env.update(PCBR_ONLY=only_k, PCBR_OPEN_ALL="1", PCBR_NEGFRAC=S3R_NEGFRAC,
               PCBR_BACKSTOP="%.3f" % max(1.0, S3R_BACKSTOP * room / tl), PCBR_BIG=RV.BIG)
    if keep:
        env["PCBR_S3_FIXJOIN"] = "1"
    rc, _, err, dt = run_router(cmd, room, env, log, wd)
    ws, bs, st = None, backstop, {}
    if os.path.exists(out_k):
        for key, x in stat_lines(out_k):
            if key == "seconds_work":
                ws = float(x)
            elif key == "backstop" and x.strip() not in ("", "0"):
                bs = 1
            if key in RV.STAT_KEYS:
                st[key] = x.strip()
    if err == "timeout":
        bs = 1
    g.update(rc=rc, wall_s=round(dt, 1), work_s=ws, stats=st)
    why, r, oca, completed, before, after = judge(out_k, q, len(pre[0]) + len(pre[1]), oc, rc, err, [],
                                                  records_ok=RSV_RECORDS_OK)
    g.update(completed=completed, oc_after=after)
    new_t, new_v = [], []
    if r is not None:
        new_t = [x for x in r["tracks"] if not _flagged(x)]
        new_v = [x for x in r["vias"] if not _flagged(x)]
        on = [x for x in new_t if x["layer"] == L]
        still = {n for n, _ in r["open"]}
        g.update(tracks_on_layer=len(on), nets_on_layer=len({x["net"] for x in on}),
                 completed_on_layer=len({x["net"] for x in on if x["net"] not in still}))
    # ---- the rule's limits, then the pour guard
    if why is None and sorted(RV.lopen_of(out_k)) != sorted(lopen):
        why = "lopen-changed"   # the round's openings must be the ones the pre file logged
    if why is None and (Counter(item_key(x) for x in r["tracks"] + r["vias"] if _flagged(x))
                        != Counter(item_key(x) for x in pre[0] + pre[1])):
        why = "frozen-changed"
    fro = (base_t, base_v)
    old = (([], []) if keep else ([x for x in cur["tracks"] if x["net"] in qs and not _flagged(x)],
                                  [x for x in cur["vias"] if x["net"] in qs and not _flagged(x)]))

    def limits(nt, nv):
        """The rule's limits, then the pour guard, on the round's new items nt / nv -> (why or None, the offending
        nets (None: not known per net), record fields)."""
        f = {"outside_region": sum(1 for x in nt if x["layer"] == L and not RV.inside_any(regs, x["a"], x["b"]))}
        if f["outside_region"]:
            return "outside-region", {x["net"] for x in nt if x["layer"] == L and not RV.inside_any(regs, x["a"], x["b"])}, f
        if prot:
            f["protect_on_layer"] = sum(1 for x in nt if x["layer"] == L and x["net"] in prot)
            if f["protect_on_layer"]:
                return "protect", {x["net"] for x in nt if x["layer"] == L and x["net"] in prot}, f
        if not whole:
            ch = RV.chains_on(nt, L)
            ov = sorted(n for n, c in ch.items() if c > oc.get(n, 0))
            f.update(chains=sum(ch.values()), cap=sum(oc.get(n, 0) for n in q), cap_over=len(ov))
            if ov:
                return "cap", set(ov), f
        try:
            import s3_rsv_guard
            f["pour"] = s3_rsv_guard.guard(board, L, fro, old, (nt, nv))
            if not f["pour"]["ok"]:
                return "pour-cut", None, f
        except Exception as ex_:  # noqa: BLE001  (no verdict from the guard: the round is not taken)
            if type(ex_).__name__ == "LeakError":
                raise
            f["pour"] = {"ok": False, "error": ("%s: %s" % (type(ex_).__name__, ex_))[:300]}
            return "pour-error", None, f
        return None, None, f
    over, offend, dropped_k = [], None, set()
    if why is None:
        why, offend, f0 = limits(new_t, new_v)
        g.update(f0)
        over = sorted(offend) if why == "cap" else []
    if why in ("outside-region", "protect", "cap", "pour-cut") and keep:
        # SALVAGE (KEEP, 12-06): the round only added copper, so a net that breaks a limit loses its additions (it
        # stays as it was) and the rest is tested again; pour-cut nets are found one by one (each net's additions
        # alone through the guard). At most 3 steps; then the gain over the kept nets decides.
        import s3_rsv_guard
        sv = {"from": why, "steps": 0, "guard_calls": 0}
        nt, nv, w, off = new_t, new_v, why, offend
        while w is not None and sv["steps"] < 3:
            sv["steps"] += 1
            if off is None and w == "pour-cut":
                off = set()
                for n in sorted({x["net"] for x in nt + nv}):
                    sv["guard_calls"] += 1
                    rn = s3_rsv_guard.guard(board, L, fro, old, ([x for x in nt if x["net"] == n],
                                                                 [x for x in nv if x["net"] == n]))
                    if not rn["ok"]:
                        off.add(n)
            if not off:
                break
            dropped_k |= set(off)
            nt = [x for x in nt if x["net"] not in dropped_k]
            nv = [x for x in nv if x["net"] not in dropped_k]
            w, off, f = limits(nt, nv)
            g.update(f)
        sv["dropped"] = sorted(dropped_k)
        sv["end"] = w
        g["salvage"] = sv
        if w is None:
            kq = [n for n in q if n not in dropped_k]
            still = {n for n, _ in r["open"]}
            comp = sum(1 for n in kq if n not in still)
            aft = sum(oca.get(n, 0) for n in kq) + sum(oc.get(n, 0) for n in dropped_k)
            g.update(completed=comp, oc_after=aft)
            if comp >= 1 and aft < before:
                why, new_t, new_v = None, nt, nv
            else:
                why = "no-gain"
        else:
            why = w
    g["why"] = why
    if why:
        bad = set()
        if why == "cap":
            bad = set(over)
        elif why == "outside-region":
            bad = {x["net"] for x in new_t if x["layer"] == L and not RV.inside_any(regs, x["a"], x["b"])}
        if keep and not force_rip and os.environ.get("PCBR_S3R_RSV_FALLBACK", "").strip() == "1":
            # FALLBACK (12-06): KEEP's round not taken -> the round as without KEEP (its copper out, planned again,
            # with its RETRY); the KEEP round's record as "keep_first", the seconds both
            g["seconds"] = round(time.time() - t_rv, 3)
            kf = {k: g.get(k) for k in ("why", "q", "oc_before", "oc_after", "completed", "chains", "cap_over",
                                         "outside_region", "salvage", "wall_s", "seconds")}
            g2, cur2, work2, bs2 = reserve_round(wd, d, pcbr, threads, b3, env1, cur, oc, olines, npads, bpads, kinds,
                                                 r1_stats, accepted, work + (ws or 0.0), bs, real_hash, wall_1, tl_1,
                                                 t_start, t_board, t0, ht_timeout, run_router, gb_room, log,
                                                 force_rip=True, skip_layers=skip_layers, plane_k=plane_k)
            g2["keep_first"] = kf
            g2["seconds"] = round(time.time() - t_rv, 3)
            return g2, cur2, work2, bs2
        if not keep and not drop and bad and len(bad) < len(q):   # RETRY: once, without the nets that broke the limit
            g["seconds"] = round(time.time() - t_rv, 3)
            first = {k: g.get(k) for k in ("why", "q", "oc_before", "oc_after", "completed", "chains", "cap_over",
                                            "outside_region", "wall_s", "seconds")}
            g2, cur2, work2, bs2 = reserve_round(wd, d, pcbr, threads, b3, env1, cur, oc, olines, npads, bpads, kinds,
                                                 r1_stats, accepted, work + (ws or 0.0), bs, real_hash, wall_1, tl_1,
                                                 t_start, t_board, t0, ht_timeout, run_router, gb_room, log, drop=bad,
                                                 force_rip=force_rip, skip_layers=skip_layers, plane_k=plane_k)
            g2["first"] = first
            g2["seconds"] = round(time.time() - t_rv, 3)
            return g2, cur2, work2, bs2
        return out(cur, work + (ws or 0.0), bs)
    # ---- compose: the frozen items as they are in cur, the round's own items, OPEN lines merged (as a round)
    tracks = base_t + new_t
    vias = base_v + new_v
    qk = qs - dropped_k   # SALVAGE: a dropped net keeps its OPEN record and count as before
    opens = sorted([o for o in cur["open"] if o[0] not in qk] + [o for o in r["open"] if o[0] in qk], key=lambda o: o[0])
    for n in q:
        if n in dropped_k:
            continue
        oc.pop(n, None)
        if oca.get(n):
            oc[n] = oca[n]
    work += ws or 0.0
    lo = list(cur.get("lopen") or [])
    lo += [x for x in lopen if x not in lo]
    rsv_stats = [("s3r_reserve", str(L))]
    stats = _StatLines(r1_stats)
    stats += ([("s3r_rounds", str(accepted))] + rsv_stats
              + [("s3r_nets_open", str(len(opens))), ("s3r_open_connections", str(sum(oc.values()))),
                 ("s3r_seconds_work", "%.3f" % work), ("s3r_backstop", str(bs))])
    keep1 = os.path.join(d, "detail_r1.routes")
    if not os.path.exists(keep1):
        shutil.copyfile(det, keep1)
    _write_routes(det, {"stage": cur.get("stage") or "detail", "tracks": tracks, "vias": vias, "open": opens,
                        "stats": stats}, real_hash, lo)   # a .tmp, then os.replace
    g.update(accepted=True, lopen=len(lopen), open_after=len(opens), oc_board_after=sum(oc.values()))
    return out({"stage": cur.get("stage"), "tracks": tracks, "vias": vias, "open": opens, "lopen": lo,
                "rsv_stats": rsv_stats}, work, bs)


def run(wd, pcbr, threads, b3, board_file, s3_argv, env1, tier, ok, s1e_errs, vcap, wall_1, tl_1, t_start, t_board,
        ht_timeout, run_router, s3_source, log, giveback=False, until=False, until_spn=None, reserve=False, unwall=False):
    """The S3r block. b3: the board file round 1 read (S1e's copy, or board_file); s3_argv / env1: round 1's --pre
    argv and full environment; wall_1 / tl_1: round 1's wall seconds and --time-limit; t_start: time.time() at the top of
    _run_board; t_board: the board's wall seconds so far; ht_timeout: pipeline.HT_TIMEOUT; run_router(cmd, timeout,
    env, log, wd) and s3_source(out, b3, real) are pipeline's helpers (a restore error is appended to s1e_errs; it is
    taken off that list here and rejects the round). giveback (PCBR_S3R_GIVEBACK=1): GIVEBACK's round after the rounds
    (giveback_round), its record as rec["giveback"]. until (PCBR_S3R_UNTIL=1, design\\H_S3RUNTIL_DESIGN_20261121.md
    part A): rounds k = 2 .. S3RU_MAX_K; from k = 3 on an accepted round that completed fewer than max(S3RU_C_ABS,
    S3RU_C_REL x planned) nets ends the rounds (low-gain); no round k >= 4 on a residue under S3RU_MIN_RES; a round k >= 4
    with GIVEBACK on also leaves GIVEBACK's room (gb_room_s); until_spn (PCBR_S3R_UNTIL_SPN): rounds k >= 4 get
    min(S3R_TL, max(S3R_TL_MIN, until_spn x residue)). Record: until, stop_why, rounds_run; per round planned. Off: none
    of it. reserve (PCBR_S3R_RESERVE=1): RESERVE's entry after the rounds and before GIVEBACK (reserve_round), its record
    as rec["reserve"]. Off: none of it, s3_reserve / s3_rsv_guard are never imported. unwall (PCBR_S3R_UNWALL=1): UNWALL's
    rounds after GIVEBACK (unwall_rounds), its record as rec["unwall"]; GIVEBACK's swaps, when its round is accepted,
    carried into UNWALL's lines. Off: none of it.
    -> the S3r record: ok, s, ran, why, rounds, open_r1, open_after, accepted (+ reserve, + giveback, + unwall)."""
    t0 = time.time()
    det = os.path.join(wd, "detail.routes")
    rec = {"ok": True, "ran": False}
    if until:
        rec["until"] = True
    why = skip_reason(det, tier, ok, s1e_errs, vcap)
    if why:
        rec.update(why=why, s=time.time() - t0)
        if until:
            rec.update(rounds_run=0, stop_why="skip")
        if reserve:
            rec["reserve"] = {"ran": False, "accepted": False, "why": "s3r-skip"}
        if giveback:
            rec["giveback"] = {"ran": False, "accepted": False, "why": "s3r-skip"}
        if unwall:
            rec["unwall"] = {"why": "s3r-skip", "rounds": [], "accepted": 0}
        return rec
    rec["ran"] = True
    d = os.path.join(wd, S3R_DIR)
    try:
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)
        cur = pcbr_io.read_routes(det)
        r1_stats = stat_lines(det)
        oc = open_conn_all(det)
        kinds, bpads = scan_board(b3)
        only1 = env1.get("PCBR_ONLY")
        olines, opads = only_lines(only1) if only1 else ({}, {})
        npads = {n: len(v) for n, v in (opads if only1 else bpads).items()}
        pre1 = s3_argv[s3_argv.index("--pre") + 1] if "--pre" in s3_argv else None
        src_pre = (_source_of(pre1) if pre1 else None) or pcbr_io.fnv1a64_file(b3).lower()
        real_hash = pcbr_io.fnv1a64_file(board_file).lower()
        rec["open_r1"] = len(cur["open"])
        rounds, accepted, work, backstop = [], 0, 0.0, 0
        rec.update(rounds=rounds, why=None)
        ceiling = False
        for k in range(2, (S3RU_MAX_K + 1) if until else (2 + S3R_ROUNDS)):
            e = {"k": k}
            rounds.append(e)
            res, big = select_residue(cur["open"], oc, kinds, npads, set(olines) if only1 else None)
            e.update(residue=len(res), skipped_big=big)
            if len(res) < 3 or (until and k >= 4 and len(res) < S3RU_MIN_RES):
                e.update(accepted=False, why="few")
                break
            tl = round_tl(len(res))
            if until and k >= 4 and until_spn:
                tl = min(S3R_TL, max(S3R_TL_MIN, until_spn * len(res)))
            now = time.time()
            elapsed = max(now - t_start, t_board + (now - t0))
            avail = ht_timeout - S3R_RESERVE - elapsed
            est = S3R_EST * wall_1 * tl / tl_1
            e.update(tl=tl, avail_s=round(avail, 1), est_s=round(est, 1))
            room = avail
            if until and k >= 4 and giveback:   # UNTIL: a round k >= 4 leaves GIVEBACK's room (its limit's upper bound)
                n_gb = len({n for n, _ in cur["open"] if kinds.get(n) != "Z" and (not only1 or n in olines)})
                gb_room = max(S3R_MIN_AVAIL, S3R_EST * wall_1 * round_tl(n_gb) / tl_1) if n_gb else 0.0
                room = avail - gb_room
                e["gb_room_s"] = round(gb_room, 1)
            if room < max(S3R_MIN_AVAIL, est):
                e.update(accepted=False, why="no-room")
                break
            rs = set(res)
            pre = [as_fixed(x) for x in frozen(cur["tracks"], rs)], [as_fixed(x) for x in frozen(cur["vias"], rs)]
            pre_k = os.path.join(d, "pre_r%d.routes" % k)
            pcbr_io.write_routes(pre_k, {"stage": "pre", "tracks": pre[0], "vias": pre[1], "open": [], "stats": {}}, src_pre)
            only_k = os.path.join(d, "only_r%d.txt" % k)
            with open(only_k, "w", encoding="ascii", newline="\n") as f:
                for n in res:
                    for ln in (olines.get(n) if only1 else ["ONLY %d %s" % (n, " ".join(str(p) for p in bpads[n]))]):
                        f.write(ln + "\n")
            out_k = os.path.join(d, "detail_r%d.routes" % k)
            cmd = [pcbr, "detail", b3, out_k, "--threads", str(threads), "--time-limit", str(tl), "--pre", pre_k]
            env = dict(env1, PCBR_ONLY=only_k, PCBR_OPEN_ALL="1", PCBR_NEGFRAC=S3R_NEGFRAC,
                       PCBR_BACKSTOP="%.3f" % max(1.0, S3R_BACKSTOP * room / tl))
            rc, _, err, dt = run_router(cmd, room, env, log, wd)
            n0 = len(s1e_errs)
            s3_source(out_k, b3, board_file)
            restore_err = s1e_errs[n0:]
            del s1e_errs[n0:]
            ws = None
            if os.path.exists(out_k):
                for key, x in stat_lines(out_k):
                    if key == "seconds_work":
                        ws = float(x)
                    elif key == "backstop" and x.strip() not in ("", "0"):
                        backstop = 1
            if err == "timeout":
                backstop = 1
            work += ws or 0.0
            e.update(rc=rc, wall_s=round(dt, 1), work_s=ws)
            why, r, oca, completed, before, after = judge(out_k, res, len(pre[0]) + len(pre[1]), oc, rc, err, restore_err)
            e.update(completed=completed, oc_before=before, oc_after=after, accepted=why is None, why=why)
            if until and r is not None:   # the nets the round planned: the residue less the nets it left `open`
                e["planned"] = len(res) - sum(1 for n, w in r["open"] if n in rs and w in ("open", ""))
            if restore_err:
                e["restore_error"] = restore_err[0]
            if why:
                break
            # ---- compose: the frozen items as they are in cur, the round's own items, OPEN lines merged
            tracks = frozen(cur["tracks"], rs) + [x for x in r["tracks"] if "F" not in (x.get("flags") or "")]
            vias = frozen(cur["vias"], rs) + [x for x in r["vias"] if "F" not in (x.get("flags") or "")]
            opens = sorted([o for o in cur["open"] if o[0] not in rs] + [o for o in r["open"] if o[0] in rs],
                           key=lambda o: o[0])
            for n in res:
                oc.pop(n, None)
                if oca.get(n):
                    oc[n] = oca[n]
            accepted += 1
            stats = _StatLines(r1_stats)
            stats += [("s3r_rounds", str(accepted)), ("s3r_nets_open", str(len(opens))),
                      ("s3r_open_connections", str(sum(oc.values()))), ("s3r_seconds_work", "%.3f" % work),
                      ("s3r_backstop", str(backstop))]
            keep1 = os.path.join(d, "detail_r1.routes")
            if not os.path.exists(keep1):
                shutil.copyfile(det, keep1)
            pcbr_io.write_routes(det, {"stage": cur.get("stage") or "detail", "tracks": tracks, "vias": vias,
                                       "open": opens, "stats": stats}, real_hash)   # a .tmp, then os.replace
            cur = {"stage": cur.get("stage"), "tracks": tracks, "vias": vias, "open": opens}
            if completed < max(3, 0.01 * len(res)):
                e["why"] = "small-gain"
                break
            if until and k >= 3 and completed < max(S3RU_C_ABS, S3RU_C_REL * e["planned"]):
                e["why"] = "low-gain"
                break
        else:
            ceiling = bool(until)
        rec.update(accepted=accepted, why=next((x.get("why") for x in reversed(rounds) if x.get("why")), None),
                   open_after=len(cur["open"]), backstop=backstop)
        if until:
            rec.update(rounds_run=sum(1 for x in rounds if "rc" in x),
                       stop_why="ceiling" if ceiling else "time" if rounds[-1].get("why") == "no-room" else "no-gain")
        if reserve:
            try:
                gb_room = _gb_room(wd, b3, board_file, cur, olines if only1 else None, kinds, wall_1, tl_1) if giveback else 0.0
                rv, cur, work, backstop = reserve_round(
                    wd, d, pcbr, threads, b3, env1, cur, oc, olines if only1 else None, npads, bpads, kinds, r1_stats,
                    accepted, work, backstop, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout, run_router,
                    gb_room, log)
                # PLANES (PCBR_S3R_RSV_PLANES=n >= 2, 12-06): after the first plane's round, the next reserve planes in
                # the 1.4 order, one round each on what is open then (rec reserve.next; its seconds join reserve's,
                # so the credit and its 300 s cap cover all planes)
                try:
                    n_pl = int(os.environ.get("PCBR_S3R_RSV_PLANES", "1").strip() or "1")
                except ValueError:
                    n_pl = 1
                tried_l = [rv.get("layer")] if rv.get("layer") is not None else []
                k_pl = 2
                while k_pl <= n_pl and rv.get("ran") and tried_l:
                    rv_k, cur, work, backstop = reserve_round(
                        wd, d, pcbr, threads, b3, env1, cur, oc, olines if only1 else None, npads, bpads, kinds,
                        r1_stats, accepted, work, backstop, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout,
                        run_router, gb_room, log, skip_layers=tuple(tried_l), plane_k=k_pl)
                    rv.setdefault("next", []).append(rv_k)
                    rv["seconds"] = round(float(rv.get("seconds") or 0.0) + float(rv_k.get("seconds") or 0.0), 3)
                    rv["accepted_any"] = bool(rv.get("accepted_any") or rv.get("accepted") or rv_k.get("accepted"))
                    if rv_k.get("layer") is None:
                        break
                    tried_l.append(rv_k["layer"])
                    k_pl += 1
            except Exception as ex:  # noqa: BLE001  (a bug here leaves detail.routes as the rounds left it)
                if type(ex).__name__ == "LeakError":
                    raise
                rv = {"ran": False, "accepted": False, "why": "error", "error": ("%s: %s" % (type(ex).__name__, ex))[:300]}
            rec["reserve"] = rv
            rec.update(open_after=len(cur["open"]), backstop=backstop)
        gb_sw = ()
        if giveback and unwall:   # UNWALL: GIVEBACK's swaps (the plan its round is about to make, on the same state)
            try:
                pg = gb_plan(wd, b3, board_file, cur, olines if only1 else None, kinds)
                gb_sw = () if pg["why"] else tuple(pg["swaps"])
            except Exception as ex:  # noqa: BLE001
                if type(ex).__name__ == "LeakError":
                    raise
        if giveback:
            try:
                gb, cur, work, backstop = giveback_round(
                    wd, d, pcbr, threads, b3, board_file, env1, cur, oc, olines if only1 else None, kinds, r1_stats,
                    accepted, work, backstop, src_pre, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout,
                    run_router, s3_source, s1e_errs, log)
            except Exception as ex:  # noqa: BLE001  (a bug here leaves detail.routes as the rounds left it)
                if type(ex).__name__ == "LeakError":
                    raise
                gb = {"ran": False, "accepted": False, "why": "error", "error": ("%s: %s" % (type(ex).__name__, ex))[:300]}
            rec["giveback"] = gb
            rec.update(open_after=len(cur["open"]), backstop=backstop)
        if unwall:
            try:
                sw = gb_sw if giveback and (rec.get("giveback") or {}).get("accepted") else ()
                st_pre = (list(r1_stats) + [("s3r_rounds", str(accepted))]
                          + ([("s3r_giveback", str(len(sw)))] if sw else []) + list(cur.get("rsv_stats") or []))
                uw, cur, work, backstop = unwall_rounds(
                    wd, d, pcbr, threads, b3, board_file, env1, cur, oc, olines if only1 else None, kinds, r1_stats,
                    st_pre, sw, work, backstop, src_pre, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout,
                    run_router, s3_source, s1e_errs, log)
            except Exception as ex:  # noqa: BLE001  (a bug here leaves detail.routes as the rounds left it)
                if type(ex).__name__ == "LeakError":
                    raise
                uw = {"why": "error", "rounds": [], "accepted": 0, "error": ("%s: %s" % (type(ex).__name__, ex))[:300]}
            rec["unwall"] = uw
            rec.update(open_after=len(cur["open"]), backstop=backstop)
        rn_k = rn_rounds_env()
        if rn_k > 0:   # RIPNEAR (PCBR_S3R_RIPNEAR=<rounds>): the last entry; off: never read or run
            try:
                rn, cur, work, backstop = ripnear_rounds(
                    wd, d, pcbr, threads, b3, board_file, env1, cur, oc, olines if only1 else None, kinds, r1_stats,
                    rn_k, work, backstop, src_pre, real_hash, wall_1, tl_1, t_start, t_board, t0, ht_timeout,
                    run_router, s3_source, s1e_errs, log)
            except Exception as ex:  # noqa: BLE001  (a bug here leaves detail.routes as the rounds left it)
                if type(ex).__name__ == "LeakError":
                    raise
                rn = {"why": "error", "rounds": [], "accepted": 0, "error": ("%s: %s" % (type(ex).__name__, ex))[:300]}
            rec["ripnear"] = rn
            rec.update(open_after=len(cur["open"]), backstop=backstop)
    except Exception as ex:  # noqa: BLE001  (a bug here must not fail the board; detail.routes is only os.replace'd)
        if type(ex).__name__ == "LeakError":
            raise
        rec.update(ok=False, error=("%s: %s" % (type(ex).__name__, ex))[:300])
    rec["s"] = time.time() - t0
    return rec
