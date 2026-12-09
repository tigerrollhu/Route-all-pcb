"""Tests of rung H, PCBR_S1E_KEEPLAST=1 (design\\H_KEEPLAST_DESIGN_20261121.md; py\\plan_escape.py kl_json / kl_seal /
kl_round_rec / run_board keeplast, py\\s1_escape.py kl_read / _one_array / _kl_row / run_escfirst / run_stage keeplast,
pipeline.py's S1e block). Light: Python only; the stage with fake children (test_s1_escape.FakeRunner, as in
test_s1e_see.py), the planner's run_board on the 5 x 5 board of test_s1e_see.py with a fake `pcbr` and a fake clock, and
two real child processes killed inside kl_seal. No exe, no box.

  python -I test_s1e_keeplast.py --tmp <dir> [--base <py dir of 9e5c0a1>]

  seal      kl_seal / kl_read: a child killed during the copies, and one killed between the copies and the marker's
            rename (real processes, killed with the stage's own _kill_tree), leave round 1 the sealed one; the
            marker is written last and atomically; kl_read reads nothing outside kl\\;
  killed1   (design 1) killed after round 1 (round 2 started): round 1 handed over, the four hand-over files byte-equal to
            the same config ending normally after round 1 (switch on, and off); kl cut-kept / killed / round 1 /
            killed_in {2, plan}; reasons time-cut, cut-kept; with BALL and σ > 0 the BALL hand-over of round 1;
  killed2   (design 2) killed mid-round 2 (round 2 copied without its marker, the live files half written): round 1 only,
            no item of round 2 in any stage file, the live files and rows.json never opened;
  killed0   (design 3) killed in round 1 (start file only): nothing, the row = the off row + kl (keep_why nothing);
  badhash   (design 4) a sealed file changed: nothing, kl.error names it;
  slotok    (design 5) SLOT count != the marker's ESC ok: reason error, nothing handed over;
  unioncut  (design 6) a salvage whose union check is killed: nothing, post_s recorded;
  off       (design 7) switch off: no --keeplast, no kl dir, no kl key; with --base, every stage output and the
            planner's rows.json byte-equal to 9e5c0a1's on the same fakes;
  sige      (design 8) pipeline.py: the env read, |keeplast only under s1e_kl (SEE, no PAIRFIRST), keeplast=True to
            run_stage only then, the off expression text = 9e5c0a1's;
  fields    (design 9) the keys and types of kl (finished, cut-kept, nothing, not started), the per-round record of an
            uncut array, cut_kept / cut_kept_arrays, the short per_array, kl_after;
  rounds    (design 10) run_board with --keeplast, a fake realiser of 10 s and a fake clock: deadline 25 s -> 2 rounds,
            stop no-room, skipped {round 3, now 20, est 8, deadline 25}, marker 2 verifies, kl\\r1\\ removed; deadline far
            -> 3 rounds, natural, skipped None, rows.json = the off run's but summary.keeplast; the boundary
            (now + 0.8 x realise = deadline: the round starts);
  skip      (director 11-21) the stage row's kl.skipped: the planner's {round, now_s, est_s, deadline_s} on a no-room
            stop (keep_why cut-kept, reasons cut-kept, no time-cut), None on a natural end;
  reserve   (design 11) room 100 -> planner timeout 80, room 22 -> 16.5; the check children get the full deadline;
  dest      (design 12) DEST with a salvage: row.dest.plan [] and constants None; an invariant fallback after a
            salvage: kl.handed 0, withdrawn;
  slowkill  (review 乙-1) on a fake stage clock: a fast kill salvages as before; a 52 s kill (back past the deadline)
            salvages nothing, starts no check and ends no later than the switch-off run; the post-room bound (15 s kill:
            salvage, 16 s: none); after a 10 s kill the checks complete; after a 12 s kill the baseline check is killed
            at the deadline and the union check is not started; with --base, off on these fakes = 9e5c0a1's;
  limit     (review 乙-3) limit_hit true on the negotiation's early work stop (3/4 of the share), limit_hit_early,
            iters / searches / repaired; through the stage, record only.
"""
import builtins
import importlib.util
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
import plan_escape as P  # noqa: E402
import s1_escape as S  # noqa: E402
import test_s1_escape as T  # noqa: E402
import test_s1e_see as TS  # noqa: E402

MM = T.MM
check = T.check
W = P.ESC_WORK_PER_S


# ------------------------------------------------------------------------------------------------ fake planner child

class _Ctx:
    def __init__(self, ref):
        self.fp = {"ref": ref}


def round_spec(x_mm=12.1, n=8, sigma=0, rust_s=5.0, work_s=40.0, share_s=90.0, served=True, iters=None):
    """One round's realisation: the first n slots of synth_handover moved to x = x_mm (distinct copper per round),
    sigma failed escapes besides them, work / work_share in seconds; iters (None: no token, as before) adds the ARRAY
    tokens iters / searches (10 x iters) / repaired (1)."""
    k = T.synth_handover()[0]
    slots = [dict(s, x=int(x_mm * MM)) for s in k["slots"][:n]]
    return {"slots": slots, "served": list(k["served"]) if served else [], "sigma": sigma, "rust_s": rust_s,
            "work": work_s, "share": share_s, "iters": iters}


def write_round(pd, bdir, pre_path, ref, rs, rnd):
    """The live files of one planner round as `pcbr escape --pre` would leave them: escape.routes (the --pre copper +
    one track per slot + SLOT / SERVED), escape_report.txt (ok ESC per slot, then the failed ones; ARRAY work tokens),
    escape_plan.txt."""
    pre = pcbr_io.read_routes(pre_path)
    new_t = [{"net": s["net"], "layer": s["layer"], "pid": 0, "width": 100000, "flags": "F",
              "a": (int(11.5 * MM), s["y"]), "b": (s["x"], s["y"])} for s in rs["slots"]]
    outp = os.path.join(pd, "escape.routes")
    pcbr_io.write_routes(outp, {"stage": "escape", "tracks": pre["tracks"] + new_t, "vias": pre["vias"], "open": [],
                                "stats": {}}, pcbr_io.fnv1a64_file(os.path.join(bdir, "board.pcbr")))
    body = open(outp, encoding="ascii").read()
    ho = "".join("SLOT %d %d %d %d %d 0 E %d\n" % (s["ball"], s["net"], s["layer"], s["x"], s["y"], k)
                 for k, s in enumerate(rs["slots"])) + "".join("SERVED %d\n" % p for p in rs["served"])
    with open(outp, "w", encoding="ascii", newline="\n") as f:
        f.write(body.replace("END\n", ho + "END\n"))
    n, sig = len(rs["slots"]), rs["sigma"]
    its = "" if rs.get("iters") is None else " iters=%d searches=%d repaired=1" % (rs["iters"], 10 * rs["iters"])
    with open(os.path.join(pd, "escape_report.txt"), "w", encoding="ascii", newline="\n") as f:
        f.write("ESCRES 1\n" + "".join("ESC 0 %d ok %d 1\n" % (k, s["layer"]) for k, s in enumerate(rs["slots"]))
                + "".join("ESC 0 %d fail route 0\n" % (n + k) for k in range(sig))
                + "ARRAY 0 escapes=%d ok=%d failed=%d%s work=%d work_share=%d wall_stop=0 seconds=1.0\nRESULT x\nEND\n"
                % (n + sig, n, sig, its, int(rs["work"] * W), int(rs["share"] * W)))
    with open(os.path.join(pd, "escape_plan.txt"), "w", encoding="ascii", newline="\n") as f:
        f.write("PCBR-ESCPLAN 1\n# round %d of %s\nEND\n" % (rnd, ref))


