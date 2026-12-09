"""TUNELAST (rung 5, PCBR_S5T=1, off by default): after S5 and before the S6 sign-off, the unchanged tuner (`pcbr tune
tune`, rs\\src\\tune.rs) adds serpentines to the board's own finished member tracks toward each length group's own
longest member, at spec tolerances; its file replaces opt.routes only under the keep rule. Design:
design\\NEXT_RUNGS_PAIRS_TUNE_FABLE.md §4 (and §3.0 for the rule input), the director's rulings of 11-18 14:3x (RA, RD,
RE). Build log: design\\TUNELAST_BUILD_LOG.md.

Called by pipeline.run_board only when PCBR_S5T is "1" (stripped); unset or any other value: this module is not imported.

- Stage key: PCBR_C4SPEC_DIR = a spec pack of py\\c4spec.py. The stage reads only <key>\\<slug>\\spec_groups.json (its
  sha256 goes to the record; the gate compares it with the pack's manifest). It never opens report.json, hard.kicad_dru,
  tune_prep.py or groups_first.py.
- Trigger: the switch, the key, the board in the hard tier (PCBR_TIER_HARD=1's "hard"), and a spec file naming at least one
  length group. Otherwise the record says why and nothing is run or written.
- Groups file (own mode, tune_prep.py --own's format): RULE <k> S HT_<id> - <spec tol nm> * <from|-> <to|-> <n> <nids> per
  group and fromTo term, GROUP <k> <id> <kind> <tol nm> <n> <nids>, NETP <nid> -1 -1 -1 <pad_mst>, no DIE lines, no
  patterns file.
- Run: `pcbr tune tune board opt.routes groups.txt tuned.routes --report tune.txt --time-limit 120` through the pipeline's
  runner (leak guard, log), with PCBR_HUMAN_REF and PCBR_TUNE_PAIRS (dev only; look 1 lengthens no pair) removed from its
  environment, and PCBR_C4SPEC_DIR (the tuner does not need it).
- Glue: tuned.routes + the LOPEN, OPEN and STAT records of opt.routes (the tuner drops them; sign-off reads STAT, the
  checker reads LOPEN), with meander copper (flag M) re-flagged F so the S6 repair loop's `pcbr opt` leaves it alone ->
  opt_s5t.routes.
- Members: every net of a pair group or an intra-pair skew group of the spec file is left out (§4.2: no pair is lengthened
  at look 1), with or without DIFFPAIR records; T comes from the remaining members, and the record says so.
- Keep rule: opt_s5t.routes replaces opt.routes only if `pcbr check` finds no violation on it that opt.routes did not have
  (keyed by geometry, a piece on its base track's line keyed as the base track, compared as multisets: no key more often
  than before) and every connection of opt.routes is still there (the tuner only replaces tracks: the two ends of every
  removed track must be joined by the new copper of its net; the vias must be unchanged). The S5 file stays as
  opt_s5pre.routes. Any error other than a refused path: not kept, S5's file stays.
- Clock: `limit_bit` when a TUNE status is `time` or the tuner ran >= 120 s; our wall kills (tuner, checks) are counted;
  `clock` / `time_cuts` say whether any time cut shaped the run.
- Resume: the stage tunes only S5's own output, by the sha1 S5 records with the switch on; a resumed stage never runs again
  on another file (S6's repair included).
- Path guard (RA (c), 14:4x): every file the stage opens and every path it hands the tuner or the checker passes guard():
  none may lie under a folder named `constraints` (the judge pack's constraint folders: check.kicad_pcb, check_drc.json,
  probe_drc.json, report.json, hard.kicad_dru, nets.json), under a `judge` or `<name>.judge` folder (the pipeline's judge
  side), or in the K9 judge pack; the path as given and its real path. A refused path makes the stage fail (record `refused`; the pipeline ends the board with that error).
"""
import hashlib
import json
import math
import os
import re
import shutil
import time

