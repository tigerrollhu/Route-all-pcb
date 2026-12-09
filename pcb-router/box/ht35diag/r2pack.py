"""r2pack.py (G): build ONE tar of the R2 band package for the box, reading the PC's disk only.
Code files from band_pkg (box/, harness/, tools/, README.md, jobs.jsonl, MANIFEST.json, upload_list.tsv) at their
relative paths; data files from upload_list.tsv's PC source at its destination path. Each source is hashed while it is
read and must equal upload_list's sha256 (and MANIFEST's where listed); a mismatch stops the build.
Usage: python -I r2pack.py <band_pkg> <out.tar> [--inspect]"""
import hashlib, io, json, os, sys, tarfile

pkg, out = sys.argv[1], sys.argv[2]
man = json.load(open(os.path.join(pkg, "MANIFEST.json"), encoding="utf-8"))
if "--inspect" in sys.argv:
    print({k: (type(v).__name__, len(v) if hasattr(v, "__len__") else v) for k, v in man.items()})
    for k, v in man.items():
        if isinstance(v, list) and v:
            print(k, "first:", json.dumps(v[0])[:300])
        if isinstance(v, dict) and k not in ("jar",):
            print(k, "first:", json.dumps(next(iter(v.items())))[:300])
    sys.exit(0)
files = man.get("files")
mf = {}
if isinstance(files, list):
    for e in files:
        mf[e.get("path") or e.get("dest") or e.get("rel")] = e.get("sha256")
elif isinstance(files, dict):
    for p, e in files.items():
        mf[p] = e.get("sha256") if isinstance(e, dict) else e
if os.path.exists(out):
    raise SystemExit("exists: " + out)
code = []
for root, _, fs in os.walk(pkg):
    for n in fs:
        p = os.path.join(root, n)
        code.append((p, os.path.relpath(p, pkg).replace("\\", "/"), None))
data = []
for ln in open(os.path.join(pkg, "upload_list.tsv"), encoding="utf-8"):
    if ln.startswith("#") or not ln.strip():
        continue
    src, dst, sha = ln.rstrip("\r\n").split("\t")
    data.append((src, dst, sha))
bad = []
n = 0
with tarfile.open(out, "w", format=tarfile.PAX_FORMAT) as tf:
    for src, arc, sha in code + data:
        b = open(src, "rb").read()
        h = hashlib.sha256(b).hexdigest()
        want = sha or mf.get(arc)
        if arc in mf and mf[arc] != h:
            bad.append(("manifest", arc, h, mf[arc]))
        if sha and sha != h:
            bad.append(("upload_list", arc, h, sha))
        ti = tarfile.TarInfo("r2band/" + arc)
        ti.size = len(b)
        ti.mtime = int(os.path.getmtime(src))
        ti.mode = 0o644
        tf.addfile(ti, io.BytesIO(b))
        n += 1
print("files in tar", n, "(code %d, data %d); manifest entries %d; mismatches %d" % (len(code), len(data), len(mf), len(bad)))
for x in bad[:20]:
    print("MISMATCH", x)
in_tar = set(a for _, a, _ in code + data)
missing = sorted(set(mf) - in_tar)
print("manifest paths not in tar:", len(missing), missing[:10])
if bad or missing:
    sys.exit(2)
