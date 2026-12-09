"""UNWALL (PCBR_S3R_UNWALL=1 with PCBR_S3R=1; py\\s3_rounds.py uw_plan / unwall_round / unwall_rounds, pipeline.py
s3r_uw). Fakes only (test_s3_giveback's fixture and fake `pcbr detail`): no pcbr, no KiCad, no box, no real board.
Nothing is deleted: every case has its own directory under --tmp.

  venv python -I wrap.py <harness> test_s3_unwall.py --tmp <dir> --harness <harness>

U1. uw_plan on the GIVEBACK fixture with net 6 (ball B3, pad 5, a failed ball: no slot) walled and logged dead
    (STAT wall_0 6,5,...), UW_NEAR 1.05 mm: the neighbours whose kept escape copper lies within it (nets 1, 2, 3, 5, 7;
    the zone net 11 never), each ball whose way holds a hit item given back (slot -> ball on its line), the removal
    (gb_removal per net, the other balls of the net kept: net 5's via shared with ball 4), one group "-".
U2. run(unwall=True), round k = 2 rejected first: the UNWALL round's call, pre file, ONLY file, accept and compose
    (STAT s3r_unwall), the record.
U3. rejected (no gain): detail.routes as the rounds left it, byte for byte.
U4. no wall log: why no-log, no call; switch off: no unwall key, detail.routes and the calls as without it.
U5. after an accepted GIVEBACK: its swaps carried into UNWALL's lines (net 5 already back on its ball: not a neighbour),
    net 3 given back; the composed STATs keep s3r_giveback and add s3r_unwall."""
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
    m = re.match(r"detail_uw(n?\d+)\.routes$", os.path.basename(out))
    return ("uw%s" % m.group(1)) if m else _rk(out)


G.round_key = _round_key   # fake_round reads the module's round_key: detail_uw<i> -> "uw<i>"
OPENS = [(1, "walled"), (2, "open"), (4, "walled"), (5, "walled"), (6, "walled"), (7, "walled"), (8, "time"),
         (9, "time"), (11, "walled")]
WALL0 = "6,5,12,3,0"


def case(name, log=True):
    c = G.make_case(name, opens=OPENS)
    if log:
        txt = raw(c["det"]).decode("ascii").replace("END\n", "STAT wall_0 %s\nEND\n" % WALL0)
        with open(c["det"], "w", encoding="ascii", newline="\n") as f:
            f.write(txt)
        c["r1"] = raw(c["det"])
    return c


def call(c, plan, unwall=True, giveback=False):
    calls, errs = [], []

    def rr(cmd, timeout, env, log, wd_):
        calls.append({"cmd": list(cmd), "timeout": timeout, "env": dict(env), "wd": wd_})
        return G.fake_round(cmd, env, timeout, plan)

    def src(out, b3_, real):
        pass

    e1 = {"PCBR_TIER_HARD": "1", "PCBR_S3_WALL": "1", "PCBR_OPEN_ALL": "1", "PCBR_BACKSTOP": "9", "PCBR_ONLY": c["only"]}
    kw = {}
    if giveback:
        kw["giveback"] = True
    if unwall:
        kw["unwall"] = True
    rec = R.run(c["wd"], "pcbr_fake", 4, c["b3"], c["board"], ["--pre", c["pre"]], e1, "hard", True, errs, None, 300.0,
                742.5, time.time(), 900.0, 3600, rr, src, [], **kw)
    return rec, calls


def upath(c, n):
    return os.path.join(c["wd"], "s3r", n)


def stats_of(path):
    return [k for k, _ in R.stat_lines(path)]


