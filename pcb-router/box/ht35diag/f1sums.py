"""f1sums.py (G): write a sha256sum-format list of every file in the F1 fixture folder (paths relative to the folder's
parent, forward slashes), for `sha256sum -c` on the box."""
import hashlib, os, sys
src, out = sys.argv[1], sys.argv[2]
base = os.path.dirname(src)
lines = []
for root, _, files in os.walk(src):
    for n in sorted(files):
        p = os.path.join(root, n)
        h = hashlib.sha256(open(p, "rb").read()).hexdigest()
        lines.append("%s  %s" % (h, os.path.relpath(p, base).replace("\\", "/")))
open(out, "w", newline="\n").write("\n".join(sorted(lines, key=lambda x: x[66:])) + "\n")
print(len(lines), "files")