class KeepRunner(T.FakeRunner):
    """FakeRunner whose planner emulates plan_escape.py run (with --pre, as under SEE) round by round. cfg[ref]:
    rounds = [round_spec, ...]; end = "natural" (all rounds, rows.json), "no-room" (all rounds, then summary.keeplast stop
    no-room and kl\\skip.json) or "kill" (kill_after rounds finished, then the phase kill_phase of round kill_after + 1:
    "plan" a start file, "realise" + the realise file and half-written live files, "copy" + round 2's escape.routes in
    kl\\r<N>\\ without its marker and half-written live files, "tail" nothing more; the child is then killed, after
    sleeping its whole timeout when sleep is set). With --keeplast every finished round is sealed by the real
    plan_escape.kl_seal (bad_hash: one sealed file changed afterwards; ok_off: the marker's ESC ok off by that much).
    kill_union: the union check child is killed. Every planner / check timeout is recorded (self.timeouts)."""

    def __init__(self, cfg):
        super().__init__(cfg)
        self.timeouts = []

    def __call__(self, cmd, env, timeout, log_path):
        names = [os.path.basename(str(c)).lower() for c in cmd]
        if "plan_escape.py" not in names:
            ad = os.path.dirname(cmd[cmd.index("--report") + 1]) if "--report" in cmd else ""
            self.timeouts.append((cmd[1] + ":" + os.path.basename(str(cmd[3])), timeout))
            ref = [r for r in self.cfg if ad.endswith("_" + r)]
            if (cmd[1] == "check" and os.path.basename(str(cmd[3])) == "union.routes" and ref
                    and self.cfg[ref[0]].get("kill_union")):
                S.leak_guard(cmd, env)
                self.calls.append((list(cmd), dict(env)))
                return -9, timeout, True
            return super().__call__(cmd, env, timeout, log_path)
        S.leak_guard(cmd, env)
        self.calls.append((list(cmd), dict(env)))
        self.timeouts.append(("plan", timeout))
        i = names.index("plan_escape.py")
        bdir, pd = cmd[i + 2], cmd[i + 3]
        ref = cmd[cmd.index("--arrays") + 1]
        c = self.cfg[ref]
        pre_path = cmd[cmd.index("--pre") + 1]
        kl = float(cmd[cmd.index("--keeplast") + 1]) if "--keeplast" in cmd else None
        t0 = time.time()
        kd = os.path.join(pd, P.KL_DIR)
        if kl is not None:
            testkeep.rmtree(kd, ignore_errors=True)
            os.makedirs(kd)
        end = c.get("end", "natural")
        n_done = c.get("kill_after", 0) if end == "kill" else len(c["rounds"])
        rounds = []
        for r in range(1, n_done + 1):
            rs = c["rounds"][r - 1]
            if kl is not None:
                P.kl_json(os.path.join(kd, "r%d.start.json" % r), {"round": r, "t_s": 0.0})
                P.kl_json(os.path.join(kd, "r%d.realise.json" % r), {"round": r, "t_s": 0.0, "plan_s": 0.5})
            write_round(pd, bdir, pre_path, ref, rs, r)
            rounds.append({"round": r, "plan_s": 0.5, "rust_s": rs["rust_s"], "peak_mb": 10, "failed": rs["sigma"],
                           "work_s": rs["work"]})
            if kl is not None:
                rep = P.read_report(os.path.join(pd, "escape_report.txt"))
                rec = P.kl_round_rec(r, rounds[-1], rep, [(0, {"ctx": _Ctx(ref)})], time.time() - t0)
                if c.get("ok_off") and r == n_done:
                    rec["ok"] += c["ok_off"]
                P.kl_seal(kd, r, pd, rec)
        if kl is not None and c.get("bad_hash"):
            with open(os.path.join(kd, "r%d" % n_done, c["bad_hash"]), "ab") as f:
                f.write(b"#\n")
        if end == "kill":
            nxt = n_done + 1
            ph = c.get("kill_phase", "plan")
            if kl is not None and ph != "tail":
                P.kl_json(os.path.join(kd, "r%d.start.json" % nxt), {"round": nxt, "t_s": 1.0})
                if ph in ("realise", "copy"):
                    P.kl_json(os.path.join(kd, "r%d.realise.json" % nxt), {"round": nxt, "t_s": 1.0, "plan_s": 0.5})
            if ph in ("realise", "copy"):
                rs2 = c["rounds"][nxt - 1]
                if ph == "copy":   # round 2 realised and copied in part: the files, then the kill before its marker
                    write_round(pd, bdir, pre_path, ref, rs2, nxt)
                    if kl is not None:
                        os.makedirs(os.path.join(kd, "r%d" % nxt), exist_ok=True)
                        shutil.copyfile(os.path.join(pd, "escape.routes"), os.path.join(kd, "r%d" % nxt, "escape.routes"))
                # the live files as a killed round leaves them: unparsable
                with open(os.path.join(pd, "escape.routes"), "w") as f:
                    f.write("PCBR-ROUTES 1\nSOURCE 0\nSTAGE escape\nT 1 0 0 1000")
                with open(os.path.join(pd, "escape_report.txt"), "w") as f:
                    f.write("ESCRES 1\nESC 0 x fail\nARRAY 0 wall_stop=x\n")
                with open(os.path.join(pd, "rows.json"), "w") as f:
                    f.write('{"summary": {"rounds": [')
            if c.get("sleep"):
                time.sleep(max(0.0, timeout))
            return -9, timeout, True
        summ = {"rounds": rounds, "kept_round": len(rounds)}
        if kl is not None:
            skipped = None
            if end == "no-room":
                skipped = {"round": len(rounds) + 1, "now_s": 30.0, "est_s": 12.0, "deadline_s": 40.0}
                P.kl_json(os.path.join(kd, "skip.json"), skipped)
            summ["keeplast"] = {"stop": "no-room" if end == "no-room" else "natural", "frac": P.KL_FRAC, "left_s": 5.0,
                                "skipped": skipped}
        sig = c["rounds"][len(rounds) - 1]["sigma"] if rounds else 0
        with open(os.path.join(pd, "rows.json"), "w") as f:
            json.dump({"summary": summ, "rows": [{"aid": 0, "ref": ref, "sigma": sig, "violations": 0}]}, f)
        return 0, 0.01, False


def new_wd(tmp, name, j1=False):
    wd = os.path.join(tmp, name)
    testkeep.rmtree(wd, ignore_errors=True)
    os.makedirs(wd)
    T.synth_board(os.path.join(wd, "board.pcbr"), j1_array=j1)
    return wd


def stage(wd, cfg, on=True, mod=None, ball=False, limit=60, pp=None, **kw):
    """run_escfirst on `wd` with KeepRunner(cfg) (SEE on; KEEPLAST on when `on`); `mod` = the s1_escape module to use."""
    mod = mod or S
    testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
    fake = KeepRunner(cfg)
    real = mod.run_child
    mod.run_child = fake
    try:
        k_ = dict(kw, see=True)
        if on:
            k_["keeplast"] = True
        if ball:
            k_["ball"] = True
        res = mod.run_escfirst(wd, exe="C:\\x\\pcbr.exe", stage_limit_s=limit, pre=pp, **k_)
    finally:
        mod.run_child = real
    return res, fake


HAND_FILES = ("escapes_kept.routes", "slots.json", "s3.only.txt", "board_s3.pcbr")


def hand_bytes(wd):
    d = os.path.join(wd, "s1e")
    return {f: (open(os.path.join(d, f), "rb").read() if os.path.exists(os.path.join(d, f)) else None) for f in HAND_FILES}


def snapshot(wd):
    d = os.path.join(wd, "s1e")
    return hand_bytes(wd), json.load(open(os.path.join(d, "escfirst.json"), encoding="utf-8"))


TIME_KEYS = {"seconds", "backstop_s", "plan_s", "realise_s", "check_s", "s", "post_s", "child_room_s", "reserve_s"}


def norm(x, sub=None):
    """A record with every wall-time value set to 0 (and, with sub = (a, b), path text a replaced by b)."""
    if isinstance(x, dict):
        return {k: (0 if k in TIME_KEYS and isinstance(v, (int, float)) else norm(v, sub)) for k, v in x.items()}
    if isinstance(x, list):
        return [norm(v, sub) for v in x]
    if isinstance(x, str) and sub:
        return x.replace(sub[0], sub[1])
    return x


def has_key(x, keys):
    if isinstance(x, dict):
        return any(k in keys for k in x) or any(has_key(v, keys) for v in x.values())
    if isinstance(x, list):
        return any(has_key(v, keys) for v in x)
    return False


KL_KEYS = {"keep_why", "stop", "rounds_started", "rounds_finished", "round_handed", "killed_in", "skipped", "rounds",
           "child_room_s", "reserve_s", "post_s", "kill_s", "not_started", "handed", "error"}
ROUND_KEYS = {"round", "plan_s", "rust_s", "work_s", "work_share_s", "limit_hit", "limit_hit_early", "iters", "searches",
              "repaired", "wall_stop", "escapes", "ok", "failed", "t_end_s"}


def kl_typed(k):
    """The keys and types of a row's kl (design §4)."""
    num = (int, float)
    return (isinstance(k, dict) and KL_KEYS <= set(k)
            and k["keep_why"] in ("finished", "cut-kept", "nothing")
            and k["stop"] in ("natural", "no-room", "killed", "error", "not-started")
            and isinstance(k["rounds_started"], int) and isinstance(k["rounds_finished"], int)
            and (k["round_handed"] is None or isinstance(k["round_handed"], int))
            and (k["killed_in"] is None or (set(k["killed_in"]) == {"round", "phase"}
                                            and k["killed_in"]["phase"] in ("plan", "realise", "tail")))
            and (k["skipped"] is None or set(k["skipped"]) == {"round", "now_s", "est_s", "deadline_s"})
            and isinstance(k["rounds"], list) and all(set(r) == ROUND_KEYS and isinstance(r["limit_hit"], bool)
                                                      and isinstance(r["limit_hit_early"], bool)
                                                      and (r["limit_hit"] or not r["limit_hit_early"])
                                                      and all(r[x] is None or isinstance(r[x], int)
                                                              for x in ("iters", "searches", "repaired"))
                                                      and isinstance(r["work_s"], num) and isinstance(r["ok"], int)
                                                      for r in k["rounds"])
            and all(k[x] is None or isinstance(k[x], num) for x in ("child_room_s", "reserve_s", "post_s", "kill_s"))
            and isinstance(k["not_started"], list) and all(isinstance(x, str) for x in k["not_started"])
            and set(k["handed"]) >= {"slots", "served"} and (k["error"] is None or isinstance(k["error"], str)))


# ------------------------------------------------------------------------------------------------ seal (real kills)

