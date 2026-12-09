"""sha256sum -c list of every file under the given subdirs of a root (owner G): the PC's copy of a box board set, so
the box checks its inputs against what the PC holds. Forward slashes, sorted.

  python shalist.py <root> <out file> <subdir>...
"""
import hashlib
import os
import sys


def main(argv):
    root, out, subs = argv[1], argv[2], argv[3:]
    lines = []
    for s in subs:
        for dp, dns, fns in os.walk(os.path.join(root, s)):
            dns.sort()
            for fn in sorted(fns):
                p = os.path.join(dp, fn)
                h = hashlib.sha256()
                with open(p, "rb") as f:
                    for b in iter(lambda: f.read(1 << 20), b""):
                        h.update(b)
                lines.append("%s  %s" % (h.hexdigest(), os.path.relpath(p, root).replace("\\", "/")))
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print(len(lines), "files")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
