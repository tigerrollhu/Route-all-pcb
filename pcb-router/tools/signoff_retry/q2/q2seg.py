"""q2seg.py (judge repo tools/signoff_retry/q2): one segment's work in a fresh process, from one code tree (SPEC.md 6.3).

A plan's segment names its process by an argument line (SPEC.md 6.1); for the pieces pipeline.py has no command for,
the line can run this helper. Each command imports the code tree's own modules (<code>/router/py, <code>/harness) and
calls the code tree's own functions; nothing of the router is copied here. A command whose function the tree does not
have stops with an error (exit 3) instead of guessing.

  signoff      --code C --wd W --jd J --orig O --id B --result R [--routes P] [--where L]
      one sign-off of staged routes (2.0.3), no repair loop: signoff.signoff(W, O, P (default W/opt.routes),
      time_s=None, out=W/row.json, judge_dir=J[, where=L when the tree's signoff takes it]), with ref_cache=J/ref,
      ref_from=None on a tree whose signoff takes them (the ref_cache API); a tree without them (the judge_dir API, the
      link routers) reads its reference at J/ref itself; as signoff_retry_box.py:108-137 ran it (`one`)
  prime_ref    --code C --jd J --orig O --id B --result R [--ref-from D]
      the human reference into J/ref: signoff.ref_stats(O, J/ref, D) (signoff_retry_box.py:119-123's priming), or
      signoff.ref_stats(O, J/ref) on a tree whose ref_stats takes no ref_from (then --ref-from cannot be run)
The API is told by the tree's own parameter names (SIGNOFF_APIS, REF_STATS_APIS; S2); any other shape exits 3.
  repair_pick  --code C --wd W --k K --routes P --result R
      the net pick and strip of repair loop K (pipeline.py repair_loop :610-619): pipeline._drc_nets(W, row of
      W/row.json), pipeline._net_ids(W/board.pcbr), pipeline._read_open(P) -> W/rep<K>_in.routes, R holds open and drop
  repair_opt   --code C --wd W --k K --pcbr X --time-limit T --backstop S --result R
      the re-route of repair loop K (pipeline.py repair_loop :620-623) with the code tree's environment and leak guard:
      pipeline._opt_env(W, W/rep<K>_in.routes, meta), pipeline._run_router([X, opt, W/board.pcbr, rep<K>_in.routes,
      rep<K>.routes, --time-limit, T], S, env, log, W). The time limit is the plan's (an input of the cut segment).
  route        --code C --wd W --orig O --id B --pcbr-map M --threads T --result R
      1.11's routing segment (R133): the tree's own <code>/router/py/pipeline.py O W --id B --threads T --from-stage S3
      --pcbr P in a child process (S3, S5, S6 and what follows, on S0's outputs staged in W), as D's diag dseg.py ran it.
      P is the tree's real pcbr: the map M's {path, sha256} for the tree's PACKAGE.json commit, its bytes checked. T is
      required (the plan passes the scored batch's value; chk_q2fix 乙5). The child's exit 0 is ok; its exit
      kicad_step.STOP_RC (the tree's, read from its source: an environment stop, KicadRunStop) exits 3 (chk_q2fix 乙2);
      any other is an output (exit 1); its stdout and stderr go to route.out / route.err beside R
  reference    --code C --jd J --orig O --id B --pcbr-map M --result R
      1.11's reference segment (R133; MERGED 1.11:141 'the pin job's steps (S0j, S0h, ref_stats) on the human board'),
      as pins/pin_tool.py PackSteps runs them (s0j, s0h, ref) inside kicad_step.context("reference", J/kicad_steps.jsonl),
      in the pin's step environment as to the router's keys: every key of the tree's ingest.REF_ENV_KEYS (read from its
      source, as pin_tool.ref_env_keys_from) unset before the tree's modules are imported (pin_tool.step_env; chk_q2fix
      乙3): S0j pipeline._run_pass1 on `ingest.py ref O J --id B`, then pipeline._run_fill when it leaves model.json,
      under pipeline.kicad_lock, limit the pin's s0j_limit, max(LIMITS["S0"], LIMITS_M["S0"]) of the tree's pipeline
      (pipeline.py's own S0j limit; chk_q2fix 甲1); S0h pipeline._run([P, opt, J/board.pcbr, J/human.routes,
      J/human_trim.routes], 3600) when human.routes is not empty, a failed S0h's human_trim.routes set aside as
      .s0h_failed (run_board, JM 1.3); signoff.ref_stats(O, J/ref) under the lock. P as for route. The tree's
      kicad_step.KicadRunStop (an environment stop) exits 3 (chk_q2fix 乙2)
The tree's shapes are told from the tree (REFERENCE_APIS by parameter names; ROUTE_ARGS from its pipeline.py), never
guessed: another shape, a commit M does not hold, a pcbr whose sha256 is not M's or a missing argument exits 3.
The result file R (outside the work and judge dirs) holds {"ok", "error", ...}; the exit status is 0 when ok, 1 when
the code raised (a failure row is an output, 2.5.6; the router's own KeyError or IndexError included, chk_q2fix 乙1),
3 when the run cannot be set up (SetupError: the tree lacks the function or its module cannot be imported, P2 check
P22; an environment stop). A plan's segment that runs this helper names 3 in run.setup_rc: such a run is a set-up
failure, never an output. A command line this helper cannot parse exits 3 too (R133), never argparse's 2.
"""
import argparse
import ast
import hashlib
import inspect
import json
import os
import subprocess
import sys
import time
import traceback


