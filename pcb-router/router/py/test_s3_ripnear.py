"""RIPNEAR (PCBR_S3R_RIPNEAR=<rounds> with PCBR_S3R=1; py\\s3_rounds.py rn_plan / rn_swaps / ripnear_rounds, pipeline.py
sig3 |rn<k>). Fakes only (test_s3_giveback's fixture and fake `pcbr detail`): no pcbr, no KiCad, no box, no real board.
Nothing is deleted: every case has its own directory under --tmp.

  venv python -I wrap.py <harness> test_s3_ripnear.py --tmp <dir> --harness <harness>

N1. rn_plan on the GIVEBACK fixture with one more S3 track of the complete net 10 beside J1's pad 23 (net 8): net 6 is
    walled in round 1 (STAT wall_0) and never joins; the open nets by oc; only net 8 has S3 copper of another net within
    RN_NEAR of a pin: one round, candidates 8 then 10, lines as round 1's.
N2. run with PCBR_S3R_RIPNEAR=2, round k = 2 rejected: the RIPNEAR round's call (files *_uwrn0), pre file without the
    candidates' S3 copper (every F item kept), accepted (oc 1 -> 0), composed with STAT s3r_ripnear 2; the next plan
    finds no hit and the rounds end.
N3. rejected (no gain): detail.routes as the rounds left it, byte for byte.
N4. switch off (unset or 0): no ripnear key, the calls and detail.routes as without it.
N5. rn_swaps after GIVEBACK's removal: the balls whose escape way lost an F item (nets 1, 2, 5, 7), net 3's kept; the
    lines rewritten by _swap_lines."""
import os
import re
import sys
import time

ARGS = sys.argv[1:]
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_s3_giveback as G  # noqa: E402  (its fixture, fakes and check; its main does not run on import)
import pcbr_io  # noqa: E402
import s3_rounds as R  # noqa: E402

M, H = G.MM, G.H
ET, EV = G.ET, G.EV
check, raw, key, keys = G.check, G.raw, G.key, G.keys
_rk = G.round_key


def _round_key(out):
    m = re.match(r"detail_uwrn(\d+)\.routes$", os.path.basename(out))
    return ("rn%s" % m.group(1)) if m else _rk(out)


G.round_key = _round_key
WALL0 = "6,5,12,3,0"
NB10 = G.tr(10, 0, (30 * M + 300000, 15 * M), (30 * M + 300000, 16 * M), "-")


def case(name):
    c = G.make_case(name)
    r = pcbr_io.read_routes(c["det"])
    st = G.Stats(R.stat_lines(c["det"]))
    st.append(("wall_0", WALL0))
    pcbr_io.write_routes(c["det"], {"stage": "detail", "tracks": r["tracks"] + [NB10], "vias": r["vias"],
                                    "open": r["open"], "stats": st}, G.fnv(c["board"]))
    c["r1"] = raw(c["det"])
    return c


def call(c, plan, rn="2"):
    calls, errs = [], []

    def rr(cmd, timeout, env, log, wd_):
        calls.append({"cmd": list(cmd), "timeout": timeout, "env": dict(env), "wd": wd_})
        return G.fake_round(cmd, env, timeout, plan)

    def src(out, b3_, real):
        pass

    e1 = {"PCBR_TIER_HARD": "1", "PCBR_S3_WALL": "1", "PCBR_OPEN_ALL": "1", "PCBR_BACKSTOP": "9", "PCBR_ONLY": c["only"]}
    old = os.environ.get("PCBR_S3R_RIPNEAR")
    if rn is None:
        os.environ.pop("PCBR_S3R_RIPNEAR", None)
    else:
        os.environ["PCBR_S3R_RIPNEAR"] = rn
    try:
        rec = R.run(c["wd"], "pcbr_fake", 4, c["b3"], c["board"], ["--pre", c["pre"]], e1, "hard", True, errs, None,
                    300.0, 742.5, time.time(), 900.0, 3600, rr, src, [])
    finally:
        if old is None:
            os.environ.pop("PCBR_S3R_RIPNEAR", None)
        else:
            os.environ["PCBR_S3R_RIPNEAR"] = old
    return rec, calls


