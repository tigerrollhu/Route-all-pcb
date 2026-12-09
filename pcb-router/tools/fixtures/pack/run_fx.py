"""FX-PACK: box/pack.py against expected.json (written before the code).

  venv python -B -I tools/fixtures/pack/run_fx.py [--work DIR] [--git GIT]

A temp tree in the pack layout: <work>/root (a judge git repo: harness/, tools/, box/ with a copy of this repo's
box/pack.py) with <work>/root/router (a router git repo: py/plat.py stub), a data root <work>/data with two boards and a
pin, and a queue file. pack.py runs there (PCBR_GIT, FX_DATA). The git calls touch only the temp repos (local
commits with a fixture identity). No KiCad; nothing is deleted.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
ARGV = sys.argv[1:]
WORK = ARGV[ARGV.index("--work") + 1] if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_pack_")
GIT = ARGV[ARGV.index("--git") + 1] if "--git" in ARGV else (
    os.environ.get("PCBR_GIT") or r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe")
RES = []


def case(name, got, want):
    RES.append((name, got == want, got, want))


def w(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def git(d, *args):
    return subprocess.run([GIT, "-c", "user.name=fx", "-c", "user.email=fx@fixture.invalid", "-c", "core.autocrlf=false",
                           "-C", d] + list(args), capture_output=True, text=True, check=True).stdout


ROOT = os.path.join(WORK, "root")
DATA = os.path.join(WORK, "data")
w(os.path.join(ROOT, "harness", "h.py"), "H = 1\n")
w(os.path.join(ROOT, "tools", "t.py"), "T = 1\n")
w(os.path.join(ROOT, "box", "b.py"), "B = 1\n")
os.makedirs(os.path.join(ROOT, "box"), exist_ok=True)
shutil.copyfile(os.path.join(R, "box", "pack.py"), os.path.join(ROOT, "box", "pack.py"))
git(ROOT, "init", "-q")
git(ROOT, "add", "--", "harness", "tools", "box")
git(ROOT, "commit", "-q", "-m", "fx judge")
w(os.path.join(ROOT, "router", "py", "plat.py"), '''import os, time
IS_WIN = os.name == "nt"
DATA = os.environ["FX_DATA"]
def data(*a):
    return os.path.join(DATA, *a)
def map_path(p):
    return p
def now_utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
''')
git(os.path.join(ROOT, "router"), "init", "-q")
git(os.path.join(ROOT, "router"), "add", "--", "py")
git(os.path.join(ROOT, "router"), "commit", "-q", "-m", "fx router")

boards = []
for bid in ("b1", "b2"):
    p = os.path.join(DATA, "boards", bid + ".kicad_pcb")
    w(p, "(kicad_pcb %s)\n" % bid)
    boards.append({"id": bid, "pcb": p})
w(os.path.join(DATA, "boards", "b1.kicad_pro"), "{}\n")
Q = os.path.join(WORK, "q_fx.json")
w(Q, json.dumps(boards))
PROOT = os.path.join(DATA, "judge_pins", "P1")
man = {"pin_id": "P1", "boards": {}}
for bid in ("b1", "b2"):
    d = os.path.join(PROOT, "fx", bid)
    w(os.path.join(d, "ref_stats.json"), '{"vias": 1, "b": "%s"}' % bid)
    w(os.path.join(d, "board.pcbr"), "BOARD %s\n" % bid)
    man["boards"][bid] = {"set": "fx", "files": {n: sha(os.path.join(d, n)) for n in ("ref_stats.json", "board.pcbr")}}
MP = os.path.join(WORK, "REF_PIN_P1.json")
w(MP, json.dumps(man, indent=1, sort_keys=True) + "\n")
ENV = dict(os.environ, FX_DATA=DATA, PCBR_GIT=GIT)
PACK = os.path.join(ROOT, "box", "pack.py")


def run(*args):
    p = subprocess.run([sys.executable, "-B", PACK] + list(args), capture_output=True, text=True, env=ENV)
    return p.returncode, p.stdout, p.stderr


def archives(d):
    return sorted(os.path.join(d, n) for n in os.listdir(d) if n.endswith(".tar.xz")) if os.path.isdir(d) else []


def member(arc, name):
    with tarfile.open(arc, "r:xz") as tf:
        return json.loads(tf.extractfile(name).read().decode("utf-8"))


def names(arc):
    with tarfile.open(arc, "r:xz") as tf:
        return sorted(m.name for m in tf.getmembers())


C = EXP["code"]
o1 = os.path.join(WORK, "out1")
rc, so, se = run("code", "--out", o1)
a1 = archives(o1)
pk = member(a1[0], "PACKAGE.json") if a1 else {}
case("code: clean", rc == 0 and len(a1) == 1 and pk.get("judge_dirty_files") == [] and pk.get("packed_by") == "box/pack.py",
     C["a clean judge tree packs; PACKAGE.json has no dirty file and names box/pack.py as its packer"])
w(os.path.join(ROOT, "tools", "t.py"), "T = 2\n")
o2 = os.path.join(WORK, "out2")
rc, so, se = run("code", "--out", o2)
case("code: dirty tools", rc != 0 and not archives(o2), C["a dirty tools/ file is refused (no archive)"])
w(os.path.join(ROOT, "tools", "t.py"), "T = 1\n")
w(os.path.join(ROOT, "box", "b.py"), "B = 2\n")
o3 = os.path.join(WORK, "out3")
rc, so, se = run("code", "--out", o3)
case("code: dirty box", rc != 0 and not archives(o3), C["a dirty box/ file is refused (no archive)"])
o4 = os.path.join(WORK, "out4")
rc, so, se = run("code", "--out", o4, "--not-for-scored-run")
a4 = archives(o4)
pk4 = member(a4[0], "PACKAGE.json") if a4 else {}
case("code: flagged", rc == 0 and len(a4) == 1 and pk4.get("not_for_scored_run") is True
     and any("box/b.py" in x for x in (pk4.get("judge_dirty_files") or [])),
     C["with --not-for-scored-run a dirty tree packs; PACKAGE.json marks it and lists the dirty files"])

CR = EXP["code R66"]
PLAT_SRC = open(os.path.join(ROOT, "router", "py", "plat.py"), encoding="utf-8").read()


def fresh_root(tag, autocrlf=None):
    """A new judge repo in the pack layout (harness/, tools/, box/ with pack.py, a committed .gitignore naming
    box/ign.txt) and its router repo; -> its path."""
    r = os.path.join(WORK, "root_" + tag)
    w(os.path.join(r, "harness", "h.py"), "H = 1\n")
    w(os.path.join(r, "tools", "t.py"), "T = 1\n")
    w(os.path.join(r, "box", "b.py"), "B = 1\n")
    w(os.path.join(r, ".gitignore"), "box/ign.txt\n")
    shutil.copyfile(os.path.join(R, "box", "pack.py"), os.path.join(r, "box", "pack.py"))
    git(r, "init", "-q")
    if autocrlf is not None:
        # a CRLF checkout as git makes one: the working file has CRLF, the blob LF, the index the file's own stat
        # (changed 01:35 after it failed on the new code: rewriting a committed LF file in place left the index's LF
        # size, and git status counts a size change as a change without reading the file)
        git(r, "config", "core.autocrlf", autocrlf)
        with open(os.path.join(r, "harness", "h.py"), "wb") as f:
            f.write(b"H = 1\r\n")
        subprocess.run([GIT, "-C", r, "add", "--", "harness/h.py"], capture_output=True, check=True)
    git(r, "add", "--", ".gitignore", "harness", "tools", "box")
    git(r, "commit", "-q", "-m", "fx judge " + tag)
    w(os.path.join(r, "router", "py", "plat.py"), PLAT_SRC)
    git(os.path.join(r, "router"), "init", "-q")
    git(os.path.join(r, "router"), "add", "--", "py")
    git(os.path.join(r, "router"), "commit", "-q", "-m", "fx router " + tag)
    return r


def run_in(r, *args):
    p = subprocess.run([sys.executable, "-B", os.path.join(r, "box", "pack.py")] + list(args), capture_output=True,
                       text=True, env=ENV)
    return p.returncode, p.stdout, p.stderr


r1 = fresh_root("untracked")
w(os.path.join(r1, "harness", "new.py"), "N = 1\n")
o = os.path.join(WORK, "out_r1a")
rc, so, se = run_in(r1, "code", "--out", o)
case("R66: untracked", rc != 0 and not archives(o), CR["an untracked file under harness/ is refused (no archive)"])
o = os.path.join(WORK, "out_r1b")
rc, so, se = run_in(r1, "code", "--out", o, "--not-for-scored-run")
a = archives(o)
pk = member(a[0], "PACKAGE.json") if a else {}
case("R66: untracked, flagged", rc == 0 and len(a) == 1 and pk.get("not_for_scored_run") is True
     and any("harness/new.py" in x for x in (pk.get("judge_dirty_files") or []))
     and pk.get("judge_trees_equal_commit") is False,
     CR["with --not-for-scored-run it packs, and PACKAGE.json lists the untracked file in judge_dirty_files and "
        "judge_trees_equal_commit false"])
r2 = fresh_root("ignored")
w(os.path.join(r2, "box", "ign.txt"), "ignored by .gitignore, packed by pack.py's walk\n")
o = os.path.join(WORK, "out_r2")
rc, so, se = run_in(r2, "code", "--out", o)
case("R66: ignored", rc != 0 and not archives(o), CR["an ignored file under box/ that pack.py would pack is refused (no archive)"])
r3 = fresh_root("missing")
p_ghost = os.path.join(WORK, "ghost_src.py")
w(p_ghost, "G = 1\n")
oid = git(r3, "hash-object", "-w", p_ghost).strip()
git(r3, "update-index", "--add", "--cacheinfo", "100644,%s,tools/ghost.py" % oid)
git(r3, "commit", "-q", "-m", "fx: a file only in the commit")
o = os.path.join(WORK, "out_r3")
rc, so, se = run_in(r3, "code", "--out", o)
case("R66: missing", rc != 0 and not archives(o), CR["a file of HEAD missing from the working tree is refused (no archive)"])
r4 = fresh_root("crlf", autocrlf="true")
o = os.path.join(WORK, "out_r4")
rc, so, se = run_in(r4, "code", "--out", o)
a = archives(o)
pk = member(a[0], "PACKAGE.json") if a else {}
head = git(r4, "rev-parse", "HEAD").strip()
want_files = {}
for ln in git(r4, "ls-tree", "-r", "--name-only", head, "--", "harness", "tools", "box").splitlines():
    b = subprocess.run([GIT, "-C", r4, "cat-file", "blob", "%s:%s" % (head, ln)], capture_output=True, check=True).stdout
    want_files[ln] = hashlib.sha256(b).hexdigest()
got_files = {k: v for k, v in (pk.get("files") or {}).items() if k.split("/")[0] in ("harness", "tools", "box")}
if rc != 0:
    print("note: R66 crlf: rc %s %s" % (rc, (se or so)[-600:]))
case("R66: clean CRLF tree bound to HEAD", rc == 0 and len(a) == 1 and pk.get("judge_git") == head
     and pk.get("judge_dirty_files") == [] and pk.get("judge_trees_equal_commit") is True and got_files == want_files,
     CR["a clean tree checked out with CRLF (core.autocrlf true) packs; PACKAGE.json: judge_git = HEAD, judge_dirty_files "
        "[], judge_trees_equal_commit true, and every harness/ tools/ box/ member is HEAD's blob, byte for byte, none missing"])

D = EXP["data"]
o5 = os.path.join(WORK, "out5")
rc, so, se = run("data", "--out", o5, "--queues", Q, "--refs")
case("data: --refs", rc != 0 and not archives(o5), D["--refs is refused (the fr_pcbworld caches are not shipped, 1.1)"])
o6 = os.path.join(WORK, "out6")
rc, so, se = run("data", "--out", o6, "--queues", Q, "--pin", MP, "--pin-root", PROOT)
a6 = archives(o6)
want = ["judge_pins/P1/REF_PIN_P1.json"] + ["judge_pins/P1/fx/%s/%s" % (b, n) for b in ("b1", "b2") for n in ("board.pcbr", "ref_stats.json")]
got6 = names(a6[0]) if a6 else []
dm = [n for n in got6 if n.startswith("DATA_MANIFEST_")]
listed = member(a6[0], dm[0])["files"] if a6 and dm else {}
case("data: --pin", rc == 0 and all(x in got6 for x in want) and all(x in listed for x in want),
     D["--pin ships the pin: the manifest and every pinned file of the queue boards, under judge_pins/<pin id>/"])
w(os.path.join(PROOT, "fx", "b2", "board.pcbr"), "BOARD b2 changed\n")
o7 = os.path.join(WORK, "out7")
rc, so, se = run("data", "--out", o7, "--queues", Q, "--pin", MP, "--pin-root", PROOT)
case("data: bad pin file", rc != 0 and not archives(o7), D["a pinned file whose sha256 is not the manifest's is refused (no archive)"])

bad = [x for x in RES if not x[1]]
for name, ok, got, want_ in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want_)))
print("FX-PACK %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), WORK))
sys.exit(1 if bad else 0)