class SetupError(Exception):
    """the run cannot be set up (exit 3): the tree lacks the function or shape this command runs, an input it names
    cannot be read, an environment stop. Raised by this helper only (chk_q2fix 乙1: not LookupError, so the router's own
    KeyError or IndexError inside a step is a failed run, exit 1, an output)"""


def _literal(path, name):
    """the top-level literal NAME = ... of a code tree's source file, read without importing it (as pins/pin_tool.py
    _literal / ref_env_keys_from); a file or name that is not there: SetupError"""
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, ValueError, RecursionError) as e:
        raise SetupError("%s cannot be read (%r): no %s" % (path, e, name))
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
            try:
                return ast.literal_eval(n.value)
            except ValueError:
                break
    raise SetupError("%s states no literal %s: not run" % (path, name))


def _tree(code):
    code = os.path.abspath(code)
    for sub in (("harness",), ("router", "py")):
        p = os.path.join(code, *sub)
        if p not in sys.path:
            sys.path.insert(0, p)
    return code


def _mod(name, code):
    """the code tree's own module (P2 check P22): a tree that lacks it, or whose module cannot be imported, cannot run
    this command (exit 3, the run cannot be set up), never a failure of the code (exit 1, an output)"""
    try:
        m = __import__(name)
    except ImportError as e:
        raise SetupError("the code tree %s: module %s cannot be imported (%r)" % (code, name, e))
    if not os.path.abspath(getattr(m, "__file__", "") or "").startswith(code + os.sep):
        raise SetupError("%s imported from %s, not from the code tree %s" % (name, getattr(m, "__file__", None), code))
    return m


def _need(mod, name, code):
    f = getattr(mod, name, None)
    if f is None:
        raise SetupError("%s has no %s" % (getattr(mod, "__file__", mod), name))
    if not os.path.abspath(mod.__file__).startswith(code + os.sep):
        raise SetupError("%s imported from %s, not from the code tree %s" % (mod.__name__, mod.__file__, code))
    return f


def _done(res, path, t0):
    res["s"] = round(time.time() - t0, 2)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False, default=str)
    return 0 if res.get("ok") else (3 if res.get("missing") else 1)


