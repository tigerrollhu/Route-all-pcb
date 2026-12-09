"""T-M6-1 diagnostic arm (b) (M6; E's request 11-15): the stand-in terminal pads moved onto S3's nearest legal lattice
node, members-first S3 run again. A diagnostic only: the escape's end stays at the slot, so the copper is not joined
between the slot and the moved pad (up to ~75 µm); the read-out is S3's open count.

  venv python m6_snap_arm.py <gf_dir> <access_all.txt> <escape.routes> <out_dir> --pcbr <pcbr.exe> [--threads 2]
                             [--s3-time 240] [--level 1]

<access_all.txt>: `pcbr tune access` on <gf_dir>\\board_s3.pcbr with every pin of only_<level>.txt (SNAP field of the
PINSUM lines). Only the stand-in pads (ids from the board's own pad count up) are moved; their copper disc moves with
them. Writes board_s3_snap.pcbr, pre_snap.routes (the escapes with that copy's hash), s3_snap.routes, snap_arm.json.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "router", "py"))
import groups_first  # noqa: E402
import pcbr_io  # noqa: E402


def main():
    if os.name == "nt":  # PC-sharing rule 11-15: light job, BelowNormal (children inherit)
        import ctypes
        k = ctypes.windll.kernel32
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)
    ap = argparse.ArgumentParser()
    ap.add_argument("gf_dir")
    ap.add_argument("access")
    ap.add_argument("escapes")
    ap.add_argument("out_dir")
    ap.add_argument("--pcbr", required=True)
    ap.add_argument("--threads", default="2")
    ap.add_argument("--s3-time", default="240")
    ap.add_argument("--level", type=int, default=1)
    ap.add_argument("--control", action="store_true", help="move nothing (the same run on the unmoved stand-in pads)")
    a = ap.parse_args()
    gd, od = os.path.abspath(a.gf_dir), os.path.abspath(a.out_dir)
    os.makedirs(od, exist_ok=True)
    gf = json.load(open(os.path.join(gd, "groups_first.json"), encoding="utf-8"))
    npads = len(pcbr_io.read_board(os.path.join(gf["board_dir"], "board.pcbr"))["pads"])
    snap = {}
    for ln in open(a.access, encoding="ascii", errors="replace"):
        t = ln.split()
        if t and t[0] == "PINSUM" and "snap" in t:
            i = t.index("snap")
            if t[i + 1] != "-" and not a.control:
                snap[int(t[4])] = (int(t[i + 1]), int(t[i + 2]), float(t[i + 4]))
    src = os.path.join(gd, "board_s3.pcbr")
    lines = open(src, encoding="ascii").read().split("\n")
    moved = []
    for i, ln in enumerate(lines):
        t = ln.split()
        if not t:
            continue
        if t[0] == "PAD" and int(t[1]) >= npads and int(t[1]) in snap:
            x, y, d = snap[int(t[1])]
            t[5], t[6] = str(x), str(y)
            lines[i] = " ".join(t)
            moved.append((int(t[1]), d))
        elif t[0] == "CU" and t[1] == "P" and int(t[2]) >= npads and int(t[2]) in snap and t[7] == "C":
            x, y, _ = snap[int(t[2])]
            t[8], t[9] = str(x), str(y)
            lines[i] = " ".join(t)
    sb = os.path.join(od, "board_s3_snap.pcbr")
    with open(sb, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(lines))
    pre = os.path.join(od, "pre_snap.routes")
    shutil.copy(a.escapes, pre)
    groups_first.set_source(pre, pcbr_io.fnv1a64_file(sb))
    only = os.path.join(gd, "only_%d.txt" % a.level)
    out = os.path.join(od, "s3_snap.routes")
    env = {k: v for k, v in os.environ.items() if k not in ("PCBR_HUMAN_REF", "PCBR_TUNE_RESERVE", "PCBR_TUNE_PAIRS", "PCBR_TUNE_ROOM")}
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", PCBR_ONLY=only)
    rc, res, dt = groups_first.run([a.pcbr, "detail", sb, out, "--threads", a.threads, "--time-limit", a.s3_time, "--pre", pre],
                                   os.path.join(od, "s3_snap.log"), env=env, timeout=int(float(a.s3_time) * 10 + 300))
    r = pcbr_io.read_routes(out)
    b = pcbr_io.read_board(os.path.join(gf["board_dir"], "board.pcbr"))
    opens = sorted((b["nets"][n]["name"], why) for n, why in r["open"])
    warn = "made for another board" in open(os.path.join(od, "s3_snap.log"), encoding="utf-8", errors="replace").read()
    res_j = {"gf_dir": gd, "arm": "control" if a.control else "snap", "pcbr": a.pcbr, "threads": a.threads, "s3_time": a.s3_time, "moved_pads": len(moved),
             "moved_max_um": max([d for _, d in moved] + [0]), "moved_zero": sum(1 for _, d in moved if d == 0),
             "opens": opens, "open_count": len(opens), "round0_opens": gf.get("members_open"), "result": res, "s": dt,
             "source_warning": warn}
    with open(os.path.join(od, "snap_arm.json"), "w", encoding="utf-8") as f:
        json.dump(res_j, f, indent=1)
    print(json.dumps(res_j))
    return 0


if __name__ == "__main__":
    sys.exit(main())
