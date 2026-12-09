"""signoff_retry_box.py (judge repo tools/signoff_retry; box only): identity test of the KiCad crash retry at its two
sites, router 9c73490 before and after the fix (router retry-9c73490 = 9c73490 + the fix; master cb67d8b + 0c26e02).
Old = the HT-35 gate's tag tree as it is; new = a copy of it with router/py/signoff.py and router/py/pipeline.py
replaced by signoff_new.py and pipeline_new.py (sha256s in EXPECTED.json). Reads the gate's arm I run folders; writes
only under a new --out dir.

  venv python -I signoff_retry_box.py run --code <tag dir> --set <gate set dir> --new-signoff <signoff_new.py>
      --new-pipeline <pipeline_new.py> --expect <EXPECTED.json> --out <new dir> [--parts A,B] [--boards H04,H12,...]
  venv python -I signoff_retry_box.py one ...      (internal: one sign-off in a fresh process)

Part A, S0's pass 1 (pipeline.py:1436 `ingest.py one`, :1459 `ingest.py ref`), on the four boards whose pass 1 crashed
in the HT-35 diagnostic (H11, H14, H15, H27) and H07 (custom rules: pass 2 follows) and H41: `pipeline.py <orig> <wd>
--id <id> --threads 4 --pcbr <fake pcbr>` as the gate ran it. S0 and S0j run for real; the fake pcbr exits 2, so S0h
and S3 fail at once and nothing routes.
Part B, the sign-off apply (signoff.py:255 / :392), on the six boards whose first sign-off failed on arm I (H04, H07,
H12, H37, H38, H41): the gate's inputs, the human ref primed once with the old code, then signoff.signoff.

Per board, four runs, each a fresh process at the SAME absolute paths in a fresh run dir (checked before the process
starts: nothing but the staged inputs; no stage resumes from an earlier run; the run folder is renamed away
afterwards, nothing is deleted), each with a fresh copy of the gate worker's KiCad config and the gate's PCBR_* settings:
  old   old tree                            (repeated up to 4 times while KiCad crashes: the defect itself)
  new   new tree, hooks unset               (accepted with no retry; a recovered natural crash is an extra)
  old2  old tree again                      (control: KiCad's own run-to-run differences)
  segv  new tree, the part's hook set       (A: PCBR_TEST_PASS1_SEGV, B: PCBR_TEST_APPLY_SEGV: the first run of each
                                             site dies by SIGSEGV; accepted when the retry recovered exactly that)
Each run is compared with `old`, file by file over the work and judge dirs:
  *.kicad_pcb       box/g2canon's canon (uuid lines dropped, copper records sorted); the raw sha256 reported too
  drc/drc.json      box/rejudge_cmp's multiset (uuids, date, time dropped)
  other *.json      every leaf by its path, key order kept, without the timing keys ("s", "t", "seconds", any key
                    ending in "_s"), the new fields (apply_tries, apply_rcs, apply_attempts, pass1_attempts) and
                    pipeline.json's top-level "code" (codecopy's hashes of the tree, different by design); for segv
                    in part A also pipeline.json's "log", which holds the crashed runs
  everything else   raw bytes
In JSON strings and raw bytes the two code trees' paths (code/old, code/new) read as <CODE>: pipeline.json's log
names each tree's own ingest.py. Nothing else is replaced or dropped.
A pair passes when every difference is one the control (old vs old2) shows too: the same JSON leaf, or the same file.
A run that a natural crash touched and a retry recovered (A: fill_attempts in any tree, pass1_attempts in new; B:
apply_attempts in new) is not accepted; the next try runs, and the run is an extra, compared and reported apart from
the verdict.
"""
import argparse
import collections
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

S0_BOARDS = ("H11_antmicro-arv-som-starfive-jh7100", "H14_zynqpcb-dftboard-juliancoy", "H15_olimex-imx8mp-som-rev-b",
             "H27_antmicro-lpddr5-testbed", "H07_antmicro-osm-l-bmc-som", "H41_antmicro-oculink-10gbe-adapter")
SIGN_BOARDS = ("H04_antmicro-rdimm-ddr5-tester", "H07_antmicro-osm-l-bmc-som", "H12_antmicro-stm32h7-hdmi-board",
               "H37_thunderscope-rev-5-3", "H38_haasoscope-pro-adc-fpga-board", "H41_antmicro-oculink-10gbe-adapter")
WD_FILES = ("board.pcbr", "opt.routes", "bare.kicad_pcb", "bare.kicad_pro", "bare.kicad_prl", "bare.kicad_dru")
JD_FILES = ("human_trim.routes", "human_stats.json")
HOOK = {"A": "PCBR_TEST_PASS1_SEGV", "B": "PCBR_TEST_APPLY_SEGV"}
KEEP_PCBR = ("PCBR_DATA", "PCBR_BOX", "PCBR_VENV")
NEW_KEYS = ("apply_tries", "apply_rcs", "apply_attempts", "pass1_attempts")
TIMING_KEYS = ("s", "t", "seconds")       # and every key ending in "_s"
PLAN = (("old", "old", False, 4), ("new", "new", False, 3), ("old2", "old", False, 4), ("segv", "new", True, 3))
ONE_TIMEOUT = 3600
PY = sys.executable
FAKE_PCBR = "#!/bin/sh\necho \"identity test: fake pcbr, exit 2 (nothing routes)\" >&2\nexit 2\n"


class Stop(Exception):
    pass


def sha(p, strip_cr=False):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        if strip_cr:
            h.update(f.read().replace(b"\r\n", b"\n"))
        else:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
    return h.hexdigest()


def jdump(p, d):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)