# S2 (the coordinator 11-18 07:4x, D's job b): each tree's own sign-off API, told by the parameter names of its
# signoff.signoff and signoff.ref_stats, never guessed (the router's history has these shapes and no other):
#   ref_cache  signoff(wd, orig, routes_path, ref_cache, ref_from, time_s, out, judge_dir[, where]) (9c73490 / 0efc440
#              signoff.py:368; later with where): the reference folder is an argument, J/ref here, as
#              signoff_retry_box.py:126-127 gave it
#   judge_dir  signoff(wd, orig, routes_path, time_s, out, judge_dir, where) (link 1 e5230fa signoff.py:456, link 2
#              9739c14 :463): no ref_cache / ref_from (JUDGE_MERGED 1.1); the tree reads its reference at
#              <judge_dir>/ref itself (e5230fa :515, 9739c14 :521), the same J/ref
#   ref_stats  (orig, cache_dir, ref_from) or (orig, cache_dir) (e5230fa :364, 9739c14 :362: no Freerouting cache)
# Any other shape cannot be run (exit 3, a set-up failure), never called on a guess.
SIGNOFF_APIS = {("wd", "orig", "routes_path", "ref_cache", "ref_from", "time_s", "out", "judge_dir"): "ref_cache",
                ("wd", "orig", "routes_path", "ref_cache", "ref_from", "time_s", "out", "judge_dir", "where"): "ref_cache",
                ("wd", "orig", "routes_path", "time_s", "out", "judge_dir", "where"): "judge_dir"}
REF_STATS_APIS = {("orig", "cache_dir", "ref_from"): "ref_from", ("orig", "cache_dir"): "no_ref_from"}


def _api(f, apis, what):
    names = tuple(inspect.signature(f).parameters)
    if names not in apis:
        raise SetupError("this tree's %s takes (%s), not a sign-off API q2seg.py knows (S2): not run" % (
            what, ", ".join(names)))
    return apis[names], names


def cmd_signoff(a, code, res):
    signoff = _mod("signoff", code)
    f = _need(signoff, "signoff", code)
    api, names = _api(f, SIGNOFF_APIS, "signoff.signoff")
    res.update(api=api, signature=list(names))
    kw = dict(time_s=None, out=os.path.join(a.wd, "row.json"), judge_dir=a.jd)
    if api == "ref_cache":
        kw.update(ref_cache=os.path.join(a.jd, "ref"), ref_from=None)
    if a.where is not None:
        if "where" not in names:
            raise SetupError("this tree's signoff.signoff takes no `where`")
        kw["where"] = a.where
    row = f(a.wd, a.orig, a.routes or os.path.join(a.wd, "opt.routes"), **kw)
    res.update(ok=True, row_keys=sorted(row) if isinstance(row, dict) else None)


def cmd_prime(a, code, res):
    signoff = _mod("signoff", code)
    f = _need(signoff, "ref_stats", code)
    api, names = _api(f, REF_STATS_APIS, "signoff.ref_stats")
    res.update(api=api, signature=list(names))
    if api == "ref_from":
        ref, s = f(a.orig, os.path.join(a.jd, "ref"), a.ref_from)
    elif a.ref_from:
        raise SetupError("this tree's signoff.ref_stats takes no ref_from (the Freerouting cache is never read, "
                          "JUDGE_MERGED 1.1): --ref-from cannot be run")
    else:
        ref, s = f(a.orig, os.path.join(a.jd, "ref"))
    res.update(ok=True, ref_s=round(s, 2))


def cmd_pick(a, code, res):
    pipeline = _mod("pipeline", code)
    drc_nets = _need(pipeline, "_drc_nets", code)
    net_ids = _need(pipeline, "_net_ids", code)
    read_open = _need(pipeline, "_read_open", code)
    strip = _need(pipeline, "_strip_nets", code)
    with open(os.path.join(a.wd, "row.json"), encoding="utf-8") as f:
        row = json.load(f)
    unc, bad = drc_nets(a.wd, row)
    names = net_ids(os.path.join(a.wd, "board.pcbr"))
    open_ids = {names[n] for n in unc if n in names} | set(read_open(a.routes))
    drop = {names[n] for n in bad if n in names} - open_ids
    rin = os.path.join(a.wd, "rep%d_in.routes" % a.k)
    if open_ids or drop:
        strip(a.routes, rin, drop, open_ids)
    res.update(ok=True, open=sorted(open_ids), drop=sorted(drop), rin=rin if (open_ids or drop) else None,
               skipped=None if (open_ids or drop) else "no net named")


