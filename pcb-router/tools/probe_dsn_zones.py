"""Probe: how the zones exported into the DSN change Freerouting's start on a hard board.

  python probe_dsn_zones.py <bare.kicad_pcb> <outdir> [--secs 150]

For each zone mode (keep / power-only / drop) export a DSN and run Freerouting for --secs
seconds (1 pass), then report the fanout escape rate and the first pass result from its log.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "harness"))
from kicad_env import FREEROUTING_JAR, JAVA, KICAD_PY, kicad_env  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bare")
    ap.add_argument("outdir")
    ap.add_argument("--secs", type=int, default=150)
    ap.add_argument("--modes", default="keep,power-only,drop")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    res = {}
    for mode in a.modes.split(","):
        wd = os.path.join(a.outdir, mode)
        os.makedirs(wd, exist_ok=True)
        dsn = os.path.join(wd, "bare.dsn")
        p = subprocess.run([KICAD_PY, os.path.join(os.path.dirname(HERE), "harness", "kboard.py"),
                            "dsn", a.bare, dsn, "--zones", mode], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=kicad_env(), timeout=600)
        planes = len(re.findall(r"\(plane ", open(dsn, encoding="utf-8", errors="replace").read()))
        udp = os.path.join(wd, "fr_userdata")
        os.makedirs(udp, exist_ok=True)
        with open(os.path.join(udp, "freerouting.json"), "w", encoding="utf-8") as f:
            json.dump({"profile": {"id": str(uuid.uuid4()), "email": "", "allow_telemetry": False,
                                   "allow_contact": False}, "gui": {"enabled": False},
                       "usage_and_diagnostic_data": {"disable_analytics": True}, "version": "2.5.0"}, f)
        cmd = [JAVA, "-Djava.awt.headless=true", "-Djava.io.tmpdir=" + udp, "-Xmx2g", "-jar",
               FREEROUTING_JAR, "-de", dsn, "-do", os.path.join(wd, "routed.ses"), "-mp", "1",
               "-mt", "1", "--gui.enabled=false", "-da",
               "--usage_and_diagnostic_data.disable_analytics=true", "--profile.allow_telemetry=false",
               "--profile.allow_contact=false", "--user_data_path=" + udp,
               "--router.optimizer.max_threads=1", "--router.automatic_neckdown=false",
               "--router.fanout.max_passes=0"]
        log = os.path.join(wd, "fr.log")
        with open(log, "w", encoding="utf-8", errors="replace") as lf:
            try:
                subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, timeout=a.secs, cwd=wd)
            except subprocess.TimeoutExpired:
                pass
        txt = open(log, encoding="utf-8", errors="replace").read()
        m = re.search(r"escaped pins: (\d+)/(\d+)", txt)
        m2 = re.search(r"Auto-routing pass #1 .*\((\d+) unrouted and (\d+) violation", txt)
        m3 = re.search(r"for (\d+) unrouted items", txt)
        vias = None
        ses = os.path.join(wd, "routed.ses")
        if os.path.exists(ses):
            vias = len(re.findall(r"\(via ", open(ses, encoding="utf-8", errors="replace").read()))
        res[mode] = {"dsn_out": p.stdout.strip()[-200:], "planes": planes,
                     "escaped": m.groups() if m else None,
                     "unrouted_start": m3.group(1) if m3 else None,
                     "pass1_unrouted": m2.group(1) if m2 else None, "ses_vias": vias}
        print(mode, res[mode], flush=True)
    with open(os.path.join(a.outdir, "probe.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)


if __name__ == "__main__":
    main()
