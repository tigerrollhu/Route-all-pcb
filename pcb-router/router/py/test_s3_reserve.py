"""S3R RESERVE (PCBR_S3R_RESERVE=1 with PCBR_S3R=1; py\\s3_reserve.py, py\\s3_rsv_guard.py, s3_rounds.reserve_round,
pipeline.py s3r_rsv). Fakes only: no pcbr, no KiCad, no real board. Nothing is deleted: every case has its own
directory under a new temp dir (left in place).

  venv python -B test_s3_reserve.py [--tmp <dir>] [--old <py dir of 586ecd1>]

A. s3_reserve: scan_roles = read_board's records; pick (R2, R1, no-reach, no-records, no-reserve); make_copy /
   copy_check (one token, LCLASS kept, refusals, a tampered copy); select_q (kind Z, zone on the plane, PROTECT on R2 /
   R3 only, round 1's ONLY, big and nearly done, walled taken, repeats); net_groups / open_connections / region /
   regions_for (router count above / below the model's); lopen_lines / lopen_of / inside_any / chains_on;
   s3_rounds._write_routes (no lines: pcbr_io.write_routes byte for byte; lines before OPEN / STAT / END); judge
   (LOPEN refused by default, allowed only with records_ok, VFLASH still refused).
B. s3_rsv_guard.guard: a cut through the plane fill (rejected), a short track (kept), a track off the fill (no net
   touched), a pad already cut before (no new cut), a THERMAL spoke killed (rejected).
C. reserve_round with a fake `pcbr detail`: accepted (detail.routes composed: LOPEN lines before OPEN, STAT
   s3r_reserve, F items and SOURCE kept; the round's board / pre / ONLY / env), and each rejection with detail.routes
   byte for byte: no-gain, outside-region, cap, pour-cut, lopen-changed; the skips: s5-keepneck-off, no-reserve,
   no-room, none; R1: `LOPEN <layer> -`, a PROTECT net listed, no cap.
D. run(reserve=True) after the rounds; giveback_round after an accepted RESERVE carries its LOPEN lines and STAT (and
   without one writes no LOPEN and the STAT keys as before); _gb_room; pipeline: _s3r_rsv_on, the three wiring lines.
E. Off path: run() without `reserve` in a fresh process imports neither s3_reserve nor s3_rsv_guard and writes no
   reserve record; with --old (or /root/pcbr/code/586ecd1-*/router/py found): the same run under 586ecd1's s3_rounds
   gives byte-identical detail.routes and s3r files and the same record."""
import glob
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback

ARGS = sys.argv[1:]


