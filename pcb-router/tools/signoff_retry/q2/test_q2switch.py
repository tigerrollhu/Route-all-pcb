"""test_q2switch.py (judge repo tools/signoff_retry/q2): the driver's switches for parallel runs (the director 11-18
01:5x; L), against fixtures/drive/EXPECTED_SWITCH.json, written before the switch code.

  python -I test_q2switch.py --work <new dir> --git <git.exe> --judge <dir> [--driver-src <q2 dir>]
                             [--part refuse|on|gate|c|off ...] [--only <case> ...] [--base <q2 dir>]
                             [--case <name> ...] [--off-from <dir> | --off-base-from <dir>]

The switches are OFF unless a plan names, in driver.switches, a ruling the driver's SWITCH_RULINGS lists for it. Since
the user's yes (11-18 09:21) it lists RULES_GAPS 11-18 09:23 for each (RULING here); a plan turns one ON by naming it,
with no other change. With any ON: N <= 8, W <= 2, and n_across_boards only together with post_off_inline, with
busy_per_segment (every segment at N > 1 its own busy cores) and with W >= 1 (the coordinator 11-18 12:0x):
  n_across_boards  N > 1 across boards in every segment, the time_limited ones too (RULES_GAPS 11-17 20:46 part (3)
                   and the coordinator 22:0x's N = 1 for a test lifted), under parallel_gate's CPU and memory bounds;
                   the runs of one board never overlap; driver.parallel.n_by_segment {segment: N, 1 to 8} gives a
                   segment its own N (read only with this switch); every run has its own KiCad lock, PCBR_KICAD_LOCK =
                   <its run dir>/.kicad_lock, set by the driver
  post_off_inline  a time_limited segment's post jobs go to the W workers as in the other segments (RULES_GAPS 11-18
                   00:10 (1), W1, lifted)
  busy_per_segment (the director, the coordinator 11-18 01:3x) driver.parallel.busy_by_segment {segment:
                   {busy_cores_per_run, busy_from}}: each segment's own measured busy cores in parallel_gate's CPU
                   bound (N x busy + W + k <= cores - 2, for each segment run at N > 1), the plan's single value for the
                   others; the memory bound as today
--driver-src: the folder whose driver files the cases commit and run (default this one); --base: the base driver's
q2 folder for part off. The test helpers are test_q2drive.py's (imported, not changed). Parts:
  refuse  driver runs: a plan naming a switch with a ruling SWITCH_RULINGS does not list, or an unknown switch, is
          refused before any run; so are N 9, W 3 and n_across_boards without post_off_inline; the listed ruling is
          accepted and runs
  on      driver runs with the switches named with the listed ruling (no driver change). sw_a_on: n_across_boards
          (with post_off_inline and busy_per_segment); sw_b_on: post_off_inline; sw_ab_on: both; sw_d_on:
          busy_per_segment; sw_lock: with n_across_boards each run's own KiCad lock (PCBR_KICAD_LOCK in its run dir,
          fixtures/drive/fakelock.py the router's lock). Every run is held to test_q2drive's G1-G23 (G22: one board's
          runs never overlap) and to the case's own expectations
  gate    parallel_gate in this process: the driver's constants (the ruling listed, BOX_QUIET_START_TIME True); with
          n_across_boards ON a test at N 2 is still refused on the PC's real path (PC_HEAVY_SLOT); on a stand-in box
          N > 1 is accepted only with a switch ON (and refused while BOX_QUIET_START_TIME is False); sw_gate_st: a
          segment the self-test does not run is at N 1, or with n_across_boards ON at the plan's N under the caps;
          sw_gate_nbs: driver.parallel.n_by_segment (1.11's per-segment N) and each N > 1 segment's own busy cores
  c       BOX_QUIET_START_TIME's two halves on Linux, a stand-in /proc in this process: box/quiet.py (--quiet-judge's,
          default --judge's) tells a reused pid apart by start time (tree, sample), and the driver's posix_left /
          posix_kill_same / kill_run do
  off     the existing driver cases (OFF_CASES) run by test_q2drive.py with --base's driver twice and with this
          driver once: DECISION.json, every STATE.json, GATE.json, SCHEDULE.jsonl's run order and RESULTS.json's got
          are the same, but for what differs between the two base runs, timings and the driver's own sha256 / commit;
          the base runs with this folder's stand-in fakeseg.py (FAKESEG_PRE, kit D4: the guard on), and one entry of
          B's DECISION.json is known (KNOWN_B: "start_load" in "dropped", q2load 12f544b); one field of B's GATE.json
          is added on purpose (KNOWN_ADDED: parallel.mem_parts, R153, absent in the base; its values not compared)
A want may carry a "box" form (as test_q2drive's on_box): off the PC it replaces the want ("_replace") or is laid
over it. Writes <work>/RESULTS_SWITCH.json; exit 0 when every case holds. Light: pure Python and the fake programs.
"""
import argparse
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_q2drive as T2  # noqa: E402  (the helpers: Case, plan_for, segment, commit_plan, run_driver, check)

FXD = os.path.join(HERE, "fixtures", "drive")
RULING = "RULES_GAPS 11-18 09:23"     # the ruling SWITCH_RULINGS lists for every switch (the user's yes, 11-18 09:21)
ALL_ON = {"n_across_boards": RULING, "post_off_inline": RULING, "busy_per_segment": RULING}
NO_RULING = "RG-11-18-none"     # a ruling id no switch lists
# [Line 53] (coordinator 11-18 06:xx): q2drive.PLATFORM is "pc" on Windows and "box" elsewhere. Off the PC the driver
# refuses N > 1 while BOX_QUIET_START_TIME is False (Part 10 B2; RULES_GAPS 11-17 20:46): a want that holds only on the PC
# carries its Linux form under "box" (that refusal, named), as test_q2drive.on_box reads EXPECTED_DRIVE.json's: with
# "_replace" true it is the whole want there, else it is laid over the PC's; every case runs on both
ON_PC = os.name == "nt"


def want(node):
    """the want of this platform: on the PC node without its "box" entry; off the PC that entry, laid over the rest or
    (with "_replace") in its place"""
    if not isinstance(node, dict) or "box" not in node:
        return node
    pc = {k: v for k, v in node.items() if k != "box"}
    if ON_PC:
        return pc
    b = dict(node["box"])
    return b if b.pop("_replace", False) else dict(pc, **b)
# part off: the existing cases compared, OFF (no driver.switches) on the base driver and on this one
# R156 (Q; the coordinator 11-19 15:2x, kit D6 off2 sw_off): read_pool_same left OFF_CASES. Each suite runs its own
# test_q2drive.py's case, and J widened this one at d87e1c7 (the per-board reading's fixtures, R150-R152): a fourth
# board B4 VOID after its first runs (2.4.2's extension), driver.fixture_machine, P at k 2 and the reread pairs. The base
# (9144e8c, R131) cannot run it (no reread, no P), and its own 3-board case's k > 0 half differs by ruling on this
# driver (R150-R151's GATE.json read_workers record), so no common definition is left. On D6 the base's out_k0
# DECISION.json and B's agreed on every leaf of B1-B3, with the same verdicts. The k 0 reading OFF stays compared in
# every other case here (read_gate's {k, how}); k 0 == k 2 is still proved in test_q2drive's read_pool_same
OFF_CASES = ("time_limited_n1", "untimed_n2", "tl_post_between", "parallel_same", "workers_same", "test_n1",
             "parallel_off_pc", "plan_selftest_n_same", "pass_order", "pack_same", "selftest_segment_absent")
OFF_FILES = ("DECISION.json", "GATE.json")
# part off: leaf names that are timings (elapsed seconds), noise wherever they are (not in DECISION.json, which has none)
TIMING_KEYS = ("s", "secs", "seconds", "elapsed", "elapsed_s", "wall", "wall_s", "time_s")
# part off, kit D4 (the coordinator 11-18 16:3x, the guard on): the stand-in fakeseg.py as it was before it started its
# KiCad programs as router kicad_step does (the blob 4a4e85e of 9144e8c and e8f6ec1; its sha256). With the guard on,
# the base's own copy is refused (pass_order fails in A1 and A2): the base runs from a copy of --base with this folder's
# fakeseg.py in its place (base_src); every driver file stays --base's
FAKESEG_REL = ("fixtures", "drive", "tree", "router", "py", "fakeseg.py")
FAKESEG_PRE = "34af570d48156a478219ebea5ba943746d8d51b7e0f7579701ff7f9b8d46a552"
# part off: the one difference of this driver's DECISION.json from the base's that is known (the coordinator 11-18
# 16:3x): q2load 12f544b (checked, chk_q2load 丙) puts start_load into q2cmp's DECISION_DROPPED, a record only
# (READING.json start_load; no verdict reads it), so B's "dropped" lists "start_load" where the base's does not
KNOWN_B = ("dropped", "start_load", "q2load 12f544b (chk_q2load 丙)")
# part off, R156 (the director 11-19 15:2x through the coordinator): the one field of B's GATE.json added on purpose.
# R153 (aa567ee) keeps parallel_gate's memory figure's parts in parallel.mem_parts when the figure was made of parts
# (POSIX, or a fixture machine's memory_files), so it is absent in the base and present off the PC. It is taken out of
# B's GATE.json only where A1's has none, and its values are not compared
KNOWN_ADDED = ("parallel", "mem_parts", "R153 aa567ee (machine_now's parts; the director 11-19 15:2x)")


