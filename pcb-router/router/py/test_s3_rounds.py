"""S3R (PCBR_S3R=1, py\\s3_rounds.py; design\\G_SYNTH_20261120.md row 4, G_DIRECTION_A_FABLE.md 3.3 part B / 3.7 / 3.8,
G_CROSS_B_on_A.md 4.2 amendment b). Fakes only: no pcbr, no KiCad, no box, no real hard board.

  venv python -I wrap.py <harness> test_s3_rounds.py --tmp <dir> [--old <pipeline.py at a5751d2>]

A. s3_rounds.run with a fake `pcbr detail` (run_router) on hand-made round-1 files: residue selection (zone nets out,
   the reasons, the big-and-nearly-done skip, amendment b, walled out, ONLY list), pre_r<k> flags, only_r<k> lines, the
   round's environment and --time-limit clamp, acceptance and each rejection (detail.routes byte for byte untouched),
   compose (frozen items as they were, OPEN merged, round 1's STAT lines unchanged + s3r_*, detail_r1.routes kept once),
   small-gain, two accepted rounds, the room check (no-room, a grid of elapsed / wall_1 / residue), the skip conditions.
B. pipeline.run_board with the fakes of test_ladder.py: switch off (s3_rounds never imported, no S3r record, no s3r dir,
   no PCBR_OPEN_ALL; with --old: every call, env, stages.json, pipeline.json, row and file as a5751d2's, also for
   PCBR_S3R '0' / '' / 'true'); switch on, hard tier: round 1 gets PCBR_OPEN_ALL=1, sig3 '|s3r', the S3 record is round
   1's, the S3r record, S5 reads the composed detail.routes; switch on, not hard tier: S3r ran false (tier)."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import tempfile
import time
import traceback

ARGS = sys.argv[1:]


def _opt(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else None


TMPBASE, OLD = _opt("--tmp"), _opt("--old")
PY = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PY)
FAIL = []
NCHK = [0]
T0 = time.time()


def check(name, cond, info=None):
    NCHK[0] += 1
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
        if info is not None:
            print("     " + str(info)[:900])
    return cond


if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_s3_rounds", TMPBASE)
TMP = tempfile.mkdtemp(prefix="s3r_", dir=TMPBASE)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
import pcbr_io  # noqa: E402
import s3_rounds as R  # noqa: E402

MM = 1_000_000


def raw(path):
    with open(path, "rb") as f:
        return f.read()


def lines(path, kw):
    return [ln for ln in raw(path).decode("ascii").splitlines() if ln.split(" ", 1)[0] == kw]


def fnv(path):
    return pcbr_io.fnv1a64_file(path).lower()


def same_path(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


# ================================================================ A. fixtures
def tr(net, flags, x, y, layer=0):
    return {"net": net, "layer": layer, "pid": 0, "width": 100000, "flags": flags, "a": (x, y), "b": (x + MM // 2, y)}


def via(net, flags, x, y):
    return {"net": net, "sid": 0, "x": x, "y": y, "dia": 400000, "drill": 200000, "flags": flags}


# (net, kind, pads, round-1 reason or None, round-1 open connections)
NETS = [(1, "S", 2, None, 0), (2, "S", 2, None, 0),
        (3, "S", 2, "time", 1), (4, "S", 2, "open", 1), (5, "S", 2, "strict-fail", 1),
        (6, "S", 8, "time", 2),        # big and nearly done: 8 pads, 2 x 3 <= 7 -> frozen
        (7, "S", 6, "time", 2),        # 6 pads, 2 x 3 > 5 -> residue
        (8, "Z", 4, "time", 3),        # zone net: never
        (9, "S", 2, "blocked", 1),     # amendment b: two pads
        (10, "S", 4, "no-access", 3),  # amendment b: oc 3 >= 4 - 1
        (11, "S", 4, "blocked", 2),    # blocked, partly joined: frozen
        (12, "S", 2, "walled", 1),     # walled: never
        (13, "S", 2, "time", 1)]       # not in the ONLY list: never
RESIDUE = [3, 4, 5, 7, 9, 10]


def make_case(name, nets=NETS, only=True, pre=True, oca=True, vflash=False, not_in_only=(13,)):
    """A work dir with board.pcbr (NET / PAD lines), only.txt (net 7 on two lines), pre.routes (F copper: one track
    per zone net, an escape of net 3) and detail.routes = round 1: the F copper, one S3 track per net (net 2's with
    flag N, net 1 also a via), a track of each zone net, the OPEN lines and the STATs."""
    wd = os.path.join(TMP, name)
    testkeep.rmtree(wd, ignore_errors=True)
    os.makedirs(wd)
    nmax = max(n for n, *_ in nets)
    L = ["PCBR 1", "BOARD t", "NET 0 % 0 0 X"] + ["NET %d N%d 0 -1 %s" % (n, n, dict((x[0], x[1]) for x in nets).get(n, "S"))
                                                 for n in range(1, nmax + 1)]
    pads, pid = {}, 0
    for n, _, np_, _, _ in nets:
        for _ in range(np_):
            L.append("PAD %d 0 %d %d %d %d smd 0" % (pid, pid, n, pid * MM, 0))
            pads.setdefault(n, []).append(pid)
            pid += 1
    board = os.path.join(wd, "board.pcbr")
    with open(board, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(L + ["END"]) + "\n")
    c = {"wd": wd, "board": board, "pads": pads, "only": None, "pre": None}
    if only:
        c["only"] = os.path.join(wd, "only.txt")
        with open(c["only"], "w", encoding="ascii", newline="\n") as f:
            f.write("# round 1's list\n")
            for n, _, _, _, _ in nets:
                if n in not_in_only:
                    continue
                if n == 7:
                    f.write("ONLY 7 %s\nONLY 7 %s\n" % (" ".join(map(str, pads[7][:3])), " ".join(map(str, pads[7][3:]))))
                else:
                    f.write("ONLY %d %s\n" % (n, " ".join(map(str, pads[n]))))
    ftr = [tr(n, "F", 100 * MM, n * MM) for n, k, *_ in nets if k == "Z"] + [tr(3, "F", 101 * MM, 3 * MM)]
    fvi = [via(8, "F", 102 * MM, 8 * MM)] if any(n == 8 for n, *_ in nets) else []
    if pre:
        c["pre"] = os.path.join(wd, "pre.routes")
        pcbr_io.write_routes(c["pre"], {"stage": "pre", "tracks": ftr, "vias": fvi, "open": [], "stats": {}}, "00000000deadbeef")
    s3t = [tr(n, "N" if n == 2 else "-", 10 * MM, n * MM) for n, *_ in nets] + [tr(n, "-", 11 * MM, n * MM) for n, k, *_ in nets if k == "Z"]
    s3v = [via(1, "-", 12 * MM, 1 * MM)]
    opens = [(n, r) for n, _, _, r, _ in nets if r]
    oc = {n: c_ for n, _, _, r, c_ in nets if r and c_}
    st = [("nets_routed", str(sum(1 for x in nets if not x[3]))), ("nets_open", str(len(opens))),
          ("open_connections", str(sum(oc.values()))), ("open_conn_top", "N6:2")]
    if oca:
        st.append(("open_conn_all", ",".join("%d:%d" % kv for kv in sorted(oc.items())) or "-"))
    st += [("attempt_0", "phase=0,planar=0,seed=0,open=9,vias=1,wl_um=5,work_s=1.000"), ("seconds_work", "700.125"),
           ("backstop", "0"), ("dup", "1"), ("dup", "2")]
    c["det"] = os.path.join(wd, "detail.routes")
    pcbr_io.write_routes(c["det"], {"stage": "detail", "tracks": ftr + s3t, "vias": fvi + s3v, "open": opens,
                                    "stats": R._StatLines(st)}, fnv(board))
    if vflash:
        txt = raw(c["det"]).decode("ascii").replace("END\n", "VFLASH 0 0,1\nEND\n")
        with open(c["det"], "w", encoding="ascii", newline="\n") as f:
            f.write(txt)
    c["r1"] = raw(c["det"])
    return c


def fake_detail(cmd, env, timeout, plan):
    """`pcbr detail <board> <out> ... --pre <pre>` of a round: reads its ONLY nets and --pre file; writes the pre items
    as they are (S3 passes NO_OWNER copper through), one new track per ONLY net (flags '-', the first 'N'), OPEN lines
    and STATs per plan[k]: done (nets completed), oc ({net: open connections} of the rest, default 1), reason, rc,
    timeout, nofile, foreign (an item of net 1 without F), drop_pre, vflash, no_oca, backstop."""
    out = cmd[3]
    k = int(re.search(r"detail_r(\d+)\.routes$", out).group(1))
    p = plan.get(k, {})
    if p.get("timeout"):
        return -9, "", "timeout", float(timeout)
    if p.get("nofile"):
        return 2, "", "pcbr: error", 1.0
    nets = sorted({int(ln.split()[1]) for ln in raw(env["PCBR_ONLY"]).decode("ascii").splitlines() if ln.startswith("ONLY ")})
    pre = pcbr_io.read_routes(cmd[cmd.index("--pre") + 1])
    tracks, vias = list(pre["tracks"]), list(pre["vias"])
    if p.get("drop_pre"):
        tracks = tracks[p["drop_pre"]:]
    for i, n in enumerate(nets):
        tracks.append(tr(n, "N" if i == 0 else "-", 50 * MM + k * MM, n * MM))
    if p.get("foreign"):
        tracks.append(tr(1, "-", 60 * MM, MM))
    done = set(p.get("done", ()))
    oc = {n: p.get("oc", {}).get(n, 1) for n in nets if n not in done}
    opens = [(n, p.get("reason", {}).get(n, "time")) for n in nets if n not in done]
    st = [("open_connections", str(sum(oc.values())))]
    if env.get("PCBR_OPEN_ALL") == "1" and not p.get("no_oca"):
        st.append(("open_conn_all", ",".join("%d:%d" % kv for kv in sorted(oc.items()) if kv[1]) or "-"))
    st += [("seconds_work", "%.3f" % (0.5 * float(cmd[cmd.index("--time-limit") + 1]))), ("backstop", str(p.get("backstop", 0)))]
    pcbr_io.write_routes(out, {"stage": "detail", "tracks": tracks, "vias": vias, "open": opens, "stats": R._StatLines(st)},
                         fnv(cmd[2]))
    if p.get("vflash"):
        txt = raw(out).decode("ascii").replace("END\n", "VFLASH 0 0\nEND\n")
        with open(out, "w", encoding="ascii", newline="\n") as f:
            f.write(txt)
    return p.get("rc", 1 if opens else 0), "RESULT ok\n", "", 12.5


def call_run(c, plan, tier="hard", ok=True, errs=None, vcap=None, t_board=900.0, wall_1=300.0, env1=None, use_only=True,
             use_pre=True, restore_err_k=None, t_start=None):
    calls = []
    errs = [] if errs is None else errs

    def rr(cmd, timeout, env, log, wd_):
        calls.append({"cmd": list(cmd), "timeout": timeout, "env": dict(env), "wd": wd_})
        return fake_detail(cmd, env, timeout, plan)

    def src(out, b3, real):
        if restore_err_k and out.endswith("detail_r%d.routes" % restore_err_k):
            errs.append("S1e: %s not restored" % os.path.basename(out))

    e1 = {"PCBR_TIER_HARD": "1", "PCBR_S3_WALL": "1", "PCBR_OPEN_ALL": "1", "PCBR_BACKSTOP": "9"}
    if use_only and c["only"]:
        e1["PCBR_ONLY"] = c["only"]
    e1.update(env1 or {})
    argv = ["--pre", c["pre"]] if (use_pre and c["pre"]) else []
    rec = R.run(c["wd"], "pcbr_fake", 4, c["board"], c["board"], argv, e1, tier, ok, errs, vcap, wall_1, 742.5,
                time.time() if t_start is None else t_start, t_board, 3600, rr, src, [])
    return rec, calls, errs


def untouched(c):
    return raw(c["det"]) == c["r1"]


# ---------------------------------------------------------------- A1. residue selection (unit)
kinds, bp = R.scan_board(make_case("unit")["board"])
npads = {n: len(v) for n, v in bp.items()}
opens = [(n, r) for n, _, _, r, _ in NETS if r]
oc1 = {n: c_ for n, _, _, r, c_ in NETS if r}
onl = {n for n, *_ in NETS if n != 13}
res, big = R.select_residue(opens, oc1, kinds, npads, onl)
check("A1. residue = time / open / strict-fail nets and fully unconnected blocked / no-access nets (two pads, or oc >= pads - 1); "
      "zone net 8, walled 12, partly joined blocked 11, net 13 outside the ONLY list and big-and-nearly-done 6 out",
      res == RESIDUE and big == 1, (res, big))
check("A1. big and nearly done: >= 6 pads and oc x 3 <= pads - 1 (6 pads oc 1 out, oc 2 in; 5 pads oc 1 in; 8 pads oc 2 out, oc 3 in)",
      R.select_residue([(1, "time")], {1: 1}, {}, {1: 6})[0] == [] and R.select_residue([(1, "time")], {1: 2}, {}, {1: 6})[0] == [1]
      and R.select_residue([(1, "time")], {1: 1}, {}, {1: 5})[0] == [1] and R.select_residue([(1, "time")], {1: 2}, {}, {1: 8})[1] == 1
      and R.select_residue([(1, "time")], {1: 3}, {}, {1: 8})[0] == [1])
check("A1. zone nets never, whatever the reason; walled / kept / other reasons never; blocked 3 pads oc 2 in, oc 1 out",
      R.select_residue([(1, r) for r in ("time", "open", "strict-fail", "blocked", "no-access")][:1], {1: 1}, {1: "Z"}, {1: 2})[0] == []
      and all(R.select_residue([(1, r)], {1: 1}, {1: "Z"}, {1: 2})[0] == [] for r in ("time", "open", "strict-fail", "blocked", "no-access"))
      and all(R.select_residue([(1, r)], {1: 1}, {}, {1: 2})[0] == [] for r in ("walled", "kept", "-", ""))
      and R.select_residue([(1, "blocked")], {1: 2}, {}, {1: 3})[0] == [1] and R.select_residue([(1, "blocked")], {1: 1}, {}, {1: 3})[0] == [])
check("A1. as_fixed: '-' -> F, N -> FN, F and FN unchanged",
      [R.as_fixed({"flags": f})["flags"] for f in ("", "N", "F", "FN")] == ["F", "FN", "F", "FN"])
check("A1. round_tl = clamp(1.5 x residue, 60, 495)", [R.round_tl(n) for n in (3, 40, 100, 330, 400)] == [60.0, 60.0, 150.0, 495.0, 495.0])

# ---------------------------------------------------------------- A2. one accepted round, then few
c = make_case("acc")
rec, calls, errs = call_run(c, {2: {"done": [3, 4, 9], "oc": {7: 1, 10: 2}}})
d = os.path.join(c["wd"], "s3r")
pre2 = pcbr_io.read_routes(os.path.join(d, "pre_r2.routes"))
check("A2. run: ok, ran, one round (k 2) accepted, then round 3 stops on 'few' (2 nets left); one pcbr detail call",
      rec["ok"] and rec["ran"] and len(calls) == 1 and [(e["k"], e["accepted"], e["why"]) for e in rec["rounds"]] == [(2, True, None), (3, False, "few")]
      and rec["accepted"] == 1 and rec["why"] == "few" and rec["open_r1"] == 11 and rec["open_after"] == 8, rec)
e2 = rec["rounds"][0]
check("A2. round record: residue 6, skipped_big 1, tl 60 (clamp), rc, wall_s, work_s, completed 3, oc_before 9, oc_after 4, avail / est",
      e2["residue"] == 6 and e2["skipped_big"] == 1 and e2["tl"] == 60.0 and e2["rc"] == 1 and e2["wall_s"] == 12.5
      and e2["work_s"] == 30.0 and e2["completed"] == 3 and e2["oc_before"] == 9 and e2["oc_after"] == 4
      and abs(e2["avail_s"] - 1400) < 2 and abs(e2["est_s"] - 1.3 * 300 * 60 / 742.5) < 0.2, e2)
# pre_r2: every F item (zone copper, net 3's escape), every item of a non-residue net with F added; no own item of a residue net
r1_all = pcbr_io.read_routes(os.path.join(d, "detail_r1.routes"))
want_t = [R.as_fixed(t) for t in r1_all["tracks"] if "F" in t["flags"] or t["net"] not in RESIDUE]
want_v = [R.as_fixed(v) for v in r1_all["vias"] if "F" in v["flags"] or v["net"] not in RESIDUE]
check("A2. pre_r2.routes: every F item and every item of every non-residue net (zone net 8's S3 track too) with F added "
      "('-' -> F, N -> FN), no item of a residue net without F; SOURCE = round 1's --pre file's",
      pre2["tracks"] == want_t and pre2["vias"] == want_v and not pre2["open"]
      and all("F" in x["flags"] for x in pre2["tracks"] + pre2["vias"])
      and not any(x["net"] in RESIDUE and x["flags"] == "F" and x["a"][0] == 10 * MM for x in pre2["tracks"])
      and any(x["net"] == 2 and x["flags"] == "FN" for x in pre2["tracks"])
      and any(x["net"] == 8 and x["flags"] == "F" and x["a"][0] == 11 * MM for x in pre2["tracks"])
      and any(x["net"] == 3 and x["flags"] == "F" and x["a"][0] == 101 * MM for x in pre2["tracks"])
      and pre2["source"] == "00000000deadbeef", (pre2["tracks"][:4], len(want_t)))
ol = [ln for ln in raw(os.path.join(d, "only_r2.txt")).decode("ascii").splitlines()]
r1o = [ln for ln in raw(c["only"]).decode("ascii").splitlines() if ln.startswith("ONLY ") and int(ln.split()[1]) in RESIDUE]
check("A2. only_r2.txt: the round-1 ONLY lines of the residue nets, unchanged and in file order (net 7's two lines)", ol == r1o, (ol, r1o))
cl = calls[0]
env = cl["env"]
check("A2. the round's call: pcbr detail <board round 1 read> s3r\\detail_r2.routes --threads 4 --time-limit 60.0 --pre "
      "s3r\\pre_r2.routes, timeout = avail; env = round 1's (PCBR_S3_WALL, PCBR_TIER_HARD inherited) + PCBR_ONLY=only_r2, "
      "PCBR_OPEN_ALL=1, PCBR_NEGFRAC=0.5, PCBR_BACKSTOP = max(1, 0.75 x avail / tl); no PCBR_S3_POCKET",
      cl["cmd"] == ["pcbr_fake", "detail", c["board"], os.path.join(d, "detail_r2.routes"), "--threads", "4", "--time-limit",
                    "60.0", "--pre", os.path.join(d, "pre_r2.routes")]
      and abs(cl["timeout"] - e2["avail_s"]) < 0.1 and env["PCBR_ONLY"] == os.path.join(d, "only_r2.txt")
      and env["PCBR_OPEN_ALL"] == "1" and env["PCBR_NEGFRAC"] == "0.5" and env["PCBR_S3_WALL"] == "1" and env["PCBR_TIER_HARD"] == "1"
      and abs(float(env["PCBR_BACKSTOP"]) - max(1.0, 0.75 * cl["timeout"] / 60.0)) < 0.01 and "PCBR_S3_POCKET" not in env, cl)
# compose
comp = pcbr_io.read_routes(c["det"])
rk = pcbr_io.read_routes(os.path.join(d, "detail_r2.routes"))
cur_frozen_t = [t for t in r1_all["tracks"] if "F" in t["flags"] or t["net"] not in RESIDUE]
cur_frozen_v = [v for v in r1_all["vias"] if "F" in v["flags"] or v["net"] not in RESIDUE]
check("A2. compose: the frozen items with their original flags ('-', N kept), then the round's items without F; no round-1 "
      "item of a residue net without F",
      comp["tracks"] == cur_frozen_t + [t for t in rk["tracks"] if "F" not in t["flags"]]
      and comp["vias"] == cur_frozen_v + [v for v in rk["vias"] if "F" not in v["flags"]]
      and any(t["net"] == 2 and t["flags"] == "N" for t in comp["tracks"]) and any(v["net"] == 1 and v["flags"] == "" for v in comp["vias"])
      and not any(t["net"] in RESIDUE and t["flags"] != "F" and t["a"][0] == 10 * MM for t in comp["tracks"]))
want_open = sorted([o for o in r1_all["open"] if o[0] not in RESIDUE] + [o for o in rk["open"] if o[0] in RESIDUE])
check("A2. compose: OPEN = round 1's for non-residue nets + the round's for residue nets (5, 7, 10 open; 3, 4, 9 done), by net",
      comp["open"] == want_open and [n for n, _ in comp["open"]] == [5, 6, 7, 8, 10, 11, 12, 13], comp["open"])
st1, stc = lines(os.path.join(d, "detail_r1.routes"), "STAT"), lines(c["det"], "STAT")
check("A2. compose: round 1's STAT lines unchanged and in order (duplicates kept), then s3r_rounds 1, s3r_nets_open 8, "
      "s3r_open_connections (round 1's non-residue + the round's), s3r_seconds_work 30.000, s3r_backstop 0",
      stc == st1 + ["STAT s3r_rounds 1", "STAT s3r_nets_open 8", "STAT s3r_open_connections %d" % (2 + 3 + 2 + 1 + 1 + 1 + 1 + 2),
                    "STAT s3r_seconds_work 30.000", "STAT s3r_backstop 0"], stc[-6:])
check("A2. compose: SOURCE = the real board's hash; detail_r1.routes = round 1's file byte for byte; frozen T / V lines "
      "byte for byte round 1's",
      comp["source"] == fnv(c["board"]) and raw(os.path.join(d, "detail_r1.routes")) == c["r1"]
      and [ln for ln in lines(c["det"], "T") if ln in lines(os.path.join(d, "detail_r1.routes"), "T")]
      == [ln for ln in lines(os.path.join(d, "detail_r1.routes"), "T") if not (ln.split()[5] != "F" and int(ln.split()[1]) in RESIDUE)])
check("A2. no zone-net item changed: zone net 8's items in detail.routes = round 1's", [x for x in comp["tracks"] + comp["vias"] if x["net"] == 8]
      == [x for x in r1_all["tracks"] + r1_all["vias"] if x["net"] == 8])

# ---------------------------------------------------------------- A3. two accepted rounds
c = make_case("two")
rec, calls, _ = call_run(c, {2: {"done": [3, 4, 9], "oc": {5: 1, 7: 2, 10: 1}}, 3: {"done": [5, 7, 10]}})
d = os.path.join(c["wd"], "s3r")
check("A3. two accepted rounds (k 2: 6 nets, k 3: nets 5, 7, 10, now `time`), then the S3R_ROUNDS cap: why None; "
      "detail_r1.routes is round 1's (kept once, not round 2's composition); pre_r3 freezes round 2's copper of 3, 4, 9",
      [(e["k"], e["residue"], e["accepted"]) for e in rec["rounds"]] == [(2, 6, True), (3, 3, True)] and rec["why"] is None
      and len(calls) == 2 and raw(os.path.join(d, "detail_r1.routes")) == c["r1"]
      and lines(c["det"], "STAT")[-5:] == ["STAT s3r_rounds 2", "STAT s3r_nets_open 5", "STAT s3r_open_connections 9",
                                           "STAT s3r_seconds_work 60.000", "STAT s3r_backstop 0"]
      and lines(c["det"], "STAT")[:-5] == lines(os.path.join(d, "detail_r1.routes"), "STAT")
      and sorted({t["net"] for t in pcbr_io.read_routes(os.path.join(d, "pre_r3.routes"))["tracks"] if t["a"][0] == 52 * MM}) == [3, 4, 9],
      (rec["rounds"], lines(c["det"], "STAT")[-5:]))
c2 = pcbr_io.read_routes(c["det"])
check("A3. after round 3: the round-2 items of 3, 4, 9 with their original flags (N on the first), round 3's of 5, 7, 10",
      sorted((t["net"], t["flags"]) for t in c2["tracks"] if t["a"][0] in (52 * MM, 53 * MM))
      == [(3, "N"), (4, ""), (5, "N"), (7, ""), (9, ""), (10, "")])

# ---------------------------------------------------------------- A4. rejections: detail.routes byte for byte, no further round
REJ = [("rc 2", {2: {"done": [3, 4, 9], "rc": 2}}, "rc"), ("no file", {2: {"nofile": True}}, "rc"),
       ("killed", {2: {"timeout": True}}, "killed"), ("restore error", {2: {"done": [3, 4, 9]}}, "restore"),
       ("foreign item", {2: {"done": [3, 4, 9], "foreign": True}}, "foreign-copper"),
       ("F count", {2: {"done": [3, 4, 9], "drop_pre": 1}}, "f-count"),
       ("no net completed", {2: {"oc": {3: 1, 4: 1, 5: 1, 7: 1, 9: 1, 10: 1}}}, "no-gain"),
       ("oc not lower", {2: {"done": [3], "oc": {7: 2, 10: 4}}}, "no-gain"),
       ("no open_conn_all", {2: {"done": [3, 4, 9], "no_oca": True}}, "no-gain"),
       ("VFLASH in the round", {2: {"done": [3, 4, 9], "vflash": True}}, "records")]
bad4 = []
for nm, plan, why in REJ:
    c = make_case("rej_" + re.sub(r"\W", "_", nm))
    errs = []
    rec, calls, errs = call_run(c, plan, errs=errs, restore_err_k=2 if nm == "restore error" else None)
    e = (rec.get("rounds") or [{}])[0]
    if not (rec["ok"] and untouched(c) and len(calls) == 1 and len(rec["rounds"]) == 1 and e.get("accepted") is False
            and e.get("why") == why and rec["why"] == why and rec["accepted"] == 0 and rec["open_after"] == rec["open_r1"]
            and not os.path.exists(os.path.join(c["wd"], "s3r", "detail_r1.routes")) and not errs):
        bad4.append((nm, e, rec.get("error")))
check("A4. rejected (%s): detail.routes = round 1's byte for byte, no detail_r1.routes, no further round, why named; a "
      "restore error is taken off s1e_errs (the board goes on) and recorded" % ", ".join(n for n, _, _ in REJ), not bad4, bad4)
c = make_case("rej_restore2")
rec, _, errs = call_run(c, {2: {"done": [3, 4, 9]}}, restore_err_k=2)
check("A4. restore error: the round's record has restore_error; s1e_errs as before", rec["rounds"][0].get("restore_error", "").startswith("S1e:") and errs == [])
c = make_case("rej_r3")
rec, calls, _ = call_run(c, {2: {"done": [3, 4, 9], "oc": {5: 1, 7: 2, 10: 1}}, 3: {"rc": 3}})
check("A4. round 2 accepted, round 3 rejected (rc 3): detail.routes stays round 2's composition (s3r_rounds 1)",
      [(e["k"], e["accepted"], e["why"]) for e in rec["rounds"]] == [(2, True, None), (3, False, "rc")]
      and lines(c["det"], "STAT")[-5] == "STAT s3r_rounds 1" and raw(os.path.join(c["wd"], "s3r", "detail_r1.routes")) == c["r1"])

# ---------------------------------------------------------------- A5. small gain
c = make_case("small")
rec, calls, _ = call_run(c, {2: {"done": [3], "oc": {7: 1, 10: 2}}})
check("A5. small gain: round 2 accepted with 1 net completed (< max(3, 1 %% of 6)) -> composed, why small-gain, no round 3",
      [(e["k"], e["accepted"], e["why"]) for e in rec["rounds"]] == [(2, True, "small-gain")] and len(calls) == 1
      and not untouched(c) and lines(c["det"], "STAT")[-5] == "STAT s3r_rounds 1", rec["rounds"])

# ---------------------------------------------------------------- A6. room check
c = make_case("noroom")
rec, calls, _ = call_run(c, {2: {"done": [3, 4, 9]}}, t_board=2200.0)
check("A6. no room (elapsed 2200 s: avail 100 < 120): no process, why no-room, detail.routes untouched",
      not calls and untouched(c) and [(e["k"], e["why"]) for e in rec["rounds"]] == [(2, "no-room")] and rec["rounds"][0]["avail_s"] == 100.0, rec)
c = make_case("noroom_est")
rec, calls, _ = call_run(c, {2: {"done": [3, 4, 9]}}, t_board=1741.0, wall_1=1395.0)
check("A6. H37's numbers (1741 s before the rounds, round 1 1395 s wall): est above avail on a 495 s round -> no round "
      "(here tl 60: est %.0f vs avail %.0f)" % (1.3 * 1395 * 60 / 742.5, 3600 - 1300 - 1741),
      (not calls) == (3600 - 1300 - 1741 < max(120, 1.3 * 1395 * 60 / 742.5)) and 3600 - 1300 - 1741 < 1.3 * 1395 * 495 / 742.5)
c = make_case("elapsed_wall")
rec, calls, _ = call_run(c, {2: {"done": [3, 4, 9]}}, t_board=100.0, t_start=time.time() - 2250.0)
check("A6. elapsed = max(wall since _run_board's start, t_board): 2250 s since the start with t_board 100 -> no-room",
      not calls and rec["rounds"][0]["why"] == "no-room" and rec["rounds"][0]["avail_s"] <= 50.1, rec["rounds"])
# grid: every round started fits (elapsed + its kill + 1300 <= 3600); no-room exactly when avail < max(120, est)
big_nets = [(n, "S", 2, "time", 1) for n in range(1, 401)]
bad6 = []
for nres, nets_ in ((6, NETS), (100, big_nets[:100]), (400, big_nets)):
    for tb in (0.0, 600.0, 1100.0, 1500.0, 1900.0, 2150.0, 2250.0):
        for w1 in (100.0, 400.0, 900.0, 1400.0):
            c = make_case("grid", nets=nets_, not_in_only=(13,) if nets_ is NETS else ())
            done = RESIDUE if nets_ is NETS else list(range(1, nres + 1))
            rec, calls, _ = call_run(c, {2: {"done": done}, 3: {"done": done}}, t_board=tb, wall_1=w1)
            e = rec["rounds"][0]
            tl = R.round_tl(nres)
            avail, est = 3600 - 1300 - tb, 1.3 * w1 * tl / 742.5
            room = avail >= max(120.0, est)
            if (bool(calls) != room or (calls and tb + calls[0]["timeout"] + 1300 > 3600 + 1.0)
                    or (not room and e.get("why") != "no-room") or e.get("tl") != tl):
                bad6.append((nres, tb, w1, len(calls), e))
check("A6. grid (residue 6 / 100 / 400 -> tl 60 / 150 / 495; elapsed 0..2250 s; round 1 wall 100..1400 s): a round starts "
      "iff avail >= max(120, est), its kill = avail, so elapsed + kill + 1300 <= 3600", not bad6, bad6[:3])

# ---------------------------------------------------------------- A7. skip conditions (B2)
SKIP = [("not hard", dict(tier="medium"), {}, "tier"), ("S3 not ok", dict(ok=False), {}, "s3-not-ok"),
        ("S1e error", dict(errs=["S1e: no S3 copy"]), {}, "s1e-error"), ("vcap rerun", dict(vcap=2), {}, "vcap"),
        ("no open_conn_all", {}, dict(oca=False), "no-open-conn-all"), ("VFLASH in round 1", {}, dict(vflash=True), "records")]
bad7 = []
for nm, kw, mk, why in SKIP:
    c = make_case("skip_" + re.sub(r"\W", "_", nm), **mk)
    rec, calls, _ = call_run(c, {2: {"done": [3, 4, 9]}}, **kw)
    if not (rec == {"ok": True, "ran": False, "why": why, "s": rec.get("s")} and not calls and untouched(c)
            and not os.path.exists(os.path.join(c["wd"], "s3r"))):
        bad7.append((nm, rec))
check("A7. no round when (%s): ran false with the reason, no process, no s3r dir, detail.routes untouched"
      % ", ".join(n for n, _, _, _ in SKIP), not bad7, bad7)

# ---------------------------------------------------------------- A8. round 1 without an ONLY file / --pre file
c = make_case("noonly", not_in_only=())
rec, calls, _ = call_run(c, {2: {"done": [3, 4, 9]}}, use_only=False, use_pre=False)
ol = raw(os.path.join(c["wd"], "s3r", "only_r2.txt")).decode("ascii").splitlines()
res8 = [3, 4, 5, 7, 9, 10, 13]
check("A8. no ONLY file in round 1: net 13 joins (no list to be outside of); only_r2.txt = 'ONLY <net> <every pad of the "
      "net on the board>'; pre_r2's SOURCE = the S3 board's hash (no --pre file)",
      rec["rounds"][0]["residue"] == 7 and ol == ["ONLY %d %s" % (n, " ".join(map(str, c["pads"][n]))) for n in res8]
      and pcbr_io.read_routes(os.path.join(c["wd"], "s3r", "pre_r2.routes"))["source"] == fnv(c["board"]), (rec["rounds"], ol))
c = make_case("bug")
rec, calls, _ = call_run(c, {2: {"done": [3, 4, 9]}}, env1={"PCBR_ONLY": os.path.join(c["wd"], "missing.txt")})
check("A8. an error inside the block (unreadable ONLY file): S3r ok false with the error, detail.routes untouched, no process",
      rec["ok"] is False and "missing.txt" in rec.get("error", "") and untouched(c) and not calls, rec)

# ================================================================ B. pipeline.run_board with fakes
import pipeline as P  # noqa: E402
import signoff as SG  # noqa: E402
import kicad_step  # noqa: E402
import s1_escape as S  # noqa: E402
import test_s1_escape as TE  # noqa: E402

kicad_step.USER_CFG_WIN = False
LOG = []
FIXED_MT = 4.1e9
SYN = os.path.join(TMP, "synth")
os.makedirs(SYN, exist_ok=True)
BOARD = TE.synth_board(os.path.join(SYN, "board.pcbr"))   # nets 1-8 two-pad signal, 9 GND (Z), array:U1
ORIG = os.path.join(TMP, "orig.kicad_pcb")
with open(ORIG, "w") as f:
    f.write("(kicad_pcb)")
PLAN = {2: {"done": [1, 2, 3]}, 3: {"done": [4]}}


def _write(path, text):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    os.utime(path, (FIXED_MT, FIXED_MT))


def step(cmd):
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    return "pcbr " + str(cmd[1])


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Fake:
    """subprocess.run stand-in (test_ladder's): S0 copies the board; `pcbr detail` round 1 writes S3 copper of nets 1-9,
    OPEN 1-3 time, 4 open, 9 (GND) time and, under PCBR_OPEN_ALL=1 only, STAT open_conn_all; a round (s3r\\detail_r<k>)
    is fake_detail; `pcbr opt` notes the bytes of its input."""

    def __init__(self, sample):
        self.sample, self.calls, self.opt_in = sample, [], []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        s = step(cmd)
        self.calls.append((list(cmd), dict(kw)))
        LOG.append(s)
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
        elif s == "pcbr detail" and "detail_r" in os.path.basename(cmd[3]):
            rc, out, err, dt = fake_detail(cmd, kw.get("env") or {}, kw.get("timeout"), PLAN)
            if err == "timeout":
                raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
            return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr=err)
        elif s == "pcbr detail":
            tl = float(cmd[cmd.index("--time-limit") + 1])
            env = kw.get("env") or {}
            oca = "STAT open_conn_all 1:1,2:1,3:1,4:1,9:3\n" if env.get("PCBR_OPEN_ALL") == "1" else ""
            _write(cmd[3], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE detail\n%sOPEN 1 time\nOPEN 2 time\nOPEN 3 time\nOPEN 4 open\n"
                   "OPEN 9 time\nSTAT seconds_work %.3f\nSTAT open_connections 7\nSTAT open_conn_top GND:3\n%sEND\n"
                   % (fnv(cmd[2]), "".join("T %d 0 0 100000 - %d %d %d %d\n" % (n, n * MM, 2 * MM, n * MM + MM // 2, 2 * MM)
                                           for n in range(1, 10)), 0.9 * tl, oca))
        elif s == "pcbr opt":
            tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
            if os.path.exists(cmd[3]):
                self.opt_in.append((cmd[3], raw(cmd[3])))
            _write(cmd[4], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE opt\nSTAT seconds_work %.3f\nOPEN 4 open\nEND\n" % (fnv(cmd[2]), 0.9 * tl))
        else:
            raise RuntimeError("unexpected subprocess %r" % (cmd,))
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    rp = routes_path or os.path.join(wd, "opt.routes")
    return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": 499, "c1_complete": False,
            "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": False,
            "drc_route_errors": 0, "wl_exact_mm": 100.0, "vias": 3, "time_s": round((time_s or 0.0) + 1.0, 2),
            "signed": os.path.basename(rp)}


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run(mod, name, env=None):
    root = os.path.join(TMP, name)
    wd = os.path.join(root, "boards", "b")
    fake = Fake(BOARD)
    LOG.clear()
    saved_env = dict(os.environ)
    sys.modules.pop("s3_rounds", None)
    real = (subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT)
    os.environ.update(env or {})
    subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = fake, _nolock, fake_signoff, False
    err, tb, row = None, None, None
    try:
        row = mod.run_board(ORIG, wd, board_id="b", pcbr=os.path.join(TMP, "pcbr_fake"), threads=4, ingest=P.INGEST)
    except Exception as e:  # noqa: BLE001
        err, tb = repr(e), traceback.format_exc()
    finally:
        imported = "s3_rounds" in sys.modules
        sys.modules["s3_rounds"] = R
        subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = real
        os.environ.clear()
        os.environ.update(saved_env)
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    files = {}
    for dp, _, fns in os.walk(wd):
        for fn in fns:
            q = os.path.join(dp, fn)
            files[os.path.relpath(q, wd)] = raw(q) if fn.endswith((".routes", ".txt")) else None   # json: compared as records
    return {"row": row, "err": err, "tb": tb, "stages": rd("stages.json"), "pipe": rd("pipeline.json"), "rowfile": rd("row.json"),
            "calls": fake.calls, "opt_in": fake.opt_in, "imported": imported, "root": root, "wd": wd, "files": files}


def norm(x, tags):
    if isinstance(x, dict):
        return {k: norm(v, tags) for k, v in x.items() if not (k in ("s", "t", "seconds") or k.endswith("_s"))}
    if isinstance(x, (list, tuple)):
        return [norm(v, tags) for v in x]
    if isinstance(x, bytes):
        x = x.decode("ascii", "replace")
    if isinstance(x, str):
        for a, b in tags:
            x = x.replace(a, b)
        x = re.sub(r"[0-9a-f]{32}", "CID", x)
    return x


def view(Rx, drop_env=()):
    tags = [(Rx["root"], "ROOT")]
    calls = [[c, {k: v for k, v in kw.items() if k != "env"}, {k: v for k, v in (kw.get("env") or {}).items()
                                                                if k not in drop_env and k != "PCBR_KICAD_STEP_CHILD"}]
             for c, kw in Rx["calls"]]
    v = {k: Rx[k] for k in ("err", "stages", "pipe", "rowfile", "row", "files")}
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
    return None if a == b else "%s: %r / %r" % (path, str(a)[:200], str(b)[:200])


det_calls = lambda Rx: [(c, kw) for c, kw in Rx["calls"] if step(c) == "pcbr detail"]  # noqa: E731
TH = {"PCBR_TIER_HARD": "1"}

# ---------------------------------------------------------------- B1. switch off
Roff = run(P, "off_h", env=TH)
st = Roff["stages"] or {}
check("B1. off (PCBR_S3R unset, hard tier): run_board ends without an error; s3_rounds never imported; no S3r record "
      "(stages.json, pipeline.json, row); no s3r dir; sig3 without |s3r; no PCBR_OPEN_ALL in any call's env",
      Roff["err"] is None and not Roff["imported"] and "S3r" not in st and "S3r" not in ((Roff["pipe"] or {}).get("stages") or {})
      and "S3r" not in ((Roff["rowfile"] or {}).get("pipeline") or {}) and not any(k.startswith("s3r") for k in Roff["files"])
      and "|s3r" not in st.get("S3", {}).get("sig", "") and st.get("S3", {}).get("tier") == "hard"
      and not any("PCBR_OPEN_ALL" in (kw.get("env") or {}) for _, kw in Roff["calls"]), (Roff["tb"], list(st)))
if OLD:
    base = load("pipeline_a5751d2", OLD)
    base.HERE, base.INGEST, base.HARNESS = P.HERE, P.INGEST, P.HARNESS
    bad1, ctrl = [], None
    for nm, env in (("none", {}), ("hard", TH)):
        Rb = run(base, "base_" + nm, env=env)
        if nm == "hard":   # control: the comparison sees the switch when it is on
            Rc = run(P, "ctrl_hard", env=dict(TH, PCBR_S3R="1"))
            ctrl = first_diff(view(Rb), view(Rc, drop_env=("PCBR_S3R",)))
            testkeep.rmtree(Rc["root"], ignore_errors=True)
        for v in (None, "0", "", "true"):
            e_ = dict(env, **({} if v is None else {"PCBR_S3R": v}))
            Rn = run(P, "new_%s_%s" % (nm, v), env=e_)
            dd = first_diff(view(Rb), view(Rn, drop_env=("PCBR_S3R",)))
            if dd or Rb["err"] or Rn["imported"]:
                bad1.append((nm, v, dd, Rb["err"], Rn["imported"]))
            testkeep.rmtree(Rn["root"], ignore_errors=True)
        testkeep.rmtree(Rb["root"], ignore_errors=True)
    check("B1. off = a5751d2 (--old): PCBR_S3R unset / '0' / '' / 'true', with and without PCBR_TIER_HARD: every call (argv, "
          "timeout, env), stages.json, pipeline.json, row.json, the row and every file of the work dir as a5751d2's "
          "pipeline.py with the same fakes; s3_rounds never imported", not bad1, bad1[:3])
    check("B1. control: the same comparison with PCBR_S3R=1 on the hard tier finds a difference (%s)" % str(ctrl)[:80], ctrl is not None)

# ---------------------------------------------------------------- B2. switch on, hard tier
Ron = run(P, "on_h", env=dict(TH, PCBR_S3R="1"))
st = Ron["stages"] or {}
dc = det_calls(Ron)
s3r = st.get("S3r") or {}
wd = Ron["wd"]
check("B2. on (hard tier): run_board ends without an error; round 1 = one pcbr detail on board.pcbr with PCBR_OPEN_ALL=1; "
      "then round 2 (s3r\\detail_r2.routes) only (round 3: 'few')",
      Ron["err"] is None and Ron["imported"] and len(dc) == 2 and dc[0][1]["env"].get("PCBR_OPEN_ALL") == "1"
      and os.path.basename(dc[0][0][3]) == "detail.routes" and os.path.basename(dc[1][0][3]) == "detail_r2.routes"
      and dc[1][1]["env"].get("PCBR_NEGFRAC") == "0.5", (Ron["tb"], [c_[3] for c_, _ in dc]))
check("B2. sig3 = the off arm's + '|s3r' before the mode suffix; the S3r record's sig = sig3 + '|r'",
      st.get("S3", {}).get("sig", "").replace("|s3r", "", 1).split("|")[1:] == (Roff["stages"] or {}).get("S3", {}).get("sig", "").split("|")[1:]
      and "|hard|s3r|L0" in st.get("S3", {}).get("sig", "") and s3r.get("sig") == st["S3"]["sig"] + "|r", (st.get("S3", {}).get("sig"), s3r.get("sig")))
check("B2. the S3 record is round 1's (open 5, rc 1, tier hard); the S3r record: ok, ran, accepted 1, rounds [k 2: residue "
      "4 (nets 1-4; GND out), accepted; k 3: few], open_r1 5, open_after 2; in pipeline.json and the row too",
      st.get("S3", {}).get("open") == 5 and s3r.get("ok") is True and s3r.get("ran") is True and s3r.get("accepted") == 1
      and [(e["k"], e["residue"], e["accepted"], e["why"]) for e in s3r.get("rounds", [])] == [(2, 4, True, None), (3, 1, False, "few")]
      and s3r.get("open_r1") == 5 and s3r.get("open_after") == 2 and "S3r" in ((Ron["pipe"] or {}).get("stages") or {})
      and "S3r" in ((Ron["rowfile"] or {}).get("pipeline") or {}) and "S3r" in ((Ron["rowfile"] or {}).get("stage_s") or {}), s3r)
oin = [(p_, b) for p_, b in Ron["opt_in"] if os.path.dirname(p_) == wd]
comp = pcbr_io.read_routes(os.path.join(wd, "detail.routes"))
check("B2. S5 reads the composed detail.routes (OPEN 4 time (the round's) + 9 time; s3r_rounds 1; round 1's STATs kept; "
      "GND's track as round 1 wrote it); detail_r1.routes = round 1's with open_conn_all",
      len(oin) >= 1 and same_path(oin[0][0], os.path.join(wd, "detail.routes")) and oin[0][1] == raw(os.path.join(wd, "detail.routes"))
      and comp["open"] == [(4, "time"), (9, "time")]
      and comp["stats"].get("s3r_rounds") == 1 and comp["stats"].get("open_conn_all") == "1:1,2:1,3:1,4:1,9:3"
      and [t for t in comp["tracks"] if t["net"] == 9] == [t for t in pcbr_io.read_routes(os.path.join(wd, "s3r", "detail_r1.routes"))["tracks"] if t["net"] == 9]
      and comp["source"] == fnv(os.path.join(wd, "board.pcbr")), (comp["open"], comp["stats"]))
check("B2. only_r2.txt (no S1p / S1e: no round-1 ONLY file) = 'ONLY <net> <its pads on board.pcbr>' for nets 1-4; the "
      "round's env has no PCBR_S3_POCKET",
      raw(os.path.join(wd, "s3r", "only_r2.txt")).decode("ascii").splitlines()
      == ["ONLY %d %s" % (n, " ".join(str(i) for i, x in enumerate(pcbr_io.read_board(os.path.join(wd, "board.pcbr"))["pads"]) if x["net"] == n)) for n in (1, 2, 3, 4)]
      and "PCBR_S3_POCKET" not in dc[1][1]["env"])
check("B2. the row's stage_s has S3r (its wall seconds, added to t_board)",
      (Ron["rowfile"] or {}).get("stage_s", {}).get("S3r") is not None)

# ---------------------------------------------------------------- B3. switch on, not hard tier
Rm = run(P, "on_m", env={"PCBR_S3R": "1"})
Rm0 = run(P, "off_m")
st = Rm["stages"] or {}
check("B3. on, not hard tier: S3r ran false (why tier), one pcbr detail (with PCBR_OPEN_ALL=1), detail.routes as the off "
      "arm's plus the open_conn_all line; no s3r dir",
      Rm["err"] is None and st.get("S3r", {}).get("ran") is False and st.get("S3r", {}).get("why") == "tier"
      and len(det_calls(Rm)) == 1 and det_calls(Rm)[0][1]["env"].get("PCBR_OPEN_ALL") == "1"
      and Rm["files"]["detail.routes"].replace(b"STAT open_conn_all 1:1,2:1,3:1,4:1,9:3\n", b"") == Rm0["files"]["detail.routes"]
      and not any(k.startswith("s3r") for k in Rm["files"]), (Rm["tb"], st.get("S3r")))
for Rx in (Roff, Ron, Rm, Rm0):
    testkeep.rmtree(Rx["root"], ignore_errors=True)

# ---------------------------------------------------------------- summary
print("\n%s: %d checks, %d failed; %.0f s" % ("ALL OK" if not FAIL else "FAILED", NCHK[0], len(FAIL), time.time() - T0))
testkeep.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAIL else 0)