CHILD = r'''
import os, shutil, sys, time
sys.path.insert(0, sys.argv[1])
import plan_escape as P
pd, mode = sys.argv[2], sys.argv[3]
kd = os.path.join(pd, P.KL_DIR)
def live(r):
    for nm in P.KL_FILES:
        with open(os.path.join(pd, nm), "w") as f:
            f.write("round %d %s\n" % (r, nm) * 50)
rec = lambda r: {"kl": 1, "round": r, "ok": 0, "failed": 0, "rows": []}
live(1)
P.kl_seal(kd, 1, pd, rec(1))
live(2)
hold = os.path.join(pd, "HOLD")
if mode == "copy":     # killed during the copies: the second file's copy never returns
    real = shutil.copyfile
    n = [0]
    def slow(a, b, **k):
        n[0] += 1
        if n[0] == 2:
            open(hold, "w").close()
            time.sleep(120)
        return real(a, b, **k)
    P.shutil.copyfile = slow
else:                   # killed between the copies and the seal: the marker's temp file written, the rename held
    real = os.replace
    def slow(a, b):
        if b.endswith("r2.json"):
            open(hold, "w").close()
            time.sleep(120)
        return real(a, b)
    P.os.replace = slow
P.kl_seal(kd, 2, pd, rec(2))
'''


def t_seal(tmp):
    d = os.path.join(tmp, "seal")
    testkeep.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    cp = os.path.join(d, "child.py")
    with open(cp, "w", encoding="utf-8") as f:
        f.write(CHILD)
    for mode in ("copy", "rename"):
        pd = os.path.join(d, mode)
        os.makedirs(os.path.join(pd, P.KL_DIR))
        kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        p = subprocess.Popen([sys.executable, "-I", cp, HERE, pd, mode], **kw)
        t0 = time.time()
        while not os.path.exists(os.path.join(pd, "HOLD")) and time.time() - t0 < 90 and p.poll() is None:
            time.sleep(0.1)
        held = os.path.exists(os.path.join(pd, "HOLD"))
        S._kill_tree(p)
        kr = S.kl_read(pd)
        kd = os.path.join(pd, P.KL_DIR)
        names = sorted(os.listdir(kd))
        r1 = open(os.path.join(kd, "r1", "escape.routes")).read() if os.path.exists(os.path.join(kd, "r1", "escape.routes")) else ""
        check("seal (%s): a child killed %s leaves round 1 the sealed round, no r2.json; r1's files intact"
              % (mode, "during the copies" if mode == "copy" else "between the copies and the marker's rename"),
              held and p.returncode is not None and kr["sealed"] == 1 and kr["finished"] == 1 and kr["error"] is None
              and "r2.json" not in names and r1.startswith("round 1 escape.routes"), (held, kr, names))
        if mode == "rename":
            check("seal (rename): round 2's files were all copied and its marker's temp file written, but no marker: "
                  "the round does not count", sorted(os.listdir(os.path.join(kd, "r2"))) == sorted(P.KL_FILES)
                  and "r2.json.tmp" in names, names)
    # the marker: written last, sizes and hashes of the copies; r<N-1> removed after marker N
    pd = os.path.join(d, "unit")
    os.makedirs(os.path.join(pd, P.KL_DIR))
    for r in (1, 2):
        for nm in P.KL_FILES:
            with open(os.path.join(pd, nm), "w") as f:
                f.write("r%d %s\n" % (r, nm))
        P.kl_seal(os.path.join(pd, P.KL_DIR), r, pd, {"kl": 1, "round": r})
    kr = S.kl_read(pd)
    mk = json.load(open(os.path.join(pd, P.KL_DIR, "r2.json")))
    check("seal: marker 2 holds [size, fnv1a64] of each copy; kl\\r1\\ removed, r1.json kept; kl_read: sealed 2",
          kr["sealed"] == 2 and not os.path.exists(os.path.join(pd, P.KL_DIR, "r1"))
          and os.path.exists(os.path.join(pd, P.KL_DIR, "r1.json")) and len(kr["markers"]) == 2
          and all(mk["files"][nm] == [os.path.getsize(os.path.join(pd, P.KL_DIR, "r2", nm)),
                                      pcbr_io.fnv1a64_file(os.path.join(pd, P.KL_DIR, "r2", nm))] for nm in P.KL_FILES),
          (kr, mk))
    check("seal: the stage's and the planner's file lists agree", tuple(S.KL_FILES) == tuple(P.KL_FILES)
          and S.KL_DIR == P.KL_DIR)


# ------------------------------------------------------------------------------------------------ stage tests

def t_killed(tmp):
    pp = TS.pre_file(os.path.join(tmp, "planes.routes"))
    R1, R2 = round_spec(12.1, 8), round_spec(12.3, 5)
    wd = new_wd(tmp, "kl_wd")
    # the same config ending normally after round 1: switch on, and off
    res_n, _ = stage(wd, {"U1": {"rounds": [R1]}}, on=True, pp=pp)
    hb_n = hand_bytes(wd)
    res_o, _ = stage(wd, {"U1": {"rounds": [R1]}}, on=False, pp=pp)
    hb_o = hand_bytes(wd)
    # design 1: killed after round 1, a start file for round 2
    res, fake = stage(wd, {"U1": {"rounds": [R1, R2], "end": "kill", "kill_after": 1, "kill_phase": "plan"}}, pp=pp)
    a0 = res["record"]["per_array"][0]
    hb = hand_bytes(wd)
    check("killed1: round 1 handed over: the four hand-over files byte-equal to the config ending after round 1 "
          "(switch on and off)", all(hb[f] is not None for f in HAND_FILES) and hb == hb_n == hb_o,
          {f: (hb[f] == hb_n[f], hb[f] == hb_o[f]) for f in HAND_FILES})
    kl = a0.get("kl") or {}
    check("killed1: kl keep_why cut-kept, stop killed, round_handed 1, killed_in {2, plan}; rounds started 2 / "
          "finished 1; handed 8 slots, 6 served", kl.get("keep_why") == "cut-kept" and kl.get("stop") == "killed"
          and kl.get("round_handed") == 1 and kl.get("killed_in") == {"round": 2, "phase": "plan"}
          and kl.get("rounds_started") == 2 and kl.get("rounds_finished") == 1
          and kl.get("handed") == {"slots": 8, "served": 6}, kl)
    check("killed1: kept (σ 0, clean); reasons start time-cut, cut-kept; time_cut names the kill and the round kept; "
          "the record counts it (time_cuts 1, cut_kept 1)",
          a0["kept"] and a0["reasons"][:2] == ["time-cut", "cut-kept"] and "round 1 (sealed)" in (a0["time_cut"] or "")
          and res["record"]["time_cuts"] == 1 and res["record"].get("cut_kept") == 1
          and res["record"].get("cut_kept_arrays") == ["U1"], (a0["reasons"], a0["time_cut"]))
    check("killed1: the off config ending after round 1 has no kl anywhere and the on one keep_why finished",
          not has_key(res_o["record"], {"kl", "kl_after", "keeplast", "cut_kept"})
          and res_n["record"]["per_array"][0]["kl"]["keep_why"] == "finished", res_n["record"]["per_array"][0].get("kl"))
    # BALL with σ > 0 after a kill: the BALL hand-over of round 1
    R1s, R2s = round_spec(12.1, 6, sigma=2), round_spec(12.3, 4, sigma=3)
    stage(wd, {"U1": {"rounds": [R1s]}}, on=False, pp=pp, ball=True)
    hb_b = hand_bytes(wd)
    res, _ = stage(wd, {"U1": {"rounds": [R1s, R2s], "end": "kill", "kill_after": 1}}, pp=pp, ball=True)
    a0 = res["record"]["per_array"][0]
    check("killed1: BALL, σ 2 in round 1: the salvaged round goes to BALL (ball_kept, 6 slots); the hand-over equals the "
          "off run ending after round 1; reasons time-cut, cut-kept, sigma",
          a0.get("ball_kept") and a0.get("ball_slots") == 6 and hand_bytes(wd) == hb_b
          and a0["reasons"] == ["time-cut", "cut-kept", "sigma"] and a0["kl"]["handed"]["slots"] == 6, a0)

    # design 2: killed mid-round 2: round 2's escape.routes copied without its marker, the live files half written
    opened = []
    def spy(*a, **k):
        opened.append(os.path.normcase(os.path.abspath(str(a[0]))))
        return builtins.open(*a, **k)
    S.open = spy
    pcbr_io.open = spy
    try:
        res, _ = stage(wd, {"U1": {"rounds": [R1, R2], "end": "kill", "kill_after": 1, "kill_phase": "copy"}}, pp=pp)
    finally:
        del S.open
        del pcbr_io.open
    a0 = res["record"]["per_array"][0]
    pd = os.path.join(wd, "s1e", "a00_U1", "plan")
    live = {os.path.normcase(os.path.join(pd, f)) for f in P.KL_FILES + ("rows.json",)}
    check("killed2: round 2 left a copy without its marker (r2\\escape.routes, no r2.json), the live files unparsable",
          os.path.exists(os.path.join(pd, "kl", "r2", "escape.routes")) and not os.path.exists(os.path.join(pd, "kl", "r2.json"))
          and open(os.path.join(pd, "escape.routes")).read().endswith("T 1 0 0 1000"))
    check("killed2: round 1 handed over (the same four files as killed1), killed_in {2, realise}",
          hand_bytes(wd) == hb_n and a0["kl"]["round_handed"] == 1 and a0["kl"]["killed_in"] == {"round": 2, "phase": "realise"}
          and a0["kept"], a0["kl"])
    x2 = int(12.3 * MM)
    stage_files = []
    for root, _, fs in os.walk(os.path.join(wd, "s1e")):
        if os.path.normcase(os.path.abspath(root)).startswith(os.path.normcase(pd)):
            continue   # the planner's own dir
        stage_files += [os.path.join(root, f) for f in fs if f.endswith(".routes") or f == "slots.json"]
    leak2 = [f for f in stage_files if str(x2) in open(f).read()]
    check("killed2: no item of round 2 in any stage file (%d .routes / slots.json files)" % len(stage_files),
          stage_files and not leak2, leak2)
    check("killed2: the live files and rows.json were never opened (only kl\\)", not (live & set(opened)),
          sorted(live & set(opened)))

    # design 3: killed in round 1 (start file only): nothing; the row = the off row + kl
    cfg0 = {"U1": {"rounds": [R1], "end": "kill", "kill_after": 0, "kill_phase": "plan"}}
    res, _ = stage(wd, cfg0, pp=pp)
    a_on = res["record"]["per_array"][0]
    res_off, _ = stage(wd, cfg0, on=False, pp=pp)
    a_off = res_off["record"]["per_array"][0]
    check("killed0: nothing handed over; the row equals the off row plus kl (keep_why nothing, killed_in {1, plan})",
          res["kept_routes"] is None and not a_on["kept"]
          and norm({k: v for k, v in a_on.items() if k != "kl"}) == norm(a_off)
          and a_on["kl"]["keep_why"] == "nothing" and a_on["kl"]["killed_in"] == {"round": 1, "phase": "plan"}
          and a_on["kl"]["round_handed"] is None and a_on["reasons"] == ["time-cut", "planner-rc-9"],
          (a_on, a_off))

    # design 4: one sealed file's hash wrong
    res, _ = stage(wd, {"U1": {"rounds": [R1, R2], "end": "kill", "kill_after": 1, "bad_hash": "escape.routes"}}, pp=pp)
    a0 = res["record"]["per_array"][0]
    check("badhash: nothing handed over; kl.error names kl/r1/escape.routes; reasons as a plain cut",
          res["kept_routes"] is None and a0["kl"]["keep_why"] == "nothing" and "r1/escape.routes" in (a0["kl"]["error"] or "")
          and a0["reasons"] == ["time-cut", "planner-rc-9"], a0["kl"])

    # design 5: SLOT count != the marker's ESC ok
    res, _ = stage(wd, {"U1": {"rounds": [R1, R2], "end": "kill", "kill_after": 1, "ok_off": 1}}, pp=pp)
    a0 = res["record"]["per_array"][0]
    check("slotok: SLOT 8 / marker ok 9 -> reason error, not kept, nothing handed over (kl.error says why)",
          res["kept_routes"] is None and not a0["kept"] and "error" in a0["reasons"] and a0["kl"]["handed"]["slots"] == 0
          and "SLOT" in (a0["kl"]["error"] or ""), (a0["reasons"], a0["kl"]))

    # design 6: a salvage whose union check is killed
    res, _ = stage(wd, {"U1": {"rounds": [R1, R2], "end": "kill", "kill_after": 1, "kill_union": True}}, pp=pp)
    a0 = res["record"]["per_array"][0]
    check("unioncut: the union check killed after a salvage: nothing (keep_why nothing, round_handed None), a time cut "
          "naming the check; post_s recorded",
          res["kept_routes"] is None and not a0["kept"] and a0["kl"]["keep_why"] == "nothing"
          and a0["kl"]["round_handed"] is None and a0["reasons"][:1] == ["time-cut"] and "check" in (a0["time_cut"] or "")
          and isinstance(a0["kl"]["post_s"], float), a0)

    # killed in the tail (every started round sealed): still the last round, phase tail
    res, _ = stage(wd, {"U1": {"rounds": [R1, R2], "end": "kill", "kill_after": 2, "kill_phase": "tail"}}, pp=pp)
    a0 = res["record"]["per_array"][0]
    check("tail: killed after round 2 finished: round 2 handed (5 slots), killed_in {2, tail}",
          a0["kl"]["round_handed"] == 2 and a0["kl"]["killed_in"] == {"round": 2, "phase": "tail"} and a0["slots"] == 5
          and a0["kept"], a0["kl"])
    return pp


