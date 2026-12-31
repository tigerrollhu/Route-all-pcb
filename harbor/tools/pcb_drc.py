#!/usr/bin/python3
"""Run a refilled KiCad DRC with the exam's matching project and rule files."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile


def project(source, folder):
    board = folder / "input.kicad_pcb"
    shutil.copyfile(source, board)
    for suffix in (".kicad_pro", ".kicad_dru"):
        shutil.copyfile(Path("/exam/input" + suffix), board.with_suffix(suffix))
    return board


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcb", type=Path)
    parser.add_argument("-o", "--output", type=Path, default=Path("drc.json"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        pcb = project(args.pcb, Path(folder))
        subprocess.run(["kicad-cli", "pcb", "drc", "--refill-zones", "--format", "json",
                        "-o", args.output.resolve(), pcb], check=True)