SWITCH = "PCBR_S5T"
KEY = "PCBR_C4SPEC_DIR"
TIME_LIMIT_S = 120.0     # pcbr tune --time-limit (§4.2); the tuner tests it before each net
TUNE_WALL_S = 300.0      # our wall kill of the tune run: 2 x the limit + 60 s (one net can run past the limit)
CHECK_WALL_S = 300.0     # our wall kill of each pcbr check run
ENV_DROP = ("PCBR_HUMAN_REF", "PCBR_TUNE_PAIRS", KEY)
COPY_RECORDS = ("LOPEN", "OPEN", "STAT")
PRE, GROUPS, TUNED, REPORT, GLUED = "opt_s5pre.routes", "s5t_groups.txt", "tuned.routes", "tune.txt", "opt_s5t.routes"
CHECK_PRE, CHECK_NEW = "s5t_check_pre.txt", "s5t_check_new.txt"


def on():
    return os.environ.get(SWITCH, "").strip() == "1"


# ------------------------------------------------------------------ path guard (RA (c))
class Refused(Exception):
    pass


FORBIDDEN_PARTS = ("constraints", "judge")
FORBIDDEN_SUFFIX = ".judge"   # the pipeline's own judge side of a work dir not under `boards` (ingest.judge_dir_for)


def _k9_root():
    try:
        import ingest
        return ingest.K9_ROOT
    except Exception:  # noqa: BLE001
        return None


def guard(path):
    """`path` back, or Refused when it lies under a `constraints` or `judge` folder, a `<name>.judge` folder, or in the K9
    judge pack (the path as given and its real path: junctions resolved)."""
    k9 = _k9_root()
    for ap in {os.path.abspath(str(path)), os.path.realpath(str(path))}:
        parts = [x.lower() for x in re.split(r"[\\/]+", ap) if x]
        for bad in FORBIDDEN_PARTS:
            if bad in parts:
                raise Refused("%s lies under a %s folder" % (ap, bad))
        if any(x.endswith(FORBIDDEN_SUFFIX) for x in parts):
            raise Refused("%s lies under a %s folder" % (ap, FORBIDDEN_SUFFIX))
        if k9:
            for kk in {os.path.abspath(k9), os.path.realpath(k9)}:
                a, b = os.path.normcase(ap), os.path.normcase(kk)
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
    """K9 slugs this board may have: the id (H24_tinyfpga-ex -> 24_tinyfpga-ex, as tune_prep.k9_slug), the id itself, and
    the folder of the original board (<K9>\\<slug>\\ref_refill.kicad_pcb)."""
    out = []
    for c in (board_id or "",):
        if c[:1] in "Hh" and c[1:3].isdigit():
            out.append(c[1:])
        out.append(c)
    if orig:
        out.append(os.path.basename(os.path.dirname(os.path.abspath(orig))))
    return [c for i, c in enumerate(out) if c and c not in out[:i]]


def triggers(tier, board_id, orig):
    """-> (go, record). Record: the switch, the key, the spec file read (path, sha256, slug), its length groups, and
    `why` when the stage does not run."""
    rec = {"switch": "1"}
    key = os.environ.get(KEY, "").strip()
    if not key:
        rec["why"] = "no key: %s unset" % KEY
        return False, rec
    rec["key"] = key
    if tier != "hard":
        rec["why"] = "tier %s, not hard" % tier
        return False, rec
    tried = slug_candidates(board_id, orig)
    path = None
    try:
        guard(key)
        for s in tried:
            q = guard(os.path.join(key, s, "spec_groups.json"))
            if os.path.exists(q):
                path, rec["slug"] = q, s
                break
    except Refused as e:
        rec.update(why="refused: %s" % e, refused=True)
        return False, rec
    if path is None:
        rec["why"] = "no spec_groups.json under the key for %s" % "/".join(tried)
        return False, rec
    rec["spec"] = path
    rec["spec_sha256"] = sha_file(path)
    try:
        with open(guard(path), encoding="utf-8") as f:
            spec = json.load(f)
    except (OSError, ValueError) as e:
        rec["why"] = "spec file unreadable: %s" % e
        return False, rec
    lg = [g for g in spec.get("length_groups") or [] if g.get("nets") and g.get("tol_mm") is not None]
    rec["length_groups"] = len(lg)
    if not lg:
        rec["why"] = "no length group in the spec file"
        return False, rec
    return True, rec