def t_skip_and_fields(tmp, pp):
    R1, R2, R3 = round_spec(12.1, 8, work_s=95.0), round_spec(12.3, 5), round_spec(12.5, 7)
    wd = new_wd(tmp, "kl_f")
    # no-room stop (the planner ended with rc 0): kl.skipped is the planner's
    res, _ = stage(wd, {"U1": {"rounds": [R1, R2], "end": "no-room"}}, pp=pp)
    a0 = res["record"]["per_array"][0]
    check("skip: a no-room stop: kl.skipped = {round 3, now_s 30, est_s 12, deadline_s 40}, stop no-room, keep_why "
          "cut-kept, round_handed 2; reasons start cut-kept (no time-cut); time_cut names the stop",
          a0["kl"]["skipped"] == {"round": 3, "now_s": 30.0, "est_s": 12.0, "deadline_s": 40.0}
          and a0["kl"]["stop"] == "no-room" and a0["kl"]["keep_why"] == "cut-kept" and a0["kl"]["round_handed"] == 2
          and a0["reasons"][:1] == ["cut-kept"] and "time-cut" not in a0["reasons"]
          and (a0["time_cut"] or "").startswith("no room for round 3") and a0["kept"], a0)
    # natural end: skipped None, keep_why finished, the per-round record of an uncut array
    res, _ = stage(wd, {"U1": {"rounds": [R1, R2, R3]}}, pp=pp)
    a0 = res["record"]["per_array"][0]
    rr = a0["kl"]["rounds"]
    check("skip: a natural end: kl.skipped None (the skip did not fire), stop natural, keep_why finished, no time cut",
          a0["kl"]["skipped"] is None and a0["kl"]["stop"] == "natural" and a0["kl"]["keep_why"] == "finished"
          and not a0["time_cut"] and a0["reasons"] == [] and res["record"]["cut_kept"] == 0, a0)
    check("fields: an uncut array's per-round record: 3 rounds; plan_s, rust_s, work_s 95 / 40 / 40, work_share_s 90, "
          "limit_hit only in round 1 (the share; limit_hit_early in none), escapes realised 8 / 5 / 7",
          [r["round"] for r in rr] == [1, 2, 3] and [r["work_s"] for r in rr] == [95.0, 40.0, 40.0]
          and all(r["work_share_s"] == 90.0 for r in rr) and [r["limit_hit"] for r in rr] == [True, False, False]
          and [r["limit_hit_early"] for r in rr] == [False, False, False] and all(r["iters"] is None for r in rr)
          and [r["ok"] for r in rr] == [8, 5, 7] and [r["rust_s"] for r in rr] == [5.0, 5.0, 5.0]
          and all(r["plan_s"] == 0.5 for r in rr), rr)
    check("fields: kl keys and types: finished", kl_typed(a0["kl"]), a0["kl"])
    # cut-kept J1 (killed after round 1), then U1: kl_after J1; then a not-started array (no room left)
    wd2 = new_wd(tmp, "kl_f2", j1=True)
    J = [{"ball": 16, "net": 1, "layer": 0, "x": 31 * MM, "y": 6 * MM, "fid": 1, "side": "E", "order": 0},
         {"ball": 17, "net": 2, "layer": 1, "x": 31 * MM, "y": 7 * MM, "fid": 1, "side": "E", "order": 1}]
    JR = {"slots": J, "served": [], "sigma": 0, "rust_s": 3.0, "work": 10.0, "share": 90.0}
    res, _ = stage(wd2, {"J1": {"rounds": [JR, JR], "end": "kill", "kill_after": 1}, "U1": {"rounds": [R1]}}, pp=pp)
    rows = res["record"]["per_array"]
    check("fields: J1 cut-kept, U1 after it gets kl_after J1 (J1 itself has none)",
          [r["ref"] for r in rows] == ["J1", "U1"] and rows[0]["kl"]["keep_why"] == "cut-kept"
          and "kl_after" not in rows[0] and rows[1].get("kl_after") == "J1", rows)
    check("fields: kl keys and types: cut-kept", kl_typed(rows[0]["kl"]), rows[0]["kl"])
    # a J1 child that sleeps its whole (reserved) room: U1 then has no room and is not started
    res, _ = stage(wd2, {"J1": {"rounds": [JR, JR], "end": "kill", "kill_after": 1, "sleep": True},
                         "U1": {"rounds": [R1]}}, pp=pp, limit=8)
    rows = res["record"]["per_array"]
    check("fields: a not-started array: kl stop not-started, keep_why nothing, kl_after J1; types hold",
          rows[1]["reasons"] == ["time-cut"] and rows[1]["kl"]["stop"] == "not-started"
          and rows[1]["kl"]["keep_why"] == "nothing" and rows[1].get("kl_after") == "J1" and kl_typed(rows[1]["kl"]), rows[1])
    res, _ = stage(wd, {"U1": {"rounds": [R1, R2], "end": "kill", "kill_after": 0}}, pp=pp)
    check("fields: kl keys and types: nothing", kl_typed(res["record"]["per_array"][0]["kl"]),
          res["record"]["per_array"][0]["kl"])
    rec = res["record"]
    check("fields: the record: keeplast true, kl_reserve_s 20, cut_kept 0, cut_kept_arrays [], kl_load {start, end}",
          rec.get("keeplast") is True and rec.get("kl_reserve_s") == 20.0 and rec.get("cut_kept") == 0
          and rec.get("cut_kept_arrays") == [] and set(rec.get("kl_load") or {}) == {"start", "end"}, rec)
    # run_stage: the short per_array carries kl and kl_after; the stage record the KEEPLAST keys
    fake = KeepRunner({"J1": {"rounds": [JR, JR], "end": "kill", "kill_after": 1}, "U1": {"rounds": [R1]}})
    real = S.run_child
    S.run_child = fake
    try:
        st = S.run_stage(wd2, os.path.join(wd2, "board.pcbr"), "C:\\x\\pcbr.exe", dict(os.environ), pre=pp, see=True,
                         keeplast=True)
        st0 = S.run_stage(wd2, os.path.join(wd2, "board.pcbr"), "C:\\x\\pcbr.exe", dict(os.environ), pre=pp, see=True)
    finally:
        S.run_child = real
    check("fields: run_stage(keeplast=True): ok; short per_array has kl (both rows) and kl_after (U1); record keeplast, "
          "cut_kept 1, cut_kept_arrays [J1], kl_reserve_s, kl_load",
          st["ok"] and all(kl_typed(a.get("kl")) for a in st["per_array"]) and st["per_array"][1].get("kl_after") == "J1"
          and st.get("keeplast") is True and st.get("cut_kept") == 1 and st.get("cut_kept_arrays") == ["J1"]
          and "kl_reserve_s" in st and "kl_load" in st, st)
    check("fields: run_stage off: no kl, kl_after, keeplast or cut_kept key anywhere", st0["ok"]
          and not has_key(st0, {"kl", "kl_after", "keeplast", "cut_kept", "cut_kept_arrays", "kl_load"}), st0)


