"""roles_rhash.py <ref set> <new set> <arm> <out>: per board, every router routes file route_gate.py compares (route_files)
on both sides, its stage (S3 = detail*, S5 = opt*, S6 = the rest), and its sha256 raw and after route_gate's `same`
filter (norm_routes with both set dirs -> <SET>: SOURCE and time STAT lines dropped, time tokens -> T); appends lines
"arm board file stage side raw_sha256 filtered_sha256" and a same / DIFF line per file pair (G, 11-15)."""
import hashlib
import os
import sys

sys.path.insert(0, "/root/pcbr/tmp")
import route_gate as G  # noqa: E402

ref, new, arm, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3], sys.argv[4]
subs = [(ref, "<SET>"), (new, "<SET>")]


def stage(n):
    return "S3" if n.startswith("detail") else "S5" if n.startswith("opt") else "S6"


def sha(b):
    return hashlib.sha256(b).hexdigest()


n_files = n_raw = n_flt = 0
with open(out, "a", encoding="utf-8", newline="\n") as f:
    for bid in sorted(os.listdir(os.path.join(new, "boards"))):
        wa, wb = os.path.join(ref, "boards", bid), os.path.join(new, "boards", bid)
        fa, fb = G.route_files(wa), G.route_files(wb)
        for n in sorted(set(fa) | set(fb)):
            got = {}
            for side, w, fl in (("L1new", wa, fa), ("ROLES", wb, fb)):
                if n not in fl:
                    got[side] = ("missing", "missing")
                    continue
                p = os.path.join(w, n)
                raw = sha(open(p, "rb").read())
                flt = sha("\n".join(G.norm_routes(p, subs)).encode("utf-8"))
                got[side] = (raw, flt)
                f.write("%s\t%s\t%s\t%s\t%s\t%s\t%s\n" % (arm, bid, n, stage(n), side, raw, flt))
            rs = "same" if got["L1new"][0] == got["ROLES"][0] else "DIFF"
            fs = "same" if got["L1new"][1] == got["ROLES"][1] else "DIFF"
            f.write("%s\t%s\t%s\t%s\tpair\traw %s\tfiltered %s\n" % (arm, bid, n, stage(n), rs, fs))
            n_files += 1; n_raw += rs == "same"; n_flt += fs == "same"
print("%s: %d file pairs, raw same %d, filtered same %d" % (arm, n_files, n_raw, n_flt))
