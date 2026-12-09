"""FX-KEEP: the keep manifest's writer (AUDIT_MERGED M36, K_B.md:304; JM 5.1 :322 "A scored run keeps, until its
verdict's check is closed: per job, every KiCad report, the project and rule-file copies each KiCad step loaded, the
routes and board files the sign-off read, pipeline.json, the logs and the run record; a content store (one blob per
sha256, one manifest per job) is allowed"; form J 18:37, valid.py 5.7c; coordinator 11-17 after M26 U: the replay
records kicad_fail\\<step>_replay*.json are listed and stored). Against expected.json, written before the code. Light:
files only, no KiCad, no pcbr.

  venv python -B -I tools/fixtures/keep/run_fx.py --work <new dir>     (from a combo tree: box\\ + router\\py)

box/run_set.py:
- keep_job(root, bid, job_dir=None) -> {"path", ...}: writes boards/<id>/KEEP.json {job, files: [{path, sha256,
  size, stat}]} once (a later job of the same id: KEEP_2.json, ...), path relative to boards/<id> with "/": every
  regular file under boards/<id>, under judge/<id> ("../../judge/<id>/...") and under the job's config dir job_dir
  ("../../kcfg/<job>/..."), and every input a replay record of the job names (inputs_before / inputs_after keys,
  wherever they are: coordinator 11-17 after K-L20, "every replay input in KEEP.json"), never a keep manifest; stat
  {size, mtime_ns, ctime_ns, ino, dev} at the job's end; each file's blob at <root>/store/<sha256> (one per sha256, an
  existing blob is checked, never written over; a blob that is not its sha256: an error, no manifest).
- Driver.work calls it for every scored job before the job's row is written.
"""
import hashlib
import inspect
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, "box"))
ARGV = sys.argv[1:]
WORK = ARGV[ARGV.index("--work") + 1] if "--work" in ARGV else None
RESULTS = []


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def wtext(p, text):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def manifest(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def job(S, bid, extra=(), prog="prog.py"):
    """a finished job's files: boards/<id>, judge/<id>, kcfg/<id> (its two config copies). Its replay record names two
    inputs: the board file in the job and a program outside every job folder (WORK/outside/<prog>, as a step's script
    in the code tree)"""
    b = os.path.join(S, "boards", bid)
    outside = os.path.join(os.path.dirname(S), "outside", prog)
    ins = {os.path.join(b, "bare.kicad_pcb"): {"size": 1}, outside: {"size": 1}}
    rec = json.dumps({"format": 1, "step": "apply", "call_id": bid, "inputs_before": ins, "inputs_after": ins})
    for rel, t in (("RUNARGS.json", '{"id": "%s"}' % bid), ("pipeline.json", "{}"), ("opt.routes", "routes %s" % bid),
                   ("board.pcbr", "pcbr %s" % bid), ("bench.log", "log"), ("bare.kicad_pcb", "(kicad_pcb %s)" % bid),
                   ("out.kicad_pcb", "(kicad_pcb out)"), ("out_stats.json", "{}"), ("kicad_steps.jsonl", ""),
                   ("kicad_fail/apply_replay.json", rec),
                   ("kicad_fail/apply_try1/stderr.txt", "err")) + tuple(extra):
        wtext(os.path.join(b, *rel.split("/")), t)
    wtext(os.path.join(S, "judge", bid, "judge.json"), '{"judge": "%s"}' % bid)
    wtext(os.path.join(S, "judge", bid, "ref", "ref.kicad_pcb"), "(kicad_pcb ref)")
    for side in ("board", "judge"):
        wtext(os.path.join(S, "kcfg", bid, side, "config", "kicad", "9.0", "kicad_common.json"), '{"lang": "zh"}')
    return b


def main():
    if not WORK or os.path.exists(WORK):
        sys.exit("usage: run_fx.py --work <new dir>")
    os.makedirs(WORK)
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    try:
        import run_set as RS
        kj = RS.keep_job
    except Exception as ex:  # noqa: BLE001
        RS, kj = None, None
        print("note: run_set.keep_job: %r" % (ex,))
    S = os.path.join(WORK, "set")
    wtext(os.path.join(WORK, "outside", "prog.py"), "# a step's program outside the job\n")
    b1 = job(S, "b1")

    def stats_of(top):
        out = {}
        for dp, dn, fn in os.walk(top):
            for n in fn:
                s = os.stat(os.path.join(dp, n))
                out[os.path.normcase(os.path.abspath(os.path.join(dp, n)))] = {
                    "size": s.st_size, "mtime_ns": s.st_mtime_ns, "ctime_ns": s.st_ctime_ns, "ino": s.st_ino, "dev": s.st_dev}
        return out
    # K10: the stats as the job left them, before keep_job (a hard link changes a file's ctime on Linux: the manifest
    # holds the stat at the job's end, the one a replay record's after-stat is compared with)
    pre1 = {}
    for top in (b1, os.path.join(S, "judge", "b1"), os.path.join(S, "kcfg", "b1"), os.path.join(WORK, "outside")):
        pre1.update(stats_of(top))
    res = None
    try:
        res = kj(S, "b1", job_dir=os.path.join(S, "kcfg", "b1")) if kj else None
    except Exception as ex:  # noqa: BLE001
        print("note: keep_job b1: %r" % (ex,))
    m1 = manifest(os.path.join(b1, "KEEP.json")) or {}
    files = [e for e in (m1.get("files") or []) if isinstance(e, dict)]
    case("K1 KEEP.json {job, files}: every file of the job's boards, judge and config folders and every input its replay "
         "records name (a program outside the job too), by its path from boards/<id>, and no keep manifest",
         {"form": isinstance(m1.get("files"), list) and "job" in m1, "paths": sorted(str(e.get("path")) for e in files)},
         exp["K1"])

    def stat_end(e):
        return pre1.get(os.path.normcase(os.path.normpath(os.path.join(b1, *str(e.get("path")).split("/")))))
    case("K10 each entry carries its file's stat at the job's end (size, mtime_ns, ctime_ns, ino, dev), as the job left "
         "it, before keep_job: kind8 compares it with the stat a replay record took after the step's last attempt",
         bool(files) and all(e.get("stat") == stat_end(e) for e in files), exp["K10"])

    def entry_ok(e, bd):
        p = os.path.join(bd, *str(e.get("path")).split("/"))
        blob = os.path.join(S, "store", str(e.get("sha256")))
        return (os.path.isfile(p) and sha(p) == e.get("sha256") and os.path.getsize(p) == e.get("size")
                and os.path.isfile(blob) and sha(blob) == e.get("sha256") and os.path.getsize(blob) == e.get("size"))
    case("K2 each entry is its file's sha256 and size, and the store holds that blob", bool(files) and all(entry_ok(e, b1) for e in files),
         exp["K2"])
    rp = os.path.join(b1, "kicad_fail", "apply_replay.json")
    try:
        kl = RS.keep_listed(S, "b1", rp, sha(rp)) if RS else "no run_set"
    except Exception as ex:  # noqa: BLE001
        kl = "error %r" % (ex,)
    case("K3 kind8's keep_listed finds the replay record in the manifest and the store", kl, exp["K3"])
    names = {str(e.get("path")) for e in files}
    case("K4 5.7c's names: the run record, pipeline.json and the routes and board the sign-off read",
         {n: n in names for n in ("RUNARGS.json", "pipeline.json", "opt.routes", "board.pcbr")}, exp["K4"])
    k1_bytes = open(os.path.join(b1, "KEEP.json"), "rb").read() if os.path.exists(os.path.join(b1, "KEEP.json")) else None
    res2 = None
    try:
        res2 = kj(S, "b1", job_dir=os.path.join(S, "kcfg", "b1")) if kj else None
    except Exception as ex:  # noqa: BLE001
        print("note: keep_job b1 again: %r" % (ex,))
    m2 = manifest(os.path.join(b1, "KEEP_2.json")) or {}
    case("K5 written once: a second job of the id leaves KEEP.json as it was and writes KEEP_2.json; no manifest lists a "
         "manifest", {"KEEP.json unchanged": k1_bytes is not None and open(os.path.join(b1, "KEEP.json"), "rb").read() == k1_bytes,
                      "KEEP_2.json": isinstance(m2.get("files"), list),
                      "returned paths": [os.path.basename(str((r or {}).get("path"))) for r in (res, res2)],
                      "no manifest listed": not any(os.path.basename(str(e.get("path"))).startswith("KEEP")
                                                    for e in (m1.get("files") or []) + (m2.get("files") or []))}, exp["K5"])
    b2 = job(S, "b2", extra=(("same_as_b1.txt", "routes b1"),))   # its bytes are b1's opt.routes
    try:
        kj(S, "b2", job_dir=os.path.join(S, "kcfg", "b2")) if kj else None
    except Exception as ex:  # noqa: BLE001
        print("note: keep_job b2: %r" % (ex,))
    shas = set()
    for bd in (b1, b2):
        for n in ("KEEP.json", "KEEP_2.json"):
            for e in ((manifest(os.path.join(bd, n)) or {}).get("files") or []):
                shas.add(e.get("sha256"))
    st = os.path.join(S, "store")
    blobs = sorted(os.listdir(st)) if os.path.isdir(st) else []
    case("K6 one blob per sha256: the store holds exactly the manifests' sha256s",
         {"blobs = sha256s": bool(blobs) and set(blobs) == shas, "fewer blobs than entries": len(blobs) < sum(
             len((manifest(os.path.join(bd, "KEEP.json")) or {}).get("files") or []) for bd in (b1, b2))}, exp["K6"])
    b3 = job(S, "b3", extra=(("planted.txt", "the real bytes"),))
    h = hashlib.sha256(b"the real bytes").hexdigest()
    wtext(os.path.join(st, h), "other bytes")   # a blob under that name that is not its sha256
    planted = sha(os.path.join(st, h))
    got7 = None
    try:
        kj(S, "b3", job_dir=os.path.join(S, "kcfg", "b3")) if kj else None
        got7 = "no error"
    except Exception as ex:  # noqa: BLE001
        got7 = "error"
    case("K7 a store blob that is not its sha256: an error, no manifest, the blob not written over",
         {"raised": got7, "no KEEP.json": not os.path.exists(os.path.join(b3, "KEEP.json")),
          "blob unchanged": sha(os.path.join(st, h)) == planted}, exp["K7"])
    wtext(os.path.join(S, "judge", "b4", "seed.json"), "{}")   # a pin-check failure: no board folder, the judge seed only
    try:
        kj(S, "b4", job_dir=None) if kj else None
    except Exception as ex:  # noqa: BLE001
        print("note: keep_job b4: %r" % (ex,))
    m4 = manifest(os.path.join(S, "boards", "b4", "KEEP.json"))
    case("K8 a job with no board folder (a pin-check failure row) still gets its manifest",
         None if m4 is None else sorted(str(e.get("path")) for e in m4.get("files") or []), exp["K8"])
    # Driver.work's body, with Driver._work where the driver has it: on link 1 L's M04 / M05 / M02 commit (link 1
    # ec8bc13) moved the job's body from work into _work (J, 11-17 15:3x, a test changed after it failed on the merged
    # tree; expected value unchanged)
    try:
        src = "".join(inspect.getsource(getattr(RS.Driver, n)) for n in ("work", "_work")
                      if hasattr(RS.Driver, n)) if RS else ""
    except Exception:  # noqa: BLE001
        src = ""
    i_keep, i_row = src.find("keep_job("), src.find("self.rows_path")
    case("K9 Driver.work writes the job's manifest for a scored job, before its row",
         {"calls keep_job": i_keep >= 0, "before the row": 0 <= i_keep < i_row, "scored only": "self.scored" in src[max(0, i_keep - 300):i_keep]},
         exp["K9"])
    # K11 (coordinator 11-17 question 1): keep_job is outside every clock. The board's timeout is run_one_lockfair's
    # wait loop on the board's process, time_s is set there or by the board's process; the job's wall_s and the M05
    # monitor's samples end before keep_job; nothing re-times the row after it.
    i_run, i_wall = src.find("run_one_lockfair("), src.find('"wall_s"')
    i_mon = src.rfind("stop_ev.set()", 0, i_keep) if i_keep >= 0 else -1
    case("K11 keep_job runs after the board's process and its timeout (run_one_lockfair), after wall_s and after the job's "
         "load monitor stopped, before the row; no time is set on the row after it (coordinator 11-17 question 1)",
         {"after run_one_lockfair": 0 <= i_run < i_keep, "after wall_s": 0 <= i_wall < i_keep,
          "after the monitor stopped": 0 <= i_mon < i_keep, "before the row": 0 <= i_keep < i_row,
          "no time set after it": i_keep >= 0 and not any(k in src[i_keep:] for k in ('["time_s"] =', '["wall_s"] =',
                                                                                         "timeout"))},
         exp["K11"])

    # K12 (coordinator 11-17 question 2): a new blob of a file in the job's own folders is a hard link to it (0 bytes
    # stored); a replay input outside them is copied, counted in stored_bytes
    wtext(os.path.join(WORK, "outside", "prog5.py"), "# prog5\n")
    b5 = job(S, "b5", prog="prog5.py")
    res5 = None
    try:
        res5 = kj(S, "b5", job_dir=os.path.join(S, "kcfg", "b5")) if kj else None
    except Exception as ex:  # noqa: BLE001
        print("note: keep_job b5: %r" % (ex,))
    m5 = manifest(os.path.join(b5, "KEEP.json")) or {}

    def same_file(a, b):
        try:
            return os.path.samefile(a, b)
        except OSError:
            return False
    own_tops = [os.path.normcase(os.path.abspath(t)) + os.sep for t in
                (b5, os.path.join(S, "judge", "b5"), os.path.join(S, "kcfg", "b5"))]
    linked, copied = [], []
    for e in m5.get("files") or []:
        p = os.path.normpath(os.path.join(b5, *str(e.get("path")).split("/")))
        if e.get("store") == "have":
            continue
        blob = os.path.join(S, "store", str(e.get("sha256")))
        own = any(os.path.normcase(p).startswith(t) for t in own_tops)
        (linked if own else copied).append((own, same_file(blob, p)))
    case("K12 a new blob of a file in the job's own folders is a hard link to that file (stored_bytes 0 for it); a replay "
         "input outside them (a step's program) is copied and its bytes counted in stored_bytes",
         {"job files linked": bool(linked) and all(s for _, s in linked), "outside input copied": copied == [(False, False)],
          "linked": (res5 or {}).get("linked"), "copied": (res5 or {}).get("copied"),
          "stored_bytes": (res5 or {}).get("stored_bytes"), "manifest stored_bytes": m5.get("stored_bytes")},
         exp["K12"])

    # K13: the choice for "a kept file changed later is still found" (coordinator 11-17 question 2): the sha256 is
    # computed again (valid 5.7c hashes every blob and the job's file; kind8 hashes the inputs in the job and the copy);
    # a linked blob is the job's file, so an in-place write after the keep shows in both
    e5 = next((e for e in m5.get("files") or [] if e.get("path") == "opt.routes"), None)
    if e5:
        with open(os.path.join(b5, "opt.routes"), "w", encoding="utf-8", newline="\n") as f:
            f.write("routes b5, written again after the keep")
    blob5 = os.path.join(S, "store", str((e5 or {}).get("sha256")))
    case("K13 a linked job file written in place after the keep: its blob's sha256 and the file's are no longer the "
         "manifest's (valid 5.7c and kind8 compute the sha256 again and fail it)",
         {"blob sha256 not the manifest's": bool(e5) and os.path.isfile(blob5) and sha(blob5) != e5.get("sha256"),
          "file sha256 not the manifest's": bool(e5) and sha(os.path.join(b5, "opt.routes")) != e5.get("sha256")},
         exp["K13"])

    # K14: a link that cannot be made (another file system; NTFS's 1023 links per file; a file system without hard
    # links: os.link raises OSError) -> a copy, its bytes in stored_bytes
    b6 = job(S, "b6")
    st6 = os.path.join(S, "store")
    before6 = set(os.listdir(st6)) if os.path.isdir(st6) else set()
    res6, real_link = None, os.link

    def no_link(*a, **k):
        raise OSError(31, "Too many links (fixture)")
    os.link = no_link
    try:
        res6 = kj(S, "b6", job_dir=os.path.join(S, "kcfg", "b6")) if kj else None
    except Exception as ex:  # noqa: BLE001
        print("note: keep_job b6: %r" % (ex,))
    finally:
        os.link = real_link
    m6 = manifest(os.path.join(b6, "KEEP.json")) or {}
    new6 = sorted(set(os.listdir(st6)) - before6) if os.path.isdir(st6) else []
    new_bytes = sum(os.path.getsize(os.path.join(st6, n)) for n in new6)
    case("K14 os.link refused (OSError, as NTFS past 1023 links or another file system): every new blob is a copy, "
         "stored_bytes is the new blobs' bytes",
         {"no blob is a job file": bool(new6) and not any(
             same_file(os.path.join(st6, n), os.path.normpath(os.path.join(b6, *str(e.get("path")).split("/"))))
             for n in new6 for e in m6.get("files") or [] if e.get("sha256") == n),
          "linked": (res6 or {}).get("linked"), "copied": (res6 or {}).get("copied"),
          "stored_bytes = the new blobs' bytes": (res6 or {}).get("stored_bytes") == new_bytes and new_bytes > 0,
          "manifest stored_bytes = returned": m6.get("stored_bytes") == (res6 or {}).get("stored_bytes")},
         exp["K14"])

    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-KEEP %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad), WORK))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