def t_reserve(tmp, pp):
    wd = new_wd(tmp, "kl_res")
    for room, want in ((100.0, 80.0), (22.0, 16.5)):
        res, fake = stage(wd, {"U1": {"rounds": [round_spec()]}}, pp=pp, limit=room)
        to = dict((k, v) for k, v in fake.timeouts)
        a0 = res["record"]["per_array"][0]
        argv = [c_[0] for c_ in fake.calls if any(os.path.basename(str(x)) == "plan_escape.py" for x in c_[0])][0]
        dl = float(argv[argv.index("--keeplast") + 1])
        check("reserve: room %g -> the planner's timeout %.2f (want %g), --keeplast = its deadline; the union check's "
              "timeout is the full stage room (%.2f)" % (room, to["plan"], want, to.get("check:union.routes", -1)),
              abs(to["plan"] - want) < 0.5 and abs(a0["kl"]["child_room_s"] - want) < 0.5
              and abs(a0["kl"]["reserve_s"] - (room - want)) < 0.01 and abs((dl - time.time()) - want) < 2.0
              and to.get("check:union.routes", 0) > want + (room - want) * 0.5, (to, a0["kl"]))


def t_dest(tmp, pp):
    wd = new_wd(tmp, "kl_dest")
    R1, R2 = round_spec(12.1, 8), round_spec(12.3, 5)
    res, fake = stage(wd, {"U1": {"rounds": [R1, R2], "end": "kill", "kill_after": 1}}, pp=pp,
                      dest={"parts": "zone,side", "tune": {}})
    a0 = res["record"]["per_array"][0]
    check("dest: DEST on with a salvage: no error, row.dest.plan [] and constants None, round 1 kept",
          a0["kept"] and a0.get("dest", {}).get("plan") == [] and a0["dest"].get("constants") is None
          and "error" not in a0["reasons"] and all(c_[1].get("PCBR_ESC_DEST") == "zone,side" for c_ in fake.calls), a0)
    # an invariant fallback after a salvage withdraws the hand-over: kl.handed 0, withdrawn
    only_p = os.path.join(tmp, "kl_only.txt")
    S.write_only(only_p, S.only_full(S.scan_board(os.path.join(wd, "board.pcbr"))))
    fake = KeepRunner({"U1": {"rounds": [R1, R2], "end": "kill", "kill_after": 1}})
    inv0, real = S.invariant_restore, S.run_child
    S.run_child = fake
    S.invariant_restore = lambda *a, **k: ({"checked": True, "zone_nets": 1, "violations": [{"net": 9, "name": "GND",
                                                                                              "listed": 2, "case": "anchor"}],
                                            "restored": [], "final_violations": [{"net": 9, "name": "GND", "listed": 2,
                                                                                  "case": "anchor"}],
                                            "action": "fallback", "fallback_case": "violated after the restore"}, None, None)
    try:
        sf = S.run_stage(wd, os.path.join(wd, "board.pcbr"), "C:\\x\\pcbr.exe", dict(os.environ), pre=pp, only=only_p,
                         see=True, keeplast=True)
    finally:
        S.run_child = real
        S.invariant_restore = inv0
    a0 = sf["per_array"][0]
    check("dest: an invariant fallback after a salvage: kl.handed 0, withdrawn, handed_before 8 slots; nothing handed",
          sf["ok"] and sf.get("fallback_reason") == "invariant" and a0["kl"]["handed"] == {"slots": 0, "served": 0}
          and a0["kl"].get("withdrawn") is True and a0["kl"]["handed_before"]["slots"] == 8 and not sf["files"]["pre_s3"],
          sf)


# ------------------------------------------------------------------------------------------------ slow kill (乙-1)

class SlowRunner(KeepRunner):
    """KeepRunner on a fake stage clock (the stage module's `time` patched to clk): a child killed at its timeout
    returns kill_s later on the clock (a slow kill, as Windows taskkill + wait; 0 = at once, as Linux); each check
    child takes check_s of the clock, and one whose timeout is shorter is killed at its timeout (then kill_s more)."""

    def __init__(self, cfg, clk, kill_s=0.0, check_s=0.0):
        super().__init__(cfg)
        self.clk, self.kill_s, self.check_s = clk, kill_s, check_s

    def __call__(self, cmd, env, timeout, log_path):
        names = [os.path.basename(str(c)).lower() for c in cmd]
        planner = "plan_escape.py" in names
        if not planner and cmd[1] == "check" and self.check_s:
            if self.check_s >= timeout:
                S.leak_guard(cmd, env)
                self.calls.append((list(cmd), dict(env)))
                self.timeouts.append((cmd[1] + ":" + os.path.basename(str(cmd[3])), timeout))
                self.clk.t += timeout + self.kill_s
                return -9, timeout + self.kill_s, True
            self.clk.t += self.check_s
        rc, dt, to = super().__call__(cmd, env, timeout, log_path)
        if planner and to:
            self.clk.t += timeout + self.kill_s
            dt = timeout + self.kill_s
        return rc, dt, to


def stage_clk(wd, cfg, kill_s=0.0, check_s=0.0, on=True, mod=None, limit=100.0, pp=None, t0=1000.0):
    """run_escfirst as stage(), on a fake clock starting at t0 (exact arithmetic) with SlowRunner(cfg, kill_s, check_s);
    returns (result, fake, clk)."""
    mod = mod or S
    testkeep.rmtree(os.path.join(wd, "s1e"), ignore_errors=True)
    clk = Clock(t0)
    fake = SlowRunner(cfg, clk, kill_s, check_s)
    real_rc, real_t = mod.run_child, mod.time
    mod.run_child, mod.time = fake, clk
    try:
        k_ = {"see": True, **({"keeplast": True} if on else {})}
        res = mod.run_escfirst(wd, exe="C:\\x\\pcbr.exe", stage_limit_s=limit, pre=pp, **k_)
    finally:
        mod.run_child, mod.time = real_rc, real_t
    return res, fake, clk


