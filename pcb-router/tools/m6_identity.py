"""M6 off-identity check (item 11, coordinator 11-15: every switch byte-identical when off): compares a run dir of
the members-first stage with a reference run dir, file by file.

  venv python m6_identity.py <ref_dir> <dir> [<ref_dir> <dir> ...] [--files a,b,...]

Stage files (default): room.txt, tuned.routes, frozen.routes, members.routes, members_raw.routes, s3_<k>.routes,
tune_report.txt, the four eval reports, groupstage.txt, board_s3.pcbr, pre_s3.routes, only_<k>.txt,
tune_groups(_s4).txt, apply_tuned.json. A file is "bytes" when byte-identical, "timing" when it differs only in
timing lines (routes: `STAT <..>seconds|wall|work..` and `STAT attempt_<k>`; reports: the `seconds=` field of
RESULT lines), else "DIFF" with the first differing lines. Files missing on both sides are skipped.

  venv python m6_identity.py --tvo <ref_dir> <dir> [...]

--tvo (item 11 revision 3 step 1, the replays; check D19 / D23): routes files only, and in each only the track, via
and open records (lines starting `T `, `V `, `OPEN `), in file order. Default files: s3_<k>.routes (every level),
members_raw.routes, members.routes, tuned.routes, frozen.routes. A file is "tvo" when those lines are equal (the rest,
e.g. `STAT switched_at 0`, which PCBR_BIG=0 does not print, is not compared), else "DIFF" with the first differing
lines and the counts.
"""
import argparse
import glob
import os
import re
import sys

DEFAULT = ["room.txt", "tuned.routes", "frozen.routes", "members.routes", "members_raw.routes", "tune_report.txt",
           "eval_members.txt", "eval_members_s4.txt", "eval_tuned.txt", "eval_tuned_s4.txt", "groupstage.txt",
           "board_s3.pcbr", "pre_s3.routes", "tune_groups.txt", "tune_groups_s4.txt", "apply_tuned.json", "check_tuned.txt"]
TIMING = re.compile(r"^STAT (\S*(seconds|wall|work)\S*|attempt_\d+) ")
TVO_FILES = ["members_raw.routes", "members.routes", "tuned.routes", "frozen.routes"]
TVO = ("T ", "V ", "OPEN ")


def tvo_lines(p):
    return [ln for ln in open(p, encoding="ascii", errors="replace").read().splitlines() if ln.startswith(TVO)]


def compare_tvo(a, b, files):
    res = {}
    for f in files:
        pa, pb = os.path.join(a, f), os.path.join(b, f)
        if not os.path.exists(pa) and not os.path.exists(pb):
            continue
        if not (os.path.exists(pa) and os.path.exists(pb)):
            res[f] = ("DIFF", ["missing on one side"])
            continue
        la, lb = tvo_lines(pa), tvo_lines(pb)
        if la == lb:
            res[f] = ("tvo", ["%d T/V/OPEN lines" % len(la)])
        else:
            d = [("< " + x[:140], "> " + y[:140]) for x, y in zip(la, lb) if x != y][:3]
            res[f] = ("DIFF", d + ["T/V/OPEN lines %d / %d" % (len(la), len(lb))])
    return res


def norm(lines):
    out = []
    for ln in lines:
        if TIMING.match(ln):
            continue
        out.append(re.sub(r"\bseconds=\S+", "seconds=-", ln) if ln.startswith("RESULT") else ln)
    return out


def compare(a, b, files):
    res = {}
    for f in files:
        pa, pb = os.path.join(a, f), os.path.join(b, f)
        if not os.path.exists(pa) and not os.path.exists(pb):
            continue
        if not (os.path.exists(pa) and os.path.exists(pb)):
            res[f] = ("DIFF", ["missing on one side"])
            continue
        ba, bb = open(pa, "rb").read(), open(pb, "rb").read()
        if ba == bb:
            res[f] = ("bytes", [])
            continue
        la = norm(ba.decode("utf-8", "replace").splitlines())
        lb = norm(bb.decode("utf-8", "replace").splitlines())
        if la == lb:
            res[f] = ("timing", [])
        else:
            d = [("< " + x[:140], "> " + y[:140]) for x, y in zip(la, lb) if x != y][:3]
            res[f] = ("DIFF", d or ["line count %d / %d" % (len(la), len(lb))])
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--files", default="")
    ap.add_argument("--tvo", action="store_true", help="routes files, T / V / OPEN lines only (replays, check D19)")
    a = ap.parse_args()
    if len(a.dirs) % 2:
        raise SystemExit("give <ref_dir> <dir> pairs")
    if a.tvo:
        total = {"tvo": 0, "DIFF": 0}
        for i in range(0, len(a.dirs), 2):
            r, d = a.dirs[i], a.dirs[i + 1]
            files = [x for x in a.files.split(",") if x] or sorted(
                set(os.path.basename(p) for p in glob.glob(os.path.join(r, "s3_*.routes")))
                - set(os.path.basename(p) for p in glob.glob(os.path.join(r, "s3_p*")))) + TVO_FILES
            res = compare_tvo(r, d, files)
            for k, (v, _) in res.items():
                total[v] += 1
            print("%s vs %s: %d routes files, T/V/OPEN equal %d, DIFF %d" % (
                os.path.basename(r), d, len(res), sum(1 for v in res.values() if v[0] == "tvo"), sum(1 for v in res.values() if v[0] == "DIFF")))
            for k, (v, det) in res.items():
                print("   %s %s %s" % (v, k, det))
        print("TOTAL %s" % total)
        return 1 if total["DIFF"] else 0
    total = {"bytes": 0, "timing": 0, "DIFF": 0}
    for i in range(0, len(a.dirs), 2):
        r, d = a.dirs[i], a.dirs[i + 1]
        files = [x for x in a.files.split(",") if x] or DEFAULT + sorted(
            set(os.path.basename(p) for p in glob.glob(os.path.join(r, "s3_*.routes")) + glob.glob(os.path.join(r, "only_*.txt")))
            - set(os.path.basename(p) for p in glob.glob(os.path.join(r, "s3_p*"))))
        res = compare(r, d, files)
        for k, (v, _) in res.items():
            total[v] += 1
        bad = {k: v for k, v in res.items() if v[0] == "DIFF"}
        print("%s vs %s: %d files, bytes %d, timing-only %d, DIFF %d" % (
            os.path.basename(r), d, len(res), sum(1 for v in res.values() if v[0] == "bytes"),
            sum(1 for v in res.values() if v[0] == "timing"), len(bad)))
        for k, (_, det) in bad.items():
            print("   DIFF %s %s" % (k, det))
    print("TOTAL %s" % total)
    return 1 if total["DIFF"] else 0


if __name__ == "__main__":
    sys.exit(main())
