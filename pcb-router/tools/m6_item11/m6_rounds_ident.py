"""M6 item 11 step 4: off identity of the band rounds. Compares every file under round_<k>\\ of two members-first run
dirs (and r<k>_tuned.routes, eval_r<k>_tuned.txt, rounds.json beside them) with m6_identity.compare (bytes; timing-only
= STAT seconds/wall/work/attempt lines, RESULT seconds=). Logs (*.log) are listed apart: they carry the command line,
which names each run's own dir.

  venv python m6_rounds_ident.py <ref_dir> <dir>
"""
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import m6_identity  # noqa: E402


def main():
    ref, d = sys.argv[1], sys.argv[2]
    files = sorted(os.path.relpath(p, ref) for p in glob.glob(os.path.join(ref, "round_*", "*")) if os.path.isfile(p))
    files += sorted(os.path.basename(p) for p in glob.glob(os.path.join(ref, "r*_tuned.routes")) + glob.glob(os.path.join(ref, "eval_r*_tuned.txt")))
    logs = [f for f in files if f.endswith(".log")]
    res = m6_identity.compare(ref, d, [f for f in files if not f.endswith(".log")])
    tot = {"bytes": 0, "timing": 0, "DIFF": 0}
    for f, (v, det) in sorted(res.items()):
        tot[v] += 1
        if v == "DIFF":
            print("DIFF %s %s" % (f, det))
    ja = json.load(open(os.path.join(ref, "rounds.json"), encoding="utf-8"))
    jb = json.load(open(os.path.join(d, "rounds.json"), encoding="utf-8"))
    for r in ja["rounds"] + jb["rounds"]:
        r.pop("s", None)
        if "tune_result" in r:
            r["tune_result"] = re.sub(r"seconds=\S+", "seconds=-", r["tune_result"])
    same_json = ja == jb
    print("%s vs %s: %d files, bytes %d, timing-only %d, DIFF %d; rounds.json equal apart from seconds: %s; logs not compared: %d" % (
        os.path.basename(ref), d, len(res), tot["bytes"], tot["timing"], tot["DIFF"], same_json, len(logs)))
    return 1 if tot["DIFF"] or not same_json else 0


if __name__ == "__main__":
    sys.exit(main())