# ------------------------------------------------------------------ board and routes files
def read_board_light(board_file):
    """board.pcbr: name, net ids by name, pad positions by net, via spans (FORMAT.md 1.1, 1.3, 1.6, 1.7)."""
    import pcbr_io
    name, nid, pads, spans = "", {}, {}, {}
    with open(guard(board_file), encoding="ascii", errors="replace") as f:
        for line in f:
            c = line[:4]
            if c == "PAD ":
                t = line.split()
                if len(t) >= 7 and t[4] != "0":
                    pads.setdefault(int(t[4]), []).append((int(t[5]), int(t[6])))
            elif c == "NET ":
                t = line.split()
                if len(t) >= 3:
                    nid.setdefault(pcbr_io.dec(t[2]), int(t[1]))
            elif c == "SPAN":
                t = line.split()
                if len(t) >= 4 and t[0] == "SPAN":
                    spans[int(t[1])] = (int(t[2]), int(t[3]))
            elif c == "BOAR" and line.startswith("BOARD "):
                name = line.split()[1] if len(line.split()) > 1 else "%"
    return {"name": name, "nid": nid, "pads": pads, "spans": spans}


def _octi(a, b):
    dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
    return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)


def octi_mst(pts):
    """octilinear MST of the pads (tune_prep.octi_mst, the NETP pad_mst field)"""
    n = len(pts)
    if n < 2:
        return 0.0
    inT, d, tot = [False] * n, [float("inf")] * n, 0.0
    d[0] = 0.0
    for _ in range(n):
        u = min((i for i in range(n) if not inT[i]), key=lambda i: d[i])
        inT[u] = True
        tot += d[u]
        for v in range(n):
            if not inT[v]:
                w = _octi(pts[u], pts[v])
                if w < d[v]:
                    d[v] = w
    return tot


def read_routes_text(path):
    with open(guard(path), encoding="ascii", errors="replace") as f:
        return f.read().split("\n")


def parse_routes(lines):
    """-> tracks [(net, layer, pid, width, flags, ax, ay, bx, by)], vias [(net, sid, x, y, dia, drill, flags)], source"""
    tr, vi, src = [], [], None
    for line in lines:
        t = line.split()
        if not t:
            continue
        if t[0] == "T" and len(t) >= 10:
            tr.append((int(t[1]), int(t[2]), int(t[3]), int(t[4]), t[5], int(t[6]), int(t[7]), int(t[8]), int(t[9])))
        elif t[0] == "V" and len(t) >= 7:
            vi.append((int(t[1]), int(t[2]), int(t[3]), int(t[4]), int(t[5]), int(t[6]), t[7] if len(t) > 7 else "-"))
        elif t[0] == "SOURCE" and len(t) > 1:
            src = t[1]
    return tr, vi, src


def tkey(t):
    """a track's geometry key (flags and pid aside: the glue changes M to F)"""
    a, b = (t[5], t[6]), (t[7], t[8])
    return ("T", t[0], t[1], t[3]) + (a + b if a <= b else b + a)


def vkey(v):
    return ("V",) + tuple(v[:6])


# ------------------------------------------------------------------ the groups file
def pair_net_names(spec):
    """every net of a pair group or an intra-pair skew group of the spec file (§4.2: no pair is lengthened at look 1)"""
    return {n for key in ("pair_groups", "intra_skew_groups") for g in spec.get(key) or [] for p in g.get("pairs") or []
            for n in p}


def net_track_len(tracks):
    """net id -> summed track length (nm) of a routes file's tracks; tracks only (no via height, no die length)"""
    out = {}
    for t in tracks:
        out[t[0]] = out.get(t[0], 0.0) + math.hypot(t[7] - t[5], t[8] - t[6])
    return out