def main():
    R.UW_NEAR = 1_050_000
    # ------------------------------------------------------------ U1. the plan
    c = case("plan")
    cur = pcbr_io.read_routes(c["det"])
    kinds, _ = R.scan_board(c["b3"])
    olines, _ = R.only_lines(c["only"])
    pl = R.uw_plan(c["wd"], c["b3"], cur, olines, kinds, R.stat_lines(c["det"]))
    g = pl["groups"][0] if pl["groups"] else {}
    check("U1. walled nets 1, 4, 5, 6, 7 (11 a zone net), one logged dead pad (net 6, pad 5), hit; one group '-' (U1 has 8 "
          "pads < UW_ARRAY_PADS)", pl["why"] is None and pl["walled"] == 5 and pl["logged"] == 1 and pl["hit_pads"] == 1
          and len(pl["groups"]) == 1 and g.get("key") == "-", pl)
    check("U1. candidates: the walled net 6, then the neighbours 1, 2, 3, 5, 7 (escape copper within 1.05 mm of B3)",
          g.get("cands") == [6, 1, 2, 3, 5, 7] and g["walled"] == 1 and g["neighbours"] == 5, g.get("cands"))
    check("U1. swaps: each hit ball back from its slot (1: 33->0, 2: 34->1 (U2's slot 32 kept), 3: 35->2, 5: 36->3, "
          "7: 38->6); lines rewritten in place, net 6's as round 1's",
          g["swaps"] == [(1, 33, 0), (2, 34, 1), (3, 35, 2), (5, 36, 3), (7, 38, 6)]
          and g["lines"] == {6: ["ONLY 6 5 15"], 1: ["ONLY 1 0 10"], 2: ["ONLY 2 1 32 11"], 3: ["ONLY 3 2 12"],
                             5: ["ONLY 5 3 14"], 7: ["ONLY 7 6 " + " ".join(str(i) for i in range(16, 23))]},
          (g["swaps"], g["lines"]))
    want = keys([ET[2], ET[3], ET[4], EV[0], ET[5], ET[6], ET[7], ET[8], ET[11]])
    check("U1. removal: net 1's way and stub, net 2's U1 escape, net 3's, net 5's ball-3 tracks (its via on ball 4's way: "
          "shared, kept), net 7's; nothing of U2, of ball 4 or of the zone net",
          g["remove"] == want and g["tracks"] == 8 and g["vias"] == 1 and g["shared"] == 1 and g["why"] is None,
          (g["remove"] - want, want - g["remove"]))

    # ------------------------------------------------------------ U2. accepted
    c = case("acc")
    rec, calls = call(c, dict(G.REJ_K2, uw0={"done": [6, 1, 2]}))
    u = rec.get("unwall") or {}
    r0 = (u.get("rounds") or [{}])[0]
    check("U2. run ok: round 2 rejected, then one UNWALL round, accepted (calls detail_r2, detail_uw0)",
          rec["ok"] and [os.path.basename(x["cmd"][3]) for x in calls] == ["detail_r2.routes", "detail_uw0.routes"]
          and u.get("accepted") == 1 and r0.get("accepted") is True and r0.get("why") is None, (rec, u))
    check("U2. the round's record: candidates 6, walled 1, neighbours 5, balls 5, items_removed 9, completed 3, oc 6 -> 3",
          r0.get("candidates") == 6 and r0["walled"] == 1 and r0["neighbours"] == 5 and r0["balls"] == 5
          and r0["items_removed"] == 9 and r0["completed"] == 3 and r0["oc_before"] == 6 and r0["oc_after"] == 3, r0)
    pre = pcbr_io.read_routes(upath(c, "pre_uw0.routes"))
    pk = keys(pre["tracks"] + pre["vias"])
    check("U2. pre_uw0: no removed escape item, no S3 item of a candidate, every item F; U2's escapes, net 5's via and "
          "ball-4 tracks, the zone net's items there",
          not (pk & want) and all("F" in x["flags"] for x in pre["tracks"] + pre["vias"])
          and not any(x["net"] in {6, 1, 2, 3, 5, 7} and x["a"][0] == 40 * M for x in pre["tracks"])
          and key(ET[1]) in pk and key(EV[1]) in pk
          and key(ET[9]) in pk and key(ET[10]) in pk and key(ET[12]) in pk, len(pre["tracks"]))
    check("U2. only_uw0.txt: net 6, then the neighbours' lines with their balls",
          raw(upath(c, "only_uw0.txt")).decode("ascii").splitlines()
          == ["ONLY 6 5 15", "ONLY 1 0 10", "ONLY 2 1 32 11", "ONLY 3 2 12", "ONLY 5 3 14",
              "ONLY 7 6 " + " ".join(str(i) for i in range(16, 23))])
    comp = pcbr_io.read_routes(c["det"])
    ck = keys([x for x in comp["tracks"] + comp["vias"] if "F" in (x.get("flags") or "")])
    r1 = pcbr_io.read_routes(os.path.join(c["wd"], "s3r", "detail_r1.routes"))
    r1f = keys([x for x in r1["tracks"] + r1["vias"] if "F" in (x.get("flags") or "")])
    check("U2. compose: the F items of round 1 less exactly the removed ones; the open nets: non-candidates as before, "
          "candidates the round's (3, 5, 7); STAT s3r_unwall 5 after round 1's STATs (wall_0 kept)",
          ck == r1f - want and sorted(n for n, _ in comp["open"]) == [3, 4, 5, 7, 8, 9, 11]
          and dict(R.stat_lines(c["det"])).get("s3r_unwall") == "5" and "wall_0" in stats_of(c["det"]),
          (ck - (r1f - want), sorted(n for n, _ in comp["open"])))

    # ------------------------------------------------------------ U3. rejected
    c = case("rej")
    rec, calls = call(c, dict(G.REJ_K2, uw0={}))
    u = rec.get("unwall") or {}
    r0 = (u.get("rounds") or [{}])[0]
    check("U3. no gain: the round ran, rejected (no-gain), detail.routes byte for byte round 1's",
          r0.get("ran") is True and r0.get("accepted") is False and r0.get("why") == "no-gain" and u.get("accepted") == 0
          and raw(c["det"]) == c["r1"], r0)

    # ------------------------------------------------------------ U4. no log; switch off
    c = case("nolog", log=False)
    rec, calls = call(c, dict(G.REJ_K2))
    u = rec.get("unwall") or {}
    check("U4. no wall log: why no-log, no UNWALL call, detail.routes as round 1's",
          u.get("why") == "no-log" and u.get("rounds") == [] and len(calls) == 1 and raw(c["det"]) == c["r1"], u)
    a = case("off_a")
    b = case("off_b")
    ra, ca = call(a, dict(G.REJ_K2, uw0={"done": [6, 1, 2]}), unwall=False)
    rb, cb = call(b, dict(G.REJ_K2), unwall=False, giveback=False)
    check("U4. off: no unwall key, one call (detail_r2), detail.routes as round 1's",
          "unwall" not in ra and len(ca) == 1 and raw(a["det"]) == a["r1"] and "unwall" not in rb, ra)

    # ------------------------------------------------------------ U5. after GIVEBACK accepted
    c = case("gb")
    rec, calls = call(c, dict(G.REJ_K2, gb={"done": [1, 2, 5]}, uw0={"done": [6, 3]}), giveback=True)
    u = rec.get("unwall") or {}
    r0 = (u.get("rounds") or [{}])[0]
    gb = rec.get("giveback") or {}
    only = raw(upath(c, "only_uw0.txt")).decode("ascii").splitlines() if os.path.exists(upath(c, "only_uw0.txt")) else []
    check("U5. GIVEBACK accepted, then UNWALL: net 5 already on its ball (GIVEBACK's swap) is no neighbour; net 3 is "
          "(35 -> 2); candidates 6, 3; accepted",
          gb.get("accepted") is True and r0.get("accepted") is True and only == ["ONLY 6 5 15", "ONLY 3 2 12"]
          and [os.path.basename(x["cmd"][3]) for x in calls] == ["detail_r2.routes", "detail_gb.routes",
                                                                  "detail_uw0.routes"], (gb, r0, only))
    st = dict(R.stat_lines(c["det"]))
    check("U5. composed STATs: s3r_giveback 4 (GIVEBACK's) and s3r_unwall 1; net 6 done",
          st.get("s3r_giveback") == "4" and st.get("s3r_unwall") == "1"
          and 6 not in {n for n, _ in pcbr_io.read_routes(c["det"])["open"]}, st)

    # ------------------------------------------------------------ U6. per-net rounds (mode n; and after a rejected group)
    os.environ["PCBR_S3R_UNWALL_MODE"] = "n"
    try:
        c = case("pernet")
        rec, calls = call(c, dict(G.REJ_K2, uwn0={"done": [6, 1, 2]}))
    finally:
        os.environ.pop("PCBR_S3R_UNWALL_MODE", None)
    u = rec.get("unwall") or {}
    nr = (u.get("net_rounds") or [{}])[0]
    check("U6. mode n: no group round; the walled nets in OPEN order, planned alone (1, 4, 5 have no logged dead pad: no "
          "round); net 6's round (its own neighbours 1, 2, 3, 5, 7) accepted; files *_uwn0",
          u.get("mode") == "n" and u.get("rounds") == [] and u.get("net_accepted") == 1 and nr.get("key") == "n6"
          and nr.get("accepted") is True and nr.get("candidates") == 6 and nr.get("oc_before") == 6
          and nr.get("oc_after") == 3
          and [os.path.basename(x["cmd"][3]) for x in calls] == ["detail_r2.routes", "detail_uwn0.routes"]
          and dict(R.stat_lines(c["det"])).get("s3r_unwall") == "5", (u, [x["cmd"][3] for x in calls]))
    c = case("rej_then_net")
    rec, calls = call(c, dict(G.REJ_K2, uw0={}, uwn0={"done": [6, 1]}))
    u = rec.get("unwall") or {}
    check("U6. mode gn: the group round rejected, then net 6's own round accepted (oc 6 -> 4)",
          u.get("mode") == "gn" and u.get("accepted") == 0 and u.get("net_accepted") == 1
          and [os.path.basename(x["cmd"][3]) for x in calls] == ["detail_r2.routes", "detail_uw0.routes",
                                                                  "detail_uwn0.routes"]
          and (u["net_rounds"][0].get("oc_after") == 4), u)

    print("\n%s: %d checks, %d failed; %.0f s" % ("ALL OK" if not G.FAIL else "FAILED", G.NCHK[0], len(G.FAIL),
                                                 time.time() - G.T0))
    return 1 if G.FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
