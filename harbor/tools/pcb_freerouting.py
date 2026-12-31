#!/usr/bin/python3
"""Route one candidate. Keep the DSN, SES, router log and timing in a fresh /work directory."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import pcbnew as k
from pcb_drc import project

JAR = Path(__file__).with_name("freerouting-2.6.0.jar")


def route(source, output, work):
    pcb = project(source, work)
    board = k.LoadBoard(str(pcb))
    dsn = work / "local.dsn"
    if not k.ExportSpecctraDSN(board, str(dsn)) or not dsn.stat().st_size:
        raise RuntimeError("KiCad DSN export failed")
    text = dsn.read_text("utf8").split("\n", 1)[1]
    dsn.write_text("(pcb local.dsn\n" + text.replace("(type jumper)", "(type signal)"), "utf8")
    profile = work / "profile"
    profile.mkdir()
    ses = work / "result.ses"
    cmd = ["java", "-Xmx4g", "-Djava.awt.headless=true", "-Duser.home=" + str(work),
           "-jar", str(JAR), "-de", dsn.name, "-do", ses.name, "--user_data_path=" + str(profile),
           "--gui.enabled=false", "--api_server.enabled=false", "--mcp_server.enabled=false",
           "--mcp_server.stdio=false", "--profile.allow_telemetry=false", "--profile.allow_contact=false",
           "--usage_and_diagnostic_data.disable_analytics=true", "--feature_flags.save_jobs=false",
           "--router.fanout.enabled=false", "--router.optimizer.enabled=false",
           "--router.max_threads=1", "--router.autorouter.max_threads=1"]
    with (work / "router.log").open("wb") as log:
        rc = subprocess.run(cmd, cwd=work, stdout=log, stderr=subprocess.STDOUT,
                            env={"PATH": os.environ["PATH"], "HOME": str(work), "LANG": "C.UTF-8"}).returncode
    if rc or not ses.is_file() or not ses.stat().st_size:
        raise RuntimeError(f"Freerouting failed (exit {rc}). See {work}/router.log")
    board = k.LoadBoard(str(pcb))
    if not k.ImportSpecctraSES(board, str(ses)):
        raise RuntimeError("KiCad SES import failed")

    # Keep the candidate's placement, outline and zones, copying back only routed copper.
    target = k.LoadBoard(str(pcb))
    for item in list(target.GetTracks()):
        target.RemoveNative(item)
    for track in board.GetTracks():
        item = track.Duplicate()
        item.SetParent(target)
        item.SetNet(target.FindNet(track.GetNetname()))
        target.Add(item)
    target.BuildConnectivity()
    if not target.GetTracks() or not k.SaveBoard(str(output), target):
        raise RuntimeError("No routing or PCB save failed")
    saved = k.LoadBoard(str(output))
    if len(saved.GetTracks()) != len(target.GetTracks()):
        raise RuntimeError("PCB reload lost tracks")
    return len(saved.GetTracks())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcb", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    folder = Path(tempfile.mkdtemp(prefix="fr-", dir="/work"))
    print(folder, flush=True)
    started = time.monotonic()
    record = dict(source=str(args.pcb), output=str(args.output))
    try:
        record["tracks"] = route(args.pcb, args.output, folder)
    finally:
        record["elapsed_s"] = time.monotonic() - started
        (folder / "call.json").write_text(json.dumps(record) + "\n", encoding="utf8")
        print(json.dumps(record), flush=True)
