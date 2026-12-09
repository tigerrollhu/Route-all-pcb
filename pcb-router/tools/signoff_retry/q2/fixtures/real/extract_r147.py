"""extract_r147.py (q2bd R147 / R148, Q, 11-19): the real-file fixtures of the director's RULES_GAPS 11-19 02:2x ruling,
taken once from R5's rt5d_1118 fixtures (real files of the W-R5d box run: old = link 1, new = link 2, layout
<segment>/<board>/<run>/<path in the run>) and written here gzip'ed (mtime 0).

  python -I extract_r147.py <rt5d_1118 fixtures dir> <out dir>

(1) H37 (KiCad 9, 107 exclusions in jd/ref/ref.kicad_pro, 85 with a comment): reference jd/ref/refdrc/drc.json of old_1,
old_2, old_3, new_1 and jd/ref/ref.kicad_pro of old_1 and new_1, whole.
(2) H14 (KiCad 5 board, children's uuids fresh on every load and two footprints' children in another order):
reference jd/bare.kicad_pcb of old_1, old_2, new_1, new_2: an excerpt of whole top-level records, the same record places
in all four: the root head, every record that is no footprint / drawing / zone / net, the first 10 nets, the two
footprints whose children's order differs among the runs (U17, XA1) and the first 2 others, the first 8 gr_line, the
first 2 gr_text, the gr_poly, the 14 dimensions (whose places differ among the runs). Each kept record's bytes are the
run's own. A self-check prints, for the excerpt, the records that differ after the U1 mask (keep = the uuid values both
old excerpts hold) as written and with the children of each record holding a masked uuid read in sorted order.
SOURCES_R147.json names every source file and its sha256, and every file written and its sha256."""
import collections
import gzip
import hashlib
import json
import os
import re
import sys

SRC, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
H37 = "H37_thunderscope-rev-5-3"
H14 = "H14_zynqpcb-dftboard-juliancoy"
UUID_TOKEN = re.compile(r'(\(uuid[ \t\r\n]+"?)([0-9A-Fa-f-]+)("?[ \t\r\n]*\))')     # as q2cmp's
MASK = "<RID>"
MASKED = re.compile(r'\(uuid[ \t\r\n]+"?<RID>"?[ \t\r\n]*\)')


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


def src(seg, bid, r, rel):
    p = os.path.join(SRC, seg, bid[:3], r, *rel.split("/"))
    b = open(p, "rb").read()
    src_rec["%s/%s/%s/%s" % (seg, bid[:3], r, rel)] = sha(b)
    return b


# (1) H37
for r in ("old_1", "old_2", "old_3", "new_1"):
    put("h37_ref_refdrc_%s.json.gz" % r, src("reference", H37, r, "judge/%s/ref/refdrc/drc.json" % H37))
for r in ("old_1", "new_1"):
    put("h37_ref_refpro_%s.kicad_pro.gz" % r, src("reference", H37, r, "judge/%s/ref/ref.kicad_pro" % H37))

# (2) H14
RUNS = ("old_1", "old_2", "new_1", "new_2")
texts = {r: src("reference", H14, r, "judge/%s/bare.kicad_pcb" % H14).decode("utf-8") for r in RUNS}
root = {r: spans(t, 0, len(t)) for r, t in texts.items()}
kids = {r: spans(t, root[r][0][0] + 1, root[r][0][1] - 1) for r, t in texts.items()}
names = {r: [texts[r][a + 1:b].split(None, 1)[0].rstrip(")") for a, b in kids[r]] for r in RUNS}
assert all(names[r] == names["old_1"] for r in RUNS), "the four files' records differ in kind or order"
KEEP_N = {"net": 10, "footprint": 2, "gr_line": 8, "gr_text": 2, "gr_poly": 1, "dimension": 14, "zone": 0}
OWN = ('(property "Reference" "U17"', '(property "Reference" "XA1"')
keep_i, seen = [], collections.Counter()
for i, n in enumerate(names["old_1"]):
    a, b = kids["old_1"][i]
    rec = texts["old_1"][a:b]
    if n == "footprint" and any(o in rec for o in OWN):
        keep_i.append(i)
    elif n in KEEP_N:
        if n == "footprint" and b - a > 8000:
            continue
        seen[n] += 1
        if seen[n] <= KEEP_N[n]:
            keep_i.append(i)
    else:
        keep_i.append(i)
ex = {}
for r in RUNS:
    t = texts[r]
    a0 = root[r][0][0]
    parts = [t[a0:kids[r][0][0]]]
    for i in keep_i:
        a, b = kids[r][i]
        parts.append(t[a:b] + "\n\t")
    ex[r] = "".join(parts).rstrip("\t") + ")\n"
    put("h14_ref_bare_%s.kicad_pcb.gz" % r, ex[r].encode("utf-8"))

# self-check on the excerpt
keep = set(m.group(2) for m in UUID_TOKEN.finditer(ex["old_1"])) & set(m.group(2) for m in UUID_TOKEN.finditer(ex["old_2"]))


def recs(t, sort):
    t = UUID_TOKEN.sub(lambda m: m.group(0) if m.group(2) in keep else m.group(1) + MASK + m.group(3), t)
    r0, r1 = spans(t, 0, len(t))[0]
    out = collections.Counter()
    for a, b in spans(t, r0 + 1, r1 - 1):
        k = t[a:b]
        if sort:
            sp = spans(k, 1, len(k) - 1)
            kd = [k[x:y] for x, y in sp]
            if sp and any(MASKED.search(c) for c in kd):
                seps = [""] + [k[sp[j][1]:sp[j + 1][0]] for j in range(len(sp) - 1)]
                k = k[:sp[0][0]] + "".join(s + c for s, c in zip(seps, sorted(kd))) + k[sp[-1][1]:]
        out[k] += 1
    return out


check = {}
for sort in (False, True):
    R = {r: recs(ex[r], sort) for r in RUNS}
    check["children sorted" if sort else "as written"] = {
        r: sum(((R["old_1"] - R[r]) + (R[r] - R["old_1"])).values()) for r in RUNS if r != "old_1"}
# a gr_line whose uuid both old excerpts hold (not masked), the same text in all four: the strict-order plant's record
line = None
for i in keep_i:
    if names["old_1"][i] != "gr_line":
        continue
    a, b = kids["old_1"][i]
    rec = texts["old_1"][a:b]
    m = UUID_TOKEN.search(rec)
    if m and m.group(2) in keep and all(texts[r][kids[r][i][0]:kids[r][i][1]] == rec for r in RUNS):
        line = m.group(2)
        break
with open(os.path.join(OUT, "SOURCES_R147.json"), "w", encoding="utf-8", newline="\n") as f:
    json.dump({"from": "rt5d_1118 fixtures (R5, real files of the W-R5d box run, copied out of the kept store)",
               "h14_records_kept": len(keep_i), "h14_records": len(names["old_1"]),
               "h14_self_check_records_differing_vs_old_1": check, "h14_kept_uuid_gr_line": line,
               "sources_sha256": src_rec, "written": out_rec}, f, indent=1, sort_keys=True)
    f.write("\n")
print(json.dumps({"h14_kept": len(keep_i), "of": len(names["old_1"]), "self_check": check, "gr_line": line,
                  "sizes": {k: v["bytes"] for k, v in out_rec.items()},
                  "gz": {k: os.path.getsize(os.path.join(OUT, k)) for k in out_rec}}, indent=1))
