"""Code and board packages for the Linux box, and safe unpacking (owner: G). Any python >= 3.8.

  python pack.py code   --out DIR [--commit HEAD]       router at <commit> (git archive) + harness\\,
                        [--not-for-scored-run]           tools\\, constraints\\, box\\, baseline\\ from the working copy
  python pack.py data   --out DIR --queues q1,q3,..     the boards those queues name (+ .kicad_pro/.kicad_dru)
                        [--k9] [--pin REF_PIN_<id>.json --pin-root DIR] [--extra FILE]   K9 sources of hard boards;
                                                         the reference pin (manifest + the boards' pinned files)

`code` is never a scored run's package (JUDGE_MERGED X10.1, 3.7: those come from box/pack_commit.py only). It refuses
a judge tree in which any file it would pack under harness\\, tools\\ or box\\ is not HEAD's blob (changed, untracked
or ignored, or missing; Q's R66) unless --not-for-scored-run marks the package so (PACKAGE.json: packed_by
"box/pack.py", not_for_scored_run, judge_dirty_files, judge_trees_equal_commit false). A clean tree's judge part is
packed from HEAD itself (git archive) and bound to it: judge_git, judge_trees_equal_commit true. `data --pin` ships the
pin (1.1; the fr_pcbworld caches are never shipped, --refs is refused): the manifest as
judge_pins/<pin id>/REF_PIN_<pin id>.json and each queue board's pinned files from --pin-root (under the data root),
every one checked against the manifest's sha256 first.
  python pack.py unpack <archive.tar.xz> <dest>          refuses absolute paths and '..'
  python pack.py split  <file> [--mb 8] [--dir D]        <file>.partNNN + <file>.parts (name size sha256 per part)
  python pack.py sha256 <file>

Archives are tar.xz with forward-slash member names. `code` writes PACKAGE.json at the archive
root (commit, tag, sha256 of every file); `data` writes DATA_MANIFEST_<hash>.json (paths relative
to the data root, i.e. C:\\Users\\notin\\pcb-route-data on the PC and $PCBR_DATA on the box).
Shell scripts (*.sh) are packed with CR stripped. The archive name holds the tag or the manifest
hash, so the same content is never sent twice. Prints the archive path, size and sha256.
"""
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
import plat  # noqa: E402

GIT_WIN = r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe"
GIT = os.environ.get("PCBR_GIT") or (GIT_WIN if plat.IS_WIN and os.path.exists(GIT_WIN) else "git")
SKIP_DIRS = {"__pycache__", ".git", "target"}
SKIP_EXT = {".pyc", ".pyo"}
HARD_RE = re.compile(r"^H(\d+)_")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _add_bytes(tf, name, data, mtime=None):
    ti = tarfile.TarInfo(name)
    ti.size = len(data)
    ti.mtime = int(mtime or time.time())
    ti.mode = 0o755 if name.endswith(".sh") else 0o644
    tf.addfile(ti, io.BytesIO(data))


def _walk(top):
    for dp, dns, fns in os.walk(top):
        dns[:] = sorted(d for d in dns if d not in SKIP_DIRS)
        for fn in sorted(fns):
            if os.path.splitext(fn)[1].lower() in SKIP_EXT:
                continue
            yield os.path.join(dp, fn)


def _finish(out_path, tmp):
    os.replace(tmp, out_path)
    print(json.dumps({"archive": out_path, "bytes": os.path.getsize(out_path), "sha256": sha256_file(out_path)}))


JUDGE_TREES = ("harness", "tools", "box")   # X10.1: every packed file under these must be the judge commit's


def judge_files():
    """The files pack.py's walk packs from the judge trees: {path relative to ROOT, / separated: absolute path}."""
    out = {}
    for sub in JUDGE_TREES:
        top = os.path.join(ROOT, sub)
        if os.path.isdir(top):
            for p in _walk(top):
                out[os.path.relpath(p, ROOT).replace("\\", "/")] = p
    return out