def t_slowkill(tmp, pp, base_py=None):
    """乙-1: room 100 s -> reserve 20 s, planner child deadline 80 s, post room needed min(5, 0.5 x 20) = 5 s."""
    R1, R2 = round_spec(12.1, 8), round_spec(12.3, 5)
    wd = new_wd(tmp, "kl_slow")
    stage(wd, {"U1": {"rounds": [R1]}}, on=True, pp=pp)
    hb_n = hand_bytes(wd)          # the config ending normally after round 1
    cfg = {"U1": {"rounds": [R1, R2], "end": "kill", "kill_after": 1}}
    checks = lambda f: [c_[0][1] + ":" + os.path.basename(str(c_[0][3])) for c_ in f.calls  # noqa: E731
                        if not any(os.path.basename(str(x)) == "plan_escape.py" for x in c_[0])]
    # a fast kill (as Linux): the salvage as before
    res, fake, clk = stage_clk(wd, cfg, kill_s=0.0, pp=pp)
    a0 = res["record"]["per_array"][0]
    check("slowkill: a fast kill (0 s past the child deadline, as on the box): round 1 salvaged and kept, the hand-over "
          "= the config ending after round 1; kl.kill_s 0, not_started [], no error; both checks run",
          a0["kept"] and a0["kl"]["round_handed"] == 1 and a0["kl"]["kill_s"] == 0.0 and a0["kl"]["not_started"] == []
          and a0["kl"]["error"] is None and hand_bytes(wd) == hb_n
          and checks(fake) == ["check:pre.routes", "check:union.routes"], (a0["kl"], checks(fake)))
    # the builder's Windows kill: 52 s, back at deadline + 32 s
    res, fake, clk = stage_clk(wd, cfg, kill_s=52.0, check_s=3.0, pp=pp)
    a0 = res["record"]["per_array"][0]
    check("slowkill: a 52 s kill (back at deadline + 32 s): no salvage, no check child started; kl.error 'no post room', "
          "keep_why nothing, stop killed, kill_s 52; reasons as a plain cut; the stage ends at the kill's return "
          "(%.1f s after its start, one kill)" % (clk.t - 1000.0),
          res["kept_routes"] is None and not a0["kept"] and checks(fake) == [] and a0["kl"]["kill_s"] == 52.0
          and (a0["kl"]["error"] or "").startswith("no post room") and a0["kl"]["keep_why"] == "nothing"
          and a0["kl"]["stop"] == "killed" and a0["kl"]["round_handed"] is None and a0["kl"]["not_started"] == []
          and a0["reasons"] == ["time-cut", "planner-rc-9"] and abs(clk.t - 1132.0) < 1e-6, (a0, checks(fake), clk.t))
    t_on = clk.t
    res, fake, clk = stage_clk(wd, cfg, kill_s=52.0, check_s=3.0, on=False, pp=pp)
    check("slowkill: the switch-off run with the same 52 s kill ends later (deadline + 52 s = %.1f s) than the on run "
          "(%.1f s): the switch costs no time" % (clk.t - 1000.0, t_on - 1000.0), t_on <= clk.t and checks(fake) == [],
          (t_on, clk.t))
    # the boundary: a 15 s kill leaves 5 s (salvage), a 16 s kill 4 s (none)
    res15, f15, _ = stage_clk(wd, cfg, kill_s=15.0, pp=pp)
    hb15 = hand_bytes(wd)
    res16, f16, _ = stage_clk(wd, cfg, kill_s=16.0, pp=pp)
    a15, a16 = res15["record"]["per_array"][0], res16["record"]["per_array"][0]
    check("slowkill: the post-room bound: a 15 s kill leaves 5.0 s = the bound -> salvaged, kept, the same hand-over; a "
          "16 s kill leaves 4.0 s -> no post room, nothing, no check started",
          a15["kept"] and a15["kl"]["round_handed"] == 1 and hb15 == hb_n and a15["kl"]["kill_s"] == 15.0
          and not a16["kept"] and res16["kept_routes"] is None and (a16["kl"]["error"] or "").startswith("no post room")
          and checks(f16) == [], (a15["kl"], a16["kl"]))
    # the checks still complete after a slow kill that leaves room: 10 s left, 2 s per check
    res, fake, clk = stage_clk(wd, cfg, kill_s=10.0, check_s=2.0, pp=pp)
    a0 = res["record"]["per_array"][0]
    to = dict(fake.timeouts)
    check("slowkill: a 10 s kill leaves 10 s; the checks (2 s each) complete: round 1 kept, the same hand-over, the "
          "union check's timeout 8 s (the room left); keep_why cut-kept, reasons time-cut (the kill) as any salvage",
          a0["kept"] and hand_bytes(wd) == hb_n and abs(to.get("check:pre.routes", 0) - 10.0) < 1e-6
          and abs(to.get("check:union.routes", 0) - 8.0) < 1e-6 and a0["kl"]["not_started"] == []
          and "time-cut" in a0["reasons"] and a0["kl"]["keep_why"] == "cut-kept", (a0, to))
    # the bounded wait: 8 s left, the baseline check needs 9 s: it is killed at the deadline; the union check is then
    # not started (no room), so no second kill
    res, fake, clk = stage_clk(wd, cfg, kill_s=12.0, check_s=9.0, pp=pp)
    a0 = res["record"]["per_array"][0]
    check("slowkill: a 12 s kill leaves 8 s; check-base (9 s) killed at the deadline; the union check not started "
          "(kl.not_started [check], no process); nothing kept; time cut naming check-base and check; the stage ends after "
          "that one check kill (deadline + 12 s)",
          checks(fake) == ["check:pre.routes"] and a0["kl"]["not_started"] == ["check"] and not a0["kept"]
          and res["kept_routes"] is None and a0["kl"]["keep_why"] == "nothing" and a0["reasons"][:1] == ["time-cut"]
          and "check-base,check" in (a0["time_cut"] or "") and abs(clk.t - 1112.0) < 1e-6, (a0, checks(fake), clk.t))
    check("slowkill: kl keys and types after a refused salvage and a not-started child", kl_typed(a16["kl"])
          and kl_typed(a0["kl"]), (a16["kl"], a0["kl"]))
    if base_py:
        # off on the same slow-kill fakes and clock: every stage file and escfirst.json = 9e5c0a1's
        Sb = load_base(base_py, "s1_escape")
        for nm, cfg_, ks, cs in (("a 52 s kill", cfg, 52.0, 3.0), ("a 12 s kill, 9 s checks", cfg, 12.0, 9.0),
                                 ("no kill, 2 s checks", {"U1": {"rounds": [R1]}}, 0.0, 2.0)):
            stage_clk(wd, cfg_, kill_s=ks, check_s=cs, on=False, pp=pp)
            t_new = tree(os.path.join(wd, "s1e"), skip=("escfirst.json", "s1e.log"))
            j_new = json.load(open(os.path.join(wd, "s1e", "escfirst.json"), encoding="utf-8"))
            stage_clk(wd, cfg_, kill_s=ks, check_s=cs, on=False, pp=pp, mod=Sb)
            t_b = tree(os.path.join(wd, "s1e"), skip=("escfirst.json", "s1e.log"))
            j_b = json.load(open(os.path.join(wd, "s1e", "escfirst.json"), encoding="utf-8"))
            diff = sorted(set(t_new) ^ set(t_b)) + [r for r in t_new if r in t_b and t_new[r] != t_b[r]]
            jb = norm(j_b, (os.path.abspath(base_py), HERE))
            check("slowkill: off (%s, fake clock): every stage file byte-equal to 9e5c0a1's (%d files), escfirst.json "
                  "equal (wall seconds included)" % (nm, len(t_new)),
                  not diff and norm(j_new) == jb and not has_key(j_new, {"kl", "keeplast"}),
                  (diff, T_first_diff(norm(j_new), jb)))


# ------------------------------------------------------------------------------------------------ limit_hit (乙-3)

