"""run_pcsign.py (G, 11-16): PC sign-off of arm I's final routes on the 6 HT-35 boards whose sign-off failed on the box
(ht35_9c73490_RI, PCBR_ROLES=interim, tag 9c73490-202611151253). It uses the box tag's own python (in\\router\\py,
in\\harness: router 9c73490 + the judge the tag packs) and the box's inputs (in\\ht35_9c73490_RI\\boards\\<id>, the judge
dirs in\\ht35_9c73490_RI\\judge\\<id> without fab_floor / judge_x). The originals are the PC's boards\\hardtier copies
(sha256 equal to the box's, checked at staging). STAGED ONLY: run it only in the PC slot the coordinator gives.

Steps (each writes only under a new out_<UTC>\\ folder; nothing in in\\ is changed):
  A  the step that failed on the box, alone: KiCad python -X faulthandler signoff.py --kicad-apply bare.kicad_pcb
     apply.json out.kicad_pcb out_stats.json, on a copy of the box's bare.* and apply.json; rc, seconds, stdout,
     stderr per board.
  B  the whole first sign-off as pipeline S6 runs it (signoff.signoff on opt.routes, ref_from None, ref cache built
     on the PC in the judge dir copy), then bench.augment and bench.evaluate_row; row.json per board, rows.jsonl.

Usage (venv python, -I):
  C:\\Users\\notin\\pcb-route-data\\venv\\Scripts\\python.exe -I run_pcsign.py --step A [--boards H04,H37] [--box-config]
      [--own-lock]
  --step A, B or AB.  --box-config: KICAD_CONFIG_HOME = the box's KiCad config copy (d9c87340, Linux-seeded);
  default: the PC's own KiCad config.  --own-lock: a lock file in out_<UTC> instead of the PC's shared KiCad lock
  (runs\\.kicad_lock_D).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
IN = os.path.join(HERE, "in")
SET = os.path.join(IN, "ht35_9c73490_RI")
CFG = os.path.join(IN, "judgecfg", "ht35_9c73490_RI", "config", "kicad")
BOARDS = {
    "H04": ("H04_antmicro-rdimm-ddr5-tester", r"04_antmicro-rdimm-ddr5-tester\data-center-rdimm-ddr5-tester.kicad_pcb"),
    "H07": ("H07_antmicro-osm-l-bmc-som", r"07_antmicro-osm-l-bmc-som\bmc-reference-osm.kicad_pcb"),
    "H12": ("H12_antmicro-stm32h7-hdmi-board", r"12_antmicro-stm32h7-hdmi-board\stm32h7-hdmi-board.kicad_pcb"),
    "H37": ("H37_thunderscope-rev-5-3", r"37_thunderscope-rev-5-3\Thunderscope_Rev5.3.kicad_pcb"),
    "H38": ("H38_haasoscope-pro-adc-fpga-board", r"38_haasoscope-pro-adc-fpga-board\haasoscope_pro_adc_fpga_board.kicad_pcb"),
    "H41": ("H41_antmicro-oculink-10gbe-adapter", r"41_antmicro-oculink-10gbe-adapter\oculink-to-10gbe-adapter.kicad_pcb"),
}
HARDTIER = r"C:\Users\notin\pcb-route-data\boards\hardtier"
BARE = ("bare.kicad_pcb", "bare.kicad_pro", "bare.kicad_prl", "bare.kicad_dru")
NEW_BOARD_FILES = ("board.pcbr", "bare.kicad_pcb", "bare.kicad_pro", "bare.kicad_prl", "bare.kicad_dru", "bare_stats.json")


def setup_code():
    for sub in (("harness",), ("router", "py")):
        p = os.path.join(IN, *sub)
        if p not in sys.path:
            sys.path.insert(0, p)


def jdump(p, d):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)


def step_a(out, keys):
    import bench
    from kicad_env import KICAD_PY, kicad_env
    so = os.path.join(IN, "router", "py", "signoff.py")
    res = {}
    for k in keys:
        bid = BOARDS[k][0]
        src = os.path.join(SET, "boards", bid)
        d = os.path.join(out, "A", bid)
        os.makedirs(d)
        for n in BARE + ("apply.json",):
            if os.path.exists(os.path.join(src, n)):
                shutil.copy2(os.path.join(src, n), os.path.join(d, n))
        cmd = [KICAD_PY, "-X", "faulthandler", so, "--kicad-apply", os.path.join(d, "bare.kicad_pcb"),
               os.path.join(d, "apply.json"), os.path.join(d, "out.kicad_pcb"), os.path.join(d, "out_stats.json")]
        env = kicad_env()
        env["PYTHONFAULTHANDLER"] = "1"
        t0 = time.time()
        with bench._kicad_lock():
            tl = time.time()
            p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                               timeout=3600)
        r = {"id": bid, "rc": p.returncode, "s": round(time.time() - tl, 2), "lock_wait_s": round(tl - t0, 2),
             "out_stats": os.path.exists(os.path.join(d, "out_stats.json")), "cmd": cmd}
        with open(os.path.join(d, "stdout.txt"), "w", encoding="utf-8") as f:
            f.write(p.stdout or "")
        with open(os.path.join(d, "stderr.txt"), "w", encoding="utf-8") as f:
            f.write(p.stderr or "")
        jdump(os.path.join(d, "rc.json"), r)
        res[bid] = r
        print("A", bid, "rc", r["rc"], "s", r["s"], "out_stats", r["out_stats"], flush=True)
    return res


def step_b(out, keys):
    import bench
    import signoff
    res = {}
    rows = os.path.join(out, "B", "rows.jsonl")
    for k in keys:
        bid, rel = BOARDS[k]
        src = os.path.join(SET, "boards", bid)
        wd = os.path.join(out, "B", "boards", bid)
        jd = os.path.join(out, "B", "judge", bid)
        os.makedirs(wd)
        for n in NEW_BOARD_FILES + ("opt.routes", "s0_stats.json"):
            if os.path.exists(os.path.join(src, n)):
                shutil.copy2(os.path.join(src, n), os.path.join(wd, n))
        shutil.copytree(os.path.join(SET, "judge", bid), jd, ignore=shutil.ignore_patterns("fab_floor", "judge_x"))
        orig = os.path.join(HARDTIER, rel)
        with open(os.path.join(src, "row.json"), encoding="utf-8") as f:
            box_row = json.load(f)
        t0 = time.time()
        try:
            with bench._kicad_lock():
                row = signoff.signoff(wd, orig, os.path.join(wd, "opt.routes"), ref_cache=os.path.join(jd, "ref"),
                                      ref_from=None, time_s=None, out=None, judge_dir=jd)
            row["id"] = bid
            row["orig"] = orig
            row["human_ref"] = False
            bench.augment(row, wd)
            e = bench.evaluate_row(row, human=bench.human_stats(wd) or {})
            row["pc_eval"] = {x: e.get(x) for x in ("all4", "c1", "c2", "c3", "c5", "vias_ref", "wl_ref_ll", "cause")}
        except Exception as ex:  # noqa: BLE001  (kept with its cause)
            import traceback
            row = {"id": bid, "orig": orig, "error": "pc signoff failed: %r" % (ex,), "tail": traceback.format_exc()[-3000:]}
        row["pc_signoff_s"] = round(time.time() - t0, 2)
        row["box_time_s"] = box_row.get("time_s")
        row["box_error"] = box_row.get("error")
        jdump(os.path.join(wd, "row.json"), row)
        with open(rows, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        res[bid] = {x: row.get(x) for x in ("error", "unconnected", "vias", "wl_mm", "excess_drc", "pc_eval", "pc_signoff_s")}
        print("B", bid, json.dumps(res[bid])[:400], flush=True)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--step", choices=("A", "B", "AB"), required=True)
    ap.add_argument("--boards", default=",".join(BOARDS))
    ap.add_argument("--box-config", action="store_true")
    ap.add_argument("--own-lock", action="store_true")
    a = ap.parse_args()
    keys = [k.strip() for k in a.boards.split(",") if k.strip()]
    for k in keys:
        if k not in BOARDS:
            raise SystemExit("unknown board %s" % k)
    out = os.path.join(HERE, "out_" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    os.makedirs(out)
    if a.box_config:
        os.environ["KICAD_CONFIG_HOME"] = CFG
    if a.own_lock:
        os.environ["PCBR_KICAD_LOCK"] = os.path.join(out, "kicad.lock")
    os.environ["PYTHONFAULTHANDLER"] = "1"
    os.environ["PCBR_ROLES"] = "interim"
    setup_code()
    import kicad_env
    meta = {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "step": a.step, "boards": keys,
            "box_config": a.box_config, "own_lock": a.own_lock, "kicad_py": kicad_env.KICAD_PY,
            "code": os.path.join(IN, "router", "py"), "set": SET}
    jdump(os.path.join(out, "meta.json"), meta)
    summ = {"meta": meta}
    if "A" in a.step:
        summ["A"] = step_a(out, keys)
    if "B" in a.step:
        summ["B"] = step_b(out, keys)
    jdump(os.path.join(out, "SUMMARY.json"), summ)
    print("out", out)


if __name__ == "__main__":
    main()