def cmd_opt(a, code, res):
    pipeline = _mod("pipeline", code)
    opt_env = _need(pipeline, "_opt_env", code)
    run_router = _need(pipeline, "_run_router", code)
    rin = os.path.join(a.wd, "rep%d_in.routes" % a.k)
    rout = os.path.join(a.wd, "rep%d.routes" % a.k)
    meta, log = {}, []
    env = opt_env(a.wd, rin, meta)
    rc, out, err, dt = run_router([a.pcbr, "opt", os.path.join(a.wd, "board.pcbr"), rin, rout, "--time-limit", a.time_limit],
                                  float(a.backstop), env, log, a.wd)
    res.update(ok=rc in (0, 1) and os.path.exists(rout), rc=rc, meta=meta, log=log, opt_s=round(dt, 2))


# R133 (the coordinator 11-18 13:3x, item 2): 1.11's reference and routing segments, which this helper had no command
# for (D's diag ran them with its own dseg.py). The link routers' shapes (link 1 e5230fa, link 2 9739c14
# router/py/pipeline.py and kicad_step.py), which pins/pin_tool.py PackSteps calls for the pin job's steps; a tree whose
# functions take other parameters cannot be run (exit 3)
REFERENCE_APIS = {("pipeline", "_run_pass1"): ("cmd", "timeout", "env", "log", "meta", "key", "clean", "aside", "reports",
                                               "where"),
                  ("pipeline", "_run_fill"): ("ingest", "d", "timeout", "env", "log", "meta", "key", "where"),
                  ("pipeline", "_run"): ("cmd", "timeout", "env", "log", "cwd", "step"),
                  ("pipeline", "_kicad_py"): (),
                  ("pipeline", "_env_kicad"): (),
                  ("pipeline", "kicad_lock"): ("path",),
                  ("kicad_step", "context"): ("where", "log", "entries")}
ROUTE_ARGS = ("--id", "--threads", "--from-stage", "--pcbr")     # the tree's pipeline.py command line route uses
S0H_KILL = 3600              # pins/pin_tool.py S0H_KILL (JM 1.3): S0h's kill, seconds
S0J_FILES = ("board.pcbr", "human.routes", "human_stats.json", "ingest_report.json")   # PackSteps.s0j: S0j wrote them


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        """R133: a command line this helper cannot parse is a run that cannot be set up (exit 3), never argparse's 2"""
        self.print_usage(sys.stderr)
        sys.stderr.write("%s: error: %s (exit 3: the run cannot be set up)\n" % (self.prog, message))
        sys.exit(3)


def _need_args(a, *names):
    miss = ["--" + n.replace("_", "-") for n in names if getattr(a, n, None) in (None, "")]
    if miss:
        raise SetupError("%s needs %s: the plan's command line cannot be run" % (a.cmd, ", ".join(miss)))


def _sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _pcbr(code, map_path, res):
    """the tree's real pcbr: the plan's pcbr map {commit: {path, sha256}} entry for the tree's own PACKAGE.json commit
    (the commit q2drive.tree_commit reads), its bytes checked by sha256 before any step"""
    try:
        with open(os.path.join(code, "PACKAGE.json"), encoding="utf-8") as f:
            commit = json.load(f).get("commit")
    except (OSError, ValueError, AttributeError) as e:
        raise SetupError("the code tree %s has no readable PACKAGE.json commit (%r): its pcbr cannot be told" % (code, e))
    try:
        with open(map_path, encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError) as e:
        raise SetupError("the pcbr map %s cannot be read (%r)" % (map_path, e))
    e = m.get(commit) if isinstance(m, dict) and isinstance(commit, str) else None
    if not isinstance(e, dict) or not isinstance(e.get("path"), str) or not isinstance(e.get("sha256"), str):
        raise SetupError("the pcbr map %s has no {path, sha256} for the tree's commit %s" % (map_path, commit))
    p = os.path.abspath(e["path"])
    try:
        h = _sha_file(p)
    except OSError as x:
        raise SetupError("the pcbr %s of commit %s cannot be read (%r)" % (p, commit, x))
    if h != e["sha256"]:
        raise SetupError("the pcbr %s has sha256 %s; the map names %s for commit %s" % (p, h, e["sha256"], commit))
    res["pcbr"] = {"commit": commit, "path": p, "sha256": h, "map": os.path.abspath(map_path)}
    return p


