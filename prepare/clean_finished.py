"""A finished board (human original, or any routing made on a v1.7.3 task) made comparable with a v1.7.4 task. Runs under KiCad's Python.

  <kicad python> clean_finished.py FINISHED.kicad_pcb OUT.kicad_pcb                 take out the teardrop areas, nothing else
  <kicad python> clean_finished.py FINISHED.kicad_pcb OUT.kicad_pcb --onto TASK_PCB  put its tracks and vias on that task's empty board

The first form is for human originals: v1.7.4 tasks have no teardrop areas, so an original that still has them would be refused.
Register the hash of OUT, not of the old file.
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / "for_score/benchmark_v1.7.4"
sys.path[:0] = [str(S / "vendor")]
p = argparse.ArgumentParser()
p.add_argument("finished", type=Path)
p.add_argument("out", type=Path)
p.add_argument("--onto", type=Path)
a = p.parse_args()
tmp = tempfile.mkdtemp(dir=a.out.resolve().parent)
os.environ.update(KICAD_CONFIG_HOME=tmp, TEMP=tmp, TMP=tmp, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
sys.path[:0] = [str(S), str(S / "deps")]
import board as _quiet  # noqa: E402,F401
import pcbnew as k  # noqa: E402

b = k.LoadBoard(str(a.finished))
if a.onto:
    base = k.LoadBoard(str(a.onto))
    assert not len(base.GetTracks()), "the task board is not empty"
    lost = 0
    for t in b.GetTracks():
        net = base.FindNet(t.GetNetname())
        if net is None:
            lost += 1
            continue
        q = t.Duplicate()
        q.SetParent(base)
        q.SetNet(net)
        base.Add(q)
    print("tracks and vias", len(base.GetTracks()), "without a net on the task board", lost)
    b = base
else:
    drops = [z for z in b.Zones() if z.IsTeardropArea()]
    for z in drops:
        b.Remove(z)
    print("teardrop areas removed", len(drops), "tracks and vias", len(b.GetTracks()))
assert k.SaveBoard(str(a.out), b, True)
