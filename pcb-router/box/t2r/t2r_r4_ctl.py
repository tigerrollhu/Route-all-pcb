#!/usr/bin/env python3
"""t2r_r4_ctl.py (11-16): the controls of T2R's R4 copy (director 11-16, R4: the v2 copy judged again on the copper the
run kept, by box/t2r/rejudge_l0_kept.py). Read-only: it reads the files it is given and writes only to stdout.

  python3 t2r_r4_ctl.py --set NAME R4_JSON R1_V2_JSON V7_JSON [--set ...]
                        [--rows NAME R4_ROWS_JSONL RUN_SET_DIR ...] [--require-rows]

The three JSON files of a set are `t2r_ro.py verdicts` outputs (t2r_ro.py at d9589f6): R4_JSON = the R4 v2 copy,
R1_V2_JSON = R1's v2 copy (the base copper), V7_JSON = R1's v7 file of the run's own rows (kept_gen, own = the copper
the run kept).
  Control 1, boards whose v7 kept_gen is "base": the R4 entry equals the R1 v2 entry on every key t2r_ro.py verdicts
    writes per board (CTL1_KEYS below: own numbers, every verdict, error / crash / backstop / eval_error /
    rejudge_skip status, ...), the same key set, exact equality.
  Control 2, boards whose v7 kept_gen is not "base": R4 own vias == v7 own vias and R4 own wl == v7 own wl, exact
    (both are the sign-off's wl_exact_mm = round(wl, 4), signoff.py blob 27c980d6 in both trees, read as float by
    t2r_ro.own; vias int); an R4 error / skip / eval error there is a mismatch.
  Presence: every v7 board is in the R4 and the R1 v2 file, and neither has a board v7 lacks. The R4 and R1 v2 files'
    judge identity (FILE_KEYS) is equal.
  With --rows (the R4 rows.jsonl and the run's set dir), per v7 board: the run's row (last of its id in
    <set>/rows.jsonl) has v7's kept_gen; the R4 row has rejudge.set = the run's set dir; unless it is a rejudge_skip
    row: rejudge.copper = "kept.routes" iff kept_gen != "base" (else "opt.routes"); rejudge.board = "kept_board.pcbr"
    iff a generator was kept and <set>/boards/<id>/kept_board.pcbr exists (else "board.pcbr"); and the sha256 of the
    routes and board file the sign-off read (rejudge.sha256) = the sha256 of the pair the run signed off:
    <set>/boards/<id>/<kept_dir>/opt.routes and .../<kept_dir>/board.pcbr (the kept candidate's own work dir, where
    its sign-off ran) on generator-kept boards, <set>/boards/<id>/opt.routes and board.pcbr on base boards.
    kept_board.pcbr uses are counted per set and in total (the line "R4_CTL KEPT_BOARD ..." and the final line).
  --require-rows: a set without --rows is a failure (the box run gives --rows for every set).
Any mismatch, missing board or unreadable file: every one printed ("MISMATCH ..."), then "R4_CTL FAIL ...", exit 2.
Else "R4_CTL PASS ...", exit 0.
"""
import argparse
import collections
import hashlib
import json
import os
import re
import sys

# t2r_ro.py (d9589f6) cmd_verdicts, the per-board entry (:100-109): every key it writes
CTL1_KEYS = ("error", "crash", "backstop", "kept_gen", "ffv", "rejudge_skip", "own", "cand0_own", "cand0", "n_cands",
             "eval_error", "c1", "c2", "c3", "c5", "all4", "a", "b")