def _route_shape(code):
    """the tree's own pipeline.py command line, read from its source (not imported): STAGES holds S3 and it takes
    ROUTE_ARGS; else the run cannot be set up"""
    pp = os.path.join(code, "router", "py", "pipeline.py")
    try:
        with open(pp, encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError, ValueError) as e:
        raise SetupError("the code tree %s: router/py/pipeline.py cannot be read (%r)" % (code, e))
    stages, args = None, set()
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "STAGES" for t in n.targets):
            try:
                stages = ast.literal_eval(n.value)
            except ValueError:
                stages = None
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "add_argument" and n.args \
                and isinstance(n.args[0], ast.Constant):
            args.add(n.args[0].value)
    lack = [x for x in ROUTE_ARGS if x not in args]
    if not isinstance(stages, (list, tuple)) or "S3" not in stages or lack:
        raise SetupError("this tree's pipeline.py (%s) has STAGES %s and lacks %s: not the command line route runs "
                          "(S3 in STAGES; %s): not run" % (pp, stages, lack or "nothing", ", ".join(ROUTE_ARGS)))
    return pp


def _stop_rc(code):
    """chk_q2fix 乙2: the tree's kicad_step.STOP_RC (1b94070 kicad_step.py:190: a board process stopped for its
    environment, KicadRunStop, exits it; pipeline.py's bench reads it at :2265), read from the tree's source"""
    v = _literal(os.path.join(code, "router", "py", "kicad_step.py"), "STOP_RC")
    if not isinstance(v, int) or isinstance(v, bool):
        raise SetupError("this tree's kicad_step.STOP_RC is %r, not an exit code: not run" % (v,))
    return v


def cmd_route(a, code, res):
    _need_args(a, "wd", "orig", "id", "pcbr_map", "threads")     # chk_q2fix 乙5: no default thread count
    pp = _route_shape(code)
    stop_rc = _stop_rc(code)
    pcbr = _pcbr(code, a.pcbr_map, res)
    argv = [sys.executable, pp, os.path.abspath(a.orig), os.path.abspath(a.wd), "--id", a.id, "--threads",
            str(a.threads), "--from-stage", "S3", "--pcbr", pcbr]
    res["argv"] = argv
    rd = os.path.dirname(os.path.abspath(a.result))
    t0 = time.time()
    with open(os.path.join(rd, "route.out"), "w", encoding="utf-8") as fo, \
            open(os.path.join(rd, "route.err"), "w", encoding="utf-8") as fe:
        rc = subprocess.call(argv, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL)
    res.update(ok=rc == 0, rc=rc, route_s=round(time.time() - t0, 2))
    if rc == stop_rc:
        raise SetupError("pipeline.py --from-stage S3 exit %s = the tree's kicad_step.STOP_RC %s: an environment stop "
                         "(KicadRunStop; route.err), not the arm's output: the run cannot be set up" % (rc, stop_rc))
    if rc != 0:
        res["error"] = "pipeline.py --from-stage S3 exit %s (route.err)" % rc


