"""Run run_board.py over every hard-tier board as its KiCad 9 conversion appears (sequential,
one KiCad process at a time). Boards whose ref_table row is missing or carries an error are
retried until --hours elapse.

  venv\\Scripts\\python.exe batch.py [--hours 10] [--only slug,slug]
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_board as RB  # noqa: E402
import mdwriter  # noqa: E402

MAN = r"D:\fuether\pcb-route\hardtier\manifest.json"
# negative tests run right after these boards (same process chain: one KiCad process at a time):
# first memory length group, and the first PCIe/USB3/HDMI/SerDes intra-pair skew group
NEG_BOARDS = ("01_cern-vme-wren", "08_antmicro-ecp5-dc-scm")


def neg_tests(b):
    import subprocess
    py = sys.executable
    gids = [None]
    for g in b.report["dps_rules"]:
        if g["iface"] in ("pcie", "usb3", "hdmi", "serdes"):
            gids.append(g["id"])
            break
    for gid in gids:
        args = [py, os.path.join(HERE, "neg_test.py"), b.slug] + ([gid] if gid else [])
        p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
        summ = [ln for ln in p.stdout.splitlines() if ln.startswith("group ")] or ["?"]
        RB.log("  neg test %s: %s" % (gid or "first length group", summ[-1][:300]))
        if p.returncode:
            RB.log("  neg test error: " + p.stderr[-500:])


def slugs():
    out = []
    for r in json.load(open(MAN, encoding="utf-8")):
        if r.get("repo", "").startswith("KiCad/"):
            out.append("01_cern-vme-wren")
        elif r.get("dir"):
            out.append(os.path.basename(r["dir"]))
    return out


def main():
    hours = float(sys.argv[sys.argv.index("--hours") + 1]) if "--hours" in sys.argv else 10.0
    only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else None
    t_end = time.time() + hours * 3600
    failed = {}
    while True:
        todo = []
        for s in slugs():
            if only and s not in only:
                continue
            if os.path.exists(os.path.join(RB.WORK, s, "constraints", "report.json")):
                continue
            if failed.get(s, 0) >= 2:
                continue
            todo.append(s)
        if not todo:
            RB.log("batch: nothing left")
            return
        ran = 0
        for s in todo:
            row = RB.ref_row(s)
            if not row or row.get("error") or not os.path.exists(os.path.join(RB.WORK, s, "ref.kicad_pcb")):
                continue
            b = RB.Board(s)
            try:
                b.run()
                mdwriter.append_board(b.report)
                if s in NEG_BOARDS:
                    neg_tests(b)
            except Exception as e:
                import traceback
                traceback.print_exc()
                failed[s] = failed.get(s, 0) + 1
                RB.log("FAILED", s, repr(e)[:300])
            ran += 1
        if time.time() > t_end:
            RB.log("batch: time budget over; left:", todo)
            return
        if not ran:
            time.sleep(180)


if __name__ == "__main__":
    main()
