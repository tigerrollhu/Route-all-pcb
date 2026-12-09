"""Tests of G_SEED's inherit (py\\pipeline.py _inherit_pre_s3, _seed_need_s, _seed_plan). Light: Python only, no exe.

  python -I test_g_seed.py

  inherit   S1p's four files and the S1e stage dir land in the candidate dir with the baseline's size and mtime (so the
            stage signatures match), escfirst.json's absolute paths point into the candidate dir, stages.json gets S1p
            and S1e at 0 s marked inherited, S1e's outputs() all exist in the candidate dir;
  need      inherit on: S3..S6 seconds only; PCBR_G_SEED_INHERIT=0: S1p..S6;
  plan      next seed, board clock, inherit_pre follows the switch.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


CHILD = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
import pipeline as P
import s1_chain, s1_escape
root = sys.argv[2]
wd = os.path.join(root, "boards", "H99_x")
os.makedirs(os.path.join(wd, "s1e"))
for n in ("board.pcbr", "bare.kicad_pcb", s1_chain.PRE, s1_chain.PLANNER_JSON, s1_chain.PLANNER_ONLY, s1_chain.ONLY):
    with open(os.path.join(wd, n), "w") as f:
        f.write("x" * (len(n) + 3))
    os.utime(os.path.join(wd, n), (1700000000, 1700000000))
sd = os.path.join(wd, "s1e")
for n in ("slots.json", "escapes_kept.routes", "pre_s3.routes", "board_s3.pcbr", "s3e.only.txt"):
    with open(os.path.join(sd, n), "w") as f:
        f.write("y" * 7)
files = {"kept_routes": os.path.join(sd, "escapes_kept.routes"), "s3_board": os.path.join(sd, "board_s3.pcbr"),
         "slots": os.path.join(sd, "slots.json"), "only_file": os.path.join(sd, "s3e.only.txt"),
         "pre_s3": os.path.join(sd, "pre_s3.routes")}
with open(os.path.join(sd, "escfirst.json"), "w") as f:
    json.dump({"files": files, "record": {"kept": 2}}, f)
stages = {"S0": {"sig": "a", "ok": True, "s": 12.0}, "S1p": {"sig": "p", "ok": True, "s": 40.0},
          "S1e": {"sig": "e", "ok": True, "s": 300.0, "kept": 2}, "S3": {"sig": "3", "ok": True, "s": 500.0},
          "S3r": {"s": 100.0}, "S5": {"s": 50.0}, "S6": {"s": 200.0}}
ctx = {"wd": wd, "stages": stages, "tier": "hard"}
cdir = os.path.join(wd, "cand", "G_SEED")
P._seed_candidate(ctx, cdir)
got = P._inherit_pre_s3(ctx, cdir)
st = json.load(open(os.path.join(cdir, "stages.json")))
ej = json.load(open(os.path.join(cdir, "s1e", "escfirst.json")))
sig_same = P._sig(s1_chain.outputs(wd)) == P._sig(s1_chain.outputs(cdir))
sig_board = P._sig([os.path.join(wd, "board.pcbr")]) == P._sig([os.path.join(cdir, "board.pcbr")])
outs = s1_escape.outputs(cdir)
out = {"got": got, "st": {k: [v.get("s"), v.get("inherited")] for k, v in st.items()},
       "sig_same": sig_same, "sig_board": sig_board,
       "paths_in": all(v.startswith(cdir + os.sep) for v in ej["files"].values()),
       "outs_exist": all(os.path.exists(o) for o in outs) and len(outs) == 6,
       "base_untouched": json.load(open(os.path.join(sd, "escfirst.json")))["files"]["pre_s3"] == files["pre_s3"],
       "need": P._seed_need_s(ctx), "plan": P._seed_plan({}, ctx),
       "plan3": [g["plan"]({}, ctx)["env"]["PCBR_SEED0"] for g in P.GENERATORS if g["name"].startswith("G_SEED")],
       "hard3": [g.get("hard") for g in P.GENERATORS if g["name"].startswith("G_SEED")],
       "gens": [g["name"] for g in P._gens_on()]}
print(json.dumps(out))
"""


def run(env_extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PCBR_")}
    env.update(env_extra)
    with tempfile.TemporaryDirectory() as td:
        p = subprocess.run([sys.executable, "-I", "-c", CHILD, HERE, td], capture_output=True, text=True, env=env)
    if p.returncode != 0:
        print(p.stderr[-2000:])
        return None
    return json.loads(p.stdout.strip().splitlines()[-1])


def main():
    r = run({})
    check(r is not None, "inherit: child ran")
    if r:
        check(r["got"] == ["S1p", "S1e"], "inherit: S1p and S1e (%s)" % r["got"])
        check(r["st"].get("S1p") == [0.0, "base"] and r["st"].get("S1e") == [0.0, "base"], "inherit: records at 0 s (%s)" % r["st"])
        check(r["st"].get("S0") == [0.0, None] and "S3" not in r["st"], "inherit: S0 as seeded, no S3")
        check(r["sig_same"] and r["sig_board"], "inherit: S1p outputs and board keep their signature")
        check(r["paths_in"], "inherit: escfirst.json paths point into the candidate dir")
        check(r["outs_exist"], "inherit: s1_escape.outputs(cdir) all exist")
        check(r["base_untouched"], "inherit: the baseline's escfirst.json is unchanged")
        check(abs(r["need"] - 1.2 * 850.0) < 1e-6, "need: inherit on -> 1.2 x S3..S6 (%s)" % r["need"])
        check(r["plan"] == {"env": {"PCBR_SEED0": "2", "PCBR_CAND_BOARDCLOCK": "1"}, "inherit_pre": True}, "plan: on (%s)" % r["plan"])
        check(r["plan3"] == ["2", "3", "4"] and r["hard3"] == [True] * 3, "plan: G_SEED / 2 / 3 seeds 2 3 4, hard (%s)" % r["plan3"])
    r = run({"PCBR_GENERATORS": "G_SEED3:G_SEED,G_SEED2"})
    if r:
        check(r["gens"] == ["G_SEED", "G_SEED2", "G_SEED3"], "gens: ':' and ',' split, GENERATORS order (%s)" % r["gens"])
    r = run({"PCBR_G_SEED_INHERIT": "0", "PCBR_SEED0": "3"})
    if r:
        check(abs(r["need"] - 1.2 * 1190.0) < 1e-6, "need: inherit off -> 1.2 x S1p..S6 (%s)" % r["need"])
        check(r["plan"] == {"env": {"PCBR_SEED0": "4", "PCBR_CAND_BOARDCLOCK": "1"}, "inherit_pre": False}, "plan: off (%s)" % r["plan"])
    print("RESULT", "OK" if not FAILS else "FAIL %d" % len(FAILS))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