def _s0j_limit(P):
    """chk_q2fix 甲1: the pin's s0j_limit (judge 7764154 pins/pin_tool.py:3498-3503; JM:125; RULES_GAPS 11-18 14:0x),
    the pipeline's own S0j limit (1b94070 / 2e25599 router/py/pipeline.py:1782-1783), max(LIMITS["S0"],
    LIMITS_M["S0"]) of the tree's pipeline module; a tree with no LIMITS_M (or no number there) cannot run it"""
    v = []
    for nm in ("LIMITS", "LIMITS_M"):
        d = getattr(P, nm, None)
        x = d.get("S0") if isinstance(d, dict) else None
        if not isinstance(x, (int, float)) or isinstance(x, bool):
            raise SetupError("this tree's pipeline has no number %s['S0'] (the pin's S0j limit is max(LIMITS['S0'], "
                             "LIMITS_M['S0'])): not run" % nm)
        v.append(x)
    return max(v)


def cmd_reference(a, code, res):
    _need_args(a, "jd", "orig", "id", "pcbr_map")
    pcbr = _pcbr(code, a.pcbr_map, res)
    # chk_q2fix 乙3: the pin's step environment as to the router's keys (pins/pin_tool.py step_env :759-770): every key
    # of the tree's ingest.REF_ENV_KEYS (JM 1.3, 1.6), read from its source as pin_tool.ref_env_keys_from, is unset
    # before the tree's modules are imported (they read some at import), so S0j, S0h and ref_stats never see one
    keys = _literal(os.path.join(code, "router", "py", "ingest.py"), "REF_ENV_KEYS")
    if not isinstance(keys, (tuple, list)) or not all(isinstance(k, str) for k in keys):
        raise SetupError("this tree's ingest.REF_ENV_KEYS is %r, not a list of names: not run" % (keys,))
    res["ref_env_unset"] = sorted(k for k in keys if k in os.environ)
    for k in keys:
        os.environ.pop(k, None)
    P, K, S = _mod("pipeline", code), _mod("kicad_step", code), _mod("signoff", code)
    for (mn, name), want in REFERENCE_APIS.items():
        got = tuple(inspect.signature(_need(P if mn == "pipeline" else K, name, code)).parameters)
        if got != want:
            raise SetupError("this tree's %s.%s takes (%s), not the shape reference runs (%s): not run" % (
                mn, name, ", ".join(got), ", ".join(want)))
    if not isinstance(getattr(P, "INGEST", None), str):
        raise SetupError("this tree's pipeline has no INGEST path: not run")
    lim = _s0j_limit(P)
    stop = getattr(K, "KicadRunStop", None)         # chk_q2fix 乙2: the tree's environment stop
    if not (isinstance(stop, type) and issubclass(stop, BaseException)):
        raise SetupError("this tree's kicad_step has no KicadRunStop: not run")
    rs = _need(S, "ref_stats", code)
    api, names = _api(rs, REF_STATS_APIS, "signoff.ref_stats")
    res.update(api=api, signature=list(names), steps=[])
    try:
        _reference_steps(a, res, P, K, rs, api, pcbr, lim)
    except stop as e:   # a BaseException: the environment stopped the run (user config changed, env refused, ...)
        raise SetupError("kicad_step.KicadRunStop %r in reference: an environment stop, not the arm's output: the run "
                         "cannot be set up" % (e.args,))


