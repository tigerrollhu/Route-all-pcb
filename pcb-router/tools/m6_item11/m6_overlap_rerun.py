"""M6 item 11 rev 3 step 1: the overlap rerun rule (spec results\\M6\\ITEM11_STEP1_SPEC.md, coordinator 11-15 ~22:52).

  venv python m6_overlap_rerun.py [--from 22:38:58] [--to 22:50:00] [--write]

Labelled: every job of R\\queue\\queue.log whose window (start line .. rc line, same day) meets [from, to]. A labelled
run job (18100-18219) is rerun once, alone, into <run>_r2 when its S3 work-seconds summed over levels are >= 228 or an
S3 level ran to >= 0.95 x its own --time-limit (S3's last deadline; arm S: the group's share). --write writes the rerun
jobs as R\\queue\\182NN_a1_<run>_r2.job (N from 50; after the 120 runs, before the SOLO probe 18300-18305), the same
command as the original with -Out <run>_r2, and R\\alone\\overlap_reruns.json.
"""
import argparse
import glob
import json
import os
import re

R = r"C:\Users\notin\pcb-route-data\runs\m6"
Q = os.path.join(R, "queue")
LN = re.compile(r"^(\d\d:\d\d:\d\d) job (\S+)\.job (start|rc=(-?\d+))")


def secs(t):
    h, m, s = (int(x) for x in t.split(":"))
    return h * 3600 + m * 60 + s


def stat(p):
    out = {}
    for ln in open(p, encoding="ascii", errors="replace"):
        if ln.startswith("STAT "):
            t = ln.split()
            if len(t) >= 3:
                out[t[1]] = t[2]
    return out


def limit_of(log):
    first = open(log, encoding="utf-8", errors="replace").readline()
    m = re.search(r"--time-limit (\S+)", first)
    return float(m.group(1)) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="t0", default="22:38:58")
    ap.add_argument("--to", dest="t1", default="22:50:00")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    t0, t1 = secs(a.t0), secs(a.t1)
    win = {}
    for ln in open(os.path.join(Q, "queue.log"), encoding="utf-8-sig", errors="replace"):
        m = LN.match(ln.strip())
        if not m or not m.group(2).startswith(("181", "182")):
            continue
        n = m.group(2)
        if m.group(3) == "start":
            win[n] = [m.group(1), None, None]
        elif n in win:
            win[n][1], win[n][2] = m.group(1), int(m.group(4))
    jobs = {j["name"]: j for j in json.load(open(os.path.join(R, "alone", "jobs.json"), encoding="utf-8"))}
    rows, reruns = [], []
    for n, (s, e, rc) in sorted(win.items()):
        if not (secs(s) <= t1 and (e is None or secs(e) >= t0)):
            continue
        j = jobs.get(n)
        if not j or j.get("kind") != "run":
            continue
        d = j["out"]
        lv = []
        for p in sorted(glob.glob(os.path.join(d, "s3_*.routes"))):
            if os.path.basename(p).startswith("s3_p"):
                continue
            st = stat(p)
            lim = limit_of(p[:-len(".routes")] + ".log")
            lv.append({"file": os.path.basename(p), "work_s": float(st.get("seconds_work", "nan")), "limit": lim,
                       "at_deadline": bool(lim) and float(st.get("seconds_work", 0)) >= 0.95 * lim, "backstop": st.get("backstop")})
        work = round(sum(x["work_s"] for x in lv), 3)
        rr = work >= 228.0 or any(x["at_deadline"] for x in lv)
        row = {"job": n, "window": [s, e], "rc": rc, "out": d, "work_s": work, "levels": lv, "rerun": rr,
               "label": "overlapped director's agent Python, 22:39-22:49 PT"}
        rows.append(row)
        print("%s %s-%s rc=%s work=%.1f levels=%s -> %s" % (n, s, e, rc, work,
              [(x["file"], round(x["work_s"], 1), x["limit"], x["at_deadline"]) for x in lv], "RERUN" if rr else "label only"))
        if rr:
            reruns.append((n, j))
    print("%d labelled, %d to rerun" % (len(rows), len(reruns)))
    if a.write:
        out = []
        for i, (n, j) in enumerate(reruns):
            name = "%d_a1_%s_r2" % (18250 + i, os.path.basename(j["out"]))
            o2 = j["out"] + "_r2"
            cmd = j["cmd"].replace("-Out '%s'" % j["out"], "-Out '%s'" % o2)
            if cmd == j["cmd"]:
                raise SystemExit("could not set -Out for " + n)
            for x in (".hold", ".job", ".done"):
                if os.path.exists(os.path.join(Q, name + x)):
                    raise SystemExit("exists: " + name + x)
            with open(os.path.join(Q, name + ".job"), "w", encoding="ascii", newline="\r\n") as f:
                f.write(cmd + "\n")
            out.append(dict(j, name=name, cmd=cmd, out=o2, rerun_of=n))
            print("queued", name)
        with open(os.path.join(R, "alone", "overlap_reruns.json"), "w", encoding="utf-8") as f:
            json.dump({"from": a.t0, "to": a.t1, "labelled": rows, "reruns": out}, f, indent=1)


if __name__ == "__main__":
    main()
