"""extract_real.py (q2bd R141 / R142, Q, 11-19): the real-file fixtures' inputs, taken once from R5's DIAG pull (rt5c_1118
diag_x: the kept files of the W-R5c DIAG runs, link 1 = old, link 2 = new) and written here gzip'ed (mtime 0).

  python -I extract_real.py <rt5c_1118 diag_x dir> <out dir>

U1 (R142): H11 reference jd/bare.kicad_pcb of old_1, old_2, new_1, new_2: an excerpt of whole top-level records, the
same record places in all four (the file's other records cut to keep the fixture small): the root head, every record
that is no footprint / drawing / zone / copper / net, the first 20 nets, the first 4 footprints under 8000 characters, the first 10 gr_line,
the first 3 gr_text, the first gr_circle (no zone: a filled zone is large; the 17 zones keep their uuids, R5) Each kept record's bytes are the run's own.
U2 (R141): H41 reference jd/ref/refdrc/drc.json of the four runs and jd/ref/ref.kicad_pro of old_1 and new_1, whole.
SOURCES.json names every source file and its sha256, and every file written and its sha256."""
import gzip
import hashlib
import json
import os
import sys

SRC, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
H11 = "H11_antmicro-arv-som-starfive-jh7100"
H41 = "H41_antmicro-oculink-10gbe-adapter"
RUNS = ("old_1", "old_2", "new_1", "new_2")
SKIP = ("footprint", "gr_line", "gr_text", "gr_circle", "gr_arc", "gr_poly", "gr_rect", "gr_curve", "zone", "segment",
        "via", "arc", "dimension", "image", "group", "target", "module", "gr_text_box", "generated")
KEEP_N = {"footprint": 4, "gr_line": 10, "gr_text": 3, "gr_circle": 1, "zone": 0, "net": 20}


def spans(t, a, b):
    """the top-level (...) forms between a and b: [(start, end)]; strings are skipped"""
    out, depth, i, s0, ins = [], 0, a, None, False
    while i < b:
        c = t[i]
        if ins:
            if c == "\\":
                i += 2
                continue
            if c == '"':
                ins = False
        elif c == '"':
            ins = True
        elif c == "(":
            if depth == 0:
                s0 = i
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                out.append((s0, i + 1))
        i += 1
    return out


def sha(b):
    return hashlib.sha256(b).hexdigest()


src_rec, out_rec = {}, {}


def put(name, data):
    z = gzip.compress(data, mtime=0)
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(z)
    out_rec[name] = {"sha256_gz": sha(z), "sha256": sha(data), "bytes": len(data)}


texts = {}
for r in RUNS:
    p = os.path.join(SRC, "reference", H11, r, "judge", H11, "bare.kicad_pcb")
    b = open(p, "rb").read()
    src_rec["reference/%s/%s/judge/%s/bare.kicad_pcb" % (H11, r, H11)] = sha(b)
    texts[r] = b.decode("utf-8")
root = {r: spans(t, 0, len(t)) for r, t in texts.items()}
kids = {r: spans(t, root[r][0][0] + 1, root[r][0][1] - 1) for r, t in texts.items()}
names = {r: [texts[r][a + 1:b].split(None, 1)[0].rstrip(")") for a, b in kids[r]] for r in RUNS}
assert all(names[r] == names["old_1"] for r in RUNS), "the four files' records differ in kind or order"
keep, seen = [], {}
for i, n in enumerate(names["old_1"]):
    if n in KEEP_N:
        if n == "footprint" and kids["old_1"][i][1] - kids["old_1"][i][0] > 8000:
            continue                   # a large footprint (the logo, 114 kB) left out
        seen[n] = seen.get(n, 0) + 1
        if seen[n] <= KEEP_N[n]:
            keep.append(i)
    elif n not in SKIP:
        keep.append(i)
for r in RUNS:
    t = texts[r]
    a0 = root[r][0][0]
    head_end = kids[r][0][0]
    parts = [t[a0:head_end]]
    for i in keep:
        a, b = kids[r][i]
        parts.append(t[a:b] + "\n\t")
    x = "".join(parts).rstrip("\t") + ")\n"
    put("h11_ref_bare_%s.kicad_pcb.gz" % r, x.encode("utf-8"))
for r in RUNS:
    p = os.path.join(SRC, "reference", H41, r, "judge", H41, "ref", "refdrc", "drc.json")
    b = open(p, "rb").read()
    src_rec["reference/%s/%s/judge/%s/ref/refdrc/drc.json" % (H41, r, H41)] = sha(b)
    put("h41_ref_refdrc_%s.json.gz" % r, b)
for r in ("old_1", "new_1"):
    p = os.path.join(SRC, "reference", H41, r, "judge", H41, "ref", "ref.kicad_pro")
    b = open(p, "rb").read()
    src_rec["reference/%s/%s/judge/%s/ref/ref.kicad_pro" % (H41, r, H41)] = sha(b)
    put("h41_ref_refpro_%s.kicad_pro.gz" % r, b)
with open(os.path.join(OUT, "SOURCES.json"), "w", encoding="utf-8", newline="\n") as f:
    json.dump({"from": "rt5c_1118 diag_x (R5's DIAG pull, extracted from the store by its KEEP.json)",
               "h11_records_kept": len(keep), "h11_records": len(names["old_1"]),
               "sources_sha256": src_rec, "written": out_rec}, f, indent=1, sort_keys=True)
    f.write("\n")
print(json.dumps({"kept": len(keep), "of": len(names["old_1"]),
                  "sizes": {k: v["bytes"] for k, v in out_rec.items()}}, indent=1))
