"""extract_noise.py (q2bd R143, Q, 11-19): the real DRC shapes of NOISE's kept files (rt5c_1118 noise_small
rt5c_1118_noise_kept_early: prime old_1 / old_2 / old_3 of H10 and H12, judge/<bid>/ref/refdrc/drc.json, link 1),
written here gzip'ed (mtime 0) as an excerpt, for R143's per-rule-type reading.

  python -I extract_noise.py <noise kept dir> <out dir>

The three runs write equal counts per rule type; H12's clearance entries and H10's unconnected_items entries differ by
run. An entry is keyed as the comparator keys it (its list, its fields but excluded / comment, its items without their
uuid, sorted). Each run's excerpt keeps, in the run's own order: every entry of a rule type whose entries differ among
the three runs that not all three hold (the varying ones), the first 8 entries (by key) of such a type that all three
hold, and the first 3 entries (by key) of every other type. The excerpts are link 2's form: 'excluded' and 'comment'
are removed from every entry (link 2 writes neither, R141). The header is the run's own. Per board and run, 'plant'
names one varying entry the run holds and some other run lacks ([list, index in the excerpt]), the entry R143's
fixtures move. NOISE_SOURCES.json names every source file and its sha256, and every file written and its sha256."""
import collections
import gzip
import hashlib
import json
import os
import sys

SRC, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
BOARDS = {"h10": "H10_antmicro-lpddr4-test-board", "h12": "H12_antmicro-stm32h7-hdmi-board"}
RUNS = ("old_1", "old_2", "old_3")
LISTS = ("violations", "unconnected_items", "schematic_parity")
N_AGREED_VARYING, N_OTHER = 8, 3


def sha(b):
    return hashlib.sha256(b).hexdigest()


def key(L, e):
    e2 = {k: v for k, v in e.items() if k not in ("excluded", "comment")}
    if isinstance(e2.get("items"), list):
        e2["items"] = sorted(({k: v for k, v in it.items() if k != "uuid"} if isinstance(it, dict) else it
                              for it in e2["items"]), key=lambda x: json.dumps(x, sort_keys=True))
    return json.dumps([L, e2], sort_keys=True)


src_rec, out_rec, plant, kept = {}, {}, {}, {}
for tag, bid in BOARDS.items():
    docs = {}
    for r in RUNS:
        p = os.path.join(SRC, "prime", bid, r, "judge", bid, "ref", "refdrc", "drc.json")
        b = open(p, "rb").read()
        src_rec["prime/%s/%s/judge/%s/ref/refdrc/drc.json" % (bid, r, bid)] = sha(b)
        docs[r] = json.loads(b.decode("utf-8"))
    cnt = {r: collections.Counter(key(L, e) for L in LISTS for e in docs[r].get(L) or []) for r in RUNS}
    typ = {}
    for r in RUNS:
        for L in LISTS:
            for e in docs[r].get(L) or []:
                typ[key(L, e)] = e.get("type")
    types = sorted(set(typ.values()), key=str)
    keep = set()
    for T in types:
        ks = sorted(k for k in typ if typ[k] == T)
        vary = [k for k in ks if len(set(cnt[r].get(k, 0) for r in RUNS)) > 1]
        same = [k for k in ks if k not in vary]
        if vary:
            keep |= set(vary) | set(same[:N_AGREED_VARYING])
        else:
            keep |= set(same[:N_OTHER])
    plant[tag], kept[tag] = {}, {}
    for r in RUNS:
        d = dict(docs[r])
        for L in LISTS:
            if isinstance(docs[r].get(L), list):
                d[L] = [{k: v for k, v in e.items() if k not in ("excluded", "comment")}
                        for e in docs[r][L] if key(L, e) in keep]
        for L in LISTS:
            for i, e in enumerate(d.get(L) or []):
                k = key(L, e)
                if any(cnt[o].get(k, 0) < cnt[r][k] for o in RUNS if o != r) and r not in plant[tag]:
                    plant[tag][r] = [L, i]
        kept[tag][r] = {L: len(d.get(L) or []) for L in LISTS}
        data = (json.dumps(d, indent=4, ensure_ascii=False) + "\n").encode("utf-8")
        z = gzip.compress(data, mtime=0)
        name = "%s_prime_refdrc_%s.json.gz" % (tag, r)
        with open(os.path.join(OUT, name), "wb") as f:
            f.write(z)
        out_rec[name] = {"sha256_gz": sha(z), "sha256": sha(data), "bytes": len(data)}
with open(os.path.join(OUT, "NOISE_SOURCES.json"), "w", encoding="utf-8", newline="\n") as f:
    json.dump({"from": "rt5c_1118 noise_small rt5c_1118_noise_kept_early (NOISE's kept files, prime old runs, link 1)",
               "kept_entries": kept, "plant": plant, "sources_sha256": src_rec, "written": out_rec}, f, indent=1,
              sort_keys=True)
    f.write("\n")
print(json.dumps({"kept": kept, "plant": plant, "sizes": {k: v["bytes"] for k, v in out_rec.items()}}, indent=1))
