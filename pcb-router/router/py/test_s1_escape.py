"""Tests of py\\s1_escape.py (ESCFIRST, step 3). Light: Python only, one process; no Rust build, no KiCad, no box.

  python -I test_s1_escape.py --tmp <dir> [--stored <M6 rows root>] [--ht <ht35 S0 boards root>] [--exe pcbr.exe]

Groups (each prints PASS / FAIL lines, the last line is the count):
  unit     keep rule, routes difference, violation multisets, ONLY edits;
  synth    slots_as_pins on a small synthetic 4x4 array: ball -> slot mapping, pin counts, the copy parses, and the
           source-hash rule (strip, restore, idempotence, refusals, the vcap board);
  leak     child_env / leak_guard, and run_escfirst end to end with a fake child runner (no exe): every planner call
           is `run`, never `judge`, and no child sees PCBR_HUMAN_REF, PCBR_ESC_A17 or a judge key;
  time     ruling 1: a slow array that finishes inside the stage backstop is kept; a stuck one is killed at the
           backstop and marked (time-cut), the next array marked "not started"; the alone-rerun control (also of a
           second array killed in its plan step: it starts from the copper so far, code check 乙-1);
  wall     code check 甲-1: wall stops in an earlier planner round, in the kept round's report, in the stage's
           realisation with σ 0 and a failed check, and a kept array's wall stop marking every later array; P14's
           child list (argv, env key names) in the record and through run_stage;
  invariant LADDER 丙-D6 / 丙-E1 / 丙-E2 / 丙-F1..F3: S1p's anchor invariant again, net by net of the step-2 list, on
           each line as edited (own code): a violating net gets its step-2 line back and the rest of the hand-over
           stays (probe A, its twin, one violating + one fine zone net, only_edits = applied / only_edits_reverted);
           still violated after that, or no readable planes.json: the board hands nothing over (fallback
           "invariant", per_array kept false, fell_back, hand_over applied false, only_edits_withdrawn); a deleted
           line's lone pad must be verified, on any layer (丙-F2); S-layer anchors (丙-D5 parity); slot = its ball;
           whole nets; S1p off; s1_escape names nothing of s1_chain;
  stored (--stored) the keep rule and σ reader on G's stored M6 planner outputs (9 HT boards), slots_as_pins on H20;
  ht       (--ht) copy / strip / restore round trip on the 35 stored leak-free HT S0 boards;
  smoke    (--exe, with --stored) one array of H21 (U10) through plan / realise --pre / check with the real exe,
           pre = the stored escapes of H21 U2; then `pcbr check` of the kept escapes on the copy and on the board.
"""
import json
import os
import shutil
import subprocess
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbr_io  # noqa: E402
import s1_escape as S  # noqa: E402

RESULTS = []


def check(name, cond, info=""):
    RESULTS.append((name, bool(cond)))
    print("%s %s%s" % ("PASS" if cond else "FAIL", name, (" | " + str(info)) if info and not cond else ""))
    return cond


def raises(fn, exc):
    try:
        fn()
    except exc:
        return True
    except Exception as e:  # noqa: BLE001
        print("   (raised %r)" % e)
        return False
    return False


# ------------------------------------------------------------------------------------------------ synthetic board
MM = 1_000_000
BALL_NETS = [1, 2, 3, 4,
             5, 9, 9, 6,
             7, 9, 9, 8,
             9, 9, 0, 0]          # 8 signal balls, 6 GND (zone net 9), 2 unconnected


def synth_board(path, j1_array=False):
    """j1_array: S0 also wrote `REGION 2 E * array:J1` (a second array, 9 pads, first in the stage's order)."""
    L = ["# synthetic ESCFIRST fixture: 4 layers, a 4x4 1 mm BGA U1, connector J1, R1",
         "PCBR 1", "BOARD synth", "SOURCE hand-written",
         "RULE min_clearance 100000", "RULE mask_to_copper 0", "RULE via_mask_margin -1", "RULE eps 0",
         "LAYER 0 0 F.Cu signal S", "LAYER 1 1 In1.Cu signal S", "LAYER 2 2 In2.Cu power P",
         "LAYER 3 31 B.Cu signal S", "SPAN 0 0 3 through",
         "CLASS 0 Default", "PROFILE 0 0 100000 100000",
         "TRACKRULE 0 * 0 100000 100000 100000 150000 200000 0 -1",
         "VIARULE 0 0 0 400000 200000 100000 150000 150000 200000",
         "REGION 0 I * board", "REGION 1 E * array:U1",
         "RPOLY 1 1 4 %d %d %d %d %d %d %d %d" % (8 * MM, 8 * MM, 12 * MM, 8 * MM, 12 * MM, 12 * MM, 8 * MM, 12 * MM)]
    if j1_array:
        L += ["REGION 2 E * array:J1",
              "RPOLY 2 1 4 %d %d %d %d %d %d %d %d" % (29 * MM, 5 * MM, 31 * MM, 5 * MM, 31 * MM, 16 * MM, 29 * MM, 16 * MM)]
    L += ["NET 0 % 0 0 X"]
    for n in range(1, 9):
        L.append("NET %d S%d 0 -1 S" % (n, n))
    L.append("NET 9 GND 0 -1 Z")
    L += ["FP 0 U1 %d %d 0 F 0" % (10 * MM, 10 * MM), "FP 1 J1 %d %d 0 F 0" % (30 * MM, 10 * MM),
          "FP 2 R1 %d %d 0 F 0" % (20 * MM, 20 * MM)]
    pads = []
    for i, net in enumerate(BALL_NETS):
        r, c = divmod(i, 4)
        pads.append((0, "%s%d" % ("ABCD"[r], c + 1), net, int(8.5 * MM) + c * MM, int(8.5 * MM) + r * MM, 250000))
    for n in range(1, 9):
        pads.append((1, str(n), n, 30 * MM, 5 * MM + n * MM, 300000))
    pads.append((1, "9", 9, 30 * MM, 15 * MM, 300000))
    pads.append((2, "1", 9, 20 * MM, 20 * MM, 300000))
    for pid, (fid, num, net, x, y, r) in enumerate(pads):
        L.append("PAD %d %d %s %d %d %d smd 0" % (pid, fid, num, net, x, y))
        L.append("CU P %d 0 %d 100000 150000 C %d %d %d" % (pid, net, x, y, r))
        L.append("MASK %d 0 C %d %d %d" % (pid, x, y, r + 50000))
    L += ["ZONE 0 9 2 0 200000 100000 solid 0 0 0",
          "ZPOLY 0 1 4 0 0 %d 0 %d %d 0 %d" % (40 * MM, 40 * MM, 30 * MM, 30 * MM),
          "OUTLINE 1 4 0 0 %d 0 %d %d 0 %d" % (40 * MM, 40 * MM, 30 * MM, 30 * MM),
          "EDGE 0 K 0 0 %d 0 50000" % (40 * MM), "END"]
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    return path


def synth_handover():
    """Slots of the 8 signal balls 0.6 mm outside the box (layers 0 / 1 alternating); the 6 GND balls served."""
    slots = []
    order = 0
    for pid, net in enumerate(BALL_NETS):
        if net in (0, 9):
            continue
        r, c = divmod(pid, 4)
        y = int(8.5 * MM) + r * MM
        slots.append({"ball": pid, "net": net, "layer": order % 2, "x": int(12.1 * MM), "y": y, "fid": 0, "side": "E",
                      "order": order})
        order += 1
    served = [pid for pid, net in enumerate(BALL_NETS) if net == 9]
    return [{"ref": "U1", "slots": slots, "served": served, "noesc": []}]


# ------------------------------------------------------------------------------------------------ unit