def upath(c, n):
    return os.path.join(c["wd"], "s3r", n)


def main():
    # ------------------------------------------------------------ N1. the plan
    c = case("rn_plan")
    cur = pcbr_io.read_routes(c["det"])
    kinds, _ = R.scan_board(c["b3"])
    olines, _ = R.only_lines(c["only"])
    oc = R.open_conn_all(c["det"])
    dead, r1w = R.rn_wall_pads(os.path.join(c["wd"], "s3r_none"), R.stat_lines(c["det"]))
    check("N1. round 1's wall log: net 6 walled by fixed copper; no round output yet", r1w == {6} and dead == {},
          (r1w, dead))
    pl = R.rn_plan(cur, olines, kinds, oc, R._pad_scan(c["b3"]), dead, r1w, set(), R._uw_static(c["wd"], c["b3"]))
    g = pl["group"] or {}
    check("N1. open nets 1, 2, 4, 5, 7, 8, 9 (6 walled in round 1, 11 a zone net); one round: net 8 and its neighbour 10",
          pl["why"] is None and pl["opens"] == 7 and g.get("cands") == [8, 10] and g.get("opens") == [8]
          and g.get("walled") == 1 and g.get("neighbours") == 1 and g.get("stat_n") == 2 and g.get("swaps") == []
          and not g.get("remove"), pl)
    check("N1. lines: round 1's (no ball given back)", g.get("lines") == {8: ["ONLY 8 23 24"], 10: ["ONLY 10 27 28"]}
          and g.get("carried_swaps") == 0, g.get("lines"))
    pl2 = R.rn_plan(cur, olines, kinds, oc, R._pad_scan(c["b3"]), dead, r1w, {8}, R._uw_static(c["wd"], c["b3"]))
    check("N1. net 8 tried: no other open net has S3 copper near: no-hit", pl2["group"] is None and pl2["why"] == "no-hit",
          pl2)

    # ------------------------------------------------------------ N2. accepted
    c = case("rn_acc")
    rec, calls = call(c, dict(G.REJ_K2, rn0={"done": [8, 10]}))
    rn = rec.get("ripnear") or {}
    r0 = (rn.get("rounds") or [{}])[0]
    check("N2. run ok: round 2 rejected, one RIPNEAR round accepted (calls detail_r2, detail_uwrn0), then no hit",
          rec["ok"] and [os.path.basename(x["cmd"][3]) for x in calls] == ["detail_r2.routes", "detail_uwrn0.routes"]
          and rn.get("accepted") == 1 and r0.get("accepted") is True and r0.get("why") is None
          and rn.get("why") == "no-hit" and rn.get("r1_walled") == 1, (rec, rn))
    check("N2. the round's record: candidates 2, walled 1, neighbours 1, completed 2, oc 1 -> 0",
          r0.get("candidates") == 2 and r0["walled"] == 1 and r0["neighbours"] == 1 and r0["completed"] == 2
          and r0["oc_before"] == 1 and r0["oc_after"] == 0, r0)
    pre = pcbr_io.read_routes(upath(c, "pre_uwrn0.routes"))
    r1 = pcbr_io.read_routes(upath(c, "detail_r1.routes"))
    want = R.frozen(r1["tracks"] + r1["vias"], {8, 10})
    check("N2. pre_uwrn0: every item F, no item of net 8 or 10 (none of them F), every item of round 1 frozen for the "
          "round (the F items and the other nets' S3 copper)",
          all("F" in x["flags"] for x in pre["tracks"] + pre["vias"])
          and not any(x["net"] in (8, 10) for x in pre["tracks"] + pre["vias"])
          and len(pre["tracks"]) + len(pre["vias"]) == len(want)
          and G.fkeys(r1) - keys(pre["tracks"] + pre["vias"]) == keys([]), (len(pre["tracks"]), len(want)))
    check("N2. only_uwrn0.txt: net 8, then net 10", raw(upath(c, "only_uwrn0.txt")).decode("ascii").splitlines()
          == ["ONLY 8 23 24", "ONLY 10 27 28"])
    comp = pcbr_io.read_routes(c["det"])
    st = dict(R.stat_lines(c["det"]))
    check("N2. compose: net 10's round-1 S3 copper gone (the track beside pad 23, the via), nets 8 and 10 the round's; "
          "open nets less 8; STAT s3r_ripnear 2, wall_0 kept",
          not any(x["net"] == 10 and "F" not in x["flags"] and x["a"][0] < 50 * M for x in comp["tracks"])
          and not any(x["net"] == 10 for x in comp["vias"])
          and sorted(n for n, _ in comp["open"]) == [1, 2, 4, 5, 6, 7, 9, 11]
          and st.get("s3r_ripnear") == "2" and st.get("wall_0") == WALL0 and st.get("s3r_ripnear_rounds") == "0",
          (sorted(n for n, _ in comp["open"]), st))

    # ------------------------------------------------------------ N3. rejected
    c = case("rn_rej")
    rec, calls = call(c, dict(G.REJ_K2, rn0={}))
    rn = rec.get("ripnear") or {}
    r0 = (rn.get("rounds") or [{}])[0]
    check("N3. no gain: the round ran, rejected (no-gain: oc 1 -> 2), detail.routes byte for byte round 1's",
          r0.get("ran") is True and r0.get("accepted") is False and r0.get("why") == "no-gain" and rn.get("accepted") == 0
          and raw(c["det"]) == c["r1"], r0)

    # ------------------------------------------------------------ N4. off
    for v in (None, "0"):
        c = case("rn_off_%s" % (v or "unset"))
        rec, calls = call(c, dict(G.REJ_K2, rn0={"done": [8, 10]}), rn=v)
        check("N4. off (%s): no ripnear key, one call (detail_r2), detail.routes as round 1's" % v,
              "ripnear" not in rec and len(calls) == 1 and raw(c["det"]) == c["r1"], rec)

    # ------------------------------------------------------------ N5. swaps carried
    c = case("rn_swaps")
    cur = pcbr_io.read_routes(c["det"])
    gone = keys(G.GIVEN)
    cnt = {}
    kept_t, kept_v = [], []
    for src_, dst in ((cur["tracks"], kept_t), (cur["vias"], kept_v)):
        for x in src_:
            k = key(x)
            if gone.get(k, 0) > cnt.get(k, 0):
                cnt[k] = cnt.get(k, 0) + 1
                continue
            dst.append(x)
    cur2 = {"tracks": kept_t, "vias": kept_v, "open": cur["open"]}
    olines, _ = R.only_lines(c["only"])
    sw = R.rn_swaps([1, 2, 3, 5, 7], olines, cur2, R._uw_static(c["wd"], c["b3"]))
    check("N5. swaps: nets 1, 2, 5, 7 back on the balls GIVEBACK's removal touched; net 3's escape intact",
          sorted(sw) == [(1, 33, 0), (2, 34, 1), (5, 36, 3), (7, 38, 6)], sw)
    ln = R._swap_lines({n: olines[n] for n in (1, 2, 3)}, sw)
    check("N5. _swap_lines: slot -> ball in place, net 3 as before",
          ln == {1: ["ONLY 1 0 10"], 2: ["ONLY 2 1 32 11"], 3: ["ONLY 3 35 12"]}, ln)
    sw0 = R.rn_swaps([1, 2, 3, 5, 7], olines, cur, R._uw_static(c["wd"], c["b3"]))
    check("N5. nothing given back: no swap", sw0 == [], sw0)

    print("\n%s: %d checks, %d failed; %.0f s" % ("ALL OK" if not G.FAIL else "FAILED", G.NCHK[0], len(G.FAIL),
                                                 time.time() - G.T0))
    return 1 if G.FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
