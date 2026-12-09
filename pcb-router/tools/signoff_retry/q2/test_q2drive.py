"""test_q2drive.py (judge repo tools/signoff_retry/q2): the driver (q2drive.py) and the recorder (q2rec.py) against their
fixtures (SPEC.md section 6; MERGED.md 2.0-2.6, Part 5 item 2 (a)).

  python -I test_q2drive.py --work <new dir> --git <git.exe> [--judge <dir>] [--case <name> ...]

--judge: a folder holding the judge repo's files the driver runs (JUDGE_FILES: box/kcfg.py, box/quiet.py, box/jenv.py,
box/pinseed.py, harness/kicad_env.py, harness/kicad_guard.py; Part 6: J's and L's code, used, not written again);
default the judge repo this file sits in (three folders up), when it holds them.
Each case builds, under <work>/<case>: two fake code trees (fixtures/drive/tree with the case's behave.json; they
differ in that one file), the inputs, the fake world's state (the schedule of fakeseg.py, the quiet-check state), the
user's own KiCad folders (stand-ins: on the PC %APPDATA%\\kicad, %LOCALAPPDATA%\\kicad, %USERPROFILE%\\Documents\\KiCad;
on POSIX $HOME/.config/kicad, .cache/kicad, .local/share/kicad), and a git repo in the judge repo's layout holding the
committed plan, a committed copy of the driver's own files (tools/signoff_retry/q2/; P2 check P4) and of the judge
files (box/, harness/; the plan's driver.judge_code names this repo and their sha256); then it runs that copy of
q2drive.py on them (the recorder case runs q2rec.py alone) and checks
the result against fixtures/drive/EXPECTED_DRIVE.json, written before the driver code. No KiCad and no router: the
KiCad programs are fixtures/drive/fakekicad.py behind the recorder, the code under test is fakeseg.py, and the quiet
check is fakequiet.py. Light: pure Python and the fake programs. Writes <work>/RESULTS.json; exit 0 when every case holds.

Besides each case's own expectations, every case that made runs is held to these (G1-G10):
  G1  every run is bound: RUN.json has the plan's sha256, platform pc, the commit of its arm's code, and the board's one
      fixed run path <out>/runs/<seg>/<board>/w (2.0.4);
  G2  every run has its canonical forms (2.0.5), stored per record (Part 6, the coordinator 11-17 after the R85
      recount): CANON.json (format q2-canon/3) gives per compared file, and for the run-level units, the form's sha256,
      size and ordered chunk list; every chunk is a read-only blob <out>/store/<sha256>; every unit and every member of
      the form is a chunk of its own; the chunks joined in list order are, byte for byte, the form q2cmp.canon_forms
      and q2cmp.form_bytes give written whole from the run dir; with two runs or more some chunk is stored once for
      two runs;
  G3  in a segment of two or more boards, a run that replaces a run that was not clean starts only after a run of
      another board (a spacer included) has started after the run it replaces (2.5.3);
  G4  no arm on any board started more than 3 x its need (2.5.3);
  G5  no fake KiCad process is left running when the driver ends;
  G6  the environment of every run (RUNARGS.json) equals old_1's but for the arm's own env (2.0.4);
  G7  the recorder's fallback log is empty (every KiCad process was logged in its own run);
  G8  every recorder start has an end, except in a run the driver's wall limit ended (RUN.json driver_killed) or a run
      the case names in no_end_ok (the code's own time limit ended an attempt);
  G9  every frozen input held its bytes before and after every run (2.0.2);
  G10 the work and judge dirs hold only what the program wrote: nothing of the driver's lands there;
  G11 every fake KiCad process ran with the plan's language (PCB_KICAD_LANG; on POSIX LANG and LC_ALL too) and with
      KICAD_CONFIG_HOME the run's own fresh copy of the pinned template (LANG_CFG_CHECK, coordinator 17:43); on every
      platform its KICAD_CONFIG_HOME and KICAD_CACHE_HOME are set and name the run's copy and cache (JM:246; Part 6
      F-05, box/kcfg.py env_for from 36f14e6);
  G12 the user's own KiCad folders (the case's three stand-ins) hold the files they held when the case was built;
  G13 every run's RUN.json states System's cores during the run and the machine's busy cores, from the plan's
      system_sample at the run's start and end (fakequiet.py --sample: 0.25 and 2.0; P2 check P5, rule 6); with
      system_none (Line 53: the box's real path, whose plan names no System sample) it states none (null);
  G14 every run's RUN.json tree says its process tree ended before the run dir was renamed (P2 check P7; 2.0.4), but
      in the runs a case names in tree_left;
  G15 every run's RUN.json code record names the commit read from its arm's tree's PACKAGE.json and that file's
      sha256 (P2 check P3: the commit is the tree's, never copied from the plan);
  G16 every kept run, the code trees (<out>/code) and, once read, the frozen inputs (<out>/frozen) hold KEEP.json, read-
      only, listing every other file under them by path, sha256 and size; each file's bytes are the blob
      <out>/store/<sha256>; with two runs or more, some file body is stored once for two files (coordinator 11-16
      22:18: the content store); every RUN.json has its free-space record (disk) from before the run;
  G17 on the PC, GATE.json kicad_template_language is the system.language the plan's template names (P2 check P18);
  G18 the checker's restore tool (the case's committed q2restore.py, `check --out`) finds every form of every run's
      CANON.json whole: exit 0, as many forms as the manifests name (Part 6, the coordinator's item 2);
  G19 once read, <out>/PULL.json lists every run's CANON.json and KEEP.json, every chunk a CANON.json names, and per
      board and segment the blob of every file whose sha256 is not the same in all its kept runs, and no other store
      blob; every path it lists exists; the driver's records PLAN, GATE, READING, and PREFLIGHT.json,
      USER_KICAD_START.json, FOREIGN.log and QUIET_LAST.json when written, are listed (final 2.0.5 "Pulled"; Part 6,
      the coordinator's item 3), and DECISION.json when written (Part 7 item 6);
  G20 every run's RUN.json has its rule 6 monitor record (foreign: every_s, window_s, the sampler's path and sha256,
      samples, broken) and foreign_load, true exactly when a sample during the run broke a guard (RUN_RECORDS.md rule
      6 line 4; Part 6 F-08);
  G21 (Part 7 item 4; 2.5.3 read the strictest way once runs of several boards overlap) in a segment of two or more
      boards, a run that was not clean and is followed by a run of the same arm on its board (its replacement) has
      between them a run of another board (a spacer included) that started after the run that was not clean ended and
      ended before the replacement started, by the order of SCHEDULE.jsonl's start and end lines;
  G22 (2.0.4 "Runs of one board never overlap"; Part 7 item 1) on each board's one run path, every start line of
      SCHEDULE.jsonl is followed by that run's end line before the next start on the same board (spacers and traced
      runs included);
  G23 (Part 8 item 4) every kept run's RUN.json has its busy cores (5 s windows by the CPU time of its process tree,
      the peak and the peak rounded up), and once read BUSY.json lists every kept run's rounded peak and the largest.
Part 8 (the coordinator 11-17 18:5x) changes G2, G16, G19: every blob is <out>/store/<sha256>.gz (gzip; the name
is the sha256 of the bytes inside), KEEP.json names each file's size and stored size and the store (store_dir); a
kept run dir holds its manifests only (KEEP.json, CANON.json), its other files read from their blobs; CANON.json
(q2-canon/4) names each form's chunk list as a blob of its own (chunk_list {sha256, n}). R119 (the director 19:2x):
driver.expected_bytes names each kind's compression samples; every fixture plan names one kind with no sample. Part 9
(RULES_GAPS 11-17 20:41; R120): it names the files by kind, raw size and count (files; raw_by_kind is refused), the
allocation unit (alloc_unit) and the largest run not yet kept (inflight_run); a fixture plan may name
driver.fixture_fs {frsize, free_inodes} in place of the output's file system.
A case marked pc_only in EXPECTED_DRIVE.json is skipped off Windows (printed "SKIP <case> (PC only: why)"); a case
with a "box" entry has its Linux wants there (Line 53; on_box).
The driver runs with an inherited PCB_KICAD_LANG of C.UTF-8, which must not reach KiCad.
"""
import argparse
import base64
import gzip
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FXD = os.path.join(HERE, "fixtures", "drive")
sys.path.insert(0, FXD)
import fakekicad  # noqa: E402  (start_token only; its program body runs under __main__)
sys.path.insert(0, HERE)
import q2plan  # noqa: E402  (2.1.3 (b)'s constants only, for the real-path plan)
import q2cmp  # noqa: E402  (Part 6 G2: the canonical forms written whole, against which the stored chunks are joined)
FAKEK = os.path.join(FXD, "fakekicad.py")
FAKEQ = os.path.join(FXD, "fakequiet.py")
FAKEJ = os.path.join(FXD, "fakejenv.py")        # Part 6 F-07: stands for box/jenv.py check (no KiCad)
FAKES = os.path.join(FXD, "fakesampler.py")     # Part 6 F-08: stands for box/quiet.py's sample (never samples the PC)
TREE = os.path.join(FXD, "tree")
KCFG = os.path.join(FXD, "kcfg")         # stands for the pinned KiCad config template (XDG layout: kcfg/kicad/9.0/)
# P2 check P2 (box/kcfg.py env_for): Windows KICAD_CONFIG_HOME = <copy>\kicad, KICAD_CACHE_HOME = <cache>\kicad; POSIX
# XDG_CONFIG_HOME = <copy>, XDG_CACHE_HOME = <cache> and (Part 6 F-05, env_for from 36f14e6; JM:246 "on every
# platform") KICAD_CONFIG_HOME = <copy>/kicad, KICAD_CACHE_HOME = <cache>/kicad; both PCBR_KICAD_JOBDIR = the run's own
# kicad folder
KCFG_ENV = ({"KICAD_CONFIG_HOME": "<KCONFIG>", "KICAD_CACHE_HOME": "<KCACHE>", "PCBR_KICAD_JOBDIR": "<KJOB>"} if os.name == "nt"
            else {"XDG_CONFIG_HOME": "<KXDG_CONFIG>", "XDG_CACHE_HOME": "<KXDG_CACHE>", "KICAD_CONFIG_HOME": "<KCONFIG>",
                  "KICAD_CACHE_HOME": "<KCACHE>", "PCBR_KICAD_JOBDIR": "<KJOB>"})
# Part 6 (F-05 to F-08): the judge repo's files the driver runs, J's and L's (the coordinator: reuse link 1's code, do
# not write a second set). Each case commits them at their own paths in its repo, whose layout is the judge repo's
# (the driver at tools/signoff_retry/q2)
JUDGE_FILES = ("box/kcfg.py", "box/quiet.py", "box/jenv.py", "box/pinseed.py", "harness/kicad_env.py",
               "harness/kicad_guard.py")
Q2REL = ("tools", "signoff_retry", "q2")
JUDGE = None                            # main(): --judge, the folder the judge files are taken from
# the real path's pre-flight of JUDGE_MERGED 3.7 (Part 6 F-07): box/jenv.py check on JENV.json and the template
JENV_ARGV = ["<PY>", "-I", "-B", "<JUDGE>/box/jenv.py", "check", "<JENV>", "--template", "<TEMPLATE>"]
# the language the fixture plans pin. Part 4 V16 (coordinator ruling (c), 11-17): on the PC the plan writes KiCad's own
# system.language label, byte-equal to the template's (kcfg: 简体中文); on the box a locale passed as PCB_KICAD_LANG
LANG = "简体中文" if os.name == "nt" else "zh_CN.UTF-8"
DRIVER = os.path.join(HERE, "q2drive.py")
# P2 check P4 (乙): the driver's own files. Each case runs the driver from a committed copy of these in its own git repo
# (<case>/repo/q2), so every fixture run can name a clean driver commit; a case may change the copy afterwards.
# Part 4 V14: q2trace.py (the line tracer of 2.1.4's traced runs) is one of them
# Part 5 V14b: q2tracesite.py (the traced run's child-process tracer, copied to <out>/trace_site/sitecustomize.py)
# Part 6: q2restore.py (the checker's tool: canonical forms joined back from their chunks; the pull list)
DRIVER_FILES = ("q2drive.py", "q2cmp.py", "q2plan.py", "q2rec.py", "q2seg.py", "q2quiet.ps1", "q2trace.py",
                "q2tracesite.py", "q2restore.py", "q2pin.py")   # Part 7 (N1, N2): q2pin.py
PY = sys.executable
MERGED_SHA = "6ba2510550e34ef5dd58ca2e441f2830aad6dec40b1c9ddbf49a9734e23ca3a3"     # the final text (Part 4 V1)
OLD_C = "0" * 39 + "1"
NEW_C = "0" * 39 + "2"
# a KiCad crash (2.5.1): on the PC the Windows fault code 0xC0000005; on Linux a death by SIGSEGV, -11 (Line 53: the
# box's own crash, as the box's KiCad Python showed it, D's diag_1117 WORKLOG; fakekicad.py dies by the signal)
FAULT = 3221225477 if os.name == "nt" else -11
WD_FILES = {"board.kicad_pcb", "drc.json", "kstep.json", "out.json", "fail.json"}
JD_FILES = {"row.json"}


def writable(p):
    """the file's own write bit (os.access says writable to root whatever the mode: the box runs as root)"""
    return bool(os.stat(p).st_mode & 0o200)


def sha_b(b):
    return hashlib.sha256(b).hexdigest()


def sha_f(p):
    with open(p, "rb") as f:
        return sha_b(f.read())


def jdump(p, d):
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(d, f, indent=1, sort_keys=True)
        f.write("\n")


def jload(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


# Part 8 item 1 (the coordinator 11-17 18:5x: the content store compressed): every blob is <out>/store/<sha256>.gz, the
# gzip of the bytes whose sha256 names it; a kept run dir holds its manifests only (KEEP.json, CANON.json), every other
# file of it read through KEEP.json from its blob. The harness reads them so itself, not through the driver's code
GZ = ".gz"


def keep_of(d):
    """a kept dir's (store folder, {path: KEEP.json entry}), or None without KEEP.json"""
    K = kjload(d, "KEEP.json")
    if not isinstance(K, dict):
        return None
    sd = K.get("store_dir")
    store = os.path.normpath(os.path.join(d, *str(sd).split("/"))) if isinstance(sd, str) else None
    return store, {f.get("path"): f for f in K.get("files") or [] if isinstance(f, dict)}


def blob_bytes(store, h):
    """the bytes of blob h: <store>/<h>.gz gunzipped, checked against h; None when missing, not gzip or other bytes"""
    import gzip
    try:
        with open(os.path.join(store, h + GZ), "rb") as f:
            b = gzip.decompress(f.read())
    except (OSError, EOFError, ValueError):
        return None
    return b if sha_b(b) == h else None


def kread(d, rel):
    """the bytes of the file rel (a '/' path) of the run dir d: the file itself while it is there, else its blob as d's
    KEEP.json names it (sha256 and size checked); None when neither"""
    p = os.path.join(d, *rel.split("/"))
    if os.path.isfile(p):
        with open(p, "rb") as f:
            return f.read()
    if rel == "KEEP.json":
        return None                     # a dir with no KEEP.json of its own (not kept): nothing to read it through
    k = keep_of(d)
    if not k or not k[0] or rel not in k[1]:
        return None
    b = blob_bytes(k[0], k[1][rel].get("sha256", ""))
    return b if b is not None and len(b) == k[1][rel].get("size") else None


def kjload(d, rel, default=None):
    b = kread(d, rel)
    if b is None:
        return default
    try:
        return json.loads(b.decode("utf-8"))
    except ValueError:
        return default


def kexists(d, rel):
    k = keep_of(d)
    return os.path.exists(os.path.join(d, *rel.split("/"))) or bool(
        k and any(p == rel or p.startswith(rel.rstrip("/") + "/") for p in k[1]))


def klist(d, sub):
    """the files under the folder sub of the run dir d ('.' for all), as paths relative to that folder: those there
    and those its KEEP.json lists"""
    base = os.path.join(d, *[x for x in sub.split("/") if x not in ("", ".")])
    have = set()
    for r, _, fs in os.walk(base):
        for n in fs:
            have.add(os.path.relpath(os.path.join(r, n), base).replace(os.sep, "/"))
    k = keep_of(d)
    pre = "" if sub in ("", ".") else sub.rstrip("/") + "/"
    for p in (k[1] if k else {}):
        if p.startswith(pre):
            have.add(p[len(pre):])
    if sub in ("", "."):
        have.discard("KEEP.json")
    return have


# PACK (the coordinator 11-18 01:1x): a run's new chunks and chunk lists are stored in a pack, <store>/packs/<id>.pack,
# each blob one gzip member (-6, mtime 0) of its bytes, one after another, <id> the sha256 of the pack's bytes; the
# store's index <store>/packs/index.sqlite (SQLite; meta format q2-pack/1; packs(no, id, bytes, n, job); blobs(sha,
# pack, off, len, size), sha the sha256's 32 bytes) maps each blob to (pack, offset, length). The kept runs' files stay
# <sha256>.gz. The harness reads the packs so itself (Python's sqlite3, read-only), not through the driver's code
PACKS = "packs"
PACK_DB = "index.sqlite"
PACK_FMT = "q2-pack/1"
_PACK_CACHE = {}


def pack_sql(store, q, args=()):
    """the rows of query q on the store's pack index, opened read-only; None when there is no index; raises
    sqlite3.Error when it does not read"""
    import sqlite3
    from urllib.parse import quote
    p = os.path.join(store, PACKS, PACK_DB)
    if not os.path.isfile(p):
        return None
    con = sqlite3.connect("file:///%s?mode=ro" % quote(os.path.abspath(p).replace(os.sep, "/").lstrip("/"),
                                                         safe="/:"), uri=True)
    try:
        return con.execute(q, args).fetchall()
    finally:
        con.close()


def pack_index(store):
    """-> ({sha256: (pack path, offset, length, size, pack id)}, [problems]) from the store's pack index; a problem is
    an index that does not read or is not format q2-pack/1"""
    import sqlite3
    p = os.path.join(store, PACKS, PACK_DB)
    if not os.path.isfile(p):
        return {}, []
    st_ = os.stat(p)
    key = (os.path.normcase(os.path.abspath(p)), st_.st_size, st_.st_mtime_ns)
    if key in _PACK_CACHE:
        return _PACK_CACHE[key]
    at, bad = {}, []
    try:
        fmt = pack_sql(store, "SELECT v FROM meta WHERE k = 'format'")
        if fmt != [(PACK_FMT,)]:
            bad.append("%s is format %r, not %s" % (p, fmt, PACK_FMT))
        else:
            for sha, pid, off, ln, size in pack_sql(store, "SELECT b.sha, p.id, b.off, b.len, b.size FROM blobs b "
                                                           "JOIN packs p ON p.no = b.pack"):
                at[sha.hex()] = (os.path.join(store, PACKS, pid + ".pack"), off, ln, size, pid)
    except sqlite3.Error as e:
        bad.append("%s does not read: %s" % (p, e))
    _PACK_CACHE[key] = (at, bad)
    return at, bad


def pack_member(h, at):
    """the bytes of blob h from its pack entry at (pack path, offset, length, size, ...): one whole gzip member,
    gunzipped, checked against h and size; None otherwise"""
    import zlib
    p, off, ln, size = at[:4]
    try:
        with open(p, "rb") as f:
            f.seek(off)
            z = f.read(ln)
    except OSError:
        return None
    if len(z) != ln:
        return None
    d = zlib.decompressobj(31)
    try:
        b = d.decompress(z) + d.flush()
    except zlib.error:
        return None
    if not d.eof or d.unused_data:
        return None
    return b if len(b) == size and sha_b(b) == h else None


def stored_bytes(store, h):
    """the bytes of blob h wherever the store keeps it: <store>/<h>.gz when there (that blob's word stands), else its
    member in a pack (PACK); checked against h; None when missing or other bytes"""
    if os.path.isfile(os.path.join(store, h + GZ)):
        return blob_bytes(store, h)
    at = pack_index(store)[0].get(h)
    return pack_member(h, at) if at else None


def store_rel(store_rel_dir, store, h):
    """the store paths (relative to the output folder, '/') that hold blob h: <sha256>.gz, or its pack and index"""
    if os.path.isfile(os.path.join(store, h + GZ)):
        return {"%s/%s%s" % (store_rel_dir, h, GZ)}
    at = pack_index(store)[0].get(h)
    if at:
        return {"%s/%s/%s.pack" % (store_rel_dir, PACKS, at[4]), "%s/%s/%s" % (store_rel_dir, PACKS, PACK_DB)}
    return {"%s/%s%s" % (store_rel_dir, h, GZ)}


def copy_writable(src, dst):
    """a copy of the folder src at dst whose files are writable (the store's blobs, packs and indexes are read-only)"""
    shutil.copytree(src, dst)
    for r, _, fs in os.walk(dst):
        for n in fs:
            os.chmod(os.path.join(r, n), stat.S_IREAD | stat.S_IWRITE)


def flip_byte(p, at):
    """one bit of the byte at offset at of the file p changed, in place"""
    with open(p, "r+b") as f:
        f.seek(at)
        b = f.read(1)
        f.seek(at)
        f.write(bytes([b[0] ^ 1]))


def chunk_list(store, e):
    """Part 8 item 2: a CANON.json entry's chunk list, read from its list blob (chunk_list {sha256, n}: the chunk
    sha256s, each followed by a newline); None when it cannot be read. PACK: the list blob may be in a pack"""
    cl = e.get("chunk_list") if isinstance(e, dict) else None
    if not isinstance(cl, dict) or not isinstance(cl.get("sha256"), str):
        return None
    b = stored_bytes(store, cl["sha256"])
    if b is None:
        return None
    hs = b.decode("ascii", "replace").split("\n")
    if hs and hs[-1] == "":
        hs = hs[:-1]
    return hs if len(hs) == cl.get("n") else None


def tree_files(root):
    """{path: sha256} of every file under root (paths with '/'), leaving out folders named __pycache__ or .git,
    symbolic links, and the package's own PACKAGE.json at the root (P2 check P3)"""
    rows = {}
    for r, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
        for n in files:
            p = os.path.join(r, n)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if os.path.islink(p) or rel == "PACKAGE.json":
                continue
            rows[rel] = sha_f(p)
    return rows


def tree_sha(root):
    """the tree hash the plan names (SPEC.md 6, driver.trees): sha256 over the sorted lines '<sha256>  <path>\\n' of
    tree_files(root)"""
    rows = tree_files(root)
    return sha_b("".join("%s  %s\n" % (rows[rel], rel) for rel in sorted(rows)).encode("utf-8"))


def listing_sha(d):
    """Part 5 (2.0.4): the template id, box/kcfg.py's listing hash (JUDGE_MERGED 3.2; JUDGE_PACKS.md): sha256 over the
    sorted lines '<relative path, / separated> <sha256 of the file>', each followed by a newline, of every regular file"""
    lines = []
    for r, ds, fs in os.walk(d):
        ds.sort()
        for n in fs:
            p = os.path.join(r, n)
            if os.path.isfile(p) and not os.path.islink(p):
                lines.append("%s %s" % (os.path.relpath(p, d).replace(os.sep, "/"), sha_f(p)))
    return sha_b("".join(x + "\n" for x in sorted(lines)).encode("utf-8")), len(lines)


def make_jenv(case, **over):
    """Part 5 (2.0.4): a stand-in for the pinned environment's JENV.json in box/jenv.py's form (sorted keys, indent 1;
    its sha256 is the environment id), naming the fixture template's listing hash, the plan's language and the sha256
    of the real kicad-cli program the recorder runs (here the Python that runs fakekicad.py). over: items replaced"""
    lsha, n = listing_sha(KCFG)
    lang = ({"configured": LANG, "ui_language": "fixture"} if os.name == "nt"
            else {"PCB_KICAD_LANG": LANG, "LC_ALL": LANG, "LANG": LANG})
    d = {"kicad": {"cli_version": "fixture", "pcbnew_version": "fixture", "cli_sha256": sha_f(PY),
                   "kicad_cli": "<the recorder>", "kicad_py": "<the recorder>"},
         "platform": "fixture %s" % ("pc" if os.name == "nt" else "box"), "language": lang,
         "kicad_config_template": {"path": KCFG, "listing_sha256": lsha, "files": n},
         "python": {"venv": "fixture", "kicad": "fixture"}, "env": {}, "preload": {}, "online_cpus": 1}
    for k, v in over.items():
        d[k] = v
    p = os.path.join(case.dir, "JENV.json")
    with open(p, "wb") as f:
        f.write((json.dumps(d, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    return p


def write_package(tree, commit_, **over):
    """P2 check P3: the PACKAGE.json box/pack.py writes at a package's root: the router commit, the judge commit, the
    files by sha256 (the tree as it is now); `over` replaces fields (commit among them)"""
    pkg = {"tag": "q2 fixture", "commit": commit_, "created_utc": "fixture", "router_dirty_files_not_packed": [],
           "files": tree_files(tree), "judge_git": commit_, "judge_dirty_files": [],
           # Part 10 C3 (R109): box/pack.py writes both marks; a package without either is refused
           "not_for_scored_run": False, "judge_trees_equal_commit": True}
    pkg.update(over)
    for k in [k for k, v in pkg.items() if v == "__drop__"]:
        pkg.pop(k)                      # Part 10 C3: a field left out
    jdump(os.path.join(tree, "PACKAGE.json"), pkg)


def alive(pid, token=None):
    """the process pid still runs, and (token given) it is the same process: its creation time is the token the fake
    wrote at its start (fakekicad.start_token), not a later process the system gave the pid to"""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = wintypes.HANDLE
        h = k.OpenProcess(0x1000, False, int(pid))         # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(wintypes.HANDLE(h), ctypes.byref(code))
        k.CloseHandle(wintypes.HANDLE(h))
        if not (bool(ok) and code.value == 259):            # STILL_ACTIVE
            return False
    else:
        try:
            os.kill(int(pid), 0)
        except OSError:
            return False
    if token in (None, "?"):
        return True
    return fakekicad.start_token(pid) == token


def pid_rows(path):
    """FAKEQ2_PIDS lines: [(pid, start token or None)]"""
    rows = []
    with open(path) as f:
        for ln in f:
            p = ln.split()
            if p:
                rows.append((int(p[0]), p[1] if len(p) > 1 else None))
    return rows


def user_listing(dirs):
    """G12 (Part 6 F-06): {folder: {path: sha256}} of the user's KiCad folder stand-ins (None for a folder not there)"""
    out = {}
    for d in dirs:
        if not os.path.isdir(d):
            out[d] = None
            continue
        rows = {}
        for r, _, fs in os.walk(d):
            for n in fs:
                rows[os.path.relpath(os.path.join(r, n), d).replace(os.sep, "/")] = sha_f(os.path.join(r, n))
        out[d] = rows
    return out


# ------------------------------------------------------------------------------------------------------------------
# building a case

class Case:
    def __init__(self, work, name, old_beh, new_beh, schedule=None, quiet=None, package=None, patch_new=None):
        self.name = name
        self.dir = os.path.join(work, name)
        os.makedirs(self.dir)
        self.trees = {}
        self.beh = {}
        for arm, beh in (("old", old_beh), ("new", new_beh)):
            t = os.path.join(self.dir, "trees", arm)
            shutil.copytree(TREE, t, ignore=shutil.ignore_patterns("__pycache__"))
            b = (json.dumps(beh, sort_keys=True) + "\n").encode("utf-8")
            with open(os.path.join(t, "router", "py", "behave.json"), "wb") as f:
                f.write(b)
            if arm == "new" and patch_new:
                patch_new(t)            # Part 4 V14: a change to the new tree's code (a changed file with hunks)
            self.trees[arm] = t
            self.beh[arm] = sha_b(b)
            # P2 check P3: each tree is a package with its PACKAGE.json (package=False: none; a dict: fields per arm)
            if package is not False:
                write_package(t, OLD_C if arm == "old" else NEW_C, **((package or {}).get(arm) or {}))
        self.state = os.path.join(self.dir, "state")
        os.makedirs(self.state)
        jdump(os.path.join(self.state, "schedule.json"), schedule or {})
        jdump(os.path.join(self.state, "quiet.json"), quiet or {})
        self.inputs = os.path.join(self.dir, "inputs")
        os.makedirs(self.inputs)
        self.repo = os.path.join(self.dir, "repo")
        self.q2 = os.path.join(self.repo, *Q2REL)       # the committed copy of the driver (the judge repo's layout)
        self.out = os.path.join(self.dir, "out")
        # the user's own KiCad folders (Part 6 F-06: harness/kicad_env.py user_config_dirs, J's): stand-ins, each with
        # one file, never to change during a test. PC: APPDATA, LOCALAPPDATA and USERPROFILE point here; POSIX: HOME
        self.userhome = os.path.join(self.dir, "userhome")
        if os.name == "nt":
            self.user_env = {"APPDATA": os.path.join(self.userhome, "AppData", "Roaming"),
                             "LOCALAPPDATA": os.path.join(self.userhome, "AppData", "Local"),
                             "USERPROFILE": self.userhome}
            self.user_dirs = [os.path.join(self.user_env["APPDATA"], "kicad"),
                              os.path.join(self.user_env["LOCALAPPDATA"], "kicad"),
                              os.path.join(self.userhome, "Documents", "KiCad")]
        else:
            self.user_env = {"HOME": self.userhome}
            self.user_dirs = [os.path.join(self.userhome, ".config", "kicad"), os.path.join(self.userhome, ".cache", "kicad"),
                              os.path.join(self.userhome, ".local", "share", "kicad")]
        self.user_cfg_file = os.path.join(self.user_dirs[0], "9.0", "kicad_common.json")
        for d, (n, text) in zip(self.user_dirs, (("kicad_common.json", '{"user": "the user\'s own KiCad config (fixture stand-in)"}\n'),
                                                 ("cache_note.txt", "the user's own KiCad cache (fixture stand-in)\n"),
                                                 ("lib_note.txt", "the user's own KiCad libraries (fixture stand-in)\n"))):
            os.makedirs(os.path.join(d, "9.0"))
            with open(os.path.join(d, "9.0", n), "w", newline="\n") as f:
                f.write(text)
        self.user_files = user_listing(self.user_dirs)

    def stored(self, board, name, text, to=True, sha=None):
        p = os.path.join(self.inputs, "%s_%s.txt" % (board, name))
        with open(p, "wb") as f:
            f.write(text.encode("utf-8"))
        e = {"board": board, "name": name, "path": p, "sha256": sha or sha_f(p)}
        if to:
            e["to"] = "in/%s.txt" % name
        return e


def segment(name, kicad, inputs, timeout=60):
    argv = ["<PY>", "-I", "<CODE>/router/py/fakeseg.py", "--seg", "<SEG>", "--board", "<BOARD>", "--wd", "<WD>",
            "--jd", "<JD>"]
    for n in sorted(set(i["name"] for i in inputs)):
        argv += ["--input", "<IN:%s>" % n]
    if not kicad:
        argv.append("--nokicad")
    return {"name": name, "kicad": kicad, "whole_files": False, "row": "jd/row.json", "hands_on": ["wd/out.json"],
            "inputs": inputs,
            "steps": [{"step": "apply", "prog": "python", "argv_regex": "kapply"},
                      {"step": "drc", "prog": "kicad-cli", "argv_regex": "pcb drc"}],
            # re-check Y7: the code's own attempt records (fakeseg.py's kstep.json), read per call
            "timeout_records": [{"file": "wd/kstep.json", "json": "/steps", "form": "steps"}] if kicad else [],
            "run": {"argv": argv, "dirs": {"wd": "wd", "jd": "jd"}, "cwd": "<RUN>", "timeout_s": timeout,
                    "outcome": {"rc_ok": [0], "step": {"file": "wd/fail.json", "json": "/step"},
                                "kind": {"file": "wd/fail.json", "json": "/kind"},
                                "error": {"file": "wd/fail.json", "json": "/error"}}},
            # Part 4 V15 (final 2.0.1): whether the reference is read from a pin or computed in the run
            "reference": {"how": "none", "why": "driver fixture: no human reference"},
            "skip": None}


def plan_for(case, segs, boards, arms=None, quiet_wait=5.0):
    p = {
        "format": "q2-plan/1",
        "statement": "Q2 driver fixture %s: these are identity runs and not a look (v2 F1)." % case.name,
        "frozen_text": {"path": "D:\\fuether\\pcb-family\\judge_freeze\\MERGED.md", "sha256": MERGED_SHA},
        "platform": "pc" if os.name == "nt" else "box",
        "commits": {"repo": "router", "old": OLD_C, "new": NEW_C, "old_is_parent": True},
        "changed_files": [{"path": "router/py/behave.json", "old_sha256": case.beh["old"], "new_sha256": case.beh["new"]}],
        "changed_functions": [{"name": "fakeseg.behave", "crash_path": False}],
        "coverage": [{"function": "fakeseg.behave", "board": boards[0], "arm": "new", "segment": segs[0]["name"],
                      "evidence": {"name": "ran", "file": "wd/out.json", "json": "/value", "op": "present"}}],
        "boards": [{"id": b, "lines": ["d"], "target": False} for b in boards],
        "board_rule": {"a": [], "a_why": "driver fixture: no hard-tier board", "b": {"file": "none", "sha256": "0" * 64, "ids": []},
                       "c": [], "d": [{"id": b, "why": "driver fixture"} for b in boards]},
        "segments": segs,
        "arms": arms or [{"name": "old", "code": "old", "switches": [], "env": {}},
                         {"name": "new", "code": "new", "switches": [], "env": {}}],
        "ignore": [], "by_design": [], "checks": [],
        "kicad_cli_violations_rc": {"value": 5, "source": "results/CRASHRETRY_A_CHECK/CHECK.md item 2"},
        "planted": [],
        "earlier_tests": [],                      # Part 4 V6 / V9 (2.3.5, 2.4.4)
        # Part 4 V14 (2.1.4): every changed hunk of a code file with a traced run; the changed file here is data
        "changed_hunks": [],
        # re-check Y11: a fixture plan leaves out 2.1.3 (b)'s 14 boards; the driver runs it only with --fixture
        "fixture": "Q2 driver fixture case %s: not a test" % case.name,
        "driver": {
            "real_kicad": {"kicad-cli": [PY, "-I", FAKEK, "cli"], "python": [PY, "-I", FAKEK, "py"]},
            "env": {"FAKEQ2_STATE": case.state, "FAKEQ2_PIDS": os.path.join(case.state, "pids.txt")},
            # LANG_CFG_CHECK (coordinator 17:43): the plan pins KiCad's language and its private config template
            "kicad_lang": LANG,
            # P2 check P2: box/kcfg.py's convention, the template in XDG_CONFIG_HOME's layout (<template>/kicad/9.0/);
            # per run one copy and an empty cache; PCBR_KICAD_JOBDIR the run's own kicad folder
            "kicad_config": {"template": KCFG, "template_sha256": tree_sha(KCFG), "env": KCFG_ENV,
                             # Part 5 (final 2.0.4: 'the plan records both ids'): the template id, its listing hash
                             "template_id": listing_sha(KCFG)[0]},
            # Part 5 (2.0.4): the pinned environment's JENV.json and its id (the file's sha256, box/jenv.py)
            "jenv": {"path": make_jenv(case), "id": sha_f(os.path.join(case.dir, "JENV.json"))},
            "stubs": [], "timeout_s": 60,
            # the free-space floor (coordinator 11-16 22:18: 10 GB unless a fixture plan names less); a fixture's runs
            # are small, and the floor must not depend on the machine the suite runs on
            "disk_floor_gb": 0.01,
            # Part 4 V10 (final 2.0.5; ruling (b)): the expected bytes of the most runs the plan can reach without a
            # new plan, and the free space; the driver refuses below 1.5 x. A fixture's runs are small
            # Part 5 V10b (coordinator 11-17 02:3x): the runs are 2.1.1's base set, 2.1.4's traced runs and 2.5.3's
            # spacer runs (spacer_runs of them)
            "expected_bytes": {"bytes": 2 * 10 ** 6, "free_bytes": 10 ** 10, "runs": 10 ** 6, "spacer_runs": 0,
                               "how": "driver fixture: a few kB per run, far below the bytes named",
                               "estimate": "driver fixture: no part scales with a board",
                               # Part 8 R119 (the director 19:2x): each kind's samples; no sample: ratio 1 (here
                               # every file one kind, uncompressed). Part 9 item 1 (RULES_GAPS 11-17 20:41, R120):
                               # the files by kind, size and count, each rounded up to the allocation unit (the
                               # plan's, at least the one the driver reads under the output: 4096 on NTFS here), and
                               # the in-flight peak, the largest run not yet kept x (N + 2W)
                               "files": [{"kind": "all", "raw_bytes": 10 ** 5, "count": 4}], "compression": {},
                               "alloc_unit": 65536,
                               "inflight_run": {"bytes": 10 ** 5, "files": 50,
                                                "from": "driver fixture: fakekicad.py and fakeseg.py, a few kB per run"}},
            "trees": {"old": tree_sha(case.trees["old"]), "new": tree_sha(case.trees["new"])},
            "quiet_check": {"argv": [PY, "-I", FAKEQ, case.state], "max_wait_s": quiet_wait, "every_s": 0.1},
            # P2 check P5 (rule 6: System's cores at the start and during the run): sampled at each run's start and end
            "system_sample": {"argv": [PY, "-I", FAKEQ, "--sample", case.state]},
            # Part 6 (F-05 to F-08): the judge repo's code the driver runs, by sha256 (commit_plan fills in the files it
            # commits into the case's repo, the judge repo's layout)
            "judge_code": {"root": case.repo, "sha256": "<committed>"},
            # Part 6 F-08 (RUN_RECORDS.md rule 6 line 4): the monitor started with each run; a fixture names a faster
            # cadence and the stand-in sampler (the real path: every 60 s, a 5 s window, box/quiet.py's sample)
            "monitor": {"every_s": 0.3, "window_s": 0.05, "sampler": FAKES},
            # Part 6 F-07 (MERGED:232, JUDGE_MERGED 3.7): the pre-flight that measures JENV.json's items again; a fixture
            # names the stand-in (the real path: box/jenv.py check)
            "preflight": {"jenv_argv": [PY, "-I", FAKEJ, case.state, "check", "<JENV>", "--template", "<TEMPLATE>"]},
            # Part 7 item 2 (the director 16:4x; the coordinator): N, the boards run at once, fixed in the plan before
            # the first run; one run's measured peak memory bounds it (N x peak <= 0.7 x available memory, on the PC
            # <= 26 GB). Part 8 item 4 (the coordinator's new reading of 'KiCad threads per run'): the CPU bound is one
            # run's measured busy cores (busy_cores_per_run, from a BUSY.json the driver wrote on this platform,
            # busy_from); with no measurement N is 1. The fixtures run one board at a time but in the parallel cases
            "parallel": {"n": 1, "peak_run_bytes": 2 * 10 ** 8,
                         "peak_from": "driver fixture: fakekicad.py and fakeseg.py, a few MB per run"},
        },
    }
    return p


def git_run(git, repo, *args):
    p = subprocess.run([git, "-C", repo, "-c", "user.name=q2fixture", "-c", "user.email=q2fixture@invalid"] + list(args),
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit("git %s failed: %s" % (args, p.stderr))
    return p.stdout


# P2 check P22: the real test path binds the rule 6 check and the System sample to <Q2>\q2quiet.ps1 (P21); in the
# real-path cases the committed copy of q2quiet.ps1 is this stand-in, which never samples the PC
QUIET_STANDIN = r'''# q2quiet.ps1 stand-in (Q2 driver fixtures, the real path; P2 check P22): never samples the PC.
param([string]$Exclude = "", [string]$Log = "", [string]$Label = "q2 run", [switch]$Sample, [string]$Replay = "")
$st = Join-Path (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)))) "state"
if ($Sample) {
    $f = Join-Path $st "sample_n.txt"
    $i = 1
    if (Test-Path -LiteralPath $f) { $i = 1 + [int](Get-Content -LiteralPath $f) }
    Set-Content -LiteralPath $f -Value $i
    '{"t_100ns": ' + ($i * 10000000) + ', "system_100ns": ' + ($i * 2500000) + ', "idle_100ns": ' + ($i * 60000000) + ', "ncpu": 8}'
    exit 0
}
Add-Content -LiteralPath (Join-Path $st "quiet_args.jsonl") -Value ('["' + $Exclude + '"]')
"stand-in check: System(pid 4)_cores=0.5 foreign_sum_cores=0.2 max_single=0.1 -> PASS"
exit 0
'''
QUIET_ARGV = ["<PS>", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "<Q2>\\q2quiet.ps1", "-Exclude", "<DRIVER_PIDS>",
              "-Log", "<OUT>\\FOREIGN.log"]
SAMPLE_ARGV = ["<PS>", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "<Q2>\\q2quiet.ps1", "-Sample"]
# Part 6 (F-07, F-08): in the real-path cases the committed box/jenv.py and box/quiet.py are stand-ins too (as
# q2quiet.ps1 above): the pre-flight starts no KiCad, the monitor never samples the PC
JENV_STANDIN = '''"""box/jenv.py stand-in (Q2 driver fixtures, the real path; Part 6 F-07): check reports no item differing."""
import json
import sys
if __name__ == "__main__":
    print(json.dumps({"jenv": sys.argv[2] if len(sys.argv) > 2 else None, "differ": []}))
    sys.exit(0)
'''
QUIETPY_STANDIN = '''"""box/quiet.py stand-in (Q2 driver fixtures, the real path; Part 6 F-08): never samples the PC."""
import time


def sample(window_s=5.0, own_pid=None):
    return {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "window_s": window_s, "platform": "win", "ok": True,
            "broken": [], "foreign_sum": 0.1, "max_single": 0.1, "system_cores": 0.5, "load1": None, "own": 1, "top": []}
'''


def real_plan(c):
    """P2 check P22: a plan with no fixture key, as a real test's: 2.1.3 (b)'s 14 boards (box/q_equiv.json), each on
    line b, a no-KiCad segment, the rule 6 check and the System sample bound to <Q2>\\q2quiet.ps1 (P21); Part 6: the
    monitor every 60 s with a 5 s window through the judge repo's box/quiet.py, the pre-flight box/jenv.py check"""
    ids = list(q2plan.Q_EQUIV_IDS)
    p = plan_for(c, [segment("sn", False, [c.stored(b, "brd", "board %s\n" % b) for b in ids])], ids)
    p.pop("fixture")
    p["driver"].pop("disk_floor_gb")            # the real path keeps the driver's floor, 10 GB
    p["statement"] = "Q2 driver fixture %s, the real path: identity runs of fake code, not a look (v2 F1)." % c.name
    p["boards"] = [{"id": b, "lines": ["b"], "target": False} for b in ids]
    p["board_rule"] = {"a": [], "a_why": "driver fixture: no hard-tier board",
                       "b": {"file": q2plan.Q_EQUIV_FILE, "sha256": q2plan.Q_EQUIV_SHA, "ids": ids}, "c": [], "d": []}
    p["driver"]["quiet_check"] = {"argv": list(QUIET_ARGV), "max_wait_s": 30, "every_s": 1}
    p["driver"]["system_sample"] = {"argv": list(SAMPLE_ARGV)}
    p["driver"]["monitor"] = {"every_s": 60, "window_s": 5}
    p["driver"]["preflight"] = {"jenv_argv": list(JENV_ARGV)}
    # Part 10 B4 (RULES_GAPS 11-17 20:46): a real plan names its self-test (here "this": the plan is a 2.7.1
    # self-test's own) and says of each segment whether its outputs depend on a time limit
    p["driver"]["parallel"]["selftest"] = "this"
    # Part 10 (MERGED 2.0.2 :208, :210; RULES_GAPS 11-17 21:46): a real plan has the three 2.0.2 segments, each run or
    # skipped with source lines; here sn is S0, routing and sign-off are skipped
    p["segments"][0]["cut"] = "S0"
    for name, cut, sk in (("rt", "routing", ROUTING_SKIP), ("so", "sign-off", SIGNOFF_SKIP)):
        s = segment(name, False, [])
        s.update(cut=cut, skip=dict(sk))
        p["segments"].append(s)
    for s in p["segments"]:
        s["time_limited"] = False
    return p


def commit_plan(case, plan, git, commit=True, standin=False, judge_over=None):
    """the case's repo in the judge repo's layout: the driver's files at tools/signoff_retry/q2, the judge files (from
    --judge) at their own paths, then the plan; a plan whose driver.judge_code.sha256 is "<committed>" gets the sha256
    of the judge files as committed. judge_over: {path: text} judge files the case writes instead"""
    os.makedirs(case.repo)
    git_run(git, case.repo, "init", "-q")
    with open(os.path.join(case.repo, ".gitattributes"), "w", newline="\n") as f:
        f.write("* -text\n")
    q = case.q2
    os.makedirs(q)
    for n in DRIVER_FILES:
        if os.path.exists(os.path.join(HERE, n)):       # an older driver (the run on the old code) may lack q2trace.py
            shutil.copy2(os.path.join(HERE, n), os.path.join(q, n))
    if standin:
        with open(os.path.join(q, "q2quiet.ps1"), "w", encoding="utf-8", newline="\r\n") as f:
            f.write(QUIET_STANDIN)
    over = dict(judge_over or {})
    if standin:
        over.setdefault("box/jenv.py", JENV_STANDIN)
        over.setdefault("box/quiet.py", QUIETPY_STANDIN)
    for rel in JUDGE_FILES:
        dst = os.path.join(case.repo, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if rel in over:
            with open(dst, "w", encoding="utf-8", newline="\n") as f:
                f.write(over[rel])
        else:
            shutil.copy2(os.path.join(JUDGE, *rel.split("/")), dst)
    git_run(git, case.repo, "add", "--", ".gitattributes", "tools", "box", "harness")
    git_run(git, case.repo, "commit", "-q", "-m", "fixture repo")
    jc = plan.get("driver", {}).get("judge_code")
    if isinstance(jc, dict) and jc.get("sha256") == "<committed>":
        jc["sha256"] = {rel: sha_f(os.path.join(case.repo, *rel.split("/"))) for rel in JUDGE_FILES}
    pp = os.path.join(case.repo, "plan.json")
    jdump(pp, plan)
    if commit:
        git_run(git, case.repo, "add", "--", "plan.json")
        git_run(git, case.repo, "commit", "-q", "-m", "fixture plan")
    return pp


def run_driver(case, pp, git=None, plan_sha=None, old_tree=None, new_tree=None, fixture=True, python=None, env_add=None,
               log_name="driver.out"):
    # P2 check P4: the case's committed copy of the driver (commit_plan)
    drv = os.path.join(case.q2, "q2drive.py")
    cmd = [python or PY, "-I", drv, "run", "--plan", pp, "--out", case.out, "--old-tree", old_tree or case.trees["old"],
           "--new-tree", new_tree or case.trees["new"]]
    case.git = git
    case.fixture_run = fixture        # P13: a fixture plan run with --fixture exits 10 / 11, its verdict FIXTURE
    if fixture:
        cmd += ["--fixture"]
    if git:
        cmd += ["--git", git]
    if plan_sha:
        cmd += ["--plan-sha", plan_sha]
    env = dict(os.environ)
    for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        env[k] = "1"
    # the user's own KiCad folders, as the driver sees them, are the case's stand-ins (the real ones are never
    # touched; Part 6 F-06: all of harness/kicad_env.py user_config_dirs); and an inherited language that differs from
    # the plan's, which must not reach KiCad
    env.update(case.user_env)
    env["PCB_KICAD_LANG"] = "C.UTF-8"
    # P2: inherited per-job keys that must never reach KiCad (the user's cache and config, a stale job dir)
    if os.name != "nt":
        env["XDG_CONFIG_HOME"] = os.path.join(case.userhome, ".config")
        env["XDG_CACHE_HOME"] = os.path.join(case.userhome, ".cache")
    env["KICAD_CONFIG_HOME"] = case.user_dirs[0]
    env["KICAD_CACHE_HOME"] = case.user_dirs[1]
    env["PCBR_KICAD_JOBDIR"] = os.path.join(case.userhome, "stale_job")
    # Part 6 F-08: the stand-in sampler's state (fakesampler.py, loaded into the driver from the plan's monitor.sampler)
    env["FAKEQ2_SAMPLER_STATE"] = case.state
    env.update(env_add or {})
    t0 = time.time()
    with open(os.path.join(case.dir, log_name), "w", encoding="utf-8") as fo:
        p = subprocess.Popen(cmd, stdout=fo, stderr=subprocess.STDOUT, env=env)
        case.driver_pid = p.pid           # the process the harness started (the venv's launcher, or the driver itself)
        rc = p.wait()
    return rc, round(time.time() - t0, 1)


# ------------------------------------------------------------------------------------------------------------------
# the cases (SPEC.md 6; EXPECTED_DRIVE.json holds what each must give)

def c_pass_order(work, git):
    """two boards, a KiCad segment, arms old / new / a forced arm fx (PCBR_TEST_APPLY_SEGV: the first apply ends 11,
    the new code tries again): 2.1.1's order with two new arms, boards in turn; identity PASS and forced PASS"""
    c = Case(work, "pass_order", {"retries": 0, "suffix": ""}, {"retries": 1, "suffix": ""})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    arms = [{"name": "old", "code": "old", "switches": [], "env": {}},
            {"name": "new", "code": "new", "switches": [], "env": {}},
            {"name": "fx", "code": "new", "switches": ["PCBR_TEST_APPLY_SEGV"], "env": {"PCBR_TEST_APPLY_SEGV": "1"},
             "forced": {"calls": {"apply": [11, "pass"]}, "code": []}}]
    p = plan_for(c, [segment("sg", True, ins)], ["B1", "B2"], arms=arms)
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_nokicad_to_50(work, git):
    """a segment with no KiCad process; the new code writes another value in every run: 2 old runs, then 10 more old runs
    while the difference stands, up to 50 (2.1.1); FAIL"""
    c = Case(work, "nokicad_to_50", {"suffix": ""}, {"suffix": "X"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_extra_settle(work, git):
    """no-KiCad segment: new_2 (start 4) shows value B; the extra controls find B once in old_6 (start 9): need 12, PASS"""
    c = Case(work, "extra_settle", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B1": {"4": {"value": "B"}, "9": {"value": "B"}}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_crash_spacer(work, git):
    """two boards; B2's last run (start 26, old_10) crashes (kicad-cli 0xC0000005) when B1 has no run left: a spacer run
    of B1 (old code, kept under spacers/, never read) comes between it and its replacement old_11 (2.5.3, R35)"""
    c = Case(work, "crash_spacer", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B2": {"13": {"drc": {"rc": FAULT}}}})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    p = plan_for(c, [segment("sg", True, ins)], ["B1", "B2"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_start_cap(work, git):
    """two boards; on B1 the new code's DRC always faults (0xC0000005), a kind old_1 also showed: B1's new arm is
    started 3 x 3 = 9 times and no more (2.5.3), each replacement after a run of another board; new short, old not:
    FAIL (arm_short); B2 PASS"""
    c = Case(work, "start_cap", {"suffix": ""}, {"suffix": "", "steps": {"drc": {"rc": FAULT}}, "boards": ["B1"]},
             schedule={"sg/B1": {"1": {"drc": {"rc": FAULT}}}})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    p = plan_for(c, [segment("sg", True, ins)], ["B1", "B2"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_single_board_chain(work, git):
    """one board. Segment s0 (KiCad): old_1 crashes; with no other board, its replacement is not started (R35) and the
    rest of the order runs: 9 clean old runs, VOID (old short). Segment s1 (no KiCad) takes s0's wd/out.json from the
    first clean old run of s0, old_2, frozen with its sha256 (2.0.2, R30)"""
    c = Case(work, "single_board_chain", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"s0/B1": {"1": {"drc": {"rc": FAULT}}}})
    s0 = segment("s0", True, [c.stored("B1", "brd", "board B1\n")])
    s1 = segment("s1", False, [{"board": "*", "name": "s0out", "from": {"segment": "s0", "file": "wd/out.json"},
                                "to": "in/s0out.json"}])
    p = eb_kept_kinds(plan_for(c, [s0, s1], ["B1"]))      # E1: s1's frozen input, kept raw, in the expected bytes
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_driver_kill(work, git):
    """re-check Y7, read again for the P2 check's P1 (甲, 22:18): the driver's own wall limit (the segment's timeout_s,
    20 s) is never the code under test's time limit, and only a crash takes a run out of the reading (2.5.2). The new
    code's DRC hangs (90 s): the driver kills the run's whole tree and writes RUN.json driver_killed (no timed_out). The
    kill ended a live kicad-cli, a signal the code did not send: a crash (kind kicad-cli|drc|driver_killed), so each new
    run is crash-touched; with one board its replacement is not started (R35). The unseen crash kind calls for the extra
    controls up to 50 old runs (2.1.1, 2.5.4). The new arm ends with 0 clean runs of 3 while the old arm reaches: FAIL
    (arm_short, and the crash kind in three runs)"""
    c = Case(work, "driver_kill", {"suffix": ""}, {"suffix": "", "steps": {"drc": {"sleep": 90}}})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")], timeout=20)], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_kill_two_boards(work, git):
    """the P2 check's P1 probe (甲, coordinator 22:18): two boards; B1's first new run (start 4) hangs in its DRC and
    the driver's wall limit (20 s; 5 s first, which also killed a normal old run slowed by the machine, 22:36) kills it. The old code (R37) took the run out of the reading and replaced it, and B1
    PASSed. By 2.5.2 only a crash takes a run out: the kill ended a live kicad-cli, a crash of a kind no old run shows;
    the run is crash-touched, replaced after a run of B2, and the unseen kind calls for the extra controls up to 50 old
    runs; one such new run: B1 VOID (2.5.4). B2 PASS. The test VOID"""
    c = Case(work, "kill_two_boards", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B1": {"4": {"drc": {"sleep": 90}}}})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    p = plan_for(c, [segment("sg", True, ins, timeout=20)], ["B1", "B2"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_own_timeout(work, git):
    """re-check Y7: the code's own time limit on one attempt (fakeseg's own_timeout, 2 s, as the crash retry's
    per-attempt limit) kills the attempt (a recorder start with no end), records a timed-out try in wd/kstep.json and
    tries again to a normal end. Read per call through the segment's timeout_records: the start with no end is covered
    by that record, so the run is clean (old_2, new_2), not crash-touched; the board PASSes"""
    c = Case(work, "own_timeout", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B1": {"2": {"drc": {"sleep": 30, "own_timeout": 2}}, "8": {"drc": {"sleep": 30, "own_timeout": 2}}}})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_lang_config(work, git):
    """LANG_CFG_CHECK (coordinator 17:43): the driver's env carries an inherited PCB_KICAD_LANG of C.UTF-8 and the user's
    own config dir; every KiCad process (through the code's kicad_env.py) must run with the plan's language (on POSIX
    kicad_env turns it into LANG and LC_ALL) and with KICAD_CONFIG_HOME the run's own fresh copy of the pinned
    template (G11); the user's config is not touched (G12). One board, KiCad segment: 13 runs, 26 KiCad processes"""
    c = Case(work, "lang_config", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_user_config_written(work, git):
    """the director (11-16): no KiCad process on the PC may use or write the user's own config. old_1's DRC writes it
    (a KiCad that ignored its private config): the driver checks the user's config dir after every run and stops"""
    c = Case(work, "user_config_written", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B1": {"1": {"drc": {"write_user_config": True}}}})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_config_no_template(work, git):
    """the plan must name the pinned config template (never none, never the user's): refused before any run"""
    c = Case(work, "config_no_template", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["kicad_config"]["template"] = None
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_config_no_cache(work, git):
    """P2 check P2 (乙): the plan's kicad_config.env names no KiCad cache dir: refused before any run (2.0.4 'an empty
    KiCad cache directory'; JUDGE_MERGED 3.4; box/kcfg.py's per-job keys)"""
    c = Case(work, "config_no_cache", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["kicad_config"]["env"] = {k: v for k, v in p["driver"]["kicad_config"]["env"].items()
                                          if k not in ("KICAD_CACHE_HOME", "XDG_CACHE_HOME")}
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_config_template_sha(work, git):
    """the template folder must hold the tree sha256 the plan names (it is the pinned one): refused before any run"""
    c = Case(work, "config_template_sha", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["kicad_config"]["template_sha256"] = "3" * 64
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_lang_missing(work, git):
    """the plan must pin KiCad's language (JUDGE_MERGED 3.2): refused before any run"""
    c = Case(work, "lang_missing", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"].pop("kicad_lang")
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_fixture_needs_flag(work, git):
    """re-check Y11: a fixture plan (key "fixture"; it may leave out 2.1.3 (b)'s boards) is refused without --fixture"""
    c = Case(work, "fixture_needs_flag", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git, fixture=False)


def c_quiet_wait(work, git):
    """the rule 6 quiet check before every run on the PC: the first two checks fail, the driver waits and starts old_1
    after the third; each check is kept in the run's RUN.json"""
    c = Case(work, "quiet_wait", {"suffix": ""}, {"suffix": "", "note": "new"}, quiet={"fail_first": 2})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_quiet_stop(work, git):
    """the quiet check never passes within max_wait_s: the driver stops before any run"""
    c = Case(work, "quiet_stop", {"suffix": ""}, {"suffix": "", "note": "new"}, quiet={"always_fail": True})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"], quiet_wait=1.0)
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_frozen_bad_sha(work, git):
    """a stored input of the second segment has another sha256 than the plan names: the driver stops before any run of
    any segment (2.0.2)"""
    c = Case(work, "frozen_bad_sha", {"suffix": ""}, {"suffix": "", "note": "new"})
    s0 = segment("s0", False, [c.stored("B1", "brd", "board B1\n")])
    s1 = segment("s1", False, [c.stored("B1", "brd2", "board B1 two\n", sha="0" * 64)])
    p = plan_for(c, [s0, s1], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_frozen_changed(work, git):
    """an input passed to the run as the frozen file itself (no "to"); old_1 writes to it: the driver stops after that
    run (2.0.2: found unchanged after every run); the run is kept"""
    c = Case(work, "frozen_changed", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"s0/B1": {"1": {"touch_input": True}}})
    p = plan_for(c, [segment("s0", False, [c.stored("B1", "brd", "board B1\n", to=False)])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_fallback_stop(work, git):
    """the code under test starts KiCad with an environment that lost the recorder's log variable: the recorder logs to
    its fallback file and the driver stops (a KiCad process outside the run's list)"""
    c = Case(work, "fallback_stop", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B1": {"1": {"drop_env": True}}})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def gate_case(work, git, name, mode):
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    if mode == "untracked":
        pp = commit_plan(c, p, git, commit=False)
        return c, run_driver(c, pp, git=git)
    pp = commit_plan(c, p, git)
    if mode == "modified":
        with open(pp, "ab") as f:
            f.write(b" ")
        return c, run_driver(c, pp, git=git)
    if mode == "wrong_sha":
        return c, run_driver(c, pp, git=git, plan_sha="1" * 64)
    if mode == "no_git":
        return c, run_driver(c, pp, plan_sha=sha_f(pp))
    raise ValueError(mode)


def c_gate_untracked(work, git):
    """2.0.1: a plan that is not committed (untracked) is refused"""
    return gate_case(work, git, "gate_untracked", "untracked")


def c_gate_modified(work, git):
    """2.0.1: a committed plan with a change not committed is refused"""
    return gate_case(work, git, "gate_modified", "modified")


def c_gate_wrong_sha(work, git):
    """a plan whose sha256 differs from the committed one given on the command line is refused"""
    return gate_case(work, git, "gate_wrong_sha", "wrong_sha")


def c_gate_no_git(work, git):
    """on the PC the driver reads the commit itself: without --git the plan is refused, even with a sha256 given"""
    return gate_case(work, git, "gate_no_git", "no_git")


def c_trees_extra_file(work, git):
    """2.0.4: the new tree differs from the old in a file the plan does not name: refused before any run"""
    c = Case(work, "trees_extra_file", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    pp = commit_plan(c, p, git)
    with open(os.path.join(c.trees["new"], "router", "py", "extra.txt"), "w") as f:
        f.write("not in the plan\n")
    return c, run_driver(c, pp, git=git)


def c_driver_record(work, git):
    """P2 check P4 (乙; 2.7.1 'the board list is then frozen with the driver's commit'): the driver records its own
    files' sha256 (q2drive, q2cmp, q2plan, q2rec, q2seg, q2quiet.ps1) and the commit they are, read by itself (GATE.json
    driver), and the reading says which driver made it (READING.json driver). One board, a no-KiCad segment"""
    c = Case(work, "driver_record", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["quiet_check"]["argv"].append("<DRIVER_PIDS>")        # P19: the venv's launcher is our own
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_tree_late(work, git):
    """P2 check P7 (乙; 2.0.4 'its own process tree', 'runs of one board never overlap'): old_1 leaves a process of its
    own (detached) that ends 3 s after old_1's main process, writing late.txt into the run dir it started in. The
    driver must see the run's whole tree end before it renames the run dir and starts the next run at the same fixed
    path: late.txt lands in old_1's own dir, in no other run's"""
    c = Case(work, "tree_late", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B1": {"1": {"detach": {"sleep": 3}}}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_tree_stuck(work, git):
    """P2 check P7 (乙): old_1 leaves a process that would live 120 s; the plan gives a run's tree 3 s after its main
    process (driver.tree_wait_s). The driver ends that process before the next run, RUN.json says the tree had not
    ended, and the reading has a set-up failure (2.0.4: runs of one board never overlap)"""
    c = Case(work, "tree_stuck", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B1": {"1": {"detach": {"sleep": 120}}}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["tree_wait_s"] = 3
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_unexpected_error(work, git):
    """P2 check P8 (丙): an error the driver does not foresee (here the plan's run.cwd names a folder that does not
    exist, so starting the run fails) must not end the driver like a FAIL or VOID (exit 1) with no STOP.json: it
    writes STOP.json with the traceback and exits 3"""
    c = Case(work, "unexpected_error", {"suffix": ""}, {"suffix": "", "note": "new"})
    s = segment("sn", False, [c.stored("B1", "brd", "board B1\n")])
    s["run"]["cwd"] = "<RUN>/no_such_dir"
    p = plan_for(c, [s], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def judge_guard():
    """the judge's harness/kicad_guard.py (JUDGE_FILES) loaded as a module of its own, to ask kind(): which programs the
    guard takes for KiCad's. Loading it installs nothing (only its install() / boot() add the hook)"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("q2_judge_kicad_guard", os.path.join(JUDGE, "harness", "kicad_guard.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def base_python():
    """the python quiet_pids_base starts the driver with: the venv's base python, the driver then the harness's own
    child with no launcher between. Kit D4 (the coordinator 11-18 16:3x, the guard on): on the box the venv's base
    (sys._base_executable, the venv python's link followed: /usr/bin/python3.12) is the program the guard names KiCad's
    Python (/usr/bin/python3, kicad_programs()), whose part 2 (`install --kicad-python`, in that program's own
    site-packages) ends any start by the pack that lacks kicad_step's child mark with exit 77 (D4: exit 77, no run);
    the driver is no kicad_step child, so it must not carry the mark. Where the base is that program (paths compared
    with links followed: the guard names one path, the base is the same program by another) the case takes the
    venv's own python: off Windows it has no launcher either (EXPECTED_DRIVE.json, a box _why of Line 53: the venv's
    python is the driver itself), so the driver is still the harness's own child. On the PC the base is not KiCad's
    Python and nothing changes"""
    base = getattr(sys, "_base_executable", None) or PY
    real = lambda x: os.path.normcase(os.path.realpath(x))  # noqa: E731
    kicad_py = {real(x) for x in judge_guard().kicad_programs()["py"]}
    return PY if real(base) in kicad_py else base


def c_quiet_pids_base(work, git):
    """P2 check P19 (丙; rule 6 'a process outside our own run'): the driver started by the base python, not by the
    venv's launcher: its parent is then whatever started it (here the harness; in use a shell, whose other children
    would be exempt from rule 6). <DRIVER_PIDS> must then hold the driver's own pid only. The python: base_python()"""
    c = Case(work, "quiet_pids_base", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["quiet_check"]["argv"].append("<DRIVER_PIDS>")
    return c, run_driver(c, commit_plan(c, p, git), git=git, python=base_python())


def c_kill_no_end(work, git):
    """P2 check P23 (丙): after its wall limit the driver ends the run's tree and waits for it with a limit
    (driver.kill_wait_s, 3 s here), never without one. A test hook (Q2DRIVE_TEST_NOKILL, read for a fixture plan run
    with --fixture only) leaves the tree alive, as a kill that failed: the driver stops (STOP.json), and the tree goes
    when the driver ends (its job is killed on close)"""
    c = Case(work, "kill_no_end", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B1": {"1": {"drc": {"sleep": 60}}}})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")], timeout=10)], ["B1"])
    p["driver"]["kill_wait_s"] = 3
    return c, run_driver(c, commit_plan(c, p, git), git=git, env_add={"Q2DRIVE_TEST_NOKILL": "1"})


def c_real_path(work, git):
    """P2 check P22 (丙): the path a real test takes, never run by a fixture before: a plan with no fixture key, 2.1.3
    (b)'s 14 boards, the driver without --fixture, the rule 6 check and the System sample through <Q2>\\q2quiet.ps1
    (a committed stand-in). A no-KiCad segment: 14 x 5 runs; every board PASS; the reading says nothing of a
    fixture; VOID only for want of 2.4.5's self-test"""
    c = Case(work, "real_path", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = real_plan(c)
    if os.name != "nt":
        # Line 53: the box's real path (validate_driver): the rule 6 quiet check is box/quiet.py's sample until one is
        # quiet, so quiet_check names no program; no System sample (System's cores are the PC's). box/quiet.py and
        # box/jenv.py are the committed stand-ins, as on the PC
        p["driver"]["quiet_check"] = {"max_wait_s": 30, "every_s": 1}
        p["driver"].pop("system_sample")
    return c, run_driver(c, commit_plan(c, p, git, standin=True), git=git, fixture=False)


def c_real_quiet_argv(work, git):
    """P2 check P21 (丙): on the real path the rule 6 check is the committed q2quiet.ps1, not a command the plan
    picks: a plan whose quiet_check runs another program (here fakequiet.py, which always passes) is refused before
    any run"""
    c = Case(work, "real_quiet_argv", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = real_plan(c)
    p["driver"]["quiet_check"]["argv"] = [PY, "-I", FAKEQ, c.state]
    return c, run_driver(c, commit_plan(c, p, git, standin=True), git=git, fixture=False)


def c_seg_setup_rc(work, git):
    """P2 check P22 (丙), what the q2seg fixtures showed: an exit status the plan names as "the helper could not set
    up the run" (run.setup_rc; q2seg.py's 3: the tree lacks the function) is a set-up failure, not an output that two
    arms can share. old_1 ends 3"""
    c = Case(work, "seg_setup_rc", {"suffix": ""}, {"suffix": "", "note": "new"}, schedule={"sn/B1": {"1": {"exit_rc": 3}}})
    s = segment("sn", False, [c.stored("B1", "brd", "board B1\n")])
    s["run"]["setup_rc"] = [3]
    p = plan_for(c, [s], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_seg_q2seg_no_setup_rc(work, git):
    """P2 check P22 (丙): a segment that runs q2seg.py must name its exit 3 in run.setup_rc: refused before any run"""
    c = Case(work, "seg_q2seg_no_setup_rc", {"suffix": ""}, {"suffix": "", "note": "new"})
    s = segment("sn", False, [c.stored("B1", "brd", "board B1\n")])
    s["run"]["argv"] = ["<PY>", "-I", "<Q2>/q2seg.py", "signoff", "--code", "<CODE>", "--result", "<RUN>/seg.json",
                        "--wd", "<WD>", "--jd", "<JD>", "--orig", "<IN:brd>", "--id", "<BOARD>"]
    p = plan_for(c, [s], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_system_sample_missing(work, git):
    """P2 check P5 (乙; RUN_RECORDS.md rule 6: every read-out states System's cores at the start and during the run):
    a PC plan without driver.system_sample is refused before any run"""
    c = Case(work, "system_sample_missing", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"].pop("system_sample")
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_driver_dirty(work, git):
    """P2 check P4 (乙): one of the driver's own files (q2cmp.py) has a change that is not committed: the driver
    cannot say which driver ran, so it refuses before any run"""
    c = Case(work, "driver_dirty", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    pp = commit_plan(c, p, git)
    with open(os.path.join(c.q2, "q2cmp.py"), "ab") as f:
        f.write(b"# a change not committed\n")
    return c, run_driver(c, pp, git=git)


def c_trees_wrong_hash(work, git):
    """the old tree is not the one the plan names (driver.trees): refused before any run"""
    c = Case(work, "trees_wrong_hash", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["trees"]["old"] = "2" * 64
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_tree_not_commit(work, git):
    """P2 check P3 (乙; the checker's example): a change made in both trees after they were packed (fakeseg.py), the
    plan's driver.trees taken from the changed trees. The trees are not the commit their PACKAGE.json names, so the
    driver refuses them before any run (before: it ran them and wrote the plan's commit into every RUN.json)"""
    c = Case(work, "tree_not_commit", {"suffix": ""}, {"suffix": "", "note": "new"})
    for arm in ("old", "new"):
        with open(os.path.join(c.trees[arm], "router", "py", "fakeseg.py"), "a", newline="\n") as f:
            f.write("# a change after packing, not committed\n")
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_tree_no_package(work, git):
    """P2 check P3 (乙): trees with no PACKAGE.json: nothing ties them to a commit; refused before any run"""
    c = Case(work, "tree_no_package", {"suffix": ""}, {"suffix": "", "note": "new"}, package=False)
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_tree_commit_wrong(work, git):
    """P2 check P3 (乙): the old tree's PACKAGE.json names another commit than the plan's old commit: refused"""
    c = Case(work, "tree_commit_wrong", {"suffix": ""}, {"suffix": "", "note": "new"},
             package={"old": {"commit": "0" * 39 + "9"}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_tree_judge_dirty(work, git):
    """P2 check P3 (乙): a plan whose commits are the judge repo's (commits.repo judge) reads each tree's judge_git;
    a package made with a judge change not committed (judge_dirty_files) is not that commit: refused"""
    c = Case(work, "tree_judge_dirty", {"suffix": ""}, {"suffix": "", "note": "new"},
             package={"new": {"judge_dirty_files": [" M tools/judge_hard.py"]}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["commits"]["repo"] = "judge"
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_tree_judge_ok(work, git):
    """P2 check P3 (乙): commits.repo judge, both packages clean, judge_git the plan's commits (the router commit
    another one): runs; every RUN.json names the judge commit read from its tree (G1, G15)"""
    c = Case(work, "tree_judge_ok", {"suffix": ""}, {"suffix": "", "note": "new"},
             package={"old": {"commit": "a" * 40}, "new": {"commit": "a" * 40}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["commits"]["repo"] = "judge"
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_disk_stop(work, git):
    """coordinator 11-16 22:18: before each run the driver compares the free space under its output with the floor
    (driver.disk_floor_gb) plus the next run's estimate; below it the test stops (STOP.json) before that run. A floor
    no disk has (a million GB) stops it before the first run"""
    c = Case(work, "disk_stop", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["disk_floor_gb"] = 1e6
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_disk_floor_real(work, git):
    """coordinator 11-16 22:18: the floor is 10 GB; only a fixture plan may name less. A real-path plan naming 1 GB is
    refused before any run"""
    c = Case(work, "disk_floor_real", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = real_plan(c)
    p["driver"]["disk_floor_gb"] = 1
    return c, run_driver(c, commit_plan(c, p, git, standin=True), git=git, fixture=False)


def c_max_starts(work, git):
    """a fixture plan's measurement cap (driver.fixture_max_starts, read only with --fixture): one board, a no-KiCad
    segment, 2 starts at most, so old_1 and new_1 run and nothing more; the arms stay short (VOID); the reading is no
    test (FIXTURE)"""
    c = Case(work, "max_starts", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["fixture_max_starts"] = 2
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def make_link(link, target):
    """a directory link: a junction on Windows (no privilege needed), a symbolic link elsewhere"""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(target, link)
    else:
        os.symlink(target, link, target_is_directory=True)


def c_tree_link(work, git):
    """P2 check P12 (丙; 2.0.4 'checked by hash'): both code trees hold a directory link router/lnk (a junction on
    Windows, a symbolic link on POSIX) to a folder outside the tree, the same file in each. What a link points to is in
    no tree hash, so a tree that holds a link is refused before any run (box/pack.py's packages hold none)"""
    c = Case(work, "tree_link", {"suffix": ""}, {"suffix": "", "note": "new"})
    for arm in ("old", "new"):
        tgt = os.path.join(c.dir, "link_target_%s" % arm)
        os.makedirs(tgt)
        with open(os.path.join(tgt, "x.txt"), "w", newline="\n") as f:
            f.write("outside the tree\n")
        make_link(os.path.join(c.trees[arm], "router", "lnk"), tgt)
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def lang_template(c, language):
    """a copy of the fixture template whose kicad_common.json names `language` (None: no system.language at all)"""
    t = os.path.join(c.dir, "kcfg_lang")
    shutil.copytree(KCFG, t)
    p = os.path.join(t, "kicad", "9.0", "kicad_common.json")
    d = jload(p)
    if language is None:
        d["system"].pop("language", None)
    else:
        d["system"]["language"] = language
    jdump(p, d)
    return t


def lang_case(work, git, name, language):
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    t = lang_template(c, language)
    p["driver"]["kicad_config"]["template"] = t
    p["driver"]["kicad_config"]["template_sha256"] = tree_sha(t)
    # Part 5 (2.0.4): the template id and JENV.json name this template, so the language rule is what refuses it
    lsha, n = listing_sha(t)
    p["driver"]["kicad_config"]["template_id"] = lsha
    p["driver"]["jenv"]["id"] = sha_f(make_jenv(c, kicad_config_template={"path": t, "listing_sha256": lsha, "files": n}))
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_lang_default(work, git):
    """P2 check P18 (丙; RULES_GAPS 11-16 18:18, 18:23): on the PC KiCad's language is the template's
    system.language. "Default" names none (KiCad then takes the Windows UI language): KiCad is not started, the plan
    is refused before any run"""
    return lang_case(work, git, "lang_default", "Default")


def c_lang_unnamed(work, git):
    """P2 check P18 (丙): a PC template with no system.language at all: refused before any run"""
    return lang_case(work, git, "lang_unnamed", None)


# ------------------------------------------------------------------------------------------------------------------
# Part 4 (the final MERGED.md 6ba25105...a3a3; coordinator 11-17 01:2x), written before the driver code

def c_spacer_crash(work, git):
    """V3 (final 2.5.3, M74): 'one extra clean old-code run of the plan's first other board'. As crash_spacer, B2's
    last run (its 13th start, old_10) crashes when B1 has no run left; B1's first spacer (B1's 14th start) crashes too.
    It is not clean, so a second spacer is made before B2's replacement; both are kept and listed in the read-out"""
    c = Case(work, "spacer_crash", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B2": {"13": {"drc": {"rc": FAULT}}}, "sg/B1": {"14": {"drc": {"rc": FAULT}}}})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    p = plan_for(c, [segment("sg", True, ins)], ["B1", "B2"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_void_extended(work, git):
    """V8 (final 2.4.2, M72): the extension is made for every VOID board, once, before the verdict: one more full set
    of runs under 2.1.1, pooled. A no-KiCad board: new_2 (start 4) shows B, the extra controls go to 50 old runs and B
    stays a single sighting: VOID. The extension adds one set (old, new, old, new, new); the pooled runs read once
    (1 new run of 6 shows B): VOID, STATE pooled 1"""
    c = Case(work, "void_extended", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B1": {"4": {"value": "B"}}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def eb_case(work, git, name, change):
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    change(p["driver"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


# Parts 8-10 check E1 (the coordinator 11-18 00:1x; MERGED:243; RULES_GAPS 11-17 20:41): the driver keeps on disk,
# outside the store, a raw copy of every frozen input (<out>/frozen, kept in place) and the 2.4.5 self-test copies
# (<out>/selftest, kept in place). The gate counts each frozen input with a path itself (its size rounded up to the
# allocation unit, once per board it applies to); an input taken from an earlier segment's run and each planted copy
# are named in files under the kinds frozen_input and selftest_copy, counted raw (no compression sample)

def eb_kept_kinds(p, raw=10 ** 5):
    """adds to a fixture plan's expected_bytes.files the kinds it needs: frozen_input, one per input taken from an
    earlier segment and board it applies to; selftest_copy, one per planted change; raw bytes each"""
    eb = p["driver"]["expected_bytes"]
    n_from = sum(len(p["boards"]) if i.get("board") == "*" else 1 for s in p["segments"] if not s.get("skip")
                 for i in s.get("inputs") or [] if "from" in i)
    n_pl = len(p.get("planted") or [])
    if n_from:
        eb["files"].append({"kind": "frozen_input", "raw_bytes": raw, "count": n_from})
    if n_pl:
        eb["files"].append({"kind": "selftest_copy", "raw_bytes": raw, "count": n_pl})
    return p


def c_expected_bytes_stop(work, git):
    """V10 (final 2.0.5): the plan states the expected bytes; the driver refuses to start below 1.5 x that free. A
    plan naming 1e15 bytes (and that much free) is refused before any run, on the free space the driver reads"""
    def ch(d):
        d["expected_bytes"].update(bytes=10 ** 15, free_bytes=2 * 10 ** 15)
    return eb_case(work, git, "expected_bytes_stop", ch)


def c_expected_bytes_missing(work, git):
    """V10: a plan that states no expected bytes is refused before any run"""
    return eb_case(work, git, "expected_bytes_missing", lambda d: d.pop("expected_bytes"))


def c_expected_bytes_runs_low(work, git):
    """V10 (Part 6: R85 withdrawn, coordinator 11-17 13:18; MERGED:416 "it is not a choice"): the bytes count, per board
    and segment, 2.1.1's on-demand cap (50 old), one extension (2.4.2: 10 old, 2 without KiCad) and 3 + 3 runs per new
    arm, plus 2.1.4's traced runs and 2.5.3's spacer runs. One board without KiCad, one new arm: 50 + 2 + 6 = 58; a plan
    counting 57 is refused before any run"""
    return eb_case(work, git, "expected_bytes_runs_low", lambda d: d["expected_bytes"].update(runs=57, spacer_runs=0))


def c_expected_bytes_runs_base(work, git):
    """V10 (Part 6): a plan counting 2.1.1's base set only (5 runs), accepted under R85, is refused before any run"""
    return eb_case(work, git, "expected_bytes_runs_base", lambda d: d["expected_bytes"].update(runs=5, spacer_runs=0))


def c_expected_bytes_runs_416(work, git):
    """V10 (Part 6): a plan counting exactly 58 runs (the on-demand cap, the extension, 3 + 3 new; no traced run, no
    spacer run) is accepted"""
    return eb_case(work, git, "expected_bytes_runs_416", lambda d: d["expected_bytes"].update(runs=58, spacer_runs=0))


def c_expected_bytes_spacers_missing(work, git):
    """V10b: the plan states the spacer runs its bytes count (2.5.3), 0 or more; without that number it is refused"""
    return eb_case(work, git, "expected_bytes_spacers_missing", lambda d: d["expected_bytes"].pop("spacer_runs"))


# Part 8 (the director 19:2x through the coordinator, tighter than item 5; R119): the expected bytes count each kind of
# file compressed by the LOWEST ratio measured on stored real outputs (not an average, not a round figure); a kind with
# no sample counts uncompressed (ratio 1). The plan states per kind its raw bytes, its ratio and its samples (which
# files, how many, raw and stored sizes); the driver takes the lowest, refuses a plan whose bytes are below what that
# gives or whose stated ratio is not the lowest, and checks a sample file that is on this machine; GATE.json records it

def eb_kinds_case(work, git, name, ratio=5.0, bytes_=18 * 10 ** 5 + 12, present=None, drop=None):
    """one board without KiCad; driver.expected_bytes: one .kicad_pcb file of 4 MB raw with two samples of ratio 6 and 4
    (files not on this machine), one .json file of 1 MB raw with no sample. MED (RULES_GAPS 11-18 01:15, second row,
    with 11-17 22:15): the median ratio 5 (of 6 and 4) and the ratio 1 give 0.8 MB + 1 MB = 1.8 MB (R119's lowest, 4,
    gave 2 MB). Part 9 (R120): the allocation unit is 1 (driver.fixture_fs frsize 1 and the plan's alloc_unit 1, so
    no rounding), the in-flight run 1 byte, times N + 2W = 1 + 2 = 3: + 3 bytes. E1: plus B1's frozen input kept raw
    (9 bytes at the unit 1): 1.8 MB + 12 bytes.
    present: a third sample, a file written here whose stated raw size is one byte off"""
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    miss = os.path.join(c.dir, "not_here")
    samples = [{"file": os.path.join(miss, "a.kicad_pcb"), "raw_bytes": 600, "stored_bytes": 100},
               {"file": os.path.join(miss, "b.kicad_pcb"), "raw_bytes": 400, "stored_bytes": 100}]
    if present:
        f = os.path.join(c.dir, "sample_c.kicad_pcb")
        data = b"(kicad_pcb (version 20240108)\n" + b"  (segment (start 1 2) (end 3 4) (width 0.2))\n" * 200 + b")\n"
        with open(f, "wb") as fh:
            fh.write(data)
        samples.append({"file": f, "raw_bytes": len(data) + 1,
                        "stored_bytes": len(gzip.compress(data, compresslevel=6, mtime=0))})
    eb = p["driver"]["expected_bytes"]
    eb.update(bytes=bytes_, files=[{"kind": ".kicad_pcb", "raw_bytes": 4 * 10 ** 6, "count": 1},
                                   {"kind": ".json", "raw_bytes": 10 ** 6, "count": 1}],
              compression={".kicad_pcb": {"ratio": ratio, "samples": samples}}, alloc_unit=1,
              inflight_run={"bytes": 1, "files": 1, "from": "driver fixture: a stated peak"})
    p["driver"]["fixture_fs"] = {"frsize": 1, "free_inodes": 10 ** 6}
    if drop:
        eb.pop(drop)
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_eb_ratio_median(work, git):
    """R119 as MED reads it (RULES_GAPS 11-18 01:15, second row; 11-17 22:15): two samples of .kicad_pcb, ratios 6 and
    4: their median, 5, is taken (eb_ratio_lowest before MED took the lower, 4); .json has no sample: ratio 1. The plan
    states 5 and names 1.8 MB + 12 bytes, what that gives: accepted; GATE.json expected_bytes.kinds names each kind's
    ratio and its samples"""
    return eb_kinds_case(work, git, "eb_ratio_median")


def c_eb_ratio_bytes_low(work, git):
    """R119, MED: a plan naming 1.7 MB, enough had the higher ratio 6 been taken (4/6 + 1 = 1.67 MB) but below the
    1.8 MB the median 5 gives, is refused before any run"""
    return eb_kinds_case(work, git, "eb_ratio_bytes_low", bytes_=17 * 10 ** 5)


def c_eb_ratio_stated_high(work, git):
    """R119, MED: a plan stating ratio 6 for .kicad_pcb (its higher sample, not the median) is refused before any run"""
    return eb_kinds_case(work, git, "eb_ratio_stated_high", ratio=6.0, bytes_=5 * 10 ** 6)


def c_eb_ratio_stated_lowest(work, git):
    """MED: a plan stating ratio 4 for .kicad_pcb (its lowest sample, R119 before MED; not the median 5) and the 2 MB
    + 12 bytes that gives is refused before any run"""
    return eb_kinds_case(work, git, "eb_ratio_stated_lowest", ratio=4.0, bytes_=2 * 10 ** 6 + 12)


def c_eb_sample_wrong(work, git):
    """R119: a sample file that is on this machine is measured again (its size, gzip -6 as the store): a stated raw size
    one byte off is refused before any run"""
    return eb_kinds_case(work, git, "eb_sample_wrong", present=True)


def c_eb_kinds_missing(work, git):
    """R119, Part 9 (R120): a plan without files (the files by kind, raw size and count; raw_by_kind before Part 9) is
    refused before any run"""
    return eb_kinds_case(work, git, "eb_kinds_missing", drop="files")


# Part 9 item 1 (RULES_GAPS 11-17 20:41, first row; R120): the expected bytes count bytes on disk. Each file's expected
# stored size is its raw size over its kind's lowest measured ratio, rounded up to the store file system's allocation
# unit (the plan's alloc_unit, read at plan time with statvfs f_frsize, 4096 when unreadable; never below the unit the
# driver reads under the output); plus the in-flight peak, the largest measured run not yet kept x (N + 2W). Free
# inodes below 1.5 x the expected file count are refused too. driver.fixture_fs {frsize, free_inodes} stands in for the
# file system in a fixture plan

def eb_alloc_case(work, git, name, bytes_=4441056, unit=4096, fs_unit=4096, inodes=10 ** 6):
    """one board without KiCad; 1000 .json files of 100 B raw (no sample: ratio 1) and 10 .kicad_pcb files of 10 kB
    raw (one sample, ratio 4: 2500 B); the allocation unit 4096: 1000 x 4096 + 10 x 4096 = 4136960 bytes (unrounded
    125000); E1: B1's frozen input (9 bytes) kept raw under <out>/frozen, one unit: 4096 bytes, 1 file; the in-flight
    run 100 kB in 100 files, N + 2W = 1 + 2 x 1 = 3: 300000 bytes and 300 files. Expected: 4441056 bytes, 1311 files;
    1.5 x 1311 = 1967 inodes (rounded up)"""
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    eb = p["driver"]["expected_bytes"]
    eb.update(bytes=bytes_, alloc_unit=unit,
              files=[{"kind": ".json", "raw_bytes": 100, "count": 1000},
                     {"kind": ".kicad_pcb", "raw_bytes": 10 ** 4, "count": 10}],
              compression={".kicad_pcb": {"ratio": 4.0, "samples": [
                  {"file": os.path.join(c.dir, "not_here", "a.kicad_pcb"), "raw_bytes": 400, "stored_bytes": 100}]}},
              inflight_run={"bytes": 10 ** 5, "files": 100, "from": "driver fixture: a stated peak"})
    p["driver"]["fixture_fs"] = {"frsize": fs_unit, "free_inodes": inodes}
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_eb_alloc_round(work, git):
    """R120, E1: the plan names 4441056 bytes, the files rounded up to 4096 each, B1's frozen input kept raw (one unit)
    and the in-flight run x 3: accepted; GATE.json expected_bytes names the allocation unit (the plan's and the one
    read), each kind's files with their rounded size, the frozen inputs counted, the in-flight peak with N and W, the
    expected bytes and files and the free inodes; LOG.txt prints them"""
    return eb_alloc_case(work, git, "eb_alloc_round")


def c_eb_alloc_bytes_low(work, git):
    """R120: a plan naming 1 MB, far above the 425000 bytes unrounded (and so enough under Part 8's R119) but below the
    4136960 the rounding of the files to the allocation unit gives, is refused before any run"""
    return eb_alloc_case(work, git, "eb_alloc_bytes_low", bytes_=10 ** 6)


def c_eb_inflight(work, git):
    """R120: a plan naming 4300000 bytes, enough for the files, the frozen input and one in-flight run per board at
    once (4241056) but below them plus the in-flight run x (N + 2W) = x 3 (4441056), is refused before any run"""
    return eb_alloc_case(work, git, "eb_inflight", bytes_=4300000)


def c_eb_inodes(work, git):
    """R120, E1: 1966 free inodes, enough for 1.5 x the 1310 files without B1's frozen input (1965) but below 1.5 x
    the 1311 expected files with it (1967), is refused before any run"""
    return eb_alloc_case(work, git, "eb_inodes", inodes=1966)


def c_eb_frozen_low(work, git):
    """E1 (MERGED:243; Parts 8-10 check E1): the plan names 4436960 bytes, the files and the in-flight run x 3 but not
    B1's frozen input, which the driver keeps raw on disk under <out>/frozen (9 bytes, one unit of 4096): refused before
    any run"""
    return eb_alloc_case(work, git, "eb_frozen_low", bytes_=4436960)


def from_case(work, git, name, kinds=True, sampled=False, planted=False):
    """E1: one board, two segments without KiCad: s0 (B1's brd, a path) and s1, which takes s0's wd/out.json from s0's
    first clean old run (frozen under <out>/frozen/s1/B1, kept raw). kinds: files names frozen_input (and
    selftest_copy); sampled: frozen_input has a compression sample (ratio 4); planted: one json_leaf change per
    segment (wd/out.json /value)"""
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    s0 = segment("s0", False, [c.stored("B1", "brd", "board B1\n")])
    s1 = segment("s1", False, [{"board": "*", "name": "s0out", "from": {"segment": "s0", "file": "wd/out.json"},
                                "to": "in/s0out.json"}])
    p = plan_for(c, [s0, s1], ["B1"])
    if planted:
        p["planted"] = [{"kind": "json_leaf", "file": "wd/out.json", "json": "/value", "segment": sg} for sg in ("s0", "s1")]
    if kinds:
        eb_kept_kinds(p)
    if sampled:
        p["driver"]["expected_bytes"]["compression"]["frozen_input"] = {"ratio": 4.0, "samples": [
            {"file": os.path.join(c.dir, "not_here", "a.json"), "raw_bytes": 400, "stored_bytes": 100}]}
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_eb_frozen_from_missing(work, git):
    """E1: s1 takes an input from s0's run, which the driver keeps raw under <out>/frozen, and the plan's files name no
    frozen_input: refused before any run"""
    return from_case(work, git, "eb_frozen_from_missing", kinds=False)


def c_eb_frozen_kind_sampled(work, git):
    """E1: frozen_input with a compression sample (ratio 4): the frozen copies are kept raw, so the kind counts at
    ratio 1; a sample for it is refused before any run"""
    return from_case(work, git, "eb_frozen_kind_sampled", sampled=True)


def c_eb_selftest_kind_missing(work, git):
    """E1: the plan plants a change (2.4.5), whose copy the driver keeps raw under <out>/selftest, and the plan's files
    name no selftest_copy: refused before any run"""
    c = Case(work, "eb_selftest_kind_missing", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["planted"] = [{"kind": "json_leaf", "file": "wd/out.json", "json": "/value", "segment": "sn"}]
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_eb_kept_counted(work, git):
    """E1: from_case's plan with one planted change per segment and both kinds named (frozen_input 1, selftest_copy 2):
    accepted; GATE.json expected_bytes names the frozen input with a path it counted itself (B1's brd for s0: 9 bytes,
    one unit of 65536), the inputs taken from a run (1) and the planted copies (2); the self-test detects both: PASS"""
    return from_case(work, git, "eb_kept_counted", planted=True)


def c_eb_unit_low(work, git):
    """R120: a plan's allocation unit of 512 below the 4096 read under the output is refused before any run (the plan
    would count each small file at 512)"""
    return eb_alloc_case(work, git, "eb_unit_low", bytes_=10 ** 7, unit=512)


def c_eb_raw_by_kind_old(work, git):
    """R120: a plan in Part 8's shape (raw_by_kind, the raw bytes per kind with no file sizes, which cannot be rounded
    per file) is refused before any run"""
    return eb_case(work, git, "eb_raw_by_kind_old",
                   lambda d: d["expected_bytes"].update(raw_by_kind={"all": 2 * 10 ** 6}))


def c_eb_inflight_missing(work, git):
    """R120: a plan without inflight_run (the largest measured run not yet kept) is refused before any run"""
    return eb_case(work, git, "eb_inflight_missing", lambda d: d["expected_bytes"].pop("inflight_run"))


def c_real_fixture_fs(work, git):
    """R120: driver.fixture_fs is a fixture plan's only; a real plan naming it is refused before any run"""
    c = Case(work, "real_fixture_fs", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = real_plan(c)
    p["driver"]["fixture_fs"] = {"frsize": 1, "free_inodes": 10 ** 9}
    return c, run_driver(c, commit_plan(c, p, git, standin=True), git=git, fixture=False)


def c_extension_no_space(work, git):
    """V10 / F-09 (Part 6: R85 withdrawn; MERGED:416 "The extension is made for every VOID board ... it is not a
    choice"): no board is left unextended for want of space. The extension's runs pass the disk gate before each run
    like any run; when the space is short the test stops (STOP.json): no reading, so no board is set aside or read
    PASS. void_extended's board (VOID after its first runs) with the free space the disk gate reads during the
    extension set to 1 byte (a fixture plan's test value, driver.fixture_free_bytes_extension)"""
    c = Case(work, "extension_no_space", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B1": {"4": {"value": "B"}}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["fixture_free_bytes_extension"] = 1
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_extension_space_bad(work, git):
    """V10b: driver.fixture_free_bytes_extension is a fixture plan's key only; a plan that is no fixture naming it is
    refused before any run (here: the fixture plan's own check, the key with a string value)"""
    c = Case(work, "extension_space_bad", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["fixture_free_bytes_extension"] = "1"
    return c, run_driver(c, commit_plan(c, p, git), git=git)


REP_PCB = ('(kicad_pcb (version 20241229) (generator "fakeq2")\n  (net 0 "")\n'
           '  (segment (start 0 0) (end 1 1) (width 0.2) (layer "F.Cu") (net 0) (uuid "s-rep"))\n'
           '  (segment (start 0 0) (end 1 1) (width 0.2) (layer "F.Cu") (net 0) (uuid "s-rep"))\n)\n')


def c_canon_restore(work, git):
    """Part 6 (the coordinator's items 1-2, after the R85 recount; written before the code): the canonical forms stored
    per record and joined back by the checker's tool. One no-KiCad board whose runs hold, staged into wd, an empty file
    (wd/empty.txt) and a board file with one record written twice (wd/rep.kicad_pcb). The case's own checks
    (canon_restore, check_canon_restore)"""
    c = Case(work, "canon_restore", {"suffix": ""}, {"suffix": "", "note": "new"})
    e1 = c.stored("B1", "empty", "")
    e1["to"] = "wd/empty.txt"
    e2 = c.stored("B1", "rep", REP_PCB)
    e2["to"] = "wd/rep.kicad_pcb"
    p = plan_for(c, [segment("sn", False, [e1, e2])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def restore_tool(case, args):
    tool = os.path.join(case.q2, "q2restore.py")
    if not os.path.isfile(tool):
        return None, "no q2restore.py among the driver's committed files"
    p = subprocess.run([PY, "-I", tool] + args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout + p.stderr)[-400:]


def check_canon_restore(case, msgs):
    """canon_restore's own checks: (1) each run's forms, restored by `q2restore.py restore --canon <run>/CANON.json
    --store <out>/store --to <dir>` into <dir>/<path>.canon (the run-level units: <dir>/@run.canon), exit 0, are byte for
    byte the forms q2cmp.canon_forms and q2cmp.form_bytes give written whole; wd/empty.txt and wd/rep.kicad_pcb among
    them; (2) chunk order: the manifest with two different chunks of one form swapped: exit 1; (3) a store copy with one
    byte of one chunk changed: exit 1; (4) a store copy missing one chunk: exit 1; (5) repeated records: a form whose
    members and units share an entry has a chunk list naming one chunk twice; stored once and restored, it is the form
    written whole"""
    out = case.out
    plan = jload(os.path.join(out, "PLAN.json"))
    dirs = canon_paths(out)
    if not dirs:
        msgs.append("canon_restore: no run with CANON.json")
        return
    tmp = os.path.join(case.dir, "restore")
    os.makedirs(tmp)
    for i, d in enumerate(dirs):
        to = os.path.join(tmp, "r%d" % i)
        rc, txt = restore_tool(case, ["restore", "--canon", os.path.join(d, "CANON.json"), "--store",
                                      os.path.join(out, "store"), "--to", to])
        if rc != 0:
            msgs.append("canon_restore (1) %s: restore exit %s: %s" % (d, rc, txt))
            continue
        F = q2cmp.canon_forms(plan, d, os.path.relpath(d, os.path.join(out, "runs")).split(os.sep)[0])
        forms = dict(F["files"])
        forms["@run"] = F["run_units"]
        for need in ("wd/empty.txt", "wd/rep.kicad_pcb"):
            if need not in forms:
                msgs.append("canon_restore (1) %s: %s is not a compared file of the run" % (d, need))
        for f, form in forms.items():
            p = os.path.join(to, *(f + ".canon").split("/"))
            have = open(p, "rb").read() if os.path.isfile(p) else None
            if have != q2cmp.form_bytes(form):
                msgs.append("canon_restore (1) %s %s: restored %s bytes, the form written whole %d" % (
                    d, f, None if have is None else len(have), len(q2cmp.form_bytes(form))))
    # (2)-(4) on copies: the first run's manifest and the chunks it names (Part 8: gzip blobs <sha256>.gz; each chunk
    # list a blob of its own, chunk_list {sha256, n})
    import gzip
    d0 = dirs[0]
    C = jload(os.path.join(d0, "CANON.json"))
    ostore = os.path.join(out, "store")
    lists = {f: chunk_list(ostore, e) or [] for f, e in list(C["files"].items()) + [("@run", C["run_units"])]}
    f2 = next((f for f in sorted(C["files"]) if len(set(lists[f])) >= 2), None)
    if f2 is None:
        msgs.append("canon_restore: no form with two different chunks (chunk lists %s)" % {
            f: len(v) for f, v in lists.items()})
        return
    store = os.path.join(tmp, "store")
    os.makedirs(store)
    names = set(h for v in lists.values() for h in v) | set(
        e["chunk_list"]["sha256"] for e in list(C["files"].values()) + [C["run_units"]])
    for h in names:
        # PACK: a chunk or list in a pack is written to the copy as a <sha256>.gz blob of its own (the reader's other
        # path; the packs themselves are read in (1) and by pack_corrupt)
        b_ = stored_bytes(ostore, h)
        if b_ is None:
            msgs.append("canon_restore: blob %s cannot be read from the store (a .gz blob or a pack)" % h)
            return
        with open(os.path.join(store, h + GZ), "wb") as fh:
            fh.write(gzip.compress(b_))
    ch = lists[f2]
    i = next(k for k in range(len(ch) - 1) if ch[k] != ch[k + 1])
    sw = json.loads(json.dumps(C))
    swl = list(ch)
    swl[i], swl[i + 1] = ch[i + 1], ch[i]
    lb = "".join(h + "\n" for h in swl).encode("ascii")
    with open(os.path.join(store, sha_b(lb) + GZ), "wb") as fh:
        fh.write(gzip.compress(lb))
    sw["files"][f2]["chunk_list"] = {"sha256": sha_b(lb), "n": len(swl)}
    jdump(os.path.join(tmp, "swapped.json"), sw)
    rc, txt = restore_tool(case, ["restore", "--canon", os.path.join(tmp, "swapped.json"), "--store", store,
                                  "--to", os.path.join(tmp, "o2")])
    if rc != 1:
        msgs.append("canon_restore (2) chunks swapped: want exit 1, have %s: %s" % (rc, txt))
    jdump(os.path.join(tmp, "canon.json"), C)
    b = os.path.join(store, ch[i] + GZ)
    with open(b, "rb") as fh:
        data = bytearray(fh.read())
    data[len(data) // 2] ^= 1
    with open(b, "wb") as fh:
        fh.write(bytes(data))
    rc, txt = restore_tool(case, ["restore", "--canon", os.path.join(tmp, "canon.json"), "--store", store,
                                  "--to", os.path.join(tmp, "o3")])
    if rc != 1:
        msgs.append("canon_restore (3) a chunk's byte changed: want exit 1, have %s: %s" % (rc, txt))
    os.remove(b)
    rc, txt = restore_tool(case, ["restore", "--canon", os.path.join(tmp, "canon.json"), "--store", store,
                                  "--to", os.path.join(tmp, "o4")])
    if rc != 1:
        msgs.append("canon_restore (4) a chunk missing: want exit 1, have %s: %s" % (rc, txt))
    # (5) repeated records: one chunk named twice in one list
    if not hasattr(q2cmp, "form_chunks"):
        msgs.append("canon_restore (5): q2cmp has no form_chunks")
        return
    form = {"file": "x/rep.json", "kind": "json", "digest": None, "members": {"x/rep.json|a": 1},
            "units": {"x/rep.json|a": 1, "x/rep.json|b": [2, "two"]}}
    parts = q2cmp.form_chunks(form)
    if len(parts) == len(set(parts)):
        msgs.append("canon_restore (5): the chunk list names no chunk twice: %r" % parts)
    st5 = os.path.join(tmp, "store5")
    os.makedirs(st5)

    def put5(b_):
        with open(os.path.join(st5, sha_b(b_) + GZ), "wb") as fh:
            fh.write(gzip.compress(b_))
        return sha_b(b_)

    def list5(cs):
        lb_ = "".join(sha_b(c_) + "\n" for c_ in cs).encode("ascii")
        return {"sha256": put5(lb_), "n": len(cs)}
    for c_ in parts:
        put5(c_)
    whole = q2cmp.form_bytes(form)
    run_u = {"file": "@run", "units": {}}
    ru = q2cmp.form_chunks(run_u)
    for c_ in ru:
        put5(c_)
    m5 = {"format": "q2-canon/4", "run": "fixture", "files": {"x/rep.json": {
        "sha256": sha_b(whole), "size": len(whole), "kind": "json", "digest": None, "chunk_list": list5(parts)}},
        "run_units": {"sha256": sha_b(q2cmp.form_bytes(run_u)), "size": len(q2cmp.form_bytes(run_u)),
                      "chunk_list": list5(ru)}}
    jdump(os.path.join(tmp, "rep.json"), m5)
    rc, txt = restore_tool(case, ["restore", "--canon", os.path.join(tmp, "rep.json"), "--store", st5,
                                  "--to", os.path.join(tmp, "o5")])
    p5 = os.path.join(tmp, "o5", "x", "rep.json.canon")
    if rc != 0 or not os.path.isfile(p5) or open(p5, "rb").read() != whole:
        msgs.append("canon_restore (5) repeated chunk: exit %s, restored equal: %s (%s)" % (
            rc, os.path.isfile(p5) and open(p5, "rb").read() == whole, txt))


def staged_case(work, git, name, to, rewritten, sched):
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"}, schedule=sched)
    e = c.stored("B1", "brd", "board B1\n")
    e["to"] = to
    s = segment("sn", False, [e])
    if rewritten is not None:
        s["rewritten_inputs"] = rewritten
    p = plan_for(c, [s], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_staged_rewritten_stop(work, git):
    """V12 (final 2.0.2, M70): old_1 rewrites its staged copy of a frozen input (in/brd.txt) and the plan does not name
    it in rewritten_inputs: the driver stops after that run (the copy must be found unchanged)"""
    return staged_case(work, git, "staged_rewritten_stop", "in/brd.txt", None, {"sn/B1": {"1": {"touch_input": True}}})


def c_staged_rewritten_named(work, git):
    """V12: every run rewrites its staged copy wd/brd.txt, which the plan names in rewritten_inputs: it is left out of
    the frozen-input check, RUN.json records it changed, and it is compared as an output (in wd): the same in both
    arms, PASS"""
    return staged_case(work, git, "staged_rewritten_named", "wd/brd.txt", ["brd"], {"default": {"touch_input": True}})


def c_staged_rewritten_outside(work, git):
    """V12: an input named in rewritten_inputs must be staged inside wd or jd, where it is compared as an output; one
    staged at in/brd.txt is refused before any run"""
    return staged_case(work, git, "staged_rewritten_outside", "in/brd.txt", ["brd"], None)


HUNK_RUN = '    value = act.get("value", "A") + beh.get("suffix", "")\n'
HUNK_NOT = '    if prog == "python":\n        return rc != 0\n'


def hunk_patch(t):
    """the new tree's fakeseg.py with two changed hunks: one line every run executes (in main), one line only a KiCad
    segment executes (in failed())"""
    p = os.path.join(t, "router", "py", "fakeseg.py")
    with open(p, encoding="utf-8") as f:
        s = f.read()
    s = s.replace(HUNK_RUN, HUNK_RUN + '    hunk_marker = "q2 fixture hunk 1"  # noqa: F841\n', 1)
    s = s.replace(HUNK_NOT, '    hunk_two = "q2 fixture hunk 2"  # noqa: F841\n' + HUNK_NOT, 1)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def hunk_lines(t, text):
    with open(os.path.join(t, "router", "py", "fakeseg.py"), encoding="utf-8") as f:
        ls = f.read().split("\n")
    n = next(i for i, x in enumerate(ls, 1) if text in x)
    return [n, n]


def c_hunk_traced(work, git):
    """V14 (final 2.1.4): every changed hunk is named with a board and an arm; one extra, uncompared run of the new
    arm with line tracing on (Python) shows whether it runs; it is kept and in no old or new set. Hunk 1 (in main) runs;
    hunk 2 (in failed(), reached only in a KiCad segment) does not, and the read-out lists it (a PASS does not cover it)"""
    c = Case(work, "hunk_traced", {"suffix": ""}, {"suffix": "", "note": "new"}, patch_new=hunk_patch)
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    rel = "router/py/fakeseg.py"
    p["changed_files"].append({"path": rel, "old_sha256": sha_f(os.path.join(c.trees["old"], *rel.split("/"))),
                               "new_sha256": sha_f(os.path.join(c.trees["new"], *rel.split("/")))})
    p["changed_hunks"] = [
        {"file": rel, "lines": hunk_lines(c.trees["new"], "hunk 1"), "lang": "python", "board": "B1", "segment": "sn",
         "arm": "new", "if_not_run": "fixture: runs in every run"},
        {"file": rel, "lines": hunk_lines(c.trees["new"], "hunk 2"), "lang": "python", "board": "B1", "segment": "sn",
         "arm": "new", "if_not_run": "fixture: failed() runs only after a KiCad call; segment sn makes none"}]
    return c, run_driver(c, commit_plan(c, p, git), git=git)


HUNK_MAIN = '    ap = argparse.ArgumentParser()\n'


def child_patch(t):
    """Part 5 V14b: the new tree's fakeseg.py starts itself again as a Python child process (no -I, as code that
    starts a helper does); hunk 1 is a line only that child executes, hunk 2 the line in main that starts it"""
    p = os.path.join(t, "router", "py", "fakeseg.py")
    with open(p, encoding="utf-8") as f:
        s = f.read()
    s = s.replace(HUNK_MAIN, '    if "--q2child" in sys.argv:\n'
                             '        hunk_child = "q2 fixture hunk child"  # noqa: F841\n'
                             '        return 0\n' + HUNK_MAIN, 1)
    s = s.replace(HUNK_RUN, HUNK_RUN + '    subprocess.run([sys.executable, os.path.abspath(__file__), "--q2child"], '
                                       'check=True)  # q2 fixture hunk main\n', 1)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def c_hunk_child(work, git):
    """Part 5 V14b (final 2.1.4; coordinator 11-17 02:3x): in the traced run only, PYTHONPATH names a tracing folder
    outside the code tree whose sitecustomize traces the segment's Python child processes. Hunk 1 runs only in a child
    the segment starts (no -I): executed. Hunk 2 (the line in main that starts it): executed. The fake KiCad python
    (here started without -I, as KiCad's own python.exe is) is reached through the recorder although kicad_env() drops
    PYTHONPATH. No compared run has the tracing env or a trace folder; the code trees are the plan's"""
    c = Case(work, "hunk_child", {"suffix": ""}, {"suffix": "", "note": "new"}, patch_new=child_patch)
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["real_kicad"]["python"] = [PY, FAKEK, "py"]
    rel = "router/py/fakeseg.py"
    p["changed_files"].append({"path": rel, "old_sha256": sha_f(os.path.join(c.trees["old"], *rel.split("/"))),
                               "new_sha256": sha_f(os.path.join(c.trees["new"], *rel.split("/")))})
    p["changed_hunks"] = [
        {"file": rel, "lines": hunk_lines(c.trees["new"], "hunk child"), "lang": "python", "board": "B1",
         "segment": "sg", "arm": "new", "if_not_run": "fixture: runs in the child every run starts"},
        {"file": rel, "lines": hunk_lines(c.trees["new"], "hunk main"), "lang": "python", "board": "B1",
         "segment": "sg", "arm": "new", "if_not_run": "fixture: runs in every run"}]
    return c, run_driver(c, commit_plan(c, p, git), git=git)


PLANT_PCB = {"kind": "pcb_move_1nm", "file": "wd/board.kicad_pcb", "record": "segment"}
PLANT_DRC = {"kind": "drc_type_rename", "file": "wd/drc.json"}
PLANT_ROW = {"kind": "json_leaf", "file": "jd/row.json", "json": "/value"}


def st_case(work, git, name, kicad, planted):
    """Part 5 (final 2.4.5): a case whose plan plants changes; both arms the same code"""
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    sg = "sg" if kicad else "sn"
    p = plan_for(c, [segment(sg, kicad, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["planted"] = [dict(x, segment=sg) for x in planted]
    eb_kept_kinds(p)                                    # E1: the self-test copies, kept raw, in the expected bytes
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_selftest_pass(work, git):
    """2.4.5 (Part 5): before the verdict is read, a copy of one old run gets one planted change per file kind, each
    read alone against the old runs. A segment without KiCad compares JSON only: one JSON leaf changed (wd/out.json
    /value) comes out as a difference; the self-test passes and the board's PASS stands: the fixture reading is PASS"""
    return st_case(work, git, "selftest_pass", False, [{"kind": "json_leaf", "file": "wd/out.json", "json": "/value"}])


def c_selftest_kicad(work, git):
    """2.4.5: a KiCad segment compares a board (pcb), a DRC report (drc) and JSON: one copper record moved 1 nm, one
    DRC entry's type renamed, one JSON leaf changed; each comes out as a difference: PASS"""
    return st_case(work, git, "selftest_kicad", True, [PLANT_PCB, PLANT_DRC, PLANT_ROW])


def c_selftest_missed(work, git):
    """2.4.5: one more planted change, on a leaf the reading leaves out (the DRC report's date, 2.2.2): it does not
    come out as a difference, so the test is VOID"""
    return st_case(work, git, "selftest_missed", True,
                   [PLANT_PCB, PLANT_DRC, PLANT_ROW, {"kind": "json_leaf", "file": "wd/drc.json", "json": "/date"}])


def c_selftest_kind_missing(work, git):
    """2.4.5: one planted change per file kind; a KiCad segment's plan planting only a JSON leaf leaves the board and
    the DRC report untested: the test is VOID"""
    return st_case(work, git, "selftest_kind_missing", True, [PLANT_ROW])


def jenv_case(work, git, name, change=None, jenv_over=None):
    """Part 5 (final 2.0.4: 'The template and every item of JENV.json are the pinned environment's, except the KiCad
    program paths, which point at the recorder. The plan records both ids.')"""
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    if jenv_over:
        p["driver"]["jenv"]["id"] = sha_f(make_jenv(c, **jenv_over))
    if change:
        change(p["driver"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_jenv_ids(work, git):
    """2.0.4: the plan names the template id (the listing hash, J's form) and the JENV id (JENV.json's sha256); the
    driver checks both before any run and records them in GATE.json and the read-out"""
    return jenv_case(work, git, "jenv_ids")


def c_jenv_missing(work, git):
    """2.0.4: a plan that names no JENV.json is refused before any run"""
    return jenv_case(work, git, "jenv_missing", lambda d: d.pop("jenv"))


def c_jenv_id_wrong(work, git):
    """2.0.4: the plan's JENV id is not the file's sha256: refused before any run"""
    return jenv_case(work, git, "jenv_id_wrong", lambda d: d["jenv"].update(id="4" * 64))


def c_template_id_wrong(work, git):
    """2.0.4: the plan's template id is not the template's listing hash: refused before any run"""
    return jenv_case(work, git, "template_id_wrong", lambda d: d["kicad_config"].update(template_id="5" * 64))


def c_jenv_template_other(work, git):
    """2.0.4: JENV.json pins another template (its listing hash): the plan's template is not the pinned
    environment's: refused before any run"""
    return jenv_case(work, git, "jenv_template_other",
                     jenv_over={"kicad_config_template": {"path": "elsewhere", "listing_sha256": "6" * 64, "files": 2}})


def c_jenv_lang_other(work, git):
    """2.0.4: JENV.json's language is not the plan's (PC: the template's configured label; box: PCB_KICAD_LANG):
    refused before any run"""
    lang = ({"configured": "English", "ui_language": "fixture"} if os.name == "nt"
            else {"PCB_KICAD_LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8"})
    return jenv_case(work, git, "jenv_lang_other", jenv_over={"language": lang})


def c_jenv_cli_other(work, git):
    """2.0.4: JENV.json's kicad-cli sha256 is not that of the real kicad-cli the recorder runs: refused before any run"""
    return jenv_case(work, git, "jenv_cli_other",
                     jenv_over={"kicad": {"cli_version": "fixture", "pcbnew_version": "fixture", "cli_sha256": "7" * 64,
                                          "kicad_cli": "<the recorder>", "kicad_py": "<the recorder>"}})


def c_hunk_bad_file(work, git):
    """V14: a hunk names a file that is not one of the plan's changed files: refused before any run"""
    c = Case(work, "hunk_bad_file", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["changed_hunks"] = [{"file": "router/py/other.py", "lines": [1, 2], "lang": "python", "board": "B1",
                           "segment": "sn", "arm": "new", "if_not_run": "fixture"}]
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_lang_label_mismatch(work, git):
    """V16 (coordinator ruling (c), 11-17; R61 without a label table): on the PC the plan's driver.kicad_lang is
    KiCad's own system.language label, byte-equal to the template's (简体中文). A plan naming the locale zh_CN.UTF-8
    with that template is refused before KiCad starts"""
    c = Case(work, "lang_label_mismatch", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["kicad_lang"] = "zh_CN.UTF-8"
    return c, run_driver(c, commit_plan(c, p, git), git=git)


# ------------------------------------------------------------------------------------------------------------------
# Part 6 (Q2_P345_CHECK F-04 to F-08; the coordinator 11-17 13:18: reuse link 1's code, do not write a second set)

def c_segment_env(work, git):
    """F-04 (MERGED:143 'a PCBR_HUMAN_REF=1 arm for S0', :235 'Both arms use the same environment ... except the code
    tree and the arm's stated switches'): a segment's env reaches every run of that segment, old, new and spacer alike,
    so the switch is read against old runs made with it. Two no-KiCad segments on one board: sh with env
    PCBR_HUMAN_REF=1, sn without"""
    c = Case(work, "segment_env", {"suffix": ""}, {"suffix": "", "note": "new"})
    sn = segment("sn", False, [c.stored("B1", "brd", "board B1\n")])
    sh = segment("sh", False, [c.stored("B1", "brh", "board B1 hr\n")])
    sh["env"] = {"PCBR_HUMAN_REF": "1"}
    p = plan_for(c, [sn, sh], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_segment_env_spacer(work, git):
    """F-04: the segment's env reaches its spacer runs too (old code, 2.5.3). spacer_crash's schedule (B2's old_10 and
    B1's first spacer crash, so two spacers are made) on a segment with env PCBR_HUMAN_REF=1"""
    c = Case(work, "segment_env_spacer", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B2": {"13": {"drc": {"rc": FAULT}}}, "sg/B1": {"14": {"drc": {"rc": FAULT}}}})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    s = segment("sg", True, ins)
    s["env"] = {"PCBR_HUMAN_REF": "1"}
    p = plan_for(c, [s], ["B1", "B2"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_plan_segment_env_pinned(work, git):
    """F-04: a segment's env is the segment's own switch, never a key of the pinned environment (driver.kicad_lang,
    driver.kicad_config): a segment env naming PCB_KICAD_LANG is refused before any run"""
    c = Case(work, "plan_segment_env_pinned", {"suffix": ""}, {"suffix": "", "note": "new"})
    s = segment("sn", False, [c.stored("B1", "brd", "board B1\n")])
    s["env"] = {"PCB_KICAD_LANG": "C"}
    p = plan_for(c, [s], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


KCFG_OTHER = '''"""box/kcfg.py as it would be after a change to env_for (Q2 driver fixture kcfg_env_other)."""
import os


def env_for(copy, cache, side_dir, is_win):
    e = {"KICAD_CONFIG_HOME": os.path.join(copy, "kicad"), "KICAD_CACHE_HOME": os.path.join(cache, "kicad"),
         "PCBR_KICAD_JOBDIR": side_dir, "KICAD_EXTRA_HOME": os.path.join(side_dir, "extra")}
    if not is_win:
        e.update({"XDG_CONFIG_HOME": copy, "XDG_CACHE_HOME": cache})
    return e
'''


def c_kcfg_env_other(work, git):
    """F-05 (the coordinator: box env as link 1's kcfg.env_for): each run's per-job keys are the judge repo's
    box/kcfg.py env_for of the run's copy, cache and kicad folder, not a second table. A judge repo whose env_for gives
    a key the plan's kicad_config.env does not name: the driver stops before any run"""
    c = Case(work, "kcfg_env_other", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git, judge_over={"box/kcfg.py": KCFG_OTHER}), git=git)


def c_user_cache_written(work, git):
    """F-06 (JM:246 'The user's own KiCad folders are never read or written; after each run their files are compared
    with the recorded sha256'): old_1's DRC writes into the user's KiCad cache (%LOCALAPPDATA%\\kicad; POSIX
    ~/.cache/kicad), one of harness/kicad_env.py user_config_dirs: the driver stops after that run"""
    c = Case(work, "user_cache_written", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B1": {"1": {"drc": {"write_user_config": "cache"}}}})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_user_docs_written(work, git):
    """F-06: old_1's DRC writes into the user's KiCad libraries (%USERPROFILE%\\Documents\\KiCad; POSIX
    ~/.local/share/kicad): the driver stops after that run"""
    c = Case(work, "user_docs_written", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B1": {"1": {"drc": {"write_user_config": "docs"}}}})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def preflight_case(work, git, name, differ=None, change=None):
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    if differ is not None:
        jdump(os.path.join(c.state, "jenv_differ.json"), differ)
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    if change:
        change(c, p)
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_preflight_jenv_differ(work, git):
    """F-07 (MERGED:232 'The pre-flights of JUDGE_MERGED 1.8 and 3.7 compare the items other than those paths'):
    box/jenv.py check (the stand-in) finds JENV.json's configured language and PCB_KICAD_ROOT differing from what it
    measures: the language is not a KiCad program path, so the driver stops before any run"""
    return preflight_case(work, git, "preflight_jenv_differ", ["env.PCB_KICAD_ROOT", "language.configured"])


def c_preflight_jenv_paths(work, git):
    """F-07: the pre-flight finds only the KiCad program paths differing (PCB_KICAD_ROOT and PCB_KICAD_PY point at the
    recorder; MERGED:232 'except the KiCad program paths, which point at the recorder'): the runs go ahead.
    PREFLIGHT.json keeps what was measured; the pre-flight ran once, before the first run, in the runs' shared
    environment (the plan's language, its own fresh copy of the template)"""
    return preflight_case(work, git, "preflight_jenv_paths", ["env.PCB_KICAD_PY", "env.PCB_KICAD_ROOT"])


def pin_files(c, good=True):
    """a pin in box/pinseed.py's form (J's): the manifest R/pins/REF_PIN_<id>.json and the files <root>/<set>/<board>"""
    root = os.path.join(c.dir, "pin")
    d = os.path.join(root, "fxset", "B1")
    os.makedirs(d)
    with open(os.path.join(d, "ref_stats.json"), "w", newline="\n") as f:
        f.write('{"ref": "fixture"}\n')
    sha = sha_f(os.path.join(d, "ref_stats.json")) if good else "8" * 64
    man = {"pin_id": "fx", "boards": {"B1": {"set": "fxset", "files": {"ref_stats.json": sha}, "board_files": {},
                                             "judged": {}, "report_blocks": {"via_in_pad_decl": {"declared": []}}}}}
    mp = os.path.join(c.dir, "REF_PIN_fx.json")
    jdump(mp, man)
    return {"manifest": mp, "manifest_sha256": sha_f(mp), "root": root}


def pin_case(work, git, name, good):
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    s = segment("sp", False, [c.stored("B1", "brd", "board B1\n")])
    s["reference"] = {"how": "pin", "why": "driver fixture: the sign-off arm that reads the pin (MERGED:142)",
                      "pin": pin_files(c, good)}
    p = plan_for(c, [s], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_preflight_pin_bad(work, git):
    """F-07 (JUDGE_MERGED 1.8 'Before the first row: a missing board, a missing file or a wrong sha256 stops the set'):
    a segment that reads the pin; the pinned file's sha256 is not the manifest's: box/pinseed.py preflight finds it
    and the driver stops before any run"""
    return pin_case(work, git, "preflight_pin_bad", False)


def c_preflight_pin_ok(work, git):
    """F-07: the same segment with a whole pin: box/pinseed.py preflight finds nothing, the runs go ahead, and
    PREFLIGHT.json keeps the pin check"""
    return pin_case(work, git, "preflight_pin_ok", True)


def c_plan_pin_no_manifest(work, git):
    """F-07: a segment that reads the pin must name it (reference.pin: manifest, its sha256, the pin's root), so that
    1.8's pre-flight can run: one that does not is refused before any run"""
    c = Case(work, "plan_pin_no_manifest", {"suffix": ""}, {"suffix": "", "note": "new"})
    s = segment("sp", False, [c.stored("B1", "brd", "board B1\n")])
    s["reference"] = {"how": "pin", "why": "driver fixture: the pin is not named"}
    p = plan_for(c, [s], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_real_preflight_argv(work, git):
    """F-07 (as P2 check P21): on the real path the 3.7 pre-flight is the judge repo's box/jenv.py check; a plan that
    names another program (here the stand-in fakejenv.py) is refused before any run"""
    c = Case(work, "real_preflight_argv", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = real_plan(c)
    p["driver"]["preflight"] = {"jenv_argv": [PY, "-I", FAKEJ, c.state, "check", "<JENV>", "--template", "<TEMPLATE>"]}
    return c, run_driver(c, commit_plan(c, p, git, standin=True), git=git, fixture=False)


def c_monitor_foreign(work, git):
    """F-08 (RUN_RECORDS.md rule 6 line 4: 'During a timed step the same sample is taken every 60 s by a monitor started
    with the job. A step during which a guard was broken keeps its row and is marked foreign_load in its run record at
    run time'): during new_1 a foreign process uses 3 cores (the stand-in sampler, for 2 s of that run); the monitor
    (every 0.3 s here) marks new_1 and no other run, the run is read as it is, and the read-out lists it under its arm"""
    c = Case(work, "monitor_foreign", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B1": {"2": {"foreign": {"sleep": 2}}}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_quiet_sampler_wait(work, git):
    """F-08 (RUN_RECORDS.md rule 6 line 3, the box: 'Before each timed job the driver records the 1-minute load and every
    process outside its own tree above 0.5 core, and does not start while one exists or while the two guards above
    fail'): a quiet check with no program (the box's; here a fixture plan on the PC) samples box/quiet.py's sample (the
    stand-in) before each run until one is quiet: the first two samples break a guard, old_1 starts after the third"""
    c = Case(work, "quiet_sampler_wait", {"suffix": ""}, {"suffix": "", "note": "new"})
    jdump(os.path.join(c.state, "sampler.json"), {"broken_first": 2})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["quiet_check"] = {"max_wait_s": 5, "every_s": 0.1}
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_monitor_missing(work, git):
    """F-08: every run is timed (RUN_RECORDS.md rule 6 line 1: the driver's wall limit can cut it short), so the plan
    names its monitor: a plan without driver.monitor is refused before any run"""
    c = Case(work, "monitor_missing", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"].pop("monitor")
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_real_monitor_cadence(work, git):
    """F-08: on the real path the monitor samples every 60 s over a 5 s window (rule 6 lines 2 and 4) with the judge
    repo's box/quiet.py: a plan naming every 30 s is refused before any run"""
    c = Case(work, "real_monitor_cadence", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = real_plan(c)
    p["driver"]["monitor"] = {"every_s": 30, "window_s": 5}
    return c, run_driver(c, commit_plan(c, p, git, standin=True), git=git, fixture=False)


# ------------------------------------------------------------------------------------------------------------------
# Part 7 (parallel; the director 16:4x, the coordinator): boards run at once, each board's runs one after another

BUSY_PLAT = "pc" if os.name == "nt" else "box"


def busy_from(case, max_ceil, platform=None, name="BUSY_in.json"):
    """Part 8 item 4: a BUSY.json as the driver writes it at its end (format q2-busy/1: each run's busy-core peak over
    5 s windows, rounded up, and the largest), standing for the self-test's record a plan takes N from; -> the plan's
    busy_from {path, sha256}"""
    p = os.path.join(case.dir, name)
    jdump(p, {"format": "q2-busy/1", "platform": platform or BUSY_PLAT, "window_s": 5,
              "runs": {"sg/B1/old_1": {"peak_cores": max_ceil - 0.5, "peak_ceil": max_ceil, "windows": 3}},
              "max_ceil": max_ceil, "how": "driver fixture: a stand-in for a self-test's BUSY.json"})
    return {"path": p, "sha256": sha_f(p)}


def with_busy(case, par):
    """par with busy_max k: a busy_from file whose largest peak is k, and busy_cores_per_run k (or par's busy)"""
    par = dict(par)
    if "busy_max" in par:
        k = par.pop("busy_max")
        par["busy_from"] = busy_from(case, k, platform=par.pop("busy_platform", None))
        par["busy_cores_per_run"] = par.pop("busy", k)
        if par.pop("busy_sha_bad", False):
            par["busy_from"]["sha256"] = "0" * 64
    return par


def par_case(work, git, name, par, machine=None, real=False, drop=False):
    """a two-board KiCad plan whose driver.parallel is par (machine: driver.fixture_machine, the cores and the available
    memory a fixture plan may name in place of the machine's; drop: no driver.parallel at all). Part 8 item 4: par's
    busy_max k writes a BUSY.json stand-in whose largest peak is k and names it (with_busy)"""
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    if real:
        p = real_plan(c)
    else:
        ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
        p = plan_for(c, [segment("sg", True, ins)], ["B1", "B2"])
    if drop:
        p["driver"].pop("parallel")
    else:
        p["driver"]["parallel"].update(with_busy(c, par))
    if machine is not None:
        p["driver"]["fixture_machine"] = machine
    pp = commit_plan(c, p, git, standin=real)
    return c, run_driver(c, pp, git=git, fixture=not real)


def c_plan_parallel_missing(work, git):
    """item 2: N is written in the plan; a plan without driver.parallel is refused before any run"""
    return par_case(work, git, "plan_parallel_missing", {}, drop=True)


def c_plan_parallel_cores(work, git):
    """item 2 (Part 8 item 4: the measured busy cores of one run, not KiCad's pool): N x one run's busy cores, plus the
    driver's worker processes (one core each), must not pass the cores less 2: 2 x 2 + 1 on 4 cores is refused"""
    return par_case(work, git, "plan_parallel_cores", {"n": 2, "busy_max": 2},
                    machine={"cores": 4, "mem_available_bytes": 64 * 10 ** 9})


def c_plan_parallel_mem(work, git):
    """item 2: N x one run's measured peak memory must not pass 0.7 x the available memory: 4 x 2 GB on 10 GB is
    refused"""
    return par_case(work, git, "plan_parallel_mem", {"n": 4, "peak_run_bytes": 2 * 10 ** 9, "busy_max": 1},
                    machine={"cores": 64, "mem_available_bytes": 10 * 10 ** 9})


def c_plan_parallel_pc26(work, git):
    """item 2, on the PC: N x one run's peak must also stay within the PC's 26 GB (the user's cap): 10 x 3 GB on a
    machine with 100 GB available is refused"""
    return par_case(work, git, "plan_parallel_pc26", {"n": 10, "peak_run_bytes": 3 * 10 ** 9, "busy_max": 1},
                    machine={"cores": 64, "mem_available_bytes": 100 * 10 ** 9})


# Part 8 item 4 (the coordinator 11-17 18:5x): 'KiCad threads per run' read anew: the CPU bound takes one run's busy
# cores as measured on the same platform (5 s windows, by CPU time, the peak rounded up; RUN_RECORDS rule 6's way),
# named by the plan from a BUSY.json the driver wrote; no measurement, N = 1

def c_plan_parallel_busy_missing(work, git):
    """item 4: N 2 with no measured busy cores (busy_cores_per_run, busy_from) is refused before any run"""
    return par_case(work, git, "plan_parallel_busy_missing", {"n": 2},
                    machine={"cores": 64, "mem_available_bytes": 64 * 10 ** 9})


def c_plan_parallel_busy_sha(work, git):
    """item 4: busy_from names the BUSY.json by sha256; a file whose bytes are not that sha256 is refused"""
    return par_case(work, git, "plan_parallel_busy_sha", {"n": 2, "busy_max": 1, "busy_sha_bad": True},
                    machine={"cores": 64, "mem_available_bytes": 64 * 10 ** 9})


def c_plan_parallel_busy_low(work, git):
    """item 4: busy_cores_per_run is the largest peak of the measurement it names, or more: 1 against a measured 3
    is refused"""
    return par_case(work, git, "plan_parallel_busy_low", {"n": 2, "busy_max": 3, "busy": 1},
                    machine={"cores": 64, "mem_available_bytes": 64 * 10 ** 9})


def c_plan_parallel_busy_platform(work, git):
    """item 4: the measurement is of the same platform: a BUSY.json of the other platform is refused"""
    return par_case(work, git, "plan_parallel_busy_platform", {"n": 2, "busy_max": 1,
                                                               "busy_platform": "box" if BUSY_PLAT == "pc" else "pc"},
                    machine={"cores": 64, "mem_available_bytes": 64 * 10 ** 9})


def c_plan_parallel_threads(work, git):
    """item 4: the old key threads_per_run (KiCad's thread pool) is no longer read; a plan naming it is refused"""
    return par_case(work, git, "plan_parallel_threads", {"n": 1, "threads_per_run": 2},
                    machine={"cores": 64, "mem_available_bytes": 64 * 10 ** 9})


def c_real_workers_pc(work, git):
    """item 3, on the PC: the user's rule of two heavy Python processes at most (the driver and one worker): a real
    plan on the PC with driver.workers 2 is refused before any run"""
    c = Case(work, "real_workers_pc", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = real_plan(c)
    p["driver"]["workers"] = 2
    return c, run_driver(c, commit_plan(c, p, git, standin=True), git=git, fixture=False)


def part8_checks(case, exp, msgs, out):
    """Part 8 item 4: busy_peak_min {run key: cores}: the run's RUN.json busy peak is at least that. R119 (the director
    19:2x): eb_kinds {kind: ratio} and eb_computed: GATE.json expected_bytes names each kind's ratio (the lowest of its
    samples; 1 with none), its samples (n_samples; each file with its raw and stored bytes) and the bytes they give"""
    if "eb_kinds" in exp:
        g = (jload(os.path.join(out, "GATE.json")) or {}).get("expected_bytes") or {}
        ks = g.get("kinds") or {}
        have = {k: (v or {}).get("ratio") for k, v in ks.items()}
        if have != exp["eb_kinds"] or g.get("computed_bytes") != exp["eb_computed"]:
            msgs.append("eb_kinds: GATE.json expected_bytes kinds ratios %s, computed_bytes %s; want %s, %s" % (
                have, g.get("computed_bytes"), exp["eb_kinds"], exp["eb_computed"]))
        for k, v in ks.items():
            sm = (v or {}).get("samples") or []
            if v.get("n_samples") != len(sm) or not all(isinstance(s.get("file"), str) and isinstance(
                    s.get("raw_bytes"), int) and isinstance(s.get("stored_bytes"), int) for s in sm):
                msgs.append("eb_kinds %s: samples not listed (file, raw_bytes, stored_bytes; n_samples): %s" % (k, v))
        kp = ks.get(".kicad_pcb") or {}
        if sorted(s.get("raw_bytes") for s in kp.get("samples") or []) != [400, 600]:
            msgs.append("eb_kinds .kicad_pcb: want its two samples (600/100, 400/100), have %s" % kp.get("samples"))
    for key, mn in (exp.get("busy_peak_min") or {}).items():
        d = all_runs(out).get(key, "")
        b = (kjload(d, "RUN.json") or {}).get("busy") or {}
        if not isinstance(b.get("peak_cores"), (int, float)) or b["peak_cores"] < mn or \
                b.get("peak_ceil") != max(1, -int(-b["peak_cores"] // 1)):
            msgs.append("busy_peak_min %s: RUN.json busy %s, want a peak of %s cores or more, rounded up" % (key, b, mn))


def part9_checks(case, exp, msgs, out):
    """Part 9 item 1 (R120): eb_gate {dotted path under GATE.json expected_bytes: value}; eb_log_has [text LOG.txt
    holds]"""
    if "eb_gate" in exp:
        g = (jload(os.path.join(out, "GATE.json")) or {}).get("expected_bytes") or {}
        for path, want in sorted(exp["eb_gate"].items()):
            v = g
            for k in path.split("."):
                v = v.get(k) if isinstance(v, dict) else (v[int(k)] if isinstance(v, list) and k.isdigit()
                                                            and int(k) < len(v) else None)
            if v != want:
                msgs.append("eb_gate %s: GATE.json expected_bytes has %r, want %r" % (path, v, want))
    if exp.get("eb_log_has"):
        lp = os.path.join(out, "LOG.txt")
        txt = open(lp, encoding="utf-8", errors="replace").read() if os.path.exists(lp) else ""
        for s in exp["eb_log_has"]:
            if s not in txt:
                msgs.append("eb_log_has: LOG.txt does not print %r" % s)


def g23(out, msgs):
    """G23 (Part 8 item 4): every kept run's RUN.json has its busy record (window_s 5, peak_cores, peak_ceil = the peak
    rounded up and at least 1, windows >= 1, how); once read, <out>/BUSY.json (format q2-busy/1, this platform)
    lists every kept run with its peak_ceil and gives max_ceil, the largest. R154 (the director 11-19 10:2x, 10:3x;
    the coordinator 10:4x): the driver writes format q2-busy/2, each run's entry keeping its windows too, list (busy
    cores) and walls_s (each window's wall), the same as the run's RUN.json busy record and as many as its windows;
    q2-busy/1 (the format before R154) is read as before"""
    runs = all_runs(out)
    have = {}
    recs = {}
    for key, d in runs.items():
        b = (kjload(d, "RUN.json") or {}).get("busy")
        ok = isinstance(b, dict) and b.get("window_s") == 5 and isinstance(b.get("peak_cores"), (int, float)) \
            and isinstance(b.get("windows"), int) and b["windows"] >= 1 and isinstance(b.get("how"), str) \
            and b.get("peak_ceil") == max(1, -int(-b["peak_cores"] // 1))
        if not ok:
            msgs.append("G23 %s: RUN.json busy %s" % (key, b))
            return
        have[key] = b["peak_ceil"]
        recs[key] = b
    if not os.path.exists(os.path.join(out, "READING.json")):
        return
    B = jload(os.path.join(out, "BUSY.json"))
    if not isinstance(B, dict) or B.get("format") not in ("q2-busy/1", "q2-busy/2") or B.get("platform") != BUSY_PLAT:
        msgs.append("G23: no BUSY.json of format q2-busy/1 or q2-busy/2 for platform %s: %s" % (
            BUSY_PLAT, B if not isinstance(B, dict) else {k: B.get(k) for k in ("format", "platform")}))
        return
    br = {k: (v or {}).get("peak_ceil") for k, v in (B.get("runs") or {}).items()}
    if br != have or B.get("max_ceil") != (max(have.values()) if have else None):
        msgs.append("G23: BUSY.json runs %s max_ceil %s; the runs' records %s" % (
            sorted(br.items())[:3], B.get("max_ceil"), sorted(have.items())[:3]))
    if B.get("format") == "q2-busy/2":
        bad = []
        for key, v in sorted((B.get("runs") or {}).items()):
            r = recs.get(key) or {}
            if not isinstance(v, dict) or not isinstance(v.get("list"), list) or v.get("list") != r.get("list") \
                    or v.get("walls_s") != r.get("walls_s") or len(v["list"]) != v.get("windows"):
                bad.append(key)
        if bad:
            msgs.append("G23: BUSY.json q2-busy/2 runs %s: list / walls_s not the run's RUN.json busy record's, or not "
                        "as many as its windows" % bad[:3])


def c_busy_meter(work, git):
    """item 4: every run's busy cores are measured (back-to-back 5 s windows from its start, by the CPU time of its
    whole process tree, the peak rounded up) and kept in RUN.json busy; BUSY.json at the end lists every run's peak
    and the largest. B1's old_1 starts two child processes that each spin for 7 s: its peak is above 1.2 cores"""
    c = Case(work, "busy_meter", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B1": {"old_1": {"burn": {"procs": 2, "s": 7}}}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_real_parallel_machine(work, git):
    """item 2: driver.fixture_machine is a fixture plan's test value; the real path reads the machine itself"""
    return par_case(work, git, "real_parallel_machine", {}, machine={"cores": 64, "mem_available_bytes": 64 * 10 ** 9},
                    real=True)


def c_real_parallel_pc(work, git):
    """item 2, on the PC: PC_HEAVY_SLOT.txt's rules hold (the coordinator: 'PC 上照旧守 26 GB 和 PC_HEAVY_SLOT 的规矩'),
    and they allow one KiCad process ('KiCad: at most one process'): a real plan on the PC with N 2 is refused before
    any run, whatever the machine's cores and memory allow"""
    return par_case(work, git, "real_parallel_pc", {"n": 2, "busy_max": 1}, real=True)


def c_parallel_n1_any(work, git):
    """item 2 read for N = 1: one board at a time is the driver as it was; the bounds choose N above 1 and do not
    refuse the serial driver (here 5 GB peak on a 4-core machine with 1 GB, no busy measurement: Part 8 item 4): it
    runs, and GATE.json records the figures"""
    return par_case(work, git, "parallel_n1_any", {"n": 1, "peak_run_bytes": 5 * 10 ** 9},
                    machine={"cores": 4, "mem_available_bytes": 10 ** 9})


def c_parallel_spacer(work, git):
    """items 1 and 4: crash_spacer's plan with N = 2. B2's 13th start (old_10) crashes; its replacement waits for a run
    of B1 that starts after old_10 ended and ends before the replacement starts (G21), or, when B1 has nothing left,
    for a spacer run of B1 made then. The boards read as in crash_spacer; whether a spacer was needed depends on what
    B1 was doing, so the spacers are not asserted"""
    c = Case(work, "parallel_spacer", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B2": {"13": {"drc": {"rc": FAULT}}}})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    p = plan_for(c, [segment("sg", True, ins)], ["B1", "B2"])
    p["driver"]["parallel"].update(with_busy(c, {"n": 2, "busy_max": 1}))     # Part 8 item 4: a measurement named
    return c, run_driver(c, commit_plan(c, p, git), git=git)


# ------------------------------------------------------------------------------------------------------------------
# Part 7, the coordinator's second brief (the Part 6 check, results\Q2_P6_CHECK\CHECK.md): 乙 N1, N2, N4, N5, N8, F-15;
# the fixture gaps d12, d25, d28, d30; 丙 N9, N10, N11, N13, N14, N15, N16, N17

def part7_checks(case, exp, msgs, out):
    """the EXPECTED keys of the second brief's cases"""
    if exp.get("router_from_tree"):
        # N1, N2: the user-folder check (python -c) and the 3.7 pre-flight (fakejenv.py) load router code (plat,
        # kicad_step) from the pinned old code tree the driver copied (<out>/code/old/router/py), never from the router
        # folder beside the judge code (<repo>/router/py), which no plan pins
        lp = case.plat_log
        rows = [json.loads(x) for x in open(lp, encoding="utf-8") if x.strip()] if os.path.exists(lp) else []
        tree = os.path.normcase(os.path.join(out, "code", "old", "router", "py")) + os.sep
        loose = os.path.normcase(os.path.join(case.repo, "router")) + os.sep
        user = [r for r in rows if r.get("argv0") == "-c" and r.get("module") == "plat"]
        pre = [r for r in rows if str(r.get("argv0") or "").endswith("fakejenv.py") and r.get("module") == "kicad_step"]
        if not user or not pre:
            msgs.append("router_from_tree: want plat loaded by the user-folder check and kicad_step by the pre-flight, "
                        "have %d and %d rows (of %d)" % (len(user), len(pre), len(rows)))
        for r in user + pre:
            if not os.path.normcase(r.get("file") or "").startswith(tree):
                msgs.append("router_from_tree: %s loaded %s from %s, not from the pinned tree %s" % (
                    r.get("argv0"), r.get("module"), r.get("file"), tree))
        for r in rows:
            if os.path.normcase(r.get("file") or "").startswith(loose):
                msgs.append("router_from_tree: %s loaded the unpinned %s" % (r.get("argv0"), r.get("file")))
                break
    if exp.get("preflight_tmp_in_out"):
        # N13: the pre-flight's own KiCad steps keep their records in its temp folder: under <out>/preflight
        jc = os.path.join(case.state, "jenv_calls.jsonl")
        rows = [json.loads(x) for x in open(jc, encoding="utf-8") if x.strip()] if os.path.exists(jc) else []
        pf = os.path.normcase(os.path.join(out, "preflight")) + os.sep
        if not rows or not all(os.path.normcase(r.get("tmp") or "").startswith(pf) for r in rows):
            msgs.append("preflight_tmp_in_out: the pre-flight's temp folder %s, want one under %s" % (
                [r.get("tmp") for r in rows], pf))
    if "planted_what" in exp:
        # N5: what each planted change moved (READING.json test.selftest.planted[i].planted)
        pl = (((jload(os.path.join(out, "READING.json")) or {}).get("test") or {}).get("selftest") or {}).get("planted")
        have = [(x or {}).get("planted") for x in pl or []]
        for i, w in enumerate(exp["planted_what"]):
            h = have[i] if i < len(have) else None
            if not isinstance(h, dict) or any(h.get(k) != v for k, v in w.items()):
                msgs.append("planted_what[%d]: want %s, have %s (why %s)" % (
                    i, w, h, ((pl or [{}])[i] if i < len(pl or []) else {}).get("why")))
    if "reading_stopped_has" in exp:
        # N8: a stop in the extension keeps the first reading: READING.json is written and says the extension stopped
        R = jload(os.path.join(out, "READING.json")) or {}
        s = str(((R.get("extension") or {}).get("stopped")) or "")
        if exp["reading_stopped_has"] not in s:
            msgs.append("reading_stopped_has: want %r in READING.json extension.stopped, have %r" % (
                exp["reading_stopped_has"], s[:300]))
        if not os.path.exists(os.path.join(out, "STOP.json")):
            msgs.append("reading_stopped_has: no STOP.json")
    if "monitor_samples_min" in exp:
        # N9: the monitor's first sample is taken when the run starts, so every run has one
        for key, d in sorted(all_runs(out).items()):
            n = ((kjload(d, "RUN.json") or {}).get("foreign") or {}).get("samples")
            if not isinstance(n, int) or n < exp["monitor_samples_min"]:
                msgs.append("monitor_samples_min: %s has %s samples" % (key, n))
                break


ROUTER_LOOSE = "router folder beside the judge code, pinned by no plan"


def c_router_pinned(work, git):
    """N1, N2 (乙): the 3.7 pre-flight (box/jenv.py takes router kicad_step from sys.path, else from <judge>/router/py)
    and the user-folder check (harness/kicad_env.py imports router plat from <judge>/router/py) load router code that
    no plan pins. The coordinator: load it from the package's router tree. The case's repo (the judge code) has a router
    folder of its own, pinned by nothing; the code trees have router/py/plat.py and kicad_step.py (fixture stand-ins
    that log the file they are loaded from). Both must come from the old code tree the driver copied and checked
    (<out>/code/old). N13: the pre-flight's temp folder (where box/jenv.py keeps its KiCad steps' records) is under
    <out>/preflight"""
    c = Case(work, "router_pinned", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    pp = commit_plan(c, p, git)
    loose = os.path.join(c.repo, "router", "py")
    os.makedirs(loose)
    for n in ("plat.py", "kicad_step.py"):
        shutil.copy2(os.path.join(TREE, "router", "py", n), os.path.join(loose, n))
    jdump(os.path.join(c.state, "jenv_kstep.json"), {"judge": c.repo})
    c.plat_log = os.path.join(c.dir, "plat_loaded.jsonl")
    return c, run_driver(c, pp, git=git, env_add={"FAKEQ2_PLAT_LOG": c.plat_log})


def jenv_env_case(work, git, name, seg_env=None, arm_env=None):
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    s = segment("sn", False, [c.stored("B1", "brd", "board B1\n")])
    if seg_env:
        s["env"] = seg_env
    p = plan_for(c, [s], ["B1"])
    if arm_env:
        next(a for a in p["arms"] if a["name"] == "new")["env"] = arm_env
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_plan_jenv_env_segment(work, git):
    """N4 (乙; MERGED:232 'every item of JENV.json are the pinned environment's'): a segment's env may not set a
    variable box/jenv.py records as a JENV item (ENV_PREFIXES: KICAD, PCB_KICAD, LC_, LANG, LD_, DISPLAY); the
    pre-flight runs without the segment's switches and would not see it. LANGUAGE is refused before any run"""
    return jenv_env_case(work, git, "plan_jenv_env_segment", seg_env={"LANGUAGE": "de"})


def c_plan_jenv_env_arm(work, git):
    """N4: the same for an arm's env: PCB_KICAD_ROOT (a JENV item on the box, not overwritten by the driver there) is
    refused before any run"""
    return jenv_env_case(work, git, "plan_jenv_env_arm", arm_env={"PCB_KICAD_ROOT": "/opt/kicad-other"})


ZONES_TAIL = ('  (zone (net 0) (net_name "") (layers "F.Cu" "B.Cu") (uuid "z-keepout") (name "keepout")\n'
              '    (keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour not_allowed) '
              '(footprints allowed))\n'
              '    (polygon (pts (xy 5.5 1) (xy 6 1) (xy 6 2))))\n'
              '  (zone (net 0) (net_name "") (layer "F.SilkS") (uuid "z-silk")\n'
              '    (polygon (pts (xy 6.5 1) (xy 7 1) (xy 7 2))))\n'
              '  (zone (net 0) (net_name "") (layer "F.Cu") (uuid "z-copper")\n'
              '    (polygon (pts (xy 7.25 1) (xy 8 1) (xy 8 2))))\n')


def c_selftest_zone_copper(work, git):
    """N5 (乙; MERGED:436 'one copper record moved 1 nm'; F-12): a planted pcb_move_1nm naming zone moves a copper
    zone. The run's board has, in order, a rule area (keepout) zone, a zone on F.SilkS, and a copper zone on F.Cu (5
    of the ten 2.1.3 (a) boards' first zone is a keepout): the change moves the copper zone's first coordinate (7.25),
    not the keepout's (5.5) or the silk zone's (6.5)"""
    c = Case(work, "selftest_zone_copper", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"default": {"board_tail": ZONES_TAIL}})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["planted"] = [dict(PLANT_PCB, segment="sg", record="zone")]
    eb_kept_kinds(p)
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_plan_planted_not_copper(work, git):
    """d30 (the Part 6 check's mutant: F-12 put back in _plant and the plan check): a planted pcb_move_1nm naming a
    record that is not copper (gr_text) is refused before any run (MERGED:436)"""
    c = Case(work, "plan_planted_not_copper", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["planted"] = [dict(PLANT_PCB, segment="sg", record="gr_text")]
    eb_kept_kinds(p)
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_extension_stop_fail(work, git):
    """N8 (乙; MERGED:429 'A FAIL found on any board in any run stands'): B1 reads FAIL in the first reading (every
    new run writes another value), B2 VOID (a single sighting); the extension (B2's) meets the disk gate with the
    fixture plan's 1 byte free and the test stops. The first reading is kept: READING.json is written with B1 FAIL and
    B2 VOID and says the extension stopped; STOP.json records the stop; exit 2"""
    c = Case(work, "extension_stop_fail", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B1": {"new_1": {"value": "B"}, "new_2": {"value": "B"}, "new_3": {"value": "B"}},
                       "sn/B2": {"4": {"value": "B"}}})
    p = plan_for(c, [segment("sn", False, [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")])],
                 ["B1", "B2"])
    p["driver"]["fixture_free_bytes_extension"] = 1
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def mon_case(work, git, name, sampler=None):
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    if sampler:
        jdump(os.path.join(c.state, "sampler.json"), sampler)
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["monitor"]["every_s"] = 30
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_monitor_first_sample(work, git):
    """N9 (丙; RUN_RECORDS rule 6 line 4 'the same sample is taken every 60 s by a monitor started with the job'): the
    monitor's first sample is taken when the run starts, so a run shorter than every_s (here 30 s; the runs take about
    2 s) has a sample during it"""
    return mon_case(work, git, "monitor_first_sample")


def c_monitor_sample_error(work, git):
    """d12 (the Part 6 check's mutant: a monitor that could not sample does not stop the test; N18): the sampler fails
    on its first call, in the first run: the driver stops after that run (rule 6 line 4: no run without its monitor)"""
    return mon_case(work, git, "monitor_sample_error", sampler={"raise_at": 1})


def c_pull_partial_file(work, git):
    """d28 (the Part 6 check's mutant; N19): a file that one kept run of a board has and its other runs do not
    (old_2's extra.txt, in the run dir outside wd and jd) differs between two runs of the board and is pulled (G19)"""
    c = Case(work, "pull_partial_file", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B1": {"old_2": {"extra_file": "extra.txt"}}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_pull_two_segments(work, git):
    """N10 (丙; MERGED:243 'every file that differs between any two runs of a board'; R91): one board in two
    segments; wd/out.json names its segment, so it is the same in every run of a segment and differs between the
    segments: it is pulled (G19 reads a board's runs of all its segments together)"""
    c = Case(work, "pull_two_segments", {"suffix": ""}, {"suffix": "", "note": "new"})
    ins = [c.stored("B1", "brd", "board B1\n")]
    p = plan_for(c, [segment("sa", False, ins), segment("sb", False, ins)], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_tree_not_for_scored(work, git):
    """N14 (丙; link1's box/pack.py): a code tree packed with --not-for-scored-run (PACKAGE.json not_for_scored_run
    true) is no test's code: refused before any run"""
    c = Case(work, "tree_not_for_scored", {"suffix": ""}, {"suffix": "", "note": "new"},
             package={"old": {"not_for_scored_run": True}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_tree_judge_not_commit(work, git):
    """N14: a code tree whose judge part is not its commit's bytes (PACKAGE.json judge_trees_equal_commit false) is
    refused before any run"""
    c = Case(work, "tree_judge_not_commit", {"suffix": ""}, {"suffix": "", "note": "new"},
             package={"new": {"judge_trees_equal_commit": False}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_preflight_user_config(work, git):
    """N13 (丙): the pre-flight (it may start KiCad to measure) writes into the user's own KiCad config; the folders
    are compared right after the pre-flight, so the test stops before any run (JM:246)"""
    c = Case(work, "preflight_user_config", {"suffix": ""}, {"suffix": "", "note": "new"})
    jdump(os.path.join(c.state, "jenv_user_write.json"), {"write": True})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_preflight_pin_arm_bad(work, git):
    """N17 (丙; JUDGE_MERGED 1.8): an arm that reads the pin (1.11's second sign-off arm) names it (arm pin); its
    segment's reference is not the pin. 1.8's pre-flight runs for the arm: the pinned file's sha256 is not the
    manifest's, so the test stops before any run"""
    c = Case(work, "preflight_pin_arm_bad", {"suffix": ""}, {"suffix": "", "note": "new"})
    s = segment("sp", False, [c.stored("B1", "brd", "board B1\n")])
    arms = [{"name": "old", "code": "old", "switches": [], "env": {}},
            {"name": "new", "code": "new", "switches": [], "env": {}},
            {"name": "new_pin", "code": "new", "switches": [], "env": {}, "pin": pin_files(c, False)}]
    p = plan_for(c, [s], ["B1"], arms=arms)
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_restore_guards(work, git, exp, msgs):
    """d25 (the Part 6 check's mutant: q2restore does not check a chunk's bytes against its sha256) and N11 (丙):
    after one small run, (1) a copy of the store with one byte of a chunk changed: `restore` exits 1 and names the
    chunk whose blob holds other bytes; (2) `restore --file` with a path the manifest does not hold exits non-zero;
    (3) `check` on an output folder with a kept run that has no CANON.json exits 1 and names it"""
    c = Case(work, "restore_guards", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    rc, _ = run_driver(c, commit_plan(c, p, git), git=git)
    tool = os.path.join(c.q2, "q2restore.py")
    canon = os.path.join(c.out, "runs", "sn", "B1", "runs", "old_1", "CANON.json")
    C = jload(canon) or {}
    first = sorted((C.get("files") or {}).items())
    # Part 8: the chunk list is a blob; the store's blobs are <sha256>.gz
    cl = chunk_list(os.path.join(c.out, "store"), first[0][1] if first else (C.get("run_units") or {})) or [None]
    ch = cl[0]
    got = {"driver_exit": rc}
    st2 = os.path.join(c.dir, "store_copy")
    os.makedirs(st2)
    for n in os.listdir(os.path.join(c.out, "store")):
        if os.path.isdir(os.path.join(c.out, "store", n)):
            copy_writable(os.path.join(c.out, "store", n), os.path.join(st2, n))       # PACK: the packs folder
            continue
        with open(os.path.join(c.out, "store", n), "rb") as f:
            b = f.read()
        if n == "%s%s" % (ch, GZ):
            b = bytes([b[0] ^ 1]) + b[1:]
        with open(os.path.join(st2, n), "wb") as f:
            f.write(b)
    if ch is not None and not os.path.isfile(os.path.join(st2, ch + GZ)):
        # PACK: the chunk is a member of a pack: its first byte (gzip's magic) changed in the copy's pack
        at = pack_index(st2)[0].get(ch)
        if at is None:
            msgs.append("chunk_bad: chunk %s is neither a .gz blob nor in a pack of the store" % ch)
        else:
            flip_byte(at[0], at[1])

    def tool_run(*args):
        r = subprocess.run([PY, "-I", tool] + list(args), capture_output=True, text=True)
        return r.returncode, (r.stdout + r.stderr).strip()[-800:]
    rc1, o1 = tool_run("restore", "--canon", canon, "--store", st2, "--to", os.path.join(c.dir, "restored_1"))
    got["chunk_bad"] = [rc1, o1]
    if rc1 != 1 or "holds other bytes" not in o1:
        msgs.append("chunk_bad: want exit 1 naming the chunk whose blob holds other bytes, have %s: %s" % (rc1, o1))
    rc2, o2 = tool_run("restore", "--canon", canon, "--store", os.path.join(c.out, "store"), "--to",
                       os.path.join(c.dir, "restored_2"), "--file", "wd/no_such.json")
    got["file_missing"] = [rc2, o2]
    if rc2 != 1:
        # Part 10 C4 (R114: exit 1): exactly 1, not any non-zero exit (a parser error is 2)
        msgs.append("file_missing: want exit 1 for a --file the manifest does not hold (R114), have %s: %s" % (rc2, o2))
    fake = os.path.join(c.dir, "out_no_canon")
    os.makedirs(os.path.join(fake, "runs", "sn", "B1", "runs", "old_1"))
    os.makedirs(os.path.join(fake, "store"))
    jdump(os.path.join(fake, "runs", "sn", "B1", "runs", "old_1", "KEEP.json"), {"job": "fixture", "files": []})
    rc3, o3 = tool_run("check", "--out", fake)
    got["no_canon"] = [rc3, o3]
    if rc3 != 1 or "old_1" not in o3:
        msgs.append("no_canon: want exit 1 naming the kept run without CANON.json, have %s: %s" % (rc3, o3))
    return got


CASES = {f.__name__[2:]: f for f in (c_plan_parallel_busy_missing, c_plan_parallel_busy_sha, c_plan_parallel_busy_low,
                                      c_plan_parallel_busy_platform, c_plan_parallel_threads, c_busy_meter,
                                      c_real_workers_pc,
                                      # Part 8 R119 (the director 19:2x): each kind's lowest measured ratio
                                      c_eb_ratio_median, c_eb_ratio_bytes_low, c_eb_ratio_stated_high,
                                      c_eb_sample_wrong, c_eb_kinds_missing, c_eb_ratio_stated_lowest,
                                      # Part 9 item 1 (RULES_GAPS 11-17 20:41; R120): bytes on disk, in flight, inodes
                                      c_eb_alloc_round, c_eb_alloc_bytes_low, c_eb_inflight, c_eb_inodes,
                                      c_eb_unit_low, c_eb_raw_by_kind_old, c_eb_inflight_missing, c_real_fixture_fs,
                                      # Parts 8-10 check E1: what the driver keeps raw outside the store
                                      c_eb_frozen_low, c_eb_frozen_from_missing, c_eb_frozen_kind_sampled,
                                      c_eb_selftest_kind_missing, c_eb_kept_counted,
                                      c_router_pinned, c_plan_jenv_env_segment, c_plan_jenv_env_arm,
                                      c_selftest_zone_copper, c_plan_planted_not_copper,
                                      c_extension_stop_fail, c_monitor_first_sample, c_monitor_sample_error,
                                      c_pull_partial_file, c_pull_two_segments, c_tree_not_for_scored,
                                      c_tree_judge_not_commit, c_preflight_user_config,
                                      c_preflight_pin_arm_bad, c_plan_parallel_missing, c_plan_parallel_cores, c_plan_parallel_mem,
                                      c_plan_parallel_pc26, c_real_parallel_machine, c_real_parallel_pc, c_parallel_n1_any,
                                      c_parallel_spacer, c_segment_env, c_segment_env_spacer, c_plan_segment_env_pinned, c_kcfg_env_other,
                                      c_user_cache_written, c_user_docs_written, c_preflight_jenv_differ,
                                      c_preflight_jenv_paths, c_preflight_pin_bad, c_preflight_pin_ok,
                                      c_plan_pin_no_manifest, c_real_preflight_argv, c_monitor_foreign,
                                      c_quiet_sampler_wait, c_monitor_missing, c_real_monitor_cadence,c_spacer_crash, c_void_extended, c_expected_bytes_stop, c_expected_bytes_missing,
                                      c_expected_bytes_runs_low, c_expected_bytes_runs_base, c_expected_bytes_runs_416,
                                      c_expected_bytes_spacers_missing, c_extension_no_space, c_extension_space_bad,
                                      c_canon_restore, c_staged_rewritten_stop, c_staged_rewritten_named,
                                      c_staged_rewritten_outside, c_hunk_traced, c_hunk_child, c_hunk_bad_file,
                                      c_selftest_pass, c_selftest_kicad, c_selftest_missed, c_selftest_kind_missing,
                                      c_jenv_ids, c_jenv_missing, c_jenv_id_wrong, c_template_id_wrong,
                                      c_jenv_template_other, c_jenv_lang_other, c_jenv_cli_other,
                                      c_lang_label_mismatch, c_pass_order, c_nokicad_to_50, c_extra_settle, c_crash_spacer, c_start_cap,
                                      c_single_board_chain, c_driver_kill, c_kill_two_boards, c_own_timeout, c_quiet_wait, c_quiet_stop,
                                      c_frozen_bad_sha, c_frozen_changed, c_fallback_stop, c_gate_untracked,
                                      c_gate_modified, c_gate_wrong_sha, c_gate_no_git, c_trees_extra_file,
                                      c_trees_wrong_hash, c_fixture_needs_flag, c_lang_config, c_user_config_written,
                                      c_config_no_template, c_config_no_cache, c_config_template_sha, c_lang_missing,
                                      c_driver_record, c_driver_dirty, c_system_sample_missing, c_tree_late,
                                      c_tree_stuck, c_unexpected_error, c_quiet_pids_base, c_kill_no_end, c_real_path,
                                      c_real_quiet_argv, c_seg_setup_rc, c_seg_q2seg_no_setup_rc, c_tree_link,
                                      c_lang_default, c_lang_unnamed, c_disk_stop, c_disk_floor_real, c_max_starts,
                                      c_tree_not_commit, c_tree_no_package, c_tree_commit_wrong, c_tree_judge_dirty,
                                      c_tree_judge_ok)}


# ------------------------------------------------------------------------------------------------------------------
# reading a driver's output

def events(out, ev):
    p = os.path.join(out, "SCHEDULE.jsonl")
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return [e for e in (json.loads(x) for x in f if x.strip()) if e.get("ev") == ev]


def start_str(e):
    if e.get("traced"):
        return "%s %s traced %d" % (e["seg"], e["board"], e["k"])      # Part 4 V14: 2.1.4's traced run of a hunk
    return "%s %s %s" % (e["seg"], e["board"], "spacer" if e.get("spacer") else "%s %d" % (e["arm"], e["k"]))


def all_runs(out):
    """{"seg/board/name": run dir} for every kept run (spacers as seg/board/spacer_n)"""
    res = {}
    base = os.path.join(out, "runs")
    if not os.path.isdir(base):
        return res
    for seg in sorted(os.listdir(base)):
        for b in sorted(os.listdir(os.path.join(base, seg))):
            for sub in ("runs", "spacers"):
                d = os.path.join(base, seg, b, sub)
                if os.path.isdir(d):
                    for n in sorted(os.listdir(d)):
                        res["%s/%s/%s" % (seg, b, n)] = os.path.join(d, n)
    return res


def calls_of(rdir):
    b = kread(rdir, "kicad_calls.jsonl")
    out, by = [], {}
    if b is None:
        return None
    if True:
        for ln in b.decode("utf-8").splitlines():
            if not ln.strip():
                continue
            e = json.loads(ln)
            if e["ev"] == "start":
                c = [e["prog"], None]
                out.append(c)
                by[e["id"]] = c
            elif e["ev"] == "end":
                by[e["id"]][1] = e["rc"]
    return out


def generic(case, exp, msgs, plan, psha):
    out = case.out
    runs = all_runs(out)
    if not runs:
        return
    commits = {"old": OLD_C, "new": NEW_C}
    codes = {a["name"]: a["code"] for a in plan["arms"]}
    arm_env = {a["name"]: a.get("env") or {} for a in plan["arms"]}
    env0 = {}
    canon_seen = []
    for key, rdir in runs.items():
        seg, b, name = key.split("/")
        info = kjload(rdir, "RUN.json") or {}
        spacer = name.startswith("spacer_")
        want_path = os.path.join(out, "runs", seg, b, "w")
        if os.path.normcase(str(info.get("run_path"))) != os.path.normcase(want_path):            # G1
            msgs.append("G1 %s: run_path %s, want %s" % (key, info.get("run_path"), want_path))
        arm = "old" if spacer else info.get("arm")
        code_rec = info.get("code") or {}
        tsrc = case.trees[codes.get(arm, "old")]
        if code_rec.get("commit") != info.get("commit") or code_rec.get("package_sha256") != sha_f(os.path.join(tsrc, "PACKAGE.json")):
            msgs.append("G15 %s: RUN.json code %s, commit %s: not its tree's PACKAGE.json (P2 check P3)" % (
                key, code_rec, info.get("commit")))
        if info.get("plan_sha256") != psha or info.get("platform") != plan["platform"] or \
                info.get("commit") != commits[codes.get(arm, "old")]:
            msgs.append("G1 %s: not bound (plan %s, platform %s, commit %s)" % (key, info.get("plan_sha256"),
                                                                              info.get("platform"), info.get("commit")))
        tr = info.get("tree") or {}
        if not exp.get("stop_has") and key not in (exp.get("tree_left") or []) and tr.get("ended") is not True:   # G14
            msgs.append("G14 %s: RUN.json tree %s, want ended true" % (key, tr))
        sy = info.get("system") or {}
        if exp.get("system_none"):
            # Line 53, the box's real path: its plan names no System sample (validate_driver), so RUN.json states none
            if info.get("system") is not None:                                                    # G13
                msgs.append("G13 %s: RUN.json system %s, want null (the plan names no System sample)" % (key, sy))
        elif not exp.get("stop_has") and (sy.get("system_cores") != 0.25 or sy.get("busy_cores") != 2.0):   # G13
            msgs.append("G13 %s: RUN.json system %s, want system_cores 0.25 and busy_cores 2.0 (fakequiet --sample)"
                        % (key, sy))
        if not spacer:                                                                             # G2
            g2(out, key, rdir, msgs, canon_seen, plan)
        ra = kjload(rdir, "RUNARGS.json") or {}
        env = dict(ra.get("env") or {})
        for k in arm_env.get(arm, {}) if not spacer else {}:
            env.pop(k, None)
        e0 = env0.setdefault((seg, b), env)          # one board's runs share its one run path, so their env too
        if env != e0:                                                                              # G6
            d = sorted(k for k in set(env) | set(e0) if env.get(k) != e0.get(k))
            msgs.append("G6 %s: env differs from the board's first run in %s" % (key, d))
        cl = calls_of(rdir)
        if cl is not None and info.get("driver_killed") is not True and key not in (exp.get("no_end_ok") or []) \
                and any(x[1] is None for x in cl) and not exp.get("stop_has"):
            msgs.append("G8 %s: a recorder start has no end: %s" % (key, cl))                     # G8
        if "timed_out" in info:                     # re-check Y7: the driver writes no timed_out field
            msgs.append("G8 %s: RUN.json has timed_out %r; the driver's kill is driver_killed" % (key, info["timed_out"]))
        if not exp.get("frozen_changed"):
            for fz in info.get("frozen") or []:                                                    # G9
                if not (fz.get("before") == fz.get("source") == fz.get("after")):
                    msgs.append("G9 %s: frozen input %s changed" % (key, fz.get("path")))
        dirs = info.get("dirs") or {}
        for side, allowed in (("wd", WD_FILES), ("jd", JD_FILES)):                                 # G10
            allowed = set(allowed) | set((exp.get("%s_extra" % side) or []))    # a staged input the case puts there
            have = klist(rdir, str(dirs.get(side, side)))           # Part 8: the files there and those KEEP.json lists
            if have - allowed:
                msgs.append("G10 %s: %s holds %s" % (key, side, sorted(have - allowed)))
    # G2 (Part 4 V11, ruling (a); Part 6): a chunk stored once serves every run that has it
    if len(set(k for k, _ in canon_seen)) >= 2 and len(set(s for _, s in canon_seen)) >= len(canon_seen):
        msgs.append("G2: %d chunk references and as many blobs: no chunk is stored once for two runs" % len(canon_seen))
    if not exp.get("stop_has"):
        g18(case, out, msgs)
        g23(out, msgs)                      # Part 8 item 4
        g24(out, plan, msgs)                # PACK
    if os.path.exists(os.path.join(out, "READING.json")):
        g19(out, msgs)
    # G3: a replacement starts only after a run of another board has started after the run it replaces
    st = events(out, "start")
    reading = jload(os.path.join(out, "READING.json")) or {}
    status = {}
    for bid, bo in (reading.get("boards") or {}).items():
        for sg, so in (bo.get("segments") or {}).items():
            for rn, r in (so.get("runs") or {}).items():
                status[(sg, bid, rn)] = r["status"]
    nboards = {}
    for e in st:
        nboards.setdefault(e["seg"], set()).add(e["board"])
    for i, e in enumerate(st):
        if e.get("spacer") or e.get("traced"):
            continue
        s = status.get((e["seg"], e["board"], "%s_%d" % (e["arm"], e["k"])))
        if s not in ("crash_touched", "not_counted", "driver_killed") or len(nboards[e["seg"]]) < 2:
            continue
        for j in range(i + 1, len(st)):
            f = st[j]
            if f["seg"] != e["seg"]:
                continue
            if f["board"] != e["board"]:
                break
            if not f.get("spacer") and not f.get("traced") and f["arm"] == e["arm"]:
                msgs.append("G3 %s: replaced by %s with no run of another board in between" % (start_str(e), start_str(f)))
                break
    # G21, G22 (Part 7): SCHEDULE.jsonl's start and end lines in their order
    sp_ = os.path.join(out, "SCHEDULE.jsonl")
    evs = [json.loads(x) for x in open(sp_, encoding="utf-8") if x.strip()] if os.path.exists(sp_) else []
    s_at = {e["start"]: i for i, e in enumerate(evs) if e.get("ev") == "start"}
    e_at = {e["start"]: i for i, e in enumerate(evs) if e.get("ev") == "end"}
    s_ev = {e["start"]: e for e in evs if e.get("ev") == "start"}
    for e in st:
        # G21: a run that was not clean and its replacement (the board's next start, of the same arm) have between
        # them a run of another board that started after the first ended and ended before the replacement started
        if e.get("spacer") or e.get("traced") or len(nboards[e["seg"]]) < 2:
            continue
        s = status.get((e["seg"], e["board"], "%s_%d" % (e["arm"], e["k"])))
        if s not in ("crash_touched", "not_counted", "driver_killed") or e["start"] not in e_at:
            continue
        nxt = [f for f in st if f["seg"] == e["seg"] and f["board"] == e["board"] and s_at[f["start"]] > s_at[e["start"]]
               and not f.get("traced")]
        if not nxt or nxt[0].get("spacer") or nxt[0]["arm"] != e["arm"]:
            continue
        rep = nxt[0]
        ok = any(x["seg"] == e["seg"] and x["board"] != e["board"] and s_at[n] > e_at[e["start"]]
                 and n in e_at and e_at[n] < s_at[rep["start"]] for n, x in s_ev.items())
        if not ok:
            msgs.append("G21 %s: replaced by %s with no run of another board that started after it ended and ended "
                        "before the replacement started (2.5.3)" % (start_str(e), start_str(rep)))
    busy = {}
    for i, e in enumerate(evs):
        # G22: one board's runs never overlap on its one run path (2.0.4)
        if e.get("ev") not in ("start", "end"):
            continue
        key = (e["seg"], e["board"])
        if e["ev"] == "start":
            if busy.get(key) is not None:
                msgs.append("G22 %s %s: start %s while start %s of the same board had not ended (2.0.4)" % (
                    e["seg"], e["board"], e["start"], busy[key]))
                break
            busy[key] = e["start"]
        elif busy.get(key) == e["start"]:
            busy[key] = None
    # G4: at most 3 x need started
    for bid, bo in (reading.get("boards") or {}).items():
        for sg, so in (bo.get("segments") or {}).items():
            for ln, L in (so.get("lines") or {}).items():
                for a, cnt in L["counts"].items():
                    if cnt["started"] > cnt["cap"]:
                        msgs.append("G4 %s %s %s: started %d over cap %d" % (bid, sg, a, cnt["started"], cnt["cap"]))
    # G5: no fake KiCad left running
    pf = os.path.join(case.state, "pids.txt")
    if os.path.exists(pf):
        left = []
        deadline = time.time() + 5
        rows = pid_rows(pf)
        while True:
            left = [x for x, tk in rows if alive(x, tk)]
            if not left or time.time() > deadline:
                break
            time.sleep(0.2)
        if left:
            msgs.append("G5: fake KiCad processes still running: %s" % left)
    # G7
    fb = os.path.join(out, "rec", "fallback_calls.jsonl")
    if os.path.exists(fb) and os.path.getsize(fb) and "fallback" not in (exp.get("stop_has") or ""):
        msgs.append("G7: the recorder wrote to its fallback log")
    # G11 (LANG_CFG_CHECK, coordinator 17:43): every KiCad process ran with the plan's language and the run's own
    # private config, a fresh copy of the pinned template, never the user's
    kf = os.path.join(case.state, "kenv.jsonl")
    lang = plan["driver"].get("kicad_lang")
    if os.path.exists(kf):
        root = os.path.normcase(os.path.join(out, "runs")) + os.sep
        # P2 check P2: the config dir KiCad uses is <run>/kicad/config/kicad (the copy's kicad folder), the cache dir
        # <run>/kicad/cache/kicad, empty when KiCad starts (the fake writes none), PCBR_KICAD_JOBDIR <run>/kicad
        tail = os.path.normcase(os.path.join("w", "kicad", "config", "kicad"))
        tail_cache = os.path.normcase(os.path.join("w", "kicad", "cache", "kicad"))
        tail_job = os.path.normcase(os.path.join("w", "kicad"))
        want = {}
        kbase = os.path.join(KCFG, "kicad")
        for r, _, fs in os.walk(kbase):
            for n in fs:
                want[os.path.relpath(os.path.join(r, n), kbase).replace(os.sep, "/")] = sha_f(os.path.join(r, n))
        with open(kf, encoding="utf-8") as f:
            rows = [json.loads(x) for x in f if x.strip()]
        for i, row in enumerate(rows):
            e = row.get("env") or {}
            bad = []
            if e.get("PCB_KICAD_LANG") != lang:
                bad.append("PCB_KICAD_LANG %r" % e.get("PCB_KICAD_LANG"))
            if os.name != "nt" and not (e.get("LANG") == e.get("LC_ALL") == lang):
                bad.append("LANG %r LC_ALL %r" % (e.get("LANG"), e.get("LC_ALL")))
            cfg = os.path.normcase(os.path.normpath(row.get("config_dir") or ""))
            if not (cfg.startswith(root) and cfg.endswith(tail)):
                bad.append("config dir %r is not the run's own copy" % row.get("config_dir"))
            if row.get("files") != want:
                bad.append("its config dir held %s, not the template's files" % sorted(row.get("files") or {}))
            cch = os.path.normcase(os.path.normpath(row.get("cache_dir") or ""))
            if not (cch.startswith(root) and cch.endswith(tail_cache)):
                bad.append("cache dir %r is not the run's own" % row.get("cache_dir"))
            if row.get("cache_files"):
                bad.append("the cache held %s when KiCad started" % sorted(row["cache_files"]))
            jd = os.path.normcase(os.path.normpath(e.get("PCBR_KICAD_JOBDIR") or ""))
            if not (jd.startswith(root) and jd.endswith(tail_job)):
                bad.append("PCBR_KICAD_JOBDIR %r is not the run's own kicad folder" % e.get("PCBR_KICAD_JOBDIR"))
            # Part 6 F-05 (JM:246 "On every platform ... KICAD_CONFIG_HOME and KICAD_CACHE_HOME set to a private copy";
            # box/kcfg.py env_for from 36f14e6): both keys set and naming the run's copy and cache, on every platform
            for k_, tl in (("KICAD_CONFIG_HOME", tail), ("KICAD_CACHE_HOME", tail_cache)):
                v = os.path.normcase(os.path.normpath(e.get(k_) or ""))
                if not (e.get(k_) and v.startswith(root) and v.endswith(tl)):
                    bad.append("%s %r is not the run's own" % (k_, e.get(k_)))
            if bad:
                msgs.append("G11 KiCad process %d (%s, pid %s): %s" % (i + 1, row.get("prog"), row.get("pid"), "; ".join(bad)))
                break
    if "kenv_rows" in exp:
        n = sum(1 for _ in open(kf, encoding="utf-8")) if os.path.exists(kf) else 0
        if n != exp["kenv_rows"]:
            msgs.append("kenv_rows: want %d KiCad processes logged, have %d" % (exp["kenv_rows"], n))
    # G12: the user's own KiCad folders are unchanged (the director, 11-16: no KiCad process on the PC uses or writes
    # them; Part 6 F-06: every folder of harness/kicad_env.py user_config_dirs), but in a case that writes one on purpose
    now = user_listing(case.user_dirs)
    changed = sorted(d for d in case.user_dirs if now.get(d) != case.user_files.get(d))
    if changed and not exp.get("user_config_written"):
        msgs.append("G12: the user's KiCad folder stand-ins changed: %s" % changed)
    # G20 (Part 6 F-08; RUN_RECORDS.md rule 6 line 4): every run's monitor record and its foreign_load mark
    if not exp.get("stop_has"):
        for key, rdir in runs.items():
            info = kjload(rdir, "RUN.json") or {}
            fo = info.get("foreign")
            if not isinstance(fo, dict) or not all(k in fo for k in ("every_s", "window_s", "sampler", "samples", "broken")) \
                    or not isinstance(info.get("foreign_load"), bool) or info["foreign_load"] != (fo.get("broken", 0) > 0):
                msgs.append("G20 %s: RUN.json foreign %s, foreign_load %r: no monitor record (rule 6 line 4)" % (
                    key, None if fo is None else {k: fo.get(k) for k in ("every_s", "samples", "broken")},
                    info.get("foreign_load")))
                break


def form_entries(form):
    """a canonical form's records: every entry of its units and members, each as the JSON text 'key:value' that
    q2cmp.form_bytes writes for it"""
    enc = lambda v: json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)   # noqa: E731
    return [(enc(k) + ":" + enc(v)).encode("utf-8") for sec in ("units", "members")
            for k, v in sorted((form.get(sec) or {}).items())]


def g2(out, key, rdir, msgs, seen, plan):
    """G2 (2.0.5; Part 4 V11, ruling (a); Part 6, the coordinator 11-17 after the R85 recount): a run's CANON.json is its
    manifest (format q2-canon/3): per compared file, and for the run-level units ("@run"), the form's sha256 and size
    and its ordered chunk list. Each chunk is a read-only blob <out>/store/<sha256>; every unit and every member of the
    form is a chunk of its own (with the comma before it when it is not its section's first); the chunks joined in list
    order are, byte for byte, the form q2cmp.canon_forms and q2cmp.form_bytes give written whole from the run dir"""
    C = kjload(rdir, "CANON.json")
    if not isinstance(C, dict) or C.get("format") != "q2-canon/4" or not isinstance(C.get("files"), dict) \
            or not isinstance(C.get("run_units"), dict):
        msgs.append("G2 %s: CANON.json is not a per-record manifest (format q2-canon/4, files, run_units): %s" % (
            key, sorted(C) if isinstance(C, dict) else C))
        return
    if not os.path.isfile(os.path.join(rdir, "CANON.json")):
        msgs.append("G2 %s: CANON.json is not in the kept run dir (Part 8: a kept run keeps its manifests)" % key)
    store = os.path.join(out, "store")
    F = q2cmp.canon_forms(plan, rdir, key.split("/")[0])
    forms = dict(F["files"])
    forms["@run"] = F["run_units"]
    rows = [(f, e) for f, e in sorted(C["files"].items())] + [("@run", C["run_units"])]
    if sorted(f for f, _ in rows) != sorted(forms):
        msgs.append("G2 %s: CANON.json names %s, the run's compared files and @run are %s" % (
            key, sorted(f for f, _ in rows), sorted(forms)))
    for f, e in rows:
        # Part 8 item 2: the chunk list is a blob of its own (chunk_list {sha256, n}); "chunks" inline is gone
        ch = chunk_list(store, e)
        if not ch or "chunks" in e:
            msgs.append("G2 %s %s: no chunk list blob (chunk_list %s; inline chunks %s)" % (
                key, f, e.get("chunk_list"), "chunks" in e))
            continue
        seen.append((key, "list:" + e["chunk_list"]["sha256"]))
        parts, bad = [], None
        for h in ch:
            # Part 8 item 1: every chunk a read-only gzip blob <out>/store/<sha256>.gz of the bytes its name gives;
            # PACK: or a member of a read-only pack, its read-only index naming it (G24 reads the packs whole)
            b = os.path.join(store, str(h) + GZ)
            at = None if os.path.isfile(b) else pack_index(store)[0].get(h)
            if not os.path.isfile(b) and at is None:
                bad = "chunk %s is neither in the store as %s%s nor in a pack" % (h, h, GZ)
                break
            if at is None and writable(b):
                bad = "chunk %s is not read-only" % h
                break
            if at is not None and writable(at[0]):
                bad = "chunk %s: its pack %s is not read-only" % (h, os.path.basename(at[0]))
                break
            data = blob_bytes(store, h) if at is None else pack_member(h, at)
            if data is None:
                bad = "the blob %s%s is not the gzip of bytes whose sha256 is its name" % (h, GZ) if at is None else \
                    "the member of chunk %s in %s is not one gzip member of bytes whose sha256 is its name" % (
                        h, os.path.basename(at[0]))
                break
            parts.append(data)
            seen.append((key, h))
        if bad:
            msgs.append("G2 %s %s: %s" % (key, f, bad))
            continue
        j = b"".join(parts)
        if sha_b(j) != e.get("sha256") or len(j) != e.get("size"):
            msgs.append("G2 %s %s: the chunks joined are %s, %d bytes; the manifest says %s, %s bytes" % (
                key, f, sha_b(j), len(j), e.get("sha256"), e.get("size")))
        if f not in forms:
            continue
        w = q2cmp.form_bytes(forms[f])
        if j != w:
            msgs.append("G2 %s %s: the chunks joined (%d bytes) are not the form written whole (%d bytes)" % (
                key, f, len(j), len(w)))
        have = set(parts)
        lost = [r for r in form_entries(forms[f]) if r not in have and b"," + r not in have]
        if lost:
            msgs.append("G2 %s %s: %d of the form's records are not a chunk of their own, e.g. %r" % (
                key, f, len(lost), lost[0][:120]))


def canon_paths(out):
    """every kept run dir that holds a CANON.json (runs/<seg>/<board>/runs/<name>), relative to out"""
    res = []
    for key, d in all_runs(out).items():
        if os.path.isfile(os.path.join(d, "CANON.json")):
            res.append(d)
    return res


def g18(case, out, msgs):
    """G18 (Part 6, the coordinator's item 2): the checker's restore tool, the case's committed q2restore.py, checks
    every run's CANON.json against <out>/store: exit 0, its report (the last stdout line, JSON) names as many forms as
    the manifests do, every one whole"""
    dirs = canon_paths(out)
    if not dirs:
        return
    tool = os.path.join(case.q2, "q2restore.py")
    if not os.path.isfile(tool):
        msgs.append("G18: no q2restore.py among the driver's committed files")
        return
    n = 0
    for d in dirs:
        C = kjload(d, "CANON.json") or {}
        n += len(C.get("files") or {}) + (1 if C.get("run_units") else 0)
    p = subprocess.run([PY, "-I", tool, "check", "--out", out], capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    last = (p.stdout.strip().splitlines() or [""])[-1]
    try:
        rep = json.loads(last)
    except ValueError:
        rep = {}
    if p.returncode != 0 or rep.get("forms") != n or rep.get("whole") != n:
        msgs.append("G18: q2restore.py check exit %s, report %s; the manifests name %d forms (%s)" % (
            p.returncode, last[:300], n, p.stderr[-300:]))


def g19(out, msgs):
    """G19 (final 2.0.5 'Pulled means the manifests, the canonical forms and every file that differs between any two
    runs of a board'; Part 6, the coordinator's item 3): <out>/PULL.json; the driver's records (PLAN, GATE, READING,
    and PREFLIGHT, USER_KICAD_START, FOREIGN.log, QUIET_LAST when written) are in it"""
    P = jload(os.path.join(out, "PULL.json"))
    if not isinstance(P, dict) or not isinstance(P.get("paths"), list):
        msgs.append("G19: no PULL.json with a list of paths")
        return
    paths = set(P["paths"])
    want, store_want = {"PLAN.json", "GATE.json", "READING.json"}, set()
    # Part 6 (F-06 to F-08): the driver's records written since R91 are records like GATE.json, pulled when there
    want |= set(n for n in ("PREFLIGHT.json", "USER_KICAD_START.json", "FOREIGN.log", "QUIET_LAST.json",
                            "DECISION.json")          # Part 7 item 6
                if os.path.isfile(os.path.join(out, n)))
    base = os.path.join(out, "runs")
    # Part 7 (P6 check N10; MERGED:243 "every file that differs between any two runs of a board"): a board's runs in
    # all its segments, read together
    byb = {}
    for seg in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        for b in sorted(os.listdir(os.path.join(base, seg))):
            bdir = os.path.join(base, seg, b)
            byb.setdefault(b, []).extend(
                os.path.join(bdir, sub, n) for sub in ("runs", "spacers", "traced")
                if os.path.isdir(os.path.join(bdir, sub)) for n in sorted(os.listdir(os.path.join(bdir, sub))))
    for b, rds in sorted(byb.items()):
        if True:
            shas, present = {}, {}
            for d in rds:
                rel = os.path.relpath(d, out).replace(os.sep, "/")
                for n in ("CANON.json", "KEEP.json"):
                    if os.path.isfile(os.path.join(d, n)):
                        want.add(rel + "/" + n)
                C = kjload(d, "CANON.json") or {}
                st_ = os.path.join(out, "store")
                for e in list((C.get("files") or {}).values()) + [C.get("run_units") or {}]:
                    # Part 8 items 1, 2: each chunk list's blob and the chunks it names, each <sha256>.gz; PACK: or
                    # the pack holding it and its index
                    if isinstance(e.get("chunk_list"), dict):
                        store_want |= store_rel("store", st_, str(e["chunk_list"].get("sha256")))
                    for h in chunk_list(st_, e) or []:
                        store_want |= store_rel("store", st_, h)
                for fr in (kjload(d, "KEEP.json") or {}).get("files") or []:
                    shas.setdefault(fr["path"], set()).add(fr["sha256"])
                    present[fr["path"]] = present.get(fr["path"], 0) + 1
            for pth, s in shas.items():
                if len(s) > 1 or present[pth] < len(rds):
                    store_want.update("store/" + x + GZ for x in s)
    want |= store_want
    missing = sorted(want - paths)
    extra = sorted(p for p in paths if p.startswith("store/") and p not in store_want)
    gone = sorted(p for p in paths if not os.path.exists(os.path.join(out, *p.split("/"))))
    if missing or extra or gone:
        msgs.append("G19: PULL.json misses %d paths (%s), lists %d store blobs beyond the chunks and the differing files "
                    "(%s), %d paths that do not exist (%s)" % (len(missing), missing[:3], len(extra), extra[:3],
                                                                len(gone), gone[:3]))


def g24(out, plan, msgs):
    """G24 (PACK, the coordinator 11-18 01:1x: a run's new chunks in pack files with an index mapping each sha256 to
    (pack, offset, length); every read verifies the sha256; lossless). With the pack on (driver.store_pack absent or
    true): <out>/store/packs holds index.sqlite and <id>.pack files only, each pack read-only; the index is format
    q2-pack/1 and names every pack there, each pack's bytes having sha256 <id> and length bytes; a pack's rows, by
    offset, lie one after another from 0 to its end, n of them, each member one whole gzip member whose bytes have the
    row's sha256 and size; each sha256 is one row (in one pack); every chunk and chunk list a CANON.json names is in a
    pack, or is a <sha256>.gz blob that a KEEP.json names (a kept file with the same bytes). With the pack off (a
    fixture plan's false): no packs folder, every chunk and chunk list a <sha256>.gz blob"""
    import sqlite3
    import zlib
    store = os.path.join(out, "store")
    on = ((plan or {}).get("driver") or {}).get("store_pack", True) is not False
    named = set()
    for d in canon_paths(out):
        C = kjload(d, "CANON.json") or {}
        for e in list((C.get("files") or {}).values()) + [C.get("run_units") or {}]:
            if isinstance(e, dict) and isinstance(e.get("chunk_list"), dict):
                named.add(str(e["chunk_list"].get("sha256")))
                named.update(chunk_list(store, e) or [])
    if not named:
        return
    pd = os.path.join(store, PACKS)
    if not on:
        if os.path.isdir(pd) and os.listdir(pd):
            msgs.append("G24: the pack is off (driver.store_pack false), yet %s holds %s" % (pd, sorted(os.listdir(pd))[:3]))
        gz = [h for h in sorted(named) if not os.path.isfile(os.path.join(store, h + GZ))]
        if gz:
            msgs.append("G24: the pack is off, yet %d chunks or lists are not <sha256>.gz blobs, e.g. %s" % (len(gz), gz[0]))
        return
    if not os.path.isfile(os.path.join(pd, PACK_DB)):
        msgs.append("G24: the pack is on and %d chunks and lists are named, yet there is no %s" % (
            len(named), os.path.join(pd, PACK_DB)))
        return
    ents = sorted(os.listdir(pd))
    odd = [n for n in ents if n != PACK_DB and not re.fullmatch(r"[0-9a-f]{64}\.pack", n)]
    if odd:
        msgs.append("G24: %s holds entries that are neither %s nor <id>.pack: %s" % (pd, PACK_DB, odd[:4]))
    files = set(n[:64] for n in ents if n.endswith(".pack") and n not in odd)
    try:
        fmt = pack_sql(store, "SELECT v FROM meta WHERE k = 'format'")
        packs = pack_sql(store, "SELECT no, id, bytes, n FROM packs ORDER BY no")
        rows = pack_sql(store, "SELECT pack, off, len, size, sha FROM blobs ORDER BY pack, off")
        dup = pack_sql(store, "SELECT count(*) - count(DISTINCT sha) FROM blobs")
    except sqlite3.Error as e:
        msgs.append("G24: the pack index does not read: %s" % e)
        return
    if fmt != [(PACK_FMT,)]:
        msgs.append("G24: the pack index is format %r, not %s" % (fmt, PACK_FMT))
    if dup != [(0,)]:
        msgs.append("G24: %s sha256s are in the index twice (each blob is stored once)" % dup)
    byno = {}
    for no, off, ln, size, sha in rows:
        byno.setdefault(no, []).append((off, ln, size, sha.hex() if isinstance(sha, bytes) else repr(sha)))
    owner = {}
    for no, pid, pbytes, pn in packs:
        pp = os.path.join(pd, "%s.pack" % pid)
        if pid not in files or not os.path.isfile(pp):
            msgs.append("G24: the index names the pack %s, which is not in %s" % (pid, pd))
            continue
        if writable(pp):
            msgs.append("G24 %s: the pack is not read-only" % pid)
        with open(pp, "rb") as f:
            P = f.read()
        if sha_b(P) != pid or len(P) != pbytes:
            msgs.append("G24 %s: the pack's bytes are %s, %d bytes; the index says its name, %d bytes" % (
                pid, sha_b(P), len(P), pbytes))
        ms = byno.get(no, [])
        if len(ms) != pn:
            msgs.append("G24 %s: %d rows name the pack, its n is %d" % (pid, len(ms), pn))
        pos = 0
        for off, ln, size, h in ms:
            if off != pos:
                msgs.append("G24 %s: the member of %s starts at %d, the one before it ends at %d" % (pid, h, off, pos))
                break
            z = P[off:off + ln]
            dz = zlib.decompressobj(31)
            try:
                b = dz.decompress(z) + dz.flush()
            except zlib.error as x:
                b, why = None, "not gzip: %s" % x
            else:
                why = "not one whole gzip member" if (not dz.eof or dz.unused_data) else None
            if b is None or why or len(z) != ln or len(b) != size or sha_b(b) != h:
                msgs.append("G24 %s: the member of %s at %d+%d is not one gzip member of %d bytes whose sha256 is its "
                            "name (%s)" % (pid, h, off, ln, size, why or "sha256 %s, %d bytes" % (sha_b(b), len(b))))
                break
            pos += ln
            owner[h] = pid
        else:
            if pos != len(P):
                msgs.append("G24 %s: the members end at %d, the pack is %d bytes" % (pid, pos, len(P)))
    stray = sorted(files - set(pid for _, pid, _, _ in packs))
    if stray:
        msgs.append("G24: packs the index does not name: %s" % stray[:3])
    kept = set()
    for r, ds, fs in os.walk(out):
        ds[:] = [x for x in ds if not (r == out and x == "store")]
        if "KEEP.json" in fs:
            kept.update(f.get("sha256") for f in (jload(os.path.join(r, "KEEP.json")) or {}).get("files") or []
                        if isinstance(f, dict))
    loose = [h for h in sorted(named) if h not in owner and not (
        os.path.isfile(os.path.join(store, h + GZ)) and h in kept)]
    if loose:
        msgs.append("G24: the pack is on, yet %d chunks or lists named by a CANON.json are in no pack (and are not a kept "
                    "file's blob), e.g. %s (%s)" % (len(loose), loose[0], "a .gz blob" if os.path.isfile(
                        os.path.join(store, loose[0] + GZ)) else "not in the store"))


def g16(out, msgs):
    """G16 (coordinator 11-16 22:18; JUDGE_MERGED 5.1 :322; Part 8 item 1, the store compressed): the content store,
    read back from the files themselves. Every kept dir has a read-only KEEP.json listing each of its files by path,
    sha256, size and stored (the bytes of its blob), with store_dir (the store, relative to the dir); each file's blob
    is <out>/store/<sha256>.gz, read-only, the gzip of bytes whose sha256 is its name and whose length is the size, and
    stored is that blob's length. A kept run dir holds KEEP.json and CANON.json (its manifests) and nothing else: its
    files are read from their blobs. The code trees (the runs start their code there) and the frozen inputs (the runs
    copy them) keep their files in place as well, each the bytes KEEP.json names"""
    store = os.path.join(out, "store")
    runs = all_runs(out)
    dirs = dict(runs)
    dirs["code"] = os.path.join(out, "code")
    if os.path.exists(os.path.join(out, "READING.json")) and os.path.isdir(os.path.join(out, "frozen")):
        dirs["frozen"] = os.path.join(out, "frozen")
    nfiles, blobs, shas = 0, set(), {}
    for key, d in sorted(dirs.items()):
        kp = os.path.join(d, "KEEP.json")
        K = jload(kp)
        if not isinstance(K, dict):
            msgs.append("G16 %s: no KEEP.json" % key)
            continue
        if writable(kp):
            msgs.append("G16 %s: KEEP.json is not read-only" % key)
        sd = K.get("store_dir")
        if not isinstance(sd, str) or os.path.normcase(os.path.normpath(os.path.join(d, *sd.split("/")))) != \
                os.path.normcase(os.path.normpath(store)):
            msgs.append("G16 %s: KEEP.json store_dir %r does not lead to %s" % (key, sd, store))
        have = {}
        for r, ds, fs in os.walk(d):
            if key == "code":
                ds[:] = [x for x in ds if x != "__pycache__"]      # the runs' python writes these into the trees later
            for n in fs:
                rel = os.path.relpath(os.path.join(r, n), d).replace(os.sep, "/")
                if rel != "KEEP.json":
                    have[rel] = os.path.join(r, n)
        listed = {f.get("path"): f for f in K.get("files") or []}
        if key in ("code", "frozen"):
            if sorted(listed) != sorted(have):
                msgs.append("G16 %s: KEEP.json lists %s, the dir holds %s" % (
                    key, sorted(set(listed) - set(have))[:3], sorted(set(have) - set(listed))[:3]))
        else:
            # a kept run dir: its manifests only (CANON.json for a run of an arm), every other file in the store
            if sorted(have) not in ([], ["CANON.json"]):
                msgs.append("G16 %s: the kept run dir holds %s; want KEEP.json and CANON.json only" % (
                    key, sorted(have)[:4]))
            if "CANON.json" in listed:
                msgs.append("G16 %s: KEEP.json lists CANON.json (a manifest, kept in the dir)" % key)
        for rel, f in sorted(listed.items()):
            p = have.get(rel)
            if p is not None and key in ("code", "frozen"):
                s, size = sha_f(p), os.path.getsize(p)
                if s != f.get("sha256") or size != f.get("size"):
                    msgs.append("G16 %s %s: KEEP.json says %s %s, the file is %s %d" % (key, rel, f.get("sha256"), f.get("size"), s, size))
            s = f.get("sha256") or ""
            blob = os.path.join(store, s + GZ)
            if s not in shas:
                b = blob_bytes(store, s)
                shas[s] = b is not None and len(b) == f.get("size") and not writable(blob)
            if not shas[s]:
                msgs.append("G16 %s %s: no read-only gzip blob %s holding its %s bytes" % (key, rel, blob, f.get("size")))
            elif f.get("stored") != os.path.getsize(blob):
                msgs.append("G16 %s %s: KEEP.json stored %r, the blob is %d bytes" % (key, rel, f.get("stored"),
                                                                                  os.path.getsize(blob)))
            nfiles += 1
            blobs.add(s)
    raw = sorted(n for n in os.listdir(store) if not n.endswith(GZ) and not (
        n == PACKS and os.path.isdir(os.path.join(store, n)))) if os.path.isdir(store) else []
    if raw:
        msgs.append("G16: store entries that are not <sha256>.gz (or the packs folder): %s" % raw[:4])
    for key, d in runs.items():
        if "disk" not in (kjload(d, "RUN.json") or {}):
            msgs.append("G16 %s: RUN.json has no free-space record (disk)" % key)
    if len(runs) >= 2 and len(blobs) >= nfiles:
        msgs.append("G16: %d files and %d blobs: no body is stored once for two files" % (nfiles, len(blobs)))


def check(case, exp, rc, msgs):
    out = case.out
    plan = jload(os.path.join(out, "PLAN.json"))
    psha = sha_f(os.path.join(out, "PLAN.json")) if plan else None
    fx_run = getattr(case, "fixture_run", False)
    want_exit = exp.get("exit")
    if fx_run and want_exit in (0, 1):
        want_exit += 10                 # P2 check P13: a fixture plan's reading exits 10 (PASS) or 11 (FAIL, VOID)
    if "exit" in exp and rc != want_exit:
        msgs.append("exit: want %s, have %s" % (want_exit, rc))
    if "stop_has" in exp:
        s = (jload(os.path.join(out, "STOP.json")) or {}).get("stop", "")
        if exp["stop_has"] not in s:
            msgs.append("stop: want %r in %r" % (exp["stop_has"], s))
    if "stop_trace_has" in exp:
        tb = (jload(os.path.join(out, "STOP.json")) or {}).get("traceback") or ""
        if exp["stop_trace_has"] not in tb:
            msgs.append("stop traceback: want %r in %r" % (exp["stop_trace_has"], tb[-400:]))
    if plan and "stop_has" not in exp and all_runs(out):
        g16(out, msgs)
    if os.name == "nt" and plan and "stop_has" not in exp:
        # G17 (P2 check P18): the language KiCad runs with on the PC is the template's system.language, recorded
        kc = plan["driver"].get("kicad_config") or {}
        tl = (((jload(os.path.join(kc.get("template", ""), "kicad", "9.0", "kicad_common.json")) or {}).get("system")
               or {}).get("language"))
        gl = (jload(os.path.join(out, "GATE.json")) or {}).get("kicad_template_language")
        if gl != tl:
            msgs.append("G17 GATE.json kicad_template_language %r, want the template's system.language %r (P18)" % (gl, tl))
    st = events(out, "start")
    if exp.get("no_runs") and st:
        msgs.append("no_runs: %d runs were started" % len(st))
    if "order" in exp:
        have = [start_str(e) for e in st]
        if have != exp["order"]:
            k = next((i for i, (x, y) in enumerate(zip(have, exp["order"])) if x != y), min(len(have), len(exp["order"])))
            msgs.append("order: first difference at start %d: want %s, have %s (lengths %d / %d)" % (
                k + 1, exp["order"][k:k + 3], have[k:k + 3], len(exp["order"]), len(have)))
    if "n_starts" in exp and len(st) != exp["n_starts"]:
        msgs.append("n_starts: want %d, have %d" % (exp["n_starts"], len(st)))
    R = jload(os.path.join(out, "READING.json"))
    if exp.get("no_reading") and R is not None:
        msgs.append("no_reading: READING.json was written (verdict %s)" % ((R.get("test") or {}).get("verdict")))
    if any(k in exp for k in ("verdict", "boards", "forced", "counts", "reasons_has", "status")) and R is None:
        msgs.append("no READING.json")
        R = {}
    R = R or {}
    t = R.get("test") or {}
    if fx_run and R and t.get("verdict") != "FIXTURE":
        msgs.append("P13: a fixture plan's test verdict must be FIXTURE (fixture_verdict holds the reading), have %s"
                    % t.get("verdict"))
    tv = t.get("fixture_verdict") if fx_run else t.get("verdict")
    if "verdict" in exp and tv != exp["verdict"]:
        msgs.append("verdict: want %s, have %s" % (exp["verdict"], tv))
    for bid, v in (exp.get("boards") or {}).items():
        have = ((R.get("boards") or {}).get(bid) or {}).get("verdict")
        if have != v:
            msgs.append("board %s: want %s, have %s" % (bid, v, have))
    for bid, v in (exp.get("forced") or {}).items():
        have = ((R.get("boards") or {}).get(bid) or {}).get("verdict_fx")
        if have != v:
            msgs.append("forced %s: want %s, have %s" % (bid, v, have))

    def seg_of(key):
        sg, bid = key.split("/")[:2]
        return (((R.get("boards") or {}).get(bid) or {}).get("segments") or {}).get(sg) or {}
    for key, arms in (exp.get("counts") or {}).items():
        L = (seg_of(key).get("lines") or {}).get("new") or {}
        for a, (started, clean) in arms.items():
            c = (L.get("counts") or {}).get(a) or {}
            if (c.get("started"), c.get("clean")) != (started, clean):
                msgs.append("counts %s %s: want started %s clean %s, have %s %s" % (key, a, started, clean,
                                                                                  c.get("started"), c.get("clean")))
    for key, rs in (exp.get("reasons_has") or {}).items():
        have = [x["r"] for x in ((seg_of(key).get("lines") or {}).get("new") or {}).get("reasons") or []]
        for r in rs:
            if r not in have:
                msgs.append("reasons %s: want %s in %s" % (key, r, have))
    for key, s in (exp.get("status") or {}).items():
        sg, bid, rn = key.split("/")
        have = ((seg_of(key).get("runs") or {}).get(rn) or {}).get("status")
        if have != s:
            msgs.append("status %s: want %s, have %s" % (key, s, have))
    runs = all_runs(out)
    for key, want in (exp.get("calls") or {}).items():
        have = calls_of(runs[key]) if key in runs else None
        if have != want:
            msgs.append("calls %s: want %s, have %s" % (key, want, have))
    for key in exp.get("driver_killed") or []:
        info = kjload(runs.get(key, ""), "RUN.json") or {}
        if info.get("driver_killed") is not True or (info.get("outcome") or {}).get("kind") != "driver_killed":
            msgs.append("driver_killed %s: RUN.json driver_killed %s, outcome %s" % (
                key, info.get("driver_killed"), info.get("outcome")))
    for key, want in (exp.get("kstep") or {}).items():
        have = [[t.get("timeout") for t in s.get("tries") or []] for s in
                ((kjload(runs.get(key, ""), "wd/kstep.json") or {}).get("steps") or [])]
        if have != want:
            msgs.append("kstep %s: want tries (timeout flags) %s, have %s" % (key, want, have))
    for key, n in (exp.get("need_old") or {}).items():
        stt = jload(os.path.join(out, "runs", key, "STATE.json")) or {}
        if (stt.get("need") or {}).get("old") != n:
            msgs.append("need_old %s: want %s, have %s" % (key, n, stt.get("need")))
    for key, rounds in (exp.get("rounds") or {}).items():
        stt = jload(os.path.join(out, "runs", key, "STATE.json")) or {}
        have = [x.get("need_old") for x in stt.get("rounds") or []]
        if have != rounds:
            msgs.append("rounds %s: want %s, have %s" % (key, rounds, have))
    for key, sub in (exp.get("notes_has") or {}).items():
        stt = jload(os.path.join(out, "runs", key, "STATE.json")) or {}
        if not any(sub in n for n in stt.get("notes") or []):
            msgs.append("notes %s: want %r in %s" % (key, sub, stt.get("notes")))
    for key in exp.get("spacers") or []:
        if key not in runs:
            msgs.append("spacer %s: not kept" % key)
    fz = jload(os.path.join(out, "FROZEN.json"), []) or []
    for key, src in (exp.get("frozen_source") or {}).items():
        sg, bid, name = key.split("/")
        row = next((r for r in fz if r["segment"] == sg and r["board"] == bid and r["name"] == name), None)
        if not row or (row.get("source") or {}).get("run") != src:
            msgs.append("frozen_source %s: want %s, have %s" % (key, src, row))
            continue
        sb_ = kread(os.path.join(out, *src.split("/")), row["source"]["file"])      # Part 8: from its blob
        want_sha = sha_b(sb_) if sb_ is not None else None
        if row["sha256"] != want_sha:
            msgs.append("frozen_source %s: sha256 %s, the source file's %s" % (key, row["sha256"], want_sha))
        for rk, rdir in runs.items():
            if rk.startswith("%s/%s/" % (sg, bid)) and "spacer_" not in rk:
                o = kjload(rdir, "wd/out.json") or {}
                if (o.get("inputs") or {}).get("%s.json" % name) != want_sha:
                    msgs.append("frozen_source %s: run %s read %s, not the frozen bytes" % (key, rk, o.get("inputs")))
    for key, rcs in (exp.get("quiet") or {}).items():
        info = kjload(runs.get(key, ""), "RUN.json") or {}
        have = [q.get("rc") for q in info.get("quiet") or []]
        if have != rcs:
            msgs.append("quiet %s: want %s, have %s" % (key, rcs, have))
    if exp.get("frozen_changed"):
        key = exp["frozen_changed"]
        info = kjload(runs.get(key, ""), "RUN.json") or {}
        if not any(f.get("after") != f.get("source") for f in info.get("frozen") or []):
            msgs.append("frozen_changed %s: RUN.json shows no changed input: %s" % (key, info.get("frozen")))
    if exp.get("not_fixture"):
        # P2 check P22: the real path's reading names no fixture
        if R.get("fixture") is not None or "FIXTURE" in ((R.get("test") or {}).get("line") or ""):
            msgs.append("not_fixture: the reading says fixture %r: %s" % (R.get("fixture"), (R.get("test") or {}).get("line")))
    if "quiet_pids" in exp:
        # P2 check P19: the pids the driver passed as its own (<DRIVER_PIDS>), as fakequiet logged them
        qf = os.path.join(case.state, "quiet_args.jsonl")
        rows = [json.loads(x) for x in open(qf, encoding="utf-8") if x.strip()] if os.path.exists(qf) else []
        for row in rows or [None]:
            ps = [int(x) for x in (row or [""])[0].split(",") if x.strip()] if row else []
            ok = (ps == [case.driver_pid]) if exp["quiet_pids"] == "driver_only" else \
                (len(ps) == 2 and case.driver_pid in ps)
            if not ok:
                msgs.append("quiet_pids (%s): the driver passed %s, the harness started pid %s" % (
                    exp["quiet_pids"], row, case.driver_pid))
                break
    if "late_in" in exp:
        # P2 check P7: a process a run left writes late.txt into the run dir it started in, and only there
        found = {}
        for key, rdir in runs.items():
            lb = kread(rdir, "late.txt")                    # Part 8: a kept run's file is read from its blob
            if lb is not None:
                found[key] = lb.decode("utf-8", "replace").split()
        if found != exp["late_in"]:
            msgs.append("late_in: want %s, have %s" % (exp["late_in"], found))
    for key in exp.get("tree_left") or []:
        tr = (kjload(runs.get(key, ""), "RUN.json") or {}).get("tree") or {}
        if tr.get("ended") is not False:
            msgs.append("tree_left %s: RUN.json tree %s, want ended false" % (key, tr))
    if exp.get("detached_dead"):
        df = os.path.join(case.state, "detached.txt")
        pids = [int(x) for x in open(df).read().split()] if os.path.exists(df) else []
        deadline = time.time() + 5
        while any(alive(x) for x in pids) and time.time() < deadline:
            time.sleep(0.2)
        left = [x for x in pids if alive(x)]
        if not pids or left:
            msgs.append("detached_dead: processes a run left %s, still running %s" % (pids, left))
    for s in exp.get("setup_has") or []:
        sf = (R.get("test") or {}).get("setup_failures") or []
        if not any(s in x for x in sf):
            msgs.append("setup_has: want %r in %s" % (s, sf))
    if "system_read" in exp:
        # P2 check P5: the read-out states System's cores at the start (the quiet checks) and during the runs
        have = {k: (R.get("system") or {}).get(k) for k in exp["system_read"]}
        if have != exp["system_read"]:
            msgs.append("system_read: want %s, have %s" % (exp["system_read"], have))
    if exp.get("driver_record"):
        # P2 check P4: GATE.json and READING.json name the driver's files by sha256 and their commit, clean
        q = case.q2
        want = {n: sha_f(os.path.join(q, n)) for n in DRIVER_FILES if os.path.exists(os.path.join(q, n))}
        head = git_run(case.git, case.repo, "rev-parse", "HEAD").strip()
        for where, d in (("GATE.json", (jload(os.path.join(out, "GATE.json")) or {}).get("driver")), ("READING.json", R.get("driver"))):
            d = d or {}
            if d.get("sha256") != want or d.get("commit") != head or d.get("clean") is not True:
                msgs.append("driver_record %s: want sha256 %s commit %s clean, have %s" % (where, want, head, d))
    for key, n in (exp.get("pooled") or {}).items():
        # Part 4 V8 (final 2.4.2): a VOID board's one extension is pooled with its first runs
        stt = jload(os.path.join(out, "runs", key, "STATE.json")) or {}
        if stt.get("pooled") != n:
            msgs.append("pooled %s: want %s, have %s" % (key, n, stt.get("pooled")))
    for key, want in (exp.get("staged_after") or {}).items():
        # Part 4 V12 (final 2.0.2): RUN.json records each staged copy and its sha256 after the run
        info = kjload(runs.get(key, ""), "RUN.json") or {}
        st_ = [f for f in info.get("frozen") or [] if "staged" in f]
        have = "none" if not st_ else ("changed" if any(f.get("staged_after") != f.get("source") for f in st_) else "held")
        if have != want:
            msgs.append("staged_after %s: want %s, have %s (%s)" % (key, want, have, info.get("frozen")))
    for key, want in (exp.get("reading_spacers") or {}).items():
        # Part 4 V3 (final 2.5.3): the spacer runs are kept and listed in the read-out with their status
        have = seg_of(key).get("spacers")
        if have != want:
            msgs.append("reading_spacers %s: want %s, have %s" % (key, want, have))
    if "hunks" in exp:
        # Part 4 V14 (final 2.1.4): one traced run per changed hunk; the read-out lists the hunks no run executed
        th = (R.get("test") or {}).get("hunks") or []
        have = {"executed": [h.get("hunk") for h in th if h.get("executed")],
                "not_executed": [h.get("hunk") for h in th if not h.get("executed")]}
        if have != exp["hunks"]:
            msgs.append("hunks: want %s, have %s" % (exp["hunks"], th))
        for key in exp.get("traced_kept") or []:
            tdir = os.path.join(out, "runs", *key.split("/"))
            if not os.path.isfile(os.path.join(tdir, "KEEP.json")) or kread(tdir, "trace.json") is None:
                msgs.append("traced_kept %s: no kept traced run with trace.json" % key)
    for key, want in (exp.get("traced_procs") or {}).items():
        # Part 5 V14b: the traced run's child processes, each its own <run>/trace/<pid>.json (q2tracesite.py): per
        # argv mark (a substring of the process's argv) whether such a process was traced and which hunk lines it ran
        rdir_ = os.path.join(out, "runs", *key.split("/"))
        procs = []
        for n in sorted(klist(rdir_, "trace")):
            if n.endswith(".json") and "/" not in n:
                procs.append(kjload(rdir_, "trace/" + n) or {})
        for mark, w in want.items():
            mine = [x for x in procs if any(mark in str(a) for a in x.get("argv") or [])]
            have = {"traced": bool(mine), "ended": all(x.get("ended") is True for x in mine) if mine else None,
                    "lines": sorted(set(ln for x in mine for v in (x.get("files") or {}).values() for ln in v))}
            if any(have.get(k) != v for k, v in w.items() if k != "lines_any") or \
                    (w.get("lines_any") and not have["lines"]):
                msgs.append("traced_procs %s %s: want %s, have %s (%d trace files)" % (key, mark, w, have, len(procs)))
    if exp.get("ids_recorded"):
        # Part 5 (final 2.0.4): GATE.json and the read-out record the template id and the JENV id the plan names
        want = {"template_id": plan["driver"]["kicad_config"]["template_id"], "jenv_id": plan["driver"]["jenv"]["id"]}
        for where, d in (("GATE.json", (jload(os.path.join(out, "GATE.json")) or {}).get("ids")), ("READING.json", R.get("ids"))):
            if {k: (d or {}).get(k) for k in want} != want:
                msgs.append("ids_recorded %s: want %s, have %s" % (where, want, d))
    if "selftest" in exp:
        # Part 5 (final 2.4.5): the planted-change self-test's result in the read-out; each planted copy kept under
        # <out>/selftest, its planted file changed against the old run it was copied from
        st = (R.get("test") or {}).get("selftest") or {}
        pl = st.get("planted") or []
        have = {"ok": st.get("ok"), "detected": [x.get("detected") for x in pl],
                "missing_kinds": sorted(st.get("missing_kinds") or [])}
        want = exp["selftest"]
        if any(have[k] != v for k, v in want.items()):
            msgs.append("selftest: want %s, have %s (%s)" % (want, have, st.get("why")))
        for x in pl:
            cp = os.path.join(out, *str(x.get("copy") or "-").split("/"))
            cf = os.path.join(out, *str(x.get("copy_file") or "-").split("/"))
            sf = os.path.join(out, *str(x.get("source_file") or "-").split("/"))
            # Part 8: the source run is a kept run, its file read from its blob
            sd = os.path.join(out, *str(x.get("source") or "-").split("/"))
            sb = kread(sd, os.path.relpath(sf, sd).replace(os.sep, "/")) if os.path.isdir(sd) else None
            if not os.path.isfile(os.path.join(cp, "PLANTED.json")):
                msgs.append("selftest: planted copy %s not kept with PLANTED.json" % x.get("copy"))
            elif not os.path.isfile(cf) or sb is None or sha_f(cf) == sha_b(sb):
                msgs.append("selftest: planted file %s against its source %s: missing or unchanged" % (
                    x.get("copy_file"), x.get("source_file")))
    if "extension_no_space" in exp:
        # Part 5 V10b: the boards not extended for want of space, listed apart in the read-out and its verdict line
        ns = [x.get("board") for x in ((R.get("extension") or {}).get("no_space") or [])]
        line = (R.get("test") or {}).get("line") or ""
        if ns != exp["extension_no_space"] or (ns and "space" not in line):
            msgs.append("extension_no_space: want %s, have %s; line %r" % (exp["extension_no_space"], ns, line))
    if exp.get("compared_untraced"):
        # Part 5 V14b: no compared run (old or new set) has the tracing env, a trace folder or a trace.json
        for key, d in runs.items():
            ra = kjload(d, "RUNARGS.json") or {}
            envr = ra.get("env") or {}
            bad = [k for k in envr if k == "Q2TRACE"] + \
                ["PYTHONPATH"] * ("trace_site" in str(envr.get("PYTHONPATH") or "")) + \
                [n for n in ("trace", "trace.json") if kexists(d, n)]
            if bad:
                msgs.append("compared_untraced %s: %s" % (key, bad))
    if exp.get("canon_restore"):
        check_canon_restore(case, msgs)     # Part 6: the forms per record, joined back by the checker's tool
    for seg, want in (exp.get("segment_env") or {}).items():
        # Part 6 F-04: the segment's env reaches every run of the segment (old, new, spacer): RUNARGS.json's env,
        # RUN.json segment_env and what the program itself saw (out.json human_ref)
        mine = {k: d for k, d in runs.items() if k.startswith(seg + "/")}
        if not mine:
            msgs.append("segment_env %s: no runs" % seg)
        for key, d in sorted(mine.items()):
            ra = kjload(d, "RUNARGS.json") or {}
            info = kjload(d, "RUN.json") or {}
            o = kjload(d, "wd/out.json")
            have = {"runargs": (ra.get("env") or {}).get("PCBR_HUMAN_REF"),
                    "run_json": (info.get("segment_env") or {}).get("PCBR_HUMAN_REF"),
                    "program": None if o is None else o.get("human_ref", None)}
            if have["runargs"] != want or have["run_json"] != want or (o is not None and have["program"] != want) \
                    or "segment_env" not in info:
                msgs.append("segment_env %s: want PCBR_HUMAN_REF %r, have %s" % (key, want, have))
                break
    if "preflight" in exp:
        # Part 6 F-07 (MERGED:232): PREFLIGHT.json, written before the first run: the 3.7 check's items (those excused
        # as KiCad program paths apart) and 1.8's pin check per segment that reads the pin
        P = jload(os.path.join(out, "PREFLIGHT.json")) or {}
        w = exp["preflight"]
        jv = P.get("jenv") or {}
        if "jenv_excused" in w and (sorted(jv.get("excused") or []) != w["jenv_excused"] or jv.get("other") != []):
            msgs.append("preflight: jenv excused %s other %s, want excused %s and no other" % (
                jv.get("excused"), jv.get("other"), w["jenv_excused"]))
        for sg, probs in (w.get("pin") or {}).items():
            have = ((P.get("pin") or {}).get(sg) or {}).get("problems")
            if have != probs:
                msgs.append("preflight: pin %s problems %s, want %s" % (sg, have, probs))
        if w.get("jenv_env"):
            calls = [json.loads(x) for x in open(os.path.join(case.state, "jenv_calls.jsonl"), encoding="utf-8")
                     if x.strip()] if os.path.exists(os.path.join(case.state, "jenv_calls.jsonl")) else []
            pre = os.path.normcase(os.path.join(out, "preflight")) + os.sep
            e = (calls[0] if calls else {}).get("env") or {}
            ok = len(calls) == 1 and e.get("PCB_KICAD_LANG") == plan["driver"]["kicad_lang"] and \
                os.path.normcase(e.get("KICAD_CONFIG_HOME") or "").startswith(pre) and \
                os.path.normcase(e.get("KICAD_CACHE_HOME") or "").startswith(pre)
            if not ok:
                msgs.append("preflight: want one 3.7 check in the runs' shared env (the plan's language, its own copy "
                            "under <out>/preflight), have %d calls, env %s" % (len(calls), e))
    for key, want in (exp.get("foreign_load") or {}).items():
        # Part 6 F-08 (rule 6 line 4): the run's own mark, at run time
        info = kjload(runs.get(key, ""), "RUN.json") or {}
        if info.get("foreign_load") is not want:
            msgs.append("foreign_load %s: want %s, have %r (%s)" % (key, want, info.get("foreign_load"), info.get("foreign")))
    if "reading_foreign" in exp:
        # rule 6 line 4: 'The read-out lists the marked rows per arm'; a marked run is read as it is
        have = R.get("foreign_load")
        if have != exp["reading_foreign"] or "foreign_load" not in ((R.get("test") or {}).get("line") or ""):
            msgs.append("reading_foreign: want %s and a line naming foreign_load, have %s; line %r" % (
                exp["reading_foreign"], have, (R.get("test") or {}).get("line")))
    if exp.get("monitor_own_pid"):
        # the sampler is given the driver's own pid as the root of our own tree (box/quiet.py tree(own_pid))
        sf = os.path.join(case.state, "samples.jsonl")
        rows = [json.loads(x) for x in open(sf, encoding="utf-8") if x.strip()] if os.path.exists(sf) else []
        own = ((jload(os.path.join(out, "GATE.json")) or {}).get("own_pids") or [None])[0]
        if not rows or any(r.get("own_pid") != own for r in rows):
            msgs.append("monitor_own_pid: %d samples, own_pid %s, the driver's pid %s" % (
                len(rows), sorted(set(r.get("own_pid") for r in rows)), own))
    for key, oks in (exp.get("quiet_ok") or {}).items():
        # Part 6 F-08 (rule 6 line 3): the samples taken before the run, until one was quiet, kept in RUN.json
        info = kjload(runs.get(key, ""), "RUN.json") or {}
        have = [q.get("ok") for q in info.get("quiet") or []]
        if have != oks:
            msgs.append("quiet_ok %s: want %s, have %s" % (key, oks, have))
    if "parallel" in exp:
        # Part 7 item 2: GATE.json records N, fixed before the first run, with the machine it was checked against
        g = (jload(os.path.join(out, "GATE.json")) or {}).get("parallel") or {}
        if g.get("n") != exp["parallel"]["n"] or not isinstance(g.get("cores"), int) \
                or not isinstance(g.get("mem_available_bytes"), int) or g.get("ok") is not True:
            msgs.append("parallel: GATE.json parallel %s, want n %s with the cores and the available memory read" % (
                g, exp["parallel"]["n"]))
    if "overlap" in exp:
        # Part 7 item 1: runs of different boards were in flight at once (SCHEDULE.jsonl), or never
        sp_ = os.path.join(out, "SCHEDULE.jsonl")
        evs = [json.loads(x) for x in open(sp_, encoding="utf-8") if x.strip()] if os.path.exists(sp_) else []
        fl, most = {}, 0
        for e in evs:
            if e.get("ev") == "start":
                fl[e["start"]] = e["board"]
            elif e.get("ev") == "end":
                fl.pop(e["start"], None)
            most = max(most, len(set(fl.values())))
        if (most >= 2) != exp["overlap"]:
            msgs.append("overlap: want runs of two boards at once %s, at most %d boards at once" % (exp["overlap"], most))
    part7_checks(case, exp, msgs, out)
    part8_checks(case, exp, msgs, out)
    part9_checks(case, exp, msgs, out)
    part10_checks(case, exp, msgs, out)
    part11_checks(case, exp, msgs, out)
    g1_checks(case, exp, msgs, out)
    if exp.get("gate_expected"):
        # Part 4 V10 (final 2.0.5): GATE.json records the plan's expected bytes and the free space read before any run
        g = (jload(os.path.join(out, "GATE.json")) or {}).get("expected_bytes") or {}
        if not (isinstance(g.get("free_bytes_now"), int) and g.get("ok") is True and g.get("plan") is not None):
            msgs.append("gate_expected: GATE.json expected_bytes %s" % g)
    if plan:
        generic(case, exp, msgs, plan, psha)


# ------------------------------------------------------------------------------------------------------------------
# the recorder alone (2.2.4; Part 5 item 2 (a))

def kicad_scope():
    """the coordinator 11-18 16:3x (kit D4, the guard on): a KiCad program this harness starts itself is started as
    router kicad_step starts its programs (1b94070 kicad_step.py:1253-1275, launch_scope and child_env): inside the
    launch guard's allow() when this process has the guard (sys.pcb_kicad_guard: the box venv's .pth, judge
    harness/kicad_guard.py), its env carrying the child mark PCBR_KICAD_STEP_CHILD (set by the caller). A launch that
    tests a refusal (rec_guard cli_nomark) carries no mark"""
    import contextlib
    g = getattr(sys, "pcb_kicad_guard", None)
    return g.allow() if g is not None else contextlib.nullcontext()


def c_recorder(work, git, exp, msgs):
    with kicad_scope():
        return recorder_body(work, git, exp, msgs)


def recorder_body(work, git, exp, msgs):
    sys.path.insert(0, HERE)
    import q2rec
    d = os.path.join(work, "recorder")
    os.makedirs(d)
    st = os.path.join(d, "state")
    os.makedirs(st)
    rec = os.path.join(d, "rec")
    real = {"kicad-cli": [PY, "-I", FAKEK, "cli"], "python": [PY, "-I", FAKEK, "py"]}
    info = q2rec.install(rec, real, PY)
    ext = ".exe" if os.name == "nt" else ""
    cli = os.path.join(rec, "bin", "kicad-cli" + ext)
    pyx = os.path.join(rec, "bin", "python" + ext)
    if len(set(info["files"].values())) != 1:
        msgs.append("install: the two program files are not the same bytes: %s" % info["files"])
    with open(os.path.join(HERE, "q2rec.py"), "rb") as f:
        if info.get("recorder_py_sha256") != sha_b(f.read()):
            msgs.append("install: recorder_py_sha256 is not q2rec.py's")
    board = os.path.join(d, "board.kicad_pcb")
    with open(board, "w", newline="\n") as f:
        f.write('(kicad_pcb (version 20241229)\n  (segment (start 0 0) (end 1 1) (uuid "s1"))\n)\n')
    log = os.path.join(d, "calls.jsonl")
    env = dict(os.environ)
    env["PCBR_Q2_CALLS"] = log
    env["FAKEQ2_PIDS"] = os.path.join(st, "pids.txt")
    env["PATH"] = os.path.join(rec, "bin") + os.pathsep + env.get("PATH", "")        # as kicad_env.py:47 does
    env["PCBR_KICAD_STEP_CHILD"] = "q2-recorder-case"     # kicad_step's child mark (kicad_scope, D4)
    have = {"rc": {}, "report": {}}
    seq = []
    for rc in exp["rc"]:
        e = dict(env, FAKEQ2_ACT=json.dumps({"rc": int(rc)}))
        o = os.path.join(d, "drc_%s.json" % rc)
        p = subprocess.run([cli, "pcb", "drc", "--severity-all", "-o", o, board], env=e, capture_output=True)
        have["rc"][rc] = p.returncode
        seq.append(("kicad-cli", ["pcb", "drc", "--severity-all", "-o", o, board], int(rc)))
    for rep in exp["report"]:
        e = dict(env, FAKEQ2_ACT=json.dumps({"report": rep}))
        o = os.path.join(d, "rep_%s.json" % rep)
        subprocess.run([cli, "pcb", "drc", "-o", o, board], env=e, capture_output=True)
        seq.append(("kicad-cli", ["pcb", "drc", "-o", o, board], 0))
    dump = os.path.join(d, "dump.json")
    e = dict(env, FAKEQ2_ACT=json.dumps({"dump": dump}))
    p = subprocess.run([pyx, "script.py", "a", "b c", "-o", "x"], env=e, capture_output=True, cwd=d)
    seq.append(("python", ["script.py", "a", "b c", "-o", "x"], 0))
    # P2 check P11: the start line says whether the recorder made the process's job (Windows: true; POSIX: null). The
    # test hook Q2REC_TEST_NOJOB makes it skip the job only with Q2_FIXTURE=1 (the driver sets it for a fixture plan)
    want_job = [True if os.name == "nt" else None] * len(seq)
    for nm, extra, wj in (("nojob_fixture", {"Q2REC_TEST_NOJOB": "1", "Q2_FIXTURE": "1"}, False),
                          ("nojob_ignored", {"Q2REC_TEST_NOJOB": "1"}, True)):
        e = dict(env, FAKEQ2_ACT=json.dumps({}), **extra)
        o = os.path.join(d, "%s.json" % nm)
        subprocess.run([cli, "pcb", "drc", "-o", o, board], env=e, capture_output=True)
        seq.append(("kicad-cli", ["pcb", "drc", "-o", o, board], 0))
        want_job.append(wj if os.name == "nt" else None)
    # P2 check P17: --output=X names the report as -o X does; a call that names no report logs state no_output_arg.
    # P2 check P10: a report the call did not write (there before it, unchanged) logs state stale
    forms = {}
    oe = os.path.join(d, "eq_output.json")
    ost = os.path.join(d, "stale.json")
    for nm, args, act in (("eq_output", ["pcb", "drc", "--output=" + oe, board], {"report": "ok"}),
                          ("no_output", ["pcb", "drc", board], {"report": "ok"}),
                          ("stale_first", ["pcb", "drc", "-o", ost, board], {"report": "ok"}),
                          ("stale", ["pcb", "drc", "-o", ost, board], {"report": "none"})):
        subprocess.run([cli] + args, env=dict(env, FAKEQ2_ACT=json.dumps(act)), capture_output=True)
        seq.append(("kicad-cli", args, 0))
        want_job.append(True if os.name == "nt" else None)
        forms[nm] = len(seq) - 1
    dj = jload(dump) or {}
    if dj.get("argv") != ["script.py", "a", "b c", "-o", "x"]:
        msgs.append("python: the real program got argv %s" % dj.get("argv"))
    if os.path.normcase(os.path.normpath(dj.get("cwd", ""))) != os.path.normcase(os.path.normpath(d)):
        msgs.append("python: the real program ran in %s, not %s" % (dj.get("cwd"), d))
    # on the PC the recorder puts the real program's folder first on PATH, where kicad_env put <rec>\bin (q2rec.py's
    # docstring: its one change, the PC's); on POSIX it hands PATH on as it got it (Line 53: the Linux want)
    want0 = os.path.dirname(PY) if os.name == "nt" else os.path.join(rec, "bin")
    if os.path.normcase(os.path.normpath(dj.get("path0", ""))) != os.path.normcase(os.path.normpath(want0)):
        msgs.append("python: PATH[0] is %s, want %s" % (dj.get("path0"), want0))
    # the log: start/end pairs in order, argv as given, exit status as the process ended
    with open(log, encoding="utf-8") as f:
        L = [json.loads(x) for x in f if x.strip()]
    if len(L) != 2 * len(seq):
        msgs.append("log: %d lines for %d calls" % (len(L), len(seq)))
    else:
        for i, (prog, argv, rc) in enumerate(seq):
            s, e_ = L[2 * i], L[2 * i + 1]
            if s.get("ev") != "start" or e_.get("ev") != "end" or s.get("id") != e_.get("id"):
                msgs.append("log: call %d is not a start/end pair: %s %s" % (i + 1, s, e_))
            if s.get("job", "absent") != want_job[i]:
                msgs.append("log: call %d start line job %s, want %s (P11)" % (i + 1, s.get("job", "absent"), want_job[i]))
            if s.get("pid") is None or s.get("pid") != e_.get("pid"):
                # P2 check P9: start and end both carry the recorder's pid
                msgs.append("log: call %d pid: start %s, end %s (both, the same)" % (i + 1, s.get("pid"), e_.get("pid")))
            if s.get("prog") != prog or s.get("argv") != argv:
                msgs.append("log: call %d logged %s %s, want %s %s" % (i + 1, s.get("prog"), s.get("argv"), prog, argv))
            if e_.get("rc") != rc:
                msgs.append("log: call %d logged rc %s, want %s" % (i + 1, e_.get("rc"), rc))
        for rep, state in exp["report"].items():
            i = len(exp["rc"]) + list(exp["report"]).index(rep)
            got = (L[2 * i + 1].get("report") or {}).get("state")
            have["report"][rep] = got
        have["report_forms"] = {}
        for nm, want in exp["report_forms"].items():
            r_ = L[2 * forms[nm] + 1].get("report") or {}
            have["report_forms"][nm] = r_.get("state")
            if r_.get("state") != want:
                msgs.append("report form %s: logged %s, want %s" % (nm, r_, want))
            if nm == "eq_output" and r_.get("path") != oe:
                msgs.append("report form eq_output: logged path %s, want %s" % (r_.get("path"), oe))
    for k, v in exp["rc"].items():
        if have["rc"].get(k) != v:
            msgs.append("rc %s: the recorder ended %s, want %s" % (k, have["rc"].get(k), v))
    for k, v in exp["report"].items():
        if have["report"].get(k) != v:
            msgs.append("report %s: logged %s, want %s" % (k, have["report"].get(k), v))
    # a kill of the recorder from outside takes the real program with it; no end line is written
    n0 = len(pid_rows(env["FAKEQ2_PIDS"]))
    e = dict(env, FAKEQ2_ACT=json.dumps({"sleep": 60}))
    p = subprocess.Popen([cli, "pcb", "drc", "-o", os.path.join(d, "slow.json"), board], env=e,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    fake, ftok = None, None
    deadline = time.time() + 20
    while time.time() < deadline and fake is None:
        ps = pid_rows(env["FAKEQ2_PIDS"])
        if len(ps) > n0:
            fake, ftok = ps[-1]
        time.sleep(0.1)
    if fake is None:
        msgs.append("kill: the fake program did not start")
    else:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            p.kill()
        p.wait()
        deadline = time.time() + 10
        while alive(fake, ftok) and time.time() < deadline:
            time.sleep(0.1)
        if alive(fake, ftok):
            msgs.append("kill: the real program %d still runs after the recorder was killed" % fake)
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/PID", str(fake)], capture_output=True)
        with open(log, encoding="utf-8") as f:
            L2 = [json.loads(x) for x in f if x.strip()]
        last = L2[-1] if L2 else {}
        if last.get("ev") != "start" or (last.get("argv") or [None])[-1] != board:
            msgs.append("kill: the log's last line should be the killed call's start: %s" % last)
    # without the log variable the recorder writes to its fallback file (the driver stops on it)
    e = {k: v for k, v in env.items() if k != "PCBR_Q2_CALLS"}
    subprocess.run([cli, "--version"], env=e, capture_output=True)
    fb = os.path.join(rec, "fallback_calls.jsonl")
    if not (os.path.exists(fb) and os.path.getsize(fb)):
        msgs.append("fallback: no fallback log without PCBR_Q2_CALLS")
    return {"rc": have["rc"], "report": have["report"], "report_forms": have.get("report_forms"),
            "fake_killed": fake is not None and not alive(fake, ftok)}


# ------------------------------------------------------------------------------------------------------------------
# q2seg.py alone, on a stub code tree (P2 check P22)

SEGTREE = os.path.join(FXD, "segtree")
SEGTREE_JD = os.path.join(FXD, "segtree_jd")     # S2: the link routers' sign-off API (no ref_cache, no ref_from)
SEGTREE_LINK = os.path.join(FXD, "segtree_link")  # R133: the link routers' pipeline, kicad_step and signoff shapes
UNKNOWN_SIGNOFF = '''"""signoff.py of a stub tree whose sign-off API q2seg.py does not know (S2): never called."""


def signoff(wd, orig, routes):
    raise AssertionError("called")


def ref_stats(orig):
    raise AssertionError("called")
'''


def c_q2seg_units(work, git, exp, msgs):
    """P2 check P22 (丙): q2seg.py, the helper a sign-off or repair segment runs, had no fixture. On a stub code tree
    (fixtures/drive/segtree: signoff.py, pipeline.py that record how they are called) each command must call the
    tree's own function with the arguments its docstring names, write its result file, and exit 0 (ok), 1 (the code
    raised: an output) or 3 (the tree lacks the function or the module: the run cannot be set up).
    S2 (the coordinator 11-18 07:4x, D's job b): segtree has the ref_cache API (the router at 9c73490), segtree_jd the
    link routers' judge_dir API (e5230fa, 9739c14: no ref_cache, no ref_from); each is called with its own signature.
    A --ref-from on a tree whose ref_stats takes none, and a tree with a signature q2seg.py does not know, exit 3"""
    d = os.path.join(work, "q2seg_units")
    os.makedirs(d)
    tree = os.path.join(d, "tree")
    shutil.copytree(SEGTREE, tree, ignore=shutil.ignore_patterns("__pycache__"))
    bare = os.path.join(d, "tree_nosignoff")
    shutil.copytree(SEGTREE, bare, ignore=shutil.ignore_patterns("__pycache__", "signoff.py"))
    tjd = os.path.join(d, "tree_jd")
    shutil.copytree(SEGTREE_JD, tjd, ignore=shutil.ignore_patterns("__pycache__"))
    tunk = os.path.join(d, "tree_unknown")
    os.makedirs(os.path.join(tunk, "router", "py"))
    with open(os.path.join(tunk, "router", "py", "signoff.py"), "w", encoding="utf-8", newline="\n") as f:
        f.write(UNKNOWN_SIGNOFF)
    wd, jd = os.path.join(d, "wd"), os.path.join(d, "jd")
    os.makedirs(wd)
    os.makedirs(jd)
    with open(os.path.join(wd, "row.json"), "w") as f:
        json.dump({"drc": "x"}, f)
    for n in ("board.pcbr", "opt.routes"):
        with open(os.path.join(wd, n), "w") as f:
            f.write("x\n")
    orig = os.path.join(d, "orig.kicad_pcb")
    with open(orig, "w") as f:
        f.write("(kicad_pcb)\n")
    got = {}
    for name, (args, env_add) in [
            ("signoff", (["signoff", "--code", tree, "--wd", wd, "--jd", jd, "--orig", orig, "--id", "B1"], {})),
            ("signoff_where", (["signoff", "--code", tree, "--wd", wd, "--jd", jd, "--orig", orig, "--id", "B1",
                                "--where", "M3"], {})),
            ("signoff_raises", (["signoff", "--code", tree, "--wd", wd, "--jd", jd, "--orig", orig, "--id", "B1"],
                                {"Q2SEG_STUB_RAISE": "1"})),
            ("signoff_no_module", (["signoff", "--code", bare, "--wd", wd, "--jd", jd, "--orig", orig, "--id", "B1"], {})),
            ("prime_ref", (["prime_ref", "--code", tree, "--jd", jd, "--orig", orig, "--id", "B1"], {})),
            ("repair_pick", (["repair_pick", "--code", tree, "--wd", wd, "--k", "2",
                              "--routes", os.path.join(wd, "opt.routes")], {})),
            ("repair_opt", (["repair_opt", "--code", tree, "--wd", wd, "--k", "2", "--pcbr", "pcbr.exe",
                             "--time-limit", "30", "--backstop", "90"], {})),
            # S2: the link routers' API
            ("signoff_jd", (["signoff", "--code", tjd, "--wd", wd, "--jd", jd, "--orig", orig, "--id", "B1"], {})),
            ("signoff_jd_where", (["signoff", "--code", tjd, "--wd", wd, "--jd", jd, "--orig", orig, "--id", "B1",
                                   "--where", "M3"], {})),
            ("prime_jd", (["prime_ref", "--code", tjd, "--jd", jd, "--orig", orig, "--id", "B1"], {})),
            ("prime_jd_ref_from", (["prime_ref", "--code", tjd, "--jd", jd, "--orig", orig, "--id", "B1",
                                    "--ref-from", os.path.join(d, "fr")], {})),
            ("signoff_unknown", (["signoff", "--code", tunk, "--wd", wd, "--jd", jd, "--orig", orig, "--id", "B1"], {})),
            ("prime_unknown", (["prime_ref", "--code", tunk, "--jd", jd, "--orig", orig, "--id", "B1"], {}))]:
        sub_tree = tjd if "_jd" in name else (tunk if name.endswith("_unknown") else tree)
        log = os.path.join(d, "%s.log.jsonl" % name)
        res = os.path.join(d, "%s.result.json" % name)
        env = dict(os.environ, Q2SEG_STUB_LOG=log, **env_add)
        p = subprocess.run([PY, "-I", os.path.join(HERE, "q2seg.py")] + args + ["--result", res], env=env,
                           capture_output=True, text=True)
        r = jload(res) or {}
        calls = [json.loads(x) for x in open(log, encoding="utf-8")] if os.path.exists(log) else []
        got[name] = {"exit": p.returncode, "ok": r.get("ok"), "missing": r.get("missing"), "error": r.get("error"),
                     "calls": [c_["fn"] for c_ in calls], "api": r.get("api")}
        want = exp["subs"][name]
        for k, v in want.items():
            if k == "error_has":
                if v not in str(r.get("error")):
                    msgs.append("%s: error %r lacks %r" % (name, r.get("error"), v))
            elif k == "args_absent":
                # S2: the judge_dir API is never handed ref_cache / ref_from (the stub logs only its own parameters)
                c0 = calls[0] if calls else {}
                for ak in v:
                    if ak in c0:
                        msgs.append("%s: %s called with %s=%r, a parameter it does not have" % (name, c0.get("fn"), ak,
                                                                                               c0.get(ak)))
            elif k == "args":
                c0 = calls[0] if calls else {}
                for ak, av in v.items():
                    hv = c0.get(ak)
                    if isinstance(av, str):
                        av = os.path.normcase(os.path.normpath(av.replace("<WD>", wd).replace("<JD>", jd).replace("<ORIG>", orig)))
                        hv = os.path.normcase(os.path.normpath(hv)) if isinstance(hv, str) else hv
                    if hv != av:
                        msgs.append("%s: %s called with %s=%r, want %r" % (name, c0.get("fn"), ak, c0.get(ak), av))
            elif k == "files":
                for fn_ in v:
                    if not os.path.exists(os.path.join(wd, fn_)):
                        msgs.append("%s: %s not written" % (name, fn_))
            elif got[name].get(k, r.get(k)) != v:
                msgs.append("%s: %s want %r, have %r (stderr %s)" % (name, k, v, got[name].get(k, r.get(k)),
                                                                    p.stderr.strip()[-300:]))
        for c_ in calls:
            if not os.path.normcase(c_.get("file", "")).startswith(os.path.normcase(sub_tree + os.sep)):
                msgs.append("%s: %s ran from %s, not the code tree" % (name, c_.get("fn"), c_.get("file")))
    got.update(q2seg_link_units(d, exp, msgs))
    return got


def q2seg_link_units(d, exp, msgs):
    """R133 (the coordinator 11-18 13:3x, item 2): q2seg.py route and reference, 1.11's routing and reference segments,
    on a stub tree with the link routers' shapes (fixtures/drive/segtree_link). route runs the tree's own pipeline.py
    --from-stage S3 with the tree's real pcbr, the plan's pcbr map entry for the tree's PACKAGE.json commit, checked by
    sha256; reference runs the pin job's steps S0j, S0h and ref_stats (pins/pin_tool.py PackSteps) with the tree's own
    functions, each told by its parameter names. A tree of another shape, a commit the map does not hold, a pcbr whose
    bytes are not the map's, a missing argument and a command line q2seg.py cannot parse exit 3, never 1 or 2.
    chk_q2fix (the coordinator 11-18 15:0x): 甲1 S0j's limit is the pin's s0j_limit, max(LIMITS["S0"], LIMITS_M["S0"])
    of the tree's pipeline (300 with LIMITS_M 300, 120 with 90, exit 3 without LIMITS_M); 乙1 the router's own KeyError
    in S0j is a failed run (exit 1), not a set-up stop; 乙2 an environment stop (the tree's KicadRunStop in reference,
    the child's STOP_RC 79 in route) exits 3; 乙3 reference runs without the tree's ingest.REF_ENV_KEYS (a tree that
    states none exits 3), as the pin's step_env; 乙5 route without --threads exits 3"""
    tl = os.path.join(d, "tree_link")
    shutil.copytree(SEGTREE_LINK, tl, ignore=shutil.ignore_patterns("__pycache__"))
    write_package(tl, OLD_C)
    tl_new = os.path.join(d, "tree_link_new")                   # a commit the map does not name
    shutil.copytree(SEGTREE_LINK, tl_new, ignore=shutil.ignore_patterns("__pycache__"))
    write_package(tl_new, NEW_C)
    tl_old = os.path.join(d, "tree_link_oldapi")                # pipeline.py of another shape (segtree's: no S0j steps)
    shutil.copytree(SEGTREE_LINK, tl_old, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(os.path.join(SEGTREE, "router", "py", "pipeline.py"), os.path.join(tl_old, "router", "py", "pipeline.py"))
    write_package(tl_old, OLD_C)

    def variant(name, edit):
        """chk_q2fix 甲1 / 乙3: a copy of the stub tree, one file's text edited (file, old text, new text)"""
        t = os.path.join(d, name)
        shutil.copytree(SEGTREE_LINK, t, ignore=shutil.ignore_patterns("__pycache__"))
        write_package(t, OLD_C)
        fp = os.path.join(t, "router", "py", edit[0])
        with open(fp, encoding="utf-8") as f:
            text = f.read()
        if edit[1] not in text:
            msgs.append("variant %s: %r not in the stub's %s" % (name, edit[1], edit[0]))
        with open(fp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text.replace(edit[1], edit[2]))
        return t
    lm = 'LIMITS_M = {"S0": 300, '
    tl_m90 = variant("tree_link_m90", ("pipeline.py", lm, 'LIMITS_M = {"S0": 90, '))        # max(120, 90) = 120
    tl_nom = variant("tree_link_no_limits_m", ("pipeline.py", lm, 'LIMITS_OTHER = {"S0": 300, '))
    tl_nok = variant("tree_link_no_ref_env", ("ingest.py", "REF_ENV_KEYS = (", "OTHER_KEYS = ("))
    pcbr = os.path.join(d, "bin", "pcbr")
    os.makedirs(os.path.dirname(pcbr))
    with open(pcbr, "wb") as f:
        f.write(b"stand-in pcbr binary of commit %s\n" % OLD_C.encode())
    good = os.path.join(d, "pcbr_map.json")
    jdump(good, {OLD_C: {"path": pcbr, "sha256": sha_f(pcbr)}})
    bad = os.path.join(d, "pcbr_map_badsha.json")
    jdump(bad, {OLD_C: {"path": pcbr, "sha256": "f" * 64}})
    orig = os.path.join(d, "orig_link.kicad_pcb")
    with open(orig, "w", newline="\n") as f:
        f.write("(kicad_pcb link)\n")
    got = {}
    th = ["--threads", "4"]
    cases = [
        ("route", "route", tl, {}, ["--pcbr-map", good] + th),
        ("route_fails", "route", tl, {"Q2SEG_STUB_ROUTE_RC": "1"}, ["--pcbr-map", good] + th),
        ("route_unknown", "route", os.path.join(d, "tree"), {}, ["--pcbr-map", good] + th),
        ("route_not_in_map", "route", tl_new, {}, ["--pcbr-map", good] + th),
        ("route_pcbr_sha", "route", tl, {}, ["--pcbr-map", bad] + th),
        ("route_no_map", "route", tl, {}, [] + th),
        ("route_bad_args", "route", tl, {}, ["--pcbr-map", good, "--bogus", "1"] + th),
        ("route_no_threads", "route", tl, {}, ["--pcbr-map", good]),                       # 乙5: no default of 4
        ("route_env_stop", "route", tl, {"Q2SEG_STUB_ROUTE_RC": "79"}, ["--pcbr-map", good] + th),   # 乙2
        ("reference", "reference", tl, {}, ["--pcbr-map", good]),
        ("reference_s0h_fails", "reference", tl, {"Q2SEG_STUB_S0H_RC": "1"}, ["--pcbr-map", good]),
        ("reference_no_human", "reference", tl, {"Q2SEG_STUB_EMPTY_HUMAN": "1"}, ["--pcbr-map", good]),
        ("reference_unknown", "reference", tl_old, {}, ["--pcbr-map", good]),
        ("reference_pcbr_sha", "reference", tl, {}, ["--pcbr-map", bad]),
        ("reference_limit_m90", "reference", tl_m90, {}, ["--pcbr-map", good]),             # 甲1
        ("reference_no_limits_m", "reference", tl_nom, {}, ["--pcbr-map", good]),           # 甲1
        ("reference_keyerror", "reference", tl, {"Q2SEG_STUB_PASS1_RAISE": "KeyError"}, ["--pcbr-map", good]),  # 乙1
        ("reference_env_stop", "reference", tl, {"Q2SEG_STUB_PASS1_RAISE": "KicadRunStop"}, ["--pcbr-map", good]),
        ("reference_ref_env", "reference", tl, {"PCBR_HUMAN_REF": "1", "KBOARD_REFILL_TIMEOUT": "7"},
         ["--pcbr-map", good]),                                                               # 乙3
        ("reference_no_ref_env_keys", "reference", tl_nok, {}, ["--pcbr-map", good])]        # 乙3
    for name, cmd, tree, env_add, extra in cases:
        sd = os.path.join(d, name)
        wd, jd = os.path.join(sd, "wd"), os.path.join(sd, "jd")
        os.makedirs(wd)
        with open(os.path.join(wd, "board.pcbr"), "w", newline="\n") as f:
            f.write("board model B1\n")                           # S0's, staged before routing
        log = os.path.join(sd, "calls.jsonl")
        res = os.path.join(sd, "seg.json")
        args = [cmd, "--code", tree, "--orig", orig, "--id", "B1", "--result", res] + \
            (["--wd", wd] if cmd == "route" else ["--jd", jd]) + extra
        p = subprocess.run([PY, "-I", os.path.join(HERE, "q2seg.py")] + args, env=dict(os.environ, Q2SEG_STUB_LOG=log,
                                                                                       **env_add),
                           capture_output=True, text=True)
        r = jload(res) or {}
        calls = [json.loads(x) for x in open(log, encoding="utf-8")] if os.path.exists(log) else []
        g = got[name] = {"exit": p.returncode, "ok": r.get("ok"), "missing": r.get("missing"),
                         "calls": [c_["fn"] for c_ in calls], "rc": r.get("rc"), "api": r.get("api"),
                         "pcbr": (r.get("pcbr") or {}).get("sha256"), "s0h": r.get("s0h")}
        want = exp["link_subs"][name]
        for k, v in want.items():
            if k == "error_has":
                if v not in str(r.get("error")):
                    msgs.append("%s: error %r lacks %r (stderr %s)" % (name, r.get("error"), v, p.stderr.strip()[-200:]))
            elif k == "stderr_has":
                if v not in p.stderr:
                    msgs.append("%s: stderr %r lacks %r" % (name, p.stderr.strip()[-300:], v))
            elif k == "pcbr_is_map":
                if g["pcbr"] != sha_f(pcbr) or os.path.normcase((r.get("pcbr") or {}).get("path") or "") != os.path.normcase(pcbr):
                    msgs.append("%s: the pcbr run %s, want the map's %s" % (name, r.get("pcbr"), pcbr))
            elif k == "call_args":
                for i, kv in v.items():
                    c0 = calls[int(i)] if len(calls) > int(i) else {}
                    for ak, av in kv.items():
                        if c0.get(ak) != av:
                            msgs.append("%s: call %s %s %s=%r, want %r" % (name, i, c0.get("fn"), ak, c0.get(ak), av))
            elif k == "jd_files":
                for fn_ in v:
                    if not os.path.exists(os.path.join(jd, *fn_.split("/"))):
                        msgs.append("%s: jd/%s not written" % (name, fn_))
            elif k == "jd_absent":
                for fn_ in v:
                    if os.path.exists(os.path.join(jd, *fn_.split("/"))):
                        msgs.append("%s: jd/%s is there" % (name, fn_))
            elif k == "wd_files":
                for fn_ in v:
                    if not os.path.exists(os.path.join(wd, fn_)):
                        msgs.append("%s: wd/%s not written" % (name, fn_))
            elif k == "s0h_has":
                for sk, sv in v.items():
                    if (g["s0h"] or {}).get(sk) != sv:
                        msgs.append("%s: s0h %s=%r, want %r" % (name, sk, (g["s0h"] or {}).get(sk), sv))
            elif g.get(k) != v:
                msgs.append("%s: %s want %r, have %r (stderr %s)" % (name, k, v, g.get(k), p.stderr.strip()[-300:]))
        for c_ in calls:
            if not os.path.normcase(c_.get("file", "")).startswith(os.path.normcase(tree + os.sep)):
                msgs.append("%s: %s ran from %s, not the code tree" % (name, c_.get("fn"), c_.get("file")))
    return got


def seg_api_case(work, git, exp, msgs, name, stub):
    """S2 (the coordinator 11-18 07:4x; D's job b): the self-test's and 1.11's shape on stand-in code trees whose
    signoff module has one sign-off API (stub: SEGTREE_JD the link routers', SEGTREE the ref_cache one). One board, two
    segments run by q2seg.py as a real plan runs them: prime (prime_ref: the human reference into jd/ref) and signoff
    (one sign-off, its reference the frozen jd/ref/ref_stats.json of prime's first clean old run, 2.0.2, 2.0.3). Both
    arms' trees answer alike, so the reading is an identity PASS. Besides the reading: every run's seg.json names the
    API q2seg.py told from the tree (exp prime_api, signoff_api) and ok; each call (the stub's jd/stub_calls.jsonl)
    has the run's own folders, and on the judge_dir API no ref_cache / ref_from; every sign-off row read the frozen
    reference (its sha256 is the frozen file's)"""
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    for arm, t in c.trees.items():
        shutil.copyfile(os.path.join(stub, "router", "py", "signoff.py"), os.path.join(t, "router", "py", "signoff.py"))
        write_package(t, OLD_C if arm == "old" else NEW_C)
    pcb = c.stored("B1", "pcb", "(kicad_pcb B1)\n")
    q2s = ["<PY>", "-I", "<Q2>/q2seg.py"]
    prime = segment("prime", False, [pcb])
    prime.update(row=None, hands_on=["jd/ref/ref_stats.json"])
    prime["run"].update(argv=q2s + ["prime_ref", "--code", "<CODE>", "--result", "<RUN>/seg.json", "--jd", "<JD>",
                                    "--orig", "<IN:pcb>", "--id", "<BOARD>"], setup_rc=[3], outcome={"rc_ok": [0]})
    staged = []                         # 2.0.3: the sign-off reads staged routes (and the board model)
    for n, rel, text in (("board_pcbr", "wd/board.pcbr", "board model B1\n"), ("opt_routes", "wd/opt.routes", "routes B1\n")):
        e = c.stored("B1", n, text)
        e["to"] = rel
        staged.append(e)
    so = segment("signoff", False, [dict(pcb)] + staged + [{"board": "*", "name": "ref_stats",
                                                             "from": {"segment": "prime", "file": "jd/ref/ref_stats.json"},
                                                             "to": "jd/ref/ref_stats.json"}])
    so.update(row="wd/row.json", hands_on=[])
    so["run"].update(argv=q2s + ["signoff", "--code", "<CODE>", "--result", "<RUN>/seg.json", "--wd", "<WD>", "--jd",
                                 "<JD>", "--orig", "<IN:pcb>", "--id", "<BOARD>"], setup_rc=[3], outcome={"rc_ok": [0]})
    p = eb_kept_kinds(plan_for(c, [prime, so], ["B1"]))     # E1: sign-off's frozen input in the expected bytes
    p["coverage"] = [{"function": "fakeseg.behave", "board": "B1", "arm": "new", "segment": "signoff",
                      "evidence": {"name": "ran", "file": "wd/row.json", "json": "/ref_sha256", "op": "present"}}]
    rc, secs = run_driver(c, commit_plan(c, p, git), git=git)
    check(c, exp, rc, msgs)
    runs = all_runs(c.out)
    src = os.path.join(c.out, *exp["frozen_from"].split("/"))
    fb = kread(src, "jd/ref/ref_stats.json")
    fsha = sha_b(fb) if fb is not None else None
    if fsha is None:
        msgs.append("the frozen reference %s/jd/ref/ref_stats.json cannot be read" % exp["frozen_from"])
    fz = next((r for r in jload(os.path.join(c.out, "FROZEN.json"), []) or []
               if (r.get("segment"), r.get("board"), r.get("name")) == ("signoff", "B1", "ref_stats")), None)
    if not fz or (fz.get("source") or {}).get("run") != exp["frozen_from"] or fz.get("sha256") != fsha:
        msgs.append("FROZEN.json signoff/B1/ref_stats %s, want from %s with sha256 %s" % (fz, exp["frozen_from"], fsha))
    got = {"exit": rc, "runs": {}, "frozen_sha256": fsha}
    for key, rdir in sorted(runs.items()):
        seg, bid, rn = key.split("/")
        r = kjload(rdir, "seg.json") or {}
        cl = [json.loads(x) for x in (kread(rdir, "jd/stub_calls.jsonl") or b"").decode("utf-8").splitlines() if x.strip()]
        row = kjload(rdir, "wd/row.json") if seg == "signoff" else None
        g = got["runs"][key] = {"ok": r.get("ok"), "api": r.get("api"), "calls": [x.get("fn") for x in cl],
                                "ref_sha256": (row or {}).get("ref_sha256")}
        w_api = exp["prime_api"] if seg == "prime" else exp["signoff_api"]
        if r.get("ok") is not True or r.get("api") != w_api:
            msgs.append("%s: seg.json ok %s api %s, want ok true api %s (error %s)" % (key, r.get("ok"), r.get("api"),
                                                                                    w_api, str(r.get("error"))[-300:]))
        want_fn = "ref_stats" if seg == "prime" else "signoff"
        if g["calls"] != [want_fn]:
            msgs.append("%s: the tree's calls %s, want [%s]" % (key, g["calls"], want_fn))
            continue
        c0 = cl[0]
        rp = os.path.join(c.out, "runs", seg, bid, "w")         # the run path, the same for every run of the board
        nj = lambda x: os.path.normcase(os.path.normpath(x)) if isinstance(x, str) else x   # noqa: E731
        if seg == "prime":
            if nj(c0.get("ref_dir")) != nj(os.path.join(rp, "jd", "ref")):
                msgs.append("%s: ref_stats into %s, want the run's jd/ref" % (key, c0.get("ref_dir")))
        else:
            if nj(c0.get("judge_dir")) != nj(os.path.join(rp, "jd")) or nj(c0.get("out")) != nj(os.path.join(rp, "wd", "row.json")):
                msgs.append("%s: signoff judge_dir %s out %s, want the run's jd and wd/row.json" % (
                    key, c0.get("judge_dir"), c0.get("out")))
            if g["ref_sha256"] != fsha:
                msgs.append("%s: the sign-off read a reference with sha256 %s, not the frozen one %s" % (
                    key, g["ref_sha256"], fsha))
            if (row or {}).get("routes_sha256") != staged[1]["sha256"]:
                msgs.append("%s: the sign-off read routes with sha256 %s, not the staged wd/opt.routes %s" % (
                    key, (row or {}).get("routes_sha256"), staged[1]["sha256"]))
        if exp["signoff_api"] == "judge_dir":
            extra = [k for k in ("ref_cache", "ref_from") if k in c0]
            if extra:
                msgs.append("%s: %s called with %s, which the judge_dir API does not have" % (key, want_fn, extra))
        elif seg == "signoff" and nj(c0.get("ref_cache")) != nj(os.path.join(rp, "jd", "ref")):
            msgs.append("%s: ref_cache %s, want the run's jd/ref" % (key, c0.get("ref_cache")))
    if len(got["runs"]) != exp["n_runs"]:
        msgs.append("runs kept: %d, want %d" % (len(got["runs"]), exp["n_runs"]))
    return got


def c_seg_api_link(work, git, exp, msgs):
    """S2: the link routers' sign-off API (no ref_cache, no ref_from; the reference read at <judge dir>/ref), as 1.11's
    arms (link 1 against link 2) and the self-test's: prime and sign-off through q2seg.py, the frozen reference read
    by every sign-off; before S2 every prime run raised TypeError (rc 1) and the driver stopped before sign-off"""
    return seg_api_case(work, git, exp, msgs, "seg_api_link", SEGTREE_JD)


def c_seg_api_cache(work, git, exp, msgs):
    """S2: the ref_cache API (the router at 9c73490 / 0efc440, which q2seg.py was first written against): the same
    plan, ref_cache=J/ref handed to every sign-off"""
    return seg_api_case(work, git, exp, msgs, "seg_api_cache", SEGTREE)


def c_seg_route_ref(work, git, exp, msgs):
    """R133 (the coordinator 11-18 13:3x, item 2): 1.11's segments reference and routing end to end, run by q2seg.py as
    a real plan runs them (setup_rc [3]), on stand-in trees with the link routers' shapes (fixtures/drive/segtree_link),
    one per arm (PACKAGE.json commits OLD_C and NEW_C). Each arm's pcbr is a stand-in file the plan's pcbr map names
    (map: a frozen input of each segment, one per board, the same file). reference: the pin job's steps S0j, S0h, ref_stats on the human
    board (MERGED 1.11:141); routing: the tree's pipeline.py --from-stage S3 on S0's staged board model. Both arms answer
    alike, so B1 reads PASS (the reading VOID only for want of 2.4.5's self-test, as seg_api_link). Besides: every run's
    seg.json ok with the pcbr of its own arm's commit (path and sha256 as the map names them); the stub's calls in the
    run's own folders, in the steps' order"""
    c = Case(work, "seg_route_ref", {"suffix": ""}, {"suffix": "", "note": "new"})
    for arm, t in c.trees.items():
        for n in ("pipeline.py", "signoff.py", "kicad_step.py", "ingest.py"):
            shutil.copyfile(os.path.join(SEGTREE_LINK, "router", "py", n), os.path.join(t, "router", "py", n))
        write_package(t, OLD_C if arm == "old" else NEW_C)
    bins = {}
    for arm, cm in (("old", OLD_C), ("new", NEW_C)):
        bp = os.path.join(c.inputs, "bin_%s" % arm, "pcbr")      # one file name: the stub records it by name only
        os.makedirs(os.path.dirname(bp))
        with open(bp, "wb") as f:
            f.write(b"stand-in pcbr of the %s arm's commit %s\n" % (arm.encode(), cm.encode()))
        bins[cm] = {"path": bp, "sha256": sha_f(bp)}
    mp = os.path.join(c.inputs, "pcbr_map.json")
    jdump(mp, bins)
    pmap = {"board": "B1", "name": "pcbr_map", "path": mp, "sha256": sha_f(mp)}     # '*' is for inputs taken from a run
    pcb = c.stored("B1", "pcb", "(kicad_pcb B1)\n")
    q2s = ["<PY>", "-I", "<Q2>/q2seg.py"]
    ref = segment("reference", False, [pcb, pmap])
    ref.update(row=None, hands_on=[], reference={"how": "computed", "why": "1.11 (MERGED:141): the pin job's steps"})
    ref["run"].update(argv=q2s + ["reference", "--code", "<CODE>", "--result", "<RUN>/seg.json", "--jd", "<JD>", "--orig",
                                  "<IN:pcb>", "--id", "<BOARD>", "--pcbr-map", "<IN:pcbr_map>"],
                      setup_rc=[3], outcome={"rc_ok": [0]})
    bm = c.stored("B1", "board_pcbr", "board model B1\n")
    bm["to"] = "wd/board.pcbr"          # S0's board model, staged (2.0.2)
    rt = segment("routing", False, [dict(pcb), dict(pmap), bm])
    rt.update(row="wd/row.json", hands_on=[])
    rt["run"].update(argv=q2s + ["route", "--code", "<CODE>", "--result", "<RUN>/seg.json", "--wd", "<WD>", "--orig",
                                 "<IN:pcb>", "--id", "<BOARD>", "--threads", "4", "--pcbr-map", "<IN:pcbr_map>"],
                     setup_rc=[3], outcome={"rc_ok": [0]})
    p = eb_kept_kinds(plan_for(c, [ref, rt], ["B1"]))
    p["coverage"] = [{"function": "fakeseg.behave", "board": "B1", "arm": "new", "segment": "routing",
                      "evidence": {"name": "ran", "file": "wd/row.json", "json": "/ok", "op": "present"}}]
    rc, secs = run_driver(c, commit_plan(c, p, git), git=git)
    check(c, exp, rc, msgs)
    runs = all_runs(c.out)
    got = {"exit": rc, "runs": {}}
    for key, rdir in sorted(runs.items()):
        seg, bid, rn = key.split("/")
        r = kjload(rdir, "seg.json") or {}
        info = kjload(rdir, "RUN.json") or {}
        log = "jd/stub_calls.jsonl" if seg == "reference" else "wd/stub_calls.jsonl"
        cl = [json.loads(x) for x in (kread(rdir, log) or b"").decode("utf-8").splitlines() if x.strip()]
        g = got["runs"][key] = {"ok": r.get("ok"), "cmd": r.get("cmd"), "calls": [x.get("fn") for x in cl],
                                "pcbr": r.get("pcbr"), "commit": info.get("commit")}
        if r.get("ok") is not True or r.get("cmd") != seg.replace("routing", "route"):
            msgs.append("%s: seg.json ok %s cmd %s (error %s)" % (key, r.get("ok"), r.get("cmd"), str(r.get("error"))[-300:]))
        want_p = bins.get(info.get("commit")) or {}
        pc = r.get("pcbr") or {}
        if pc.get("commit") != info.get("commit") or pc.get("sha256") != want_p.get("sha256") or \
                os.path.normcase(pc.get("path") or "") != os.path.normcase(want_p.get("path") or "?"):
            msgs.append("%s: pcbr %s, want the map's entry for the run's commit %s: %s" % (key, pc, info.get("commit"),
                                                                                         want_p))
        if g["calls"] != exp["tree_calls"][seg]:
            msgs.append("%s: the tree's calls %s, want %s" % (key, g["calls"], exp["tree_calls"][seg]))
        if seg == "routing" and cl and (cl[0].get("from_stage"), cl[0].get("threads")) != ("S3", 4):
            msgs.append("%s: pipeline.py run with --from-stage %s --threads %s, want S3 and 4" % (
                key, cl[0].get("from_stage"), cl[0].get("threads")))
    if len(got["runs"]) != exp["n_runs"]:
        msgs.append("runs kept: %d, want %d" % (len(got["runs"]), exp["n_runs"]))
    return got


A10_IDS = ("H04_antmicro-rdimm-ddr5-tester", "H07_antmicro-osm-l-bmc-som", "H11_antmicro-arv-som-starfive-jh7100",
           "H12_antmicro-stm32h7-hdmi-board", "H14_zynqpcb-dftboard-juliancoy", "H15_olimex-imx8mp-som-rev-b",
           "H27_antmicro-lpddr5-testbed", "H37_thunderscope-rev-5-3", "H38_haasoscope-pro-adc-fpga-board",
           "H41_antmicro-oculink-10gbe-adapter")


def c_plan_selftest_b(work, git, exp, msgs):
    """R132 (the coordinator 11-18 13:3x, item 1): 2.1.3 (b) puts its 14 boards in every test (1.11's rule); the 2.7.1
    self-test runs the old code in both arms on the boards of 2.1.3 (a) (MERGED:516). q2plan.validate on real plans
    (no fixture key): the self-test's own plan (driver.parallel.selftest "this", commits old = new, no changed file) on
    the ten (a) boards with (b) empty: accepted; the same with old and new different and a changed file (a test such
    as 1.11): refused for (b) alone; the self-test's marker with one more board on line d: refused for (b) alone; a
    plan naming its self-test's GATE.json (a test) with old = new: refused for (b) alone; real_plan's own (the 14 (b)
    boards): accepted, as before"""
    c = Case(work, "plan_selftest_b", {"suffix": ""}, {"suffix": "", "note": "new"})
    base = json.loads(json.dumps(real_plan(c)))

    def st(p):
        p["commits"]["new"] = p["commits"]["old"]
        p["changed_files"], p["changed_functions"], p["coverage"] = [], [], []
        p["boards"] = [{"id": b, "lines": ["a"], "target": False} for b in A10_IDS]
        p["board_rule"] = {"a": list(A10_IDS), "b": {"file": q2plan.Q_EQUIV_FILE, "sha256": q2plan.Q_EQUIV_SHA, "ids": []},
                           "c": [], "d": []}
        p["segments"][0]["inputs"] = [c.stored(b, "brd", "board %s\n" % b) for b in A10_IDS]

    def v_test(p):
        st(p)
        p["commits"]["new"] = base["commits"]["new"]
        p["changed_files"] = base["changed_files"]

    def v_other_line(p):
        st(p)
        p["boards"].append({"id": "X1", "lines": ["d"], "target": False})
        p["board_rule"]["d"] = [{"id": "X1", "why": "fixture: a board on another line"}]
        p["segments"][0]["inputs"].append(c.stored("X1", "brd", "board X1\n"))

    def v_gate_named(p):
        st(p)
        p["driver"]["parallel"]["selftest"] = {"path": os.path.join(c.dir, "GATE.json"), "sha256": "a" * 64}

    want = {"selftest_no_b": True, "test_no_b": False, "selftest_other_line": False, "test_gate_named_no_b": False,
            "real_plan": True}
    got = {}
    for name, f in (("selftest_no_b", st), ("test_no_b", v_test), ("selftest_other_line", v_other_line),
                    ("test_gate_named_no_b", v_gate_named), ("real_plan", lambda p: None)):
        p = json.loads(json.dumps(base))
        f(p)
        try:
            q2plan.validate(p)
            got[name] = {"ok": True}
        except q2plan.PlanError as e:
            parts = str(e).split("; ")
            b_ = [x for x in parts if x.startswith(("board_rule b must be", "only a fixture plan"))]
            got[name] = {"ok": False, "b": b_, "other": [x for x in parts if x not in b_][:3]}
        g = got[name]
        if want[name]:
            if not g["ok"]:
                msgs.append("%s: want accepted, have %s" % (name, g))
        elif g["ok"] or not g["b"] or g["other"]:
            msgs.append("%s: want refused for board_rule b alone (2.1.3 (b)), have %s" % (name, g))
    return got


# ------------------------------------------------------------------------------------------------------------------
# q2quiet.ps1 alone, on a replayed machine state (P2 check P6)

def c_quiet_pairing(work, git, exp, msgs):
    """P2 check P6 (乙): q2quiet.ps1 must pair its two perf samples by process (IDProcess and its start time,
    ElapsedTime's raw value), not by the counter instance name, which shifts (python, python#1, ...) when a process of
    the same name ends or starts. The checker's example, replayed: two foreign python processes; the older (pid 1111)
    ends between the samples and the other (pid 2222) goes from python#1 to python; pid 2222 used 3 cores. And a
    foreign process (node, pid 4444) that started 1 s before the second sample and used 0.9 s: 0.9 cores. The check
    must FAIL (exit 1) with max_single=3 and foreign_sum_cores=3.9 (rule 6: no single foreign process above 1 core)"""
    d = os.path.join(work, "quiet_pairing")
    os.makedirs(d)
    T0, T1, F = 10 ** 9, 10 ** 9 + 5 * 10 ** 7, 10 ** 7          # 100 ns; the samples 5 s apart

    def row(name, pid, start, cpu, ts):
        return {"Name": name, "IDProcess": pid, "ElapsedTime": start, "PercentProcessorTime": cpu,
                "Timestamp_Sys100NS": ts, "Timestamp_Object": ts, "Frequency_Object": F}
    first = [row("Idle", 0, 0, 0, T0), row("System", 4, 0, 0, T0), row("python", 1111, 100, 0, T0),
             row("python#1", 2222, 200, 0, T0), row("_Total", 0, 0, 0, T0)]
    second = [row("Idle", 0, 0, 2 * 10 ** 8, T1), row("System", 4, 0, 25 * 10 ** 5, T1),
              row("python", 2222, 200, 15 * 10 ** 7, T1), row("node", 4444, T1 - 10 ** 7, 9 * 10 ** 6, T1),
              row("_Total", 0, 0, 0, T1)]
    rp = os.path.join(d, "replay.json")
    jdump(rp, {"free_gb": 20, "head_gb": 20, "first": first, "second": second,
               "procs": [{"ProcessId": 4, "ParentProcessId": 0}, {"ProcessId": 2222, "ParentProcessId": 900},
                         {"ProcessId": 4444, "ParentProcessId": 900}]})
    log = os.path.join(d, "FOREIGN.log")
    p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "q2quiet.ps1"),
                        "-Exclude", "1", "-Log", log, "-Replay", rp], capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    if p.returncode != exp["exit"]:
        msgs.append("exit: want %s, have %s: %s" % (exp["exit"], p.returncode, out.strip()[-600:]))
    for s in exp["out_has"]:
        if s not in out:
            msgs.append("output: want %r in %r" % (s, out.strip()[-600:]))
    return {"exit": p.returncode, "out": out.strip()[-600:]}


def c_box_kcfg_env(work, git, exp, msgs):
    """F-05 (乙; JM:246 'On every platform, every KiCad process we start, scored or not, has KICAD_CONFIG_HOME and
    KICAD_CACHE_HOME set to a private copy of the pinned template'; the coordinator: the box env as link 1's
    kcfg.env_for from 36f14e6, all four variables): the driver's per-job keys (q2drive.KCFG_ENV, the table the plan's
    kicad_config.env must equal) resolved for one run's kicad folder are, on each platform, what the judge repo's
    box/kcfg.py env_for gives for that run's copy, cache and folder"""
    import importlib.util
    sys.path.insert(0, HERE)
    import q2drive
    spec = importlib.util.spec_from_file_location("q2fx_kcfg", os.path.join(JUDGE, "box", "kcfg.py"))
    kc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kc)
    base = os.path.join(work, "box_kcfg_env", "run", "kicad")
    copy, cache = os.path.join(base, "config"), os.path.join(base, "cache")
    toks = q2drive.kcfg_tokens(base) if hasattr(q2drive, "kcfg_tokens") else {
        "<KJOB>": base, "<KXDG_CONFIG>": copy, "<KXDG_CACHE>": cache, "<KCONFIG>": os.path.join(copy, "kicad"),
        "<KCACHE>": os.path.join(cache, "kicad")}
    got = {}
    for plat, is_win in (("pc", True), ("box", False)):
        mine = {k: toks.get(v, v) for k, v in q2drive.KCFG_ENV[plat].items()}
        want = kc.env_for(copy, cache, base, is_win)
        got[plat] = {"driver": sorted(mine), "env_for": sorted(want)}
        if mine != want:
            d = sorted(k for k in set(mine) | set(want) if mine.get(k) != want.get(k))
            msgs.append("%s: the driver's per-job keys differ from box/kcfg.py env_for(is_win=%s) in %s" % (plat, is_win, d))
    return got


# Part 7 item 6: what a run does in the fake world follows its board and its own name (fakeseg.py's name keys), never
# the order in which runs of several boards started
PAR_SCHED = {"sg/B1": {"old_2": {"drc": {"rc": FAULT}}},
             "sg/B2": {"old_5": {"drc": {"rc": FAULT}}, "new_2": {"drc": {"rc": FAULT}}},
             "sg/B3": {"new_2": {"value": "B"}, "old_12": {"value": "B"}}}


def first_diff(a, b, path=""):
    """the first JSON path at which two documents differ, for the message"""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return "%s/%s (only in %s)" % (path, k, "N=1" if k in a else "N=k")
            d = first_diff(a[k], b[k], "%s/%s" % (path, k))
            if d:
                return d
        return None
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_diff(x, y, "%s/%d" % (path, i))
            if d:
                return d
        return None if len(a) == len(b) else "%s (lengths %d / %d)" % (path, len(a), len(b))
    return None if a == b else "%s: %r / %r" % (path, a, b)


def c_parallel_same(work, git, exp, msgs):
    """item 6 (the director's fixture): one plan run with N = 1 and with N = 3 gives the same decision, byte for byte.
    Three boards, a KiCad segment, crashes on old_2 of B1, old_5 and new_2 of B2 (each replaced), and on B3 a value of
    new_2 that only the extra controls' old_12 shows (10 more old runs). The two plans differ in driver.parallel.n and
    in the fake world's state folder only. Checked: each run as a case of its own (EXPECTED runs: exit, GATE.json's N,
    runs of two boards at once or never, the boards' verdicts, G1-G22); DECISION.json of the two runs byte for byte;
    each board's verdicts and its runs (name, arm, status) in READING.json the same"""
    c = Case(work, "parallel_same", {"suffix": ""}, {"suffix": "", "note": "new"}, schedule=PAR_SCHED)
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2", "B3")]
    # the two plans differ in driver.parallel.n only: both name the case's one state folder of the fake world; after
    # the N = 1 run and its checks that folder is renamed to state_n1 and made again from its two starting files
    seed = {n_: open(os.path.join(c.state, n_), "rb").read() for n_ in ("schedule.json", "quiet.json")
            if os.path.isfile(os.path.join(c.state, n_))}
    plans = {}
    bf = busy_from(c, 1)                    # Part 8 item 4: N = 3 names a measurement of one run's busy cores
    for n in (1, 3):
        p = plan_for(c, [segment("sg", True, ins)], ["B1", "B2", "B3"])
        p["driver"]["parallel"]["n"] = n
        if n > 1:
            p["driver"]["parallel"].update(busy_cores_per_run=1, busy_from=dict(bf))
        plans[n] = p
    pps = {1: commit_plan(c, plans[1], git)}
    plans[3]["driver"]["judge_code"] = plans[1]["driver"]["judge_code"]
    pps[3] = os.path.join(c.repo, "plan_n3.json")
    jdump(pps[3], plans[3])
    git_run(git, c.repo, "add", "--", "plan_n3.json")
    git_run(git, c.repo, "commit", "-q", "-m", "fixture plan, N = 3")
    a1, a3 = (dict(plans[n], driver={k: v for k, v in plans[n]["driver"].items() if k != "parallel"}) for n in (1, 3))
    if a1 != a3:
        msgs.append("fixture: the two plans differ outside driver.parallel: %s" % first_diff(a1, a3))
    outs, got = {}, {}
    for n in (1, 3):
        if n == 3:
            os.rename(c.state, os.path.join(c.dir, "state_n1"))
            os.makedirs(c.state)
            for n_, b_ in seed.items():
                with open(os.path.join(c.state, n_), "wb") as f:
                    f.write(b_)
        c.out = outs[n] = os.path.join(c.dir, "out_n%d" % n)
        rc, secs = run_driver(c, pps[n], git=git, log_name="driver_n%d.out" % n)
        m = []
        check(c, exp["runs"][str(n)], rc, m)
        msgs.extend("N=%d: %s" % (n, x) for x in m)
        got[n] = {"exit": rc, "s": secs}
    if exp.get("compare") is False:
        # Line 53, off the PC: N = 3 is refused before any run (Part 10 B2), so there is nothing to compare
        return got
    d = {n: os.path.join(outs[n], "DECISION.json") for n in (1, 3)}
    if not all(os.path.isfile(x) for x in d.values()):
        msgs.append("DECISION.json: written for N=1 %s, N=3 %s" % tuple(os.path.isfile(d[n]) for n in (1, 3)))
    else:
        b1, b3 = (open(d[n], "rb").read() for n in (1, 3))
        got["decision_sha256"] = {n: sha_b(x) for n, x in ((1, b1), (3, b3))}
        if b1 != b3:
            msgs.append("DECISION.json differs between N=1 and N=3: first at %s" % first_diff(
                json.loads(b1.decode("utf-8")), json.loads(b3.decode("utf-8"))))
    R = {n: jload(os.path.join(outs[n], "READING.json")) or {} for n in (1, 3)}
    for bid in ("B1", "B2", "B3"):
        bo = {n: (R[n].get("boards") or {}).get(bid) or {} for n in (1, 3)}
        v = {n: {k: x for k, x in bo[n].items() if k == "verdict" or k.startswith("verdict_")} for n in (1, 3)}
        runs_ = {n: [(rn, r.get("arm"), r.get("status")) for so in (bo[n].get("segments") or {}).values()
                     for rn, r in (so.get("runs") or {}).items()] for n in (1, 3)}
        if v[1] != v[3] or not v[1]:
            msgs.append("%s: verdicts N=1 %s, N=3 %s" % (bid, v[1], v[3]))
        if runs_[1] != runs_[3]:
            msgs.append("%s: runs N=1 %s, N=3 %s" % (bid, runs_[1], runs_[3]))
    return got


# ------------------------------------------------------------------------------------------------------------------
# Part 8 (the coordinator 11-17 18:5x): item 3, the canonical forms, their chunks and the keeping of a run in worker
# processes (multiprocessing) while the next run goes on; item 1, the store compressed, read back by the checker's tool

def canon_shas(out):
    """{run key: {compared file or @run: the form's sha256}} from every kept run's CANON.json"""
    res = {}
    for key, d in all_runs(out).items():
        C = jload(os.path.join(d, "CANON.json"))
        if isinstance(C, dict) and isinstance(C.get("files"), dict):
            res[key] = dict({f: e.get("sha256") for f, e in C["files"].items()},
                            **{"@run": (C.get("run_units") or {}).get("sha256")})
    return res


def c_workers_same(work, git, exp, msgs):
    """item 3: one plan run with driver.workers 0 (the canonical forms and the keeping in the driver's own process,
    one run after another) and with 2 (in worker processes, the next run started while they work) gives the same
    decision, byte for byte, the same verdicts and runs per board, and the same canonical forms for every run (each
    file's form sha256 in CANON.json). Two boards, a segment without KiCad. The fixture-only
    driver.fixture_post_sleep_s 1.5 makes each run's keeping last 1.5 s more, so with workers the next run starts
    before it ends (SCHEDULE.jsonl: a start between a run's end and its kept line); with 0 never. KEEP.json names the
    process that kept the run: a worker (not the driver) with 2, the driver with 0"""
    c = Case(work, "workers_same", {"suffix": ""}, {"suffix": "", "note": "new"})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    seed = {n_: open(os.path.join(c.state, n_), "rb").read() for n_ in ("schedule.json", "quiet.json")
            if os.path.isfile(os.path.join(c.state, n_))}
    plans = {}
    for w in (0, 2):
        p = plan_for(c, [segment("sn", False, ins)], ["B1", "B2"])
        p["driver"]["workers"] = w
        p["driver"]["fixture_post_sleep_s"] = 1.5
        plans[w] = p
    pps = {0: commit_plan(c, plans[0], git)}
    plans[2]["driver"]["judge_code"] = plans[0]["driver"]["judge_code"]
    pps[2] = os.path.join(c.repo, "plan_w2.json")
    jdump(pps[2], plans[2])
    git_run(git, c.repo, "add", "--", "plan_w2.json")
    git_run(git, c.repo, "commit", "-q", "-m", "fixture plan, 2 workers")
    a0, a2 = (dict(plans[w], driver={k: v for k, v in plans[w]["driver"].items() if k != "workers"}) for w in (0, 2))
    if a0 != a2:
        msgs.append("fixture: the two plans differ outside driver.workers: %s" % first_diff(a0, a2))
    outs, got = {}, {}
    for w in (0, 2):
        if w == 2:
            os.rename(c.state, os.path.join(c.dir, "state_w0"))
            os.makedirs(c.state)
            for n_, b_ in seed.items():
                with open(os.path.join(c.state, n_), "wb") as f:
                    f.write(b_)
        c.out = outs[w] = os.path.join(c.dir, "out_w%d" % w)
        rc, secs = run_driver(c, pps[w], git=git, log_name="driver_w%d.out" % w)
        m = []
        check(c, exp["runs"][str(w)], rc, m)
        msgs.extend("W=%d: %s" % (w, x) for x in m)
        got[w] = {"exit": rc, "s": secs}
        g = (jload(os.path.join(outs[w], "GATE.json")) or {}).get("workers") or {}
        if g.get("n") != w:
            msgs.append("W=%d: GATE.json workers %s, want n %d" % (w, g, w))
        drv = ((jload(os.path.join(outs[w], "GATE.json")) or {}).get("own_pids") or [None])[0]
        by = [(k_, (jload(os.path.join(d_, "KEEP.json")) or {}).get("by") or {}) for k_, d_ in all_runs(outs[w]).items()]
        bad = [k_ for k_, b_ in by if b_.get("worker") is not (w > 0) or (w > 0) == (b_.get("pid") == drv)]
        if not by or bad:
            msgs.append("W=%d: KEEP.json by (the process that kept the run) wrong for %s: %s" % (w, bad[:3], by[:2]))
        sp_ = os.path.join(outs[w], "SCHEDULE.jsonl")
        evs = [json.loads(x) for x in open(sp_, encoding="utf-8") if x.strip()] if os.path.exists(sp_) else []
        end_at = {e["start"]: i for i, e in enumerate(evs) if e.get("ev") == "end"}
        kept_at = {e["start"]: i for i, e in enumerate(evs) if e.get("ev") == "kept"}
        st_at = [i for i, e in enumerate(evs) if e.get("ev") == "start"]
        ov = any(end_at[s] < i < kept_at[s] for s in end_at if s in kept_at for i in st_at)
        if len(kept_at) != len(end_at):
            msgs.append("W=%d: %d runs ended, %d kept lines in SCHEDULE.jsonl" % (w, len(end_at), len(kept_at)))
        if ov != (w > 0):
            msgs.append("W=%d: a run started while another was being kept: %s, want %s" % (w, ov, w > 0))
        got[w]["overlap"] = ov
    d = {w: os.path.join(outs[w], "DECISION.json") for w in (0, 2)}
    if not all(os.path.isfile(x) for x in d.values()):
        msgs.append("DECISION.json: written for W=0 %s, W=2 %s" % tuple(os.path.isfile(d[w]) for w in (0, 2)))
    else:
        b0, b2 = (open(d[w], "rb").read() for w in (0, 2))
        got["decision_sha256"] = {w: sha_b(x) for w, x in ((0, b0), (2, b2))}
        if b0 != b2:
            msgs.append("DECISION.json differs between W=0 and W=2: first at %s" % first_diff(
                json.loads(b0.decode("utf-8")), json.loads(b2.decode("utf-8"))))
    R = {w: jload(os.path.join(outs[w], "READING.json")) or {} for w in (0, 2)}
    for bid in ("B1", "B2"):
        bo = {w: (R[w].get("boards") or {}).get(bid) or {} for w in (0, 2)}
        v = {w: {k: x for k, x in bo[w].items() if k == "verdict" or k.startswith("verdict_")} for w in (0, 2)}
        runs_ = {w: [(rn, r.get("arm"), r.get("status")) for so in (bo[w].get("segments") or {}).values()
                     for rn, r in (so.get("runs") or {}).items()] for w in (0, 2)}
        if v[0] != v[2] or not v[0]:
            msgs.append("%s: verdicts W=0 %s, W=2 %s" % (bid, v[0], v[2]))
        if runs_[0] != runs_[2]:
            msgs.append("%s: runs W=0 %s, W=2 %s" % (bid, runs_[0], runs_[2]))
    f0, f2 = canon_shas(outs[0]), canon_shas(outs[2])
    if not f0 or f0 != f2:
        diff = sorted(k for k in set(f0) | set(f2) if f0.get(k) != f2.get(k))
        msgs.append("canonical forms differ between W=0 and W=2 (or none): %s" % diff[:4])
    return got


def c_kept_restore(work, git, exp, msgs):
    """item 1: the checker reads a kept run back. After one small run, `q2restore.py restore-run --run <kept run>
    --to <dir>` writes every file KEEP.json lists, each the bytes its sha256 and size name (exit 0, every file whole);
    with --store a copy of the store where one byte of one file's blob is changed it exits 1, naming the blob that
    holds other bytes, and writes nothing for that file"""
    c = Case(work, "kept_restore", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    rc, _ = run_driver(c, commit_plan(c, p, git), git=git)
    got = {"driver_exit": rc}
    tool = os.path.join(c.q2, "q2restore.py")
    d = os.path.join(c.out, "runs", "sn", "B1", "runs", "old_1")
    K = jload(os.path.join(d, "KEEP.json")) or {}
    files = K.get("files") or []
    to = os.path.join(c.dir, "restored")
    r = subprocess.run([PY, "-I", tool, "restore-run", "--run", d, "--to", to], capture_output=True, text=True)
    got["whole"] = [r.returncode, (r.stdout + r.stderr).strip()[-300:]]
    if r.returncode != 0 or not files:
        msgs.append("restore-run: want exit 0 for %d files, have %s: %s" % (len(files), r.returncode,
                                                                            (r.stdout + r.stderr).strip()[-400:]))
    for f in files:
        q = os.path.join(to, *f["path"].split("/"))
        if not os.path.isfile(q) or sha_f(q) != f["sha256"] or os.path.getsize(q) != f["size"]:
            msgs.append("restore-run: %s not restored to its sha256 %s" % (f["path"], f["sha256"]))
            break
    big = max(files, key=lambda f: f.get("size") or 0) if files else None
    st2 = os.path.join(c.dir, "store_copy")
    os.makedirs(st2)
    for n in os.listdir(os.path.join(c.out, "store")):
        if os.path.isdir(os.path.join(c.out, "store", n)):
            copy_writable(os.path.join(c.out, "store", n), os.path.join(st2, n))       # PACK: the packs folder
            continue
        with open(os.path.join(c.out, "store", n), "rb") as fh:
            b = bytearray(fh.read())
        if big and n == big["sha256"] + GZ:
            b[len(b) // 2] ^= 1
        with open(os.path.join(st2, n), "wb") as fh:
            fh.write(bytes(b))
    to2 = os.path.join(c.dir, "restored_bad")
    r2 = subprocess.run([PY, "-I", tool, "restore-run", "--run", d, "--store", st2, "--to", to2], capture_output=True,
                        text=True)
    o2 = (r2.stdout + r2.stderr).strip()[-600:]
    got["bad"] = [r2.returncode, o2]
    if r2.returncode != 1 or "holds other bytes" not in o2 or (big and os.path.exists(
            os.path.join(to2, *big["path"].split("/")))):
        msgs.append("restore-run with a blob changed: want exit 1 naming the blob that holds other bytes and nothing "
                    "written for %s, have %s: %s" % (big and big["path"], r2.returncode, o2))
    return got


def c_quiet_pid_reuse(work, git, exp, msgs):
    """item 5 in q2quiet.ps1 (the PC's rule 6 check before each run): a process whose parent pid is the driver's but
    which was created before the driver (the pid was given to the driver after its real parent ended) is foreign. Here
    it used 1.5 cores, so the check FAILs (exit 1, max_single=1.5); a real child of the driver using 1.5 cores is our own
    and is listed under own"""
    d = os.path.join(work, "quiet_pid_reuse")
    os.makedirs(d)
    T0, T1, F = 10 ** 9, 10 ** 9 + 5 * 10 ** 7, 10 ** 7

    def row(name, pid, start, cpu, ts):
        return {"Name": name, "IDProcess": pid, "ElapsedTime": start, "PercentProcessorTime": cpu,
                "Timestamp_Sys100NS": ts, "Timestamp_Object": ts, "Frequency_Object": F}
    first = [row("Idle", 0, 0, 0, T0), row("System", 4, 0, 0, T0), row("python", 3333, 100, 0, T0),
             row("kicad-cli", 5555, 200, 0, T0), row("_Total", 0, 0, 0, T0)]
    second = [row("Idle", 0, 0, 2 * 10 ** 8, T1), row("System", 4, 0, 25 * 10 ** 5, T1),
              row("python", 3333, 100, 75 * 10 ** 6, T1), row("kicad-cli", 5555, 200, 75 * 10 ** 6, T1),
              row("_Total", 0, 0, 0, T1)]
    rp = os.path.join(d, "replay.json")
    jdump(rp, {"free_gb": 20, "head_gb": 20, "first": first, "second": second,
               "procs": [{"ProcessId": 4, "ParentProcessId": 0},
                         {"ProcessId": 1, "ParentProcessId": 900, "CreationDate": "2026-11-17T10:00:00Z"},
                         {"ProcessId": 3333, "ParentProcessId": 1, "CreationDate": "2026-11-17T09:00:00Z"},
                         {"ProcessId": 5555, "ParentProcessId": 1, "CreationDate": "2026-11-17T10:00:05Z"}]})
    log = os.path.join(d, "FOREIGN.log")
    p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "q2quiet.ps1"),
                        "-Exclude", "1", "-Log", log, "-Replay", rp], capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    if p.returncode != exp["exit"]:
        msgs.append("exit: want %s, have %s: %s" % (exp["exit"], p.returncode, out.strip()[-600:]))
    for s in exp["out_has"]:
        if s not in out:
            msgs.append("output: want %r in %r" % (s, out.strip()[-600:]))
    return {"exit": p.returncode, "out": out.strip()[-600:]}


# ------------------------------------------------------------------------------------------------------------------

def git_raw(git, repo, kind, oid):
    p = subprocess.run([git, "-C", repo, "cat-file", kind, oid], capture_output=True)
    if p.returncode != 0:
        raise SystemExit("git cat-file %s %s failed: %s" % (kind, oid, p.stderr))
    return p.stdout


def tree_entries(raw):
    """a git tree object's entries: {name: (mode, object id)}"""
    out, i = {}, 0
    while i < len(raw):
        sp = raw.index(b" ", i)
        nul = raw.index(b"\0", sp)
        out[raw[sp + 1:nul].decode("utf-8")] = (raw[i:sp].decode(), raw[nul + 1:nul + 21].hex())
        i = nul + 21
    return out


def proof_of(git, repo, rel, commit="HEAD"):
    """the harness's own plan proof (P2 check P14), from git cat-file: the commit object and the tree objects down to
    rel, each with its git object id"""
    head = git_run(git, repo, "rev-parse", commit).strip()
    craw = git_raw(git, repo, "commit", head)
    objs = [{"type": "commit", "id": head, "raw_b64": base64.b64encode(craw).decode()}]
    cur = craw.split(b"\n", 1)[0].split(b" ")[1].decode()
    for name in rel.split("/"):
        traw = git_raw(git, repo, "tree", cur)
        objs.append({"type": "tree", "id": cur, "raw_b64": base64.b64encode(traw).decode()})
        cur = tree_entries(traw)[name][1]
    return {"format": "q2-plan-proof/1", "commit": head, "path": rel, "objects": objs}


def c_box_gate(work, git, exp, msgs):
    """P2 check P14 (丙; 2.0.1 'committed before the first run'): the box has no git, so a sha256 given by hand shows
    nothing of a commit. The box's plan gate takes a proof made on the PC: the commit object and the tree objects from
    it down to the plan, each named by its git object id (sha1 of its bytes), the last tree naming the plan's bytes as
    a blob. q2plan.gate(git=None) is called with each sub-case's plan, sha256 and proof"""
    c = Case(work, "box_gate", {"suffix": ""}, {"suffix": ""})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    pp = commit_plan(c, p, git)
    s = sha_f(pp)
    good = proof_of(git, c.repo, "plan.json")
    head = good["commit"]
    changed = os.path.join(c.dir, "plan_changed.json")        # the plan with a change, not committed
    jdump(changed, dict(p, statement=p["statement"] + " Changed after the commit."))
    tree_bit = json.loads(json.dumps(good))
    raw = bytearray(base64.b64decode(tree_bit["objects"][1]["raw_b64"]))
    raw[-1] ^= 1                                               # one bit of the last entry's object id
    tree_bit["objects"][1]["raw_b64"] = base64.b64encode(bytes(raw)).decode()
    swapped = json.loads(json.dumps(good))                      # another commit's object (HEAD~1) at the top
    prev = git_run(git, c.repo, "rev-parse", "HEAD~1").strip()
    swapped["objects"][0] = {"type": "commit", "id": prev,
                             "raw_b64": base64.b64encode(git_raw(git, c.repo, "commit", prev)).decode()}
    swapped["commit"] = prev
    forged_id = json.loads(json.dumps(good))                    # the commit's bytes under HEAD~1's id
    forged_id["objects"][0]["id"] = prev
    forged_id["commit"] = prev
    subs = {"sha_only": (pp, s, None), "good": (pp, s, good), "good_no_sha": (pp, None, good),
            "plan_changed": (changed, sha_f(changed), good), "tree_bit": (pp, s, tree_bit),
            "commit_swapped": (pp, s, swapped), "forged_id": (pp, s, forged_id)}
    got = {}
    for name, (path, sha, proof) in subs.items():
        try:
            kw = {} if proof is None else {"proof": proof}
            g = q2plan.gate(path, expected_sha256=sha, git=None, **kw)
            r = {"accepted": True, "commit": g.get("commit"), "how": g.get("how")}
        except q2plan.PlanError as e:
            r = {"accepted": False, "error": str(e)}
        except TypeError as e:
            r = {"accepted": None, "error": "the gate takes no proof (TypeError: %s)" % e}
        got[name] = r
        want = exp["subs"][name]
        if r["accepted"] is not want["accepted"]:
            msgs.append("%s: accepted %s, want %s (%s)" % (name, r["accepted"], want["accepted"], r.get("error")))
        if want.get("commit") == "HEAD" and r.get("commit") != head:
            msgs.append("%s: commit %s, want the plan's commit %s" % (name, r.get("commit"), head))
        if "how" in want and r.get("how") != want["how"]:
            msgs.append("%s: how %s, want %s" % (name, r.get("how"), want["how"]))
        if "error_has" in want and want["error_has"] not in (r.get("error") or ""):
            msgs.append("%s: error %r, want %r in it" % (name, r.get("error"), want["error_has"]))
    return got


# ------------------------------------------------------------------------------------------------------------------
# Part 10 (the Part 7 check, results\Q2_P7_CHECK\CHECK.md section 7; the coordinator's rulings, RULES_GAPS 11-17 20:46).
# Written before the code; each fails on the code before its fix

def c_extension_stop_aside(work, git):
    """A1 (MERGED:416, :424, :429; RULES_GAPS 11-17 20:46): the checker's set-aside case (CHECK.md section 5). B1's old
    arm stays short (21 of its old starts fault; no FAIL line), so the first reading may set it aside and read PASS; B2
    PASS; the self-test planted. B1's extension meets the disk gate with 1 byte free and the test stops: the first
    reading is a record only (FIRST_READING.json); no board FAILed, so the test has no verdict: no READING.json,
    DECISION.json or VERDICT.md, no PASS, no set-aside"""
    sched = {"sg/B1": {"old_%d" % i: {"drc": {"rc": FAULT}} for i in range(1, 22)}}
    c = Case(work, "extension_stop_aside", {"suffix": ""}, {"suffix": "", "note": "new"}, schedule=sched)
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    p = plan_for(c, [segment("sg", True, ins)], ["B1", "B2"])
    p["planted"] = [dict(x, segment="sg") for x in (PLANT_PCB, PLANT_DRC, PLANT_ROW)]
    eb_kept_kinds(p)
    p["driver"]["fixture_free_bytes_extension"] = 1
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_extension_error_other(work, git):
    """B1 (MERGED:429): any error in the 2.4.2 extension, not only a stop, takes A1's way. extension_stop_fail's boards
    (B1 FAIL, B2 VOID in the first reading); the fixture-only driver.fixture_extension_error raises an OSError as the
    extension starts: FIRST_READING.json; READING.json, DECISION.json and VERDICT.md with the test FAIL (B1's FAIL
    stands), B2 not read; the error is one the driver does not foresee (STOP.json with its traceback, exit 3)"""
    c = Case(work, "extension_error_other", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B1": {"new_1": {"value": "B"}, "new_2": {"value": "B"}, "new_3": {"value": "B"}},
                       "sn/B2": {"4": {"value": "B"}}})
    p = plan_for(c, [segment("sn", False, [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")])],
                 ["B1", "B2"])
    p["driver"]["fixture_extension_error"] = True
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_plan_switch_arm_other(work, git):
    """A2 (MERGED:232; RULES_GAPS 11-17 20:46): a switch (an arm's, a segment's or a changed hunk's env) may set only
    PCBR_* keys, which cannot reach KiCad; an arm's PYTHONUSERBASE (it can shadow pcbnew for KiCad's python) is refused
    before any run"""
    return jenv_env_case(work, git, "plan_switch_arm_other", arm_env={"PYTHONUSERBASE": "C:\\elsewhere"})


def c_plan_switch_segment_other(work, git):
    """A2: a segment's env with HOME is refused before any run"""
    return jenv_env_case(work, git, "plan_switch_segment_other", seg_env={"HOME": "C:\\elsewhere"})


def c_plan_switch_hunk_other(work, git):
    """A2: a changed hunk's env with APPDATA is refused before any run"""
    c = Case(work, "plan_switch_hunk_other", {"suffix": ""}, {"suffix": "", "note": "new"}, patch_new=hunk_patch)
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    rel = "router/py/fakeseg.py"
    p["changed_files"].append({"path": rel, "old_sha256": sha_f(os.path.join(c.trees["old"], *rel.split("/"))),
                               "new_sha256": sha_f(os.path.join(c.trees["new"], *rel.split("/")))})
    p["changed_hunks"] = [{"file": rel, "lines": hunk_lines(c.trees["new"], "hunk 1"), "lang": "python", "board": "B1",
                           "segment": "sn", "arm": "new", "if_not_run": "fixture: runs in every run",
                           "env": {"APPDATA": "C:\\elsewhere"}}]
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_stop_ends_flight(work, git):
    """A4 (JUDGE_MERGED 3.4 :246 'a difference stops further KiCad starts'; RULES_GAPS 11-17 20:46): N = 2, two
    boards. B1's old_1 writes the user's KiCad config; B2's old_1, in flight at the same time, would sleep 50 s in its
    DRC. On the stop B2's run is ended at once by the driver (RUN.json driver_killed, ended_by_stop; well before its
    50 s), kept, and nothing more is handed out (2 starts)"""
    c = Case(work, "stop_ends_flight", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B1": {"old_1": {"drc": {"write_user_config": True}}},
                       "sg/B2": {"old_1": {"drc": {"sleep": 50}}}})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    p = plan_for(c, [segment("sg", True, ins)], ["B1", "B2"])
    p["driver"]["parallel"].update(with_busy(c, {"n": 2, "busy_max": 1}))
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_preflight_stop_user_config(work, git):
    """B3 (JUDGE_MERGED 3.4 :246; RULES_GAPS 11-17 20:46): a pre-flight that stops (box/jenv.py check finds the
    configured language differing) and has written into the user's own KiCad config: the user's folders are compared
    in a finally around the pre-flights, and the stop names the difference"""
    c = Case(work, "preflight_stop_user_config", {"suffix": ""}, {"suffix": "", "note": "new"})
    jdump(os.path.join(c.state, "jenv_user_write.json"), {"write": True})
    jdump(os.path.join(c.state, "jenv_differ.json"), ["language.configured"])
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


ST_WORKERS = {"n": 1, "read_k": 0}        # a fixture plan's own W and k (driver.workers 1, read_workers 0)


def b4_case(work, git, name, n=2, time_limited=True, selftest=None, real=False, drop=None, selftest_workers=ST_WORKERS):
    """B4: two boards, one KiCad segment sg; driver.parallel.n n (with a busy measurement when n > 1); the segment's
    time_limited; selftest: driver.parallel.selftest ("this", or {"by_segment": ...} written as a stand-in self-test
    GATE.json and named by path and sha256). W1 (RULES_GAPS 11-18 00:10 (2)): the stand-in GATE.json's workers record
    {n, read_k} is selftest_workers (None: no workers record)"""
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"})
    if real:
        p = real_plan(c)
    else:
        ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
        p = plan_for(c, [segment("sg", True, ins)], ["B1", "B2"])
        p["segments"][0]["time_limited"] = time_limited
        p["driver"]["parallel"]["n"] = n
        if n > 1:
            p["driver"]["parallel"].update(with_busy(c, {"n": n, "busy_max": 1}))
    if isinstance(selftest, dict):
        gp = os.path.join(c.dir, "SELFTEST_GATE.json")
        g = {"parallel": selftest, "how": "driver fixture: a stand-in for the 2.7.1 self-test's GATE.json"}
        if selftest_workers is not None:
            g["workers"] = dict(selftest_workers)
        jdump(gp, g)
        p["driver"]["parallel"]["selftest"] = {"path": gp, "sha256": sha_f(gp)}
    elif selftest is not None:
        p["driver"]["parallel"]["selftest"] = selftest
    for k in drop or ():
        if k == "time_limited":
            for s in p["segments"]:
                s.pop("time_limited", None)
        else:
            p["driver"]["parallel"].pop(k, None)
    return c, run_driver(c, commit_plan(c, p, git, standin=real), git=git, fixture=not real)


def c_time_limited_n1(work, git):
    """B4 (2) (MERGED:238; RULES_GAPS 11-17 20:46): a segment whose outputs depend on a time limit (time_limited true)
    runs at N = 1 in the self-test and in the test, whatever driver.parallel.n says: n 2, two boards, never two runs at
    once; GATE.json parallel.by_segment {sg: 1}; READING.json names N per segment and VERDICT.md says it"""
    return b4_case(work, git, "time_limited_n1")


def c_untimed_n2(work, git):
    """B4: a segment that does not depend on a time limit (time_limited false) keeps driver.parallel.n (the 16:49
    conditions): n 2, runs of the two boards at once; GATE.json parallel.by_segment {sg: 2}"""
    return b4_case(work, git, "untimed_n2", time_limited=False)


def c_plan_selftest_n_differs(work, git):
    """B4 (1): a test's N, segment by segment, equals its self-test's: the plan names the 2.7.1 self-test's GATE.json
    (driver.parallel.selftest {path, sha256}), whose parallel.by_segment says sg ran at 2; the plan's sg is at 1
    (time-limited): refused before any run"""
    return b4_case(work, git, "plan_selftest_n_differs", selftest={"by_segment": {"sg": 2}})


def c_plan_selftest_n_same(work, git):
    """B4 (1): the self-test's sg at 1, the plan's sg at 1 (time-limited, n 2): accepted"""
    return b4_case(work, git, "plan_selftest_n_same", selftest={"by_segment": {"sg": 1}})


# ------------------------------------------------------------------------------------------------------------------
# Parts 8-10 check W1 (results\Q2_P8_10_CHECK\CHECK.md; the coordinator 11-18 00:1x; RULES_GAPS 11-18 00:10, reading
# MERGED:238 through 20:46 and 21:17). Written before the code; each fails on 3396704

def c_plan_selftest_workers_differ(work, git):
    """W1 (2): a test's driver.workers equals its self-test's. The self-test's GATE.json workers says W 2; the plan's
    W is 1 (its N per segment the self-test's): refused before any run"""
    return b4_case(work, git, "plan_selftest_workers_differ", selftest={"by_segment": {"sg": 1}},
                   selftest_workers={"n": 2, "read_k": 0})


def c_plan_selftest_read_workers_differ(work, git):
    """W1 (2): and its driver.read_workers: the self-test read in 2 worker processes, the plan in the driver's own
    process (0): refused before any run"""
    return b4_case(work, git, "plan_selftest_read_workers_differ", selftest={"by_segment": {"sg": 1}},
                   selftest_workers={"n": 1, "read_k": 2})


def c_plan_selftest_workers_missing(work, git):
    """W1 (2): a self-test GATE.json with no workers record (its W and k cannot be matched): refused before any run"""
    return b4_case(work, git, "plan_selftest_workers_missing", selftest={"by_segment": {"sg": 1}},
                   selftest_workers=None)


def c_tl_post_between(work, git):
    """W1 (1): in a time_limited segment each run's post job runs only while no run of the test is in flight, after
    the run ends and before the next run starts (Post as W = 0 for that segment), so the in-flight peak does not grow;
    a segment that is not time_limited keeps W as built. One board, no KiCad: tl (time_limited) then ut (not);
    driver.workers 1; the fixture-only driver.fixture_post_sleep_s 1.5 makes each keeping last 1.5 s more. In tl no
    run starts between a run's end and its kept line (SCHEDULE.jsonl) and the driver keeps each run itself (KEEP.json
    by); in ut the next run starts while a worker keeps the last. GATE.json workers names tl as kept between runs"""
    c = Case(work, "tl_post_between", {"suffix": ""}, {"suffix": "", "note": "new"})
    ins = [c.stored("B1", "brd", "board B1\n")]
    tl = segment("tl", False, ins)
    tl["time_limited"] = True
    ut = segment("ut", False, ins)
    ut["time_limited"] = False
    p = plan_for(c, [tl, ut], ["B1"])
    p["driver"]["workers"] = 1
    p["driver"]["fixture_post_sleep_s"] = 1.5
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def part11_checks(case, exp, msgs, out):
    """Parts 8-10 check W1: post_between {segment: bool}: true, no run of the test starts between the end of any of
    the segment's runs and its kept line (SCHEDULE.jsonl), every run of it kept; false, some run does. kept_by
    {segment: "driver" | "worker"}: every kept run of the segment names that process in KEEP.json by (the driver: the
    first of GATE.json own_pids). gate_workers {dotted path: value} (GATE.json workers)"""
    if "post_between" in exp:
        sp_ = os.path.join(out, "SCHEDULE.jsonl")
        evs = [json.loads(x) for x in open(sp_, encoding="utf-8") if x.strip()] if os.path.exists(sp_) else []
        st_at = [i for i, e in enumerate(evs) if e.get("ev") == "start"]
        for sg, want in sorted(exp["post_between"].items()):
            end_at = {e["start"]: i for i, e in enumerate(evs) if e.get("ev") == "end" and e.get("seg") == sg}
            kept_at = {e["start"]: i for i, e in enumerate(evs) if e.get("ev") == "kept" and e.get("seg") == sg}
            if not end_at or set(end_at) != set(kept_at):
                msgs.append("post_between %s: %d runs ended, %d kept lines in SCHEDULE.jsonl" % (
                    sg, len(end_at), len(kept_at)))
                continue
            between = not any(end_at[s] < i < kept_at[s] for s in end_at for i in st_at)
            if between != want:
                msgs.append("post_between %s: every post job between the runs %s, want %s" % (sg, between, want))
    if "kept_by" in exp:
        drv = ((jload(os.path.join(out, "GATE.json")) or {}).get("own_pids") or [None])[0]
        runs = all_runs(out)
        for sg, want in sorted(exp["kept_by"].items()):
            by = [(k_, (jload(os.path.join(d_, "KEEP.json")) or {}).get("by") or {}) for k_, d_ in sorted(runs.items())
                  if k_.split("/")[0] == sg]
            if want == "driver":
                bad = [k_ for k_, b_ in by if b_.get("worker") is not False or b_.get("pid") != drv]
            else:
                bad = [k_ for k_, b_ in by if b_.get("worker") is not True or b_.get("pid") == drv]
            if not by or bad:
                msgs.append("kept_by %s: want every run kept by the %s, wrong for %s (%s)" % (
                    sg, want, bad[:3], [b_ for _, b_ in by[:2]]))
    if "gate_workers" in exp:
        g = (jload(os.path.join(out, "GATE.json")) or {}).get("workers") or {}
        for path, want in sorted(exp["gate_workers"].items()):
            v = g
            for k in path.split("."):
                v = v.get(k) if isinstance(v, dict) else None
            if v != want:
                msgs.append("gate_workers %s: GATE.json workers has %r, want %r" % (path, v, want))


CASES.update({f.__name__[2:]: f for f in (
    c_plan_selftest_workers_differ, c_plan_selftest_read_workers_differ, c_plan_selftest_workers_missing,
    c_tl_post_between)})


# ------------------------------------------------------------------------------------------------------------------
# The diff-only check of 3396704..70e7b86 (CHECK.md section 6c), F1 (the coordinator 11-18 01:3x; JM:246). Written
# before the code; fails on 45d6218

def c_tl_keep_error_user_config(work, git):
    """F1 (JUDGE_MERGED 3.4 :246 'after each run the user folder is compared'): in a time_limited segment the run's post
    job runs in the driver's own process (W1). old_1 writes a KEEP.json of its own in its run folder (fakeseg's
    extra_file), so its keeping fails (keep_run: 'KEEP.json exists already'), and its DRC writes the user's own KiCad
    config. The post job's error is recorded as a worker's would be (LOG.txt 'post job failed'), and the run's
    user-folder compare still runs and stops the test naming the difference; one start"""
    c = Case(work, "tl_keep_error_user_config", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B1": {"old_1": {"extra_file": "KEEP.json", "drc": {"write_user_config": True}}}})
    s = segment("sg", True, [c.stored("B1", "brd", "board B1\n")])
    s["time_limited"] = True
    p = plan_for(c, [s], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


CASES.update({f.__name__[2:]: f for f in (c_tl_keep_error_user_config,)})


# ------------------------------------------------------------------------------------------------------------------
# The diff-only check 2 of 70e7b86..d26e554 (CHECK.md section 6d), G1 (the coordinator 11-18 02:0x; JM:246). Written
# before the code; fails on d26e554

def c_stop_user_config(work, git):
    """G1 (JUDGE_MERGED 3.4 :246 'after each run their files are compared with the recorded sha256'): a test that stops
    after a run started and before run_one's compare. old_1's DRC writes the user's own KiCad config, then runs past the
    wall limit (10 s); the test hook leaves its tree alive, so the driver stops on the kill wait ('did not end', as
    kill_no_end). The stop still compares the user's folders with USER_KICAD_START.json: STOP.json user_config names
    the changed folder and file; the stop itself is the kill wait's"""
    c = Case(work, "stop_user_config", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sg/B1": {"1": {"drc": {"write_user_config": True, "sleep": 60}}}})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")], timeout=10)], ["B1"])
    p["driver"]["kill_wait_s"] = 3
    return c, run_driver(c, commit_plan(c, p, git), git=git, env_add={"Q2DRIVE_TEST_NOKILL": "1"})


def c_stop_user_config_error(work, git):
    """G1: the same stop, but the compare itself cannot be made: old_1's apply step writes the judge repo's
    harness/kicad_env.py, whose sha256 the driver recorded at the start, so the user-folder check refuses to run it.
    STOP.json keeps the kill wait's stop and records the compare as not made, naming why; the test still stops"""
    c = Case(work, "stop_user_config_error", {"suffix": ""}, {"suffix": "", "note": "new"})
    jdump(os.path.join(c.state, "schedule.json"), {"sg/B1": {"1": {
        "apply": {"write": {os.path.join(c.repo, "harness", "kicad_env.py"): "# changed during the test (G1 fixture)\n"}},
        "drc": {"sleep": 60}}}})
    p = plan_for(c, [segment("sg", True, [c.stored("B1", "brd", "board B1\n")], timeout=10)], ["B1"])
    p["driver"]["kill_wait_s"] = 3
    return c, run_driver(c, commit_plan(c, p, git), git=git, env_add={"Q2DRIVE_TEST_NOKILL": "1"})


def g1_checks(case, exp, msgs, out):
    """G1: stop_user_config {compared: bool, changed: bool, changed_dirs: [index into the case's user_dirs], change_has:
    text in one of the changes, error_has: text in the error}: STOP.json user_config, the compare of the user's KiCad
    folders with USER_KICAD_START.json that a stop makes once a run started"""
    if "stop_user_config" not in exp:
        return
    w = exp["stop_user_config"]
    u = (jload(os.path.join(out, "STOP.json")) or {}).get("user_config")
    if not isinstance(u, dict):
        msgs.append("stop_user_config: STOP.json has no user_config record (%r)" % (u,))
        return
    for k in ("compared", "changed"):
        if k in w and u.get(k) is not w[k]:
            msgs.append("stop_user_config: STOP.json user_config %s %r, want %r (%s)" % (k, u.get(k), w[k], str(u)[:400]))
    if "changed_dirs" in w:
        want = sorted(os.path.normcase(os.path.abspath(case.user_dirs[i])) for i in w["changed_dirs"])
        have = sorted(os.path.normcase(os.path.abspath(d)) for d in (u.get("changed_dirs") or []))
        if have != want:
            msgs.append("stop_user_config: STOP.json user_config changed_dirs %s, want %s" % (have, want))
    if "change_has" in w and not any(w["change_has"] in str(x) for x in (u.get("changes") or [])):
        msgs.append("stop_user_config: no change naming %r in %s" % (w["change_has"], (u.get("changes") or [])[:5]))
    if "error_has" in w and w["error_has"] not in str(u.get("error")):
        msgs.append("stop_user_config: error %r does not name %r" % (str(u.get("error"))[:400], w["error_has"]))


CASES.update({f.__name__[2:]: f for f in (c_stop_user_config, c_stop_user_config_error)})


# ------------------------------------------------------------------------------------------------------------------
# R135 (J, the coordinator 11-18 20:2x; JUDGE_MERGED :26, X10.1 :690-693: from the freeze on a scored run's pack is
# built only by box/pack_commit.py): the package pack_commit.py writes. Its PACKAGE.json (:125-128) has no packed_by and
# no not_for_scored_run; its COMPOSITE.txt (:113-124) sits at the package root, outside the files list. Both are written
# here from pack_commit.py's own lines, not from the driver's code. The tree gains a baseline/ and a constraints/ file
# (the working-copy part, :95-110) and a box/*.sh (the CR list, :88-90).
PC_JUDGE_TREES = ("harness", "tools", "box")
PC_WC_TREES = ("baseline", "constraints")
PC_WC = ("baseline/rows.jsonl", "constraints/limits.json")


def pc_composite(tree, pkg, tracked=("baseline/rows.jsonl",), dirty=(" M box/pack.py", "?? tools/new.py"),
                 cr=("box/run.sh",)):
    """COMPOSITE.txt's bytes as pack_commit.py:113-123 writes them for this PACKAGE.json (its judge trees all equal to
    the commit: no blob differing, none missing) and this tree (the working-copy files' sizes); tracked, dirty and cr:
    the three pack-time facts PACKAGE.json does not hold (git ls-files of the working-copy trees, git status of the judge
    trees, the *.sh files whose CRs were stripped)"""
    files, jg = pkg["files"], pkg["judge_git"]
    per = {t: sum(1 for p in files if p.startswith(t + "/")) for t in PC_JUDGE_TREES}
    comp = ["code package %s: router %s, judge %s (git archive of %s), built %s by box/pack_commit.py" % (
                pkg["tag"], pkg["commit"], jg, ", ".join(PC_JUDGE_TREES), pkg["created_utc"]),
            "== judge trees against `git ls-tree -r %s` (git blob id of every packed file)" % jg[:12]]
    comp += ["%s: packed %d, ls-tree %d" % (t, per[t], per[t]) for t in PC_JUDGE_TREES]
    comp += ["blob ids differing: %d %s" % (0, []), "in ls-tree, not packed: %d %s" % (0, []),
             "*.sh with CR in the commit (CR stripped): %d %s" % (len(cr), list(cr)[:20]),
             "RESULT: %s" % "ALL EQUAL",
             "== working tree under %s at pack time (NOT packed): %d entries" % ("/".join(PC_JUDGE_TREES), len(dirty))]
    comp += ["  " + x for x in dirty]
    con = ["%s %d %s%s" % (files[r], os.path.getsize(os.path.join(tree, *r.split("/"))), r,
                           " (tracked)" if r in tracked else "") for r in pkg["ignored_by_git_from_working_copy"]]
    comp += ["== %s: ignored by the judge repo's .gitignore (tracked: %d files), packed from the working copy: %d files "
             "(sha256 size path):" % ("/, ".join(PC_WC_TREES) + "/", len(tracked), len(con))] + ["  " + x for x in con]
    return ("\n".join(comp) + "\n").encode("utf-8")


def write_pack_commit(tree, commit_, judge_=None, over=None, comp=None, at="COMPOSITE.txt"):
    """R135: the tree as box/pack_commit.py packs it: the working-copy and *.sh files added, PACKAGE.json as :125-129
    writes it (json.dumps indent 1), COMPOSITE.txt at `at` (the root: pack_commit.py:124). over: PACKAGE.json fields
    replaced ("__drop__": left out); comp: a change to COMPOSITE.txt's bytes"""
    judge_ = judge_ or "c" * 40
    for rel, body in ((PC_WC[0], b'{"row": 1}\n'), (PC_WC[1], b'{"limit": 2}\n'), ("box/run.sh", b"#!/bin/sh\necho run\n")):
        p = os.path.join(tree, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(body)
    pkg = {"tag": "%s-202611182030" % commit_[:7], "commit": commit_, "created_utc": "2026-11-19T03:30:00Z",
           "judge_git": judge_, "judge_dirty_files": [], "judge_from": "git archive %s -- %s" % (judge_, " ".join(PC_JUDGE_TREES)),
           "ignored_by_git_from_working_copy": list(PC_WC), "judge_trees_equal_commit": True,
           "router_dirty_files_not_packed": [], "files": tree_files(tree)}
    pkg.update(over or {})
    for k in [k for k, v in pkg.items() if v == "__drop__"]:
        pkg.pop(k)
    with open(os.path.join(tree, "PACKAGE.json"), "wb") as f:
        f.write(json.dumps(pkg, indent=1).encode("utf-8"))
    b = pc_composite(tree, pkg)
    if comp:
        b = comp(b)
    p = os.path.join(tree, *at.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(b)


def pc_case(work, git, name, old=None, new=None):
    """R135: both arms packed as box/pack_commit.py packs them; old / new: write_pack_commit's keyword arguments"""
    c = Case(work, name, {"suffix": ""}, {"suffix": "", "note": "new"}, package=False)
    write_pack_commit(c.trees["old"], OLD_C, **(old or {}))
    write_pack_commit(c.trees["new"], NEW_C, **(new or {}))
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_pack_commit_ok(work, git):
    """R135: both code trees are packages as box/pack_commit.py writes them (no not_for_scored_run, no packed_by;
    COMPOSITE.txt at the root outside the files list, as pack_commit.py writes it for that PACKAGE.json): they run"""
    return pc_case(work, git, "pack_commit_ok")


def c_pack_commit_first_line(work, git):
    """R135: the old tree's COMPOSITE.txt names another router commit in its first line than its PACKAGE.json: refused
    before any run"""
    return pc_case(work, git, "pack_commit_first_line",
                   old={"comp": lambda b: b.replace(OLD_C.encode(), b"f" * 40, 1)})


def c_pack_commit_body(work, git):
    """R135: the new tree's COMPOSITE.txt says RESULT: DIFFERS (the line f1_run.py and the box scripts read): refused
    before any run"""
    return pc_case(work, git, "pack_commit_body",
                   new={"comp": lambda b: b.replace(b"RESULT: ALL EQUAL\n", b"RESULT: DIFFERS\n")})


def c_pack_commit_extra_line(work, git):
    """R135: a line after the working-copy section (as a box script appends its own checks): refused before any run"""
    return pc_case(work, git, "pack_commit_extra_line", old={"comp": lambda b: b + b"PACKAGE CHECK PASS\n"})


def c_pack_commit_not_root(work, git):
    """R135: COMPOSITE.txt not at the package root (tools/COMPOSITE.txt), so a file its PACKAGE.json does not list:
    refused before any run"""
    return pc_case(work, git, "pack_commit_not_root", old={"at": "tools/COMPOSITE.txt"})


def c_pack_commit_flag_true(work, git):
    """R135: a pack_commit.py-shaped package that says not_for_scored_run true is still no test's code: refused"""
    return pc_case(work, git, "pack_commit_flag_true", new={"over": {"not_for_scored_run": True}})


def c_pack_py_flag_missing(work, git):
    """R135 with C3 (R109): a package as box/pack.py writes it (packed_by "box/pack.py", judge_from git archive) without
    not_for_scored_run is still refused before any run: only pack_commit.py's shape may leave it out"""
    c = Case(work, "pack_py_flag_missing", {"suffix": ""}, {"suffix": "", "note": "new"},
             package={"old": {"not_for_scored_run": "__drop__", "packed_by": "box/pack.py",
                              "judge_from": "git archive %s -- harness tools box" % OLD_C}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


CASES.update({f.__name__[2:]: f for f in (c_pack_commit_ok, c_pack_commit_first_line, c_pack_commit_body,
                                          c_pack_commit_extra_line, c_pack_commit_not_root, c_pack_commit_flag_true,
                                          c_pack_py_flag_missing)})


# ------------------------------------------------------------------------------------------------------------------
# RS (RULES_GAPS 11-18 01:15, first row, on MERGED:209; the coordinator 01:1x). Written before the code; fails on
# 37d717e

def c_plan_rewritten_set(work, git, exp, msgs):
    """RS: a plan that is not a fixture (1.11's, and the 2.7.1 self-test's) names only these rewritten inputs:
    bare.kicad_pro and bare.kicad_dru, and ref_stats.json in a sign-off segment only, each staged at that file
    (ref_stats.json at ref/ref_stats.json). q2plan.validate on real_plan's plan (sn the S0 cut, so the sign-off cut):
    the three named and staged so: accepted; brd named: refused; ref_stats.json named in sn: refused; bare.kicad_pro
    naming an input staged at another file: refused; the same brd named in a fixture plan: accepted (fixture plans
    keep free names)"""
    c = Case(work, "plan_rewritten_set", {"suffix": ""}, {"suffix": "", "note": "new"})
    base = json.loads(json.dumps(real_plan(c)))
    b0 = base["boards"][0]["id"]

    def seg_of(p, name):
        return next(s for s in p["segments"] if s["name"] == name)

    def add(p, seg, name, to, rw):
        e = c.stored(b0, name.replace(".", "_"), "%s of %s\n" % (name, b0))
        e["name"], e["to"] = name, to
        s = seg_of(p, seg)
        s["inputs"] = list(s.get("inputs") or []) + [e]
        s["rewritten_inputs"] = list(s.get("rewritten_inputs") or []) + rw

    def v_ok(p):
        add(p, "sn", "bare.kicad_pro", "wd/bare.kicad_pro", ["bare.kicad_pro"])
        add(p, "sn", "bare.kicad_dru", "wd/bare.kicad_dru", ["bare.kicad_dru"])
        add(p, "so", "ref_stats.json", "jd/ref/ref_stats.json", ["ref_stats.json"])

    def v_other(p):
        seg_of(p, "sn")["rewritten_inputs"] = ["brd"]

    def v_ref_s0(p):
        add(p, "sn", "ref_stats.json", "jd/ref/ref_stats.json", ["ref_stats.json"])

    def v_pro_elsewhere(p):
        add(p, "sn", "bare.kicad_pro", "wd/board.kicad_pcb", ["bare.kicad_pro"])

    def v_fixture(p):
        v_other(p)
        p["fixture"] = "Q2 driver fixture plan_rewritten_set: not a test"

    want = {"three_named": True, "other_name": False, "ref_stats_in_s0": False, "pro_staged_elsewhere": False,
            "fixture_free": True}
    got = {}
    for name, f in (("three_named", v_ok), ("other_name", v_other), ("ref_stats_in_s0", v_ref_s0),
                    ("pro_staged_elsewhere", v_pro_elsewhere), ("fixture_free", v_fixture)):
        p = json.loads(json.dumps(base))
        f(p)
        try:
            q2plan.validate(p)
            got[name] = {"ok": True}
        except q2plan.PlanError as e:
            rw_ = [x for x in str(e).split("; ") if "rewritten_inputs" in x]
            got[name] = {"ok": False, "rewritten": rw_, "other": [x for x in str(e).split("; ") if x not in rw_][:3]}
        g = got[name]
        if want[name]:
            if not g["ok"]:
                msgs.append("%s: want accepted, have %s" % (name, g))
        elif g["ok"] or not any("11-18 01:15" in x for x in g["rewritten"]) or g["other"]:
            msgs.append("%s: want refused for its rewritten_inputs alone (RULES_GAPS 11-18 01:15), have %s" % (name, g))
    return got


def c_real_selftest_missing(work, git):
    """B4 (1): a real plan names its self-test (driver.parallel.selftest: "this" for the 2.7.1 self-test's own plan,
    else the self-test's GATE.json); without it, refused before any run"""
    return b4_case(work, git, "real_selftest_missing", real=True, drop=("selftest",))


def c_real_time_limited_missing(work, git):
    """B4 (2): every segment of a real plan says whether its outputs depend on a time limit (time_limited true or
    false); a real plan without it is refused before any run"""
    return b4_case(work, git, "real_time_limited_missing", real=True, drop=("time_limited",))


def c_package_marks_missing(work, git):
    """C3 (R109): a PACKAGE.json without not_for_scored_run (box/pack.py writes both marks) is refused before any run"""
    c = Case(work, "package_marks_missing", {"suffix": ""}, {"suffix": "", "note": "new"},
             package={"old": {"not_for_scored_run": "__drop__"}})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_run_temp_own(work, git):
    """C6: every run has its own temp folder (TEMP, TMP, TMPDIR inside its run dir), so runs in flight at once share
    none: two boards at N = 2; each run's RUNARGS.json env names its own"""
    c = Case(work, "run_temp_own", {"suffix": ""}, {"suffix": "", "note": "new"})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    p = plan_for(c, [segment("sn", False, ins)], ["B1", "B2"])
    p["driver"]["parallel"].update(with_busy(c, {"n": 2, "busy_max": 1}))
    return c, run_driver(c, commit_plan(c, p, git), git=git)


CASES.update({f.__name__[2:]: f for f in (
    c_extension_stop_aside, c_extension_error_other, c_plan_switch_arm_other, c_plan_switch_segment_other,
    c_plan_switch_hunk_other, c_stop_ends_flight, c_preflight_stop_user_config, c_time_limited_n1, c_untimed_n2,
    c_plan_selftest_n_differs, c_plan_selftest_n_same, c_real_selftest_missing, c_real_time_limited_missing,
    c_package_marks_missing, c_run_temp_own)})


def part10_checks(case, exp, msgs, out):
    """Part 10: first_reading {board: verdict} (FIRST_READING.json); no_decision (no DECISION.json, no VERDICT.md);
    verdict_md_has, decision_line_has (DECISION.json test.line); decision_no_out_path; set_aside_none; stop_has_all;
    ended_by_stop [run keys] (RUN.json driver_killed and ended_by_stop, wall below 30 s); gate_parallel {dotted path:
    value} (GATE.json parallel); reading_parallel {segment: N} (READING.json parallel.by_segment); temp_own (each run's
    RUNARGS.json env TEMP, TMP and TMPDIR inside its run dir)"""
    if "first_reading" in exp:
        F = jload(os.path.join(out, "FIRST_READING.json"))
        if not isinstance(F, dict):
            msgs.append("first_reading: no FIRST_READING.json")
        else:
            for bid, v in exp["first_reading"].items():
                have = ((F.get("boards") or {}).get(bid) or {}).get("verdict")
                if have != v:
                    msgs.append("first_reading %s: want %s, have %s" % (bid, v, have))
            if (F.get("test") or {}).get("verdict") is not None:
                msgs.append("first_reading: FIRST_READING.json names a test verdict %r; it is a record only" % (
                    F["test"]["verdict"],))
    if exp.get("no_decision"):
        for n_ in ("DECISION.json", "VERDICT.md"):
            if os.path.exists(os.path.join(out, n_)):
                msgs.append("no_decision: %s was written" % n_)
    if "verdict_md_has" in exp:
        vm = os.path.join(out, "VERDICT.md")
        t = open(vm, encoding="utf-8").read() if os.path.exists(vm) else ""
        if exp["verdict_md_has"] not in t:
            msgs.append("verdict_md_has: want %r in VERDICT.md %r" % (exp["verdict_md_has"], t[:300]))
    if "decision_line_has" in exp or exp.get("decision_no_out_path"):
        dp = os.path.join(out, "DECISION.json")
        raw = open(dp, "rb").read() if os.path.exists(dp) else b""
        D = json.loads(raw.decode("utf-8")) if raw else {}
        ln = (D.get("test") or {}).get("line") or ""
        if "decision_line_has" in exp and exp["decision_line_has"] not in ln:
            msgs.append("decision_line_has: want %r in DECISION.json test.line %r" % (exp["decision_line_has"], ln[:300]))
        if exp.get("decision_no_out_path"):
            for form in (out, out.replace("\\", "/"), json.dumps(out)[1:-1]):
                if form.encode("utf-8") in raw:
                    msgs.append("decision_no_out_path: DECISION.json holds the output path %s" % form)
                    break
    if exp.get("set_aside_none"):
        R = jload(os.path.join(out, "READING.json")) or {}
        if (R.get("test") or {}).get("set_aside"):
            msgs.append("set_aside_none: READING.json sets aside %s" % R["test"]["set_aside"])
    if "stop_has_all" in exp:
        s = (jload(os.path.join(out, "STOP.json")) or {}).get("stop", "")
        for x in exp["stop_has_all"]:
            if x not in s:
                msgs.append("stop_has_all: want %r in %r" % (x, s[:400]))
    for key in exp.get("ended_by_stop") or []:
        d = all_runs(out).get(key)
        R_ = kjload(d, "RUN.json") if d else None
        if not isinstance(R_, dict) or R_.get("driver_killed") is not True or not R_.get("ended_by_stop") \
                or not isinstance(R_.get("wall_s"), (int, float)) or R_["wall_s"] >= 30:
            msgs.append("ended_by_stop %s: want a kept run the driver ended on the stop (driver_killed, ended_by_stop, "
                        "wall below 30 s), have %s" % (key, {k: (R_ or {}).get(k) for k in (
                            "driver_killed", "ended_by_stop", "wall_s")} if d else "no such run"))
    if "gate_parallel" in exp:
        g = (jload(os.path.join(out, "GATE.json")) or {}).get("parallel") or {}
        for path, want in sorted(exp["gate_parallel"].items()):
            v = g
            for k in path.split("."):
                v = v.get(k) if isinstance(v, dict) else None
            if v != want:
                msgs.append("gate_parallel %s: GATE.json parallel has %r, want %r" % (path, v, want))
    if "reading_parallel" in exp:
        R = jload(os.path.join(out, "READING.json")) or {}
        have = (R.get("parallel") or {}).get("by_segment")
        if have != exp["reading_parallel"]:
            msgs.append("reading_parallel: READING.json parallel.by_segment %r, want %r" % (have, exp["reading_parallel"]))
    if exp.get("temp_own"):
        for key, d in sorted(all_runs(out).items()):
            env = (kjload(d, "RUNARGS.json") or {}).get("env") or {}
            rp = ((kjload(d, "RUN.json") or {}).get("run_path")) or ""
            bad = [k for k in ("TEMP", "TMP", "TMPDIR") if not str(env.get(k, "")).replace("\\", "/").startswith(
                rp.replace("\\", "/").rstrip("/") + "/")] if rp else ["run_path"]
            if bad:
                msgs.append("temp_own %s: %s not inside the run's own folder %s (env %s)" % (
                    key, bad, rp, {k: env.get(k) for k in ("TEMP", "TMP", "TMPDIR")}))
                break


def c_read_pool_same(work, git, exp, msgs):
    """Part 10, the reading per board in a pool (the director 21:3x through the coordinator): one plan run with
    driver.read_workers 0 (every reading in the driver's own process) and 2 (each board's more-controls passes and its
    part of every q2cmp.read in a worker process of its own, the same worker for the board throughout, its kept runs'
    units cached there) gives the same decision byte for byte, the same STATE.json per board byte for byte, the same
    start and end order of every run (SCHEDULE.jsonl; N = 1) and the same runs per board. Three boards, no KiCad: B1
    PASS, B2 FAIL (every new run another value), B3's first two old runs differ (more controls to 10). GATE.json names
    read_workers.
    Widened for the per-board reading (READPOOL_DESIGN_0355; the director RULES_GAPS 11-19 03:2x; J's fixture, written
    before the code): a fourth board B4 is VOID after its first runs (start 4, new_2, shows B; as void_extended), so
    2.4.2's extension runs and its second reading re-reads B4 alone in its worker. Each board's output
    read/first/<bid>.json is written at k=0 and k=2, read/second/B4.json only for the extended board; GATE.json
    read_workers at k=2 has the reading's record (k, how, board_peak_bytes null with no P, mem_available_bytes,
    mem_floor_bytes 64 GiB, rereads empty; R151: reading_starts first and second), at k=0 with no P exactly {k 0, how}
    (Q 11-19 05:2x). Then `q2drive.py reread` of the k=0 output's stored runs (the extension runs among them) at
    --read-workers 0 and 2 (Q 11-19 05:0x, the coordinator 04:2x: reread reads a 2.4.2 output in its two passes, the
    first on the view before B4's extension record): the same exit, FIRST_READING.json, READING.json, DECISION.json and
    VERDICT.md byte for byte (a reread pair; a driver pair's READING.json and VERDICT.md hold measured parts, Q 11-19
    04:3x); READING.json's extension {boards [B4], segments, first_reading, rule}; read/first for every board,
    read/second/B4.json only. Last (rp_ext_mismatch): an extension record added by hand to B1's STATE.json in a copy of
    the k=0 output: the first pass's VOID boards (B4) are not the extended ones (B1, B4): reread exit 2, no verdict.
    R152 (the R150 checker's 甲D1 on a5052df): the k=2 reread names P (--read-board-peak-bytes 1000; the k=0 plan names
    none, so the k=0 driver's GATE.json stays {k, how}); with no P from flag or plan it is refused: exit 2, STOP.json
    naming no P, no verdict (reread_nop)"""
    c = Case(work, "read_pool_same", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B2": {"new_1": {"value": "B"}, "new_2": {"value": "B"}, "new_3": {"value": "B"}},
                       "sn/B3": {"old_2": {"value": "X"}}, "sn/B4": {"4": {"value": "B"}}})
    bids = ("B1", "B2", "B3", "B4")
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in bids]
    seed = {n_: open(os.path.join(c.state, n_), "rb").read() for n_ in ("schedule.json", "quiet.json")
            if os.path.isfile(os.path.join(c.state, n_))}
    plans = {}
    for k in (0, 2):
        p = plan_for(c, [segment("sn", False, ins)], list(bids))
        p["driver"]["read_workers"] = k
        p["driver"]["fixture_machine"] = dict(RP_MACHINE)
        if k:
            p["driver"]["read_board_peak_bytes"] = RP_P
        plans[k] = p
    pps = {0: commit_plan(c, plans[0], git)}
    plans[2]["driver"]["judge_code"] = plans[0]["driver"]["judge_code"]
    pps[2] = os.path.join(c.repo, "plan_k2.json")
    jdump(pps[2], plans[2])
    git_run(git, c.repo, "add", "--", "plan_k2.json")
    git_run(git, c.repo, "commit", "-q", "-m", "fixture plan, read_workers 2")
    outs, got = {}, {}
    for k in (0, 2):
        if k == 2:
            os.rename(c.state, os.path.join(c.dir, "state_k0"))
            os.makedirs(c.state)
            for n_, b_ in seed.items():
                with open(os.path.join(c.state, n_), "wb") as f:
                    f.write(b_)
        c.out = outs[k] = os.path.join(c.dir, "out_k%d" % k)
        rc, secs = run_driver(c, pps[k], git=git, log_name="driver_k%d.out" % k)
        m = []
        check(c, exp["runs"][str(k)], rc, m)
        msgs.extend("k=%d: %s" % (k, x) for x in m)
        got[k] = {"exit": rc, "s": secs}
        rp_gate(outs[k], k, msgs, "k=%d" % k, peak=RP_P if k else None,
                mem=RP_MACHINE["mem_available_bytes"] if k else None, passes=("first", "second") if k else None,
                bids=bids)
        rp_board_outputs(outs[k], bids, ("B4",), msgs, "k=%d" % k)
    rp_same((outs[0], outs[2]), ["DECISION.json"] + ["runs/sn/%s/STATE.json" % b for b in bids], msgs, "k=0 / k=2:")
    got["reread"] = rp_reread_pair(c, outs[0], exp["reread"], msgs, ext=("B4",), bids=bids)
    rc, secs, o = run_reread(c, outs[0], "reread_nop", 2)
    got["reread_nop"] = {"exit": rc, "s": secs}
    s_ = (jload(os.path.join(o, "STOP.json")) or {}).get("stop", "")
    if rc != exp["reread_nop"] or "no P" not in s_:
        msgs.append("reread k=2 with no P: exit %s, want %s, STOP.json naming no P (%s)" % (rc, exp["reread_nop"],
                                                                                          s_[:300]))
    rp_no_verdict(o, msgs, "reread k=2 with no P")
    rp_ext_mismatch(c, outs[0], exp, msgs, got)
    seqs = {}
    for k in (0, 2):
        sp_ = os.path.join(outs[k], "SCHEDULE.jsonl")
        evs = [json.loads(x) for x in open(sp_, encoding="utf-8") if x.strip()] if os.path.exists(sp_) else []
        seqs[k] = [(e.get("ev"), e.get("seg"), e.get("board"), e.get("arm"), e.get("k"), e.get("spacer"))
                   for e in evs if e.get("ev") in ("start", "end")]
    got["events"] = {k: len(v) for k, v in seqs.items()}
    if seqs[0] != seqs[2] or not seqs[0]:
        i = next((i for i, (x, y) in enumerate(zip(seqs[0], seqs[2])) if x != y), min(len(seqs[0]), len(seqs[2])))
        msgs.append("run order (SCHEDULE.jsonl start and end) differs between k=0 and k=2 at event %d: %s / %s" % (
            i, seqs[0][i:i + 1], seqs[2][i:i + 1]))
    R = {k: jload(os.path.join(outs[k], "READING.json")) or {} for k in (0, 2)}
    for bid in bids:
        rr = {k: [(rn, r.get("arm"), r.get("status")) for so in (((R[k].get("boards") or {}).get(bid) or {}).get(
            "segments") or {}).values() for rn, r in (so.get("runs") or {}).items()] for k in (0, 2)}
        if rr[0] != rr[2] or not rr[0]:
            msgs.append("%s: runs k=0 %s, k=2 %s" % (bid, rr[0], rr[2]))
    return got


# ------------------------------------------------------------------------------------------------------------------
# The per-board reading (READPOOL_DESIGN_0355 as approved: the director RULES_GAPS 11-19 03:2x, 03:3x; J's fixtures,
# written before Q's code, the coordinator 11-19 04:0x). Each board's reading is a pure function of its stored runs,
# read in its worker (board i on worker i mod k), its output <out>/read/<pass>/<bid>.json written at k=0 too; one
# combine reads only those. A dead worker means that board is read again (attempt 2 in a fresh worker, attempt 3
# alone), never a verdict: a death on attempt 3 stops the test (exit 2, STOP.json) with no READING.json,
# DECISION.json, VERDICT.md or FIRST_READING.json (GATE.json read_workers: the record of seven keys with k > 0 or P
# given, R151 adding reading_starts; at k=0 with no P exactly {k: 0, how}, Q 11-19 05:2x). k: MemAvailable >= 64 GiB +
# k x 1.5 x P at the reading's start when P (driver.read_board_peak_bytes, reread --read-board-peak-bytes) is given and
# k > 0, else Stop with no verdict; R151 (Q 11-19 05:3x): a plan with k > 0 names P, so these plans name P 1000 and a
# stand-in machine with 10**12 bytes, and READ_JOBS.json is then written. `q2drive.py reread --plan --runs --out
# --read-workers k` reads stored runs as the driver does. Test hooks (Q 11-19 04:1x), read only for a fixture plan:
# env Q2DRIVE_TEST_READ_KILL="<bid>:<n>" (the worker reading that board ends
# itself with os._exit(9) right after the board's first run's units are taken, on its attempts 1..n, first and 2.4.2
# second reading only; ignored at k=0; each death a record {job, board, attempt, why, next, t} in GATE.json
# read_workers.rereads, REREAD.json rereads; a third death: STOP.json "died on 3 attempts") and driver.fixture_machine
# {cores, mem_available_bytes} (the existing stand-in machine_now reads; the k check reads it too). Byte for byte (Q
# 11-19 04:3x): two driver runs differ in their measured parts (system cores, start load, plan_sha256: the plans differ
# in driver.read_workers), so a driver pair compares DECISION.json and every STATE.json; a reread pair (two readings of
# the same stored runs) compares READING.json, DECISION.json and VERDICT.md

RP_FILES = ("READING.json", "DECISION.json", "VERDICT.md")
RP_NO_VERDICT = ("READING.json", "DECISION.json", "VERDICT.md", "FIRST_READING.json")
RP_MEM_FLOOR = 64 * 2 ** 30
RP_GATE_KEYS = ("k", "how", "board_peak_bytes", "mem_available_bytes", "mem_floor_bytes", "rereads", "reading_starts",
                "hand_out")
RP_HAND_KEYS = ("board", "pcb_bytes", "planned_runs", "key")
RP_START_KEYS = ("pass", "mem_available_bytes", "need_bytes", "waited_s", "t")
# R151 (Q 11-19 05:3x): a plan with driver.read_workers > 0 names P; with P and k > 0 the k rule runs, so a PC fixture
# plan with k > 0 names a stand-in machine with the memory for it
RP_P = 1000
RP_MACHINE = {"cores": 64, "mem_available_bytes": 10 ** 12}
RP_STATS = ("cache_entries_released", "rss_after_release_kb")
RP_EXT_KEYS = ("boards", "segments", "first_reading", "rule")


def rp_same(outs, names, msgs, label):
    """each name byte for byte the same in both outputs (a JSON file's first difference named)"""
    for name in names:
        fs = [os.path.join(o, *name.split("/")) for o in outs]
        if not all(os.path.isfile(x) for x in fs):
            msgs.append("%s %s: written %s / %s" % (label, name, os.path.isfile(fs[0]), os.path.isfile(fs[1])))
            continue
        b0, b1 = (open(x, "rb").read() for x in fs)
        if b0 == b1:
            continue
        where = None
        if name.endswith(".json"):
            try:
                where = first_diff(json.loads(b0.decode("utf-8")), json.loads(b1.decode("utf-8")))
            except ValueError:
                where = None
        if where is None:
            i = next((i for i, (x, y) in enumerate(zip(b0, b1)) if x != y), min(len(b0), len(b1)))
            where = "byte %d (%r / %r)" % (i, b0[max(0, i - 40):i + 40], b1[max(0, i - 40):i + 40])
        msgs.append("%s %s differs: first at %s" % (label, name, where))


def rp_gate(out, k, msgs, label, peak=None, mem=None, passes=None, jobs=None, bids=None):
    """GATE.json read_workers: the per-board reading's record (Q 11-19 04:1x) with k > 0 or P given, seven keys (R151,
    Q 11-19 05:3x: reading_starts, one item {pass, mem_available_bytes, need_bytes, waited_s, t} per reading pass,
    passes: their pass names in order when given; [] at k 0); at k=0 with no P exactly today's {k: 0, how} (Q 11-19
    05:2x: the switch-off guard, sw_off, compares GATE.json with the base driver's). READ_JOBS.json (R151) written
    only when k > 0 or P is given, its jobs' stats naming cache_entries_released and rss_after_release_kb; checked
    when jobs (default: passes given, a reading that ended). The eighth key hand_out (Q 11-19 06:4x) checked by
    rp_hand_out over bids"""
    rj = os.path.join(out, "READ_JOBS.json")
    if k == 0 and peak is None:
        if os.path.exists(rj):
            msgs.append("%s: READ_JOBS.json written at k=0 with no P" % label)
    elif not (jobs if jobs is not None else passes is not None):
        pass
    elif not os.path.isfile(rj):
        msgs.append("%s: no READ_JOBS.json (k %d, P %r)" % (label, k, peak))
    else:
        txt = open(rj, encoding="utf-8").read()
        if [x for x in RP_STATS if x not in txt]:
            msgs.append("%s: READ_JOBS.json names no %s" % (label, [x for x in RP_STATS if x not in txt]))
    g = (jload(os.path.join(out, "GATE.json")) or {}).get("read_workers")
    if not isinstance(g, dict):
        msgs.append("%s: GATE.json has no read_workers record" % label)
        return {}
    if k == 0 and peak is None:
        if sorted(g) != ["how", "k"] or g.get("k") != 0:
            msgs.append("%s: GATE.json read_workers %s, want exactly {k: 0, how} at k=0 with no P" % (
                label, json.dumps(g)[:300]))
        return g
    lack = [x for x in RP_GATE_KEYS if x not in g]
    if lack:
        msgs.append("%s: GATE.json read_workers lacks %s (have %s)" % (label, lack, sorted(g)))
    if g.get("k") != k:
        msgs.append("%s: GATE.json read_workers k %r, want %d" % (label, g.get("k"), k))
    if g.get("board_peak_bytes") != peak:
        msgs.append("%s: GATE.json read_workers board_peak_bytes %r, want %r" % (label, g.get("board_peak_bytes"),
                                                                                 peak))
    if "mem_floor_bytes" in g and g.get("mem_floor_bytes") != RP_MEM_FLOOR:
        msgs.append("%s: GATE.json read_workers mem_floor_bytes %r, want %d" % (label, g.get("mem_floor_bytes"),
                                                                                RP_MEM_FLOOR))
    if mem is not None and g.get("mem_available_bytes") != mem:
        msgs.append("%s: GATE.json read_workers mem_available_bytes %r, want the stand-in %d" % (
            label, g.get("mem_available_bytes"), mem))
    if "rereads" in g and not isinstance(g.get("rereads"), list):
        msgs.append("%s: GATE.json read_workers rereads %r is no list" % (label, g.get("rereads")))
    rs = g.get("reading_starts")
    if "reading_starts" in g:
        if not isinstance(rs, list) or [x for x in rs if not isinstance(x, dict)
                                        or [y for y in RP_START_KEYS if y not in x]]:
            msgs.append("%s: GATE.json read_workers reading_starts %s, want items {%s}" % (
                label, json.dumps(rs)[:300], ", ".join(RP_START_KEYS)))
        elif k == 0 and rs:
            msgs.append("%s: GATE.json read_workers reading_starts %s at k 0, want []" % (label, json.dumps(rs)[:300]))
        elif k and passes is not None and [x.get("pass") for x in rs] != list(passes):
            msgs.append("%s: GATE.json read_workers reading_starts passes %s, want %s" % (
                label, [x.get("pass") for x in rs], list(passes)))
    if bids and "hand_out" in g:
        rp_hand_out(g.get("hand_out"), bids, msgs, "%s GATE.json" % label)
    return g


def rp_hand_out(ho, bids, msgs, label):
    """read_workers.hand_out (Q 11-19 06:4x): {how, boards: [{board, pcb_bytes, planned_runs, key}]}, every board of
    the plan once, key = pcb_bytes x planned_runs, key descending with ties in plan order (bids: the plan order); a
    null pcb_bytes (unreadable) leaves the order unchecked"""
    bs = ho.get("boards") if isinstance(ho, dict) else None
    if not isinstance(ho, dict) or "how" not in ho or not isinstance(bs, list) \
            or [x for x in bs if not isinstance(x, dict) or [y for y in RP_HAND_KEYS if y not in x]]:
        msgs.append("%s: hand_out %s, want {how, boards: [{%s}]}" % (label, json.dumps(ho)[:300],
                                                                    ", ".join(RP_HAND_KEYS)))
        return
    if sorted(x["board"] for x in bs) != sorted(bids):
        msgs.append("%s: hand_out boards %s, want each of %s once" % (label, [x["board"] for x in bs], list(bids)))
        return
    if all(isinstance(x["pcb_bytes"], int) and isinstance(x["planned_runs"], int) for x in bs):
        bad = [x for x in bs if x["key"] != x["pcb_bytes"] * x["planned_runs"]]
        if bad:
            msgs.append("%s: hand_out key is not pcb_bytes x planned_runs: %s" % (label, json.dumps(bad)[:300]))
        want = sorted(bs, key=lambda x: (-x["key"], list(bids).index(x["board"])))
        if [x["board"] for x in bs] != [x["board"] for x in want]:
            msgs.append("%s: hand_out order %s, want %s (key descending, ties in plan order)" % (
                label, [(x["board"], x["key"]) for x in bs], [x["board"] for x in want]))


def rp_board_outputs(out, bids, second, msgs, label):
    """each board's first-reading output written (k=0 too); a second-reading output for the 2.4.2-extended boards
    only"""
    for bid in bids:
        if not os.path.isfile(os.path.join(out, "read", "first", "%s.json" % bid)):
            msgs.append("%s: no read/first/%s.json" % (label, bid))
        s2 = os.path.isfile(os.path.join(out, "read", "second", "%s.json" % bid))
        if s2 != (bid in second):
            msgs.append("%s: read/second/%s.json %s, want %s" % (label, bid, "written" if s2 else "not written",
                                                                "written (2.4.2-extended)" if bid in second
                                                                else "none (not extended)"))


def rp_rereads(items, want, msgs, label):
    """the dead-worker records (GATE.json read_workers.rereads, REREAD.json rereads; Q 11-19 04:3x: {job, board,
    attempt, why, next, t}): [(job, board, attempt, next)], each with a why"""
    have = [(x.get("job"), x.get("board"), x.get("attempt"), x.get("next")) for x in (items or [])
            if isinstance(x, dict)]
    if have != [tuple(w) for w in want]:
        msgs.append("%s: rereads %s, want %s" % (label, have, [tuple(w) for w in want]))
    for x in items or []:
        if isinstance(x, dict) and not x.get("why"):
            msgs.append("%s: a reread record names no why: %s" % (label, x))


def rp_no_verdict(out, msgs, label):
    """a stop with no verdict: STOP.json written; none of READING.json, DECISION.json, VERDICT.md, FIRST_READING.json"""
    if not os.path.isfile(os.path.join(out, "STOP.json")):
        msgs.append("%s: no STOP.json" % label)
    there = [n for n in RP_NO_VERDICT if os.path.exists(os.path.join(out, n))]
    if there:
        msgs.append("%s: a stop with no verdict wrote %s" % (label, there))


def rp_fresh_state(c, seed, label):
    """the fake's state as at the case's start (start counts, pids, samples): the used one kept as state_<label>"""
    os.rename(c.state, os.path.join(c.dir, "state_%s" % label))
    os.makedirs(c.state)
    for n_, b_ in seed.items():
        with open(os.path.join(c.state, n_), "wb") as f:
            f.write(b_)


def rp_seed(c):
    return {n_: open(os.path.join(c.state, n_), "rb").read() for n_ in ("schedule.json", "quiet.json")
            if os.path.isfile(os.path.join(c.state, n_))}


def rp_commit_more(c, git, plans, first_label):
    """the case's further plans committed beside the first (commit_plan), each with the first plan's judge_code:
    {label: plan path}"""
    pps = {first_label: commit_plan(c, plans[first_label], git)}
    for lab, p in plans.items():
        if lab == first_label:
            continue
        p["driver"]["judge_code"] = plans[first_label]["driver"]["judge_code"]
        pps[lab] = os.path.join(c.repo, "plan_%s.json" % lab)
        jdump(pps[lab], p)
        git_run(git, c.repo, "add", "--", "plan_%s.json" % lab)
        git_run(git, c.repo, "commit", "-q", "-m", "fixture plan %s" % lab)
    return pps


def run_reread(c, src, name, k, env_add=None, peak=None):
    """`q2drive.py reread` (Q 11-19 03:5x) of a driver output's stored runs: --plan <src>/PLAN.json (the plan as run)
    --runs <src>/runs --out <case>/<name> --read-workers k [--read-board-peak-bytes P]; no plan sha (a diagnostic
    re-read, bound by platform and commits); the trees default to <src>/code. -> (rc, seconds, out)"""
    out = os.path.join(c.dir, name)
    cmd = [PY, "-I", os.path.join(c.q2, "q2drive.py"), "reread", "--plan", os.path.join(src, "PLAN.json"),
           "--runs", os.path.join(src, "runs"), "--out", out, "--read-workers", str(k)]
    if peak is not None:
        cmd += ["--read-board-peak-bytes", str(peak)]
    env = dict(os.environ)
    for k_ in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        env[k_] = "1"
    env.update(c.user_env)
    env.update(env_add or {})
    t0 = time.time()
    with open(os.path.join(c.dir, "%s.out" % name), "w", encoding="utf-8") as fo:
        rc = subprocess.run(cmd, stdout=fo, stderr=subprocess.STDOUT, env=env).returncode
    return rc, round(time.time() - t0, 1), out


def rp_reread_pair(c, src, want, msgs, kill=None, kill_want=None, ext=(), bids=()):
    """the box proof's PC twin: reread of src's stored runs at k=0 and k=2 (kill: Q2DRIVE_TEST_READ_KILL for the k=2
    reread), the same exit (want: 10 or 11, a fixture plan) and READING.json, DECISION.json, VERDICT.md byte for byte;
    REREAD.json names k and, with a kill, its rereads (kill_want). ext: the boards the stored runs extended (2.4.2;
    Q 11-19 05:0x, the coordinator 04:2x): reread reads both passes, so FIRST_READING.json (the first pass) byte for
    byte too and READING.json's extension {boards = ext, segments, first_reading, rule}; with no extension record one
    pass, no FIRST_READING.json. bids: each board's read/first output, read/second for the ext boards only.
    R152 (q2bd 45c0fb0; the R150 checker's 甲D1 on a5052df): a reread at k > 0 needs P, from --read-board-peak-bytes
    or the plan's driver.read_board_peak_bytes. src's plan (a k=0 driver run) names none, so the k=2 reread gives
    --read-board-peak-bytes RP_P; the plan's driver.fixture_machine is the stand-in machine the k rule reads.
    REREAD.json board_peak_bytes_from: the flag at k 2, null at k 0"""
    got = {}
    outs = {}
    for k in (0, 2):
        env = {"Q2DRIVE_TEST_READ_KILL": kill} if (kill and k == 2) else None
        rc, secs, outs[k] = run_reread(c, src, "reread_k%d" % k, k, env_add=env, peak=RP_P if k else None)
        got[k] = {"exit": rc, "s": secs}
        if rc != want:
            msgs.append("reread k=%d: exit %s, want %s (%s)" % (k, rc, want, (jload(os.path.join(outs[k], "STOP.json"))
                                                                               or {}).get("stop", "")[:300]))
        rr = jload(os.path.join(outs[k], "REREAD.json")) or {}
        kk = next((rr[x] for x in ("k", "K", "read_workers") if x in rr), None)
        if kk != k:
            msgs.append("reread k=%d: REREAD.json names k %r" % (k, kk))
        pf = rr.get("board_peak_bytes_from", "absent")
        if pf != ("--read-board-peak-bytes" if k else None):
            msgs.append("reread k=%d: REREAD.json board_peak_bytes_from %r, want %r (R152)" % (
                k, pf, "--read-board-peak-bytes" if k else None))
        if k == 2 and kill:
            rp_rereads(rr.get("rereads"), kill_want, msgs, "reread k=2 REREAD.json")
        if k == 2 and bids:
            rp_hand_out((rr.get("read_gate") or {}).get("hand_out"), bids, msgs, "reread k=2 REREAD.json read_gate")
        if k == 2:
            # R151 (Q 11-19 05:3x): the units cache released after each job; REREAD.json boards.<b>.<job>[*]
            for bid in bids:
                bo = (rr.get("boards") or {}).get(bid) or {}
                if not any(isinstance(v, list) and any(isinstance(x, dict) and all(y in x for y in RP_STATS) for x in v)
                           for v in bo.values()):
                    msgs.append("reread k=2: REREAD.json boards.%s has no job with %s" % (bid, list(RP_STATS)))
    rp_same((outs[0], outs[2]), (("FIRST_READING.json",) if ext else ()) + RP_FILES, msgs, "reread k=0 / k=2:")
    for k in (0, 2):
        x = (jload(os.path.join(outs[k], "READING.json")) or {}).get("extension")
        if ext:
            if not isinstance(x, dict) or [n for n in RP_EXT_KEYS if n not in x] \
                    or sorted(x.get("boards") or []) != sorted(ext):
                msgs.append("reread k=%d: READING.json extension %s, want {boards %s, segments, first_reading, rule}"
                            % (k, json.dumps(x)[:300], list(ext)))
        else:
            if os.path.exists(os.path.join(outs[k], "FIRST_READING.json")):
                msgs.append("reread k=%d: FIRST_READING.json written, want none (no extension record: one pass)" % k)
            if x:
                msgs.append("reread k=%d: READING.json extension %s, want none" % (k, json.dumps(x)[:200]))
        if bids:
            rp_board_outputs(outs[k], bids, ext, msgs, "reread k=%d" % k)
    return got


def rp_ext_mismatch(c, src, exp, msgs, got):
    """Q 11-19 05:0x (optional): stored runs whose extension records the first pass does not reproduce. A copy of
    src (read_pool_same's k=0 output: B4 extended) with an extension record added by hand to B1, a board that read
    PASS: B4's after_start (every B1 run started before it), B1's need plus the extension's increments (so the need
    before it is B1's own), nothing queued. reread at k=0: the first pass reads B1 PASS, its VOID boards [B4] are not
    the extended [B1, B4]: exit 2 (exp reread_mismatch), STOP.json naming B1, no reading"""
    mm = os.path.join(c.dir, "out_k0_mismatch")
    shutil.copytree(src, mm)
    sp = os.path.join(mm, "runs", "sn", "B1", "STATE.json")
    st = jload(sp) or {}
    ex4 = (jload(os.path.join(src, "runs", "sn", "B4", "STATE.json")) or {}).get("extension") or {}
    if st.get("extension") is not None or not isinstance(ex4.get("after_start"), int) \
            or not isinstance(st.get("need"), dict):
        msgs.append("mismatch: no record made (B1 STATE.json extension %r, need %r; B4's after_start %r)" % (
            st.get("extension"), st.get("need"), ex4.get("after_start")))
        return
    st["extension"] = {"after_start": ex4["after_start"], "queued": [],
                       "need": {a: n + (2 if a == "old" else 3) for a, n in st["need"].items()}}
    os.chmod(sp, stat.S_IREAD | stat.S_IWRITE)
    jdump(sp, st)
    rc, secs, o = run_reread(c, mm, "reread_mismatch", 0)
    got["reread_mismatch"] = {"exit": rc, "s": secs}
    s_ = (jload(os.path.join(o, "STOP.json")) or {}).get("stop", "")
    if rc != exp["reread_mismatch"]:
        msgs.append("mismatch: reread exit %s, want %s (%s)" % (rc, exp["reread_mismatch"], s_[:300]))
    rp_no_verdict(o, msgs, "mismatch")
    if "B1" not in s_ or "extended" not in s_:
        msgs.append("mismatch: STOP.json does not name B1 among the extended boards: %r" % s_[:400])


def rp_two(c, git, exp, msgs, bids, kicad=False, ignore=None, second=(), kill=None, kill_want=None):
    """the driver at read_workers 0 and 2 (kill: Q2DRIVE_TEST_READ_KILL for the k=2 run) over the same fixture runs:
    each run's wants (exp["runs"]), the reading's record in GATE.json (k=2 with a kill: its rereads), each board's
    outputs, DECISION.json and every board's STATE.json byte for byte (a driver pair). -> (outs, got)"""
    seg = "sg" if kicad else "sn"
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in bids]
    seed = rp_seed(c)
    plans = {}
    for k in (0, 2):
        p = plan_for(c, [segment(seg, kicad, ins)], list(bids))
        p["driver"]["read_workers"] = k
        p["driver"]["fixture_machine"] = dict(RP_MACHINE)
        if k:
            p["driver"]["read_board_peak_bytes"] = RP_P
        if ignore:
            p["ignore"] = json.loads(json.dumps(ignore))
        plans["k%d" % k] = p
    pps = rp_commit_more(c, git, plans, "k0")
    outs, got = {}, {}
    for k in (0, 2):
        if k == 2:
            rp_fresh_state(c, seed, "k0")
        c.out = outs[k] = os.path.join(c.dir, "out_k%d" % k)
        env = {"Q2DRIVE_TEST_READ_KILL": kill} if (kill and k == 2) else None
        rc, secs = run_driver(c, pps["k%d" % k], git=git, log_name="driver_k%d.out" % k, env_add=env)
        m = []
        check(c, exp["runs"][str(k)], rc, m)
        msgs.extend("k=%d: %s" % (k, x) for x in m)
        got[k] = {"exit": rc, "s": secs}
        g = rp_gate(outs[k], k, msgs, "k=%d" % k, peak=RP_P if k else None,
                    mem=RP_MACHINE["mem_available_bytes"] if k else None,
                    passes=(("first", "second") if second else ("first",)) if k else None, bids=bids)
        rp_board_outputs(outs[k], bids, second, msgs, "k=%d" % k)
        if k == 2 and kill:
            rp_rereads(g.get("rereads"), kill_want, msgs, "k=2 GATE.json")
        elif "rereads" in g and g.get("rereads"):
            msgs.append("k=%d: GATE.json read_workers rereads %s, want none" % (k, g.get("rereads")))
    rp_same((outs[0], outs[2]), ["DECISION.json"] + ["runs/%s/%s/STATE.json" % (seg, b) for b in bids], msgs,
            "k=0 / k=2:")
    return outs, got


def c_read_pool_kill_once(work, git, exp, msgs):
    """The per-board reading: a worker that dies is never a verdict; its board is read again. Two boards, no KiCad, B1
    PASS, B2 FAIL; at k=2 the worker reading B2 ends itself (Q2DRIVE_TEST_READ_KILL B2:1, os._exit(9) after B2's first
    run's units) on its first attempt; attempt 2 in a fresh worker reads it. DECISION.json and both STATE.json byte for
    byte as at k=0; GATE.json read_workers.rereads one record (read_board, B2, attempt 1, re-read) with its why. Then
    reread of the k=0 output's runs at k=0 and at k=2 with the same kill: READING.json, DECISION.json and VERDICT.md
    byte for byte, REREAD.json rereads the same one record"""
    c = Case(work, "read_pool_kill_once", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B2": {"new_1": {"value": "B"}, "new_2": {"value": "B"}, "new_3": {"value": "B"}}})
    want = [("read_board", "B2", 1, "re-read")]
    outs, got = rp_two(c, git, exp, msgs, ("B1", "B2"), kill="B2:1", kill_want=want)
    got["reread"] = rp_reread_pair(c, outs[0], exp["reread"], msgs, kill="B2:1", kill_want=want, bids=("B1", "B2"))
    return got


def c_read_pool_kill_thrice(work, git, exp, msgs):
    """The per-board reading: a board whose worker dies on all three attempts (Q2DRIVE_TEST_READ_KILL B2:3; attempt 2
    in a fresh worker, attempt 3 alone) stops the test: exit 2, STOP.json naming B2 and "died on 3 attempts", and no
    READING.json, DECISION.json, VERDICT.md or FIRST_READING.json (a dead worker is never a verdict). GATE.json
    read_workers.rereads: (read_board, B2, 1, re-read), (read_board, B2, 2, re-read alone), (read_board, B2, 3, stop).
    reread (R151, Q 11-19 05:3x item 5): the stopped output's runs are refused (STOP.json beside them, an A1 sign):
    exit 2 naming A1, no verdict. The deaths in reread: a k=0 driver run of the same plan with no hook (its reading
    ends), then reread of its runs at k=2 with B2:3 and --read-board-peak-bytes 1000 (R152: its plan names no P): exit
    2, STOP.json "died on 3 attempts", no verdict, REREAD.json rereads the same three records"""
    c = Case(work, "read_pool_kill_thrice", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B2": {"new_1": {"value": "B"}, "new_2": {"value": "B"}, "new_3": {"value": "B"}}})
    want = [("read_board", "B2", 1, "re-read"), ("read_board", "B2", 2, "re-read alone"),
            ("read_board", "B2", 3, "stop")]
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    seed = rp_seed(c)
    plans = {}
    for k in (2, 0):
        p = plan_for(c, [segment("sn", False, ins)], ["B1", "B2"])
        p["driver"]["read_workers"] = k
        p["driver"]["fixture_machine"] = dict(RP_MACHINE)
        if k:
            p["driver"]["read_board_peak_bytes"] = RP_P
        plans["k%d" % k] = p
    pps = rp_commit_more(c, git, plans, "k2")
    c.out = os.path.join(c.dir, "out_k2")
    rc, secs = run_driver(c, pps["k2"], git=git, log_name="driver_k2.out", env_add={"Q2DRIVE_TEST_READ_KILL": "B2:3"})
    got = {"exit": rc, "s": secs}
    check(c, exp["runs"]["2"], rc, msgs)
    rp_no_verdict(c.out, msgs, "k=2")
    st_ = json.dumps(jload(os.path.join(c.out, "STOP.json")) or {})
    if "B2" not in st_ or "died on 3 attempts" not in st_:
        msgs.append("k=2: STOP.json does not name B2 and \"died on 3 attempts\": %s" % st_[:400])
    g = rp_gate(c.out, 2, msgs, "k=2", peak=RP_P, mem=RP_MACHINE["mem_available_bytes"], passes=("first",), jobs=False,
                bids=("B1", "B2"))
    rp_rereads(g.get("rereads"), want, msgs, "k=2 GATE.json")
    # R151 item 5: STOP.json beside the runs, an A1 sign: refused whatever the record
    rc1, secs1, o1 = run_reread(c, c.out, "reread_stopped", 2)
    got["reread_stopped"] = {"exit": rc1, "s": secs1}
    s1 = (jload(os.path.join(o1, "STOP.json")) or {}).get("stop", "")
    if rc1 != exp["reread_stopped"] or "A1" not in s1 or "STOP.json" not in s1:
        msgs.append("reread of the stopped output: exit %s, want %s, STOP.json naming A1 and STOP.json (%s)" % (
            rc1, exp["reread_stopped"], s1[:300]))
    rp_no_verdict(o1, msgs, "reread of the stopped output")
    # the deaths in reread, on a k=0 output whose reading ended
    rp_fresh_state(c, seed, "k2")
    o0 = c.out = os.path.join(c.dir, "out_k0")
    rc0, secs0 = run_driver(c, pps["k0"], git=git, log_name="driver_k0.out")
    got["0"] = {"exit": rc0, "s": secs0}
    m = []
    check(c, exp["runs"]["0"], rc0, m)
    msgs.extend("k=0: %s" % x for x in m)
    rc2, secs2, o2 = run_reread(c, o0, "reread_k2", 2, env_add={"Q2DRIVE_TEST_READ_KILL": "B2:3"}, peak=RP_P)
    got["reread"] = {"exit": rc2, "s": secs2}
    if rc2 != exp["reread"]:
        msgs.append("reread k=2: exit %s, want %s (a stop)" % (rc2, exp["reread"]))
    rp_no_verdict(o2, msgs, "reread k=2")
    s2 = json.dumps(jload(os.path.join(o2, "STOP.json")) or {})
    if "B2" not in s2 or "died on 3 attempts" not in s2:
        msgs.append("reread k=2: STOP.json does not name B2 and \"died on 3 attempts\": %s" % s2[:400])
    rr = jload(os.path.join(o2, "REREAD.json"))
    if rr is None:
        msgs.append("reread k=2: no REREAD.json")
    else:
        rp_rereads(rr.get("rereads"), want, msgs, "reread k=2 REREAD.json")
    return got


def c_read_pool_k_check(work, git, exp, msgs):
    """The per-board reading's k check (the k rule: MemAvailable >= 64 GiB + k x 1.5 x P at the reading's start, when P
    is given and k > 0; else Stop with no verdict). One board, no KiCad, B1 PASS (the test VOID: no planted change).
    Runs, each from the fake's start:
    k0_peak: read_workers 0, driver.read_board_peak_bytes 10**15: no check at k=0, B1 PASS, GATE.json names P;
    k2_peak: read_workers 2, the same P, MemAvailable as read: exit 2, STOP.json naming the k rule, no verdict;
    k2_low: read_workers 2, P 1000, driver.fixture_machine {cores 64, mem_available_bytes 64 GiB + 2999} (one byte under
    64 GiB + 2 x 1.5 x 1000): exit 2, no verdict;
    k2_edge: the stand-in 64 GiB + 3000: the check holds, B1 PASS, GATE.json names P 1000 and the stand-in.
    Then reread of k0_peak's runs at --read-workers 2 --read-board-peak-bytes 10**15: exit 2, no verdict; at
    --read-workers 0 with the same P: the check is not made, the reading is written"""
    c = Case(work, "read_pool_k_check", {"suffix": ""}, {"suffix": "", "note": "new"})
    ins = [c.stored("B1", "brd", "board B1\n")]
    seed = rp_seed(c)
    runs = (("k0_peak", 0, 10 ** 15, None), ("k2_peak", 2, 10 ** 15, None),
            ("k2_low", 2, 1000, RP_MEM_FLOOR + 2999), ("k2_edge", 2, 1000, RP_MEM_FLOOR + 3000))
    plans = {}
    for lab, k, peak, mem in runs:
        p = plan_for(c, [segment("sn", False, ins)], ["B1"])
        p["driver"]["read_workers"] = k
        p["driver"]["read_board_peak_bytes"] = peak
        if mem is not None:
            p["driver"]["fixture_machine"] = {"cores": 64, "mem_available_bytes": mem}
        plans[lab] = p
    pps = rp_commit_more(c, git, plans, "k0_peak")
    got, outs = {}, {}
    for i, (lab, k, peak, mem) in enumerate(runs):
        if i:
            rp_fresh_state(c, seed, runs[i - 1][0])
        c.out = outs[lab] = os.path.join(c.dir, "out_%s" % lab)
        rc, secs = run_driver(c, pps[lab], git=git, log_name="driver_%s.out" % lab)
        got[lab] = {"exit": rc, "s": secs}
        m = []
        check(c, exp["runs"][lab], rc, m)
        msgs.extend("%s: %s" % (lab, x) for x in m)
        if exp["runs"][lab].get("exit") == 2:
            rp_no_verdict(c.out, msgs, lab)
        if os.path.isfile(os.path.join(c.out, "GATE.json")):
            rp_gate(c.out, k, msgs, lab, peak=peak, mem=mem,
                    passes=("first",) if exp["runs"][lab].get("exit") != 2 else None, bids=("B1",))
        elif exp["runs"][lab].get("exit") != 2:
            msgs.append("%s: no GATE.json" % lab)
    for lab, k in (("reread_k2_peak", 2), ("reread_k0_peak", 0)):
        rc, secs, o = run_reread(c, outs["k0_peak"], lab, k, peak=10 ** 15)
        got[lab] = {"exit": rc, "s": secs}
        w = exp["reread"][lab]
        if rc != w:
            msgs.append("%s: exit %s, want %s (%s)" % (lab, rc, w, (jload(os.path.join(o, "STOP.json")) or {}).get(
                "stop", "")[:300]))
        if w == 2:
            rp_no_verdict(o, msgs, lab)
            if "k rule" not in (jload(os.path.join(o, "STOP.json")) or {}).get("stop", ""):
                msgs.append("%s: STOP.json does not name the k rule" % lab)
        elif not all(os.path.isfile(os.path.join(o, n)) for n in RP_FILES):
            msgs.append("%s: the reading not written (%s)" % (lab, [n for n in RP_FILES
                                                                    if not os.path.isfile(os.path.join(o, n))]))
    return got


# R142 U1 (the director RULES_GAPS 11-19 00:4x (a)): the uuid value of .kicad_pcb records named a fresh random id, as
# make_fixtures.py's UUID_IGN, over the fake's board file (its segment's uuid is fresh in every run: fakeseg.py BOARD)
RP_UUID_IGN = {"class": "random_id", "files": ["wd/board.kicad_pcb"], "pcb_uuid": "uuid",
               "source": "router/py/ingest.py:2627,4353,tools/leak_test.py:63-66",
               "why": "driver fixture: fakeseg.py gives the board's segment a fresh uuid in every run"}


def rp_find(o, key):
    """every value of key anywhere in a JSON tree"""
    out = []
    if isinstance(o, dict):
        for k_, v in o.items():
            if k_ == key:
                out.append(v)
            out += rp_find(v, key)
    elif isinstance(o, list):
        for v in o:
            out += rp_find(v, key)
    return out


def c_read_pool_u1(work, git, exp, msgs):
    """The per-board reading with U1-masked boards (R142, R148): two boards on a KiCad segment whose board file's
    segment uuid is fresh in every run, the plan's pcb_uuid ignore entry over wd/board.kicad_pcb: each board's line
    masks the values its old runs differ on (the keep and the child multiset taken from the record texts before they are
    dropped, the design's q2cmp item). At k=0 and k=2: DECISION.json and both STATE.json byte for byte; READING.json
    names uuid_masked for wd/board.kicad_pcb on both boards. Then reread of the k=0 output's runs at k=0 and 2:
    READING.json (uuid_masked named there too), DECISION.json and VERDICT.md byte for byte"""
    c = Case(work, "read_pool_u1", {"retries": 0, "suffix": ""}, {"retries": 0, "suffix": "", "note": "new"})
    outs, got = rp_two(c, git, exp, msgs, ("B1", "B2"), kicad=True, ignore=[dict(RP_UUID_IGN)])
    R = jload(os.path.join(outs[0], "READING.json")) or {}
    for bid in ("B1", "B2"):
        um = rp_find((R.get("boards") or {}).get(bid) or {}, "uuid_masked")
        if not any(isinstance(x, dict) and "wd/board.kicad_pcb" in x for x in um):
            msgs.append("k=0 %s: READING.json names no uuid_masked for wd/board.kicad_pcb (%s)" % (bid, um[:2]))
    got["reread"] = rp_reread_pair(c, outs[0], exp["reread"], msgs, bids=("B1", "B2"))
    R2 = jload(os.path.join(c.dir, "reread_k0", "READING.json")) or {}
    for bid in ("B1", "B2"):
        um = rp_find((R2.get("boards") or {}).get(bid) or {}, "uuid_masked")
        if not any(isinstance(x, dict) and "wd/board.kicad_pcb" in x for x in um):
            msgs.append("reread k=0 %s: READING.json names no uuid_masked for wd/board.kicad_pcb" % bid)
    return got


def c_read_pool_job_error(work, git, exp, msgs):
    """A read job's own error is never a verdict, at k 0 and k > 0 (the coordinator 11-19 06:4x; Q's R151 hook, a
    fixture plan only: Q2DRIVE_TEST_READ_ERROR="<job>:<board>", that job of that board raises ValueError on every
    attempt).
    Before: a selftest_probe error read "the self-test did not run" (VOID); an mc_want error in the 2.4.2 extension
    took A1's way (FIRST_READING.json). Two driver runs, each from the fake's start:
    k0_selftest_probe: one board B1 (no KiCad), read_workers 0, the hook selftest_probe:B1;
    k2_mc_want: void_extended's board (B1 VOID: new_2 shows B, more controls to 50, the 2.4.2 extension), read_workers
    2 with P 1000 and the stand-in machine, the hook mc_want:B1.
    Each: exit 3, STOP.json "unexpected error" naming Q2DRIVE_TEST_READ_ERROR (k 0 the ValueError, k > 0 a RuntimeError
    carrying the worker's message), none of READING.json, DECISION.json, VERDICT.md, FIRST_READING.json"""
    c = Case(work, "read_pool_job_error", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B1": {"4": {"value": "B"}}})
    ins = [c.stored("B1", "brd", "board B1\n")]
    seed = rp_seed(c)
    runs = (("k0_selftest_probe", 0, "selftest_probe:B1"), ("k2_mc_want", 2, "mc_want:B1"))
    plans = {}
    for lab, k, hook in runs:
        p = plan_for(c, [segment("sn", False, ins)], ["B1"])
        p["driver"]["read_workers"] = k
        if k:
            p["driver"]["read_board_peak_bytes"] = RP_P
            p["driver"]["fixture_machine"] = dict(RP_MACHINE)
        plans[lab] = p
    pps = rp_commit_more(c, git, plans, runs[0][0])
    got = {}
    for i, (lab, k, hook) in enumerate(runs):
        if i:
            rp_fresh_state(c, seed, runs[i - 1][0])
        c.out = os.path.join(c.dir, "out_%s" % lab)
        rc, secs = run_driver(c, pps[lab], git=git, log_name="driver_%s.out" % lab,
                              env_add={"Q2DRIVE_TEST_READ_ERROR": hook})
        got[lab] = {"exit": rc, "s": secs}
        m = []
        check(c, exp["runs"][lab], rc, m)
        rp_no_verdict(c.out, m, "no verdict")
        if os.path.isfile(os.path.join(c.out, "GATE.json")):
            rp_gate(c.out, k, m, "GATE.json", peak=RP_P if k else None,
                    mem=RP_MACHINE["mem_available_bytes"] if k else None, jobs=False, bids=("B1",))
        msgs.extend("%s: %s" % (lab, x) for x in m)
    return got


# ------------------------------------------------------------------------------------------------------------------
# PACK (the coordinator 11-18 01:1x): a run's new chunks in pack files, with an index mapping each sha256 to (pack,
# offset, length); every read verifies the sha256; lossless, no compared value changes

def store_count(store):
    """(files, bytes) under the store, packs included"""
    n = b = 0
    for r, _, fs in os.walk(store):
        for x in fs:
            n += 1
            b += os.path.getsize(os.path.join(r, x))
    return n, b


def c_pack_same(work, git, exp, msgs):
    """PACK: one plan run with driver.store_pack false (a fixture plan's: every chunk and chunk list a <sha256>.gz blob
    of its own, as before PACK) and with the key absent (the pack on, PACK's default for every plan) over the same kept
    runs: DECISION.json and each board's STATE.json byte for byte (plan_sha256_serial leaves out driver.store_pack as it
    leaves out driver.workers); every kept run's files the same (KEEP.json path, sha256, size, stored; the driver's
    records of the run, RUN.json and the like, by name); every run's CANON.json the same but for stored_new_bytes and store (the forms' sha256 and
    size, kind, digest and chunk lists); each run's forms restored by q2restore.py from either store byte for byte the
    same; GATE.json store.pack false / true; with the pack on packs only (G24) and fewer files in the store.
    driver.workers 2 and the fixture's post sleep, so post jobs of two runs write their packs at once (G24: no sha256 in
    two packs). Three boards, no KiCad: B1 PASS, B2 FAIL, B3 more controls"""
    c = Case(work, "pack_same", {"suffix": ""}, {"suffix": "", "note": "new"},
             schedule={"sn/B2": {"new_1": {"value": "B"}, "new_2": {"value": "B"}, "new_3": {"value": "B"}},
                       "sn/B3": {"old_2": {"value": "X"}}})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2", "B3")]
    seed = {n_: open(os.path.join(c.state, n_), "rb").read() for n_ in ("schedule.json", "quiet.json")
            if os.path.isfile(os.path.join(c.state, n_))}
    plans = {}
    for k in ("off", "on"):
        p = plan_for(c, [segment("sn", False, ins)], ["B1", "B2", "B3"])
        p["driver"]["workers"] = 2
        p["driver"]["fixture_post_sleep_s"] = 0.5
        if k == "off":
            p["driver"]["store_pack"] = False
        plans[k] = p
    pps = {"off": commit_plan(c, plans["off"], git)}
    plans["on"]["driver"]["judge_code"] = plans["off"]["driver"]["judge_code"]
    pps["on"] = os.path.join(c.repo, "plan_pack_on.json")
    jdump(pps["on"], plans["on"])
    git_run(git, c.repo, "add", "--", "plan_pack_on.json")
    git_run(git, c.repo, "commit", "-q", "-m", "fixture plan, the pack on")
    outs, got = {}, {}
    for k in ("off", "on"):
        if k == "on":
            os.rename(c.state, os.path.join(c.dir, "state_off"))
            os.makedirs(c.state)
            for n_, b_ in seed.items():
                with open(os.path.join(c.state, n_), "wb") as f:
                    f.write(b_)
        c.out = outs[k] = os.path.join(c.dir, "out_%s" % k)
        rc, secs = run_driver(c, pps[k], git=git, log_name="driver_%s.out" % k)
        m = []
        check(c, exp["runs"][k], rc, m)
        msgs.extend("pack %s: %s" % (k, x) for x in m)
        got[k] = {"exit": rc, "s": secs, "store": store_count(os.path.join(outs[k], "store"))}
        g = (jload(os.path.join(outs[k], "GATE.json")) or {}).get("store") or {}
        if g.get("pack") is not (k == "on"):
            msgs.append("pack %s: GATE.json store %s, want pack %s" % (k, g, k == "on"))
        got[k]["packs"] = len([n_ for n_ in os.listdir(os.path.join(outs[k], "store", PACKS)) if n_.endswith(".pack")]) \
            if os.path.isdir(os.path.join(outs[k], "store", PACKS)) else 0
    for name in ["DECISION.json"] + ["runs/sn/%s/STATE.json" % b for b in ("B1", "B2", "B3")]:
        fs = {k: os.path.join(outs[k], *name.split("/")) for k in ("off", "on")}
        if not all(os.path.isfile(x) for x in fs.values()):
            msgs.append("%s: written with the pack off %s, on %s" % (name, os.path.isfile(fs["off"]),
                                                                       os.path.isfile(fs["on"])))
            continue
        b0, b1 = (open(fs[k], "rb").read() for k in ("off", "on"))
        got.setdefault("same_bytes", {})[name] = b0 == b1
        if b0 != b1:
            msgs.append("%s differs between the pack off and on: first at %s" % (name, first_diff(
                json.loads(b0.decode("utf-8")), json.loads(b1.decode("utf-8")))))
    ro = {k: all_runs(outs[k]) for k in ("off", "on")}
    if sorted(ro["off"]) != sorted(ro["on"]) or not ro["off"]:
        msgs.append("kept runs: pack off %s, on %s" % (sorted(ro["off"])[:4], sorted(ro["on"])[:4]))
    tmp = os.path.join(c.dir, "restored")
    n_forms = 0
    for key in sorted(set(ro["off"]) & set(ro["on"])):
        # the run's own files byte for byte; the driver's records of the run (its times, pids, the output path) by
        # name only
        own = ("RUN.json", "RUNARGS.json", "kicad_calls.jsonl", "proc.out", "proc.err", "trace.json")
        kf = {k: [(f.get("path"),) if f.get("path") in own else
                  (f.get("path"), f.get("sha256"), f.get("size"), f.get("stored")) for f in
                  (jload(os.path.join(ro[k][key], "KEEP.json")) or {}).get("files") or []] for k in ("off", "on")}
        if kf["off"] != kf["on"] or not kf["off"]:
            msgs.append("%s: the kept files differ between the pack off and on (KEEP.json): %s" % (key, first_diff(
                kf["off"], kf["on"])))
        cp = {k: os.path.join(ro[k][key], "CANON.json") for k in ("off", "on")}
        if not all(os.path.isfile(x) for x in cp.values()):
            continue
        cc = {k: {x: v for x, v in (jload(cp[k]) or {}).items() if x not in ("stored_new_bytes", "store")}
              for k in ("off", "on")}
        if cc["off"] != cc["on"] or not cc["off"].get("files"):
            msgs.append("%s: CANON.json differs between the pack off and on: %s" % (key, first_diff(cc["off"], cc["on"])))
        dirs = {}
        for k in ("off", "on"):
            dirs[k] = os.path.join(tmp, k, *key.split("/"))
            rc_, txt = restore_tool(c, ["restore", "--canon", cp[k], "--store", os.path.join(outs[k], "store"),
                                        "--to", dirs[k]])
            if rc_ != 0:
                msgs.append("%s: restore with the pack %s: exit %s: %s" % (key, k, rc_, txt))
        tf = {k: tree_files(dirs[k]) if os.path.isdir(dirs[k]) else {} for k in ("off", "on")}
        n_forms += len(tf["on"])
        if tf["off"] != tf["on"] or not tf["off"]:
            msgs.append("%s: the forms restored differ between the pack off and on: %s" % (key, sorted(
                x for x in set(tf["off"]) | set(tf["on"]) if tf["off"].get(x) != tf["on"].get(x))[:4]))
    got["forms_restored"] = n_forms
    if got["on"]["packs"] < 1 or got["off"]["packs"] != 0:
        msgs.append("packs: %d with the pack off, %d on; want none off and at least one on" % (
            got["off"]["packs"], got["on"]["packs"]))
    if not got["on"]["store"][0] < got["off"]["store"][0]:
        msgs.append("store files: %d with the pack on, %d off; want fewer with it on" % (
            got["on"]["store"][0], got["off"]["store"][0]))
    return got


def c_pack_corrupt(work, git, exp, msgs):
    """PACK: a read that meets a corrupted pack fails loudly. After one small run with the pack on, on copies of its
    output folder: (0) untouched: q2restore.py restore of a run and check exit 0; (1) one byte of one chunk's member
    changed in its pack: restore exits 1 naming the chunk ('holds other bytes') and writes nothing for that form; check
    exits 1 naming the chunk and naming the pack, whose bytes are no longer its name; (2) two rows of the index swapped
    (each points at the other's member, the pack untouched): restore and check exit 1 naming a chunk that holds other
    bytes; (3) the pack cut short by one byte: check exits 1 ('shorter'), restore too when the run names its last
    member; (4) the index (index.sqlite) gone: restore exits 1, the chunk not in the store; check exits 1 naming the
    pack in no index; (5) the index's first bytes overwritten, so it is no database: exit 1 or 2 naming index.sqlite;
    (6) one chunk's row deleted: restore exits 1, that chunk not in the store; check exits 1 naming the pack, whose
    members no longer follow one another in the index"""
    c = Case(work, "pack_corrupt", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    rc, _ = run_driver(c, commit_plan(c, p, git), git=git)
    got = {"driver_exit": rc}
    run = os.path.join("runs", "sn", "B1", "runs", "old_1")
    C = jload(os.path.join(c.out, run, "CANON.json")) or {}
    store = os.path.join(c.out, "store")
    at_all = pack_index(store)[0]
    pick = None
    for f, e in sorted((C.get("files") or {}).items()) + [("@run", C.get("run_units") or {})]:
        hs = [h for h in (chunk_list(store, e) or []) if h in at_all and not os.path.isfile(os.path.join(store, h + GZ))]
        two = [h for h in sorted(set(hs)) if at_all[h][0] == at_all[hs[0]][0]] if hs else []
        if len(two) >= 2:
            pick = (f, two[0], two[1])
            break
    if pick is None:
        msgs.append("no form of %s with two different chunks in one pack (packs %d)" % (
            run, len(set(a[0] for a in at_all.values()))))
        return got
    f, h1, h2 = pick
    pid = os.path.basename(at_all[h1][0])[:-len(".pack")]
    got["form"], got["pack"] = f, pid
    canon_rel = os.path.join(run, "CANON.json")
    names = set()
    for _, e in sorted((C.get("files") or {}).items()) + [("@run", C.get("run_units") or {})]:
        names.add((e.get("chunk_list") or {}).get("sha256"))
        names.update(chunk_list(store, e) or [])
    last = max((a[1], h) for h, a in at_all.items() if a[0] == at_all[h1][0])[1]
    nv = [0]

    def variant(name, change):
        nv[0] += 1
        o = os.path.join(c.dir, "o%d" % nv[0])
        copy_writable(c.out, o)
        change(os.path.join(o, "store", PACKS))
        to = os.path.join(c.dir, "r%d" % nv[0])
        r1 = subprocess.run([PY, "-I", os.path.join(c.q2, "q2restore.py"), "restore", "--canon",
                             os.path.join(o, canon_rel), "--store", os.path.join(o, "store"), "--to", to],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
        r2 = subprocess.run([PY, "-I", os.path.join(c.q2, "q2restore.py"), "check", "--out", o],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
        # the whole output is read for the names; the record keeps its tail
        res = {"restore": [r1.returncode, (r1.stdout + r1.stderr).strip()],
               "check": [r2.returncode, (r2.stdout + r2.stderr).strip()],
               "form_written": os.path.isfile(os.path.join(to, *(f + ".canon").split("/")))}
        got[name] = {"restore": [r1.returncode, res["restore"][1][-900:]], "check": [r2.returncode,
                                                                                     res["check"][1][-900:]],
                     "form_written": res["form_written"]}
        return res
    r = variant("untouched", lambda pd: None)
    if r["restore"][0] != 0 or r["check"][0] != 0 or not r["form_written"]:
        msgs.append("untouched: want restore and check exit 0, have %s" % r)

    def flip(pd):
        ln = at_all[h1][2]
        flip_byte(os.path.join(pd, pid + ".pack"), at_all[h1][1] + ln // 2)
    r = variant("member_byte", flip)
    if r["restore"][0] != 1 or h1 not in r["restore"][1] or "holds other bytes" not in r["restore"][1] \
            or r["form_written"]:
        msgs.append("member_byte: want restore exit 1 naming chunk %s ('holds other bytes'), nothing written for %s; have "
                    "%s" % (h1, f, r))
    if r["check"][0] != 1 or h1 not in r["check"][1] or pid not in r["check"][1]:
        msgs.append("member_byte: want check exit 1 naming chunk %s and the pack %s, have %s" % (h1, pid, r["check"]))

    def db_write(pd, sqls):
        import sqlite3
        con = sqlite3.connect(os.path.join(pd, PACK_DB))
        try:
            for q, a in sqls:
                con.execute(q, a)
            con.commit()
        finally:
            con.close()

    def swap(pd):
        rows = {h: pack_sql(os.path.dirname(pd), "SELECT off, len, size FROM blobs WHERE sha = ?",
                            (bytes.fromhex(h),))[0] for h in (h1, h2)}
        db_write(pd, [("UPDATE blobs SET off = ?, len = ?, size = ? WHERE sha = ?", rows[h2] + (bytes.fromhex(h1),)),
                      ("UPDATE blobs SET off = ?, len = ?, size = ? WHERE sha = ?", rows[h1] + (bytes.fromhex(h2),))])
    r = variant("idx_swapped", swap)
    if r["restore"][0] != 1 or "holds other bytes" not in r["restore"][1] or not (
            h1 in r["restore"][1] or h2 in r["restore"][1]) or r["form_written"]:
        msgs.append("idx_swapped: want restore exit 1 naming chunk %s or %s ('holds other bytes'), have %s" % (h1, h2, r))
    if r["check"][0] != 1 or "holds other bytes" not in r["check"][1]:
        msgs.append("idx_swapped: want check exit 1 naming a chunk that holds other bytes, have %s" % r["check"])

    def cut(pd):
        pp = os.path.join(pd, pid + ".pack")
        with open(pp, "rb") as fh:
            b_ = fh.read()
        with open(pp, "wb") as fh:
            fh.write(b_[:-1])
    r = variant("pack_short", cut)
    got["pack_short"]["last_member_named"] = last in names
    if last in names and (r["restore"][0] != 1 or "shorter" not in r["restore"][1]):
        msgs.append("pack_short: the run names the pack's last member %s; want restore exit 1 ('shorter'), have %s" % (
            last, r["restore"]))
    if r["check"][0] != 1 or "shorter" not in r["check"][1]:
        msgs.append("pack_short: want check exit 1 naming the pack shorter than its index, have %s" % r["check"])

    def gone(pd):
        os.remove(os.path.join(pd, PACK_DB))
    r = variant("idx_gone", gone)
    if r["restore"][0] != 1 or "not in the store" not in r["restore"][1] or r["form_written"]:
        msgs.append("idx_gone: want restore exit 1, the chunk not in the store, have %s" % r)
    if r["check"][0] != 1 or pid not in r["check"][1]:
        msgs.append("idx_gone: want check exit 1 naming the pack in no index, have %s" % r["check"])

    def garble(pd):
        ip = os.path.join(pd, PACK_DB)
        with open(ip, "rb") as fh:
            b_ = fh.read()
        with open(ip, "wb") as fh:
            fh.write(b"#" * 16 + b_[16:])
    r = variant("idx_garbled", garble)
    if r["restore"][0] not in (1, 2) or PACK_DB not in r["restore"][1] or r["form_written"]:
        msgs.append("idx_garbled: want restore exit 1 or 2 naming the index %s, have %s" % (PACK_DB, r))
    if r["check"][0] not in (1, 2) or PACK_DB not in r["check"][1]:
        msgs.append("idx_garbled: want check exit 1 or 2 naming the index %s, have %s" % (PACK_DB, r["check"]))

    def row_gone(pd):
        db_write(pd, [("DELETE FROM blobs WHERE sha = ?", (bytes.fromhex(h1),))])
    r = variant("row_gone", row_gone)
    if r["restore"][0] != 1 or h1 not in r["restore"][1] or "not in the store" not in r["restore"][1] \
            or r["form_written"]:
        msgs.append("row_gone: want restore exit 1, chunk %s not in the store, have %s" % (h1, r))
    if r["check"][0] != 1 or pid not in r["check"][1]:
        msgs.append("row_gone: want check exit 1 naming the pack %s, have %s" % (pid, r["check"]))
    return got


def c_plan_read_workers_cores(work, git):
    """Part 10 (the coordinator 21:3x): the reading's k worker processes count with the runs and the post workers: N x
    busy cores per run + W + k <= the cores less 2. N 1 (1 busy core), W 1, k 2 on 4 cores (4 > 2) is refused before
    any run"""
    c = Case(work, "plan_read_workers_cores", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = plan_for(c, [segment("sn", False, [c.stored("B1", "brd", "board B1\n")])], ["B1"])
    p["driver"]["read_workers"] = 2
    # R151 (Q 11-19 05:3x): read_workers > 0 names P; the memory for its k rule, so the cores refuse
    p["driver"]["read_board_peak_bytes"] = 1000
    p["driver"]["fixture_machine"] = {"cores": 4, "mem_available_bytes": 10 ** 12}
    return c, run_driver(c, commit_plan(c, p, git), git=git)


def c_real_read_workers_pc(work, git):
    """Part 10: on the PC the user's rule allows two heavy Python processes (the driver and one more): a real plan with
    driver.workers 1 and driver.read_workers 1 is refused before any run"""
    c = Case(work, "real_read_workers_pc", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = real_plan(c)
    p["driver"]["workers"] = 1
    p["driver"]["read_workers"] = 1
    p["driver"]["read_board_peak_bytes"] = 10 ** 9      # R151: read_workers > 0 names P (not the refusal here)
    return c, run_driver(c, commit_plan(c, p, git, standin=True), git=git, fixture=False)


CASES.update({f.__name__[2:]: f for f in (c_plan_read_workers_cores, c_real_read_workers_pc)})


# ------------------------------------------------------------------------------------------------------------------
# Part 10, the rulings of RULES_GAPS 11-17 21:46 as the coordinator narrowed them (22:0x): the routing segment, N = 1 in
# a test, a segment the self-test does not run. Written before the code; each fails on the code before it

ROUTING_SKIP = {"why": "driver fixture: the routing segment's processes read no changed file",
                "source_lines": ["router/py/fakeseg.py:59-207"]}
SIGNOFF_SKIP = {"why": "driver fixture: the sign-off segment's processes read no changed file",
                "source_lines": ["router/py/fakeseg.py:129-190"]}


def c_real_routing_missing(work, git):
    """MERGED 2.0.2 (:208, :210) with RULES_GAPS 11-17 21:46: a real plan without a routing segment (neither run nor
    skipped with source lines) is refused before any run"""
    c = Case(work, "real_routing_missing", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = real_plan(c)
    p["segments"] = [s for s in p["segments"] if s.get("cut") != "routing"]
    return c, run_driver(c, commit_plan(c, p, git, standin=True), git=git, fixture=False)


def c_real_routing_skip_lines(work, git):
    """a skipped routing segment whose proof names no source line (file:line): refused before any run"""
    c = Case(work, "real_routing_skip_lines", {"suffix": ""}, {"suffix": "", "note": "new"})
    p = real_plan(c)
    next(s for s in p["segments"] if s.get("cut") == "routing")["skip"] = {
        "why": "the routing code did not change", "source_lines": ["see pipeline.py"]}
    return c, run_driver(c, commit_plan(c, p, git, standin=True), git=git, fixture=False)


def c_selftest_segment_absent(work, git):
    """21:46 (prime): a segment the self-test does not run (pr) has no self-test N to match and runs at N = 1 (the
    self-test's GATE.json names sg only); n 2, pr untimed: accepted, GATE.json parallel.by_segment {sg: 1, pr: 1}. One
    start per board and segment"""
    c = Case(work, "selftest_segment_absent", {"suffix": ""}, {"suffix": "", "note": "new"})
    ins = [c.stored(b, "brd", "board %s\n" % b) for b in ("B1", "B2")]
    sg = segment("sg", True, ins)
    sg["time_limited"] = True
    pr = segment("pr", False, ins)
    pr["time_limited"] = False
    p = plan_for(c, [sg, pr], ["B1", "B2"])
    p["driver"]["parallel"]["n"] = 2
    p["driver"]["parallel"].update(with_busy(c, {"n": 2, "busy_max": 1}))
    gp = os.path.join(c.dir, "SELFTEST_GATE.json")
    # W1 (RULES_GAPS 11-18 00:10 (2)): the self-test's W and k, the plan's own (driver.workers 1, read_workers 0)
    jdump(gp, {"parallel": {"by_segment": {"sg": 1}}, "workers": dict(ST_WORKERS),
               "how": "driver fixture: a stand-in for the self-test's GATE.json"})
    p["driver"]["parallel"]["selftest"] = {"path": gp, "sha256": sha_f(gp)}
    p["driver"]["fixture_max_starts"] = 1
    return c, run_driver(c, commit_plan(c, p, git), git=git)


CASES.update({f.__name__[2:]: f for f in (c_real_routing_missing, c_real_routing_skip_lines, c_selftest_segment_absent)})


def c_test_n1(work, git, exp, msgs):
    """21:46 with the coordinator 22:0x: a plan that is not a fixture runs at N = 1 in every segment. parallel_gate
    called with PLATFORM box, box/quiet.py's start-time walk taken as there (BOX_QUIET_START_TIME), 64 cores: N 2 is
    refused for a test, naming N = 1; the same plan as a fixture, with post_off_inline ON (off the PC N > 1 needs a
    switch ON, RULES_GAPS 11-18 09:23), is accepted"""
    sys.path.insert(0, HERE)
    import types
    import q2drive
    d = os.path.join(work, "test_n1")
    os.makedirs(d)
    bp = os.path.join(d, "BUSY.json")
    jdump(bp, {"format": "q2-busy/1", "platform": "box", "window_s": 5,
               "runs": {"sg/B1/old_1": {"peak_cores": 1.5, "peak_ceil": 2, "windows": 3}}, "max_ceil": 2})
    got = {}
    saved = (q2drive.PLATFORM, getattr(q2drive, "BOX_QUIET_START_TIME", None), q2drive.machine_now)
    try:
        q2drive.PLATFORM = "box"
        q2drive.BOX_QUIET_START_TIME = True
        q2drive.machine_now = lambda T: {"cores": 64, "mem_available_bytes": 10 ** 12, "how": "fixture"}
        for kind in ("test", "fixture"):
            pa = {"n": 2, "peak_run_bytes": 10 ** 8, "peak_from": "fixture", "busy_cores_per_run": 2,
                  "busy_from": {"path": bp, "sha256": sha_f(bp)}, "selftest": "this"}
            plan = {"driver": {"parallel": pa}, "segments": [{"name": "sg", "time_limited": False}]}
            if kind == "fixture":
                plan["fixture"] = "test_n1"
                # off the PC N > 1 also needs a switch ON (RULES_GAPS 11-18 09:23; sw_gate box_off / box_on)
                plan["driver"]["switches"] = {"post_off_inline": q2drive.SWITCH_RULING}
            T = types.SimpleNamespace(plan=plan, workers={"n": 1}, fixture_run=kind == "fixture", out=d)
            try:
                rec = q2drive.parallel_gate(T)
                got[kind] = {"ok": rec.get("ok"), "n_most": rec.get("n_most")}
            except q2drive.Stop as e:
                got[kind] = {"stop": str(e)}
    finally:
        q2drive.PLATFORM, q2drive.BOX_QUIET_START_TIME, q2drive.machine_now = saved
    if "N = 1" not in (got.get("test") or {}).get("stop", ""):
        msgs.append("a test at N 2: want a stop naming N = 1, have %s" % got.get("test"))
    if (got.get("fixture") or {}).get("ok") is not True:
        msgs.append("a fixture at N 2 with a switch ON: want it accepted, have %s" % got.get("fixture"))
    return got


def c_quiet_job_left(work, git, exp, msgs):
    """C7 (the Part 7 check W20): quiet_gate reads the pids of the runs in flight, then runs the check; a pid that left
    its job meanwhile may have been reused by a foreign process, passed as ours. The check passes, but a job pid is gone
    after it: that pass is not taken, the check runs again (2 checks, the first marked)"""
    sys.path.insert(0, HERE)
    import threading
    import types
    import q2drive
    d = os.path.join(work, "quiet_job_left")
    os.makedirs(d)
    calls = []

    def fake_job_pids(job):
        calls.append(1)
        return [77777] if len(calls) == 1 else []
    saved = q2drive._job_pids
    try:
        q2drive._job_pids = fake_job_pids
        T = types.SimpleNamespace(
            plan={"driver": {"quiet_check": {"argv": [PY, "-I", "-c", "import sys; sys.exit(0)"], "max_wait_s": 20,
                                             "every_s": 0.1}}},
            jobs={1: object()}, own_pids=[os.getpid()], out=d, lk=threading.Lock(), flock=threading.Lock())
        try:
            done = q2drive.quiet_gate(T)
        except q2drive.Stop as e:
            done = {"stop": str(e)}
    finally:
        q2drive._job_pids = saved
    if not isinstance(done, list) or len(done) < 2 or "left" not in json.dumps(done[0]):
        msgs.append("want the first pass not taken (a job pid left during the check) and a second check, have %s" % (
            done,))
    return {"checks": len(done) if isinstance(done, list) else done}


def c_quiet_created_null(work, git, exp, msgs):
    """A3 (MERGED:236, rule 6; RULES_GAPS 11-17 16:49 and 20:46): q2quiet.ps1 on a replayed machine: pid 3333's
    parent is the driver's pid but its creation time cannot be read (no CreationDate): the own-tree link is broken and
    it counts as foreign. It used 1.5 cores: the check FAILs (exit 1, max_single=1.5)"""
    d = os.path.join(work, "quiet_created_null")
    os.makedirs(d)
    T0, T1, F = 10 ** 9, 10 ** 9 + 5 * 10 ** 7, 10 ** 7

    def row(name, pid, start, cpu, ts):
        return {"Name": name, "IDProcess": pid, "ElapsedTime": start, "PercentProcessorTime": cpu,
                "Timestamp_Sys100NS": ts, "Timestamp_Object": ts, "Frequency_Object": F}
    first = [row("Idle", 0, 0, 0, T0), row("System", 4, 0, 0, T0), row("python", 3333, 100, 0, T0),
             row("_Total", 0, 0, 0, T0)]
    second = [row("Idle", 0, 0, 2 * 10 ** 8, T1), row("System", 4, 0, 25 * 10 ** 5, T1),
              row("python", 3333, 100, 75 * 10 ** 6, T1), row("_Total", 0, 0, 0, T1)]
    rp = os.path.join(d, "replay.json")
    jdump(rp, {"free_gb": 20, "head_gb": 20, "first": first, "second": second,
               "procs": [{"ProcessId": 4, "ParentProcessId": 0},
                         {"ProcessId": 1, "ParentProcessId": 900, "CreationDate": "2026-11-17T10:00:00Z"},
                         {"ProcessId": 3333, "ParentProcessId": 1, "CreationDate": None}]})
    log = os.path.join(d, "FOREIGN.log")
    p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "q2quiet.ps1"),
                        "-Exclude", "1", "-Log", log, "-Replay", rp], capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    if p.returncode != exp["exit"]:
        msgs.append("exit: want %s, have %s: %s" % (exp["exit"], p.returncode, out.strip()[-600:]))
    for s in exp["out_has"]:
        if s not in out:
            msgs.append("output: want %r in %r" % (s, out.strip()[-600:]))
    return {"exit": p.returncode, "out": out.strip()[-600:]}


def c_parallel_off_pc(work, git, exp, msgs):
    """B2 (RULES_GAPS 11-17 20:46 and 16:49): off the PC N > 1 is refused until box/quiet.py's own-tree walk tells
    reused pids apart by start time (the driver's own kill_run / posix_left do, Part 10). parallel_gate called with
    PLATFORM box: N 2 with a box busy measurement on 64 cores is refused, naming the start times; N 1 is not"""
    sys.path.insert(0, HERE)
    import types
    import q2drive
    d = os.path.join(work, "parallel_off_pc")
    os.makedirs(d)
    bp = os.path.join(d, "BUSY.json")
    jdump(bp, {"format": "q2-busy/1", "platform": "box", "window_s": 5,
               "runs": {"sg/B1/old_1": {"peak_cores": 1.5, "peak_ceil": 2, "windows": 3}}, "max_ceil": 2})
    got = {}
    old = q2drive.PLATFORM
    try:
        q2drive.PLATFORM = "box"
        for n in (2, 1):
            pa = {"n": n, "peak_run_bytes": 10 ** 8, "peak_from": "fixture"}
            if n > 1:
                pa.update(busy_cores_per_run=2, busy_from={"path": bp, "sha256": sha_f(bp)})
            T = types.SimpleNamespace(plan={"fixture": "parallel_off_pc", "driver": {
                "parallel": pa, "fixture_machine": {"cores": 64, "mem_available_bytes": 10 ** 12}}},
                workers={"n": 1}, fixture_run=True, out=d)
            try:
                rec = q2drive.parallel_gate(T)
                got[n] = {"ok": rec.get("ok")}
            except q2drive.Stop as e:
                got[n] = {"stop": str(e)}
    finally:
        q2drive.PLATFORM = old
    if "start time" not in (got.get(2) or {}).get("stop", ""):
        msgs.append("N 2 off the PC: want a stop naming the start times, have %s" % got.get(2))
    if (got.get(1) or {}).get("ok") is not True:
        msgs.append("N 1 off the PC: want it accepted, have %s" % got.get(1))
    return got


# ------------------------------------------------------------------------------------------------------------------
# The integration check (C:\Users\notin\pcb-route-data\runs\intcheck_1118\INTEGRATION_CHECK.md S1; RULES_GAPS 11-18
# 04:34; the coordinator 04:3x). Written before the code; fails on b7a59f7

S1_STANDIN = (
    "import json, os, sys\n"
    "a = sys.argv[1:]\n"
    "out = None\n"
    "for i, x in enumerate(a):\n"
    "    if x in ('-o', '--output') and i + 1 < len(a):\n"
    "        out = a[i + 1]\n"
    "if out:\n"
    "    with open(out, 'w') as f:\n"
    "        json.dump({'violations': []}, f)\n"
    "with open(os.environ['S1_RAN'], 'a') as f:\n"
    "    f.write(json.dumps({'argv': a, 'mark': os.environ.get('PCBR_KICAD_STEP_CHILD')}) + '\\n')\n"
    "sys.exit(int(os.environ.get('S1_RC', '0')))\n")


def s1_program(path, src):
    """a stand-in program file at path, run by this harness's Python: on POSIX a script with its #! line; on Windows
    pip's own launcher (q2rec.launcher_stub, as the recorder's own files are made) with the script as its __main__.py"""
    import io
    import zipfile
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.name == "nt":
        import q2rec
        _p, stub, _sha = q2rec.launcher_stub()
        z = io.BytesIO()
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr(zipfile.ZipInfo("__main__.py", date_time=(1980, 1, 1, 0, 0, 0)), src)
        body = stub + ('#!"%s" -I\r\n' % PY).encode("utf-8") + z.getvalue()
    else:
        body = ("#!%s -I\n" % PY).encode("utf-8") + src.encode("utf-8")
    with open(path, "wb") as f:
        f.write(body)
    if os.name != "nt":
        os.chmod(path, 0o755)


def c_rec_guard(work, git, exp, msgs):
    """S1 (the integration check, 甲; RULES_GAPS 11-18 04:34): on the box the judging commit's box/install.sh puts
    harness/kicad_guard.py into the venv's site-packages as a .pth, so every process of that Python, -I or not, has the
    guard's audit hook. The recorder runs under that Python. kicad_step.run starts it inside allow() and marks it
    (PCBR_KICAD_STEP_CHILD); the recorder's own Popen of the real program must then not be refused. Here: a throwaway
    venv in the work dir with the judge's kicad_guard.py installed into its site-packages (`kicad_guard.py install`),
    the recorder installed with that venv's Python, and stand-in real programs: kicad-cli (a program named kicad-cli)
    and KiCad's Python (a program the environment names as KiCad's: PCB_KICAD_ROOT\\bin\\python.exe on Windows,
    PCB_KICAD_PY on POSIX, so the guard reads it as KiCad's Python).
      cli_mark    kicad-cli with the mark: the stand-in runs (with the mark in its environment), the recorder writes a
                  start and an end line and hands its rc (5) back, the report readable
      cli_nomark  kicad-cli without the mark: refused in the recorder with the named error (KicadLaunchOutsideStep), the
                  stand-in never runs, no end line: the guard still bites
      py_mark     KiCad's Python with the mark: as cli_mark (rc 3)"""
    sys.path.insert(0, HERE)
    import contextlib
    import q2rec
    d = os.path.join(work, "rec_guard")
    os.makedirs(d)
    # the guard's venv: its own site-packages, read under -I as the box venv's is
    gv = os.path.join(d, "gv")
    p = subprocess.run([PY, "-I", "-m", "venv", "--without-pip", gv], capture_output=True, text=True)
    if p.returncode != 0:
        msgs.append("venv: %s" % (p.stdout + p.stderr)[-600:])
        return None
    gpy = os.path.join(gv, "Scripts", "python.exe") if os.name == "nt" else os.path.join(gv, "bin", "python")
    guard = os.path.join(JUDGE, "harness", "kicad_guard.py")
    p = subprocess.run([gpy, "-I", guard, "install"], capture_output=True, text=True)
    if p.returncode != 0:
        msgs.append("kicad_guard install: %s" % (p.stdout + p.stderr)[-600:])
        return None
    p = subprocess.run([gpy, "-I", "-c", "import sys; print(type(getattr(sys, 'pcb_kicad_guard', None)).__name__)"],
                       capture_output=True, text=True)
    loaded = p.stdout.strip() == "_State"
    if not loaded:
        msgs.append("the guard is not loaded in the venv's Python under -I: %r" % (p.stdout + p.stderr)[-300:])
    # stand-in real programs; KiCad's Python where the environment names it
    ext = ".exe" if os.name == "nt" else ""
    cli_real = os.path.join(d, "kbin", "kicad-cli" + ext)
    kroot = os.path.join(d, "kroot")
    py_real = os.path.join(kroot, "bin", "python" + ext)
    s1_program(cli_real, S1_STANDIN)
    s1_program(py_real, S1_STANDIN)
    rec = os.path.join(d, "rec")
    q2rec.install(rec, {"kicad-cli": [cli_real], "python": [py_real]}, gpy)
    cli, pyx = os.path.join(rec, "bin", "kicad-cli" + ext), os.path.join(rec, "bin", "python" + ext)
    log, ran = os.path.join(d, "calls.jsonl"), os.path.join(d, "ran.jsonl")
    env = dict(os.environ)
    env.update({"PCBR_Q2_CALLS": log, "S1_RAN": ran})
    env["PATH"] = os.path.join(rec, "bin") + os.pathsep + env.get("PATH", "")        # as kicad_env.py:47 does
    env.pop("PCBR_KICAD_STEP_CHILD", None)
    if os.name == "nt":
        env["PCB_KICAD_ROOT"] = kroot
    else:
        env["PCB_KICAD_PY"] = py_real
    g = getattr(sys, "pcb_kicad_guard", None)     # this harness's own launches of the recorder, if its Python has one
    got = {"guard_loaded": loaded, "calls": {}}
    board = os.path.join(d, "board.kicad_pcb")
    with open(board, "w", newline="\n") as f:
        f.write("(kicad_pcb (version 20241229))\n")
    for name, prog, mark, rc in (("cli_mark", cli, "s1-call-1", 5), ("cli_nomark", cli, None, 5),
                                 ("py_mark", pyx, "s1-call-3", 3)):
        e = dict(env, S1_RC=str(rc))
        if mark:
            e["PCBR_KICAD_STEP_CHILD"] = mark
        out = os.path.join(d, "%s.json" % name)
        args = ["pcb", "drc", "-o", out, board] if prog == cli else ["script.py", name]
        n_log = len(jlines(log))
        n_ran = len(jlines(ran))
        with (g.allow() if g is not None else contextlib.nullcontext()):
            p = subprocess.run([prog] + args, env=e, capture_output=True, text=True, errors="replace")
        L = jlines(log)[n_log:]
        R = jlines(ran)[n_ran:]
        starts = [x for x in L if x.get("ev") == "start"]
        ends = [x for x in L if x.get("ev") == "end"]
        refused = "KicadLaunchOutsideStep" in (p.stderr or "")
        got["calls"][name] = {"rc": p.returncode, "starts": len(starts), "ends": len(ends), "ran": len(R),
                              "refused": refused, "mark_seen": [r.get("mark") for r in R],
                              "report": (ends[0].get("report") or {}).get("state") if ends else None}
        w = exp["calls"][name]
        for k, v in sorted(w.items()):
            if got["calls"][name].get(k) != v:
                msgs.append("%s: %s %r, want %r (stderr %r)" % (name, k, got["calls"][name].get(k), v,
                                                                 (p.stderr or "")[-300:]))
        if ends and starts and ends[0].get("id") != starts[0].get("id"):
            msgs.append("%s: start and end ids differ: %s %s" % (name, starts[0], ends[0]))
        if ends and R and R[0].get("argv") != args:
            msgs.append("%s: the stand-in got argv %s, want %s" % (name, R[0].get("argv"), args))
    return got


def jlines(p):
    try:
        with open(p, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


SPECIAL7 = {"parallel_same": c_parallel_same, "quiet_pid_reuse": c_quiet_pid_reuse,
            "restore_guards": c_restore_guards,
            "workers_same": c_workers_same, "kept_restore": c_kept_restore,      # Part 8 items 3 and 1
            "quiet_created_null": c_quiet_created_null, "parallel_off_pc": c_parallel_off_pc,     # Part 10 A3, B2
            "read_pool_same": c_read_pool_same,                                                   # Part 10 the pool
            # the per-board reading (READPOOL_DESIGN_0355; RULES_GAPS 11-19 03:2x; J's fixtures, coordinator 04:0x)
            "read_pool_kill_once": c_read_pool_kill_once, "read_pool_kill_thrice": c_read_pool_kill_thrice,
            "read_pool_k_check": c_read_pool_k_check, "read_pool_u1": c_read_pool_u1,
            "read_pool_job_error": c_read_pool_job_error,                                         # 06:4x
            "test_n1": c_test_n1, "quiet_job_left": c_quiet_job_left,                             # Part 10 21:46, C7
            "plan_rewritten_set": c_plan_rewritten_set,                                           # RS (11-18 01:15)
            "pack_same": c_pack_same, "pack_corrupt": c_pack_corrupt,                             # PACK (01:1x)
            "rec_guard": c_rec_guard,                                                             # S1 (04:34)
            "seg_api_link": c_seg_api_link, "seg_api_cache": c_seg_api_cache,                     # S2 (07:4x)
            "plan_selftest_b": c_plan_selftest_b, "seg_route_ref": c_seg_route_ref}               # R132, R133 (13:3x)


def on_box(EXP, name):
    """Line 53 (the coordinator 11-18 0x:xx; A3's pre-flight runs this suite on both platforms): off Windows a case's
    "box" entry gives its Linux wants. With "_replace" true they are the case's whole wants (its subject behaves
    otherwise on Linux, e.g. N > 1 refused off the PC); else they are laid over the PC's (e.g. a crash is SIGSEGV, -11,
    not 0xC0000005). On Windows the entry is not read"""
    e = EXP[name]
    if os.name == "nt" or not isinstance(e.get("box"), dict):
        return
    b = dict(e["box"])
    if b.pop("_replace", False):
        EXP[name] = dict(b, _why=e.get("_why"), _why_box=b.get("_why"))
    else:
        EXP[name] = dict(e, **{k: v for k, v in b.items() if k != "_why"})
        EXP[name]["_why_box"] = b.get("_why")
    EXP[name].pop("box", None)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--git", required=True)
    ap.add_argument("--judge", help="the folder holding the judge files (JUDGE_FILES); default the judge repo above")
    ap.add_argument("--case", action="append")
    a = ap.parse_args(argv[1:])
    global JUDGE
    JUDGE = os.path.abspath(a.judge or os.path.join(HERE, "..", "..", ".."))
    lack = [r for r in JUDGE_FILES if not os.path.isfile(os.path.join(JUDGE, *r.split("/")))]
    if lack:
        raise SystemExit("--judge %s lacks %s (the judge repo's files the driver runs; Part 6)" % (JUDGE, lack))
    work = os.path.abspath(a.work)
    if os.path.exists(work):
        raise SystemExit("exists: %s" % work)
    os.makedirs(work)
    EXP = jload(os.path.join(FXD, "EXPECTED_DRIVE.json"))
    names = [n for n in sorted(EXP) if not n.startswith("_")]
    res, nfail = {}, 0
    for name in names:
        if a.case and name not in a.case:
            continue
        msgs = []
        t0 = time.time()
        if EXP[name].get("pc_only") and os.name != "nt":
            why = EXP[name]["pc_only"]
            print("SKIP %s (PC only%s)" % (name, (": " + why) if isinstance(why, str) else ""), flush=True)
            continue
        on_box(EXP, name)
        try:
            if name == "box_gate":
                got = c_box_gate(work, a.git, EXP[name], msgs)
                rc = None
            elif name == "recorder":
                got = c_recorder(work, a.git, EXP[name], msgs)
                rc = None
            elif name == "quiet_pairing":
                got = c_quiet_pairing(work, a.git, EXP[name], msgs)
                rc = None
            elif name == "q2seg_units":
                got = c_q2seg_units(work, a.git, EXP[name], msgs)
                rc = None
            elif name == "box_kcfg_env":
                got = c_box_kcfg_env(work, a.git, EXP[name], msgs)
                rc = None
            elif name in SPECIAL7:
                got = SPECIAL7[name](work, a.git, EXP[name], msgs)       # Part 7
                rc = None
            else:
                case, (rc, secs) = CASES[name](work, a.git)
                check(case, EXP[name], rc, msgs)
                got = {"exit": rc}
        except Exception as e:  # noqa: BLE001  (a fault is a failed case, with its traceback)
            import traceback
            msgs += ["exception: %r" % e, traceback.format_exc()[-2500:]]
            got = None
        res[name] = {"ok": not msgs, "msgs": msgs, "got": got, "s": round(time.time() - t0, 1)}
        print("%s %s (%.1f s)" % ("PASS" if not msgs else "FAIL", name, time.time() - t0), flush=True)
        for m in msgs:
            print("   " + m, flush=True)
        nfail += bool(msgs)
    missing = sorted((set(CASES) | {"recorder", "quiet_pairing", "q2seg_units", "box_gate", "box_kcfg_env"}
                      | set(SPECIAL7)) - set(names))
    jf = {r: sha_f(os.path.join(JUDGE, *r.split("/"))) for r in JUDGE_FILES}
    with open(os.path.join(work, "RESULTS.json"), "w", encoding="utf-8") as f:
        json.dump({"cases": res, "cases_without_expected": missing, "judge": {"dir": JUDGE, "sha256": jf}}, f, indent=1)
    print("cases %d, failed %d%s" % (len(res), nfail, (", no expected for %s" % missing) if missing else ""), flush=True)
    return 0 if nfail == 0 and not missing else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
