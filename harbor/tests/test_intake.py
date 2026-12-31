"""Exercise the real HTTP, signing, streaming client and slot recovery paths without KiCad."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

HARBOR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARBOR))
from intake.server import Intake, MAX_BYTES, listen
from attempt import c, publish

PCB = b"(kicad_pcb (version 20260206))"
START = 13_000_000_000
DEADLINE = START + 3600_000_000_000


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=HARBOR / "tests")))
        self.enterContext(patch.object(c, "DB", self.root))
        (self.root / "organizer.key").write_bytes(os.urandom(32))
        self.plan = dict(methods=[dict(name="direct")], seeds=[7],
                         cases=[dict(id="05", board_id="H38", task_sha="a" * 64,
                                     budget_s=3600, memory_limit_mib=8192)])
        publish(self.root / "plan.json", c.seal("tournament", self.plan))
        self.now = START
        self.submitted = threading.Event()
        self.intake = self.new_intake()
        self.slot = self.intake.slot
        self.now += 100
        self.server = listen(self.intake, ("127.0.0.1", 0))
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)

    def new_intake(self):
        return Intake(self.root, "direct", "05", 7, now=lambda: self.now,
                      on_submitted=lambda _: self.submitted.set())

    def request(self, data=PCB, token=None, headers=None):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        try:
            request_headers = {"X-Intake-Token": token or self.server.intake.token, **(headers or {})}
            if data is None:
                conn.request("GET", "/time", headers=request_headers)
            else:
                conn.request("POST", "/submit", body=data, headers=request_headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def evidence(self):
        return [(self.slot / name).read_bytes() for name in ("intake.kicad_pcb", "clock.json")]

    def test_exact_receipt_and_clock(self):
        self.assertEqual(self.request(None)[1], dict(remaining_s=3599.9999999, elapsed_s=1e-7,
                                                     budget_s=3600, submitted=False, closed=False))
        status, reply = self.request(headers={"X-Submitted-Filename": "../../organizer.key"})
        self.assertEqual(status, 200)
        self.assertTrue(self.submitted.wait(2))
        expected = dict(id="05", board_id="H38", task_sha="a" * 64, attempt_id=reply["attempt_id"],
                        plan_sha=c.digest(self.plan), method="direct", seed=7, budget_s=3600,
                        memory_limit_mib=8192, kind="timed", origin="controller", rankable=True,
                        sample="direct/05/7", start_ns=START, end_ns=START + 100,
                        elapsed_s=1e-7, submitted_sha=hashlib.sha256(PCB).hexdigest())
        self.assertEqual(c.opened("timed_authorization", c.read(self.slot / "clock.json")), expected)
        self.assertEqual(reply["submitted_sha"], expected["submitted_sha"])
        self.assertTrue(self.request(None)[1]["submitted"])
        self.assertTrue(self.request(None)[1]["closed"])

    def test_duplicate_and_restart(self):
        self.assertEqual(self.request()[0], 200)
        evidence = self.evidence()
        for _ in range(2):
            self.assertEqual(self.request(PCB + b" ")[0], 409)
            self.assertEqual(self.evidence(), evidence)
            self.server.intake = self.new_intake()
        (self.slot / "start.json").unlink()
        self.assertEqual(self.new_intake().submit(None, 1)[0], 409)
        (self.slot / "intake.kicad_pcb").write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            self.new_intake()

    def test_interrupted_publication_fails_closed(self):
        with patch("intake.server.publish", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.intake.submit(io.BytesIO(PCB), len(PCB))
        with self.assertRaisesRegex(ValueError, "incomplete intake"):
            self.new_intake()
        self.assertEqual(self.request()[0], 410)

    def test_tampered_clock_is_never_reopened(self):
        self.assertEqual(self.request()[0], 200)
        clock = self.slot / "clock.json"
        signed = c.read(clock)
        signed["record"]["method"] = "spaced"
        clock.write_text(c.jdump(signed), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "invalid timed_authorization signature"):
            self.new_intake()
        self.assertEqual(self.evidence()[0], PCB)

    @unittest.skipUnless(sys.platform == "linux", "Linux socket recovery")
    def test_stale_socket_and_live_listener(self):
        with tempfile.TemporaryDirectory(dir="/dev/shm") as ipc:
            path = Path(ipc) / "intake.sock"
            with socket.socket(socket.AF_UNIX) as stale:
                stale.bind(str(path))
            with listen(self.intake, path):
                self.assertEqual(path.stat().st_mode & 0o777, 0o666)
                with self.assertRaisesRegex(RuntimeError, "already in use"):
                    listen(self.intake, path)

    def test_race(self):
        barrier = threading.Barrier(6)

        def send(i):
            barrier.wait()
            data = PCB + b" " * i
            return self.request(data)[0], data

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(send, range(6)))
        self.assertEqual(sorted(status for status, _ in results), [200] + [409] * 5)
        self.assertEqual(self.evidence()[0], dict(results)[200])

    def test_inclusive_deadline(self):
        self.now = DEADLINE
        self.assertFalse(self.request(None)[1]["closed"])
        status, reply = self.request()
        self.assertEqual((status, reply["elapsed_s"]), (200, 3600.0))

    def test_late_after_disk_sync(self):
        def synced(directory):
            if self.now < DEADLINE:
                self.assertTrue((directory / "intake.kicad_pcb").exists())
            self.now = DEADLINE + 1

        self.now = DEADLINE - 1
        with patch("intake.server.sync_dir", side_effect=synced):
            self.assertEqual(self.request()[0], 410)
        self.assertTrue(self.request(None)[1]["closed"])
        self.assertEqual(self.request()[0], 410)
        self.assertFalse(self.submitted.is_set())
        self.assertEqual([p.name for p in self.slot.iterdir()], ["start.json"])

    def test_wrong_token_and_malformed_uploads(self):
        for data in (None, PCB):
            self.assertEqual(self.request(data, token="other-attempt")[0], 403)
        self.assertEqual(self.request(b"")[0], 413)
        self.assertEqual(self.request(b"", headers={"Content-Length": str(MAX_BYTES + 1)})[0], 413)
        for data in (b"(kicad_pcb_fake)", b"not a board"):
            self.assertEqual(self.request(data)[0], 400)
        self.assertEqual(self.request(PCB, headers={"Transfer-Encoding": "chunked"})[0], 400)
        self.assertEqual(self.intake.submit(io.BytesIO(PCB), len(PCB) + 1)[0], 400)
        self.assertEqual(self.request()[0], 200)

    def test_start_survives_restart(self):
        self.now = DEADLINE + 1
        self.server.intake = self.new_intake()
        self.assertEqual(self.request()[0], 410)
        self.assertEqual(self.request(None)[1]["remaining_s"], 0)

    @unittest.skipUnless(shutil.which("node"), "Node.js required for real Pi client")
    def test_client_paths_and_edit_after_submit(self):
        work = self.root / "work"
        work.mkdir()
        good = work / "answer.kicad_pcb"
        good.write_bytes(PCB)
        (work / "folder.kicad_pcb").mkdir()
        (work / "empty.kicad_pcb").touch()
        (work / "wrong.txt").write_bytes(PCB)
        (self.root / "outside.kicad_pcb").write_bytes(PCB)
        invalid = ["folder.kicad_pcb", "empty.kicad_pcb", "wrong.txt", "missing.kicad_pcb",
                   "../outside.kicad_pcb", "folder.kicad_pcb/../answer.kicad_pcb"]
        try:
            (work / "link.kicad_pcb").symlink_to(good)
            invalid.append("link.kicad_pcb")
        except OSError:
            if os.name != "nt":
                raise
        script = """
            import assert from 'node:assert/strict';
            const [url, work, ...bad] = process.argv.slice(1);
            const {submit} = await import(url);
            for (const file of bad) await assert.rejects(submit(file, undefined, work));
            console.log(JSON.stringify(await submit('answer.kicad_pcb', undefined, work)));
        """
        env = dict(os.environ, PCB_INTAKE_TOKEN=self.intake.token, PCB_INTAKE_SOCKET="",
                   PCB_INTAKE_URL="http://%s:%s" % self.server.server_address)
        result = subprocess.check_output(["node", "--input-type=module", "-e", script,
                                          (HARBOR / "pi_extension/client.mjs").as_uri(), str(work), *invalid],
                                         env=env, timeout=15)
        good.write_bytes(b"edited")
        self.assertEqual(self.evidence()[0], PCB)
        self.assertEqual(json.loads(result)["submitted_sha"], c.sha(self.slot / "intake.kicad_pcb"))


if __name__ == "__main__":
    unittest.main()
