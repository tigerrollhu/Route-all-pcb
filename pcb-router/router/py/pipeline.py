"""Per-board orchestrator S0 -> S6 (ARCH §1.1, §5.1). Owner: D.

  venv python pipeline.py <orig.kicad_pcb> <workdir> [--id ID] [--pcbr EXE] [--threads N]
                          [--from-stage S0|S3|S5|S6] [--force]

The human reference (judge repo pcb-family\\judge_freeze\\JUDGE_MERGED.md 1.1, 1.8): a judge dir that holds the pin's
seal (PIN.json, written by the bench when it seeds the board's pinned files) is checked file by file against the
seal, S0j and S0h do not run, and the sign-off reads the pinned files only. Under PCB_JENV (a scored run's
environment, judge repo box\\run_set.py) a judge dir without a seal is refused. Without either (a dev run) S0j, S0h
and the sign-off's reference run as before. The Freerouting cache (runs\\fr_pcbworld) is never read.

Stages (M1): S0 ingest (A: py\\ingest.py under KiCad python; writes board.pcbr, human.routes,
human_stats.json, bare.kicad_pcb), S0h human trim (`pcbr opt` on human.routes: the like-for-like WL
of criterion 3), S3 detail (C: `pcbr detail`), S5 opt (D: `pcbr opt`), S6 sign-off (D: signoff.py).
S1, S2, S4 are not part of M1.

Leak-free by default (coordinator 11-14, HUMAN_REF below): no routing decision of S5 or of this file reads
the human board's numbers; PCBR_HUMAN_REF=1 restores the old behaviour, for measurement only. S0 is A's
guarded S0 (ingest.py 9940c9c): `strip` the human board into <wd>\\input, `one` on the stripped input (+
`fill`); the judge side S0j (`ref`: human.routes, human_stats.json, the judge's board.pcbr) and S0h write to
ingest.judge_dir_for(wd) (<root>\\judge\\<id> for <root>\\boards\\<id>), which signoff reads; every router
process (S3, S5, the repair loop) passes ingest.check_router_call first, with judge-side variables dropped
from its environment. h_retry (reads the human's numbers) runs only under PCBR_HUMAN_REF=1.

Vias forbidden where the human has none (ARCH §4.3; PCBR_HUMAN_REF=1 only, A's S0): S0 writes vcap 0 on
such boards; when S3 leaves nets open, those nets get vcap -1 in board_v.pcbr and S3 is re-run once
(criterion 1 ranks above criterion 3).

Resume: every stage records a signature (pcbr.exe and input files: size + mtime) in stages.json and
is skipped when the signature is unchanged and its outputs exist; --from-stage forces that stage and
all later ones; --force re-runs everything. row.json is the S6 result (harness\\evaluate.py fields +
criterion extras); pipeline.json holds stage times, exit codes and the RESULT lines.

Importable: run_board(orig, workdir, **opts) -> row dict (for py\\bench.py).

M2 additions:
- stage limits by board size: multilayer boards and two-layer boards above LARGE_2L_PADS pads get
  LIMITS_M (<= 10 min per board in total, PW-M); on two-layer boards S5 gets what S3 left of the
  60 s (15..30 s), on the others, when S3 left nets open, what is left of the 600 s after S6's
  reserve; --limits S3=300,S5=90 overrides single stages;
- S1 subset (py\\plan_nets.py, PCBR_HUMAN_REF=1 only): classes and their rules, budgets, and the via
  price adapted to the S3 result (ARCH §4.3), passed to S5 as PCBR_LAMBDA_NM; plan.json in the work dir
  (leak-free: PCBR_LAMBDA_NM = LAMBDA_FREE_MM);
- S6 repair loop (ARCH §1.1, at most 3 loops): when sign-off finds open nets or DRC errors of our copper
  (HUMAN_REF: excess DRC errors over the human board), the nets named by KiCad (unconnected items, items
  of those errors) are handed back to
  `pcbr opt` (copper of DRC nets removed, open nets keep theirs) and signed off again; the best
  result is kept; the loop time counts in the board time;
- every KiCad step (S0 ingest, S6) holds a cross-process lock (PCBR_KICAD_LOCK, default
  runs\\.kicad_lock_D) so parallel boards never run two KiCad processes at once;
- `pipeline.py batch <boards.json> <run_root> --jobs J --threads T [...]`: J boards at a time
  (J x T <= 16 threads), rows.jsonl / TABLE.md / CENSUS.md through py\\bench.py's functions;
  with --redo --from-stage S5 it re-runs S5/S6 on existing work dirs and keeps their S0-S3.

HARDTIER (PCBR_TIER_HARD=1, off by default): a third tier "hard" for medium boards whose own board.pcbr has an
`array:` REGION or more than 1656 pads, with the larger budgets of the HARD_TIER table (S3 at 3.0 x the medium work
limit, S5 fixed, no adaptive rerun, no wall cap). Off: small / medium as before.

PAIRFIRST (PCBR_S1D=1, off by default; stage key PCBR_C4SPEC_DIR, a py\\c4spec.py spec pack): S0's strip reads the board's
spec.kicad_dru (--dru); stage S1d between S1p and S1e (py\\s1_pairs.py) on hard-tier boards whose spec file names a pair:
`pcbr pair` in ball mode lays every rule-carrying pair; pairs clean, complete and check-clean are kept as fixed copper
(the pre file, keep-outs on S1e's planner copy, out of S3's ONLY list after S1e's edits). Off: not imported, nothing
changes.

TUNELAST (PCBR_S5T=1, off by default; stage key PCBR_C4SPEC_DIR, a py\\c4spec.py spec pack): stage S5t between S5 and S6
(py\\s5_tune.py) on hard-tier boards with a length group in their spec file: `pcbr tune tune` on opt.routes at spec
tolerances, kept only when `pcbr check` finds nothing new and no connection is lost. Off: not imported, nothing changes.

STITCH (PCBR_S6_STITCH=1, off by default; design\\H_H10_FINISH_FABLE.md §3, §4): after S6's first sign-off, when
1 <= U <= STITCH_MAX_UNC (PCBR_STITCH_MAX_UNC, 200), stitch_loop gives KiCad's unconnected items (same-net pour islands
on island-aware clusters, zero-area contact counted as open, pads, tracks) a track, one via or two vias and a track on
role-S layers with the board's own rules and the router's own padstack, nothing moved (py\\s6_local.py, a KiCad step);
`pcbr check` screens, one sign-off per round judges, kept only when U falls and routing errors do not rise. With the
switch on, the old repair loop runs only when a routing DRC error names a net to drop. Off: s6_local.py is not run, no
new key, the signatures as before.
STITCH v2.2 (PCBR_S6_STITCH_FALLBACK=1, read only with PCBR_S6_STITCH=1, off by default; the user's ruling 11-23
06:35Z on CRASH_RETRY_FABLE.md :258 / :424, scope and target as the director settled them): a STITCH sign-off (the
round's, a group's or a clean-up's) that fails on a KiCad step failing all its attempts (KicadStepError: apply, the
DRC step through evaluate.run_drc, any KiCad step of the sign-off; the director 11-23: KiCad's crashes only) with
every attempt that ran a crash (cause signal, its status in the explicit crash set STITCH_CRASH_RCS: SIGILL, SIGABRT,
SIGBUS, SIGFPE, SIGSEGV and the named NTSTATUS crash codes; not SIGKILL, SIGTERM or CTRL_C_EXIT) and the step stopped
for tries_used or no_rerun (the coordinator 11-23 ~10:3xZ, the director ~15:2xZ; _stitch_fb_class) no longer ends
the board: the best sign-off so far (the first, or the last kept round's) comes back from s6_best\\ as for a set not
kept, STITCH ends after that round, and the fallback is recorded in the STITCH record (row s6_stitch, stages.json
S6.stitch). Any other exception of a sign-off (our own code included; a KicadStepError with an exit, no_report or
timeout attempt, a status outside the crash set, another stop cause, or no attempt list), the engine and `pcbr
check` are as in v2.1; the first sign-off's failure and the KiCad run stop end the board as before. Without it (PCBR_S6_STITCH=1 alone) STITCH is
v2.1 (379ef37): a STITCH sign-off's exception is the failure row (ruling 5).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROUTER = os.path.dirname(HERE)
HARNESS = os.path.join(os.path.dirname(ROUTER), "harness")
sys.path.insert(0, HERE)
sys.path.insert(0, HARNESS)
import plat  # noqa: E402  (Windows / Linux layer, G)

PCBR_DEFAULT = os.path.join(ROUTER, "rs", "target", "release", "pcbr" + plat.EXE)
INGEST = os.path.join(HERE, "ingest.py")
STAGES = ["S0", "S0j", "S0h", "S3", "S5", "S6"]   # S0j: judge side of the leak-free S0 (ingest.py ref)

# wall-clock limits per stage (s); M1 target is <= 60 s per board end to end
LIMITS = {"S0": 120, "S0h": 30, "S3": 40, "S5": 15, "S6": 180}
# multilayer boards (PW-M: 106-1656 pads, 4-8 layers) and two-layer boards above LARGE_2L_PADS pads,
# M2 target <= 10 min per board end to end: S0 well below its limit; S3 detail gets 0.75 x 330 s;
# S5 96 s, or what is left of the 600 s minus S6_RESERVE when S3 left nets open; S6 one sign-off
# plus up to three repair loops inside what is left of the 600 s
LARGE_2L_PADS = 600
LIMITS_M = {"S0": 300, "S0h": 60, "S3": 330, "S5": 120, "S6": 300}
# S6 repair loops run while the board's time is below this (s); on two-layer boards completion
# (criterion 1) is worth passing the soft 60 s M1 target, so their loop may run to 120 s
BOARD_BUDGET = {"small": 120.0, "medium": 600.0}
S6_RESERVE = 90.0
# S5 runs on a work clock (opt/topo.rs), and its limits come from deterministic quantities only, so a
# board gets the same S5 budget, hence the same routes, on any machine and load. The board's
# deterministic clock (t_det) counts S0 and S6 at these nominal seconds, S3 and S5 at their work-clock
# seconds (STAT seconds_work) / WORK_PER_REF_S. The wall time (t_board, criterion 5) is still what the
# row reports.
S0_NOM = {"small": 1.5, "medium": 3.0}
S6_NOM = {"small": 3.0, "medium": 30.0}
S5_BACKSTOP = 4.0   # opt/topo.rs WALL_BACKSTOP: S5's wall backstop as a multiple of its --time-limit
# S3's wall backstop as a failure detector (design\REVIEW_BACKSTOP.md step 2, director-approved 11-15): detail.rs's
# WALL_BACKSTOP is 4.0 (C; PCBR_BACKSTOP=x overrides it there and here), and pipeline's kill of a `pcbr detail` run
# is `2 * S3_BACKSTOP * tl + 60` with tl its --time-limit (lim["S3"] * 0.75): medium 2040 s, small 300 s. The factor
# 2 is the tail after the deadline (H02: work at 1.76 x the limit). A run that hit a backstop (STAT backstop 1, S2's
# included) is flagged in the row (s3_backstop / s5_backstop). A backstop row is scored like any other row
# (JUDGE_MERGED X5.1, v2 3.3 / 3.7); the flag counts in G1 and in the reported backstop measure.
S3_BACKSTOP = float(os.environ.get("PCBR_BACKSTOP", "4.0"))
# The bench timeouts' one place (JUDGE_MERGED X14.3): bench.py, run_set.py and batch_main take them from here
HT_TIMEOUT = 3600   # REVIEW_BACKSTOP step 2: batch timeout of a set with hard-tier boards (criterion 5's hour)
PW_TIMEOUT = 900    # PW sets keep theirs
PIN_S0H_KILL = 3600   # JUDGE_MERGED 1.3: S0h's kill inside the pin job and the confirmation job (not LIMITS["S0h"])


def default_timeout(boards):
    """The bench timeout of a set by default (X14.3): HT_TIMEOUT when a board is hard tier (its pcb path names
    "hardtier", bench's rule), else PW_TIMEOUT. A scored run's is its gate's, recorded in set.json."""
    return HT_TIMEOUT if any("hardtier" in str(b.get("pcb", "")).lower() for b in boards) else PW_TIMEOUT


def _s3_kill(tl):
    """pipeline's wall kill of a `pcbr detail` run with --time-limit `tl` (REVIEW_BACKSTOP.md step 2)."""
    return 2 * S3_BACKSTOP * tl + 60


def _backstop(routes_path):
    """1 when the run that wrote `routes_path` ended on its wall backstop (STAT backstop 1), else 0."""
    return 1 if (_stat_f(routes_path, "backstop", 0) or 0) >= 1 else 0
# Work-clock seconds per reference second, by tier and stage. The budgets of this file (LIMITS, the small
# tier's S5 formula, BOARD_BUDGET, S6_RESERVE) are seconds of the machine the counted tables run on (the
# box). S3's clock (C 7034e77) and S5's are calibrated on the PC: on the box a two-layer board's S5 does
# 1.85 work-s per wall second (PW-679 at 19d8e4c, p50; p95 2.51) and its S3 1.80 (max 2.16). Budgets
# passed straight as work-s gave the box's S5 about half its wall-clock time, and 6 boards lost all four
# against 7034e77 (results\M2\s5_workclock\NOTES.md). So S5 and the repair loop get REF x their budget as
# work-s, and t_det counts a stage's work-s / REF. Medium boards: the work clock runs at 0.6-1.7 per box
# second there (PW-M), no board lost against 7034e77, and a scale above 1 would push the slow ones past
# the batch timeout: 1.0.
WORK_PER_REF_S = {"small": {"S3": float(os.environ.get("PCBR_K3_SMALL", "2.2")), "S5": float(os.environ.get("PCBR_K5_SMALL", "2.6"))},
                  "medium": {"S3": 1.0, "S5": 1.0}}
# the S6 repair loop runs only when KiCad's unconnected count is at most this (a loop finishes a handful of
# nets; hundreds of open connections are S3's to solve); PCBR_REPAIR_MAX_UNC for measurements
REPAIR_MAX_UNC = int(os.environ.get("PCBR_REPAIR_MAX_UNC", "40"))
# ---- STITCH (rung H, PCBR_S6_STITCH=1, off by default; design\H_H10_FINISH_FABLE.md §3, §4; py\s6_local.py). Read once
# here. On: after the first S6 sign-off, when it is not clean and 1 <= U <= STITCH_MAX_UNC (a count, not scaled; under
# KiCad's list cap of 499; PCBR_STITCH_MAX_UNC read only when on), up to STITCH_ROUNDS rounds of stitch_loop; the old
# repair loop then runs only when a routing DRC error names a net to drop. Off: s6_local is never imported, no new key in
# row.json / pipeline.json / stages.json, S6's signature as before.
S6_STITCH = os.environ.get("PCBR_S6_STITCH", "").strip() == "1"
# STITCH v2.2 (A; the user allowed it 11-23 06:35Z, CRASH_RETRY_FABLE.md :258 / :424): with PCBR_S6_STITCH_FALLBACK=1
# and STITCH on, a round, group or clean sign-off of STITCH failing on a KiCad step (KicadStepError) whose every attempt
# crashed (cause signal, status in STITCH_CRASH_RCS; stop tries_used / no_rerun: _stitch_fb_class) falls back to the
# best sign-off so far (stitch_loop; the record's `fallback`), signature part |stitch|fb22e. Read only with STITCH on:
# off, the key changes nothing; STITCH on without it (B) is v2.1 (379ef37) byte for byte
S6_STITCH_FB = S6_STITCH and os.environ.get("PCBR_S6_STITCH_FALLBACK", "").strip() == "1"
STITCH_MAX_UNC = 200
if S6_STITCH:
    try:
        STITCH_MAX_UNC = int(os.environ.get("PCBR_STITCH_MAX_UNC", "200"))
    except ValueError:
        pass
# CAPTIE (12-07, PCBR_STITCH_CAPTIE=1, with STITCH on): KiCad lists at most KICAD_UNC_CAP unconnected items, so a board
# at the cap (H01 and H11 in every HT-35 arm) shows no stitch gain until U falls under it, and _stitch_better never keeps
# a round there. On: a set whose sign-off and the best so far are both at the cap is kept when our routing DRC errors
# and every drc_by_type key are not higher (each stitch is a legal join with nothing moved), and the loop goes on after
# a round kept at the cap. Use with PCBR_STITCH_MAX_UNC=499 (the board must enter STITCH). S6's signature gets |ctie.
KICAD_UNC_CAP = 499
S6_CAPTIE = S6_STITCH and os.environ.get("PCBR_STITCH_CAPTIE", "").strip() == "1"
STITCH_ROUNDS = 3          # at most 3 rounds, one sign-off each (§4.1 3-4)
STITCH_STEP_S = 300.0      # wall seconds of one round's engine step, its board load included (§3 "Clock")
STITCH_LOAD_S = 60.0       # the step's kill: its deadline + this (review 乙-1: the engine checks its deadline in the
#                            clusters, trees, searches and no-split tests, so what runs past it is one such part and the
#                            output; the H03 box arm ran 0.3-4 s past a 300 s deadline before those checks)
STITCH_CHECK_S = 30.0      # wall kill of each `pcbr check` (fix 3; the box arm's largest board, H03: 1.3 s a check)
STITCH_CHECK_KILL_S = 5.0  # a killed check's end (subprocess.run kills it and reads its pipes)
STITCH_KILL_S = 60.0       # a killed KiCad attempt's end (kicad_step._attempt waits up to 60 s for the tree it killed)
STITCH_MARGIN_S = 600.0    # fix 3 (director 11-23): the whole board ends at least this before its timeout (HT_TIMEOUT)
STITCH_TAIL_S = 60.0       # fix 3: after the budget's last step: S6's records, row.json / pipeline.json, and the board
#                            process's start before run_board's clock
STITCH_CLEAN_MAX = 2       # fix 2: sign-offs of one round after its stitch stubs are taken out
STITCH_BISECT_CHECKS = 32  # fix 4: `pcbr check` runs of one round's halving (H25: one new key no stitch index names)
STITCH_GROUP_SIGNOFFS = 4  # fix 4: sign-offs of one round's groups after its batch is not kept (clean-ups counted)
# CULPRIT (PCBR_S6_CULPRIT=1, STITCH on; off by default, 12-06): a stitch set whose sign-off is not kept because a DRC
# type went up or our routing errors went up has the stitches the new DRC items name (or, an item naming none, the
# stitch copper nearest it) taken out and is signed off again, at most STITCH_CULPRIT_MAX times, before fix 4's halving;
# the items taken out are refused for the later rounds. Box 12-06 (RSVP2): H03 lost every round's batch to one new
# isolated_copper item (39>38), H06 to our routing errors, H39 to connection_width (13>12); the halving spent 3-4
# sign-offs a round and kept about half the stitches
S6_CULPRIT = S6_STITCH and os.environ.get("PCBR_S6_CULPRIT", "").strip() == "1"
STITCH_CULPRIT_MAX = 2
STITCH_CULPRIT_R_NM = 5_000_000   # an unnamed new DRC item: the nearest stitch copper within 5 mm of one of its positions
# SKIPREP (PCBR_S6_SKIPREP=1, STITCH on; off by default, 12-06): every round's engine gets --skip, the keys
# (s6_local.edge_key) of the edges refused in an earlier round of the board: by the engine (STITCH_SKIP_WHYS) or by this
# loop (its check, halving, sign-off or CULPRIT: refused_keys). Between rounds the board's copper only grows, so such an
# edge cannot pass again. With it the rounds go on past STITCH_ROUNDS, up to STITCH_ROUNDS_SKR, while the last round's
# engine was wall-bound (and fix 3's budget holds). Box 12-06 (CULR): H06's round 2 spent ~270 of its 300 s on 207
# repeats of round 1's refusals while 48 edges were never reached (wall-bound); the last rounds left 466 such edges on 7
# boards with 600-1300 s of STITCH's room unused. sig |skr
S6_SKIPREP = S6_STITCH and os.environ.get("PCBR_S6_SKIPREP", "").strip() == "1"
STITCH_SKIP_WHYS = ("no-path", "via-rule", "vcap", "no-split", "geometry", "skip")
STITCH_ROUNDS_SKR = 6
# VIP1 (PCBR_S6_VIP1=1, 12-06; s6_local --vip1): the stitch engine may stand a via inside a type (i) surface pad of its
# own net (the judge's tools/vip_kind.py: a column, never a failure, RULES_FROZEN.md section 4, 2026-11-16), narrowed to
# power nets, letters E / H / Z, no array ball (s6_local.VIP1_*). CULR 12-06: 157 of 5,307 open items end on such a pad
# whose net has an inner zone. `pcbr check` has no grant for it (VIPIN is the nofit BGA grant), so the round's screen
# drops the via_in_pad keys that name a VIP1 via of the batch and nothing else. sig |vip1
S6_VIP1 = S6_STITCH and os.environ.get("PCBR_S6_VIP1", "").strip() == "1"
# Adaptive S3 (PCBR_S3_ADAPT=1; off by default): when S3 stops on its work clock with nets open
# (OPEN <net> time), it runs again from scratch at S3_STEPS x the base --time-limit while the open connections
# still fall and its result still has time-limited opens, up to S3_CAP_REF reference seconds of S3 in all; a
# rerun is kept only with fewer open connections. Boards whose S3 ends without a time-limited open never
# rerun. Small tier only: 30 -> 120 -> 240 work-s, 177 ref-s in all with the base run (box about 3 min, PC
# about 6.5 min of S3); the medium tier's S3 and S5 already fill its 10 minutes. C (11-14): on 18 two-layer
# boards at 19d8e4c with KEEP, 30 -> 120 work-s took open nets 330 -> 48, complete boards 1 -> 8. Box (G,
# pw679_2327794pd_adapt24, against run 1 = 2327794 + f3ddf87): the 24 boards with a kept rerun go 8 -> 15 all
# four (+0483 0587 0623 0639 0642 0648 0651, none lost); PC times of the slowest: 0582 380 s, 0642 346 s, 0630
# 322 s, 0576 307 s.
S3_ADAPT = os.environ.get("PCBR_S3_ADAPT", "0") != "0"   # default off (coordinator 11-14: per-board keep-the-better is Fable's call)
# S3 ROOM (PCBR_S3_ROOM=1, hard tier; off by default, 12-06): S3 is time-bound on every HT-35 board (negotiation ~705 of
# 742.5 work-s) while most boards end their hour early (RSVP2: 18 boards under 1300 s). When S3's run(s) leave time-limited
# opens (OPEN <net> time) and the board clock at S3's end is low enough, S3 runs once more from scratch, same board / --pre /
# env, at mult x its --time-limit, mult = min(S3_ROOM_MAX_MULT, (S3_ROOM_END_S - clock) / S3's wall so far), only when
# mult >= S3_ROOM_MIN_MULT; its wall kill is the room left before S3_ROOM_END_S (+ 60 s). The rerun replaces detail.routes
# only with fewer open connections (STAT open_connections). S3_ROOM_END_S (PCBR_S3_ROOM_END, default 1500): every later
# stage keeps at least HT_TIMEOUT - STITCH_MARGIN_S - S3_ROOM_END_S = 1500 s (RSVP2's largest S3r + S5 + first S6
# sign-off: ~1100 s). TIMEX4 (11-22, 4x every limit): diag U -17%, S3 ~97% of it. sig3 gets |room<END>.
# S3_ROOM_FILL (PCBR_S3_ROOM_FILL, default 1.0, in (0, 1]): mult = FILL x room / S3's wall. ROOM15 / ROOM20 (12-06, FILL 1):
# 11 of 23 reruns hit the room + 60 s kill (wall ran 5-30% past mult x the base wall), losing the room and S6's time;
# sig3 gets f<FILL> after |room<END> when FILL != 1.
# S3_ROOM_DETBASE (PCBR_S3_ROOM_DETBASE=1 with ROOM, 12-07): a kept rerun puts only the base S3 run(s) on the deterministic
# board clock t_det (as S3_ADAPT does); the rerun's extra is reported (t_det_extra_s3), not charged. Off: t_det reads the
# kept rerun's whole work clock (2-6x the base), so BOARD_BUDGET - t_det goes negative and S6's snap / TRIM_FINAL, POUR_ANCHOR
# and POUR_RELAY never start (EFRM1 12-07: 17 of 35 boards, snap det budget down to -3241 s; dangling left 339 vs 143 without
# ROOM). The hour stays ROOM's own guard (its wall kill, S3_ROOM_END_S) and each S6 step's wall-room check. sig3 gets d after
# the |room<END>[f<FILL>] part.
S3_ROOM = os.environ.get("PCBR_S3_ROOM", "").strip() == "1"
S3_ROOM_END_S = float(os.environ.get("PCBR_S3_ROOM_END", "1500") or 1500) if S3_ROOM else 1500.0
S3_ROOM_FILL = min(1.0, max(0.05, float(os.environ.get("PCBR_S3_ROOM_FILL", "1") or 1))) if S3_ROOM else 1.0
S3_ROOM_DETBASE = S3_ROOM and os.environ.get("PCBR_S3_ROOM_DETBASE", "").strip() == "1"
# S3_ROOM_PIN (PCBR_S3_ROOM_PIN=<name> with ROOM, 12-07): the rerun's mult per board comes from <PCBR_PIN_DIR,
# default /root/pcbr/data/pins>/<name>.json ({board dir name: mult, 0 = no rerun}), a reference run's values, instead
# of the wall room. Why: mult = FILL x room / S3's wall, truncated to 0.1, moves with the box's load (same inputs:
# H03 4.7 vs 4.0, H40 2.0 kept vs 1.73 skipped), so S3 gave other copper on 16 of 35 boards and the U sum moved by
# +66 between two arms with equal S1p / S1e outputs. Pinned, S3 is reproducible and arms compare on their own
# changes. The wall kill (room + 60 s) stays. A board missing from the file uses the wall rule. sig3 gets p<name>.
S3_ROOM_PIN = (os.environ.get("PCBR_S3_ROOM_PIN", "").strip() if S3_ROOM else "")
if S3_ROOM_PIN and not re.match(r"^[A-Za-z0-9._-]+$", S3_ROOM_PIN):
    raise SystemExit("PCBR_S3_ROOM_PIN must be a plain name, not %r" % S3_ROOM_PIN)
_ROOM_PINS = {}


def _room_pin(wd, board_id=None):
    """The pinned ROOM mult of the board (`board_id`, else the name of `wd`) (S3_ROOM_PIN), or None (no pin file
    entry: the wall rule)."""
    if not S3_ROOM_PIN:
        return None
    if "m" not in _ROOM_PINS:
        path = os.path.join(os.environ.get("PCBR_PIN_DIR", "/root/pcbr/data/pins"), S3_ROOM_PIN + ".json")
        with open(path, encoding="utf-8") as f:
            _ROOM_PINS["m"] = json.load(f)
    m = _ROOM_PINS["m"]
    v = m.get(board_id) if board_id else None
    if v is None:
        v = m.get(os.path.basename(os.path.normpath(wd)))
    if isinstance(v, dict):
        v = v.get("mult")
    return None if v is None else float(v)


def _s3_port(cmd, tl, env, log, wd, k_n, out_path):
    """PORT (12-08, pin entry "port": K >= 2, S3_ROOM_ONE runs only): the one S3 run as K concurrent `pcbr detail`
    processes, --threads 1 each (M1 boards plan sequentially on one thread; MONE: 19 hard boards never switched, so
    3 of their 4 threads sat idle), seed k = the run's PCBR_SEED0 + 100 k for k >= 1 (k = 0 is the run as it was),
    outputs detail_p<k>.routes; the one with the fewest open connections (STAT open_connections; ties: lowest k) is
    copied to `out_path`. -> (rc, out, err, dt, rec) of the picked process, dt = the longest wall."""
    import shutil
    from concurrent.futures import ThreadPoolExecutor
    try:
        base = int(str(env.get("PCBR_SEED0", "0")).strip() or 0)
    except ValueError:
        base = 0
    d = os.path.dirname(out_path)
    jobs = []
    for k in range(k_n):
        c = list(cmd)
        c[3] = os.path.join(d, "detail_p%d.routes" % k)
        i = c.index("--threads")
        c[i + 1] = "1"
        e = dict(env)
        if k > 0:
            e["PCBR_SEED0"] = str(base + 100 * k)
        jobs.append((k, c, e))
    with ThreadPoolExecutor(max_workers=k_n) as ex:
        res = list(ex.map(lambda j: (j[0], j[1][3]) + _run_router(j[1], _s3_kill(tl), j[2], log, wd), jobs))
    ocs = []
    for k, path, rc, out, err, dt in res:
        ok = rc in (0, 1) and os.path.exists(path)
        ocs.append(_stat_f(path, "open_connections", None) if ok else None)
    cands = [(oc, k) for k, oc in enumerate(ocs) if oc is not None]
    pick = min(cands)[1] if cands else 0
    k, path, rc, out, err, _dt = res[pick]
    if os.path.exists(path):
        shutil.copyfile(path, out_path)
    rec = {"k": k_n, "oc": ocs, "pick": pick, "rc": [r[2] for r in res], "s": [round(r[5], 1) for r in res]}
    return rc, out, err, max(r[5] for r in res), rec


def _room_pin_x(wd, board_id=None):
    """FILL pins (12-08): a pin file entry may be a dict {"mult": x, "end": board clock s, "maxiter": n}; its extras
    (end, maxiter) for S3_ROOM_ONE, else {}. An entry with "end" runs ONE at any mult > 0 (no S3_ROOM_MIN_MULT), its
    WALLCAP counts from that end instead of S3_ROOM_END_S, and "maxiter" is the one run's PCBR_MAXITER. "big": 0 / 1 is the
    one run's PCBR_BIG (SEQ, 12-08: lane at a 900 s wall, H07 sequential M1 conflicts 482-546 / oc 107-116 against M2
    2739-3614 / 256-272 at pres x2, x1.5, x1.3; H12 M1 370-379 / M2 386-414; H01 M1 too slow, 2 iterations)."""
    if _room_pin(wd, board_id) is None:
        return {}
    m = _ROOM_PINS["m"]
    v = m.get(board_id) if board_id else None
    if v is None:
        v = m.get(os.path.basename(os.path.normpath(wd)))
    return dict(v) if isinstance(v, dict) else {}


# S3_ROOM_WALLCAP (PCBR_S3_ROOM_WALLCAP=1 with ROOM, 12-07): the rerun gets PCBR_S3_WALLCAP = room - S3_ROOM_WALLCAP_MARGIN_S
# wall seconds (at least 30), so it ends on its own, as on its deadline, and writes its routes (STAT wallcap 1) before the
# pipeline's wall kill (room + 60 s). A capped rerun is kept like any other: only with fewer open connections. Why: under
# load a pinned rerun's wall runs past the room (the work clock is slower per wall second), the kill (rc -9) throws the
# whole rerun away and the board falls back to the base run: 12-07 VPRPR200 4 of 17 reruns killed, VPROOM13 3 of 17,
# VPOWNW25 1 (H05 oc 51 -> 134, U +24..+41; H06 316 -> 454, U +33..+35; H39 48 -> 171). Off, or never reached, the run is
# as before (the cap is checked only where the wall backstop is). The margin covers the board read before S3's clock starts
# and the routes' write after the cap. sig3 gets w after the |room part.
S3_ROOM_WALLCAP = S3_ROOM and os.environ.get("PCBR_S3_ROOM_WALLCAP", "").strip() == "1"
S3_ROOM_WALLCAP_MARGIN_S = 120.0
# S3_ROOM_ONE (PCBR_S3_ROOM_ONE=1 with ROOM and a pin file, hard tier; 12-08): a board whose pinned mult is >= S3_ROOM_MIN_MULT
# runs S3 ONCE at (1 + mult) x its --time-limit instead of the base run plus a rerun from scratch at mult x: the same work
# in all, without a second pass 0 (lane 12-08: a hard net's pass 0 costs ~1.4 work-s; H01 base 4 iterations, rerun 8),
# so the negotiation gets ~(1 + mult) / mult its iterations. No base to compare: the run is kept. t_det charges the base
# share (1 / (1 + mult)) with DETBASE, the rest is reported (t_det_extra_s3), as a kept rerun's. With WALLCAP the run gets
# PCBR_S3_WALLCAP = max(S3_ROOM_ONE_MIN_CAP_S, S3_ROOM_END_S - board clock at S3's start - the margin). A G_SEED candidate
# (PCBR_CAND_BOARDCLOCK=1) uses it only with S3_ROOM_ONE_CAND_ROOM_S of room at S3's start, else the old flow. sig3 gets o
# after the |room part. Off: as before.
S3_ROOM_ONE = S3_ROOM and bool(S3_ROOM_PIN) and os.environ.get("PCBR_S3_ROOM_ONE", "").strip() == "1"
S3_ROOM_ONE_MIN_CAP_S = 600.0
S3_ROOM_ONE_CAND_ROOM_S = 600.0


def _room_wallcap(room_s):
    """PCBR_S3_WALLCAP's value (wall seconds) for a ROOM rerun with `room_s` left before S3_ROOM_END_S."""
    return round(max(30.0, room_s - S3_ROOM_WALLCAP_MARGIN_S), 1)


S3_ROOM_MAX_MULT = 8.0
S3_ROOM_MIN_MULT = 2.0
S3_STEPS = (4.0, 8.0)
S3_CAP_REF = {"small": 200.0, "medium": 0.0}
# ---- HARDTIER (PCBR_TIER_HARD=1; off by default): a third budget tier, "hard". Constants: design\NEXT_DIRECTION_MERGED_FABLE.md
# §3.1 and the director's rulings of 11-18 (they replace A's); build log design\HARDTIER_BUILD_LOG.md. Every hard-tier constant
# is in this one table; the "hard" entries of the tier dicts above are filled from it just below. Switch unset (or any value
# but "1"): small / medium exactly as before, and no board is read for it. No wall cap: _s3_kill, S3_BACKSTOP and S5_BACKSTOP
# apply as on every tier; the budget is sized so the hour holds without one (merged §2a replay, test_hardtier.py section 2).
HARD_TIER = {
    # trigger (A's, ruling R8), from S0's own board.pcbr only: today's rule gives the board the medium tier, and it has an
    # `array:` REGION or more than "pads" pads (stored S0 outputs: HT-35 35 of 35, PW-M 2, PW-679 3)
    "pads": 1656,     # PW-M's largest board (LIMITS_M's comment above)
    # stage limits (s), read as LIMITS_M's: S3 990 -> --time-limit 0.75 x = 742.5 work-s on every `pcbr detail` run of the
    # board, the vcap rerun too (3.0 x medium; merged §2a, R3); S5 120 (96 work-s) when S3 left no net open; S0, S0h, S6
    # as medium (S0 runs before the tier is known; S0h is the judge's trim)
    "limits": {"S0": 300, "S0h": 60, "S3": 990, "S5": 120, "S6": 300},
    "s5_open": 300.0,         # S5's limit when S3 left nets open: fixed, no formula (0.8 x = 240 work-s; merged §2a)
    "board_budget": 1350.0,   # the repair loop's existing formula only: 3 + 742.5 x 1.2 + 240 + 30 + 180, rounded (merged §3.1)
    "s0_nom": 3.0,            # as medium
    "s6_nom": 30.0,           # as medium
    "work_per_ref_s": {"S3": 1.0, "S5": 1.0},   # as medium
    "s3_cap_ref": 0.0,        # no adaptive rerun
}
LIMITS_H = dict(HARD_TIER["limits"])
BOARD_BUDGET["hard"] = HARD_TIER["board_budget"]
S0_NOM["hard"] = HARD_TIER["s0_nom"]
S6_NOM["hard"] = HARD_TIER["s6_nom"]
WORK_PER_REF_S["hard"] = dict(HARD_TIER["work_per_ref_s"])
S3_CAP_REF["hard"] = HARD_TIER["s3_cap_ref"]
# Leak-free by default (coordinator 11-14): no stopping, keep or limit rule of S5 or of this file's glue reads the human
# board's numbers (human_stats.json, human_trim.routes, the judge's ref_stats, excess over the human, all4 / C2 / C3).
# - S5 gets no PCBR_TARGETS: its end-game keeps a move only if our own WL + lambda_v * V drops (opt/endgame.rs
#   `Targets::own`), and stops on its work budget or when no move improves.
# - S5's via price is LAMBDA_FREE_MM on every board (passed as PCBR_LAMBDA_NM unless the caller set it), not
#   plan_nets' lambda (its lambda_0 and its adaptation are the human's WL_h / V_h and targets).
# - The small tier's S5 cap is S5_CAP_SMALL on every board (the 45 s branch read the human's via count).
# - The S6 repair loop picks nets by our own violations (KiCad errors holding a track / arc / via of ours, absolute
#   counts) and our open connections, and keeps a loop's result only if it is better in (our open connections, our
#   routing DRC errors, WL + lambda_v * vias); the judge's verdict is never read.
# PCBR_HUMAN_REF=1 restores the old behaviour, for measurement only; the same switch is read by S0 (A), S3 (C), pairs
# (B) and opt (opt/mod.rs human_ref). Stage signatures carry MODE_SIG, so a work dir of one mode is never resumed in
# the other.
HUMAN_REF = os.environ.get("PCBR_HUMAN_REF", "").strip() == "1"
MODE_SIG = "" if HUMAN_REF else "|L0"
# ---- interim, leak-free baseline (coordinator 11-14): fixed, board-independent values; the real replacements come
# from the merged Fable direction. opt/mod.rs LAMBDA_FREE_NM is the same 50 mm for `pcbr opt` run on its own; C's S3
# uses 50 mm too.
LAMBDA_FREE_MM = 50.0   # S5 via price and the repair loop's WL + lambda_v * vias, mm per via
S5_CAP_SMALL = 30.0     # small-tier S5 cap, reference seconds (S5 limit = min(cap, max(15, 52 - t_det)) as before)
KICAD_LOCK = os.environ.get("PCBR_KICAD_LOCK", plat.data("runs", ".kicad_lock_D"))


# time this process spent waiting for the KiCad lock (s); not part of a board's time (criterion 5) nor of
# its batch timeout: run_board writes it to <wd>\lock_wait.json for the batch runner as it grows
LOCK_WAIT = {"s": 0.0, "path": None}
_BOARD_T0 = {"t": None}   # the board's own wall start (the baseline run_board); G_SEED's room rule and candidate clock
# RESERVE credit (PCBR_S3R_RSV_CREDIT=1 with PCBR_S3R_RESERVE=1 and PCBR_S3R=1; the user's 12-01 「开补偿」 for RESERVE
# boards, cap 300 s; ported 12-06 from line A v1 6e2331c onto the rule-faithful RESERVE 47afd6f): S6's wall end
# (_stitch_wall's and stitch_loop's end_s, HT_TIMEOUT - STITCH_MARGIN_S - STITCH_TAIL_S) moves by min(RESERVE's seconds,
# RSV_CREDIT_MAX_S) when RESERVE's round ran (accepted or not). _run_board sets it per board (0 at its start, the S3r
# record's credit_s after S3); 0 off. The anchor plan's hard cap stays HT_TIMEOUT - STITCH_TAIL_S.
RSV_CREDIT = {"s": 0.0}
RSV_CREDIT_MAX_S = 300.0


class kicad_lock:
    """Cross-process mutex (plat.lock_nb: msvcrt byte lock on Windows, flock on Linux): one KiCad
    process at a time from this agent, whatever number of boards run in parallel. The wait is
    added to LOCK_WAIT."""

    def __init__(self, path=KICAD_LOCK):
        self.path = path
        self.f = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.f = open(self.path, "a+b")
        t0 = time.time()
        last = t0
        while True:
            try:
                plat.lock_nb(self.f)
                self.waited = time.time() - t0
                LOCK_WAIT["s"] += self.waited
                if LOCK_WAIT["path"]:
                    try:
                        with open(LOCK_WAIT["path"], "w", encoding="utf-8") as f:
                            json.dump({"lock_wait_s": round(LOCK_WAIT["s"], 2), "t": time.time()}, f)
                    except OSError:
                        pass
                return self
            except OSError:
                time.sleep(0.2)
                if LOCK_WAIT["path"] and time.time() - last > 2:
                    last = time.time()
                    # keep the batch runner informed while waiting (it extends the board's timeout by it)
                    try:
                        with open(LOCK_WAIT["path"], "w", encoding="utf-8") as f:
                            json.dump({"lock_wait_s": round(LOCK_WAIT["s"] + time.time() - t0, 2), "t": time.time()}, f)
                    except OSError:
                        pass

    def __exit__(self, *exc):
        try:
            plat.unlock(self.f)
        finally:
            self.f.close()
        return False


def _count_pads(board_file):
    """(pads, copper layers) of a board.pcbr."""
    n, nl = 0, 0
    try:
        with open(board_file, encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("PAD "):
                    n += 1
                elif line.startswith("LAYER "):
                    nl += 1
    except OSError:
        pass
    return n, nl


def _tier_hard_on():
    """HARDTIER's switch: PCBR_TIER_HARD=1 (stripped, as PCBR_HUMAN_REF); unset or any other value: off."""
    return os.environ.get("PCBR_TIER_HARD", "").strip() == "1"


def _s1d_on():
    """PAIRFIRST's switch: PCBR_S1D=1 (stripped); unset or any other value: off (py\\s1_pairs.py is not imported)."""
    return os.environ.get("PCBR_S1D", "").strip() == "1"


def _s5t_on():
    """TUNELAST's switch: PCBR_S5T=1 (stripped); unset or any other value: off (py\\s5_tune.py is not imported)."""
    return os.environ.get("PCBR_S5T", "").strip() == "1"


def _drcfix_on():
    """Rung H DRCFIX (PCBR_DRCFIX=1, stripped; unset or any other value: off). The router side reads it from the
    environment (rs: check.rs drcfix_env, S3 / S5 via reuse, opt dead-end trim; ingest.py `one`: GMASK item field);
    here: the vcap rerun keeps rule-capped nets closed (_rewrite_vcap) and the stages it can change carry |drcfix."""
    return os.environ.get("PCBR_DRCFIX", "").strip() == "1"


def _drcfix_sig():
    """'|drcfix' with the switch on, '' off (the signatures as before)."""
    return "|drcfix" if _drcfix_on() else ""


def _drcfix_cn_sig():
    """PCBR_DRCFIX_CN=1 (stripped) with DRCFIX on: '|cn' on S5's signature, the stage whose dead-end trim it changes
    (rs: check.rs drcfix_cn_env; S6 follows from opt.routes); otherwise '' (the signatures as before)."""
    return "|cn" if _drcfix_on() and os.environ.get("PCBR_DRCFIX_CN", "").strip() == "1" else ""


def _arrays_robust_on():
    """Rung H ARRAYS_ROBUST (PCBR_ARRAYS_ROBUST=1, stripped; unset or any other value: off): the pin-array detector's
    robust rule (plan_escape._arrays_robust reads the same key the same way, in the escape planner and in S0's copy,
    ingest.escape_detector; the judge side's `ref` never follows it). It changes S0's REGION array: records and the
    escape planner's array list, so S0 and S1e carry |arrays."""
    return os.environ.get("PCBR_ARRAYS_ROBUST", "").strip() == "1"


def _arrays_sig():
    """'|arrays=<_sig of plan_escape.py>' with PCBR_ARRAYS_ROBUST=1, '' off (the signatures as before). S0 runs
    plan_escape.py's detector (ingest.escape_detector copies its functions), and with the switch its REGION array:
    records follow the robust rule's helpers there (_jitter_tol and the like), so an S0 is not reused across a change of
    plan_escape.py (S1e's signature hashes the planner anyway)."""
    return "|arrays=" + _sig([os.path.join(HERE, "plan_escape.py")]) if _arrays_robust_on() else ""


def _holeko_sig():
    """Rung H, PCBR_FILL_HOLEKO (design\\H_FILL_CALIBRATION.md 3.1, 4; rs\\src\\check.rs holeko_env): the router's
    zone-fill model knocks a via with a land out by its hole too (1), and grows every routed knockout by KiCad's margin
    (2). `|holeko1` / `|holeko2` for the values pcbr reads (1, 2, stripped); '' otherwise, and pcbr's copper is then
    the switch-off copper. Every stage whose pcbr calls build a Checker carries it (S1p, S1d, S1e, S3, S5, S5t); the
    environment reaches them through _env_rust as it is."""
    v = os.environ.get("PCBR_FILL_HOLEKO", "").strip()
    return "|holeko" + v if v in ("1", "2") else ""


def _vip_nofit_on():
    """Rung H VIPNOFIT (PCBR_VIP=nofit, exactly as ingest.py reads it; unset, "1" or any other value: as before).
    ingest.py `one` computes the router's own no-fit list (VIP_NOFIT_RULE_20261120.md sections 1-5, A1-A7) and writes
    a VIPIN board record per listed footprint and class (FORMAT.md Change 2026-11-22). S0 only; the later stages read
    the board records, no environment key."""
    return os.environ.get("PCBR_VIP", "") == "nofit"


def _vip_nofit_sig():
    """'|vip=nofit' with the switch on, '' off (S0's signature as before)."""
    return "|vip=nofit" if _vip_nofit_on() else ""


def _vip_orig_sha_args(orig):
    """VIPNOFIT's layer gate (ingest.vip_layer_gate, director 11-26): ['--orig-sha', sha256 of the original board file]
    for S0's `ingest.py one` with the switch on, so H31 / H32 are known by name; [] off (the argv as before)."""
    if not _vip_nofit_on():
        return []
    h = hashlib.sha256()
    with open(orig, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return ["--orig-sha", h.hexdigest()]


def _rule_vcap0_nets(lines):
    """PCBR_DRCFIX: the nets of a board.pcbr (its lines) whose vcap 0 is a board via_count rule with max 0. Leak-free
    ingest sets NET vcap from oracle.resolve_single(.., "via_count", {"cls", "kind": "via", "regions": set()}): the
    last via_count rule with a max whose condition holds for a via of the net's class. Mirrored on the CRULE / CTERM
    records (FORMAT.md Change 2026-11-14b item 10): the highest k among the via_count CRULEs with a max that have no
    CTERM or a CTERM whose A part holds for (class, kind via, no region) and whose B part is `* *`; its max 0 -> the
    net. KiCad reports every via of such a net (too_many_vias), so no rerun may give it vias."""
    rules, terms, nets = {}, {}, []
    for line in lines:
        t = line.split()
        if not t:
            continue
        if t[0] == "CRULE" and len(t) >= 7 and t[2] == "via_count":
            rules[int(t[1])] = t[6]
        elif t[0] == "CTERM" and len(t) >= 6:
            terms.setdefault(int(t[1]), []).append(t[2:6])
        elif t[0] == "NET" and len(t) >= 6:
            nets.append((int(t[1]), t[3], t[4]))

    def lit_ok(lit):
        neg = lit.startswith("!")
        lit = lit[1:] if neg else lit
        return (lit == "Kvia") != neg   # R<rid>: no region holds; K<kind>: only via

    def part_ok(cls_tok, lits_tok, cls):
        if cls_tok != "*" and cls not in cls_tok.split(","):
            return False
        return lits_tok == "*" or all(lit_ok(x) for x in lits_tok.split(","))
    out = set()
    for nid, cls, vcap in nets:
        if vcap != "0" or nid == 0:
            continue
        for k in sorted(rules, reverse=True):
            if rules[k] == "-":
                continue
            ts = terms.get(k)
            if ts is None or any(part_ok(a, al, cls) and b == "*" and bl == "*" for a, al, b, bl in ts):
                if int(float(rules[k])) == 0:
                    out.add(nid)
                break
    return out


def _array_regions(board_file):
    """`array:` REGIONs of a board.pcbr (REGION <rid> <mode> <layerset> <name>, FORMAT.md 1.5; S0 writes one per pin array
    on a board with neck-down rows, ingest.py arr_regions)."""
    n = 0
    try:
        with open(board_file, encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("REGION "):
                    t = line.split()
                    if len(t) >= 5 and t[4].startswith("array:"):
                        n += 1
    except OSError:
        pass
    return n


def _board_tier(board_file, n_pads, n_layers, meta=None):
    """The board's budget tier. Switch off, or no board file (S0 failed): small / medium exactly as before. On: "hard"
    when today's rule gives medium and S0's own board.pcbr has an `array:` REGION or more than HARD_TIER["pads"] pads
    (A's trigger, ruling R8); the choice goes to meta["hard_tier"]."""
    tier = "medium" if (n_layers > 2 or n_pads > LARGE_2L_PADS) else "small"
    if not board_file or not _tier_hard_on():
        return tier
    n_arr = _array_regions(board_file) if tier == "medium" else 0
    hard = tier == "medium" and (n_arr > 0 or n_pads > HARD_TIER["pads"])
    if meta is not None:
        meta["hard_tier"] = {"hard": hard, "tier_off": tier, "arrays": n_arr, "pads": n_pads}
    return "hard" if hard else tier


def _env_kicad():
    """harness kicad_env() for S0 / S0j; its refusal stops the run (kicad_step.env_or_stop: KicadRunStop)"""
    import kicad_step
    return kicad_step.env_or_stop()


def _env_rust():
    env = dict(os.environ)
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["OMP_NUM_THREADS"] = "1"
    return _drop_judge_env(env)


def _drop_judge_env(env):
    """Leak-free: no judge-side variable reaches a router process (ingest.JUDGE_ENV / JUDGE_ENV_WORDS, the names A's
    check_router_call and `ingest.py one` reject), e.g. PCBR_TARGETS or bench's PCBR_JUDGE_EXTRAS."""
    if not HUMAN_REF:
        import ingest
        for k in list(env):
            ku = k.upper()
            if ku in ingest.JUDGE_ENV or (any(w in ku for w in ingest.JUDGE_ENV_WORDS) and ku not in ("PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN")):
                del env[k]
    return env


def _guard(cmd, env, wd):
    """A's structural leak guard (ingest.check_router_call, 063864e) on a router subprocess: LeakError when its argv
    or env names a .kicad_pcb other than the stripped input, a judge file or directory, or a judge variable.
    Skipped under PCBR_HUMAN_REF=1."""
    if HUMAN_REF:
        return
    import ingest
    ingest.check_router_call(cmd[1:], env, own=[os.path.join(wd, ingest.STRIP_STEM, ingest.STRIP_STEM + ".kicad_pcb")])


def _run_router(cmd, timeout, env, log, wd):
    """_run for a router process (S3, S5, the S6 repair loop), behind the leak guard."""
    _guard(cmd, env, wd)
    return _run(cmd, timeout, env, log)


def _sig(paths):
    h = hashlib.sha1()
    for p in paths:
        try:
            s = os.stat(p)
            h.update(("%s|%d|%d;" % (os.path.basename(p), s.st_size, int(s.st_mtime))).encode())
        except OSError:
            h.update(("%s|missing;" % os.path.basename(p)).encode())
    return h.hexdigest()[:16]


def _s0_try(cmd, timeout, env, log, step, k, reports, where, call_id=None):
    """One run of an S0 / S0j KiCad step: _run (its log entry names the step; JUDGE_MERGED 2.5), the helper's test
    hook (kicad_step.plan_cmd: PCBR_TEST_KICAD_PLAN, MERGED.md Q2 2.5.5) and the attempt record (JUDGE_MERGED 2.2;
    `reports`: the files the step must write, ingest's own done markers). -> (rc, out, err, seconds, record, start)
    call_id: the step's (kicad_step.new_call_id(), one per step; coordinator 11-17 02:2x), on its start / end lines.
    The user's own KiCad config (JUDGE_MERGED 3.4; coordinator 23:49): kicad_step.run's check, before and after the
    run (kicad_step.user_cfg_*); a change lists the files in the record's `user_config`, and the caller stops the step
    (_s0_ucfg_stop); after such a change no S0 / S0j run starts (KicadRunStop before the start)."""
    import kicad_step
    kicad_step.user_cfg_refuse(step, where)
    ucfg = kicad_step.user_cfg_fns()
    u_before = kicad_step.user_cfg_take(ucfg)
    kicad_step.started(step, k, where, call_id)   # the records file's start line (check finding 乙-1)
    t0 = time.time()
    with kicad_step.launch_scope():   # the helper's own attempt: the launch guard lets it through, its program gets
        # the helper's mark (JUDGE_MERGED 2.1; coordinator 11-17 12:5x on J's line 34)
        rc, out, err, dt = _run(kicad_step.plan_cmd(step, k, reports, where) or cmd, timeout,
                                kicad_step.child_env(env, call_id), log, step=step)
    att = kicad_step.attempt_record(k, rc, err == "timeout", dt, reports, t0, err)
    if kicad_step.user_cfg_check(ucfg, u_before, att, step, where, k):
        sys.stderr.write("pipeline: %s %s try %d: the user's own KiCad config changed (%s); no further attempt, no further "
                         "KiCad start in this process (JUDGE_MERGED 3.4)\n" % (where, step, k, ", ".join(att["user_config"])))
        sys.stderr.flush()
    kicad_step.ended(step, k, where, att, call_id)   # the records file's end line (check B 乙 N1; `after` comes later)
    return rc, out, err, dt, att, t0


def _s0_restore(snap, step, k, reports, att, where):
    """Before an S0 / S0j rerun (director 11-16 on check finding 乙-5: JUDGE_MERGED 3.4 applies to S0's own reruns):
    the job's KiCad config and cache put back to what the step's first attempt read (kicad_step.job_restore; the
    attempt's files kept under <dir of the first report>\\kicad_fail\\<step>_try<k>\\), then their listing hashes
    checked; att["after"] = {config, cache, wait_s}. -> True when the rerun may start. Without PCBR_KICAD_JOBDIR:
    "not checked", True."""
    import kicad_step
    base = os.path.dirname(os.path.abspath(reports[0])) if reports else (snap or {}).get("root") or "."
    after, ok = kicad_step.job_restore(snap, os.path.join(base, kicad_step.FAIL_DIR), "%s_try%d" % (step, k))
    after["wait_s"] = kicad_step.RETRY_WAIT_S if ok else 0
    att["after"] = after
    if not ok:
        sys.stderr.write("pipeline: %s %s try %d: not run again: KiCad config / cache listing hash differs after the "
                         "restore (config: %s; cache: %s)\n" % (where, step, k, after["config"], after["cache"]))
        sys.stderr.flush()
    return ok


def _s0_keep(step, where, atts, starts, t_step, call_id=None):
    """S0 / S0j's step record {step, where, call_id, ok, tries, failed_s} (JUDGE_MERGED 2.6) to the board's records
    (kicad_step.keep); failed_s = the time before the passing attempt (the whole step when none passed: the failed runs
    and the waits), also added to kicad_step.FAILED (a record only, ruling 1). The stage's own pass rule is unchanged:
    the record only describes the runs."""
    import kicad_step
    ok = bool(atts) and atts[-1]["cause"] is None and not atts[-1].get("user_config")
    if ok:
        failed = 0 if len(atts) == 1 else round(starts[-1] - t_step, 2)
    else:
        failed = round(time.time() - t_step, 2)
    rec = {"step": step, "where": where, "call_id": call_id, "ok": ok, "tries": atts, "failed_s": failed}
    kicad_step.keep(rec)
    kicad_step.add_failed(failed)
    return rec


def _s0_stops(att, k, tries_max):
    """after S0 / S0j's attempt k: True when no further attempt runs before the put-back, with the attempt's
    `stop_cause` (kicad_step.STOP_CAUSES; J2's R2-14): user_config_changed, or tries_used after the last allowed
    attempt failed; a passing attempt stops with none. A failed put-back is the caller's (put_back_failed)."""
    if att.get("user_config"):
        att["stop_cause"] = "user_config_changed"
        return True
    if att["cause"] is None:
        return True
    if k == tries_max:
        att["stop_cause"] = "tries_used"
        return True
    return False


def _s0_replay(rec, cmd, reports, timeout, env, pre, snap):
    """M26 U (K 11-17; final v2 F10 (b); coordinator 11-17 after M47): an S0 / S0j step that ended without a passing
    attempt, and not for the user's own config, leaves its replay record as kicad_step.run's steps do
    (kicad_step.write_replay: the call _s0_try ran, the inputs' stat replay_pre took before its first attempt, the
    job's config and cache as job_snapshot noted them). Its seconds and records are unchanged. -> the path or None"""
    import kicad_step
    if rec["ok"] or (rec["tries"] and rec["tries"][-1].get("user_config")):
        return None
    return kicad_step.write_replay(rec, "kicad-python", cmd, reports, (), timeout, (), (0,), False, env, pre, snap)


def _s0_ucfg_stop(rec, step, where):
    """after _s0_keep: the step's last attempt changed the user's own KiCad config -> the stop (kicad_step.user_cfg_stop:
    KicadRunStop("user_config_changed"), the record as .step_record) to raise; else None"""
    import kicad_step
    if rec["tries"] and rec["tries"][-1].get("user_config"):
        return kicad_step.user_cfg_stop(rec, step, where)
    return None


def _s0_fail(recs, where):
    """`fail` of a failed S0 / S0j (JUDGE_MERGED 2.5): its last step record's (kicad_step.fail_record); when that step
    passed and an output of the stage is missing, that step with cause no_report"""
    import kicad_step
    if not recs:
        return _fail("pipeline", where, None)
    f = kicad_step.fail_record(recs[-1], "kicad-python")
    if recs[-1]["ok"] or not f["cause"]:
        f["cause"] = "no_report"
    return f


S0_TRIES = 3   # JUDGE_MERGED 2.4 (M52): at most 3 starts of every S0 / S0j step, `strip` included


def _run_once(cmd, timeout, env, log, step, where, reports):
    """an S0 KiCad step without retry code of its own (`strip`; the test stand-in's whole S0), with its record. M52
    (owner 11-16 17:46, U_TEXTS 9-a): JUDGE_MERGED 2.4's rule, a failed attempt (any cause: 2.3) runs again after
    kicad_step.RETRY_WAIT_S (ruling 6), at most S0_TRIES starts in all, each in `log`. Before a rerun the job's KiCad
    config and cache are put back and checked (_s0_restore; a failed check: no rerun). `strip` writes its outputs
    anew on every run (ingest.strip: SaveBoard, the side files removed or written again), so a rerun moves nothing
    aside. The seconds returned are every run's, the checks after them and the waits (2.7)."""
    import kicad_step
    pre = kicad_step.replay_pre(cmd, reports, env)   # M26 U: stat only (K-L20); written only if the step fails
    t_step = time.time()
    snap = kicad_step.job_snapshot()   # what the first attempt reads (JUDGE_MERGED 3.4)
    cid = kicad_step.new_call_id()   # the step's call_id, on its lines and its record (coordinator 11-17 02:2x)
    dt, atts, starts = 0.0, [], []
    for k in range(1, S0_TRIES + 1):
        rc, out, err, dt_, att, t0 = _s0_try(cmd, timeout, env, log, step, k, reports, where, cid)
        dt += dt_
        atts.append(att)
        starts.append(t0)
        if _s0_stops(att, k, S0_TRIES):
            break
        t_r = time.time()
        ok_r = _s0_restore(snap, step, k, reports, att, where)
        dt += time.time() - t_r   # the check after a failed attempt is in S0's seconds (2.7)
        if not ok_r:
            att["stop_cause"] = "put_back_failed"
            break
        dt += kicad_step.rerun_wait()   # inside the caller's KiCad lock (ruling 8)
    srec = _s0_keep(step, where, atts, starts, t_step, cid)
    _s0_replay(srec, cmd, reports, timeout, env, pre, snap)
    st = _s0_ucfg_stop(srec, step, where)
    if st:
        raise st
    return rc, out, err, dt


def _run_fill(ingest, d, timeout, env, log, meta, key, where=None):
    """`ingest.py fill d` with JUDGE_MERGED 2.4's rule (M52, owner 11-16 17:46, U_TEXTS 9-a; before: A's bounded retry
    of crashes only, ingest._fill_pass, c223795): a failed fill (any cause: 2.3, an ordinary error exit and our own
    timeout included) runs again after kicad_step.RETRY_WAIT_S (ruling 6), at most S0_TRIES runs in all, each in
    `log`, the attempts in meta["fill_attempts"][key] (written always). The fill reads model.json / bare.kicad_pcb,
    which it does not change, so a rerun in the same dir is safe. The seconds returned are every run's and the waits
    (ruling 1).
    Its step record: step `fill` (S0) / `ref_fill` (S0j), report the board.pcbr it writes, `where` (default key).
    Before a rerun the job's KiCad config and cache are put back and checked (_s0_restore; a failed check: no rerun)."""
    import kicad_step
    step = "fill" if key == "S0" else "ref_fill"
    where = where or key
    reports = (os.path.join(d, "board.pcbr"),)
    fcmd = [_kicad_py(), ingest, "fill", d]
    pre = kicad_step.replay_pre(fcmd, reports, env)   # M26 U: stat only (K-L20); written only if the step fails
    t_step = time.time()
    snap = kicad_step.job_snapshot()   # what the first attempt reads (JUDGE_MERGED 3.4)
    cid = kicad_step.new_call_id()   # the step's call_id, on its lines and its record (coordinator 11-17 02:2x)
    dt, tries, atts, starts = 0.0, [], [], []
    for k in range(1, S0_TRIES + 1):
        rc, out, err, dt_, att, t0 = _s0_try(fcmd, timeout, env, log, step, k, reports, where, cid)
        dt += dt_
        tries.append({"rc": rc, "s": round(dt_, 3)})
        atts.append(att)
        starts.append(t0)
        if _s0_stops(att, k, S0_TRIES):
            break
        t_r = time.time()
        ok_r = _s0_restore(snap, step, k, reports, att, where)
        dt += time.time() - t_r   # the check after a failed attempt is in S0's seconds (2.7)
        if not ok_r:
            att["stop_cause"] = "put_back_failed"
            break
        dt += kicad_step.rerun_wait()
    meta.setdefault("fill_attempts", {})[key] = tries
    srec = _s0_keep(step, where, atts, starts, t_step, cid)
    _s0_replay(srec, fcmd, reports, timeout, env, pre, snap)
    st = _s0_ucfg_stop(srec, step, where)
    if st:
        raise st
    return rc, out, err, dt


# Retry rule: v2 3.4 (judge repo) as JUDGE_MERGED 2.4 writes it, every cause, at most 3 starts (M52, owner 11-16
# 17:46, U_TEXTS 9-a); S0's pass 1 and fill keep their own code for the files they move aside (9-a), with ruling
# 6's wait and the time rule of 2.7.
PASS1_TRIES = S0_TRIES
TEST_PASS1_SEGV_ENV = "PCBR_TEST_PASS1_SEGV"
_SEGV_SELF = ("import os, signal, sys\n"
              "try:\n"
              "    import resource\n"
              "    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))\n"
              "except Exception:\n"
              "    pass\n"
              "for p in sys.argv[1:]:\n"
              "    open(p, 'w').write('partial')\n"
              "os.kill(os.getpid(), signal.SIGSEGV)\n")


def _test_pass1_segv(key, clean):
    """Test hook of the pass-1 retry (judge repo tools/signoff_retry; nothing else sets it). With
    PCBR_TEST_PASS1_SEGV=<marker prefix> set and no file <prefix>.<key>, the first pass-1 run of stage `key` writes that
    marker and is replaced by a python process that writes "partial" into the `clean` files and kills itself with
    SIGSEGV, as a KiCad crash ends the run; the retry then runs the real command. Unset or empty (every production
    run): returns None at once and does nothing else."""
    pre = os.environ.get(TEST_PASS1_SEGV_ENV)
    if not pre:
        return None
    marker = "%s.%s" % (pre, key)
    if os.path.exists(marker):
        return None
    with open(marker, "w", encoding="utf-8") as f:
        f.write("pid %d\n" % os.getpid())
    return [sys.executable, "-c", _SEGV_SELF] + list(clean)


def _run_pass1(cmd, timeout, env, log, meta, key, clean=(), aside=(), reports=(), where=None):
    """S0's pass 1 (`ingest.py one`; `ref` for S0j) with pass 2's retry rule (_run_fill), JUDGE_MERGED 2.4's (M52,
    owner 11-16 17:46, U_TEXTS 9-a; before: crashes only): a failed run (any cause: 2.3; a signal, rc < 0; KiCad's
    zone fill raised, ingest.FILL_FAILED_RC 75; a Windows fault; an ordinary error exit, rc 1; our own timeout, _run's
    rc -9 with err "timeout"; rc 0 without its report) runs again after kicad_step.RETRY_WAIT_S (ruling 6), at most
    PASS1_TRIES runs in all; the `clean` files (the ones the stage removed before its first run) are removed first.
    Every run is one `log` entry as _run writes it (with the step name); a failed run's entry before a rerun gets
    "retry" (stage, try, the cause, rc, seconds), and the runs go to meta["pass1_attempts"][key] (written always).
    The seconds returned are every run's and the waits, so a failed run counts in S0's seconds and the board's
    time_s, as in pass 2 (ruling 1). Its step record: step `pass1` (`ref`
    for `ingest.py ref`), report `reports` (ingest's done marker: s0_stats.json, or human_stats.json), `where`
    (default key). `aside`: the out dir's board.pcbr.before_fill / board_neck.pcbr.before_fill. A pass 1 whose fill
    raised (rc 75) moves an earlier run's board.pcbr there (ingest.py run_one); after a retry that ends rc 0, a copy
    made in this stage is removed, as pass 2 removes its own after a good fill, and one that was there before stays.
    A first run that ends rc 0 is the stage's one _run call of before, with the same arguments. Before a rerun the job's
    KiCad config and cache are put back and checked (_s0_restore; a failed check: no rerun, the log entry says so)."""
    import kicad_step
    if TEST_PASS1_SEGV_ENV in env:   # the test hook stays in this process
        env = dict(env)
        env.pop(TEST_PASS1_SEGV_ENV)
    step = "ref" if len(cmd) > 2 and cmd[2] == "ref" else "pass1"
    where = where or key
    had = [f for f in aside if os.path.exists(f)]
    pre = kicad_step.replay_pre(cmd, reports, env)   # M26 U: stat only (K-L20); written only if the step fails
    t_step = time.time()
    snap = kicad_step.job_snapshot()   # what the first attempt reads (JUDGE_MERGED 3.4)
    cid = kicad_step.new_call_id()   # the step's call_id, on its lines and its record (coordinator 11-17 02:2x)
    dt, tries, atts, starts = 0.0, [], [], []
    for k in range(1, PASS1_TRIES + 1):
        hook = _test_pass1_segv(key, clean) if k == 1 else None
        rc, out, err, dt_, att, t0 = _s0_try(hook or cmd, timeout, env, log, step, k, reports, where, cid)
        dt += dt_
        tries.append({"try": k, "rc": rc, "s": round(dt_, 3)})
        atts.append(att)
        starts.append(t0)
        if _s0_stops(att, k, PASS1_TRIES):
            break
        import ingest as ingest_mod   # only after a failed run
        why = ("was ended by our time limit" if err == "timeout" else
               "ended 0 without its report" if rc == 0 else
               "died by signal %d" % -rc if rc < 0 else
               "failed: KiCad's zone fill raised" if rc == ingest_mod.FILL_FAILED_RC else
               "died by Windows fault 0x%08X" % rc if ingest_mod._crash_rc(rc) else
               "failed with exit status %d" % rc)
        for f in clean:
            if os.path.exists(f):
                os.remove(f)
        t_r = time.time()
        ok_r = _s0_restore(snap, step, k, reports, att, where)
        dt += time.time() - t_r   # the check after a failed attempt is in S0's seconds (2.7)
        log[-1]["retry"] = "S0 pass 1 (%s) try %d of at most %d %s (rc=%d) after %.2f s; %s" % (
            key, k, PASS1_TRIES, why, rc, dt_, "running it again in %d s" % kicad_step.RETRY_WAIT_S if ok_r else
            "not run again: KiCad config / cache listing hash differs after the restore")
        if not ok_r:
            att["stop_cause"] = "put_back_failed"
            break
        dt += kicad_step.rerun_wait()   # inside the caller's KiCad lock (ruling 8)
    meta.setdefault("pass1_attempts", {})[key] = tries
    if len(tries) > 1 and rc == 0:
        for f in aside:
            if f not in had and os.path.exists(f):
                os.remove(f)
    srec = _s0_keep(step, where, atts, starts, t_step, cid)
    _s0_replay(srec, cmd, reports, timeout, env, pre, snap)
    st = _s0_ucfg_stop(srec, step, where)
    if st:
        raise st
    return rc, out, err, dt


def _run(cmd, timeout, env, log, cwd=None, step=None):
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, env=env, cwd=cwd)
        rc, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        rc, out, err = -9, (e.stdout or "") if isinstance(e.stdout, str) else "", "timeout"
    dt = time.time() - t0
    result = ""
    for line in (out or "").splitlines():
        if line.startswith("RESULT"):
            result = line
    log.append({"cmd": [os.path.basename(c) if i == 0 else c for i, c in enumerate(cmd)], "rc": rc,
                "s": round(dt, 3), "result": result, "stderr": (err or "")[-800:]})
    if step:   # a KiCad step's run (JUDGE_MERGED 2.5)
        log[-1]["step"] = step
    return rc, out, err, dt


def _stat_f(routes_path, key, default):
    """A routes file's numeric STAT (the last one), else `default`."""
    v = default
    if os.path.exists(routes_path):
        with open(routes_path, encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("STAT " + key + " "):
                    try:
                        v = float(line.split()[2])
                    except (IndexError, ValueError):
                        pass
    return v


def _work_s(routes_path, default):
    """Work-clock seconds of the stage that wrote `routes_path` (STAT seconds_work; before the work
    clocks: STAT seconds, else `default`)."""
    return _stat_f(routes_path, "seconds_work", _stat_f(routes_path, "seconds", default))


def _ref_s(routes_path, default, k):
    """Seconds on the reference clock of the stage that wrote `routes_path`: STAT seconds_work / k; before
    the work clocks STAT seconds (wall); else `default`."""
    w = _stat_f(routes_path, "seconds_work", None)
    if w is not None:
        return w / k
    return _stat_f(routes_path, "seconds", default)


def opt_time_limit(ref_s, tier):
    """`pcbr opt --time-limit` (work seconds) for a budget of `ref_s` reference seconds (WORK_PER_REF_S)."""
    return ref_s * WORK_PER_REF_S[tier]["S5"]


def _open_time(routes_path):
    """Number of OPEN records left by S3's time limit (`OPEN <net> time`)."""
    n = 0
    if os.path.exists(routes_path):
        with open(routes_path, encoding="ascii", errors="replace") as f:
            for line in f:
                t = line.split()
                if len(t) >= 3 and t[0] == "OPEN" and t[2] == "time":
                    n += 1
    return n


def _read_open(routes_path):
    nets = []
    if os.path.exists(routes_path):
        with open(routes_path, encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("OPEN "):
                    nets.append(int(line.split()[1]))
    return nets


_NET_RE = re.compile(r"\[([^\[\]]+)\]\s*$")


def _env_pos(name):
    """A positive float from the environment, else None."""
    try:
        x = float(os.environ.get(name, "").strip())
    except ValueError:
        return None
    return x if x > 0 else None


def _lambda_mm():
    """lambda_v (mm per via) of S5 and the repair loop's score when leak-free. PCBR_LAMBDA_FREE_MM (MERGED P3's price
    arm; C's S3 reads the same variable, detail.rs lambda_free_mm, ee58228) when set, so S3, S5 and the repair loop
    run at one price; else PCBR_LAMBDA_NM (an S5-only price, P8); else LAMBDA_FREE_MM. Neither set: inert."""
    x = _env_pos("PCBR_LAMBDA_FREE_MM")
    if x is not None:
        return x
    x = _env_pos("PCBR_LAMBDA_NM")
    return x * 1e-6 if x is not None else LAMBDA_FREE_MM


# MERGED P3 switches, inert by default: PCBR_SEED0 (the seed of S3's attempt 0) and PCBR_LAMBDA_FREE_MM (the via price
# of S3, S5 and the repair loop). They reach S3 through _env_rust (os.environ); S5 gets the price as PCBR_LAMBDA_NM.
ARM_ENV = ("PCBR_SEED0", "PCBR_LAMBDA_FREE_MM")


def _arm_sig():
    """Stage-signature part of the P3 switches that are set ('' when neither is: the default signatures as before),
    so a work dir of one arm is never resumed as another."""
    return "".join("|%s=%s" % (k, os.environ[k].strip()) for k in ARM_ENV if os.environ.get(k, "").strip())


def _planetgt():
    """Rung H, PCBR_S3_PLANETGT=1 (design\\H_PLANETGT_DESIGN_20261120.md): S3 joins a zone net's pin groups to its own
    plane by vias; S1e hands over no served ball (P9)."""
    return os.environ.get("PCBR_S3_PLANETGT", "").strip() == "1"


def _pt_sig():
    """S3's signature part of PCBR_S3_PLANETGT ('' when off): `|s3pt`, `|ptf0` when PCBR_S3_PT_FIRST is 0, `|pts<um>`
    when PCBR_S3_PT_SHARE_UM is set to an integer >= 0 (the values pcbr reads; anything else is its default)."""
    if not _planetgt():
        return ""
    s = "|s3pt"
    if os.environ.get("PCBR_S3_PT_FIRST", "").strip() == "0":
        s += "|ptf0"
    v = os.environ.get("PCBR_S3_PT_SHARE_UM", "").strip()
    if re.fullmatch(r"[+-]?[0-9]+", v) and int(v) >= 0:   # what pcbr takes (an i64 >= 0)
        s += "|pts%d" % int(v)
    return s


S3RU_NEG1 = "0.7"   # UNTIL part B: round 1's PCBR_NEGFRAC


def _rn_k():
    """PCBR_S3R_RIPNEAR's rounds (s3_rounds.rn_rounds_env's rule, read here without importing s3_rounds); 0: off."""
    try:
        return max(0, int(os.environ.get("PCBR_S3R_RIPNEAR", "0").strip() or "0"))
    except ValueError:
        return 0


def _s3r_until(tier):
    """PCBR_S3R_UNTIL=1 with PCBR_S3R=1 on the hard tier (design\\H_S3RUNTIL_DESIGN_20261121.md), else None (off: the
    knobs are not read). The parts, each on by default: rounds (part A, s3_rounds.run(until=True); PCBR_S3R_UNTIL_ROUNDS=0
    off), neg1 (part B, round 1's PCBR_NEGFRAC; PCBR_S3R_UNTIL_NEG1=0 off, 0.3 .. 0.99 another value), sfs (part C,
    PCBR_S3_SFSWEEP=1 on every S3 call; PCBR_S3R_UNTIL_SFS=0 off); spn (PCBR_S3R_UNTIL_SPN=<x>, 1.5 <= x <= 6: work-s per
    residue net in rounds k >= 4; off unless set)."""
    g = lambda k: os.environ.get(k, "").strip()   # noqa: E731
    if tier != "hard" or g("PCBR_S3R") != "1" or g("PCBR_S3R_UNTIL") != "1":
        return None
    neg1, v = S3RU_NEG1, g("PCBR_S3R_UNTIL_NEG1")
    if v == "0":
        neg1 = None
    elif re.fullmatch(r"0\.[3-9][0-9]?", v):
        neg1 = v
    spn, v = None, g("PCBR_S3R_UNTIL_SPN")
    if re.fullmatch(r"[0-9]+(\.[0-9]+)?", v) and 1.5 <= float(v) <= 6.0:
        spn = float(v)
    return {"rounds": g("PCBR_S3R_UNTIL_ROUNDS") != "0", "neg1": neg1, "sfs": g("PCBR_S3R_UNTIL_SFS") != "0", "spn": spn}


def _s3r_rsv_on():
    """RESERVE: PCBR_S3R_RESERVE=1 with PCBR_S3R=1 (each value stripped; py\\s3_rounds.py reserve_round). Off (unset, any
    other value, or without PCBR_S3R=1): False, and nothing reads anything of it."""
    return os.environ.get("PCBR_S3R", "").strip() == "1" and os.environ.get("PCBR_S3R_RESERVE", "").strip() == "1"


def _s3r_rsv_credit_on():
    """RESERVE credit: PCBR_S3R_RSV_CREDIT=1 with RESERVE on (RSV_CREDIT). Off: False, nothing read."""
    return _s3r_rsv_on() and os.environ.get("PCBR_S3R_RSV_CREDIT", "").strip() == "1"


def _rsv_credit(rv):
    """S6's wall credit of a RESERVE record: min(its seconds, RSV_CREDIT_MAX_S) when its round ran, else 0.0"""
    if not isinstance(rv, dict) or not rv.get("ran"):
        return 0.0
    return round(min(max(float(rv.get("seconds") or 0.0), 0.0), RSV_CREDIT_MAX_S), 3)


def _until_sig(u):
    """S3's signature part of PCBR_S3R_UNTIL ('' when off): `|until`, then `:r0` (rounds off), `:n<v>` (round 1's
    NEGFRAC not 0.7; `:n0` none), `:s0` (SFSWEEP off), `:t<x>` (SPN set)."""
    if not u:
        return ""
    return ("|until" + ("" if u["rounds"] else ":r0") + ("" if u["neg1"] == S3RU_NEG1 else ":n%s" % (u["neg1"] or "0"))
            + ("" if u["sfs"] else ":s0") + (":t%g" % u["spn"] if u["spn"] else ""))


def _latekeep_sig():
    """Rung H, PCBR_S3_LATEKEEP=1 (design\\H_PTFAST_FLOOD_DIAG.md §3, the director's ruling 11-21; rs\\src\\detail\\latekeep.rs):
    a late negotiation pass leaves a plane-mode net's copper instead of re-planning it into the deadline. `|latekeep` when
    the value strips to '1' and PCBR_S3_PLANETGT=1 (pcbr acts on it only then); '' otherwise, and pcbr's copper is then the
    switch-off copper."""
    return "|latekeep" if _planetgt() and os.environ.get("PCBR_S3_LATEKEEP", "").strip() == "1" else ""


def _zpocket_sig():
    """Rung H, PCBR_S3_ZPOCKET (design\\H_ZPOCKET_SEED_FABLE.md, the director's ruling 11-21; rs\\src\\detail\\pt.rs
    zp_label / zpocket_seeds): S3's plane-mode plans seed the pin groups fixed copper walls into a pocket up front.
    `|zpocket1` / `|zpocket2` for the values pcbr reads (1, 2), with PCBR_S3_PLANETGT=1 only (pcbr acts on it only
    then); '' otherwise, and pcbr's copper is then the switch-off copper."""
    v = os.environ.get("PCBR_S3_ZPOCKET", "").strip()
    return "|zpocket" + v if _planetgt() and v in ("1", "2") else ""


def _ef_sig():
    """S3's signature part of rung H EARLYFAIL (PCBR_S3_EARLYFAIL, stripped, as rs\\src\\detail\\ef.rs ef_mode_of reads it):
    '|s3ef' for 1, '|s3efsh' for shadow, '|s3efv' for verify (test-only); '' for unset or any other value, where pcbr runs
    its parent's code (the signature as before). So a work dir of one mode is never resumed in another; S3r (sig3 + |r)
    follows, and S5 / S6 hash their input routes."""
    return {"1": "|s3ef", "shadow": "|s3efsh", "verify": "|s3efv"}.get(os.environ.get("PCBR_S3_EARLYFAIL", "").strip(), "")


def _route_errs(row):
    """Our routing-attributable DRC errors: KiCad error items holding a track / arc / via of ours."""
    v = row.get("drc_route_errors")
    if v is None:
        v = sum((row.get("drc_route_by_type") or {}).values())
    return int(v or 0)


def _clean(row):
    """The repair loop's goal. Leak-free: complete and no routing-attributable DRC error. HUMAN_REF: C1 and C2
    (DRC excess over the human board)."""
    if HUMAN_REF:   # the sign-off's own C2 (JUDGE_MERGED X15.2: the _pipeline name; measurement mode only)
        return bool(row.get("c1_complete") and row.get("c2_drc_clean_pipeline"))
    return bool(row.get("c1_complete")) and _route_errs(row) == 0


def _score(row):
    """Order of sign-off results (higher is better). Leak-free: fewer open connections, then fewer routing DRC
    errors of ours, then lower WL + lambda_v * vias (our sign-off numbers only). HUMAN_REF: all four, C1, C2, fewer
    unconnected, fewer excess errors, C3 (the sign-off's own verdicts, the _pipeline names of X15.2).
    JUDGE_MERGED X7.1: a missing count is never read as 0; a result without its open count, via count or length
    ranks below every result that has all three (first element), and such results tie with each other."""
    wl = row.get("wl_exact_mm")
    if wl is None:
        wl = row.get("wl_mm")
    if row.get("unconnected") is None or row.get("vias") is None or wl is None:
        return (False,)
    if not HUMAN_REF:
        return (True, -row["unconnected"], -_route_errs(row), -(float(wl) + _lambda_mm() * row["vias"]))
    ex = row.get("excess_drc")
    return (True, bool(row.get("all4_pipeline")), bool(row.get("c1_complete")), bool(row.get("c2_drc_clean_pipeline")),
            -row["unconnected"], ex is not None, -(ex or 0), bool(row.get("c3_vias_wl")))


def _drc_nets(wd, row):
    """Net names KiCad blames: (unconnected items, nets to rip). Leak-free: every net named in a DRC error that
    holds a track / arc / via of ours (out.kicad_pcb's copper; absolute, nothing compared with the human).
    HUMAN_REF: every net named in an error of a type where we exceed the human board."""
    unc, bad = set(), set()
    try:
        with open(os.path.join(wd, "drc", "drc.json"), encoding="utf-8") as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        return unc, bad
    for u in d.get("unconnected_items", []):
        for it in u.get("items", []):
            m = _NET_RE.search(it.get("description", ""))
            if m:
                unc.add(m.group(1))
    if not HUMAN_REF:
        import evaluate
        ours = evaluate.route_uuids(os.path.join(wd, "out.kicad_pcb"))
        for v in d.get("violations", []):
            items = v.get("items", [])
            if v.get("severity") == "error" and any(it.get("uuid") in ours for it in items):
                for it in items:
                    m = _NET_RE.search(it.get("description", ""))
                    if m:
                        bad.add(m.group(1))
        return unc, bad
    types = {k.split(":", 1)[-1] for k in (row.get("excess_by_type") or {})}
    for v in d.get("violations", []):
        if v.get("type") in types:
            for it in v.get("items", []):
                m = _NET_RE.search(it.get("description", ""))
                if m:
                    bad.add(m.group(1))
    return unc, bad


def _net_ids(board_file):
    import plan_nets
    return {x["name"]: n for n, x in plan_nets.read_board(board_file)["nets"].items()}


def _strip_nets(src, dst, drop, open_nets):
    """Copy a routes file without the copper of `drop`; OPEN records for `open_nets` added."""
    with open(src, encoding="ascii", errors="replace") as f:
        lines = f.read().split("\n")
    have_open = {int(line.split()[1]) for line in lines if line.startswith("OPEN ")}
    out, added = [], False
    for line in lines:
        t = line.split()
        if t and t[0] in ("T", "V") and len(t) > 1 and int(t[1]) in drop:
            continue
        if t and t[0] in ("STAT", "END") and not added:
            for n in sorted(set(open_nets) - have_open):
                out.append("OPEN %d s6-repair" % n)
            added = True
        out.append(line)
    with open(dst, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(out))


def _fail(process, where, step, rcs=(), cause="error", tries=0):
    """a failure row's `fail` (JUDGE_MERGED 2.5): the process that ended the run, where, the step, every attempt's
    status, the cause (the first failed attempt's), the number of tries"""
    return {"process": process, "where": where, "step": step, "rcs": list(rcs), "cause": cause, "tries": tries}


def _fail_of(e, where, step):
    """`fail` of an exception that ended S6: a KiCad step's own (KicadStepError.fail), else the pipeline's"""
    f = getattr(e, "fail", None)
    if isinstance(f, dict):
        return dict(f)
    return _fail("pipeline", getattr(e, "signoff_where", None) or where, step)


def _fail_pcbr(where, step, rc, err, ok_rc, have_report):
    """`fail` of a pcbr step (S3 detail) from _run's rc / err"""
    import kicad_step
    if err == "timeout":
        return _fail("pcbr", where, step, [None], "timeout", 1)
    cause = "signal" if kicad_step.is_signal(rc) else "exit" if not ok_rc else "no_report" if not have_report else "error"
    return _fail("pcbr", where, step, [rc], cause, 1)


def _kicad_fields(row, recs):
    """the row's KiCad record fields (JUDGE_MERGED 2.5 / 2.6), on every row: kicad_step.row_fields (kicad_steps in
    start order, kicad_retried, t_kicad_failed_s without the judge side's steps, kicad_step.judge_side,
    t_signoff_failed_s); the bench's crash and timeout rows get the same fields from kicad_step.dead_row"""
    import kicad_step
    kicad_step.row_fields(row, recs)


def repair_loop(wd, orig, board_file, pcbr, row, lim, budget, log, meta, loops=3, s6_nom=None,
                k5=1.0, judge_dir=None, where="S6", wall=None):
    """S6 repair (ARCH §1.1): nets KiCad reports unconnected keep their copper and are completed by
    `pcbr opt`; nets in excess DRC errors lose their copper and are routed again; each loop is signed
    off and the best result kept (its files restored when a later loop is worse). With `s6_nom` the
    budget is counted on the deterministic clock (opt work seconds / k5 + s6_nom per sign-off), else on
    the wall; opt gets k5 x its budget as work seconds (WORK_PER_REF_S). Loop k's sign-off is labelled
    "<where> repair <k>"; an exception it raises carries the history so far (.repair_hist, its own loop included).
    `wall` (STITCH on only, fix 5; None off, the loop as before): fix 3's wall budget (_stitch_wall); a loop starts only
    when its `pcbr opt` at its kill and then its sign-off at KICAD_TRIES attempts fit in the room."""
    import signoff
    p = lambda name: os.path.join(wd, name)  # noqa: E731
    t0 = time.time()
    w_rep = LOCK_WAIT["s"]
    best, best_routes = row, p("opt.routes")
    hist = []
    names = None
    src = p("opt.routes")
    det_spent = 0.0
    for k in range(1, loops + 1):
        if s6_nom is not None:
            left = budget - det_spent
        else:
            left = budget - (time.time() - t0 - (LOCK_WAIT["s"] - w_rep))
        if left < 30:
            hist.append({"loop": k, "skipped": "budget %.0f s left" % left})
            break
        unc, bad = _drc_nets(wd, best)
        if names is None:
            names = _net_ids(board_file)
        open_ids = {names[n] for n in unc if n in names} | set(_read_open(src))
        drop = {names[n] for n in bad if n in names} - open_ids
        if not open_ids and not drop:
            hist.append({"loop": k, "skipped": "no net named"})
            break
        if wall is not None:   # fix 5 (STITCH on only): the opt at its kill, then the sign-off, inside fix 3's budget
            need = max(10.0, min(lim["S5"] * 0.8 * (1 + k), left * 0.5)) * k5 * S5_BACKSTOP + 60 + STITCH_CHECK_KILL_S \
                + wall["w_sign"]()
            room = wall["room"]()
            if room < need:
                hist.append({"loop": k, "skipped": "wall budget: room %.0f s < %.0f s" % (room, need)})
                wall["stopped"] = "repair %d" % k
                break
        rin, rout = p("rep%d_in.routes" % k), p("rep%d.routes" % k)
        _strip_nets(best_routes, rin, drop, open_ids)
        tl = max(10.0, min(lim["S5"] * 0.8 * (1 + k), left * 0.5))
        tlw = tl * k5
        env = _opt_env(wd, rin, meta)
        rc, out, err, dt = _run_router([pcbr, "opt", board_file, rin, rout, "--time-limit", "%.0f" % tlw], tlw * S5_BACKSTOP + 60, env, log, wd)
        # a `pcbr opt` run on its wall backstop (or our kill): the row's s5_backstop (REVIEW_BACKSTOP.md step 2)
        bsk = {"backstop": 1} if (err == "timeout" or (os.path.exists(rout) and _backstop(rout))) else {}
        if rc not in (0, 1) or not os.path.exists(rout):
            hist.append(dict({"loop": k, "opt_rc": rc}, **bsk))
            break
        det_spent += _ref_s(rout, dt, k5) + (s6_nom or 0.0)
        # keep the files of the best result: sign-off overwrites out.kicad_pcb, drc\, out_stats.json
        bk = p("s6_best")
        if os.path.isdir(bk):
            shutil.rmtree(bk, ignore_errors=True)
        os.makedirs(bk)
        for name in ("out.kicad_pcb", "out_stats.json", "apply.json"):
            if os.path.exists(p(name)):
                shutil.copy2(p(name), os.path.join(bk, name))
        if os.path.isdir(p("drc")):
            shutil.copytree(p("drc"), os.path.join(bk, "drc"))
        try:
            with kicad_lock():
                r2 = signoff.signoff(wd, orig, rout,
                                     time_s=(best.get("time_s") or 0) + (time.time() - t0) - (LOCK_WAIT["s"] - w_rep), out=None,
                                     judge_dir=judge_dir, where="%s repair %d" % (where, k))
        except Exception as e:   # ruling 5: run_board writes the failure row; the history goes with the exception
            hist.append(dict({"loop": k, "open": sorted(open_ids), "drop": sorted(drop), "opt_s": round(dt, 1)}, **bsk))
            try:
                e.repair_hist = hist
            except Exception:  # noqa: BLE001
                pass
            raise
        hist.append(dict({"loop": k, "open": sorted(open_ids), "drop": sorted(drop), "opt_s": round(dt, 1),
                          "unconnected": r2.get("unconnected"), "route_errs": _route_errs(r2), "excess": r2.get("excess_drc"),
                          "all4_pipeline": r2.get("all4_pipeline")}, **bsk))
        if r2.get("kicad_retried"):   # a retried KiCad step stays in the history, kept or not
            hist[-1]["kicad_retried"] = True
        if wall is not None:   # fix 5: the board's longest sign-off so far
            wall["sign_s"] = max(wall["sign_s"], float(r2.get("t_signoff_s") or 0.0))
        if _score(r2) > _score(best):
            best, best_routes = r2, rout
            src = rout
            if _clean(best):
                break
        else:
            # put the better sign-off files back
            for name in ("out.kicad_pcb", "out_stats.json", "apply.json"):
                if os.path.exists(os.path.join(bk, name)):
                    shutil.copy2(os.path.join(bk, name), p(name))
            if os.path.isdir(os.path.join(bk, "drc")):
                shutil.rmtree(p("drc"), ignore_errors=True)
                shutil.copytree(os.path.join(bk, "drc"), p("drc"))
            break  # the next loop would start from the same routes
    spent = time.time() - t0 - (LOCK_WAIT["s"] - w_rep)
    best = dict(best)
    if best_routes != p("opt.routes"):
        shutil.copyfile(p("opt.routes"), p("opt_s5.routes"))
        shutil.copyfile(best_routes, p("opt.routes"))
    best["time_s"] = round((row.get("time_s") or 0) + spent, 2)
    best["c5_time"] = best["time_s"] <= 3600
    best["c5_m1"] = best["time_s"] <= 60
    best["all4_pipeline"] = bool(best["c1_complete"] and best["c2_drc_clean_pipeline"] and best["c3_vias_wl"] and best["c5_time"])
    best["s6_repair"] = hist
    best["t_repair_s"] = round(spent, 2)
    if s6_nom is not None:
        best["t_repair_det_s"] = round(det_spent, 2)
    return best, hist


# ---- STITCH (PCBR_S6_STITCH=1 only; nothing below runs with the switch off)
def _stitch_sig():
    """S6's signature part of STITCH: '|stitch' on (v2.1), '|stitch|fb22e' on with the v2.2 fallback (S6_STITCH_FB: a
    work dir of the other is never resumed; fb22e, not 5598e44 / d486232's fb22, 8c42ace's fb22b, 94be7c3's fb22c nor
    15caa32's fb22d: S6's signature reads no pipeline.py, so a stored S6 of their fallback (any exception of a
    sign-off; any KicadStepError; any signal status) would be resumed as this one's, a KicadStepError whose statuses
    are all in the crash set: _stitch_fb_class), '' off (as before)"""
    return (("|stitch|fb22e" if S6_STITCH_FB else "|stitch") + ("|cul" if S6_CULPRIT else "")
            + ("|skr" if S6_SKIPREP else "") + ("|vip1" if S6_VIP1 else "") + ("|ctie" if S6_CAPTIE else "")) if S6_STITCH else ""


def _stitch_better(r2, best, captie=False):
    """STITCH's keep rule -> (kept, why): _score higher and our routing DRC errors not higher (§4.1 / §4.5), and no key
    of our own drc_by_type (any severity, the sign-off's own count of our board) higher than in the sign-off it would
    replace (review 乙-3; director 11-23: a stitch can raise a type that names no copper of ours). A missing
    drc_by_type is never read as 0: not kept. CAPTIE (S6_CAPTIE): both at KiCad's cap -> U and length are not
    compared (the cap hides the joins), only our routing DRC errors and the drc_by_type keys; stitch_loop's sets only
    (captie=True), never the old loop's result (it rips nets up)."""
    tie = (captie and S6_CAPTIE and _score(r2)[0] and r2.get("unconnected") == KICAD_UNC_CAP
           and best.get("unconnected") == KICAD_UNC_CAP)
    if tie:
        if _route_errs(r2) > _route_errs(best):
            return False, "capped tie: route errs up"
    elif not (_score(r2) > _score(best) and _route_errs(r2) <= _route_errs(best)):
        return False, "not better"
    a, b = r2.get("drc_by_type"), best.get("drc_by_type")
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False, "no drc_by_type"
    up = sorted(k for k in a if (a.get(k) or 0) > (b.get(k) or 0))
    if up:
        return False, "drc type up: " + ", ".join("%s %d>%d" % (k, a[k], b.get(k) or 0) for k in up[:4])
    return True, None


def _stitch_wall(row, t_start, sign_s):
    """fix 5 (director 11-23): fix 3's budget for the old loop after STITCH, on stitch_loop's clock and end: clock =
    max(the row's time_s at the call + the wall since - the KiCad lock wait since, the wall since run_board started -
    every KiCad lock wait of the board); room = HT_TIMEOUT - STITCH_MARGIN_S - STITCH_TAIL_S - clock; a sign-off's
    worst case KICAD_TRIES x the board's longest sign-off so far + 2 x (KICAD_TRIES - 1) x RETRY_WAIT_S
    -> {room(), w_sign(), sign_s, stopped, end_s}"""
    import kicad_step
    t0, w0, t_row0 = time.time(), LOCK_WAIT["s"], float(row.get("time_s") or 0.0)
    w = {"end_s": HT_TIMEOUT - STITCH_MARGIN_S - STITCH_TAIL_S, "sign_s": float(sign_s or 0.0), "stopped": None}
    if RSV_CREDIT["s"] > 0:   # RESERVE credit (on only): the end moves by the credit; credit_s for the anchor
        w["end_s"] += RSV_CREDIT["s"]
        w["credit_s"] = RSV_CREDIT["s"]

    def room():
        now = time.time()
        return w["end_s"] - max(t_row0 + (now - t0) - (LOCK_WAIT["s"] - w0), now - t_start - LOCK_WAIT["s"])
    w["room"] = room
    w["w_sign"] = lambda: kicad_step.KICAD_TRIES * w["sign_s"] + 2 * (kicad_step.KICAD_TRIES - 1) * kicad_step.RETRY_WAIT_S
    return w


def _stitch_snap(wd, name, back=False):
    """fix 5: our sign-off files (out.kicad_pcb, out_stats.json, apply.json, drc\\) and opt.routes copied to <wd>\\<name>,
    or (back) put back from it"""
    src, dst = (os.path.join(wd, name), wd) if back else (wd, os.path.join(wd, name))
    if not back:
        if os.path.isdir(dst):
            shutil.rmtree(dst, ignore_errors=True)
        os.makedirs(dst)
    for n in ("out.kicad_pcb", "out_stats.json", "apply.json", "opt.routes"):
        if os.path.exists(os.path.join(src, n)):
            shutil.copy2(os.path.join(src, n), os.path.join(dst, n))
    if os.path.isdir(os.path.join(src, "drc")):
        if back:
            shutil.rmtree(os.path.join(dst, "drc"), ignore_errors=True)
        shutil.copytree(os.path.join(src, "drc"), os.path.join(dst, "drc"))


STITCH_FB_STOPS = ("tries_used", "no_rerun")   # v2.2 (A): the stop causes (kicad_step.STOP_CAUSES) that fall back
# v2.2 (A; 丙-F1, the director 11-23 ~15:2xZ): the statuses that count as a crash, explicit. Any other status is no
# crash (v2.1's failure row), kicad_step's cause 'signal' or not: SIGKILL -9 (a memory guard, the OOM killer, a manual
# kill), SIGTERM -15, SIGINT -2, SIGHUP -1, SIGXCPU -24 / SIGXFSZ -25 (rlimits), every other negative status,
# 0xC000013A STATUS_CONTROL_C_EXIT, 0xFFFFFFFF (exit(-1)), a Windows status written signed (-1073741819), and every
# other NTSTATUS (0xE06D7363, an unhandled C++ exception, included; MSVC's abort() exits 3: cause exit)
STITCH_CRASH_POSIX = (
    -4,    # SIGILL   illegal instruction
    -6,    # SIGABRT  abort() (assert, std::terminate, glibc's heap checks)
    -7,    # SIGBUS   bus error
    -8,    # SIGFPE   arithmetic fault (integer divide by zero)
    -11,   # SIGSEGV  segmentation fault
)
STITCH_CRASH_WIN = (
    0xC0000005,   # STATUS_ACCESS_VIOLATION
    0xC000001D,   # STATUS_ILLEGAL_INSTRUCTION
    0xC0000096,   # STATUS_PRIVILEGED_INSTRUCTION
    0xC0000094,   # STATUS_INTEGER_DIVIDE_BY_ZERO
    0xC000008E,   # STATUS_FLOAT_DIVIDE_BY_ZERO
    0xC00000FD,   # STATUS_STACK_OVERFLOW
    0xC0000409,   # STATUS_STACK_BUFFER_OVERRUN (/GS cookie, and every __fastfail)
    0xC0000602,   # STATUS_FAIL_FAST_EXCEPTION (RaiseFailFastException)
    0xC0000374,   # STATUS_HEAP_CORRUPTION
)
STITCH_CRASH_RCS = frozenset(STITCH_CRASH_POSIX + STITCH_CRASH_WIN)   # both, on every OS (the built cases pin each)


def _stitch_fb_attempts(e):
    """v2.2 (A; the coordinator 11-23 ~10:3xZ): the attempts of a KicadStepError's step -> {causes, rcs, stop_cause,
    stops}, or None when there is no readable attempt list (fail closed: _stitch_fb_class False). The authoritative
    list is the step record's, e.record["tries"] (kicad_step.run :1395 / :1423, one attempt record each: rc, cause by
    _cause :1304, the last attempt's stop_cause :1441 / :1449-1465); e.fail (fail_record :417) keeps only the rcs, the
    first cause and a count, no attempt's cause and no stop_cause. An inner step's re-raise (harness evaluate.py:634-636)
    has the inner step's own record (<out>.kicad_fail.json) as .record, with its attempts, and the row's inner records as
    .inner: every other record of that step there (the list :635 builds .fail from: an earlier run of it, one an outer
    attempt cut off included) is read too, before .record's. causes / rcs: every attempt's in that order; stop_cause:
    .record's last attempt's; stops: each record's last attempt's. A record without a non-empty list of attempt
    records (none, not a dict, no or empty tries: kicad_step's refusal before any attempt, row_starts_used) -> None."""
    rec = getattr(e, "record", None)
    if not isinstance(rec, dict):
        return None
    inner = getattr(e, "inner", None)
    # 丙-F2 (open, the director 11-23): an inner step's re-raise is read by its inner step's records only; the outer
    # step's own attempts and stop (e.__cause__.record, fab_floor's) are not read. Tighten this (read e.__cause__.record
    # too, or fail closed on any re-raise) before any inner=True step joins a sign-off; none does today (signoff.py)
    same = [r for r in (inner if isinstance(inner, list) else []) if isinstance(r, dict) and r is not rec
            and r.get("step") == rec.get("step") and r.get("tries") != rec.get("tries")]
    out = {"causes": [], "rcs": [], "stop_cause": None, "stops": []}
    for r in same + [rec]:
        tries = r.get("tries")
        if not isinstance(tries, list) or not tries or not all(isinstance(t, dict) for t in tries):
            return None
        out["causes"] += [t.get("cause") for t in tries]
        out["rcs"] += [t.get("rc") for t in tries]
        out["stops"].append(tries[-1].get("stop_cause"))
    out["stop_cause"] = out["stops"][-1]
    return out


def _stitch_fb_class(e):
    """v2.2 (A): does this exception of a STITCH sign-off fall back? Only a KiCad crash (the director 11-23: KiCad's
    crashes only, not our own code; narrowed by the coordinator 11-23 ~10:3xZ): all of (1) a kicad_step.KicadStepError
    (kicad_step.py:176, raised by kicad_step.run at :1486-1491 after a step's last attempt), the class of every KiCad
    step of a sign-off: apply (signoff.py:514), the DRC step (evaluate.run_drc -> kicad_step.run, harness
    evaluate.py:221) and an inner step's re-raise (evaluate.py:634); (2) every attempt that ran (_stitch_fb_attempts:
    the step record's tries) has cause 'signal' and a status in the crash set (STITCH_CRASH_RCS, an int: SIGILL,
    SIGABRT, SIGBUS, SIGFPE, SIGSEGV; the named NTSTATUS crash codes; 丙-F1); (3) the step stopped for tries_used or
    no_rerun (STITCH_FB_STOPS; every record of an inner step).
    False, v2.1's failure row: any exit / no_report / timeout attempt, one in a mix too; a signal status outside the
    crash set (SIGKILL, SIGTERM, SIGINT, SIGHUP, the rlimit signals, 0xC000013A, 0xFFFFFFFF, ...); a stop for
    input_changed, row_starts_used, user_config_changed, process_ended or put_back_failed; a KicadStepError with no
    readable attempt
    list; every other exception (our own Python, OSError, signoff.PinError, a LeakError, kicad_env's refusal as a
    RuntimeError). kicad_step.KicadRunStop (KicadJobDirError with it) is a BaseException: no `except Exception` takes it"""
    import kicad_step
    if not isinstance(e, kicad_step.KicadStepError):
        return False
    a = _stitch_fb_attempts(e)
    # input_changed is no crash-class stop here: on a sign-off's steps the step's own output is a report, never a
    # watched command-line input (apply: out.kicad_pcb, signoff.py:514-515), so a changed input stays v2.1's failure
    # row (fail closed) until kicad_step puts the inputs back before each retry (ENV-2 item 10; the coordinator 11-23)
    return (a is not None and all(c == "signal" for c in a["causes"])
            and all(isinstance(r, int) and not isinstance(r, bool) and r in STITCH_CRASH_RCS for r in a["rcs"])
            and all(s in STITCH_FB_STOPS for s in a["stops"]))


def _stitch_fb_evidence(wd, tag):
    """v2.2 (A; review 乙-1): before a fallback's restore() replaces <wd>\\drc, the failed DRC step's own evidence
    <wd>\\drc\\kicad_fail (its attempts' files and drc_replay.json; kicad_step keeps it, JM 5.1 :322) is moved (renamed,
    nothing copied or deleted) to <wd>\\kicad_fail\\fallback_<tag>_drc (_2, _3, ... when taken; kicad_fail is in
    kicad_step.KEEP_NAMES) -> its path under wd, or None when there is none"""
    import kicad_step
    src = os.path.join(wd, "drc", kicad_step.FAIL_DIR)
    if not os.path.isdir(src):
        return None
    base = os.path.join(wd, kicad_step.FAIL_DIR)
    os.makedirs(base, exist_ok=True)
    name, n = "fallback_%s_drc" % tag.replace(" ", ""), 2
    dst = os.path.join(base, name)
    while os.path.exists(dst):
        dst, n = os.path.join(base, "%s_%d" % (name, n)), n + 1
    os.rename(src, dst)
    return os.path.relpath(dst, wd)


def _stitch_fallback(e, k, where, tag, t_s, w_s, best_at, bk, best_routes):
    """v2.2 (A): the record of STITCH sign-off '<where> stitch <tag>' (round k, started at t_s with the KiCad lock wait
    then w_s) that raised `e` (a KicadStepError: _stitch_fb_class) -> the STITCH record's `fallback`, one per-board
    read-out column's fields: name (the failed KiCad step at its sign-off, from e.fail, e.g. 'apply@S6 stitch 1' or
    'drc@S6 stitch 1'; 'signoff@<label>' without it), round, step ('sign-off'), kind (round, group or clean), where,
    rcs (every attempt's status, each in STITCH_CRASH_RCS), causes (every attempt's cause, all 'signal') and
    stop_cause (tries_used or no_rerun): all three _stitch_fb_attempts', from the step record, rcs[i] and causes[i] the
    same attempt's (e.fail's rcs without it); cause, tries, process (e.fail's), error_type, error (its text, 300
    chars), failed_step_s; to /
    restored / restored_from: the best sign-off so far whose files come back from s6_best\\ (best_at: its label and
    'first' or 'round <k>'; the files; the routes file opt.routes gets); evidence: set by sign() (the DRC step's
    kicad_fail moved, _stitch_fb_evidence); dropped: set by stitch_loop when the round ends"""
    f = getattr(e, "fail", None)
    f = f if isinstance(f, dict) else {}
    a = _stitch_fb_attempts(e) or {}
    label = "%s stitch %s" % (where, tag)
    name = "%s@%s" % (f["step"], f["where"]) if f.get("step") and f.get("where") else "signoff@%s" % label
    files = [n for n in ("out.kicad_pcb", "out_stats.json", "apply.json") if os.path.exists(os.path.join(bk, n))]
    files += ["drc\\"] if os.path.isdir(os.path.join(bk, "drc")) else []
    return {"name": name, "round": k, "step": "sign-off", "kind": "clean" if "clean" in tag else "group" if " g" in tag else "round",
            "where": getattr(e, "signoff_where", None) or label, "rcs": a["rcs"] if "rcs" in a else f.get("rcs"),
            "cause": f.get("cause"),
            "tries": f.get("tries"), "process": f.get("process"), "causes": a.get("causes"),
            "stop_cause": a.get("stop_cause"), "error_type": type(e).__name__,
            "error": ("%s: %s" % (type(e).__name__, e))[:300],
            "to": "the best sign-off so far: %s (%s)" % (best_at["from"], best_at["signoff"]), "restored_from": "s6_best",
            "restored": {"signoff": best_at["signoff"], "from": best_at["from"], "files": files,
                         "routes": os.path.basename(best_routes)},
            "evidence": None, "dropped": None, "failed_step_s": round(time.time() - t_s - (LOCK_WAIT["s"] - w_s), 1)}


def _stitch_after_old(wd, pre, row, hist, wall, rec):
    """fix 5: the old loop's result after STITCH. Kept when the loop replaced opt.routes (a sign-off of it kept by its
    own rule) and the result is _stitch_better than STITCH's (pre: _score higher, routing errors and every
    drc_by_type key not higher); else STITCH's files come back (s6_prerep) and the row is STITCH's, with the loop's
    seconds in its time_s (JM 2.7) and the loop's records -> the row"""
    def rd(path):
        try:
            with open(path, "rb") as f:
                return f.read()
        except OSError:
            return None
    ran = sum(1 for h in hist or [] if "opt_rc" in h or "unconnected" in h)
    changed = rd(os.path.join(wd, "opt.routes")) != rd(os.path.join(wd, "s6_prerep", "opt.routes"))
    kept, why = False, None
    if changed:
        kept, why = _stitch_better(row, pre)
        if not kept:
            _stitch_snap(wd, "s6_prerep", back=True)
            row = dict(pre, **{k: row[k] for k in ("time_s", "s6_repair", "t_repair_s", "t_repair_det_s") if k in row})
            row["c5_time"] = row["time_s"] <= 3600
            row["c5_m1"] = row["time_s"] <= 60
            row["all4_pipeline"] = bool(row["c1_complete"] and row["c2_drc_clean_pipeline"] and row["c3_vias_wl"] and row["c5_time"])
    elif ran:
        why = "no loop kept"
    else:
        why = (hist[-1].get("skipped") if hist else None) or "no loop ran"
    if rec is not None:
        rec.update(old_loop_ran=ran, old_loop_kept=kept, old_loop_why=why,
                   old_loop_wall={"stopped": wall["stopped"], "room_s": round(wall["room"](), 1), "sign_s": round(wall["sign_s"], 2)})
    return row


def _stitch_write(src, dst, tracks, vias, k):
    """dst = the routes file src with the stitches appended after its last copper record (flag '-'; the existing T / V
    indices, ARC and VFLASH references unchanged) and STAT s6l_* lines before END -> (T count, V count) of src"""
    with open(src, encoding="ascii", errors="replace") as f:
        lines = f.read().split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    last, nt, nv = 0, 0, 0
    for n, line in enumerate(lines):
        t = line.split()
        if not t:
            continue
        if t[0] in ("T", "V", "VFLASH", "ARC"):
            last = n
            nt += t[0] == "T"
            nv += t[0] == "V"
        elif t[0] in ("PCBR-ROUTES", "SOURCE", "STAGE") and last <= n:
            last = n
    new = ["T %d %d %d %d - %d %d %d %d" % (x["net"], x["layer"], x["pid"], x["width"], x["a"][0], x["a"][1], x["b"][0], x["b"][1])
           for x in tracks]
    new += ["V %d %d %d %d %d %d -" % (x["net"], x["sid"], x["x"], x["y"], x["dia"], x["drill"]) for x in vias]
    out = lines[:last + 1] + new + lines[last + 1:]
    stats = ["STAT s6l_round %d" % k, "STAT s6l_tracks %d" % len(tracks), "STAT s6l_vias %d" % len(vias)]
    if out and out[-1].strip() == "END":
        out = out[:-1] + stats + ["END"]
    else:
        out = out + stats + ["END"]
    with open(dst, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    return nt, nv


_PCB_UUID = re.compile(r'\(uuid "?([^")\s]+)"?\)')
_PCB_START = re.compile(r"\(start (-?[0-9.]+) (-?[0-9.]+)\)")
_PCB_END = re.compile(r"\(end (-?[0-9.]+) (-?[0-9.]+)\)")
_PCB_AT = re.compile(r"\(at (-?[0-9.]+) (-?[0-9.]+)")
_PCB_WIDTH = re.compile(r"\(width ([0-9.]+)\)")
_PCB_SIZE = re.compile(r"\(size ([0-9.]+)")


def _pcb_copper(path, uuids):
    """fix 2: the top-level (segment ...) / (via ...) blocks of our own out.kicad_pcb whose uuid is in `uuids` ->
    {uuid: ("seg", (ax, ay), (bx, by), width) | ("via", (x, y), size)}, in nm"""
    nm = lambda s: int(round(float(s) * 1e6))  # noqa: E731
    out = {}

    def take(text):
        m = _PCB_UUID.search(text)
        if not m or m.group(1) not in uuids:
            return
        if text.lstrip().startswith("(segment"):
            s, e, w = _PCB_START.search(text), _PCB_END.search(text), _PCB_WIDTH.search(text)
            if s and e and w:
                out[m.group(1)] = ("seg", (nm(s.group(1)), nm(s.group(2))), (nm(e.group(1)), nm(e.group(2))), nm(w.group(1)))
        else:
            a, z = _PCB_AT.search(text), _PCB_SIZE.search(text)
            if a and z:
                out[m.group(1)] = ("via", (nm(a.group(1)), nm(a.group(2))), nm(z.group(1)))
    try:
        f = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return out
    with f:
        block = None
        for line in f:
            if block is None:
                if line.startswith("\t(segment") or line.startswith("\t(via"):
                    if line.count("(") == line.count(")"):
                        take(line)
                    else:
                        block = [line]
                continue
            block.append(line)
            if line.startswith("\t)"):
                take("".join(block))
                block = None
    return out


def _stitch_stubs(wd, tracks, vias):
    """fix 2 (director 11-23): the stitch items of the file just signed off whose copper KiCad's DRC of that sign-off
    names in a track_dangling or via_dangling item: our own <wd>\\drc\\drc.json, each named uuid looked up in our own
    <wd>\\out.kicad_pcb, a stitch track matched by its two ends and its width, a stitch via by its centre and its size,
    to the nm. Only STITCH's appended copper can match (no other copper is named) -> sorted item ids"""
    try:
        with open(os.path.join(wd, "drc", "drc.json"), encoding="utf-8") as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001
        return []
    want = set()
    for v in d.get("violations") or []:
        if v.get("type") in ("track_dangling", "via_dangling"):
            want |= {it.get("uuid") for it in (v.get("items") or []) if it.get("uuid")}
    if not want:
        return []
    ts, vs = {}, {}
    for x in tracks:
        a, b = tuple(x["a"]), tuple(x["b"])
        ts.setdefault((min(a, b), max(a, b), int(x["width"])), set()).add(x["item"])
    for x in vias:
        vs.setdefault(((int(x["x"]), int(x["y"])), int(x["dia"])), set()).add(x["item"])
    out = set()
    for g in _pcb_copper(os.path.join(wd, "out.kicad_pcb"), want).values():
        if g[0] == "seg":
            out |= ts.get((min(g[1], g[2]), max(g[1], g[2]), g[3]), set())
        else:
            out |= vs.get((g[1], g[2]), set())
    return sorted(out)


def _drc_viols(path):
    """a KiCad DRC json's violations, or None (missing / unreadable)"""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("violations") or []
    except Exception:  # noqa: BLE001
        return None


def _viol_pos_nm(it):
    q = it.get("pos") or {}
    try:
        return int(round(float(q["x"]) * 1e6)), int(round(float(q["y"]) * 1e6))
    except (KeyError, TypeError, ValueError):
        return None


def _viol_key(v):
    return (v.get("severity", ""), v.get("type", "?"), v.get("description", ""),
            tuple(sorted(_viol_pos_nm(it) or (0, 0) for it in v.get("items") or [])))


def _seg_gap(pt, a, b, w):
    """nm from pt to a track a-b of width w (0 inside it)"""
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / L2))
    ex, ey = pt[0] - (ax + t * dx), pt[1] - (ay + t * dy)
    return max(0.0, (ex * ex + ey * ey) ** 0.5 - w / 2.0)


def _stitch_culprits(wd, bk, tracks, vias, r2, best):
    """CULPRIT (PCBR_S6_CULPRIT=1): the stitch items of the file just signed off that its new DRC items point at. New: in
    <wd>\\drc\\drc.json and not in best's <bk>\\drc\\drc.json (a multiset of severity, type, description and item
    positions), of a type whose count went up against best, or an error when our routing errors went up. A new item's
    copper is matched to stitch copper as _stitch_stubs matches it; a new item that names no stitch copper takes the
    stitch item whose copper is nearest one of its positions, within STITCH_CULPRIT_R_NM -> (sorted item ids, new items)"""
    from collections import Counter
    new_v = _drc_viols(os.path.join(wd, "drc", "drc.json"))
    old_v = _drc_viols(os.path.join(bk, "drc", "drc.json"))
    if new_v is None or old_v is None:
        return [], 0
    a, b = r2.get("drc_by_type") or {}, best.get("drc_by_type") or {}
    up = {t for t in a if (a.get(t) or 0) > (b.get(t) or 0)}
    err_up = _route_errs(r2) > _route_errs(best)
    have = Counter(_viol_key(v) for v in old_v)
    fresh = []
    for v in new_v:
        kk = _viol_key(v)
        if have[kk] > 0:
            have[kk] -= 1
            continue
        if v.get("severity", "") + ":" + v.get("type", "?") in up or (err_up and v.get("severity") == "error"):
            fresh.append(v)
    if not fresh:
        return [], 0
    ts, vs = {}, {}
    for x in tracks:
        ka, kb = tuple(x["a"]), tuple(x["b"])
        ts.setdefault((min(ka, kb), max(ka, kb), int(x["width"])), set()).add(x["item"])
    for x in vias:
        vs.setdefault(((int(x["x"]), int(x["y"])), int(x["dia"])), set()).add(x["item"])
    want = {it.get("uuid") for v in fresh for it in (v.get("items") or []) if it.get("uuid")}
    cu = _pcb_copper(os.path.join(wd, "out.kicad_pcb"), want)
    out = set()
    for v in fresh:
        hit = set()
        for it in v.get("items") or []:
            g = cu.get(it.get("uuid"))
            if g is None:
                continue
            if g[0] == "seg":
                hit |= ts.get((min(g[1], g[2]), max(g[1], g[2]), g[3]), set())
            else:
                hit |= vs.get((g[1], g[2]), set())
        if not hit:
            near, d_min = None, float(STITCH_CULPRIT_R_NM)
            for it in v.get("items") or []:
                pt = _viol_pos_nm(it)
                if pt is None:
                    continue
                for x in tracks:
                    d = _seg_gap(pt, tuple(x["a"]), tuple(x["b"]), int(x["width"]))
                    if d <= d_min:
                        near, d_min = x["item"], d
                for x in vias:
                    d = max(0.0, ((pt[0] - int(x["x"])) ** 2 + (pt[1] - int(x["y"])) ** 2) ** 0.5 - int(x["dia"]) / 2.0)
                    if d <= d_min:
                        near, d_min = x["item"], d
            if near is not None:
                hit.add(near)
        out |= hit
    return sorted(out), len(fresh)


def _stitch_check(pcbr, board_file, routes, report, log, wd):
    """`pcbr check --report`: Counter of its VIOL keys (rel, a, b, layer), or None (killed, failed, no report)"""
    from collections import Counter
    if os.path.exists(report):
        os.remove(report)
    rc, out, err, dt = _run_router([pcbr, "check", board_file, routes, "--report", report], STITCH_CHECK_S, _env_rust(), log, wd)
    if err == "timeout" or rc not in (0, 1) or not os.path.exists(report):
        return None
    c = Counter()
    with open(report, encoding="ascii", errors="replace") as f:
        for line in f:
            t = line.split()
            if t and t[0] == "VIOL" and len(t) >= 5:
                c[(t[1], t[2], t[3], t[4])] += 1
    return c


def _stitch_item_lines(tracks, vias):
    """fix 4: each stitch item's routes lines (as _stitch_write writes them), sorted, as one key: the engine writes the
    same copper again for an item in a later round, and copper already in the best file adds nothing"""
    out = {}
    for x in tracks:
        out.setdefault(x["item"], []).append("T %d %d %d %d - %d %d %d %d" % (x["net"], x["layer"], x["pid"], x["width"], x["a"][0],
                                                                            x["a"][1], x["b"][0], x["b"][1]))
    for x in vias:
        out.setdefault(x["item"], []).append("V %d %d %d %d %d %d -" % (x["net"], x["sid"], x["x"], x["y"], x["dia"], x["drill"]))
    return {i: tuple(sorted(v)) for i, v in out.items()}


def stitch_loop(wd, orig, board_file, pcbr, row, log, judge_dir, where, s6_nom, t_start, t_board, t6):
    """STITCH (PCBR_S6_STITCH=1; design\\H_H10_FINISH_FABLE.md §3, §4; py\\s6_local.py). Round k (at most STITCH_ROUNDS):
    the S6 local engine (a KiCad step, "s6_stitch", under the KiCad lock) reads our own out.kicad_pcb and drc\\drc.json
    of the best sign-off so far and gives every unconnected item that has a legal join with nothing moved its track /
    vias (s6l_<k>.json); they are appended to the best routes file (s6l_<k>.routes); `pcbr check` must find no new
    VIOL key (stitches whose copper a new key names are dropped once and the file checked again; fix 4: a new key
    left halves the batch until the groups a check passes are found, at most STITCH_BISECT_CHECKS checks, the items
    left out refused for the later rounds); one sign-off ("<where> stitch <k>"); fix 4: a batch not kept is signed
    off again in halves ("<where> stitch <k> g<j>", each on the best so far, halves of a half not kept next, at most
    STITCH_GROUP_SIGNOFFS sign-offs a round). Fix 2: stitch items whose copper that sign-off's DRC names
    dangling are taken out and the rest is signed off again ("<where> stitch <k> clean", at most STITCH_CLEAN_MAX);
    the last sign-off decides. Kept when _stitch_better: `_score` higher, our routing DRC errors not higher and no
    drc_by_type key higher (review 乙-3); a sign-off not kept puts the better sign-off's files back (as repair_loop);
    a round that does not lower U ends the loop. The engine's own seconds are not on the deterministic clock; each
    sign-off is (s6_nom). Fix 3's budget (the comment at `budget` below): every step starts only when its worst case
    ends before HT_TIMEOUT - STITCH_MARGIN_S - STITCH_TAIL_S on the row's own clock; the engine's deadline is
    min(STITCH_STEP_S, (room - 3 checks - one sign-off - the waits) / KICAD_TRIES - STITCH_LOAD_S - STITCH_KILL_S), the
    round is skipped below 30 s; a check or sign-off that does not fit stops STITCH (wall-bound), and the stitches
    already kept stay. The kept routes replace opt.routes (S5's file stays as opt_s6pre.routes).
    -> (best row, record {rounds, first, ...}); an exception of a sign-off carries the rounds so far (.stitch_hist).
    v2.2 (S6_STITCH_FB only; off and v2.1 never take this path; the user's ruling 11-23 06:35Z, scope and target as the
    director settled them): a round, group or clean sign-off that fails on a KiCad step failing all its attempts, each
    a crash (KicadStepError, cause signal, stop tries_used / no_rerun: _stitch_fb_class; any other exception or
    KicadStepError is v2.1's failure row) falls back to the best sign-off so
    far: the failed DRC step's evidence drc\\kicad_fail is moved to kicad_fail\\fallback_<tag>_drc, s6_best\\'s files
    come back (restore, as for a set not kept), the row stays best's (the first sign-off, or the last kept round's),
    STITCH ends after that round with the stitches kept before, opt.routes / opt_s6pre.routes written as below; the
    record's `fallback` names the step ('apply@S6 stitch 1'), the round, the attempts' rcs, causes and stop_cause, the
    exception, the sign-off
    put back and the failed round's batch not kept; the failed sign-off is on the deterministic clock. The engine and
    `pcbr check` are v2.1's."""
    import kicad_step
    import signoff
    p = lambda name: os.path.join(wd, name)  # noqa: E731
    t0 = time.time()
    w0 = LOCK_WAIT["s"]
    fb = None   # v2.2 (A): the fallback record of a failed STITCH sign-off
    best_at = {"signoff": where, "from": "first", "last": None}   # v2.2: the sign-off whose result best is
    best, best_routes = row, p("opt.routes")
    first = {"unconnected": row.get("unconnected"), "route_errs": _route_errs(row), "vias": row.get("vias"),
             "wl_exact_mm": row.get("wl_exact_mm"), "excess_drc": row.get("excess_drc"), "t_signoff_s": row.get("t_signoff_s")}
    sign_s = float(row.get("t_signoff_s") or 60.0)
    rounds = []
    det = 0.0
    base_chk = None
    refused_keys = set()   # fix 4: the copper of items refused in an earlier round
    eng_skip, prev_res, prev_lines = set(), None, {}   # SKIPREP: edge keys refused so far; the last round's engine output
    # fix 3 (director 11-23): the budget. The row's own clock now is the larger of (a) the row's time_s as S6 would end
    # now (the first sign-off's time_s + STITCH's wall so far, the KiCad lock wait out, as time_s counts it) and (b) the
    # board process's wall since run_board started less every KiCad lock wait (the bench's kill clock,
    # run_one_lockfair). A step starts only when its worst case fits before HT_TIMEOUT - STITCH_MARGIN_S -
    # STITCH_TAIL_S on that clock: the engine at its kill on all KICAD_TRIES attempts and the waits between them, a
    # `pcbr check` at its kill, a sign-off at KICAD_TRIES attempts of each of its two steps at the board's longest
    # sign-off so far and the waits (the sign-off's own steps have no kill of ours that small: apply 600 s, DRC none).
    budget = {"end_s": HT_TIMEOUT - STITCH_MARGIN_S - STITCH_TAIL_S, "clock_in": None, "stopped": None}
    if RSV_CREDIT["s"] > 0:   # RESERVE credit (on only): STITCH's end moves by the credit too
        budget["end_s"] += RSV_CREDIT["s"]
        budget["credit_s"] = RSV_CREDIT["s"]
    t_row0 = float(row.get("time_s") or 0.0)
    tries, wait = kicad_step.KICAD_TRIES, kicad_step.RETRY_WAIT_S

    def clock():
        now = time.time()
        return max(t_row0 + (now - t0) - (LOCK_WAIT["s"] - w0), now - t_start - LOCK_WAIT["s"])

    def room():
        return budget["end_s"] - clock()

    def w_sign():
        return tries * sign_s + 2 * (tries - 1) * wait

    w_chk = STITCH_CHECK_S + STITCH_CHECK_KILL_S
    budget["clock_in"] = round(clock(), 1)
    for k in range(1, (STITCH_ROUNDS_SKR if S6_SKIPREP else STITCH_ROUNDS) + 1):
        if k > STITCH_ROUNDS and not (rounds and rounds[-1].get("wall_bound")):   # SKIPREP: more rounds only while wall-bound
            break
        u0 = best.get("unconnected") or 0
        rec = {"round": k, "u_before": u0, "route_errs_before": _route_errs(best), "kept": False}
        rounds.append(rec)
        R = room()
        # the round's engine at its kill on every attempt, with its checks (base + 2) and its sign-off reserved
        step = min(STITCH_STEP_S, (R - 3 * w_chk - w_sign() - (tries - 1) * wait) / tries - STITCH_LOAD_S - STITCH_KILL_S)
        rec["wall_room_s"] = round(R, 1)
        if step < 30.0:
            rec.update(why="budget: room %.0f s" % R, wall_bound=True)
            budget["stopped"] = "round %d engine" % k
            break
        rec["step_s"] = round(step, 1)
        out_json = p("s6l_%d.json" % k)
        sk_args = []
        if S6_SKIPREP:   # the edges refused so far: by the last round's engine, or by this loop (refused_keys)
            if prev_res is not None:
                its = prev_res.get("items") or []
                for r_ in its:
                    if r_.get("result") == "refused" and r_.get("why") in STITCH_SKIP_WHYS and r_.get("ek"):
                        eng_skip.add(r_["ek"])
                for i_, ls_ in prev_lines.items():
                    if ls_ in refused_keys and 0 <= i_ < len(its) and its[i_].get("ek"):
                        eng_skip.add(its[i_]["ek"])
            skp = p("s6l_skip_%d.json" % k)
            with open(skp, "w", encoding="utf-8") as f:
                json.dump(sorted(eng_skip), f)
            sk_args = ["--skip", skp]
            rec["skip_in"] = len(eng_skip)
        te = time.time()
        try:
            with kicad_lock():
                with kicad_step.context("%s stitch %d" % (where, k), log=p("kicad_steps.jsonl")):
                    kicad_step.run("s6_stitch", [_kicad_py(), os.path.join(HERE, "s6_local.py"), "--kicad-stitch",
                                                 p("out.kicad_pcb"), os.path.join(wd, "drc", "drc.json"), board_file,
                                                 best_routes, out_json, "--deadline-s", "%.0f" % step] + sk_args
                                                + (["--vip1"] if S6_VIP1 else []),
                                   reports=(out_json,), watch=(wd,), timeout=step + STITCH_LOAD_S)
            with open(out_json, encoding="utf-8") as f:
                res = json.load(f)
            res["tracks"], res["vias"]   # noqa: B018  (a result without them is a failed step)
            prev_res = res
        except Exception as e:  # noqa: BLE001  (the stitch is an addition: the board keeps the result it has)
            rec.update(why="engine failed", engine_error=("%s: %s" % (type(e).__name__, e))[:300],
                       engine_s=round(time.time() - te, 1))
            break
        rec.update(engine_s=round(time.time() - te, 1), kicad_items=res.get("drc_items"), items_seen=res.get("edges"),
                   stitched=res.get("stitched"), tracks=len(res["tracks"]), vias=len(res["vias"]),
                   refused=res.get("refused"), wall_bound=bool(res.get("wall_bound")))
        if S6_VIP1:
            rec.update(vip1_pads=res.get("vip1_pads"), vip1_vias=res.get("vip1_vias"))
        if not res["tracks"] and not res["vias"]:
            rec["why"] = "nothing stitched"
            break
        tracks, vias = list(res["tracks"]), list(res["vias"])
        # fix 4: an item refused in an earlier round (check, halving or sign-off) and written again the same way (the
        # engine is deterministic) is not tried again, nor an item whose copper is all in the best file already
        lines_of = _stitch_item_lines(tracks, vias)
        prev_lines = lines_of
        with open(best_routes, encoding="ascii", errors="replace") as f:
            have_l = set(f.read().split("\n"))
        skip = sorted(i for i, ls in lines_of.items() if ls in refused_keys)
        dup = sorted(i for i, ls in lines_of.items() if i not in skip and all(x in have_l for x in ls))
        if dup:
            rec["skipped_present"] = len(dup)
            skip = sorted(skip + dup)
        if skip:
            rec["skipped_refused"] = len(skip) - len(dup)
            tracks = [x for x in tracks if x["item"] not in skip]
            vias = [x for x in vias if x["item"] not in skip]
            if not tracks and not vias:
                rec["why"] = "nothing new stitched"
                break
        rin = p("s6l_%d.routes" % k)
        items = sorted({x["item"] for x in tracks} | {x["item"] for x in vias})

        def can_check():   # fix 3: a check at its kill, and the sign-off it leads to, still fit
            if room() >= w_chk + w_sign():
                return True
            rec.update(why="budget: room %.0f s before a check" % room(), wall_bound=True)
            budget["stopped"] = "round %d check" % k
            return False

        def check(sel):
            """`pcbr check` of best_routes + the stitch items `sel` (written to rin) -> (new VIOL keys against the base,
            the items a new key names by its T / V index), or None (killed, failed, no report)"""
            ts, vs = [x for x in tracks if x["item"] in sel], [x for x in vias if x["item"] in sel]
            nt, nv = _stitch_write(best_routes, rin, ts, vs, k)
            chk = _stitch_check(pcbr, board_file, rin, p("s6l_check_%d.txt" % k), log, wd)
            rec["checks"] = rec.get("checks", 0) + 1
            if chk is None:
                return None
            new = chk - base_chk[1]
            if S6_VIP1:   # VIP1: a via_in_pad key of a VIP1 via of the batch is that via's grant, not a new violation
                for key in [x for x in new if x[0] == "via_in_pad"]:
                    if any(z.startswith("V") and z[1:].isdigit() and 0 <= int(z[1:]) - nv < len(vs)
                           and vs[int(z[1:]) - nv].get("vip1") for z in (key[1], key[2])):
                        del new[key]
            named = set()
            for (rel, a, b, layer) in new:
                for x in (a, b):
                    if x.startswith("T") and x[1:].isdigit() and int(x[1:]) >= nt and int(x[1:]) - nt < len(ts):
                        named.add(ts[int(x[1:]) - nt]["item"])
                    elif x.startswith("V") and x[1:].isdigit() and int(x[1:]) >= nv and int(x[1:]) - nv < len(vs):
                        named.add(vs[int(x[1:]) - nv]["item"])
            return new, named
        if base_chk is None or base_chk[0] != best_routes:
            if not can_check():
                break
            base_chk = (best_routes, _stitch_check(pcbr, board_file, best_routes, p("s6l_check_base.txt"), log, wd))
        if base_chk[1] is None or not can_check():
            rec.setdefault("why", "check failed")
            break
        r_chk = check(items)
        if r_chk is None:
            rec["why"] = "check failed"
            break
        new, named = r_chk
        dropped = []
        if new and named:   # the stitches a new key names are dropped once, the rest checked again (as f731cde)
            dropped = sorted(named)
            refused_keys.update(lines_of[i] for i in dropped)   # fix 4: the same copper is named again later
            items = [i for i in items if i not in named]
            if not items:
                rec["why"] = "check: every stitch dropped"
            elif can_check():
                r_chk = check(items)
                if r_chk is None:
                    rec["why"] = "check failed"
                else:
                    new, named = r_chk
        rec["check_dropped"] = len(dropped)
        if rec.get("why"):
            break
        if new:
            # fix 4 (H25: one new key, starved_thermal PAD629 ZONE20, named no stitch and the whole batch of 26 ended
            # with no sign-off): halve the batch until the groups `pcbr check` passes are found (at most
            # STITCH_BISECT_CHECKS checks a round, each inside fix 3's budget); the items left out are refused
            rec["check_new"] = [list(x) for x in sorted(new)[:5]]
            n0 = sum(new.values())

            class _Stop(Exception):
                pass
            seen = {"clean": []}   # the largest set a check passed (kept when the halving reaches its cap)

            def clean(sel):
                if rec.get("checks", 0) >= STITCH_BISECT_CHECKS + 2:
                    raise _Stop("cap")
                if not can_check():
                    raise _Stop("budget")
                r_ = check(sel)
                if r_ is None:
                    raise _Stop("check failed")
                if not r_[0] and len(sel) > len(seen["clean"]):
                    seen["clean"] = list(sel)
                return not r_[0]

            def halve(S):   # S's check has a new key -> a large subset of S whose check has none
                if len(S) <= 1:
                    return []
                h = len(S) // 2
                a = S[:h] if clean(S[:h]) else halve(S[:h])
                b = S[h:] if clean(S[h:]) else halve(S[h:])
                if a and b:
                    if a + b == S or not clean(a + b):   # clean apart, not together: the larger part
                        return a if len(a) >= len(b) else b
                return a + b
            try:
                keep = halve(items)
            except _Stop as e_:
                rec["halving_stopped"] = str(e_)
                if str(e_) != "cap" or not seen["clean"]:
                    rec.setdefault("why", "check: %d new item(s); halving stopped (%s) after %d checks" % (n0, e_, rec.get("checks", 0)))
                    break
                keep = seen["clean"]
            out_ = sorted(set(items) - set(keep))
            rec["check_isolated"] = len(out_)
            refused_keys.update(lines_of[i] for i in out_)
            if not keep:
                rec["why"] = "check: %d new item(s), no group passes" % n0
                break
            items = keep
        tracks = [x for x in tracks if x["item"] in items]
        vias = [x for x in vias if x["item"] in items]
        bk = p("s6_best")

        def backup():   # the best sign-off's files, put back when a sign-off is not kept
            if os.path.isdir(bk):
                shutil.rmtree(bk, ignore_errors=True)
            os.makedirs(bk)
            for name in ("out.kicad_pcb", "out_stats.json", "apply.json"):
                if os.path.exists(p(name)):
                    shutil.copy2(p(name), os.path.join(bk, name))
            if os.path.isdir(p("drc")):
                shutil.copytree(p("drc"), os.path.join(bk, "drc"))

        def restore():
            for name in ("out.kicad_pcb", "out_stats.json", "apply.json"):
                if os.path.exists(os.path.join(bk, name)):
                    shutil.copy2(os.path.join(bk, name), p(name))
            if os.path.isdir(os.path.join(bk, "drc")):
                shutil.rmtree(p("drc"), ignore_errors=True)
                shutil.copytree(os.path.join(bk, "drc"), p("drc"))

        def sign(rin_, tag):
            """one sign-off of rin_, or None when fix 3's budget cannot hold it at three attempts (v2.2 A: or when it
            failed and fell back: `fb` set)"""
            nonlocal det, sign_s, fb
            if room() < w_sign():
                budget["stopped"] = "round %d sign-off %s" % (k, tag)
                return None
            t_s, w_s = time.time(), LOCK_WAIT["s"]   # v2.2: the fallback record's failed_step_s
            try:
                with kicad_lock():
                    r_ = signoff.signoff(wd, orig, rin_, time_s=(best.get("time_s") or 0) + (time.time() - t0) - (LOCK_WAIT["s"] - w0),
                                         out=None, judge_dir=judge_dir, where="%s stitch %s" % (where, tag))
            except Exception as e:   # ruling 5: run_board writes the failure row; the rounds go with the exception
                try:
                    e.stitch_hist = rounds
                except Exception:  # noqa: BLE001
                    pass
                if not S6_STITCH_FB or not _stitch_fb_class(e):   # v2.2 (A): KiCad crashes only (signal, stop
                    raise                                           # tries_used / no_rerun); else v2.1's failure row
                # v2.2 (A): the sign-off started is on the deterministic clock; its DRC step's evidence is moved out of
                # drc\\ (review 乙-1); judge_set puts best's files back
                det += s6_nom or 0.0
                fb = _stitch_fallback(e, k, where, tag, t_s, w_s, best_at, bk, best_routes)
                try:
                    fb["evidence"] = _stitch_fb_evidence(wd, tag)
                except OSError as e_:   # the board keeps its fallback; the move's failure is on the record
                    fb["evidence"] = "not moved: %s" % (("%s: %s" % (type(e_).__name__, e_))[:200],)
                return None
            best_at["last"] = "%s stitch %s" % (where, tag)   # v2.2: the last sign-off that gave a result
            det += s6_nom or 0.0
            sign_s = max(sign_s, float(r_.get("t_signoff_s") or 0.0))   # fix 3: the board's longest sign-off so far
            if r_.get("kicad_retried"):
                rec["kicad_retried"] = True
            return r_

        def judge_set(sel, tag):
            """one set of stitch items on best_routes: its sign-off ('<where> stitch <tag>'); fix 2: the items whose
            copper that sign-off's DRC names dangling are taken out and the rest signed off again (at most
            STITCH_CLEAN_MAX; a clean-up the budget cannot hold, or stubs left after the last, leave the set not kept);
            the last sign-off decides by _stitch_better against best; a set not kept puts best's files back
            -> its record (kept, why, numbers, sign-offs, stubs, the items kept)"""
            nonlocal best, best_routes
            ts, vs = [x for x in tracks if x["item"] in sel], [x for x in vias if x["item"] in sel]
            fn = tag.replace(" ", "")
            rin_ = p("s6l_%s.routes" % fn)
            _stitch_write(best_routes, rin_, ts, vs, k)
            out = {"tag": tag, "items": len(sel), "kept": False, "signoffs": 0}
            backup()
            r_ = sign(rin_, tag)
            if r_ is None and fb is not None:   # v2.2 (A): the set's sign-off failed: best's files back, the set not kept
                restore()
                out.update(why="fallback: %s failed (%s)" % (fb["name"], fb["error_type"]), fallback=True)
                return out
            if r_ is None:   # nothing signed: the work dir holds best's files as they were
                out.update(why="budget: room %.0f s before the sign-off" % room(), budget=True)
                return out
            out.update(signoffs=1, signoff_s=r_.get("t_signoff_s"))
            why = None
            for c in range(1, STITCH_CLEAN_MAX + 1):
                stubs = _stitch_stubs(wd, ts, vs)
                if not stubs:
                    break
                out["stub_items"] = out.get("stub_items", []) + stubs
                ts = [x for x in ts if x["item"] not in stubs]
                vs = [x for x in vs if x["item"] not in stubs]
                if not ts and not vs:
                    r_, why = None, "every stitch a stub"
                    break
                rin_ = p("s6l_%sc%d.routes" % (fn, c))
                _stitch_write(best_routes, rin_, ts, vs, k)
                r_ = sign(rin_, "%s clean%s" % (tag, "" if c == 1 else " %d" % c))
                if r_ is None and fb is not None:   # v2.2 (A): the clean-up's sign-off failed: the set not kept (below)
                    why = "fallback: %s failed (%s)" % (fb["name"], fb["error_type"])
                    out["fallback"] = True
                    break
                if r_ is None:
                    why = "budget: stubs not taken out"
                    out["budget"] = True
                    break
                out["signoffs"] += 1
                out["clean_signoffs"] = c
            else:
                if _stitch_stubs(wd, ts, vs):
                    r_, why = None, "stubs left after %d clean-ups" % STITCH_CLEAN_MAX
            kept_items = sorted({x["item"] for x in ts} | {x["item"] for x in vs})
            out.update(tracks_signed=len(ts), vias_signed=len(vs), stitches_signed=len(kept_items))
            if r_ is not None:
                out.update(u_after=r_.get("unconnected"), route_errs_after=_route_errs(r_), vias_after=r_.get("vias"),
                           wl_after_mm=r_.get("wl_exact_mm"))
                ok_, why = _stitch_better(r_, best, captie=True)
            else:
                ok_ = False
            if S6_CULPRIT and r_ is not None and not ok_:
                # CULPRIT: the stitches the new DRC items point at taken out, the rest signed off again
                for c in range(1, STITCH_CULPRIT_MAX + 1):
                    cul, n_new = _stitch_culprits(wd, bk, ts, vs, r_, best)
                    left = ({x["item"] for x in ts} | {x["item"] for x in vs}) - set(cul)
                    out.setdefault("culprit_passes", []).append({"why": (why or "")[:60], "new": n_new, "items": len(cul)})
                    if not cul or not left:
                        break
                    out["culprits"] = sorted(set(out.get("culprits") or []) | set(cul))
                    refused_keys.update(lines_of[i] for i in cul if i in lines_of)
                    ts = [x for x in ts if x["item"] not in cul]
                    vs = [x for x in vs if x["item"] not in cul]
                    rin_ = p("s6l_%sx%d.routes" % (fn, c))
                    _stitch_write(best_routes, rin_, ts, vs, k)
                    r_ = sign(rin_, "%s culprit%s" % (tag, "" if c == 1 else " %d" % c))
                    if r_ is None:
                        if fb is not None:
                            why = "fallback: %s failed (%s)" % (fb["name"], fb["error_type"])
                            out["fallback"] = True
                        else:
                            why = "budget: culprits not taken out"
                            out["budget"] = True
                        ok_ = False
                        break
                    out["signoffs"] += 1
                    out.update(u_after=r_.get("unconnected"), route_errs_after=_route_errs(r_), vias_after=r_.get("vias"),
                               wl_after_mm=r_.get("wl_exact_mm"))
                    if _stitch_stubs(wd, ts, vs):
                        ok_, why = False, "stubs after a culprit pass"
                        break
                    ok_, why = _stitch_better(r_, best, captie=True)
                    if ok_:
                        out["culprit_kept"] = c
                        break
                kept_items = sorted({x["item"] for x in ts} | {x["item"] for x in vs})
                out.update(tracks_signed=len(ts), vias_signed=len(vs), stitches_signed=len(kept_items))
            if ok_:
                best, best_routes = r_, rin_
                best_at.update({"signoff": best_at["last"], "from": "round %d" % k})   # v2.2
                out.update(kept=True, items_kept=kept_items, tracks_kept=len(ts), vias_kept=len(vs))
            else:
                restore()
                out["why"] = why
            return out
        b = judge_set(items, "%d" % k)
        rec.update({kk: b[kk] for kk in ("signoff_s", "stub_items", "clean_signoffs", "tracks_signed", "vias_signed",
                                         "stitches_signed", "u_after", "route_errs_after", "vias_after", "wl_after_mm",
                                         "culprit_passes", "culprit_kept")
                    if kk in b})
        if b.get("culprits"):   # CULPRIT: the items taken out are not in the halving below
            rec["culprits"] = len(b["culprits"])
            items = [i for i in items if i not in set(b["culprits"])]
        kept_items = list(b.get("items_kept") or [])
        if b.get("fallback"):   # v2.2 (A): the round's sign-off failed: STITCH ends here (the round below the loop)
            break
        if b.get("budget"):
            rec.update(why=b.get("why"), wall_bound=True)
            break
        if not b["kept"] and len(items) == 1 and not b.get("budget"):
            refused_keys.update(lines_of[i] for i in items)
        if not b["kept"] and len(items) > 1:
            # fix 4 (director 11-23): a batch not kept is tried again in smaller groups (halves, then halves of a half
            # not kept), each on the best so far, at most STITCH_GROUP_SIGNOFFS sign-offs a round, inside fix 3's
            # budget; a single item not kept is refused for the later rounds
            rec["batch_why"] = b.get("why")
            groups, queue, n_s, g = [], [items[:len(items) // 2], items[len(items) // 2:]], 0, 0
            while queue and n_s < STITCH_GROUP_SIGNOFFS:
                S_ = queue.pop(0)
                g += 1
                r_g = judge_set(S_, "%d g%d" % (k, g))
                n_s += r_g["signoffs"]
                groups.append({kk: r_g.get(kk) for kk in ("tag", "items", "kept", "why", "signoffs", "u_after", "stub_items",
                                                          "culprits", "culprit_kept")
                               if r_g.get(kk) is not None})
                if r_g.get("fallback"):   # v2.2 (A): a group's sign-off failed: no further group; groups kept stay
                    break
                if r_g.get("budget"):
                    rec["wall_bound"] = True
                    break
                if r_g["kept"]:
                    kept_items += r_g["items_kept"]
                elif len(S_) > 1:
                    queue += [S_[:len(S_) // 2], S_[len(S_) // 2:]]
                else:
                    refused_keys.update(lines_of[i] for i in S_)
            rec["groups"] = groups
        if kept_items:
            kt = [x for x in tracks if x["item"] in kept_items]
            kv = [x for x in vias if x["item"] in kept_items]
            rec.update(kept=True, stitches_kept=len(set(kept_items)), tracks_kept=len(kt), vias_kept=len(kv),
                       u_after=best.get("unconnected"), route_errs_after=_route_errs(best), vias_after=best.get("vias"),
                       wl_after_mm=best.get("wl_exact_mm"))
            if fb is not None:   # v2.2 (A): after a failed group sign-off, the groups kept before it stay
                break
            if rec.get("wall_bound") and budget.get("stopped"):
                break
            if (((best.get("unconnected") or 0) >= u0 and not (S6_CAPTIE and u0 == KICAD_UNC_CAP))
                    or _clean(best)):
                break
        else:
            rec["why"] = b.get("why") if not rec.get("groups") else "no group kept (batch: %s)" % b.get("why")
            break
    if fb is not None:   # v2.2 (A): the failed sign-off's round; dropped: its batch's items not in the kept result
        with open(best_routes, encoding="ascii", errors="replace") as f:
            kept_l = set(f.read().split("\n"))
        lost = sorted(i for i in items if not all(x in kept_l for x in lines_of[i]))
        fb["dropped"] = {"round": k, "batch": len(items), "stitches": len(lost), "items": lost,
                         "tracks": sum(1 for x in tracks if x["item"] in lost), "vias": sum(1 for x in vias if x["item"] in lost)}
        rounds[-1].update(why="fallback: %s failed (%s)" % (fb["name"], fb["error_type"]), fallback=True)
    spent = time.time() - t0 - (LOCK_WAIT["s"] - w0)
    best = dict(best)
    if best_routes != p("opt.routes"):
        shutil.copyfile(p("opt.routes"), p("opt_s6pre.routes"))
        shutil.copyfile(best_routes, p("opt.routes"))
    best["time_s"] = round((row.get("time_s") or 0) + spent, 2)
    best["c5_time"] = best["time_s"] <= 3600
    best["c5_m1"] = best["time_s"] <= 60
    best["all4_pipeline"] = bool(best["c1_complete"] and best["c2_drc_clean_pipeline"] and best["c3_vias_wl"] and best["c5_time"])
    kept = [r for r in rounds if r.get("kept")]
    rec_all = {"entered": True, "rounds": rounds, "first": first,
               "stitches_made": sum(r.get("stitched") or 0 for r in rounds),
               "stitches_kept": sum(r.get("stitches_kept") or 0 for r in kept),
               "vias_added": sum(r.get("vias_kept") or 0 for r in kept),
               "tracks_added": sum(r.get("tracks_kept") or 0 for r in kept),
               "checks": sum(r.get("checks") or 0 for r in rounds),
               "group_signoffs": sum(sum(g.get("signoffs") or 0 for g in r.get("groups") or []) for r in rounds),
               "wall_bound": any(r.get("wall_bound") for r in rounds),
               "u_first": first["unconnected"], "u_last": best.get("unconnected"),
               "t_stitch_s": round(spent, 2), "t_stitch_det_s": round(det, 2),
               "budget": dict(budget, clock_out=round(clock(), 1), sign_s=round(sign_s, 2))}
    if fb is not None:   # v2.2 (A): the fallback (the director's "STAT": in the STITCH record, no STAT line)
        rec_all["fallback"] = fb
    return best, rec_all


# ---- TRIM_FINAL (PCBR_TRIM_FINAL=1 only; nothing below runs with the switch off)
TRIM_FINAL_KILL_S = 300.0   # `pcbr trimfinal`'s kill (the trim alone: seconds; S5's trim of the same model runs inside opt)
TRIM_FINAL_KEYS = ("tracks", "vias", "nets", "islands", "pinned_outline", "reverted_nets", "guard_nets", "dropped",
                   "kept_input", "dangling_in", "dangling_left")


def _trim_final_on():
    """PCBR_TRIM_FINAL=1 (stripped; unset or any other value: off): S6's last step, the final-output trim (_trim_final).
    Off: nothing is run, read or written, and S6's signature is as before."""
    return os.environ.get("PCBR_TRIM_FINAL", "").strip() == "1"


def _trim_final_sig():
    """'|tf' on S6's signature with the switch on (a work dir of the other is never resumed), '' off."""
    return "|tf" if _trim_final_on() else ""


def _trim_keep(r2, best):
    """TRIM_FINAL's keep rule -> (kept, why): unconnected not higher, our routing DRC errors not higher, and no key of the
    sign-off's own drc_by_type (any severity) higher than in the sign-off it would replace. A missing unconnected or
    drc_by_type is never read as 0: not kept."""
    u2, u1 = r2.get("unconnected"), best.get("unconnected")
    if u2 is None or u1 is None or u2 > u1:
        return False, "unconnected %s > %s" % (u2, u1)
    if _route_errs(r2) > _route_errs(best):
        return False, "route errs %d > %d" % (_route_errs(r2), _route_errs(best))
    a, b = r2.get("drc_by_type"), best.get("drc_by_type")
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False, "no drc_by_type"
    up = sorted(k for k in a if (a.get(k) or 0) > (b.get(k) or 0))
    if up:
        return False, "drc type up: " + ", ".join("%s %d>%d" % (k, a[k], b.get(k) or 0) for k in up[:4])
    return True, None


def _row_times(r, t):
    """the row's time_s = t and the fields that follow from it (as repair_loop / stitch_loop set them)"""
    r["time_s"] = round(t, 2)
    r["c5_time"] = r["time_s"] <= 3600
    r["c5_m1"] = r["time_s"] <= 60
    r["all4_pipeline"] = bool(r.get("c1_complete") and r.get("c2_drc_clean_pipeline") and r.get("c3_vias_wl") and r["c5_time"])
    return r


def _trim_final(wd, orig, board_file, pcbr, row, log, judge_dir, where, t_start):
    """PCBR_TRIM_FINAL=1 (director 11-25): S6's last step, on every board whose S6 signed off. `pcbr trimfinal` on the
    final opt.routes (S6's best: STITCH and the repair loop leave their kept routes there, the sign-off files beside it)
    writes opt_tf.routes: the dangling copper and islands that connect nothing, every net's pad groups kept, zone-outline
    copper pinned (rs\\src\\opt\\deadend.rs trim_final). When it removed something and the room allows one more sign-off
    at its worst case (STITCH's rule, _stitch_wall), opt_tf.routes is signed off and kept when _trim_keep holds:
    opt.routes becomes the trimmed file (S6's own stays as opt_tf_pre.routes) and the row is the old one updated with
    the new sign-off's fields. Otherwise, and on any failure of the trim or of that sign-off, the sign-off files and
    opt.routes are put back (s6_tf_pre\\) and the row stays. Every second goes on the row's time_s, kept or not.
    -> (row, record); the record is also row["s6_trim"]."""
    import signoff
    p = lambda n: os.path.join(wd, n)  # noqa: E731
    t0, w0 = time.time(), LOCK_WAIT["s"]
    rec = {"ran": True, "kept": False}

    def spent():
        return time.time() - t0 - (LOCK_WAIT["s"] - w0)

    def done(r, why=None):
        rec["why"] = why
        rec["s"] = round(spent(), 2)
        r = dict(r)
        if not rec["kept"]:
            _row_times(r, float(r.get("time_s") or 0.0) + rec["s"])
        r["s6_trim"] = rec
        return r, rec

    src, dst = p("opt.routes"), p("opt_tf.routes")
    if os.path.exists(dst):
        os.remove(dst)
    try:
        rc, _out, err, dt = _run_router([pcbr, "trimfinal", board_file, src, dst], TRIM_FINAL_KILL_S, _env_rust(), log, wd)
    except Exception as e:  # noqa: BLE001
        return done(row, "trimfinal failed: %r" % (e,))
    rec["rc"], rec["trim_s"] = rc, round(dt, 2)
    if rc != 0 or not os.path.exists(dst):
        return done(row, "trimfinal rc %s %s" % (rc, (err or "")[-200:]))
    for k in TRIM_FINAL_KEYS:
        v = _stat_f(dst, "trimfinal_" + k, None)
        rec[k] = None if v is None else int(v)
    if rec.get("kept_input") or not ((rec.get("tracks") or 0) + (rec.get("vias") or 0)):
        return done(row, "nothing removed" if not rec.get("kept_input") else "trim dropped by its guard")
    wall = _stitch_wall(row, t_start, float(row.get("t_signoff_s") or 0.0))
    room, need = wall["room"](), wall["w_sign"]()
    rec["room_s"], rec["need_s"] = round(room, 1), round(need, 1)
    if room < need:
        return done(row, "room %.0f s < %.0f s" % (room, need))
    _stitch_snap(wd, "s6_tf_pre")
    try:
        with kicad_lock():
            r2 = signoff.signoff(wd, orig, dst, time_s=float(row.get("time_s") or 0.0) + spent(), out=None,
                                 judge_dir=judge_dir, where="%s trim" % where)
    except Exception as e:  # noqa: BLE001  (the old row and its files stay; the attempt is recorded)
        _stitch_snap(wd, "s6_tf_pre", back=True)
        rec["error"] = repr(e)[:300]
        rec["fail"] = _fail_of(e, where, "trim_final")
        return done(row, "sign-off failed")
    rec["before"] = {"unconnected": row.get("unconnected"), "route_errs": _route_errs(row), "drc_by_type": row.get("drc_by_type")}
    rec["after"] = {"unconnected": r2.get("unconnected"), "route_errs": _route_errs(r2), "drc_by_type": r2.get("drc_by_type"),
                    "t_signoff_s": r2.get("t_signoff_s"), "kicad_retried": r2.get("kicad_retried")}
    kept, why = _trim_keep(r2, row)
    if not kept:
        _stitch_snap(wd, "s6_tf_pre", back=True)
        return done(row, why)
    shutil.copyfile(src, p("opt_tf_pre.routes"))
    shutil.copyfile(dst, src)
    rec["kept"] = True
    new = dict(row)
    new.update(r2)
    return done(new, None)


# ---- SNAP_FINAL (PCBR_SNAP_FINAL=1 only; nothing below runs with the switch off)
SNAP_PLAN_KILL_S = 900.0   # a KiCad plan step's kill (it loads the signed board once)
SNAP_PER_ITEM_MAX = 8      # sign-offs of a round's per-item fallback when its batch is not kept
SNAP_ROUNDS = 4            # plan rounds: a round's drops can leave dead ends, which the next round's plan drops
SNAP_PLAN_NOM = 0.5        # a plan step on the deterministic clock, in S6_NOM (one KiCad load of the board, no DRC)


def _snap_final_on():
    """PCBR_SNAP_FINAL=1 (stripped; unset or any other value: off): S6's step after the trim, the track_dangling snap
    (_snap_final). Off: nothing is run, read or written, and S6's signature is as before."""
    return os.environ.get("PCBR_SNAP_FINAL", "").strip() == "1"


def _snap_final_sig():
    """'|sn' on S6's signature with the switch on, '' off."""
    return "|sn" if _snap_final_on() else ""


def _snap_octfix_on():
    """PCBR_SNAP_OCTFIX, on by default (SNAPTAG, director 11-26: unset or 1 = on, 0 = off; stripped; '0' is the only
    off value; rulings d4088567 / 90b9fdf6): SNAP_FINAL's routes edit (snap_final.apply_plan_routes, octfix=True) never
    writes a zero-length or non-octilinear T record: a move that would is written as two octilinear records, or not
    applied. Off (PCBR_SNAP_OCTFIX=0): the edit runs as ea2ee22's."""
    return os.environ.get("PCBR_SNAP_OCTFIX", "1").strip() != "0"


def _snap_octfix_sig():
    """'|snoct' on S6's signature with the switch on, '' off."""
    return "|snoct" if _snap_octfix_on() else ""


def _dangling_count(row):
    """KiCad's track_dangling items of a sign-off, any severity (drc_by_type keys '<severity>:track_dangling')."""
    t = row.get("drc_by_type")
    if not isinstance(t, dict):
        return 0
    return sum(int(v or 0) for k, v in t.items() if k.split(":")[-1] == "track_dangling")


def _snap_final(wd, orig, board_file, row, log, judge_dir, where, t_start, pcbr=None, det_budget=None, s6_nom=None):
    """PCBR_SNAP_FINAL=1 (director 11-25): S6's step after the trim, on every board whose S6 signed off with KiCad
    track_dangling items. In rounds (at most SNAP_ROUNDS, while the kept board still has track_dangling items): KiCad's
    python (snap_final.py --kicad-plan) reads the signed out.kicad_pcb and drc\\drc.json and plans per item (snap_final:
    move / drop: covered, stub or dead end); snap_final.apply_plan_routes edits the routes as they stand into
    opt_sn.routes; the round's batch is signed off and kept when _trim_keep holds against the board as it stands (U not
    up, route errs not up, no drc_by_type key up). A batch not kept falls back to one item at a time (in plan order, at
    most SNAP_PER_ITEM_MAX sign-offs in the round), each kept on the same rule. A round that keeps nothing ends the step.
    Once, after the first round that keeps something (director 11-25: the loops the drops open leave dead branches,
    vias included, that the trim's model now sees): `pcbr trimfinal` on the routes as they stand (<pcbr>; none given:
    skipped), signed off and kept on the same rule when it removed something.
    Budgets (director 11-25, fix 5's pattern): <det_budget> is the board's deterministic budget left at the call
    (S6's caller: BOARD_BUDGET - (t_det + S6_NOM) - STITCH's and the repair loop's deterministic spend); this step
    charges SNAP_PLAN_NOM x <s6_nom> per plan step and <s6_nom> per sign-off (t_snap_det_s), and a round starts only when
    SNAP_PLAN_NOM + 1 sign-off fit what is left, a per-item attempt or the trimfinal pass only when one sign-off fits,
    else the step stops with its why (det_budget None: no deterministic check, recorded). Every sign-off also needs
    STITCH's wall room (_stitch_wall: its worst case against HT_TIMEOUT less the margins).
    Kept: opt.routes is the edited file (S6's own stays as opt_sn_pre.routes) and the row the old one updated with the
    last kept sign-off's fields. A refused attempt puts back the board as it stood (s6_sn_best\\, or s6_sn_pre\\ before
    any keep). A sign-off that fails (its KiCad step after all its attempts, or any exception) or an exception anywhere
    in the step (director 11-25): the step stops, S6's own files and opt.routes come back from s6_sn_pre\\, and the
    pre-snap row is the board's result with "skipped" ("snap skipped: <why>") in its record; never a failure row.
    (kicad_step.KicadRunStop, a BaseException, is the run's stop and passes on, the files put back first.) Every
    second goes on the row's time_s.
    -> (row, record); the record is also row["s6_snap"]: what each pass removed or moved, kept, apart: snap_moved
    (moves), short_dropped (both end points inside same-net copper), stub_dropped (an end touching the copper its other
    end lies in), dead_dropped (dead ends) and trimfinal_tracks / trimfinal_vias (the trim pass); per round its plan,
    tries and kept items; the trim pass's record under "trimfinal"; t_snap_det_s (also on the row)."""
    import kicad_step
    import pcbr_io
    import signoff
    import snap_final
    octfix = _snap_octfix_on()

    def apply_plan(text, board, items):
        """snap_final's routes edit; PCBR_SNAP_OCTFIX=1: with its octilinear rule (only octilinear, non-zero T records)"""
        if octfix:
            return snap_final.apply_plan_routes(text, board, items, octfix=True)
        return snap_final.apply_plan_routes(text, board, items)
    p = lambda n: os.path.join(wd, n)  # noqa: E731
    t0, w0 = time.time(), LOCK_WAIT["s"]
    rec = {"ran": True, "kept": False, "snap_moved": 0, "short_dropped": 0, "stub_dropped": 0, "dead_dropped": 0,
           "trimfinal_tracks": 0, "trimfinal_vias": 0, "rounds": [], "trimfinal": None, "skipped": None,
           "det_budget": None if det_budget is None else round(det_budget, 2), "s6_nom": s6_nom, "t_snap_det_s": 0.0}
    nom = float(s6_nom or 0.0)

    def spent():
        return time.time() - t0 - (LOCK_WAIT["s"] - w0)

    def done(r, why=None):
        """the row's time_s: S6's own + every second of this step (the plans, the trim, each sign-off, kept or not)"""
        rec["why"] = why
        rec["s"] = round(spent(), 2)
        rec["t_snap_det_s"] = round(rec["t_snap_det_s"], 2)
        r = dict(r)
        _row_times(r, float(row.get("time_s") or 0.0) + rec["s"])
        r["s6_snap"] = rec
        r["t_snap_det_s"] = rec["t_snap_det_s"]
        return r, rec

    def det_fits(need, what, log_to):
        """the deterministic budget left holds <need> (nominal seconds) -> True; else the why recorded -> False"""
        if det_budget is None:
            return True
        left = det_budget - rec["t_snap_det_s"]
        if left + 1e-9 >= need:
            return True
        log_to.append({"try": what, "why": "det budget: %.1f s left < %.1f s" % (left, need)})
        return False

    def kind_of(it):
        if it["kind"] == "move":
            return "snap_moved"
        if it.get("dead"):
            return "dead_dropped"
        return "stub_dropped" if it.get("stub") else "short_dropped"

    rec["dangling_in"] = _dangling_count(row)
    if not rec["dangling_in"]:
        return done(row, "no track_dangling")
    src, dst = p("opt.routes"), p("opt_sn.routes")
    state = {"best": row, "text": None, "signs": 0, "kept_any": False, "snapped": False}

    class _SignFailed(Exception):
        pass

    def put_back_pre():
        """S6's own sign-off files and opt.routes back (s6_sn_pre\\), when a sign-off of this step has touched them"""
        if state["snapped"]:
            _stitch_snap(wd, "s6_sn_pre", back=True)

    def sign(text, label, log_to):
        """sign off <text> (routes); kept on _trim_keep against the board as it stands: the new best (s6_sn_best\\).
        -> True kept, False not kept (the board as it stood put back), None no room (nothing run); a failed sign-off
        raises _SignFailed (the step stops: put back to S6's own)"""
        if not det_fits(nom, label, log_to):
            return None
        room, need = wall["room"](), wall["w_sign"]()
        if room < need:
            log_to.append({"try": label, "why": "room %.0f s < %.0f s" % (room, need)})
            return None
        with open(dst, "w", encoding="ascii", newline="\n") as f:
            f.write(text)
        if not state["snapped"]:
            _stitch_snap(wd, "s6_sn_pre")   # S6's own sign-off files and opt.routes: the step's put-back
            state["snapped"] = True
        state["signs"] += 1
        rec["t_snap_det_s"] += nom
        try:
            with kicad_lock():
                r2 = signoff.signoff(wd, orig, dst, time_s=float(row.get("time_s") or 0.0) + spent(), out=None,
                                     judge_dir=judge_dir, where="%s snap" % where)
        except Exception as e:  # noqa: BLE001  (a KicadStepError after its last attempt, or anything else)
            log_to.append({"try": label, "why": "sign-off failed", "error": repr(e)[:300], "fail": _fail_of(e, where, "snap_final")})
            raise _SignFailed("sign-off failed at %s: %s" % (label, ("%s: %s" % (type(e).__name__, e))[:200]))
        kept, why = _trim_keep(r2, state["best"])
        log_to.append({"try": label, "kept": kept, "why": why, "unconnected": r2.get("unconnected"),
                       "route_errs": _route_errs(r2), "dangling": _dangling_count(r2), "t_signoff_s": r2.get("t_signoff_s")})
        if not kept:
            _stitch_snap(wd, "s6_sn_best" if state["kept_any"] else "s6_sn_pre", back=True)
            return False
        best = dict(state["best"])
        best.update(r2)
        state.update(best=best, text=text, kept_any=True)
        _stitch_snap(wd, "s6_sn_best")   # the kept board's sign-off files: what a later refused attempt goes back to
        return True

    def trim_pass(rnd):
        """`pcbr trimfinal` on the routes as they stand, signed off when it removed something"""
        tf = rec["trimfinal"] = {"after_round": rnd, "kept": False, "tries": []}
        if not pcbr:
            tf["why"] = "no pcbr given"
            return
        if not det_fits(nom, "trimfinal", tf["tries"]):
            tf["why"] = tf["tries"][-1]["why"]
            return
        tin, tout = p("opt_sn_tf_in.routes"), p("opt_sn_tf.routes")
        with open(tin, "w", encoding="ascii", newline="\n") as f:
            f.write(state["text"])
        if os.path.exists(tout):
            os.remove(tout)
        try:
            rc, _out, err, dt = _run_router([pcbr, "trimfinal", board_file, tin, tout], TRIM_FINAL_KILL_S, _env_rust(), log, wd)
        except Exception as e:  # noqa: BLE001
            tf["why"] = "trimfinal failed: %r" % (e,)
            return
        tf["rc"], tf["trim_s"] = rc, round(dt, 2)
        if rc != 0 or not os.path.exists(tout):
            tf["why"] = "trimfinal rc %s %s" % (rc, (err or "")[-200:])
            return
        for k in TRIM_FINAL_KEYS:
            v = _stat_f(tout, "trimfinal_" + k, None)
            tf[k] = None if v is None else int(v)
        if tf.get("kept_input") or not ((tf.get("tracks") or 0) + (tf.get("vias") or 0)):
            tf["why"] = "nothing removed" if not tf.get("kept_input") else "trim dropped by its guard"
            return
        with open(tout, encoding="ascii", errors="replace") as f:
            text = f.read()
        res = sign(text, "trimfinal", tf["tries"])
        tf["kept"] = bool(res)
        tf["why"] = None if res else tf["tries"][-1]["why"]
        if res:
            rec["trimfinal_tracks"] += tf.get("tracks") or 0
            rec["trimfinal_vias"] += tf.get("vias") or 0

    def rounds():
        """-> the why the rounds ended (None: the board reached no track_dangling after a keep)"""
        for rnd in range(1, SNAP_ROUNDS + 1):
            rr = {"round": rnd, "dangling_in": _dangling_count(state["best"]), "tries": []}
            rec["rounds"].append(rr)
            if not rr["dangling_in"]:
                return None
            if not det_fits(SNAP_PLAN_NOM * nom + nom, "round %d" % rnd, rr["tries"]):
                return rr["tries"][-1]["why"]
            plan_json = p("snap_plan_%d.json" % rnd)
            if os.path.exists(plan_json):
                os.remove(plan_json)
            tp = time.time()
            rec["t_snap_det_s"] += SNAP_PLAN_NOM * nom
            try:
                with kicad_lock():
                    with kicad_step.context("%s snap %d" % (where, rnd), log=p("kicad_steps.jsonl")):
                        kicad_step.run("snap_plan", [_kicad_py(), os.path.join(HERE, "snap_final.py"), "--kicad-plan",
                                                     p("out.kicad_pcb"), os.path.join(wd, "drc", "drc.json"), plan_json],
                                       reports=(plan_json,), watch=(wd,), timeout=SNAP_PLAN_KILL_S)
                with open(plan_json, encoding="utf-8") as f:
                    plan = json.load(f)
                items = [it for it in plan["items"] if it.get("kind") in ("move", "drop")]
            except Exception as e:  # noqa: BLE001  (a plan that fails ends the rounds; what was kept stays)
                rr["plan_s"] = round(time.time() - tp, 2)
                rr["error"] = ("%s: %s" % (type(e).__name__, e))[:300]
                return "plan failed"
            rr["plan_s"] = round(time.time() - tp, 2)
            rr["plan"] = plan.get("counts")
            rr["not_planned"] = [it.get("why") for it in plan["items"] if it.get("kind") == "none"][:20]
            if not items:
                return "nothing to snap"
            base = state["text"]
            _full, applied, skipped = apply_plan(base, board, items)
            rr["applied"] = len(applied)
            rr["skipped"] = [why for _k, why in skipped][:20]
            if octfix:   # on only: the round's split moves and refused moves (the edit's STAT lines)
                rr["octfix"] = snap_final.octfix_counts(_full)
            if not applied:
                return "no plan item matched opt.routes"
            r_items = []

            def attempt(sel, label):
                """sign off this round's items <sel> on the routes as they stood at the round's start"""
                text, app, _sk = apply_plan(base, board, [items[i] for i in sel])
                if len(app) != len(sel):
                    rr["tries"].append({"try": label, "why": "an item did not apply"})
                    return False
                res = sign(text, label, rr["tries"])
                if res:
                    r_items[:] = list(sel)
                return res

            ok_items = [k for k, _kind in applied]
            res = attempt(ok_items, "batch")
            if res is False and len(ok_items) > 1:
                for n, k in enumerate(ok_items):
                    if n >= SNAP_PER_ITEM_MAX:
                        rr["tries"].append({"try": "item %d" % k, "why": "per-item cap"})
                        break
                    if attempt(r_items + [k], "item %d" % k) is None:
                        break
            rr["kept"] = len(r_items)
            rr["kept_kinds"] = {}
            for k in r_items:
                kk = kind_of(items[k])
                rec[kk] += 1
                rr["kept_kinds"][kk] = rr["kept_kinds"].get(kk, 0) + 1
            if not r_items:
                return rr["tries"][-1]["why"] if rr["tries"] and "unconnected" not in rr["tries"][-1] else "nothing kept"
            if rec["trimfinal"] is None:
                trim_pass(rnd)
        return "rounds used"

    def skip(why):
        """the step stops: S6's own files and routes back, the pre-snap row, its kept counts cleared"""
        put_back_pre()
        rec["skipped"] = "snap skipped: %s" % why
        rec["kept"] = False
        for k in ("snap_moved", "short_dropped", "stub_dropped", "dead_dropped", "trimfinal_tracks", "trimfinal_vias"):
            rec[k] = 0
        rec["signs"] = state["signs"]
        return done(row, rec["skipped"])

    try:
        with open(src, encoding="ascii", errors="replace") as f:
            state["text"] = f.read()
        board = pcbr_io.read_board(board_file)
        wall = _stitch_wall(row, t_start, float(row.get("t_signoff_s") or 0.0))
        why_end = rounds()
        if state["kept_any"]:
            shutil.copyfile(src, p("opt_sn_pre.routes"))
            with open(src, "w", encoding="ascii", newline="\n") as f:
                f.write(state["text"])
    except _SignFailed as e:
        return skip(str(e))
    except Exception as e:  # noqa: BLE001  (anything else in the step: never a failure row)
        return skip("step raised: %s" % (("%s: %s" % (type(e).__name__, e))[:200],))
    except BaseException:
        put_back_pre()   # the run's stop (kicad_step.KicadRunStop) passes on with S6's own files in place
        raise
    rec["signs"] = state["signs"]
    if state["kept_any"]:
        rec["kept"] = True
        rec["ended"] = why_end
        rec["before"] = {"unconnected": row.get("unconnected"), "route_errs": _route_errs(row),
                         "dangling": rec["dangling_in"], "drc_by_type": row.get("drc_by_type")}
        b = state["best"]
        rec["after"] = {"unconnected": b.get("unconnected"), "route_errs": _route_errs(b), "dangling": _dangling_count(b),
                        "drc_by_type": b.get("drc_by_type")}
        return done(state["best"], None)
    return done(row, why_end or "no track_dangling")


# ---- POUR_ANCHOR (PCBR_POUR_ANCHOR=1 only; nothing below runs with the switch off)
ANCHOR_PLAN_KILL_S = 900.0      # the plan step's kill (it loads the signed board and refills it once)
ANCHOR_PLAN_DEADLINE_S = 600.0  # the plan's own deadline (s6_local's clock: clusters, no-split tests, pieces)
ANCHOR_PLAN_NOM = 1.0           # the plan on the deterministic clock, in S6_NOM (one load and one refill, no DRC)
ANCHOR_PER_ITEM_MAX = 8         # sign-offs of the per-item fallback when the batch is not kept
ANCHOR_PLAN_MIN_S = 60.0        # the entry: the room holds one sign-off at its worst case, ANCHOR_PLAN_EXIT_S and at
#                                 least this much plan deadline (box3's H02 plan ~37 s: the PC's 72-81 s over the PC /
#                                 box3 sign-off ratio ~2.2; the PC's H06-size plans 19-22 s)
ANCHOR_PLAN_EXIT_S = 30.0       # between the plan's deadline and its kill, and between the deadline and the sign-off's
#                                 room: KiCad python's start and imports (outside the deadline's clock), the deadline
#                                 checks' granularity, the plan JSON's write and the exit
ANCHOR_CAP_SAFETY_S = 60.0      # the hang backstop ends at least this before the hard cap (HT_TIMEOUT - STITCH_TAIL_S)


def _anchor_plan_bounds(room, need, credit=None):
    """the plan step's kill and deadline from STITCH's wall room <room> and one sign-off's worst case <need> (director
    11-25 ~18:58Z, option 1) -> (kill, deadline), or None when room < need + ANCHOR_PLAN_EXIT_S + ANCHOR_PLAN_MIN_S.
    credit (RESERVE credit, the wall's credit_s; None off): the room's end is that much later, the hard cap is not, so
    the cap's distance is room + STITCH_MARGIN_S - credit.
    - the normal path: the plan stops at its deadline (s6_local's clock) and exits within ANCHOR_PLAN_EXIT_S; one
      sign-off at its worst case then still fits in the room: deadline <= room - need - ANCHOR_PLAN_EXIT_S;
    - a plan that hangs (KICAD_TRIES attempts at the kill, the RETRY_WAIT_S waits between them) plus one sign-off at
      its worst case end at least ANCHOR_CAP_SAFETY_S before the hard cap, HT_TIMEOUT - STITCH_TAIL_S on the room's
      clock (the room's end + STITCH_MARGIN_S): the board never passes 3600 s;
    - deadline <= kill - ANCHOR_PLAN_EXIT_S, kill <= ANCHOR_PLAN_KILL_S, deadline <= ANCHOR_PLAN_DEADLINE_S."""
    import kicad_step
    tries, wait = kicad_step.KICAD_TRIES, kicad_step.RETRY_WAIT_S
    if room < need + ANCHOR_PLAN_EXIT_S + ANCHOR_PLAN_MIN_S:
        return None
    cap = room + STITCH_MARGIN_S if credit is None else room + STITCH_MARGIN_S - credit
    kill = min(ANCHOR_PLAN_KILL_S, (cap - ANCHOR_CAP_SAFETY_S - need - (tries - 1) * wait) / tries)
    deadline = min(ANCHOR_PLAN_DEADLINE_S, room - need - ANCHOR_PLAN_EXIT_S, kill - ANCHOR_PLAN_EXIT_S)
    return kill, deadline


def _pour_anchor_on():
    """PCBR_POUR_ANCHOR=1 (stripped; unset or any other value: off): S6's step after the snap, the dead-pour anchor
    vias (_pour_anchor). Off: nothing is run, read or written, and S6's signature is as before."""
    return os.environ.get("PCBR_POUR_ANCHOR", "").strip() == "1"


def _pour_anchor_sig():
    """'|pa' on S6's signature with the switch on, '' off."""
    return "|pa" if _pour_anchor_on() else ""


def _anchor_keep(r2, best):
    """POUR_ANCHOR's keep rule -> (kept, why): _trim_keep (unconnected not higher, our routing DRC errors not higher, no
    drc_by_type key higher, any severity) and KiCad's isolated_copper count strictly lower than the board as it stands.
    The pairs check (no co-located hole added) is made on the routes before the sign-off (pour_anchor.pairs_added)."""
    import pour_anchor
    kept, why = _trim_keep(r2, best)
    if not kept:
        return kept, why
    a, b = pour_anchor.iso_count(r2), pour_anchor.iso_count(best)
    if not a < b:
        return False, "isolated_copper %d not below %d" % (a, b)
    return True, None


def _pour_anchor(wd, orig, board_file, row, log, judge_dir, where, t_start, det_budget=None, s6_nom=None):
    """PCBR_POUR_ANCHOR=1 (director 11-25): S6's step after the snap, on every board whose S6 signed off with KiCad
    isolated_copper items. KiCad's python (pour_anchor.py --kicad-plan) reads the signed out.kicad_pcb, drc\\drc.json,
    board.pcbr and opt.routes, refills, and plans one through via of the zone's own net (its VIARULE padstack) per dead
    piece that has live copper of its net under it (pour_anchor's docstring: the pieces, the spot rules). The vias go
    into the routes as they stand (pour_anchor.apply_vias_routes -> opt_pa.routes); the batch is signed off and kept
    when _anchor_keep holds against the board as it stands (U not up, route errs not up, no drc_by_type key up,
    isolated_copper strictly down); a batch that would add a co-located hole pair (pour_anchor.pairs_added) is refused
    before any sign-off. A batch not kept falls back to one via at a time (largest piece first, at most
    ANCHOR_PER_ITEM_MAX sign-offs), each kept on the same rule against the board as it then stands.
    Budgets (fix 5's pattern, as the snap): <det_budget> is the board's deterministic budget left at the call (S6's
    caller: what the snap's budget was, less the snap's own spend). The plan charges ANCHOR_PLAN_NOM x <s6_nom>, each
    sign-off <s6_nom> (t_anchor_det_s). The step starts only when the plan and one sign-off fit, and only when STITCH's
    wall room holds one sign-off at its worst case (_stitch_wall) plus ANCHOR_PLAN_EXIT_S and ANCHOR_PLAN_MIN_S of plan
    deadline. The plan's kill and deadline come from that room (_anchor_plan_bounds: the deadline leaves one sign-off
    at its worst case in the room; a plan that hangs, KICAD_TRIES attempts at the kill, never takes the board past
    the hard cap), and a plan cut at its deadline (wall-bound) is not used: nothing is signed, the board stays as it
    was. Otherwise nothing is run and the record says why in
    "skipped" ("anchor skipped: det budget: ..." / "anchor skipped: room ..."). A per-item attempt starts only when one
    sign-off fits both; when it does not, the per-item tries stop, what was kept stays, and the record's "cut" says why.
    Kept: opt.routes is the edited file (S6's own stays as opt_pa_pre.routes), the row the old one updated with the
    last kept sign-off's fields. A refused attempt puts back the board as it stood (s6_pa_best\\, or s6_pa_pre\\ before
    any keep). A sign-off that fails, or an exception anywhere in the step: the step stops, S6's own files and
    opt.routes come back from s6_pa_pre\\, the row is the pre-anchor row and its record says "skipped" ("anchor skipped:
    <why>"); never a failure row. (kicad_step.KicadRunStop passes on, the files put back first.) Every second goes on
    the row's time_s.
    -> (row, record); the record is also row["s6_anchor"]: iso_in, pieces (dead pieces found), spots_tried (grid nodes
    inside them), planned, vias_kept, the plan's zones and refusals, each try, kept, why, skipped, cut, t_anchor_det_s
    (also on the row)."""
    import kicad_step
    import pcbr_io
    import pour_anchor
    import signoff
    p = lambda n: os.path.join(wd, n)  # noqa: E731
    t0, w0 = time.time(), LOCK_WAIT["s"]
    rec = {"ran": True, "kept": False, "iso_in": None, "pieces": 0, "spots_tried": 0, "planned": 0, "vias_kept": 0,
           "zones": None, "refused": None, "tries": [], "skipped": None, "cut": None,
           "det_budget": None if det_budget is None else round(det_budget, 2), "s6_nom": s6_nom, "t_anchor_det_s": 0.0}
    nom = float(s6_nom or 0.0)

    def spent():
        return time.time() - t0 - (LOCK_WAIT["s"] - w0)

    def done(r, why=None):
        """the row's time_s: S6's own + every second of this step (the plan and each sign-off, kept or not)"""
        rec["why"] = why
        rec["s"] = round(spent(), 2)
        rec["t_anchor_det_s"] = round(rec["t_anchor_det_s"], 2)
        r = dict(r)
        _row_times(r, float(row.get("time_s") or 0.0) + rec["s"])
        r["s6_anchor"] = rec
        r["t_anchor_det_s"] = rec["t_anchor_det_s"]
        return r, rec

    def det_left():
        return None if det_budget is None else det_budget - rec["t_anchor_det_s"]

    rec["iso_in"] = pour_anchor.iso_count(row)
    if not rec["iso_in"]:
        return done(row, "no isolated_copper")
    need0 = ANCHOR_PLAN_NOM * nom + nom
    if det_budget is not None and det_budget + 1e-9 < need0:
        rec["skipped"] = "anchor skipped: det budget: %.1f s left < %.1f s (plan + one sign-off)" % (det_budget, need0)
        return done(row, rec["skipped"])
    wall = _stitch_wall(row, t_start, float(row.get("t_signoff_s") or 0.0))
    room, need = wall["room"](), wall["w_sign"]()
    if room < need:
        rec["skipped"] = "anchor skipped: room %.0f s < %.0f s (one sign-off)" % (room, need)
        return done(row, rec["skipped"])
    bounds = _anchor_plan_bounds(room, need, wall.get("credit_s"))
    if bounds is None:
        rec["skipped"] = "anchor skipped: room %.0f s < %.0f s (one sign-off + the minimum plan time)" % (
            room, need + ANCHOR_PLAN_EXIT_S + ANCHOR_PLAN_MIN_S)
        return done(row, rec["skipped"])
    rec["plan_kill_s"], rec["plan_deadline_s"] = round(bounds[0], 1), round(bounds[1], 1)
    src, dst = p("opt.routes"), p("opt_pa.routes")
    state = {"best": row, "text": None, "signs": 0, "kept_any": False, "snapped": False, "kept_vias": []}

    class _SignFailed(Exception):
        pass

    def put_back_pre():
        if state["snapped"]:
            _stitch_snap(wd, "s6_pa_pre", back=True)

    def sign(sel, label):
        """sign off the routes as they stood at the plan with the vias <sel> (indices into the plan's vias); kept on
        _anchor_keep against the board as it stands -> True kept, False not kept, None not run (budget or room: the
        record's "cut"); a failed sign-off raises _SignFailed"""
        left = det_left()
        if left is not None and left + 1e-9 < nom:
            rec["cut"] = "det budget: %.1f s left < %.1f s at %s" % (left, nom, label)
            rec["tries"].append({"try": label, "why": rec["cut"]})
            return None
        room, need = wall["room"](), wall["w_sign"]()
        if room < need:
            rec["cut"] = "room %.0f s < %.0f s at %s" % (room, need, label)
            rec["tries"].append({"try": label, "why": rec["cut"]})
            return None
        vs = [vias[k] for k in sel]
        n_pairs = pour_anchor.pairs_added(board, base, vs)
        if n_pairs:
            rec["tries"].append({"try": label, "kept": False, "why": "pairs up: %d" % n_pairs, "vias": len(vs)})
            return False
        text = pour_anchor.apply_vias_routes(base, vs)
        with open(dst, "w", encoding="ascii", newline="\n") as f:
            f.write(text)
        if not state["snapped"]:
            _stitch_snap(wd, "s6_pa_pre")   # S6's own sign-off files and opt.routes: the step's put-back
            state["snapped"] = True
        state["signs"] += 1
        rec["t_anchor_det_s"] += nom
        try:
            with kicad_lock():
                r2 = signoff.signoff(wd, orig, dst, time_s=float(row.get("time_s") or 0.0) + spent(), out=None,
                                     judge_dir=judge_dir, where="%s anchor" % where)
        except Exception as e:  # noqa: BLE001  (a KicadStepError after its last attempt, or anything else)
            rec["tries"].append({"try": label, "why": "sign-off failed", "error": repr(e)[:300], "fail": _fail_of(e, where, "pour_anchor")})
            raise _SignFailed("sign-off failed at %s: %s" % (label, ("%s: %s" % (type(e).__name__, e))[:200]))
        kept, why = _anchor_keep(r2, state["best"])
        rec["tries"].append({"try": label, "vias": len(vs), "kept": kept, "why": why, "unconnected": r2.get("unconnected"),
                             "route_errs": _route_errs(r2), "iso": pour_anchor.iso_count(r2), "t_signoff_s": r2.get("t_signoff_s")})
        if not kept:
            _stitch_snap(wd, "s6_pa_best" if state["kept_any"] else "s6_pa_pre", back=True)
            return False
        best = dict(state["best"])
        best.update(r2)
        state.update(best=best, text=text, kept_any=True, kept_vias=list(sel))
        _stitch_snap(wd, "s6_pa_best")
        return True

    def skip(why):
        put_back_pre()
        rec["skipped"] = "anchor skipped: %s" % why
        rec["kept"] = False
        rec["vias_kept"] = 0
        rec["signs"] = state["signs"]
        return done(row, rec["skipped"])

    vias = []
    try:
        with open(src, encoding="ascii", errors="replace") as f:
            base = f.read()
        state["text"] = base
        board = pcbr_io.read_board(board_file)
        plan_json = p("anchor_plan.json")
        if os.path.exists(plan_json):
            os.remove(plan_json)
        tp = time.time()
        rec["t_anchor_det_s"] += ANCHOR_PLAN_NOM * nom
        try:
            with kicad_lock():
                with kicad_step.context("%s anchor" % where, log=p("kicad_steps.jsonl")):
                    kicad_step.run("anchor_plan", [_kicad_py(), os.path.join(HERE, "pour_anchor.py"), "--kicad-plan",
                                                   p("out.kicad_pcb"), os.path.join(wd, "drc", "drc.json"), board_file, src,
                                                   plan_json, "--deadline-s", "%.0f" % bounds[1]],
                                   reports=(plan_json,), watch=(wd,), timeout=bounds[0])
            with open(plan_json, encoding="utf-8") as f:
                plan = json.load(f)
        except Exception as e:  # noqa: BLE001  (a plan that fails ends the step; S6's files were not touched)
            rec["plan_s"] = round(time.time() - tp, 2)
            rec["error"] = ("%s: %s" % (type(e).__name__, e))[:300]
            return done(row, "plan failed")
        rec["plan_s"] = round(time.time() - tp, 2)
        vias = list(plan.get("vias") or [])
        rec.update(pieces=int(plan.get("pieces") or 0), spots_tried=int(plan.get("spots_tried") or 0), planned=len(vias),
                   refused=plan.get("refused"), plan_wall_bound=bool(plan.get("wall_bound")),
                   zones=[{k: z.get(k) for k in ("zone", "net", "drc", "outlines", "flagged", "geometry", "source", "why")
                           if z.get(k) is not None} for z in plan.get("zones") or []])
        if rec["plan_wall_bound"]:   # director 11-25 ~18:58Z: a cut plan is not used; the board stays as it was
            return done(row, "plan cut at its deadline (%.0f s): nothing signed" % bounds[1])
        if not vias:
            return done(row, "no spot" if rec["pieces"] else (plan.get("why") or "no dead piece"))
        res = sign(list(range(len(vias))), "batch")
        if res is False and len(vias) > 1:
            for n, k in enumerate(range(len(vias))):
                if n >= ANCHOR_PER_ITEM_MAX:
                    rec["tries"].append({"try": "via %d" % k, "why": "per-item cap"})
                    break
                if sign(state["kept_vias"] + [k], "via %d" % k) is None:
                    break
        if state["kept_any"]:
            shutil.copyfile(src, p("opt_pa_pre.routes"))
            with open(src, "w", encoding="ascii", newline="\n") as f:
                f.write(state["text"])
    except _SignFailed as e:
        return skip(str(e))
    except Exception as e:  # noqa: BLE001  (anything else in the step: never a failure row)
        return skip("step raised: %s" % (("%s: %s" % (type(e).__name__, e))[:200],))
    except BaseException:
        put_back_pre()   # the run's stop (kicad_step.KicadRunStop) passes on with S6's own files in place
        raise
    rec["signs"] = state["signs"]
    if state["kept_any"]:
        rec["kept"] = True
        rec["vias_kept"] = len(state["kept_vias"])
        rec["kept_list"] = [{k: vias[i].get(k) for k in ("x", "y", "zone", "layer", "area_mm2")} for i in state["kept_vias"]]
        b = state["best"]
        rec["before"] = {"unconnected": row.get("unconnected"), "route_errs": _route_errs(row), "iso": rec["iso_in"],
                         "drc_by_type": row.get("drc_by_type")}
        rec["after"] = {"unconnected": b.get("unconnected"), "route_errs": _route_errs(b), "iso": pour_anchor.iso_count(b),
                        "drc_by_type": b.get("drc_by_type")}
        return done(state["best"], None)
    last = rec["tries"][-1]["why"] if rec["tries"] else None
    return done(row, last or "nothing kept")


# ---- POUR_RELAY (PCBR_POUR_RELAY=1 only; nothing below runs with the switch off)
RELAY_PLAN_DET_S = 10.0         # the plan on the deterministic clock, seconds (in-process Python, no KiCad). Set once
#                                 before any row from H40 Q3bA on the PC (11-26, light lane): the plan 6.6-6.9 s, its
#                                 reads (board.pcbr, opt.routes, out.kicad_pcb, drc.json) 1.1-1.3 s; rounded up
RELAY_CHECK_DET_S = 5.0         # one `pcbr check` on the deterministic clock, seconds (M1 on the PC: 2.0-2.8 s each,
#                                 rounded up)
RELAY_PLAN_DEADLINE_S = 300.0   # the plan's own wall deadline (checked between its steps)
RELAY_PLAN_MIN_S = 60.0         # the entry: STITCH's room holds one sign-off at its worst case, RELAY_PLAN_EXIT_S and
#                                 at least this much plan deadline
RELAY_PLAN_EXIT_S = 30.0        # between the plan's deadline and the sign-off's room (one search step's granularity)
RELAY_PER_ITEM_MAX = 8          # sign-offs of the per-op fallback when the batch is not kept


def _pour_relay_on():
    """PCBR_POUR_RELAY=1 (stripped; unset or any other value: off): S6's step after the anchor (and after POUR_MEND's
    slot), the pour-island relay (_pour_relay). Off: nothing is run, read or written, and S6's signature is as before."""
    return os.environ.get("PCBR_POUR_RELAY", "").strip() == "1"


def _pour_relay_sig():
    """'|pr' on S6's signature with the switch on, '' off."""
    return "|pr" if _pour_relay_on() else ""


def _relay_keep(r2, best, extra):
    """POUR_RELAY's keep rule (design v2 Q5; 甲2: it reads only our own sign-off and `pcbr check`) -> (kept, why):
    1. _trim_keep (U not higher, our routing DRC errors not higher, no drc_by_type key higher, any severity);
    2. isolated_copper + via_dangling strictly lower;
    3. no pg / sig cell higher (POUR_MEND's four cells, pour_relay.cells);
    4. KiCad's unconnected items of every net the edit touched not higher (nets read from the items' uuids on our own
       signed board, pour_relay.net_unconnected).
    A sign-off that caps a copper type (pour_relay.CAP_TYPES) is not kept: a capped count could not show a rise.
    extra: {cells_a, cells_b, unc_a, unc_b, nets} (a: the new sign-off, b: the board as it stands)."""
    import pour_relay
    kept, why = _trim_keep(r2, best)
    if not kept:
        return kept, why
    cap = pour_relay.capped_types(r2)
    if cap:
        return False, "copper types capped: " + ", ".join(cap)
    a = pour_relay.iso_count(r2) + pour_relay.vd_count(r2)
    b = pour_relay.iso_count(best) + pour_relay.vd_count(best)
    if not a < b:
        return False, "isolated_copper + via_dangling %d not below %d" % (a, b)
    ca, cb = extra["cells_a"], extra["cells_b"]
    up = sorted(k for k in ca if ca[k] > cb.get(k, 0))
    if up:
        return False, "cell up: " + ", ".join("%s %d>%d" % (k, ca[k], cb.get(k, 0)) for k in up)
    ua, ub = extra["unc_a"], extra["unc_b"]
    up = sorted(n for n in extra["nets"] if ua.get(n, 0) > ub.get(n, 0))
    if up:
        return False, "net unconnected up: " + ", ".join("%s %d>%d" % (n, ua.get(n, 0), ub.get(n, 0)) for n in up[:4])
    return True, None


def _pour_relay(wd, orig, board_file, pcbr, row, log, judge_dir, where, t_start, det_budget=None, s6_nom=None):
    """PCBR_POUR_RELAY=1 (director 11-26; design islands_1126\\DESIGN_ISLANDS_POUR_RELAY_V2_1126.md): S6's step after
    the anchor (and after POUR_MEND's slot), on every board whose standing sign-off has KiCad isolated_copper items.
    First line: no isolated_copper item -> return (no KiCad start, no charge, no file read or written).
    pour_relay.plan (in this process, no KiCad) reads board.pcbr, opt.routes, our signed out.kicad_pcb, drc\\drc.json
    and out.kicad_pro's min_connection, and plans per island one local change of routed copper (R1 slide, S strap, R2
    re-lay; per-tool what-if caps) and the drop of via_dangling vias that touch own-net copper on one layer only (V).
    The ops go into the routes as they stand (pour_relay.apply_ops_routes -> opt_pr.routes). Before any sign-off: the
    pairs check (pour_anchor.pairs_added: no co-located hole added) and the `pcbr check` screen (no VIOL key new
    against opt.routes, compared by record content; ops that bring one alone are dropped). The batch is signed off and
    kept when _relay_keep holds against the board as it stands. A batch not kept falls back to one op at a time (V
    first, then islands by area, largest first; at most RELAY_PER_ITEM_MAX sign-offs), each kept on the same rule
    against the board as it then stands.
    Budgets (the anchor's frame): <det_budget> is the board's deterministic budget left at the call. The plan charges
    RELAY_PLAN_DET_S, each `pcbr check` RELAY_CHECK_DET_S, each sign-off <s6_nom> (t_relay_det_s). The step starts only
    when the plan, two checks and one sign-off fit, and only when STITCH's wall room holds one sign-off at its worst
    case plus RELAY_PLAN_EXIT_S and RELAY_PLAN_MIN_S of plan deadline; a plan cut at its deadline is not used.
    Otherwise nothing runs and the record says why in "skipped". A further sign-off starts only when one fits both; a
    per-op check of the screen starts only when the det budget holds it plus one sign-off and STITCH's room holds one
    sign-off (else "cut", the step goes on with the ops screened so far).
    Kept: opt.routes is the edited file (S6's own stays as opt_pr_pre.routes), the row the old one updated with the last
    kept sign-off's fields. A refused attempt puts back the board as it stood (s6_pr_best\\, or s6_pr_pre\\ before any
    keep). A sign-off that fails, or an exception anywhere in the step: S6's own files and opt.routes come back from
    s6_pr_pre\\, the row is the pre-step row, its record says "skipped"; never a failure row (kicad_step.KicadRunStop
    passes on, the files put back first). Every second goes on the row's time_s.
    -> (row, record); the record is also row["s6_relay"]; t_relay_det_s is also on the row."""
    import pcbr_io
    import pour_relay
    import signoff
    from pour_anchor import pairs_added   # the anchor's pairs counter (a co-located hole pair added)
    p = lambda n: os.path.join(wd, n)  # noqa: E731
    t0, w0 = time.time(), LOCK_WAIT["s"]
    rec = {"ran": True, "kept": False, "iso_in": None, "vd_in": None, "islands": None, "planned": 0, "ops_kept": 0,
           "checks": [], "tries": [], "skipped": None, "cut": None,
           "det_budget": None if det_budget is None else round(det_budget, 2), "s6_nom": s6_nom, "t_relay_det_s": 0.0}
    nom = float(s6_nom or 0.0)

    def spent():
        return time.time() - t0 - (LOCK_WAIT["s"] - w0)

    def done(r, why=None):
        """the row's time_s: S6's own + every second of this step (the plan, each check and sign-off, kept or not)"""
        rec["why"] = why
        rec["s"] = round(spent(), 2)
        rec["t_relay_det_s"] = round(rec["t_relay_det_s"], 2)
        r = dict(r)
        _row_times(r, float(row.get("time_s") or 0.0) + rec["s"])
        r["s6_relay"] = rec
        r["t_relay_det_s"] = rec["t_relay_det_s"]
        return r, rec

    def det_left():
        return None if det_budget is None else det_budget - rec["t_relay_det_s"]

    rec["iso_in"] = pour_relay.iso_count(row)
    if not rec["iso_in"]:
        return done(row, "no isolated_copper")
    rec["vd_in"] = pour_relay.vd_count(row)
    cap = pour_relay.capped_types(row)
    if cap:
        rec["skipped"] = "relay skipped: copper types capped: %s" % ", ".join(cap)
        return done(row, rec["skipped"])
    need0 = RELAY_PLAN_DET_S + 2 * RELAY_CHECK_DET_S + nom
    if det_budget is not None and det_budget + 1e-9 < need0:
        rec["skipped"] = "relay skipped: det budget: %.1f s left < %.1f s (plan + two checks + one sign-off)" % (
            det_budget, need0)
        return done(row, rec["skipped"])
    wall = _stitch_wall(row, t_start, float(row.get("t_signoff_s") or 0.0))
    room, need = wall["room"](), wall["w_sign"]()
    if room < need + RELAY_PLAN_EXIT_S + RELAY_PLAN_MIN_S:
        rec["skipped"] = "relay skipped: room %.0f s < %.0f s (one sign-off + the minimum plan time)" % (
            room, need + RELAY_PLAN_EXIT_S + RELAY_PLAN_MIN_S)
        return done(row, rec["skipped"])
    deadline_s = min(RELAY_PLAN_DEADLINE_S, room - need - RELAY_PLAN_EXIT_S)
    rec["plan_deadline_s"] = round(deadline_s, 1)
    src, dst = p("opt.routes"), p("opt_pr.routes")
    rin, rep = p("relay_check.routes"), p("relay_check.txt")
    state = {"best": row, "text": None, "signs": 0, "kept_any": False, "snapped": False, "kept": [], "cells": None,
             "unc": None}

    class _SignFailed(Exception):
        pass

    def put_back_pre():
        if state["snapped"]:
            _stitch_snap(wd, "s6_pr_pre", back=True)

    def reads():
        """our own signed board as it stands in wd: (drc, pcb, cells, unconnected per net)"""
        with open(os.path.join(wd, "drc", "drc.json"), encoding="utf-8") as f:
            drc = json.load(f)
        pcb = pour_relay.parse_pcb(p("out.kicad_pcb"))
        return (drc, pcb, pour_relay.cells(drc, board, regions),
                pour_relay.net_unconnected(drc, pcb["uuid_net"], pcb["nets"]))

    class _PcbrRc3(Exception):
        pass

    def check(text, label):
        """`pcbr check` of a routes text -> its VIOL keys by record content (Counter), or None. Every check's rc is
        recorded (the run's log entry _run wrote for it). rc 3 (pcbr cannot load the routes, e.g. a track that is not
        octilinear; director 11-26, R4_POUR_RELAY_NOTE_Q3BA4_DELIVERED_ROUTES_PCBR_RC3_1126.md) ends the step at once:
        the record names the board and the routes file (rec["pcbr_rc3"]), one stderr line says so, nothing is signed
        or kept, S6's own files stay as they were"""
        with open(rin, "w", encoding="ascii", newline="\n") as f:
            f.write(text)
        rec["t_relay_det_s"] += RELAY_CHECK_DET_S
        n0 = len(log)
        c = _stitch_check(pcbr, board_file, rin, rep, log, wd)
        rc = log[-1].get("rc") if len(log) > n0 and isinstance(log[-1], dict) else None
        rec["checks"].append({"check": label, "ok": c is not None, "rc": rc, "viol": None if c is None else sum(c.values())})
        if rc == 3:
            rec["pcbr_rc3"] = {"check": label, "board": board_file, "routes": rin,
                               "routes_from": src if label == "base" else "%s + the plan's ops (%s)" % (src, label)}
            msg = "pcbr rc 3 at the %s check: board %s, routes %s (from %s)" % (label, board_file, rin, rec["pcbr_rc3"]["routes_from"])
            sys.stderr.write("POUR_RELAY: %s\n" % msg)
            raise _PcbrRc3(msg)
        return None if c is None else pour_relay.viol_by_content(c, text)

    def sign(sel, label):
        """sign off the routes as they stood at the plan with the ops <sel> (indices into the plan's ops); kept on
        _relay_keep against the board as it stands -> True kept, False not kept, None not run (budget or room: the
        record's "cut"); a failed sign-off raises _SignFailed"""
        left = det_left()
        if left is not None and left + 1e-9 < nom:
            rec["cut"] = "det budget: %.1f s left < %.1f s at %s" % (left, nom, label)
            rec["tries"].append({"try": label, "why": rec["cut"]})
            return None
        room, need = wall["room"](), wall["w_sign"]()
        if room < need:
            rec["cut"] = "room %.0f s < %.0f s at %s" % (room, need, label)
            rec["tries"].append({"try": label, "why": rec["cut"]})
            return None
        sops = [ops[k] for k in sel]
        try:
            text = pour_relay.apply_ops_routes(base, sops)
        except pour_relay.EditRefused as e:
            rec["tries"].append({"try": label, "kept": False, "why": "edit refused: %s" % (str(e)[:200],)})
            return False
        n_pairs = pairs_added(board, base, [v for op in sops for v in op["add_v"]])
        if n_pairs:
            rec["tries"].append({"try": label, "kept": False, "why": "pairs up: %d" % n_pairs, "ops": len(sops)})
            return False
        with open(dst, "w", encoding="ascii", newline="\n") as f:
            f.write(text)
        if not state["snapped"]:
            _stitch_snap(wd, "s6_pr_pre")   # S6's own sign-off files and opt.routes: the step's put-back
            state["snapped"] = True
        state["signs"] += 1
        rec["t_relay_det_s"] += nom
        try:
            with kicad_lock():
                r2 = signoff.signoff(wd, orig, dst, time_s=float(row.get("time_s") or 0.0) + spent(), out=None,
                                     judge_dir=judge_dir, where="%s relay" % where)
        except Exception as e:  # noqa: BLE001  (a KicadStepError after its last attempt, or anything else)
            rec["tries"].append({"try": label, "why": "sign-off failed", "error": repr(e)[:300], "fail": _fail_of(e, where, "pour_relay")})
            raise _SignFailed("sign-off failed at %s: %s" % (label, ("%s: %s" % (type(e).__name__, e))[:200]))
        _drc2, _pcb2, cells2, unc2 = reads()
        nets = sorted(set(n for op in sops for n in op["nets"]))
        kept, why = _relay_keep(r2, state["best"], {"cells_a": cells2, "cells_b": state["cells"], "unc_a": unc2,
                                                    "unc_b": state["unc"], "nets": nets})
        rec["tries"].append({"try": label, "ops": [ops[k]["kind"] for k in sel], "kept": kept, "why": why,
                             "unconnected": r2.get("unconnected"), "route_errs": _route_errs(r2),
                             "iso": pour_relay.iso_count(r2), "vd": pour_relay.vd_count(r2), "cells": cells2,
                             "t_signoff_s": r2.get("t_signoff_s")})
        if not kept:
            _stitch_snap(wd, "s6_pr_best" if state["kept_any"] else "s6_pr_pre", back=True)
            return False
        best = dict(state["best"])
        best.update(r2)
        state.update(best=best, text=text, kept_any=True, kept=list(sel), cells=cells2, unc=unc2)
        _stitch_snap(wd, "s6_pr_best")
        return True

    def skip(why):
        put_back_pre()
        rec["skipped"] = "relay skipped: %s" % why
        rec["kept"] = False
        rec["ops_kept"] = 0
        rec["signs"] = state["signs"]
        return done(row, rec["skipped"])

    ops = []
    try:
        with open(src, encoding="ascii", errors="replace") as f:
            base = f.read()
        state["text"] = base
        board = pcbr_io.read_board(board_file)
        regions = pour_relay.bga_regions(board)
        routes = pcbr_io.read_routes(src)
        drc0, pcb0, state["cells"], state["unc"] = reads()
        min_conn = pour_relay.min_connection_nm(p("out.kicad_pro"))
        tp = time.time()
        rec["t_relay_det_s"] += RELAY_PLAN_DET_S
        try:
            plan = pour_relay.plan(board, routes, pcb0, drc0, min_conn, deadline=time.time() + deadline_s)
        except Exception as e:  # noqa: BLE001  (a plan that fails ends the step; S6's files were not touched)
            rec["plan_s"] = round(time.time() - tp, 2)
            rec["error"] = ("%s: %s" % (type(e).__name__, e))[:300]
            return done(row, "plan failed")
        del pcb0
        rec["plan_s"] = round(time.time() - tp, 2)
        with open(p("relay_plan.json"), "w", encoding="utf-8") as f:
            json.dump(plan, f, indent=1, sort_keys=True)
        ops = list(plan.get("ops") or [])
        rec.update(planned=len(ops), plan_wall_bound=bool(plan.get("wall_bound")), plan_counts=plan.get("counts"),
                   plan_skipped=plan.get("skipped"),
                   islands=[{k: r.get(k) for k in ("zone", "layer", "how", "area_mm2", "cure", "why")}
                            for r in plan.get("islands") or []])
        if rec["plan_wall_bound"]:   # the anchor's rule: a cut plan is not used; the board stays as it was
            return done(row, "plan cut at its deadline (%.0f s): nothing signed" % deadline_s)
        if not ops:
            return done(row, "no cure")
        # the `pcbr check` screen: no VIOL key new against opt.routes (by record content); ops that bring one are dropped
        base_c = check(base, "base")
        if base_c is None:
            return done(row, "pcbr check failed (base)")
        sel = list(range(len(ops)))
        c_all = check(pour_relay.apply_ops_routes(base, ops), "batch")
        if c_all is None:
            return done(row, "pcbr check failed (batch)")
        if c_all - base_c:
            sel = []
            for k in range(len(ops)):
                left = det_left()
                if left is not None and left + 1e-9 < RELAY_CHECK_DET_S + nom:
                    rec["cut"] = "det budget: %.1f s left at the check of op %d" % (left, k)
                    break
                room, need = wall["room"](), wall["w_sign"]()   # STITCH's wall margin, as sign() (director 11-26)
                if room < need:
                    rec["cut"] = rec["screen_cut"] = "room %.0f s < %.0f s at the check of op %d" % (room, need, k)
                    break
                ck = check(pour_relay.apply_ops_routes(base, [ops[k]]), "op %d" % k)
                if ck is not None and not (ck - base_c):
                    sel.append(k)
        rec["screened"] = len(sel)
        if not sel:
            return done(row, "pcbr check: no op without a new VIOL key")
        res = sign(sel, "batch")
        if res is False and len(sel) > 1:
            order = sorted(sel, key=lambda k: (ops[k]["kind"] != "V", -float(ops[k].get("area") or 0.0), k))
            for n, k in enumerate(order):
                if n >= RELAY_PER_ITEM_MAX:
                    rec["tries"].append({"try": "op %d" % k, "why": "per-item cap"})
                    break
                if sign(state["kept"] + [k], "op %d" % k) is None:
                    break
        if state["kept_any"]:
            shutil.copyfile(src, p("opt_pr_pre.routes"))
            with open(src, "w", encoding="ascii", newline="\n") as f:
                f.write(state["text"])
    except _SignFailed as e:
        return skip(str(e))
    except _PcbrRc3 as e:   # stop and say so (director 11-26): never a pass, never silent
        return skip(str(e))
    except Exception as e:  # noqa: BLE001  (anything else in the step: never a failure row)
        return skip("step raised: %s" % (("%s: %s" % (type(e).__name__, e))[:200],))
    except BaseException:
        put_back_pre()   # the run's stop (kicad_step.KicadRunStop) passes on with S6's own files in place
        raise
    rec["signs"] = state["signs"]
    if state["kept_any"]:
        rec["kept"] = True
        rec["ops_kept"] = len(state["kept"])
        rec["kept_list"] = [{k: ops[i].get(k) for k in ("kind", "zone", "layer", "area", "nets", "del_t", "del_v")}
                            for i in state["kept"]]
        b = state["best"]
        rec["before"] = {"unconnected": row.get("unconnected"), "route_errs": _route_errs(row), "iso": rec["iso_in"],
                         "vd": rec["vd_in"], "drc_by_type": row.get("drc_by_type")}
        rec["after"] = {"unconnected": b.get("unconnected"), "route_errs": _route_errs(b), "iso": pour_relay.iso_count(b),
                        "vd": pour_relay.vd_count(b), "drc_by_type": b.get("drc_by_type")}
        return done(state["best"], None)
    last = rec["tries"][-1]["why"] if rec["tries"] else None
    return done(row, last or "nothing kept")


def _s6_relay_slot(wd, orig, board_file, pcbr, row, log, jd, where, t_start, det_budget, s6_nom, kw6):
    """S6's POUR_RELAY slot (the caller runs it with the switch on only): older snapshots set aside, _pour_relay, and
    a step that raises outside its own fallbacks leaves the row as it was (its files back from s6_pr_pre\\) -> row;
    kw6["relay"] is the record"""
    p = lambda n: os.path.join(wd, n)  # noqa: E731
    shutil.rmtree(p("s6_pr_pre"), ignore_errors=True)   # an older attempt's snapshots are never put back
    shutil.rmtree(p("s6_pr_best"), ignore_errors=True)
    try:
        row, kw6["relay"] = _pour_relay(wd, orig, board_file, pcbr, row, log, jd, where, t_start,
                                        det_budget=det_budget, s6_nom=s6_nom)
    except Exception as e:  # noqa: BLE001  (a step outside _pour_relay's own fallbacks: the row stays)
        kw6["relay"] = {"ran": True, "kept": False, "why": "pour_relay raised", "error": repr(e)[:300],
                        "skipped": "relay skipped: pour_relay raised: %s" % (repr(e)[:200],)}
        if os.path.isdir(p("s6_pr_pre")):   # this attempt's snapshot: the row's own files back
            _stitch_snap(wd, "s6_pr_pre", back=True)
        row = dict(row)
        row["s6_relay"] = kw6["relay"]
    return row


def _vias_over(wd):
    """S3's via count above the human board's (both known before S5)."""
    import signoff
    try:
        with open(os.path.join(wd, "human_stats.json"), encoding="utf-8") as f:
            v_h = int(json.load(f)["vias"])
        return int(signoff.routes_stats(os.path.join(wd, "detail.routes")).get("vias", 0)) > v_h
    except Exception:  # noqa: BLE001
        return False


def _opt_env(wd, stage_routes, meta):
    """Environment of a `pcbr opt` run. Leak-free (default): no caps, the via price LAMBDA_FREE_MM (unless the caller
    set PCBR_LAMBDA_NM). HUMAN_REF: criterion-3 caps for the end-game (opt/endgame.rs: human vias, like-for-like
    human WL) and the via price adapted to `stage_routes` (plan_nets.py)."""
    import signoff
    env = _env_rust()
    if not HUMAN_REF:
        env.pop("PCBR_TARGETS", None)
        env["PCBR_LAMBDA_NM"] = "%.0f" % (_lambda_mm() * 1e6)   # = S3's price under PCBR_LAMBDA_FREE_MM (P3)
        meta["targets"] = None
        meta["lambda_nm"] = float(env["PCBR_LAMBDA_NM"])
        return env
    tg = []
    try:
        with open(os.path.join(wd, "human_stats.json"), encoding="utf-8") as f:
            tg.append("vias=%d" % int(json.load(f)["vias"]))
    except Exception:
        pass
    hst = signoff.routes_stats(os.path.join(wd, "human_trim.routes"))
    if "wl_nm" in hst:
        tg.append("wl_nm=%s" % hst["wl_nm"])
    env["PCBR_TARGETS"] = ",".join(tg)
    meta["targets"] = env["PCBR_TARGETS"]
    try:
        import plan_nets
        pl = plan_nets.plan(wd, stage_routes)
        env["PCBR_LAMBDA_NM"] = str(pl["lambda_nm"])
        meta["lambda_nm"] = pl["lambda_nm"]
        meta["lambda0_nm"] = pl["lambda0_nm"]
    except Exception as e:  # noqa: BLE001  (S1 is advisory: opt falls back to lambda_0)
        meta["plan_error"] = repr(e)
    return env


def _rewrite_vcap(src, dst, nets):
    """Copy board.pcbr with vcap -1 on `nets` (NET <nid> <name> <cid> <vcap> <kind>). PCBR_DRCFIX=1: not on nets whose
    vcap 0 is a board via_count rule (_rule_vcap0_nets)."""
    want = set(nets)
    n = 0
    with open(src, "rb") as f:
        lines = f.read().decode("ascii").split("\n")
    if _drcfix_on():
        want -= _rule_vcap0_nets(lines)
    for i, line in enumerate(lines):
        if line.startswith("NET "):
            t = line.split()
            if len(t) >= 6 and int(t[1]) in want and t[4] == "0":
                t[4] = "-1"
                lines[i] = " ".join(t)
                n += 1
    with open(dst, "wb") as f:
        f.write("\n".join(lines).encode("ascii"))
    return n


# ---- whole-board candidates and the ledger (MERGED.md 2.2, 2.9, P4; P5 appends the generators) ----------------------
# GENERATORS is ordered and only appended to (2.2's gate condition 2). An entry: {"name", "trigger", "plan"};
# trigger(row, ctx) -> (fires, why), read from our own baseline result only; plan(row, ctx) -> {"limits": {stage: s},
# "board": a board file for the candidate (default the baseline's board.pcbr), "env": {name: value}}. Its candidate is a
# whole board (S3, S5, sign-off, repair) routed by run_board itself in <wd>\cand\<name> after the baseline candidate is
# signed off, on a fresh deterministic clock (S0's files copied, S0 / S0j / S0h at 0 s), with its own limits; its time is
# added to the board's (condition 3). score.py's F keeps one candidate (condition 1); the baseline candidate's files and
# row are written before any generator runs and never changed (condition 4); stage limits are work seconds (condition 5).
# A generator on the baseline's stored copper has {"name", "trigger", "run", "bound"} instead: trigger(baseline row,
# ctx); run(baseline row, ctx, cdir) -> its row (the candidate after S5 and one sign-off); bound(row, ctx) -> its
# deterministic seconds at most, for the board cap (see STORED_S5_WORK_S below).
# PCBR_GENERATORS=<name>,... turns generators on, in list order; default none: the baseline candidate alone.
GENERATORS = []   # filled below the trigger functions (P5: G1a, G1b, G2, G_S5R, G_VIA, G_OPEN)
LEDGER_KEYS =("cands", "kept", "kept_gen", "anchor", "f", "gens", "gen_list", "time_s_base", "time_s_cands", "kept_dir",
              "gen_tier", "lb_pth")
SIGNOFF_FILES = ("out.kicad_pcb", "out.kicad_pro", "out.kicad_dru", "out_stats.json", "apply.json", "drc")


# ---- MERGED 2.8 constants of the generators (design\unified\CONSTANTS.md)
S3_FAST_WORK_S = 3.0          # 2.9 trigger 3: S3 under 3 work-seconds (prior)
G1_MULTS = (4.0, 8.0)          # P5 G1: S3 at 4 x and 8 x its limit
BOARD_CAP_DET = {"small": 600.0}   # 2.8 board cap, small tier, 10 min (on the deterministic clock)
MED_FIRE_DET, MED_TOTAL, MED_MARGIN, MED_S3_MAX, MED_S5, MED_MIN = 300.0, 600.0, 30.0, 247.0, 96.0, 60.0   # 2.10


# The per-net lower bound of 2.9 / P5 (MERGED.md P5: "The per-net lower bound from the pins (0 when one copper layer
# reaches every pad of the net; through-hole pads count for every layer) is computed from board.pcbr"). That rule is
# the default (_net_lb_p5, the code G2's trigger 2 has used since P5 landed). PCBR_LB_PTH=1 (coordinator 11-15: an
# unapproved widening, behind its own switch, off in P5) takes _net_lb_pth instead: a net's PTH pads join the layers
# they are on, edge-connector pads stay on their own layer, pads without copper are skipped. Both G2's trigger 2 and
# G_VIA's trigger read _net_lb; their reason strings say when the other rule would decide differently, so a run counts
# the boards the switch would add or drop.
def _lb_pth():
    return os.environ.get("PCBR_LB_PTH", "").strip() == "1"


def _net_lb(board_file, pth=None):
    """The per-net lower bound in force: PCBR_LB_PTH=1 -> _net_lb_pth, else _net_lb_p5 (`pth` overrides the switch)."""
    return (_net_lb_pth if (_lb_pth() if pth is None else pth) else _net_lb_p5)(board_file)


def _net_lb_p5(board_file):
    """P5 as written: 0 when one copper layer reaches every pad of the net, a through-hole pad counting for every layer
    (any pad that is not smd), else 1. -> {net: 0 | 1} for every net with a pad (npth pads and net 0 skipped). The
    rule of G2's trigger 2 as it landed (1c85885 _lb0_nets), unchanged."""
    import pcbr_io
    b = pcbr_io.read_board(board_file)
    every = frozenset(range(len(b["layers"])))
    common = {}
    for pd in b["pads"]:
        if pd["net"] <= 0 or pd["attr"] == "npth":
            continue
        lay = frozenset(pd["layers"]) if pd["attr"] == "smd" else every
        common[pd["net"]] = common[pd["net"]] & lay if pd["net"] in common else lay
    return {n: 0 if lay else 1 for n, lay in common.items()}


def _net_lb_pth(board_file):
    """PCBR_LB_PTH=1 (off by default): 0 when the net's pads can be joined on copper layers alone, with its own plated
    through-hole pads as the only layer changes: a PTH pad joins the layers it is flashed on (all layers when the record
    names none), an SMD or edge-connector (conn) pad is on its own layers; 0 when one layer group reaches every pad.
    Else 1. 0413's Net-(C1-Pad2) has SMD pads on F.Cu and B.Cu and a PTH pad: P5's rule gives 1, this one 0 (P6's move
    routes it with no via). -> {net: 0 | 1} for every net with a pad."""
    import pcbr_io
    b = pcbr_io.read_board(board_file)
    nl = len(b["layers"])
    pads = {}
    for pd in b["pads"]:
        if pd["net"] <= 0 or pd["attr"] == "npth":
            continue
        lay = frozenset(pd["layers"]) if pd["attr"] in ("smd", "conn") else frozenset(pd["layers"] or range(nl))
        if lay:   # a pad with no copper layer constrains nothing
            pads.setdefault(pd["net"], []).append((pd["attr"], lay))
    out = {}
    for n, ps in pads.items():
        root = list(range(nl))

        def find(x):
            while root[x] != x:
                root[x] = root[root[x]]
                x = root[x]
            return x
        for attr, lay in ps:
            if attr not in ("smd", "conn"):
                ls = sorted(lay)
                for x in ls[1:]:
                    root[find(x)] = find(ls[0])
        common = frozenset.intersection(*[frozenset(find(x) for x in lay) for _, lay in ps])
        out[n] = 0 if common else 1
    return out


def _lb0_nets(board_file, pth=None):
    """P5 / 2.9 trigger 2: the nets whose own pins need no via (per-net lower bound 0)."""
    return {n for n, lb in _net_lb(board_file, pth).items() if lb == 0}


def _via_excess(board_file, routes_file, pth=None):
    """Our vias over the per-net lower bound from the pins: (excess = sum over nets of max(0, vias - bound), nets with
    an excess, our vias, the board's bound = sum of the per-net bounds). Our own result and board.pcbr only."""
    import pcbr_io
    lb = _net_lb(board_file, pth)
    cnt = {}
    for v in pcbr_io.read_routes(routes_file)["vias"]:
        cnt[v["net"]] = cnt.get(v["net"], 0) + 1
    ex = {n: c - lb.get(n, 0) for n, c in cnt.items() if c > lb.get(n, 0)}
    return sum(ex.values()), len(ex), sum(cnt.values()), sum(lb.values())


def _t2(kd, pth=None):
    """2.9 trigger 2 on the result in `kd`: a via on a net whose own pins need none (the lower bound in force, or the
    rule `pth` names)."""
    import pcbr_io
    lb0 = _lb0_nets(os.path.join(kd, "board.pcbr"), pth)
    return any(v["net"] in lb0 for v in pcbr_io.read_routes(os.path.join(kd, "opt.routes"))["vias"])


def _lb_note(fires, fires_other):
    """The reason string's note when the other lower-bound rule (PCBR_LB_PTH flipped) would change the decision."""
    if fires == fires_other:
        return ""
    return "; with PCBR_LB_PTH=%d: %s" % (0 if _lb_pth() else 1, "fires" if fires_other else "no fire")


def _triggers(row, ctx, other=False):
    """MERGED 2.9's triggers on the kept candidate so far (our own result only): 1 = S3 ended with nets open or in
    conflict, or the sign-off needed a repair; 2 = a via on a net whose own pins need none; 3 = S3 took under 3
    work-seconds. -> the list of those that hold (`other`: trigger 2 under the other lower-bound rule)."""
    kd = ctx["kept_dir"]
    det = os.path.join(kd, "detail.routes")
    t = []
    if _read_open(det) or row.get("s6_repair") is not None:
        t.append("t1")
    if _t2(kd, (not _lb_pth()) if other else None):
        t.append("t2")
    w = _stat_f(det, "seconds_work", None)
    if w is not None and w < S3_FAST_WORK_S:
        t.append("t3")
    return t


G1_MEDIUM_EXCLUDED = ("medium: excluded by Addendum 1 (MERGED.md: G1 fires on the small tier only; 2.10's S3 limit "
                      "min(247, R - 96) is not above the baseline's 247.5 work-s)")


def _g1_trigger(prev):
    """G1: S3 stopped on its clock with opens (OPEN <net> time), on the baseline (G1a) or on G1a's candidate (G1b).
    Small tier only (MERGED.md Addendum 1): on the medium tier G1 never fires, so 2.10's one extra run goes to the first
    other generator in list order whose trigger fires (today G2); 2.10's limits and both compute caps are unchanged."""
    def trig(row, ctx):
        if ctx.get("tier") == "medium":
            return False, G1_MEDIUM_EXCLUDED
        d = ctx["dirs"].get(prev)
        if d is None:
            return False, "%s did not run" % prev
        n = _open_time(os.path.join(d, "detail.routes"))
        return n > 0, ("%s: S3 stopped on its clock with %d open" % (prev, n)) if n else "%s: S3 not stopped on its clock" % prev
    return trig


def _g1_plan(mult):
    def plan(row, ctx):
        return {"limits": {"S3": round(ctx["lim"]["S3"] * mult, 3)}}
    return plan


def _g2_trigger(row, ctx):
    """G2, the neck variant (2.15: S0's board_neck.pcbr, its necks at or above the fab floor and none on impedance /
    pair nets): fires when S0 wrote the variant and one of 2.9's triggers holds."""
    if not os.path.exists(os.path.join(ctx["wd"], "board_neck.pcbr")):
        return False, "no board_neck.pcbr"
    t = _triggers(row, ctx)
    return bool(t), ("+".join(t) or "no 2.9 trigger") + _lb_note(bool(t), bool(_triggers(row, ctx, other=True)))


GENERATORS.extend([
    {"name": "G1a", "trigger": _g1_trigger("base"), "plan": _g1_plan(G1_MULTS[0])},
    {"name": "G1b", "trigger": _g1_trigger("G1a"), "plan": _g1_plan(G1_MULTS[1])},
    {"name": "G2", "trigger": _g2_trigger, "plan": lambda row, ctx: {"board": os.path.join(ctx["wd"], "board_neck.pcbr")}},
])


# ---- P5 with P6's moves (coordinator 11-15, the director's ruling): generators on the baseline's stored copper.
#   G_S5R  = S5 again on the baseline's routes (the control of both moves);
#   G_VIA  = H's py\via_lns.py as written (lns, its constants; its budget VIA_BUDGET_WORK_S on the work clock), then S5;
#   G_OPEN = H's py\p6_open.py move_board as written (its board_free.pcbr, moves per OPEN net, its closing S5).
# Each is a whole-board candidate on F like the others (2.2, 2.9, 2.13): it starts from the baseline candidate's final
# routes (wd\opt.routes, after the repair loop); the router board is p6_open.free_board's copy of board.pcbr (via cap
# -1 on every net, no RULE human_*); S5 runs STORED_S5_WORK_S work-s at the run's own price (_lambda_mm(), 50 mm by
# default) in the leak-free S5 environment; one sign-off, no repair loop. Every router call passes A's guard (_guard:
# ingest.check_router_call), as tools/p6_via.py does. Their triggers read only our own result: G_VIA our vias over the
# per-net lower bound from the pins, G_OPEN KiCad's unconnected count on our output, G_S5R either. F keeps a move only
# over the baseline and G_S5R (list order), so a G_S5R win is an S5 effect (P8's price rungs), not the move's.
# They are not 2.10's full re-runs: on the medium tier they neither take nor wait for its one extra run. On both tiers
# one runs only when the board's candidates so far (deterministic clock) plus its bound stay within STORED_CAP_DET
# (10 minutes). via_lns's budget runs on the work clock (coordinator 11-15, 2.2 condition 5): during G_VIA's lns call
# its `time` is _WorkClock, whose time() is the work-s of lns's own `pcbr detail` runs so far (STAT seconds_work), so
# its `time.time() - t0 < budget_s` checks stop on VIA_BUDGET_WORK_S work-s, the same on any machine and load. As
# written the budget was 60 wall seconds; on the PC smoke that was 4 - 5 nets and 113 - 124 work-s on 0503 (wall 62 -
# 66 s) and all 8 via nets, 86 work-s, on 0612. 120 work-s keeps that effort.
STORED_S5_WORK_S = 60.0                     # tools/p6_via.py --s5 60 (= p6_open.TL_S5)
VIA_BUDGET_WORK_S = 120.0                   # via_lns.lns budget_s on _WorkClock (work-s of its `pcbr detail` runs)


class _WorkClock:
    """Stands in for via_lns's `time` module during one lns call: time() = the work-s of the `pcbr detail` runs
    recorded in `calls` so far; every other name is the time module's."""

    def __init__(self, calls):
        self.calls = calls

    def time(self):
        return sum(c.get("work_s") or 0.0 for c in self.calls if c["sub"] == "detail")

    def __getattr__(self, k):
        return getattr(time, k)
STORED_CAP_DET = {"small": BOARD_CAP_DET["small"], "medium": MED_TOTAL}


def _via_fire(ctx, pth=None):
    """(fires, detail) of G_VIA's trigger under the lower bound in force (or the rule `pth` names)."""
    ex, nn, v, lb = _via_excess(os.path.join(ctx["wd"], "board.pcbr"), os.path.join(ctx["wd"], "opt.routes"), pth)
    if ex > 0:
        return True, "vias %d, lower bound %d: %d over it on %d nets" % (v, lb, ex, nn)
    return False, "vias %d at the per-net lower bound (%d)" % (v, lb)


def _via_trigger(row, ctx):
    """G_VIA: our via count on the baseline's final routes is over the per-net lower bound from the pins."""
    f, w = _via_fire(ctx)
    note = _lb_note(f, _via_fire(ctx, not _lb_pth())[0])
    return f, ("via; " + w if f else w) + note


def _open_trigger(row, ctx):
    """G_OPEN: the baseline candidate has open connections by our own count (KiCad's unconnected count on our output,
    F's step 1)."""
    u = int(row.get("unconnected") or 0)
    return u >= 1, ("open; KiCad unconnected %d" % u) if u >= 1 else "no open connection"


def _s5r_trigger(row, ctx):
    """G_S5R, the control: fires on every board where G_VIA or G_OPEN fires."""
    (fv, wv), (fo, wo) = _via_fire(ctx), _open_trigger(row, ctx)
    names = [n for n, f in (("via", fv), ("open", fo)) if f]
    tail = lambda f, w: w.split("; ", 1)[1] if f else w  # noqa: E731  (without the trigger name of a fired one)
    note = _lb_note(fv or fo, _via_fire(ctx, not _lb_pth())[0] or fo)
    return bool(names), "; ".join(["+".join(names) or "none", wv, tail(fo, wo)]) + note


def _bound_s5r(row, ctx):
    t = ctx["tier"]
    return STORED_S5_WORK_S / WORK_PER_REF_S[t]["S5"] + S6_NOM[t]


def _bound_via(row, ctx):
    """via_lns's work budget plus one more net started at its end (alone + every neighbourhood twice), then S5."""
    import via_lns
    one = via_lns.TL_ALONE + 2 * (1 + len(via_lns.MARGINS)) * via_lns.TL_NB
    return (VIA_BUDGET_WORK_S + one) / WORK_PER_REF_S[ctx["tier"]]["S3"] + _bound_s5r(row, ctx)


def _bound_open(row, ctx):
    """move_board at its most: PASSES passes over the open nets (one fewer per pass), alone + re-route each, its 1 s S5
    probe and its closing S5, then the sign-off."""
    import p6_open
    t = ctx["tier"]
    n = max(1, len(set(_read_open(os.path.join(ctx["wd"], "opt.routes")))))
    tries = sum(max(n - k, 0) for k in range(p6_open.PASSES))
    return (tries * (p6_open.TL_ALONE + p6_open.TL_NB) / WORK_PER_REF_S[t]["S3"]
            + (1.0 + p6_open.TL_S5) / WORK_PER_REF_S[t]["S5"] + S6_NOM[t])


def _run_stored(row, ctx, cdir, move):
    """One stored-copper candidate in `cdir` (seeded by _seed_candidate): move = "s5r" | "via" | "open" -> its row
    (sign-off fields, t_det_s, s3_backstop / s5_backstop over every router run, `stored`: what ran)."""
    import p6_open
    import signoff
    import via_lns
    wd, tier, pcbr, threads = ctx["wd"], ctx["tier"], ctx["pcbr"], ctx["threads"]
    k3, k5 = WORK_PER_REF_S[tier]["S3"], WORK_PER_REF_S[tier]["S5"]
    p = lambda name: os.path.join(cdir, name)  # noqa: E731
    shutil.copyfile(os.path.join(wd, "opt.routes"), p("in.routes"))
    env = _env_rust()
    env.pop("PCBR_TARGETS", None)
    env5 = dict(env, PCBR_LAMBDA_NM="%.0f" % (_lambda_mm() * 1e6))   # S5's price (opt reads it; detail does not)
    calls = []
    run0, run1 = via_lns._run, p6_open._run

    def guarded(cmd, e, timeout):
        e = e if e is not None else env
        _guard(cmd, e, cdir)
        sub = cmd[1] if len(cmd) > 1 else ""
        outp = cmd[3] if sub == "detail" and len(cmd) > 3 else cmd[4] if sub == "opt" and len(cmd) > 4 else None
        m0 = os.path.getmtime(outp) if outp and os.path.exists(outp) else None
        tw = time.time()   # wall, on this module's clock (via_lns's `time` may be _WorkClock)
        rc, out, _ = run0(cmd, e, timeout)
        dt = time.time() - tw
        rec = {"sub": sub, "rc": rc, "s": round(dt, 3)}
        if outp and os.path.exists(outp) and os.path.getmtime(outp) != m0:
            rec["work_s"] = _stat_f(outp, "seconds_work", 0.0) or 0.0
            rec["backstop"] = _backstop(outp)
        if rc == -9:   # via_lns._run's timeout
            rec["backstop"] = 1
        calls.append(rec)
        return rc, out, dt

    info = {"move": move}
    t0 = time.time()
    w0 = LOCK_WAIT["s"]
    via_lns._run = p6_open._run = guarded
    try:
        if move == "open":
            mi = p6_open.move_board(cdir, os.path.join(wd, "board.pcbr"), p("in.routes"), pcbr, threads, env5)
            info["p6_open"] = {k: mi.get(k) for k in ("free", "open_in", "open_in_s5", "viol_in", "kept", "open_moved", "vias_moved",
                                                    "open_final", "viol_final", "vias_final", "complete", "s5", "work_s", "seconds")}
            shutil.copyfile(p("final.routes"), p("opt.routes"))
        else:
            info["free"] = p6_open.free_board(os.path.join(wd, "board.pcbr"), p("board_free.pcbr"))
            src = p("in.routes")
            if move == "via":
                tm0, tl0 = via_lns.time, time.time()
                via_lns.time = _WorkClock(calls)
                try:
                    li = via_lns.lns(cdir, p("board_free.pcbr"), p("in.routes"), p("lns.routes"), pcbr, threads, env,
                                     budget_s=VIA_BUDGET_WORK_S)
                finally:
                    via_lns.time = tm0
                # lns.json's "seconds" is _WorkClock's (work-s); the wall time is wall_s
                info["via_lns"] = {k: li.get(k) for k in ("vias_in", "vias_out", "viol_in", "viol_out", "open_in", "kept", "work_s")}
                info["via_lns"].update(tried=len(li.get("tried") or []), budget_work_s=VIA_BUDGET_WORK_S,
                                       clock_work_s=li.get("seconds"), wall_s=round(time.time() - tl0, 1))
                src = p("lns.routes")
            rc, out, dt = guarded([pcbr, "opt", p("board_free.pcbr"), src, p("opt.routes"), "--time-limit", "%.1f" % STORED_S5_WORK_S],
                                  env5, STORED_S5_WORK_S * S5_BACKSTOP + 60)
            if rc not in (0, 1) or not os.path.exists(p("opt.routes")):
                shutil.copyfile(src, p("opt.routes"))
                info["s5"] = "rc=%s: the move's routes are signed off" % rc
    finally:
        via_lns._run, p6_open._run = run0, run1
    t_route = time.time() - t0 - (LOCK_WAIT["s"] - w0)
    with kicad_lock():
        rg = signoff.signoff(cdir, ctx["orig"], p("opt.routes"),
                             time_s=t_route, out=None, judge_dir=ctx["jd"], where="cand %s" % os.path.basename(cdir))
    det = sum((c.get("work_s") or 0.0) / (k3 if c["sub"] == "detail" else k5) for c in calls if c["sub"] in ("detail", "opt"))
    rg["id"] = ctx["board_id"]
    rg["orig"] = ctx["orig"]
    rg["human_ref"] = HUMAN_REF
    rg["t_det_s"] = round(det + S6_NOM[tier], 2)
    rg["s3_backstop"] = 1 if any(c.get("backstop") for c in calls if c["sub"] == "detail") else 0
    rg["s5_backstop"] = 1 if any(c.get("backstop") for c in calls if c["sub"] == "opt") else 0
    n_sub = {}
    for c in calls:
        n_sub[c["sub"]] = n_sub.get(c["sub"], 0) + 1
    info.update(router_s=round(t_route, 2), calls=n_sub, work_s={s: round(sum(c.get("work_s") or 0.0 for c in calls if c["sub"] == s), 3)
                                                              for s in ("detail", "opt")})
    rg["stored"] = info
    rg["opt_stats"] = {k: v for k, v in signoff.routes_stats(p("opt.routes")).items() if not k.startswith("log")}
    with open(p("row.json"), "w", encoding="utf-8") as f:
        json.dump(rg, f, indent=1)
    return rg


def _stored(move):
    return lambda row, ctx, cdir: _run_stored(row, ctx, cdir, move)


GENERATORS.extend([
    {"name": "G_S5R", "trigger": _s5r_trigger, "run": _stored("s5r"), "bound": _bound_s5r},
    {"name": "G_VIA", "trigger": _via_trigger, "run": _stored("via"), "bound": _bound_via},
    {"name": "G_OPEN", "trigger": _open_trigger, "run": _stored("open"), "bound": _bound_open},
])


# ---- P5 with P8's price rungs (coordinator 11-15; judge 301585e results\P8\P8_READOUT.md: by 2.9, each rung alone
# against r50, r25 was counted on 34 boards and r100 on 32, so both stay; rrel does not). G_R25 / G_R100: S5 at
# PCBR_LAMBDA_NM = 25 / 100 mm from the baseline candidate's own S3 routes, then the S6 sign-off and repair loop exactly
# as run_board runs them after S5 (the repair's opt runs and its keep rule at the rung's price, _lambda_mm()). The
# candidate inherits the baseline's S3 stage (detail.routes, board_v.pcbr, stages.json's S3 entry at 0 s), so its S5
# limit and repair budget are the baseline's (P8's S5 budget) and its time is its own S5 + S6. Like the stored-copper
# generators they are not 2.10's full re-runs and are held to the board cap with a bound. They fire on every board
# with a baseline candidate, as P8 ran them; the reason string names the 2.9 triggers that hold, for the read-out.
# With PCBR_LAMBDA_FREE_MM set (a P3 arm) _lambda_mm() reads that first, so the rungs need it unset.
RUNG_MM = {"G_R25": 25.0, "G_R100": 100.0}
REPAIR_OVERSHOOT_DET = 15.0   # the repair loop's last loop may end past its budget by at most this (left >= 30 s rule)


def _s3_det(wd, stages, tier):
    """The baseline's S3 on the deterministic clock, as run_board counts it."""
    k3 = WORK_PER_REF_S[tier]["S3"]
    s3 = stages.get("S3") or {}
    if "t_det_s" in s3:
        return float(s3["t_det_s"])
    t = _ref_s(os.path.join(wd, "detail.routes"), s3.get("s", 0.0), k3)
    if s3.get("vcap_opened"):
        t += _ref_s(os.path.join(wd, "detail_strict.routes"), 0.0, k3)
    return t


def _inherit_s3(ctx, cdir):
    """The baseline's S3 stage into a seeded candidate dir: its routes, its S5 board (board_v.pcbr after the vcap rerun)
    and stages.json's S3 entry at 0 s, so run_board skips S3 and starts at S5 with the baseline's budgets."""
    wd = ctx["wd"]
    for n in ("detail.routes", "detail_strict.routes", "board_v.pcbr"):
        if os.path.exists(os.path.join(wd, n)):
            shutil.copy2(os.path.join(wd, n), os.path.join(cdir, n))
    st_path = os.path.join(cdir, "stages.json")
    with open(st_path, encoding="utf-8") as f:
        st = json.load(f)
    s3 = dict(ctx["stages"]["S3"], s=0.0, inherited="base")
    if s3.get("board_file"):
        s3["board_file"] = os.path.join(cdir, os.path.basename(s3["board_file"]))
    if "t_det_s" not in s3:
        s3["t_det_s"] = round(_s3_det(wd, ctx["stages"], ctx["tier"]), 3)
    st["S3"] = s3
    with open(st_path, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    return s3["t_det_s"]


def _rung_trigger(row, ctx):
    c = dict(ctx, kept_dir=ctx["wd"])
    t, to = _triggers(row, c), _triggers(row, c, other=True)
    note = "" if t == to else "; with PCBR_LB_PTH=%d the 2.9 triggers are %s" % (0 if _lb_pth() else 1, "+".join(to) or "none")
    return True, ("+".join(t) or "no 2.9 trigger") + "; fires on every board (P8's setting)" + note


def _rung_plan(name):
    return lambda row, ctx: {"env": {"PCBR_LAMBDA_NM": "%.0f" % (RUNG_MM[name] * 1e6)}}


def _bound_rung(row, ctx):
    """S0 nominal + S5 at the baseline's limit + the sign-off, or the repair loop's budget from the end of S3 (the larger),
    plus the last loop's overshoot."""
    t = ctx["tier"]
    after_s3 = S0_NOM[t] + _s3_det(ctx["wd"], ctx["stages"], t)
    s5 = float(ctx["lim"].get("S5", LIMITS_M["S5"] if t == "medium" else LIMITS["S5"])) * 0.8
    return S0_NOM[t] + max(s5 + S6_NOM[t], BOARD_BUDGET[t] - after_s3) + REPAIR_OVERSHOOT_DET


GENERATORS.extend([
    {"name": n, "trigger": _rung_trigger, "plan": _rung_plan(n), "bound": _bound_rung, "from_s3": True} for n in ("G_R25", "G_R100")
])


# ---- LEAKWL step 3 (judge design\LEAKWL_DECISION.md step 3; design\LEAKWL_FABLE_A.md 2 P2b): G_L25, the full 25 mm
# run. A whole-board candidate like G1a / G2 (S3, S5, the sign-off and the repair loop, run by run_board in
# <wd>\cand\G_L25) with plan {"env": {"PCBR_LAMBDA_FREE_MM": "25"}}, the switch P3 used: S3, S5 and the repair loop at
# 25 mm per via (_lambda_mm), no limits of its own, so the baseline's limits (ctx["limits"]) and the ledger's tier rules
# for a full run (the small-tier board cap, 2.10's one extra run on the medium tier) apply as to every full-run
# generator. Its trigger is A's T_wl (t_wl below), on our own numbers only. It is appended after G_R25 (and G_R100):
# part 2 of T_wl reads G_R25's candidate, so G_R25 must have run before it. Off by default: it runs only when
# PCBR_GENERATORS names it. Constants: 25 mm (the declared grid of 2.6) and 0.06 / 5 / 50 mm (the declared relative
# price, score.REL_*): class 4, CONSTANTS row 2; tau / tau0 inside score.below (rows 3 / 4). Nothing new.
WL_RUNGS = ("G_R25", "G_RREL")   # the S5 rungs T_wl part 2 reads, where they are listed and have run (G_RREL: not in code)


def t_wl(base, rungs):
    """A's trigger T_wl (LEAKWL_FABLE_A.md 2 P2b), a plain function of our own numbers (score.own dicts). It fires when
    either holds:
      1. clamp(0.06 x the baseline's sign-off WL, 5, 50) < 50 mm, i.e. the baseline's WL is under 833 mm;
      2. an S5 rung of this board (`rungs`: [(name, own or None)], e.g. G_R25's candidate) is below the band anchored at
         the baseline (score.below), the rung being in the baseline's (opens, errors) class, where the baseline is its
         anchor.
    -> (fires, why). An invalid baseline never fires (the ledger runs no generator then)."""
    import score
    if not score.valid(base):
        return False, "no valid baseline candidate"
    rel = min(score.REL_MAX_MM, max(score.REL_MIN_MM, score.REL_RHO * base["wl"]))
    why = []
    if rel < score.REL_MAX_MM:
        why.append("t_wl1: relative price %.2f mm < %.0f mm (baseline WL %.2f mm)" % (rel, score.REL_MAX_MM, base["wl"]))
    low = [n for n, o in rungs
           if score.valid(o) and (o["opens"], o["errors"]) == (base["opens"], base["errors"]) and score.below(o, base)]
    if low:
        why.append("t_wl2: %s below the band (%s)" % ("+".join(low), "; ".join(
            "%s %d vias / %.2f mm against %d / %.2f" % (n, o["vias"], o["wl"], base["vias"], base["wl"]) for n, o in rungs if n in low)))
    if why:
        return True, "; ".join(why)
    ran = [n for n, o in rungs if score.valid(o)]
    return False, "relative price %.2f mm (baseline WL %.2f mm); %s" % (
        rel, base["wl"], ("no rung below the band (%s)" % "+".join(ran)) if ran else "no S5 rung ran")


def _wl_trigger(row, ctx):
    """G_L25: t_wl on the ledger's own numbers, the baseline candidate and the WL_RUNGS candidates added so far."""
    L = ctx["ledger"]
    return t_wl(L.cands[0]["own"], [(c["gen"], c["own"]) for c in L.cands if c["gen"] in WL_RUNGS])


def _l25_plan(row, ctx):
    return {"env": {"PCBR_LAMBDA_FREE_MM": "25"}}


GENERATORS.append({"name": "G_L25", "trigger": _wl_trigger, "plan": _l25_plan})

# G_SEED (12-07, PCBR_GENERATORS=G_SEED; hard tier only): one more whole-board candidate with the next S3 seed
# (PCBR_SEED0 + 1), kept by score.py's F like every candidate, when the board's wall clock leaves room for it. Why: the
# S3 seed alone moves a hard board's final U by up to +-42 (12-07 VPSEED2 / VPSEED3 against base3: S3 differs on 31-33
# boards, mainline 4553 / 4552 / 4590; per-board best of the three 4378), and most hard boards end their hour early
# (base3: 340-900 s small, 1300-1900 s medium). Room rule, on the wall clock: the candidate starts only when
# G_SEED_SAFETY x the baseline's S1p..S6 seconds fits in HT_TIMEOUT - G_SEED_MARGIN_S - the board's elapsed wall; the
# candidate's wall checks (S3R's room, S3 ROOM, STITCH / trim / snap / anchor / relay ends) run on the board's own
# start (PCBR_CAND_BOARDCLOCK), so its S6 steps stop where the baseline's would. Its time_s adds to the board's (ledger).
G_SEED_SAFETY = 1.2
G_SEED_MARGIN_S = 300.0
# Inherit (default on; PCBR_G_SEED_INHERIT=0 off): the candidate takes the baseline's S1p / S1e stages as they are
# (_inherit_pre_s3) and starts at S3: those stages carry no _arm_sig (PCBR_SEED0 is S3's seed; VPSEED2 / VPSEED3 had
# equal S1p / S1e on every board), so the pass needs only S3..S6's seconds and fits on more boards.


def _seed_inherit_on():
    return os.environ.get("PCBR_G_SEED_INHERIT", "1").strip() != "0" and not _s1d_on()


def _seed_need_s(ctx):
    st = ctx.get("stages") or {}
    ks = ("S3", "S3r", "S5", "S6") if _seed_inherit_on() else ("S1p", "S1d", "S1e", "S3", "S3r", "S5", "S6")
    return G_SEED_SAFETY * sum(float((st.get(k) or {}).get("s") or 0.0) for k in ks)


def _inherit_pre_s3(ctx, cdir):
    """G_SEED: the baseline's S1p and S1e stages into a seeded candidate dir, so run_board resumes them (its inputs are
    copies with the same size and mtime, so the signatures match) and the candidate starts at S3. S1p: its output files
    (s1_chain.outputs). S1e: the whole stage dir; escfirst.json names its files by absolute path, so the baseline's
    work dir there becomes the candidate's. stages.json gets each record at 0 s, inherited 'base'.
    -> the inherited stage names (only stages whose record is ok)."""
    import s1_chain
    import s1_escape
    wd = ctx["wd"]
    st_path = os.path.join(cdir, "stages.json")
    with open(st_path, encoding="utf-8") as f:
        st = json.load(f)
    got = []
    e1 = (ctx.get("stages") or {}).get("S1p")
    if e1 and e1.get("ok") and all(os.path.exists(o) for o in s1_chain.outputs(wd)):
        for o in s1_chain.outputs(wd):
            shutil.copy2(o, os.path.join(cdir, os.path.basename(o)))
        st["S1p"] = dict(e1, s=0.0, inherited="base")
        got.append("S1p")
    ee = (ctx.get("stages") or {}).get("S1e")
    sd = os.path.join(wd, s1_escape.STAGE_DIR)
    if ee and ee.get("ok") and os.path.isfile(os.path.join(sd, "escfirst.json")):
        cd = os.path.join(cdir, s1_escape.STAGE_DIR)
        shutil.copytree(sd, cd)
        pj = os.path.join(cd, "escfirst.json")
        with open(pj, encoding="utf-8") as f:
            txt = f.read()
        with open(pj, "w", encoding="utf-8") as f:
            f.write(txt.replace(wd.rstrip(os.sep) + os.sep, cdir.rstrip(os.sep) + os.sep))
        st["S1e"] = dict(ee, s=0.0, inherited="base")
        got.append("S1e")
    with open(st_path, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    return got


def _seed_trigger(row, ctx):
    if ctx.get("tier") != "hard":
        return False, "G_SEED: hard tier only (%s)" % ctx.get("tier")
    if not row.get("unconnected"):
        return False, "G_SEED: U = 0"
    el = time.time() - (_BOARD_T0["t"] or time.time())
    need = _seed_need_s(ctx)
    room = HT_TIMEOUT - G_SEED_MARGIN_S - el
    why = "G_SEED: elapsed %.0f s, the pass needs %.0f s (%.1f x the baseline's %s..S6), room %.0f s" % (
        el, need, G_SEED_SAFETY, "S3" if _seed_inherit_on() else "S1p", room)
    return need <= room, why


def _seed_plan_k(k):
    """G_SEED (k = 1), G_SEED2, G_SEED3: the seed PCBR_SEED0 + k. Each later one is its own generator with the same
    room rule (its trigger sees the wall the earlier candidates took), so a small board can take two or three."""
    def plan(row, ctx):
        s = int((os.environ.get("PCBR_SEED0") or "1").strip() or 1)
        return {"env": {"PCBR_SEED0": str(s + k), "PCBR_CAND_BOARDCLOCK": "1"}, "inherit_pre": _seed_inherit_on()}
    return plan


_seed_plan = _seed_plan_k(1)
GENERATORS.append({"name": "G_SEED", "trigger": _seed_trigger, "plan": _seed_plan, "hard": True})
GENERATORS.append({"name": "G_SEED2", "trigger": _seed_trigger, "plan": _seed_plan_k(2), "hard": True})
GENERATORS.append({"name": "G_SEED3", "trigger": _seed_trigger, "plan": _seed_plan_k(3), "hard": True})


def _gens_on():
    """The generators PCBR_GENERATORS turns on, in GENERATORS order (names split on ',' or ':'; box4's b4arm.ps1
    takes ',' between keys, so a list there is G_SEED:G_SEED2)."""
    want = [x.strip() for x in os.environ.get("PCBR_GENERATORS", "").replace(":", ",").split(",") if x.strip()]
    names = [g["name"] for g in GENERATORS]
    if len(set(names)) != len(names):
        raise SystemExit("GENERATORS: duplicate names %s" % names)
    unknown = [x for x in want if x not in names]
    if unknown:
        raise SystemExit("PCBR_GENERATORS: unknown generator(s) %s; the list is %s" % (unknown, names))
    return [g for g in GENERATORS if g["name"] in want]


class _env_set:
    """os.environ with `env` set for the duration (a candidate's switches, e.g. a seed); restored after."""

    def __init__(self, env):
        self.env, self.old = dict(env or {}), {}

    def __enter__(self):
        for k, v in self.env.items():
            self.old[k] = os.environ.get(k)
            os.environ[k] = str(v)

    def __exit__(self, *a):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _seed_candidate(ctx, cdir, board=None):
    """A fresh candidate work dir: S0's router files (the generator's board file as board.pcbr) and stages.json with
    S0 / S0j / S0h as the baseline ran them, at 0 s (the candidate's clock starts at S3)."""
    wd = ctx["wd"]
    if os.path.isdir(cdir):
        shutil.rmtree(cdir)
    os.makedirs(cdir)
    shutil.copy2(board or os.path.join(wd, "board.pcbr"), os.path.join(cdir, "board.pcbr"))
    names = ["bare.kicad_pcb", "s0_stats.json", "bare_stats.json"]
    if HUMAN_REF:   # measurement mode: S0 left the judge files in the work dir
        names += ["human.routes", "human_stats.json", "human_trim.routes"]
    for n in names:
        if os.path.exists(os.path.join(wd, n)):
            shutil.copy2(os.path.join(wd, n), os.path.join(cdir, n))
    st = {k: dict(v, s=0.0) for k, v in ctx["stages"].items() if k in ("S0", "S0j", "S0h")}
    with open(os.path.join(cdir, "stages.json"), "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)


def _restore_base(wd):
    """Undo an earlier install (a resumed run): the baseline candidate's sign-off files back into wd."""
    base = os.path.join(wd, "cand", "base")
    if not os.path.isdir(base):
        return
    for n in SIGNOFF_FILES:
        q = os.path.join(wd, n)
        if os.path.isdir(q):
            shutil.rmtree(q)
        elif os.path.exists(q):
            os.remove(q)
        if os.path.exists(os.path.join(base, n)):
            shutil.move(os.path.join(base, n), q)
    for n in ("kept.routes", "kept_board.pcbr"):
        if os.path.exists(os.path.join(wd, n)):
            os.remove(os.path.join(wd, n))
    shutil.rmtree(base)


def _install_kept(wd, cdir):
    """The kept generator candidate's sign-off files into wd (where bench judges out.kicad_pcb); the baseline's go to
    <wd>\\cand\\base. wd's stage files (detail.routes, opt.routes, ...) stay the baseline's; the kept routes are
    kept.routes (and kept_board.pcbr when the candidate's board differs)."""
    base = os.path.join(wd, "cand", "base")
    os.makedirs(base)
    for n in SIGNOFF_FILES:
        if os.path.exists(os.path.join(wd, n)):
            shutil.move(os.path.join(wd, n), os.path.join(base, n))
        s = os.path.join(cdir, n)
        if os.path.isdir(s):
            shutil.copytree(s, os.path.join(wd, n))
        elif os.path.exists(s):
            shutil.copy2(s, os.path.join(wd, n))
    shutil.copy2(os.path.join(cdir, "opt.routes"), os.path.join(wd, "kept.routes"))
    with open(os.path.join(cdir, "board.pcbr"), "rb") as f1, open(os.path.join(wd, "board.pcbr"), "rb") as f2:
        if f1.read() != f2.read():
            shutil.copy2(os.path.join(cdir, "board.pcbr"), os.path.join(wd, "kept_board.pcbr"))


def _drop_kicad(cdir):
    """A candidate that is not kept: its KiCad copies go (row.json, stages, routes and logs stay for the ledger)."""
    for n in os.listdir(cdir):
        q = os.path.join(cdir, n)
        if n.endswith((".kicad_pcb", ".kicad_pro", ".kicad_prl", ".kicad_dru")) or n in ("drc", "s6_best"):
            shutil.rmtree(q, ignore_errors=True) if os.path.isdir(q) else os.remove(q)


def ledger(row, ctx, log):
    """The board's candidates in generator order (the baseline candidate first) and the kept one by score.py's F.
    Returns the kept candidate's row with the ledger fields: cands (each candidate's own numbers, key, anchor), kept
    (index), kept_gen, anchor (the baseline candidate's record), f (F's constants), gens (each generator on: fired and
    why), gen_list (GENERATORS' names). With generators that ran, time_s is the board's total (baseline + candidates)
    and C5 / all4_pipeline follow it, as in repair_loop."""
    import score
    wd = ctx["wd"]
    _restore_base(wd)
    L = score.Ledger()
    ctx["ledger"] = L   # the candidates so far, for triggers that read them (G_L25's T_wl); read only
    base_ok = not ctx["bad"] and row.get("unconnected") is not None and not row.get("error")
    L.add("base", score.own(row) if base_ok else None, dir=".", time_s=row.get("time_s"), t_det_s=row.get("t_det_s"))
    gens, t_cands = [], 0.0
    rows = {"base": row}
    ctx["dirs"] = {"base": wd}
    medium = ctx.get("tier") == "medium"
    med_lims = None
    if medium and base_ok:
        # MERGED 2.10: one extra full run, the first generator in list order whose trigger fires, when the baseline's
        # deterministic clock is <= 300 s; R = 600 - t_det - 30; S3 min(247, R - 96) work-s; S5 96 s; one sign-off
        t = row.get("t_det_s") or 0.0
        R = MED_TOTAL - t - MED_MARGIN
        if t > MED_FIRE_DET:
            med_lims = "medium: t_det %.0f s > %.0f s" % (t, MED_FIRE_DET)
        elif R - MED_S5 < MED_MIN:
            med_lims = "medium: R - 96 = %.0f s < %.0f s" % (R - MED_S5, MED_MIN)
        else:
            med_lims = {"S3": min(MED_S3_MAX, R - MED_S5) / 0.75, "S5": MED_S5 / 0.8}   # S3 runs at 0.75 x, S5 at 0.8 x
    for g in (_gens_on() if base_ok else []):
        ctx["kept_dir"] = os.path.join(wd, L.cands[L.kept]["dir"])
        rec = {"gen": g["name"], "fired": False}
        gens.append(rec)
        stored = g.get("run") is not None   # a generator on the baseline's stored copper (G_S5R, G_VIA, G_OPEN)
        inherit = bool(g.get("from_s3"))    # S5 + S6 from the baseline's S3 routes (G_R25, G_R100)
        if medium and not (stored or inherit) and not isinstance(med_lims, dict):
            rec["why"] = med_lims or "medium: the extra run is taken"
            continue
        fires, why = g["trigger"](row if (stored or inherit) else rows[L.cands[L.kept]["gen"]], ctx)
        rec["why"] = why
        if not fires:
            continue
        cdir = os.path.join(wd, "cand", g["name"])
        spent = sum(c.get("t_det_s") or 0.0 for c in L.cands)
        if stored:
            # the board's candidates so far as they ran plus this one at its bound, on the deterministic clock
            nxt, cap = g["bound"](row, ctx), STORED_CAP_DET[ctx["tier"]]
            if spent + nxt > cap:
                rec["why"] = why + "; skipped: board cap (%.0f + %.0f > %.0f det-s)" % (spent, nxt, cap)
                continue
            rec["fired"] = True
            _seed_candidate(ctx, cdir)
            t0 = time.time()
            try:
                rg = g["run"](row, ctx, cdir)
            except Exception as e:  # noqa: BLE001  (the candidate is recorded as invalid, the board keeps its result)
                rg = {"error": "candidate %s crashed: %r" % (g["name"], e)}
            rec.update(bound_det_s=round(nxt, 1))
        else:
            plan = g["plan"](row, ctx)
            lims = dict(ctx["limits"] or {})
            lims.update(plan.get("limits") or {})
            if inherit:
                nxt, cap = g["bound"](row, ctx), STORED_CAP_DET[ctx["tier"]]
                if spent + nxt > cap:
                    rec["why"] = why + "; skipped: board cap (%.0f + %.0f > %.0f det-s)" % (spent, nxt, cap)
                    continue
                rec.update(bound_det_s=round(nxt, 1))
            elif g.get("hard"):
                pass   # G_SEED: its trigger's wall-room rule is the board cap
            elif medium:
                lims.update(med_lims)
            else:
                # MERGED 2.8: board cap, small tier, on the deterministic clock: the candidates so far as they ran,
                # the next one at its bound (S3 twice at its limit, the zero-via rerun, plus the board budget for S5 / S6)
                k3 = WORK_PER_REF_S["small"]["S3"]
                nxt = 2 * (lims.get("S3", LIMITS["S3"]) * 0.75) / k3 + BOARD_BUDGET["small"]
                if spent + nxt > BOARD_CAP_DET["small"]:
                    rec["why"] = why + "; skipped: board cap (%.0f + %.0f > %.0f det-s)" % (spent, nxt, BOARD_CAP_DET["small"])
                    continue
            rec["fired"] = True
            _seed_candidate(ctx, cdir, plan.get("board"))
            if plan.get("inherit_pre"):
                rec["inherited"] = _inherit_pre_s3(ctx, cdir)
            t3 = _inherit_s3(ctx, cdir) if inherit else None
            t0 = time.time()
            with _env_set(plan.get("env")):
                try:
                    rg = run_board(ctx["orig"], cdir, ctx["board_id"], ctx["pcbr"], ctx["threads"], None, False,
                                   None, None, lims, ctx["ingest"], judge_dir=ctx["jd"],
                                   candidate=g["name"], repair=inherit or not medium)
                except Exception as e:  # noqa: BLE001  (the candidate is recorded as invalid, the board keeps its result)
                    rg = {"error": "candidate %s crashed: %r" % (g["name"], e)}
            if t3 is not None and rg.get("t_det_s") is not None:
                # its own clock: the inherited S3 stays the baseline's (it set the S5 limit and the repair budget)
                rg["t_det_inherited_s3"] = t3
                rg["t_det_s"] = round(rg["t_det_s"] - t3, 2)
            rec.update(limits=lims, env=plan.get("env"), board=plan.get("board") and os.path.basename(plan["board"]))
        ok = rg.get("unconnected") is not None and not rg.get("error")
        tg = float(rg.get("time_s") or (time.time() - t0))
        t_cands += tg
        rows[g["name"]] = rg
        ctx["dirs"][g["name"]] = cdir
        rec.update(time_s=round(tg, 2), t_det_s=rg.get("t_det_s"))
        L.add(g["name"], score.own(rg) if ok else None, dir=os.path.join("cand", g["name"]), time_s=round(tg, 2),
              t_det_s=rg.get("t_det_s"), error=rg.get("error"),
              backstop=[s for s in ("S3", "S5") if rg.get(s.lower() + "_backstop")])
        if medium and not (stored or inherit):
            med_lims = None   # one extra run per medium board
    k = L.kept
    out = row
    if k not in (None, 0):
        cdir = os.path.join(wd, L.cands[k]["dir"])
        out = dict(rows[L.cands[k]["gen"]])   # the candidate's row as its run_board wrote it to <cdir>\row.json
        _install_kept(wd, cdir)
        out["board"] = os.path.join(wd, "out.kicad_pcb")
        out["kept_dir"] = L.cands[k]["dir"]
        for key in ("id", "orig", "human_ref", "arm", "arm_lambda_mm", "pin_check"):   # the run's, not the generator's
            if key in row:
                out[key] = row[key]
            else:
                out.pop(key, None)
    for i, c in enumerate(L.cands):
        if i != k and c.get("dir") not in (None, "."):
            _drop_kicad(os.path.join(wd, c["dir"]))
    out.update(L.record())
    # REVIEW_BACKSTOP.md step 2: a wall backstop in any candidate's run flags the board (its kept result may depend on
    # the machine through the comparison)
    for key in ("s3_backstop", "s5_backstop"):
        out[key] = 1 if any((r or {}).get(key) for r in rows.values()) else 0
    out["gens"] = gens
    out["gen_list"] = [g["name"] for g in GENERATORS]
    if gens:   # generators on: the board's size tier (gen_readout's coverage per tier) and the lower-bound rule
        out["gen_tier"] = ctx.get("tier")
        out["lb_pth"] = _lb_pth()
    if any(r["fired"] for r in gens):
        out["time_s_base"] = row.get("time_s")
        out["time_s_cands"] = round(t_cands, 2)
        out["time_s"] = round((row.get("time_s") or 0.0) + t_cands, 2)
        if out.get("c1_complete") is not None:
            out["c5_time"] = out["time_s"] <= 3600
            out["c5_m1"] = out["time_s"] <= 60
            out["all4_pipeline"] = bool(out["c1_complete"] and out.get("c2_drc_clean_pipeline") and out.get("c3_vias_wl")
                                        and out["c5_time"])
    log.append({"ledger": {"cands": len(L.cands), "kept": k, "gens": gens}})
    return out


def run_board(orig, wd, board_id=None, pcbr=None, threads=4, from_stage=None, force=False,
              ref_cache=None, ref_from=None, limits=None, ingest=None, judge_dir=None, candidate=None, repair=True):
    """One board: S0 .. S6 (the baseline candidate), then the generators of GENERATORS that are on and fire, each a
    whole-board candidate, and score.py's F keeps one (MERGED.md 2.2, P4). `candidate` (internal): the name of the
    generator whose candidate this call routes in its own work dir (no ledger of its own; `judge_dir` = the board's);
    `repair` False: one sign-off, no S6 repair loop (the medium tier's extra run, MERGED 2.10).
    `ref_cache`, `ref_from`: removed (JUDGE_MERGED 1.1: the reference is the pin's, or computed in <judge dir>\\ref);
    the two places stay for callers that pass arguments by position, and anything but None is refused.
    Crash-retry phase A (JUDGE_MERGED 2): every KiCad step record made while the board runs (S0, S0j, every sign-off,
    the candidates' included) is collected in one kicad_step context, whose pipeline.json log gets the helper's
    attempts; the row and pipeline.json carry them (_kicad_fields). The board's kicad_step.FAILED starts at 0; the
    helper writes <wd>\\kicad_failed.json (a record only) after a failed attempt only (design 1.9; check finding 丙-2).
    <wd>\\kicad_records.jsonl starts empty and gets every attempt's start and every step record as the board runs
    (kicad_step.RECORDS; check finding 乙-1), so the bench's row for a board process that died or was timed out carries
    what it did (kicad_step.dead_row)."""
    import kicad_step
    if ref_cache is not None or ref_from is not None:
        raise ValueError("run_board: ref_cache / ref_from are removed (JUDGE_MERGED 1.1); got %r, %r" % (ref_cache, ref_from))
    wd_ = os.path.abspath(wd)
    os.makedirs(wd_, exist_ok=True)
    if candidate is None:
        kicad_step.FAILED["s"] = 0.0
        kicad_step.FAILED["path"] = os.path.join(wd_, "kicad_failed.json")
        kicad_step.RECORDS["path"] = os.path.join(wd_, "kicad_records.jsonl")
        with open(kicad_step.RECORDS["path"], "w", encoding="utf-8"):
            pass
    log = []
    with kicad_step.context(None, log=os.path.join(wd_, "kicad_steps.jsonl"), entries=log) as steps:
        return _run_board(orig, wd, board_id, pcbr, threads, from_stage, force, limits, ingest,
                          judge_dir, candidate, repair, log, steps)


def _pin_check(jd):
    """-> (seal or None, problems): the judge dir's pin seal and every sealed file's sha256 against it (JUDGE_MERGED
    1.8; signoff.pin_check)."""
    import signoff
    return signoff.pin_check(jd)


def _pin_gate(jd):
    """-> (seal, refusal). A judge dir with the seal is pinned: a sealed file that is missing or changed is the refusal
    (1.8: the job stops; the set fails validity, 5.5). Under PCB_JENV (a scored run) a judge dir without a seal is
    refused (1.1: a scored run never computes the reference). Neither: (None, None), a run that computes its own."""
    seal, probs = _pin_check(jd)
    if seal is None:
        if os.environ.get("PCB_JENV"):
            return None, "pin: a scored run (PCB_JENV set) and no pin seal in %s (JUDGE_MERGED 1.1, 1.8)" % jd
        return None, None
    if probs:
        return seal, "pin check failed in %s: %s (JUDGE_MERGED 1.8)" % (jd, "; ".join(probs))
    return seal, None


def _run_board(orig, wd, board_id, pcbr, threads, from_stage, force, limits, ingest, judge_dir,
               candidate, repair, log, steps):
    """run_board's body; `log`: pipeline.json's log, `steps`: the board's KiCad step records as they are made"""
    import signoff
    t_start = time.time()   # S3R's room check (s3_rounds.run)
    if candidate is None:
        _BOARD_T0["t"] = t_start
    elif os.environ.get("PCBR_CAND_BOARDCLOCK") == "1" and _BOARD_T0["t"] is not None:
        t_start = _BOARD_T0["t"]   # G_SEED: the candidate's wall checks see the board's whole clock
    orig = os.path.abspath(orig)
    wd = os.path.abspath(wd)
    os.makedirs(wd, exist_ok=True)
    pcbr = os.path.abspath(pcbr or PCBR_DEFAULT)
    lim = dict(LIMITS)
    lim["S0"] = max(LIMITS["S0"], LIMITS_M["S0"])
    lim.update(limits or {})
    st_path = os.path.join(wd, "stages.json")
    stages = {}
    if os.path.exists(st_path) and not force:
        try:
            with open(st_path, encoding="utf-8") as f:
                stages = json.load(f)
        except Exception:
            stages = {}
    forced = set(STAGES) if force else set()
    # --from-stage X: X and later stages re-run; earlier ones are kept as they are when their outputs
    # exist (no signature check: a changed ingest.py must not re-run S0/S3 under a later-stage rerun)
    kept = set()
    if from_stage:
        forced |= set(STAGES[STAGES.index(from_stage):])
        kept = set(STAGES[:STAGES.index(from_stage)])
    meta = {"id": board_id, "orig": orig, "pcbr": pcbr, "stages": {}, "human_ref": HUMAN_REF}
    try:
        import codecopy
        meta["code"] = codecopy.info(HERE)
    except Exception as e:  # noqa: BLE001  (bookkeeping only)
        meta["code"] = {"error": str(e)[:200]}
    t_board = 0.0
    if candidate is None:   # a candidate's KiCad waits stay on the board's lock_wait.json (bench's timeout)
        LOCK_WAIT["s"] = 0.0
        LOCK_WAIT["path"] = os.path.join(wd, "lock_wait.json")
        with open(LOCK_WAIT["path"], "w", encoding="utf-8") as f:
            json.dump({"lock_wait_s": 0.0, "t": time.time()}, f)
    else:
        meta["candidate"] = candidate
    p = lambda name: os.path.join(wd, name)  # noqa: E731
    bad = None
    fail = None   # the failure row's `fail` (JUDGE_MERGED 2.5)
    base_steps = []   # a kept (fresh) S6 row's records from the run that made it
    # `where` of this call's records (JUDGE_MERGED 2.6): the stage, or "cand <generator>" for a candidate
    wh = (lambda stage: stage) if candidate is None else (lambda stage: "cand %s" % candidate)

    def fresh(stage, sig, outs):
        if stage in forced:
            return False
        e = stages.get(stage)
        if stage in kept:
            # kept without the signature check, but never across modes (S0 and S3 read the human's numbers only
            # with PCBR_HUMAN_REF=1; S0j and S0h are judge side)
            same_mode = stage in ("S0j", "S0h") or bool(e and str(e.get("sig") or "").endswith("|L0") != HUMAN_REF)
            if stage == "S5" and ("s5t" in str((e or {}).get("sig") or "").split("|")) != _s5t_on():
                same_mode = False   # TUNELAST: S5 is never kept across the switch, --from-stage included
            if stage == "S0" and (("ownrules" in str((e or {}).get("sig") or "").split("|"))
                                  != (os.environ.get("PCBR_S0_OWNRULES", "").strip() == "1")):
                same_mode = False   # PCBR_S0_OWNRULES: S0 is never kept across the switch, --from-stage included
            if stage == "S0" and (("vip=nofit" in str((e or {}).get("sig") or "").split("|")) != _vip_nofit_on()):
                same_mode = False   # PCBR_VIP=nofit: likewise (its VIPIN records are S0's)
            if stage == "S3" and (("rsv" in str((e or {}).get("sig") or "").split("|")) != _s3r_rsv_on()):
                same_mode = False   # RESERVE: S3 (its S3R block) is never kept across the switch, --from-stage included
            if stage == "S3" and (("rsvc" in str((e or {}).get("sig") or "").split("|")) != _s3r_rsv_credit_on()):
                same_mode = False   # RESERVE credit: the S3r record's credit_s likewise
            return bool(e and e.get("ok") and same_mode and all(os.path.exists(o) for o in outs))
        return bool(e and e.get("sig") == sig and e.get("ok") and all(os.path.exists(o) for o in outs))

    def mark(stage, sig, ok, secs, **kw):
        stages[stage] = dict(sig=sig, ok=ok, s=round(secs, 3), **kw)
        meta["stages"][stage] = stages[stage]
        with open(st_path, "w", encoding="utf-8") as f:
            json.dump(stages, f, indent=1)

    # ---- S0 ingest. Leak-free (default, A's guard ingest.py 063864e): the router side is `strip` (the human board ->
    # <wd>\input\input.kicad_pcb: no tracks, vias or fills), `one` on that input, `fill` when it leaves model.json;
    # the judge side (stage S0j below) goes to JD = ingest.judge_dir_for(wd), outside the work dir.
    # PCBR_HUMAN_REF=1: the pre-guard `one` on the human board, judge files in the work dir (JD = wd).
    ingest = os.path.abspath(ingest or INGEST)
    real_ingest = os.path.basename(ingest) == "ingest.py"
    bid = board_id or os.path.basename(wd)
    if HUMAN_REF or not real_ingest:
        jd = wd
    else:
        import ingest as ingest_mod
        jd = ingest_mod.judge_dir_for(wd)
    if judge_dir:   # a candidate: the board's judge dir
        jd = judge_dir
    pj = lambda name: os.path.join(jd, name)  # noqa: E731
    meta["judge_dir"] = jd
    # the pin (JUDGE_MERGED 1.1, 1.8): a pinned judge dir is checked against its seal before anything runs; S0j and
    # S0h then do not run (their outputs are pinned files) and the sign-off reads the pinned reference only
    seal, refusal = _pin_gate(jd)
    pin_rec = None
    if seal is not None or refusal:
        pin_rec = {"ok": not refusal, "pin_id": (seal or {}).get("pin_id"),
                   "manifest_sha256": (seal or {}).get("manifest_sha256"), "problems": [refusal] if refusal else []}
        meta["pin_check"] = pin_rec
    if refusal:
        bad = refusal
        fail = _fail("pipeline", wh("S0"), "pin_check", cause="pin")
    leakfree_s0 = real_ingest and not HUMAN_REF
    outs0 = [p("board.pcbr"), p("bare.kicad_pcb"), p("s0_stats.json") if leakfree_s0 else p("human.routes")]
    # PAIRFIRST (PCBR_S1D=1): the router-side strip takes the board's spec.kicad_dru from the key's pack as its rule file
    # (ingest.py strip --dru; section 0 = the board's own rules, RA (f)); S0's signature carries |s1d=<its sha256>
    s1d_dru = []
    if _s1d_on() and leakfree_s0:
        import s1_pairs
        meta["s1d_dru"] = s1_pairs.spec_dru(bid, orig)
        if meta["s1d_dru"].get("path"):
            s1d_dru = ["--dru", meta["s1d_dru"]["path"]]
    # PCBR_S0_OWNRULES=1 (ingest.ownrules_stage; the director's ruling 11-20): S0's signature carries |ownrules, so no S0
    # of a switch-off run is reused with it on (nor the reverse); PCBR_ARRAYS_ROBUST=1 (_arrays_sig) the same with |arrays
    sig0 = (_sig([orig, ingest, os.path.join(HERE, "oracle.py"), os.path.join(HERE, "pcbr_io.py")])
            + ("|s1d=" + meta["s1d_dru"]["sha256"][:16] if s1d_dru else "")
            + ("|ownrules" if os.environ.get("PCBR_S0_OWNRULES", "").strip() == "1" else "") + _arrays_sig() + _drcfix_sig()
            + _vip_nofit_sig() + MODE_SIG)
    # PCBR_VIP=nofit (VIP_NOFIT_RULE_20261120.md A1, section 6): the list must be computed from the rules the judge
    # checks against, so the switch needs PCBR_S0_OWNRULES=1; without it the board ends at S0
    if not bad and _vip_nofit_on() and leakfree_s0 and os.environ.get("PCBR_S0_OWNRULES", "").strip() != "1":
        bad = "PCBR_VIP=nofit needs PCBR_S0_OWNRULES=1 (VIP_NOFIT_RULE_20261120.md A1)"
        fail = _fail("pipeline", wh("S0"), "vip_nofit", cause="config")
    if bad:
        pass
    elif fresh("S0", sig0, outs0):
        t_board += stages["S0"]["s"]
    else:
        if not real_ingest:  # test stand-in: <script> <orig> <workdir>
            cmds = [[_kicad_py(), ingest, orig, wd]]
        elif HUMAN_REF:
            cmds = [[_kicad_py(), ingest, "one", orig, wd, "--id", bid]]
        else:
            for name in ("model.json", "s0_stats.json"):
                if os.path.exists(p(name)):
                    os.remove(p(name))
            inp = p(os.path.join("input", "input.kicad_pcb"))
            cmds = [[_kicad_py(), ingest, "strip", orig, p("input")] + s1d_dru,
                    [_kicad_py(), ingest, "one", inp, wd, "--id", bid] + _vip_orig_sha_args(orig)]
        tw = time.time()
        dt, rc, out, err = 0.0, 0, "", ""
        n_s0 = len(steps)
        with kicad_lock():
            waited = time.time() - tw
            for cmd in cmds:
                if real_ingest and cmd[2] == "one":   # pass 1: a failed run (any cause, M52) runs again (_run_pass1)
                    rc, out, err, dt_ = _run_pass1(cmd, lim["S0"], _drop_judge_env(_env_kicad()), log, meta, "S0",
                                                   clean=() if HUMAN_REF else (p("model.json"), p("s0_stats.json")),
                                                   aside=(p("board.pcbr.before_fill"), p("board_neck.pcbr.before_fill")),
                                                   reports=(p("human_stats.json") if HUMAN_REF else p("s0_stats.json"),),
                                                   where=wh("S0"))
                elif real_ingest and cmd[2] == "strip":
                    rc, out, err, dt_ = _run_once(cmd, lim["S0"], _drop_judge_env(_env_kicad()), log, "strip", wh("S0"),
                                                  (p(os.path.join("input", "input.kicad_pcb")),))
                else:   # the test stand-in: the whole S0 in one run
                    rc, out, err, dt_ = _run_once(cmd, lim["S0"], _drop_judge_env(_env_kicad()), log, "pass1", wh("S0"),
                                                  tuple(outs0))
                dt += dt_
                if rc != 0:
                    break
            if rc == 0 and leakfree_s0 and os.path.exists(p("model.json")):
                rc, out, err, dt_ = _run_fill(ingest, wd, lim["S0"], _drop_judge_env(_env_kicad()), log, meta, "S0",
                                              where=wh("S0"))
                dt += dt_
        ok = rc == 0 and all(os.path.exists(o) for o in outs0)
        mark("S0", sig0, ok, dt, rc=rc, lock_wait_s=round(waited, 2))
        t_board += dt
        if not ok:
            bad = "ingest failed rc=%s: %s" % (rc, (err or out or "")[-600:])
            fail = _s0_fail(steps[n_s0:], wh("S0"))
    # ---- S0j judge side (leak-free only; not counted in the board time): `ref` on the human board into JD (human.routes,
    # human_stats.json, the judge's board.pcbr for S0h), `fill` when it leaves model.json. Not in a pinned judge dir.
    if not bad and leakfree_s0 and seal is None:
        outsj = [pj("board.pcbr"), pj("human.routes"), pj("human_stats.json")]
        sigj = _sig([orig, ingest, os.path.join(HERE, "oracle.py"), os.path.join(HERE, "pcbr_io.py")])
        if not fresh("S0j", sigj, outsj):
            os.makedirs(jd, exist_ok=True)
            if os.path.exists(pj("model.json")):
                os.remove(pj("model.json"))
            dtj = 0.0
            n_s0j = len(steps)
            with kicad_lock():
                # pass 1 on the judge side: a failed run (any cause, M52) runs again (_run_pass1)
                rc, out, err, dt_ = _run_pass1([_kicad_py(), ingest, "ref", orig, jd, "--id", bid], lim["S0"], _env_kicad(),
                                               log, meta, "S0j", clean=(pj("model.json"),),
                                               aside=(pj("board.pcbr.before_fill"), pj("board_neck.pcbr.before_fill")),
                                               reports=(pj("human_stats.json"),), where=wh("S0j"))
                dtj += dt_
                if rc == 0 and os.path.exists(pj("model.json")):
                    rc, out, err, dt_ = _run_fill(ingest, jd, lim["S0"], _env_kicad(), log, meta, "S0j", where=wh("S0j"))
                    dtj += dt_
            okj = rc == 0 and all(os.path.exists(o) for o in outsj)
            mark("S0j", sigj, okj, dtj, rc=rc, judge_dir=jd)
            if not okj:
                bad = "judge side (S0j, ingest ref) failed rc=%s: %s" % (rc, (err or out or "")[-600:])
                fail = _s0_fail(steps[n_s0j:], wh("S0j"))
    board_file = p("board.pcbr")
    # stage limits by board size: multilayer boards (PW-M) and very large two-layer boards get the
    # 10-minute limits, two-layer boards the 60-second ones (M1)
    n_pads, n_layers = _count_pads(board_file) if not bad else (0, 0)
    tier = _board_tier(None if bad else board_file, n_pads, n_layers, meta)   # "hard" only with PCBR_TIER_HARD=1
    if tier == "medium":
        lim = dict(LIMITS_M)
        lim.update(limits or {})
    elif tier == "hard":   # HARDTIER: HARD_TIER's limits (S0, S0h as LIMITS_M)
        lim = dict(LIMITS_H)
        lim.update(limits or {})
    meta["tier"] = tier
    meta["pads"] = n_pads
    meta["limits"] = lim
    t_det = S0_NOM[tier]   # deterministic board clock (S5 / repair budgets), see S0_NOM

    # ---- S0h human trim (judge side: like-for-like WL; not counted in the board time), on the judge's board.pcbr.
    # Not in a pinned judge dir (human_trim.routes is a pinned file).
    if not bad and seal is None:
        sigh = _sig([pcbr, pj("board.pcbr"), pj("human.routes")])
        if not fresh("S0h", sigh, [pj("human_trim.routes")]):
            if os.path.getsize(pj("human.routes")) > 0:
                # the judge's own call (MERGED.md P1): in the judge dir, exempt from check_router_call
                # PCBR_DRCFIX never reaches the judge's call (router-side switch; S0h's signature stays as it was)
                rc, out, err, dt = _run([pcbr, "opt", pj("board.pcbr"), pj("human.routes"), pj("human_trim.routes")],
                                        lim["S0h"], dict({k: v for k, v in os.environ.items() if k != "PCBR_DRCFIX"},
                                                         OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"), log,
                                        cwd=jd)
                mark("S0h", sigh, os.path.exists(pj("human_trim.routes")), dt, rc=rc)

    # ---- S1p PLANEFIRST (PCBR_S1P=1, off by default; py\s1_chain.py, design\NEXT_DIRECTION_MERGED_FABLE.md §3.2): on a
    # hard-tier board with a zone net, the plane planner joins zone-net pads outside the arrays to their planes before S3,
    # in its own process (no PCBR_HUMAN_REF / PCBR_ESC_A17, no --judge-dir), at most s1_chain.S1P_LIMIT_S wall seconds.
    # S3's strict run and its vcap rerun then get that copper (--pre planes.routes, flag F) and PCBR_ONLY=s3.only.txt.
    # (ADAPT's adaptive runs stay as at 83cada5: they never run on the hard tier, S3_CAP_REF["hard"] = 0; LADDER C3-4.)
    # A failed or timed-out stage leaves the board as the switch-off arm; stage S1p (stages.json, the row) says why. Its
    # seconds count in the board's time (not on t_det). Off: nothing is imported, read, run or written.
    s1p_argv, s1p_env, s1p_sig = [], {}, ""
    if not bad and os.environ.get("PCBR_S1P", "").strip() == "1":
        import s1_chain
        go1, meta["s1p"] = s1_chain.triggers(board_file, n_pads, n_layers, tier)
        if go1:
            sig1 = (_sig([pcbr, board_file, s1_chain.PLANNER, os.path.join(HERE, "s1_chain.py")]) + "|s1p" + _drcfix_sig()
                    + _holeko_sig() + MODE_SIG
                    # plan_planes.py's 12-07 switches (PCBR_S1P_VIAMIN=1, PCBR_S1P_ARRCAP=s3): '' when off
                    + ("|s1pvm" if os.environ.get("PCBR_S1P_VIAMIN", "").strip() == "1" else "")
                    # PCBR_S1P_WALLAWARE=<rounds> (12-07, plan_planes.py wall_dead / wall_bans): '' when off; its tuning
                    # keys join the signature with it
                    + (("|s1pwa" + os.environ.get("PCBR_S1P_WALLAWARE", "").strip()
                        + "".join("|%s=%s" % (k, os.environ[k].strip()) for k in sorted(os.environ)
                                  if k.startswith("PCBR_S1P_WA_") and os.environ[k].strip()))
                       if (os.environ.get("PCBR_S1P_WALLAWARE", "").strip() or "0") != "0" else "")
                    + {"s3": "|arrcap", "s3c": "|arrcap_c", "s3x": "|arrcap_x"}.get(
                        os.environ.get("PCBR_S1P_ARRCAP", "").strip(), ""))
            if fresh("S1p", sig1, s1_chain.outputs(wd)):
                t_board += stages["S1p"]["s"]
            else:
                rec1 = s1_chain.run_stage(wd, board_file, pcbr, _env_rust(),
                                          lambda c, t, e: _run_router(c, t, e, log, wd))
                mark("S1p", sig1, rec1.pop("ok"), rec1.pop("s"), **rec1)
                t_board += stages["S1p"]["s"]
            if stages["S1p"].get("ok"):
                s1p_argv, s1p_env = s1_chain.s3_args(wd)
                s1p_sig = "|s1p=" + _sig(s1_chain.outputs(wd))

    # ---- S1d PAIRFIRST (PCBR_S1D=1, off by default; py\s1_pairs.py, design\NEXT_RUNGS_PAIRS_TUNE_FABLE.md §3, the director's
    # rulings 11-18 14:3x / 14:4x): on a hard-tier board whose spec file (PCBR_C4SPEC_DIR) names a pair, the unchanged pair
    # router (`pcbr pair`, PCBR_PAIR_ESC=ball, no PCBR_HUMAN_REF) lays every rule-carrying pair on S1p's plane copper, before
    # the escapes and S3. Only pairs clean, complete (open 0) and check-clean are kept, as fixed copper: they join the pre
    # file and leave the ONLY list, and S1e's planner gets a board copy without their balls and with their copper as
    # keep-outs. S1d's pre file takes the place of S1p's in s1p_argv, which S1e and every pcbr detail run read as before;
    # s1p_env stays S1p's, so S1e gets arm A's ONLY list and planes.json, and S1d's ONLY edit goes on S3's list after S1e
    # (the block after S1e's; the director's ruling 11-18 19:4x (o1)); s1p_sig gets |s1d=... Stage S1d says why it did not
    # run, or what it did; its seconds count in the board's time (not on t_det). A path under a constraints or judge folder
    # ends the board (RA (c)). Off: nothing is imported, read, run or written.
    s1d_planner, s1d_ran, s1d_kept = None, False, False
    if not bad and _s1d_on():
        import s1_pairs
        s1d_ran = True   # this call's S1d record (the row reads this, never a stages.json record of an earlier run)
        god, recd = s1_pairs.triggers(tier, bid, orig)
        meta["s1d"] = recd
        if god:
            sigd = (_sig([pcbr, board_file, os.path.join(HERE, "s1_pairs.py"), recd["spec"]]) + "|s1d=" + s1_pairs.HANDOVER_MODE
                    + s1_pairs.pair_env_token(_env_rust()) + s1p_sig + _drcfix_sig() + _holeko_sig() + MODE_SIG)
            if fresh("S1d", sigd, s1_pairs.outputs(wd)):
                t_board += stages["S1d"]["s"]
            else:
                recd = s1_pairs.run_stage(wd, board_file, pcbr, _env_rust(), lambda c, t, e: _run_router(c, t, e, log, wd),
                                          recd, pre=s1p_argv[1] if s1p_argv else None, only=s1p_env.get("PCBR_ONLY"))
                mark("S1d", sigd, recd.pop("ok"), recd.pop("s"), **recd)
                t_board += stages["S1d"]["s"]
            if stages["S1d"].get("ok") and stages["S1d"].get("kept"):
                s1p_argv, s1p_env, s1d_planner = s1_pairs.s3_args(wd, s1p_argv, s1p_env)
                s1p_sig += "|s1d=" + _sig(s1_pairs.outputs(wd))
                s1d_kept = True
        else:
            mark("S1d", "", False, 0.0, ran=False, **recd)
        if (stages.get("S1d") or {}).get("refused"):
            bad = "S1d refused: %s" % stages["S1d"].get("why")

    # ---- S1e ESCFIRST (PCBR_S1E=1, off by default; py\s1_escape.py, design\NEXT_DIRECTION_MERGED_FABLE.md §3.3, rulings
    # R9 and the director's of 11-18 13:3x): on a hard-tier board with an array: REGION, each array is escaped before S3 by
    # the escape planner (its own process, no PCBR_HUMAN_REF / PCBR_ESC_A17, never its judge step), realised with
    # `pcbr escape --pre <copper so far>` and checked; an array with sigma 0 and a clean check is kept (time decides
    # nothing; STAGE_LIMIT_S is a backstop, a cut is marked). Kept escapes join S3's --pre file; S3 reads a copy of its
    # board with a pad at each kept slot (s1_escape.copy_for) and the merged ONLY list; restore_source sets the strict
    # and the vcap run's output SOURCE back to the real board; the vcap rerun's copy is made from board_v.pcbr (ADAPT's
    # adaptive runs are untouched: never on the hard tier, as above). S5, S6 and the sign-off
    # run on the real board. Nothing kept or a failed stage: S3 as without the switch. Off: nothing imported or run.
    s3_argv, s3_env, s1e_copy, s1e_sig, s1e_ran = s1p_argv, s1p_env, False, "", False
    if not bad and os.environ.get("PCBR_S1E", "").strip() == "1":
        import s1_escape
        # rung H, PCBR_S1E_UNITS=planner (H_SYNTH_20261120.md row 5; H_DIRECTION_B_FABLE.md §3.5): the stage's units are
        # the escape planner's own array list (`plan_escape.py arrays`), so an array without an S0 region (H10: S0 writes
        # them only on a board with neck rows) gets the stage too; the stage then runs on every hard-tier board
        s1e_units = s1_escape.units_config(os.environ)
        goe, meta["s1e"] = s1_escape.triggers(board_file, tier, **({"units_mode": s1e_units} if s1e_units else {}))
        if goe:
            s1e_ran = True   # this call's S1e (the row reads this, never a stages.json record of an earlier run)
            # rung G switch 3 (PCBR_S1E_SERVED=1): arrays that failed only on their signal escapes hand over their
            # served power balls (s1_escape._served_try); S3 gets the pre file when an array was kept or served only
            s1e_served = os.environ.get("PCBR_S1E_SERVED", "").strip() == "1"
            # rung H switch 1 (PCBR_S1E_SEE=1, H_SYNTH_20261120.md row 1): the escape planner plans and realises on the
            # copper so far (--pre) and reuses standing own-net plane vias (PREVIA); the stage takes the planner's kept
            # round as the array's one realisation and runs only its union check (s1_escape._one_array see=True)
            s1e_see = os.environ.get("PCBR_S1E_SEE", "").strip() == "1"
            # rung H switch 2 (PCBR_S1E_BALL=1, H_SYNTH_20261120.md row 2): σ is no reason to drop an array; an array not
            # kept for σ alone hands over its realised signal escapes, failed balls stay S3 pins (s1_escape._ball_try);
            # S3 gets the pre file also when an array was handed over that way (ball_arrays)
            s1e_ball = os.environ.get("PCBR_S1E_BALL", "").strip() == "1"
            # rung H, PCBR_S3_PLANETGT=1 (P9): the hand-over drops no served ball from ONLY (S3 joins them to the plane)
            s1e_pt = _planetgt()
            # rung H, PCBR_S1E_DEST=1 (design\H_DEST_DESIGN_20261121.md, Part C): the planner writes DZONE / DSIDE, the
            # realiser extends each escape to a zone end and prefers the facing arc; the stage alone sets PCBR_ESC_DEST
            # (mask PCBR_S1E_DEST_PARTS) and the tuning keys in its children (s1_escape.dest_config / dest_sig); S3's
            # signature follows through s1e_sig (the hash of the stage's outputs)
            s1e_dest = s1_escape.dest_config(os.environ)
            # rung H, PCBR_S1E_KEEPLAST=1 (design\H_KEEPLAST_DESIGN_20261121.md): a cut array hands its last finished
            # round to the keep rule (the planner seals each round, the stage keeps 20 s for its checks); on only with
            # SEE and no PAIRFIRST planner board, else inert (meta["s1e"]["keeplast"], no token)
            s1e_kl = os.environ.get("PCBR_S1E_KEEPLAST", "").strip() == "1" and s1e_see and s1d_planner is None
            if os.environ.get("PCBR_S1E_KEEPLAST", "").strip() == "1" and not s1e_kl:
                meta["s1e"]["keeplast"] = "inert"
            # rung H ARRAYS_ROBUST order (PCBR_ARRAYS_ROBUST=1; UROB ladder 11-21, H16 / H17 U1 time-cut): the arrays the
            # rule as before also finds run first, in their order as before, the robust-only ones after them, and the
            # stage limit is s1_escape.ROBUST_STAGE_LIMIT_S when one of them runs (s1_escape.robust_order); S1e's
            # signature gets |rorder after |arrays, and so does s1e_sig (S3's, and through S3's outputs every later
            # stage's), so no work dir is resumed across the order fix. Off: run_stage gets no robust, signatures as before.
            s1e_robust = _arrays_robust_on()
            # PCBR_S1E_OWNPWR=1 (12-07): an array not kept runs again without S1p's zone-net copper in its pad box and
            # stands when it hands over more (s1_escape OWN_ENV's note); S1e's and S3's signatures get |own
            s1e_own = s1_escape.own_config(os.environ)
            sige = (_sig([pcbr, board_file, s1_escape.PLANNER, os.path.join(HERE, "s1_escape.py")]) + "|s1e"
                    + (s1_escape.OWN_SIG if s1e_own else "")
                    + ("|served" if s1e_served else "") + ("|see" if s1e_see else "") + ("|ball" if s1e_ball else "")
                    + ("|s3pt" if s1e_pt else "") + s1_escape.dest_sig(s1e_dest) + s1_escape.units_sig(s1e_units)
                    + _arrays_sig() + s1_escape.robust_sig(s1e_robust) + ("|keeplast" if s1e_kl else "")
                    + _drcfix_sig() + _holeko_sig() + s1p_sig + MODE_SIG)
            if fresh("S1e", sige, s1_escape.outputs(wd)):
                t_board += stages["S1e"]["s"]
            else:
                rece = s1_escape.run_stage(wd, board_file, pcbr, _env_rust(), pre=s1p_argv[1] if s1p_argv else None,
                                           only=s1p_env.get("PCBR_ONLY"), planner_board=s1d_planner,
                                           **({"keep_served": True} if s1e_served else {}),
                                           **({"see": True} if s1e_see else {}),
                                           **({"ball": True} if s1e_ball else {}),
                                           **({"planetgt": True} if s1e_pt else {}),
                                           **({"dest": s1e_dest} if s1e_dest else {}),
                                           **({"keeplast": True} if s1e_kl else {}),
                                           **({"units_mode": s1e_units} if s1e_units else {}),
                                           **({"robust": True} if s1e_robust else {}),
                                           **({"own": True} if s1e_own else {}))
                mark("S1e", sige, rece.pop("ok"), rece.pop("s"), **rece)
                t_board += stages["S1e"]["s"]
            if stages["S1e"].get("ok") and (stages["S1e"].get("kept") or stages["S1e"].get("served_only")
                                            or stages["S1e"].get("ball_arrays")):
                s3_argv, s3_env, s1e_copy = s1_escape.s3_args(wd, s1p_argv, s1p_env)
                s1e_sig = "|s1e=" + _sig(s1_escape.outputs(wd))
            # ARRAYS_ROBUST order: S3's signature (and so every later one) gets |rorder too, a hand-over or none, so no
            # S3 of a work dir from before the order fix is resumed (off: '')
            s1e_sig += s1_escape.robust_sig(s1e_robust) + (s1_escape.OWN_SIG if s1e_own else "")

    # ---- S1d's ONLY edit after S1e (PAIRFIRST, PCBR_S1D=1; the director's ruling 11-18 19:4x (o1)): S1e got arm A's list
    # (S1p's, or none) and planes.json; S1d's edit (its kept nets out, its anchored lines in) goes on the list S3 gets
    # now, S1e's edits first (s1_pairs.s3_only); the file's content hash joins S3's signature; the S1d record gets the
    # file, its base and the nets both stages edited (edit_overlap, reported). Off, or nothing kept: not reached.
    if s1d_kept and not bad:
        s3_env, s1d_only = s1_pairs.s3_only(wd, board_file, s3_env, s1p_env)
        s1e_sig += "|s1d3=" + s1d_only["sha256"][:16]
        e_ = stages["S1d"]
        mark("S1d", e_["sig"], e_["ok"], e_["s"], **dict({k: v for k, v in e_.items() if k not in ("sig", "ok", "s")},
                                                          s3_only=s1d_only, edit_overlap=s1d_only["edit_overlap"]))

    s1e_errs = []

    def _s3_board(real):
        """S1e: the copy S3 reads for the real board file `real` (else `real`)."""
        if not s1e_copy:
            return real
        try:
            return s1_escape.copy_for(wd, real)
        except Exception as e:  # noqa: BLE001  (s1_escape.SourceError: the slot set does not fit this board file)
            s1e_errs.append("S1e: no S3 copy of %s: %r" % (os.path.basename(real), e))
            return real

    def _s3_source(out, b3, real):
        """S1e: an S3 output written on a copy gets the real board's hash (restore_source, the one source hash)."""
        if not s1e_copy or b3 == real or not os.path.exists(out):
            return
        try:
            r_ = s1_escape.restore_source(out, b3, real)
            meta.setdefault("s1e_restore", []).append(dict(r_, routes=os.path.basename(out), board=os.path.basename(real)))
        except Exception as e:  # noqa: BLE001  (s1_escape.SourceError: the routes are not valid on the real board)
            s1e_errs.append("S1e: %s not restored to %s: %r" % (os.path.basename(out), os.path.basename(real), e))

    # ---- S3 detail (+ one re-run with vias allowed on nets left open on a zero-via board)
    # rung H (PCBR_S3R_GIVEBACK=1, with PCBR_S3R=1 only; py\s3_rounds.py giveback_round): one more S3R round after k = 2,
    # 3 that gives BALL arrays' escapes back to S3 (their balls as pins, their copper out of the round's --pre file).
    # sig3 and so the S3r signature (sig3 + |r) get |gb, so a work dir is never resumed across the switch (the rounds run
    # only inside S3's not-fresh branch). Off: s3_rounds.run gets no giveback argument, sig3 as before.
    s3r_gb = (os.environ.get("PCBR_S3R", "").strip() == "1" and os.environ.get("PCBR_S3R_GIVEBACK", "").strip() == "1")
    # UNWALL (PCBR_S3R_UNWALL=1, with PCBR_S3R=1 only; 12-07; py\s3_rounds.py uw_plan / unwall_rounds): after GIVEBACK, one
    # S3R round per footprint group that gives back the S1e escapes of other signal nets within UW_NEAR of a walled net's
    # dead pin group (round 1's wall log), the walled nets and those neighbours routed together; a round is kept only when
    # its candidates' open connections fall (GIVEBACK's verdict). EFRMD 12-07: 79% of S3's final OPEN nets are walled,
    # 1,754 of 1,983 dead groups have fixed copper within 0.6 mm (S1e 1,224, S1p 1,136). sig3 gets |uw. Off: as before.
    s3r_uw = (os.environ.get("PCBR_S3R", "").strip() == "1" and os.environ.get("PCBR_S3R_UNWALL", "").strip() == "1")
    # RESERVE (PCBR_S3R_RESERVE=1, with PCBR_S3R=1 only; py\s3_rounds.py reserve_round, py\s3_reserve.py,
    # py\s3_rsv_guard.py): one more S3R entry after the rounds and before GIVEBACK that opens the board's first reserve
    # plane (layer rule of 11-14, trigger 3 at the end of the rounds) to the signal nets still open, inside the rule's
    # regions, cap and a pour guard; accepted, detail.routes carries its LOPEN lines and every later stage reads the board
    # file as before. sig3 (and so S3r's) gets |rsv. Off: s3_rounds.run gets no reserve argument, sig3 as before.
    s3r_rsv = _s3r_rsv_on()
    # RESERVE credit (PCBR_S3R_RSV_CREDIT=1 with RESERVE on; RSV_CREDIT): S6's wall end moves by min(RESERVE's seconds,
    # 300) when its round ran; the S3r record's reserve.credit_s and the row's rsv_credit_s. sig3 gets |rsvc after |rsv.
    # Off: nothing below changes.
    s3r_rsvc = _s3r_rsv_credit_on()
    RSV_CREDIT["s"] = 0.0
    # PCBR_S3R_UNTIL=1 (with PCBR_S3R=1, hard tier; design\H_S3RUNTIL_DESIGN_20261121.md): A rounds until no gain (k <= 8,
    # GIVEBACK last), B round 1's PCBR_NEGFRAC=0.7, C PCBR_S3_SFSWEEP=1 on every S3 call (s3_env: round 1, the rounds and
    # GIVEBACK inherit it). sig3 gets _until_sig. Off: None, nothing below changes.
    s3r_until = _s3r_until(tier)
    if not bad:
        sig3 = (_sig([pcbr, board_file]) + ("|adapt" if S3_ADAPT and S3_CAP_REF.get(tier) else "") + ("|hard" if tier == "hard" else "")
                + s1p_sig + s1e_sig + ("|s3wall" if os.environ.get("PCBR_S3_WALL", "").strip() == "1" else "")
                + ("|s3zp" if os.environ.get("PCBR_S3_ZPARTIAL", "").strip() == "1" else "") + _pt_sig() + _latekeep_sig() + _zpocket_sig()
                + _ef_sig()
                + ("|s3r" if os.environ.get("PCBR_S3R", "").strip() == "1" else "") + ("|gb" if s3r_gb else "")
                + ("|uw" if s3r_uw else "")
                # PCBR_S3R_SPN / PCBR_S3R_TL (12-08, s3_rounds round_tl): sig3 gets |spn<x> / |stl<x> when set
                + "".join("|%s%s" % (t_, os.environ[k_].strip()) for k_, t_ in (("PCBR_S3R_SPN", "spn"), ("PCBR_S3R_TL", "stl"))
                          if os.environ.get("PCBR_S3R", "").strip() == "1" and os.environ.get(k_, "").strip())
                # RIPNEAR (PCBR_S3R_RIPNEAR=<rounds>, with PCBR_S3R=1; 12-08; py\s3_rounds.py ripnear_rounds): the last S3r
                # entry, open nets routed again with the S3 copper of their neighbours ripped; sig3 gets |rn<rounds>
                + (("|rn%d" % _rn_k() + "".join(":%s=%s" % (k_[10:].lower(), os.environ[k_].strip())
                                                 for k_ in sorted(os.environ) if k_.startswith("PCBR_S3R_RN_")))
                   if os.environ.get("PCBR_S3R", "").strip() == "1" and _rn_k() else "")
                # VIAMIN (PCBR_S3_VIAMIN=1, 12-07; rs check.rs viamin_env / via_pad_r): every NEW via of S3 and the
                # later router stages inside a BGA region with a VIAMIN record takes the board's own minimum padstack,
                # as S1e's escapes do (EFRMD: S3's 0.6 mm class via fits no 0.8 mm-pitch interstice, so a ball S1e
                # could not escape is walled for good). Off: as before.
                + ("|vmin" if os.environ.get("PCBR_S3_VIAMIN", "").strip() == "1" else "")
                + ("|rsv" if s3r_rsv else "") + ("|rsvc" if s3r_rsvc else "")
                + ("|rsvk" if s3r_rsv and os.environ.get("PCBR_S3R_RSV_KEEP", "").strip() == "1" else "")
                + ("|rsvf" if s3r_rsv and os.environ.get("PCBR_S3R_RSV_KEEP", "").strip() == "1"
                   and os.environ.get("PCBR_S3R_RSV_FALLBACK", "").strip() == "1" else "")
                + (("|rsvp" + os.environ.get("PCBR_S3R_RSV_PLANES", "").strip())
                   if s3r_rsv and os.environ.get("PCBR_S3R_RSV_PLANES", "").strip() not in ("", "1") else "")
                + ("|room%g" % S3_ROOM_END_S + ("f%g" % S3_ROOM_FILL if S3_ROOM_FILL != 1.0 else "")
                   + ("d" if S3_ROOM_DETBASE else "") + ("p" + S3_ROOM_PIN if S3_ROOM_PIN else "")
                   + ("w" if S3_ROOM_WALLCAP else "") + ("o" if S3_ROOM_ONE else "")
                   if S3_ROOM and tier == "hard" else "")
                + _until_sig(s3r_until) + _arm_sig() + _drcfix_sig() + _holeko_sig() + MODE_SIG)
        if os.environ.get("PCBR_S3R", "").strip() == "1":   # S3R: round 1 also writes STAT open_conn_all (the same copper)
            s3_env = dict(s3_env, PCBR_OPEN_ALL="1")
        if s3r_until and s3r_until["neg1"]:   # UNTIL part B (the rounds and GIVEBACK set their own 0.5)
            s3_env = dict(s3_env, PCBR_NEGFRAC=s3r_until["neg1"])
        if s3r_until and s3r_until["sfs"]:    # UNTIL part C
            s3_env = dict(s3_env, PCBR_S3_SFSWEEP="1")
        outs3 = [p("detail.routes")]
        if fresh("S3", sig3, outs3):
            t_board += stages["S3"]["s"]
            if stages["S3"].get("board_file"):
                board_file = stages["S3"]["board_file"]
        else:
            b3 = _s3_board(board_file)
            tl3 = lim["S3"] * 0.75
            env3 = dict(_env_rust(), **s3_env)
            one = None
            if S3_ROOM_ONE and tier == "hard":   # S3_ROOM_ONE: the pinned room in the one run
                pin1 = _room_pin(wd, board_id)
                px1 = _room_pin_x(wd, board_id)   # FILL entry: its own end / maxiter
                end1 = float(px1["end"]) if px1.get("end") is not None else S3_ROOM_END_S
                min1 = 1e-9 if px1.get("end") is not None else S3_ROOM_MIN_MULT
                el0 = max(t_board, time.time() - t_start)
                cand_ok = (os.environ.get("PCBR_CAND_BOARDCLOCK") != "1"
                           or end1 - el0 >= S3_ROOM_ONE_CAND_ROOM_S)
                if pin1 is not None and pin1 >= min1 and cand_ok:
                    one = {"pin": pin1, "clock_s": round(el0, 1), "tl": round(tl3 * (1.0 + pin1), 1)}
                    tl3 = tl3 * (1.0 + pin1)
                    if px1.get("end") is not None:
                        one["end_s"] = end1
                    if px1.get("maxiter"):
                        one["maxiter"] = int(px1["maxiter"])
                        env3["PCBR_MAXITER"] = str(int(px1["maxiter"]))
                    if px1.get("big") is not None:   # SEQ (12-08): PCBR_BIG of the one run (0 = never M2)
                        one["big"] = int(px1["big"])
                        env3["PCBR_BIG"] = str(int(px1["big"]))
                    if isinstance(px1.get("env"), dict):   # pin "env": PCBR_ keys of the one run only (12-08, SPEC)
                        one["env"] = {k: str(v) for k, v in px1["env"].items() if re.match(r"^PCBR_[A-Z0-9_]+$", str(k))}
                        env3.update(one["env"])
                    if S3_ROOM_WALLCAP:
                        one["wallcap_s"] = round(max(S3_ROOM_ONE_MIN_CAP_S, end1 - el0 - S3_ROOM_WALLCAP_MARGIN_S), 1)
                        env3["PCBR_S3_WALLCAP"] = "%.1f" % one["wallcap_s"]
            cmd = [pcbr, "detail", b3, p("detail.routes"), "--threads", str(threads),
                   "--time-limit", str(tl3)] + s3_argv
            port1 = int((px1.get("port") or 0)) if one is not None else 0
            if port1 >= 2:   # PORT: K seeds at one thread each, the fewest open connections kept
                rc, out, err, dt, one["port"] = _s3_port(cmd, tl3, env3, log, wd, port1, p("detail.routes"))
            else:
                rc, out, err, dt = _run_router(cmd, _s3_kill(tl3), env3, log, wd)
            _s3_source(p("detail.routes"), b3, board_file)
            if os.environ.get("PCBR_S3_WALLONLY", "").strip():
                # measurement (lane): S3 wrote only its wall STATs (dead pin groups on the fixed copper); nothing after it
                raise RuntimeError("PCBR_S3_WALLONLY: the board stops after S3's wall probe (rc %s)" % rc)
            total = dt
            extra = {}
            # OR over every S3 run of the board (the vcap rerun replaces the file); our own wall kill counts too
            bs3 = _backstop(p("detail.routes")) | (1 if err == "timeout" else 0)
            open_nets = _read_open(p("detail.routes"))
            if rc in (0, 1) and open_nets:
                bv = p("board_v.pcbr")
                n = _rewrite_vcap(board_file, bv, open_nets)
                if n:
                    os.replace(p("detail.routes"), p("detail_strict.routes"))
                    bv3 = _s3_board(bv)   # S1e: a copy made from board_v.pcbr, not the strict run's
                    cmd = [pcbr, "detail", bv3, p("detail.routes"), "--threads", str(threads),
                           "--time-limit", str(lim["S3"] * 0.75)] + s3_argv
                    rc, out, err, dt = _run_router(cmd, _s3_kill(lim["S3"] * 0.75), dict(_env_rust(), **s3_env), log, wd)
                    _s3_source(p("detail.routes"), bv3, bv)
                    bs3 |= _backstop(p("detail.routes")) | (1 if err == "timeout" else 0)
                    total += dt
                    extra = {"vcap_opened": n, "open_strict": len(open_nets)}
                    if rc in (0, 1) and os.path.exists(p("detail.routes")):
                        board_file = bv
                    else:
                        os.replace(p("detail_strict.routes"), p("detail.routes"))
            ok = rc in (0, 1) and os.path.exists(p("detail.routes"))
            if tier == "hard":   # HARDTIER: rows.jsonl's pipeline.S3 says which tier ran
                extra["tier"] = "hard"
            if one is not None:   # S3_ROOM_ONE: the one run is S3; no rerun; t_det charges the base share
                one.update(s=round(dt, 1), rc=rc, oc=_stat_f(p("detail.routes"), "open_connections", None))
                if S3_ROOM_WALLCAP and os.path.exists(p("detail.routes")):
                    one["wallcap"] = int(_stat_f(p("detail.routes"), "wallcap", 0) or 0)
                if S3_ROOM_DETBASE and not extra.get("vcap_opened") and os.path.exists(p("detail.routes")):
                    k3_ = WORK_PER_REF_S[tier]["S3"]
                    all_ref = _ref_s(p("detail.routes"), dt, k3_)
                    extra["t_det_s"] = round(all_ref / (1.0 + one["pin"]), 3)
                    extra["t_det_extra_s3"] = round(all_ref - extra["t_det_s"], 3)
                extra["s3_room_one"] = one
            if ok and S3_ROOM and tier == "hard" and one is None and _open_time(p("detail.routes")):
                # S3 ROOM: one rerun from scratch at mult x the limit when the board's clock leaves room before S3_ROOM_END_S
                el3 = max(t_board + total, time.time() - t_start)
                room3 = S3_ROOM_END_S - el3
                mult = min(S3_ROOM_MAX_MULT, S3_ROOM_FILL * room3 / max(total, 1.0))
                rr = {"clock_s": round(el3, 1), "room_s": round(room3, 1), "base_s": round(total, 1),
                      "open_time": _open_time(p("detail.routes"))}
                if S3_ROOM_FILL != 1.0:
                    rr["fill"] = S3_ROOM_FILL
                pin = _room_pin(wd, board_id)
                if pin is not None:
                    rr["pin"], rr["mult_wall"], mult = pin, round(mult, 2), pin
                if room3 < 120.0 and os.environ.get("PCBR_CAND_BOARDCLOCK") == "1":
                    mult = 0.0   # G_SEED's candidate, late on the board's clock: no room left for a rerun
                if mult >= S3_ROOM_MIN_MULT:
                    mult = int(mult * 10 + 1e-6) / 10.0
                    tlx = lim["S3"] * 0.75 * mult
                    b3x = _s3_board(board_file)
                    outx = p("detail_room.routes")
                    envx = dict(_env_rust(), **s3_env)
                    if S3_ROOM_WALLCAP:
                        rr["wallcap_s"] = _room_wallcap(room3)
                        envx["PCBR_S3_WALLCAP"] = "%.1f" % rr["wallcap_s"]
                    rcx, _, errx, dtx = _run_router([pcbr, "detail", b3x, outx, "--threads", str(threads), "--time-limit", str(tlx)]
                                                    + s3_argv, min(_s3_kill(tlx), room3 + 60.0), envx, log, wd)
                    _s3_source(outx, b3x, board_file)
                    total += dtx
                    oc0 = _stat_f(p("detail.routes"), "open_connections", None)
                    okx = rcx in (0, 1) and errx != "timeout" and os.path.exists(outx)
                    ocx = _stat_f(outx, "open_connections", None) if okx else None
                    better = ocx is not None and oc0 is not None and ocx < oc0
                    if S3_ROOM_WALLCAP and okx:
                        rr["wallcap"] = int(_stat_f(outx, "wallcap", 0) or 0)
                    rr.update(mult=mult, tl=round(tlx, 1), rc=rcx, timeout=errx == "timeout", s=round(dtx, 1), oc_base=oc0,
                              oc_room=ocx, kept=better)
                    if better:
                        bs3 |= _backstop(outx)
                        if S3_ROOM_DETBASE:   # the base run(s) on t_det, the rerun's extra reported only
                            k3_ = WORK_PER_REF_S[tier]["S3"]
                            base_ref = _ref_s(p("detail.routes"), dt, k3_) + (
                                _ref_s(p("detail_strict.routes"), 0.0, k3_) if extra.get("vcap_opened") else 0.0)
                            extra["t_det_s"] = round(base_ref, 3)
                            extra["t_det_extra_s3"] = round(_ref_s(outx, dtx, k3_) - _ref_s(p("detail.routes"), dt, k3_), 3)
                        shutil.copyfile(p("detail.routes"), p("detail_base.routes"))
                        shutil.copyfile(outx, p("detail.routes"))
                else:
                    rr["skipped"] = "mult %.2f < %.1f" % (mult, S3_ROOM_MIN_MULT)
                extra["s3_room"] = rr
            if ok and S3_ADAPT and S3_CAP_REF.get(tier) and _open_time(p("detail.routes")):
                k3_ = WORK_PER_REF_S[tier]["S3"]
                # the base run(s) stay on t_det; the extra runs are reported (t_det_extra_s3), not charged to S5
                # and the repair loop, so a board's S5 / S6 budgets do not shrink because S3 got more time
                base_ref = _ref_s(p("detail.routes"), dt, k3_) + (_ref_s(p("detail_strict.routes"), 0.0, k3_) if extra.get("vcap_opened") else 0.0)
                best_oc = _stat_f(p("detail.routes"), "open_connections", 0.0)
                spent, steps = base_ref, []
                for mult in S3_STEPS:
                    tlx = lim["S3"] * 0.75 * mult
                    if spent + tlx / k3_ > S3_CAP_REF[tier]:
                        steps.append({"mult": mult, "skipped": "cap %.0f ref-s" % S3_CAP_REF[tier]})
                        break
                    outx = p("detail_x%g.routes" % mult)
                    rcx, _, errx, dtx = _run_router([pcbr, "detail", board_file, outx, "--threads", str(threads), "--time-limit", str(tlx)],
                                                    _s3_kill(tlx), _env_rust(), log, wd)
                    bs3 |= _backstop(outx) | (1 if errx == "timeout" else 0)
                    total += dtx
                    if rcx not in (0, 1) or not os.path.exists(outx):
                        steps.append({"mult": mult, "rc": rcx})
                        break
                    wx = _ref_s(outx, dtx, k3_)
                    spent += wx
                    oc = _stat_f(outx, "open_connections", None)
                    # not `kept`: that name is run_board's --from-stage set, which fresh() reads (G, box run 3:
                    # every board with a kept rerun crashed in fresh("S5") when the name held a bool)
                    better = oc is not None and oc < best_oc
                    steps.append({"mult": mult, "open_connections": oc, "ref_s": round(wx, 2), "kept": better})
                    if not better:
                        break
                    if not os.path.exists(p("detail_base.routes")):
                        shutil.copyfile(p("detail.routes"), p("detail_base.routes"))
                    shutil.copyfile(outx, p("detail.routes"))
                    best_oc = oc
                    if not _open_time(outx):
                        break
                extra["s3_adapt"] = steps
                extra["t_det_s"] = round(base_ref, 3)
                extra["t_det_extra_s3"] = round(spent - base_ref, 3)
            if bs3:
                extra["backstop"] = 1
            if s1e_errs:   # S1e: not resumable as a good S3
                ok, extra["s1e_error"] = False, s1e_errs[0]
            mark("S3", sig3, ok, total, rc=rc, board_file=board_file if board_file != p("board.pcbr") else None,
                 open=len(_read_open(p("detail.routes"))), **extra)
            t_board += total
            # ---- S3R (PCBR_S3R=1, off by default; py\s3_rounds.py, design\G_SYNTH_20261120.md row 4): residue rounds on
            # the hard tier; a round is kept only when the residue's open connections fall, else detail.routes stays as is.
            # The S3 record stays round 1's; the rounds are the S3r record. Off: nothing imported or run.
            if os.environ.get("PCBR_S3R", "").strip() == "1":
                import s3_rounds
                rec3r = s3_rounds.run(wd, pcbr, threads, b3, board_file, s3_argv, dict(_env_rust(), **s3_env), tier, ok,
                                      s1e_errs, extra.get("vcap_opened"), dt,
                                      tl3 if not extra.get("vcap_opened") else lim["S3"] * 0.75, t_start, t_board,
                                      HT_TIMEOUT, _run_router, _s3_source, log, **({"giveback": True} if s3r_gb else {}),
                                      **({"until": True, "until_spn": s3r_until["spn"]} if s3r_until and s3r_until["rounds"] else {}),
                                      **({"reserve": True} if s3r_rsv else {}), **({"unwall": True} if s3r_uw else {}))
                if s3r_until:
                    rec3r["until_parts"] = dict(s3r_until)
                if s3r_rsvc:   # RESERVE credit: the credit in the record (no reserve record: an S3R error)
                    if not isinstance(rec3r.get("reserve"), dict):
                        rec3r["reserve"] = {"ran": False, "accepted": False, "why": "s3r-error"}
                    rec3r["reserve"]["credit_s"] = _rsv_credit(rec3r["reserve"])
                mark("S3r", sig3 + "|r", rec3r.pop("ok"), rec3r.pop("s"), **rec3r)
                t_board += stages["S3r"]["s"]
            else:
                stages.pop("S3r", None)   # a record of an earlier run with the switch on
            if s1e_errs:   # S1e: an S3 copy or a SOURCE restore failed; never sign off routes of the wrong board
                bad = s1e_errs[0]
            elif not ok:
                bad = "detail failed rc=%s: %s" % (rc, (err or "")[-600:])
                fail = _fail_pcbr(wh("S3"), "detail", rc, err, rc in (0, 1), os.path.exists(p("detail.routes")))
    if s3r_rsvc:   # RESERVE credit: S6's credit from the S3r record (this run's, or the resumed S3's)
        RSV_CREDIT["s"] = float((((stages.get("S3r") or {}).get("reserve") or {}).get("credit_s")) or 0.0)
    k3, k5 = WORK_PER_REF_S[tier]["S3"], WORK_PER_REF_S[tier]["S5"]
    meta["work_per_ref_s"] = {"S3": k3, "S5": k5}
    if not bad:
        # S3 on the deterministic board clock: its work-clock seconds (C 7034e77) in reference seconds
        if "t_det_s" in stages.get("S3", {}):
            t_det += stages["S3"]["t_det_s"]
            meta["t_det_extra_s3"] = stages["S3"].get("t_det_extra_s3")
        else:
            t_det += _ref_s(p("detail.routes"), stages.get("S3", {}).get("s", 0.0), k3)
            if stages.get("S3", {}).get("vcap_opened"):
                t_det += _ref_s(p("detail_strict.routes"), 0.0, k3)

    # ---- S5 opt (limits from the deterministic board clock t_det, not the wall)
    if not bad:
        if tier == "small" and "S5" not in (limits or {}):
            # what S3 left of the 60 s (S6 takes about 5 s on these boards), 15..30 s; up to 45 s
            # when S3's via count is over the human's (criterion 3: PW-T2 0088 reaches 1 via of 1
            # at a 36 s opt limit, 2 at 24 s on a loaded machine)
            # (HUMAN_REF only; leak-free: S5_CAP_SMALL on every board)
            cap = (45.0 if _vias_over(wd) else 30.0) if HUMAN_REF else S5_CAP_SMALL
            lim["S5"] = min(cap, max(15.0, 52.0 - t_det))
        elif tier == "medium" and "S5" not in (limits or {}) and stages.get("S3", {}).get("open"):
            # nets left open by S3: S5 completes them from the detail copper and needs time for
            # it (PW-M 0673: 0 of 15 nets in 96 s, 13 of 15 in 250 s); it gets what is left of
            # the board budget after S6's reserve
            lim["S5"] = min(400.0, max(LIMITS_M["S5"], BOARD_BUDGET[tier] - t_det - S6_RESERVE))
        elif tier == "hard" and "S5" not in (limits or {}) and stages.get("S3", {}).get("open"):
            lim["S5"] = HARD_TIER["s5_open"]   # HARDTIER: nets left open by S3: a fixed limit, no formula
        tl5 = opt_time_limit(lim["S5"] * 0.8, tier)
        # the human files are S5 inputs only under HUMAN_REF (_opt_env, _vias_over); leak-free the glue never names them
        sig5 = (_sig([pcbr, board_file, p("detail.routes")] + ([p("human_trim.routes"), p("human_stats.json")] if HUMAN_REF else [])
                     + [os.path.join(HERE, "plan_nets.py")]) + "|S5=%d|K5=%.2f" % (round(lim["S5"]), k5)
                + ("|hard" if tier == "hard" else "") + ("|s5t" if _s5t_on() else "")
                + ("|s5neck" if os.environ.get("PCBR_S5_KEEPNECK", "").strip() == "1" else "")
                + ("|s5guard" if os.environ.get("PCBR_S5_GUARD", "").strip() == "1" else "") + _arm_sig() + _drcfix_sig()
                + _holeko_sig() + _drcfix_cn_sig() + MODE_SIG)
        if fresh("S5", sig5, [p("opt.routes")]):
            t_board += stages["S5"]["s"]
            if stages["S5"].get("board_file"):
                board_file = stages["S5"]["board_file"]
            t_det += stages["S5"]["t_det_s"] if "t_det_s" in stages["S5"] else _ref_s(p("opt.routes"), stages["S5"]["s"], k5)
        else:
            cmd = [pcbr, "opt", board_file, p("detail.routes"), p("opt.routes"), "--time-limit", "%.1f" % tl5]
            env = _opt_env(wd, p("detail.routes"), meta)
            # the --time-limit is work seconds; S5's wall backstop is S5_BACKSTOP x it, so the kill comes later
            rc, out, err, dt = _run_router(cmd, tl5 * S5_BACKSTOP + 60, env, log, wd)
            ok = rc in (0, 1) and os.path.exists(p("opt.routes"))
            # read before a fallback copies detail.routes over it; our own wall kill is a backstop too
            bs5 = _backstop(p("opt.routes")) if ok else (1 if err == "timeout" else 0)
            if not ok:
                # opt is an improvement stage: sign off the detail routes rather than lose the board
                shutil.copyfile(p("detail.routes"), p("opt.routes"))
                meta["opt_fallback"] = "rc=%s %s" % (rc, (err or "")[-300:])
            t5 = _ref_s(p("opt.routes"), dt, k5)
            extra5 = {}
            if ok and os.environ.get("PCBR_H_RETRY") == "1" and not HUMAN_REF:
                # h_retry's trigger and ranking read the human's vias / WL (H c2d8e0b: measurement only)
                meta["h_retry"] = "skipped: reads the human's numbers, runs only with PCBR_HUMAN_REF=1"
            elif ok and os.environ.get("PCBR_H_RETRY") == "1":
                # criterion-3 retry (H, py/h_retry.py; API.md 2026-11-14 H -> D), off by default: None when S5's
                # result passes C3, else S3 + S5 variants and the best complete one replaces detail.routes /
                # opt.routes in wd (the old ones kept as *_base.routes)
                import h_retry
                rr = h_retry.retry(wd, board_file, pcbr, threads)
                if rr is not None:
                    meta["h_retry"] = rr
                    dt += rr.get("seconds") or 0.0
                    t5 += rr["ref_s"] if "ref_s" in rr else (rr.get("work_s") or 0.0) / k5
                    if rr.get("board_file"):
                        board_file = rr["board_file"]
                        extra5["board_file"] = board_file
            if bs5:
                extra5["backstop"] = 1
            if ok and os.environ.get("PCBR_S5_GUARD", "").strip() == "1":   # rung G: what the graded guard did
                for k5g in ("guard_level", "guard_reverted_nets", "viol_out_raw"):
                    v5g = _stat_f(p("opt.routes"), k5g, None)
                    if v5g is not None:
                        extra5[k5g] = int(v5g)
            if _s5t_on():   # TUNELAST: S5's own output by content; S5t tunes only this file
                with open(p("opt.routes"), "rb") as f5:
                    extra5["out_sha1"] = hashlib.sha1(f5.read()).hexdigest()
            mark("S5", sig5, True, dt, rc=rc, t_det_s=round(t5, 3), **extra5)
            t_board += dt
            t_det += t5

    meta["t_det_before_s6"] = round(t_det, 2)

    # ---- S5t TUNELAST (PCBR_S5T=1, off by default; py\s5_tune.py, design\NEXT_RUNGS_PAIRS_TUNE_FABLE.md §4, the director's
    # rulings 11-18 14:3x / 14:4x): on a hard-tier board whose spec file (PCBR_C4SPEC_DIR, a py\c4spec.py pack) names a
    # length group, the unchanged tuner lengthens S5's member tracks toward each group's longest member at spec
    # tolerances; its file replaces opt.routes only when `pcbr check` finds nothing new and no connection is lost (S5's file
    # stays as opt_s5pre.routes). Stage S5t (stages.json, the row) says why it did not run, or what it did; its seconds
    # count in the board's time (not on t_det). A path under a constraints or judge folder ends the board (RA (c)); S5's
    # signature carries |s5t, so a work dir is never resumed across the switch. The stage tunes only S5's own output, known
    # by the sha1 S5 records (out_sha1); its signature carries that sha1, so a resumed stage (after S6's repair too) never
    # runs again and never tunes S6's copper. Off: nothing is imported, read, run or written.
    s5t_sig = ""
    if not bad and _s5t_on():
        import s5_tune
        go5t, rec5t = s5_tune.triggers(tier, bid, orig)
        meta["s5t"] = rec5t
        if go5t:
            s5sha = (stages.get("S5") or {}).get("out_sha1")
            sig5t = (_sig([pcbr, board_file, rec5t["spec"], os.path.join(HERE, "s5_tune.py")]) + "|s5=%s" % (s5sha or "-")[:16]
                     + "|s5t" + _drcfix_sig() + _holeko_sig() + MODE_SIG)
            if "S5" not in forced and fresh("S5t", sig5t, s5_tune.outputs(wd, stages.get("S5t"))):
                try:
                    s5_tune.reapply(wd, stages["S5t"])   # the kept file again, only over S5's own file
                except s5_tune.Refused as e:
                    kw5 = {k: v for k, v in stages["S5t"].items() if k not in ("sig", "ok", "s")}
                    mark("S5t", sig5t, False, 0.0, **dict(kw5, kept=False, why="refused: %s" % e, refused=True))
            else:
                rec5 = s5_tune.run_stage(wd, board_file, pcbr, _env_rust(), lambda c, t, e: _run_router(c, t, e, log, wd),
                                         rec5t, s5sha)
                mark("S5t", sig5t, rec5.pop("ok"), rec5.pop("s"), **rec5)
            t_board += stages["S5t"]["s"]
        else:
            mark("S5t", "", False, 0.0, ran=False, **rec5t)
        if (stages.get("S5t") or {}).get("refused"):
            bad = "S5t refused: %s" % stages["S5t"].get("why")
        s5t_sig = "|s5t=" + ("kept" if (stages.get("S5t") or {}).get("kept") else "base")

    # ---- S6 sign-off
    row = None
    if not bad:
        sig6 = _sig([board_file, p("opt.routes"), os.path.join(HERE, "signoff.py"), os.path.join(HERE, "kicad_step.py"),
                     os.path.join(HARNESS, "evaluate.py"), pj("human_trim.routes")]
                    + ([os.path.join(HERE, "s6_local.py")] if S6_STITCH else [])
                    + ([os.path.join(HERE, "snap_final.py")] if _snap_final_on() else [])
                    + ([os.path.join(HERE, "pour_relay.py")] if _pour_relay_on() else [])
                    + ([os.path.join(HERE, "pour_anchor.py")] if _pour_anchor_on() else [])) + s5t_sig + _arm_sig() + _drcfix_sig() + _stitch_sig() + _trim_final_sig() + _snap_final_sig() + _pour_anchor_sig() + MODE_SIG + _snap_octfix_sig() + _pour_relay_sig()
        if fresh("S6", sig6, [p("row.json")]):
            # the baseline candidate's own row (row.json may hold a generator's kept result)
            with open(p("row_base.json") if os.path.exists(p("row_base.json")) else p("row.json"), encoding="utf-8") as f:
                row = json.load(f)
            for k in LEDGER_KEYS:
                row.pop(k, None)
            base_steps = list(row.get("kicad_steps") or [])   # the records of the run that made this row
        else:
            t0 = time.time()
            w0 = LOCK_WAIT["s"]
            rep = None
            in_repair = False
            in_stitch = False   # STITCH (on only)
            stitch_rec, s6_first, stitch_det = None, None, 0.0
            # the try covers the first sign-off and the repair loop's call (ruling 5, JUDGE_MERGED 2): any exception
            # gives a failure row that names its step; the earlier sign-off's result is not kept
            try:
                with kicad_lock():
                    row = signoff.signoff(wd, orig, p("opt.routes"),
                                          time_s=t_board, out=None, judge_dir=jd, where=wh("S6"))
                ok = True
                if S6_STITCH:   # §4.1 1: the local stitch first, on the first sign-off's own board and DRC
                    s6_first = {"unconnected": row.get("unconnected"), "route_errs": _route_errs(row), "vias": row.get("vias"),
                                "wl_exact_mm": row.get("wl_exact_mm"), "excess_drc": row.get("excess_drc"),
                                "t_signoff_s": row.get("t_signoff_s")}
                    u1 = row.get("unconnected") or 0
                    if repair and not _clean(row) and 1 <= u1 <= STITCH_MAX_UNC:
                        in_stitch = True
                        row, stitch_rec = stitch_loop(wd, orig, board_file, pcbr, row, log, jd, wh("S6"), S6_NOM[tier],
                                                      t_start, t_board, t0)
                        in_stitch = False
                        stitch_det = stitch_rec.get("t_stitch_det_s") or 0.0
                    else:
                        stitch_rec = {"entered": False, "why": ("repair off" if not repair else "clean" if _clean(row)
                                                                else "U %d outside 1..%d" % (u1, STITCH_MAX_UNC))}
                # a loop finishes a handful of nets; hundreds of open connections are S2/S3's to solve
                if repair and not _clean(row) and (row.get("unconnected") or 0) <= REPAIR_MAX_UNC:
                    # deterministic: the budget left on t_det (the first sign-off at its nominal seconds)
                    budget = BOARD_BUDGET[tier] - (t_det + S6_NOM[tier])
                    wall, row_pre = None, row
                    if S6_STITCH:
                        # fix 5 (director 11-23; review §2.1, design §4.1.5): after STITCH the parent's old loop with
                        # the parent's gate, each loop only when it fits in fix 3's budget; its result kept only when
                        # _stitch_better than STITCH's (_stitch_after_old)
                        budget -= stitch_det
                        wall = _stitch_wall(row, t_start, max(float(((stitch_rec or {}).get("budget") or {}).get("sign_s") or 0.0),
                                                              float(row.get("t_signoff_s") or 0.0)))
                        _stitch_snap(wd, "s6_prerep")
                        if stitch_rec is not None:
                            stitch_rec["old_loop"] = True
                    in_repair = True
                    row, rep = repair_loop(wd, orig, board_file, pcbr, row, lim, budget, log, meta,
                                           s6_nom=S6_NOM[tier], k5=k5, judge_dir=jd, where=wh("S6"), wall=wall)
                    if S6_STITCH:
                        row = _stitch_after_old(wd, row_pre, row, rep, wall, stitch_rec)
                elif S6_STITCH and stitch_rec is not None:
                    stitch_rec["old_loop"] = False
            except Exception as e:  # keep the board in the table with its cause
                from_signoff = getattr(e, "signoff_where", None) is not None
                if S6_STITCH and in_stitch:
                    bad = ("stitch loop failed: %r" if not from_signoff else "signoff failed: %r") % (e,)
                    fail = _fail_of(e, wh("S6"), "stitch_loop")
                    stitch_rec = {"entered": True, "rounds": getattr(e, "stitch_hist", None), "error": repr(e)[:300]}
                else:
                    bad = ("repair loop failed: %r" if in_repair and not from_signoff else "signoff failed: %r") % (e,)
                    fail = _fail_of(e, wh("S6"), "repair_loop" if in_repair else "signoff")
                rep = getattr(e, "repair_hist", rep)
                ok = False
                row = None
            kw6 = {}
            if ok and row is not None and _trim_final_on():   # TRIM_FINAL: S6's last step (its own fallback inside)
                shutil.rmtree(p("s6_tf_pre"), ignore_errors=True)   # an older attempt's snapshot is never put back
                try:
                    row, kw6["trim"] = _trim_final(wd, orig, board_file, pcbr, row, log, jd, wh("S6"), t_start)
                except Exception as e:  # noqa: BLE001  (a step outside _trim_final's own fallbacks: the row stays)
                    kw6["trim"] = {"ran": True, "kept": False, "why": "trim_final raised", "error": repr(e)[:300]}
                    if os.path.isdir(p("s6_tf_pre")):   # this attempt's snapshot: the row's own files back
                        _stitch_snap(wd, "s6_tf_pre", back=True)
                    row = dict(row)
                    row["s6_trim"] = kw6["trim"]
            if ok and row is not None and _snap_final_on():   # SNAP_FINAL: after the trim (its own fallback inside)
                shutil.rmtree(p("s6_sn_pre"), ignore_errors=True)   # an older attempt's snapshots are never put back
                shutil.rmtree(p("s6_sn_best"), ignore_errors=True)
                # fix 5's deterministic budget: what is left on t_det after the first sign-off at its nominal seconds,
                # STITCH's and the repair loop's deterministic spend
                det6 = BOARD_BUDGET[tier] - (t_det + S6_NOM[tier]) - stitch_det - float(row.get("t_repair_det_s") or 0.0)
                try:
                    row, kw6["snap"] = _snap_final(wd, orig, board_file, row, log, jd, wh("S6"), t_start, pcbr=pcbr,
                                                   det_budget=det6, s6_nom=S6_NOM[tier])
                except Exception as e:  # noqa: BLE001  (a step outside _snap_final's own fallbacks: the row stays)
                    kw6["snap"] = {"ran": True, "kept": False, "why": "snap_final raised", "error": repr(e)[:300],
                                   "skipped": "snap skipped: snap_final raised: %s" % (repr(e)[:200],)}
                    if os.path.isdir(p("s6_sn_pre")):   # this attempt's snapshot: the row's own files back
                        _stitch_snap(wd, "s6_sn_pre", back=True)
                    row = dict(row)
                    row["s6_snap"] = kw6["snap"]
            if ok and row is not None and _pour_anchor_on():   # POUR_ANCHOR: after the snap (its own fallback inside)
                shutil.rmtree(p("s6_pa_pre"), ignore_errors=True)   # an older attempt's snapshots are never put back
                shutil.rmtree(p("s6_pa_best"), ignore_errors=True)
                # the snap's deterministic budget (fix 5's pattern), less the snap's own spend
                det6a = (BOARD_BUDGET[tier] - (t_det + S6_NOM[tier]) - stitch_det - float(row.get("t_repair_det_s") or 0.0)
                         - float(row.get("t_snap_det_s") or 0.0))
                try:
                    row, kw6["anchor"] = _pour_anchor(wd, orig, board_file, row, log, jd, wh("S6"), t_start,
                                                      det_budget=det6a, s6_nom=S6_NOM[tier])
                except Exception as e:  # noqa: BLE001  (a step outside _pour_anchor's own fallbacks: the row stays)
                    kw6["anchor"] = {"ran": True, "kept": False, "why": "pour_anchor raised", "error": repr(e)[:300],
                                     "skipped": "anchor skipped: pour_anchor raised: %s" % (repr(e)[:200],)}
                    if os.path.isdir(p("s6_pa_pre")):   # this attempt's snapshot: the row's own files back
                        _stitch_snap(wd, "s6_pa_pre", back=True)
                    row = dict(row)
                    row["s6_anchor"] = kw6["anchor"]
            if ok and row is not None and _pour_relay_on():   # POUR_RELAY: after the anchor (its own fallback inside)
                # the anchor's deterministic budget (fix 5's pattern), less the anchor's own spend (and POUR_MEND's,
                # t_mend_det_s, when it runs in its slot before this step; absent: 0)
                det6r = (BOARD_BUDGET[tier] - (t_det + S6_NOM[tier]) - stitch_det - float(row.get("t_repair_det_s") or 0.0)
                         - float(row.get("t_snap_det_s") or 0.0) - float(row.get("t_anchor_det_s") or 0.0)
                         - float(row.get("t_mend_det_s") or 0.0))
                row = _s6_relay_slot(wd, orig, board_file, pcbr, row, log, jd, wh("S6"), t_start, det6r, S6_NOM[tier], kw6)
            dt = time.time() - t0 - (LOCK_WAIT["s"] - w0)
            if S6_STITCH:
                mark("S6", sig6, ok, dt - ((row or {}).get("t_ref_judge_s") or 0), repair=rep, lock_wait_s=round(LOCK_WAIT["s"] - w0, 2),
                     stitch=stitch_rec, s6_first=s6_first, **kw6)
            else:
                mark("S6", sig6, ok, dt - ((row or {}).get("t_ref_judge_s") or 0), repair=rep, lock_wait_s=round(LOCK_WAIT["s"] - w0, 2), **kw6)
            if S6_STITCH and row is not None:
                row["s6_stitch"] = stitch_rec
                row["s6_first"] = s6_first
                if stitch_rec and stitch_rec.get("entered"):
                    row["t_stitch_s"] = stitch_rec.get("t_stitch_s")
                    row["t_stitch_det_s"] = stitch_rec.get("t_stitch_det_s")
    if row is None:
        row = {"board": p("out.kicad_pcb"), "error": bad or "no result", "time_s": round(t_board, 2),
               "fail": fail or _fail("pipeline", None, None)}
    row["id"] = board_id
    row["orig"] = orig
    row["human_ref"] = HUMAN_REF   # True: a measurement run that read the human's numbers (PCBR_HUMAN_REF=1)
    arm = {k: os.environ[k].strip() for k in ARM_ENV if os.environ.get(k, "").strip()}
    if arm:   # a P3 arm (seed / price); absent on the default run
        row["arm"] = arm
        row["arm_lambda_mm"] = _lambda_mm()
    row["lock_wait_s"] = round(LOCK_WAIT["s"], 2)
    if s3r_rsvc:   # RESERVE credit: the credit S6 had (s)
        row["rsv_credit_s"] = RSV_CREDIT["s"]
    row["pin_check"] = pin_rec   # None: no pin (a dev run); else {ok, pin_id, manifest_sha256, problems} (JUDGE_MERGED 1.8)
    _kicad_fields(row, base_steps + list(steps))
    if not bad and row.get("unconnected") is not None:
        # the deterministic board clock at the end (S0 nominal + S3 + S5 + the first sign-off nominal + the repair
        # loop's deterministic spend); generators' caps and the medium tier's extra run read it (MERGED 2.9 / 2.10)
        row["t_det_s"] = round(t_det + S6_NOM[tier] + (row.get("t_repair_det_s") or 0.0), 2)
        if S6_STITCH:   # STITCH's sign-offs at their nominal seconds (on only)
            row["t_det_s"] = round(row["t_det_s"] + (row.get("t_stitch_det_s") or 0.0), 2)
        if _snap_final_on():   # SNAP_FINAL's plans and sign-offs at their nominal seconds (on only)
            row["t_det_s"] = round(row["t_det_s"] + (row.get("t_snap_det_s") or 0.0), 2)
        if _pour_anchor_on():   # POUR_ANCHOR's plan and sign-offs at their nominal seconds (on only)
            row["t_det_s"] = round(row["t_det_s"] + (row.get("t_anchor_det_s") or 0.0), 2)
        if _pour_relay_on():   # POUR_RELAY's plan, checks and sign-offs at their nominal seconds (on only)
            row["t_det_s"] = round(row["t_det_s"] + (row.get("t_relay_det_s") or 0.0), 2)
    # REVIEW_BACKSTOP.md step 2: the wall-backstop flags of every run of the board, OR-ed: S3 = every `pcbr detail`
    # run (strict, vcap rerun, adaptive steps; S2's cut is S3's STAT backstop, C), S5 = every `pcbr opt` run (S5 and
    # the S6 repair loop). A flagged row is scored like any other row (JUDGE_MERGED X5.1); the flag counts in G1 and in
    # the reported backstop measure. With generators, the ledger ORs them over every candidate of the board as well.
    row["s3_backstop"] = 1 if (stages.get("S3") or {}).get("backstop") else 0
    row["s5_backstop"] = 1 if ((stages.get("S5") or {}).get("backstop")
                               or any(h.get("backstop") for h in ((stages.get("S6") or {}).get("repair") or []))) else 0
    row["stage_s"] = {k: v.get("s") for k, v in stages.items()}
    row["pipeline"] = {k: {kk: vv for kk, vv in v.items() if kk not in ("sig",)} for k, v in stages.items()}
    if not s1e_ran:   # S1e (code check 乙-2): a record left in stages.json, or a row reused by a fresh S6, from an earlier run with the switch on
        row["stage_s"].pop("S1e", None)
        row["pipeline"].pop("S1e", None)
        row.pop("s1e_open_slot_nets", None)
    if s1e_ran and ((stages.get("S1e") or {}).get("kept") or (stages.get("S1e") or {}).get("ball_arrays")):
        # S1e (ruling R9 / the director's ruling 2): open nets that carry kept escape copper after S3 and after S5 (S5's
        # open repair skips nets with fixed copper, opt\mod.rs:241-244)
        import s1_escape
        row["s1e_open_slot_nets"] = {"s3": s1_escape.open_slot_nets(wd, p("detail.routes")),
                                     "s5": s1_escape.open_slot_nets(wd, p("opt.routes"))}
    if not s1d_ran:   # S1d (as S1e, code check 乙-2): a record left in stages.json, or a row reused by a fresh S6, from an earlier run with the switch on
        row["stage_s"].pop("S1d", None)
        row["pipeline"].pop("S1d", None)
        row.pop("s1d_kept_missing", None)
    if s1d_ran and (stages.get("S1d") or {}).get("kept"):
        # S1d: kept pair items missing in S3's and S5's output (expected 0: --pre copper is written through, F is not moved)
        import s1_pairs
        row["s1d_kept_missing"] = {"s3": s1_pairs.missing_kept(wd, p("detail.routes")),
                                   "s5": s1_pairs.missing_kept(wd, p("opt.routes"))}
    if _vip_nofit_on() and os.path.exists(p("board.pcbr")):
        # VIPNOFIT (a board with VIPIN records only): vias centred on a listed ball by geometry, per stage (S1e: the
        # stage's own read-out, planned / realised / kept; S3: detail.routes; S5: opt.routes), with their padstacks
        import nofit_list
        cen = nofit_list.listed_ball_centres(p("board.pcbr"))
        if cen:
            row["vip_nofit"] = {"s1e": (stages.get("S1e") or {}).get("vip_nofit") if s1e_ran else None,
                                "s3": nofit_list.count_centred(cen, p("detail.routes")),
                                "s5": nofit_list.count_centred(cen, p("opt.routes"))}
        # the per-board POFV count for the read's cost column (director 11-26): the in-pad vias of the delivered routes
        # (opt.routes now, after S6's steps), on every board of a nofit run; 0 on a board with no VIPIN record (an
        # empty list, or the layer gate), None without opt.routes
        row.setdefault("vip_nofit", {})["pofv_final"] = (
            nofit_list.count_centred(cen, p("opt.routes")) if cen
            else ({"vias": 0, "padstacks": {}} if os.path.exists(p("opt.routes")) else None))
    # detail / opt summaries from their routes STATs
    for name, key in (("detail.routes", "detail_stats"), ("opt.routes", "opt_stats")):
        if os.path.exists(p(name)) and key not in row:
            row[key] = {k: v for k, v in signoff.routes_stats(p(name)).items() if not k.startswith("log")}
    if candidate is None:
        # ---- whole-board candidates and the ledger (MERGED.md 2.2, P4): the baseline candidate is signed off above
        # and never changed below; each generator runs after it on its own clock and budget
        with open(p("row_base.json"), "w", encoding="utf-8") as f:
            json.dump(row, f, indent=1)
        row = ledger(row, dict(orig=orig, wd=wd, jd=jd, board_id=board_id, pcbr=pcbr, threads=threads,
                               limits=limits, ingest=ingest, tier=meta.get("tier"), lim=lim,
                               stages=stages, meta=meta, bad=bad), log)
        _kicad_fields(row, base_steps + list(steps))   # the candidates' records too, whichever row is kept
    with open(p("row.json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    meta["kicad_steps"] = row["kicad_steps"]
    meta["log"] = log
    with open(p("pipeline.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    return row


def _kicad_py():
    from kicad_env import KICAD_PY
    return KICAD_PY


def _parse_limits(s):
    out = {}
    for kv in (s or "").split(","):
        if "=" in kv:
            k, v = kv.split("=", 1)
            out[k.strip()] = float(v)
    return out


def run_one_lockfair(board, run_root, cmd_tmpl, threads, timeout, run_record=None):
    """bench.run_one with the board's KiCad-lock wait (<wd>\\lock_wait.json, written by run_board) added
    to its timeout: a board waiting for another board's KiCad step is not killed for it.
    run_record (RUN_RECORDS.md rules 1-2, AUDIT_MERGED M15): called as run_record(cmd=, argv=, cwd=, env=, wd=) once,
    before the board's process starts and before its clock, with what is run; the caller writes the run record. If it
    raises, the process is not started. The router itself writes no record (STAT, pipeline.json, row.json unchanged)."""
    import bench
    bid = board["id"]
    wd = os.path.join(run_root, "boards", bid)
    os.makedirs(wd, exist_ok=True)
    cmd = cmd_tmpl.format(py=sys.executable, router=bench.ROUTER, pcb=board["pcb"], dir=wd, id=bid, threads=threads)
    lw_path = os.path.join(wd, "lock_wait.json")
    if os.path.exists(lw_path):
        os.remove(lw_path)
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    argv = plat.argv(cmd)
    if run_record is not None:
        run_record(cmd=cmd, argv=argv, cwd=os.getcwd(), env=env, wd=wd)
    t0 = time.time()
    timed_out = False

    def waited():
        try:
            with open(lw_path, encoding="utf-8") as f:
                return float(json.load(f).get("lock_wait_s", 0.0))
        except (OSError, ValueError):
            return 0.0

    with open(os.path.join(wd, "bench.log"), "w", encoding="utf-8", errors="replace") as log:
        log.write("cmd: %s\n" % cmd)
        log.flush()
        p = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT, env=env, shell=False)
        rc = None
        while rc is None:
            try:
                rc = p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                if time.time() - t0 - waited() > timeout:
                    timed_out = True
                    plat.kill_tree(p.pid)
                    try:
                        rc = p.wait(timeout=30)
                    except subprocess.TimeoutExpired:
                        rc = -9
    wall = time.time() - t0
    import kicad_step
    stop = kicad_step.read_stop(wd, t0) if rc == kicad_step.STOP_RC and not timed_out else None
    if stop is not None:   # the board process stopped for its environment (KicadEnvRefused fixes): no row
        raise kicad_step.KicadRunStop(stop.get("stop"), stop.get("text"), stop.get("step"), stop.get("where"))
    rowp = os.path.join(wd, "row.json")
    row = None
    if os.path.exists(rowp) and os.path.getmtime(rowp) >= t0 - 1:
        row = bench.read_json(rowp)
    if row is None:
        tail = ""
        try:
            with open(os.path.join(wd, "bench.log"), encoding="utf-8", errors="replace") as f:
                tail = f.read()[-1500:]
        except OSError:
            pass
        row = bench.no_row(timed_out, rc, tail)   # JUDGE_MERGED X14.a: a timeout is kinds ["timeout"], not a crash
        # what the board's process did before it died or was timed out, and `fail` (check 乙-1)
        kicad_step.dead_row(row, wd, t0, rc, timed_out)
    row["id"] = bid
    row["bench_rc"] = rc
    row["bench_wall_s"] = round(wall, 2)
    row["bench_timed_out"] = timed_out
    row.setdefault("lock_wait_s", round(waited(), 2))
    if row.get("time_s") is None:
        row["time_s"] = round(wall - row["lock_wait_s"], 2)
    for k, v in board.items():
        if k not in row and k != "pcb":
            row[k] = v
    bench.augment(row, wd)   # last: the row's kinds (X14.1, bench.row_kinds) and crash (X14.2)
    return row


def batch_main(argv):
    """J boards at a time; each board is a `pipeline.py` process with T threads (J x T <= 16);
    KiCad steps are serialised by kicad_lock. Rows, TABLE.md and CENSUS.md through bench.py."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import codecopy
    if not codecopy.is_frozen(HERE):
        # a batch never imports the live working tree: the code is copied next to the exe at start and the
        # whole batch (this process and every board) runs from that copy (py\codecopy.py)
        ap0 = argparse.ArgumentParser(add_help=False)
        ap0.add_argument("--pcbr")
        ap0.add_argument("--fr")
        k, _ = ap0.parse_known_args(argv)
        exe = os.path.abspath(k.pcbr or PCBR_DEFAULT)
        extra = [] if k.pcbr else ["--pcbr", exe]
        if not k.fr:
            extra += ["--fr", os.path.join(os.path.dirname(ROUTER), "baseline", "fr_pcbworld_rows.jsonl")]
        return codecopy.relaunch("pipeline.py", ["batch"] + list(argv) + extra, exe)
    code = codecopy.info(HERE)
    import bench
    ap = argparse.ArgumentParser(prog="pipeline.py batch")
    ap.add_argument("boards")
    ap.add_argument("run_root")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--threads", type=int, default=5)
    ap.add_argument("--layers", type=int)
    ap.add_argument("--only")
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--pcbr")
    ap.add_argument("--limits")
    ap.add_argument("--from-stage", choices=STAGES)
    ap.add_argument("--timeout", type=int, default=None,
                    help="per-board timeout, s (default: %d for a set with hard-tier boards, else %d)" % (HT_TIMEOUT, PW_TIMEOUT))
    ap.add_argument("--fr", default=None)
    ap.add_argument("--results")
    ap.add_argument("--title")
    a = ap.parse_args(argv)
    if a.jobs * a.threads > 16:
        print("jobs x threads must be <= 16")
        return 2
    boards = bench.load_boards(a.boards, a.layers, a.only.split(",") if a.only else None)
    if a.timeout is None:
        # REVIEW_BACKSTOP.md step 2: a set with hard-tier boards (the checker-path boards; bench's "hardtier" rule)
        # gets criterion 5's hour, above the new S3 kill; PW sets keep theirs (X14.3: one place, default_timeout)
        a.timeout = default_timeout(boards)
    os.makedirs(a.run_root, exist_ok=True)
    rows_path = os.path.join(a.run_root, "rows.jsonl")
    done, _ = bench.load_rows(rows_path)
    todo = [b for b in boards if a.redo or b["id"] not in done]
    todo.sort(key=lambda b: -(os.path.getsize(b["pcb"]) if os.path.exists(b["pcb"]) else 0))  # largest first
    pcbr = os.path.abspath(a.pcbr or PCBR_DEFAULT)
    tmpl = '"{py}" "%s" "{pcb}" "{dir}" --id "{id}" --threads {threads} --pcbr "%s"' % (os.path.abspath(__file__), pcbr)
    if a.limits:
        tmpl += " --limits " + a.limits
    if a.from_stage:
        tmpl += " --from-stage " + a.from_stage
    lock = threading.Lock()
    import kicad_step
    stopped, held = [], []   # KicadEnvRefused fixes: the run's stop, and the boards that ended after it (no row)

    def work(b):
        if stopped:
            return
        try:
            row = run_one_lockfair(b, a.run_root, tmpl, a.threads, a.timeout)
        except kicad_step.KicadRunStop as e:
            with lock:
                stopped.append(dict(e.record(), board=b["id"], t=round(time.time(), 3)))
            return
        row["code_git"], row["code_dirty"] = code.get("git"), code.get("dirty")
        row["code_hash"], row["code_dir"] = (code.get("hash") or "")[:12], code.get("py_dir")
        with lock:
            if stopped:   # ended after the run's stop: its row stays in its work dir, not in rows.jsonl
                held.append(b["id"])
                return
            with open(rows_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
            print(json.dumps({"id": b["id"], "all4_pipeline": row.get("all4_pipeline"), "c1": row.get("c1_complete"), "unc": row.get("unconnected"),
                              "excess": row.get("excess_drc"), "vias": row.get("vias"), "vias_ref": row.get("vias_ref"),
                              "wl": row.get("wl_mm"), "wl_ref_ll": row.get("wl_ref_trim_mm"), "time_s": row.get("time_s"),
                              "error": row.get("error")}), flush=True)

    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        list(ex.map(work, todo))
    if stopped:   # the run stopped for its environment: no table; the stop for the driver (JUDGE_MERGED 3.6-3.8, A8)
        with open(os.path.join(a.run_root, "RUN_STOP.json"), "w", encoding="utf-8") as f:
            json.dump({"stop": stopped[0], "rows_not_written": sorted(held)}, f, indent=1)
        print(json.dumps({"run_stop": stopped[0], "rows_not_written": sorted(held)}), flush=True)
        return kicad_step.STOP_RC
    bench.write_tables(a.run_root, a.boards, a.layers, a.fr or bench.DEFAULT_FR, a.results, a.title)
    return 0


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "batch":
        sys.exit(batch_main(sys.argv[2:]))
    ap = argparse.ArgumentParser()
    ap.add_argument("orig")
    ap.add_argument("workdir")
    ap.add_argument("--id")
    ap.add_argument("--pcbr")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--from-stage", choices=STAGES)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--ingest", help="S0 script (default py\\ingest.py)")
    ap.add_argument("--limits", help="stage limits in s, e.g. S3=300,S5=90")
    a = ap.parse_args()
    # a user's board saved by a newer KiCad runs on the oldest SUPPORTED install that reads it (harness/kicad_versions.py);
    # the judge 9.0.8 otherwise. Before the first kicad_env import, so the guard and every child see one install.
    _h = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "harness")
    if _h not in sys.path:
        sys.path.append(_h)
    import kicad_versions
    kver, kwhy = kicad_versions.auto_for_board(a.orig)
    if kver != kicad_versions.JUDGE and "kicad_env" in sys.modules:
        sys.stderr.write("pipeline: kicad_env was imported before KiCad %s was chosen\n" % kver)
        sys.exit(2)
    if kver != kicad_versions.JUDGE:   # 9.0.8's net numbering on a newer KiCad (ingest.net_code_order)
        kwhy += "; net order %s" % ("file table" if kicad_versions.net_order_file(a.orig) else "KiCad's")
    sys.stderr.write("pipeline: KiCad %s (%s)\n" % (kver, kwhy))
    import kicad_step
    try:
        row = run_board(a.orig, a.workdir, a.id, a.pcbr, a.threads, a.from_stage, a.force,
                        limits=_parse_limits(a.limits), ingest=a.ingest)
    except kicad_step.KicadRunStop as e:   # an environment refusal: no row, the run stops (KicadEnvRefused fixes)
        kicad_step.write_stop(a.workdir, e)
        sys.stderr.write("pipeline: the run stops (%s): %s\n" % (e.cause, e.text))
        sys.stderr.flush()
        sys.exit(kicad_step.STOP_RC)
    keys = ("completion", "unconnected", "excess_drc", "vias", "vias_ref", "wl_mm", "wl_ref_mm", "wl_ref_trim_mm",
            "c1_complete", "c2_drc_clean_pipeline", "c3_vias_wl", "all4_pipeline", "time_s", "error")
    print(json.dumps({k: row.get(k) for k in keys}))


if __name__ == "__main__":
    main()
