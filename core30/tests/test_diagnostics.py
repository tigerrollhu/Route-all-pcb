"""Archived synthetic boards only, including a mocked offline inspection."""

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core30 import diagnostics as diag


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def board(segment, vias=""):
    return ('(kicad_pcb (footprint "quoted ) string" (segment (x 1))) '
            f'{segment} {vias} (arc (start 0 0)))').encode()


def trace(stage, sha, **info):
    return dict(turn=1, event="result", elapsed_s=0.1, action=stage,
                result=dict(ok=True, pcb_sha256=sha, **info))


def score(sha, unmet, drv):
    return dict(id="unseen_demo", task_sha="test", sample="demo/unseen_demo/1",
                submitted_sha=sha,
                L1=dict(unmet_links=unmet, Copper_DRV=drv, geometry_CP=int(not drv),
                        native=dict(error_caps=[])),
                tracks=dict(B=dict(lo=40, hi=60)))


class TestDiagnostics(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.run = Path(temp.name).resolve()
        self.plan = dict(demo=True, main=dict(boards=["unseen_demo"], seeds=[1]),
                         models=[dict(id="demo")])
        self.slot = self.run / "main/attempts/demo/unseen_demo/1"
        self.snapshots = self.slot / "worker/lab/snapshots"
        self.snapshots.mkdir(parents=True)
        a = '(segment (start 1 2) (end 3 4) (net "N") (layer "F.Cu") (width 0.2))'
        b = '(segment (start 3 4) (end 1 2) (net "N") (layer "F.Cu") (width 0.20))'
        via = '(via (net "N") (at 3 4) (size 0.3) (drill 0.15) (layers "F.Cu" "B.Cu"))'
        self.raw = self.archive(board(a + a, via))
        final = board(b + a.replace("0.2", "0.35"), via)
        self.final = self.archive(final)
        (self.slot / "intake.kicad_pcb").write_bytes(final)
        record = dict(method="demo", id="unseen_demo", seed=1, state="SCORED",
                      sample="demo/unseen_demo/1", attempt_id="1", task_sha="test")
        write(self.slot / "outcome.json", dict(record=record))
        write(self.slot / "clock.json", dict(record=dict(record, submitted_sha=self.final)))
        write(self.slot / "score/result.json", score(self.final, 0, 0))
        self.tracefile = self.slot / "worker/trace.jsonl"
        self.events = [
            trace("freerouting", self.raw),
            trace("drc", self.raw, unmet=4, native_open=5, error_types={"crossing": 2}),
            trace("drc", self.final, unmet=0, native_open=0, error_types={}),
            dict(event="submit", turn=4, elapsed_s=1.5, sha256=self.final),
        ]
        self.log()

    def archive(self, data):
        sha = hashlib.sha256(data).hexdigest()
        (self.snapshots / (sha + ".kicad_pcb")).write_bytes(data)
        return sha

    def log(self):
        self.tracefile.write_text("".join(json.dumps(r) + "\n" for r in self.events), "utf-8")

    def rows(self, file):
        with (self.run / "diagnostics" / file).open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    def test_passive_retention_and_distinct_drc_counts(self):
        with patch.object(diag, "_inspection") as inspect:
            doc = diag.analyze(self.run, self.plan)
            inspect.assert_not_called()
        self.assertIn("离线合成演示", doc.read_text("utf-8"))
        summary, = self.rows("changes.csv")
        self.assertEqual(summary["segments_retained_fraction"], "0.5")
        self.assertEqual(summary["retained_vias"], "1")
        self.assertEqual(summary["raw_arcs_excluded"], "1")
        self.assertEqual(summary["drc_unmet_removed"], "4")
        self.assertEqual(summary["native_errors_removed"], "2")
        self.assertEqual(summary["Copper_DRV_removed"], "")
        self.assertEqual(len(self.rows("stages.csv")), 4)

    def test_offline_inspection_deduplicates_stage_hashes(self):
        with patch.object(diag, "_inspection", return_value=score(self.raw, 4, 6)) as inspect:
            diag.analyze(self.run, self.plan, rescore=True)
        inspect.assert_called_once()
        self.assertEqual(self.rows("changes.csv")[0]["Copper_DRV_removed"], "6")

    def test_missing_drc_is_unknown_not_zero(self):
        self.events.pop(1)
        self.log()
        diag.analyze(self.run, self.plan)
        self.assertEqual(self.rows("changes.csv")[0]["native_open_removed"], "")

    def test_refuse_different_file_or_submission(self):
        self.events[-1]["sha256"] = self.raw
        self.log()
        with self.assertRaises(ValueError):
            diag.analyze(self.run, self.plan)
        self.events[-1]["sha256"] = self.final
        self.log()
        (self.snapshots / (self.raw + ".kicad_pcb")).write_bytes(b"invalid")
        with self.assertRaises(ValueError):
            diag.analyze(self.run, self.plan)
