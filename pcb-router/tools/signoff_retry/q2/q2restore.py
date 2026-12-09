"""q2restore.py (judge repo tools/signoff_retry/q2): the checker's tool for the Q2 driver's content store (final MERGED.md
2.0.5; SPEC.md R90, R91; Part 6, the coordinator 11-17 after the R85 recount).

  python -I q2restore.py restore --canon <run>/CANON.json --store <out>/store --to <dir> [--file <path>]
  python -I q2restore.py restore-run --run <kept run dir> --to <dir> [--store <store>]
  python -I q2restore.py check --out <driver output folder>
  python -I q2restore.py pull-list --out <driver output folder>

Part 8 item 1 (the coordinator 11-17 18:5x; SPEC R115): the store is compressed. Every blob is <store>/<sha256>.gz, the
gzip of the bytes whose sha256 names it; a kept run dir holds its manifests (KEEP.json, CANON.json) and its files are
in the store. restore-run writes every file a kept dir's KEEP.json lists, each gunzipped and checked against its sha256
and size, to <dir>/<path> (store: KEEP.json's store_dir unless --store is given); it prints one JSON line per file that
is not whole and, last, {files, whole, bad}; exit 0 when every file is whole, 1 otherwise, 2 when KEEP.json cannot be
read.

restore: each canonical form a run's CANON.json (format q2-canon/4) names, per compared file and for the run-level
units, is joined back from its chunks (store/<sha256>.gz, in the order of the form's chunk list; Part 8 item 2, R116:
the list is itself a blob, chunk_list {sha256, n}, the chunk sha256s each followed by a newline, its count checked
against n), each chunk checked against its
sha256, the whole against the manifest's sha256 and size, and written to <dir>/<path>.canon (the run-level units:
<dir>/@run.canon). check: the same for every run's CANON.json under the output folder, nothing written. Both print one
JSON line per form that is not whole and, last, a JSON summary {forms, whole, bad}. Exit 0 when every form is whole;
1 when a form is not (a chunk missing, a chunk's bytes not its sha256, the joined bytes not the manifest's sha256 or
size; nothing is written for it); 2 when a manifest cannot be read.

PACK (the coordinator 11-18 01:1x; SPEC R128): the chunks and chunk lists are members of packs,
<store>/packs/<id>.pack, found through <store>/packs/index.sqlite (opened read-only); a blob with no <sha256>.gz is
read from its pack, one whole gzip member whose bytes must have the index's sha256 and size. check also reads every
pack whole (check_packs) and its summary has packs {packs, whole}; a pack, a row or the index that is wrong is named
(exit 1).

pull-list: writes <out>/PULL.json, what "Pulled" means in 2.0.5: the driver's own records (PLAN, GATE, TREES, REC,
FROZEN, READING, VERDICT, LOG, SCHEDULE, STOP, PREFLIGHT, USER_KICAD_START, FOREIGN.log, QUIET_LAST, DECISION, BUSY
when there), every
manifest (each kept dir's KEEP.json, each run's
CANON.json, each board's STATE.json, each self-test copy's PLANTED.json), every chunk list blob a CANON.json names and
every chunk such a list names, and per
board and segment the blob of every file whose sha256 is not the same in all the board's kept runs (runs, spacers,
traced runs; a file missing from one of them counts as differing). Identical blobs stay in the store. Paths are
relative to the output folder, `/` separated. The driver writes it at its end (q2drive.py).

Standard library only.
"""
import argparse
import hashlib
import json
import os
import sys

FORMAT = "q2-canon/4"                   # Part 8 item 2: each form's chunk list a blob of its own (chunk_list)
RECORDS = ("PLAN.json", "GATE.json", "TREES.json", "REC.json", "FROZEN.json", "READING.json", "VERDICT.md", "LOG.txt",
           "SCHEDULE.jsonl", "STOP.json",
           # Part 6: the pre-flights (F-07), the user's KiCad folders at the start (F-06), rule 6's samples (F-08)
           "PREFLIGHT.json", "USER_KICAD_START.json", "FOREIGN.log", "QUIET_LAST.json",
           # Part 7 item 6: the decision file (R104)
           "DECISION.json",
           # Part 8 item 4: every run's busy cores (R118), what a later plan's driver.parallel names
           "BUSY.json")
