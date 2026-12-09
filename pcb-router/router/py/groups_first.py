"""M6-1: the members-first stage (TUNE_ROOM_DECISION.md §2, `PCBR_GROUPS=first`, steps 4-6 and the read-out). Owner: M6.

  venv python groups_first.py <board_dir> <out_dir> [--pre <escape.routes>] [--pcbr <pcbr.exe>] [--s3-time S]
                              [--tune-time S] [--threads N] [--drop-pairs] [--label L]

`PCBR_GROUPS` (default `last`) is the pipeline's switch (M6-4, D's pipeline.py); this driver is the stage itself and
runs only when called, so nothing changes with the switch off. Nothing of the human board is read: the groups file is
`tune_prep.py --own` (judge-side constraints only: K9 report.json and hard.kicad_dru), the copper is ours (S1 escapes
in `--pre`, S3 members, S4 meanders).

Steps
1. Groups file: tune_prep.prep(own=True[, drop_pairs]) -> tune_groups.txt. Members = every net of a RULE line.
2. S3 on the members only (`pcbr detail`, PCBR_ONLY, `--pre` = the copper so far), level by level:
   - level 1: every member without a fromTo rule, with all its pads; every fromTo member with its first hop;
   - level k: the k-th hop of each fromTo member (its distinct (from, to) pad sets in RULE order; KiCad wildcards on
     REF-PAD), the earlier hops in `--pre`;
   - last level: a fromTo member's pads no hop names, anchored on the hop pad nearest to them.
   A member left open at a level gets no later level (it counts as open). An open member's partial S3 copper is
   dropped (its escapes stay) and it leaves the groups file S4 reads (tune_groups_s4.txt): it neither sets T nor is
   tuned; the read-out keeps the full groups file, where it fails its group.
   Escapes: S3 has no SLOT reader (it knows pads only). This driver stands in for one: on a copy of board.pcbr
   (board_s3.pcbr, used by S3 only) each escaped member ball's SLOT becomes the pin: a pad of the ball's net and
   footprint at the slot point on the slot's layer, copper a disc of the escape track's half width, the ball's
   clearances; the ball leaves the pin list. SERVED balls (plane pins) are dropped, NOESC balls stay pins. S3's
   copper then meets each escape at its slot, so no member copper is laid twice. Route files carry no pad ids, so
   S3's output is valid on board.pcbr (its SOURCE line is set back to board.pcbr's hash).
3. M6-2 trigger reading: `pcbr tune room` (PCBR_TUNE_ROOM's ROOM lines) on the members' copper, before S4.
4. `pcbr tune tune` on board.pcbr: A13 targets from our own lengths (T = our longest member), no untune, no bands,
   PCBR_HUMAN_REF unset (the tuner's own constants); flag-F copper (the escapes) is never meandered.
5. Freeze: frozen.routes = tuned.routes with flag F on every member track and via (FORMAT §2: S2 / S3 never rip F).
6. `pcbr tune eval` before and after S4; one `GROUPSTAGE` line per GROUP: members, routed, open, T (our longest
   member, mm) before and after S4, clean, short nets. The judge (KiCad on bare.kicad_pcb, `pcbr check`, eval
   against KiCad per rule) is `tune_m6.py --own`.
Writes <out_dir>\\groups_first.json, groupstage.txt and the stage files.
M6-2 band rounds (`--rounds N` or PCBR_GROUPS_ROUNDS=N, default 0: none) follow round 0; see `rounds`. They can also
run on a finished round 0: `groups_first.py --rounds-from <out_dir> [--rounds N] [--pcbr ...] [--threads N]`.
Item 11 step 1, `PCBR_GROUPS_TRIM=1` (default 0, off: nothing changes): `trim` lowers T between S3 and step 3, and the
band rounds' T-guard becomes max(the crosser's old length, its group's C). On a stored round 0, into a new directory:
`groups_first.py --trim-from <round0_dir> <out_dir> [--pcbr ...] [--threads N]` (steps 3-6; switch unset = a replay).
Item 11 step 2, `PCBR_GROUPS_LANES=1` (default 0, off: nothing changes): `lanes` gives every slot on a member side a
straight exit lane before S3 (`pcbr tune lanes`); member lanes become flag-F copper with the S3 pin at the lane end,
other nets' lanes KEEPOUT T in board_s3.pcbr only. PCBR_GROUPS_LANES_DMULT=2 doubles the lane length D.
Item 11 step 4 (ITEM11_DECISION.md; every switch off by default, and off nothing changes):
- `--open-policy complete` (default `drop`; ITEM11_B.md B2): S4 runs twice, the complete groups (no open member,
  tune_groups_s4c.txt) first, then the groups with open members (tune_groups_s4o.txt) on the first call's output;
  only complete groups are frozen; an incomplete group's T = max(longest routed member, largest committed length of an
  open member) by a `TFLOOR <gi> <nm>` line the tuner takes into its maximum. GROUPSTAGE gains complete= / tfloor_mm=.
- `PCBR_RESERVE_ORDER=group` (default `deficit`; ITEM11_B.md A2): `GOPEN <gi> <n>` lines in tune_groups_s4.txt;
  `pcbr tune reserve` sorts sites by group (tune.rs), and the band rounds' owner priority is the RES line order.
- `PCBR_TUNE_CLAIM=1` (default 0; ITEM11_A.md A1 level 1): the band rounds pass `--short` (`SHORT <net> <nm>`, the best
  S4 so far's shortfall per net) to `pcbr tune reserve`: only nets S4 left short own bands.
On a stored round 0 (step 1's trim-on dirs), into a new directory: `groups_first.py --s4-from <round0_dir> <out_dir>
[--open-policy complete] [--rounds N] [--pcbr ...] [--threads N]` (steps 3-6 on its members.routes, its trim kept).
Item 11 revision 3 step 1 (ALONE; design\\ITEM11_NEXT_FABLE.md), `PCBR_GROUPS_ONLY=<group id>` (unset = off: nothing
changes): after tune_prep the groups file is cut to that group (filter_groups_file; the full file is kept as
tune_groups_all.txt), so only its members get ONLY lines and only its groups are tuned, evaluated and read. Every
escape stays in --pre, and every member's slot (all groups) stays a pin on board_s3.pcbr, so S3's board is the same
as with the switch off. The S3 limit is the caller's --s3-time (arm S: 240 s x the group's members / all members).
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbr_io  # noqa: E402
import tune_prep  # noqa: E402

PCBR = os.path.join(HERE, "..", "rs", "target", "release", "pcbr.exe")
PAD_BLOCK = ("CU P ", "MASK ", "FREEPAD ", "DIE ")


def wild(p, s):
    """KiCad wildcard match (`*`, `?`), as tune.rs `wild`."""
    rx = "^" + "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in p) + "$"
    return re.match(rx, s, re.S) is not None


def read_groups(path):
    """RULE k fam name min max layers from to n nets... / GROUP gi id kind tol n nets... (tune.rs Groups::read)."""
    rules, groups = [], []
    for ln in open(path, encoding="ascii"):
        t = ln.split()
        if not t:
            continue
        if t[0] == "RULE":
            n = int(t[9])
            ft = t[7] != "-" and t[8] != "-"
            rules.append({"k": int(t[1]), "fam": t[2][0], "name": pcbr_io.dec(t[3]),
                          "from": pcbr_io.dec(t[7]) if ft else None, "to": pcbr_io.dec(t[8]) if ft else None,
                          "nets": [int(x) for x in t[10:10 + n]]})
        elif t[0] == "GROUP":
            n = int(t[5])
            groups.append({"gi": int(t[1]), "id": pcbr_io.dec(t[2]), "kind": t[3], "tol": int(t[4]),
                           "nets": [int(x) for x in t[6:6 + n]]})
    return rules, groups


def escape_records(pre):
    """SLOT / SERVED / NOESC records of an escape routes file (escape.rs hand-over records)."""
    slots, served, noesc = {}, set(), {}
    for ln in open(pre, encoding="ascii", errors="replace"):
        t = ln.split()
        if not t:
            continue
        if t[0] == "SLOT":
            slots[int(t[1])] = {"net": int(t[2]), "layer": int(t[3]), "x": int(t[4]), "y": int(t[5])}
            if len(t) >= 9:  # <fid> <side N|E|S|W> <order> (escape.rs hand-over records)
                slots[int(t[1])].update(fid=int(t[6]), side=t[7], order=int(t[8]))
        elif t[0] == "SERVED":
            served.add(int(t[1]))
        elif t[0] == "NOESC":
            noesc[int(t[1])] = t[2] if len(t) > 2 else ""
    return slots, served, noesc


def slot_board(board_path, out_path, npads, slots, member_balls, pre_routes):
    """board.pcbr plus one pad per member ball's SLOT (module doc, step 2). Returns ({ball pid: slot pid}, misses)."""
    lines = open(board_path, encoding="ascii").read().split("\n")
    pad_line, cu_line = {}, {}
    for ln in lines:
        if ln.startswith("PAD "):
            pad_line[int(ln.split()[1])] = ln
        elif ln.startswith("CU P "):
            cu_line.setdefault(int(ln.split()[2]), ln)
    j = max(i for i, ln in enumerate(lines) if ln.startswith("PAD "))
    while j + 1 < len(lines) and lines[j + 1].startswith(PAD_BLOCK):
        j += 1
    ends, widths = {}, {}
    for t in pre_routes["tracks"]:
        for p in (t["a"], t["b"]):
            ends.setdefault((t["net"], t["layer"], p[0], p[1]), t["width"])
        widths[t["net"]] = min(widths.get(t["net"], t["width"]), t["width"])
    add, sub, misses = [], {}, []
    for pid in sorted(slots):
        s = slots[pid]
        if pid not in member_balls:
            continue
        w = ends.get((s["net"], s["layer"], s["x"], s["y"])) or widths.get(s["net"])
        if w is None or pid not in cu_line:
            misses.append(pid)
            continue
        tp, cu = pad_line[pid].split(), cu_line[pid].split()
        new = npads + len(sub)
        add.append(" ".join(["PAD", str(new), tp[2], "S" + tp[3], tp[4], str(s["x"]), str(s["y"]), "smd", str(s["layer"])] + tp[9:]))
        add.append(" ".join(["CU", "P", str(new), str(s["layer"]), cu[4], cu[5], cu[6], "C", str(s["x"]), str(s["y"]), str((w + 1) // 2)]))
        sub[pid] = new
    lines[j + 1:j + 1] = add
    with open(out_path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines))
    return sub, misses


def run(cmd, log, env=None, timeout=7200):
    t = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout)
        out, err, rc = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = (e.stderr.decode("utf-8", "replace") if isinstance(e.stderr, bytes) else (e.stderr or "")) + "\nTIMEOUT"
        rc = -9
    with open(log, "w", encoding="utf-8") as f:
        f.write(" ".join(cmd) + "\n" + out + "\n--- stderr\n" + err)
    res = [l for l in out.splitlines() if l.startswith("RESULT")]
    return rc, (res[-1] if res else ""), round(time.time() - t, 2)


def set_source(path, h):
    txt = open(path, encoding="ascii").read()
    txt = re.sub(r"(?m)^SOURCE \S+$", "SOURCE " + h.lower(), txt, count=1)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(txt)


def q_lines(report):
    """Q lines of an eval / tune report: {(fam, k): {net: total nm}}; VERDICT lines: {(fam, k): bad entries}."""
    q, v = {}, {}
    if not os.path.exists(report):
        return q, v
    for ln in open(report, encoding="ascii", errors="replace"):
        t = ln.split()
        if t and t[0] == "Q":
            q.setdefault((t[1], int(t[2])), {})[int(t[4])] = float(t[6])
        elif t and t[0] == "VERDICT":
            v[(t[1], int(t[2]))] = int(t[5].split("=")[1])
    return q, v


def tune_lines(report):
    """TUNE lines: {net: {status, before, after, short_mm}}; q=<fam><k>:<before>:<target>:<hard>:<after>."""
    out = {}
    for ln in open(report, encoding="ascii", errors="replace"):
        t = ln.split()
        if not t or t[0] != "TUNE":
            continue
        kv = dict(x.split("=", 1) for x in t[3:] if "=" in x and not x.startswith("q="))
        qs = [x[2:].split(":") for x in t[3:] if x.startswith("q=")]
        short = [(float(f[3]) - float(f[4])) * 1e-6 for f in qs if len(f) >= 5 and "NaN" not in (f[3], f[4])]
        out[int(t[1])] = {"status": kv.get("status", ""), "before": float(kv.get("before", 0)), "after": float(kv.get("after", 0)),
                          "short_mm": max([s for s in short if s > 1e-6] + [0.0])}
    return out


def room_lines(report):
    out = {}
    if not os.path.exists(report):
        return out
    for ln in open(report, encoding="ascii", errors="replace"):
        t = ln.split()
        if not t or t[0] != "ROOM":
            continue
        kv = dict(x.split("=", 1) for x in t[3:] if "=" in x)
        out[int(t[1])] = {"name": t[2], "need_mm": float(kv["need_mm"]), "want_mm2": float(kv["want_mm2"]),
                          "cap0_mm2": float(kv["cap0_mm2"]), "cap1_mm2": float(kv["cap1_mm2"]), "cap2_mm2": float(kv["cap2_mm2"]),
                          "shortcuts": kv.get("shortcuts", "[]").strip("[]"), "nonmembers": kv.get("nonmembers", "[]").strip("[]"),
                          "members": kv.get("members", "[]").strip("[]"), "fixed_hits": kv.get("fixed_hits", "")}
    return out


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("board_dir")
    ap.add_argument("out_dir")
    ap.add_argument("--pre", default=None)
    ap.add_argument("--pcbr", default=PCBR)
    ap.add_argument("--s3-time", type=float, default=120.0)
    ap.add_argument("--tune-time", type=float, default=300.0)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--drop-pairs", action="store_true")
    ap.add_argument("--label", default="")
    ap.add_argument("--rounds", type=int, default=None, help="M6-2 band rounds (default PCBR_GROUPS_ROUNDS, else 0)")
    ap.add_argument("--open-policy", choices=("drop", "complete"), default="drop", help="item 11 step 4 (default drop)")
    a = ap.parse_args(argv[1:])
    t_all = time.time()
    bd, od = os.path.abspath(a.board_dir), os.path.abspath(a.out_dir)
    os.makedirs(od, exist_ok=True)
    bp = os.path.join(bd, "board.pcbr")
    b = pcbr_io.read_board(bp)
    names = [n["name"] for n in b["nets"]]
    row = {"board_dir": bd, "pre": a.pre, "pcbr": os.path.abspath(a.pcbr), "label": a.label, "drop_pairs": a.drop_pairs,
           "board_hash": b["hash"], "s3_time": a.s3_time, "threads": a.threads, "times_s": {}}
    if a.open_policy == "complete":
        row["open_policy"] = "complete"
    env = {k: v for k, v in os.environ.items() if k not in ("PCBR_HUMAN_REF", "PCBR_ONLY", "PCBR_TUNE_RESERVE", "PCBR_TUNE_PAIRS", "PCBR_TUNE_ROOM")}
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    # 1. groups file (own mode)
    t = time.time()
    row["prep"] = tune_prep.prep(bd, od, own=True, drop_pairs=a.drop_pairs)
    row["times_s"]["prep"] = round(time.time() - t, 2)
    gt = os.path.join(od, "tune_groups.txt")
    rules, groups = read_groups(gt)
    members = sorted(set(n for r in rules for n in r["nets"]))
    ms_all = set(members)
    only_g = os.environ.get("PCBR_GROUPS_ONLY", "")
    if only_g:
        # item 11 rev 3 step 1 (ALONE): the groups file is cut to that group, so only its members get ONLY lines;
        # every escape stays in --pre and every member's slot stays a pin on board_s3.pcbr (the same S3 board)
        keep = set(n for g in groups if g["id"] == only_g for n in g["nets"])
        if not keep:
            raise RuntimeError("PCBR_GROUPS_ONLY=%s: no group of that id with members in %s" % (only_g, gt))
        shutil.copy(gt, os.path.join(od, "tune_groups_all.txt"))
        filter_groups_file(os.path.join(od, "tune_groups_all.txt"), gt, keep)
        rules, groups = read_groups(gt)
        members = sorted(set(n for r in rules for n in r["nets"]))
        row["groups_only"] = {"group": only_g, "members": len(members), "members_all": len(ms_all)}
    ms = set(members)
    pads_of = {}
    for pid, p in enumerate(b["pads"]):
        if p["net"] in ms_all:
            pads_of.setdefault(p["net"], []).append(pid)
    ref_of = [f["ref"] for f in b["fps"]]
    member_balls = set(p for n in ms_all for p in pads_of.get(n, []))
    row["members"] = len(members)
    # 2. S3 board and pins
    sub, served, noesc = {}, set(), {}
    s3_board = bp
    if a.pre:
        pre_routes = pcbr_io.read_routes(a.pre)
        row["pre_source"] = pre_routes["source"]
        row["pre_source_matches_board"] = pre_routes["source"] == b["hash"].lower()
        slots, served, noesc = escape_records(a.pre)
        s3_board = os.path.join(od, "board_s3.pcbr")
        sub, misses = slot_board(bp, s3_board, len(b["pads"]), slots, member_balls, pre_routes)
        if os.environ.get("PCBR_GROUPS_LANES", "0") == "1":
            row["lanes"], pre_s3_src = lanes(od, bp, s3_board, a.pcbr, env, gt, a.pre, pre_routes, slots, member_balls, b)
        row["member_pads"] = len(member_balls)
        row["slots_as_pins"] = len(sub)
        row["slot_misses"] = misses
        row["member_pads_served"] = len(member_balls & served)
        row["member_pads_noesc"] = sorted(p for p in member_balls if p in noesc)
        row["pre_tracks"], row["pre_vias"] = len(pre_routes["tracks"]), len(pre_routes["vias"])

    def pin(pid):
        return sub.get(pid, pid)

    def padname(pid):
        p = b["pads"][pid]
        return "%s-%s" % (ref_of[p["fp"]], p["num"])
    hops = {}
    for r in sorted(rules, key=lambda r: r["k"]):
        if not r["from"]:
            continue
        for n in r["nets"]:
            fr = tuple(p for p in pads_of.get(n, []) if wild(r["from"], padname(p)))
            to = tuple(p for p in pads_of.get(n, []) if wild(r["to"], padname(p)))
            if fr and to and (fr, to) not in hops.setdefault(n, []):
                hops[n].append((fr, to))
    hops = {n: h for n, h in hops.items() if h}
    levels = [{}]
    for n in members:
        if n in hops:
            fr, to = hops[n][0]
            levels[0][n] = [pin(p) for p in fr + to if p not in served]
        else:
            levels[0][n] = [pin(p) for p in pads_of.get(n, []) if p not in served]
    for k in range(1, max([len(v) for v in hops.values()] + [0])):
        levels.append({n: [pin(p) for p in hops[n][k][0] + hops[n][k][1] if p not in served] for n in hops if len(hops[n]) > k})
    last = {}
    for n, hs in hops.items():
        named = set(p for h in hs for p in h[0] + h[1])
        rest = [p for p in pads_of.get(n, []) if p not in named and p not in served]
        if rest:
            anchor = min(sorted(named), key=lambda q: min(math.hypot(b["pads"][q]["x"] - b["pads"][x]["x"], b["pads"][q]["y"] - b["pads"][x]["y"]) for x in rest))
            last[n] = [pin(anchor)] + [pin(p) for p in rest]
    if last:
        levels.append(last)
    row["hops"] = {names[n]: len(h) for n, h in hops.items()}
    cur = a.pre
    if a.pre and s3_board != bp:
        # SOURCE (FORMAT §2): a routes file S3 reads on a board copy carries that copy's own hash (so `pcbr detail`
        # does not warn); every routes file read on board.pcbr (S4, eval, check, judge) carries board.pcbr's hash
        cur = os.path.join(od, "pre_s3.routes")
        shutil.copy(pre_s3_src if "lanes" in row else a.pre, cur)
        set_source(cur, pcbr_io.fnv1a64_file(s3_board))
        row["s3_board_hash"] = pcbr_io.fnv1a64_file(s3_board)
    open_nets = set()
    row["levels"] = []
    t = time.time()
    for li, lv in enumerate(levels):
        lv = {n: sorted(set(ps)) for n, ps in lv.items() if n not in open_nets}
        lv = {n: ps for n, ps in lv.items() if len(ps) >= 2}
        if not lv:
            continue
        of = os.path.join(od, "only_%d.txt" % (li + 1))
        with open(of, "w", encoding="ascii", newline="\n") as f:
            for n in sorted(lv):
                f.write("ONLY %d %s\n" % (n, " ".join(str(p) for p in lv[n])))
        out = os.path.join(od, "s3_%d.routes" % (li + 1))
        cmd = [a.pcbr, "detail", s3_board, out, "--threads", str(a.threads), "--time-limit", str(a.s3_time)]
        if cur:
            cmd += ["--pre", cur]
        rc, res, dt = run(cmd, os.path.join(od, "s3_%d.log" % (li + 1)), env=dict(env, PCBR_ONLY=of), timeout=int(a.s3_time * 10 + 300))
        if not os.path.exists(out):
            raise RuntimeError("pcbr detail level %d failed rc=%s %s" % (li + 1, rc, res))
        r = pcbr_io.read_routes(out)
        op = set(n for n, _ in r["open"] if n in lv)
        open_nets |= op
        row["levels"].append({"level": li + 1, "nets": len(lv), "open": sorted(names[n] for n in op), "rc": rc, "result": res,
                              "s": dt, "backstop": r["stats"].get("backstop")})
        cur = out
    row["times_s"]["s3"] = round(time.time() - t, 2)
    raw = os.path.join(od, "members_raw.routes")
    shutil.copy(cur, raw)
    set_source(raw, b["hash"])
    row["members_open"] = sorted(names[n] for n in open_nets)
    # An open member is not one of the routed members: S3's partial copper of it is dropped (its escapes, flag F,
    # stay), and it leaves the groups file S4 reads (tune_groups_s4.txt), so it neither sets T nor is tuned. The
    # read-out (eval, GROUPSTAGE, judge) keeps the full groups file: the open member fails its group there.
    mr = os.path.join(od, "members.routes")
    rr = pcbr_io.read_routes(raw)
    if rr.get("arcs"):
        raise RuntimeError("S3 output with ARC records: dropping tracks would shift their indices")
    keep_t = [x for x in rr["tracks"] if not (x["net"] in open_nets and "F" not in x["flags"])]
    keep_v = [x for x in rr["vias"] if not (x["net"] in open_nets and "F" not in x["flags"])]
    row["open_copper_dropped"] = {"tracks": len(rr["tracks"]) - len(keep_t), "vias": len(rr["vias"]) - len(keep_v)}
    rr["tracks"], rr["vias"] = keep_t, keep_v
    pcbr_io.write_routes(mr, rr, b["hash"])
    g4 = os.path.join(od, "tune_groups_s4.txt")
    with open(gt, encoding="ascii") as f, open(g4, "w", encoding="ascii", newline="\n") as fo:
        for ln in f:
            t2 = ln.split()
            if t2 and t2[0] in ("RULE", "GROUP"):
                at = 9 if t2[0] == "RULE" else 5
                nets = [x for x in t2[at + 1:at + 1 + int(t2[at])] if int(x) not in open_nets]
                if not nets:
                    continue
                ln = " ".join(t2[:at] + [str(len(nets))] + nets + t2[at + 1 + int(t2[at]):]) + "\n"
            elif t2 and t2[0] == "NETP" and int(t2[1]) in open_nets:
                continue
            fo.write(ln)
    return finish(od, bd, bp, b, names, gt, g4, mr, rules, groups, members, open_nets, row, env, t_all, a.pcbr, a.tune_time,
                  a.threads, a.s3_time, a.rounds, s3_board, a.pre)


def finish(od, bd, bp, b, names, gt, g4, mr, rules, groups, members, open_nets, row, env, t_all, pcbr, tune_time, threads,
           s3_time, rounds_arg, s3_board, pre, keep_trim=False):
    """Steps 3-6 on the routed members' copper `mr` (members.routes), after S3 (main) or on a stored round 0
    (--trim-from, --s4-from). PCBR_GROUPS_TRIM=1 first trims T (`trim`; keep_trim: `mr` is trimmed already and
    row["trim"] is its read-out); unset or 0, nothing else changes. Item 11 step 4's switches: see the module doc."""
    ms = set(members)
    trim_on = os.environ.get("PCBR_GROUPS_TRIM", "0") == "1"
    if trim_on and not (keep_trim and "trim" in row):
        t = time.time()
        row["trim"] = trim(od, bp, s3_board, pcbr, threads, env, g4, mr, pre, b, names, open_nets)
        row["times_s"]["trim"] = round(time.time() - t, 2)
    complete_on = row.get("open_policy", "drop") == "complete"
    step4_on = complete_on or os.environ.get("PCBR_RESERVE_ORDER", "deficit") == "group"
    split, frz = None, ms
    if step4_on:
        row["step4"] = step4_files(od, g4, groups, open_nets, s3_board, pre, names, complete_on)
        if complete_on:
            frz = set(row["step4"]["complete_nets"])
            split = (os.path.join(od, row["step4"]["g4c"]), os.path.join(od, row["step4"]["g4o"]), frz)
    # 3. M6-2 trigger reading on the routed members' copper (before S4)
    rc, res, dt = run([pcbr, "tune", "room", bp, mr, g4, "--report", os.path.join(od, "room.txt")], os.path.join(od, "room.log"), env=env)
    row["room_result"], row["times_s"]["room"] = res, dt
    # 4. S4 on board.pcbr
    tr = os.path.join(od, "tuned.routes")
    rc, res, dt, s4i = s4_tune(pcbr, bp, mr, g4, tr, os.path.join(od, "tune_report.txt"), tune_time, os.path.join(od, "tune.log"), env,
                               b["hash"], split=split)
    row["tune_result"], row["times_s"]["tune"] = res, dt
    if s4i is not None:
        row["step4"]["s4"] = s4i
    if not os.path.exists(tr):
        raise RuntimeError("pcbr tune tune failed rc=%s %s" % (rc, res))
    # 5. freeze (--open-policy complete: the complete groups' members only)
    tz = pcbr_io.read_routes(tr)
    for x in tz["tracks"] + tz["vias"]:
        if x["net"] in frz and "F" not in x["flags"]:
            x["flags"] = "F" + x["flags"]
    pcbr_io.write_routes(os.path.join(od, "frozen.routes"), tz, b["hash"])
    m0 = pcbr_io.read_routes(mr)
    row["member_vias_before_s4"] = sum(1 for v in m0["vias"] if v["net"] in ms)
    row["member_vias_after_s4"] = sum(1 for v in tz["vias"] if v["net"] in ms)
    # 6. eval before / after S4, GROUPSTAGE lines
    # verdicts on the full groups file (an open member fails its rules); T on the routed members (tune_groups_s4.txt)
    for tag, rp in (("members", mr), ("tuned", tr)):
        run([pcbr, "tune", "eval", bp, rp, gt, "--report", os.path.join(od, "eval_%s.txt" % tag)], os.path.join(od, "eval_%s.log" % tag), env=env)
        run([pcbr, "tune", "eval", bp, rp, g4, "--report", os.path.join(od, "eval_%s_s4.txt" % tag)], os.path.join(od, "eval_%s_s4.log" % tag), env=env)
    _, v0 = q_lines(os.path.join(od, "eval_members.txt"))
    _, v1 = q_lines(os.path.join(od, "eval_tuned.txt"))
    q0, _ = q_lines(os.path.join(od, "eval_members_s4.txt"))
    q1, _ = q_lines(os.path.join(od, "eval_tuned_s4.txt"))
    tl = tune_lines(os.path.join(od, "tune_report.txt"))
    room = room_lines(os.path.join(od, "room.txt"))
    row["groups"], gs = [], []
    for g in groups:
        gn = set(g["nets"])
        grules = [r for r in rules if gn & set(r["nets"])]
        srules = [r for r in grules if r["fam"] == "S"] or grules
        T0 = max([q0.get((r["fam"], r["k"]), {}).get(n, 0.0) for r in srules for n in r["nets"] if n in gn] + [0.0])
        T1 = max([q1.get((r["fam"], r["k"]), {}).get(n, 0.0) for r in srules for n in r["nets"] if n in gn] + [0.0])
        keys = sorted(set((r["fam"], r["k"]) for r in grules))
        bad0 = sum(v0.get(k, 0) for k in keys)
        bad1 = sum(v1.get(k, 0) for k in keys)
        opn = sorted(names[n] for n in gn if n in open_nets)
        short = {names[n]: round(tl[n]["short_mm"], 3) for n in sorted(gn) if n in tl and tl[n]["short_mm"] > 0}
        no_room = sorted(names[n] for n in gn if n in tl and tl[n]["short_mm"] > 0 and "no_room" in tl[n]["status"])
        added = sum(tl[n]["after"] - tl[n]["before"] for n in gn if n in tl) * 1e-6
        rec = {"group": g["id"], "kind": g["kind"], "members": len(gn), "routed": len(gn) - len(opn), "open": opn,
               "T_routed_mm": round(T0 * 1e-6, 3), "T_tuned_mm": round(T1 * 1e-6, 3), "bad_before": bad0, "bad_after": bad1,
               "clean": bad1 == 0 and not opn, "short_mm": short, "short_no_room": no_room, "added_mm": round(added, 3),
               "status": {names[n]: tl[n]["status"] for n in sorted(gn) if n in tl},
               "room": {names[n]: room[n] for n in sorted(gn) if n in room}}
        row["groups"].append(rec)
        gs.append("GROUPSTAGE %s %s members=%d routed=%d open=%d T_routed_mm=%.3f T_tuned_mm=%.3f bad_before=%d bad_after=%d clean=%d short=%s" % (
            os.path.basename(bd), g["id"], len(gn), rec["routed"], len(opn), T0 * 1e-6, T1 * 1e-6, bad0, bad1, int(rec["clean"]),
            ",".join("%s:%.2f" % (k, v) for k, v in short.items()) or "-"))
        if trim_on:
            tg = row["trim"]["groups"].get(g["id"], {})
            rec["T_untrim_mm"] = tg.get("T_before_mm")
            gs[-1] += " T_untrim_mm=%s T_trim_mm=%.3f trim_tried=%d trim_kept=%d" % (
                "%.3f" % tg["T_before_mm"] if tg.get("T_before_mm") is not None else "-", T0 * 1e-6, tg.get("tried", 0), tg.get("kept", 0))
        if step4_on:
            s4r = row["step4"]
            rec["complete"] = not opn
            rec["gopen"] = s4r["gopen"].get(g["id"], 0)
            rec["tfloor_mm"] = s4r.get("tfloor_mm", {}).get(g["id"])
            gs[-1] += " complete=%d gopen=%d tfloor_mm=%s" % (int(rec["complete"]), rec["gopen"],
                                                              "%.3f" % rec["tfloor_mm"] if rec["tfloor_mm"] is not None else "-")
    # the M6-2 trigger (§2): >= 1 net short with no_room, where cap2 >= need (want) and member copper owns sites
    trig = []
    for g in row["groups"]:
        for nm in g["short_no_room"]:
            rr = g["room"].get(nm)
            trig.append({"net": nm, "short_mm": g["short_mm"].get(nm), "room": rr,
                         "cap2_ge_need": bool(rr and rr["cap2_mm2"] >= rr["want_mm2"]), "member_owners": bool(rr and rr["members"])})
    row["trigger_nets"] = trig
    row["trigger_fires"] = any(x["cap2_ge_need"] and x["member_owners"] for x in trig)
    row["times_s"]["total"] = round(time.time() - t_all, 2)
    with open(os.path.join(od, "groupstage.txt"), "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(gs) + "\n")
    with open(os.path.join(od, "groups_first.json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    for ln in gs:
        print(ln)
    print("SUMMARY members=%d open=%d levels=%s tune=[%s] vias=%d/%d trigger=%d times=%s" % (
        len(members), len(open_nets), [(x["level"], x["nets"], len(x["open"]), x["s"]) for x in row["levels"]], row["tune_result"],
        row["member_vias_before_s4"], row["member_vias_after_s4"], int(row["trigger_fires"]), row["times_s"]))
    nr = rounds_arg if rounds_arg is not None else int(os.environ.get("PCBR_GROUPS_ROUNDS", "0") or 0)
    if nr > 0:
        rounds(od, nr, pcbr, threads, s3_time, tune_time)
    return 0


# ------------------------------------------------------------------------------------- item 11 step 4: room by group

def filter_groups_file(src, dst, keep, extra=()):
    """A copy of a groups file with only the nets in `keep` on its RULE / GROUP / NETP lines (a RULE or GROUP left
    with no net goes), as main writes tune_groups_s4.txt; GOPEN / TFLOOR lines are not copied; `extra` lines go
    before END."""
    with open(src, encoding="ascii") as f, open(dst, "w", encoding="ascii", newline="\n") as fo:
        for ln in f:
            t2 = ln.split()
            if t2 and t2[0] in ("RULE", "GROUP"):
                at = 9 if t2[0] == "RULE" else 5
                nets = [x for x in t2[at + 1:at + 1 + int(t2[at])] if int(x) in keep]
                if not nets:
                    continue
                ln = " ".join(t2[:at] + [str(len(nets))] + nets + t2[at + 1 + int(t2[at]):]) + "\n"
            elif t2 and t2[0] == "NETP" and int(t2[1]) not in keep:
                continue
            elif t2 and t2[0] in ("GOPEN", "TFLOOR"):
                continue
            elif t2 and t2[0] == "END":
                for e in extra:
                    fo.write(e + "\n")
            fo.write(ln)


def add_extras(path, extra):
    """`path` with its GOPEN / TFLOOR lines replaced by `extra`, before END."""
    lines = open(path, encoding="ascii").read().split("\n")
    lines = [ln for ln in lines if not ln.startswith(("GOPEN ", "TFLOOR "))]
    at = next(i for i, ln in enumerate(lines) if ln.strip() == "END")
    lines[at:at] = list(extra)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines))


def has_rules(path):
    return any(ln.startswith("RULE ") for ln in open(path, encoding="ascii"))


def committed(od, s3b, pre, nets):
    """A member's committed length (ITEM11_B.md 0.1, B2), as trim's floor F: its escape copper (`--pre` tracks of its
    net) plus the octile distance between its two S3 pins (its slots), obstacles ignored. Only for members with one
    round-0 S3 call of exactly two pins (only_<k>.txt). {net: nm}."""
    sb = pcbr_io.read_board(s3b)
    pins = {}
    k = 1
    while os.path.exists(os.path.join(od, "only_%d.txt" % k)):
        for ln in open(os.path.join(od, "only_%d.txt" % k), encoding="ascii"):
            t = ln.split()
            if t and t[0] == "ONLY":
                pins.setdefault(int(t[1]), []).append(sorted(set(int(x) for x in t[2:])))
        k += 1
    esc = {}
    if pre:
        for x in pcbr_io.read_routes(pre)["tracks"]:
            esc[x["net"]] = esc.get(x["net"], 0.0) + math.hypot(x["b"][0] - x["a"][0], x["b"][1] - x["a"][1])
    out = {}
    for n in nets:
        v = pins.get(n)
        if v and len(v) == 1 and len(v[0]) == 2:
            p, q = sb["pads"][v[0][0]], sb["pads"][v[0][1]]
            out[n] = esc.get(n, 0.0) + octile((p["x"], p["y"]), (q["x"], q["y"]))
    return out


def step4_files(od, g4, groups, open_nets, s3b, pre, names, complete_on):
    """Item 11 step 4's groups-file lines (only under its switches): `GOPEN <gi> <n>` per group with n open members
    (ITEM11_B.md A2) into tune_groups_s4.txt; under --open-policy complete also `TFLOOR <gi> <nm>` (the largest committed
    length of an open member, for a group with routed members) and the two S4 files: tune_groups_s4c.txt (complete
    groups) and tune_groups_s4o.txt (the routed members of the groups with open members, with the TFLOOR lines)."""
    gopen = {g["gi"]: sum(1 for n in g["nets"] if n in open_nets) for g in groups if any(n in open_nets for n in g["nets"])}
    cn = sorted(set(n for g in groups if g["gi"] not in gopen for n in g["nets"]))
    out = {"gopen": {g["id"]: gopen[g["gi"]] for g in groups if g["gi"] in gopen},
           "complete_groups": [g["id"] for g in groups if g["gi"] not in gopen], "complete_nets": cn}
    extra = ["GOPEN %d %d" % (gi, n) for gi, n in sorted(gopen.items())]
    if complete_on:
        on = sorted(set(n for g in groups if g["gi"] in gopen for n in g["nets"]) - set(open_nets))
        com = committed(od, s3b, pre, sorted(open_nets))
        tf = {}
        for g in groups:
            v = [com[n] for n in g["nets"] if n in com]
            if g["gi"] in gopen and v and any(n not in open_nets for n in g["nets"]):
                tf[g["gi"]] = int(round(max(v)))
        tfl = ["TFLOOR %d %d" % (gi, v) for gi, v in sorted(tf.items())]
        out["tfloor_mm"] = {g["id"]: round(tf[g["gi"]] * 1e-6, 3) for g in groups if g["gi"] in tf}
        out["committed_mm"] = {names[n]: round(v * 1e-6, 3) for n, v in sorted(com.items())}
        out["open_without_committed"] = sorted(names[n] for n in open_nets if n not in com)
        out["g4c"], out["g4o"] = "tune_groups_s4c.txt", "tune_groups_s4o.txt"
        filter_groups_file(g4, os.path.join(od, out["g4c"]), set(cn))
        filter_groups_file(g4, os.path.join(od, out["g4o"]), set(on), extra + tfl)
        extra += tfl
    add_extras(g4, extra)
    return out


def copper_of(rp, nets):
    r = pcbr_io.read_routes(rp)
    return (sorted((x["net"], x["layer"], x["width"], x["flags"], x["a"], x["b"]) for x in r["tracks"] if x["net"] in nets),
            sorted(tuple(sorted((k, str(v)) for k, v in x.items())) for x in r["vias"] if x["net"] in nets))


def s4_tune(pcbr, bp, mr, g4, tr, rep, tune_time, log, env, bhash, split=None, reserve=None):
    """S4, `pcbr tune tune`. split None: one call on `g4`, exactly as before. split = (g4c, g4o, complete nets)
    (--open-policy complete; ITEM11_B.md B2): the complete groups first, then the groups with open members on the first
    call's output (their copper is fixed there: the second call's groups file does not hold them; checked as
    complete_copper_unchanged); the report is the two reports in turn (tune_report_c / _o keep each). `reserve`: the
    kept bands file, passed to each call. Returns (rc, RESULT, seconds, info or None)."""
    if split is None:
        cmd = [pcbr, "tune", "tune", bp, mr, g4, tr, "--report", rep, "--time-limit", str(tune_time)]
        if reserve:
            cmd += ["--reserve", reserve]
        rc, res, dt = run(cmd, log, env=env)
        return rc, res, dt, None
    g4c, g4o, cn = split
    stem, lstem, tstem = os.path.splitext(rep)[0], os.path.splitext(log)[0], os.path.splitext(tr)[0]
    t0 = time.time()
    cur, parts, results, rc, info = mr, [], [], 0, {}
    for tag, gp in (("c", g4c), ("o", g4o)):
        if not has_rules(gp):
            info["call_" + tag] = False
            continue
        info["call_" + tag] = True
        out = "%s_%s.routes" % (tstem, tag)
        cmd = [pcbr, "tune", "tune", bp, cur, gp, out, "--report", "%s_%s.txt" % (stem, tag), "--time-limit", str(tune_time)]
        if reserve:
            cmd += ["--reserve", reserve]
        rc, res, _ = run(cmd, "%s_%s.log" % (lstem, tag), env=env)
        results.append(res)
        if not os.path.exists(out):
            return rc, " | ".join(results), round(time.time() - t0, 2), info
        parts.append("%s_%s.txt" % (stem, tag))
        if tag == "o" and cur != mr:
            info["complete_copper_unchanged"] = copper_of(cur, cn) == copper_of(out, cn)
        cur = out
    if cur == mr:
        r0 = pcbr_io.read_routes(mr)
        pcbr_io.write_routes(tr, r0, bhash)
    else:
        shutil.copy(cur, tr)
    with open(rep, "wb") as f:
        for p in parts:
            f.write(open(p, "rb").read())
    return rc, " | ".join(results), round(time.time() - t0, 2), info


# ------------------------------------------------------------------------------------------ item 11 step 2: lanes

LANE_D_PITCHES = 4  # lane length D = max(4 lattice pitches, the class's smallest via pad + clearance) (CONSTANTS.md)
SIDE_DIR = {"N": (0, -1), "S": (0, 1), "E": (1, 0), "W": (-1, 0)}  # board frame, y down (escape.rs SLOT sides)


def lanes(od, bp, s3b, pcbr, env, gt, pre, pre_routes, slots, member_balls, b):
    """PCBR_GROUPS_LANES=1 (item 11 step 2; ITEM11_A.md design B1): a reserved straight exit lane for every slot on
    an array side that carries a member slot, before S3 negotiates.
    - Per slot: direction = its side's outward normal (SLOT side N/E/S/W); width = the escape track's width at the slot;
      length D = max(LANE_D_PITCHES lattice pitches, the net class's smallest VIARULE (dia + clr)), times
      PCBR_GROUPS_LANES_DMULT (default 1; the decision's "double D once" arm is 2).
    - Requests go members first (side by side, in slot order), then the other slots; `pcbr tune lanes` on
      board_s3.pcbr with the escapes fixed gives each the longest legal prefix in lattice-pitch steps (full, short,
      none), an accepted lane loaded before the next.
    - A member's lane becomes flag-F copper after its escape (pre_lanes.routes) and its S3 pin moves to the lane end
      (board_s3.pcbr rewritten by slot_board); another net's lane, grown by its clearance on the two long sides,
      becomes a `KEEPOUT T` on its layer in board_s3.pcbr only (no copper).
    Returns (read-out, path of the pre routes with the member lanes)."""
    sb = pcbr_io.read_board(s3b)
    pitch = lattice_pitch(sb)
    mult = float(os.environ.get("PCBR_GROUPS_LANES_DMULT", "1") or 1)
    end_tr = {}
    for t in pre_routes["tracks"]:
        for p in (t["a"], t["b"]):
            end_tr.setdefault((t["net"], t["layer"], p[0], p[1]), t)
    vmin = {}
    for v in b["viarules"]:
        vmin[v["cls"]] = min(vmin.get(v["cls"], 1 << 62), v["dia"] + v["clr"])
    sides = {}
    for pid, s in slots.items():
        if s.get("side") in SIDE_DIR:
            sides.setdefault((s["fid"], s["side"]), []).append(pid)
    msides = [k for k in sorted(sides) if any(p in member_balls for p in sides[k])]
    order = [p for k in msides for p in sorted((p for p in sides[k] if p in member_balls), key=lambda p: (slots[p]["order"], p))]
    order += [p for k in msides for p in sorted((p for p in sides[k] if p not in member_balls), key=lambda p: (slots[p]["order"], p))]
    req, info = [], {}
    for pid in order:
        s = slots[pid]
        t = end_tr.get((s["net"], s["layer"], s["x"], s["y"]))
        if t is None:
            info[pid] = {"kind": "no escape track"}
            continue
        cls = b["nets"][s["net"]]["cls"]
        D = int(round(max(LANE_D_PITCHES * pitch, vmin.get(cls, 0)) * mult))
        dx, dy = SIDE_DIR[s["side"]]
        req.append("LANEQ %d %d %d %d %d %d %d %d %d" % (pid, s["net"], s["layer"], s["x"], s["y"], dx, dy, t["width"], D))
        info[pid] = {"D": D, "width": t["width"], "pid": t["pid"]}
    rq = os.path.join(od, "lanes_req.txt")
    with open(rq, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(req) + "\n")
    rep = os.path.join(od, "lanes.txt")
    rc, res, dt = run([pcbr, "tune", "lanes", s3b, pre, gt, rq, "--report", rep], os.path.join(od, "lanes.log"), env=env)
    if not os.path.exists(rep):
        raise RuntimeError("pcbr tune lanes failed rc=%s %s" % (rc, res))
    lane = {}
    for ln in open(rep, encoding="ascii", errors="replace"):
        t = ln.split()
        if t and t[0] == "LANE" and len(t) >= 10:
            lane[int(t[1])] = {"layer": int(t[3]), "a": (int(t[4]), int(t[5])), "b": (int(t[6]), int(t[7])), "width": int(t[8]), "kind": t[9]}
    pr = dict(pre_routes)
    pr["tracks"] = list(pre_routes["tracks"])
    smod = {p: dict(s) for p, s in slots.items()}
    kouts = []
    cnt = {"member": {"full": 0, "short": 0, "none": 0}, "other": {"full": 0, "short": 0, "none": 0}}
    per = {}
    for pid in order:
        L = lane.get(pid)
        if L is None:
            continue
        s = slots[pid]
        who = "member" if pid in member_balls else "other"
        cnt[who][L["kind"]] = cnt[who].get(L["kind"], 0) + 1
        ln_ = math.hypot(L["b"][0] - L["a"][0], L["b"][1] - L["a"][1])
        if who == "member":
            per[b["nets"][s["net"]]["name"] + "@%d" % pid] = {"kind": L["kind"], "len_mm": round(ln_ * 1e-6, 3), "D_mm": round(info[pid]["D"] * 1e-6, 3)}
        if L["kind"] == "none" or ln_ <= 0:
            continue
        if who == "member":
            pr["tracks"].append({"net": s["net"], "layer": L["layer"], "pid": info[pid]["pid"], "width": L["width"], "flags": "F",
                                 "a": L["a"], "b": L["b"]})
            smod[pid]["x"], smod[pid]["y"] = L["b"]
        else:
            cls = b["nets"][s["net"]]["cls"]
            clr = min([v["clr"] for v in b["viarules"] if v["cls"] == cls] or [0])
            h = L["width"] / 2.0 + clr
            ux, uy = (L["b"][0] - L["a"][0]) / ln_, (L["b"][1] - L["a"][1]) / ln_
            nx, ny = -uy * h, ux * h
            a_, b_ = L["a"], L["b"]
            kouts.append((L["layer"], [(int(round(a_[0] + nx)), int(round(a_[1] + ny))), (int(round(b_[0] + nx)), int(round(b_[1] + ny))),
                                       (int(round(b_[0] - nx)), int(round(b_[1] - ny))), (int(round(a_[0] - nx)), int(round(a_[1] - ny)))]))
    pl = os.path.join(od, "pre_lanes.routes")
    pcbr_io.write_routes(pl, pr, b["hash"])
    _, misses = slot_board(bp, s3b, len(b["pads"]), smod, member_balls, pcbr_io.read_routes(pl))
    if kouts:
        board_with_keepouts(s3b, s3b, kouts, flags="T")
    return ({"pitch_nm": pitch, "dmult": mult, "requests": len(req), "result": res, "s": dt, "counts": cnt, "keepouts": len(kouts),
             "member_lanes": per, "slot_misses_after": misses, "sides_with_members": len(msides)}, pl)


# ------------------------------------------------------------------------------------------- item 11 step 1: T-trim

TRIM_TIME_S = 30.0  # S3 limit of one setter's reroute (ITEM11_A.md, design A2)


def octile(p, q):
    dx, dy = abs(p[0] - q[0]), abs(p[1] - q[1])
    return max(dx, dy) + (math.sqrt(2.0) - 1.0) * min(dx, dy)


def trim(od, bp, s3b, pcbr, threads, env, g4, mr, pre, b, names, open_nets):
    """PCBR_GROUPS_TRIM=1 (item 11 step 1; ITEM11_A.md design A2, ITEM11_DECISION.md): lower T before S4 pays for it.
    Per group with an S rule, on the routed members (tune_groups_s4.txt; open members are out):
    - L = the member's length by `pcbr tune eval` (its S rules, as T is read); two-pad members = routed members with one
      round-0 S3 call of exactly two pins (only_<k>.txt);
    - floor F = the member's escape copper (`--pre` tracks of its net) plus the octile distance between its two S3 pins
      (its slots); stop level C = max(largest F, median L), both over the group's two-pad members (median L over all
      routed members if it has none);
    - loop: k = the longest member. Stop if at most ceil(n/4) trims are kept already, if L_k <= C, or if k is not a
      two-pad member. Remove k's copper that is not flag F, route k alone (PCBR_ONLY with its round-0 pins, everything
      else in `--pre`, fixed, TRIM_TIME_S), and keep the new route only if k is complete and at least two lattice
      pitches shorter; otherwise k keeps its old copper and the group stops. C only stops the loop; it fails nobody.
    Rewrites `mr` (the untrimmed copy stays in members_untrim.routes). Returns the read-out: per group T before and
    after, C, largest floor, largest pad distance (octile between the member's two balls), tried, kept, steps."""
    rules, groups = read_groups(g4)
    sb = pcbr_io.read_board(s3b)
    pitch = lattice_pitch(sb)
    pins = {}
    k = 1
    while os.path.exists(os.path.join(od, "only_%d.txt" % k)):
        for ln in open(os.path.join(od, "only_%d.txt" % k), encoding="ascii"):
            t = ln.split()
            if t and t[0] == "ONLY":
                pins.setdefault(int(t[1]), []).append(sorted(set(int(x) for x in t[2:])))
        k += 1
    two = {n: v[0] for n, v in pins.items() if len(v) == 1 and len(v[0]) == 2 and n not in open_nets}
    esc, ball_at = {}, {}
    if pre:
        for x in pcbr_io.read_routes(pre)["tracks"]:
            esc[x["net"]] = esc.get(x["net"], 0.0) + math.hypot(x["b"][0] - x["a"][0], x["b"][1] - x["a"][1])
        slots, _, _ = escape_records(pre)
        for pid, s in slots.items():
            ball_at[(s["net"], s["layer"], s["x"], s["y"])] = pid

    def xy(pid):
        return (sb["pads"][pid]["x"], sb["pads"][pid]["y"])

    def ball_xy(pid):
        if pid < len(b["pads"]):
            return (b["pads"][pid]["x"], b["pads"][pid]["y"])
        p = sb["pads"][pid]
        q = next((ball_at[(p["net"], l, p["x"], p["y"])] for l in p["layers"] if (p["net"], l, p["x"], p["y"]) in ball_at), None)
        return (b["pads"][q]["x"], b["pads"][q]["y"]) if q is not None else (p["x"], p["y"])
    F = {n: esc.get(n, 0.0) + octile(xy(ps[0]), xy(ps[1])) for n, ps in two.items()}
    D = {n: octile(ball_xy(ps[0]), ball_xy(ps[1])) for n, ps in two.items()}
    cur = os.path.join(od, "members_untrim.routes")
    shutil.copy(mr, cur)

    def lengths(rp, tag):
        rep = os.path.join(od, "trim_eval_%s.txt" % tag)
        run([pcbr, "tune", "eval", bp, rp, g4, "--report", rep], os.path.join(od, "trim_eval_%s.log" % tag), env=env)
        return q_lines(rep)[0]

    def L_of(q, srules, gn):
        L = {}
        for r in srules:
            for n in r["nets"]:
                v = q.get((r["fam"], r["k"]), {}).get(n)
                if n in gn and v is not None:
                    L[n] = max(L.get(n, 0.0), v)
        return L
    q = lengths(cur, "0")
    out = {"pitch_nm": pitch, "reroute_s": TRIM_TIME_S, "two_pad_members": len(two), "groups": {}}
    step = 0
    for g in groups:
        gn = set(g["nets"]) - open_nets
        srules = [r for r in rules if r["fam"] == "S" and gn & set(r["nets"])]
        L = L_of(q, srules, gn)
        if not srules or not L:
            continue
        tp = [n for n in L if n in two]
        lmed = sorted(L[n] for n in (tp or list(L)))
        med = (lmed[(len(lmed) - 1) // 2] + lmed[len(lmed) // 2]) / 2.0
        C = max(max([F[n] for n in tp] or [0.0]), med)
        rec = {"T_before_mm": round(max(L.values()) * 1e-6, 3), "C_mm": round(C * 1e-6, 3), "C_nm": C,
               "largest_floor_mm": round(max([F[n] for n in tp] or [0.0]) * 1e-6, 3),
               "largest_pad_dist_mm": round(max([D[n] for n in tp] or [0.0]) * 1e-6, 3), "median_L_mm": round(med * 1e-6, 3),
               "two_pad": len(tp), "routed": len(L), "max_kept": int(math.ceil(len(L) / 4.0)), "tried": 0, "kept": 0, "steps": [],
               "floor_mm": {names[n]: round(F[n] * 1e-6, 3) for n in sorted(tp)}}
        while True:
            kk = max(L, key=lambda n: (L[n], -n))
            if rec["kept"] >= rec["max_kept"]:
                rec["stop"] = "max kept"
                break
            if L[kk] <= C:
                rec["stop"] = "setter at or below C"
                break
            if kk not in two:
                rec["stop"] = "setter %s is not a two-pad member" % names[kk]
                break
            step += 1
            rec["tried"] += 1
            cr = pcbr_io.read_routes(cur)
            pk = dict(cr)
            pk["tracks"] = [x for x in cr["tracks"] if not (x["net"] == kk and "F" not in x["flags"])]
            pk["vias"] = [x for x in cr["vias"] if not (x["net"] == kk and "F" not in x["flags"])]
            v_old = sum(1 for x in cr["vias"] if x["net"] == kk and "F" not in x["flags"])
            pre_k = os.path.join(od, "trim_pre_%d.routes" % step)
            pcbr_io.write_routes(pre_k, pk, pcbr_io.fnv1a64_file(s3b))  # S3 reads it on board_s3.pcbr
            of = os.path.join(od, "trim_only_%d.txt" % step)
            with open(of, "w", encoding="ascii", newline="\n") as f:
                f.write("ONLY %d %s\n" % (kk, " ".join(str(p) for p in two[kk])))
            o = os.path.join(od, "trim_s3_%d.routes" % step)
            rc, res, dt = run([pcbr, "detail", s3b, o, "--threads", str(threads), "--time-limit", str(TRIM_TIME_S), "--pre", pre_k],
                              os.path.join(od, "trim_s3_%d.log" % step), env=dict(env, PCBR_ONLY=of), timeout=int(TRIM_TIME_S * 10 + 300))
            new, v_new, opened = None, None, True
            if os.path.exists(o):
                rr = pcbr_io.read_routes(o)
                opened = any(n == kk for n, _ in rr["open"])
                if not opened:
                    nf = os.path.join(od, "trim_m_%d.routes" % step)
                    pcbr_io.write_routes(nf, rr, b["hash"])
                    q2 = lengths(nf, str(step))
                    L2 = L_of(q2, srules, gn)
                    new = L2.get(kk)
                    v_new = sum(1 for x in rr["vias"] if x["net"] == kk and "F" not in x["flags"])
            keep = (not opened) and new is not None and new <= L[kk] - 2 * pitch
            rec["steps"].append({"net": names[kk], "L_mm": round(L[kk] * 1e-6, 3), "new_mm": round(new * 1e-6, 3) if new is not None else None,
                                 "open": opened, "kept": keep, "vias_old": v_old, "vias_new": v_new, "s": dt, "rc": rc})
            if not keep:
                rec["stop"] = "reroute open" if opened else "reroute not 2 pitches shorter"
                break
            cur, q, L = nf, q2, L2
            rec["kept"] += 1
        rec["T_after_mm"] = round(max(L.values()) * 1e-6, 3)
        out["groups"][g["id"]] = rec
    if cur != os.path.join(od, "members_untrim.routes"):
        shutil.copy(cur, mr)
    out["groups_tried"] = sum(1 for r in out["groups"].values() if r["tried"])
    out["groups_T_fell"] = sum(1 for r in out["groups"].values() if r["kept"])
    return out


def trim_from(argv):
    """`groups_first.py --trim-from <round0_dir> <out_dir> [--pcbr ...] [--threads N] [--tune-time S] [--s3-time S]`:
    steps 3-6 (with `trim` first under PCBR_GROUPS_TRIM=1) on a finished round 0's stored S3 copper, into a new
    directory; the round-0 directory is only read. With the switch unset this reproduces the round 0's stage files."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--trim-from", dest="src", required=True)
    ap.add_argument("out_dir")
    ap.add_argument("--pcbr", default=None)
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--tune-time", type=float, default=300.0)
    ap.add_argument("--s3-time", type=float, default=None)
    ap.add_argument("--rounds", type=int, default=None)
    a = ap.parse_args(argv[1:])
    src, od = os.path.abspath(a.src), os.path.abspath(a.out_dir)
    if os.path.normcase(src) == os.path.normcase(od):
        raise SystemExit("--trim-from: the out dir must differ from the round-0 dir")
    os.makedirs(od, exist_ok=True)
    keep = ("board_s3.pcbr", "pre_s3.routes", "members_raw.routes", "members.routes", "tune_groups.txt", "tune_groups_s4.txt",
            "tune_prep.json", "s3_opens.json")
    for fn in os.listdir(src):
        if fn in keep or re.match(r"^(only_\d+\.txt|s3_\d+\.(routes|log))$", fn):
            shutil.copy(os.path.join(src, fn), os.path.join(od, fn))
    row = json.load(open(os.path.join(src, "groups_first.json"), encoding="utf-8"))
    for k in ("groups", "trigger_nets", "trigger_fires", "room_result", "tune_result", "trim"):
        row.pop(k, None)
    row["trim_from"] = src
    pcbr = os.path.abspath(a.pcbr) if a.pcbr else row["pcbr"]
    row["pcbr"] = pcbr
    threads = a.threads if a.threads is not None else row.get("threads", 4)
    s3_time = a.s3_time if a.s3_time is not None else row.get("s3_time", 120.0)
    bd = row["board_dir"]
    bp = os.path.join(bd, "board.pcbr")
    b = pcbr_io.read_board(bp)
    names = [n["name"] for n in b["nets"]]
    nid = {n: i for i, n in enumerate(names)}
    gt, g4 = os.path.join(od, "tune_groups.txt"), os.path.join(od, "tune_groups_s4.txt")
    rules, groups = read_groups(gt)
    members = sorted(set(n for r in rules for n in r["nets"]))
    open_nets = set(nid[n] for n in row.get("members_open", []))
    s3_board = os.path.join(od, "board_s3.pcbr") if row.get("pre") else bp
    env = {k: v for k, v in os.environ.items() if k not in ("PCBR_HUMAN_REF", "PCBR_ONLY", "PCBR_TUNE_RESERVE", "PCBR_TUNE_PAIRS", "PCBR_TUNE_ROOM")}
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    ts = row.setdefault("times_s", {})
    for k in ("room", "tune", "total", "trim"):
        ts.pop(k, None)
    t_all = time.time() - ts.get("prep", 0.0) - ts.get("s3", 0.0)  # stage seconds = the round 0's prep + S3, then ours
    return finish(od, bd, bp, b, names, gt, g4, os.path.join(od, "members.routes"), rules, groups, members, open_nets, row, env,
                  t_all, pcbr, a.tune_time, threads, s3_time, a.rounds, s3_board, row.get("pre"))


def s4_from(argv):
    """`groups_first.py --s4-from <round0_dir> <out_dir> [--open-policy drop|complete] [--rounds N] [--pcbr ...]
    [--threads N] [--tune-time S] [--s3-time S]` (item 11 step 4): steps 3-6 (and N band rounds) on a finished round 0's
    members.routes as it stands, into a new directory; a trimmed round 0 (step 1, PCBR_GROUPS_TRIM=1) keeps its trim
    (members.routes is the trimmed copper, row["trim"] its read-out; with PCBR_GROUPS_TRIM=1 GROUPSTAGE carries the
    trim fields and the rounds' T-guard uses its C). The round-0 directory is only read. With every step-4 switch off
    and no rounds this reproduces the round 0's stage files."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--s4-from", dest="src", required=True)
    ap.add_argument("out_dir")
    ap.add_argument("--pcbr", default=None)
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--tune-time", type=float, default=300.0)
    ap.add_argument("--s3-time", type=float, default=None)
    ap.add_argument("--rounds", type=int, default=None)
    ap.add_argument("--open-policy", choices=("drop", "complete"), default="drop")
    a = ap.parse_args(argv[1:])
    src, od = os.path.abspath(a.src), os.path.abspath(a.out_dir)
    if os.path.normcase(src) == os.path.normcase(od):
        raise SystemExit("--s4-from: the out dir must differ from the round-0 dir")
    os.makedirs(od, exist_ok=True)
    keep = ("board_s3.pcbr", "pre_s3.routes", "members_raw.routes", "members.routes", "members_untrim.routes", "tune_groups.txt",
            "tune_groups_s4.txt", "tune_prep.json", "s3_opens.json")
    for fn in os.listdir(src):
        if fn in keep or re.match(r"^(only_\d+\.txt|s3_\d+\.(routes|log))$", fn):
            shutil.copy(os.path.join(src, fn), os.path.join(od, fn))
    row = json.load(open(os.path.join(src, "groups_first.json"), encoding="utf-8"))
    for k in ("groups", "trigger_nets", "trigger_fires", "room_result", "tune_result", "step4", "open_policy"):
        row.pop(k, None)
    row["s4_from"] = src
    if a.open_policy == "complete":
        row["open_policy"] = "complete"
    pcbr = os.path.abspath(a.pcbr) if a.pcbr else row["pcbr"]
    row["pcbr"] = pcbr
    threads = a.threads if a.threads is not None else row.get("threads", 4)
    s3_time = a.s3_time if a.s3_time is not None else row.get("s3_time", 120.0)
    bd = row["board_dir"]
    bp = os.path.join(bd, "board.pcbr")
    b = pcbr_io.read_board(bp)
    names = [n["name"] for n in b["nets"]]
    nid = {n: i for i, n in enumerate(names)}
    gt, g4 = os.path.join(od, "tune_groups.txt"), os.path.join(od, "tune_groups_s4.txt")
    rules, groups = read_groups(gt)
    members = sorted(set(n for r in rules for n in r["nets"]))
    open_nets = set(nid[n] for n in row.get("members_open", []))
    s3_board = os.path.join(od, "board_s3.pcbr") if row.get("pre") else bp
    env = {k: v for k, v in os.environ.items() if k not in ("PCBR_HUMAN_REF", "PCBR_ONLY", "PCBR_TUNE_RESERVE", "PCBR_TUNE_PAIRS", "PCBR_TUNE_ROOM")}
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    ts = row.setdefault("times_s", {})
    for k in ("room", "tune", "total"):
        ts.pop(k, None)
    t_all = time.time() - ts.get("prep", 0.0) - ts.get("s3", 0.0) - ts.get("trim", 0.0)
    return finish(od, bd, bp, b, names, gt, g4, os.path.join(od, "members.routes"), rules, groups, members, open_nets, row, env,
                  t_all, pcbr, a.tune_time, threads, s3_time, a.rounds, s3_board, row.get("pre"), keep_trim=True)


# ------------------------------------------------------------------------------------------------ M6-2: band rounds

def shortfall(report):
    """(nets under the hard minimum, total shortfall mm, per net mm) of a tune report's TUNE lines."""
    tl = tune_lines(report)
    per = {n: v["short_mm"] for n, v in tl.items() if v["short_mm"] > 1e-3}
    return len(per), round(sum(per.values()), 3), per


def read_bands_file(path):
    """BAND / RES / XING / KOUT lines of `pcbr tune reserve`."""
    bands, res, xing, kout = [], {}, {}, {}
    for ln in open(path, encoding="ascii", errors="replace"):
        t = ln.split()
        if not t:
            continue
        if t[0] == "BAND":
            bands.append({"net": int(t[1]), "layer": int(t[2]), "clr": int(t[3]), "line": ln.rstrip("\n")})
        elif t[0] == "RES":
            res[int(t[1])] = float(t[3].split("=")[1])
        elif t[0] == "XING":
            xing.setdefault(int(t[1]), set()).add(int(t[2]))
        elif t[0] == "KOUT":
            n = int(t[3])
            kout[int(t[1])] = (int(t[2]), [(int(t[4 + 2 * i]), int(t[5 + 2 * i])) for i in range(n)])
    return bands, res, xing, kout


def inside(pt, poly):
    x, y = pt
    c = False
    for i in range(len(poly)):
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % len(poly)]
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            c = not c
    return c


def board_with_keepouts(src, dst, kouts, flags="TV"):
    """A copy of board.pcbr with one KEEPOUT per keep-out (layer, pts) (FORMAT §1.10; default no-track, no-via),
    after the board's own KEEPOUT records."""
    lines = open(src, encoding="ascii").read().split("\n")
    ks = [i for i, ln in enumerate(lines) if ln.startswith("KEEPOUT ")]
    if ks:
        at = ks[-1] + 1
    else:
        # a board without KEEPOUT records (H21): the new ones go where FORMAT §1 puts them, before ZONE / THERMAL /
        # CU Z / END (pcbr_io.write_board record order); ids from 0
        at = next((i for i, ln in enumerate(lines) if ln.startswith(("ZONE ", "THERMAL ", "CU Z ")) or ln.strip() == "END"), None)
        if at is None:
            raise RuntimeError("%s has no KEEPOUT, ZONE, THERMAL, CU Z or END record to insert before" % src)
    add = []
    for i, (layer, pts) in enumerate(kouts):
        add.append("KEEPOUT %d %s %d 1 %d %s" % (len(ks) + i, flags, layer, len(pts), " ".join("%d %d" % p for p in pts)))
    lines[at:at] = add
    with open(dst, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines))


def lattice_pitch(b):
    """S3's lattice pitch as lattice.rs Lattice::for_board sets it (PCBR_PITCH_RULE unset): the smallest
    (width + clr) / 2 of a default profile (region-0 row) over the nets with two or more pads and the signal layers
    (role S), floored to 5 um, at least 25 um; 250 um if there is none."""
    npads = {}
    for p in b["pads"]:
        npads[p["net"]] = npads.get(p["net"], 0) + 1
    sig = [i for i, la in enumerate(b["layers"]) if la["role"] == "S"]
    p0 = None
    for net in range(1, len(b["nets"])):
        if npads.get(net, 0) < 2:
            continue
        cls = b["nets"][net]["cls"]
        for l in sig:
            row = next((r for r in b["trackrules"] if r["cls"] == cls and r["rid"] == 0 and l in r["layers"] and r["pid_opt"] >= 0), None)
            if row is not None:
                pr = b["profiles"][row["pid_opt"]]
                v = (pr["width"] + pr["clr"]) // 2
                p0 = v if p0 is None else min(p0, v)
    if not p0 or p0 <= 0:
        p0 = 250000
    return max(p0 // 5000 * 5000, 25000)


def pad_reach(pad, layer):
    """The farthest point of a pad's copper on `layer` from its centre (nm)."""
    cx, cy = pad["x"], pad["y"]
    m = 0.0
    for c in pad["cu"]:
        if c["layer"] != layer:
            continue
        s = c["shape"]
        if s[0] == "C":
            m = max(m, math.hypot(s[1] - cx, s[2] - cy) + s[3])
        elif s[0] == "K":
            m = max(m, math.hypot(s[1] - cx, s[2] - cy) + s[5], math.hypot(s[3] - cx, s[4] - cy) + s[5])
        elif s[0] == "P":
            m = max([m] + [math.hypot(x - cx, y - cy) + s[1] for x, y in s[2]])
        else:  # G r <poly>
            m = max([m] + [math.hypot(x - cx, y - cy) + s[1] for ring in s[2] for x, y in ring])
    return m


def poly_dist(pt, poly):
    """0 inside `poly`, else the distance from pt to its boundary."""
    if inside(pt, poly):
        return 0.0
    x, y = pt
    d = float("inf")
    for i in range(len(poly)):
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % len(poly)]
        vx, vy = x1 - x0, y1 - y0
        L = vx * vx + vy * vy
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((x - x0) * vx + (y - y0) * vy) / L))
        d = min(d, math.hypot(x - x0 - t * vx, y - y0 - t * vy))
    return d


def plan_pass(bands, need, xing, excluded, kout, pins_of, pin_xy, pin_lay, pin_r, reach):
    """One pass's bands and crossers (rounds steps 2-3).
    Owners are taken by decreasing deficit (RES need). An owner that crosses a kept band of an owner with a larger
    deficit moves: it becomes a crosser and its own bands are dropped. A band crossed by an owner that does not move and
    has an equal or larger deficit yields. A band crossed by an excluded net (it keeps its old copper) yields. A net
    that owns no band and crosses a kept band moves. Then a band whose keep-out comes within S3's pin access of a
    moving net's pin on its layer (`reach` = 3 lattice pitches, plus the pad's own size) yields (add_ghost is not
    built), and the plan is made again with that band out, until no band yields for a pin. Crossers = the moving nets
    that cross a kept band of the final plan (a moving owner that no longer does keeps its copper; its bands stay
    dropped).
    Returns (kept band ids, crossers, owners whose bands were dropped, bands yielded for a pin)."""
    by_owner = {}
    for bi, bd_ in enumerate(bands):
        by_owner.setdefault(bd_["net"], []).append(bi)
    order = sorted(by_owner, key=lambda n: (-need.get(n, 0.0), n))
    forced = set(bi for bi in range(len(bands)) if any(x in excluded for x in xing.get(bi, ())))
    pin_out = set()
    for _ in range(len(bands) + 1):
        yielded = forced | pin_out
        kept, moving, still = set(), set(), set()
        for o in order:
            if o not in excluded:
                hit = [bi for bi in kept if o in xing.get(bi, ())]
                if any(need.get(bands[bi]["net"], 0.0) > need.get(o, 0.0) for bi in hit):
                    moving.add(o)
                    continue
                for bi in hit:  # equal deficit: the earlier band yields
                    kept.discard(bi)
            for bi in by_owner[o]:
                if bi in yielded or any(x in still for x in xing.get(bi, ())):
                    continue
                kept.add(bi)
            still.add(o)
        for bi in kept:
            for x in xing.get(bi, ()):
                if x not in by_owner and x not in excluded:
                    moving.add(x)
        new = set()
        for bi in kept:
            lay, pts = kout.get(bi, (None, []))
            if len(pts) < 3:
                continue
            if any(lay in pin_lay.get(p, ()) and poly_dist(pin_xy[p], pts) <= reach + pin_r.get((p, lay), 0.0)
                   for x in moving for p in pins_of.get(x, ()) if p in pin_xy):
                new.add(bi)
        if not new:
            break
        pin_out |= new
    live = set(x for bi in kept for x in xing.get(bi, ()))
    crossers = set(x for x in moving if x in live)
    dropped = set(x for x in moving if x in by_owner)
    return sorted(kept), crossers, dropped, pin_out


def rounds(gd, nrounds, pcbr, threads, s3_time, tune_time):
    """PCBR_GROUPS_ROUNDS (M6-2; TUNE_ROOM_DECISION.md §2, CROSS_TUNE_ROOM_A_on_B.md 2.2, B's T-guard 2.2), from a
    finished round 0 in `gd`. Per round, on the members' copper before S4 (open members out):
    1. `pcbr tune reserve` (bands for the members under target; movable = every member track and via not flag F);
    2. crossers = XING nets that own no band, and owners whose deficit (RES need) is smaller than that of the band
       they cross (their own bands dropped); a band crossed by an owner with the larger deficit yields. Taken by
       decreasing deficit (plan_pass), so an owner's bands are dropped only if it moves (11-15 fix: the first version
       dropped the bands of an owner whose crossed band had itself been dropped);
    3. a band whose keep-out comes within S3's pin access of a crosser's pin (3 lattice pitches plus the pad's size)
       yields (`add_ghost`, the stated fallback, is not built; the first version tested the pin centre only);
    4. board_rsv.pcbr = board_s3.pcbr + one `KEEPOUT TV` per kept band's KOUT; the crossers' unfixed copper is removed
       and routed again by S3 (their round-0 levels, PCBR_ONLY), everything else in `--pre`;
    5. a crosser left open, or longer than its group's T before the round (S rules; an L rule's maximum), gets its old
       copper back and the bands it crosses yield; then 2-4 again without it (at most 6 passes);
    6. `pcbr tune tune --reserve <kept bands>` on board.pcbr;
    7. keep rule: the round is kept over the best so far only if nets under the hard minimum do not rise, the total
       shortfall falls and no more members are open; a round not kept ends the loop.
    Writes <gd>\\round_<k>\\ and <gd>\\rounds.json; r<k>_tuned.routes / eval_r<k>_tuned.txt in <gd> (judge input)."""
    gf = json.load(open(os.path.join(gd, "groups_first.json"), encoding="utf-8"))
    bd = gf["board_dir"]
    bp = os.path.join(bd, "board.pcbr")
    b = pcbr_io.read_board(bp)
    names = [n["name"] for n in b["nets"]]
    nid = {n: i for i, n in enumerate(names)}
    s3b = os.path.join(gd, "board_s3.pcbr") if gf.get("pre") else bp
    gt, g4 = os.path.join(gd, "tune_groups.txt"), os.path.join(gd, "tune_groups_s4.txt")
    rules, groups = read_groups(g4)
    rule_max = {}
    for ln in open(g4, encoding="ascii"):
        t = ln.split()
        if t and t[0] == "RULE":
            rule_max[(t[2][0], int(t[1]))] = None if t[5] == "-" else float(t[5])
    open0 = set(nid[n] for n in gf.get("members_open", []))
    # item 11 step 4 (module doc): S4 twice under --open-policy complete (the round 0's choice), the RES order as owner
    # priority under PCBR_RESERVE_ORDER=group, `reserve --short` under PCBR_TUNE_CLAIM=1; all off: nothing changes
    split = None
    if gf.get("open_policy", "drop") == "complete":
        s4r = gf["step4"]
        split = (os.path.join(gd, s4r["g4c"]), os.path.join(gd, s4r["g4o"]), set(s4r["complete_nets"]))
    order_group = os.environ.get("PCBR_RESERVE_ORDER", "deficit") == "group"
    claim = os.environ.get("PCBR_TUNE_CLAIM", "0") == "1"
    trim_c = None  # PCBR_GROUPS_TRIM=1: each member's group stop level C (nm), from the round 0's trim read-out
    if os.environ.get("PCBR_GROUPS_TRIM", "0") == "1":
        trim_c = {}
        tg = (gf.get("trim") or {}).get("groups", {})
        for g in groups:
            if g["id"] in tg:
                for n in g["nets"]:
                    trim_c[n] = tg[g["id"]]["C_nm"]
    levels = []
    k = 1
    while os.path.exists(os.path.join(gd, "only_%d.txt" % k)):
        lv = {}
        for ln in open(os.path.join(gd, "only_%d.txt" % k), encoding="ascii"):
            t = ln.split()
            if t and t[0] == "ONLY":
                lv[int(t[1])] = [int(x) for x in t[2:]]
        levels.append(lv)
        k += 1
    pin_xy, pin_lay = {}, {}
    sb = pcbr_io.read_board(s3b)
    pin_r = {}
    for pid, p in enumerate(sb["pads"]):
        pin_xy[pid] = (p["x"], p["y"])
        pin_lay[pid] = set(p["layers"])
        for l in pin_lay[pid]:
            pin_r[(pid, l)] = pad_reach(p, l)
    reach = 3 * lattice_pitch(sb)  # detail.rs ACCESS_REACH = 3 pitches
    env = {k2: v for k2, v in os.environ.items() if k2 not in ("PCBR_HUMAN_REF", "PCBR_ONLY", "PCBR_TUNE_RESERVE", "PCBR_TUNE_PAIRS", "PCBR_TUNE_ROOM")}
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    n0, s0, per0 = shortfall(os.path.join(gd, "tune_report.txt"))
    best = {"round": 0, "under": n0, "short": s0, "per": per0, "open": len(open0), "members": os.path.join(gd, "members.routes"),
            "tuned": os.path.join(gd, "tuned.routes")}
    out = {"round0": {"under": n0, "short_mm": s0, "per_mm": {names[n]: v for n, v in per0.items()}, "open": len(open0)}, "rounds": [],
           "pin_reach_nm": reach}

    def totals(rp, tag, wd):
        rep = os.path.join(wd, "eval_%s.txt" % tag)
        run([pcbr, "tune", "eval", bp, rp, g4, "--report", rep], os.path.join(wd, "eval_%s.log" % tag), env=env)
        return q_lines(rep)[0]

    for rk in range(1, nrounds + 1):
        t_r = time.time()
        wd = os.path.join(gd, "round_%d" % rk)
        os.makedirs(wd, exist_ok=True)
        cur = best["members"]
        bf = os.path.join(wd, "bands.txt")
        cmd = [pcbr, "tune", "reserve", bp, cur, g4, bf, "--report", os.path.join(wd, "reserve_report.txt")]
        if claim:
            # the best S4 so far's shortfall per net (its tune report's TUNE lines, as `shortfall`)
            sf = os.path.join(wd, "short.txt")
            with open(sf, "w", encoding="ascii", newline="\n") as f:
                for n, v in sorted(best["per"].items()):
                    f.write("SHORT %d %d\n" % (n, int(round(v * 1e6))))
            cmd += ["--short", sf]
        rc, res, dt = run(cmd, os.path.join(wd, "reserve.log"), env=env)
        if not os.path.exists(bf):
            raise RuntimeError("pcbr tune reserve failed rc=%s %s" % (rc, res))
        bands, need, xing, kout = read_bands_file(bf)
        # PCBR_RESERVE_ORDER=group: owner priority = the RES line order (tune.rs's group key), as a falling number
        prio = {n: float(len(need) - i) for i, n in enumerate(need)} if order_group else need
        q_before = totals(cur, "before", wd)
        T_before = {}
        for (fam, kk), v in q_before.items():
            T_before[(fam, kk)] = max(v.values()) if v else 0.0
        cur_r = pcbr_io.read_routes(cur)
        owners = set(x["net"] for x in bands)
        yielded = set()
        excluded = set()
        bands_by_owner = {}
        for x in bands:
            bands_by_owner[names[x["net"]]] = bands_by_owner.get(names[x["net"]], 0) + 1
        info = {"round": rk, "bands": len(bands), "xing": sum(len(v) for v in xing.values()), "bands_by_owner": bands_by_owner,
                "need_mm": {names[n]: round(v * 1e-6, 3) for n, v in sorted(need.items())}, "passes": []}
        if order_group:
            info["res_order"] = [names[n] for n in need]
        if claim:
            info["short_listed"] = {names[n]: round(v, 3) for n, v in sorted(best["per"].items())}
        new_routes = None
        crossers = set()
        pins_of = {}
        for lv in levels:
            for n, ps_ in lv.items():
                pins_of.setdefault(n, set()).update(ps_)
        for ps in range(6):
            # crossers and yields for this pass (plan_pass)
            kept, crossers, dropped_owner, pin_in = plan_pass(bands, prio, xing, excluded, kout, pins_of, pin_xy, pin_lay, pin_r, reach)
            yielded = set(range(len(bands))) - set(kept)
            rsv = os.path.join(wd, "board_rsv.pcbr")
            board_with_keepouts(s3b, rsv, [kout[bi] for bi in kept if bi in kout and len(kout[bi][1]) >= 3])
            pre = dict(cur_r)
            pre["tracks"] = [x for x in cur_r["tracks"] if not (x["net"] in crossers and "F" not in x["flags"])]
            pre["vias"] = [x for x in cur_r["vias"] if not (x["net"] in crossers and "F" not in x["flags"])]
            prep_ = os.path.join(wd, "pre_p%d.routes" % ps)
            pcbr_io.write_routes(prep_, pre, pcbr_io.fnv1a64_file(rsv))  # S3 reads it on board_rsv.pcbr
            last = prep_
            opened = set()
            for li, lv in enumerate(levels):
                lv2 = {n: p for n, p in lv.items() if n in crossers and n not in opened and len(set(p)) >= 2}
                if not lv2:
                    continue
                of = os.path.join(wd, "only_p%d_%d.txt" % (ps, li + 1))
                with open(of, "w", encoding="ascii", newline="\n") as f:
                    for n in sorted(lv2):
                        f.write("ONLY %d %s\n" % (n, " ".join(str(p) for p in sorted(set(lv2[n])))))
                o = os.path.join(wd, "s3_p%d_%d.routes" % (ps, li + 1))
                rc, res, dt = run([pcbr, "detail", rsv, o, "--threads", str(threads), "--time-limit", str(s3_time), "--pre", last],
                                  os.path.join(wd, "s3_p%d_%d.log" % (ps, li + 1)), env=dict(env, PCBR_ONLY=of), timeout=int(s3_time * 10 + 300))
                if not os.path.exists(o):
                    raise RuntimeError("round %d pass %d: pcbr detail failed rc=%s %s" % (rk, ps, rc, res))
                opened |= set(n for n, _ in pcbr_io.read_routes(o)["open"] if n in lv2)
                last = o
            nr_ = os.path.join(wd, "members_p%d.routes" % ps)
            rr = pcbr_io.read_routes(last)
            pcbr_io.write_routes(nr_, rr, b["hash"])
            q_new = totals(nr_, "p%d" % ps, wd)
            tguard = set()
            for x in crossers - opened:
                for r in rules:
                    if x not in r["nets"]:
                        continue
                    v = q_new.get((r["fam"], r["k"]), {}).get(x)
                    if v is None:
                        continue
                    lim = T_before.get((r["fam"], r["k"])) if r["fam"] == "S" else rule_max.get((r["fam"], r["k"]))
                    if trim_c is not None and r["fam"] == "S":
                        # PCBR_GROUPS_TRIM=1 (ITEM11_A.md A2): the T-guard is max(the crosser's old length, its group's C)
                        lim = max(q_before.get((r["fam"], r["k"]), {}).get(x, 0.0), trim_c.get(x, 0.0))
                    if lim is not None and v > lim + 1.0:
                        tguard.add(x)
            kb_own = {}
            for bi in kept:
                kb_own[names[bands[bi]["net"]]] = kb_own.get(names[bands[bi]["net"]], 0) + 1
            info["passes"].append({"pass": ps, "crossers": sorted(names[x] for x in crossers), "kept_bands": len(kept),
                                   "kept_by_owner": kb_own, "excluded_before": sorted(names[x] for x in excluded),
                                   "yielded": len(yielded), "pin_in_keepout": len(pin_in), "dropped_owners": sorted(names[x] for x in dropped_owner),
                                   "open": sorted(names[x] for x in opened), "t_guard": sorted(names[x] for x in tguard)})
            fails = opened | tguard
            if not fails:
                new_routes = nr_
                break
            excluded |= fails
        if new_routes is None:
            info["result"] = "abandoned: crossers still failing after 6 passes"
            out["rounds"].append(info)
            break
        # S4 with the kept bands
        kb = os.path.join(wd, "bands_kept.txt")
        with open(kb, "w", encoding="ascii", newline="\n") as f:
            for bi in kept:
                f.write(bands[bi]["line"] + "\n")
        tr = os.path.join(wd, "tuned.routes")
        rc, res, dt, s4i = s4_tune(pcbr, bp, new_routes, g4, tr, os.path.join(wd, "tune_report.txt"), tune_time,
                                   os.path.join(wd, "tune.log"), env, b["hash"], split=split, reserve=kb)
        if s4i is not None:
            info["s4"] = s4i
        if not os.path.exists(tr):
            raise RuntimeError("round %d: pcbr tune tune failed rc=%s %s" % (rk, rc, res))
        nu, sh, per = shortfall(os.path.join(wd, "tune_report.txt"))
        keep = nu <= best["under"] and sh < best["short"] - 1e-3 and len(open0) <= best["open"]
        info.update({"crossers_final": sorted(names[x] for x in crossers), "excluded": sorted(names[x] for x in excluded),
                     "bands_kept": len(kept), "bands_yielded": len(bands) - len(kept), "under": nu, "short_mm": sh,
                     "per_mm": {names[n]: v for n, v in per.items()}, "kept": keep, "tune_result": res,
                     "member_vias": sum(1 for v in pcbr_io.read_routes(tr)["vias"] if v["net"] in set(n for r in rules for n in r["nets"])),
                     "s": round(time.time() - t_r, 1)})
        shutil.copy(tr, os.path.join(gd, "r%d_tuned.routes" % rk))
        run([pcbr, "tune", "eval", bp, tr, gt, "--report", os.path.join(gd, "eval_r%d_tuned.txt" % rk)], os.path.join(wd, "eval_full.log"), env=env)
        out["rounds"].append(info)
        print("ROUND %d bands=%d kept=%d yielded=%d crossers=%d excluded=%d under=%d short_mm=%.3f kept_round=%d (best: round %d under=%d short_mm=%.3f)" % (
            rk, len(bands), len(kept), len(bands) - len(kept), len(crossers), len(excluded), nu, sh, int(keep), best["round"], best["under"], best["short"]))
        if not keep:
            break
        best = {"round": rk, "under": nu, "short": sh, "per": per, "open": len(open0), "members": new_routes, "tuned": tr}
    out["best_round"] = best["round"]
    with open(os.path.join(gd, "rounds.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    return out


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--rounds-from":
        ap0 = argparse.ArgumentParser()
        ap0.add_argument("--rounds-from", dest="gd")
        ap0.add_argument("--rounds", type=int, default=int(os.environ.get("PCBR_GROUPS_ROUNDS", "0") or 0) or 3)
        ap0.add_argument("--pcbr", default=PCBR)
        ap0.add_argument("--threads", type=int, default=4)
        ap0.add_argument("--s3-time", type=float, default=120.0)
        ap0.add_argument("--tune-time", type=float, default=300.0)
        x = ap0.parse_args(sys.argv[1:])
        rounds(os.path.abspath(x.gd), x.rounds, x.pcbr, x.threads, x.s3_time, x.tune_time)
        sys.exit(0)
    if len(sys.argv) >= 3 and sys.argv[1] == "--trim-from":
        sys.exit(trim_from(sys.argv))
    if len(sys.argv) >= 3 and sys.argv[1] == "--s4-from":
        sys.exit(s4_from(sys.argv))
    sys.exit(main(sys.argv))
