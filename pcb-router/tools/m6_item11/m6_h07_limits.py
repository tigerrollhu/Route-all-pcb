"""M6 item 11 step 4: wall-limit check of the H07 runs (coordinator 11-15, overlap with pcb-place on the PC).

  venv python m6_h07_limits.py [--root C:\\Users\\notin\\pcb-route-data\\runs\\m6\\s4] [--runs H07_s0_off,...]

Per run dir:
- every S3 routes file the step-4 run made itself (round_<k>\\s3_p<p>_<l>.routes): STAT backstop, time_cut (absent =
  not printed), seconds_work against the --time-limit in its log's command line;
- the round-0 S3 routes copied from step 0 (s3_<l>.routes; made in step 0, not in this run), the same fields, apart;
- every S4 call (`pcbr tune tune`, tune*.log in the run dir and round_<k>): its RESULT seconds against --time-limit;
- the run's window: first and last file time (PT, the PC clock), and the error files that are not empty.
"""
import argparse
import glob
import os
import re
import time


def stat_fields(p):
    out = {}
    for ln in open(p, encoding="ascii", errors="replace"):
        if ln.startswith("STAT "):
            t = ln.split()
            if len(t) >= 3 and t[1] in ("backstop", "time_cut", "seconds_work", "clock", "seconds_wall"):
                out[t[1]] = t[2]
    return out


def limit_of(log):
    if not os.path.exists(log):
        return None
    first = open(log, encoding="utf-8", errors="replace").readline()
    m = re.search(r"--time-limit (\S+)", first)
    return float(m.group(1)) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=r"C:\Users\notin\pcb-route-data\runs\m6\s4")
    ap.add_argument("--runs", default="")
    a = ap.parse_args()
    runs = [x for x in a.runs.split(",") if x] or sorted(os.path.basename(p) for p in glob.glob(os.path.join(a.root, "H07_s*_*")) if os.path.isdir(p))
    for rn in runs:
        gd = os.path.join(a.root, rn)
        files = [p for p in glob.glob(os.path.join(gd, "**", "*"), recursive=True) if os.path.isfile(p)]
        if not files:
            print("%s: not started" % rn)
            continue
        t0 = min(os.path.getctime(p) for p in files)
        t1 = max(os.path.getmtime(p) for p in files)
        own, hit = [], []
        for p in sorted(glob.glob(os.path.join(gd, "round_*", "s3_p*_*.routes"))):
            f = stat_fields(p)
            lim = limit_of(p[:-len(".routes")] + ".log")
            sw = float(f.get("seconds_work", "nan"))
            own.append((os.path.relpath(p, gd), f.get("backstop"), f.get("time_cut", "-"), sw, lim))
            if f.get("backstop") not in ("0", None) or f.get("time_cut", "0") not in ("0",) or (lim and sw >= 0.95 * lim):
                hit.append(os.path.relpath(p, gd))
        copied = []
        for p in sorted(glob.glob(os.path.join(gd, "s3_*.routes"))):
            f = stat_fields(p)
            copied.append((os.path.basename(p), f.get("backstop"), f.get("time_cut", "-"), f.get("seconds_work")))
        s4 = []
        for lg in sorted(glob.glob(os.path.join(gd, "tune*.log")) + glob.glob(os.path.join(gd, "round_*", "tune*.log"))):
            txt = open(lg, encoding="utf-8", errors="replace").read()
            m = re.findall(r"RESULT stage=tune .*seconds=(\S+)", txt)
            lim = limit_of(lg)
            sec = float(m[-1]) if m else None
            s4.append((os.path.relpath(lg, gd), sec, lim))
            if sec is None or (lim and sec >= 0.95 * lim):
                hit.append(os.path.relpath(lg, gd))
        errs = [os.path.relpath(p, gd) for p in files if p.endswith(".err") and os.path.getsize(p) > 0]
        print("%s: window %s - %s PT; own S3 calls %d, max backstop %s, time_cut %s, max seconds_work %.1f (limit %s); "
              "S4 calls %d, max seconds %.1f (limit %s); limit hits %s; non-empty .err %s" % (
                  rn, time.strftime("%H:%M:%S", time.localtime(t0)), time.strftime("%H:%M:%S", time.localtime(t1)), len(own),
                  max([x[1] for x in own] or ["-"]), sorted(set(x[2] for x in own)) or ["-"], max([x[3] for x in own] or [0.0]),
                  sorted(set(x[4] for x in own)) or "-", len(s4), max([x[1] or 0.0 for x in s4] or [0.0]), sorted(set(x[2] for x in s4)),
                  hit or "none", errs or "none"))
        print("   round-0 S3 copied from step 0 (not run here): %s" % copied)


if __name__ == "__main__":
    main()
