"""Offline checks. Set CORE30_TEST_WINDOWS_TOOLS=1 to include isolated KiCad and FR."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from core30 import tools_env as tools


class TestToolChecks(unittest.TestCase):
    def test_local_regular_board_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            board = folder / "candidate.kicad_pcb"
            board.write_bytes(b"board")
            self.assertEqual(tools._pcb(folder, board.name), board)
            for bad in ("../candidate.kicad_pcb", "missing.kicad_pcb", "log.txt", "x:y.kicad_pcb"):
                with self.assertRaises(ValueError):
                    tools._pcb(folder, bad)
            status = board.lstat()
            linked = os.stat_result((*status[:3], 2, *status[4:]))
            with patch.object(Path, "lstat", return_value=linked), self.assertRaises(tools.IsolationError):
                tools._pcb(folder, board.name)

    def test_extra_exam_file_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in tools.INPUTS:
                (folder / name).write_bytes(b"input")
            self.assertEqual(set(tools._inputs(folder)), tools.INPUTS)
            (folder / "answer.kicad_pcb").touch()
            with self.assertRaises(tools.IsolationError):
                tools._inputs(folder)

    def test_finished_demo_boards_must_be_out_of_reach(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            own, shared = tmp / "python/share/kicad/demos", tmp / "Program Files/KiCad/10.0/share/kicad/demos"
            with (patch.object(tools, "PY_RUNTIME", tmp / "python"),
                  patch.dict(os.environ, {"ProgramFiles": str(tmp / "Program Files"), "ProgramW6432": "", "ProgramFiles(x86)": ""})):
                self.assertEqual(tools.demo_boards(), [])
                for folder in (own, shared):
                    (folder / "vme-wren").mkdir(parents=True)
                    self.assertEqual(tools.demo_boards(), [])
                    (folder / "vme-wren/vme-wren.kicad_pcb").touch()
                    self.assertEqual(tools.demo_boards(), [folder])
                    (folder / "vme-wren/vme-wren.kicad_pcb").unlink()

    def test_expired_deadline_stops_before_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            with self.assertRaises(TimeoutError):
                with tools.ToolSession(path, path / "unused", time.monotonic() - 1, 1):
                    self.fail()
            self.assertFalse((path / "unused").exists())


@unittest.skipUnless(os.getenv("CORE30_TEST_WINDOWS_TOOLS") == "1", "opt-in Windows AppContainer test")
class TestOfflineSession(unittest.TestCase):
    def test_demo(self):
        exam = tools.BASE.parent / "for_score/benchmark_v1.7.6/examples/compiled/exam"
        before = tools._inputs(exam)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, CORE30_TEST_API_KEY="dummy"):
            root = Path(tmp) / "tools"
            with tools.ToolSession(exam, root, time.monotonic() + 120, 1) as session:
                def run(action, arg):
                    reply = session.execute({"action": action, "argument": arg, "purpose": "fixture", "timeout_s": 0})
                    if not reply["ok"]:
                        errors = [x.read_text("utf8")[-1300:] for x in root.glob("a*/work/error.txt")]
                        self.fail((reply, errors))
                    return reply

                out = run("python", "import os, pcbnew\nassert 'CORE30_TEST_API_KEY' not in os.environ\n"
                          "assert PCB == EXAM / 'input.kicad_pcb'\nprint(pcbnew.GetBuildVersion())")
                self.assertIn("10.0.6", out["output"])
                raw = run("freerouting", "raw")
                self.assertEqual(raw["file"], "fr_raw.kicad_pcb")
                self.assertFalse(any(root.glob("a*/work/editing.json")))
                self.assertFalse(any(root.glob("a*/work/solution.kicad_pcb")))
                self.assertFalse(session.execute({"action": "freerouting", "argument": "raw"})["ok"])
                drc = run("drc", raw["file"])
                self.assertEqual(drc["pcb_sha256"], raw["pcb_sha256"])
                self.assertTrue((session.work / drc["report"]).is_file())
                self.assertEqual(tools._sha(session.submission(raw["file"])), raw["pcb_sha256"])
                with self.assertRaises(RuntimeError):
                    session.submission(raw["file"])
            self.assertEqual(tools._inputs(exam), before)