def groups_text(spec, board, source_hash, spec_sha, tracks=None):
    """own mode (TUNE_ROOM_DECISION.md 98-101; tune_prep.py --own's records, values from spec_groups.json). Every net of a
    pair group or an intra-pair skew group is left out of the members (§4.2, check 乙-2), whether or not the board has
    DIFFPAIR records; the group's T then comes from its remaining members (the record says how many were left out and
    whether, by S5's track length, the shortest or the longest member was one of them). A group left with fewer than two
    members is not written."""
    import pcbr_io
    nid = board["nid"]
    lines = ["TUNEGROUPS 1", "SOURCE own", "SPEC c4spec %s" % spec_sha, "BOARD %s %s" % (board["name"] or "%", source_hash or "-")]
    members, info = [], []
    lg = [g for g in spec.get("length_groups") or [] if g.get("nets") and g.get("tol_mm") is not None]
    pnames = pair_net_names(spec)
    tl = net_track_len(tracks or [])
    rules, grps = [], []
    k = -1
    for g in lg:
        tol = int(round(float(g["tol_mm"]) * 1e6))
        ns_all = []
        for nm in g["nets"]:
            if nm in nid and nid[nm] not in ns_all:
                ns_all.append(nid[nm])
        removed = [nm for nm in g["nets"] if nm in pnames and nm in nid]
        ns = [n for n in ns_all if not any(nid.get(nm) == n for nm in removed)]
        missing = [nm for nm in g["nets"] if nm not in nid]
        rinfo = {"pair_nets_removed": len(removed), "pair_nets_removed_names": removed[:8]}
        if removed:
            by = sorted(((tl.get(n, 0.0), n) for n in ns_all), key=lambda x: x[0])
            rset = {nid[nm] for nm in removed}
            rinfo.update(T_from="remaining members (%d pair net(s) left out)" % len(removed),
                         shortest_was_pair_by_track_len=bool(by) and by[0][1] in rset,
                         longest_was_pair_by_track_len=bool(by) and by[-1][1] in rset)
        if len(ns) < 2:
            info.append({"k": None, "id": g["id"], "nets": len(g["nets"]), "members": len(ns), "missing": missing,
                         "tol_mm": g["tol_mm"], "skipped": "fewer than two members after the pair nets were left out", **rinfo})
            continue
        k += 1
        ft = g.get("fromto") or {}
        names = {nid[nm]: nm for nm in g["nets"] if nm in nid}
        terms = {}
        for n in sorted(set(ns)):
            f = ft.get(names[n])
            terms.setdefault((f[0] + "-*", f[1] + "-*") if f else (None, None), []).append(n)
        for (a, b), lst in sorted(terms.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or "")):
            rules.append("RULE %d S %s - %d * %s %s %d %s" % (k, pcbr_io.enc(g.get("rule") or ("HT_" + g["id"])), tol,
                                                         pcbr_io.enc(a) if a else "-", pcbr_io.enc(b) if b else "-", len(lst),
                                                         " ".join(str(n) for n in lst)))
        grps.append("GROUP %d %s %s %d %d %s" % (k, pcbr_io.enc(g["id"]), pcbr_io.enc(g.get("kind") or "-"), tol, len(ns),
                                               " ".join(str(n) for n in ns)))
        for n in ns:
            if n not in members:
                members.append(n)
        info.append({"k": k, "id": g["id"], "nets": len(g["nets"]), "members": len(ns), "missing": missing, "tol_mm": g["tol_mm"],
                     "fromto_terms": sum(1 for x in terms if x[0]), **rinfo})
    lines += rules + grps
    for n in members:
        lines.append("NETP %d -1 -1 -1 %d" % (n, int(round(octi_mst(board["pads"].get(n, []))))))
    lines.append("END")
    return "\n".join(lines) + "\n", info, members


# ------------------------------------------------------------------ the tuner's report
def parse_report(path, info):
    """tune.txt (tune.rs cli "tune"): TUNE, Q and VERDICT lines -> per group T, members short, statuses, added length."""
    tune, q, ver = [], [], {}
    if os.path.exists(guard(path)):
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                t = line.split()
                if not t:
                    continue
                if t[0] == "TUNE" and len(t) >= 4:
                    kv = dict(x.split("=", 1) for x in t[3:] if "=" in x and not x.startswith("q="))
                    tune.append({"net": int(t[1]), "name": t[2], "status": kv.get("status", "?"),
                                 "before": float(kv.get("before", 0) or 0), "after": float(kv.get("after", 0) or 0)})
                elif t[0] == "Q" and len(t) >= 9 and t[1] == "S":
                    q.append({"k": int(t[2]), "net": int(t[4]), "name": t[5], "total": float(t[6]),
                              "max": None if t[8] == "-" else int(t[8])})
                elif t[0] == "VERDICT" and len(t) >= 4 and t[1] == "S":
                    kv = dict(x.split("=", 1) for x in t[4:] if "=" in x)
                    ver[int(t[2])] = {"bad": int(kv.get("bad", 0)), "nets": int(kv.get("nets", 0))}
    status = {}
    for x in tune:
        s = x["status"].split(":")[0]
        status[s] = status.get(s, 0) + 1
    groups, short_total = [], 0
    for g in info:
        if g.get("k") is None:   # not written (fewer than two members after the pair nets were left out)
            groups.append(dict(g, T_mm=None, short=None, measured=0, clean=False))
            continue
        qs = [x for x in q if x["k"] == g["k"]]
        rec = dict(g)
        if qs:
            T = max(x["total"] for x in qs)
            tol = qs[0]["max"] or 0
            # KiCad's skew test: |round(total - T)| > max
            short = sorted([(x["name"], round((T - tol - x["total"]) * 1e-6, 4)) for x in qs if abs(round(x["total"] - T)) > tol],
                           key=lambda s: -s[1])
            low = min(qs, key=lambda x: x["total"])
            rec.update(T_mm=round(T * 1e-6, 4), short=len(short), short_by_mm=short[:24], shortest=low["name"],
                       measured=len(qs), clean=not short and len(qs) == g["members"])
            short_total += len(short)
        else:
            rec.update(T_mm=None, short=None, measured=0, clean=False)
        if g["k"] in ver:
            rec["verdict_bad"] = ver[g["k"]]["bad"]
        groups.append(rec)
    added = sum(x["after"] - x["before"] for x in tune)
    return {"groups": groups, "members_short": short_total, "status": status, "nets_tuned": len(tune),
            "added_mm": round(added * 1e-6, 3), "groups_clean": sum(1 for g in groups if g.get("clean"))}


