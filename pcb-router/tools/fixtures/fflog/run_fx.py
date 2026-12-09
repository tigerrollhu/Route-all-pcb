"""FX-FFLOG: the fab_floor change log (final JUDGE_MERGED 7.1, 7.2, 7.4, 7.5) against git and the tarballs, as
expected.json gives the facts. Written before tools/FAB_FLOOR_CHANGELOG.md and tools/fab_floor_history/.
Light: no KiCad, no pcbr; reads git (PCBR_GIT, else git on PATH) and the tar members in memory (nothing extracted).
PC only: it needs the judge repo's and the router repo's git objects.

  venv python -B -I tools/fixtures/fflog/run_fx.py [--router-git <router repo or worktree>]

Cases:
- the change log exists and holds one heading per version 1-7 and per "v7, fix k";
- a committed version: FAB_FLOOR_VERSION at the commit and at its parent as expected (a docstring-only commit changes
  no other file); the commit id is in the change log;
- every FAB_FLOOR_VERSION of tools/fab_floor.py in any commit of the repo (git log --all) is a committed version
  listed (no committed version left out);
- the L0 pack's uncommitted fab_floor.py (PACKAGE.json judge_dirty_files) is 9f04c87's bytes: its sha256 is in the log;
- a tarball (7.4): in tools/fab_floor_history/, its sha256, its tools/fab_floor.py's sha256 and FAB_FLOOR_VERSION;
  name and both sha256 in the change log;
- a v7 fix (7.2): each commit exists in its repo and changes the named file; its id is in the change log;
- the FAB_FLOOR_VERSION line of tools/fab_floor.py points to the change log, and its version has a heading.
"""
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
GIT = os.environ.get("PCBR_GIT") or "git"
VER = re.compile(rb"^FAB_FLOOR_VERSION\s*=\s*(\d+)", re.M)
RESULTS = []


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def git(repo, *args):
    p = subprocess.run([GIT, "-C", repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return p.returncode, p.stdout


def blob(repo, rev, path):
    rc, out = git(repo, "cat-file", "blob", "%s:%s" % (rev, path))
    return out if rc == 0 else None


def version(b):
    if b is None:
        return None
    m = VER.search(b)
    return int(m.group(1)) if m else "no FAB_FLOOR_VERSION"


def changed(repo, c):
    rc, out = git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", c)
    return sorted(out.decode("utf-8", "replace").split()) if rc == 0 else None


def main(argv):
    rgit = r"D:\fuether\pcb-route\router"
    if "--router-git" in argv:
        rgit = argv[argv.index("--router-git") + 1]
    with open(os.path.join(HERE, "expected.json"), encoding="utf-8") as f:
        ex = json.load(f)
    lp = os.path.join(ROOT, *ex["changelog"].split("/"))
    md = open(lp, encoding="utf-8").read() if os.path.isfile(lp) else None
    case("change log exists (%s)" % ex["changelog"], md is not None, True)
    md = md or ""
    for h in ex["md_headings"]:
        case("heading %r" % h, any(ln.strip() == h or ln.startswith(h + " ") or ln.startswith(h + ":")
                                   for ln in md.splitlines()), True)

    for e in ex["committed"]:
        c = e["commit"]
        got = {"v": version(blob(ROOT, c, "tools/fab_floor.py")),
               "parent_v": version(blob(ROOT, c + "^", "tools/fab_floor.py")), "in_log": c in md}
        want = {"v": e["v"], "parent_v": e["parent_version"], "in_log": True}
        if e.get("only_file"):
            got["files"], want["files"] = changed(ROOT, c), [e["only_file"]]
        case("v%d committed in %s" % (e["v"], c), got, want)

    rc, out = git(ROOT, "log", "--all", "--format=%H", "--", "tools/fab_floor.py")
    seen = sorted({version(blob(ROOT, h, "tools/fab_floor.py")) for h in out.decode().split()} - {None},
                  key=str)
    case("every committed FAB_FLOOR_VERSION is listed", seen, ex["versions_in_git"])

    l0 = ex["l0_pack_fab_floor"]
    b = blob(ROOT, l0["commit"], "tools/fab_floor.py")
    case("L0 pack's fab_floor.py = %s's bytes, sha256 in the log" % l0["commit"],
         {"sha256": hashlib.sha256(b).hexdigest() if b else None, "in_log": l0["sha256"] in md},
         {"sha256": l0["sha256"], "in_log": True})

    hd = os.path.join(ROOT, *ex["history_dir"].split("/"))
    for t in ex["tarballs"]:
        p = os.path.join(hd, t["name"])
        got = {"present": os.path.isfile(p)}
        if got["present"]:
            data = open(p, "rb").read()
            got["sha256"] = hashlib.sha256(data).hexdigest()
            with tarfile.open(fileobj=io.BytesIO(data)) as tf:
                m = [x for x in tf.getmembers() if x.name.lstrip("./") == "tools/fab_floor.py"]
                fb = tf.extractfile(m[0]).read() if m else None
            got["fab_floor_sha256"] = hashlib.sha256(fb).hexdigest() if fb else None
            got["v"] = version(fb)
        got["in_log"] = all(s in md for s in (t["name"], t["sha256"], t["fab_floor_sha256"]))
        case("v%d tarball %s" % (t["v"], t["name"]), got,
             {"present": True, "sha256": t["sha256"], "fab_floor_sha256": t["fab_floor_sha256"], "v": t["v"],
              "in_log": True})

    def commits(label, repo, d):
        for c, path in d.items():
            files = changed(repo, c)
            case("%s %s changes %s, in the log" % (label, c, path),
                 {"exists": files is not None, "changes": bool(files) and path in files, "in_log": c in md},
                 {"exists": True, "changes": True, "in_log": True})

    for fx in ex["fixes"]:
        commits("v7 fix %d judge" % fx["fix"], ROOT, fx["judge"])
        commits("v7 fix %d router" % fx["fix"], rgit, fx["router"])
    commits("link 2 Q1 judge", ROOT, ex["link2_q1"]["judge"])
    for s in ex.get("md_absent") or []:   # a sentence the log must no longer hold (a corrected line)
        case("the log no longer says %r" % s, s in md, False)

    src = open(os.path.join(ROOT, "tools", "fab_floor.py"), "rb").read()
    line = [ln for ln in src.decode("utf-8").splitlines() if ln.startswith("FAB_FLOOR_VERSION")]
    v = version(src)
    case("tools/fab_floor.py points to the log; its version has a heading",
         {"pointer": bool(line) and ex["pointer"] in line[0], "heading": ("## v%s" % v) in md.splitlines()},
         {"pointer": True, "heading": True})

    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s" % ("PASS" if ok else "FAIL", name) + ("" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-FFLOG %s: %d cases, %d failed" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