def _opt(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else None


HERE = os.path.dirname(os.path.abspath(__file__))
ARM = _opt("--arm")          # part E child: the py dir to import s3_rounds from
PYDIR = os.path.abspath(ARM) if ARM else HERE
sys.path.insert(0, PYDIR)
if ARM is not None or "--offpath" in ARGS:
    time.time = lambda: 1.8e9   # a fixed clock: every record field and room the same in both arms
for _k in [k for k in os.environ if k.startswith("PCBR_")]:
    os.environ.pop(_k)
import pcbr_io  # noqa: E402
import s3_rounds as R  # noqa: E402

M = 1_000_000
FAIL = []
NCHK = [0]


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


def fnv(path):
    return pcbr_io.fnv1a64_file(path).lower()


class Stats(list):
    def items(self):
        return iter(self)


def mm(v):
    return int(round(v * M))


def tr(net, layer, a, b, flags=""):
    return {"net": net, "layer": layer, "pid": 0, "width": 100000, "flags": flags, "a": (mm(a[0]), mm(a[1])),
            "b": (mm(b[0]), mm(b[1]))}


def via(net, x, y, flags=""):
    return {"net": net, "sid": 0, "x": mm(x), "y": mm(y), "dia": 400000, "drill": 200000, "flags": flags}


# ------------------------------------------------------------------------------------------------ fixtures

# pads: (net, x mm, y mm, attr); THT pads ("pth") have copper on every layer
PADS = [(1, 2, 2, "smd"), (1, 12, 2, "smd"),                         # 0, 1: net 1, open
        (2, 2, 6, "smd"), (2, 8, 6, "smd"), (2, 14, 6, "smd"),       # 2-4: net 2, pads 2-3 joined by a track
        (3, 2, 10, "smd"), (3, 12, 10, "smd"),                       # 5, 6: net 3, PROTECT
        (4, 20, 2, "smd"), (4, 26, 2, "smd"),                        # 7, 8: net 4
        (5, 16, 10, "smd"), (5, 18, 10, "smd"), (5, 20, 10, "smd"), (5, 22, 10, "smd"), (5, 24, 10, "smd"),
        (5, 26, 10, "smd"),                                          # 9-14: net 5, big and nearly done
        (6, 20, 14, "smd"), (6, 26, 14, "smd"),                      # 15, 16: net 6, not in round 1's ONLY
        (9, 1, 18, "pth"), (9, 29, 18, "pth"), (9, 12, 6.5, "pth")]  # 17-19: GND (19 has a THERMAL spoke on the plane)
SIX = {"roles": "S P S P P S".split(), "classes": ["S", "K", "S", "R2", "K", "S"], "plane": 3,
       "marks": ["-", "CGS", "-", "CGS", "CGS", "-"]}
EIGHT = {"roles": "S P S P P P S S".split(), "classes": ["S", "K", "S", "R2", "R1", "K", "S", "S"], "plane": 4,
         "marks": ["-", "CGS", "-", "CGS", "CGS", "CGS", "-", "-"]}


def board_text(spec, spans=None, lclass=True, marks=None, protect=(3,), zone=True, thermal=True):
    roles = spec["roles"]
    nl = len(roles)
    P = spec["plane"]
    marks = marks or spec["marks"]
    L = ["# RESERVE fixture", "PCBR 1", "BOARD rsv", "SOURCE hand-written", "RULE min_clearance 100000",
         "RULE hole_clearance 100000"]
    for i, r in enumerate(roles):
        L.append("LAYER %d %d %s %s %s" % (i, i if i < nl - 1 else 31, "L%d.Cu" % i, "signal" if r == "S" else "power", r))
    for k, (a, b) in enumerate(spans or [(0, nl - 1)]):
        L.append("SPAN %d %d %d %s" % (k, a, b, "through" if (a, b) == (0, nl - 1) else "blind"))
    L += ["CLASS 0 Default", "PROFILE 0 0 100000 100000", "TRACKRULE 0 * 0 100000 100000 100000 150000 200000 0 -1",
          "VIARULE 0 0 0 400000 200000 100000 150000 150000 200000"]
    if lclass:
        L.append("LBOARD 9 %d" % P)
        for i in range(nl):
            if roles[i] == "S":
                L.append("LCLASS %d S %s - 0 0 0 0 - - -" % (i, "outer" if i in (0, nl - 1) else "2"))
            else:
                mk = marks[i]
                L.append("LCLASS %d %s 3 - %d %d %d 1 - - %s" % (i, spec["classes"][i], 900000 if "C" in mk else 0,
                                                                  900000 if "S" in mk else 0, 1 if mk != "-" else 0, mk))
        L.append("PROTECT %d %s" % (len(protect), " ".join(str(x) for x in protect)))
    L += ["REGION 0 I * board", "NET 0 % 0 0 X"] + ["NET %d S%d 0 -1 S" % (n, n) for n in range(1, 9)] + ["NET 9 GND 0 -1 Z"]
    L.append("FP 0 U1 0 0 0 F 0")
    for pid, (net, x, y, attr) in enumerate(PADS):
        L.append("PAD %d 0 %d %d %d %d %s %s" % (pid, pid + 1, net, mm(x), mm(y), attr, "*" if attr == "pth" else "0"))
        for layer in (range(nl) if attr == "pth" else [0]):
            L.append("CU P %d %d %d 100000 150000 C %d %d %d" % (pid, layer, net, mm(x), mm(y),
                                                                 300000 if attr == "pth" else 250000))
    rect = "1 4 0 0 %d 0 %d %d 0 %d" % (30 * M, 30 * M, 20 * M, 20 * M)
    if zone:
        L += ["ZONE 0 9 %d 0 200000 100000 thermal 500000 200000 1" % P, "ZPOLY 0 " + rect, "FILL 0 %d %s" % (P, rect)]
        if thermal:   # pad 19: one spoke on the plane, straight down from the pad
            L.append("THERMAL 19 0 %d 500000 200000 1 1 %d %d %d %d %d %d 1" % (P, mm(12), mm(6.5), mm(12), mm(6.2),
                                                                                 mm(12), mm(5.7)))
    L += ["OUTLINE " + rect, "END"]
    return "\n".join(L) + "\n"


def write_text(path, text):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    return path


ONLY_NETS = (1, 2, 3, 4, 5, 9)


def only_text():
    by = {}
    for pid, (net, _, _, _) in enumerate(PADS):
        by.setdefault(net, []).append(pid)
    return "".join("ONLY %d %s\n" % (n, " ".join(str(p) for p in by[n])) for n in ONLY_NETS)


R1_TRACKS = [tr(2, 0, (2, 6), (8, 6)), tr(5, 0, (16, 10), (18, 10)), tr(4, 0, (20, 2), (20, 3), "F")]
R1_VIAS = [via(9, 5, 18, "F")]


def write_routes_lopen(path, routes, src, lopen):
    """The fake's writer (independent of s3_rounds._write_routes): LOPEN lines before the first OPEN / STAT / END."""
    pcbr_io.write_routes(path, routes, src)
    if lopen:
        ls = raw(path).decode("ascii").splitlines()
        i = next(k for k, ln in enumerate(ls) if ln.split(" ", 1)[0] in ("OPEN", "STAT", "END"))
        write_text(path, "\n".join(ls[:i] + list(lopen) + ls[i:]) + "\n")


def make_case(root, name, spec=SIX, reasons=None, **kw):
    """A work dir as pipeline leaves it after round 1: board.pcbr, only.txt, detail.routes (R1_TRACKS / R1_VIAS, OPEN
    lines, open_conn_all 1 per open net)."""
    wd = os.path.join(root, name)
    os.makedirs(wd)
    b = write_text(os.path.join(wd, "board.pcbr"), board_text(spec, **kw))
    write_text(os.path.join(wd, "only.txt"), only_text())
    reasons = reasons or {1: "walled", 2: "walled", 3: "open", 4: "walled", 5: "open", 6: "open"}
    opens = sorted(reasons.items())
    st = Stats([("seconds_work", "10.000"), ("open_conn_all", ",".join("%d:1" % n for n, _ in opens))])
    pcbr_io.write_routes(os.path.join(wd, "detail.routes"), {"stage": "detail", "tracks": R1_TRACKS, "vias": R1_VIAS,
                                                             "open": opens, "stats": st}, fnv(b))
    return wd, b


def lopen_in(path):
    return [" ".join(ln.split()) for ln in raw(path).decode("ascii").splitlines() if ln.startswith("LOPEN ")]


def fake_router(plan, calls):
    """`pcbr detail <board> <out> ... --pre <pre>`: the pre items as they are, plan[out name]: new (items), done (nets
    completed), oc ({net: n}, default 1), lopen ("drop": none written), rc, reason."""
    def run_router(cmd, timeout, env, log, wd):
        calls.append({"cmd": list(cmd), "env": dict(env), "timeout": timeout})
        board, out = cmd[2], cmd[3]
        pre = cmd[cmd.index("--pre") + 1]
        p = plan.get(os.path.basename(out), {})
        pr = pcbr_io.read_routes(pre)
        nets = []
        for ln in raw(env["PCBR_ONLY"]).decode("ascii").splitlines():
            t = ln.split()
            if t and t[0] == "ONLY" and int(t[1]) not in nets:
                nets.append(int(t[1]))
        new = [dict(x) for x in p.get("new", [])]
        done = set(p.get("done", []))
        left = [n for n in nets if n not in done]
        opens = [(n, p.get("reason", "open")) for n in left]
        ocs = ",".join("%d:%d" % (n, p.get("oc", {}).get(n, 1)) for n in sorted(left)) or "-"
        write_routes_lopen(out, {"stage": "detail", "tracks": pr["tracks"] + [x for x in new if "sid" not in x],
                                 "vias": pr["vias"] + [x for x in new if "sid" in x], "open": opens,
                                 "stats": Stats([("seconds_work", "1.000"), ("open_conn_all", ocs)])},
                           fnv(board), [] if p.get("lopen") == "drop" else lopen_in(pre))
        return p.get("rc", 1 if opens else 0), "", "", 0.0
    return run_router


def rsv_args(wd, b, run_router, ht=3600.0, gb_room=0.0):
    det = os.path.join(wd, "detail.routes")
    cur = pcbr_io.read_routes(det)
    oc = R.open_conn_all(det)
    kinds, bpads = R.scan_board(b)
    olines, opads = R.only_lines(os.path.join(wd, "only.txt"))
    npads = {n: len(v) for n, v in opads.items()}
    d = os.path.join(wd, R.S3R_DIR)
    os.makedirs(d, exist_ok=True)
    env1 = {"PCBR_ONLY": os.path.join(wd, "only.txt"), "PCBR_BATCH": "1", "PCBR_GLOBAL": "1", "PCBR_S3_WALL": "1"}
    now = time.time()
    return dict(wd=wd, d=d, pcbr="pcbr", threads=4, b3=b, env1=env1, cur=cur, oc=oc, olines=olines, npads=npads,
                bpads=bpads, kinds=kinds, r1_stats=R.stat_lines(det), accepted=0, work=0.0, backstop=0,
                real_hash=fnv(b), wall_1=100.0, tl_1=200.0, t_start=now, t_board=0.0, t0=now, ht_timeout=ht,
                run_router=run_router, gb_room=gb_room, log=None)


# the accepted round of C: net 1 and net 2 over the plane inside their regions, net 4 left open
NEW_OK = [tr(1, 0, (2, 2), (3, 2)), via(1, 3, 2), tr(1, 3, (3, 2), (11, 2)), via(1, 11, 2), tr(1, 0, (11, 2), (12, 2)),
          tr(2, 0, (8, 6), (8, 4)), via(2, 8, 4), tr(2, 3, (8, 4), (14, 4)), via(2, 14, 4), tr(2, 0, (14, 4), (14, 6))]


# ------------------------------------------------------------------------------------------------ part A

def part_a(root):
    import s3_reserve as RV
    d = os.path.join(root, "A")
    os.makedirs(d)
    b6 = write_text(os.path.join(d, "six.pcbr"), board_text(SIX))
    full = pcbr_io.read_board(b6)
    sc = RV.scan_roles(b6)
    check("A1 scan_roles: roles, spans, LCLASS records and PROTECT as read_board's",
          [x["role"] for x in sc["layers"]] == [x["role"] for x in full["layers"]]
          and [(s["top"], s["bot"]) for s in sc["spans"]] == [(s["top"], s["bot"]) for s in full["spans"]]
          and sc["layer_roles"]["layers"] == full["layer_roles"]["layers"]
          and sc["layer_roles"]["protected"] == full["layer_roles"]["protected"] == [3], sc)
    pk = RV.pick(sc)
    check("A2 pick (6 layers): the R2 plane 3, reached by the through span", pk["layer"] == 3 and pk["class"] == "R2"
          and pk["order"] == [3] and pk["why"] is None, pk)
    b8 = write_text(os.path.join(d, "eight.pcbr"), board_text(EIGHT))
    pk8 = RV.pick(RV.scan_roles(b8))
    check("A2 pick (8 layers): R1 before R2 (order [4, 3]), layer 4", pk8["order"] == [4, 3] and pk8["layer"] == 4
          and pk8["class"] == "R1", pk8)
    pk8b = RV.pick(RV.scan_roles(b8), skip=(4,))
    pk8c = RV.pick(RV.scan_roles(b8), skip=(4, 3))
    check("A2 pick skip (12-06 PLANES): R1 tried -> the R2 plane 3; both tried -> none (no-reach)",
          pk8b["layer"] == 3 and pk8b["class"] == "R2" and pk8c["layer"] is None, (pk8b, pk8c))
    bn = write_text(os.path.join(d, "noreach.pcbr"), board_text(SIX, spans=[(0, 2), (2, 5)]))
    pkn = RV.pick(RV.scan_roles(bn))
    check("A2 pick: no span holds layer 0 and the plane -> no-reach, the plane listed unreached",
          pkn["layer"] is None and pkn["why"] == "no-reach" and pkn["unreached"] == [3], pkn)
    br = write_text(os.path.join(d, "norec.pcbr"), board_text(SIX, lclass=False))
    check("A2 pick: no LCLASS records -> no-records", RV.pick(RV.scan_roles(br))["why"] == "no-records")
    be = write_text(os.path.join(d, "noreserve.pcbr"), board_text(SIX, marks=["-", "CGS", "-", "-", "CGS", "-"]))
    pke = RV.pick(RV.scan_roles(be))
    check("A2 pick: a zone-less plane (class E) is no reserve -> no-reserve", pke["why"] == "no-reserve"
          and pke["order"] == [], pke)
    # copy
    cp = os.path.join(d, "six_rsv.pcbr")
    info = RV.make_copy(b6, cp, 3)
    a_, c_ = raw(b6).splitlines(True), raw(cp).splitlines(True)
    diff = [i for i in range(len(a_)) if a_[i] != c_[i]]
    check("A3 make_copy: one line differs, LAYER 3's role P -> S; LCLASS 3 still R2; copy_check",
          len(a_) == len(c_) and len(diff) == 1 and a_[diff[0]].split()[:2] == [b"LAYER", b"3"]
          and c_[diff[0]].split()[5] == b"S" and a_[diff[0]].split()[5] == b"P"
          and pcbr_io.read_board(cp)["layer_roles"]["layers"][3]["class"] == "R2" and RV.copy_check(b6, cp, 3)
          and info["class"] == "R2" and info["layer_line"] == diff[0] + 1, (diff, info))
    refused = []
    for layer in (2, 1):   # a role-S layer; a kept plane
        try:
            RV.make_copy(b6, os.path.join(d, "x%d.pcbr" % layer), layer)
        except RV.CopyRefused:
            refused.append(layer)
    check("A3 make_copy refuses a role-S layer and a K plane", refused == [2, 1], refused)
    bad = os.path.join(d, "six_bad.pcbr")
    write_text(bad, raw(cp).decode("ascii").replace("BOARD rsv", "BOARD rsx"))
    check("A3 copy_check: a second changed line fails it", not RV.copy_check(b6, bad, 3))
    # select_q
    opens = [(1, "walled"), (2, "open"), (3, "time"), (4, "blocked"), (5, "open"), (6, "open"), (8, "open"),
             (9, "open"), (1, "walled")]
    kinds = {9: "Z"}
    oc = {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 1, 8: 1}
    npads = {1: 2, 2: 3, 3: 2, 4: 2, 5: 6, 8: 2}
    q, why_of, ex = RV.select_q(opens, oc, kinds, {8}, {3}, {1, 2, 3, 4, 5, 8, 9}, npads, R.BIG_PADS)
    check("A4 select_q (R2): walled / blocked taken; Z, a zone on the plane, PROTECT, not in ONLY, big and nearly "
          "done, repeats left out", q == [1, 2, 4] and why_of[1] == "walled"
          and dict(ex) == {"kind Z": 1, "zone on the plane": 1, "PROTECT": 1, "not in round 1 ONLY": 1,
                           "big and nearly done": 1, "repeated OPEN line": 1}, (q, dict(ex)))
    q1, _, _ = RV.select_q(opens, oc, kinds, set(), None, None, npads, R.BIG_PADS)
    check("A4 select_q (R1: prot None; no ONLY file): the PROTECT net and every non-big net listed",
          q1 == [1, 2, 3, 4, 6, 8], q1)
    # groups, connections, regions
    bd = full
    g2 = RV.net_groups(bd, [2, 3, 4], [tr(2, 0, (2, 6), (8, 6))], [])
    check("A5 net_groups: a track end in each pad joins pads 2 and 3; pad 4 alone", g2 == [[2, 3], [4]], g2)
    g1 = RV.net_groups(bd, [0, 1], [tr(1, 0, (2, 2), (3, 2)), tr(1, 3, (3, 2), (11, 2)), tr(1, 0, (11, 2), (12, 2))],
                       [via(1, 3, 2), via(1, 11, 2)])
    g1b = RV.net_groups(bd, [0, 1], [tr(1, 0, (2, 2), (3, 2)), tr(1, 3, (3, 2), (11, 2)), tr(1, 0, (11, 2), (12, 2))],
                        [via(1, 3, 2)])
    check("A5 net_groups: through the vias one group; one via missing, two", g1 == [[0, 1]] and g1b == [[0], [1]],
          (g1, g1b))
    e2 = RV.open_connections(bd, g2)
    check("A5 open_connections: the nearest pads of the two groups (3-4)", [(p, q) for p, q, _ in e2] == [(3, 4)], e2)
    side, org = RV.gcell(bd)
    check("A5 gcell: 8 x (w + c) = 1.6 mm, origin the outline corner", side == 1600000 and org == (0, 0), (side, org))
    check("A5 region: the crossed gcells and one ring around them",
          RV.region((mm(2), mm(2)), (mm(12), mm(2)), side, org) == (0, 0, mm(14.4), mm(4.8))
          and RV.region((mm(14), mm(6)), (mm(8), mm(6)), side, org) == (mm(6.4), mm(3.2), mm(16), mm(8)),
          RV.region((mm(2), mm(2)), (mm(12), mm(2)), side, org))
    regs, per, rr = RV.regions_for(bd, [1, 2, 4], {1: [0, 1], 2: [2, 3, 4], 4: [7, 8]},
                                   {2: ([tr(2, 0, (2, 6), (8, 6))], [])}, {1: 1, 2: 1, 4: 1})
    check("A5 regions_for: one region per open connection, distinct and sorted",
          regs == sorted([(0, 0, mm(14.4), mm(4.8)), (mm(6.4), mm(3.2), mm(16), mm(8)), (mm(17.6), 0, mm(28.8), mm(4.8))])
          and rr["conn_model"] == rr["conn_router"] == 3 and rr["regions"] == 3, (regs, rr))
    _, per2, rr2 = RV.regions_for(bd, [1, 2], {1: [0, 1], 2: [2, 3, 4]}, {}, {1: 2, 2: 1})
    side_, org_ = RV.gcell(bd)
    check("A5 regions_for: net 2 with no copper has 2 model connections (2-3, 3-4, both 6 mm) for the router's 1 -> one "
          "kept, the tie to the lower pad ids (2-3); net 1: model 1 < router 2 -> the one found",
          rr2["nets_more"] == 1 and rr2["nets_fewer"] == 1 and per2[1] == [(0, 0, mm(14.4), mm(4.8))]
          and per2[2] == [RV.region((mm(2), mm(6)), (mm(8), mm(6)), side_, org_)]
          and rr2["conn_model"] == 3 and rr2["conn_router"] == 3, (per2, rr2))
    _, per4, rr4 = RV.regions_for(bd, [1], {1: [0, 1]}, {}, {})
    check("A5 regions_for: router 0 -> no region for the net", per4[1] == [] and rr4["nets_none"] == 1, rr4)
    # lines, reading, regions, chains
    ll = RV.lopen_lines(3, [(0, 0, 5, 5), (6, 6, 9, 9)])
    p_ = os.path.join(d, "lo.routes")
    write_routes_lopen(p_, {"stage": "x", "tracks": [], "vias": [], "open": [(1, "open")], "stats": {}}, "0", ll)
    check("A6 lopen_lines / lopen_of: region lines, a whole layer; read back in order",
          ll == ["LOPEN 3 0,0,5,5", "LOPEN 3 6,6,9,9"] and RV.lopen_lines(4, None) == ["LOPEN 4 -"]
          and RV.lopen_of(p_) == ll, (ll, RV.lopen_of(p_)))
    check("A6 inside_any: both ends in one closed box; a whole layer always",
          RV.inside_any([(0, 0, 5, 5)], (0, 0), (5, 5)) and not RV.inside_any([(0, 0, 5, 5)], (0, 0), (6, 5))
          and RV.inside_any(None, (0, 0), (99, 9)))
    U3 = [(0, 0, 5, 5), (5, 0, 9, 5), (4, 4, 12, 9)]
    check("A6 inside_any (12-06, check.rs in_opening): an octilinear segment the union covers is inside (across two "
          "boxes, both directions, 45 deg); a gap, a non-octilinear segment across boxes, a point in no box are not",
          RV.inside_any([(0, 0, 5, 5), (5, 0, 9, 5)], (1, 1), (8, 1)) and RV.inside_any(U3, (8, 1), (1, 1))
          and RV.inside_any(U3, (1, 1), (8, 8)) and RV.inside_any(U3, (8, 8), (1, 1))
          and not RV.inside_any(U3, (1, 1), (10, 1)) and not RV.inside_any(U3, (1, 1), (8, 3))
          and not RV.inside_any(U3, (20, 1), (20, 1)) and RV.inside_any(U3, (3, 3), (3, 3)))
    ch = RV.chains_on([tr(1, 3, (3, 2), (6, 2)), tr(1, 3, (6, 2), (6, 3)), tr(1, 3, (8, 2), (11, 2)),
                       tr(2, 3, (6, 2), (6, 1)), tr(1, 0, (1, 1), (2, 2))], 3)
    check("A6 chains_on: per net, tracks joined at equal ends (net 1: 2 chains, net 2: 1; other layers out)",
          ch == {1: 2, 2: 1}, ch)
    # _write_routes and judge
    rt = {"stage": "detail", "tracks": [tr(1, 0, (1, 1), (2, 1), "F")], "vias": [via(1, 2, 1)], "open": [(1, "open")],
          "stats": Stats([("seconds_work", "1.000"), ("open_conn_all", "1:1")])}
    pa, pb, pc = (os.path.join(d, n) for n in ("w1.routes", "w2.routes", "w3.routes"))
    pcbr_io.write_routes(pa, rt, "abc")
    R._write_routes(pb, rt, "abc")
    R._write_routes(pc, rt, "abc", ["LOPEN 3 -"])
    la, lc = raw(pa).decode("ascii").splitlines(), raw(pc).decode("ascii").splitlines()
    i = la.index("OPEN 1 open")
    check("A7 _write_routes: no lines = pcbr_io.write_routes byte for byte; lines go before OPEN, the rest as it was",
          raw(pa) == raw(pb) and lc == la[:i] + ["LOPEN 3 -"] + la[i:] and not os.path.exists(pc + ".lopen.tmp"), lc)
    # the file: net 1 still open (1 connection), net 2 done: listed [1, 2] with 2 + 1 open connections before
    w = R.judge(pc, [1, 2], 1, {1: 2, 2: 1}, 1, "", [])
    w2 = R.judge(pc, [1, 2], 1, {1: 2, 2: 1}, 1, "", [], records_ok=("LOPEN",))
    vf = os.path.join(d, "vf.routes")
    write_text(vf, raw(pc).decode("ascii").replace("LOPEN 3 -", "LOPEN 3 -\nVFLASH 0 0,1"))
    w3 = R.judge(vf, [1, 2], 1, {1: 2, 2: 1}, 1, "", [], records_ok=("LOPEN",))
    check("A8 judge: LOPEN refused by default; allowed with records_ok (accepted: net 2 done, 3 -> 1); VFLASH still "
          "refused", w[0] == "records" and w2[0] is None and w2[3] == 1 and w2[4] == 3 and w2[5] == 1
          and w3[0] == "records", (w[0], w2[0], w2[3:], w3[0]))


# ------------------------------------------------------------------------------------------------ part B

def part_b(root):
    import s3_rsv_guard as G
    d = os.path.join(root, "B")
    os.makedirs(d)
    b = pcbr_io.read_board(write_text(os.path.join(d, "board.pcbr"), board_text(SIX)))
    fro = ([tr(4, 0, (20, 2), (20, 3), "F")], [via(9, 5, 18, "F")])
    cut = G.guard(b, 3, fro, ([], []), ([tr(1, 3, (20, -1), (20, 21))], []))
    check("B1 guard: a track across the whole plane fill cuts the smaller side's pad (pad 18) -> not ok",
          not cut["ok"] and cut["touched"] == [9] and cut["cut_pads"] == 1 and cut["cut_vias"] == 0
          and cut["nets"] == 1, cut)
    short = G.guard(b, 3, fro, ([], []), ([tr(1, 3, (3, 2), (11, 2))], [via(1, 3, 2), via(1, 11, 2)]))
    check("B2 guard: a short track and two vias inside the fill: touched, nothing cut -> ok",
          short["ok"] and short["touched"] == [9] and short["checked"] == 1 and short["cut_pads"] == 0, short)
    off = G.guard(b, 3, fro, ([], []), ([tr(1, 0, (3, 2), (11, 2))], []))
    check("B3 guard: copper on another layer only: no zone net touched -> ok", off["ok"] and off["touched"] == [], off)
    fro2 = (fro[0] + [tr(7, 3, (20, -1), (20, 21), "F")], fro[1])
    again = G.guard(b, 3, fro2, ([], []), ([tr(1, 3, (22, -1), (22, 21))], []))
    check("B4 guard: pad 18 cut already before the round (a frozen track): no new cut -> ok",
          again["ok"] and again["touched"] == [9], again)
    sp = G.guard(b, 3, fro, ([], []), ([tr(2, 3, (8, 6), (14, 6))], []))
    check("B5 guard: a track over pad 19's only THERMAL spoke takes it off the fill -> not ok",
          not sp["ok"] and sp["cut_pads"] == 1, sp)
    old = G.guard(b, 3, fro, ([tr(2, 3, (8, 6), (14, 6))], []), ([tr(2, 3, (8, 4), (14, 4))], []))
    check("B5 guard: the same track as the old copper, the new one clear of the spoke -> ok (the pad joins again)",
          old["ok"], old)


# ------------------------------------------------------------------------------------------------ part C

def part_c(root):
    import s3_reserve as RV
    d = os.path.join(root, "C")
    os.makedirs(d)
    os.environ["PCBR_S5_KEEPNECK"] = "1"

    def case(name, plan, spec=SIX, ht=3600.0, **kw):
        wd, b = make_case(d, name, spec=spec, **kw)
        det = os.path.join(wd, "detail.routes")
        before = raw(det)
        calls = []
        a = rsv_args(wd, b, fake_router({"detail_rsv.routes": plan}, calls), ht=ht)
        g, cur, work, bs = R.reserve_round(**a)
        return wd, b, det, before, calls, g, cur, a

    wd, b, det, before, calls, g, cur, a = case("ok", {"new": NEW_OK, "done": [1, 2]})
    after = pcbr_io.read_routes(det)
    lines = raw(det).decode("ascii").splitlines()
    lo = [ln for ln in lines if ln.startswith("LOPEN ")]
    first_open = next(i for i, ln in enumerate(lines) if ln.startswith("OPEN "))
    want_lo = RV.lopen_lines(3, sorted([(0, 0, mm(14.4), mm(4.8)), (mm(6.4), mm(3.2), mm(16), mm(8)),
                                        (mm(17.6), 0, mm(28.8), mm(4.8))]))
    check("C1 accepted: record (layer 3, R2, Q = 1 2 4, 3 regions, completed 2, oc 3 -> 1, pour checked)",
          g["accepted"] and g["why"] is None and g["layer"] == 3 and g["layer_class"] == "R2" and g["q"] == 3
          and g["regions"]["regions"] == 3 and g["completed"] == 2 and g["oc_before"] == 3 and g["oc_after"] == 1
          and g["tracks_on_layer"] == 2 and g["chains"] == 2 and g["pour"]["ok"] and g["pour"]["touched"] == [9]
          and g["left_out"] == {"PROTECT": 1, "big and nearly done": 1, "not in round 1 ONLY": 1}, g)
    check("C1 detail.routes: LOPEN lines = the pre file's, before the first OPEN; STAT s3r_reserve 3; SOURCE the "
          "board's; OPEN 3 4 5 6; cur carries lopen and rsv_stats",
          lo == want_lo and all(lines.index(x) < first_open for x in lo) and after["stats"].get("s3r_reserve") == 3
          and after["source"] == fnv(b) and [n for n, _ in after["open"]] == [3, 4, 5, 6]
          and cur["lopen"] == want_lo and cur["rsv_stats"] == [("s3r_reserve", "3")] and a["oc"].get(1) is None
          and a["oc"].get(4) == 1, (lo, after["stats"], after["open"]))
    keyf = lambda xs: sorted(R.item_key(x) for x in xs)   # noqa: E731
    check("C1 composition: the items outside Q and Q's F items as they were, Q's old free copper gone, the new added",
          keyf(after["tracks"] + after["vias"]) == keyf(R.frozen(a["cur"]["tracks"], {1, 2, 4})
                                                       + R.frozen(a["cur"]["vias"], {1, 2, 4}) + NEW_OK))
    c = calls[0]
    pre = c["cmd"][c["cmd"].index("--pre") + 1]
    prr = pcbr_io.read_routes(pre)
    only_nets = sorted({int(ln.split()[1]) for ln in raw(c["env"]["PCBR_ONLY"]).decode("ascii").splitlines()})
    check("C1 the round: board s3r\\board_rsv.pcbr (one token changed), --pre with the LOPEN lines and every item F "
          "(net 2's free track out), ONLY of Q only, PCBR_BIG=0, PCBR_BATCH / PCBR_GLOBAL dropped, the round keys",
          len(calls) == 1 and os.path.basename(c["cmd"][2]) == RV.COPY_NAME and RV.copy_check(b, c["cmd"][2], 3)
          and lopen_in(pre) == want_lo and all("F" in x["flags"] for x in prr["tracks"] + prr["vias"])
          and len(prr["tracks"]) == 2 and only_nets == [1, 2, 4] and c["env"]["PCBR_BIG"] == "0"
          and "PCBR_BATCH" not in c["env"] and "PCBR_GLOBAL" not in c["env"] and c["env"]["PCBR_OPEN_ALL"] == "1"
          and c["env"]["PCBR_NEGFRAC"] == R.S3R_NEGFRAC and c["env"]["PCBR_S3_WALL"] == "1"
          and g["env_dropped"] == ["PCBR_BATCH", "PCBR_GLOBAL"] and c["cmd"][c["cmd"].index("--time-limit") + 1]
          == str(R.round_tl(3)), (c, g.get("env_dropped")))

    def rejected(tag, name, plan, why, **kw):
        wd_, b_, det_, before_, calls_, g_, cur_, a_ = case(name, plan, **kw)
        check("%s %s: rejected (%s), detail.routes byte for byte" % (tag, name, why),
              g_["why"] == why and not g_["accepted"] and raw(det_) == before_ and "lopen" not in cur_, g_)
        g_["_calls"] = calls_
        return g_

    def only_of(c):
        return sorted({int(ln.split()[1]) for ln in raw(c["env"]["PCBR_ONLY"]).decode("ascii").splitlines()})
    rejected("C2", "no-gain", {"new": [], "done": []}, "no-gain")
    out_t = [x if x.get("layer") != 3 else tr(1, 3, (3, 2), (16, 2)) for x in NEW_OK[:5]]   # vias have no layer key
    go = rejected("C3", "outside", {"new": out_t, "done": [1]}, "no-gain")
    check("C3 outside (12-06 RETRY): the first try outside-region (net 1's track leaves the regions' union), the second "
          "try without net 1 (ONLY 2 4, files ...2), nothing new there -> no-gain",
          go.get("first", {}).get("why") == "outside-region" and go.get("dropped") == [1] and len(go["_calls"]) == 2
          and only_of(go["_calls"][1]) == [2, 4] and go["_calls"][1]["cmd"][3].endswith("detail_rsv2.routes"), go)
    two = NEW_OK[:2] + [tr(1, 3, (3, 2), (6, 2)), tr(1, 3, (8, 2), (11, 2))] + NEW_OK[3:5]
    gc = rejected("C4", "cap", {"new": two, "done": [1]}, "no-gain")
    check("C4 cap: net 1 has 2 chains on the plane for 1 open connection (the first try); the retry without net 1",
          gc.get("first", {}).get("why") == "cap" and gc["first"]["cap_over"] == 1 and gc["first"]["chains"] == 2
          and gc.get("dropped") == [1] and len(gc["_calls"]) == 2, gc)
    wd4, b4 = make_case(d, "cap_retry")
    calls4 = []
    a4 = rsv_args(wd4, b4, fake_router({"detail_rsv.routes": {"new": two, "done": [1]},
                                        "detail_rsv2.routes": {"new": NEW_OK[5:], "done": [2]}}, calls4))
    g4, cur4, _, _ = R.reserve_round(**a4)
    lines4 = raw(os.path.join(wd4, "detail.routes")).decode("ascii").splitlines()
    pre4 = calls4[1]["cmd"][calls4[1]["cmd"].index("--pre") + 1] if len(calls4) > 1 else None
    check("C4b cap RETRY accepted: the second try (ONLY 2 4) completes net 2; detail.routes carries the second try's "
          "LOPEN lines; net 1 as it was; record first.why cap, dropped [1]",
          g4["accepted"] and g4.get("first", {}).get("why") == "cap" and g4.get("dropped") == [1] and len(calls4) == 2
          and only_of(calls4[1]) == [2, 4] and pre4 is not None
          and [ln for ln in lines4 if ln.startswith("LOPEN ")] == lopen_in(pre4)
          and 1 in [n for n, _ in pcbr_io.read_routes(os.path.join(wd4, "detail.routes"))["open"]], g4)
    os.environ["PCBR_S3R_RSV_KEEP"] = "1"
    try:
        wdk, bk, detk, beforek, callsk, gk, curk, ak = case("keep", {"new": NEW_OK, "done": [1, 2]})
    finally:
        os.environ.pop("PCBR_S3R_RSV_KEEP", None)
    afterk = pcbr_io.read_routes(detk)
    ck = callsk[0]
    prk = pcbr_io.read_routes(ck["cmd"][ck["cmd"].index("--pre") + 1])
    allk = ak["cur"]["tracks"] + ak["cur"]["vias"]
    check("C9 KEEP (12-06): every item of the work dir in --pre as F (net 2's free track kept), PCBR_S3_FIXJOIN=1 for "
          "the round; accepted; detail.routes = every item as it was + the new",
          gk["accepted"] and gk.get("keep") is True and ck["env"].get("PCBR_S3_FIXJOIN") == "1"
          and len(prk["tracks"]) + len(prk["vias"]) == len(allk)
          and all("F" in x["flags"] for x in prk["tracks"] + prk["vias"])
          and keyf(afterk["tracks"] + afterk["vias"]) == keyf(allk + NEW_OK), (gk, len(prk["tracks"]), len(allk)))
    check("C9 KEEP off (C1's round): no PCBR_S3_FIXJOIN, keep False", "PCBR_S3_FIXJOIN" not in c["env"] and g.get("keep") is False)

    def keep_case(name, plan, fallback=False):
        os.environ["PCBR_S3R_RSV_KEEP"] = "1"
        if fallback:
            os.environ["PCBR_S3R_RSV_FALLBACK"] = "1"
        try:
            return case(name, plan)
        finally:
            os.environ.pop("PCBR_S3R_RSV_KEEP", None)
            os.environ.pop("PCBR_S3R_RSV_FALLBACK", None)
    w10, b10, det10, bef10, calls10, g10, cur10, a10 = keep_case("keep_cap", {"new": two + NEW_OK[5:], "done": [1, 2]})
    aft10 = pcbr_io.read_routes(det10)
    all10 = a10["cur"]["tracks"] + a10["cur"]["vias"]
    check("C10 KEEP SALVAGE cap: net 1 over the cap loses its additions, net 2's stay; one router call; accepted; net 1's "
          "OPEN record as before",
          g10["accepted"] and (g10.get("salvage") or {}).get("from") == "cap" and g10["salvage"]["dropped"] == [1]
          and len(calls10) == 1 and keyf(aft10["tracks"] + aft10["vias"]) == keyf(all10 + NEW_OK[5:])
          and 1 in [n for n, _ in aft10["open"]] and 2 not in [n for n, _ in aft10["open"]], g10)
    cut2 = [tr(2, 0, (8, 6), (8, 6.5)), via(2, 8, 6.5), tr(2, 3, (8, 6.5), (8, 6)), tr(2, 3, (8, 6), (14, 6)), via(2, 14, 6)]
    w11, b11, det11, bef11, calls11, g11, cur11, a11 = keep_case("keep_pour", {"new": NEW_OK[:5] + cut2, "done": [1, 2]})
    aft11 = pcbr_io.read_routes(det11)
    all11 = a11["cur"]["tracks"] + a11["cur"]["vias"]
    check("C11 KEEP SALVAGE pour-cut: net 2's additions cut pad 19's spoke (found net by net through the guard) and are "
          "dropped; net 1's stay; accepted",
          g11["accepted"] and (g11.get("salvage") or {}).get("from") == "pour-cut" and g11["salvage"]["dropped"] == [2]
          and g11["salvage"]["guard_calls"] == 2 and keyf(aft11["tracks"] + aft11["vias"]) == keyf(all11 + NEW_OK[:5]), g11)
    w12, b12 = make_case(d, "keep_fallback")
    calls12 = []
    a12 = rsv_args(w12, b12, fake_router({"detail_rsv.routes": {"new": [], "done": []},
                                          "detail_rsvr.routes": {"new": NEW_OK, "done": [1, 2]}}, calls12))
    os.environ["PCBR_S3R_RSV_KEEP"] = "1"
    os.environ["PCBR_S3R_RSV_FALLBACK"] = "1"
    try:
        g12, cur12, _, _ = R.reserve_round(**a12)
    finally:
        os.environ.pop("PCBR_S3R_RSV_KEEP", None)
        os.environ.pop("PCBR_S3R_RSV_FALLBACK", None)
    check("C12 FALLBACK: KEEP's round no-gain -> the round without KEEP (files ...r, no PCBR_S3_FIXJOIN) accepted; "
          "record keep_first.why no-gain, keep False",
          g12["accepted"] and (g12.get("keep_first") or {}).get("why") == "no-gain" and g12.get("keep") is False
          and len(calls12) == 2 and calls12[1]["cmd"][3].endswith("detail_rsvr.routes")
          and "PCBR_S3_FIXJOIN" not in calls12[1]["env"] and calls12[0]["env"].get("PCBR_S3_FIXJOIN") == "1", g12)
    cutp = NEW_OK[:5] + [tr(2, 0, (8, 6), (8, 6.5)), via(2, 8, 6.5), tr(2, 3, (8, 6.5), (8, 6)),
                         tr(2, 3, (8, 6), (14, 6)), via(2, 14, 6)]
    gp = rejected("C5", "pour", {"new": cutp, "done": [1, 2]}, "pour-cut")
    check("C5 pour: pad 19's spoke cut by net 2's plane track", gp["pour"]["cut_pads"] == 1, gp.get("pour"))
    rejected("C6", "lopen", {"new": NEW_OK, "done": [1, 2], "lopen": "drop"}, "lopen-changed")
    # skips
    os.environ.pop("PCBR_S5_KEEPNECK")
    wd, b, det, before, calls, g, cur, a = case("keepneck", {"new": NEW_OK, "done": [1, 2]})
    check("C7 skip: PCBR_S5_KEEPNECK unset -> s5-keepneck-off, nothing run or written",
          g["why"] == "s5-keepneck-off" and not calls and raw(det) == before and not os.listdir(a["d"]), g)
    os.environ["PCBR_S5_KEEPNECK"] = "1"
    wd, b, det, before, calls, g, cur, a = case("noreserve", {}, marks=["-", "CGS", "-", "-", "CGS", "-"], zone=False)
    check("C7 skip: no reserve plane -> no-reserve, nothing run or written",
          g["why"] == "no-reserve" and not calls and raw(det) == before and not os.listdir(a["d"]), g)
    wd, b, det, before, calls, g, cur, a = case("noroom", {}, ht=1000.0)
    check("C7 skip: no room -> no-room, nothing run", g["why"] == "no-room" and not calls and raw(det) == before, g)
    wd, b, det, before, calls, g, cur, a = case("none", {}, reasons={3: "open", 5: "open", 6: "open"})
    check("C7 skip: no listed net (PROTECT, big, not in ONLY) -> none", g["why"] == "none" and g["q"] == 0
          and not calls, g)
    # R1
    new8 = [tr(3, 0, (2, 10), (3, 10)), via(3, 3, 10), tr(3, 4, (3, 10), (11, 10)), tr(3, 4, (11, 10), (11, 9)),
            via(3, 11, 9), tr(3, 0, (11, 9), (12, 10)), tr(1, 4, (3, 2), (27, 2)), tr(1, 4, (3, 3), (27, 3))]
    wd, b, det, before, calls, g, cur, a = case("r1", {"new": new8, "done": [1, 3]}, spec=EIGHT)
    check("C8 R1 (8 layers, plane 4): LOPEN 4 -, the PROTECT net listed and routed, no cap (net 1: 2 chains), accepted",
          g["accepted"] and g["layer"] == 4 and g["layer_class"] == "R1" and g["protect"] is None and g["q"] == 4
          and lopen_in(det) == ["LOPEN 4 -"] and "cap" not in g and g["regions"] == {"regions": "whole"}, g)
    calls2 = []
    a2 = dict(a, cur=cur, run_router=fake_router({"detail_rsvp2.routes": {"new": [], "done": []}}, calls2),
              skip_layers=(4,), plane_k=2)
    g2, cur2, _, _ = R.reserve_round(**a2)
    check("C13 PLANES: the second round after C8's accepted R1 round picks the R2 plane 3 (files ...p2); refused, "
          "detail.routes keeps the R1 round's LOPEN line",
          g2["layer"] == 3 and g2["layer_class"] == "R2" and not g2["accepted"]
          and all(c_["cmd"][3].endswith("detail_rsvp2.routes") for c_ in calls2) and lopen_in(det) == ["LOPEN 4 -"],
          (g2, [c_["cmd"][3] for c_ in calls2]))


# ------------------------------------------------------------------------------------------------ part D

def part_d(root):
    d = os.path.join(root, "D")
    os.makedirs(d)
    os.environ["PCBR_S5_KEEPNECK"] = "1"
    wd, b = make_case(d, "run")
    calls = []
    rr = fake_router({"detail_rsv.routes": {"new": NEW_OK, "done": [1, 2]}}, calls)
    env1 = {"PCBR_ONLY": os.path.join(wd, "only.txt")}
    now = time.time()
    rec = R.run(wd, "pcbr", 4, b, b, [], env1, "hard", True, [], None, 100.0, 200.0, now, 0.0, 3600.0, rr,
                lambda *a: None, None, reserve=True)
    det = os.path.join(wd, "detail.routes")
    check("D1 run(reserve=True): rounds first (few), then RESERVE accepted; open_after from it; STAT s3r_reserve",
          rec["ok"] and rec["rounds"][0]["why"] == "few" and rec["reserve"]["accepted"] and rec["open_after"] == 4
          and len(calls) == 1 and pcbr_io.read_routes(det)["stats"].get("s3r_reserve") == 3, rec)
    rec2 = R.run(wd, "pcbr", 4, b, b, [], env1, "small", True, [], None, 100.0, 200.0, now, 0.0, 3600.0, rr,
                 lambda *a: None, None, reserve=True)
    check("D1 run skipped (tier): reserve record s3r-skip", rec2["reserve"] == {"ran": False, "accepted": False,
                                                                                "why": "s3r-skip"}, rec2)
    # GIVEBACK after RESERVE (gb_plan faked: one candidate, nothing removed)
    cur = pcbr_io.read_routes(det)
    lo = lopen_in(det)
    oc = R.open_conn_all(det)
    plan = {"why": None, "ball_arrays": 1, "cands": [4], "walled": 1, "lines": {4: ["ONLY 4 7 8"]}, "swaps": [(4, 7, 7)],
            "dup": 0, "remove": __import__("collections").Counter(), "tracks": 0, "vias": 0, "shared": 0, "unjoined": 0}
    real_plan = R.gb_plan
    try:
        R.gb_plan = lambda *a, **k: plan
        for tag, extra in (("with", {"lopen": lo, "rsv_stats": [("s3r_reserve", "3")]}), ("without", {})):
            cdir = os.path.join(d, "gb_" + tag)
            os.makedirs(os.path.join(cdir, R.S3R_DIR))
            pcbr_io.write_routes(os.path.join(cdir, "detail.routes"), {"stage": "detail", "tracks": cur["tracks"],
                                                                       "vias": cur["vias"], "open": cur["open"],
                                                                       "stats": Stats(R.stat_lines(det))}, fnv(b))
            c2 = dict(cur, **extra)
            calls2 = []
            rr2 = fake_router({"detail_gb.routes": {"new": [tr(4, 0, (20, 2), (26, 2))], "done": [4]}}, calls2)
            now = time.time()
            gb, cur2, _, _ = R.giveback_round(cdir, os.path.join(cdir, R.S3R_DIR), "pcbr", 4, b, b, env1, c2, dict(oc),
                                              {4: ["ONLY 4 7 8"]}, {9: "Z"}, Stats([("seconds_work", "10.000")]), 0,
                                              0.0, 0, fnv(b), fnv(b), 100.0, 200.0, now, 0.0, now, 3600.0, rr2,
                                              lambda *a: None, [], None)
            got = raw(os.path.join(cdir, "detail.routes")).decode("ascii").splitlines()
            keys = [ln.split()[1] for ln in got if ln.startswith("STAT ")]
            if tag == "with":
                check("D2 GIVEBACK after RESERVE: accepted, LOPEN lines carried before OPEN, STAT s3r_reserve after "
                      "s3r_giveback, cur keeps lopen",
                      gb["accepted"] and [ln for ln in got if ln.startswith("LOPEN ")] == lo
                      and keys[keys.index("s3r_giveback") + 1] == "s3r_reserve" and cur2.get("lopen") == lo
                      and lopen_in(os.path.join(cdir, R.S3R_DIR, "pre_gb.routes")) == [], (gb, keys))
            else:
                check("D2 GIVEBACK without RESERVE: no LOPEN, the STAT keys as before, cur without lopen",
                      gb["accepted"] and not [ln for ln in got if ln.startswith("LOPEN ")]
                      and keys == ["seconds_work", "s3r_rounds", "s3r_giveback", "s3r_nets_open", "s3r_open_connections",
                                   "s3r_seconds_work", "s3r_backstop"] and "lopen" not in cur2, (gb, keys))
    finally:
        R.gb_plan = real_plan
    check("D3 _gb_room: GIVEBACK would not run (no ONLY lines) -> 0",
          R._gb_room(wd, b, b, cur, None, {}, 100.0, 200.0) == 0.0)
    # pipeline
    sys.path.insert(0, HERE)
    import pipeline
    vals = []
    for s3r, rsv in (("1", "1"), (" 1 ", "1 "), ("1", ""), ("1", "0"), ("1", "true"), ("", "1"), ("0", "1"), (None, None)):
        for k, v in (("PCBR_S3R", s3r), ("PCBR_S3R_RESERVE", rsv)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        vals.append(pipeline._s3r_rsv_on())
    os.environ.pop("PCBR_S3R", None)
    os.environ.pop("PCBR_S3R_RESERVE", None)
    check("D4 pipeline._s3r_rsv_on: only PCBR_S3R=1 and PCBR_S3R_RESERVE=1 (stripped)",
          vals == [True, True, False, False, False, False, False, False], vals)
    src = raw(os.path.join(HERE, "pipeline.py")).decode("utf-8")
    check("D4 pipeline wiring: sig3 |rsv, run(reserve=True), --from-stage S3 never kept across the switch, each "
          "only under the switch", src.count('("|rsv" if s3r_rsv else "")') == 1
          and src.count('**({"reserve": True} if s3r_rsv else {})') == 1 and src.count("s3r_rsv = _s3r_rsv_on()") == 1
          and src.count('stage == "S3" and (("rsv" in') == 1)


# ------------------------------------------------------------------------------------------------ part E

def offpath_child(root):
    """In a fresh process: run() with the rounds on (no reserve argument) -> JSON on stdout."""
    wd, b = make_case(root, "off", reasons={1: "open", 2: "open", 3: "open", 4: "open", 5: "open", 6: "open"})
    rr = fake_router({"detail_r2.routes": {"new": [tr(1, 0, (2, 2), (12, 2))], "done": [1]}}, [])
    rec = R.run(wd, "pcbr", 4, b, b, [], {"PCBR_ONLY": os.path.join(wd, "only.txt")}, "hard", True, [], None, 100.0,
                200.0, time.time(), 0.0, 3600.0, rr, lambda *a: None, None)
    files = {}
    for dp, _, fs in os.walk(wd):
        for f in fs:
            p = os.path.join(dp, f)
            files[os.path.relpath(p, wd).replace("\\", "/")] = hashlib.sha256(raw(p)).hexdigest()
    print("OFFPATH " + json.dumps({"mods": sorted(m for m in ("s3_reserve", "s3_rsv_guard") if m in sys.modules),
                                   "rec": rec, "files": files}, sort_keys=True, default=str))


def part_e(root, old):
    d = os.path.join(root, "E")
    os.makedirs(d)
    res = {}
    for tag, arm in (("new", HERE), ("old", old)):
        if arm is None:
            continue
        cd = os.path.join(d, tag)
        os.makedirs(cd)
        p = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), "--offpath", cd, "--arm", arm],
                           capture_output=True, text=True, timeout=600)
        line = [ln for ln in p.stdout.splitlines() if ln.startswith("OFFPATH ")]
        res[tag] = json.loads(line[0][8:]) if line else {"rc": p.returncode, "err": p.stderr[-1500:]}
    n = res.get("new", {})
    check("E1 off path (fresh process, no reserve argument): neither s3_reserve nor s3_rsv_guard imported, no reserve "
          "record, round 2 accepted", n.get("mods") == [] and "reserve" not in n.get("rec", {"reserve": 1})
          and n["rec"].get("accepted") == 1, n)
    if old is None:
        print("skip E2 (no 586ecd1 py dir: --old, or /root/pcbr/code/586ecd1-*/router/py)")
        return
    o = res["old"]
    check("E2 off path = 586ecd1 (%s): every file of the work dir byte for byte, the same S3r record" % old,
          o.get("files") == n.get("files") and o.get("rec") == n.get("rec") and o.get("mods") == [], (o, n))


def main():
    if "--offpath" in ARGS:
        offpath_child(_opt("--offpath"))
        return 0
    base = _opt("--tmp") or tempfile.gettempdir()
    root = tempfile.mkdtemp(prefix="test_s3_reserve_", dir=base)
    old = _opt("--old")
    if old is None:
        cands = sorted(glob.glob("/root/pcbr/code/586ecd1-*/router/py"))
        old = cands[-1] if cands and os.path.exists(os.path.join(cands[-1], "s3_rounds.py")) else None
    print("tmp " + root)
    for name, fn in (("A", part_a), ("B", part_b), ("C", part_c), ("D", part_d)):
        try:
            fn(root)
        except Exception:  # noqa: BLE001
            FAIL.append("part %s crashed" % name)
            traceback.print_exc()
    try:
        part_e(root, old)
    except Exception:  # noqa: BLE001
        FAIL.append("part E crashed")
        traceback.print_exc()
    print("%d checks, %d failed%s" % (NCHK[0], len(FAIL), (": " + "; ".join(FAIL)) if FAIL else ""))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