def t_limit(tmp, pp):
    """乙-3: limit_hit is true whenever the realiser stopped on its work budget, the negotiation's early stop at 3/4
    of the share included (escape.rs: break when work > soft_w = w + (share - w) x 3 / 4, never in iteration 1)."""
    row = {"plan_s": 1.0, "rust_s": 2.0, "peak_mb": 1, "failed": 0}

    def rec(*arrs):
        rep = {"arrays": {k: {kk: str(vv) for kk, vv in a.items()} for k, a in enumerate(arrs)}, "esc": {}, "via": {},
               "result": None}
        r = P.kl_round_rec(1, row, rep, [], 0.0)
        return r["limit_hit"], r["limit_hit_early"]
    w90 = int(90 * W)
    cases = [("early stop: work 70 / 90 s, iters 12", [{"work": int(70 * W), "work_share": w90, "iters": 12}], (True, True)),
             ("the share: work 95 / 90 s", [{"work": int(95 * W), "work_share": w90, "iters": 60}], (True, False)),
             ("under 3/4: work 60 / 90 s, iters 60", [{"work": int(60 * W), "work_share": w90, "iters": 60}], (False, False)),
             ("exactly 3/4 (3000 / 4000 units): no stop can give it", [{"work": 3000, "work_share": 4000, "iters": 9}],
              (False, False)),
             ("just over 3/4 (3001 / 4000)", [{"work": 3001, "work_share": 4000, "iters": 9}], (True, True)),
             ("iters 1 (negotiation ended in its first iteration: work = w there)",
              [{"work": int(70 * W), "work_share": w90, "iters": 1}], (False, False)),
             ("no iters token (cannot be ruled out)", [{"work": int(70 * W), "work_share": w90}], (True, True)),
             ("two ARRAYs, the second early", [{"work": 10, "work_share": 100, "iters": 3},
                                               {"work": 80, "work_share": 100, "iters": 3}], (True, True))]
    got = [(nm, rec(*a), want) for nm, a, want in cases]
    check("limit: kl_round_rec's limit_hit / limit_hit_early on %d reports (early stop, share, under 3/4, the 3/4 "
          "boundary, iters 1, no token, two ARRAYs)" % len(cases), all(g == w for _, g, w in got),
          [(nm, g, w) for nm, g, w in got if g != w])
    # every early stop escape.rs can make is flagged: w0 (work after the first searches) <= share, the break at some
    # work > soft_w, then any final work up to the share (repair stops past it: limit_hit by the share)
    miss, n_try = [], 0
    for share in (4000, 4001, 4003, w90):
        for w0 in sorted({0, 1, share // 3, share // 2, (3 * share) // 4, share - 1, share}):
            soft = w0 + (share - w0) * 3 // 4
            for wn in (soft + 1, soft + 2):
                for wf in sorted({wn, (wn + share) // 2, share, share + 1}):
                    if wf < wn:
                        continue
                    n_try += 1
                    if rec({"work": wf, "work_share": share, "iters": 2})[0] is not True:
                        miss.append((share, w0, wn, wf))
    check("limit: every negotiation early stop escape.rs can make gives limit_hit true (soft_w = w + (share - w) x 3 / 4, "
          "the break at work > soft_w, any final work after it: %d cases over 4 shares)" % n_try, not miss and n_try > 50,
          miss[:5])
    r = P.kl_round_rec(1, row, {"arrays": {0: {"work": "5", "work_share": "9", "iters": "12", "searches": "340",
                                               "repaired": "3"}}, "esc": {}, "via": {}, "result": None}, [], 0.0)
    check("limit: the marker records iters / searches / repaired from the ARRAY line (12 / 340 / 3)",
          (r["iters"], r["searches"], r["repaired"]) == (12, 340, 3), r)
    # through the stage: a round work-stopped early in negotiation reads limit_hit true; record only
    wd = new_wd(tmp, "kl_limit")
    stage(wd, {"U1": {"rounds": [round_spec(12.1, 8, work_s=40.0, iters=12)]}}, pp=pp)
    hb40 = hand_bytes(wd)
    res, _ = stage(wd, {"U1": {"rounds": [round_spec(12.1, 8, work_s=70.0, iters=12)]}}, pp=pp)
    r0 = res["record"]["per_array"][0]["kl"]["rounds"][0]
    check("limit: the stage row of a round at 70 / 90 work-s with 12 negotiation iterations: limit_hit true, "
          "limit_hit_early true, iters 12, searches 120, repaired 1; the hand-over = the same round at 40 / 90 (record only)",
          r0["limit_hit"] is True and r0["limit_hit_early"] is True and (r0["iters"], r0["searches"], r0["repaired"])
          == (12, 120, 1) and hand_bytes(wd) == hb40, r0)


# ------------------------------------------------------------------------------------------------ off identity

def load_base(base_py, name):
    spec = importlib.util.spec_from_file_location(name + "_9e5c0a1", os.path.join(base_py, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    sys.path.insert(0, base_py)
    try:
        spec.loader.exec_module(m)
    finally:
        sys.path.remove(base_py)
    return m


def tree(d, skip=()):
    out = {}
    for root, _, fs in os.walk(d):
        for f in fs:
            p = os.path.join(root, f)
            rel = os.path.relpath(p, d)
            if os.path.basename(rel) not in skip:
                out[rel] = open(p, "rb").read()
    return out


def t_off(tmp, pp, base_py=None):
    wd = new_wd(tmp, "kl_off")
    R1, R2 = round_spec(12.1, 8), round_spec(12.3, 5, sigma=2)
    cfgs = [("kept", {"U1": {"rounds": [R1]}}, False), ("two rounds, ball", {"U1": {"rounds": [R1, R2]}}, True),
            ("killed after round 1", {"U1": {"rounds": [R1, R2], "end": "kill", "kill_after": 1}}, True),
            ("killed in round 1", {"U1": {"rounds": [R1], "end": "kill", "kill_after": 0}}, False)]
    Sb = load_base(base_py, "s1_escape") if base_py else None
    for nm, cfg, ball in cfgs:
        res, fake = stage(wd, cfg, on=False, pp=pp, ball=ball)
        t_new = tree(os.path.join(wd, "s1e"), skip=("escfirst.json", "s1e.log"))
        j_new = json.load(open(os.path.join(wd, "s1e", "escfirst.json"), encoding="utf-8"))
        argv = [str(a) for c_ in fake.calls for a in c_[0]]
        check("off (%s): no --keeplast in any argv, no kl dir, no kl / keeplast key in escfirst.json" % nm,
              "--keeplast" not in argv and not any(os.path.basename(os.path.dirname(os.path.join(wd, "s1e", r))) == "kl"
                                                  or "%skl%s" % (os.sep, os.sep) in r for r in t_new)
              and not has_key(j_new, {"kl", "kl_after", "keeplast", "cut_kept", "cut_kept_arrays", "kl_load",
                                      "kl_reserve_s"}), sorted(t_new))
        if Sb is None:
            continue
        res_b, _ = stage(wd, cfg, on=False, pp=pp, ball=ball, mod=Sb)
        t_b = tree(os.path.join(wd, "s1e"), skip=("escfirst.json", "s1e.log"))
        j_b = json.load(open(os.path.join(wd, "s1e", "escfirst.json"), encoding="utf-8"))
        diff = sorted(set(t_new) ^ set(t_b)) + [r for r in t_new if r in t_b and t_new[r] != t_b[r]]
        check("off (%s): every stage file byte-equal to 9e5c0a1's (%d files)" % (nm, len(t_new)), not diff, diff)
        jn = norm(j_new)
        jb = norm(j_b, (os.path.abspath(base_py), HERE))   # the base planner's path in the children's argv
        check("off (%s): escfirst.json equal to 9e5c0a1's but wall seconds (and the planner's path)" % nm, jn == jb,
              T_first_diff(jn, jb))
    # the planner: rows.json without --keeplast = 9e5c0a1's planner on the same fakes and clock
    if base_py:
        Pb = load_base(base_py, "plan_escape")
        o_new = run_rounds(tmp, P, "off_new", None)
        o_b = run_rounds(tmp, Pb, "off_base", None)
        check("off: the planner's rows.json without --keeplast byte-equal to 9e5c0a1's; same files, no kl dir",
              o_new["rows_bytes"] == o_b["rows_bytes"] and o_new["files"] == o_b["files"] and "kl" not in o_new["files"],
              (o_new["files"], o_b["files"]))


def T_first_diff(a, b, path=""):
    if type(a) != type(b):
        return (path, a, b)
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return (path + "/" + k, a.get(k), b.get(k))
            d = T_first_diff(a[k], b[k], path + "/" + k)
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return (path, len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            d = T_first_diff(x, y, "%s[%d]" % (path, i))
            if d:
                return d
        return None
    return None if a == b else (path, a, b)


# ------------------------------------------------------------------------------------------------ planner rounds

class Clock:
    """A fake clock for plan_escape: time() is set by the fake realiser (10 s per realisation)."""

    def __init__(self, t0):
        self.t = t0

    def time(self):
        return self.t

    def __getattr__(self, k):
        return getattr(time, k)


def run_rounds(tmp, mod, name, deadline_s, t0=1000.0, rust=10.0):
    """mod.run_board on the 5 x 5 board, 3 rounds max, a fake realiser that takes `rust` s of the fake clock and fails
    the first ESC record of each plan (the loop goes on); deadline_s after t0 = --keeplast (None: off)."""
    d = os.path.join(tmp, "kl_rounds_" + name)
    testkeep.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(d, "board"))
    bp, _ = TS.board5(os.path.join(d, "board", "board.pcbr"))
    clk = Clock(t0)
    calls = []

    def fake(cmd, log, mem_limit_gb=6.0, timeout=900):
        calls.append(list(cmd))
        if cmd[1] == "escape":
            out, rp = cmd[4], cmd[cmd.index("--report") + 1]
            esc = [ln.split() for ln in open(cmd[3], encoding="ascii") if ln.startswith("ESC ")]
            pcbr_io.write_routes(out, {"stage": "escape", "tracks": [], "vias": [], "open": [], "stats": {}},
                                 pcbr_io.fnv1a64_file(cmd[2]))
            with open(rp, "w") as f:
                f.write("ESCRES 1\n" + "".join("ESC %s %s %s\n" % (t[1], t[2], "fail route 0" if k == 0 else "ok 0 1")
                                               for k, t in enumerate(esc))
                        + "ARRAY 0 escapes=%d ok=%d failed=1 work=%d work_share=%d wall_stop=0 seconds=0\nRESULT x\nEND\n"
                        % (len(esc), len(esc) - 1, int(30 * W), int(90 * W)))
            clk.t += rust
            return 1, "", 0
        if cmd[1] == "check":
            with open(cmd[cmd.index("--report") + 1], "w") as f:
                f.write("RESULT x\n")
            return 0, "", 0
        raise AssertionError(cmd)
    real_rc, real_t = mod.run_child, mod.time
    mod.run_child, mod.time = fake, clk
    out = os.path.join(d, "out")
    try:
        kw = {} if deadline_s is None else {"keeplast": t0 + deadline_s}
        summ, rows = mod.run_board(os.path.dirname(bp), out, exe="C:\\x\\pcbr.exe", time_limit=90.0, max_rounds=3, **kw)
    finally:
        mod.run_child, mod.time = real_rc, real_t
    rj = os.path.join(out, "rows.json")
    return {"summ": summ, "rows": rows, "rows_bytes": open(rj, "rb").read(), "out": out,
            "files": sorted(x for x in os.listdir(out) if x not in ("plan_escape.log", "cache_board.pkl")),
            "kl": S.kl_read(out), "esc": [c for c in calls if c[1] == "escape"]}


def t_rounds(tmp):
    near = run_rounds(tmp, P, "near", 25.0)
    far = run_rounds(tmp, P, "far", 1000.0)
    off = run_rounds(tmp, P, "off", None)
    kn, kf = near["kl"], far["kl"]
    check("rounds: the far deadline and the off run realise 3 rounds (one escape fails every round: the loop goes on)",
          len(far["summ"]["rounds"]) == 3 and len(off["summ"]["rounds"]) == 3, (far["summ"]["rounds"], off["summ"]["rounds"]))
    check("rounds: deadline 25 s, realise 10 s: 2 rounds; stop no-room; skipped {round 3, now 20, est 8, deadline 25}; "
          "kl\\skip.json the same",
          len(near["summ"]["rounds"]) == 2 and near["summ"]["keeplast"]["stop"] == "no-room"
          and near["summ"]["keeplast"]["skipped"] == {"round": 3, "now_s": 20.0, "est_s": 8.0, "deadline_s": 25.0}
          and kn["skip"] == near["summ"]["keeplast"]["skipped"], near["summ"].get("keeplast"))
    check("rounds: marker 2 verifies (sealed 2), kl\\r1\\ removed, r1.json and r2.json kept, start / realise files of "
          "rounds 1-2, no round 3 start file",
          kn["sealed"] == 2 and kn["started"] == 2 and kn["realising"] == 2 and len(kn["markers"]) == 2
          and not os.path.isdir(os.path.join(near["out"], "kl", "r1")) and os.path.isdir(os.path.join(near["out"], "kl", "r2")),
          kn)
    m2 = kn["markers"][-1] if kn["markers"] else {}
    check("rounds: marker 2's record: rust_s 10, work_s 30, work_share_s 90, limit_hit false, failed 1, ok = escapes - 1, "
          "t_end_s 20, rows [{aid 0, ref U1, sigma 1}]",
          m2.get("rust_s") == 10.0 and m2.get("work_s") == 30.0 and m2.get("work_share_s") == 90.0
          and m2.get("limit_hit") is False and m2.get("failed") == 1 and m2.get("ok") == m2.get("escapes", 0) - 1
          and m2.get("t_end_s") == 20.0 and m2.get("rows") == [{"aid": 0, "ref": "U1", "sigma": 1}], m2)
    check("rounds: the sealed round 2 = the live files of the run's end (the no-room stop keeps the last round)",
          all(open(os.path.join(near["out"], "kl", "r2", f), "rb").read() == open(os.path.join(near["out"], f), "rb").read()
              for f in P.KL_FILES))
    check("rounds: deadline far: 3 rounds, stop natural, skipped None; sealed 3",
          far["summ"]["keeplast"]["stop"] == "natural" and far["summ"]["keeplast"]["skipped"] is None and kf["sealed"] == 3,
          far["summ"].get("keeplast"))
    jf, jo = json.loads(far["rows_bytes"]), json.loads(off["rows_bytes"])
    jf["summary"].pop("keeplast", None)
    check("rounds: rows.json of the far run = the off run's except summary.keeplast; the off run has no kl dir and no "
          "summary.keeplast", jf == jo and "kl" not in off["files"] and "keeplast" not in json.loads(off["rows_bytes"])["summary"],
          T_first_diff(jf, jo))
    # the boundary: after round 2 at 20 s, 20 + 0.8 x 10 = 28: deadline 28 starts round 3, 27.9 does not
    b28, b279 = run_rounds(tmp, P, "b28", 28.0), run_rounds(tmp, P, "b279", 27.9)
    check("rounds: the lower bound: deadline 28.0 (= now + 0.8 x realise) starts round 3; 27.9 skips it",
          len(b28["summ"]["rounds"]) == 3 and b28["summ"]["keeplast"]["skipped"] is None
          and len(b279["summ"]["rounds"]) == 2 and b279["summ"]["keeplast"]["skipped"]["round"] == 3,
          (b28["summ"]["keeplast"], b279["summ"]["keeplast"]))
    check("rounds: the planner's CLI passes --keeplast as a float only when given",
          '**({"keeplast": float(opts["keeplast"])} if "keeplast" in opts else {})' in open(P.__file__, encoding="utf-8").read())


# ------------------------------------------------------------------------------------------------ pipeline

def t_pipeline(base_py=None):
    src = open(os.path.join(HERE, "pipeline.py"), encoding="utf-8").read()
    i0 = src.index("sige = (")
    blk = src[i0:src.index("if fresh(\"S1e\", sige", i0)]
    line = [ln.strip() for ln in src.splitlines() if ln.strip().startswith("s1e_kl = ")]
    check("sige: PCBR_S1E_KEEPLAST=1 read in the S1e block, on only with SEE and no PAIRFIRST planner board",
          line == ['s1e_kl = os.environ.get("PCBR_S1E_KEEPLAST", "").strip() == "1" and s1e_see and s1d_planner is None'],
          line)

    class _Os:
        def __init__(self, env):
            self.environ = env
    rhs = line[0][len("s1e_kl = "):] if line else "None"
    ev = lambda env, see, pl: eval(rhs, {"os": _Os(env)}, {"s1e_see": see, "s1d_planner": pl})  # noqa: E731
    check("sige: s1e_kl: on with KEEPLAST=1 + SEE; off unset, 0, without SEE, or with a PAIRFIRST planner board",
          ev({"PCBR_S1E_KEEPLAST": "1"}, True, None) is True and not ev({}, True, None)
          and not ev({"PCBR_S1E_KEEPLAST": "0"}, True, None) and not ev({"PCBR_S1E_KEEPLAST": "1"}, False, None)
          and not ev({"PCBR_S1E_KEEPLAST": "1"}, True, "x.pcbr"))
    flat = lambda s: " ".join(s.split())  # noqa: E731
    # H-int v1 (design\H_INT_V1_BUILD.md): the UNITS and ARRAYS_ROBUST lines' terms sit between the DEST term and the
    # keeplast term ('' when their switches are off); the anchors below are read with those terms taken out
    others = (" + s1_escape.units_sig(s1e_units)", " + _arrays_sig()", " + s1_escape.robust_sig(s1e_robust)")

    def no_others(s):
        s = flat(s)
        for t_ in others:
            s = s.replace(t_, "", 1)
        return s
    check("sige: |keeplast only under s1e_kl, after the DEST term and before _drcfix_sig() (H-int v1: the UNITS / "
          "ARRAYS_ROBUST terms taken out); keeplast=True to run_stage "
          "only then; an inert KEEPLAST=1 is marked meta['s1e']['keeplast'] = 'inert' (no token)",
          's1_escape.dest_sig(s1e_dest) + ("|keeplast" if s1e_kl else "") + _drcfix_sig()' in no_others(blk)
          and src.count('("|keeplast" if s1e_kl else "")') == 1
          and src.count('**({"keeplast": True} if s1e_kl else {})') == 1 and 'meta["s1e"]["keeplast"] = "inert"' in src, blk)
    if base_py:
        import re
        bsrc = open(os.path.join(base_py, "pipeline.py"), encoding="utf-8").read()
        b0 = bsrc.index("sige = (")
        bblk = bsrc[b0:bsrc.index("if fresh(\"S1e\", sige", b0)]
        check("sige: the expression without the keeplast term (and H-int v1's UNITS / ARRAYS_ROBUST terms) is 9e5c0a1's, "
              "token for token",
              no_others(flat(blk).replace(' + ("|keeplast" if s1e_kl else "")', "")) == flat(bblk), (blk, bblk))
        i1 = src.index("rece = s1_escape.run_stage(")
        rs = src[i1:src.index('mark("S1e", sige', i1)]
        j1 = bsrc.index("rece = s1_escape.run_stage(")
        brs = bsrc[j1:bsrc.index('mark("S1e", sige', j1)]
        # H-int v1: the UNITS / ARRAYS_ROBUST lines' arguments taken out too
        rs_ = rs
        for pat in (r',\s*\*\*\(\{"keeplast": True\} if s1e_kl else \{\}\)',
                    r',\s*\*\*\(\{"units_mode": s1e_units\} if s1e_units else \{\}\)',
                    r',\s*\*\*\(\{"robust": True\} if s1e_robust else \{\}\)'):
            rs_ = re.sub(pat, "", rs_)
        check("sige: the run_stage call without the keeplast argument (and H-int v1's units_mode / robust ones) is "
              "9e5c0a1's", flat(rs_) == flat(brs), (rs, brs))
    check("sige: the existing S1e tests' anchors hold (s1p_sig + MODE_SIG, |served, |see, |ball)",
          "s1p_sig + MODE_SIG" in blk and '("|see" if s1e_see else "")' in blk and '("|ball" if s1e_ball else "")' in blk)


def main(argv):
    opts = {}
    i = 1
    while i < len(argv):
        opts[argv[i][2:]] = argv[i + 1]
        i += 2
    testkeep.start("test_s1e_keeplast", opts.get("tmp"))
    tmp = opts.get("tmp") or os.path.join(HERE, "_tmp_s1e_keeplast")
    os.makedirs(tmp, exist_ok=True)
    base = opts.get("base")
    t_seal(tmp)
    pp = t_killed(tmp)
    t_skip_and_fields(tmp, pp)
    t_reserve(tmp, pp)
    t_dest(tmp, pp)
    t_slowkill(tmp, pp, base)
    t_limit(tmp, pp)
    t_off(tmp, pp, base)
    t_rounds(tmp)
    t_pipeline(base)
    n_ok = sum(1 for _, ok in T.RESULTS if ok)
    print("RESULT %d of %d passed" % (n_ok, len(T.RESULTS)))
    return 0 if n_ok == len(T.RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
