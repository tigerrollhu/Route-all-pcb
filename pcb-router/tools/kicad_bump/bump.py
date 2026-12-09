"""Bring one KiCad release into the registry (harness/kicad_versions.py) without hand work (user 12-08).

    python tools/kicad_bump/bump.py --ver 10.0.6 --root <install root> --boards <dir | file.kicad_pcb ...>
        [--py <kicad python> --cli <kicad-cli>]   (Linux: box/kicad_build_version.sh's /opt/kicad/<ver> wrapper paths)
        [--work <dir>] [--limits S3=120,S5=60] [--ref <judge rows .jsonl>] [--register]

Steps, all KiCad starts through `harness/kicad_env.py run --` (private config, launch guard), never the user's config:
  1. template   the judge's pinned template (pc_first_908 / box_first_908) with its kicad/9.0 folder renamed to the
                version's (kicad/10.0), the PC interpreter_path pointed at this install; its listing hash is pinned in
                the registry entry. Same language, same settings as the judge.
  2. probe      pcbnew.Version() and `kicad-cli version` must both name --ver.
  3. format     the newest board format this install writes: load the first board, save it, read `(version N)`.
  4. boards     every board through router/py/pipeline.py on this version, and on the judge (or rows from --ref, the
                same pipeline's earlier judge rows); fields compared per board.
  5. verdict    SUPPORTED when every board ran without error, completion is not lower and excess DRC not higher than
                the judge's; BROKEN otherwise (per-board reasons). --register writes a SUPPORTED entry to the registry.
                verdict.json in --work either way.
The judge version and every scored number stay as they are: this only decides which installs may read and write a
user's board.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

CODE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HARNESS = os.path.join(CODE, "harness")
sys.path[:0] = [HARNESS, os.path.join(CODE, "box")]
import kicad_versions  # noqa: E402
import kcfg  # noqa: E402

IS_WIN = os.name == "nt"
FIELDS = ("completion", "unconnected", "excess_drc", "vias", "wl_mm", "all4_pipeline", "time_s", "error")


def make_template(ver, root, out_root):
    src = os.path.join(CODE, "box", "kcfg_templates", "pc_first_908" if IS_WIN else "box_first_908")
    dst = os.path.join(out_root, "first_" + ver.replace(".", ""))
    if os.path.exists(dst):
        shutil.move(dst, dst + ".old_%d" % int(time.time()))   # never deleted, moved aside
    shutil.copytree(os.path.join(src, "kicad", "9.0"), os.path.join(dst, "kicad", kicad_versions.cfg_dir(ver)))
    common = os.path.join(dst, "kicad", kicad_versions.cfg_dir(ver), "kicad_common.json")
    with open(common, encoding="utf-8-sig") as f:
        doc = json.load(f)
    if IS_WIN and isinstance(doc.get("system"), dict) and "interpreter_path" in doc["system"]:
        doc["system"]["interpreter_path"] = os.path.join(root, "bin", "pythonw.exe")
    with open(common, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, indent=2)
    if kcfg.libs_outside(dst):
        raise SystemExit("bump: template %s names library paths outside it" % dst)
    return dst, kcfg.listing(dst)["listing_sha256"]


def entry_for(ver, root, py, cli, tpl, sha, status="CANDIDATE", **kw):
    e = {"status": status, "root": root, "py": py, "cli": cli, "template": tpl, "template_sha256": sha}
    e.update(kw)
    return e


def kenv(ver, entry):
    env = dict(os.environ)
    for k in kicad_versions.KEYS:
        env.pop(k, None)
    env.update(kicad_versions.overrides(ver, entry))
    env.pop("PCB_JENV", None)
    return env


def krun(env, argv, timeout=600):
    """one KiCad command through kicad_env.py run -- (its private config and its kicad_step)"""
    p = subprocess.run([sys.executable, os.path.join(HARNESS, "kicad_env.py"), "run", "--"] + argv, env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, p.stdout, p.stderr


PROBE = "import json, pcbnew; print(json.dumps({'pcbnew': pcbnew.Version()}))"
FORMAT = ("import sys, pcbnew; b = pcbnew.LoadBoard(sys.argv[1]); pcbnew.SaveBoard(sys.argv[2], b); "
          "print(open(sys.argv[2], encoding='utf-8').read(400))")


def probe(ver, env, py, cli):
    rc, out, err = krun(env, [py, "-c", PROBE], timeout=300)
    got = None
    if rc == 0:
        try:
            got = json.loads(out.strip().splitlines()[-1])["pcbnew"]
        except (ValueError, IndexError, KeyError):
            got = None
    rc2, out2, err2 = krun(env, [cli, "version"], timeout=120)
    cli_v = out2.strip().splitlines()[0] if rc2 == 0 and out2.strip() else None
    ok = bool(got and got.startswith(ver) and cli_v and cli_v.startswith(ver))
    return ok, {"pcbnew": got, "cli": cli_v, "rc": [rc, rc2], "err": (err or err2)[-2000:]}


def board_format(env, py, board, work):
    tmp = os.path.join(work, "format_probe.kicad_pcb")
    rc, out, err = krun(env, [py, "-c", FORMAT, board, tmp], timeout=600)
    if rc != 0 or not os.path.exists(tmp):
        return None, err[-2000:]
    return kicad_versions.board_file_version(tmp)[0], None


def run_board(env, board, work, limits):
    os.makedirs(work, exist_ok=True)
    argv = [sys.executable, os.path.join(CODE, "router", "py", "pipeline.py"), board, work, "--force"]
    if limits:
        argv += ["--limits", limits]
    t = time.time()
    p = subprocess.run(argv, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    row = None
    for ln in reversed((p.stdout or "").strip().splitlines()):
        try:
            row = json.loads(ln)
            break
        except ValueError:
            continue
    if row is None:
        row = {"error": "no row (rc %s): %s" % (p.returncode, (p.stderr or "")[-1500:])}
    row["_rc"], row["_wall_s"] = p.returncode, round(time.time() - t, 1)
    kline = [ln for ln in (p.stderr or "").splitlines() if ln.startswith("pipeline: KiCad ")]
    row["_kicad"] = kline[0][len("pipeline: KiCad "):] if kline else None
    return {k: row.get(k) for k in FIELDS + ("_rc", "_wall_s", "_kicad")}


def judge_env():
    env = dict(os.environ)
    for k in kicad_versions.KEYS:
        env.pop(k, None)
    return env


def compare(new, ref):
    """-> reasons the new version is worse ([] = fine). A board the judge cannot run either is not the version's fault:
    it is listed as both_failed in the verdict, not counted against the version."""
    if new.get("error") and ref.get("error"):
        return []
    why = []
    if new.get("error"):
        why.append("error: %s" % str(new["error"])[:300])
    if (new.get("completion") or 0) < (ref.get("completion") or 0) - 1e-9:
        why.append("completion %s < judge %s" % (new.get("completion"), ref.get("completion")))
    if (new.get("excess_drc") or 0) > (ref.get("excess_drc") or 0):
        why.append("excess_drc %s > judge %s" % (new.get("excess_drc"), ref.get("excess_drc")))
    return why


def boards_of(args):
    out = []
    for b in args:
        if os.path.isdir(b):
            out += sorted(os.path.join(b, n) for n in os.listdir(b) if n.endswith(".kicad_pcb"))
        else:
            out.append(b)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--ver", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--py")
    ap.add_argument("--cli")
    ap.add_argument("--boards", nargs="+", required=True)
    ap.add_argument("--work")
    ap.add_argument("--limits")
    ap.add_argument("--ref", help="judge rows: jsonl of {board, row} from an earlier bump / run")
    ap.add_argument("--ref-boards", nargs="*", help="judge-side twins by file name (e.g. a demo saved by 9.0.8 for the "
                                                    "same demo saved by the new version)")
    ap.add_argument("--read-boards", nargs="*", default=[],
                    help="boards saved by the new version itself: run on the new version only and must run without "
                         "error (no judge twin compares them: a KiCad-10 file has no net numbers, so its net order is "
                         "not the 9-format twin's)")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--register", action="store_true")
    a = ap.parse_args(argv)
    ver, root = a.ver, os.path.abspath(a.root)
    py = a.py or os.path.join(root, "bin", "python.exe" if IS_WIN else "kpython")
    cli = a.cli or os.path.join(root, "bin", "kicad-cli.exe" if IS_WIN else "kicad-cli")
    work = os.path.abspath(a.work or os.path.join(kicad_versions.data_root(), "kicad_bump", ver))
    os.makedirs(work, exist_ok=True)
    verdict = {"version": ver, "judge": kicad_versions.JUDGE, "root": root, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "steps": {}, "boards": {}, "status": "BROKEN"}

    def done(status=None):
        if status:
            verdict["status"] = status
        verdict["ended"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with open(os.path.join(work, "verdict.json"), "w", encoding="utf-8") as f:
            json.dump(verdict, f, indent=2, sort_keys=True)
        print(json.dumps({"version": ver, "status": verdict["status"], "verdict": os.path.join(work, "verdict.json")}))
        return 0 if verdict["status"] == "SUPPORTED" else 1

    tpl, sha = make_template(ver, root, os.path.join(kicad_versions.data_root(), "kcfg_templates"))
    verdict["steps"]["template"] = {"path": tpl, "sha256": sha}
    entry = entry_for(ver, root, py, cli, tpl, sha)
    env = kenv(ver, entry)

    ok, info = probe(ver, env, py, cli)
    verdict["steps"]["probe"] = info
    if not ok:
        verdict["why"] = "probe: pcbnew / kicad-cli do not run or do not name %s (no SWIG pcbnew = the file-level path is " \
                         "needed: KiCad 11 drops it)" % ver
        return done()

    boards = boards_of(a.boards)
    fmt, ferr = board_format(env, py, boards[0], work)
    verdict["steps"]["board_format"] = {"value": fmt, "err": ferr}
    if not fmt:
        verdict["why"] = "format: LoadBoard / SaveBoard failed"
        return done()

    refs = {}
    if a.ref:
        with open(a.ref, encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    refs[os.path.basename(r["board"])] = r["row"]
    import threading
    from concurrent.futures import ThreadPoolExecutor
    lock = threading.Lock()
    jrows = open(os.path.join(work, "judge_rows.jsonl"), "a", encoding="utf-8")
    refb = {os.path.basename(r): r for r in (a.ref_boards or [])}   # the judge reads this file instead (a 9-format twin)
    bad = [0]

    def one(b):
        name = os.path.basename(b)
        # dir names: never "judge" (router/py/ingest.py's leak guard refuses any path with a judge dir in it)
        new = run_board(env, b, os.path.join(work, "cand", name[:-10]), a.limits)
        ref = refs.get(name)
        if ref is None:
            jb = refb.get(name, b)
            ref = run_board(judge_env(), jb, os.path.join(work, "ref908", name[:-10]), a.limits)
            ref["_board"] = jb
            with lock:
                jrows.write(json.dumps({"board": name, "row": ref}) + "\n")
                jrows.flush()
        why = compare(new, ref)
        with lock:
            bad[0] += bool(why)
            verdict["boards"][name] = {"new": new, "judge": ref, "why": why,
                                       "both_failed": bool(new.get("error") and ref.get("error"))}
            verdict["both_failed"] = sorted(n for n, x in verdict["boards"].items() if x.get("both_failed"))
            done("RUNNING")

    def read_one(b):
        name = os.path.basename(b)
        new = run_board(env, b, os.path.join(work, "read", name[:-10]), a.limits)
        why = ["error: %s" % str(new["error"])[:300]] if new.get("error") or new.get("completion") is None else []
        with lock:
            bad[0] += bool(why)
            verdict.setdefault("read_boards", {})[name] = {"new": new, "why": why}
            done("RUNNING")

    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        list(ex.map(one, boards))
        list(ex.map(read_one, a.read_boards))
    jrows.close()
    bad = bad[0]
    both = len(verdict.get("both_failed") or [])
    status = "SUPPORTED" if bad == 0 and both * 10 <= len(boards) else "BROKEN"
    if bad:
        verdict["why"] = "%d of %d boards worse than the judge or failed" % (bad, len(boards))
    elif status != "SUPPORTED":
        verdict["why"] = "%d of %d boards failed on the judge too: too few boards compared" % (both, len(boards))
    if a.register and status == "SUPPORTED":
        kicad_versions.save_entry(ver, entry_for(ver, root, py, cli, tpl, sha, status="SUPPORTED", board_format=fmt,
                                                 checked=verdict["started"], boards=len(boards),
                                                 verdict=os.path.join(work, "verdict.json")))
        verdict["registered"] = kicad_versions.registry_path()
    return done(status)


if __name__ == "__main__":
    sys.exit(main())