def jdump(p, d):
    T2.jdump(p, d)


def jload(p, default=None):
    return T2.jload(p, default)


def sched(out):
    sp_ = os.path.join(out, "SCHEDULE.jsonl")
    return [json.loads(x) for x in open(sp_, encoding="utf-8") if x.strip()] if os.path.exists(sp_) else []


def most_at_once(out, seg=None):
    """(the most boards with a run in flight at once, the most runs of one board in flight at once), by
    SCHEDULE.jsonl's start and end lines (seg: that segment only)"""
    fl, most_b, most_1 = {}, 0, 0
    for e in sched(out):
        if seg is not None and e.get("seg") != seg:
            continue
        if e.get("ev") == "start":
            fl[e["start"]] = e["board"]
        elif e.get("ev") == "end":
            fl.pop(e["start"], None)
        bs = list(fl.values())
        most_b = max(most_b, len(set(bs)))
        most_1 = max([most_1] + [bs.count(b) for b in set(bs)])
    return most_b, most_1


def own_busy(c, names, k=1):
    """the checker's 乙5 (the coordinator 11-18 12:0x): with n_across_boards ON every segment run at N > 1 is checked
    against its own measured busy cores, driver.parallel.busy_by_segment (busy_per_segment ON): {segment:
    {busy_cores_per_run k, busy_from: a BUSY.json of its own whose largest peak is k}}"""
    return {s: {"busy_cores_per_run": k, "busy_from": T2.busy_from(c, k, name="BUSY_seg_%s.json" % s)} for s in names}


# ------------------------------------------------------------------------------------------------------------------
# part refuse