# ------------------------------------------------------------------ glue
def glue(pre_lines, tuned_lines):
    """tuned.routes + opt.routes' LOPEN, OPEN, STAT records (in opt's order, before END), M -> F on every track.
    -> (lines, counts)"""
    copied = {k: [l for l in pre_lines if l.split()[:1] == [k]] for k in COPY_RECORDS}
    out, reflag, have = [], 0, set()
    for line in tuned_lines:
        t = line.split()
        if not t:
            continue
        if t[0] == "END":
            continue
        have.add(t[0])
        if t[0] == "T" and len(t) >= 10 and "M" in t[5]:
            f = t[5].replace("M", "")
            if "F" not in f:
                f = f + "F" if f not in ("", "-") else "F"
            t[5] = f
            line = " ".join(t)
            reflag += 1
        out.append(line)
    for k in COPY_RECORDS:
        out += [l.strip() for l in copied[k]]
    out.append("END")
    other = sorted({l.split()[0] for l in pre_lines if l.split()} - have - set(COPY_RECORDS) - {"END"})
    return out, {"copied": {k: len(v) for k, v in copied.items()}, "reflagged": reflag, "pre_only_records": other}


# ------------------------------------------------------------------ keep rule
def read_check(path):
    """pcbr check --report: VIOL <rel> <a> <b> <layer> lines; RESULT line"""
    v, res = [], None
    if os.path.exists(guard(path)):
        with open(path, encoding="ascii", errors="replace") as f:
            for line in f:
                t = line.split()
                if t and t[0] == "VIOL" and len(t) >= 5:
                    v.append((t[1], t[2], t[3], t[4]))
                elif t and t[0] == "RESULT":
                    res = line.strip()
    return v, res


def _on_seg(p, a, b):
    """p on the closed segment a-b"""
    cross = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    return cross == 0 and min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def viol_keys(viols, tracks, vias, alias=None):
    """Counter {(rel, item key, item key, layer): count}: T<i> / V<j> labels by geometry (alias: an added track's key ->
    its base's). A multiset (check 甲-2): two on-line pieces of one base track that both keep the base's conflict count
    twice, so the new file must not hold any key more often than the old one."""
    from collections import Counter

    def lab(x):
        if x.startswith("T") and x[1:].isdigit() and int(x[1:]) < len(tracks):
            k = tkey(tracks[int(x[1:])])
            return repr((alias or {}).get(k, k))
        if x.startswith("V") and x[1:].isdigit() and int(x[1:]) < len(vias):
            return repr(vkey(vias[int(x[1:])]))
        return x
    out = Counter()
    for rel, a, b, layer in viols:
        ka, kb = sorted((lab(a), lab(b)))
        out[(rel, ka, kb, layer)] += 1
    return out


def new_viol_items(k_old, k_new):
    """[(key, count over the old count)] for every key the new check holds more often than the old one"""
    return sorted((k, n - k_old.get(k, 0)) for k, n in k_new.items() if n > k_old.get(k, 0))


