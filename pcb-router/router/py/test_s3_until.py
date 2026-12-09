"""PCBR_S3R_UNTIL (design\\H_S3RUNTIL_DESIGN_20261121.md section 9: U1-U14; py\\s3_rounds.py run(until=True), pipeline.py
_s3r_until / _until_sig). Fakes only: no pcbr, no KiCad, no box, no real board. Nothing is deleted: every case has its
own directory under --tmp.

  venv python -I wrap.py <harness> test_s3_until.py --tmp <dir> --harness <harness> [--old <py dir of 9e5c0a1>]

A (U1-U9). s3_rounds.run with a fake `pcbr detail` and a fake clock (R.time: the fake run_router advances it by the wall
   it returns): the gain test, planned, the residue floor, the time rule (a grid), the ceiling, GIVEBACK last and its
   room, the SPN knob. Fixtures: test_s3_rounds' make_case / fake_detail / call_run, copied (that file runs at import),
   and test_s3_giveback's (import test_s3_giveback as G).
B (U10-U13). pipeline.run_board with test_s3_giveback's fakes (G.pipeline_run): the record, the signature and its knob
   tokens, part B (round 1's PCBR_NEGFRAC), part C (PCBR_S3_SFSWEEP on every pcbr detail call), the leak guard.
C (U14, --old). Off = 9e5c0a1: G.run_arm on the old and this py dir, S1e BALL + S3R + GIVEBACK on: every call, stages.json,
   pipeline.json, row.json, the row and every .routes / .txt file identical; control: UNTIL=1 differs.
D (U15). Merged layer roles (PCBR_ROLES=merged): fixtures whose In2.Cu is a plane by the interim rule and a routing layer
   by the merged one (roles_board; under --tmp\\until_*\\roles_fx, also the boards of the pcbr identity run); with --old
   part C's comparison on the merged fixture with PCBR_ROLES=merged (this file's arm: G.arm_main with S0's board =
   --board)."""
import json
import os
import re
import sys
import time

ARGS = sys.argv[1:]