def t_unit():
    check("keep: sigma 0, clean -> kept", S.keep_rule(0, 0) == (True, []))
    check("keep: sigma 2 -> fallback sigma", S.keep_rule(2, 0) == (False, ["sigma"]))
    check("keep: violation -> fallback check", S.keep_rule(0, 3) == (False, ["check"]))
    check("keep: no array -> fallback", S.keep_rule(None, 0)[1] == ["no-array"])
    check("keep: a child killed at the backstop -> fallback time-cut", S.keep_rule(0, 0, in_time=False) == (False, ["time-cut"]))
    check("keep: slot layer -> fallback", S.keep_rule(0, 0, slots_ok=False) == (False, ["slot-layer"]))
    check("keep: error -> fallback", S.keep_rule(0, 0, ok=False) == (False, ["error"]))
    t = lambda a, b, f="F": {"net": 1, "layer": 0, "pid": 0, "width": 100, "flags": f, "a": a, "b": b}
    v = {"net": 1, "sid": 0, "x": 5, "y": 5, "dia": 400, "drill": 200, "flags": "F"}
    pre = {"tracks": [t((0, 0), (10, 0)), t((10, 0), (20, 0))], "vias": [v]}
    out = {"tracks": [t((10, 0), (0, 0)), t((10, 0), (20, 0)), t((20, 0), (30, 0))], "vias": [v, dict(v, x=9)]}
    nt, nv, miss = S.routes_minus(out, pre)
    check("routes_minus: new items only, reversed segment matched", len(nt) == 1 and nt[0]["b"] == (30, 0)
          and len(nv) == 1 and nv[0]["x"] == 9 and miss == 0, (nt, nv, miss))
    nt, nv, miss = S.routes_minus({"tracks": out["tracks"][1:], "vias": []}, pre)
    check("routes_minus: a lost pre item is counted", miss == 2, miss)
    from collections import Counter
    base = Counter({("clearance", "T0", "PAD3", "0"): 1})
    union = Counter({("clearance", "T0", "PAD3", "0"): 1, ("clearance", "T5", "T0", "0"): 2})
    check("new_violations: baseline taken out", S.new_violations(union, base)[0] == 2)
    only = {1: [0, 16], 9: [5, 6, 9, 10, 12, 13, 24, 25], 3: [2, 18]}
    ed = {"replace": [[1, 0, 26], [4, 3, 27]], "drop": [[9, 5], [9, 6], [9, 9], [9, 10], [9, 12], [9, 13]]}
    new, st = S.apply_only_edits(only, ed)
    check("only edits: replace in place, drop, unlisted counted", new[1] == [26, 16] and new[9] == [24, 25]
          and new[3] == [2, 18] and st["replaced"] == 1 and st["dropped"] == 6 and st["unlisted"] == 1, (new, st))
    new2, st2 = S.apply_only_edits({9: [5, 24]}, {"replace": [], "drop": [[9, 5]]})
    check("only edits: a line left with one pad goes", new2 == {} and st2["lines_removed"] == 1)


# ------------------------------------------------------------------------------------------------ synthetic slots

def t_synth(tmp):
    d = os.path.join(tmp, "synth")
    testkeep.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    bp = synth_board(os.path.join(d, "board.pcbr"))
    real = open(bp, "rb").read()
    b0 = pcbr_io.read_board(bp)
    check("synth: fixture parses (pcbr_io)", len(b0["pads"]) == 26 and len(b0["fps"]) == 3)
    sc = S.scan_board(bp)
    check("synth: scan finds array:U1", sc["arrays"] == [(1, "U1")] and S.array_units(sc)[0]["pads"] == 16)
    kept = synth_handover()
    out = os.path.join(d, "s1e")
    h = S.slots_as_pins(bp, kept, out)
    ss = json.load(open(h["slots"], encoding="utf-8"))
    st = h["stats"]
    check("synth: 8 slots, pad ids 26..33 in ball order", ss["slot_of"] == {str(b): 26 + i for i, b in
                                                                             enumerate([0, 1, 2, 3, 4, 7, 8, 11])},
          ss["slot_of"])
    cp = h["s3_board"]
    b1 = pcbr_io.read_board(cp)
    ok = len(b1["pads"]) == 34 and len(b1["fps"]) == 4 and b1["fps"][3]["vip"] and b1["fps"][3]["ref"] == "ESCSLOT:U1"
    for s in kept[0]["slots"]:
        p = b1["pads"][ss["slot_of"][str(s["ball"])]]
        cu = p["cu"][0] if p.get("cu") else None
        ok = ok and p["net"] == s["net"] and (p["x"], p["y"]) == (s["x"], s["y"]) and p["layers"] == [s["layer"]]
        ok = ok and cu is not None and cu["layer"] == s["layer"] and cu["clr"] == 0 and cu["hclr"] == 0 \
            and cu["shape"] == ("C", s["x"], s["y"], S.SLOT_PAD_R)
        ok = ok and b1["pads"][s["ball"]] == b0["pads"][s["ball"]]   # the ball is untouched on the copy
    check("synth: copy parses; each slot pad = ball's net at the slot point, slot layer, C r=1000, clr 0; FP vip 1",
          ok, (len(b1["pads"]), b1["fps"][-1]))
    full = S.only_full(sc)
    check("synth: pins conserved (signal nets 1:1, GND minus 6 served)",
          st["pins_before"] == 24 and st["pins_after"] == 18 and st["replaced"] == 8 and st["dropped"] == 6, st)
    o = S.read_only(h["only_file"])
    no_ball = all(b not in v for v in o.values() for b in range(16) if BALL_NETS[b] != 0)
    slots_in = all(ss["slot_of"][str(s["ball"])] in o[s["net"]] for s in kept[0]["slots"])
    check("synth: s3.only.txt: no escaped / served ball left, each slot in its net's line, GND = J1 + R1",
          no_ball and slots_in and o[9] == [24, 25] and len(o) == len(full), o)
    # ---- the one source hash
    copy = open(cp, "rb").read()
    check("hash: strip(copy) == board.pcbr byte for byte", S.strip_copy(copy) == real)
    tag = S._copy_tag(copy)
    check("hash: tag names the real board", tag["base"] == pcbr_io.fnv1a64_bytes(real) and tag["pads"] == 26
          and tag["fps"] == 3 and tag["slots"] == 8, tag)
    h_copy, h_real = pcbr_io.fnv1a64_bytes(copy), pcbr_io.fnv1a64_bytes(real)
    check("hash: copy and board hashes differ", h_copy != h_real and h_copy == h["s3_hash"])
    rt = os.path.join(d, "detail.routes")
    with open(rt, "w", encoding="ascii", newline="\n") as f:
        f.write("PCBR-ROUTES 1\nSOURCE %s\nSTAGE detail\nT 1 0 0 100000 - %d %d %d %d\nOPEN 2 strict-fail\nEND\n"
                % (h_copy, int(12.1 * MM), int(8.5 * MM), 30 * MM, int(8.5 * MM)))
    body0 = open(rt, "rb").read()
    r1 = S.restore_source(rt, cp, bp)
    body1 = open(rt, "rb").read()
    check("hash: restore rewrites SOURCE copy -> board", r1["changed"] and pcbr_io.read_routes(rt)["source"] == h_real)
    check("row: OPEN nets carrying kept escape copper (net 2 has a slot; S5 will skip it)",
          S.open_nets_with_escapes(rt, h["slots"]) == [2])
    check("hash: restore changes the SOURCE line only",
          body0.replace(h_copy.encode(), h_real.encode()) == body1 and body0.count(h_copy.encode()) == 1)
    check("hash: restore is idempotent", S.restore_source(rt, cp, bp)["changed"] is False and open(rt, "rb").read() == body1)
    with open(rt, "wb") as f:
        f.write(body0.replace(h_copy.encode(), b"0123456789abcdef"))
    check("hash: a routes file from another board is refused", raises(lambda: S.restore_source(rt, cp, bp), S.SourceError))
    bad = os.path.join(d, "board_mod.pcbr")
    with open(bad, "wb") as f:
        f.write(real.replace(b"NET 3 S3 0 -1 S", b"NET 3 S3 0 5 S"))
    with open(rt, "wb") as f:
        f.write(body0)
    check("hash: restore against a board the copy was not made from is refused",
          raises(lambda: S.restore_source(rt, cp, bad), S.SourceError))
    check("hash: a copy of a copy is refused", raises(lambda: S.make_s3_board(cp, ss, os.path.join(d, "x.pcbr")),
                                                     S.SourceError))
    # vcap rerun: board_v.pcbr differs from board.pcbr in NET vcap only; the copy is made again from board_v
    bv = os.path.join(d, "board_v.pcbr")
    bvd = real.replace(b"NET 3 S3 0 -1 S", b"NET 3 S3 0 0 S").replace(b"NET 4 S4 0 -1 S", b"NET 4 S4 0 0 S")
    with open(bv, "wb") as f:   # 丙-10: both NET lines really change (the first replace was a no-op before)
        f.write(bvd)
    check("hash: the vcap fixture differs from board.pcbr in exactly two NET lines",
          [i for i, (x, y) in enumerate(zip(real.splitlines(), bvd.splitlines())) if x != y].__len__() == 2)
    cpv = os.path.join(d, "board_v_s3.pcbr")
    hv_copy, hv = S.make_s3_board(bv, ss, cpv)
    with open(rt, "wb") as f:
        f.write(body0.replace(h_copy.encode(), hv_copy.encode()))
    rv = S.restore_source(rt, cpv, bv)
    check("hash: vcap board -> its own copy; restore gives board_v's hash", rv["to"] == hv == pcbr_io.fnv1a64_file(bv)
          and hv != h_real and S.strip_copy(open(cpv, "rb").read()) == open(bv, "rb").read())
    with open(rt, "wb") as f:
        f.write(body0.replace(h_copy.encode(), hv_copy.encode()))
    check("hash: board_v's copy cannot restore to board.pcbr", raises(lambda: S.restore_source(rt, cpv, bp), S.SourceError))
    short = os.path.join(d, "board_short.pcbr")   # 丙-10: pad 25 (R1.1) and its CU / MASK lines really removed
    with open(short, "wb") as f:
        f.write(b"".join(ln for ln in real.splitlines(True)
                         if not (ln.startswith(b"PAD 25 ") or ln.startswith(b"CU P 25 ") or ln.startswith(b"MASK 25 "))))
    check("hash: a board with other pad counts is refused (the slot set as made; the board now has 25 pads)",
          len(S.scan_board(short)["pads"]) == 25
          and raises(lambda: S.make_s3_board(short, ss, os.path.join(d, "y.pcbr")), S.SourceError))
    k2 = synth_handover()
    k2[0]["slots"][0]["layer"] = 2
    check("slots: a slot on a role-P layer is refused", raises(lambda: S.slot_set(sc, k2), ValueError))
    k3 = synth_handover()
    k3[0]["slots"][0]["net"] = 5
    check("slots: a SLOT whose net is not the ball's is refused", raises(lambda: S.slot_set(sc, k3), ValueError))
    # a step-2 ONLY list as input (GND carries far pads and anchors; net 8 not listed)
    o2 = {n: list(v) for n, v in S.only_full(sc).items() if n != 8}
    h2 = S.slots_as_pins(bp, synth_handover(), os.path.join(d, "s1e2"), only=o2)
    check("synth: with a given ONLY list, an unlisted net stays unlisted", 8 not in h2["only"] and
          h2["stats"]["unlisted"] == 1 and h2["stats"]["replaced"] == 7, h2["stats"])
    return bp