def _reference_steps(a, res, P, K, rs, api, pcbr, lim):
    jd, orig = os.path.abspath(a.jd), os.path.abspath(a.orig)
    pj = lambda n: os.path.join(jd, n)  # noqa: E731
    os.makedirs(jd, exist_ok=True)
    log, meta = [], {}
    with K.context("reference", log=pj("kicad_steps.jsonl")) as recs:
        # S0j (PackSteps.s0j): ingest.py ref, then the fill when it leaves model.json, under the KiCad lock
        t0 = time.time()
        with P.kicad_lock():
            rc, out, err, _ = P._run_pass1([P._kicad_py(), P.INGEST, "ref", orig, jd, "--id", a.id], lim, P._env_kicad(),
                                           log, meta, "S0j", clean=(pj("model.json"),),
                                           aside=(pj("board.pcbr.before_fill"), pj("board_neck.pcbr.before_fill")),
                                           reports=(pj("human_stats.json"),), where="reference S0j")
            if rc == 0 and os.path.exists(pj("model.json")):
                rc, out, err, _ = P._run_fill(P.INGEST, jd, lim, P._env_kicad(), log, meta, "S0j",
                                              where="reference S0j")
        res["steps"].append({"step": "S0j", "rc": rc, "s": round(time.time() - t0, 2), "limit_s": lim})
        miss = [n for n in S0J_FILES if not os.path.exists(pj(n))]
        if rc != 0 or miss:
            raise RuntimeError("S0j (ingest.py ref) rc=%s, missing %s: %s" % (rc, miss, (err or out or "")[-300:]))
        # S0h (PackSteps.s0h; run_board): pcbr opt on human.routes, killed at S0H_KILL, not run on an empty one; a
        # non-zero exit or the kill is a failed S0h, whose human_trim.routes is set aside
        s0h = None
        if os.path.getsize(pj("human.routes")) > 0:
            rc, out, err, dt = P._run([pcbr, "opt", pj("board.pcbr"), pj("human.routes"), pj("human_trim.routes")],
                                      S0H_KILL, dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"), log,
                                      cwd=jd)
            s0h = {"rc": rc, "timeout": rc == -9 and err == "timeout", "s": round(dt, 2) if dt is not None else None,
                   "err": (err or "")[-300:], "set_aside": False}
            ht = pj("human_trim.routes")
            if (s0h["rc"] not in (0, None) or s0h["timeout"]) and os.path.exists(ht):
                os.replace(ht, ht + ".s0h_failed")
                s0h["set_aside"] = True
        res["s0h"] = s0h
        # ref_stats (PackSteps.ref): under the KiCad lock, into J/ref
        t0 = time.time()
        with P.kicad_lock():
            if api == "ref_from":
                ref, s = rs(orig, pj("ref"), None)
            else:
                ref, s = rs(orig, pj("ref"))
        res["steps"].append({"step": "ref_stats", "s": round(time.time() - t0, 2), "ref_s": s})
        res["kicad_records"] = len(recs) if hasattr(recs, "__len__") else None
    res.update(ok=True, log_n=len(log))


def main(argv):
    ap = _Parser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("signoff", "prime_ref", "repair_pick", "repair_opt", "route", "reference"):
        p = sp.add_parser(name)
        p.add_argument("--code", required=True)
        p.add_argument("--result", required=True)
        p.add_argument("--wd")
        p.add_argument("--jd")
        p.add_argument("--orig")
        p.add_argument("--id")
        p.add_argument("--routes")
        p.add_argument("--where")
        p.add_argument("--ref-from")
        p.add_argument("--k", type=int, default=1)
        p.add_argument("--pcbr")
        p.add_argument("--time-limit")
        p.add_argument("--backstop", default="600")
        p.add_argument("--pcbr-map")                    # R133: route, reference
        p.add_argument("--threads", type=int)           # route: required (chk_q2fix 乙5)
    a = ap.parse_args(argv[1:])
    t0 = time.time()
    code = _tree(a.code)
    res = {"cmd": a.cmd, "code": code, "ok": False}
    fn = {"signoff": cmd_signoff, "prime_ref": cmd_prime, "repair_pick": cmd_pick, "repair_opt": cmd_opt,
          "route": cmd_route, "reference": cmd_reference}[a.cmd]
    try:
        fn(a, code, res)
    except SetupError as e:     # chk_q2fix 乙1: this helper's set-up stops only, never the router's own LookupError
        res.update(ok=False, missing=True, error=str(e))
    except Exception as e:  # noqa: BLE001  (the code's own failure: an output, kept with its cause)
        res.update(ok=False, error=repr(e)[-3000:], rc=getattr(e, "rc", None), tries=getattr(e, "tries", None),
                   tail=traceback.format_exc()[-3000:])
    return _done(res, a.result, t0)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