# t2r_ro.py (d9589f6) cmd_verdicts, the file's own fields that name the judge and how it was read (:117-120)
FILE_KEYS = ("judge_git", "commit", "bench_sha256", "l0_table_sha256", "code", "path", "rows")


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def last_rows(p):
    """rows.jsonl, the last row of an id winning (bench.load_rows / t2r_ro.last_rows)"""
    out = {}
    with open(p, encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                r = json.loads(ln)
                out[r["id"]] = r
    return out


def sha(p):
    try:
        with open(p, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def short(x, n=300):
    s = json.dumps(x, sort_keys=True)
    return s if len(s) <= n else s[:n] + "..."


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", nargs=4, action="append", required=True, metavar=("NAME", "R4_JSON", "R1_V2_JSON", "V7_JSON"))
    ap.add_argument("--rows", nargs=3, action="append", default=[], metavar=("NAME", "R4_ROWS_JSONL", "RUN_SET_DIR"))
    ap.add_argument("--require-rows", action="store_true")
    a = ap.parse_args(argv)
    bad = []
    kinds = collections.Counter()

    def miss(kind, name, bid, what):
        bad.append((kind, name, bid, what))
        kinds[kind] += 1
        print("MISMATCH %s %s %s: %s" % (kind, name, bid, what))

    names = [s[0] for s in a.set]
    for n in sorted(set(x for x in names if names.count(x) > 1)):
        miss("args", n, "-", "set named more than once")
    rows_by = {}
    for n, rp, sd in a.rows:
        if n in rows_by or n not in names:
            miss("args", n, "-", "--rows for an unknown set or given twice")
        rows_by[n] = (rp, sd)
    summ = []
    tot = collections.Counter()
    kb = {}
    for name, p4, p1, p7 in a.set:
        c = collections.Counter()
        try:
            R4, R1, V7 = load(p4), load(p1), load(p7)
            B4, B1, B7 = R4["boards"], R1["boards"], V7["boards"]
        except Exception as e:   # noqa: BLE001
            miss("file", name, "-", "unreadable verdicts file: %r" % (e,))
            summ.append("%s: unreadable" % name)
            continue
        for k in FILE_KEYS:
            if R4.get(k) != R1.get(k):
                miss("file", name, "-", "%s: R4 %r != R1 v2 %r" % (k, R4.get(k), R1.get(k)))
        for i in sorted(set(B7) - set(B4)):
            miss("presence", name, i, "in v7, not in R4")
        for i in sorted(set(B4) - set(B7)):
            miss("presence", name, i, "in R4, not in v7")
        for i in sorted(set(B7) - set(B1)):
            miss("presence", name, i, "in v7, not in R1 v2")
        for i in sorted(set(B1) - set(B7)):
            miss("presence", name, i, "in R1 v2, not in v7")
        gen = {}
        for i in sorted(B7):
            g = B7[i].get("kept_gen") or "base"
            gen[i] = g
            c["v7"] += 1
            if i not in B4 or i not in B1:
                continue
            x, y = B4[i], B1[i]
            if g == "base":
                c["ctl1"] += 1
                if set(x) != set(CTL1_KEYS) or set(y) != set(CTL1_KEYS):
                    miss("ctl1", name, i, "key set: R4 %s, R1 v2 %s, expected %s" % (sorted(x), sorted(y), list(CTL1_KEYS)))
                    continue
                d = [k for k in CTL1_KEYS if x[k] != y[k]]
                if d:
                    miss("ctl1", name, i, "differ on %s: R4 %s / R1 v2 %s" % (d, short({k: x[k] for k in d}), short({k: y[k] for k in d})))
            else:
                c["ctl2"] += 1
                o4, o7 = x.get("own") or {}, B7[i].get("own") or {}
                why = []
                for k in ("rejudge_skip", "error", "eval_error"):
                    if x.get(k):
                        why.append("R4 %s %s" % (k, short(x.get(k), 120)))
                if not isinstance(o4.get("vias"), int) or o4.get("vias") != o7.get("vias"):
                    why.append("vias R4 %r != v7 %r" % (o4.get("vias"), o7.get("vias")))
                if o4.get("wl") is None or o7.get("wl") is None or float(o4["wl"]) != float(o7["wl"]):
                    why.append("wl R4 %r != v7 %r" % (o4.get("wl"), o7.get("wl")))
                if why:
                    miss("ctl2", name, i, "kept %s: %s" % (g, "; ".join(why)))
        if name in rows_by:
            rp, sd = rows_by[name]
            try:
                RR, NR = last_rows(rp), last_rows(os.path.join(sd, "rows.jsonl"))
            except Exception as e:   # noqa: BLE001
                miss("rows", name, "-", "unreadable rows: %r" % (e,))
                RR = NR = None
            if RR is not None:
                for i in sorted(gen):
                    g = gen[i]
                    r, nr = RR.get(i), NR.get(i)
                    if r is None or nr is None:
                        miss("rows", name, i, "row missing: R4 rows %s, the run's rows %s" % (r is not None, nr is not None))
                        continue
                    if (nr.get("kept_gen") or "base") != g:
                        miss("rows", name, i, "the run's row kept_gen %r != v7 %r" % (nr.get("kept_gen"), g))
                    rj = r.get("rejudge") if isinstance(r.get("rejudge"), dict) else {}
                    if os.path.abspath(str(rj.get("set"))) != os.path.abspath(sd):
                        miss("rows", name, i, "rejudge.set %r is not the run's set %r" % (rj.get("set"), sd))
                    if r.get("rejudge_skip"):
                        c["skip"] += 1   # no copper read; controls 1 / 2 judge the status
                        continue
                    bd = os.path.join(sd, "boards", i)
                    if g == "base":
                        want_c, want_b = "opt.routes", "board.pcbr"
                        pair = (os.path.join(bd, "opt.routes"), os.path.join(bd, "board.pcbr"))
                    else:
                        kd = nr.get("kept_dir")
                        if not kd or kd == ".":
                            miss("rows", name, i, "kept %s but the run's row has kept_dir %r" % (g, kd))
                            continue
                        cd = os.path.join(bd, *[x for x in re.split(r"[\\/]+", kd) if x])
                        want_c = "kept.routes"
                        want_b = "kept_board.pcbr" if os.path.exists(os.path.join(bd, "kept_board.pcbr")) else "board.pcbr"
                        pair = (os.path.join(cd, "opt.routes"), os.path.join(cd, "board.pcbr"))
                    if rj.get("copper") != want_c:
                        miss("rows", name, i, "rejudge.copper %r, expected %r (kept_gen %s)" % (rj.get("copper"), want_c, g))
                    if rj.get("board") != want_b:
                        miss("rows", name, i, "rejudge.board %r, expected %r (kept_gen %s)" % (rj.get("board"), want_b, g))
                    hs = rj.get("sha256") if isinstance(rj.get("sha256"), dict) else {}
                    for key, p in zip(("opt.routes", "board.pcbr"), pair):
                        h = sha(p)
                        if h is None:
                            miss("rows", name, i, "unreadable %s" % p)
                        elif hs.get(key) != h:
                            miss("rows", name, i, "sha256 of the %s the sign-off read %s != the run's %s %s" % (
                                key, hs.get(key), os.path.relpath(p, bd), h))
                    c["pair"] += 1
                    c["kept_board"] += rj.get("board") == "kept_board.pcbr"
        elif a.require_rows:
            miss("args", name, "-", "--require-rows: no --rows for this set")
        tot.update(c)
        kb[name] = c["kept_board"]
        summ.append("%s: v7 %d, ctl1 %d, ctl2 %d, pair_sha256 %s, kept_board %s%s" % (
            name, c["v7"], c["ctl1"], c["ctl2"], c["pair"] if name in rows_by else "not checked",
            c["kept_board"] if name in rows_by else "not counted", ", skip %d" % c["skip"] if c["skip"] else ""))
        print("SET " + summ[-1] + "; mismatches %d" % sum(1 for b in bad if b[1] == name))
    rows_all = bool(a.set) and all(s[0] in rows_by for s in a.set)
    head = "sets %d, ctl1 %d, ctl2 %d, pair_sha256 %s, kept_board %s" % (
        len(a.set), tot["ctl1"], tot["ctl2"], tot["pair"] if rows_all else "not checked on every set",
        tot["kept_board"] if rows_all else "not counted on every set")
    if rows_all:
        print("R4_CTL KEPT_BOARD boards read with kept_board.pcbr: %d in all; %s" % (
            tot["kept_board"], "; ".join("%s %d" % (s[0], kb.get(s[0], 0)) for s in a.set)))
    if bad:
        print("R4_CTL FAIL mismatches %d (%s); %s | %s" % (len(bad), ", ".join("%s %d" % kv for kv in sorted(kinds.items())), head, " | ".join(summ)))
        return 2
    print("R4_CTL PASS %s | %s" % (head, " | ".join(summ)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
