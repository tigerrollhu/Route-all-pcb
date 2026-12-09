"""Batches run from a frozen copy of the python code, never from the live working tree (coordinator 11-14,
after C's PW-M batch picked up a pipeline.py edit mid-run). Owner: D.

freeze(exe) copies, at batch start, next to the batch's pcbr exe:
  <exe dir>/code_<git7>[d]_<hash8>/router/py/*      (the router git repo's py/)
                                  /harness/*, tools/*, constraints/*   (imported from router/py by relative
                                                    path: HERE/../../harness, judge_hard's ROOT/constraints)
                                  /router/rs/target/release/pcbr(.exe)  (the dev exe that judge_hard, calib_hard,
                                                    tune_m6 call by relative path, as it was at batch start)
                                  /CODE.json        git HEAD of the router repo, dirty flag (router/py differs
                                                    from HEAD), the dirty files, content hashes per part
Files only (no __pycache__). The name carries the content hash, so two code states never share a copy; a copy
that already exists is reused. `d` after the git hash = dirty.

is_frozen(here) / info(here): whether a py dir is such a copy, and its CODE.json (plus py_dir). Rows record
info() as row["code"]. src_root(): the live campaign root (env PCBR_SRC_ROOT in a copy, else the tree this
file is in). relaunch_env(): the env for the copy: PCBR_SRC_ROOT and PCBR_ROOT = the live root (plat.ROOT,
data / results base, stays what it was)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PARTS = (("router", "py"), ("harness",), ("tools",), ("constraints",))
WIN_GIT = r"D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe"


def _root_of(py_dir):
    return os.path.dirname(os.path.dirname(os.path.abspath(py_dir)))


def is_frozen(here=HERE):
    return os.path.exists(os.path.join(_root_of(here), "CODE.json"))


def info(here=HERE):
    """CODE.json of the copy `here` is in, plus py_dir; for live code {"live": True, git, dirty}."""
    p = os.path.join(_root_of(here), "CODE.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        d["py_dir"] = os.path.abspath(here)
        return d
    g, dirty, files = _git_state(os.path.dirname(os.path.abspath(here)))
    return {"live": True, "git": g, "dirty": dirty, "dirty_files": files, "py_dir": os.path.abspath(here)}


def src_root(here=HERE):
    if is_frozen(here):
        return os.environ.get("PCBR_SRC_ROOT") or json.load(open(os.path.join(_root_of(here), "CODE.json"), encoding="utf-8"))["src"]
    return _root_of(here)


def _git_exe():
    g = os.environ.get("PCBR_GIT") or shutil.which("git")
    if not g and os.name == "nt" and os.path.exists(WIN_GIT):
        g = WIN_GIT
    return g


def _git_state(router):
    """(HEAD hash or None, dirty, dirty .py files) of the router repo's py/."""
    g = _git_exe()
    if not g:
        return None, None, []
    try:
        head = subprocess.run([g, "-C", router, "rev-parse", "HEAD"], capture_output=True, text=True, timeout=60).stdout.strip() or None
        st = subprocess.run([g, "-C", router, "status", "--porcelain", "--untracked-files=all", "--", "py"],
                            capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None, None, []
    files = sorted({ln[3:].strip() for ln in st.splitlines() if len(ln) > 3 and "__pycache__" not in ln})
    return head, bool(files), files


def _files(d):
    out = []
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            p = os.path.join(d, name)
            if os.path.isfile(p) and not name.endswith(".pyc"):
                out.append(name)
    return out


def _hash_files(d, names):
    h = hashlib.sha256()
    for n in names:
        h.update(n.encode("utf-8") + b"\0")
        with open(os.path.join(d, n), "rb") as f:
            h.update(f.read())
        h.update(b"\0")
    return h.hexdigest()


def _sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def freeze(exe, root=None):
    """Copy the code next to `exe`; return info() of the copy (dict with py_dir)."""
    root = os.path.abspath(root or _root_of(HERE))
    router = os.path.join(root, "router")
    head, dirty, dfiles = _git_state(router)
    parts, hall = {}, hashlib.sha256()
    lists = {}
    for part in PARTS:
        d = os.path.join(root, *part)
        names = _files(d)
        lists[part] = names
        hp = _hash_files(d, names)
        parts["/".join(part)] = hp
        hall.update(("/".join(part) + ":" + hp + "\n").encode())
    dev = os.path.join(router, "rs", "target", "release", "pcbr" + (".exe" if os.name == "nt" else ""))
    dev_sha = _sha_file(dev) if os.path.exists(dev) else None
    hall.update(("dev:%s\n" % dev_sha).encode())
    chash = hall.hexdigest()
    name = "code_%s%s_%s" % ((head or "nogit")[:7], "d" if dirty else "", chash[:8])
    dest = os.path.join(os.path.dirname(os.path.abspath(exe)), name)
    if not os.path.exists(os.path.join(dest, "CODE.json")):
        tmp = dest + ".tmp%d" % os.getpid()
        if os.path.exists(tmp):
            shutil.rmtree(tmp)
        for part in PARTS:
            s, t = os.path.join(root, *part), os.path.join(tmp, *part)
            os.makedirs(t, exist_ok=True)
            for n in lists[part]:
                shutil.copy2(os.path.join(s, n), os.path.join(t, n))
        if dev_sha:
            t = os.path.join(tmp, "router", "rs", "target", "release")
            os.makedirs(t, exist_ok=True)
            shutil.copy2(dev, t)
        meta = {"git": head, "dirty": dirty, "dirty_files": dfiles, "hash": chash, "parts": parts,
                "dev_exe_sha256": dev_sha, "src": root, "made_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "made_for_exe": os.path.abspath(exe)}
        with open(os.path.join(tmp, "CODE.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=1)
        try:
            os.rename(tmp, dest)
        except OSError:
            # another batch made the same copy meanwhile: same content (same hash); use it
            shutil.rmtree(tmp, ignore_errors=True)
            if not os.path.exists(os.path.join(dest, "CODE.json")):
                raise
    return info(os.path.join(dest, "router", "py"))


def relaunch_env(root=None):
    root = os.path.abspath(root or _root_of(HERE))
    env = dict(os.environ)
    env["PCBR_SRC_ROOT"] = root
    env.setdefault("PCBR_ROOT", root)
    return env


def relaunch(script, argv, exe, root=None):
    """Freeze the code next to `exe` and run <copy>/router/py/<script> with `argv`; return its exit code."""
    ci = freeze(exe, root)
    print("codecopy: running %s from %s (git %s%s)" % (script, ci["py_dir"], (ci.get("git") or "none")[:7],
                                                     " dirty" if ci.get("dirty") else ""), flush=True)
    return subprocess.call([sys.executable, os.path.join(ci["py_dir"], script)] + list(argv), env=relaunch_env(root))
