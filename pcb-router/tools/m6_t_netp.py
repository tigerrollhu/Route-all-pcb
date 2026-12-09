"""T-NETP (TUNE_ROOM_DECISION.md §2 tests; owner M6): the assisted harness with NETP fields 2 and 3 at -1, against
batch10. Label: "assisted: critical nets pre-routed" (the harness tunes on the human's copper).

  venv python m6_t_netp.py <out_root> --exe <m6drv.exe> [--boards H01,H07,H13] [--b10 <batch10 root>]

Per board: router\\py\\tune_m6.py <H> <out_root>\\<H> --exe <exe> --stages prep,untune,tune (reservations on, the
harness default; PCBR_HUMAN_REF unset, so tune.rs takes NETP spacing / amplitude as -1 and its own constants apply).
board_len.pcbr is copied from batch10 (same board.pcbr; it saves the KiCad load). The KiCad judge is the box's (G)
or tune_m6.py --stages apply,judge; this script reads the tuner's own evaluation (VERDICT lines, equal to KiCad's on
every board in batch8-10) and compares, per rule, against batch10's tune_report.txt. Writes <out_root>\\t_netp.json.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARN = os.path.join(ROOT, "router", "py", "tune_m6.py")
B10 = r"C:\Users\notin\pcb-route-data\runs\m6\b7"


def verdicts(rep):
    out = {}
    for ln in open(rep, encoding="ascii", errors="replace"):
        t = ln.split()
        if t and t[0] == "VERDICT":
            out[t[3]] = int(t[5].split("=")[1])
    return out


def shortfall(rep):
    """Total shortfall below the hard minimum over the TUNE lines' q entries (mm) and the nets short."""
    tot, nets = 0.0, 0
    for ln in open(rep, encoding="ascii", errors="replace"):
        t = ln.split()
        if not t or t[0] != "TUNE":
            continue
        s = 0.0
        for x in t[3:]:
            if x.startswith("q="):
                f = x[2:].split(":")
                if len(f) >= 5 and "NaN" not in (f[3], f[4]):
                    s = max(s, float(f[3]) - float(f[4]))
        if s > 1000:
            tot += s
            nets += 1
    return round(tot * 1e-6, 3), nets


def main():
    if os.name == "nt":  # PC-sharing rule 11-15: light job, BelowNormal (children inherit)
        import ctypes
        k = ctypes.windll.kernel32
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000)
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--exe", required=True)
    ap.add_argument("--boards", default="H01,H07,H13")
    ap.add_argument("--b10", default=B10)
    a = ap.parse_args()
    rows = []
    for h in a.boards.split(","):
        od = os.path.join(a.root, h)
        os.makedirs(od, exist_ok=True)
        shutil.copy2(os.path.join(a.b10, h, "board_len.pcbr"), os.path.join(od, "board_len.pcbr"))
        env = {k: v for k, v in os.environ.items() if k not in ("PCBR_HUMAN_REF", "PCBR_TUNE_RESERVE", "PCBR_TUNE_PAIRS", "PCBR_TUNE_ROOM")}
        env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
        p = subprocess.run([sys.executable, HARN, h, od, "--exe", a.exe, "--stages", "prep,untune,tune"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", env=env)
        if p.returncode != 0:
            raise RuntimeError("%s harness rc=%s %s" % (h, p.returncode, (p.stdout + p.stderr)[-800:]))
        v1 = verdicts(os.path.join(od, "tune_report.txt"))
        v0 = verdicts(os.path.join(a.b10, h, "tune_report.txt"))
        s1, n1 = shortfall(os.path.join(od, "tune_report.txt"))
        s0, n0 = shortfall(os.path.join(a.b10, h, "tune_report.txt"))
        netp = [l for l in open(os.path.join(od, "tune_groups.txt"), encoding="ascii") if l.startswith("NETP ")]
        same = {f: open(os.path.join(od, f), "rb").read() == open(os.path.join(a.b10, h, f), "rb").read()
                for f in ("tune_groups.txt", "untuned.routes", "reserve.txt", "tuned.routes")}
        with open(os.path.join(od, "m6_row.json"), encoding="utf-8") as f:
            mr = json.load(f)
        r = {"board": h, "rules": len(v1), "clean_eval": sum(1 for x in v1.values() if x == 0),
             "clean_eval_b10": sum(1 for x in v0.values() if x == 0),
             "changed_rules": {k: [v0.get(k), v1.get(k)] for k in sorted(set(v0) | set(v1)) if v0.get(k) != v1.get(k)},
             "shortfall_mm": s1, "short_nets": n1, "shortfall_mm_b10": s0, "short_nets_b10": n0,
             "netp_human_values_in_file": sum(1 for l in netp if l.split()[2] != "-1" or l.split()[3] != "-1"),
             "identical_to_b10": same, "added_mm": mr.get("added_mm"), "times_s": mr.get("times_s"),
             "tune_result": mr.get("tune_result")}
        rows.append(r)
        print("%s clean_eval %d/%d (b10 %d) shortfall %.2f mm on %d nets (b10 %.2f on %d) changed=%s identical=%s" % (
            h, r["clean_eval"], r["rules"], r["clean_eval_b10"], s1, n1, s0, n0, r["changed_rules"], same))
    with open(os.path.join(a.root, "t_netp.json"), "w", encoding="utf-8") as f:
        json.dump({"exe": a.exe, "label": "assisted: critical nets pre-routed", "boards": rows}, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