def judge_state():
    """-> (judge HEAD or None, judge_dirty_files, or None without a repo). X10.1 (Q's R66, 11-17): every file pack.py
    would pack under harness/, tools/, box/ must be HEAD's blob. Dirty, "<XY> <path>" sorted by path: git status's code
    (repository's own eol settings, index and HEAD both) for a tracked file that differs; "??" for a file pack.py's walk
    packs that HEAD lacks (untracked or ignored); " D" for a file of HEAD missing from the working tree."""
    jr = subprocess.run([GIT, "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True)
    if jr.returncode != 0:
        return None, None
    head = jr.stdout.strip()
    ls = subprocess.run([GIT, "-C", ROOT, "ls-tree", "-r", "-z", "--name-only", head, "--"] + list(JUDGE_TREES),
                        capture_output=True, check=True).stdout.decode("utf-8")
    tree = {x for x in ls.split("\0") if x}
    st = subprocess.run([GIT, "-C", ROOT, "status", "--porcelain", "-z", "--untracked-files=no", "--"] + list(JUDGE_TREES),
                        capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    out, i = {}, 0
    while i < len(st):
        e = st[i]
        i += 1
        if len(e) < 4:
            continue
        out[e[3:]] = e[:2]
        if e[0] in "RC":   # a rename / copy: the next field is the source path
            out.setdefault(st[i], " D")
            i += 1
    for r in judge_files():
        if r not in tree:
            out[r] = "??"
    for r in tree:
        if not os.path.isfile(os.path.join(ROOT, r)):
            out[r] = " D"
    return head, ["%s %s" % (out[r], r) for r in sorted(out)]


def judge_from_commit(tf, head, files):
    """The judge trees as HEAD holds them (git archive, no eol conversion; *.sh CRs stripped as from the working
    tree) into tf; their sha256 into files."""
    jt = subprocess.run([GIT, "-c", "core.autocrlf=false", "-c", "core.eol=lf", "-C", ROOT, "archive", "--format=tar",
                         head, "--"] + list(JUDGE_TREES), capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(jt), mode="r:") as src:
        for m in src.getmembers():
            if not m.isfile():
                continue
            data = src.extractfile(m).read()
            if m.name.endswith(".sh"):
                data = data.replace(b"\r", b"")
            _add_bytes(tf, m.name, data, m.mtime)
            files[m.name] = hashlib.sha256(data).hexdigest()


def cmd_code(a):
    jhead, jdirty = judge_state()
    if jdirty and not a.not_for_scored_run:   # X10.1: before anything is written
        raise SystemExit("judge tree %s has files under %s that are not its HEAD's (changed, untracked or ignored, or "
                         "missing): %s. A scored run's package comes from box/pack_commit.py (JUDGE_MERGED X10.1, 3.7); "
                         "--not-for-scored-run packs it marked so." % (ROOT, ", ".join(JUDGE_TREES), jdirty[:10]))
    clean = jhead is not None and not jdirty   # R66: the judge part is HEAD's own bytes, bound to it
    router = os.path.join(ROOT, "router")
    git = [GIT, "-c", "core.autocrlf=false", "-c", "core.eol=lf", "-C", router]
    commit = subprocess.run(git + ["rev-parse", a.commit], capture_output=True, text=True, check=True).stdout.strip()
    short = commit[:7]
    tag = "%s-%s" % (short, time.strftime("%Y%m%d%H%M"))
    tar_bytes = subprocess.run(git + ["archive", "--format=tar", commit], capture_output=True, check=True).stdout
    os.makedirs(a.out, exist_ok=True)
    out_path = os.path.join(a.out, "code_%s.tar.xz" % tag)
    tmp = out_path + ".tmp"
    files = {}
    with tarfile.open(tmp, "w:xz", preset=6) as tf:
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:") as src:
            for m in src.getmembers():
                if not m.isfile():
                    continue
                data = src.extractfile(m).read()
                name = "router/" + m.name
                _add_bytes(tf, name, data, m.mtime)
                files[name] = hashlib.sha256(data).hexdigest()
        if clean:
            judge_from_commit(tf, jhead, files)
        for sub in ("harness", "tools", "constraints", "box", "baseline"):  # constraints: judge_hard (codecopy part)
            top = os.path.join(ROOT, sub)
            if not os.path.isdir(top) or (clean and sub in JUDGE_TREES):
                continue
            for p in _walk(top):
                rel = os.path.relpath(p, ROOT).replace("\\", "/")
                with open(p, "rb") as f:
                    data = f.read()
                if rel.endswith(".sh"):
                    data = data.replace(b"\r", b"")  # CRs from PowerShell-made files break bash
                _add_bytes(tf, rel, data, os.path.getmtime(p))
                files[rel] = hashlib.sha256(data).hexdigest()
        status = subprocess.run(git + ["status", "--porcelain", "--untracked-files=no"], capture_output=True,
                                text=True).stdout.splitlines()
        # judge code: harness\, tools\ and box\ are the judge repo at ROOT. Clean (every file pack.py would pack is
        # HEAD's, R66): packed from HEAD itself (git archive), judge_trees_equal_commit true. Otherwise (only with
        # --not-for-scored-run) from the working tree: HEAD plus the dirty files, no commit name (X10.1)
        judge = {"judge_git": jhead, "judge_dirty_files": jdirty, "packed_by": "box/pack.py",
                 "not_for_scored_run": bool(a.not_for_scored_run), "judge_trees_equal_commit": clean,
                 "judge_from": ("git archive %s -- %s" % (jhead, " ".join(JUDGE_TREES))) if clean else
                 "working tree (dirty: no commit name, JUDGE_MERGED X10.1)"}
        pkg = {"tag": tag, "commit": commit, "created_utc": plat.now_utc(), "router_dirty_files_not_packed": status,
               "files": files, **judge}
        _add_bytes(tf, "PACKAGE.json", json.dumps(pkg, indent=1).encode("utf-8"))
    _finish(out_path, tmp)
    print(json.dumps({"tag": tag, "commit": commit, "files": len(files), "router_dirty_not_packed": len(status),
                      "judge_git": judge["judge_git"], "judge_dirty": len(judge["judge_dirty_files"] or [])}))


def _board_files(pcb):
    """The board and its project / rule files with the same stem."""
    out = [pcb]
    stem = os.path.splitext(pcb)[0]
    for ext in (".kicad_pro", ".kicad_dru"):
        if os.path.exists(stem + ext):
            out.append(stem + ext)
    return out


def _k9_files(bid):
    m = HARD_RE.match(bid)
    if not m:
        return []
    slug = bid[1:]
    d = plat.data("boards", "hardtier_k9", slug)
    out = []
    for rel in ("ref_refill.kicad_pcb", "ref_refill.kicad_pro", "ref_refill.kicad_dru", "ref.kicad_pcb",
                "ref.kicad_pro", os.path.join("constraints", "hard.kicad_dru")):
        p = os.path.join(d, rel)
        if os.path.exists(p):
            out.append(p)
    return out


def _queue_path(q):
    if os.path.exists(q):
        return q
    p = os.path.join(ROOT, "baseline", q if q.endswith(".json") else q + ".json")
    if os.path.exists(p):
        return p
    p = os.path.join(HERE, q if q.endswith(".json") else q + ".json")
    if os.path.exists(p):
        return p
    raise SystemExit("no queue file " + q)


def _pin_files(pin, pin_root, ids):
    """1.1 / 1.5: the pin's manifest and the boards' pinned files, each checked against the manifest. -> (the
    manifest's archive name, its bytes, [pinned file paths]); a missing board or file or a wrong sha256 stops the
    package before anything is written."""
    with open(pin, "rb") as f:
        mb = f.read()
    man = json.loads(mb.decode("utf-8"))
    root = os.path.abspath(pin_root)
    rel_root = os.path.relpath(root, os.path.abspath(plat.DATA))
    if rel_root.startswith(".."):
        raise SystemExit("--pin-root %s is not under the data root %s" % (root, plat.DATA))
    out, bad = [], []
    for bid in ids:
        pb = (man.get("boards") or {}).get(bid)
        if not pb:
            bad.append("%s: not in pin %s" % (bid, man.get("pin_id")))
            continue
        for name, want in sorted((pb.get("files") or {}).items()):
            p = os.path.join(root, pb["set"], bid, name)
            if not os.path.exists(p):
                bad.append("%s: %s missing" % (bid, p))
            elif sha256_file(p) != want:
                bad.append("%s: %s sha256 differs from the manifest" % (bid, p))
            else:
                out.append(p)
    if bad:
        raise SystemExit("pin %s: %d problems, nothing packed: %s" % (man.get("pin_id"), len(bad), bad[:5]))
    return "%s/REF_PIN_%s.json" % (rel_root.replace("\\", "/"), man["pin_id"]), mb, out


def cmd_data(a):
    if a.refs:
        raise SystemExit("--refs is gone: the fr_pcbworld caches are never a reference (JUDGE_MERGED 1.1); "
                         "ship the pin with --pin REF_PIN_<id>.json --pin-root DIR")
    if bool(a.pin) != bool(a.pin_root):
        raise SystemExit("--pin and --pin-root go together")
    want = []
    missing = []
    ids = []
    for q in [x for x in a.queues.split(",") if x and x != "none"]:
        with open(_queue_path(q), encoding="utf-8") as f:
            boards = json.load(f)
        for b in boards:
            pcb = plat.map_path(b["pcb"])
            if not os.path.exists(pcb):
                missing.append(b["id"])
                continue
            want += _board_files(pcb)
            ids.append(b["id"])
            if a.k9:
                want += _k9_files(b["id"])
    pin_member = None
    if a.pin:
        pin_name, pin_bytes, pinned = _pin_files(a.pin, a.pin_root, ids)
        want += pinned
        pin_member = (pin_name, pin_bytes)
    if a.extra:
        with open(a.extra, encoding="utf-8") as f:
            for x in f:
                x = x.strip()
                if not x or x.startswith("#"):
                    continue
                p = plat.map_path(x)
                if not os.path.isabs(p):  # relative lines are relative to the data root
                    p = os.path.join(plat.DATA, *x.replace("\\", "/").split("/"))
                want.append(p)
    seen, files = set(), []
    for p in want:
        ap = os.path.abspath(p)
        if ap.lower() in seen:
            continue
        seen.add(ap.lower())
        files.append(ap)
    droot = os.path.abspath(plat.DATA)
    man = {}
    for p in files:
        rel = os.path.relpath(p, droot)
        if rel.startswith(".."):
            raise SystemExit("not under the data root: " + p)
        man[rel.replace("\\", "/")] = {"bytes": os.path.getsize(p), "sha256": sha256_file(p)}
    if pin_member:   # the manifest lives in the judge repo (R\pins); it is packed under the pin's dir
        man[pin_member[0]] = {"bytes": len(pin_member[1]), "sha256": hashlib.sha256(pin_member[1]).hexdigest(),
                              "from": os.path.abspath(a.pin)}
    mh = hashlib.sha256(json.dumps(man, sort_keys=True).encode()).hexdigest()[:12]
    os.makedirs(a.out, exist_ok=True)
    out_path = os.path.join(a.out, "data_%s.tar.xz" % mh)
    if os.path.exists(out_path):
        print("unchanged", file=sys.stderr)
        _finish_existing(out_path)
    else:
        tmp = out_path + ".tmp"
        with tarfile.open(tmp, "w:xz", preset=a.preset) as tf:
            for rel in sorted(man):
                if pin_member and rel == pin_member[0]:
                    _add_bytes(tf, rel, pin_member[1])
                    continue
                tf.add(os.path.join(droot, rel.replace("/", os.sep)), arcname=rel, recursive=False)
            _add_bytes(tf, "DATA_MANIFEST_%s.json" % mh, json.dumps({"hash": mh, "files": man}, indent=1).encode())
        _finish(out_path, tmp)
    print(json.dumps({"manifest": mh, "files": len(man), "raw_bytes": sum(v["bytes"] for v in man.values()),
                      "missing_boards": missing}))


def _finish_existing(out_path):
    print(json.dumps({"archive": out_path, "bytes": os.path.getsize(out_path), "sha256": sha256_file(out_path)}))


def _safe_members(tf, dest):
    base = os.path.realpath(dest)
    for m in tf.getmembers():
        name = m.name.replace("\\", "/")
        if name.startswith("/") or re.match(r"^[A-Za-z]:", name) or ".." in name.split("/"):
            raise SystemExit("unsafe member " + m.name)
        if not (m.isfile() or m.isdir()):
            raise SystemExit("not a file or dir: " + m.name)
        tgt = os.path.realpath(os.path.join(base, name))
        if not (tgt == base or tgt.startswith(base + os.sep)):
            raise SystemExit("outside dest: " + m.name)
        yield m


def cmd_unpack(a):
    os.makedirs(a.dest, exist_ok=True)
    n = 0
    kw = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
    with tarfile.open(a.archive, "r:*") as tf:
        for m in list(_safe_members(tf, a.dest)):
            tf.extract(m, a.dest, **kw)
            n += 1
    print(json.dumps({"unpacked": n, "dest": os.path.abspath(a.dest)}))


def cmd_split(a):
    size = int(a.mb * (1 << 20))
    parts = []
    base = os.path.join(a.dir, os.path.basename(a.file)) if a.dir else a.file
    if a.dir:
        os.makedirs(a.dir, exist_ok=True)
    with open(a.file, "rb") as f:
        k = 0
        while True:
            blk = f.read(size)
            if not blk:
                break
            name = "%s.part%03d" % (base, k)
            with open(name, "wb") as g:
                g.write(blk)
            parts.append((os.path.basename(name), len(blk), hashlib.sha256(blk).hexdigest()))
            k += 1
    with open(base + ".parts", "w", encoding="ascii", newline="\n") as f:
        for p in parts:
            f.write("%s %d %s\n" % p)
    print(json.dumps({"file": a.file, "parts": len(parts), "sha256": sha256_file(a.file)}))


def main(argv):
    ap = argparse.ArgumentParser(prog="pack.py")
    sub = ap.add_subparsers(dest="mode")
    c = sub.add_parser("code")
    c.add_argument("--out", required=True)
    c.add_argument("--commit", default="HEAD")
    c.add_argument("--not-for-scored-run", action="store_true",
                   help="pack a judge tree with changed files, marked so in PACKAGE.json (JUDGE_MERGED X10.1)")
    d = sub.add_parser("data")
    d.add_argument("--out", required=True)
    d.add_argument("--queues", required=True)
    d.add_argument("--k9", action="store_true")
    d.add_argument("--refs", action="store_true", help="refused: the fr_pcbworld caches are not shipped (1.1)")
    d.add_argument("--pin", help="the pin's manifest REF_PIN_<id>.json: ship it and the queue boards' pinned files")
    d.add_argument("--pin-root", help="the pin's files root (<data root>\\judge_pins\\<pin id>)")
    d.add_argument("--extra")
    d.add_argument("--preset", type=int, default=6, help="xz preset (3 is about 3x faster on board text)")
    u = sub.add_parser("unpack")
    u.add_argument("archive")
    u.add_argument("dest")
    s = sub.add_parser("split")
    s.add_argument("file")
    s.add_argument("--mb", type=float, default=8.0)
    s.add_argument("--dir", help="write the parts here (default: next to the file)")
    h = sub.add_parser("sha256")
    h.add_argument("file")
    a = ap.parse_args(argv)
    if a.mode == "code":
        return cmd_code(a)
    if a.mode == "data":
        return cmd_data(a)
    if a.mode == "unpack":
        return cmd_unpack(a)
    if a.mode == "split":
        return cmd_split(a)
    if a.mode == "sha256":
        print(sha256_file(a.file))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]) or 0)
