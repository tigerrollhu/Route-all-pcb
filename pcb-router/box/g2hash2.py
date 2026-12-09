"""g2hash2.py: the two holes in gate2's HASHES.tsv (coordinator 11-15, after the independent check passed): every S6
repair-loop file, and board_v.pcbr, for L0's and gate2's six sets. Hashing only. Owner G.

  python3 -I g2hash2.py <runs root> <route_gate.py> <out dir>

Per board of the 12 sets (pw679 / pwm36 x fd79fd0_L0{old,new,newn} / 4307add_G2{old,new,newn}), work dir files:
  S6 repair loop  rep<k>_in.routes, rep<k>.routes, opt_s5.routes (S5's output kept when the loop replaced opt.routes),
                  and every file under s6_best/ (apply.json, out.kicad_pcb, out_stats.json, drc/*);
  board_v.pcbr    wherever present; s3_board_v = 1 where stages.json names it as a stage's board_file (S3's zero-via
                  rerun board: the 13 OLD board-arms).
Columns: set, board, name, bytes, sha256 (raw), norm_sha256 / norm_lines for router route files (route_gate.norm_routes
with (set dir, "<SET>"), as HASHES.tsv), canon_copper_sha256 / canon_rest_sha256 for *.kicad_pcb (g2canon.py's canon:
copper records sorted, uuid lines dropped; a segment's (end ...) line before its (start ...) line, both renamed
(pt ...), so direction is kept), s3_board_v.
SUMMARY.txt: per file kind, pairs L0 / gate2 present on both sides, raw equal, filtered equal (norm for routes, canon
for boards); files on one side only."""
import collections
import hashlib
import importlib.util
import json
import os
import sys

R, RGP, OUT = sys.argv[1:4]
spec = importlib.util.spec_from_file_location("route_gate", RGP)
RG = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RG)
PAIRS = [("%s_fd79fd0_L0%s" % (q, a), "%s_4307add_G2%s" % (q, a)) for q in ("pw679", "pwm36") for a in ("old", "new", "newn")]
HEAD = ("\t(segment", "\t(via", "\t(arc")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def canon(p):
    """g2canon.py's canon(), unchanged"""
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
    return hashlib.sha256("\n\n".join(copper).encode("utf-8")).hexdigest(), hashlib.sha256("\n".join(rest).encode("utf-8")).hexdigest()


def board_v_stage(wd):
    p = os.path.join(wd, "stages.json")
    try:
        st = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return False

    def walk(x):
        if isinstance(x, dict):
            return any((k == "board_file" and isinstance(v, str) and os.path.basename(v) == "board_v.pcbr") or walk(v) for k, v in x.items())
        if isinstance(x, list):
            return any(walk(v) for v in x)
        return False
    return walk(st)


def kind(name):
    if name.startswith("s6_best/drc/"):
        return "s6_best/drc/*"
    if name.startswith("s6_best/") or name in ("opt_s5.routes", "board_v.pcbr"):
        return name
    return "rep<k>_in.routes" if name.endswith("_in.routes") else "rep<k>.routes"


os.makedirs(OUT, exist_ok=False)
rows = ["set\tboard\tname\tbytes\tsha256\tnorm_sha256\tnorm_lines\tcanon_copper_sha256\tcanon_rest_sha256\ts3_board_v"]
H = {}
for pair in PAIRS:
    for s in pair:
        sd = os.path.join(R, s)
        for bid in sorted(os.listdir(os.path.join(sd, "boards"))):
            wd = os.path.join(sd, "boards", bid)
            if not os.path.isdir(wd):
                continue
            names = [x for x in os.listdir(wd) if (x.startswith("rep") and x.endswith(".routes")) or x in ("opt_s5.routes", "board_v.pcbr")]
            sb = os.path.join(wd, "s6_best")
            if os.path.isdir(sb):
                for dp, dn, fn in os.walk(sb):
                    dn.sort()
                    names += [os.path.relpath(os.path.join(dp, x), wd).replace(os.sep, "/") for x in fn]
            bv = board_v_stage(wd)
            for x in sorted(names):
                p = os.path.join(wd, x)
                ns = nl = c1 = c2 = ""
                if x.endswith(".routes"):
                    lines = RG.norm_routes(p, [(sd, "<SET>")])
                    ns, nl = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest(), str(len(lines))
                if x.endswith(".kicad_pcb"):
                    c1, c2 = canon(p)
                flag = "1" if (x == "board_v.pcbr" and bv) else ("0" if x == "board_v.pcbr" else "")
                rows.append("\t".join((s, bid, x, str(os.path.getsize(p)), sha(p), ns, nl, c1, c2, flag)))
                H[(s, bid, x)] = (sha(p), ns, c1 + c2, flag)
with open(os.path.join(OUT, "HASHES_2.tsv"), "w", encoding="utf-8") as f:
    f.write("\n".join(rows) + "\n")
summ = ["gate2 HASHES_2 (G, %s): L0 (fd79fd0) vs gate2 (4307add), per file kind. raw = byte-equal sha256; filtered = "
        "norm_routes for route files, canon for out.kicad_pcb, raw otherwise." % R, ""]
tab = collections.defaultdict(collections.Counter)
only = []
for L, G in PAIRS:
    keys = {(b, x) for (s, b, x) in H if s in (L, G)}
    for b, x in sorted(keys):
        a, g = H.get((L, b, x)), H.get((G, b, x))
        k = kind(x)
        if x == "board_v.pcbr":
            k = "board_v.pcbr, S3 ran on it" if (a or g)[3] == "1" else "board_v.pcbr, other"
        if not a or not g:
            only.append("%s %s %s only on %s" % (L.split("_")[0], b, x, L if a else G))
            tab[k]["one side only"] += 1
            continue
        tab[k]["both"] += 1
        tab[k]["raw equal"] += a[0] == g[0]
        filt = (a[1] == g[1]) if x.endswith(".routes") else ((a[2] == g[2]) if x.endswith(".kicad_pcb") else (a[0] == g[0]))
        tab[k]["filtered equal"] += filt
        if not filt:
            only.append("%s %s %s differs (filtered)" % (L, b, x))
for k in sorted(tab):
    c = tab[k]
    summ.append("%-34s both %5d  raw equal %5d  filtered equal %5d  one side only %d" % (k, c["both"], c["raw equal"], c["filtered equal"], c["one side only"]))
summ += ["", "Not equal after the filter, or on one side only: %d" % len(only)] + only[:200]
with open(os.path.join(OUT, "SUMMARY.txt"), "w", encoding="utf-8") as f:
    f.write("\n".join(summ) + "\n")
print("\n".join(summ))
