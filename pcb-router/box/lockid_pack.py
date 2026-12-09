"""Pack the judge-lock identity test for an independent re-check on the PC (owner G; coordinator 11-15). Small: no
board.pcbr. For each board of the run (own and shared), both sides:
  stored/<set>/<id>/row.json            L0's stored row (rows.jsonl line)
  stored/<set>/<id>/fab_floor.json      L0's judge/<id>/fab_floor/fab_floor.json
  stored/<set>/<id>/human_stats.json    judge/<id>/human_stats.json (bench.evaluate_row's human side; copied unchanged)
  new/<mode>/<set>/<id>/row.json        the rejudged row (row_lockid.json)
  new/<mode>/<set>/<id>/fab_floor.json  the rejudged fab_floor.json
  results/<mode>/<set>__<id>.json       lockid.py's comparison (verdict_stored / verdict_new, diffs, classes)
judge_x scratch, both sides (stored/<set>/<id>/judge_x/..., new/<mode>/<set>/<id>/judge_x/...): every judge_x JSON
holding board_pcbr_hash or board_neck_hash on the boards whose hashes differ, and ours/drc.json of the boards with a
DRC difference (lockid_cls: 0677, 0678 both sets, 0665, 0601), in every mode they ran in. Also the run's CONFIG.txt,
ENV.txt, ids.txt, shared.txt, runs.jsonl, LOCKID.*, LOCKID_CLASSES.*, each L0 set's set.json, the one-board start check's
JUDGE_LOCK.txt and judgecfg CONFIG.txt, and the scripts (lockid.py, lockid_cls.py, lockid_go2.sh, start_lock.sh,
lockstart_test.sh, this file). MANIFEST.txt = sha256 size path of every file.

  python3 lockid_pack.py <lockid out dir> <stage dir> [--sets-root /root/pcbr/data/runs/box]
"""
import glob
import hashlib
import json
import os
import shutil
import sys


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def put(src, dst):
    if os.path.isfile(src):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        return True
    return False


def main(argv):
    out, st = os.path.abspath(argv[1]), os.path.abspath(argv[2])
    root = argv[argv.index("--sets-root") + 1] if "--sets-root" in argv else "/root/pcbr/data/runs/box"
    if os.path.exists(st):
        raise SystemExit("exists " + st)
    os.makedirs(st)
    missing = []
    sets_seen = set()
    for mode in ("own", "shared"):
        for rp in sorted(glob.glob(os.path.join(out, mode, "results", "*.json"))):
            r = json.load(open(rp, encoding="utf-8"))
            sname, bid = r["set"], r["id"]
            sdir = os.path.join(root, sname)
            sets_seen.add(sname)
            put(rp, os.path.join(st, "results", mode, os.path.basename(rp)))
            so = os.path.join(st, "stored", sname, bid)
            if not os.path.exists(os.path.join(so, "row.json")):
                row = None
                for ln in open(os.path.join(sdir, "rows.jsonl"), encoding="utf-8"):
                    if ln.strip():
                        x = json.loads(ln)
                        if x["id"] == bid:
                            row = x
                os.makedirs(so, exist_ok=True)
                with open(os.path.join(so, "row.json"), "w", encoding="utf-8") as f:
                    json.dump(row, f, indent=1)
                for src, name in ((os.path.join(sdir, "judge", bid, "fab_floor", "fab_floor.json"), "fab_floor.json"),
                                  (os.path.join(sdir, "judge", bid, "human_stats.json"), "human_stats.json")):
                    if not put(src, os.path.join(so, name)):
                        missing.append(src)
            sn = os.path.join(st, "new", mode, sname, bid)
            cd = os.path.join(out, mode, sname)
            for src, name in ((os.path.join(cd, "boards", bid, "row_lockid.json"), "row.json"),
                              (os.path.join(cd, "judge", bid, "fab_floor", "fab_floor.json"), "fab_floor.json")):
                if not put(src, os.path.join(sn, name)):
                    missing.append(src)
            # judge_x scratch named by the classes
            jx = r.get("judge_x_diff") or []
            want = set()
            for d in jx:
                n = d.split(" ", 1)[0]
                if n.endswith(".json") and ("_hash" in d.split(":", 1)[0] or os.path.basename(n) == "drc.json"):
                    want.add(n)
            for n in sorted(want):
                for src, dst in ((os.path.join(sdir, "judge", bid, "judge_x", n), os.path.join(so, "judge_x", n)),
                                 (os.path.join(cd, "judge", bid, "judge_x", n), os.path.join(sn, "judge_x", n))):
                    if not os.path.exists(dst) and not put(src, dst):
                        missing.append(src)
    for n in ("CONFIG.txt", "ENV.txt", "ids.txt", "shared.txt", "runs.jsonl", "run.log", "LOCKID.md", "LOCKID.json",
              "LOCKID_CLASSES.md", "LOCKID_CLASSES.json"):
        if not put(os.path.join(out, n), os.path.join(st, "run", n)):
            missing.append(n)
    for s in sorted(sets_seen):
        put(os.path.join(root, s, "set.json"), os.path.join(st, "sets", s, "set.json"))
    for p in glob.glob(os.path.join(root, "lockstart_test_*", "JUDGE_LOCK.txt")):
        put(p, os.path.join(st, "start_check", os.path.basename(os.path.dirname(p)), "JUDGE_LOCK.txt"))
    for p in glob.glob(os.path.join(root, "judgecfg", "*", "CONFIG.txt")):
        put(p, os.path.join(st, "start_check", "judgecfg", os.path.basename(os.path.dirname(p)), "CONFIG.txt"))
    for p in ("/root/pcbr/tmp/lockstart_test.out", "/root/pcbr/tmp/lockstart_test/ENV.txt"):
        put(p, os.path.join(st, "start_check", os.path.basename(p)))
    for p in ("/root/pcbr/tmp/lockid.py", "/root/pcbr/tmp/lockid_cls.py", "/root/pcbr/tmp/lockid_go2.sh",
              "/root/pcbr/tmp/start_lock.sh", "/root/pcbr/tmp/lockstart_test.sh", os.path.abspath(__file__)):
        if not put(p, os.path.join(st, "scripts", os.path.basename(p))):
            missing.append(p)
    lines = []
    for dp, dns, fns in os.walk(st):
        dns.sort()
        for fn in sorted(fns):
            p = os.path.join(dp, fn)
            lines.append("%s %d %s" % (sha(p), os.path.getsize(p), os.path.relpath(p, st)))
    with open(os.path.join(st, "MANIFEST.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
        if missing:
            f.write("MISSING:\n" + "\n".join(missing) + "\n")
    print(len(lines), "files", sum(int(x.split(" ")[1]) for x in lines), "bytes; missing", missing)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