# ------------------------------------------------------------------------------------------------ leak (fake runner)

class FakeRunner:
    """Stands in for run_child: records every call and writes plausible child outputs. Per array (cfg[ref]): slots,
    served, sigma_real, viol, delay / timeout (the planner), no_array; wall stops (code check 甲-1): `rounds` = the
    planner's summary.rounds (e.g. [{"round": 1, "rust_s": 181.0}, {"round": 2, "rust_s": 20.0}]), `plan_wall` = 1
    writes the kept round's escape_report.txt with ARRAY wall_stop=1, `wall` = 1 writes it in the stage's realisation."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.calls = []

    def __call__(self, cmd, env, timeout, log_path):
        S.leak_guard(cmd, env)                      # the real guard runs as in run_child
        self.calls.append((list(cmd), dict(env)))
        names = [os.path.basename(str(c)).lower() for c in cmd]
        if "plan_escape.py" in names:
            i = names.index("plan_escape.py")
            pd = cmd[i + 3]
            ref = cmd[cmd.index("--arrays") + 1]
            c = self.cfg.get(ref, {})
            if c.get("timeout"):
                return -9, timeout, True
            if c.get("delay"):   # a slow planner: finishes after `delay` s, or is killed at the backstop (as run_child)
                if c["delay"] > timeout:
                    time.sleep(timeout)
                    return -9, timeout, True
                time.sleep(c["delay"])
            rows = [] if c.get("no_array") else [{"ref": ref, "sigma": c.get("sigma", 0), "violations": 0}]
            rounds = c.get("rounds", [{"round": 1, "plan_s": 0.0, "rust_s": 0.5, "failed": 0}])
            with open(os.path.join(pd, "rows.json"), "w") as f:
                json.dump({"summary": {"rounds": rounds, "kept_round": len(rounds)}, "rows": rows}, f)
            with open(os.path.join(pd, "escape_plan.txt"), "w") as f:
                f.write("PCBR-ESCPLAN 1\nEND\n")
            with open(os.path.join(pd, "escape_report.txt"), "w") as f:
                f.write("ESCRES 1\nARRAY 0 wall_stop=%d\nRESULT x\nEND\n" % c.get("plan_wall", 0))
            return 0, 0.01, False
        if cmd[1] == "escape":
            board, plan, outp = cmd[2], cmd[3], cmd[4]
            pre = pcbr_io.read_routes(cmd[cmd.index("--pre") + 1])
            rep = cmd[cmd.index("--report") + 1]
            ad = os.path.dirname(os.path.dirname(plan))
            ref = [r for r in self.cfg if ad.endswith("_" + r)][0]
            c = self.cfg[ref]
            new_t = [{"net": s["net"], "layer": s["layer"], "pid": 0, "width": 100000, "flags": "F",
                      "a": (int(11.5 * MM), s["y"]), "b": (s["x"], s["y"])} for s in c["slots"]]
            r = {"stage": "escape", "tracks": pre["tracks"] + new_t, "vias": pre["vias"], "open": [], "stats": {}}
            pcbr_io.write_routes(outp, r, pcbr_io.fnv1a64_file(board))
            with open(outp, "r", encoding="ascii") as f:
                body = f.read()
            ho = "".join("SLOT %d %d %d %d %d 0 E %d\n" % (s["ball"], s["net"], s["layer"], s["x"], s["y"], k)
                         for k, s in enumerate(c["slots"])) + "".join("SERVED %d\n" % p for p in c["served"])
            with open(outp, "w", encoding="ascii", newline="\n") as f:
                f.write(body.replace("END\n", ho + "END\n"))
            sig = c.get("sigma_real", 0)
            with open(rep, "w") as f:
                f.write("ESCRES 1\n" + "".join("ESC 0 %d %s 0 1\n" % (k, "fail" if k < sig else "ok")
                                               for k in range(len(c["slots"])))
                        + "ARRAY 0 wall_stop=%d\nRESULT x\nEND\n" % c.get("wall", 0))
            return (1 if sig else 0), 0.01, False
        if cmd[1] == "check":
            rp = cmd[cmd.index("--report") + 1]
            ad = os.path.dirname(rp)
            ref = [r for r in self.cfg if ad.endswith("_" + r)][0]
            n = self.cfg[ref].get("viol", 0) if os.path.basename(cmd[3]) == "union.routes" else 0
            with open(rp, "w") as f:
                f.write("".join("VIOL clearance T%d PAD3 0\n" % k for k in range(n)) + "RESULT x\n")
            return (1 if n else 0), 0.01, False
        raise AssertionError("unexpected child %r" % cmd)


def t_leak(tmp, bp):
    saved = dict(os.environ)
    try:
        os.environ.update({"PCBR_HUMAN_REF": "1", "PCBR_ESC_A17": "1", "PCBR_TARGETS": "x", "PCBR_JUDGE_EXTRAS": "1",
                           "PCBR_ROLE_HUMAN": "1", "MY_VERDICT": "1"})
        env = S.child_env("C:\\x\\pcbr.exe")
        check("leak: child_env drops the human and judge keys", not any(k in env for k in (
            "PCBR_HUMAN_REF", "PCBR_ESC_A17", "PCBR_TARGETS", "PCBR_JUDGE_EXTRAS", "PCBR_ROLE_HUMAN", "MY_VERDICT"))
            and env["OPENBLAS_NUM_THREADS"] == "1" and env["PCBR_CHECK_EXE"] == "C:\\x\\pcbr.exe")
        py = sys.executable
        check("leak: guard refuses the planner's judge step",
              raises(lambda: S.leak_guard([py, "-I", S.PLANNER, "judge", "a", "b"], env), S.LeakError))
        check("leak: guard refuses the planner's plan step (only run is allowed)",
              raises(lambda: S.leak_guard([py, "-I", S.PLANNER, "plan", "a", "b"], env), S.LeakError))
        check("leak: guard refuses --judge-dir",
              raises(lambda: S.leak_guard([py, "x.py", "--judge-dir", "d"], env), S.LeakError))
        check("leak: guard refuses PCBR_HUMAN_REF in a child env",
              raises(lambda: S.leak_guard(["pcbr", "check", "b"], dict(env, PCBR_HUMAN_REF="1")), S.LeakError))
        check("leak: A's guard (ingest) refuses a human.routes argument",
              raises(lambda: S.leak_guard(["pcbr", "check", "board.pcbr", "C:\\w\\human.routes"], env), S.LeakError))
        # run_escfirst end to end, fake children: U1 kept
        wd = os.path.join(tmp, "leak_wd")
        testkeep.rmtree(wd, ignore_errors=True)
        os.makedirs(wd)
        shutil.copyfile(bp, os.path.join(wd, "board.pcbr"))
        open(os.path.join(wd, "human.routes"), "w").write("PCBR-ROUTES 1\nEND\n")   # must never be seen
        k = synth_handover()[0]
        fake = FakeRunner({"U1": {"slots": k["slots"], "served": k["served"]}})
        real_run = S.run_child
        S.run_child = fake
        try:
            res = S.run_escfirst(wd, exe="C:\\x\\pcbr.exe", stage_limit_s=60)
        finally:
            S.run_child = real_run
        planner = [c for c in fake.calls if any(os.path.basename(str(x)) == "plan_escape.py" for x in c[0])]
        steps = set(c[0][c[0].index(S.PLANNER) + 1] for c in planner)
        check("leak: run_escfirst called the planner once per array, step `run` only", len(planner) == 1 and steps == {"run"},
              steps)
        bad = [(c[0], k_) for c in fake.calls for k_ in c[1] if any(w in k_.upper() for w in ("HUMAN", "JUDGE", "TARGETS",
                                                                                               "VERDICT", "ESC_A17"))]
        check("leak: no child env carries a human / judge key", not bad, bad[:2])
        check("leak: no child argv names judge, --judge-dir or human.routes",
              not any(str(a).lower() in ("judge", "--judge-dir") or "human" in os.path.basename(str(a)).lower()
                      for c in fake.calls for a in c[0][1:]))
        ind = os.path.join(wd, "s1e", "in", "leak_wd")
        check("leak: the planner's board dir holds board.pcbr only", sorted(os.listdir(ind)) == ["board.pcbr"])
        rec = res["record"]
        check("stage: U1 kept with fake children; copy, ONLY list and kept copper returned",
              rec["kept"] == 1 and res["s3_board"] and res["only_file"] and res["kept_routes"]
              and len(pcbr_io.read_routes(res["kept_routes"])["tracks"]) == 8, rec)
        kr = pcbr_io.read_routes(res["kept_routes"])
        check("stage: kept copper carries the real board's hash", kr["source"] == pcbr_io.fnv1a64_file(bp))
        check("stage: record fields", set(["arrays", "tried", "kept", "fell_back", "seconds", "per_array"]) <= set(rec)
              and rec["per_array"][0]["sigma"] == 0 and rec["per_array"][0]["new_viol"] == 0)
        # fallbacks: sigma, check, planner timeout, no array
        for case, cfg, want in [("sigma", {"sigma_real": 2}, "sigma"), ("check", {"viol": 3}, "check"),
                                ("planner killed at the backstop", {"timeout": True}, "time-cut"),
                                ("no array", {"no_array": True}, "no-array")]:
            fake = FakeRunner({"U1": dict({"slots": k["slots"], "served": k["served"]}, **cfg)})
            S.run_child = fake
            try:
                testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
                res = S.run_escfirst(wd, exe="C:\\x\\pcbr.exe", stage_limit_s=60)
            finally:
                S.run_child = real_run
            r0 = res["record"]["per_array"][0]
            check("stage: %s -> array falls back alone, nothing handed over" % case,
                  res["record"]["kept"] == 0 and want in r0["reasons"] and res["s3_board"] is None
                  and res["kept_routes"] is None and res["only_file"] is None
                  and bool(r0.get("time_cut")) == (want == "time-cut")
                  and res["record"]["time_cuts"] == (1 if want == "time-cut" else 0), r0)
    finally:
        os.environ.clear()
        os.environ.update(saved)


def t_time(tmp):
    """Ruling 1 (11-18): time decides nothing while the stage has backstop room; a cut is marked and gets a control."""
    d = os.path.join(tmp, "time_wd")
    testkeep.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    bp = synth_board(os.path.join(d, "board.pcbr"), j1_array=True)
    sc = S.scan_board(bp)
    check("time: fixture has two arrays, J1 (9 pads) first", [u["ref"] for u in S.array_units(sc)] == ["J1", "U1"])
    k = synth_handover()[0]
    real_run, real_min = S.run_child, S.MIN_START_S
    S.MIN_START_S = 0.05
    try:
        # slow but finishing: J1 takes 3.5 s, more than an equal share of the 6 s backstop (3 s), less than the room
        fake = FakeRunner({"J1": {"slots": [], "served": [], "delay": 3.5}, "U1": {"slots": k["slots"], "served": k["served"]}})
        S.run_child = fake
        res = S.run_escfirst(d, exe="C:\\x\\pcbr.exe", stage_limit_s=6.0)
        rows = {r["ref"]: r for r in res["record"]["per_array"]}
        check("time: a slow array that finishes inside the stage backstop is kept (J1 %.2f s > the old equal share 3 s); "
              "the next array still runs and is kept; no time cut" % rows["J1"]["seconds"],
              rows["J1"]["kept"] and rows["J1"]["seconds"] > 3.0 and rows["U1"]["kept"] and res["record"]["time_cuts"] == 0
              and not rows["J1"]["time_cut"], rows)
        # stuck: J1 would take 5 s; killed at the 1.0 s backstop; U1 has no room left and is not started
        testkeep.rmtree(os.path.join(d, "s1e"), ignore_errors=True)
        fake = FakeRunner({"J1": {"slots": [], "served": [], "delay": 5.0}, "U1": {"slots": k["slots"], "served": k["served"]}})
        S.run_child = fake
        res = S.run_escfirst(d, exe="C:\\x\\pcbr.exe", stage_limit_s=1.0)
        rec = res["record"]
        rows = {r["ref"]: r for r in rec["per_array"]}
        check("time: a stuck array is killed at the backstop and marked (reason time-cut, time_cut text); the array left "
              "without room is marked 'not started'; the record counts 2 time cuts",
              not rows["J1"]["kept"] and rows["J1"]["reasons"][0] == "time-cut" and "killed" in rows["J1"]["time_cut"]
              and not rows["U1"]["kept"] and rows["U1"]["reasons"] == ["time-cut"] and "not started" in rows["U1"]["time_cut"]
              and rec["time_cuts"] == 2 and rec["time_cut_arrays"] == ["J1", "U1"] and res["kept_routes"] is None, rows)
        js = open(os.path.join(d, "s1e", "escfirst.json"), "rb").read()
        S.run_child = FakeRunner({"J1": {"slots": [], "served": []}, "U1": {"slots": k["slots"], "served": k["served"]}})
        ctl = S.control_rerun(d, "J1", exe="C:\\x\\pcbr.exe", backstop_s=60)
        check("time: the alone-rerun control of the cut array (diagnostic): kept alone, its record names the cut it "
              "controls; the stage's own record is unchanged",
              ctl["kept"] and ctl["control_of"]["time_cut"] and open(os.path.join(d, "s1e", "escfirst.json"), "rb").read() == js
              and os.path.exists(os.path.join(d, "s1e", "control_J1", "control.json")), ctl)
        ctl2 = S.control_rerun(d, "U1", exe="C:\\x\\pcbr.exe", backstop_s=60)
        check("time: the control of an array not started reads the copper so far it would have had (its pre.routes) and "
              "is kept alone", ctl2["kept"] and "not started" in ctl2["control_of"]["time_cut"]
              and os.path.exists(os.path.join(d, "s1e", "a01_U1", "pre.routes")), ctl2)
        # code check 乙-1: the cut array is not the first and is killed in its plan step, after copper so far (2 plane
        # tracks given as `pre`, J1 kept before it); its control must start from those 2 tracks, not from none
        testkeep.rmtree(os.path.join(d, "s1e"), ignore_errors=True)
        pre_p = os.path.join(d, "planes.routes")
        pcbr_io.write_routes(pre_p, {"stage": "planes", "open": [], "stats": {}, "vias": [], "tracks": [
            {"net": 9, "layer": 0, "pid": 0, "width": 100000, "flags": "F", "a": (20 * MM, 20 * MM), "b": (21 * MM, 20 * MM)},
            {"net": 9, "layer": 0, "pid": 0, "width": 100000, "flags": "F", "a": (30 * MM, 15 * MM), "b": (31 * MM, 15 * MM)}]},
            pcbr_io.fnv1a64_file(bp))
        S.run_child = FakeRunner({"J1": {"slots": [], "served": []},
                                  "U1": {"slots": k["slots"], "served": k["served"], "delay": 5.0}})
        res = S.run_escfirst(d, pre=pre_p, exe="C:\\x\\pcbr.exe", stage_limit_s=1.0)
        rows = {r["ref"]: r for r in res["record"]["per_array"]}
        u1_pre = os.path.join(d, "s1e", "a01_U1", "pre.routes")
        check("time (乙-1): U1, second, killed in its plan step: marked; its pre.routes (written before the plan step) holds "
              "the 2 tracks of copper so far",
              rows["J1"]["kept"] and not rows["U1"]["kept"] and "killed at the backstop: plan" in (rows["U1"]["time_cut"] or "")
              and os.path.exists(u1_pre) and len(pcbr_io.read_routes(u1_pre)["tracks"]) == 2, rows)
        S.run_child = FakeRunner({"J1": {"slots": [], "served": []}, "U1": {"slots": k["slots"], "served": k["served"]}})
        ctl3 = S.control_rerun(d, "U1", exe="C:\\x\\pcbr.exe", backstop_s=60)
        cp = os.path.join(d, "s1e", "control_U1", "pre.routes")
        check("time (乙-1): its control starts from the stage's copper so far (2 tracks), not from none, and is kept alone",
              ctl3["kept"] and ctl3["pre_items"] == 2 and len(pcbr_io.read_routes(cp)["tracks"]) == 2, ctl3)
    finally:
        S.run_child, S.MIN_START_S = real_run, real_min


def t_wall(tmp):
    """Code check 甲-1 (director 11-18 16:4x): every wall stop of `pcbr escape` (any planner round, the kept round's
    report, the stage's realisation) marks the array and every later array of the board as a time cut, reason "wall";
    the keep decision is unchanged; the record counts time_cuts and wall_stops."""
    d = os.path.join(tmp, "wall_wd")
    k = synth_handover()[0]
    U1 = {"slots": k["slots"], "served": k["served"]}
    bound = S.WALL_FACTOR * S.ESC_TIME_LIMIT_S
    real_run = S.run_child

    def stage(j1, cfg):
        testkeep.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        synth_board(os.path.join(d, "board.pcbr"), j1_array=j1)
        S.run_child = FakeRunner(cfg)
        try:
            res = S.run_escfirst(d, exe="C:\\x\\pcbr.exe", stage_limit_s=60)
        finally:
            S.run_child = real_run
        return res["record"], {r["ref"]: r for r in res["record"]["per_array"]}
    check("wall: the bound is 2 x --time-limit (escape.rs:1833), 180 s", bound == 180.0)
    # path 1: a wall stop in an earlier planner round only (round 1 at 181 s, round 2 at 20 s), the plan ends with σ 1
    rec, rows = stage(False, {"U1": dict(U1, sigma_real=1, rounds=[{"round": 1, "rust_s": bound + 1, "failed": 3},
                                                                 {"round": 2, "rust_s": 20.0, "failed": 1}])})
    r = rows["U1"]
    check("wall, path 1: a wall stop in planner round 1 (round 2 and the stage clean): U1 marked, reasons wall then "
          "sigma, falls back as before; time_cuts 1, wall_stops 1",
          r["wall_rounds"] == [1] and r["wall_realise"] == 0 and r["wall_stops"] == 1 and r["reasons"] == ["wall", "sigma"]
          and not r["kept"] and "planner round(s) 1" in (r["time_cut"] or "") and rec["time_cuts"] == 1
          and rec["time_cut_arrays"] == ["U1"] and rec["wall_stops"] == 1 and rec["wall_stop_arrays"] == ["U1"], r)
    rec, rows = stage(False, {"U1": dict(U1, rounds=[{"round": 1, "rust_s": bound - 1.0, "failed": 0}], plan_wall=1)})
    r = rows["U1"]
    check("wall: the kept round's report says wall_stop=1 (rust_s under the bound): round 1 counted; U1 still kept",
          r["wall_rounds"] == [1] and r["kept"] and r["reasons"] == ["wall"] and rec["time_cuts"] == 1, r)
    # path 2: the stage's realisation stops on the wall with σ 0 and the check fails
    rec, rows = stage(False, {"U1": dict(U1, wall=1, viol=1)})
    r = rows["U1"]
    check("wall, path 2: wall stop in the stage's realisation, σ 0, check fails: marked (reasons wall, check), not kept "
          "as before; time_cuts 1",
          r["wall_realise"] == 1 and r["sigma"] == 0 and r["new_viol"] == 1 and r["reasons"] == ["wall", "check"]
          and not r["kept"] and "realisation" in (r["time_cut"] or "") and rec["time_cuts"] == 1 and rec["wall_stops"] == 1, r)
    # path 3: J1 (first) kept with a wall stop; U1 after it is marked too, and both keep decisions stand
    rec, rows = stage(True, {"J1": {"slots": [], "served": [], "wall": 1}, "U1": dict(U1)})
    j, u = rows["J1"], rows["U1"]
    check("wall, path 3: J1 kept with a wall stop, U1 after it: both marked (U1 'after the wall stop in J1', reason wall), "
          "both still kept; time_cuts 2, time_cut_arrays [J1, U1], wall_stops 1 (J1's own)",
          j["kept"] and u["kept"] and j["reasons"] == ["wall"] and u["reasons"] == ["wall"] and u.get("wall_after") == "J1"
          and "after the wall stop in J1" in (u["time_cut"] or "") and u["wall_stops"] == 0 and rec["time_cuts"] == 2
          and rec["time_cut_arrays"] == ["J1", "U1"] and rec["wall_stops"] == 1 and rec["wall_stop_arrays"] == ["J1"]
          and rec["kept"] == 2, (j, u))
    rec, rows = stage(True, {"J1": {"slots": [], "served": []}, "U1": dict(U1)})
    check("wall: no wall stop anywhere -> no mark, time_cuts 0, wall_stops 0",
          rec["time_cuts"] == 0 and rec["wall_stops"] == 0 and all(not x["time_cut"] for x in rows.values()), rows)
    # P14: each child's argv and env key names (names only) in the record; run_stage keeps the new counts
    names = {x["step"] for x in rec["children"]}
    check("P14: the record lists every child (plan, realise, check-base, check) with argv and env key names, no values",
          names == {"plan", "realise", "check-base", "check"} and len(rec["children"]) == 8
          and all(set(x) == {"ref", "step", "argv", "env_keys"} and all(isinstance(e, str) for e in x["env_keys"])
                  for x in rec["children"]), [(x["ref"], x["step"]) for x in rec["children"]])
    testkeep.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    synth_board(os.path.join(d, "board.pcbr"), j1_array=True)
    S.run_child = FakeRunner({"J1": {"slots": [], "served": [], "wall": 1}, "U1": dict(U1)})
    try:
        st = S.run_stage(d, os.path.join(d, "board.pcbr"), "C:\\x\\pcbr.exe", dict(os.environ))
    finally:
        S.run_child = real_run
    check("wall: run_stage's record carries time_cuts 2, wall_stops 1, wall_stop_arrays [J1], the per-array wall fields "
          "and the children",
          st["ok"] and st["time_cuts"] == 2 and st["wall_stops"] == 1 and st["wall_stop_arrays"] == ["J1"]
          and st["per_array"][1]["wall_after"] == "J1" and st["per_array"][0]["wall_stops"] == 1 and len(st["children"]) == 8,
          {k_: st.get(k_) for k_ in ("ok", "fallback", "time_cuts", "wall_stops", "wall_stop_arrays")})


def t_invariant(tmp):
    """LADDER diff check 丙-D6 (director 11-18 18:3x): after the stage edits the step-2 (S1p) list, S1p's anchor
    invariant is checked again on the merged list with s1_escape's own code. 丙-F1 (director 11-18 19:4x): a violating
    zone net gets its step-2 line back, the other nets' edits and the hand-over stay; only when the invariant still fails
    (or cannot be checked) does run_stage hand nothing over (fallback reason "invariant") and S3 keeps the step-2 list."""
    d = os.path.join(tmp, "inv_wd")
    testkeep.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    bp = synth_board(os.path.join(d, "board.pcbr"))
    b = pcbr_io.read_board(bp)
    key = lambda i: "%s.%s" % (b["fps"][b["pads"][i]["fp"]]["ref"], b["pads"][i]["num"])  # noqa: E731
    gnd = [p for p, n in enumerate(BALL_NETS) if n == 9]
    J19, R11 = 24, 25
    check("invariant: fixture: GND = U1's 6 balls + J1.9 (pid 24) + R1.1 (pid 25), all on F.Cu (role S)",
          [i for i, p in enumerate(b["pads"]) if p["net"] == 9] == gnd + [J19, R11] and key(J19) == "J1.9"
          and key(R11) == "R1.1")
    pj_path = os.path.join(d, "planes.json")

    def planes(resid):
        """planes.json: every GND pad 'root'; `resid` left unconnected by the planner (its residual list)"""
        with open(pj_path, "w", encoding="utf-8") as f:
            json.dump({"human": None, "pad_status": {key(i): "root" for i in gnd + [J19, R11]},
                       "residual": {"list": [{"net": "GND", "pads": [key(i) for i in resid]}]}, "arrays": [], "balls": []}, f)
    # the step-2 list: signal nets whole; GND = ball 5 (its only verified listed pad) + J1.9 + R1.1
    only = {n: v for n, v in S.only_full(S.scan_board(bp)).items() if n != 9}
    only[9] = [gnd[0], J19, R11]
    only_p = S.write_only(os.path.join(d, "s3.only.txt"), only, "S1p stand-in")
    k = synth_handover()[0]
    real_run = S.run_child

    def stage(only_path=only_p):
        S.run_child = FakeRunner({"U1": {"slots": k["slots"], "served": k["served"]}})
        try:
            return S.run_stage(d, bp, "C:\\x\\pcbr.exe", dict(os.environ), only=only_path)
        finally:
            S.run_child = real_run
    sd = os.path.join(d, "s1e")
    HAND = ("s3.only.txt", "board_s3.pcbr", "pre_s3.routes", "escapes_kept.routes", "slots.json")
    sc_ = S.scan_board(bp)
    slot_of = {}   # ball -> its slot pid on the copy (slot_set: pids from the real pad count, by ball order)
    for i_, s_ in enumerate(sorted(k["slots"], key=lambda s: s["ball"])):
        slot_of[s_["ball"]] = len(sc_["pads"]) + i_
    sig_want = {n: [slot_of.get(i, i) for i in v] for n, v in only.items() if n != 9}   # the signal nets, slotted

    def handed(only_path):
        """every hand-over file there, s3_args gives pre_s3 + S1e's list (or the step-2 one when only_file is None)"""
        st_files = all(os.path.exists(os.path.join(sd, f_)) for f_ in ("board_s3.pcbr", "pre_s3.routes", "escapes_kept.routes",
                                                                        "slots.json"))
        a3_ = S.s3_args(d, ["--pre", "planes.routes"], {"PCBR_ONLY": only_path})
        return st_files and a3_[0] == ["--pre", os.path.join(sd, "pre_s3.routes")] and a3_[2] is True
    # 丙-F1, case anchor: the served drop takes ball 5, and J1.9 / R1.1 are in the residual list -> GND gets its step-2
    # line back (ball 5 listed again, its escape copper stays in pre); the signal nets' slots and the hand-over stay
    planes([J19, R11])
    st = stage()
    inv = st.get("invariant") or {}
    ej = json.load(open(os.path.join(sd, "escfirst.json"), encoding="utf-8"))
    m = S.read_only(os.path.join(sd, "s3.only.txt"))
    check("invariant (丙-F1): GND left as J1.9 + R1.1 (no verified pad) after U1's served drops -> GND restored to its "
          "step-2 line (ball 5 + J1.9 + R1.1), not a board fallback: ok, kept 1, no fallback, action restored, restored "
          "[GND anchor balls [5]], invariant_restored 1, final_violations []; S1e's list = the signal nets slotted + GND "
          "as in step 2; every hand-over file there",
          st["ok"] and st["kept"] == 1 and st["fallback"] is None and inv.get("action") == "restored"
          and [(v["net"], v["case"]) for v in inv["violations"]] == [(9, "anchor")] and inv["final_violations"] == []
          and st.get("restored") == [{"net": 9, "name": "GND", "case": "anchor", "balls": [gnd[0]]}]
          and st.get("invariant_restored") == 1 and m.get(9) == [gnd[0], J19, R11]
          and {n: v for n, v in m.items() if n != 9} == sig_want and handed(only_p)
          and st["per_array"][0]["kept"] and st["hand_over"].get("restored_nets") == 1
          and st["hand_over"].get("reverted_dropped") == 6 and st["hand_over"].get("dropped") == 0
          and st["hand_over"].get("replaced") == 8, (st, m))
    check("invariant (丙-F3): escfirst.json's only_edits lists only the edits applied (8 slot replacements, no GND drop); "
          "the reverted ones are under only_edits_reverted (U1's 6 GND drops); the record carries restored and "
          "invariant_restored",
          len(ej["only_edits"]["replace"]) == 8 and ej["only_edits"]["drop"] == []
          and not any(e[0] == 9 for e in ej["only_edits"]["replace"]) and ej["only_edits_reverted"]["replace"] == []
          and sorted(e[1] for e in ej["only_edits_reverted"]["drop"]) == gnd
          and ej["record"]["restored"] == st["restored"] and ej["record"]["invariant_restored"] == 1
          and S.apply_only_edits(only, ej["only_edits"])[0] == m)
    # it holds: R1.1 verified -> GND keeps a verified anchor (R1.1) after the drops
    planes([J19])
    st = stage()
    check("invariant: holds when R1.1 is verified joined: kept 1, no fallback, nothing restored, the hand-over as before "
          "(merged list GND = J1.9 + R1.1)", st["ok"] and st["kept"] == 1 and st["fallback"] is None
          and st["invariant"]["checked"] and st["invariant"]["action"] == "holds" and st["invariant"]["violations"] == []
          and st["restored"] == [] and st["invariant_restored"] == 0 and st["files"]["only_file"]
          and S.read_only(os.path.join(sd, "s3.only.txt"))[9] == [J19, R11]
          and st["per_array"][0]["kept"] and "applied" not in st["hand_over"] and handed(only_p), st)
    # 丙-E1 / 丙-F1 (the checker's probe A): GND listed as {ball 5 (verified), J1.9 (unconnected)}; ball 5 dropped as
    # served would delete the line and leave J1.9 alone, unverified: GND is restored instead of a board fallback
    only_e1 = {**only, 9: [gnd[0], J19]}
    only_e1_p = S.write_only(os.path.join(d, "s3_e1.only.txt"), only_e1, "S1p stand-in, probe A")
    st = stage(only_e1_p)
    inv = st.get("invariant") or {}
    m = S.read_only(os.path.join(sd, "s3.only.txt"))
    check("invariant (probe A, 丙-F1): GND = ball 5 + J1.9, ball 5 served: the invariant fires (case alone) and GND is "
          "restored (ball 5 + J1.9 listed again), kept 1, the signal nets slotted, every hand-over file there",
          st["ok"] and st["kept"] == 1 and st["fallback"] is None and inv.get("action") == "restored"
          and [(v["net"], v["case"]) for v in inv.get("violations") or []] == [(9, "alone")]
          and st["restored"] == [{"net": 9, "name": "GND", "case": "alone", "balls": [gnd[0]]}]
          and m.get(9) == [gnd[0], J19] and {n: v for n, v in m.items() if n != 9} == sig_want and handed(only_e1_p),
          (st, m))
    # every edit reverted (U1 escapes no signal ball here, only its served GND drops): S1e's list file is removed and
    # S3 reads the step-2 list itself (s3_args keeps base_env's PCBR_ONLY), on the copy with pre_s3
    S.run_child = FakeRunner({"U1": {"slots": [], "served": k["served"]}})
    try:
        st = S.run_stage(d, bp, "C:\\x\\pcbr.exe", dict(os.environ), only=only_e1_p)
    finally:
        S.run_child = real_run
    a3 = S.s3_args(d, ["--pre", "planes.routes"], {"PCBR_ONLY": only_e1_p})
    check("invariant (丙-F1): probe A with no slot edits: every edit reverted -> no S1e list file (only_file None), "
          "s3_args: pre_s3, PCBR_ONLY = the step-2 list; kept 1, restored [GND]",
          st["ok"] and st["kept"] == 1 and st["fallback"] is None and st["invariant_restored"] == 1
          and st["files"]["only_file"] is None and not os.path.exists(os.path.join(sd, "s3.only.txt"))
          and a3[0] == ["--pre", os.path.join(sd, "pre_s3.routes")] and a3[1] == {"PCBR_ONLY": only_e1_p}, (st, a3))
    only_e1b_p = S.write_only(os.path.join(d, "s3_e1b.only.txt"), {**only, 9: [gnd[0], R11]}, "probe A, anchor R1.1")
    st = stage(only_e1b_p)
    check("invariant (probe A's twin): the same with R1.1 (verified) in J1.9's place: the pad left alone is verified, so "
          "it holds (kept 1, nothing restored; GND's line is gone from S3's list)", st["ok"] and st["kept"] == 1
          and st["fallback"] is None and st["invariant"]["violations"] == [] and st["invariant_restored"] == 0
          and 9 not in S.read_only(os.path.join(sd, "s3.only.txt")) and handed(only_e1b_p), st)
    # one violating zone net and one fine one: S8 made a zone net (U1's ball 11 slotted, J1.8), listed whole
    d2 = os.path.join(tmp, "inv_wd2")
    testkeep.rmtree(d2, ignore_errors=True)
    os.makedirs(d2)
    bp2 = os.path.join(d2, "board.pcbr")
    with open(bp2, "w", encoding="ascii", newline="\n") as f:
        f.write(open(bp, encoding="ascii").read().replace("NET 8 S8 0 -1 S", "NET 8 S8 0 -1 Z"))
    with open(os.path.join(d2, "planes.json"), "w", encoding="utf-8") as f:
        json.dump({"human": None, "pad_status": {key(i): "root" for i in gnd + [J19, R11]},
                   "residual": {"list": [{"net": "GND", "pads": ["J1.9", "R1.1"]}]}, "arrays": [], "balls": []}, f)
    only2_p = S.write_only(os.path.join(d2, "s3.only.txt"), only, "S1p stand-in, two zone nets")
    S.run_child = FakeRunner({"U1": {"slots": k["slots"], "served": k["served"]}})
    try:
        st = S.run_stage(d2, bp2, "C:\\x\\pcbr.exe", dict(os.environ), only=only2_p)
    finally:
        S.run_child = real_run
    m2 = S.read_only(os.path.join(d2, "s1e", "s3.only.txt"))
    check("invariant (丙-F1): two zone nets, GND violating and S8 fine (listed whole, its ball slotted): only GND is "
          "restored; S8 keeps its slot, U1 stays kept",
          st["ok"] and st["kept"] == 1 and st["per_array"][0]["kept"] and [r_["net"] for r_ in st["restored"]] == [9]
          and m2.get(9) == [gnd[0], J19, R11] and m2.get(8) == [slot_of[11], 23] and st["invariant"]["zone_nets"] == 2,
          (st.get("restored"), m2.get(8), m2.get(9)))
    # a board fallback is left for a list the restore cannot fix (here a step-2 GND line that S1p itself would refuse,
    # J1.9 + R1.1 both unconnected) and for an unreadable planes.json (below); 丙-E2 / 丙-F3: its record and escfirst.json
    only_bad_p = S.write_only(os.path.join(d, "s3_bad.only.txt"), {**only, 9: [J19, R11]}, "an invalid step-2 list")
    planes([J19, R11])
    st = stage(only_bad_p)
    inv = st.get("invariant") or {}
    a3 = S.s3_args(d, ["--pre", "planes.routes"], {"PCBR_ONLY": only_bad_p})
    ej = json.load(open(os.path.join(sd, "escfirst.json"), encoding="utf-8"))
    rj, pa = ej["record"], st["per_array"]
    check("invariant: still violated after the restore -> the whole board falls back (ok, kept 0, kept_by_arrays 1, "
          "fallback 'invariant: 1 zone net(s) still ... GND (anchor)', fallback_reason invariant, every file None, no "
          "hand-over file left, s3_args gives the step-2 args back): %s" % (st.get("fallback") or "")[:90],
          st["ok"] and st["kept"] == 0 and st.get("kept_by_arrays") == 1 and st.get("fallback_reason") == "invariant"
          and "GND (anchor)" in (st.get("fallback") or "") and inv.get("fallback_case") == "violated after the restore"
          and st["restored"] == [] and st["invariant_restored"] == 0
          and all(v is None for v in st["files"].values()) and not any(os.path.exists(os.path.join(sd, f_)) for f_ in HAND)
          and a3 == (["--pre", "planes.routes"], {"PCBR_ONLY": only_bad_p}, False), st)
    check("invariant (丙-E2 / 丙-F3): after the board fallback the record describes no hand-over: U1 kept false, reasons "
          "[invariant], kept_by_rule; kept 0 + fell_back 1 = arrays 1 = tried 1; hand_over {applied: false, withdrawn}; "
          "escfirst.json's only_edits empty, the edits under only_edits_withdrawn; outputs() = escfirst.json only",
          [(a["ref"], a["kept"], a["reasons"], a.get("kept_by_rule")) for a in pa] == [("U1", False, ["invariant"], True)]
          and st["fell_back"] == 1 and st["kept"] + st["fell_back"] == st["arrays"] == st["tried"] == 1
          and st["hand_over"].get("applied") is False and st["hand_over"]["withdrawn"].get("replaced") == 8
          and set(st["hand_over"]) == {"applied", "withdrawn"}
          and rj["kept"] == 0 and rj["fell_back"] == 1 and rj["hand_over"] == st["hand_over"]
          and [(a["kept"], a["reasons"]) for a in rj["per_array"]] == [(False, ["invariant"])]
          and ej["only_edits"] == {"replace": [], "drop": []} and len(ej["only_edits_withdrawn"]["replace"]) == 8
          and len(ej["only_edits_withdrawn"]["drop"]) == 6
          and S.outputs(d) == [os.path.join(d, "s1e", "escfirst.json")], (pa, st["fell_back"], st["hand_over"]))
    NOEDIT = {"replace": [], "drop": []}
    # D5 parity: the same, R1.1 on In2.Cu (role P) only -> pcbr drops it as a pin, so it is no anchor
    planes([J19])
    bp_p = os.path.join(d, "board_p.pcbr")
    txt = open(bp, encoding="ascii").read()
    line = "PAD 25 2 1 9 %d %d smd 0\n" % (20 * MM, 20 * MM)
    check("invariant: fixture: R1.1's PAD line found", line in txt)
    with open(bp_p, "w", encoding="ascii", newline="\n") as f:
        f.write(txt.replace(line, line.replace(" smd 0\n", " smd 2\n")))
    inv_p = S.anchor_invariant(bp_p, {9: [J19, R11]}, NOEDIT, pj_path)
    inv_s = S.anchor_invariant(bp, {9: [J19, R11]}, NOEDIT, pj_path)
    check("invariant: a verified pad with no S layer is no anchor (R1.1 on In2.Cu only: GND violates; on F.Cu: holds)",
          [(v["net"], v["case"]) for v in inv_p["violations"]] == [(9, "anchor")] and inv_s["violations"] == [])
    # 丙-F2: in the alone case the S-layer clause is gone (a lone pad gets no S3 route; only the plane's join counts):
    # GND = ball 5 + R1.1, ball 5 dropped as served -> R1.1 left alone; verified on In2.Cu only: holds; R1.1 unverified
    # (in the residual list): still violates, case alone
    drop5 = {"replace": [], "drop": [[9, gnd[0]]]}
    alone_p = S.anchor_invariant(bp_p, {9: [gnd[0], R11]}, drop5, pj_path)
    planes([J19, R11])
    alone_u = S.anchor_invariant(bp_p, {9: [gnd[0], R11]}, drop5, pj_path)
    planes([J19])
    check("invariant (丙-F2): the alone case has no S-layer clause: R1.1 left alone, verified, on In2.Cu only: holds; "
          "the same pad unverified: violates (alone); the anchor case keeps D5's S-layer test (above)",
          alone_p["violations"] == [] and [(v["net"], v["case"]) for v in alone_u["violations"]] == [(9, "alone")],
          (alone_p, alone_u))
    # a slot pad stands for its ball; a net listed whole needs no anchor
    slot = len(b["pads"])
    rep5 = {"replace": [[9, gnd[0], slot]], "drop": []}
    planes([J19, R11])
    holds = S.anchor_invariant(bp, {9: [gnd[0], J19, R11]}, rep5, pj_path)["violations"] == []
    planes([gnd[0], J19, R11])
    check("invariant: a slot pad stands for its ball (ball 5 -> its slot, + J1.9 + R1.1 unconnected: holds while ball 5 "
          "is verified, violates when it is not)", holds
          and [v["net"] for v in S.anchor_invariant(bp, {9: [gnd[0], J19, R11]}, rep5, pj_path)["violations"]] == [9])
    planes([J19, R11])
    check("invariant: a zone net listed whole needs no verified pad",
          S.anchor_invariant(bp, {9: gnd + [J19, R11]}, NOEDIT, pj_path)["violations"] == [])
    # no planes.json next to the step-2 list: the invariant is not established -> the same fallback
    testkeep.remove(pj_path)
    st = stage()
    check("invariant: no readable planes.json: not established, still a whole-board fallback, no restore (fallback "
          "'invariant: not established ...', every file None, no hand-over file left)",
          st["ok"] and st["kept"] == 0 and st.get("fallback_reason") == "invariant"
          and "not established" in (st.get("fallback") or "") and not st["invariant"]["checked"]
          and st["restored"] == [] and st["invariant_restored"] == 0
          and all(v is None for v in st["files"].values()) and not any(os.path.exists(os.path.join(sd, f_)) for f_ in HAND),
          st)
    # a planes.json that is there but not readable JSON: the same
    with open(pj_path, "w", encoding="utf-8") as f:
        f.write("{not json")
    st = stage()
    check("invariant: planes.json not parseable: the same whole-board fallback ('not established')",
          st["ok"] and st["kept"] == 0 and st.get("fallback_reason") == "invariant"
          and "not established" in (st.get("fallback") or "") and all(v is None for v in st["files"].values()), st)
    testkeep.remove(pj_path)
    # S1p off (no step-2 list): nothing to re-check
    S.run_child = FakeRunner({"U1": {"slots": k["slots"], "served": k["served"]}})
    try:
        st = S.run_stage(d, bp, "C:\\x\\pcbr.exe", dict(os.environ))
    finally:
        S.run_child = real_run
    check("invariant: without a step-2 list (S1p off or fell back) there is no S1p invariant: no check, kept 1",
          st["ok"] and st["kept"] == 1 and "invariant" not in st and st["fallback"] is None, st)
    import re
    src = open(os.path.join(HERE, "s1_escape.py"), encoding="utf-8").read()
    check("invariant: s1_escape.py neither imports nor calls s1_chain (the rungs' code paths stay disjoint)",
          not re.search(r"^\s*(import|from)\s+s1_chain|import_module\(|s1_chain\.\w+\s*\(", src, re.M)
          and "s1_chain" not in sys.modules)


# ------------------------------------------------------------------------------------------------ stored M6 outputs

STORED_KEEP = {   # σ = 0 and no escape violation, from rows.json (E1_READOUT.md §2 table, plus the other arrays)
    "H01": {"P1", "P2", "J15", "IC5"}, "H02": {"J18", "U4"},
    "H07": {"U19", "U2", "U1", "U7", "U9", "U8", "U20", "U10", "U11"}, "H13": {"U1"}, "H15": set(), "H18": set(),
    "H20": {"U1", "U2"}, "H21": {"U2", "U10"}, "H22": {"U3", "U4"}}


def t_stored(root, tmp):
    for h in sorted(STORED_KEEP):
        d = os.path.join(root, "rows", h)
        j = json.load(open(os.path.join(d, "rows.json"), encoding="utf-8"))
        dec = S.keep_rule_stored_rows(j["rows"])
        kept = {r for r, (k, _) in dec.items() if k}
        check("stored %s: keep rule keeps %s" % (h, sorted(STORED_KEEP[h])), kept == STORED_KEEP[h], sorted(kept))
        rep = S.read_esc_report(os.path.join(d, "escape_report.txt"))
        sig = {r["aid"]: r["sigma"] for r in j["rows"]}
        check("stored %s: σ from the report = rows.json σ per array" % h,
              all(rep["sigma"].get(a, 0) == s for a, s in sig.items()), (dict(rep["sigma"]), sig))
    # H20: both arrays kept -> slots_as_pins on the stored board and escapes
    rd = [x for x in os.listdir(os.path.join(root, "router_dirs")) if x.startswith("H20")][0]
    bp = os.path.join(root, "router_dirs", rd, "board.pcbr")
    ho = S.handover_lines(os.path.join(root, "rows", "H20", "escape.routes"))
    sc = S.scan_board(bp)
    kept = [{"ref": "U1+U2", "slots": ho["slots"], "served": ho["served"], "noesc": ho["noesc"]}]
    t0 = time.time()
    h = S.slots_as_pins(bp, kept, os.path.join(tmp, "stored_h20"), scan=sc)
    st = h["stats"]
    check("stored H20: 265 slots, 162 served balls dropped, pins conserved",
          st["slots"] == 265 and st["served_dropped"] == 162 and st["replaced"] == 265
          and st["pins_after"] == st["pins_before"] - st["dropped"], st)
    real = open(bp, "rb").read()
    copy = open(h["s3_board"], "rb").read()
    check("stored H20: copy strips to board.pcbr; tag base = escape.routes SOURCE",
          S.strip_copy(copy) == real and S._copy_tag(copy)["base"] == pcbr_io.read_routes(
              os.path.join(root, "rows", "H20", "escape.routes"))["source"])
    b1 = pcbr_io.read_board(h["s3_board"])
    check("stored H20: copy parses (pcbr_io), %d + 265 pads (%.1fs)" % (len(sc["pads"]), time.time() - t0),
          len(b1["pads"]) == len(sc["pads"]) + 265)
    return h


def t_ht(root, tmp):
    n = 0
    bad = []
    for d in sorted(os.listdir(root)):
        bp = os.path.join(root, d, "board.pcbr")
        if not os.path.exists(bp):
            continue
        sc = S.scan_board(bp)
        us = S.array_units(sc)
        if not us:
            continue
        fid = us[0]["fids"][0]
        lay = min(l for l, r in sc["layers"].items() if r == "S")
        balls = [p for p, x in sorted(sc["pads"].items()) if x["fid"] == fid and x["net"]][:5]
        slots = [{"ball": p, "net": sc["pads"][p]["net"], "layer": lay, "x": sc["pads"][p]["x"] + 7000,
                  "y": sc["pads"][p]["y"], "fid": fid, "side": "E", "order": i} for i, p in enumerate(balls)]
        ss = S.slot_set(sc, [{"ref": us[0]["ref"], "slots": slots, "served": []}])
        cp = os.path.join(tmp, "ht_copy.pcbr")
        try:
            hc, hr = S.make_s3_board(bp, ss, cp)
            rt = os.path.join(tmp, "ht.routes")
            open(rt, "w").write("PCBR-ROUTES 1\nSOURCE %s\nSTAGE detail\nEND\n" % hc)
            S.restore_source(rt, cp, bp)
            ok = pcbr_io.read_routes(rt)["source"] == hr == sc["hash"]
        except Exception as e:  # noqa: BLE001
            ok = False
            bad.append((d[:3], repr(e)))
        if not ok and not bad:
            bad.append(d[:3])
        n += 1
    check("ht: copy / strip / restore round trip on %d stored HT S0 boards with arrays" % n, n >= 30 and not bad, bad)


def t_smoke(root, tmp, exe):
    """One array of H21 (U10) with the real exe; pre = the stored escapes of H21 U2 (items inside U2's box + 1 mm)."""
    rd = [x for x in os.listdir(os.path.join(root, "router_dirs")) if x.startswith("H21")][0]
    wd = os.path.join(tmp, "smoke", rd)
    testkeep.rmtree(os.path.join(tmp, "smoke"), ignore_errors=True)
    os.makedirs(wd)
    shutil.copyfile(os.path.join(root, "router_dirs", rd, "board.pcbr"), os.path.join(wd, "board.pcbr"))
    bp = os.path.join(wd, "board.pcbr")
    sc = S.scan_board(bp)
    esc = os.path.join(root, "rows", "H21", "escape.routes")
    r = pcbr_io.read_routes(esc)
    ho = S.handover_lines(esc)
    fid_u2 = [f for f, x in sc["fps"].items() if x["ref"] == "U2"][0]
    box = [list(map(int, l.split()[2:6])) for l in ho["array"] if int(l.split()[1]) == fid_u2][0]
    m = 1_000_000
    inb = lambda x, y: box[0] - m <= x <= box[2] + m and box[1] - m <= y <= box[3] + m
    pre = {"stage": "pre", "tracks": [t for t in r["tracks"] if inb(*t["a"]) and inb(*t["b"])],
           "vias": [v for v in r["vias"] if inb(v["x"], v["y"])], "open": [], "stats": {}}
    pp = os.path.join(tmp, "smoke", "pre_u2.routes")
    pcbr_io.write_routes(pp, pre, sc["hash"])
    t0 = time.time()
    res = S.run_escfirst(wd, exe=exe, pre=pp, arrays=["U10"], log=print)
    a = res["record"]["per_array"][0]
    print("   smoke U10:", json.dumps(a))
    check("smoke H21 U10: planner + realise --pre + check ran, pre items passed through", a["sigma"] is not None
          and a["new_viol"] is not None and "error" not in a["reasons"], a)
    check("smoke H21 U10: kept (σ 0, clean) as the stored run had it", a["kept"], a)
    if not a["kept"]:
        return
    # the copy accepts the kept escapes as the board does: same violations of `pcbr check`
    kr = res["kept_routes"]
    rep = {}
    for tag, b in (("board", bp), ("copy", res["s3_board"])):
        rp = os.path.join(tmp, "smoke", "chk_%s.txt" % tag)
        p = subprocess.run([exe, "check", b, kr, "--report", rp], capture_output=True, text=True)
        rep[tag] = (p.returncode, S.read_viol(rp), p.stderr.strip()[-200:])
    check("smoke: `pcbr check` of the kept escapes: copy == board (the slot pads add no violation)",
          rep["board"][0] in (0, 1) and rep["board"][1] == rep["copy"][1], (rep["board"][0], rep["copy"][0],
                                                                            sum(rep["board"][1].values()),
                                                                            sum(rep["copy"][1].values())))
    p = subprocess.run([exe, "info", res["s3_board"]], capture_output=True, text=True)
    print("   pcbr info copy:", p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr.strip()[-300:])
    check("smoke: `pcbr info` reads the copy", p.returncode == 0)
    print("   smoke seconds %.1f" % (time.time() - t0))


def main(argv):
    opts = {}
    i = 1
    while i < len(argv):
        opts[argv[i][2:]] = argv[i + 1]
        i += 2
    testkeep.start("test_s1_escape", opts.get("tmp"))
    tmp = opts.get("tmp") or os.path.join(HERE, "_tmp_s1e")
    os.makedirs(tmp, exist_ok=True)
    t_unit()
    bp = t_synth(tmp)
    t_leak(tmp, bp)
    t_time(tmp)
    t_wall(tmp)
    t_invariant(tmp)
    if opts.get("stored"):
        t_stored(opts["stored"], tmp)
    if opts.get("ht"):
        t_ht(opts["ht"], tmp)
    if opts.get("exe") and opts.get("stored"):
        t_smoke(opts["stored"], tmp, opts["exe"])
    n_ok = sum(1 for _, ok in RESULTS if ok)
    print("RESULT %d of %d passed" % (n_ok, len(RESULTS)))
    return 0 if n_ok == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