def c_sw_refused(work, git, exp, msgs):
    """one board, one segment sn without KiCad. Refused before any run: a switch named with a ruling SWITCH_RULINGS does
    not list (RG-11-18-none), for each switch; a switch the driver does not have; busy_by_segment with busy_per_segment
    OFF; and, with the listed ruling (RULES_GAPS 11-18 09:23), the caps: N 9 (above 8), W 3 (above 2), n_across_boards
    without post_off_inline. The coordinator 11-18 12:0x: with n_across_boards ON, a segment at N > 1 without its own
    measured busy cores (busy_per_segment, busy_by_segment) and W 0 are refused; driver.parallel.n_by_segment with
    n_across_boards OFF, or naming N 9, is refused. Accepted: every switch named with the listed ruling at the caps (N 8,
    W 2), sn's own busy cores named, sn at N 8, the switches recorded in GATE.json"""
    got = {}
    A_POST = {"n_across_boards": RULING, "post_off_inline": RULING}
    for name, sw, par, w_, own in (("ruling", {"n_across_boards": NO_RULING}, None, None, False),
                                   ("post", {"post_off_inline": NO_RULING}, None, None, False),
                                   ("busy", {"busy_per_segment": NO_RULING}, None, None, False),
                                   ("unknown", {"turbo": NO_RULING}, None, None, False),
                                   ("busy_key", None, None, None, False),
                                   ("n9", dict(ALL_ON), {"n": 9, "busy_max": 1}, None, True),
                                   ("w3", {"post_off_inline": RULING}, None, 3, False),
                                   ("a_only", {"n_across_boards": RULING}, {"n": 2, "busy_max": 1}, None, False),
                                   ("a_no_own", dict(A_POST), {"n": 2, "busy_max": 1}, None, False),
                                   ("a_w0", dict(ALL_ON), {"n": 2, "busy_max": 1}, 0, True),
                                   ("nbs_off", {"post_off_inline": RULING},
                                    {"n": 2, "busy_max": 1, "n_by_segment": {"sn": 2}}, None, False),
                                   ("nbs_9", dict(ALL_ON), {"n": 2, "busy_max": 1, "n_by_segment": {"sn": 9}}, None,
                                    True),
                                   ("listed", dict(ALL_ON), {"n": 8, "busy_max": 1}, 2, True)):
        c = T2.Case(work, "sw_refused_" + name, {"suffix": ""}, {"suffix": "", "note": "new"})
        p = T2.plan_for(c, [T2.segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
        if sw is not None:
            p["driver"]["switches"] = sw
        else:   # busy_by_segment with no switch: the key is read only with busy_per_segment ON, so it is refused
            bf = T2.busy_from(c, 1)
            p["driver"]["parallel"]["busy_by_segment"] = {"sn": {"busy_cores_per_run": 1, "busy_from": dict(bf)}}
        if par is not None:
            p["driver"]["parallel"].update(T2.with_busy(c, par))
            p["driver"]["fixture_machine"] = {"cores": 64, "mem_available_bytes": 10 ** 12}
        if own:
            p["driver"]["parallel"]["busy_by_segment"] = own_busy(c, ["sn"])
        if w_ is not None:
            p["driver"]["workers"] = w_
        rc, _ = T2.run_driver(c, T2.commit_plan(c, p, git), git=git)
        m = []
        w = want(exp[name])
        T2.check(c, w, rc, m)
        g = jload(os.path.join(c.out, "GATE.json")) or {}
        got[name] = {"exit": rc, "stop": ((jload(os.path.join(c.out, "STOP.json")) or {}).get("stop") or "")[:300],
                     "by_segment": (g.get("parallel") or {}).get("by_segment"),
                     "switches": {k: (g.get(k) or {}).get("switches") for k in ("parallel", "workers")}}
        if "switches" in w and got[name]["switches"] != w["switches"]:
            m.append("GATE.json switch records %s, want %s" % (got[name]["switches"], w["switches"]))
        msgs.extend("%s: %s" % (name, x) for x in m)
    return got


# ------------------------------------------------------------------------------------------------------------------
# part on

def two_runs(c, git, plans, tags, exp, msgs):
    """plans[tag] run in turn in one case (the fake world's state folder made again from its starting files between
    them, as test_q2drive's parallel_same), all committed before the first run: every run of the case has the same
    driver files and commit (DECISION.json's driver record); a plan turns a switch ON by naming it with the listed
    ruling, nothing else. -> {tag: out dir}, got"""
    seed = {n_: open(os.path.join(c.state, n_), "rb").read() for n_ in ("schedule.json", "quiet.json")
            if os.path.isfile(os.path.join(c.state, n_))}
    pps = {tags[0]: T2.commit_plan(c, plans[tags[0]], git)}
    for t in tags[1:]:
        plans[t]["driver"]["judge_code"] = plans[tags[0]]["driver"]["judge_code"]
        pps[t] = os.path.join(c.repo, "plan_%s.json" % t)
        jdump(pps[t], plans[t])
        T2.git_run(git, c.repo, "add", "--", "plan_%s.json" % t)
        T2.git_run(git, c.repo, "commit", "-q", "-m", "fixture plan %s" % t)
    outs, got = {}, {}
    for i, t in enumerate(tags):
        if i:
            os.rename(c.state, os.path.join(c.dir, "state_%s" % tags[i - 1]))
            os.makedirs(c.state)
            for n_, b_ in seed.items():
                with open(os.path.join(c.state, n_), "wb") as f:
                    f.write(b_)
        c.out = outs[t] = os.path.join(c.dir, "out_%s" % t)
        rc, secs = T2.run_driver(c, pps[t], git=git, log_name="driver_%s.out" % t)
        m = []
        wt = want(exp["runs"][t])
        T2.check(c, wt, rc, m)
        msgs.extend("%s: %s" % (t, x) for x in m)
        mb, m1 = most_at_once(outs[t])
        g = jload(os.path.join(outs[t], "GATE.json")) or {}
        got[t] = {"exit": rc, "s": secs, "most_boards_at_once": mb, "most_runs_of_one_board_at_once": m1,
                  "by_segment": (g.get("parallel") or {}).get("by_segment"),
                  "switches": {k: (g.get(k) or {}).get("switches") for k in ("parallel", "workers")},
                  "post_between_runs": (g.get("workers") or {}).get("post_between_runs")}
        if m1 > 1:
            msgs.append("%s: %d runs of one board at once (2.0.4 :230: runs of one board never overlap)" % (t, m1))
        w = wt.get("switches")
        if w is not None and got[t]["switches"] != w:
            msgs.append("%s: GATE.json switch records %s, want %s" % (t, got[t]["switches"], w))
    return outs, got


def c_sw_a_on(work, git, exp, msgs):
    """n_across_boards: test_q2drive's parallel_same world (three boards, a KiCad segment; B1 old_2, B2 old_5 and
    new_2 crash and are replaced, G21; B3's new_2 shows a value only the extra controls' old_12 has), the segment
    time_limited, driver.parallel.n 3. off: no switch: N 1 in the segment (B4), never two boards at once. on: the plan
    names n_across_boards with the listed ruling (and post_off_inline and busy_per_segment with sg's own busy cores,
    which n_across_boards needs): N 3 in the
    segment, runs of two boards at once, never two of one board, GATE.json parallel.switches names the ruling;
    DECISION.json byte for byte the same as off's"""
    c = T2.Case(work, "sw_a_on", {"suffix": ""}, {"suffix": "", "note": "new"}, schedule=T2.PAR_SCHED)
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2", "B3")]
    bf = T2.busy_from(c, 1)
    plans = {}
    for t in ("off", "on"):
        s = T2.segment("sg", True, ins)
        s["time_limited"] = True
        p = T2.plan_for(c, [s], ["B1", "B2", "B3"])
        p["driver"]["parallel"].update(n=3, busy_cores_per_run=1, busy_from=dict(bf))
        if t == "on":
            # n_across_boards needs post_off_inline, and busy_per_segment with sg's own busy cores (12:0x)
            p["driver"]["switches"] = dict(ALL_ON)
            p["driver"]["parallel"]["busy_by_segment"] = own_busy(c, ["sg"])
        plans[t] = p
    outs, got = two_runs(c, git, plans, ("off", "on"), exp, msgs)
    d = {t: os.path.join(outs[t], "DECISION.json") for t in outs}
    if want(exp["runs"]["on"]).get("no_runs"):
        # a platform whose want refuses on before any run: off's decision only
        got["decision_written"] = {t: os.path.isfile(x) for t, x in d.items()}
        if got["decision_written"] != {"off": True, "on": False}:
            msgs.append("DECISION.json written: %s, want off's only (on refused)" % got["decision_written"])
    elif all(os.path.isfile(x) for x in d.values()):
        b = {t: open(x, "rb").read() for t, x in d.items()}
        got["decision_same"] = b["off"] == b["on"]
        if b["off"] != b["on"]:
            msgs.append("DECISION.json differs between off and on: first at %s" % T2.first_diff(
                json.loads(b["off"].decode("utf-8")), json.loads(b["on"].decode("utf-8"))))
    else:
        msgs.append("DECISION.json written: %s" % {t: os.path.isfile(x) for t, x in d.items()})
    return got


def c_sw_b_on(work, git, exp, msgs):
    """post_off_inline: test_q2drive's tl_post_between plan (one board, no KiCad: tl time_limited, then ut; driver.workers
    1; each keeping 1.5 s longer). off: W1 as today (tl's post jobs in the driver between runs). on: the plan names
    post_off_inline with the listed ruling: tl's post jobs go to the worker as ut's (the next run starts while the last
    is kept), GATE.json workers names no segment kept between runs and records the switch; one board's runs never
    overlap"""
    c = T2.Case(work, "sw_b_on", {"suffix": ""}, {"suffix": "", "note": "new"})
    ins = [c.stored("B1", "brd", "board B1\n")]
    plans = {}
    for t in ("off", "on"):
        tl = T2.segment("tl", False, ins)
        tl["time_limited"] = True
        ut = T2.segment("ut", False, ins)
        ut["time_limited"] = False
        p = T2.plan_for(c, [tl, ut], ["B1"])
        p["driver"]["workers"] = 1
        p["driver"]["fixture_post_sleep_s"] = 1.5
        if t == "on":
            p["driver"]["switches"] = {"post_off_inline": RULING}
        plans[t] = p
    outs, got = two_runs(c, git, plans, ("off", "on"), exp, msgs)
    return got


def c_sw_ab_on(work, git, exp, msgs):
    """both: two boards, one KiCad segment sg (time_limited) with n 2, then ut (not), driver.workers 1, each keeping
    1.5 s longer, both switches named with the listed ruling (and busy_per_segment, sg's and ut's own busy cores, which
    n_across_boards needs): in sg runs of the two boards at once and their post jobs
    in the worker, a run started while another is kept; never two runs of one board at once (G22 and SCHEDULE.jsonl)"""
    c = T2.Case(work, "sw_ab_on", {"suffix": ""}, {"suffix": "", "note": "new"})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    sg = T2.segment("sg", True, ins)
    sg["time_limited"] = True
    ut = T2.segment("ut", False, ins)
    ut["time_limited"] = False
    p = T2.plan_for(c, [sg, ut], ["B1", "B2"])
    p["driver"]["parallel"].update(T2.with_busy(c, {"n": 2, "busy_max": 1}))
    p["driver"]["workers"] = 1
    p["driver"]["fixture_post_sleep_s"] = 1.5
    p["driver"]["switches"] = dict(ALL_ON)      # with busy_per_segment: sg's and ut's own busy cores (12:0x)
    p["driver"]["parallel"]["busy_by_segment"] = own_busy(c, ["sg", "ut"])
    outs, got = two_runs(c, git, {"on": p}, ("on",), exp, msgs)
    return got


def c_sw_d_on(work, git, exp, msgs):
    """busy_per_segment: two boards, two segments without KiCad, sa then sb, n 2, the plan's single busy value 1 (a
    BUSY.json whose largest peak is 1) and sb's own (a BUSY.json of its own, largest peak 1); the switch named with the
    listed ruling: runs of the two boards at once, never two runs of one board, GATE.json parallel.busy_by_segment names
    sb's measurement and the switch"""
    c = T2.Case(work, "sw_d_on", {"suffix": ""}, {"suffix": "", "note": "new"})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    sa = T2.segment("sa", False, ins)
    sb = T2.segment("sb", False, ins)
    for s in (sa, sb):
        s["time_limited"] = False
    p = T2.plan_for(c, [sa, sb], ["B1", "B2"])
    p["driver"]["parallel"].update(T2.with_busy(c, {"n": 2, "busy_max": 1}))
    p["driver"]["parallel"]["busy_by_segment"] = {"sb": {"busy_cores_per_run": 1,
                                                         "busy_from": T2.busy_from(c, 1, name="BUSY_sb.json")}}
    p["driver"]["switches"] = {"busy_per_segment": RULING}
    outs, got = two_runs(c, git, {"on": p}, ("on",), exp, msgs)
    return got


def c_sw_lock(work, git, exp, msgs):
    """甲1 (the coordinator 11-18 12:0x; RULES_GAPS 11-17 21:46 row 3 (2)): with n_across_boards ON the driver gives
    every run its own KiCad lock, PCBR_KICAD_LOCK = <the run's dir>/.kicad_lock; OFF, nothing new. Two boards, one KiCad
    segment sg (time_limited), n 2, W 1. The segment's program is fakeseg.py behind fixtures/drive/fakelock.py, a
    stand-in for the router's lock (pipeline.py: PCBR_KICAD_LOCK, else <PCBR_DATA>/runs/.kicad_lock_D, here the plan's
    own <case>/pcbr_data_<tag>/runs/.kicad_lock_D, one file every run of the plan shares): it takes the lock, holds it
    0.5 s and while fakeseg.py runs, and writes wd/lock_wait.json {lock_wait_s}. off: no switch: N 1, no run's env
    names PCBR_KICAD_LOCK, the shared file is used. on: the three switches named with the listed ruling (sg's own busy
    cores): runs of the two boards in flight at once; every run's RUNARGS.json env names PCBR_KICAD_LOCK, its own run
    path's .kicad_lock (the two boards' differ); the shared file is never made. In both every lock_wait_s is 0"""
    c = T2.Case(work, "sw_lock", {"suffix": ""}, {"suffix": "", "note": "new"})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    shared = {t: os.path.join(c.dir, "pcbr_data_%s" % t, "runs", ".kicad_lock_D") for t in ("off", "on")}
    plans = {}
    for t in ("off", "on"):
        s = T2.segment("sg", True, ins)
        s["time_limited"] = True
        s["run"]["argv"] = ["<PY>", "-I", os.path.join(FXD, "fakelock.py"), "--shared", shared[t], "--hold", "0.5",
                            "--wd", "<WD>", "--"] + s["run"]["argv"]
        p = T2.plan_for(c, [s], ["B1", "B2"])
        p["driver"]["parallel"].update(T2.with_busy(c, {"n": 2, "busy_max": 1}))
        p["driver"]["workers"] = 1
        if t == "on":
            p["driver"]["switches"] = dict(ALL_ON)
            p["driver"]["parallel"]["busy_by_segment"] = own_busy(c, ["sg"])
        plans[t] = p
    outs, got = two_runs(c, git, plans, ("off", "on"), exp, msgs)
    norm = lambda x: os.path.normcase(os.path.normpath(x)) if x else x      # noqa: E731
    for t in ("off", "on"):
        runs = T2.all_runs(outs[t])
        by_board, waits, not_own = {}, [], []
        for key, d in sorted(runs.items()):
            env = (T2.kjload(d, "RUNARGS.json") or {}).get("env") or {}
            rp = (T2.kjload(d, "RUN.json") or {}).get("run_path") or ""
            lk = env.get("PCBR_KICAD_LOCK")
            by_board.setdefault(key.split("/")[1], set()).add(norm(lk))
            waits.append((T2.kjload(d, "wd/lock_wait.json") or {}).get("lock_wait_s"))
            if lk is not None and (not rp or norm(lk) != norm(os.path.join(rp, ".kicad_lock"))):
                not_own.append(key)
        lw = exp["lock"][t]
        g = {"runs": len(runs), "env_named": sorted(b for b, v in by_board.items() if v != {None}),
             "one_per_board": all(len(v) == 1 for v in by_board.values()),
             "boards_differ": len(set().union(*by_board.values())) == len(by_board) if by_board else None,
             "not_own": not_own, "lock_wait_s": sorted(set(waits), key=str), "shared_made": os.path.exists(shared[t])}
        got[t]["lock"] = g
        if not runs:
            msgs.append("%s: no runs" % t)
        for k in ("env_named", "one_per_board", "shared_made"):
            if g[k] != lw[k]:
                msgs.append("%s: %s %s, want %s" % (t, k, g[k], lw[k]))
        if lw.get("boards_differ") and not g["boards_differ"]:
            msgs.append("%s: the boards' runs share a lock path %s" % (t, {b: sorted(map(str, v)) for b, v in by_board.items()}))
        if g["not_own"]:
            msgs.append("%s: PCBR_KICAD_LOCK not <run path>/.kicad_lock in %s" % (t, g["not_own"][:5]))
        if g["lock_wait_s"] != [0.0]:
            msgs.append("%s: lock_wait_s %s, want every run's 0.0" % (t, g["lock_wait_s"]))
        if got[t]["most_boards_at_once"] < lw["boards_at_once_min"]:
            msgs.append("%s: at most %d boards in flight at once, want %d or more" % (
                t, got[t]["most_boards_at_once"], lw["boards_at_once_min"]))
    return got


# ------------------------------------------------------------------------------------------------------------------
# part gate (in this process)

def c_sw_gate_d(work, git, exp, msgs, src):
    """busy_per_segment in parallel_gate (in this process; the switch named with the listed ruling, the driver's own
    PLATFORM and BOX_QUIET_START_TIME), a fixture plan, 64 cores, W 1, n 2, segments sa (untimed) and pr (time_limited unless named): off_single76: the
    plan's one value 76 (D's measured prime DRC peak) with N 2: refused (2 x 76 + 1 > 62), as today; on_split: one value
    8 and pr's own 76, pr time_limited (N 1): accepted, sa at N 2, pr's measurement recorded; on_pr_n2: the same with pr
    untimed (N 2): refused, naming pr; on_low: pr's own 4 against its BUSY.json's measured 76: refused; on_no_own: the
    switch with no busy_by_segment: as today (one value 8, accepted)"""
    Q = load_driver(src)
    d = os.path.join(work, "sw_gate_d")
    os.makedirs(d)

    def busy(k, name):
        p = os.path.join(d, name)
        jdump(p, {"format": "q2-busy/1", "platform": Q.PLATFORM, "window_s": 5,
                  "runs": {"x/B1/old_1": {"peak_cores": k - 0.5, "peak_ceil": k, "windows": 3}}, "max_ceil": k})
        return {"path": p, "sha256": T2.sha_f(p)}
    b76, b8 = busy(76, "BUSY_76.json"), busy(8, "BUSY_8.json")
    got = {}
    saved = {k: getattr(Q, k, None) for k in ("machine_now",)}
    try:
        Q.machine_now = lambda T: {"cores": 64, "mem_available_bytes": 10 ** 12, "how": "fixture"}
        for name, single, own, pr_tl, on in (("off_single76", (76, b76), None, True, False),
                                             ("on_split", (8, b8), (76, b76), True, True),
                                             ("on_pr_n2", (8, b8), (76, b76), False, True),
                                             ("on_low", (8, b8), (4, b76), True, True),
                                             ("on_no_own", (8, b8), None, True, True)):
            pa = {"n": 2, "peak_run_bytes": 10 ** 8, "peak_from": "fixture", "busy_cores_per_run": single[0],
                  "busy_from": dict(single[1])}
            if own is not None:
                pa["busy_by_segment"] = {"pr": {"busy_cores_per_run": own[0], "busy_from": dict(own[1])}}
            plan = {"fixture": "sw_gate_d", "driver": {"parallel": pa},
                    "segments": [{"name": "sa", "time_limited": False}, {"name": "pr", "time_limited": pr_tl}]}
            if on:
                plan["driver"]["switches"] = {"busy_per_segment": RULING}
            T = types.SimpleNamespace(plan=plan, workers={"n": 1, "read_k": 0}, fixture_run=True, out=d)
            try:
                rec = Q.parallel_gate(T)
                got[name] = {"ok": rec.get("ok"), "by_segment": dict(rec.get("by_segment") or {}),
                             "switches": rec.get("switches"),
                             "busy_by_segment": {s: (v or {}).get("busy_cores_per_run")
                                                 for s, v in (rec.get("busy_by_segment") or {}).items()} or None}
            except Q.Stop as e:
                got[name] = {"stop": str(e)}
    finally:
        for k, v in saved.items():
            if v is not None:
                setattr(Q, k, v)
    for name, w in exp["subs"].items():
        w = want(w)
        g = got.get(name) or {}
        for k in ("by_segment", "busy_by_segment"):
            if k in w and g.get(k) != w[k]:
                msgs.append("%s: %s %s, want %s (%s)" % (name, k, g.get(k), w[k], g))
        if "stop_has" in w:
            for s in ([w["stop_has"]] if isinstance(w["stop_has"], str) else w["stop_has"]):
                if s not in g.get("stop", ""):
                    msgs.append("%s: want a stop naming %r, have %s" % (name, s, g))
        if "switches" in w and g.get("switches") != w["switches"]:
            msgs.append("%s: GATE parallel.switches %s, want %s" % (name, g.get("switches"), w["switches"]))
    return got


def load_driver(src):
    """the driver module of the folder src (q2drive.py), loaded fresh under its own name"""
    if src not in sys.path:
        sys.path.insert(0, src)
    spec = importlib.util.spec_from_file_location("q2drive_sw", os.path.join(src, "q2drive.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def c_sw_gate(work, git, exp, msgs, src):
    """The driver's constants as the ruling sets them: SWITCH_RULINGS lists RULES_GAPS 11-18 09:23 for every switch,
    SWITCH_CAPS N 8 and W 2, BOX_QUIET_START_TIME True. Then parallel_gate in this process, 64 cores, segments sg
    (time_limited) and su (untimed), N 2, a busy measurement, PLATFORM and BOX_QUIET_START_TIME set per sub; a plan
    names n_across_boards and post_off_inline with the listed ruling or no switch:
      fixture_off / fixture_on (the PC): sg at N 1 without the switch, at N 2 with it, recorded;
      test_pc_on: a test (no fixture key) on the PC's real path, the switch ON: refused (PC_HEAVY_SLOT);
      box_off: on a stand-in box, the fixture plan with no switch: refused, N > 1 only with a switch ON, in the words
        of before the ruling (with no switch named nothing changes);
      box_on: the same plan with the switches ON: accepted, sg and su at N 2;
      box_on_unquiet: the same while BOX_QUIET_START_TIME is False: refused, naming the start times;
      test_box_off: a test on the stand-in box with no switch: refused, a test runs at N = 1 (22:0x);
      test_box_on: a test on the stand-in box with the switches ON: accepted"""
    Q = load_driver(src)
    d = os.path.join(work, "sw_gate")
    os.makedirs(d)
    got = {"constants": {"SWITCH_RULINGS": {k: list(v) for k, v in sorted(getattr(Q, "SWITCH_RULINGS", {}).items())},
                         "SWITCH_CAPS": getattr(Q, "SWITCH_CAPS", None),
                         "BOX_QUIET_START_TIME": getattr(Q, "BOX_QUIET_START_TIME", None)}}
    for plat in ("pc", "box"):
        bp = os.path.join(d, "BUSY_%s.json" % plat)
        jdump(bp, {"format": "q2-busy/1", "platform": plat, "window_s": 5,
                   "runs": {"sg/B1/old_1": {"peak_cores": 1.5, "peak_ceil": 2, "windows": 3}}, "max_ceil": 2})
    saved = {k: getattr(Q, k, None) for k in ("PLATFORM", "BOX_QUIET_START_TIME", "machine_now")}
    try:
        Q.machine_now = lambda T: {"cores": 64, "mem_available_bytes": 10 ** 12, "how": "fixture"}
        for name, plat, bqs, fixture, on in (("fixture_off", "pc", True, True, False),
                                             ("fixture_on", "pc", True, True, True),
                                             ("test_pc_on", "pc", True, False, True),
                                             ("box_off", "box", True, True, False),
                                             ("box_on", "box", True, True, True),
                                             ("box_on_unquiet", "box", False, True, True),
                                             ("test_box_off", "box", True, False, False),
                                             ("test_box_on", "box", True, False, True)):
            Q.PLATFORM, Q.BOX_QUIET_START_TIME = plat, bqs
            bp = os.path.join(d, "BUSY_%s.json" % plat)
            pa = {"n": 2, "peak_run_bytes": 10 ** 8, "peak_from": "fixture", "busy_cores_per_run": 2,
                  "busy_from": {"path": bp, "sha256": T2.sha_f(bp)}, "selftest": "this"}
            plan = {"driver": {"parallel": pa}, "segments": [{"name": "sg", "time_limited": True},
                                                             {"name": "su", "time_limited": False}]}
            if on:
                # n_across_boards with post_off_inline, and busy_per_segment with each segment's own busy (12:0x)
                plan["driver"]["switches"] = dict(ALL_ON)
                pa["busy_by_segment"] = {s: {"busy_cores_per_run": 2, "busy_from": dict(pa["busy_from"])}
                                         for s in ("sg", "su")}
            if fixture:
                plan["fixture"] = "sw_gate"
            T = types.SimpleNamespace(plan=plan, workers={"n": 1, "read_k": 0}, fixture_run=fixture, out=d)
            try:
                rec = Q.parallel_gate(T)
                got[name] = {"ok": rec.get("ok"), "by_segment": dict(rec.get("by_segment") or {}),
                             "switches": rec.get("switches")}
            except Q.Stop as e:
                got[name] = {"stop": str(e)}
    finally:
        for k, v in saved.items():
            if v is not None:
                setattr(Q, k, v)
    if got["constants"] != exp["constants"]:
        msgs.append("the driver's constants %s, want %s" % (got["constants"], exp["constants"]))
    for name, w in exp["subs"].items():
        w = want(w)
        g = got.get(name) or {}
        if "by_segment" in w and g.get("by_segment") != w["by_segment"]:
            msgs.append("%s: by_segment %s, want %s (%s)" % (name, g.get("by_segment"), w["by_segment"], g))
        for s in ([w["stop_has"]] if isinstance(w.get("stop_has"), str) else w.get("stop_has") or []):
            if s not in g.get("stop", ""):
                msgs.append("%s: want a stop naming %r, have %s" % (name, s, g))
        if "switches" in w and g.get("switches") != w["switches"]:
            msgs.append("%s: GATE parallel.switches %s, want %s" % (name, g.get("switches"), w["switches"]))
    return got


def c_sw_gate_st(work, git, exp, msgs, src):
    """The coordinator 11-18 09:3x: a segment the 2.7.1 self-test does not run (RULES_GAPS 11-17 21:46, written for
    prime; in 1.11 S0href, reference and routing) runs at N = 1, as B4 does; with n_across_boards ON it takes the plan's
    N under the caps, and the segments the self-test runs still equal its N. parallel_gate in this process, 64 cores,
    W 1, a busy measurement of 2, segments s0, signoff and routing time_limited and prime untimed, a self-test GATE.json
    naming s0, prime and signoff (not routing):
      on_n2: a test on a stand-in box, n 2, the three switches ON (each segment's own busy cores), the self-test at
             N 2: accepted, routing at N 2; GATE.json parallel.n_from names each segment's source (routing: "plan")
      on_n9: the same at n 9 (the self-test's N 9 too): refused, routing named above the cap 8
      off_n2: the same test with no switch, the self-test as today (s0 and signoff at 1, prime 2): refused as today
      off_fixture: a fixture plan on the PC with no switch, the same self-test: accepted, routing at N 1, no n_from"""
    Q = load_driver(src)
    d = os.path.join(work, "sw_gate_st")
    os.makedirs(d)
    got = {}
    bp = {}
    for plat in ("pc", "box"):
        bp[plat] = os.path.join(d, "BUSY_%s.json" % plat)
        jdump(bp[plat], {"format": "q2-busy/1", "platform": plat, "window_s": 5,
                         "runs": {"s0/B1/old_1": {"peak_cores": 1.5, "peak_ceil": 2, "windows": 3}}, "max_ceil": 2})

    def selftest(name, by):
        p = os.path.join(d, "GATE_%s.json" % name)
        jdump(p, {"parallel": {"by_segment": by}, "workers": {"n": 1, "read_k": 0}})
        return {"path": p, "sha256": T2.sha_f(p)}
    st_on2 = selftest("on2", {"s0": 2, "prime": 2, "signoff": 2})
    st_on9 = selftest("on9", {"s0": 9, "prime": 9, "signoff": 9})
    st_off = selftest("off", {"s0": 1, "prime": 2, "signoff": 1})
    saved = {k: getattr(Q, k, None) for k in ("PLATFORM", "BOX_QUIET_START_TIME", "machine_now")}
    try:
        Q.machine_now = lambda T: {"cores": 64, "mem_available_bytes": 10 ** 12, "how": "fixture"}
        Q.BOX_QUIET_START_TIME = True
        for name, plat, n, st, on, fixture in (("on_n2", "box", 2, st_on2, True, False),
                                               ("on_n9", "box", 9, st_on9, True, False),
                                               ("off_n2", "box", 2, st_off, False, False),
                                               ("off_fixture", "pc", 2, st_off, False, True)):
            Q.PLATFORM = plat
            pa = {"n": n, "peak_run_bytes": 10 ** 8, "peak_from": "fixture", "busy_cores_per_run": 2,
                  "busy_from": {"path": bp[plat], "sha256": T2.sha_f(bp[plat])}, "selftest": dict(st)}
            plan = {"driver": {"parallel": pa}, "segments": [
                {"name": "s0", "time_limited": True}, {"name": "prime", "time_limited": False},
                {"name": "signoff", "time_limited": True}, {"name": "routing", "time_limited": True}]}
            if on:
                # n_across_boards with post_off_inline, and busy_per_segment with each segment's own busy (12:0x)
                plan["driver"]["switches"] = dict(ALL_ON)
                pa["busy_by_segment"] = {s["name"]: {"busy_cores_per_run": 2, "busy_from": dict(pa["busy_from"])}
                                         for s in plan["segments"]}
            if fixture:
                plan["fixture"] = "sw_gate_st"
            T = types.SimpleNamespace(plan=plan, workers={"n": 1, "read_k": 0}, fixture_run=fixture, out=d)
            try:
                rec = Q.parallel_gate(T)
                got[name] = {"ok": rec.get("ok"), "by_segment": dict(rec.get("by_segment") or {}),
                             "n_from": rec.get("n_from"), "switches": rec.get("switches")}
            except Q.Stop as e:
                got[name] = {"stop": str(e)}
    finally:
        for k, v in saved.items():
            if v is not None:
                setattr(Q, k, v)
    for name, w in exp["subs"].items():
        w = want(w)
        g = got.get(name) or {}
        for k in ("by_segment", "n_from", "switches"):
            if k in w and g.get(k) != w[k]:
                msgs.append("%s: %s %s, want %s (%s)" % (name, k, g.get(k), w[k], g))
        for s in ([w["stop_has"]] if isinstance(w.get("stop_has"), str) else w.get("stop_has") or []):
            if s not in g.get("stop", ""):
                msgs.append("%s: want a stop naming %r, have %s" % (name, s, g))
    return got


def c_sw_gate_nbs(work, git, exp, msgs, src):
    """The coordinator 11-18 12:0x (the checker's 乙4 and 乙5): driver.parallel.n_by_segment {segment: N}, read only with
    n_across_boards ON, each 1 to 8, a segment not named at driver.parallel.n; the segments the self-test runs still
    equal its N; with n_across_boards ON every segment at N > 1 has its own measured busy cores (busy_per_segment ON,
    busy_by_segment) and the CPU bound is that segment's. parallel_gate in this process, a test on a stand-in box, 64
    cores, W 1, Q's 1.11 shape: S0, S0href, reference, signoff and routing time_limited, prime untimed; the self-test ran
    S0 8, prime 1, signoff 8; n 8, n_by_segment S0href 6, reference 2, prime 1, routing 2; every segment at N > 1 with
    its own busy 4; the three switches ON:
      q111: accepted, every segment at its N; GATE.json parallel.n_from "self-test" or "n_by_segment"
      plan_n: routing not named in n_by_segment: at n (8), n_from "plan"
      st_differs: n_by_segment names signoff 6 (the self-test ran it at 8): refused, naming signoff
      no_own: routing without busy cores of its own: refused, naming routing
      own_cpu: routing's own busy 76 (D's measured prime DRC peak): 2 x 76 + 1 above 64 - 2, refused naming routing
      nbs9: n_by_segment names routing 9: refused, above the cap 8"""
    Q = load_driver(src)
    d = os.path.join(work, "sw_gate_nbs")
    os.makedirs(d)

    def busy(k):
        p = os.path.join(d, "BUSY_box_%d.json" % k)
        jdump(p, {"format": "q2-busy/1", "platform": "box", "window_s": 5,
                  "runs": {"S0/B1/old_1": {"peak_cores": k - 0.5, "peak_ceil": k, "windows": 3}}, "max_ceil": k})
        return {"path": p, "sha256": T2.sha_f(p)}
    b4, b76 = busy(4), busy(76)
    stp = os.path.join(d, "GATE_selftest.json")
    jdump(stp, {"parallel": {"by_segment": {"S0": 8, "prime": 1, "signoff": 8}}, "workers": {"n": 1, "read_k": 0}})
    st = {"path": stp, "sha256": T2.sha_f(stp)}
    segs = (("S0", True), ("S0href", True), ("reference", True), ("prime", False), ("signoff", True), ("routing", True))
    got = {}
    saved = {k: getattr(Q, k, None) for k in ("PLATFORM", "BOX_QUIET_START_TIME", "machine_now")}
    try:
        Q.machine_now = lambda T: {"cores": 64, "mem_available_bytes": 10 ** 12, "how": "fixture"}
        Q.PLATFORM, Q.BOX_QUIET_START_TIME = "box", True
        for name in ("q111", "plan_n", "st_differs", "no_own", "own_cpu", "nbs9"):
            nbs = {"S0href": 6, "reference": 2, "prime": 1, "routing": 2}
            if name == "plan_n":
                del nbs["routing"]
            elif name == "st_differs":
                nbs["signoff"] = 6
            elif name == "nbs9":
                nbs["routing"] = 9
            own = {s: {"busy_cores_per_run": 4, "busy_from": dict(b4)} for s, _ in segs if nbs.get(s, 8) > 1}
            if name == "no_own":
                del own["routing"]
            elif name == "own_cpu":
                own["routing"] = {"busy_cores_per_run": 76, "busy_from": dict(b76)}
            pa = {"n": 8, "n_by_segment": nbs, "peak_run_bytes": 10 ** 8, "peak_from": "fixture",
                  "busy_cores_per_run": 4, "busy_from": dict(b4), "selftest": dict(st), "busy_by_segment": own}
            plan = {"driver": {"parallel": pa, "switches": dict(ALL_ON)},
                    "segments": [{"name": s, "time_limited": tl} for s, tl in segs]}
            T = types.SimpleNamespace(plan=plan, workers={"n": 1, "read_k": 0}, fixture_run=False, out=d)
            try:
                rec = Q.parallel_gate(T)
                got[name] = {"ok": rec.get("ok"), "by_segment": dict(rec.get("by_segment") or {}),
                             "n_from": rec.get("n_from"),
                             "busy_by_segment": {s: (v or {}).get("busy_cores_per_run")
                                                 for s, v in (rec.get("busy_by_segment") or {}).items()} or None}
            except Q.Stop as e:
                got[name] = {"stop": str(e)}
    finally:
        for k, v in saved.items():
            if v is not None:
                setattr(Q, k, v)
    for name, w in exp["subs"].items():
        w = want(w)
        g = got.get(name) or {}
        for k in ("by_segment", "n_from", "busy_by_segment"):
            if k in w and g.get(k) != w[k]:
                msgs.append("%s: %s %s, want %s (%s)" % (name, k, g.get(k), w[k], g))
        for s in ([w["stop_has"]] if isinstance(w.get("stop_has"), str) else w.get("stop_has") or []):
            if s not in g.get("stop", ""):
                msgs.append("%s: want a stop naming %r, have %s" % (name, s, g))
    return got


# ------------------------------------------------------------------------------------------------------------------
# part c: BOX_QUIET_START_TIME's two halves on Linux, a stand-in /proc (in this process)

class FakeProc:
    """a stand-in Linux /proc for one module: snapshots {pid: (ppid, session, cpu ticks, starttime or None, state, name,
    [children])}; snap(i) switches the snapshot served. starttime None: a stat line too short to hold field 22. 100
    ticks a second; load1 0.5"""

    def __init__(self, snaps):
        self.snaps, self.i, self.kills = snaps, 0, []

    def cur(self):
        return self.snaps[min(self.i, len(self.snaps) - 1)]

    def stat_line(self, pid):
        pp, sid, ticks, start, state, name, _ = self.cur()[pid]
        f = [state, pp, pid, sid, 0, -1, 0, 0, 0, 0, 0, ticks, 0, 0, 0, 20, 0, 1, 0]
        if start is not None:
            f += [start, 0, 0]
        return "%d (%s) %s\n" % (pid, name, " ".join(str(x) for x in f))

    def open(self, p, mode="r", *a, **k):
        s = str(p).replace("\\", "/")
        m = re.fullmatch(r"/proc/(\d+)/stat", s)
        if m:
            pid = int(m.group(1))
            if pid not in self.cur():
                raise FileNotFoundError(s)
            t = self.stat_line(pid)
            return io.BytesIO(t.encode("ascii")) if "b" in mode else io.StringIO(t)
        m = re.fullmatch(r"/proc/(\d+)/task/(\d+)/children", s)
        if m:
            pid = int(m.group(1))
            if pid not in self.cur():
                raise FileNotFoundError(s)
            t = " ".join(str(c) for c in self.cur()[pid][6]) + " "
            return io.BytesIO(t.encode("ascii")) if "b" in mode else io.StringIO(t)
        raise FileNotFoundError(s)

    def os(self, me, my_sid):
        fake = self

        class O:
            name = "posix"
            sep = "/"
            path = os.path

            @staticmethod
            def listdir(p):
                s = str(p).replace("\\", "/")
                if s == "/proc":
                    return [str(x) for x in fake.cur()] + ["self", "stat"]
                m = re.fullmatch(r"/proc/(\d+)/task", s)
                if m and int(m.group(1)) in fake.cur():
                    return [m.group(1)]
                raise FileNotFoundError(s)

            @staticmethod
            def sysconf(k):
                return 100

            @staticmethod
            def getloadavg():
                return (0.5, 0.5, 0.5)

            @staticmethod
            def getpid():
                return me

            @staticmethod
            def getsid(p):
                return my_sid

            @staticmethod
            def kill(pid, sig):
                fake.kills.append([pid, int(sig)])

            @staticmethod
            def waitpid(pid, opt):
                return (0, 0)

            WNOHANG = 1

            def __getattr__(self, k):
                return getattr(os, k)
        return O()


def patched(mod, values, fn):
    saved = {k: mod.__dict__.get(k, KeyError) for k in values}
    try:
        for k, v in values.items():
            setattr(mod, k, v)
        return fn()
    finally:
        for k, v in saved.items():
            if v is KeyError:
                mod.__dict__.pop(k, None)
            else:
                setattr(mod, k, v)


def c_sw_c_quiet(work, git, exp, msgs, judge):
    """box/quiet.py (--judge's) on a stand-in Linux /proc: the driver D 501 (start 1000) runs R 601 (start 1100), whose
    child is G 701 (start 1200). Foreign: 801 names 601 as parent but started at 900, before R (601 was another
    process then: a reused pid); 803 names D as parent but its stat has no field 22 (no start time: the chain breaks);
    805 is D's child in the first snapshot (start 1300) and in the second a foreign process at that pid (start 5000,
    parent 1): a pid reused inside the window, born in it, all its CPU time counted. Each foreign process uses 1.5 cores
    in the window. tree(501, a, b) is {501, 601, 701}; the sample has own 3, 801, 803 and 805 among top, not quiet"""
    path = os.path.join(judge, "box", "quiet.py")
    spec = importlib.util.spec_from_file_location("quiet_sw", path)
    quiet = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(quiet)
    a = {501: (1, 501, 100, 1000, "S", "python3", [601, 803, 805]), 601: (501, 601, 100, 1100, "S", "python3", [701]),
         701: (601, 601, 100, 1200, "S", "pcbr", []), 801: (601, 801, 100, 900, "S", "stress", []),
         803: (501, 803, 100, None, "S", "stress", []), 805: (501, 805, 100, 1300, "S", "python3", [])}
    b = dict(a)
    for pid in (801, 803):
        v = list(a[pid])
        v[2] += 750                     # 1.5 cores over the 5 s window
        b[pid] = tuple(v)
    b[805] = (1, 805, 750, 5000, "S", "stress", [])     # reused inside the window: 7.5 s of CPU, all the window's
    b[501] = (1, 501, 100, 1000, "S", "python3", [601, 803])
    fp = FakeProc([a, b])
    pc = [100.0]

    class Clock:
        def __getattr__(self, k):
            return getattr(time, k)

        @staticmethod
        def sleep(s):
            fp.i = 1

        @staticmethod
        def perf_counter():
            pc[0] += 5.0
            return pc[0] - 5.0

    fo = fp.os(501, 501)

    def go():
        snaps = [quiet._posix_snapshot()]
        fp.i = 1
        snaps.append(quiet._posix_snapshot())
        fp.i = 0
        own = sorted(quiet.tree(501, *snaps))
        s = quiet.sample(5.0, 501)
        return own, s
    try:
        own, s = patched(quiet, {"os": fo, "open": fp.open, "time": Clock()}, go)
    except Exception as e:  # noqa: BLE001
        msgs.append("quiet.py on the stand-in /proc raised %r" % (e,))
        return {"quiet_sha256": T2.sha_f(path)}
    top = sorted(p["pid"] for p in s.get("top") or [] if p.get("cores", 0) > 0.5)
    got = {"quiet_sha256": T2.sha_f(path), "own": own, "sample_own": s.get("own"), "top_over_half": top,
           "ok": s.get("ok")}
    for k in ("own", "sample_own", "top_over_half", "ok"):
        if got[k] != exp[k]:
            msgs.append("%s: %s, want %s" % (k, got[k], exp[k]))
    return got


def c_sw_c_driver(work, git, exp, msgs, src):
    """the driver's own half (posix_left, posix_kill_same, kill_run) on a stand-in Linux /proc: the driver 501 (session
    501) runs R 601 (session 601, its start 1100 recorded at its launch) with child 701 (session 601, start 1200); 702 is
    in R's session but started at 1050, before R (a pid given again): not R's. posix_left(601) is 601 and 701 with their
    start times. Then 701 ends and its pid is given to another process (start 3000) before the kill: kill_run sends
    SIGKILL to 601 only (posix_kill_same checks each start time) and Popen.kill to the main process"""
    Q = load_driver(src)
    a = {501: (1, 501, 100, 1000, "S", "python3", [601, 702]), 601: (501, 601, 100, 1100, "S", "python3", [701]),
         701: (601, 601, 100, 1200, "S", "pcbr", []), 702: (501, 601, 100, 1050, "S", "python3", [])}
    b = dict(a)
    b[701] = (601, 601, 100, 3000, "S", "stress", [])
    fp = FakeProc([a, b])
    fo = fp.os(501, 501)
    T = types.SimpleNamespace(lk=threading.Lock(), jobs={1: 601}, job_start={601: 1100}, test_nokill=False,
                              log=lambda *x: None)
    popen_kills = []
    P = types.SimpleNamespace(pid=601, kill=lambda: popen_kills.append(601))

    def go():
        left = Q.posix_left(T, 601, with_start=True)
        fp.i = 1                        # 701 ended; its pid now another process
        same = [Q.posix_kill_same(701, 1200), Q.posix_kill_same(601, 1100)]
        fp.kills.clear()
        fp.i = 0
        lst = Q.posix_left(T, 601, with_start=True)
        fp.i = 1
        for c_, t_ in reversed(lst):    # kill_run's own loop, the listing taken before 701's pid was given again
            Q.posix_kill_same(c_, t_)
        k_after = list(fp.kills)
        return left, same, k_after
    sig = types.SimpleNamespace(SIGKILL=9)
    try:
        left, same, k_after = patched(Q, {"os": fo, "open": fp.open, "signal": sig, "IS_WIN": False}, go)
    except Exception as e:  # noqa: BLE001
        import traceback
        msgs.append("the driver's posix_left / posix_kill_same on the stand-in /proc raised %r %s" % (
            e, traceback.format_exc()[-800:]))
        return None
    fp.kills.clear()
    fp.i = 0                            # kill_run itself, nothing reused: the listed tree (child first) and the Popen

    def go2():
        Q.kill_run(T, None, P)
        return list(fp.kills)
    try:
        k_run = patched(Q, {"os": fo, "open": fp.open, "signal": sig, "IS_WIN": False}, go2)
    except Exception as e:  # noqa: BLE001
        msgs.append("kill_run on the stand-in /proc raised %r" % (e,))
        k_run = None
    got = {"posix_left": [list(x) for x in left], "kill_same": same, "kills_after_reuse": k_after,
           "kill_run": k_run, "popen_kill": popen_kills}
    for k in ("posix_left", "kill_same", "kills_after_reuse", "kill_run", "popen_kill"):
        if got[k] != exp[k]:
            msgs.append("%s: %s, want %s" % (k, got[k], exp[k]))
    return got


# ------------------------------------------------------------------------------------------------------------------
# part off: the existing cases, the base driver and this one, OFF

def norm_json(x, subs):
    """x with every string's substrings subs[i][0] replaced by subs[i][1] (paths, the driver's own sha256)"""
    if isinstance(x, dict):
        return {norm_json(k, subs): norm_json(v, subs) for k, v in x.items()}
    if isinstance(x, list):
        return [norm_json(v, subs) for v in x]
    if isinstance(x, str):
        for a, b in subs:
            x = x.replace(a, b)
        return x
    return x


def leaves(x, path=""):
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            out.update(leaves(v, "%s/%s" % (path, k)))
        return out or {path: {}}
    if isinstance(x, list):
        out = {}
        for i, v in enumerate(x):
            out.update(leaves(v, "%s/%d" % (path, i)))
        return out or {path: []}
    return {path: x}


def run_suite(src, work, git, judge, cases):
    """test_q2drive.py of the folder src (its driver files committed in each case) over cases; -> RESULTS.json"""
    py = sys.executable
    cmd = [py, "-I", "-B", os.path.join(src, "test_q2drive.py"), "--work", work, "--git", git, "--judge", judge]
    for c in cases:
        cmd += ["--case", c]
    with open(work + ".log", "w", encoding="utf-8") as fo:
        rc = subprocess.run(cmd, stdout=fo, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
    return rc, jload(os.path.join(work, "RESULTS.json")) or {}


def out_files(case_dir):
    """{relative name: parsed content} of what part off compares under one case dir: every out dir's DECISION.json,
    GATE.json, every STATE.json, SCHEDULE.jsonl's run order (start lines: seg, board, arm, k, spacer, traced), and the
    order of the end lines"""
    res = {}
    if not os.path.isdir(case_dir):
        return res
    for o in sorted(os.listdir(case_dir)):
        od = os.path.join(case_dir, o)
        if not (o == "out" or o.startswith("out_")) or not os.path.isdir(od):
            continue
        for n in OFF_FILES:
            if os.path.isfile(os.path.join(od, n)):
                res["%s/%s" % (o, n)] = jload(os.path.join(od, n))
        rd = os.path.join(od, "runs")
        for root, _, files in os.walk(rd):
            if "STATE.json" in files:
                rel = os.path.relpath(os.path.join(root, "STATE.json"), od).replace("\\", "/")
                res["%s/%s" % (o, rel)] = jload(os.path.join(root, "STATE.json"))
        ev = sched(od)
        res["%s/SCHEDULE.starts" % o] = [[e.get(k) for k in ("seg", "board", "arm", "k", "spacer", "traced")]
                                        for e in ev if e.get("ev") == "start"]
        res["%s/SCHEDULE.ends" % o] = [[e.get(k) for k in ("seg", "board", "arm", "k")] for e in ev if e.get("ev") == "end"]
        # each board's own run order (its spacers aside: made when no other board had a run left, so with N > 1 they
        # depend on how far the others were, and DECISION.json drops them too)
        bb = {}
        for e in ev:
            if e.get("ev") == "start" and not e.get("spacer"):
                bb.setdefault(str(e.get("board")), []).append([e.get(k) for k in ("seg", "arm", "k", "traced")])
        res["%s/SCHEDULE.by_board" % o] = bb
    return res


def base_src(base, work):
    """the folder the base runs (A1, A2) take: --base itself, or where its fakeseg.py is FAKESEG_PRE a copy of it in
    <work>/off_base_src with this folder's fakeseg.py (kit D4) -> (folder, {sha256, overlaid})"""
    import shutil
    f = os.path.join(base, *FAKESEG_REL)
    have = T2.sha_f(f) if os.path.isfile(f) else None
    if have != FAKESEG_PRE:
        return base, {"sha256": have, "overlaid": False}
    dst = os.path.join(work, "off_base_src")
    shutil.copytree(base, dst, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(os.path.join(HERE, *FAKESEG_REL), os.path.join(dst, *FAKESEG_REL))
    return dst, {"sha256": have, "overlaid": True, "with": T2.sha_f(os.path.join(HERE, *FAKESEG_REL))}


def known_b(files):
    """KNOWN_B: in each of B's DECISION.json whose "dropped" lists "start_load" while A1's does not, that one entry
    taken out (in place) -> the files it was taken from"""
    key, entry, _why = KNOWN_B
    out = []
    for fn in sorted(files["B"]):
        if not fn.endswith("DECISION.json"):
            continue
        db, da = files["B"].get(fn), files["A1"].get(fn)
        if not (isinstance(db, dict) and isinstance(da, dict) and isinstance(db.get(key), list)
                and isinstance(da.get(key), list)):
            continue
        if entry in db[key] and entry not in da[key]:
            lst = list(db[key])
            lst.remove(entry)           # exactly one entry: a second one would still differ
            files["B"][fn] = dict(db, **{key: lst})
            out.append(fn)
    return out


def known_added(files):
    """KNOWN_ADDED: in each of B's GATE.json whose "parallel" has "mem_parts" while A1's GATE.json has none, that
    field taken out (in place) -> the files it was taken from"""
    key, field, _why = KNOWN_ADDED
    out = []
    for fn in sorted(files["B"]):
        if not fn.endswith("GATE.json"):
            continue
        gb, ga = files["B"].get(fn), files["A1"].get(fn)
        if not (isinstance(gb, dict) and isinstance(ga, dict) and isinstance(gb.get(key), dict)
                and field in gb[key]):
            continue
        if isinstance(ga.get(key), dict) and field in ga[key]:
            continue
        files["B"][fn] = dict(gb, **{key: {k: v for k, v in gb[key].items() if k != field}})
        out.append(fn)
    return out


def c_sw_off(work, git, exp, msgs, judge, base, cases, off_from=None, base_from=None):
    """OFF = today: the existing cases run with the base driver twice (A1, A2) and with this driver once (B), each in
    its own work dir. Per case, every compared file's leaves (work dirs, the suite's own folder, the case's jenv_id and
    the sha256 of each driver file, q2drive.py, q2cmp.py, ..., normalised; the case's JENV.json is compared too) of B
    equal A1's, but at leaf paths where A1 and A2 differ too (noise: times, pids, the machine's memory, git commit
    ids). The run order allows no noise: each board's own order always; the order across boards where the out dir ran
    at N 1 (GATE.json parallel.n_most), since with N > 1 it follows which run ends first on the base too. DECISION.json
    allows no noise but a leaf that is a git id or sha256 (40 or 64 hex digits) in both A1 and A2 and differs between
    them: each case makes its repos and commits anew, so the driver's commit and plan_sha256_serial (the plan names the
    case's folder and its trees' commits) differ from run to run on the base itself. Kit D4 (the coordinator 11-18
    16:3x, the guard on): the base runs take base_src (--base, its stand-in fakeseg.py this folder's where it is
    FAKESEG_PRE), and B's DECISION.json is compared with exactly one known entry out (KNOWN_B: "start_load" in
    "dropped", q2load 12f544b), named in the case's known_b. R156 (the director 11-19 15:2x): B's GATE.json is compared
    with one field added on purpose taken out (KNOWN_ADDED: parallel.mem_parts, R153, where A1's has none; its values
    not compared), named in the case's known_added. off_from: the suites' outputs of an earlier part off (its
    off_A1, off_A2, off_B), compared again instead of run again; base_from: an earlier part off's work dir whose base
    runs (off_A1, off_A2: the same --base and cases) are compared again, B run anew"""
    sha = {"A1": T2.sha_f(os.path.join(base, "q2drive.py")), "A2": T2.sha_f(os.path.join(base, "q2drive.py")),
           "B": T2.sha_f(os.path.join(HERE, "q2drive.py"))}
    # every driver file's own sha256 (q2cmp.py's too), each to <its name>, as q2drive.py's
    fsha = {t: [(T2.sha_f(os.path.join(s, n)), "<%s>" % n) for n in T2.DRIVER_FILES if os.path.isfile(os.path.join(s, n))]
            for t, s in (("A1", base), ("A2", base), ("B", HERE))}
    if off_from or base_from:
        bsrc, bfs = base, {"overlaid": None, "from": off_from or base_from}
    else:
        bsrc, bfs = base_src(base, work)
    # the base's suite folder as the runs named it: --base, or the copy (here, or that of the earlier part off)
    bdirs = [os.path.join(off_from or base_from or work, "off_base_src"), base]
    res, got = {}, {"driver_sha256": {"base": sha["A1"], "this": sha["B"]}, "cases": {}, "off_from": off_from,
                    "base_from": base_from, "base_fakeseg": bfs, "known_b": "%s %r: %s" % KNOWN_B,
                    "known_added": "%s.%s: %s" % KNOWN_ADDED}
    for tag, src in (("A1", bsrc), ("A2", bsrc), ("B", HERE)):
        if off_from or (base_from and tag != "B"):
            w = os.path.join(off_from or base_from, "off_%s" % tag)
            rc, R = None, jload(os.path.join(w, "RESULTS.json")) or {}
            if not R:
                msgs.append("%s: no RESULTS.json in %s" % (tag, w))
        else:
            w = os.path.join(work, "off_%s" % tag)
            rc, R = run_suite(src, w, git, judge, cases)
        res[tag] = (w, rc, R)
        got["rc_%s" % tag] = rc
    for name in cases:
        g, files = {}, {}
        for tag in ("A1", "A2", "B"):
            w = res[tag][0]
            # the suite's own folder (its fixtures: the KiCad config template, the sampler) is named in GATE.json and in
            # the case's JENV.json, whose sha256 is jenv_id: both normalised; JENV.json itself is compared
            subs = [(w, "<W>"), (w.replace("\\", "/"), "<W>"), (w.replace("\\", "\\\\"), "<W>"), (sha[tag], "<Q2DRIVE>")]
            subs += fsha[tag]
            for sd in (bdirs if tag != "B" else [HERE]):
                subs += [(sd, "<SRC>"), (sd.replace("\\", "/"), "<SRC>"), (sd.replace("\\", "\\\\"), "<SRC>")]
            jp = os.path.join(w, name, "JENV.json")
            if os.path.isfile(jp):
                subs.append((T2.sha_f(jp), "<JENV_ID>"))
            files[tag] = norm_json(out_files(os.path.join(w, name)), subs)
            if os.path.isfile(jp):
                files[tag]["JENV.json"] = norm_json(jload(jp), subs)
            r = ((res[tag][2].get("cases") or {}).get(name) or {})
            files[tag]["@ok"] = r.get("ok")
            files[tag]["@got"] = norm_json(r.get("got"), subs)
        ok_all = all(files[t]["@ok"] for t in files)
        if not ok_all:
            msgs.append("%s: the case itself: %s" % (name, {t: files[t]["@ok"] for t in files}))
        kb = known_b(files)
        ka = known_added(files)
        names = sorted(set(files["A1"]) | set(files["B"]))
        diffs, noise_n, dec_ids, dec_bad, interleave = [], 0, [], 0, []
        hexid = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
        for fn in names:
            if fn in ("@ok",):
                continue
            la, la2, lb = (leaves(files[t].get(fn)) for t in ("A1", "A2", "B"))
            noise = {p for p in set(la) | set(la2) if la.get(p, "<none>") != la2.get(p, "<none>")}
            # a timing (a case's or a run's elapsed seconds, e.g. RESULTS got's workers_same /0/s) is noise even where
            # the two base runs happen to agree on it
            noise |= {p for p in set(la) | set(la2) | set(lb) if p.rsplit("/", 1)[-1] in TIMING_KEYS}
            noise_n += len(noise)
            n_most = ((files["A1"].get(fn.split("/")[0] + "/GATE.json") or {}).get("parallel") or {}).get("n_most") or 1
            if fn.endswith("SCHEDULE.by_board"):
                noise = set()           # each board's run order: no noise allowed
            elif fn.endswith("SCHEDULE.starts") or fn.endswith("SCHEDULE.ends"):
                if n_most > 1:
                    # with N > 1 the order across boards follows which run ends first, on the base too (parallel_same's
                    # out_n3 in A1 and A2): each board's own order (SCHEDULE.by_board) is compared instead
                    interleave.append(fn)
                    continue
                noise = set()           # N 1: the run order, no noise allowed
            elif fn.endswith("DECISION.json"):
                # the decision: no noise but a run's own ids (its commits, its plan's sha256)
                noise = {p for p in noise if all(isinstance(x.get(p), str) and hexid.fullmatch(x[p]) for x in (la, la2))}
                dec_ids += ["%s:%s" % (fn, p) for p in sorted(noise)]
            bad = sorted(p for p in set(la) | set(lb) if la.get(p, "<none>") != lb.get(p, "<none>") and p not in noise)
            if bad:
                dec_bad += fn.endswith("DECISION.json")
                diffs.append({"file": fn, "leaves": bad[:6], "a1": [la.get(p) for p in bad[:3]],
                              "b": [lb.get(p) for p in bad[:3]]})
        g = {"files": len(names) - 2, "noise_leaves": noise_n, "differ": diffs[:5], "ok_all": ok_all,
             "decision_same": not dec_bad, "decision_run_ids": sorted(set(dec_ids)),
             "order_by_board_only": interleave, "known_b": kb, "known_added": ka}
        got["cases"][name] = g
        if diffs:
            msgs.append("%s: this driver OFF differs from the base outside the noise: %s" % (name, diffs[:3]))
    return got


# ------------------------------------------------------------------------------------------------------------------

PARTS = {"refuse": ("sw_refused",), "on": ("sw_a_on", "sw_b_on", "sw_ab_on", "sw_d_on", "sw_lock"),
         "gate": ("sw_gate", "sw_gate_d", "sw_gate_st", "sw_gate_nbs"), "c": ("sw_c_quiet", "sw_c_driver"),
         "off": ("sw_off",)}


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--git", required=True)
    ap.add_argument("--judge", required=True, help="the folder holding the judge files (JUDGE_FILES)")
    ap.add_argument("--driver-src", default=HERE, help="the folder whose driver files the cases run (default this one)")
    ap.add_argument("--base", help="part off: the base driver's q2 folder (its test_q2drive.py and driver files)")
    ap.add_argument("--quiet-judge", help="part c: the judge folder whose box/quiet.py is tested (default --judge): the "
                                          "one the box runs (link1 / link2)")
    ap.add_argument("--part", action="append")
    ap.add_argument("--case", action="append", help="part off: the existing cases (default OFF_CASES)")
    ap.add_argument("--off-from", help="part off: an earlier part off's work dir; its suites' outputs are compared again")
    ap.add_argument("--only", action="append", help="run only these cases of the parts named (e.g. sw_lock)")
    ap.add_argument("--off-base-from", help="part off: an earlier part off's work dir (the same --base and cases); its "
                                            "base runs off_A1 and off_A2 are compared again, this driver's B runs anew")
    a = ap.parse_args(argv[1:])
    work = os.path.abspath(a.work)
    if os.path.exists(work):
        raise SystemExit("exists: %s" % work)
    os.makedirs(work)
    T2.JUDGE = os.path.abspath(a.judge)
    src = os.path.abspath(a.driver_src)
    T2.HERE = src                       # commit_plan copies the driver files from here
    EXP = jload(os.path.join(FXD, "EXPECTED_SWITCH.json"))
    parts = a.part or ["refuse", "on", "gate", "c"]
    res, nfail = {}, 0
    for part in parts:
        for name in PARTS[part]:
            if a.only and name not in a.only:
                continue
            msgs, t0 = [], time.time()
            try:
                if name == "sw_gate":
                    got = c_sw_gate(work, a.git, EXP[name], msgs, src)
                elif name == "sw_gate_d":
                    got = c_sw_gate_d(work, a.git, EXP[name], msgs, src)
                elif name == "sw_gate_st":
                    got = c_sw_gate_st(work, a.git, EXP[name], msgs, src)
                elif name == "sw_gate_nbs":
                    got = c_sw_gate_nbs(work, a.git, EXP[name], msgs, src)
                elif name == "sw_c_quiet":
                    got = c_sw_c_quiet(work, a.git, EXP[name], msgs, os.path.abspath(a.quiet_judge or a.judge))
                elif name == "sw_c_driver":
                    got = c_sw_c_driver(work, a.git, EXP[name], msgs, src)
                elif name == "sw_off":
                    if not a.base:
                        raise SystemExit("part off needs --base")
                    got = c_sw_off(work, a.git, EXP[name], msgs, T2.JUDGE, os.path.abspath(a.base),
                                   a.case or list(OFF_CASES), a.off_from and os.path.abspath(a.off_from),
                                   a.off_base_from and os.path.abspath(a.off_base_from))
                else:
                    got = globals()["c_" + name](work, a.git, EXP[name], msgs)
            except Exception as e:  # noqa: BLE001  (a fault is a failed case, with its traceback)
                import traceback
                msgs += ["exception: %r" % e, traceback.format_exc()[-2500:]]
                got = None
            res[name] = {"ok": not msgs, "msgs": msgs, "got": got, "s": round(time.time() - t0, 1)}
            print("%s %s (%.1f s)" % ("PASS" if not msgs else "FAIL", name, time.time() - t0), flush=True)
            for m in msgs:
                print("   " + m, flush=True)
            nfail += bool(msgs)
    with open(os.path.join(work, "RESULTS_SWITCH.json"), "w", encoding="utf-8") as f:
        json.dump({"cases": res, "driver_src": src, "driver_sha256": T2.sha_f(os.path.join(src, "q2drive.py")),
                   "judge": T2.JUDGE}, f, indent=1)
    print("cases %d, failed %d" % (len(res), nfail), flush=True)
    return 0 if nfail == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
