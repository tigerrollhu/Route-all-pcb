"""GIVEBACK (rung H, PCBR_S3R_GIVEBACK=1 with PCBR_S3R=1; py\\s3_rounds.py gb_board / gb_removal / gb_plan /
giveback_round, pipeline.py s3r_gb). Fakes only: no pcbr, no KiCad, no box, no real board. Nothing is deleted: every
case has its own directory under --tmp.

  venv python -I wrap.py <harness> test_s3_giveback.py --tmp <dir> --harness <harness> [--old <py dir of b4776a4>]
                                                       [--runner <runner.py> <grave>]

A. s3_rounds.run(giveback=True) with a fake `pcbr detail` on a hand-made S1e BALL hand-over (s1_escape.slots_as_pins:
   U1 a BALL array, U2 kept whole): candidates (walled taken; zone nets, kept arrays, nets without a BALL slot never;
   no BIG_PADS skip), the ONLY rewrite (slot -> ball, one for one), the removal of exactly the given-back escape items
   (a via shared with a ball not given back kept, a stub removed, a kept array's escape of a candidate net kept), zone
   nets and every other item frozen, accept (compose) and each rejection (detail.routes byte for byte), after an
   accepted round k = 2, the skips (no-ball, none, no-room, escape-missing, S3R not run, an error), the swap identity
   (open connections unchanged by the swap alone), the dup guard, the record.
B. pipeline.run_board with fake processes (S0, `pcbr detail`, `pcbr opt`) and test_s1e_ball's BallRunner as S1e's
   children: switch on: sig3 |s3r|gb, the S3r record's giveback, S5 reads detail.routes without the given-back escape
   copper, opt.routes and the sign-off neither, no call after the round reads S1e's copper; GIVEBACK alone (no S3R) and
   S3R alone: no giveback.
C. (--old) switch off = b4776a4: run_board in subprocess arms (b4776a4's py dir / this py dir, the same fakes, a fixed
   clock) with S1e BALL + S3R on and PCBR_S3R_GIVEBACK unset / '0' / '' / 'true', and GIVEBACK=1 without S3R: every
   call (argv, timeout, env), stages.json, pipeline.json, row.json, the row and every .routes / .txt file identical;
   control: GIVEBACK=1 with S3R=1 differs."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback

ARGS = sys.argv[1:]


def _opt(name, n=1):
    if name not in ARGS:
        return None
    i = ARGS.index(name)
    return ARGS[i + 1] if n == 1 else ARGS[i + 1:i + 1 + n]


HERE = os.path.dirname(os.path.abspath(__file__))
ARM = _opt("--arm")                     # arm mode (part C): the py dir to run
PYDIR = os.path.abspath(ARM) if ARM else HERE
HARNESS = _opt("--harness")
sys.path.insert(0, PYDIR)
if HARNESS and HARNESS not in sys.path:
    sys.path.append(HARNESS)
if ARM:
    FIXED_T = 1.8e9
    time.time = lambda: FIXED_T         # a fixed clock: the rounds' room / timeouts and every duration are the same
TMPBASE, OLD = _opt("--tmp"), _opt("--old")
RUNNER = _opt("--runner", 2)
for _k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(_k)
TMP = os.path.abspath(_opt("--root") if ARM else os.path.join(TMPBASE or os.path.join(HERE, "_tmp_gb"),
                                                               "gb_%d" % int(time.time())))
os.makedirs(TMP, exist_ok=True)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")
import pcbr_io  # noqa: E402
import s1_escape as S  # noqa: E402
import s3_rounds as R  # noqa: E402

FAIL = []
NCHK = [0]
T0 = time.time()
MM = 1_000_000
H = MM // 2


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


def same_path(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def tr(net, layer, a, b, flags="F"):
    return {"net": net, "layer": layer, "pid": 0, "width": 100000, "flags": flags, "a": tuple(a), "b": tuple(b)}


def via(net, x, y, flags="F"):
    return {"net": net, "sid": 0, "x": x, "y": y, "dia": 400000, "drill": 200000, "flags": flags}


def key(x):
    """This test's own item key (a track's ends in order)."""
    if "sid" in x:
        return ("V", x["net"], x["sid"], x["x"], x["y"], x["dia"], x["drill"], x.get("flags") or "")
    a, b = sorted([tuple(x["a"]), tuple(x["b"])])
    return ("T", x["net"], x["layer"], x["pid"], x["width"], x.get("flags") or "", a, b)


def keys(items):
    from collections import Counter
    return Counter(key(x) for x in items)


def fkeys(r):
    return keys([x for x in r["tracks"] + r["vias"] if "F" in (x.get("flags") or "")])


class Stats(list):
    """STAT lines as (key, value) pairs, duplicates kept (pcbr_io.write_routes reads .items())."""

    def items(self):
        return iter(self)


def round_key(out):
    b = os.path.basename(out)
    m = re.match(r"detail_r(\d+)\.routes$", b)
    return int(m.group(1)) if m else ("gb" if b == "detail_gb.routes" else None)


def fake_round(cmd, env, timeout, plan):
    """`pcbr detail <board> <out> ... --pre <pre>` of a round (s3r\\detail_r<k> or detail_gb): the pre items as they
    are (S3 passes NO_OWNER copper through), one new track per ONLY net (the first with flag N), OPEN lines and STATs
    per plan[k | "gb"]: done, oc {net: n} (default 1), pins (oc = the net's distinct ONLY pins - 1 - joined[net]),
    reason, rc, timeout, nofile, foreign (a net: an item of it without F), drop_pre (drop the first n pre tracks),
    swap_first (an item in place of the first pre track), refix (the first pre track's flags changed), vflash, no_oca,
    backstop."""
    out = cmd[3]
    k = round_key(out)
    p = plan.get(k, {})
    if p.get("timeout"):
        return -9, "", "timeout", float(timeout)
    if p.get("nofile"):
        return 2, "", "pcbr: error", 1.0
    only = {}
    for ln in raw(env["PCBR_ONLY"]).decode("ascii").splitlines():
        t = ln.split()
        if t and t[0] == "ONLY":
            only.setdefault(int(t[1]), []).extend(int(x) for x in t[2:])
    nets = sorted(only)
    pre = pcbr_io.read_routes(cmd[cmd.index("--pre") + 1])
    tracks, vias = list(pre["tracks"]), list(pre["vias"])
    if p.get("drop_pre"):
        tracks = tracks[p["drop_pre"]:]
    if p.get("swap_first"):
        tracks[0] = p["swap_first"]
    if p.get("refix"):
        tracks[0] = dict(tracks[0], flags="FN" if tracks[0]["flags"] == "F" else "F")
    xo = 50 * MM + (k if isinstance(k, int) else 9) * MM
    for i, n in enumerate(nets):
        tracks.append(tr(n, 0, (xo, n * MM), (xo + H, n * MM), flags="N" if i == 0 else "-"))
    if p.get("foreign"):
        tracks.append(tr(p["foreign"], 0, (60 * MM, MM), (61 * MM, MM), flags="-"))
    done = set(p.get("done", ()))
    if p.get("pins"):
        oc = {n: len(dict.fromkeys(only[n])) - 1 - p.get("joined", {}).get(n, 0) for n in nets if n not in done}
    else:
        oc = {n: p.get("oc", {}).get(n, 1) for n in nets if n not in done}
    opens = [(n, p.get("reason", {}).get(n, "time")) for n in nets if n not in done]
    st = [("open_connections", str(sum(oc.values())))]
    if env.get("PCBR_OPEN_ALL") == "1" and not p.get("no_oca"):
        st.append(("open_conn_all", ",".join("%d:%d" % kv for kv in sorted(oc.items()) if kv[1]) or "-"))
    st += [("seconds_work", "%.3f" % (0.5 * float(cmd[cmd.index("--time-limit") + 1]))),
           ("backstop", str(p.get("backstop", 0)))]
    pcbr_io.write_routes(out, {"stage": "detail", "tracks": tracks, "vias": vias, "open": opens, "stats": Stats(st)},
                         fnv(cmd[2]))
    if p.get("vflash"):
        txt = raw(out).decode("ascii").replace("END\n", "VFLASH 0 0\nEND\n")
        with open(out, "w", encoding="ascii", newline="\n") as f:
            f.write(txt)
    return p.get("rc", 1 if opens else 0), "RESULT ok\n", "", 12.5


# ================================================================ A. fixtures
# real board: 4 layers (L2 a plane), SPAN 0 = 0..3; U1 (BALL array, fid 0), U2 (kept whole, fid 1), J1 (far pads, fid 2)
# nets 1-10 signal, 11 GND (zone). (fid, num, net, x mm, y mm)
PADS = [(0, "A1", 1, 10, 10), (0, "A2", 2, 11, 10), (0, "A3", 3, 12, 10),
        (0, "B1", 5, 10, 11), (0, "B2", 5, 11, 11), (0, "B3", 6, 12, 11),
        (0, "C1", 7, 10, 12), (0, "C2", 11, 11, 12),
        (1, "A1", 4, 20, 10), (1, "A2", 2, 20, 11)]
J1_NETS = [1, 2, 3, 4, 5, 6] + [7] * 7 + [8, 8, 9, 9, 10, 10, 11, 11]
for _i, _n in enumerate(J1_NETS):
    PADS.append((2, str(_i + 1), _n, 30, 2 + _i))
# the slots (ball, net, layer, x mm, y mm): U2 first, then U1 -> slot pads 31, 32 (U2), 33-39 (U1, by ball)
SLOTS = {"U2": [(8, 4, 0, 23, 10), (9, 2, 0, 23, 11)],
         "U1": [(0, 1, 1, 14, 10.5), (1, 2, 0, 14, 10), (2, 3, 0, 12, 9), (3, 5, 1, 14, 11.5), (4, 5, 1, 10.5, 13),
                (6, 7, 0, 14, 12), (7, 11, 0, 11, 12.5)]}
SLOT_OF = {8: 31, 9: 32, 0: 33, 1: 34, 2: 35, 3: 36, 4: 37, 6: 38, 7: 39}
M = MM


def esc_items():
    """The kept escape copper (escapes_kept.routes): U2's first, then U1's; flags F (net 1's inner track FN)."""
    t = [tr(4, 0, (20 * M, 10 * M), (23 * M, 10 * M)), tr(2, 0, (20 * M, 11 * M), (23 * M, 11 * M)),
         tr(1, 0, (10 * M, 10 * M), (10 * M + H, 10 * M + H)), tr(1, 1, (10 * M + H, 10 * M + H), (14 * M, 10 * M + H), "FN"),
         tr(1, 1, (10 * M + H, 10 * M + H), (10 * M + H, 10 * M + 800000)),
         tr(2, 0, (11 * M, 10 * M), (14 * M, 10 * M)),
         tr(3, 0, (12 * M, 10 * M), (12 * M, 9 * M)),
         tr(5, 0, (10 * M, 11 * M), (10 * M + H, 11 * M + H)), tr(5, 1, (10 * M + H, 11 * M + H), (14 * M, 11 * M + H)),
         tr(5, 0, (11 * M, 11 * M), (10 * M + H, 11 * M + H)), tr(5, 1, (10 * M + H, 11 * M + H), (10 * M + H, 13 * M)),
         tr(7, 0, (10 * M, 12 * M), (14 * M, 12 * M)),
         tr(11, 0, (11 * M, 12 * M), (11 * M, 12 * M + H))]
    v = [via(1, 10 * M + H, 10 * M + H), via(5, 10 * M + H, 11 * M + H)]
    return t, v


ET, EV = esc_items()
# what goes back on the candidates 1, 2, 5, 7: net 1's way (3 items) and its stub; net 2's U1 escape (not U2's); net 5's
# ball-3 tracks (the via is on ball 4's way: shared, kept); net 7's track
GIVEN = [ET[2], ET[3], ET[4], EV[0], ET[5], ET[7], ET[8], ET[11]]
PLANES = ([tr(11, 0, (30 * M, 25 * M), (31 * M, 25 * M))], [via(11, 31 * M, 25 * M)])
R1_OPEN = [(1, "walled"), (2, "open"), (4, "walled"), (5, "walled"), (6, "time"), (7, "walled"), (8, "time"),
           (9, "time"), (11, "walled")]
R1_OC = {1: 1, 2: 2, 4: 1, 5: 1, 6: 1, 7: 1, 8: 1, 9: 1, 11: 2}
STEP2 = {1: [0, 10], 2: [1, 9, 11], 3: [2, 12], 4: [8, 13], 5: [3, 14], 6: [5, 15], 7: [6] + list(range(16, 23)),
         8: [23, 24], 9: [25, 26], 10: [27, 28], 11: [7, 29, 30]}   # net 5: ball 4 not listed (its slot stays out)


def a_board(path):
    L = ["# GIVEBACK fixture", "PCBR 1", "BOARD gb", "SOURCE hand-written",
         "RULE min_clearance 100000", "RULE mask_to_copper 0", "RULE via_mask_margin -1", "RULE eps 0",
         "LAYER 0 0 F.Cu signal S", "LAYER 1 1 In1.Cu signal S", "LAYER 2 2 In2.Cu power P",
         "LAYER 3 31 B.Cu signal S", "SPAN 0 0 3 through",
         "CLASS 0 Default", "PROFILE 0 0 100000 100000",
         "TRACKRULE 0 * 0 100000 100000 100000 150000 200000 0 -1",
         "VIARULE 0 0 0 400000 200000 100000 150000 150000 200000",
         "REGION 0 I * board", "REGION 1 E * array:U1", "REGION 2 E * array:U2", "NET 0 % 0 0 X"]
    L += ["NET %d S%d 0 -1 S" % (n, n) for n in range(1, 11)] + ["NET 11 GND 0 -1 Z"]
    L += ["FP 0 U1 %d %d 0 F 0" % (11 * M, 11 * M), "FP 1 U2 %d %d 0 F 0" % (20 * M, 10 * M + H),
          "FP 2 J1 %d %d 0 F 0" % (30 * M, 12 * M)]
    for pid, (fid, num, net, x, y) in enumerate(PADS):
        L.append("PAD %d %d %s %d %d %d smd 0" % (pid, fid, num, net, x * M, y * M))
        L.append("CU P %d 0 %d 100000 150000 C %d %d %d" % (pid, net, x * M, y * M, 250000))
    L += ["ZONE 0 11 2 0 200000 100000 solid 0 0 0", "ZPOLY 0 1 4 0 0 %d 0 %d %d 0 %d" % (60 * M, 60 * M, 40 * M, 40 * M),
          "OUTLINE 1 4 0 0 %d 0 %d %d 0 %d" % (60 * M, 60 * M, 40 * M, 40 * M), "END"]
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    return path


def make_case(name, per_array=None, r1_drop=(), oc=None, opens=None, only_edit=None, no_s1e=False):
    """A work dir as pipeline leaves it after S3 round 1 on a BALL board: board.pcbr, s1e\\ (slots.json, board_s3.pcbr,
    s3.only.txt, escapes_kept.routes, pre_s3.routes = planes + escapes, escfirst.json) and detail.routes = round 1: the
    pre items (F), one S3 track per net 1-11 (net 2's flag N; net 10 also a via), OPEN R1_OPEN, STATs with
    open_conn_all. r1_drop: indices of escape tracks left out of round 1's copper; only_edit(lines) edits s3.only.txt."""
    wd = os.path.join(TMP, "A", name)
    os.makedirs(wd)
    board = a_board(os.path.join(wd, "board.pcbr"))
    sd = os.path.join(wd, "s1e")
    kept = [{"ref": ref, "served": [], "slots": [{"ball": b, "net": n, "layer": l, "x": int(x * M), "y": int(y * M)}
                                                 for b, n, l, x, y in SLOTS[ref]]} for ref in ("U2", "U1")]
    h = S.slots_as_pins(board, kept, sd, only={n: list(v) for n, v in STEP2.items()})
    pcbr_io.write_routes(os.path.join(sd, "escapes_kept.routes"), {"stage": "escape", "tracks": ET, "vias": EV, "open": [],
                                                                   "stats": {}}, fnv(board))
    pre = os.path.join(sd, "pre_s3.routes")
    pcbr_io.write_routes(pre, {"stage": "pre", "tracks": PLANES[0] + ET, "vias": PLANES[1] + EV, "open": [], "stats": {}},
                         fnv(board))
    pa = per_array if per_array is not None else [{"ref": "U2", "kept": True, "ball_kept": False},
                                                  {"ref": "U1", "kept": False, "ball_kept": True}]
    with open(os.path.join(sd, "escfirst.json"), "w", encoding="utf-8") as f:
        json.dump({"record": {"per_array": pa, "ball_arrays": sum(1 for a in pa if a.get("ball_kept"))},
                   "files": {"kept_routes": os.path.join(sd, "escapes_kept.routes"), "pre_s3": pre,
                             "s3_board": h["s3_board"], "slots": h["slots"], "only_file": h["only_file"]}}, f)
    if only_edit:
        txt = only_edit(raw(h["only_file"]).decode("ascii"))
        with open(h["only_file"], "w", encoding="ascii", newline="\n") as f:
            f.write(txt)
    ft = PLANES[0] + [t for i, t in enumerate(ET) if i not in r1_drop]
    fv = PLANES[1] + EV
    s3t = [tr(n, 0, (40 * M, n * M), (40 * M + H, n * M), "N" if n == 2 else "-") for n in range(1, 12)]
    s3v = [via(10, 41 * M, 10 * M, "-")]
    op = R1_OPEN if opens is None else opens
    o1 = dict(R1_OC if oc is None else oc)
    st = [("nets_routed", "2"), ("nets_open", str(len(op))), ("open_connections", str(sum(o1.values()))),
          ("open_conn_top", "S2:2"), ("open_conn_all", ",".join("%d:%d" % kv for kv in sorted(o1.items())) or "-"),
          ("seconds_work", "700.125"), ("backstop", "0"), ("dup", "1"), ("dup", "2")]
    det = os.path.join(wd, "detail.routes")
    pcbr_io.write_routes(det, {"stage": "detail", "tracks": ft + s3t, "vias": fv + s3v, "open": op, "stats": Stats(st)},
                         fnv(board))
    c = {"wd": wd, "board": board, "b3": h["s3_board"], "only": h["only_file"], "pre": pre, "det": det, "r1": raw(det),
         "sd": sd}
    if no_s1e:   # S1e's record not there (moved aside, nothing deleted)
        os.rename(os.path.join(sd, "escfirst.json"), os.path.join(sd, "escfirst.json.away"))
    return c


def call_run(c, plan, giveback=True, tier="hard", t_board=900.0, wall_1=300.0, restore_err=None, b3=None, ok=True):
    calls, errs = [], []

    def rr(cmd, timeout, env, log, wd_):
        calls.append({"cmd": list(cmd), "timeout": timeout, "env": dict(env), "wd": wd_})
        return fake_round(cmd, env, timeout, plan)

    def src(out, b3_, real):
        if restore_err and os.path.basename(out) == restore_err:
            errs.append("S1e: %s not restored" % os.path.basename(out))

    e1 = {"PCBR_TIER_HARD": "1", "PCBR_S3_WALL": "1", "PCBR_OPEN_ALL": "1", "PCBR_BACKSTOP": "9", "PCBR_ONLY": c["only"]}
    kw = {"giveback": True} if giveback else {}
    rec = R.run(c["wd"], "pcbr_fake", 4, b3 or c["b3"], c["board"], ["--pre", c["pre"]], e1, tier, ok, errs, None, wall_1,
                742.5, time.time(), t_board, 3600, rr, src, [], **kw)
    return rec, calls, errs


def untouched(c):
    return raw(c["det"]) == c["r1"]


def gpath(c, n):
    return os.path.join(c["wd"], "s3r", n)


REJ_K2 = {2: {"rc": 2}}   # round k = 2 rejected: GIVEBACK starts from round 1's detail.routes


def part_a():
    from collections import Counter
    # ------------------------------------------------------------ A1. the plan (unit)
    c = make_case("plan")
    cur = pcbr_io.read_routes(c["det"])
    kinds, _ = R.scan_board(c["b3"])
    olines, _ = R.only_lines(c["only"])
    pl = R.gb_plan(c["wd"], c["b3"], c["board"], cur, olines, kinds)
    check("A1. fixture: slot pads as planned (U2 31, 32; U1 33-39), net 5's ball 4 unlisted (its slot 37 not on S3's list)",
          {int(b): s for b, s in json.load(open(os.path.join(c["sd"], "slots.json")))["slot_of"].items()} == SLOT_OF
          and olines[5] == ["ONLY 5 36 14"] and olines[2] == ["ONLY 2 34 32 11"], (olines.get(5), olines.get(2)))
    check("A1. candidates = the OPEN non-zone nets with a BALL slot on their round-1 line, in OPEN order: 1 (walled), 2 (open), "
          "5 (walled), 7 (walled, 8 pins, oc 1: no BIG_PADS skip); not 4 (U2's slot: kept whole), 6 (no slot: a failed "
          "ball), 8 / 9 (no slot), 11 (zone net, a U1 slot on its line, walled), 3 / 10 (done)",
          pl["why"] is None and pl["cands"] == [1, 2, 5, 7] and pl["walled"] == 3 and pl["ball_arrays"] == 1, pl["cands"])
    check("A1. swaps = each BALL slot of a candidate back to its ball (slots.json slot_of inverted): 33->0, 34->1, 36->3, "
          "38->6; U2's slot 32 on net 2's line is not given back",
          pl["swaps"] == [(1, 33, 0), (2, 34, 1), (5, 36, 3), (7, 38, 6)] and pl["dup"] == 0, pl["swaps"])
    check("A1. ONLY rewrite: the round-1 lines with the slot replaced by the ball in place, the other pins as they were; the "
          "same number of distinct pins per line (the swap is one for one)",
          pl["lines"] == {1: ["ONLY 1 0 10"], 2: ["ONLY 2 1 32 11"], 5: ["ONLY 5 3 14"],
                          7: ["ONLY 7 6 " + " ".join(str(i) for i in range(16, 23))]}
          and all(len(set(pl["lines"][n][0].split()[2:])) == len(set(olines[n][0].split()[2:])) for n in pl["cands"]),
          pl["lines"])
    check("A1. removal = exactly the given-back escape items: net 1's way (track, via, FN track) and its stub; net 2's U1 "
          "escape; net 5's ball-3 tracks; net 7's track (7 tracks, 1 via); shared 1 (net 5's via, on ball 4's way, kept)",
          pl["remove"] == keys(GIVEN) and pl["tracks"] == 7 and pl["vias"] == 1 and pl["shared"] == 1
          and pl["unjoined"] == 0, (pl["remove"] - keys(GIVEN), keys(GIVEN) - pl["remove"], pl["shared"]))
    kept_esc = [x for x in ET + EV if key(x) not in keys(GIVEN)]
    check("A1. kept escape copper: U2's two escapes (net 4, and net 2's second ball), net 3's (done), net 5's via and ball "
          "4's two tracks, the zone net's",
          sorted((x["net"], "sid" in x) for x in kept_esc) == [(2, False), (3, False), (4, False), (5, False), (5, False),
                                                              (5, True), (11, False)], kept_esc)
    # gb_removal on its own: no ball given back -> nothing; a ball with no copper -> unjoined
    bd = R.gb_board(c["b3"], {"U1", "U2"})
    n5 = [x for x in ET + EV if x["net"] == 5]
    check("A1. gb_board: the slot footprints' pads by array (U2: 31, 32; U1: 33-39) and the SPAN; gb_removal with nothing "
          "given back removes nothing; a ball whose copper is not there is counted unjoined",
          bd["slot_ref"] == {31: "U2", 32: "U2", 33: "U1", 34: "U1", 35: "U1", 36: "U1", 37: "U1", 38: "U1", 39: "U1"}
          and bd["spans"] == {0: (0, 3)} and R.gb_removal(n5, bd["spans"], bd["pads"], [], [(3, 36), (4, 37)])[0] == []
          and R.gb_removal([], bd["spans"], bd["pads"], [(3, 36)], [])[2] == 1, bd["slot_ref"])
    # both balls of net 5 given back: everything of net 5 goes (no way is kept)
    g2 = R.gb_removal(n5, bd["spans"], bd["pads"], [(3, 36), (4, 37)], [])
    check("A1. gb_removal: both of net 5's balls given back -> all 5 items (the shared via too), shared 0",
          g2[0] == [0, 1, 2, 3, 4] and g2[1] == 0, g2)

    # ------------------------------------------------------------ A2. accepted (round k = 2 rejected first)
    c = make_case("acc")
    r1 = pcbr_io.read_routes(c["det"])
    rec, calls, errs = call_run(c, dict(REJ_K2, gb={"done": [1, 2, 5]}))
    gb = rec.get("giveback") or {}
    check("A2. run: ok; round 2 rejected (rc); GIVEBACK runs after it, accepted: 2 pcbr detail calls (detail_r2, detail_gb)",
          rec["ok"] and [(e["k"], e["accepted"], e["why"]) for e in rec["rounds"]] == [(2, False, "rc")]
          and [os.path.basename(x["cmd"][3]) for x in calls] == ["detail_r2.routes", "detail_gb.routes"]
          and gb.get("accepted") is True and gb.get("why") is None, (rec, gb))
    check("A2. the giveback record: ran, candidates 4, walled 3, balls 4, items_removed 8 (7 tracks, 1 via), shared_kept 1, "
          "completed 3, oc_before 5, oc_after 1, tl 60, seconds",
          gb.get("ran") is True and gb["candidates"] == 4 and gb["walled"] == 3 and gb["balls"] == 4
          and gb["items_removed"] == 8 and gb["tracks_removed"] == 7 and gb["vias_removed"] == 1 and gb["shared_kept"] == 1
          and gb["completed"] == 3 and gb["oc_before"] == 5 and gb["oc_after"] == 1 and gb["tl"] == 60.0
          and isinstance(gb.get("seconds"), float) and gb["rc"] == 1 and gb["work_s"] == 30.0, gb)
    pre = pcbr_io.read_routes(gpath(c, "pre_gb.routes"))
    cands = {1, 2, 5, 7}
    want = [R.as_fixed(x) for x in R.frozen(r1["tracks"], cands)] + [R.as_fixed(x) for x in R.frozen(r1["vias"], cands)]
    gk = keys(GIVEN)
    used = Counter()
    want2 = []
    for x in want:   # as_fixed leaves an F item as it is: the given-back items keep their keys
        if used[key(x)] < gk[key(x)]:
            used[key(x)] += 1
            continue
        want2.append(x)
    check("A2. pre_gb.routes = every F item and every item of a non-candidate net, flag F added, less exactly the 8 given-"
          "back items; SOURCE = round 1's --pre file's",
          keys(pre["tracks"] + pre["vias"]) == keys(want2) and len(pre["tracks"]) + len(pre["vias"]) == len(want) - 8
          and not (keys(pre["tracks"] + pre["vias"]) & gk) and all("F" in x["flags"] for x in pre["tracks"] + pre["vias"])
          and pre["source"] == fnv(c["board"]), (len(pre["tracks"]) + len(pre["vias"]), len(want)))
    check("A2. pre_gb: no S3 item of a candidate net; the zone net's items all there (its planes, escape and S3 track, F); "
          "U2's escape of candidate net 2 and net 5's shared via and ball-4 tracks there",
          not any(x["net"] in cands and x["a"][0] == 40 * M for x in pre["tracks"])
          and keys([x for x in pre["tracks"] + pre["vias"] if x["net"] == 11])
          == keys([R.as_fixed(x) for x in r1["tracks"] + r1["vias"] if x["net"] == 11])
          and key(ET[1]) in keys(pre["tracks"]) and key(EV[1]) in keys(pre["vias"])
          and key(ET[9]) in keys(pre["tracks"]) and key(ET[10]) in keys(pre["tracks"]))
    check("A2. only_gb.txt: the candidates' round-1 lines with the slots back to their balls, OPEN order",
          raw(gpath(c, "only_gb.txt")).decode("ascii").splitlines()
          == ["ONLY 1 0 10", "ONLY 2 1 32 11", "ONLY 5 3 14", "ONLY 7 6 " + " ".join(str(i) for i in range(16, 23))])
    cl = calls[1]
    env = cl["env"]
    check("A2. the round's call: pcbr detail <the S3 copy round 1 read> s3r\\detail_gb.routes --threads 4 --time-limit 60.0 "
          "--pre s3r\\pre_gb.routes, timeout = avail; env = round 1's + PCBR_ONLY=only_gb, PCBR_OPEN_ALL=1, "
          "PCBR_NEGFRAC=0.5, PCBR_BACKSTOP = max(1, 0.75 x avail / tl)",
          cl["cmd"] == ["pcbr_fake", "detail", c["b3"], gpath(c, "detail_gb.routes"), "--threads", "4", "--time-limit",
                        "60.0", "--pre", gpath(c, "pre_gb.routes")]
          and abs(cl["timeout"] - gb["avail_s"]) < 0.2 and env["PCBR_ONLY"] == gpath(c, "only_gb.txt")
          and env["PCBR_OPEN_ALL"] == "1" and env["PCBR_NEGFRAC"] == "0.5" and env["PCBR_S3_WALL"] == "1"
          and env["PCBR_TIER_HARD"] == "1" and abs(float(env["PCBR_BACKSTOP"]) - max(1.0, 0.75 * cl["timeout"] / 60.0)) < 0.01,
          cl)
    comp = pcbr_io.read_routes(c["det"])
    rk = pcbr_io.read_routes(gpath(c, "detail_gb.routes"))
    keep_t, keep_v, used = [], [], Counter()
    for src_, dst in ((r1["tracks"], keep_t), (r1["vias"], keep_v)):
        for x in R.frozen(src_, cands):
            if key(x) in gk and used[key(x)] < gk[key(x)]:
                used[key(x)] += 1
                continue
            dst.append(x)
    check("A2. compose: the frozen items as they were (flags unchanged) less the given-back ones, then the round's items "
          "without F",
          comp["tracks"] == keep_t + [x for x in rk["tracks"] if "F" not in x["flags"]]
          and comp["vias"] == keep_v + [x for x in rk["vias"] if "F" not in x["flags"]], len(comp["tracks"]))
    check("A2. compose: F items of detail.routes = round 1's less exactly the given-back escapes (the only fixed copper "
          "removed); every zone-net item byte for byte round 1's",
          fkeys(r1) - fkeys(comp) == gk and not (fkeys(comp) - fkeys(r1))
          and [x for x in comp["tracks"] + comp["vias"] if x["net"] == 11] == [x for x in r1["tracks"] + r1["vias"] if x["net"] == 11])
    want_open = sorted([o for o in r1["open"] if o[0] not in cands] + [o for o in rk["open"] if o[0] in cands])
    check("A2. compose: OPEN = round 1's for the other nets + the round's for the candidates (7 open; 1, 2, 5 done)",
          comp["open"] == want_open and [n for n, _ in comp["open"]] == [4, 6, 7, 8, 9, 11], comp["open"])
    st1, stc = lines(gpath(c, "detail_r1.routes"), "STAT"), lines(c["det"], "STAT")
    check("A2. compose: round 1's STAT lines unchanged, then s3r_rounds 0, s3r_giveback 4, s3r_nets_open 6, "
          "s3r_open_connections, s3r_seconds_work (round 2's + the round's), s3r_backstop 0; SOURCE = the real board's; "
          "detail_r1.routes = round 1's file",
          stc == st1 + ["STAT s3r_rounds 0", "STAT s3r_giveback 4", "STAT s3r_nets_open 6",
                        "STAT s3r_open_connections %d" % (1 + 1 + 1 + 1 + 2 + 1), "STAT s3r_seconds_work 60.000",
                        "STAT s3r_backstop 0"]
          and comp["source"] == fnv(c["board"]) and raw(gpath(c, "detail_r1.routes")) == c["r1"], stc[-7:])
    check("A2. the S3r record: open_after 6 (the composition's), accepted 0 (rounds k), why rc (round 2's)",
          rec["open_after"] == 6 and rec["accepted"] == 0 and rec["why"] == "rc" and not errs, rec)

    # ------------------------------------------------------------ A3. after an accepted round k = 2
    c = make_case("after_k2")
    rec, calls, _ = call_run(c, {2: {"done": [2, 8]}, "gb": {"done": [1]}})
    gb = rec.get("giveback") or {}
    pre = pcbr_io.read_routes(gpath(c, "pre_gb.routes"))
    r2 = pcbr_io.read_routes(gpath(c, "detail_r2.routes"))
    check("A3. round 2 accepted (small-gain: nets 2, 8 done), then GIVEBACK on the composition: candidates 1, 5, 7 (net 2 "
          "done in round 2 is none), oc_before 3 from the current open connections, accepted",
          [(e["k"], e["accepted"], e["why"]) for e in rec["rounds"]] == [(2, True, "small-gain")]
          and gb.get("accepted") and gb["candidates"] == 3 and gb["balls"] == 3 and gb["oc_before"] == 3
          and gb["oc_after"] == 2 and raw(gpath(c, "only_gb.txt")).decode("ascii").splitlines()
          == ["ONLY 1 0 10", "ONLY 5 3 14", "ONLY 7 6 " + " ".join(str(i) for i in range(16, 23))], (rec["rounds"], gb))
    check("A3. pre_gb freezes round 2's own copper of nets 2 and 8 (flag F added) and net 2's U1 escape (net 2 is no "
          "candidate now); STAT s3r_rounds 1, s3r_giveback 3; detail_r1.routes = round 1's",
          {x["net"] for x in pre["tracks"] if x["a"][0] == 52 * M} == {2, 6, 8, 9}
          and all(x["flags"] in ("F", "FN") for x in pre["tracks"] if x["a"][0] == 52 * M)
          and key(ET[5]) in keys(pre["tracks"]) and lines(c["det"], "STAT")[-6:-4] == ["STAT s3r_rounds 1", "STAT s3r_giveback 3"]
          and raw(gpath(c, "detail_r1.routes")) == c["r1"], lines(c["det"], "STAT")[-6:])
    check("A3. round 2's copper is in pre_gb as round 2 wrote it, F added: nets 6 / 9 too (not candidates)",
          sum(1 for x in r2["tracks"] if x["a"][0] == 52 * M) == 4)

    # ------------------------------------------------------------ A4. rejections: detail.routes byte for byte
    swap = R.as_fixed(dict(GIVEN[0]))
    REJ = [("rc 2", {"gb": {"done": [1, 2, 5], "rc": 2}}, "rc", None), ("no file", {"gb": {"nofile": True}}, "rc", None),
           ("killed", {"gb": {"timeout": True}}, "killed", None),
           ("restore error", {"gb": {"done": [1, 2, 5]}}, "restore", "detail_gb.routes"),
           ("foreign item", {"gb": {"done": [1, 2, 5], "foreign": 4}}, "foreign-copper", None),
           ("F count", {"gb": {"done": [1, 2, 5], "drop_pre": 1}}, "f-count", None),
           ("a given-back escape back as F", {"gb": {"done": [1, 2, 5], "swap_first": swap}}, "frozen-changed", None),
           ("an F item changed", {"gb": {"done": [1, 2, 5], "refix": True}}, "frozen-changed", None),
           ("no net completed", {"gb": {"oc": {7: 0}}}, "no-gain", None),
           ("oc not lower", {"gb": {"done": [1], "oc": {2: 3, 5: 1, 7: 1}}}, "no-gain", None),
           ("no open_conn_all", {"gb": {"done": [1, 2, 5], "no_oca": True}}, "no-gain", None),
           ("VFLASH in the round", {"gb": {"done": [1, 2, 5], "vflash": True}}, "records", None)]
    bad = []
    for nm, plan, why, rerr in REJ:
        c = make_case("rej_" + re.sub(r"\W", "_", nm))
        rec, calls, errs = call_run(c, dict(REJ_K2, **plan), restore_err=rerr)
        g = rec.get("giveback") or {}
        if not (rec["ok"] and untouched(c) and len(calls) == 2 and g.get("ran") is True and g.get("accepted") is False
                and g.get("why") == why and not os.path.exists(gpath(c, "detail_r1.routes")) and not errs
                and rec["open_after"] == rec["open_r1"] and (rerr is None or g.get("restore_error", "").startswith("S1e:"))):
            bad.append((nm, g, rec.get("error")))
    check("A4. GIVEBACK rejected (%s): detail.routes = round 1's byte for byte, no detail_r1.routes, why named; a restore "
          "error is taken off s1e_errs and recorded" % ", ".join(n for n, _, _, _ in REJ), not bad, bad)
    c = make_case("rej_after_k2")
    rec, _, _ = call_run(c, {2: {"done": [2, 8]}, "gb": {"rc": 3}})
    check("A4. round 2 accepted, GIVEBACK rejected: detail.routes stays round 2's composition (s3r_rounds 1, no "
          "s3r_giveback)", rec["giveback"]["why"] == "rc" and lines(c["det"], "STAT")[-5] == "STAT s3r_rounds 1"
          and not any(ln.startswith("STAT s3r_giveback") for ln in lines(c["det"], "STAT")))

    # ------------------------------------------------------------ A5. skips (no GIVEBACK process)
    SK = [("no BALL array", dict(per_array=[{"ref": "U2", "kept": True}, {"ref": "U1", "kept": True}]), {}, "no-ball"),
          ("BALL withdrawn", dict(per_array=[{"ref": "U2", "kept": True}, {"ref": "U1", "kept": False, "ball_kept": False}]),
           {}, "no-ball"),
          ("no escfirst.json", dict(no_s1e=True), {}, "no-ball"),
          ("S3 read the real board", {}, {"b3": "board"}, "no-ball"),
          ("no candidate", dict(opens=[(4, "walled"), (6, "time"), (8, "time"), (9, "time"), (11, "walled")]), {}, "none"),
          ("escape not in detail.routes", dict(r1_drop=(11,)), {}, "escape-missing"),
          ("no room", {}, {"t_board": 2200.0}, "no-room")]
    bad = []
    for nm, mk, kw, why in SK:
        c = make_case("skip_" + re.sub(r"\W", "_", nm), **mk)
        if kw.get("b3") == "board":
            kw = dict(kw, b3=c["board"])
        rec, calls, _ = call_run(c, dict(REJ_K2), **kw)
        g = rec.get("giveback") or {}
        if not (rec["ok"] and untouched(c) and g.get("ran") is False and g.get("why") == why
                and not any(os.path.basename(x["cmd"][3]) == "detail_gb.routes" for x in calls)
                and not os.path.exists(gpath(c, "pre_gb.routes"))):
            bad.append((nm, g, rec.get("error"), len(calls)))
    check("A5. no GIVEBACK round when (%s): ran false with the reason, no process, no pre_gb, detail.routes untouched"
          % ", ".join(n for n, _, _, _ in SK), not bad, bad)
    c = make_case("skip_s3r")
    rec, calls, _ = call_run(c, {}, tier="medium")
    check("A5. S3R itself does not run (tier): giveback ran false, why s3r-skip; no process",
          rec["ran"] is False and rec.get("giveback") == {"ran": False, "accepted": False, "why": "s3r-skip"} and not calls, rec)
    c = make_case("error")
    with open(os.path.join(c["sd"], "escapes_kept.routes"), "w", encoding="ascii", newline="\n") as f:
        f.write("PCBR-ROUTES 1\nSOURCE 0\nT 1 0 0 100000 F 1 2 3 4\n")   # truncated (no END)
    rec, calls, _ = call_run(c, dict(REJ_K2))
    g = rec.get("giveback") or {}
    check("A5. an error inside GIVEBACK (a truncated escapes_kept.routes): S3r ok, giveback why error with the message, "
          "detail.routes untouched, no GIVEBACK process",
          rec["ok"] and g.get("why") == "error" and "truncated" in g.get("error", "") and untouched(c) and len(calls) == 1, g)

    # ------------------------------------------------------------ A6. the swap alone changes no count
    c = make_case("identity", oc={1: 1, 2: 2, 4: 1, 5: 1, 6: 1, 7: 1, 8: 1, 9: 1, 11: 2})
    rec, calls, _ = call_run(c, dict(REJ_K2, gb={"pins": True, "joined": {7: 6}}))
    g = rec.get("giveback") or {}
    olines, _ = R.only_lines(c["only"])
    gl = raw(gpath(c, "only_gb.txt")).decode("ascii").splitlines()
    check("A6. identity: round 1's open connections of the candidates = their pins - 1 (net 7: 6 joined) with the slot; a "
          "round that routes nothing, counted on the same pins with the ball, gives the same count: oc_before = oc_after "
          "= 5, completed 0, rejected no-gain (the swap alone never makes the count fall or rise)",
          g.get("oc_before") == 5 and g.get("oc_after") == 5 and g.get("completed") == 0 and g.get("why") == "no-gain"
          and untouched(c) and len(gl) == 4
          and all(len(set(gl[i].split()[2:])) == len(set(olines[n][0].split()[2:])) for i, n in enumerate((1, 2, 5, 7))), g)
    c = make_case("dup", only_edit=lambda t: t.replace("ONLY 1 33 10\n", "ONLY 1 33 10 0\n"))
    cur = pcbr_io.read_routes(c["det"])
    kinds, _ = R.scan_board(c["b3"])
    olines, _ = R.only_lines(c["only"])
    pl = R.gb_plan(c["wd"], c["b3"], c["board"], cur, olines, kinds)
    check("A6. dup guard: a slot whose ball is already on the line is not given back (the swap would merge two pins): "
          "net 1 not a candidate, dup 1, its escape kept",
          olines[1] == ["ONLY 1 33 10 0"] and pl["cands"] == [2, 5, 7] and pl["dup"] == 1
          and not any(k_[1] == 1 for k_ in pl["remove"]), (pl["cands"], pl["dup"]))

    # ------------------------------------------------------------ A7. the switch off in s3_rounds.run
    c = make_case("off")
    c2 = make_case("off_on")
    rec0, calls0, _ = call_run(c, {2: {"done": [2, 8]}}, giveback=False)
    rec1, calls1, _ = call_run(c2, {2: {"done": [2, 8]}}, giveback=True)
    rs = lambda r_: [(e["k"], e.get("residue"), e["accepted"], e["why"], e.get("completed")) for e in r_["rounds"]]  # noqa: E731
    check("A7. giveback False (the default): no giveback key, no *_gb file, one call (round 2); giveback True with a "
          "round that gains nothing: one more call, rejected, and the rounds, their record and detail.routes the same",
          "giveback" not in rec0 and not any(f.endswith(("_gb.routes", "_gb.txt")) for f in os.listdir(os.path.join(c["wd"], "s3r")))
          and [os.path.basename(x["cmd"][3]) for x in calls0] == ["detail_r2.routes"]
          and [os.path.basename(x["cmd"][3]) for x in calls1] == ["detail_r2.routes", "detail_gb.routes"]
          and rec1["giveback"]["why"] == "no-gain" and rs(rec0) == rs(rec1)
          and all(rec0[k_] == rec1[k_] for k_ in ("ok", "ran", "why", "accepted", "open_r1", "open_after"))
          and raw(c["det"]) == raw(c2["det"]), (rec0, rec1))


# ================================================================ B / C. pipeline.run_board with fakes
def step(cmd):
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    return "pcbr " + str(cmd[1])


FIXED_MT = 4.1e9
R1P_OPEN = [(1, "walled"), (2, "walled"), (3, "time"), (6, "time"), (7, "time"), (8, "time"), (9, "time")]
R1P_OC = {1: 1, 2: 1, 3: 1, 6: 1, 7: 1, 8: 1, 9: 3}
PPLAN = {2: {"done": [6]}, "gb": {"done": [1, 2]}}


def _write(path, text):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    os.utime(path, (FIXED_MT, FIXED_MT))


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class PFake:
    """subprocess.run stand-in: S0 copies the synthetic board; `pcbr detail` round 1 passes its --pre copper through and
    writes one S3 track per net 1-9, OPEN R1P_OPEN and, under PCBR_OPEN_ALL=1, STAT open_conn_all; a round
    (s3r\\detail_r<k> / detail_gb) is fake_round; `pcbr opt` notes its input's bytes and passes its copper through."""

    def __init__(self, sample, plan):
        self.sample, self.plan, self.calls, self.opt_in = sample, plan, [], []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        s = step(cmd)
        self.calls.append((list(cmd), dict(kw)))
        env = kw.get("env") or {}
        if s == "strip":
            os.makedirs(cmd[4], exist_ok=True)
            _write(os.path.join(cmd[4], "input.kicad_pcb"), "(kicad_pcb)")
        elif s in ("one", "ref"):
            d_ = cmd[4]
            os.makedirs(d_, exist_ok=True)
            shutil.copyfile(self.sample, os.path.join(d_, "board.pcbr"))
            os.utime(os.path.join(d_, "board.pcbr"), (FIXED_MT, FIXED_MT))
            if s == "one":
                _write(os.path.join(d_, "bare.kicad_pcb"), "(kicad_pcb)")
                _write(os.path.join(d_, "s0_stats.json"), json.dumps({"pads": 1}))
            else:
                _write(os.path.join(d_, "human.routes"), "PCBR-ROUTES 1\n")
                _write(os.path.join(d_, "human_stats.json"), json.dumps({"vias": 1}))
        elif s == "pcbr detail" and round_key(cmd[3]) is not None:
            rc, out, err, dt = fake_round(cmd, env, kw.get("timeout"), self.plan)
            if err == "timeout":
                raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
            return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr=err)
        elif s == "pcbr detail":
            tl = float(cmd[cmd.index("--time-limit") + 1])
            pre = pcbr_io.read_routes(cmd[cmd.index("--pre") + 1]) if "--pre" in cmd else {"tracks": [], "vias": []}
            st = [("seconds_work", "%.3f" % (0.9 * tl)), ("open_connections", str(sum(R1P_OC.values()))),
                  ("open_conn_top", "GND:3")]
            if env.get("PCBR_OPEN_ALL") == "1":
                st.append(("open_conn_all", ",".join("%d:%d" % kv for kv in sorted(R1P_OC.items()))))
            pcbr_io.write_routes(cmd[3], {"stage": "detail", "open": R1P_OPEN, "stats": Stats(st), "vias": list(pre["vias"]),
                                          "tracks": list(pre["tracks"]) + [tr(n, 0, (n * MM, 2 * MM), (n * MM + H, 2 * MM), "-")
                                                                          for n in range(1, 10)]}, fnv(cmd[2]))
            os.utime(cmd[3], (FIXED_MT, FIXED_MT))
        elif s == "pcbr opt":
            tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
            src = {"tracks": [], "vias": []}
            if os.path.exists(cmd[3]):
                self.opt_in.append((cmd[3], raw(cmd[3])))
                try:
                    src = pcbr_io.read_routes(cmd[3])
                except ValueError:
                    pass
            pcbr_io.write_routes(cmd[4], {"stage": "opt", "tracks": src["tracks"], "vias": src["vias"], "open": [(4, "open")],
                                          "stats": Stats([("seconds_work", "%.3f" % (0.9 * tl))])}, fnv(cmd[2]))
            os.utime(cmd[4], (FIXED_MT, FIXED_MT))
        else:
            raise RuntimeError("unexpected subprocess %r" % (cmd,))
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    rp = routes_path or os.path.join(wd, "opt.routes")
    return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": 499, "c1_complete": False,
            "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": False,
            "drc_route_errors": 0, "wl_exact_mm": 100.0, "vias": 3, "time_s": round((time_s or 0.0) + 1.0, 2),
            "signed": os.path.basename(rp), "signed_bytes": raw(rp).decode("ascii") if os.path.exists(rp) else None}


def pipeline_run(name, env, plan=PPLAN):
    """run_board on test_s1_escape's synthetic board (4 x 4 BGA U1, nets 1-8, GND 9) on the hard tier, every process
    faked; S1e's children are test_s1e_ball's BallRunner (σ 3: balls 0-4 handed over by BALL, 7, 8, 11 failed)."""
    import pipeline as P
    import signoff as SG
    import kicad_step
    import test_s1_escape as TE
    import test_s1e_ball as TB
    kicad_step.USER_CFG_WIN = False
    root = os.path.join(TMP, name)
    os.makedirs(os.path.join(root, "synth"))
    board = TE.synth_board(os.path.join(root, "synth", "board.pcbr"))
    os.utime(board, (FIXED_MT, FIXED_MT))
    orig = os.path.join(root, "orig.kicad_pcb")
    _write(orig, "(kicad_pcb)")
    wd = os.path.join(root, "boards", "b")
    fake = PFake(board, plan)
    signed = []
    saved_env = dict(os.environ)
    sys.modules.pop("s3_rounds", None)
    real = (subprocess.run, P.kicad_lock, SG.signoff, P.S3_ADAPT, S.run_child)
    os.environ.update(env)

    def so(*a, **k):
        r_ = fake_signoff(*a, **k)
        signed.append(r_.pop("signed_bytes"))
        return r_
    subprocess.run, P.kicad_lock, SG.signoff, P.S3_ADAPT = fake, _nolock, so, False
    S.run_child = TB.BallRunner({"U1": TB.esc_cfg()})
    err, tb, row = None, None, None
    try:
        row = P.run_board(orig, wd, board_id="b", pcbr=os.path.join(root, "pcbr_fake"), threads=4, ingest=P.INGEST)
    except Exception as e:  # noqa: BLE001
        err, tb = repr(e), traceback.format_exc()
    finally:
        imported = "s3_rounds" in sys.modules
        sys.modules["s3_rounds"] = R
        subprocess.run, P.kicad_lock, SG.signoff, P.S3_ADAPT, S.run_child = real
        os.environ.clear()
        os.environ.update(saved_env)
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    files = {}
    for dp, _, fns in os.walk(wd):
        for fn in fns:
            q = os.path.join(dp, fn)
            files[os.path.relpath(q, wd)] = raw(q) if fn.endswith((".routes", ".txt")) else None
    return {"row": row, "err": err, "tb": tb, "stages": rd("stages.json"), "pipe": rd("pipeline.json"),
            "rowfile": rd("row.json"), "calls": fake.calls, "opt_in": fake.opt_in, "imported": imported, "root": root,
            "wd": wd, "files": files, "signed": signed}


DROP_KEYS = ("s", "t", "seconds", "code", "pid", "mtime_ns", "ctime_ns", "ino", "dev")


def norm(x, tags, in_sig=False):
    if isinstance(x, dict):
        return {k: norm(v, tags, k == "sig") for k, v in x.items() if not (k in DROP_KEYS or k.endswith("_s"))}
    if isinstance(x, (list, tuple)):
        return [norm(v, tags) for v in x]
    if isinstance(x, bytes):
        x = x.decode("ascii", "replace")
    if isinstance(x, str):
        for a, b in tags:
            x = x.replace(a, b)
        x = re.sub(r"[0-9a-f]{32}", "CID", x)
        if in_sig:
            x = re.sub(r"(?<![0-9a-f])[0-9a-f]{16}(?![0-9a-f])", "H", x)   # _sig's mtime-based hashes
    return x


def view(Rx, pydir):
    tags = [(Rx["root"], "ROOT"), (TMP, "TMP"), (pydir, "PYDIR"), (sys.executable, "PY")]
    calls = [[c, {k: v for k, v in kw.items() if k != "env"},
              {k: v for k, v in (kw.get("env") or {}).items() if k != "PCBR_KICAD_STEP_CHILD"}] for c, kw in Rx["calls"]]
    v = {k: Rx[k] for k in ("err", "stages", "pipe", "rowfile", "row", "files", "signed")}
    v["calls"] = calls
    return json.loads(json.dumps(norm(v, tags), sort_keys=True, default=str))


def first_diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return "%s/%s: only in %s" % (path, k, "b" if k not in a else "a")
            dd = first_diff(a[k], b[k], "%s/%s" % (path, k))
            if dd:
                return dd
        return None
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            dd = first_diff(x, y, "%s[%d]" % (path, i))
            if dd:
                return dd
        return None if len(a) == len(b) else "%s: lengths %d / %d" % (path, len(a), len(b))
    return None if a == b else "%s: %r / %r" % (path, str(a)[:300], str(b)[:300])


TH = {"PCBR_TIER_HARD": "1", "PCBR_S1E": "1", "PCBR_S1E_BALL": "1"}
det_calls = lambda Rx: [(c, kw) for c, kw in Rx["calls"] if step(c) == "pcbr detail"]  # noqa: E731


def part_b():
    from collections import Counter
    Ron = pipeline_run("B_on", dict(TH, PCBR_S3R="1", PCBR_S3R_GIVEBACK="1"))
    st = Ron["stages"] or {}
    s3r = st.get("S3r") or {}
    gb = s3r.get("giveback") or {}
    wd = Ron["wd"]
    dc = det_calls(Ron)
    check("B1. on (S1e BALL + S3R + GIVEBACK, hard tier): run_board ends without an error; S1e handed over 5 BALL slots; "
          "pcbr detail = round 1 on the S3 copy, round 2, the GIVEBACK round (round 3: few)",
          Ron["err"] is None and (st.get("S1e") or {}).get("ball_arrays") == 1
          and [os.path.basename(c_[3]) for c_, _ in dc] == ["detail.routes", "detail_r2.routes", "detail_gb.routes"]
          and all(same_path(c_[2], os.path.join(wd, "s1e", "board_s3.pcbr")) for c_, _ in dc), (Ron["tb"], [c_[3] for c_, _ in dc]))
    check("B1. sig3 has |s3r|gb before the mode suffix; the S3r record's sig = sig3 + |r (it carries |gb)",
          "|hard" in st.get("S3", {}).get("sig", "") and "|s3r|gb|L0" in st.get("S3", {}).get("sig", "")
          and s3r.get("sig") == st["S3"]["sig"] + "|r", (st.get("S3", {}).get("sig"), s3r.get("sig")))
    check("B1. the S3r record's giveback: ran, accepted, candidates 3 (nets 1, 2 walled; 3 time), balls 3, items_removed 3, "
          "completed 2, oc_before 3, oc_after 1, seconds; in pipeline.json and the row",
          gb.get("ran") and gb.get("accepted") and gb.get("candidates") == 3 and gb.get("walled") == 2 and gb.get("balls") == 3
          and gb.get("items_removed") == 3 and gb.get("completed") == 2 and gb.get("oc_before") == 3 and gb.get("oc_after") == 1
          and "seconds" in gb and "giveback" in ((Ron["pipe"] or {}).get("stages") or {}).get("S3r", {})
          and "giveback" in ((Ron["rowfile"] or {}).get("pipeline") or {}).get("S3r", {}), (gb, Ron["tb"]))
    esc = pcbr_io.read_routes(os.path.join(wd, "s1e", "escapes_kept.routes"))
    given = keys([x for x in esc["tracks"] + esc["vias"] if x["net"] in (1, 2, 3)])
    other = keys([x for x in esc["tracks"] + esc["vias"] if x["net"] not in (1, 2, 3)])
    oin = [(p_, b) for p_, b in Ron["opt_in"] if os.path.dirname(p_) == wd]
    s5_in = {"tracks": [], "vias": []}
    if oin:   # the bytes S5 read, as it read them
        tmp5 = os.path.join(Ron["root"], "s5_input.routes")
        with open(tmp5, "wb") as f:
            f.write(oin[0][1])
        s5_in = pcbr_io.read_routes(tmp5)
    check("B1. S5 (pcbr opt board.pcbr detail.routes) reads the composed detail.routes: none of the 3 given-back escape "
          "items (nets 1-3), the 2 other BALL escapes (nets 4, 5) still F; every F item = pre_s3's less the given-back",
          len(oin) == 1 and same_path(oin[0][0], os.path.join(wd, "detail.routes")) and sum(given.values()) == 3
          and not (keys(s5_in["tracks"] + s5_in["vias"]) & given) and not (other - fkeys(s5_in))
          and fkeys(s5_in) == keys([x for x in pcbr_io.read_routes(os.path.join(wd, "s1e", "pre_s3.routes"))["tracks"]
                                    if x["net"] not in (1, 2, 3)]), (len(oin), fkeys(s5_in)))
    opt = pcbr_io.read_routes(os.path.join(wd, "opt.routes"))
    check("B1. opt.routes (the fake S5 passes its input's copper through) has none of the given-back escape items, and "
          "the sign-off got exactly opt.routes",
          not (keys(opt["tracks"] + opt["vias"]) & given) and Ron["signed"] == [raw(os.path.join(wd, "opt.routes")).decode("ascii")],
          len(Ron["signed"]))
    i_gb = next(i for i, (c_, _) in enumerate(Ron["calls"]) if step(c_) == "pcbr detail" and round_key(c_[3]) == "gb")
    later = Ron["calls"][i_gb + 1:]
    bad = [c_ for c_, kw in later if any(("pre_s3" in str(a) or "escapes_kept" in str(a) or "planes.routes" in str(a)
                                          or os.sep + "s1e" + os.sep in str(a)) for a in c_)
           or any("s1e" in str(v) for k, v in (kw.get("env") or {}).items() if k == "PCBR_ONLY")]
    check("B1. no process after the GIVEBACK round reads S1e's copper or files (pre_s3.routes, escapes_kept.routes, s1e\\): "
          "%d later calls (S5 %s)" % (len(later), [os.path.basename(str(x)) for x in (later[0][0] if later else [])]),
          later and not bad and step(later[0][0]) == "pcbr opt", bad)
    src = open(os.path.join(PYDIR, "pipeline.py"), encoding="utf-8").read()
    after = src[src.index("# ---- S5 opt (limits from the deterministic board clock"):]
    check("B1. pipeline.py after S3: s1_escape is called only for open_slot_nets (OPEN lines of detail / opt.routes); no "
          "reader of pre_s3, escapes_kept or planes.routes; S5 reads board_file + detail.routes",
          set(re.findall(r"s1_escape\.(\w+)", after)) == {"open_slot_nets"} and "pre_s3" not in after
          and "escapes_kept" not in after and "planes.routes" not in after
          and 'cmd = [pcbr, "opt", board_file, p("detail.routes"), p("opt.routes")' in after)
    s1src = open(os.path.join(PYDIR, "s1_escape.py"), encoding="utf-8").read()
    check("B1. s1_escape.restore_source rewrites the SOURCE line only (no copper read or written); open_slot_nets reads "
          "slots.json and OPEN lines",
          "lines[i] = b\"SOURCE \" + h_real" in s1src and "read_routes" not in s1src[s1src.index("def restore_source"):
                                                                                     s1src.index("def open_nets_with_escapes")])
    comp = pcbr_io.read_routes(os.path.join(wd, "detail.routes"))
    pre_s3 = pcbr_io.read_routes(os.path.join(wd, "s1e", "pre_s3.routes"))
    check("B1. detail.routes: F items = pre_s3's less exactly the given-back escapes; OPEN = 3 (round 2's), 7, 8, 9; STAT "
          "s3r_rounds 1, s3r_giveback 3; SOURCE = board.pcbr's (restore_source ran on the round's output)",
          fkeys(pre_s3) - fkeys(comp) == given and not (fkeys(comp) - fkeys(pre_s3))
          and [n for n, _ in comp["open"]] == [3, 7, 8, 9] and comp["stats"].get("s3r_rounds") == 1
          and comp["stats"].get("s3r_giveback") == 3 and comp["source"] == fnv(os.path.join(wd, "board.pcbr"))
          and pcbr_io.read_routes(os.path.join(wd, "s3r", "detail_gb.routes"))["source"] == fnv(os.path.join(wd, "board.pcbr")),
          (comp["open"], comp["stats"]))
    check("B1. only_gb.txt: nets 1, 2, 3 with their balls 0, 1, 2 back as pins (the S3 list's other pins as they were)",
          [ln.split()[:3] for ln in raw(os.path.join(wd, "s3r", "only_gb.txt")).decode("ascii").splitlines()]
          == [["ONLY", "1", "0"], ["ONLY", "2", "1"], ["ONLY", "3", "2"]])
    check("B1. the row: S3r with giveback in pipeline, s1e_open_slot_nets read from OPEN lines",
          "s1e_open_slot_nets" in (Ron["rowfile"] or {}) and (Ron["rowfile"] or {}).get("stage_s", {}).get("S3r") is not None)
    Rg = pipeline_run("B_gb_only", dict(TH, PCBR_S3R_GIVEBACK="1"))
    Rs = pipeline_run("B_s3r_only", dict(TH, PCBR_S3R="1"))
    sg, ss_ = Rg["stages"] or {}, Rs["stages"] or {}
    check("B2. GIVEBACK=1 without S3R: no S3r record, s3_rounds never imported, sig3 without |gb, no s3r dir",
          Rg["err"] is None and "S3r" not in sg and not Rg["imported"] and "|gb" not in sg.get("S3", {}).get("sig", "")
          and not any(k_.startswith("s3r") for k_ in Rg["files"]), (Rg["tb"], list(sg)))
    check("B2. S3R=1 alone: the S3r record has no giveback, sig3 has |s3r and no |gb, no *_gb file",
          Rs["err"] is None and "giveback" not in (ss_.get("S3r") or {}) and "|s3r|L0" in ss_.get("S3", {}).get("sig", "")
          and not any("_gb" in k_ for k_ in Rs["files"]), (Rs["tb"], ss_.get("S3r")))


def arm_main():
    env = json.loads(_opt("--env"))
    Rx = pipeline_run(_opt("--name"), env)
    with open(_opt("--out"), "w", encoding="utf-8") as f:
        json.dump({"view": view(Rx, PYDIR), "err": Rx["err"], "tb": Rx["tb"]}, f, sort_keys=True, default=str)
    return 0


def run_arm(pydir, name, env):
    out = os.path.join(TMP, name + ".json")
    test = os.path.abspath(__file__)
    pre = ([RUNNER[0], RUNNER[1], HARNESS or "-"] if RUNNER else [])
    cmd = [sys.executable, "-I"] + pre + [test, "--arm", pydir, "--root", os.path.join(TMP, name), "--name", "run",
                                          "--out", out, "--env", json.dumps(env)] + (["--harness", HARNESS] if HARNESS else [])
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    if not os.path.exists(out):
        return {"view": None, "err": "arm failed rc=%s: %s" % (p.returncode, (p.stderr or "")[-1500:]), "tb": None}
    with open(out, encoding="utf-8") as f:
        return json.load(f)


def part_c():
    old = os.path.abspath(OLD)
    base = dict(TH, PCBR_S3R="1")
    cases = [("unset", base), ("zero", dict(base, PCBR_S3R_GIVEBACK="0")), ("empty", dict(base, PCBR_S3R_GIVEBACK="")),
             ("true", dict(base, PCBR_S3R_GIVEBACK="true")), ("no_s3r", dict(TH, PCBR_S3R_GIVEBACK="1"))]
    bad, views = [], {}
    for nm, env in cases:
        a = run_arm(old, "C_old_" + nm, env)
        b = run_arm(PYDIR, "C_new_" + nm, env)
        views[nm] = b["view"]
        dd = first_diff(a["view"], b["view"]) if a["view"] is not None and b["view"] is not None else "arm: %s / %s" % (a["err"], b["err"])
        if dd or a["err"] or b["err"]:
            bad.append((nm, dd, a["err"], b["err"], (a.get("tb") or b.get("tb") or "")[-800:]))
    v = views.get("unset") or {}
    st = v.get("stages") or {}
    check("C. the arms are not empty: S1e handed over BALL slots (ball_arrays 1), S3R ran a round on the S3 copy "
          "(detail_r2.routes), S5 and the sign-off ran",
          (st.get("S1e") or {}).get("ball_arrays") == 1 and (st.get("S3r") or {}).get("ran") is True
          and any(str(c_[0][3]).endswith("detail_r2.routes") for c_ in v.get("calls") or [] if len(c_[0]) > 3)
          and "S5" in st and "S6" in st and len(v.get("signed") or []) == 1, list(st))
    check("C. off = b4776a4 (subprocess arms, the same fakes, a fixed clock; S1e BALL + S3R on, the hard tier): "
          "PCBR_S3R_GIVEBACK unset / '0' / '' / 'true', and GIVEBACK=1 without S3R: every call (argv, timeout, env), "
          "stages.json, pipeline.json, row.json, the row and every .routes / .txt file identical", not bad, bad[:2])
    env = dict(base, PCBR_S3R_GIVEBACK="1")
    a = run_arm(old, "C_old_ctrl", env)
    b = run_arm(PYDIR, "C_new_ctrl", env)
    dd = first_diff(a["view"], b["view"]) if a["view"] and b["view"] else None
    check("C. control: the same comparison with GIVEBACK=1 and S3R=1 (the same env in both arms) finds a difference (%s)"
          % str(dd)[:120], dd is not None)


def main():
    if ARM:
        return arm_main()
    part_a()
    part_b()
    if OLD:
        part_c()
    print("\n%s: %d checks, %d failed; %.0f s; tmp %s" % ("ALL OK" if not FAIL else "FAILED", NCHK[0], len(FAIL),
                                                         time.time() - T0, TMP))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
