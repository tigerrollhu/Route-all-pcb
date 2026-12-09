"""PCBR_TRIM_FINAL post hoc (gate POLICY v1.1 §1 "Post-hoc trims"): one stored board's final routes -> this tag's
`pcbr trimfinal` -> signoff.signoff, through pipeline._trim_final itself (the function the arm runs as S6's last step:
the same trim call, room rule, sign-off, keep rule and put-back), in a NEW work dir. The stored work dir is read only.

  PCBR_TRIM_FINAL=1 <the stored run's env> python -I -B py/trim_resign.py <src_wd> <dst_wd> --pcbr <pinned pcbr>
        [--orig <input .kicad_pcb>] [--judge-dir <dir>] [--ignore-room]

<src_wd>: the stored run's <set>/boards/<id> with board.pcbr, opt.routes (S6's final: STITCH and the repair loop leave
  their kept routes there), bare.kicad_pcb and row.json. Only these four files are read; they are copied to <dst_wd>.
<dst_wd>: refused when it exists. Afterwards it holds opt_tf.routes (the trim), the sign-off's files of the trimmed
  routes (out.kicad_pcb, out_stats.json, apply.json, drc\\, kicad_steps.jsonl), row_tf.json and trim_resign.json.
  Kept (row_tf.json "s6_trim".kept true): opt.routes is the trimmed file (the stored one is opt_tf_pre.routes), and
  row_tf.json is the stored row updated with the new sign-off's fields: the variant's row, whose out.kicad_pcb k6 and the
  pairs counter then read. Not kept, or no sign-off: row_tf.json is the stored row plus "s6_trim" (why, and the new
  sign-off's U / route errs / drc_by_type under "after" when it ran); there is no variant row.
Env: the caller's (pipeline._env_rust passes it to pcbr): the stored run's env plus PCBR_TRIM_FINAL=1; the trim reads
  PCBR_DRCFIX, PCBR_DRCFIX_CN, PCBR_FILL_HOLEKO and PCBR_S5_KEEPNECK. KiCad as for a run (kicad_env / kicad_step).
--orig: default the stored row's "orig". --judge-dir: default ingest.judge_dir_for(<src_wd>) (<set>/judge/<id>).
--ignore-room: the room rule (STITCH's, HT_TIMEOUT - margins - the stored time_s against a sign-off's worst case) is
  not applied; recorded as room_ignored. Off by default: the arm's rule.
time_s: the stored row's time_s + the trim's seconds (trim + sign-off), as the arm counts them.
Exit 0: a sign-off ran (kept or not; row_tf.json says which). 2: no sign-off (nothing removed, the trim's guard dropped
it, no room, or a failure that _trim_final records). 1: refused before anything ran.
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

FILES = ("board.pcbr", "opt.routes", "bare.kicad_pcb", "row.json")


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
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--orig")
    ap.add_argument("--judge-dir")
    ap.add_argument("--where", default="S6 trim_resign")
    ap.add_argument("--ignore-room", action="store_true")
    a = ap.parse_args(argv)
    t_start = time.time()
    if not P._trim_final_on():
        print("REFUSE: PCBR_TRIM_FINAL=1 is not set (the stored run's env + this key)")
        return 1
    src, dst, pcbr = os.path.abspath(a.src_wd), os.path.abspath(a.dst_wd), os.path.abspath(a.pcbr)
    if os.path.exists(dst):
        print("REFUSE: %s exists" % dst)
        return 1
    miss = [n for n in FILES if not os.path.isfile(os.path.join(src, n))]
    if miss or not os.path.isfile(pcbr):
        print("REFUSE: missing %s" % (["%s/%s" % (src, n) for n in miss] + ([] if os.path.isfile(pcbr) else [pcbr])))
        return 1
    os.makedirs(dst)
    for n in FILES:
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
    sha_in = {n: _sha256(os.path.join(dst, n)) for n in FILES}
    row2, rec = P._trim_final(dst, orig, os.path.join(dst, "board.pcbr"), pcbr, row, log, jd, a.where, t_start)
    rec["room_ignored"] = bool(a.ignore_room)
    row2["s6_trim"] = rec
    with open(os.path.join(dst, "row_tf.json"), "w", encoding="utf-8") as f:
        json.dump(row2, f, indent=1)
    info = {"src_wd": src, "dst_wd": dst, "orig": orig, "judge_dir": jd, "pcbr": pcbr, "pcbr_sha256": _sha256(pcbr),
            "trim_resign_sha256": _sha256(os.path.abspath(__file__)), "pipeline_sha256": _sha256(P.__file__),
            "inputs_sha256": sha_in, "trim_final_env": os.environ.get("PCBR_TRIM_FINAL"), "router_calls": log,
            "s6_trim": rec, "seconds": round(time.time() - t_start, 2)}
    with open(os.path.join(dst, "trim_resign.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    signed = "after" in rec
    print("RESULT trim_resign %s kept=%s why=%s removed tracks %s vias %s islands %s pinned_outline %s U %s -> %s "
          "route_errs %s -> %s s=%.1f" % (
              os.path.basename(src), rec.get("kept"), rec.get("why"), rec.get("tracks"), rec.get("vias"), rec.get("islands"),
              rec.get("pinned_outline"), row.get("unconnected"), (rec.get("after") or {}).get("unconnected"),
              P._route_errs(row), (rec.get("after") or {}).get("route_errs"), time.time() - t_start))
    return 0 if signed else 2


if __name__ == "__main__":
    sys.exit(main())