MANIFESTS = ("KEEP.json", "CANON.json", "STATE.json", "PLANTED.json")


class Unreadable(Exception):
    pass


def jload(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise Unreadable("%s: %s" % (p, e))


def forms_of(C, path):
    """the manifest's forms: [(name, entry)]; the run-level units are '@run'"""
    if not isinstance(C, dict) or C.get("format") != FORMAT or not isinstance(C.get("files"), dict) \
            or not isinstance(C.get("run_units"), dict):
        raise Unreadable("%s: not a %s manifest (files, run_units)" % (path, FORMAT))
    return [(f, e) for f, e in sorted(C["files"].items())] + [("@run", C["run_units"])]


GZ = ".gz"
# PACK (the coordinator 11-18 01:1x): a run's new chunks and chunk lists are members of a pack, <store>/packs/<id>.pack
# (each one gzip member of its blob's bytes, <id> the sha256 of the pack's bytes), found through the store's index
# <store>/packs/index.sqlite (SQLite, meta format q2-pack/1; packs(no, id, bytes, n, job); blobs(sha, pack, off, len,
# size), sha the 32 bytes of the blob's sha256). The index is opened read-only
PACK_DIR = "packs"
PACK_DB = "index.sqlite"
PACK_FORMAT = "q2-pack/1"


def pack_db(store):
    """the store's pack index, opened read-only. -> (connection or None, why)"""
    p = os.path.join(store, PACK_DIR, PACK_DB)
    if not os.path.isfile(p):
        return None, "no pack index %s" % p
    import sqlite3
    from urllib.parse import quote
    a = os.path.abspath(p).replace(os.sep, "/")
    try:
        con = sqlite3.connect("file:///%s?mode=ro" % quote(a.lstrip("/"), safe="/:"), uri=True)
    except sqlite3.Error as e:
        return None, "the pack index %s cannot be read: %s" % (p, e)
    try:
        fmt = con.execute("SELECT v FROM meta WHERE k = 'format'").fetchone()
    except sqlite3.Error as e:
        con.close()
        return None, "the pack index %s cannot be read: %s" % (p, e)
    if fmt != (PACK_FORMAT,):
        con.close()
        return None, "the pack index %s is format %r, not %s" % (p, fmt, PACK_FORMAT)
    return con, None


_DB = {}


def pack_db_cached(store):
    """pack_db, kept open per store for the reads of one process (a store that has no readable index is looked at
    again on the next read)"""
    k = os.path.normcase(os.path.abspath(store))
    if k not in _DB:
        con, why = pack_db(store)
        if con is None:
            return None, why
        _DB[k] = con
    return _DB[k], None


def gz_member(z):
    """-> (the bytes of z, None) when z is one whole gzip member, else (None, why)"""
    import zlib
    d = zlib.decompressobj(31)
    try:
        b = d.decompress(z) + d.flush()
    except zlib.error as e:
        return None, "not gzip: %s" % e
    if not d.eof:
        return None, "not a whole gzip member"
    if d.unused_data:
        return None, "more than one gzip member"
    return b, None


def pack_find(store, h):
    """-> ((pack id, pack bytes, offset, length, size) or None, why)"""
    import sqlite3
    try:
        key = bytes.fromhex(h)
    except (TypeError, ValueError):
        key = b""
    if len(key) != 32:
        return None, "is not in the store (%r is not a sha256)" % h
    con, why = pack_db_cached(store)
    if con is None:
        return None, "is not in the store (%s%s; %s)" % (h, GZ, why)
    try:
        row = con.execute("SELECT p.id, p.bytes, b.off, b.len, b.size FROM blobs b JOIN packs p ON p.no = b.pack "
                          "WHERE b.sha = ?", (key,)).fetchone()
    except sqlite3.Error as e:
        return None, "the pack index %s cannot be read: %s" % (os.path.join(store, PACK_DIR, PACK_DB), e)
    if row is None:
        return None, "is not in the store (%s%s, nor in a pack)" % (h, GZ)
    return row, None


def pack_blob(store, h):
    """blob h from its pack: the member its index row names, one whole gzip member, gunzipped, its sha256 and size
    checked. -> (bytes or None, why)"""
    row, why = pack_find(store, h)
    if row is None:
        return None, why
    pid, _pb, off, ln, size = row
    pp = os.path.join(store, PACK_DIR, "%s.pack" % pid)
    try:
        with open(pp, "rb") as f:
            f.seek(off)
            z = f.read(ln)
    except OSError as e:
        return None, "its pack %s.pack cannot be read: %s" % (pid, e)
    if len(z) != ln:
        return None, "the pack %s.pack is shorter than its index says (%s at %d+%d)" % (pid, h, off, ln)
    data, bad = gz_member(z)
    if data is None:
        return None, "the pack %s.pack holds other bytes for %s at %d+%d (%s)" % (pid, h, off, ln, bad)
    if len(data) != size or hashlib.sha256(data).hexdigest() != h:
        return None, "the pack %s.pack holds other bytes for %s at %d+%d (sha256 %s, %d bytes)" % (
            pid, h, off, ln, hashlib.sha256(data).hexdigest(), len(data))
    return data, None


def blob(store, h):
    """Part 8 item 1 (R115): blob h is <store>/<h>.gz, the gzip of the bytes whose sha256 is h; PACK: when there is no
    <h>.gz, the member of a pack the store's index names for h. -> (bytes or None, why)"""
    import gzip
    import zlib
    p = os.path.join(store, h + GZ)
    try:
        with open(p, "rb") as f:
            z = f.read()
    except FileNotFoundError:
        return pack_blob(store, h)
    except OSError:
        return None, "is not in the store (%s%s)" % (h, GZ)
    try:
        data = gzip.decompress(z)
    except (EOFError, zlib.error, ValueError, OSError) as e:
        return None, "the blob %s%s holds other bytes (not gzip: %s)" % (h, GZ, e)
    if hashlib.sha256(data).hexdigest() != h:
        return None, "the blob %s%s holds other bytes" % (h, GZ)
    return data, None


def check_packs(store):
    """PACK: every pack of the store read whole against its index: the file there, its bytes' sha256 its id and its
    length the index's bytes; its rows, by offset, one member after another from 0 to the end, n of them, each one
    whole gzip member whose bytes have the row's sha256 and size; a .pack file the index does not name is named too.
    -> (packs, whole, [{pack, why}])"""
    import sqlite3
    pd = os.path.join(store, PACK_DIR)
    if not os.path.isdir(pd):
        return 0, 0, []
    files = sorted(n[:-len(".pack")] for n in os.listdir(pd) if n.endswith(".pack"))
    con, why = pack_db(store)
    if con is None:
        if not files and not os.path.exists(os.path.join(pd, PACK_DB)):
            return 0, 0, []
        return len(files), 0, [{"pack": pid, "why": "the pack is in no readable index: %s" % why} for pid in files] or \
            [{"pack": None, "why": why}]
    n, ok, bad = 0, 0, []
    try:
        packs = con.execute("SELECT no, id, bytes, n FROM packs ORDER BY no").fetchall()
        named = set()
        for no, pid, pbytes, pn in packs:
            n += 1
            named.add(pid)
            pp = os.path.join(pd, "%s.pack" % pid)
            why, hs, pos, k = None, hashlib.sha256(), 0, 0
            try:
                with open(pp, "rb") as f:
                    for sha, off, ln, size in con.execute("SELECT sha, off, len, size FROM blobs WHERE pack = ? "
                                                          "ORDER BY off", (no,)):
                        h = sha.hex() if isinstance(sha, bytes) else repr(sha)
                        k += 1
                        if off != pos:
                            why = "the member of %s starts at %d, the one before it ends at %d" % (h, off, pos)
                            break
                        z = f.read(ln)
                        hs.update(z)
                        pos += len(z)
                        if len(z) != ln:
                            why = "the pack is shorter than its index says (%s at %d+%d)" % (h, off, ln)
                            break
                        data, bad_ = gz_member(z)
                        if data is None or len(data) != size or hashlib.sha256(data).hexdigest() != h:
                            why = "the pack holds other bytes for %s at %d+%d (%s)" % (
                                h, off, ln, bad_ or "sha256 %s, %d bytes" % (hashlib.sha256(data).hexdigest(),
                                                                             len(data)))
                            break
                    if why is None:
                        rest = f.read()
                        hs.update(rest)
                        if rest:
                            why = "the pack holds %d bytes after its last member" % len(rest)
                        elif pos != pbytes:
                            why = "the pack is %d bytes, its index says %d" % (pos, pbytes)
                        elif k != pn:
                            why = "the index names %d members, the pack's row says %d" % (k, pn)
                        elif hs.hexdigest() != pid:
                            why = "the pack's bytes have sha256 %s, not its name" % hs.hexdigest()
            except OSError as e:
                why = "the pack cannot be read: %s" % e
            if why is None:
                ok += 1
            else:
                bad.append({"pack": pid, "why": why})
        for pid in files:
            if pid not in named:
                n += 1
                bad.append({"pack": pid, "why": "the pack is in no index (%s names it not)" % PACK_DB})
    except sqlite3.Error as e:
        bad.append({"pack": None, "why": "the pack index %s cannot be read: %s" % (os.path.join(pd, PACK_DB), e)})
    finally:
        con.close()
    return n, ok, bad


def chunk_list(store, e):
    """Part 8 item 2 (R116): a form's chunk list, from its list blob (chunk_list {sha256, n}: the chunk sha256s in
    order, each followed by a newline). -> (list or None, why)"""
    cl = e.get("chunk_list") if isinstance(e, dict) else None
    if not isinstance(cl, dict) or not isinstance(cl.get("sha256"), str):
        return None, "no chunk list"
    data, why = blob(store, cl["sha256"])
    if data is None:
        return None, "the chunk list %s" % why
    try:
        hs = data.decode("ascii").split("\n")
    except UnicodeDecodeError:
        return None, "the chunk list blob %s is not ASCII" % cl["sha256"]
    if not hs or hs[-1] != "":
        return None, "the chunk list blob %s does not end with a newline" % cl["sha256"]
    hs = hs[:-1]
    if len(hs) != cl.get("n"):
        return None, "the chunk list blob %s names %d chunks, the manifest %s" % (cl["sha256"], len(hs), cl.get("n"))
    return hs, None


def join(store, e):
    """one form's bytes from its chunks -> (bytes or None, why)"""
    ch, why = chunk_list(store, e)
    if ch is None:
        return None, why
    if not ch or not all(isinstance(h, str) for h in ch):
        return None, "no chunk list"
    parts = []
    for i, h in enumerate(ch):
        data, why = blob(store, h)
        if data is None:
            return None, "chunk %d (%s): %s" % (i, h, why)
        parts.append(data)
    b = b"".join(parts)
    s = hashlib.sha256(b).hexdigest()
    if s != e.get("sha256") or len(b) != e.get("size"):
        return None, "the chunks joined are %s, %d bytes; the manifest says %s, %s bytes" % (s, len(b), e.get("sha256"),
                                                                                        e.get("size"))
    return b, None


def restore(canon, store, to=None, only=None):
    """-> (forms, whole, [{form, why}])"""
    C = jload(canon)
    n, ok, bad = 0, 0, []
    for f, e in forms_of(C, canon):
        if only is not None and f != only:
            continue
        n += 1
        b, why = join(store, e)
        if b is None:
            bad.append({"manifest": canon, "form": f, "why": why})
            continue
        ok += 1
        if to:
            p = os.path.join(to, *(f + ".canon").split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as fo:
                fo.write(b)
    return n, ok, bad


def restore_run(run, to, store=None):
    """Part 8 item 1 (R115): every file a kept dir's KEEP.json lists, from its blob (gunzipped; its sha256 and size
    checked), written to <to>/<path>; a file whose blob is missing or holds other bytes is named and not written.
    -> (files, whole, [{run, file, why}])"""
    K = jload(os.path.join(run, "KEEP.json"))
    if not isinstance(K, dict) or not isinstance(K.get("files"), list):
        raise Unreadable("%s: KEEP.json lists no files" % run)
    if store is None:
        if not isinstance(K.get("store_dir"), str):
            raise Unreadable("%s: KEEP.json names no store_dir (a store before Part 8: its files are in place)" % run)
        store = os.path.normpath(os.path.join(run, *K["store_dir"].split("/")))
    n, ok, bad = 0, 0, []
    for f in K["files"]:
        n += 1
        data, why = blob(store, f.get("sha256", ""))
        if data is None or len(data) != f.get("size"):
            bad.append({"run": run, "file": f.get("path"), "why": why or "%d bytes, KEEP.json says %s" % (
                len(data), f.get("size"))})
            continue
        p = os.path.join(to, *f["path"].split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fo:
            fo.write(data)
        ok += 1
    return n, ok, bad


def run_dirs(out):
    """every kept run dir under <out>/runs: {seg/board: [dirs]} (runs, spacers, traced)"""
    res = {}
    base = os.path.join(out, "runs")
    if not os.path.isdir(base):
        return res
    for seg in sorted(os.listdir(base)):
        for b in sorted(os.listdir(os.path.join(base, seg))):
            bdir = os.path.join(base, seg, b)
            if not os.path.isdir(bdir):
                continue
            ds = []
            for sub in ("runs", "spacers", "traced"):
                d = os.path.join(bdir, sub)
                if os.path.isdir(d):
                    ds += [os.path.join(d, n) for n in sorted(os.listdir(d)) if os.path.isdir(os.path.join(d, n))]
            res["%s/%s" % (seg, b)] = ds
    return res


def check(out):
    """every run's forms (restore, nothing written), and PACK: every pack read whole (check_packs). -> (forms, whole,
    [bad], {packs, whole})"""
    n, ok, bad = 0, 0, []
    pn, pok, pbad = check_packs(os.path.join(out, "store"))
    bad += pbad
    for _, ds in sorted(run_dirs(out).items()):
        for d in ds:
            c = os.path.join(d, "CANON.json")
            if os.path.isfile(c):
                a, b, x = restore(c, os.path.join(out, "store"))
                n, ok, bad = n + a, ok + b, bad + x
            elif os.path.basename(os.path.dirname(d)) == "runs":
                # Part 7 (the Part 6 check N11): every kept run of an arm has its manifest (spacer and traced runs
                # have none: they enter no reading); one without it is named, not passed over
                bad.append({"manifest": None, "form": rel(out, d), "why": "a kept run with no CANON.json"})
    return n, ok, bad, {"packs": pn, "whole": pok}


def rel(out, p):
    return os.path.relpath(p, out).replace(os.sep, "/")


def pull_list(out):
    """2.0.5's "Pulled" (R91) -> {"format", "paths", "bytes", "counts", "rule"}; the caller writes it"""
    paths = set(n for n in RECORDS if os.path.isfile(os.path.join(out, n)))
    chunks, lists, differing = set(), set(), set()
    for r, ds, fs in os.walk(out):
        ds[:] = [x for x in ds if not (r == out and x in ("store", "code"))]
        for n in fs:
            if n in MANIFESTS:
                paths.add(rel(out, os.path.join(r, n)))
    for kp in ("code", "frozen", "selftest"):
        if os.path.isfile(os.path.join(out, kp, "KEEP.json")):
            paths.add(kp + "/KEEP.json")
    # Part 7 (the Part 6 check N10; MERGED:243 'every file that differs between any two runs of a board'; R91
    # rewritten): a board's runs of all its segments are read together
    byb = {}
    for key, ds in sorted(run_dirs(out).items()):
        byb.setdefault(key.split("/", 1)[1], []).extend(ds)
    for _, ds in sorted(byb.items()):
        shas, present = {}, {}
        for d in ds:
            c = os.path.join(d, "CANON.json")
            if os.path.isfile(c):
                C = jload(c)
                if isinstance(C, dict) and C.get("format") == FORMAT and "files" in C:
                    for _, e in forms_of(C, c):
                        # Part 8 item 2: the list blob and the chunks it names
                        hs, _why = chunk_list(os.path.join(out, "store"), e)
                        chunks.update(hs or [])
                        if isinstance(e.get("chunk_list"), dict) and isinstance(e["chunk_list"].get("sha256"), str):
                            lists.add(e["chunk_list"]["sha256"])
            k = os.path.join(d, "KEEP.json")
            if os.path.isfile(k):
                for fr in jload(k).get("files") or []:
                    shas.setdefault(fr["path"], set()).add(fr["sha256"])
                    present[fr["path"]] = present.get(fr["path"], 0) + 1
        for p, s in shas.items():
            if len(s) > 1 or present[p] < len(ds):
                differing |= s
    blobs = sorted(chunks | lists | differing)
    store = os.path.join(out, "store")
    packs = set()
    for h in blobs:
        # Part 8 item 1: each blob <sha256>.gz; PACK: else the pack holding it, and the store's index
        if not os.path.isfile(os.path.join(store, h + GZ)):
            row, _why = pack_find(store, h)
            if row is not None:
                packs.add(row[0])
                continue
        paths.add("store/" + h + GZ)
    paths |= set("store/%s/%s.pack" % (PACK_DIR, pid) for pid in packs)
    if packs:
        paths.add("store/%s/%s" % (PACK_DIR, PACK_DB))
    nb = 0
    for p in paths:
        try:
            nb += os.path.getsize(os.path.join(out, *p.split("/")))
        except OSError:
            pass
    return {"format": "q2-pull/1", "paths": sorted(paths), "bytes": nb,
            "counts": {"paths": len(paths), "chunks": len(chunks), "chunk_lists": len(lists),
                       "differing_file_blobs": len(differing), "packs": len(packs)},
            "rule": "final 2.0.5: the manifests, the canonical forms (their chunk lists and chunks) and every file that "
                    "differs between "
                    "any two runs of a board; identical blobs stay in the store (SPEC R91); PACK: a blob in a pack is "
                    "pulled as its pack, with the store's pack index"}


def write_pull(out):
    P = pull_list(out)
    p = os.path.join(out, "PULL.json")
    tmp = p + ".part"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(P, f, indent=1)
        f.write("\n")
    os.replace(tmp, p)
    return P


def main(argv):
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("restore")
    r.add_argument("--canon", required=True)
    r.add_argument("--store", required=True)
    r.add_argument("--to", required=True)
    r.add_argument("--file")
    c = sp.add_parser("check")
    c.add_argument("--out", required=True)
    pl = sp.add_parser("pull-list")
    pl.add_argument("--out", required=True)
    rr = sp.add_parser("restore-run")                   # Part 8 item 1
    rr.add_argument("--run", required=True)
    rr.add_argument("--to", required=True)
    rr.add_argument("--store")
    a = ap.parse_args(argv[1:])
    try:
        if a.cmd == "restore-run":
            n, ok, bad = restore_run(os.path.abspath(a.run), a.to, a.store)
            for b in bad:
                print(json.dumps(b))
            print(json.dumps({"files": n, "whole": ok, "bad": len(bad)}))
            return 0 if not bad else 1
        if a.cmd == "pull-list":
            P = write_pull(os.path.abspath(a.out))
            print(json.dumps({"pull": os.path.join(os.path.abspath(a.out), "PULL.json"), "counts": P["counts"],
                              "bytes": P["bytes"]}))
            return 0
        packs = None
        if a.cmd == "restore":
            n, ok, bad = restore(a.canon, a.store, a.to, a.file)
            if a.file is not None and n == 0:
                # Part 7 (the Part 6 check N11): a --file the manifest does not hold restores nothing: an error
                bad.append({"manifest": a.canon, "form": a.file, "why": "the manifest holds no form of this file"})
        else:
            n, ok, bad, packs = check(os.path.abspath(a.out))
    except Unreadable as e:
        print(json.dumps({"error": str(e)}))
        return 2
    for b in bad:
        print(json.dumps(b))
    summ = {"forms": n, "whole": ok, "bad": len(bad)}
    if packs is not None:
        summ["packs"] = packs                       # PACK: the packs read whole
    print(json.dumps(summ))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