def diff_copper(pre_t, new_t):
    """removed (pre tracks gone) and added (new tracks) by geometry key, as multisets"""
    from collections import Counter
    cp, cn = Counter(tkey(t) for t in pre_t), Counter(tkey(t) for t in new_t)
    rem = cp - cn
    add = cn - cp
    removed = [t for t in pre_t if rem.get(tkey(t), 0) > 0 and not rem.subtract({tkey(t): 1})]
    added = [t for t in new_t if add.get(tkey(t), 0) > 0 and not add.subtract({tkey(t): 1})]
    return removed, added


def base_alias(removed, added):
    """an added piece on the line of a removed track of its net (same layer, width) is keyed as that track"""
    by = {}
    for r in removed:
        by.setdefault((r[0], r[1], r[3]), []).append(r)
    alias = {}
    for t in added:
        for r in by.get((t[0], t[1], t[3]), []):
            a, b = (r[5], r[6]), (r[7], r[8])
            if _on_seg((t[5], t[6]), a, b) and _on_seg((t[7], t[8]), a, b):
                alias[tkey(t)] = tkey(r)
                break
    return alias


def lost_connections(removed, new_t, new_v, spans):
    """removed tracks whose two ends the new copper of their net does not join (same layer node, exact end points; a
    via joins its span's layers at its centre; FORMAT.md 2's connectivity convention). -> [(net, layer, a, b)]"""
    nets = sorted({r[0] for r in removed})
    lost = []
    for n in nets:
        par = {}

        def find(x):
            while par.setdefault(x, x) != x:
                par[x] = par[par[x]]
                x = par[x]
            return x

        def union(x, y):
            par[find(x)] = find(y)
        for t in new_t:
            if t[0] == n:
                union((t[1], t[5], t[6]), (t[1], t[7], t[8]))
        for v in new_v:
            if v[0] == n and v[1] in spans:
                top, bot = spans[v[1]]
                for l in range(top + 1, bot + 1):
                    union((top, v[2], v[3]), (l, v[2], v[3]))
        for r in removed:
            if r[0] != n:
                continue
            a, b = (r[1], r[5], r[6]), (r[1], r[7], r[8])
            if a not in par or b not in par or find(a) != find(b):
                lost.append((n, r[1], (r[5], r[6]), (r[7], r[8])))
    return lost


# ------------------------------------------------------------------ resume (check 乙-1)
# The stage tunes only S5's own output, known by the sha1 that S5 records when the switch is on (stages.json S5
# `out_sha1`); its signature carries that sha1, not opt.routes' size and time. A resumed stage (same S5 output, same
# inputs) never runs again: whatever opt.routes holds then (the kept file, or S6's repaired copper) is left alone, so S6's
# copper is never tuned and opt_s5pre.routes is never overwritten with it. A stage that must run finds S5's file in
# opt.routes or, by its sha1, in opt_s5pre.routes; if neither holds it, the stage does not run.
def outputs(wd, prev):
    p = lambda n: os.path.join(wd, n)  # noqa: E731
    return [p("opt.routes"), p(PRE), p(REPORT)] + ([p(GLUED)] if (prev or {}).get("kept") else [])


def reapply(wd, prev):
    """A resumed stage whose run was kept: its file back over opt.routes, only when opt.routes is S5's file again (never
    over S6's copper). -> True when copied."""
    if not ((prev or {}).get("kept") and prev.get("s5_sha1")):
        return False
    o = guard(os.path.join(wd, "opt.routes"))
    if not os.path.exists(o) or sha_file(o, "sha1") != prev["s5_sha1"]:
        return False
    shutil.copy2(guard(os.path.join(wd, GLUED)), o)
    return True


def _s5_file(wd, s5sha):
    """Put S5's output in opt.routes: -> (True, restored?) when opt.routes holds it or opt_s5pre.routes does (copied
    back); (False, why) otherwise. Nothing is written in the second case."""
    o, pre = guard(os.path.join(wd, "opt.routes")), guard(os.path.join(wd, PRE))
    if not s5sha:
        return False, "not run: S5's record holds no output sha1 (S5 did not run with the switch on)"
    if os.path.exists(o) and sha_file(o, "sha1") == s5sha:
        return True, False
    if os.path.exists(pre) and sha_file(pre, "sha1") == s5sha:
        shutil.copy2(pre, o)
        return True, True
    return False, "not run: S5's output (sha1 %s) is neither opt.routes nor %s" % (s5sha[:12], PRE)


