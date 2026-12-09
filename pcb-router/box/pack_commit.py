"""pack_commit.py --commit <router commit> --judge <judge commit> --out DIR: a code package for the box like
`pack.py code`, but every judge-side part from ONE judge commit (coordinator 11-15 ~19:50Z, the HT-35 ROLES gate: pack
from a clean export of one judge commit, never from the working tree). Owner G.

  router/                 git archive of the router repo at --commit
  harness/ tools/ box/    git archive of the judge repo at --judge (only these trees; a tracked file edited in the
                          working tree is packed as the commit holds it)
  baseline/ constraints/  the judge repo's .gitignore ignores them (2 of 16 and 0 of 16 files tracked on 11-15), so no
                          commit holds them: they come from the working copy, every file listed with sha256 in
                          COMPOSITE.txt and PACKAGE.json and marked "ignored by git, working copy" (the box driver then
                          compares them file by file with the earlier tags' copies)

Checks written to COMPOSITE.txt (packed at the archive root, written beside the archive as COMPOSITE_<tag>.txt, and
printed): for every packed file under harness/, tools/, box/ its git blob id equals the blob id of `git ls-tree -r
--judge` (raw bytes; *.sh as the commit holds them; a blob with a CR is listed and its CRs stripped, as pack.py does);
files per tree against ls-tree; the working tree's state under those trees at pack time (not packed, listed).
PACKAGE.json: tag, commit, judge_git, judge_dirty_files [] (no tracked file from the working tree), files {path: sha256}.
Archive DIR/code_<tag>.tar.xz with tag <router short>-<YYYYMMDDHHMM>, as pack.py names it."""
import argparse
import hashlib
import io
import json
import os
import subprocess
import tarfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GIT = os.environ.get("PCBR_GIT") or r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe"
JUDGE_TREES = ("harness", "tools", "box")
WC_TREES = ("baseline", "constraints")   # ignored by the judge repo's .gitignore: from the working copy, listed


def git(repo, *args, binary=False):
    p = subprocess.run([GIT, "-c", "core.autocrlf=false", "-c", "core.eol=lf", "-C", repo] + list(args), capture_output=True, check=True)
    return p.stdout if binary else p.stdout.decode("utf-8")


def blob_id(b):
    return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()