def _opt(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else None


TMPBASE, OLD = _opt("--tmp"), _opt("--old")
PY = os.path.dirname(os.path.abspath(__file__))
if _opt("--arm") and __name__ == "__main__":
    # U15's arm: test_s3_giveback's arm (G.arm_main: run_board with its fakes and a fixed clock on the py dir --arm) with
    # S0's board = --board instead of test_s1_escape's synthetic board; G (this dir's) puts the py dir first on sys.path
    import importlib.util
    import shutil
    _sp = importlib.util.spec_from_file_location("test_s3_giveback", os.path.join(PY, "test_s3_giveback.py"))
    G = importlib.util.module_from_spec(_sp)
    sys.modules["test_s3_giveback"] = G
    _sp.loader.exec_module(G)
    import test_s1_escape as TE  # noqa: E402  (the --arm py dir's)
    _BD = os.path.abspath(_opt("--board"))
    TE.synth_board = lambda path, j1_array=False: shutil.copyfile(_BD, path)
    sys.exit(G.arm_main())
sys.path.insert(0, PY)
for _k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(_k)
TMP = os.path.abspath(os.path.join(TMPBASE or os.path.join(PY, "_tmp_until"), "until_%d" % int(time.time())))
os.makedirs(TMP, exist_ok=True)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")
import pcbr_io  # noqa: E402
import s3_rounds as R  # noqa: E402
import test_s3_giveback as G  # noqa: E402  (its main() runs only as __main__; it reads --tmp / --harness / --old too)

REAL_TIME = R.time
FAIL = []
NCHK = [0]
T0 = time.time()
MM = 1_000_000


def check(name, cond, info=None):
    NCHK[0] += 1
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
        if info is not None:
            print("     " + str(info)[:1500])
    return cond


def raw(path):
    with open(path, "rb") as f:
        return f.read()


def lines(path, kw):
    return [ln for ln in raw(path).decode("ascii").splitlines() if ln.split(" ", 1)[0] == kw]


def fnv(path):
    return pcbr_io.fnv1a64_file(path).lower()


# ================================================================ A. fixtures (test_s3_rounds' make_case / fake_detail)
def tr(net, flags, x, y, layer=0):
    return {"net": net, "layer": layer, "pid": 0, "width": 100000, "flags": flags, "a": (x, y), "b": (x + MM // 2, y)}


def via(net, flags, x, y):
    return {"net": net, "sid": 0, "x": x, "y": y, "dia": 400000, "drill": 200000, "flags": flags}


def nets_n(n):
    """n two-pad signal nets, all open `time` with one open connection after round 1."""
    return [(i, "S", 2, "time", 1) for i in range(1, n + 1)]


def make_case(name, nets):
    """test_s3_rounds.make_case: board.pcbr (NET / PAD lines), only.txt, pre.routes (F copper: one track per zone net,
    an escape of net 3) and detail.routes = round 1 (the F copper, one S3 track per net, OPEN lines, STATs with
    open_conn_all)."""
    wd = os.path.join(TMP, "A", name)
    os.makedirs(wd)
    nmax = max(n for n, *_ in nets)
    kd = dict((x[0], x[1]) for x in nets)
    L = ["PCBR 1", "BOARD t", "NET 0 % 0 0 X"] + ["NET %d N%d 0 -1 %s" % (n, n, kd.get(n, "S")) for n in range(1, nmax + 1)]
    pads, pid = {}, 0
    for n, _, np_, _, _ in nets:
        for _ in range(np_):
            L.append("PAD %d 0 %d %d %d %d smd 0" % (pid, pid, n, pid * MM, 0))
            pads.setdefault(n, []).append(pid)
            pid += 1
    board = os.path.join(wd, "board.pcbr")
    with open(board, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(L + ["END"]) + "\n")
    c = {"wd": wd, "board": board, "pads": pads}
    c["only"] = os.path.join(wd, "only.txt")
    with open(c["only"], "w", encoding="ascii", newline="\n") as f:
        f.write("# round 1's list\n")
        for n, _, _, _, _ in nets:
            f.write("ONLY %d %s\n" % (n, " ".join(map(str, pads[n]))))
    ftr = [tr(n, "F", 100 * MM, n * MM) for n, k, *_ in nets if k == "Z"] + [tr(3, "F", 101 * MM, 3 * MM)]
    c["pre"] = os.path.join(wd, "pre.routes")
    pcbr_io.write_routes(c["pre"], {"stage": "pre", "tracks": ftr, "vias": [], "open": [], "stats": {}}, "00000000deadbeef")
    s3t = [tr(n, "N" if n == 2 else "-", 10 * MM, n * MM) for n, *_ in nets]
    opens = [(n, r) for n, _, _, r, _ in nets if r]
    oc = {n: c_ for n, _, _, r, c_ in nets if r and c_}
    st = [("nets_routed", str(sum(1 for x in nets if not x[3]))), ("nets_open", str(len(opens))),
          ("open_connections", str(sum(oc.values()))), ("open_conn_top", "N6:2"),
          ("open_conn_all", ",".join("%d:%d" % kv for kv in sorted(oc.items())) or "-"),
          ("seconds_work", "700.125"), ("backstop", "0")]
    c["det"] = os.path.join(wd, "detail.routes")
    pcbr_io.write_routes(c["det"], {"stage": "detail", "tracks": ftr + s3t, "vias": [via(1, "-", 12 * MM, MM)], "open": opens,
                                    "stats": R._StatLines(st)}, fnv(board))
    c["r1"] = raw(c["det"])
    return c


def fake_detail(cmd, env, timeout, plan, wall_1=300.0):
    """`pcbr detail <board> <out> ... --pre <pre>` of a round k: the pre items as they are, one new track per ONLY net,
    OPEN lines and STATs per plan[k]: ndone (the first n ONLY nets complete) or frac (that share of them, rounded
    down), open_n (the first n of the nets left get reason `open`, the rest `time`), rc, timeout, wall (seconds; f_est:
    that share of the round's wall estimate 1.3 x wall_1 x tl / 742.5; default 12.5)."""
    out = cmd[3]
    k = int(re.search(r"detail_r(\d+)\.routes$", out).group(1))
    p = plan.get(k, {})
    tl = float(cmd[cmd.index("--time-limit") + 1])
    dt = p["wall"] if "wall" in p else (p["f_est"] * R.S3R_EST * wall_1 * tl / 742.5 if "f_est" in p else 12.5)
    if p.get("timeout"):
        return -9, "", "timeout", float(timeout)
    nets = sorted({int(ln.split()[1]) for ln in raw(env["PCBR_ONLY"]).decode("ascii").splitlines() if ln.startswith("ONLY ")})
    pre = pcbr_io.read_routes(cmd[cmd.index("--pre") + 1])
    tracks, vias = list(pre["tracks"]), list(pre["vias"])
    for i, n in enumerate(nets):
        tracks.append(tr(n, "N" if i == 0 else "-", 50 * MM + k * MM, n * MM))
    nd = p["ndone"] if "ndone" in p else int(len(nets) * p.get("frac", 0.0))
    done = set(nets[:nd])
    left = [n for n in nets if n not in done]
    opn = set(left[:p.get("open_n", 0)])
    oc = {n: 1 for n in left}
    opens = [(n, "open" if n in opn else "time") for n in left]
    st = [("open_connections", str(sum(oc.values())))]
    if env.get("PCBR_OPEN_ALL") == "1":
        st.append(("open_conn_all", ",".join("%d:%d" % kv for kv in sorted(oc.items())) or "-"))
    st += [("seconds_work", "%.3f" % (0.5 * tl)), ("backstop", "0")]
    pcbr_io.write_routes(out, {"stage": "detail", "tracks": tracks, "vias": vias, "open": opens, "stats": R._StatLines(st)},
                         fnv(cmd[2]))
    return p.get("rc", 1 if opens else 0), "RESULT ok\n", "", dt


class Clock:
    """A fake time module for s3_rounds: time() is `t`; the fake run_router advances it by each round's wall."""

    def __init__(self, t=1.0e6):
        self.t = t

    def time(self):
        return self.t


def call_run(c, plan, until=True, until_spn=None, giveback=False, tier="hard", t_board=900.0, wall_1=300.0,
             fake=None, b3=None):
    """s3_rounds.run on case c under a fake clock (t_start = the clock at the call). -> (rec, calls); each call: cmd,
    timeout, env, elapsed (the board's seconds at its start: t_board + clock - t_start)."""
    calls = []
    clk = Clock()
    t_start = clk.t
    fake = fake or (lambda cmd, env, timeout, plan_: fake_detail(cmd, env, timeout, plan_, wall_1))

    def rr(cmd, timeout, env, log, wd_):
        calls.append({"cmd": list(cmd), "timeout": timeout, "env": dict(env), "elapsed": t_board + clk.t - t_start})
        rc, out, err, dt = fake(cmd, env, timeout, plan)
        clk.t += dt
        return rc, out, err, dt

    e1 = {"PCBR_TIER_HARD": "1", "PCBR_S3_WALL": "1", "PCBR_OPEN_ALL": "1", "PCBR_BACKSTOP": "9", "PCBR_ONLY": c["only"]}
    kw = {}
    if giveback:
        kw["giveback"] = True
    if until:
        kw.update(until=True, until_spn=until_spn)
    R.time = clk
    try:
        rec = R.run(c["wd"], "pcbr_fake", 4, b3 or c["board"], c["board"], ["--pre", c["pre"]], e1, tier, True, [], None,
                    wall_1, 742.5, t_start, t_board, 3600, rr, lambda out, b3_, real: None, [], **kw)
    finally:
        R.time = REAL_TIME
    return rec, calls


def ks(calls):
    """The round of each call: k (int) or "gb"."""
    out = []
    for x in calls:
        b = os.path.basename(x["cmd"][3])
        m = re.match(r"detail_r(\d+)\.routes$", b)
        out.append(int(m.group(1)) if m else ("gb" if b == "detail_gb.routes" else b))
    return out


def sp(c, n):
    return os.path.join(c["wd"], "s3r", n)


def ncalls(calls, wd):
    """(argv, timeout, env) of each call, the work dir written WD."""
    return json.loads(json.dumps([(x["cmd"], x["timeout"], x["env"]) for x in calls]).replace(json.dumps(wd)[1:-1], "WD"))


def part_a():
    # ------------------------------------------------------------ U1. no gain, rejected
    plan = {2: {"ndone": 200}, 3: {"ndone": 100}, 4: {"ndone": 0}}
    c0 = make_case("u1_off", nets_n(400))
    rec0, calls0 = call_run(c0, plan, until=False)
    c = make_case("u1", nets_n(400))
    rec, calls = call_run(c, plan)
    check("U1. 400 nets, rounds 2 and 3 accepted, round 4 completes nothing: rounds [2 Y, 3 Y, 4 n no-gain], stop_why "
          "no-gain, rounds_run 3, until true, three processes, no pre_r5",
          [(e["k"], e["accepted"], e["why"]) for e in rec["rounds"]] == [(2, True, None), (3, True, None), (4, False, "no-gain")]
          and rec.get("stop_why") == "no-gain" and rec.get("rounds_run") == 3 and rec.get("until") is True
          and ks(calls) == [2, 3, 4] and not os.path.exists(sp(c, "pre_r5.routes")) and rec["accepted"] == 2, rec)
    check("U1. detail.routes = round 3's composition byte for byte (the off run's, which stops at the S3R_ROUNDS cap); the "
          "off record has no until / stop_why / rounds_run / planned",
          raw(c["det"]) == raw(c0["det"]) and ks(calls0) == [2, 3] and lines(c["det"], "STAT")[-5] == "STAT s3r_rounds 2"
          and not ({"until", "stop_why", "rounds_run"} & set(rec0)) and not any("planned" in e or "gb_room_s" in e for e in rec0["rounds"]),
          (rec0, lines(c["det"], "STAT")[-5:]))
    check("U1. rounds 2 and 3: the same calls (argv, timeout, env; work dir as WD) and entries (planned aside) as the off run",
          ncalls(calls[:2], c["wd"]) == ncalls(calls0, c0["wd"])
          and [{k: v for k, v in e.items() if k != "planned"} for e in rec["rounds"][:2]] == rec0["rounds"],
          (ncalls(calls[:2], c["wd"]), ncalls(calls0, c0["wd"])))

    # ------------------------------------------------------------ U2. no gain, accepted (low-gain)
    c = make_case("u2a", nets_n(400))
    rec, calls = call_run(c, {2: {"ndone": 200}, 3: {"ndone": 100}, 4: {"ndone": 14}})
    e4 = rec["rounds"][-1]
    check("U2. round 4 completes 14 < max(8, 15 %% of 100 planned): composed (s3r_rounds 3), why low-gain, accepted, no "
          "round 5; stop_why no-gain; the record's why low-gain",
          ks(calls) == [2, 3, 4] and e4["k"] == 4 and e4["accepted"] is True and e4["why"] == "low-gain" and e4["planned"] == 100
          and lines(c["det"], "STAT")[-5] == "STAT s3r_rounds 3" and rec["stop_why"] == "no-gain" and rec["why"] == "low-gain"
          and rec["accepted"] == 3 and len(rec["rounds"]) == 3, rec["rounds"])
    c = make_case("u2b", nets_n(400))
    rec, calls = call_run(c, {2: {"ndone": 200}, 3: {"ndone": 100}, 4: {"ndone": 15}, 5: {"ndone": 0}})
    check("U2. one net more (15 of 100): round 4 passes (why None) and round 5 runs",
          ks(calls) == [2, 3, 4, 5] and rec["rounds"][2]["why"] is None and rec["rounds"][3]["why"] == "no-gain", rec["rounds"])
    c = make_case("u2c", nets_n(400))
    rec, calls = call_run(c, {2: {"ndone": 5}, 3: {"ndone": 0}})
    check("U2. round 2 with 5 of 400 completed (>= max(3, 1 %%), < max(8, 60)) still goes to round 3: the gain test starts "
          "at k = 3", ks(calls) == [2, 3] and rec["rounds"][0]["why"] is None and rec["rounds"][0]["accepted"], rec["rounds"])

    # ------------------------------------------------------------ U3. planned
    c = make_case("u3a", nets_n(400))
    rec, calls = call_run(c, {2: {"ndone": 300}, 3: {"ndone": 10, "open_n": 60}, 4: {"ndone": 0}})
    e3 = rec["rounds"][1]
    check("U3. round 3: residue 100, 10 completed, 60 left `open`: planned 40, passes (10 >= max(8, 6)), round 4 runs; "
          "round 2's planned 400",
          e3["residue"] == 100 and e3["planned"] == 40 and e3["why"] is None and ks(calls) == [2, 3, 4]
          and rec["rounds"][0]["planned"] == 400, rec["rounds"])
    c = make_case("u3b", nets_n(400))
    rec, calls = call_run(c, {2: {"ndone": 300}, 3: {"ndone": 10}, 4: {"ndone": 0}})
    e3 = rec["rounds"][1]
    check("U3. the same with reason `time`: planned 100, low-gain, no round 4",
          e3["planned"] == 100 and e3["why"] == "low-gain" and ks(calls) == [2, 3] and rec["stop_why"] == "no-gain", rec["rounds"])

    # ------------------------------------------------------------ U4. few
    c = make_case("u4a", nets_n(400))
    rec, calls = call_run(c, {2: {"ndone": 300}, 3: {"ndone": 81}, 4: {"ndone": 19}})
    check("U4. a residue of 19 at k = 4: why few, no process (calls k 2, 3), stop_why no-gain, rounds_run 2",
          rec["rounds"][-1] == {"k": 4, "residue": 19, "skipped_big": 0, "accepted": False, "why": "few"}
          and ks(calls) == [2, 3] and rec["stop_why"] == "no-gain" and rec["rounds_run"] == 2, rec["rounds"])
    c = make_case("u4b", nets_n(400))
    rec, calls = call_run(c, {2: {"ndone": 395}, 3: {"ndone": 3}})
    check("U4. a residue of 5 at k = 3 runs (the floor 3 for k <= 3, as today)",
          ks(calls) == [2, 3] and rec["rounds"][1]["residue"] == 5 and "rc" in rec["rounds"][1], rec["rounds"])

    # ------------------------------------------------------------ U5. time (fake clock), a grid
    bad, seen_time, seen_ceiling, max_k = [], 0, 0, 0
    for tb in (0.0, 600.0, 1100.0, 1500.0, 1900.0, 2150.0):
        for w1 in (100.0, 300.0, 700.0, 1400.0):
            for f in (0.3, 0.67, 1.0):
                c = make_case("u5_%d_%d_%d" % (tb, w1, f * 100), nets_n(400))
                plan = {k: {"frac": 0.2, "f_est": f} for k in range(2, 10)}
                rec, calls = call_run(c, plan, t_board=tb, wall_1=w1)
                rs_ = rec["rounds"]
                last = rs_[-1]
                ok = all(x["elapsed"] + x["timeout"] + 1300 <= 3600 + 1.0 for x in calls)
                ok &= all(("rc" in e) == (e.get("why") != "no-room") for e in rs_)
                ok &= all(e["avail_s"] >= max(120.0, e["est_s"]) - 0.1 for e in rs_ if "rc" in e)
                ok &= all(e["avail_s"] < max(120.0, e["est_s"]) + 0.1 for e in rs_ if e.get("why") == "no-room")
                ok &= len(calls) == rec["rounds_run"] == sum(1 for e in rs_ if "rc" in e)
                if last.get("why") == "no-room":
                    ok &= rec["stop_why"] == "time"
                    seen_time += 1
                elif rec["stop_why"] == "ceiling":
                    ok &= last["k"] == 8 and len(calls) == 7
                    seen_ceiling += 1
                else:
                    ok = False
                max_k = max(max_k, max([e["k"] for e in rs_ if "rc" in e] or [0]))
                if not ok:
                    bad.append((tb, w1, f, [(e["k"], e.get("why"), e.get("avail_s"), e.get("est_s")) for e in rs_],
                                [(x["elapsed"], x["timeout"]) for x in calls]))
    check("U5. grid (elapsed 0..2150 s before S3R, round 1 wall 100..1400 s, round walls 0.3 / 0.67 / 1.0 x the estimate; "
          "every round passes the gain test): rounds run while avail >= max(120, est), the last entry no-room without a "
          "process and stop_why time (else the ceiling); every started round has elapsed + kill + 1300 <= 3600 (%d time, "
          "%d ceiling, up to k = %d)" % (seen_time, seen_ceiling, max_k), not bad and seen_time > 10 and seen_ceiling > 0
          and max_k == 8, bad[:2])

    # ------------------------------------------------------------ U6. ceiling
    c = make_case("u6", nets_n(400))
    rec, calls = call_run(c, {k: {"frac": 0.2} for k in range(2, 10)}, t_board=0.0, wall_1=100.0)
    check("U6. every round passes the gain test: processes for k = 2 .. 8, none for 9; stop_why ceiling; no round has a "
          "why; rounds_run 7; STAT s3r_rounds 7",
          ks(calls) == list(range(2, 9)) and rec["stop_why"] == "ceiling" and rec["why"] is None and rec["rounds_run"] == 7
          and len(rec["rounds"]) == 7 and all(e["why"] is None and e["accepted"] for e in rec["rounds"])
          and lines(c["det"], "STAT")[-5] == "STAT s3r_rounds 7" and not os.path.exists(sp(c, "pre_r9.routes"))
          and os.path.exists(sp(c, "detail_r8.routes")), rec["rounds"])

    # ------------------------------------------------------------ U7. GIVEBACK last
    c = G.make_case("u7")
    rec, calls = call_run(c, {2: {"done": [2, 8]}, "gb": {"done": [1]}}, giveback=True, b3=c["b3"],
                          fake=lambda cmd, env, timeout, plan_: G.fake_round(cmd, env, timeout, plan_))
    gb = rec.get("giveback") or {}
    check("U7. G's BALL fixture, until + giveback: round 2 (small-gain) then GIVEBACK; the calls end with detail_gb.routes; "
          "GIVEBACK accepted; STAT s3r_giveback; stop_why no-gain, rounds_run 1",
          ks(calls) == [2, "gb"] and gb.get("accepted") is True and any(ln.startswith("STAT s3r_giveback ") for ln in lines(c["det"], "STAT"))
          and rec["stop_why"] == "no-gain" and rec["rounds_run"] == 1 and rec["until"] is True, (rec, ks(calls)))

    # ------------------------------------------------------------ U8. GIVEBACK's room
    def u8(name, tb, until):
        c_ = make_case(name, nets_n(400))
        r_, cl_ = call_run(c_, {2: {"ndone": 100, "wall": 275.0}, 3: {"ndone": 100, "wall": 275.0}, 4: {"ndone": 50, "wall": 10.0}},
                           until=until, giveback=True, t_board=tb, wall_1=300.0)
        return c_, r_, cl_
    gbr = max(R.S3R_MIN_AVAIL, R.S3R_EST * 300.0 * R.round_tl(200) / 742.5)
    c, rec, calls = u8("u8a", 1500.0, True)
    _, rec0, calls0 = u8("u8a_off", 1500.0, False)
    e4 = rec["rounds"][-1]
    check("U8. 400 nets, giveback: round 4 fits avail (%.1f) but not avail - gb_room (%.1f): no round 4 (no-room, "
          "gb_room_s in the entry), stop_why time; GIVEBACK still called (here no-ball: no S1e hand-over)"
          % (e4.get("avail_s", 0), gbr),
          e4["k"] == 4 and e4["why"] == "no-room" and abs(e4.get("gb_room_s", 0) - gbr) < 0.1
          and e4["avail_s"] >= max(120.0, e4["est_s"]) and e4["avail_s"] - e4["gb_room_s"] < max(120.0, e4["est_s"])
          and ks(calls) == [2, 3] and rec["stop_why"] == "time" and (rec.get("giveback") or {}).get("why") == "no-ball", rec)
    check("U8. rounds 2 and 3: timeout and PCBR_BACKSTOP as without until (no gb_room_s in their entries)",
          [(x["timeout"], x["env"]["PCBR_BACKSTOP"]) for x in calls] == [(x["timeout"], x["env"]["PCBR_BACKSTOP"]) for x in calls0]
          and not any("gb_room_s" in e for e in rec["rounds"][:2]), (calls, calls0))
    c, rec, calls = u8("u8b", 1350.0, True)
    e4 = rec["rounds"][2]
    room = e4["avail_s"] - e4["gb_room_s"]
    check("U8. a round 4 that runs: timeout = avail - gb_room (%.1f), PCBR_BACKSTOP = max(1, 0.75 x that / tl)" % room,
          ks(calls)[:3] == [2, 3, 4] and abs(calls[2]["timeout"] - room) < 0.2
          and abs(float(calls[2]["env"]["PCBR_BACKSTOP"]) - max(1.0, 0.75 * calls[2]["timeout"] / e4["tl"])) < 0.01, (e4, calls[2]["timeout"]))

    # ------------------------------------------------------------ U9. until_spn
    c = make_case("u9", nets_n(400))
    rec, calls = call_run(c, {2: {"ndone": 100}, 3: {"ndone": 200}, 4: {"ndone": 0}}, until_spn=3.0, t_board=0.0, wall_1=100.0)
    tls = [float(x["cmd"][x["cmd"].index("--time-limit") + 1]) for x in calls]
    check("U9. until_spn 3.0: round 4 (residue 100) --time-limit = min(495, max(60, 3 x 100)) = 300; rounds 2, 3 as "
          "round_tl (495, 450)", ks(calls) == [2, 3, 4] and tls == [495.0, 450.0, 300.0] and rec["rounds"][2]["tl"] == 300.0, tls)
    c = G.make_case("u9_gb")
    rec, calls = call_run(c, {2: {"done": [2, 8]}, "gb": {"done": [1]}}, until_spn=6.0, giveback=True, b3=c["b3"],
                          fake=lambda cmd, env, timeout, plan_: G.fake_round(cmd, env, timeout, plan_))
    gb = rec.get("giveback") or {}
    check("U9. GIVEBACK with until_spn: its --time-limit is round_tl(candidates)",
          ks(calls) == [2, "gb"] and float(calls[1]["cmd"][calls[1]["cmd"].index("--time-limit") + 1]) == R.round_tl(gb.get("candidates", -1)), gb)

    # ------------------------------------------------------------ U10 (unit). skip
    c = make_case("u10_skip", nets_n(10))
    rec, calls = call_run(c, {}, tier="medium")
    check("U10. skip (not hard tier) with until: ran false, why tier, until true, rounds_run 0, stop_why skip, no process",
          rec == {"ok": True, "ran": False, "until": True, "why": "tier", "s": rec.get("s"), "rounds_run": 0, "stop_why": "skip"}
          and not calls, rec)


# ================================================================ B. pipeline.run_board with G's fakes
TH = G.TH
BASE = dict(TH, PCBR_S3R="1", PCBR_S3R_GIVEBACK="1")
UNTIL = dict(BASE, PCBR_S3R_UNTIL="1")


def det_calls(Rx):
    return [(c_, kw) for c_, kw in Rx["calls"] if G.step(c_) == "pcbr detail"]


def dnames(Rx):
    return [os.path.basename(c_[3]) for c_, _ in det_calls(Rx)]


def envs(Rx, key):
    return [(kw.get("env") or {}).get(key) for _, kw in det_calls(Rx)]


def others_have(Rx, key):
    return [G.step(c_) for c_, kw in Rx["calls"] if G.step(c_) != "pcbr detail" and key in (kw.get("env") or {})]


def part_b():
    import pipeline as P
    Ron = G.pipeline_run("B_on", dict(UNTIL, PCBR_SEED0="1"))
    st = Ron["stages"] or {}
    s3r = st.get("S3r") or {}
    sig = st.get("S3", {}).get("sig", "")
    parts = {"rounds": True, "neg1": "0.7", "sfs": True, "spn": None}
    check("U10. on (S1e BALL + S3R + GIVEBACK + UNTIL, hard tier): run_board ends without an error (the leak guard passed); "
          "pcbr detail = round 1, round 2, GIVEBACK",
          Ron["err"] is None and dnames(Ron) == ["detail.routes", "detail_r2.routes", "detail_gb.routes"], (Ron["tb"], dnames(Ron)))
    check("U10. the S3r record: until true, stop_why no-gain (round 2 small-gain), rounds_run 1, until_parts %s, round 2's "
          "planned; in stages.json, pipeline.json, row.json and the row" % parts,
          s3r.get("until") is True and s3r.get("stop_why") == "no-gain" and s3r.get("rounds_run") == 1
          and s3r.get("until_parts") == parts and s3r["rounds"][0].get("planned") == s3r["rounds"][0]["residue"]
          and all((x or {}).get("until_parts") == parts and (x or {}).get("stop_why") == "no-gain"
                  for x in (((Ron["pipe"] or {}).get("stages") or {}).get("S3r"), ((Ron["rowfile"] or {}).get("pipeline") or {}).get("S3r"),
                            ((Ron["row"] or {}).get("pipeline") or {}).get("S3r"))), s3r)
    check("U11. sig3 has |s3r|gb|until before the arm part (|PCBR_SEED0=1) and the mode part; S3r's = sig3 + |r",
          "|s3r|gb|until|PCBR_SEED0=1" in sig and sig.endswith(P.MODE_SIG) and s3r.get("sig") == sig + "|r", (sig, s3r.get("sig")))
    check("U12. part B: round 1's call has PCBR_NEGFRAC=0.7; round 2's and GIVEBACK's 0.5",
          envs(Ron, "PCBR_NEGFRAC") == ["0.7", "0.5", "0.5"], envs(Ron, "PCBR_NEGFRAC"))
    check("U13. part C: every pcbr detail call (round 1, round 2, GIVEBACK) has PCBR_S3_SFSWEEP=1; no other call has it or "
          "PCBR_NEGFRAC", envs(Ron, "PCBR_S3_SFSWEEP") == ["1", "1", "1"] and not others_have(Ron, "PCBR_S3_SFSWEEP")
          and not others_have(Ron, "PCBR_NEGFRAC"), (envs(Ron, "PCBR_S3_SFSWEEP"), others_have(Ron, "PCBR_S3_SFSWEEP")))
    Rn = G.pipeline_run("B_neg0", dict(UNTIL, PCBR_S3R_UNTIL_NEG1="0"))
    st = Rn["stages"] or {}
    check("U12. PCBR_S3R_UNTIL_NEG1=0 (the main ladder arm): round 1's call has no PCBR_NEGFRAC at all; round 2 and GIVEBACK "
          "0.5; PCBR_S3_SFSWEEP=1 on all three; sig3 |s3r|gb|until:n0; until_parts neg1 None; rounds as with part B on",
          Rn["err"] is None and "PCBR_NEGFRAC" not in (det_calls(Rn)[0][1].get("env") or {})
          and envs(Rn, "PCBR_NEGFRAC") == [None, "0.5", "0.5"] and envs(Rn, "PCBR_S3_SFSWEEP") == ["1", "1", "1"]
          and "|s3r|gb|until:n0|" in st.get("S3", {}).get("sig", "") + "|"
          and (st.get("S3r") or {}).get("until_parts") == dict(parts, neg1=None)
          and (st.get("S3r") or {}).get("stop_why") == "no-gain" and dnames(Rn) == dnames(Ron),
          (Rn["tb"], envs(Rn, "PCBR_NEGFRAC"), st.get("S3", {}).get("sig")))
    Rs = G.pipeline_run("B_sfs0", dict(UNTIL, PCBR_S3R_UNTIL_SFS="0"))
    st = Rs["stages"] or {}
    check("U13. PCBR_S3R_UNTIL_SFS=0: no call has PCBR_S3_SFSWEEP; round 1 still PCBR_NEGFRAC=0.7; sig3 |until:s0",
          Rs["err"] is None and not any(envs(Rs, "PCBR_S3_SFSWEEP")) and not others_have(Rs, "PCBR_S3_SFSWEEP")
          and envs(Rs, "PCBR_NEGFRAC")[0] == "0.7" and "|until:s0|" in st.get("S3", {}).get("sig", "") + "|",
          (envs(Rs, "PCBR_S3_SFSWEEP"), st.get("S3", {}).get("sig")))
    Rr = G.pipeline_run("B_r0", dict(UNTIL, PCBR_S3R_UNTIL_ROUNDS="0"))
    st = Rr["stages"] or {}
    s3r = st.get("S3r") or {}
    check("U10 / U11. PCBR_S3R_UNTIL_ROUNDS=0: s3_rounds.run gets no until (no until / stop_why / rounds_run / planned), "
          "until_parts rounds false; parts B and C still on; sig3 |until:r0",
          Rr["err"] is None and not ({"until", "stop_why", "rounds_run"} & set(s3r)) and "planned" not in s3r["rounds"][0]
          and s3r.get("until_parts") == dict(parts, rounds=False) and envs(Rr, "PCBR_NEGFRAC")[0] == "0.7"
          and envs(Rr, "PCBR_S3_SFSWEEP") == ["1", "1", "1"] and "|until:r0|" in st.get("S3", {}).get("sig", "") + "|", s3r)
    Rg = G.pipeline_run("B_nogb", dict(TH, PCBR_S3R="1", PCBR_S3R_UNTIL="1"))
    Ro = G.pipeline_run("B_off", BASE)
    sg, so = (Rg["stages"] or {}).get("S3", {}).get("sig", ""), (Ro["stages"] or {}).get("S3", {}).get("sig", "")
    check("U11. without GIVEBACK: sig3 has |s3r|until before the mode part; off (UNTIL unset): no |until, no until keys, "
          "no PCBR_NEGFRAC on round 1, no PCBR_S3_SFSWEEP anywhere",
          Rg["err"] is None and "|s3r|until" + P.MODE_SIG in sg and Ro["err"] is None and "|until" not in so
          and not ({"until", "stop_why", "rounds_run", "until_parts"} & set((Ro["stages"] or {}).get("S3r") or {}))
          and envs(Ro, "PCBR_NEGFRAC")[0] is None and not any(envs(Ro, "PCBR_S3_SFSWEEP"))
          and not others_have(Ro, "PCBR_S3_SFSWEEP"), (sg, so))
    # the knob tokens and the switch's conditions (unit)
    saved = dict(os.environ)

    def sig_of(env, tier="hard"):
        for k in [k for k in os.environ if k.startswith("PCBR_S3R")]:
            os.environ.pop(k)
        os.environ.update(env)
        try:
            u = P._s3r_until(tier)
            return u, P._until_sig(u)
        finally:
            os.environ.clear()
            os.environ.update(saved)
    on = {"PCBR_S3R": "1", "PCBR_S3R_UNTIL": "1"}
    want = [({}, "|until"), ({"PCBR_S3R_UNTIL_NEG1": "0"}, "|until:n0"), ({"PCBR_S3R_UNTIL_NEG1": "0.6"}, "|until:n0.6"),
            ({"PCBR_S3R_UNTIL_NEG1": "0.95"}, "|until:n0.95"), ({"PCBR_S3R_UNTIL_NEG1": "0.7"}, "|until"),
            ({"PCBR_S3R_UNTIL_NEG1": "0.2"}, "|until"), ({"PCBR_S3R_UNTIL_NEG1": "1"}, "|until"),
            ({"PCBR_S3R_UNTIL_SFS": "0"}, "|until:s0"), ({"PCBR_S3R_UNTIL_SFS": "1"}, "|until"),
            ({"PCBR_S3R_UNTIL_ROUNDS": "0"}, "|until:r0"), ({"PCBR_S3R_UNTIL_SPN": "3"}, "|until:t3"),
            ({"PCBR_S3R_UNTIL_SPN": "2.5"}, "|until:t2.5"), ({"PCBR_S3R_UNTIL_SPN": "1"}, "|until"),
            ({"PCBR_S3R_UNTIL_SPN": "7"}, "|until"), ({"PCBR_S3R_UNTIL_SPN": "x"}, "|until"),
            ({"PCBR_S3R_UNTIL_ROUNDS": "0", "PCBR_S3R_UNTIL_NEG1": "0", "PCBR_S3R_UNTIL_SFS": "0", "PCBR_S3R_UNTIL_SPN": "6"},
             "|until:r0:n0:s0:t6")]
    badk = [(e, sig_of(dict(on, **e))[1], w) for e, w in want if sig_of(dict(on, **e))[1] != w]
    check("U11. knob tokens: _NEG1=0 -> :n0, 0.6 -> :n0.6 (0.3 .. 0.99 taken, else 0.7), _SFS=0 -> :s0, _ROUNDS=0 -> :r0, "
          "_SPN=3 -> :t3 (1.5 .. 6 taken), all four in order :r0:n0:s0:t6", not badk, badk)
    offs = [({"PCBR_S3R": "1"}, "hard"), (dict(on, PCBR_S3R_UNTIL="0"), "hard"), (dict(on, PCBR_S3R_UNTIL=""), "hard"),
            (dict(on, PCBR_S3R_UNTIL="true"), "hard"), ({"PCBR_S3R_UNTIL": "1"}, "hard"), (dict(on, PCBR_S3R="0"), "hard"),
            (on, "medium"), (on, "small"), ({"PCBR_S3R": "1", "PCBR_S3R_UNTIL_NEG1": "0", "PCBR_S3R_UNTIL_SFS": "0",
                                             "PCBR_S3R_UNTIL_ROUNDS": "0", "PCBR_S3R_UNTIL_SPN": "3"}, "hard")]
    check("U11. off (None, signature ''): UNTIL unset / 0 / '' / true, S3R off, not the hard tier, the knobs without UNTIL; "
          "' 1 ' (trimmed) is on",
          all(sig_of(e, t) == (None, "") for e, t in offs) and sig_of(dict(on, PCBR_S3R_UNTIL=" 1 "))[1] == "|until",
          [(e, t, sig_of(e, t)) for e, t in offs if sig_of(e, t) != (None, "")])


# ================================================================ C. off = 9e5c0a1 (subprocess arms)
def part_c():
    old = os.path.abspath(OLD)
    knobs = {"PCBR_S3R_UNTIL_NEG1": "0.6", "PCBR_S3R_UNTIL_SFS": "0", "PCBR_S3R_UNTIL_ROUNDS": "0", "PCBR_S3R_UNTIL_SPN": "3"}
    nohard = {k: v for k, v in UNTIL.items() if k != "PCBR_TIER_HARD"}
    cases = [("unset", BASE), ("zero", dict(BASE, PCBR_S3R_UNTIL="0")), ("empty", dict(BASE, PCBR_S3R_UNTIL="")),
             ("true", dict(BASE, PCBR_S3R_UNTIL="true")),
             ("no_s3r", {k: v for k, v in UNTIL.items() if k != "PCBR_S3R"}), ("no_hard", nohard),
             ("knobs", dict(BASE, **knobs))]
    bad, views = [], {}
    for nm, env in cases:
        a = G.run_arm(old, "C_old_" + nm, env)
        b = G.run_arm(G.PYDIR, "C_new_" + nm, env)
        views[nm] = b["view"]
        dd = G.first_diff(a["view"], b["view"]) if a["view"] is not None and b["view"] is not None else "arm: %s / %s" % (a["err"], b["err"])
        if dd or a["err"] or b["err"]:
            bad.append((nm, dd, a["err"], b["err"], (a.get("tb") or b.get("tb") or "")[-800:]))
    v = views.get("unset") or {}
    st = v.get("stages") or {}
    check("U14. the arms are not empty: S1e handed over BALL slots, S3R ran round 2 and GIVEBACK, S5 and the sign-off ran",
          (st.get("S1e") or {}).get("ball_arrays") == 1 and (st.get("S3r") or {}).get("ran") is True
          and any(str(c_[0][3]).endswith("detail_gb.routes") for c_ in v.get("calls") or [] if len(c_[0]) > 3)
          and "S5" in st and "S6" in st and len(v.get("signed") or []) == 1, list(st))
    check("U14. off = 9e5c0a1 (subprocess arms, the same fakes, a fixed clock; S1e BALL + S3R + GIVEBACK on): UNTIL unset / "
          "'0' / '' / 'true', UNTIL=1 without S3R, UNTIL=1 without PCBR_TIER_HARD, the four knobs with UNTIL unset: every call "
          "(argv, timeout, env), stages.json, pipeline.json, row.json, the row and every .routes / .txt file identical",
          not bad, bad[:2])
    a = G.run_arm(old, "C_old_ctrl", UNTIL)
    b = G.run_arm(G.PYDIR, "C_new_ctrl", UNTIL)
    dd = G.first_diff(a["view"], b["view"]) if a["view"] and b["view"] else None
    check("U14. control: UNTIL=1 with S3R on the hard tier (the same env in both arms) differs (%s)" % str(dd)[:120], dd is not None)


# ================================================================ D. merged layer roles (U15; HROLES: PCBR_ROLES=merged)
def roles_board(path, merged, k_plane=False):
    """U15's fixtures: test_s1_escape's synthetic board (4 layers, U1 a 4 x 4 BGA, GND 9) with every layer typed signal and
    the GND zone on In2.Cu cut to 0.6 of the board (k_plane: a second GND zone over the whole board on In1.Cu), each zone
    with a bare-board fill. The interim rule makes an inner layer whose zones cover half the board a plane (In2; In1 with
    k_plane); the merged rule (layer_roles.classify, step 3) makes In2 a routing layer (c = 0.6 < 0.75, flag window):
    P -> S, and keeps In1 a plane (c = 1, class K). merged: board.pcbr as S0 writes it under PCBR_ROLES=merged (LAYER role
    tokens by the merged rule, the records of FORMAT.md Change 2026-11-14i after the NET records, from
    layer_roles.layer_records and pcbr_io.layer_role_lines); else the interim board (no records). -> classify's result"""
    import layer_roles
    import test_s1_escape as TE
    TE.synth_board(path)
    L = raw(path).decode("ascii").splitlines()
    nl = 4
    cov = [0.0, 1.0 if k_plane else 0.0, 0.6, 0.0]
    facts = [{"shares": {9: c} if c else {}, "cov": c, "nzones": 1 if c else 0, "hatch": False} for c in cov]
    pads = {}
    for ln in L:
        if ln.startswith("PAD "):
            pads[int(ln.split()[4])] = pads.get(int(ln.split()[4]), 0) + 1
    res = layer_roles.classify(["signal"] * nl, facts, set(), set(), pads, [None] * (nl - 1))
    roles = res["role"] if merged else ["S"] + ["P" if c >= 0.5 else "S" for c in cov[1:-1]] + ["S"]
    lr = layer_roles.layer_records(res, facts)
    lr.update(bans=[], protected=[])

    def rect(x0, y0, x1, y1):
        return "1 4 %d %d %d %d %d %d %d %d" % (x0, y0, x1, y0, x1, y1, x0, y1)
    out = []
    for ln in L:
        t = ln.split()
        if t and t[0] == "LAYER":
            t[4], t[5] = "signal", roles[int(t[1])]
            ln = " ".join(t)
        elif t and t[0] == "ZPOLY":
            ln = "ZPOLY 0 " + rect(0, 0, 24 * MM, 30 * MM)
        out.append(ln)
        if t and t[0] == "ZPOLY":
            out.append("FILL 0 2 " + rect(300000, 300000, 24 * MM - 300000, 30 * MM - 300000))
            if k_plane:
                out += ["ZONE 1 9 1 0 200000 100000 solid 0 0 0", "ZPOLY 1 " + rect(0, 0, 40 * MM, 30 * MM),
                        "FILL 1 1 " + rect(300000, 300000, 40 * MM - 300000, 30 * MM - 300000)]
    if merged:
        k = max(i for i, ln in enumerate(out) if ln.startswith("NET "))
        out[k + 1:k + 1] = pcbr_io.layer_role_lines(lr, nl)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    return res


def run_arm_roles(pydir, name, env, board):
    """G.run_arm with this file's arm (S0's board = `board`)."""
    import subprocess
    out = os.path.join(G.TMP, name + ".json")
    cmd = [sys.executable, "-I", os.path.abspath(__file__), "--arm", pydir, "--root", os.path.join(G.TMP, name), "--name",
           "run", "--out", out, "--env", json.dumps(env), "--board", board] + (["--harness", G.HARNESS] if G.HARNESS else [])
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    if not os.path.exists(out):
        return {"view": None, "err": "arm failed rc=%s: %s" % (p.returncode, (p.stderr or "")[-1500:]), "tb": None}
    with open(out, encoding="utf-8") as f:
        return json.load(f)


def part_d():
    d = os.path.join(TMP, "roles_fx")
    os.makedirs(d, exist_ok=True)
    fx = {}
    for nm, merged, kp in (("s_merged", True, False), ("s_interim", False, False), ("k_merged", True, True),
                           ("k_interim", False, True)):
        p = os.path.join(d, nm + ".pcbr")
        res = roles_board(p, merged, kp)
        b = pcbr_io.read_board(p)
        fx[nm] = (p, res, [la["role"] for la in b["layers"]], b.get("layer_roles"))
    lr_s, lr_k = fx["s_merged"][3] or {}, fx["k_merged"][3] or {}
    cls = lambda lr: [c["class"] for c in lr.get("layers", [])]  # noqa: E731
    check("U15. fixtures (%s): In2.Cu P -> S under the merged rule (interim roles S P / P P inside, merged S S / P S; In2 step 3, "
          "flag window), 4 LCLASS records read back (classes S S S S / S K S S), G = 9, the interim twins without records"
          % d,
          fx["s_interim"][2] == ["S", "S", "P", "S"] and fx["s_merged"][2] == ["S", "S", "S", "S"]
          and fx["k_interim"][2] == ["S", "P", "P", "S"] and fx["k_merged"][2] == ["S", "P", "S", "S"]
          and fx["s_merged"][1]["step"][2] == "3" and "window" in lr_s["layers"][2]["flags"]
          and cls(lr_s) == ["S"] * 4 and cls(lr_k) == ["S", "K", "S", "S"] and lr_s["G"] == lr_k["G"] == 9
          and fx["s_interim"][3] is None and fx["k_interim"][3] is None,
          {k: (v[2], cls(v[3] or {})) for k, v in fx.items()})
    if not OLD:
        return
    old = os.path.abspath(OLD)
    roles = dict(BASE, PCBR_ROLES="merged")
    bad, views = [], {}
    for nm, env in (("unset", roles), ("zero", dict(roles, PCBR_S3R_UNTIL="0"))):
        a = run_arm_roles(old, "D_old_" + nm, env, fx["s_merged"][0])
        b = run_arm_roles(G.PYDIR, "D_new_" + nm, env, fx["s_merged"][0])
        views[nm] = b["view"]
        dd = G.first_diff(a["view"], b["view"]) if a["view"] is not None and b["view"] is not None else "arm: %s / %s" % (a["err"], b["err"])
        if dd or a["err"] or b["err"]:
            bad.append((nm, dd, a["err"], b["err"], (a.get("tb") or b.get("tb") or "")[-800:]))
    v = views.get("unset") or {}
    st = v.get("stages") or {}
    s0b = os.path.join(G.TMP, "D_new_unset", "run", "synth", "board.pcbr")
    check("U15. the merged arms ran on the fixture (S0's board = s_merged.pcbr byte for byte): S1e handed over BALL slots, "
          "S3R ran round 2 and GIVEBACK, S5 and the sign-off ran",
          os.path.exists(s0b) and raw(s0b) == raw(fx["s_merged"][0]) and (st.get("S1e") or {}).get("ball_arrays") == 1
          and (st.get("S3r") or {}).get("ran") is True
          and any(str(c_[0][3]).endswith("detail_gb.routes") for c_ in v.get("calls") or [] if len(c_[0]) > 3)
          and "S5" in st and "S6" in st and len(v.get("signed") or []) == 1, (list(st), v.get("err")))
    check("U15. off = 9e5c0a1 under PCBR_ROLES=merged on the merged-roles fixture (In2 P -> S; S1e BALL + S3R + GIVEBACK on): "
          "UNTIL unset / '0': every call (argv, timeout, env), stages.json, pipeline.json, row.json, the row and every "
          ".routes / .txt file identical", not bad, bad[:2])
    a = run_arm_roles(old, "D_old_ctrl", dict(UNTIL, PCBR_ROLES="merged"), fx["s_merged"][0])
    b = run_arm_roles(G.PYDIR, "D_new_ctrl", dict(UNTIL, PCBR_ROLES="merged"), fx["s_merged"][0])
    dd = G.first_diff(a["view"], b["view"]) if a["view"] and b["view"] else None
    check("U15. control: UNTIL=1 under PCBR_ROLES=merged on the fixture differs (%s)" % str(dd)[:120], dd is not None)


def main():
    part_a()
    part_b()
    if OLD:
        part_c()
    part_d()
    print("\n%s: %d checks, %d failed; %.0f s; tmp %s" % ("ALL OK" if not FAIL else "FAILED", NCHK[0], len(FAIL),
                                                         time.time() - T0, TMP))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