def _clock(rec):
    """the time cuts of a run (check 甲-1): the tuner's own limit (a `time` status, or the tuner ran >= TIME_LIMIT_S: tune.rs
    skips its later passes on the clock without a status), our wall kill of the tuner, our wall kills of the checks"""
    rec["time_cuts"] = int(bool(rec.get("limit_bit"))) + int(bool(rec.get("wall_kill_tune"))) + int(rec.get("wall_kill_checks") or 0)
    rec["clock"] = rec["time_cuts"] > 0


# ------------------------------------------------------------------ the stage
def run_stage(wd, board_file, pcbr, env, runner, trig, s5sha=None):
    """One run of the stage on S5's output (sha1 `s5sha`, S5's record). runner(cmd, timeout, env) -> (rc, out, err,
    seconds), the pipeline's _run_router; every argv passes guard_argv first. -> record: ok, s (seconds, all of them:
    files, tuner, checks), kept, why, groups, the time cuts, ...; `refused` (ok False) when a path fails the guard: nothing
    is kept then. Any other error gives "not kept" (ok False, `error`): S5's file stays in opt.routes."""
    t0 = time.time()
    rec = dict(trig)
    rec.update(ran=True, kept=False, s5_sha1=s5sha, limit_bit=False, wall_kill_tune=False, wall_kill_checks=0)
    _clock(rec)
    try:
        return _run_stage(wd, board_file, pcbr, env, lambda c, t, e: runner(guard_argv(c), t, e), rec, t0, s5sha)
    except Refused as e:
        # opt.routes is written only as the last step of a kept run, so it still holds S5's file
        rec.update(kept=False, refused=True, ok=False, why="refused: %s" % e, s=time.time() - t0)
        return rec
    except Exception as e:  # noqa: BLE001  (check 丙-9: an error is "not kept", never the board's end)
        if type(e).__name__ == "LeakError":
            raise   # the pipeline's own leak guard (ingest.LeakError): a failure, never "not kept" (Q4; check 丙-b)
        back = False
        try:
            o, pre = guard(os.path.join(wd, "opt.routes")), guard(os.path.join(wd, PRE))
            if s5sha and os.path.exists(pre) and sha_file(pre, "sha1") == s5sha and \
                    (not os.path.exists(o) or sha_file(o, "sha1") != s5sha):
                shutil.copy2(pre, o)
                back = True
        except Exception:  # noqa: BLE001
            pass
        rec.update(kept=False, ok=False, error="%s: %s" % (type(e).__name__, str(e)[:300]), s5_file_restored=back,
                   why="not kept: error %s" % type(e).__name__, s=time.time() - t0)
        _clock(rec)
        return rec