def add(tf, name, data, mtime):
    ti = tarfile.TarInfo(name)
    ti.size = len(data)
    ti.mtime = int(mtime)
    ti.mode = 0o755 if name.endswith(".sh") else 0o644
    tf.addfile(ti, io.BytesIO(data))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit", required=True)
    ap.add_argument("--judge", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    router = os.path.join(ROOT, "router")
    commit = git(router, "rev-parse", a.commit).strip()
    judge = git(ROOT, "rev-parse", a.judge).strip()
    tag = "%s-%s" % (commit[:7], time.strftime("%Y%m%d%H%M"))
    os.makedirs(a.out, exist_ok=True)
    out = os.path.join(a.out, "code_%s.tar.xz" % tag)
    files, comp = {}, []
    now = time.time()
    lstree = {}
    for ln in git(ROOT, "ls-tree", "-r", judge, "--", *JUDGE_TREES).splitlines():
        meta, path = ln.split("\t", 1)
        mode, typ, oid = meta.split()
        if typ == "blob":
            lstree[path] = oid
    with tarfile.open(out + ".tmp", "w:xz", preset=6) as tf:
        rt = git(router, "archive", "--format=tar", commit, binary=True)
        with tarfile.open(fileobj=io.BytesIO(rt), mode="r:") as src:
            for m in src.getmembers():
                if m.isfile():
                    d = src.extractfile(m).read()
                    add(tf, "router/" + m.name, d, m.mtime)
                    files["router/" + m.name] = hashlib.sha256(d).hexdigest()
        jt = git(ROOT, "archive", "--format=tar", judge, "--", *JUDGE_TREES, binary=True)
        packed, bad, cr = {}, [], []
        with tarfile.open(fileobj=io.BytesIO(jt), mode="r:") as src:
            for m in src.getmembers():
                if not m.isfile():
                    continue
                d = src.extractfile(m).read()
                if blob_id(d) != lstree.get(m.name):
                    bad.append(m.name)
                if m.name.endswith(".sh") and b"\r" in d:
                    cr.append(m.name)
                    d = d.replace(b"\r", b"")
                add(tf, m.name, d, m.mtime)
                files[m.name] = hashlib.sha256(d).hexdigest()
                packed[m.name] = 1
        missing = sorted(set(lstree) - set(packed))
        con = []
        tracked_wc = git(ROOT, "ls-files", "--", *WC_TREES).split()
        for t in WC_TREES:
            for dp, dns, fns in os.walk(os.path.join(ROOT, t)):
                dns[:] = sorted(x for x in dns if x != "__pycache__")
                for fn in sorted(fns):
                    if fn.endswith((".pyc", ".pyo")):
                        continue
                    p = os.path.join(dp, fn)
                    rel = os.path.relpath(p, ROOT).replace("\\", "/")
                    d = open(p, "rb").read()
                    if rel.endswith(".sh"):
                        d = d.replace(b"\r", b"")
                    add(tf, rel, d, os.path.getmtime(p))
                    files[rel] = hashlib.sha256(d).hexdigest()
                    con.append("%s %d %s%s" % (files[rel], len(d), rel, " (tracked)" if rel in tracked_wc else ""))
        dirty = git(ROOT, "status", "--porcelain", "--untracked-files=all", "--", *JUDGE_TREES).splitlines()
        per = {t: (sum(1 for p in packed if p.startswith(t + "/")), sum(1 for p in lstree if p.startswith(t + "/"))) for t in JUDGE_TREES}
        comp = ["code package %s: router %s, judge %s (git archive of %s), built %s by box/pack_commit.py" % (
                    tag, commit, judge, ", ".join(JUDGE_TREES), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))),
                "== judge trees against `git ls-tree -r %s` (git blob id of every packed file)" % judge[:12]]
        comp += ["%s: packed %d, ls-tree %d" % (t, per[t][0], per[t][1]) for t in JUDGE_TREES]
        comp += ["blob ids differing: %d %s" % (len(bad), bad[:20]), "in ls-tree, not packed: %d %s" % (len(missing), missing[:20]),
                 "*.sh with CR in the commit (CR stripped): %d %s" % (len(cr), cr[:20]),
                 "RESULT: %s" % ("ALL EQUAL" if not bad and not missing else "DIFFERS"),
                 "== working tree under %s at pack time (NOT packed): %d entries" % ("/".join(JUDGE_TREES), len(dirty))] + ["  " + x for x in dirty]
        comp += ["== %s: ignored by the judge repo's .gitignore (tracked: %d files), packed from the working copy: %d files "
                 "(sha256 size path):" % ("/, ".join(WC_TREES) + "/", len(tracked_wc), len(con))] + ["  " + x for x in con]
        ctext = ("\n".join(comp) + "\n").encode("utf-8")
        add(tf, "COMPOSITE.txt", ctext, now)
        pkg = {"tag": tag, "commit": commit, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
               "judge_git": judge, "judge_dirty_files": [], "judge_from": "git archive %s -- %s" % (judge, " ".join(JUDGE_TREES)),
               "ignored_by_git_from_working_copy": [x.split()[2] for x in con],
               "judge_trees_equal_commit": not bad and not missing, "router_dirty_files_not_packed": [], "files": files}
        add(tf, "PACKAGE.json", json.dumps(pkg, indent=1).encode("utf-8"), now)
    os.replace(out + ".tmp", out)
    open(os.path.join(a.out, "COMPOSITE_%s.txt" % tag), "wb").write(ctext)
    h = hashlib.sha256(open(out, "rb").read()).hexdigest()
    print(ctext.decode("utf-8"))
    print(json.dumps({"archive": out, "bytes": os.path.getsize(out), "sha256": h, "tag": tag, "files": len(files)}))


if __name__ == "__main__":
    main()
