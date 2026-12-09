"""Baseline: strip a routed board, re-route it with Freerouting, score it.

  python run_freerouting.py <orig.kicad_pcb> <workdir> [--passes 10] [--timeout 3600]
                            [--zones keep|remove] [--xmx 3g]

workdir gets: ref_stats.json, bare.kicad_pcb, bare_stats.json, bare.dsn, routed.ses,
routed.kicad_pcb, row.json, fr.log
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from kicad_env import FREEROUTING_JAR, JAVA, KICAD_PY, kicad_env  # noqa: E402
import evaluate  # noqa: E402
import kpro  # noqa: E402  (MERGED.md Q1 1.2: the one project-file function)


def kpy(*args, timeout=600):
    p = subprocess.run([KICAD_PY, os.path.join(HERE, "kboard.py")] + list(args),
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=kicad_env(), timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError("kboard %s failed: %s %s" % (args[0], p.stdout[-2000:], p.stderr[-2000:]))
    return p.stdout


def parse_frlog(path):
    """Progress Freerouting reported in its own log (useful when it times out)."""
    import re
    info = {"fr_stage": None}
    if not os.path.exists(path):
        return info
    for line in open(path, encoding="utf-8", errors="replace"):
        if "Fanout stage started" in line:
            info["fr_stage"] = "fanout"
            m = re.search(r"with (\d+) of (\d+) SMD pins needing fanout", line)
            if m:
                info["fr_fanout_needed"] = int(m.group(1))
        m = re.search(r"Fanout pass #(\d+) .* completed in ([\d.]+) seconds with (\d+) SMD pins fanouted, (\d+) not routed", line)
        if m:
            info["fr_fanout_passes"] = int(m.group(1))
            info["fr_fanout_not_routed"] = int(m.group(4))
        m = re.search(r"escaped pins: (\d+)/(\d+)", line)
        if m:
            info["fr_escaped"] = [int(m.group(1)), int(m.group(2))]
        if "Auto-routing stage started" in line:
            info["fr_stage"] = "autoroute"
            m = re.search(r"for (\d+) unrouted items", line)
            if m:
                info["fr_unrouted_start"] = int(m.group(1))
        m = re.search(r"Auto-routing pass #(\d+) .*\((\d+) unrouted and (\d+) violation", line)
        if m:
            info["fr_passes"] = int(m.group(1))
            info["fr_unrouted"] = int(m.group(2))
            info["fr_violations"] = int(m.group(3))
        if "Optimization stage started" in line or "optimizer" in line.lower() and "started" in line:
            info["fr_stage"] = "optimize"
        if "finished with state" in line:
            info["fr_stage"] = "finished"
    return info


def copy_project(orig, workdir, newstem):
    """The board's .kicad_pro through the one project-file function (MERGED.md Q1 1.2-1.3, harness\\kpro.py) and its
    .kicad_dru as a byte copy (a stale one removed when the board has none), next to the working board under a new
    stem. -> the sha256 of the project file written (None without one): a stored reference records it (Q1 1.3)."""
    return kpro.write_board_files(os.path.splitext(orig)[0], workdir, newstem)["pro_sha256"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("orig")
    ap.add_argument("workdir")
    ap.add_argument("--passes", type=int, default=10)
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--zones", default="keep")
    ap.add_argument("--xmx", default="3g")
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--fr-args", default="")
    # Copper zones in the DSN: Freerouting reads an exported (unfilled) pour as solid copper.
    # Hard-tier protocol = "drop" (standard Freerouting practice: route without pours, then the
    # pours come back and are refilled in KiCad); PCBWorld protocol = "keep" (as in the paper).
    ap.add_argument("--dsn-zones", default="auto", choices=["auto", "keep", "drop", "power-only"])
    a = ap.parse_args()
    if a.dsn_zones == "auto":
        a.dsn_zones = "drop" if "hardtier" in os.path.abspath(a.orig).lower() else "keep"
    wd = os.path.abspath(a.workdir)
    os.makedirs(wd, exist_ok=True)
    orig = os.path.abspath(a.orig)

    ref_pcb = os.path.join(wd, "ref.kicad_pcb")
    shutil.copy(orig, ref_pcb)
    ref_pro_sha = copy_project(orig, wd, "ref")
    ref = evaluate.board_stats(ref_pcb, workdir=wd)
    # MERGED.md Q1 1.3: a stored reference records the sha256 of the project file its DRC used
    ref["ref_project_sha256"] = ref_pro_sha
    ref["ref_project_treatment"] = kpro.TREATMENT
    ref["drc_exclusions_emptied"] = kpro.exclusions(os.path.splitext(orig)[0] + ".kicad_pro")
    refdrc_dir = os.path.join(wd, "refdrc")
    os.makedirs(refdrc_dir, exist_ok=True)
    ref_drc = evaluate.run_drc(ref_pcb, refill=True, workdir=refdrc_dir)
    ref["drc_errors"] = ref_drc["drc_errors"]
    ref["drc_unconnected"] = ref_drc["unconnected"]
    ref["drc_by_type"] = ref_drc["by_type"]
    ref["drc_route_by_type"] = ref_drc.get("route_by_type", {})
    ref["drc_capped_types"] = ref_drc.get("capped_types", [])
    with open(os.path.join(wd, "ref_stats.json"), "w", encoding="utf-8") as f:
        json.dump(ref, f, indent=1)

    bare = os.path.join(wd, "bare.kicad_pcb")
    kpy("strip", orig, bare, "--zones", a.zones)
    copy_project(orig, wd, "bare")
    bare_st = evaluate.board_stats(bare, workdir=wd)
    with open(os.path.join(wd, "bare_stats.json"), "w", encoding="utf-8") as f:
        json.dump(bare_st, f, indent=1)

    dsn = os.path.join(wd, "bare.dsn")
    kpy("dsn", bare, dsn, "--zones", a.dsn_zones)
    ses = os.path.join(wd, "routed.ses")
    udp = os.path.join(wd, "fr_userdata")
    os.makedirs(udp, exist_ok=True)
    # Nothing may leave this PC: persist telemetry/analytics off before Freerouting starts.
    with open(os.path.join(udp, "freerouting.json"), "w", encoding="utf-8") as f:
        json.dump({"profile": {"id": str(uuid.uuid4()), "email": "",
                               "allow_telemetry": False, "allow_contact": False},
                   "gui": {"enabled": False},
                   "usage_and_diagnostic_data": {"disable_analytics": True},
                   "version": "2.5.0"}, f)
    cmd = [JAVA, "-Djava.awt.headless=true", "-Djava.io.tmpdir=" + udp, "-Xmx" + a.xmx,
           "-jar", FREEROUTING_JAR, "-de", dsn, "-do", ses, "-mp", str(a.passes),
           "-mt", str(a.threads), "--gui.enabled=false", "-da",
           "--usage_and_diagnostic_data.disable_analytics=true", "--profile.allow_telemetry=false",
           "--profile.allow_contact=false", "--user_data_path=" + udp] \
        + (a.fr_args.split() if a.fr_args else [])
    t0 = time.time()
    with open(os.path.join(wd, "fr.log"), "w", encoding="utf-8", errors="replace") as log:
        try:
            subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=a.timeout, cwd=wd)
            timed_out = False
        except subprocess.TimeoutExpired:
            timed_out = True
    dt = time.time() - t0
    routed = os.path.join(wd, "routed.kicad_pcb")
    if not os.path.exists(ses):
        row = {"board": orig, "error": "no SES produced", "timed_out": timed_out, "time_s": dt}
    else:
        # Zone refill can hang on some KiCad-5-origin boards; never let it stall a batch.
        refill_note = None
        try:
            kpy("ses", bare, ses, routed, "--refill", timeout=900)
        except (subprocess.TimeoutExpired, RuntimeError) as e:
            refill_note = "ses+refill failed (%s); imported without refill" % type(e).__name__
            kpy("ses", bare, ses, routed, timeout=900)
        copy_project(orig, wd, "routed")
        row = evaluate.score(routed, ref, bare_st, refill=True, time_s=dt, workdir=wd)
        row["timed_out"] = timed_out
        if refill_note:
            row["refill_failed"] = refill_note
    row.update(parse_frlog(os.path.join(wd, "fr.log")))
    row["orig"] = orig
    row["dsn_zones"] = a.dsn_zones
    row["ref_drc_errors"] = ref["drc_errors"]
    row["ref_drc_by_type"] = ref["drc_by_type"]
    row["ref_drc_route_by_type"] = ref["drc_route_by_type"]
    row["ref_drc_capped_types"] = ref["drc_capped_types"]
    row["ref_unconnected"] = ref["drc_unconnected"]
    row["layers"] = ref["copper_layers"]
    row["pads"] = ref["pads"]
    side = dsn + ".patch.json"  # written by kboard.py dsn when refs had to be made unique
    if os.path.exists(side):
        with open(side, encoding="utf-8") as f:
            p = json.load(f)
        row["dsn_patch"] = {"kind": p["kind"], "bad_refs": p["bad_refs"],
                            "renamed": len(p["renamed"])}
    with open(os.path.join(wd, "row.json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    print(json.dumps(row))


if __name__ == "__main__":
    main()