def _run_stage(wd, board_file, pcbr, env, runner, rec, t0, s5sha):
    trig = rec
    p = lambda n: guard(os.path.join(wd, n))  # noqa: E731
    guard(board_file)
    guard(trig["spec"])

    def done(ok, why, ran=True):
        rec["why"] = why
        rec["ok"] = ok
        rec["ran"] = ran
        rec["s"] = time.time() - t0
        _clock(rec)
        return rec
    have, restored = _s5_file(wd, s5sha)
    if not have:
        return done(True, restored, ran=False)
    rec["s5_file_restored"] = restored
    for n in (TUNED, REPORT, GLUED, CHECK_PRE, CHECK_NEW, GROUPS):
        if os.path.exists(p(n)):
            os.remove(p(n))
    if not (os.path.exists(p(PRE)) and sha_file(p(PRE), "sha1") == s5sha):
        shutil.copy2(p("opt.routes"), p(PRE))   # opt.routes is S5's file here (checked above)
    pre_lines = read_routes_text(p(PRE))
    pre_t, pre_v, src = parse_routes(pre_lines)
    board = read_board_light(board_file)
    with open(guard(trig["spec"]), encoding="utf-8") as f:
        spec = json.load(f)
    text, info, members = groups_text(spec, board, src, trig["spec_sha256"], pre_t)
    rec.update(members=len(members), missing_nets=sum(len(g["missing"]) for g in info),
               pair_nets_removed=sum(g.get("pair_nets_removed", 0) for g in info),
               groups_skipped=sum(1 for g in info if g.get("k") is None))
    if not any(g.get("k") is not None for g in info):
        rec.update(groups=info)
        return done(True, "not run: no length group has two or more members once the pair nets are left out", ran=False)
    with open(p(GROUPS), "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    env_t = dict(env)
    rec["env_dropped"] = sorted(k for k in ENV_DROP if k in env_t)
    for k in ENV_DROP:
        env_t.pop(k, None)
    cmd = [pcbr, "tune", "tune", board_file, p("opt.routes"), p(GROUPS), p(TUNED), "--report", p(REPORT),
           "--time-limit", "%g" % TIME_LIMIT_S]
    rc, out, err, dt = runner(cmd, TUNE_WALL_S, env_t)
    res = next((l for l in (out or "").splitlines() if l.startswith("RESULT")), "")
    m = re.search(r"\bseconds=([0-9.]+)", res)
    rep_s = float(m.group(1)) if m else None
    rec.update(tune_rc=rc, tune_s=round(dt, 3), tune_result=res, tune_seconds_reported=rep_s)
    rep = parse_report(p(REPORT), info)
    rec.update(rep)
    rec["wall_kill_tune"] = err == "timeout"
    # check 甲-1: tune.rs marks `time` only in its first pass and skips the later passes on the clock silently, so any
    # run that reached the limit is a clock-made run
    rec["limit_bit"] = bool(rep["status"].get("time")) or max(dt or 0.0, rep_s or 0.0) >= TIME_LIMIT_S or rec["wall_kill_tune"]
    if rec["wall_kill_tune"]:
        return done(True, "not kept: tuner killed at %.0f s (wall)" % TUNE_WALL_S)
    if rc not in (0, 1) or not os.path.exists(p(TUNED)):
        return done(False, "tuner rc=%s: %s" % (rc, (err or "")[-300:]))
    new_lines, gc = glue(pre_lines, read_routes_text(p(TUNED)))
    rec.update(glue=gc)
    with open(p(GLUED), "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(new_lines) + "\n")
    new_t, new_v, _ = parse_routes(new_lines)
    removed, added = diff_copper(pre_t, new_t)
    rec.update(tracks_removed=len(removed), tracks_added=len(added))
    if not removed and not added:
        return done(True, "the tuner changed no copper")
    if sorted(vkey(v) for v in pre_v) != sorted(vkey(v) for v in new_v):
        return done(True, "not kept: the vias changed")
    lost = lost_connections(removed, new_t, new_v, board["spans"])
    rec["lost_connections"] = len(lost)
    if lost:
        rec["lost_first"] = [list(map(str, x)) for x in lost[:5]]
        return done(True, "not kept: %d connection(s) lost" % len(lost))
    tc = time.time()
    c1 = runner([pcbr, "check", board_file, p(PRE), "--report", p(CHECK_PRE)], CHECK_WALL_S, env_t)
    c2 = runner([pcbr, "check", board_file, p(GLUED), "--report", p(CHECK_NEW)], CHECK_WALL_S, env_t)
    rec["check_s"] = round(time.time() - tc, 3)
    rec["check_rc"] = [c1[0], c2[0]]
    rec["wall_kill_checks"] = int(c1[2] == "timeout") + int(c2[2] == "timeout")
    if rec["wall_kill_checks"]:
        return done(True, "not kept: pcbr check killed at %.0f s (wall) %d time(s)" % (CHECK_WALL_S, rec["wall_kill_checks"]))
    if c1[0] not in (0, 1) or c2[0] not in (0, 1):
        return done(True, "not kept: pcbr check rc %s / %s" % (c1[0], c2[0]))
    v1, _ = read_check(p(CHECK_PRE))
    v2, _ = read_check(p(CHECK_NEW))
    k1 = viol_keys(v1, pre_t, pre_v)
    k2 = viol_keys(v2, new_t, new_v, base_alias(removed, added))
    new_items = new_viol_items(k1, k2)
    rec.update(check_items_pre=len(v1), check_items_new=len(v2), new_items=sum(n for _, n in new_items),
               new_keys=len(new_items))
    if new_items:
        rec["new_first"] = [list(k) + [n] for k, n in new_items[:5]]
        return done(True, "not kept: %d new check item(s)" % rec["new_items"])
    shutil.copy2(p(GLUED), p("opt.routes"))
    rec["kept"] = True
    rec["kept_sha1"] = sha_file(p("opt.routes"), "sha1")
    return done(True, "kept")
