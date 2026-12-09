"""PCBR_SNAP_FINAL post hoc (gate POLICY v1.1 §1 "Post-hoc trims"): one stored board's final sign-off -> the snap plan
(KiCad's track_dangling items of that sign-off) -> signoff.signoff, through pipeline._snap_final itself (the function an
arm runs in S6 after the trim: the same plan step, routes edit, room rule, sign-offs, keep rule, per-item fallback and
put-back), in a NEW work dir. The stored work dir is read only.

  PCBR_SNAP_FINAL=1 <the stored run's env> python -I -B py/snap_resign.py <src_wd> <dst_wd> [--pcbr <pinned pcbr>]
        [--orig <input .kicad_pcb>] [--judge-dir <dir>] [--ignore-room]

--pcbr: the trim pass after the first kept round (`pcbr trimfinal`, as an arm's S6 runs it; it reads PCBR_DRCFIX,
  PCBR_DRCFIX_CN, PCBR_FILL_HOLEKO and PCBR_S5_KEEPNECK from the env); none given: no trim pass (recorded).

<src_wd>: the stored run's <set>/boards/<id> with board.pcbr, opt.routes (S6's final), bare.kicad_pcb, row.json and
  the sign-off of opt.routes: out.kicad_pcb, out_stats.json, drc\\drc.json (apply.json when present). Only these are
  read; they are copied to <dst_wd>.
<dst_wd>: refused when it exists. Afterwards it holds snap_plan.json, opt_sn.routes (the last attempt), the sign-off
  files of the board as kept, row_sn.json and snap_resign.json. Kept (row_sn.json "s6_snap".kept true): opt.routes is
  the edited file (the stored one is opt_sn_pre.routes) and row_sn.json the stored row updated with the last kept
  sign-off's fields: the variant's row. Not kept, or no sign-off: row_sn.json is the stored row plus "s6_snap".
Env: the caller's; KiCad as for a run (kicad_env / kicad_step). pcbr runs only for the trim pass.
--orig: default the stored row's "orig". --judge-dir: default ingest.judge_dir_for(<src_wd>) (<set>/judge/<id>).
--ignore-room: the room rule is not applied (recorded as room_ignored); off by default: the arm's rule.
Exit 0: a sign-off ran (kept or not). 2: no sign-off (no track_dangling, nothing to snap, no room, a failure that
_snap_final records). 1: refused before anything ran.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pipeline as P  # noqa: E402

FILES = ("board.pcbr", "opt.routes", "bare.kicad_pcb", "row.json", "out.kicad_pcb", "out_stats.json",
         os.path.join("drc", "drc.json"))
OPTIONAL = ("apply.json",)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("src_wd")
    ap.add_argument("dst_wd")
    ap.add_argument("--orig")
    ap.add_argument("--judge-dir")
    ap.add_argument("--pcbr", help="the pinned pcbr for the trim pass after the first kept round (none: no trim pass)")
    ap.add_argument("--where", default="S6 snap_resign")
    ap.add_argument("--ignore-room", action="store_true")
    a = ap.parse_args(argv)
    t_start = time.time()
    if not P._snap_final_on():
        print("REFUSE: PCBR_SNAP_FINAL=1 is not set (the stored run's env + this key)")
        return 1
    src, dst = os.path.abspath(a.src_wd), os.path.abspath(a.dst_wd)
    if os.path.exists(dst):
        print("REFUSE: %s exists" % dst)
        return 1
    miss = [n for n in FILES if not os.path.isfile(os.path.join(src, n))]
    if miss:
        print("REFUSE: missing %s" % ["%s/%s" % (src, n) for n in miss])
        return 1
    os.makedirs(os.path.join(dst, "drc"))
    names = list(FILES) + [n for n in OPTIONAL if os.path.isfile(os.path.join(src, n))]
    for n in names:
        shutil.copy2(os.path.join(src, n), os.path.join(dst, n))
    with open(os.path.join(dst, "row.json"), encoding="utf-8") as f:
        row = json.load(f)
    if row.get("unconnected") is None or row.get("error"):
        print("REFUSE: the stored row has no sign-off result (unconnected %r, error %r)" % (row.get("unconnected"), row.get("error")))
        return 1
    orig = os.path.abspath(a.orig or row["orig"])
    if a.judge_dir:
        jd = os.path.abspath(a.judge_dir)
    else:
        import ingest
        jd = ingest.judge_dir_for(src)
    if a.ignore_room:
        real_wall = P._stitch_wall

        def wall(r, t, s):
            w = real_wall(r, t, s)
            w["room"] = lambda: float("inf")
            return w
        P._stitch_wall = wall
    log = []
    sha_in = {n: _sha256(os.path.join(dst, n)) for n in names}
    pcbr = os.path.abspath(a.pcbr) if a.pcbr else None
    if pcbr and not os.path.isfile(pcbr):
        print("REFUSE: missing %s" % pcbr)
        return 1
    row2, rec = P._snap_final(dst, orig, os.path.join(dst, "board.pcbr"), row, log, jd, a.where, t_start, pcbr=pcbr)
    rec["room_ignored"] = bool(a.ignore_room)
    row2["s6_snap"] = rec
    with open(os.path.join(dst, "row_sn.json"), "w", encoding="utf-8") as f:
        json.dump(row2, f, indent=1)
    info = {"src_wd": src, "dst_wd": dst, "orig": orig, "judge_dir": jd, "pcbr": pcbr,
            "pcbr_sha256": _sha256(pcbr) if pcbr else None, "router_calls": log,
            "snap_resign_sha256": _sha256(os.path.abspath(__file__)), "pipeline_sha256": _sha256(P.__file__),
            "snap_final_sha256": _sha256(os.path.join(HERE, "snap_final.py")), "inputs_sha256": sha_in,
            "snap_final_env": os.environ.get("PCBR_SNAP_FINAL"), "s6_snap": rec, "seconds": round(time.time() - t_start, 2)}
    with open(os.path.join(dst, "snap_resign.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    signed = bool(rec.get("signs"))
    print("RESULT snap_resign %s kept=%s why=%s rounds %d signs %s snap_moved %s short_dropped %s stub_dropped %s dead_dropped %s "
          "trimfinal tracks %s vias %s; U %s -> %s track_dangling %s -> %s route_errs %s -> %s s=%.1f" % (
              os.path.basename(src), rec.get("kept"), rec.get("why"), len(rec.get("rounds") or []), rec.get("signs"),
              rec.get("snap_moved"), rec.get("short_dropped"), rec.get("stub_dropped"), rec.get("dead_dropped"),
              rec.get("trimfinal_tracks"), rec.get("trimfinal_vias"), row.get("unconnected"), row2.get("unconnected"),
              rec.get("dangling_in"), P._dangling_count(row2), P._route_errs(row), P._route_errs(row2), time.time() - t_start))
    return 0 if signed else 2


if __name__ == "__main__":
    sys.exit(main())