def jload(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def say(*a):
    print(utc(), *a, flush=True)


# ---------------------------------------------------------------------------------------------------------------
# part B's one sign-off (fresh process, the given code tree)

def cmd_one(a):
    code = os.path.abspath(a.code)
    sys.path.insert(0, os.path.join(code, "harness"))
    sys.path.insert(0, os.path.join(code, "router", "py"))
    import signoff
    import plat
    if not os.path.abspath(signoff.__file__).startswith(code + os.sep):
        raise SystemExit("signoff imported from %s, not from %s" % (signoff.__file__, code))
    res = {"code": code, "signoff": os.path.abspath(signoff.__file__), "signoff_sha256": sha(signoff.__file__),
           "hook_env": os.environ.get(HOOK["B"]), "t0": utc()}
    t0 = time.time()
    if a.prime:
        fr = plat.data("runs", "fr_pcbworld", a.id)   # pipeline.run_board's ref_from rule (FR_RUNS/<id>)
        ref_from = fr if os.path.exists(os.path.join(fr, "ref_stats.json")) else None
        ref, s = signoff.ref_stats(a.orig, os.path.join(a.jd, "ref"), ref_from)
        res.update(ok=True, prime=True, ref_from=ref_from, ref_s=round(s, 2))
    else:
        try:
            row = signoff.signoff(a.wd, a.orig, os.path.join(a.wd, "opt.routes"), ref_cache=os.path.join(a.jd, "ref"),
                                  ref_from=None, time_s=None, out=os.path.join(a.wd, "row.json"), judge_dir=a.jd)
            res.update(ok=True, apply_tries=row.get("apply_tries"), apply_rcs=row.get("apply_rcs"),
                       apply_attempts=row.get("apply_attempts"), row_new_keys=[k for k in NEW_KEYS if k in row],
                       t_apply_s=row.get("t_apply_s"), t_drc_s=row.get("t_drc_s"), t_signoff_s=row.get("t_signoff_s"))
        except Exception as e:  # noqa: BLE001  (kept with its cause)
            import traceback
            res.update(ok=False, error=repr(e)[-3000:], rc=getattr(e, "rc", None), tries=getattr(e, "tries", None),
                       tail=traceback.format_exc()[-3000:])
    res["s"] = round(time.time() - t0, 2)
    jdump(a.result, res)
    return 0


# ---------------------------------------------------------------------------------------------------------------
# comparison

HEAD = ("\t(segment", "\t(via", "\t(arc")


def canon_pcb(p):
    """box/g2canon.py's canon: copper = the sorted top-level segment / via / arc records without their uuid line (a
    segment's start / end lines sorted and renamed (pt ...)); rest = every other line in file order without uuid lines."""
    copper, rest, cur = [], [], None
    with open(p, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.rstrip("\n")
            if cur is not None:
                if ln == "\t)":
                    if cur[0].startswith("\t(segment"):
                        se = sorted(x for x in cur if x.strip().startswith(("(start ", "(end ")))
                        cur = [cur[0]] + [x.strip().replace("(start ", "(pt ").replace("(end ", "(pt ") for x in se] + \
                              [x for x in cur[1:] if not x.strip().startswith(("(start ", "(end "))]
                    copper.append("\n".join(cur))
                    cur = None
                elif not ln.strip().startswith("(uuid "):
                    cur.append(ln)
                continue
            if ln.startswith(HEAD) and not ln.rstrip().endswith(")"):
                cur = [ln]
                continue
            if not ln.strip().startswith("(uuid "):
                rest.append(ln)
    copper.sort()
    return {"copper_sha256": hashlib.sha256("\n\n".join(copper).encode("utf-8")).hexdigest(), "copper_records": len(copper),
            "rest_sha256": hashlib.sha256("\n".join(rest).encode("utf-8")).hexdigest(), "rest_lines": len(rest)}


def drc_multiset(p):
    """box/rejudge_cmp.py's drc_items: (section, severity, type, description, items' (description, x, y)), no uuids"""
    d = jload(p, {}) or {}
    c = collections.Counter()
    for sec in ("violations", "unconnected_items", "schematic_parity"):
        for v in d.get(sec) or []:
            its = tuple(sorted((str(it.get("description")), round(float((it.get("pos") or {}).get("x", 0)), 6),
                                round(float((it.get("pos") or {}).get("y", 0)), 6)) for it in v.get("items") or []))
            c[json.dumps([sec, v.get("severity"), v.get("type"), v.get("description"), its])] += 1
    return c


def dropped(k, top):
    return k in TIMING_KEYS or k.endswith("_s") or k in NEW_KEYS or (top and k == "code")


def code_subs(trees):
    """(code tree path, "<CODE>") pairs, longest first: old and new run from their own copy of the tag (code/old,
    code/new), and pipeline.json's log names the tree's ingest.py (_run keeps cmd[1]), so the comparison reads each
    tree's path as <CODE>. Nothing else is replaced."""
    s = set()
    for t in trees.values():
        for v in {t, os.path.realpath(t)}:
            s.update({(v + os.sep, "<CODE>" + os.sep), (v, "<CODE>")})
    return sorted(s, key=lambda x: (-len(x[0]), x[0]))


def norm_code(x, subs):
    for a, b in subs:
        x = x.replace(a, b)
    return x


def flat(x, p="", out=None, top=True, subs=()):
    """{leaf path: json value} in file order, without the dropped keys; strings with the code trees' paths as <CODE>"""
    out = collections.OrderedDict() if out is None else out
    if isinstance(x, dict):
        if not x:
            out[p] = "{}"
        for k, v in x.items():
            if not dropped(k, top):
                flat(v, "%s/%s" % (p, k), out, False, subs)
    elif isinstance(x, list):
        if not x:
            out[p] = "[]"
        for i, v in enumerate(x):
            flat(v, "%s[%d]" % (p, i), out, False, subs)
    else:
        out[p] = json.dumps(norm_code(x, subs) if isinstance(x, str) else x)
    return out


def sha_code(p, subs):
    """sha256 of the file's bytes with the code trees' paths as <CODE>"""
    with open(p, "rb") as f:
        b = f.read()
    for a, c in subs:
        b = b.replace(a.encode("utf-8"), c.encode("utf-8"))
    return hashlib.sha256(b).hexdigest()


def memo(cache, key, fn, *args):
    if key not in cache:
        cache[key] = fn(*args)
    return cache[key]


def files_of(run):
    out = {}
    for side in ("wd", "jd"):
        base = run[side]
        for root, _, names in os.walk(base):
            for n in names:
                p = os.path.join(root, n)
                out[side + "/" + os.path.relpath(p, base).replace(os.sep, "/")] = p
    return out


def compare(ra, rb, cache, subs=()):
    """{relative path: {"equal": bool, "how": ..., "paths": differing JSON leaves}} over both runs' work and judge dirs;
    subs (code_subs): the code trees' paths read as <CODE> in JSON strings and raw bytes"""
    fa, fb = files_of(ra), files_of(rb)
    res = {}
    for k in sorted(set(fa) | set(fb)):
        if k not in fa or k not in fb:
            res[k] = {"equal": False, "how": "missing on one side", "sides": [k in fa, k in fb]}
            continue
        pa, pb = fa[k], fb[k]
        raw = [memo(cache, ("sha", pa), sha, pa), memo(cache, ("sha", pb), sha, pb)]
        r = {"raw_equal": raw[0] == raw[1]}
        if k.endswith(".kicad_pcb"):
            ca, cb = memo(cache, ("pcb", pa), canon_pcb, pa), memo(cache, ("pcb", pb), canon_pcb, pb)
            r.update(how="kicad_pcb canon", equal=ca == cb, raw_sha256=raw)
            if ca != cb:
                r.update(a=ca, b=cb)
        elif k.endswith("/drc/drc.json") or k == "wd/drc/drc.json":
            ca, cb = drc_multiset(pa), drc_multiset(pb)
            r.update(how="DRC multiset", equal=ca == cb, items=[sum(ca.values()), sum(cb.values())])
            if ca != cb:
                xa, xb = ca - cb, cb - ca
                r.update(only_a=sum(xa.values()), only_b=sum(xb.values()), ex_a=next(iter(xa), None), ex_b=next(iter(xb), None))
        elif k.endswith(".json") and raw[0] != raw[1]:
            ja, jb = jload(pa), jload(pb)
            if ja is None or jb is None:
                r.update(how="raw bytes (not JSON), code paths as <CODE>", equal=sha_code(pa, subs) == sha_code(pb, subs))
            else:
                xa, xb = flat(ja, subs=subs), flat(jb, subs=subs)
                paths = sorted(q for q in set(xa) | set(xb) if xa.get(q) != xb.get(q))
                order = [q for q in xa if q in xb] == [q for q in xb if q in xa]
                r.update(how="JSON leaves without timing / new / code keys, code paths as <CODE>", equal=not paths and order,
                         paths=paths, key_order_equal=order)
                if paths:
                    r["example"] = {q: [xa.get(q), xb.get(q)] for q in paths[:3]}
        elif raw[0] == raw[1]:
            r.update(how="raw bytes", equal=True)
        else:
            r.update(how="raw bytes, code paths as <CODE>", equal=sha_code(pa, subs) == sha_code(pb, subs))
        res[k] = r
    return res


def pair_verdict(c, ctrl, allowed=()):
    """c, ctrl: compare() of (old, X) and (old, old2); allowed: (file, leaf prefix) differences X may have by design"""
    out = {"differ": [], "differ_not_in_control": [], "differ_by_design_only": []}
    for k, r in sorted(c.items()):
        if r["equal"]:
            continue
        cr = ctrl.get(k) or {"equal": True}
        if "paths" in r:
            extra = [q for q in r["paths"] if not any(k == f and q.startswith(pre) for f, pre in allowed)]
            if not extra and r.get("key_order_equal", True):
                out["differ_by_design_only"].append(k)   # e.g. part A segv: pipeline.json's log holds the crashed runs
                continue
            out["differ"].append(k)
            noise = set(cr.get("paths") or []) if not cr["equal"] else set()
            real = [q for q in extra if q not in noise]
            if real or (not r.get("key_order_equal", True) and cr.get("key_order_equal", True)):
                out["differ_not_in_control"].append({"file": k, "leaves": real[:20], "n": len(real)})
        else:
            out["differ"].append(k)
            if cr["equal"]:
                out["differ_not_in_control"].append({"file": k, "how": r["how"]})
    out["result"] = ("EQUAL" if not out["differ"] else
                     "EQUAL BUT CONTROL NOISE" if not out["differ_not_in_control"] else "DIFFERS")
    return out


# ---------------------------------------------------------------------------------------------------------------
# runs

def descendants(pid):
    out = []
    try:
        for tid in os.listdir("/proc/%d/task" % pid):
            with open("/proc/%d/task/%s/children" % (pid, tid)) as f:
                for c in f.read().split():
                    out.append(int(c))
                    out.extend(descendants(int(c)))
    except OSError:
        pass
    return out


def run_proc(argv, env, out_path, err_path, timeout):
    """one child; on timeout its process tree is killed by exact PIDs (deepest first)"""
    with open(out_path, "w", encoding="utf-8") as fo, open(err_path, "w", encoding="utf-8") as fe:
        p = subprocess.Popen(argv, env=env, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL)
        try:
            return p.wait(timeout=timeout), None
        except subprocess.TimeoutExpired:
            for c in reversed(descendants(p.pid)):
                try:
                    os.kill(c, signal.SIGKILL)
                except OSError:
                    pass
            p.kill()
            return p.wait(), "timeout %d s" % timeout


def gate_inputs(setdir, bid):
    """the gate's work dir, judge dir, original board and env assignments (bench.log command line, as box/ht35diag)"""
    wd = os.path.join(setdir, "boards", bid)
    jd = os.path.join(setdir, "judge", bid)
    with open(os.path.join(wd, "bench.log"), encoding="utf-8", errors="replace") as f:
        cmd = f.read().split("\n", 1)[0]
    kv = dict(re.findall(r'"([A-Z0-9_]+)=([^"]*)"', cmd))
    orig = re.findall(r'"([^"]+\.kicad_pcb)"', cmd)[0]
    if not os.path.exists(orig):
        raise Stop("%s: original board missing: %s" % (bid, orig))
    return wd, jd, orig, kv


def base_env(kv, xdg):
    env = dict(os.environ)
    for k in [k for k in env if k.startswith("PCBR_") and k not in KEEP_PCBR]:
        env.pop(k)
    for k, v in kv.items():
        if k.startswith("PCBR_") and k != "PCBR_KICAD_LOCK":
            env[k] = v
    env["OMP_NUM_THREADS"] = env["OPENBLAS_NUM_THREADS"] = "1"
    for k in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        dst = os.path.join(xdg, k.split("_")[1].lower())
        src = kv.get(k)
        if src and os.path.isdir(src):
            shutil.copytree(src, dst, symlinks=True)
        else:
            os.makedirs(dst)
        env[k] = dst
    return env


def kicad_info(code):
    """KiCad python and kicad-cli of the tag's harness, and their versions (two short KiCad runs)"""
    q = ("import sys, json; sys.path.insert(0, %r); sys.path.insert(0, %r); import kicad_env as k; "
         "print(json.dumps({'py': k.KICAD_PY, 'cli': k.KICAD_CLI}))" % (os.path.join(code, "router", "py"),
                                                                       os.path.join(code, "harness")))
    p = subprocess.run([PY, "-I", "-c", q], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise Stop("harness kicad_env: %s" % (p.stdout + p.stderr)[-400:])
    k = json.loads(p.stdout.strip().splitlines()[-1])
    if k["py"] != "/usr/bin/python3":
        raise Stop("KiCad python is %s, not /usr/bin/python3 (PCB_KICAD_PY set?)" % k["py"])
    v = subprocess.run([k["cli"], "version"], capture_output=True, text=True, timeout=300)
    k["cli_version"] = (v.stdout or "").strip()
    q2 = ("import sys; sys.path.insert(0, %r); import kquiet, pcbnew; "
          "v = pcbnew.GetBuildVersion() if hasattr(pcbnew, 'GetBuildVersion') else pcbnew.Version(); "
          "sys.stdout.write('\\nPCBNEW ' + str(v) + '\\n')" % os.path.join(code, "harness"))
    e = dict(os.environ)
    for x in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
        e.pop(x, None)
    v2 = subprocess.run([k["py"], "-c", q2], capture_output=True, text=True, timeout=300, env=e)
    pv = [ln[7:] for ln in v2.stdout.splitlines() if ln.startswith("PCBNEW ")]
    k["pcbnew_version"] = pv[-1] if pv else None
    if not k["cli_version"].startswith("9.0.8") or not (k["pcbnew_version"] or "").startswith("9.0.8"):
        raise Stop("KiCad is not 9.0.8: kicad-cli %r, pcbnew %r" % (k["cli_version"], k["pcbnew_version"]))
    return k


def build_trees(out, code, new_files):
    """code/old = a copy of the whole tag tree (router, harness, tools, constraints, ...); code/new = the same with
    new_files {rel path: bytes}. The tag itself is only read."""
    trees = {}
    for name in ("old", "new"):
        t = os.path.join(out, "code", name)
        shutil.copytree(code, t, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        trees[name] = t
    for rel, b in new_files.items():
        with open(os.path.join(trees["new"], *rel.split("/")), "wb") as f:
            f.write(b)
    hashes = {n: {os.path.relpath(os.path.join(r, f), t).replace(os.sep, "/"): sha(os.path.join(r, f))
                  for r, _, fs in os.walk(t) for f in fs if not os.path.islink(os.path.join(r, f))} for n, t in trees.items()}
    diff = sorted(k for k in set(hashes["old"]) | set(hashes["new"]) if hashes["old"].get(k) != hashes["new"].get(k))
    if diff != sorted(new_files):
        raise Stop("code trees differ in %s, expected %s only" % (diff, sorted(new_files)))
    return trees, {"files": len(hashes["old"]), "differ": diff,
                   "sha256": {n: {k: hashes[n][k] for k in diff} for n in trees}}


def new_run_dir(bdir):
    w = os.path.join(bdir, "w")
    if os.path.exists(w):
        raise Stop("run path exists: %s" % w)
    os.makedirs(w)
    return w


def finish_run(bdir, w, name, k, r):
    final = os.path.join(bdir, "runs", "%s_try%d" % (name, k))
    os.rename(w, final)
    r["dir"] = final
    return final


def fresh_or_stop(w, allowed):
    """every run starts fresh: before the process starts, its run dir holds only what the driver put there
    (`allowed`: relative file paths; the xdg copy aside), so no stage is ever resumed from an earlier run"""
    have = sorted(os.path.relpath(os.path.join(r, f), w).replace(os.sep, "/") for r, _, fs in os.walk(w) for f in fs
                  if not os.path.relpath(r, w).replace(os.sep, "/").split("/")[0] == "xdg")
    extra = [x for x in have if x not in allowed]
    if extra:
        raise Stop("run dir %s is not fresh: %s" % (w, extra[:10]))


def run_a(bdir, bid, orig, kv, tree, name, k, hook, fake):
    """part A: pipeline.py on the original board at <bdir>/w/boards/<id> (judge dir <bdir>/w/judge/<id>)"""
    w = new_run_dir(bdir)
    wd = os.path.join(w, "boards", bid)
    env = base_env(kv, os.path.join(w, "xdg"))
    env["PCBR_KICAD_LOCK"] = os.path.join(w, "kicad.lock")
    if hook:
        env[HOOK["A"]] = os.path.join(w, "segv")
    fresh_or_stop(w, ())   # no work dir, no judge dir: pipeline.py starts every stage from nothing
    argv = [PY, os.path.join(tree, "router", "py", "pipeline.py"), orig, wd, "--id", bid, "--threads", "4", "--pcbr", fake]
    t0 = time.time()
    rc, why = run_proc(argv, env, os.path.join(w, "pipeline.out"), os.path.join(w, "pipeline.err"), ONE_TIMEOUT)
    st = jload(os.path.join(wd, "stages.json"), {}) or {}
    pj = jload(os.path.join(wd, "pipeline.json"), {}) or {}
    att = pj.get("pass1_attempts")
    r = {"name": name, "attempt": k, "proc_rc": rc, "killed": why, "wall_s": round(time.time() - t0, 1),
         "S0": {x: (st.get("S0") or {}).get(x) for x in ("ok", "rc", "s")},
         "S0j": {x: (st.get("S0j") or {}).get(x) for x in ("ok", "rc", "s")},
         "pass1_rcs": {kk: [t["rc"] for t in v] for kk, v in (att or {}).items()} or None,
         "fill_rcs": {kk: [t["rc"] for t in v] for kk, v in (pj.get("fill_attempts") or {}).items()} or None,
         "retry_log": [e.get("retry") for e in pj.get("log", []) if e.get("retry")],
         "markers": sorted(n for n in os.listdir(w) if n.startswith("segv.")),
         "error": (jload(os.path.join(wd, "row.json"), {}) or {}).get("error")}
    r["ok"] = bool((st.get("S0") or {}).get("ok") and (st.get("S0j") or {}).get("ok"))
    finish_run(bdir, w, name, k, r)
    return r


def run_b(bdir, bid, orig, kv, tree, name, k, hook, staged, me):
    """part B: one sign-off on fresh copies of the staged inputs at <bdir>/w/boards/<id> and <bdir>/w/judge/<id>"""
    w = new_run_dir(bdir)
    wd = os.path.join(w, "boards", bid)
    jd = os.path.join(w, "judge", bid)
    shutil.copytree(staged["wd"], wd)
    shutil.copytree(staged["jd"], jd)
    env = base_env(kv, os.path.join(w, "xdg"))
    marker = os.path.join(w, "segv.marker")
    if hook:
        env[HOOK["B"]] = marker
    # only the staged inputs and the primed human ref: no stages.json, row.json or sign-off output from any earlier run
    fresh_or_stop(w, ["boards/%s/%s" % (bid, n) for n in WD_FILES] + ["judge/%s/%s" % (bid, n) for n in JD_FILES]
                  + ["judge/%s/ref/ref_stats.json" % bid])
    argv = [PY, "-I", me, "one", "--code", tree, "--wd", wd, "--jd", jd, "--orig", orig, "--id", bid,
            "--result", os.path.join(w, "RESULT.json")]
    t0 = time.time()
    rc, why = run_proc(argv, env, os.path.join(w, "one.out"), os.path.join(w, "one.err"), ONE_TIMEOUT)
    r = jload(os.path.join(w, "RESULT.json"), {"ok": False}) or {"ok": False}
    r.update(name=name, attempt=k, proc_rc=rc, killed=why, wall_s=round(time.time() - t0, 1),
             marker=open(marker, encoding="utf-8").read().strip() if os.path.exists(marker) else None)
    with open(os.path.join(w, "one.err"), encoding="utf-8", errors="replace") as f:
        r["retry_lines"] = [ln.strip()[:400] for ln in f if ln.startswith("signoff: kicad-apply try ")]
    finish_run(bdir, w, name, k, r)
    return r


def accept(part, name, r):
    """A run counts for the verdict only when no natural crash touched it. A natural crash that a retry recovered (A:
    S0's fill pass 2 retry, fill_attempts, in any tree, or the new pass-1 retry in `new`; B: the new apply retry in
    `new`) makes the run an extra: the next try runs, and the extra is compared and reported apart from the verdict."""
    if not r.get("ok"):
        return False
    if part == "A":
        if r.get("fill_rcs") is not None:
            return False
        if name == "new":
            return r.get("pass1_rcs") is None
        if name == "segv":
            return r.get("pass1_rcs") == {"S0": [-11, 0], "S0j": [-11, 0]}
        return True
    if name == "new":
        return r.get("apply_tries") == 1
    if name == "segv":
        return r.get("apply_rcs") == [-11, 0]
    return True


def checks(part, acc):
    n, s, o = acc["new"], acc["segv"], acc["old"]
    if part == "A":
        return {
            "new: no pass1_attempts, no retry in the log, no marker": (n.get("pass1_rcs") is None and not n.get("retry_log")
                                                                       and not n.get("markers")),
            "segv: pass1_attempts S0 and S0j rcs [-11, 0], two retry log entries, markers segv.S0 and segv.S0j": (
                s.get("pass1_rcs") == {"S0": [-11, 0], "S0j": [-11, 0]} and len(s.get("retry_log") or []) == 2
                and all("died by signal 11 (rc=-11)" in x for x in s["retry_log"]) and s.get("markers") == ["segv.S0", "segv.S0j"]),
            "old: no pass1_attempts": o.get("pass1_rcs") is None,
        }
    return {
        "new: apply_tries 1, apply_rcs [0], no apply_attempts": (n.get("apply_tries") == 1 and n.get("apply_rcs") == [0]
                                                                and n.get("apply_attempts") is None),
        "new: hook unset, no marker": n.get("hook_env") is None and n.get("marker") is None,
        "segv: apply_tries 2, apply_rcs [-11, 0], one retry line, marker written": (
            s.get("apply_tries") == 2 and s.get("apply_rcs") == [-11, 0] and len(s.get("retry_lines") or []) == 1
            and "rc=-11" in s["retry_lines"][0] and (s.get("marker") or "").startswith("pid ")),
        "old: no new fields in the row": not o.get("row_new_keys"),
    }


def one_board(part, out, bid, setdir, trees, me, fake):
    bdir = os.path.join(out, "A_s0" if part == "A" else "B_signoff", bid)
    os.makedirs(os.path.join(bdir, "runs"))
    gwd, gjd, orig, kv = gate_inputs(setdir, bid)
    info = {"part": part, "id": bid, "orig": orig, "orig_sha256": sha(orig), "gate_wd": gwd, "gate_jd": gjd,
            "env_from_bench_log": {k: v for k, v in kv.items() if k.startswith("PCBR_") and k != "PCBR_KICAD_LOCK"},
            "kicad_config_from": kv.get("XDG_CONFIG_HOME"), "runs": []}
    staged = None
    if part == "B":
        staged = {"wd": os.path.join(bdir, "in", "wd"), "jd": os.path.join(bdir, "in", "jd")}
        for side, src, names in (("wd", gwd, WD_FILES), ("jd", gjd, JD_FILES)):
            os.makedirs(staged[side])
            for n in names:
                if os.path.exists(os.path.join(src, n)):
                    shutil.copy2(os.path.join(src, n), os.path.join(staged[side], n))
        for n in ("board.pcbr", "opt.routes", "bare.kicad_pcb"):
            if not os.path.exists(os.path.join(staged["wd"], n)):
                raise Stop("%s: gate input missing: %s" % (bid, os.path.join(gwd, n)))
        info["inputs"] = {s + "/" + n: sha(os.path.join(staged[s], n)) for s in staged for n in os.listdir(staged[s])}
        ga = os.path.join(gwd, "apply.json")
        info["gate_apply_json_sha256"] = sha(ga) if os.path.exists(ga) else None
        # the human ref, once, with the old code, into the staged judge dir (every run then reads the same cache)
        pdir = os.path.join(bdir, "prime")
        os.makedirs(pdir)
        env = base_env(kv, os.path.join(pdir, "xdg"))
        argv = [PY, "-I", me, "one", "--code", trees["old"], "--wd", staged["wd"], "--jd", staged["jd"], "--orig", orig,
                "--id", bid, "--result", os.path.join(pdir, "RESULT.json"), "--prime"]
        t0 = time.time()
        rc, why = run_proc(argv, env, os.path.join(pdir, "one.out"), os.path.join(pdir, "one.err"), ONE_TIMEOUT)
        pr = jload(os.path.join(pdir, "RESULT.json"), {}) or {}
        info["prime"] = {"rc": rc, "killed": why, "s": round(time.time() - t0, 1), "ref_from": pr.get("ref_from")}
        if rc != 0 or not os.path.exists(os.path.join(staged["jd"], "ref", "ref_stats.json")):
            raise Stop("%s: ref priming failed rc=%s %s; see %s" % (bid, rc, why, pdir))
        shutil.move(os.path.join(staged["jd"], "ref"), os.path.join(pdir, "ref"))   # board copies stay in prime/
        os.makedirs(os.path.join(staged["jd"], "ref"))
        shutil.copy2(os.path.join(pdir, "ref", "ref_stats.json"), os.path.join(staged["jd"], "ref", "ref_stats.json"))
        say(part, bid, "ref primed in %.0f s" % info["prime"]["s"])

    acc = {}
    for name, tree, hook, most in PLAN:
        for k in range(1, most + 1):
            if part == "A":
                r = run_a(bdir, bid, orig, kv, trees[tree], name, k, hook, fake)
            else:
                r = run_b(bdir, bid, orig, kv, trees[tree], name, k, hook, staged, me)
            r["accepted"] = accept(part, name, r)
            info["runs"].append(r)
            say(part, bid, name, "try", k, "ok" if r.get("ok") else "FAILED",
                "pass1_rcs %s" % r.get("pass1_rcs") if part == "A" else "apply_rcs %s" % r.get("apply_rcs"),
                "accepted" if r["accepted"] else "", "%.0f s" % r["wall_s"], str(r.get("error") or "")[:200])
            if r["accepted"]:
                acc[name] = r
                break
    cache, cmp_ = {}, {}
    ref_run = acc.get("old")
    rp = lambda d: {"wd": os.path.join(d, "boards", bid), "jd": os.path.join(d, "judge", bid)}  # noqa: E731
    subs = code_subs(trees)
    info["code_paths_read_as"] = {"<CODE>": sorted({a for a, _ in subs})}
    if ref_run:
        for r in info["runs"]:
            if r.get("ok") and r is not ref_run:
                cmp_["%s_try%d" % (r["name"], r["attempt"])] = compare(rp(ref_run["dir"]), rp(r["dir"]), cache, subs)
        if part == "B" and info.get("gate_apply_json_sha256"):
            info["apply_json_equals_gate"] = info["gate_apply_json_sha256"] == sha(
                os.path.join(ref_run["dir"], "boards", bid, "apply.json"))
    info["accepted"] = {n: "%s_try%d" % (n, r["attempt"]) for n, r in acc.items()}
    info["compare"] = cmp_
    info["verdict"] = board_verdict(part, info, acc, cmp_)
    jdump(os.path.join(bdir, "CMP.json"), info)
    return info


def board_verdict(part, info, acc, cmp_):
    v = {"lines": {}, "notes": []}
    missing = [n for n, _, _, _ in PLAN if n not in acc]
    if missing:
        v["result"] = "VOID"
        v["notes"].append("no accepted run for %s" % missing)
        return v
    ctrl = cmp_["old2_try%d" % acc["old2"]["attempt"]]
    v["control_noise"] = {k: (r.get("paths") or [])[:10] for k, r in ctrl.items() if not r["equal"]}
    seg_allowed = (("wd/pipeline.json", "/log"),) if part == "A" else ()
    v["lines"]["identity old vs new"] = pair_verdict(cmp_["new_try%d" % acc["new"]["attempt"]], ctrl)
    v["lines"]["identity old vs segv"] = pair_verdict(cmp_["segv_try%d" % acc["segv"]["attempt"]], ctrl, seg_allowed)
    v["lines"].update(checks(part, acc))
    others = [r for r in info["runs"] if r.get("name") in ("new", "segv") and not r.get("accepted")]
    if others:
        v["notes"].append("runs not accepted (natural crashes and the like): %s" % [
            (r["name"], r["attempt"], r.get("ok"), r.get("pass1_rcs") if part == "A" else r.get("apply_rcs"),
             str(r.get("error") or "")[:120]) for r in others])
    # extras: every run that ran to the end but was not accepted (a natural crash a retry recovered), against old.
    # Reported apart; not part of the verdict. Their log and fill_attempts hold the recovered runs by design.
    ext_allowed = (("wd/pipeline.json", "/log"), ("wd/pipeline.json", "/fill_attempts")) if part == "A" else ()
    for r in info["runs"]:
        key = "%s_try%d" % (r["name"], r["attempt"])
        if r.get("ok") and not r.get("accepted") and key in cmp_:
            pv = pair_verdict(cmp_[key], ctrl, ext_allowed)
            v.setdefault("extras", {})[key] = {
                "recovered": ({"pass1": r.get("pass1_rcs"), "fill": r.get("fill_rcs")} if part == "A"
                              else {"apply": r.get("apply_rcs")}),
                "result": pv["result"], "differ_not_in_control": pv["differ_not_in_control"][:10]}
    failed_old = [r for r in info["runs"] if r.get("name") in ("old", "old2") and not r.get("ok")]
    if failed_old:
        v["notes"].append("old runs that failed (the defect): %s" % [(r["name"], r["attempt"], str(r.get("error") or "")[:160])
                                                                   for r in failed_old])
    ok = all((x["result"] != "DIFFERS") if isinstance(x, dict) else (x is True) for x in v["lines"].values())
    v["result"] = "PASS" if ok else "FAIL"
    return v


def summary_md(meta, boards):
    L = ["# KiCad crash retry (S0 pass 1 + sign-off apply): box identity test", "",
         "Router retry-9c73490 (%s) against tag %s. Started %s, ended %s." % (
             meta["expect"]["router_side_commit"][:12], os.path.basename(meta["code"]), meta["t0"], meta.get("t1")), ""]
    want = sum(len(meta["boards"][p]) for p in meta["parts"])
    res = [b["verdict"]["result"] for b in boards]
    verdict = ("PASS" if res and len(res) == want and all(r == "PASS" for r in res) else
               "FAIL" if "FAIL" in res else "VOID / PARTIAL")
    L.append("**Verdict: %s** (%s)" % (verdict, "; ".join(
        "%s %s" % (p, ", ".join("%s %s" % (b["id"][:3], b["verdict"]["result"]) for b in boards if b["part"] == p))
        for p in meta["parts"])))
    L += ["", "Part A = S0 pass 1 (pipeline.py `one` / `ref`), part B = sign-off apply (signoff.py). Dropped in JSON: keys "
          "s, t, seconds and *_s (timing), %s (new), pipeline.json's top-level code (tree hashes); in part A's segv pair "
          "also pipeline.json's log. *.kicad_pcb in g2canon's canon, drc.json as a multiset, every other file byte for "
          "byte; in JSON strings and raw bytes the code trees' paths read as <CODE>. Extras (runs a natural crash "
          "touched, recovered by a retry) are reported apart, not in the verdict." % ", ".join(NEW_KEYS), ""]
    L.append("| part | board | old vs new | old vs segv | control differs in | new | segv | runs (name try ok s) |")
    L.append("|---|---|---|---|---|---|---|---|")
    for b in boards:
        v = b["verdict"]
        acc = {r["name"]: r for r in b["runs"] if r.get("accepted")}
        ln = v.get("lines", {})
        fld = (lambda r: r.get("pass1_rcs")) if b["part"] == "A" else (lambda r: r.get("apply_rcs"))
        L.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            b["part"], b["id"], (ln.get("identity old vs new") or {}).get("result", v["result"]),
            (ln.get("identity old vs segv") or {}).get("result", v["result"]),
            ", ".join(sorted(v.get("control_noise") or {})) or "nothing",
            fld(acc.get("new") or {}), fld(acc.get("segv") or {}),
            "; ".join("%s %d %s %.0f" % (r["name"], r["attempt"], "ok" if r.get("ok") else "FAIL", r.get("wall_s") or 0)
                      for r in b["runs"])))
    for b in boards:
        v = b["verdict"]
        L += ["", "## %s %s: %s" % (b["part"], b["id"], v["result"])]
        for k, x in v.get("lines", {}).items():
            L.append("- %s: %s" % (k, json.dumps(x)[:1500] if not isinstance(x, bool) else ("yes" if x else "NO")))
        for n_ in v.get("notes", []):
            L.append("- note: %s" % n_)
        for k, x in (v.get("extras") or {}).items():
            L.append("- extra, reported apart (not in the verdict): old vs %s: %s" % (k, json.dumps(x)[:1500]))
    return verdict, "\n".join(L) + "\n"


def cmd_run(a):
    out = os.path.abspath(a.out)
    if os.path.exists(out):
        raise SystemExit("exists: %s" % out)
    os.makedirs(out)
    meta = {"t0": utc(), "argv": sys.argv, "code": os.path.abspath(a.code), "set": os.path.abspath(a.set), "python": PY,
            "parts": [p for p in ("A", "B") if p in a.parts.split(",")],
            "load": open("/proc/loadavg").read().split()[:3] if os.path.exists("/proc/loadavg") else None}
    boards_out = []
    rc = 0
    try:
        exp = jload(a.expect)
        if not exp:
            raise Stop("cannot read %s" % a.expect)
        meta["expect"] = exp
        code = meta["code"]
        meta["package"] = jload(os.path.join(code, "PACKAGE.json"))
        if not str((meta["package"] or {}).get("commit") or "").startswith(exp["old_router_commit"]):
            raise Stop("tag %s: PACKAGE.json commit %s, expected %s" % (code, (meta["package"] or {}).get("commit"),
                                                                        exp["old_router_commit"]))
        new_files = {}
        for rel, newp, ko, kn in (("router/py/signoff.py", a.new_signoff, "old_signoff_sha256", "new_signoff_sha256"),
                                  ("router/py/pipeline.py", a.new_pipeline, "old_pipeline_sha256", "new_pipeline_sha256")):
            s_old = sha(os.path.join(code, *rel.split("/")))
            if s_old != exp[ko]:
                raise Stop("tag %s sha256 %s, expected %s" % (rel, s_old, exp[ko]))
            with open(newp, "rb") as f:
                b = f.read().replace(b"\r\n", b"\n")
            if hashlib.sha256(b).hexdigest() != exp[kn]:
                raise Stop("%s sha256 %s (CR stripped), expected %s" % (newp, hashlib.sha256(b).hexdigest(), exp[kn]))
            new_files[rel] = b
        for h in HOOK.values():
            if h in os.environ:
                raise Stop("%s is set in the driver's environment; unset it" % h)
        free = shutil.disk_usage(out).free / 1e9
        meta["disk_free_gb"] = round(free, 1)
        if free < 15:
            raise Stop("%.1f GB free under %s, need 15" % (free, out))
        meta["kicad"] = kicad_info(code)
        trees, meta["trees"] = build_trees(out, code, new_files)
        sel = [x for x in a.boards.split(",") if x]
        meta["boards"] = {p: [b for b in (S0_BOARDS if p == "A" else SIGN_BOARDS) if not sel or b[:3] in sel]
                          for p in meta["parts"]}
        fake = os.path.join(out, "pcbr_fake")
        with open(fake, "w", encoding="utf-8") as f:
            f.write(FAKE_PCBR)
        os.chmod(fake, 0o755)
        jdump(os.path.join(out, "ENV.json"), meta)
        me = os.path.abspath(__file__)
        say("start: parts", meta["parts"], "boards", meta["boards"], "kicad", meta["kicad"]["cli_version"])
        for part in meta["parts"]:
            for bid in meta["boards"][part]:
                t0 = time.time()
                info = one_board(part, out, bid, meta["set"], trees, me, fake)
                info["board_s"] = round(time.time() - t0, 1)
                boards_out.append(info)
                say(part, bid, "VERDICT", info["verdict"]["result"], "in %.0f s" % info["board_s"])
    except Stop as e:
        jdump(os.path.join(out, "STOP.json"), {"stop": str(e), "t": utc()})
        say("STOP", e)
        rc = 2
    except Exception as e:  # noqa: BLE001  (a fault of this script or of an input: stop with the traceback)
        import traceback
        jdump(os.path.join(out, "STOP.json"), {"stop": "unexpected: %r" % (e,), "tail": traceback.format_exc()[-4000:],
                                              "t": utc()})
        say("STOP unexpected", repr(e))
        rc = 2
    meta["t1"] = utc()
    jdump(os.path.join(out, "ENV.json"), meta)
    if boards_out:
        verdict, md = summary_md(meta, boards_out)
        with open(os.path.join(out, "SUMMARY.md"), "w", encoding="utf-8") as f:
            f.write(md)
        jdump(os.path.join(out, "SUMMARY.json"), {"verdict": verdict, "meta": meta,
                                                   "boards": {"%s %s" % (b["part"], b["id"]): b["verdict"] for b in boards_out}})
        say("Verdict:", verdict)
        if rc == 0:
            rc = 0 if verdict == "PASS" else 1
    elif rc == 0:
        rc = 1   # no board ran
    return rc


def main(argv):
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("run")
    for k in ("--code", "--set", "--new-signoff", "--new-pipeline", "--expect", "--out"):
        r.add_argument(k, required=True)
    r.add_argument("--parts", default="A,B")
    r.add_argument("--boards", default="")
    o = sp.add_parser("one")
    for k in ("--code", "--wd", "--jd", "--orig", "--id", "--result"):
        o.add_argument(k, required=True)
    o.add_argument("--prime", action="store_true")
    a = ap.parse_args(argv[1:])
    return cmd_run(a) if a.cmd == "run" else cmd_one(a)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
