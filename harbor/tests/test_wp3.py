"""No subscriptions, credentials, internet or Docker needed."""
import copy
import hashlib
import http.client
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_tasks as builder
from gateway import server as gw
from reconcile import calls

CONFIG = dict(mode="openai-codex", model="test-model", effort="medium", snapshots=["test-snapshot"],
              aliases=["test-alias"])
BODY = dict(model="test-model", input=[dict(role="developer", content="test system")],
            tools=[dict(type="function", name=name, parameters={}) for name in gw.TOOLS])


def setUpModule():
    builder.RUNS.mkdir(exist_ok=True)


class MockResponse:
    status_code = 200

    def iter_lines(self):
        yield "data: " + json.dumps(dict(type="response.completed", response=dict(
            model=self.model, usage=dict(input_tokens=5, output_tokens=2, input_tokens_details={"cached_tokens": 3}))))
        yield ""


class Fake:
    path = "/v1/responses"
    credentials = {"access_token": "secret-fixture-value"}
    session = "isolated"
    model = "test-snapshot"
    forwarded = None

    def stream(self, data, active):
        self.forwarded = data
        response = MockResponse()
        response.model = self.model
        yield response


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=builder.RUNS)))
        self.fake = Fake()
        self.gateway = gw.Gateway(CONFIG, self.folder / "audit", self.fake)
        self.gateway.deadline = time.perf_counter_ns() + 30 * 10**9
        self.server = self.enterContext(gw.listen(self.gateway, ("127.0.0.1", 0)))
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def send(self, body=BODY, token=None, path="/v1/responses"):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        conn.request("POST", path, json.dumps(body), {"Authorization": "Bearer " + (token or self.gateway.token)})
        response = conn.getresponse()
        data = response.read()
        conn.close()
        self.assertNotIn(self.fake.credentials["access_token"].encode(), data)
        return response.status

    def audit(self):
        data = self.gateway.audit.read_text(encoding="utf8")
        for value in (self.gateway.token, "secret-fixture-value", "Authorization", "test system"):
            self.assertNotIn(value, data)
        return [json.loads(line) for line in data.splitlines()]

    def test_auth_revoke_deadline(self):
        self.assertEqual(self.send(token="wrong"), 403)
        self.gateway.deadline = 0
        self.assertEqual(self.send(), 410)
        self.gateway.deadline = time.perf_counter_ns() + 10**9
        self.gateway.revoke()
        self.assertEqual(self.send(), 410)
        self.assertIsNone(self.fake.forwarded)
        self.assertEqual([r["blocked_reason"] for r in self.audit()], ["auth", "revoked", "revoked"])

    def test_model_lock_and_endpoint(self):
        self.assertEqual(self.send(dict(BODY, model="test-snapshot")), 400)
        self.assertEqual(self.send(dict(BODY, reasoning={"effort": "high"})), 400)
        self.assertEqual(self.send(path="https://example.invalid/"), 404)
        self.assertIsNone(self.fake.forwarded)
        self.assertEqual(self.send(dict(BODY, model="test-alias")), 200)
        self.assertEqual(self.fake.forwarded["model"], CONFIG["model"])

    def test_search_remote_tools_and_files(self):
        for tool in ("web_search", "web_search_preview", "mcp", "file_search", "code_interpreter"):
            self.assertEqual(self.send(dict(BODY, tools=BODY["tools"] + [{"type": tool}])), 400)
        self.assertEqual(self.send(dict(BODY, input=[{"image_url": "https://example.invalid"}])), 400)
        self.assertEqual(self.send(dict(BODY, previous_response_id="external")), 400)
        self.assertIsNone(self.fake.forwarded)

    def test_returned_model_lock(self):
        self.fake.model = "wrong-model"
        self.assertEqual(self.send(), 502)
        self.assertTrue(self.audit()[0]["blocked_reason"])

    def test_snapshot_and_usage(self):
        self.assertEqual(self.send(), 200)
        row, = self.audit()
        self.assertEqual(row["system_sha256"], hashlib.sha256(b"test system").hexdigest())
        self.assertEqual(row["tools"], list(gw.TOOLS))
        self.assertEqual(row["usage"], dict(input=5, output=2, cached=3, reasoning=None))
        self.assertEqual(row["returned_model"], "test-snapshot")

    def test_redaction(self):
        for key in ("access_token", "refresh_token", "account_id", "id_token", "apiKey"):
            cleaned = gw.redact(json.dumps({key: "private-fixture"}))
            self.assertNotIn("private-fixture", cleaned)
            self.assertEqual(json.loads(cleaned)[key], "[REDACTED]")
        self.assertNotIn("private-fixture", gw.redact("Bearer private-fixture"))
        self.assertNotIn(self.gateway.token, gw.redact(self.gateway.token, [self.gateway.token]))

    def test_standard_modes(self):
        for mode in gw.ROUTES:
            raw = copy.deepcopy(BODY)
            raw["system"] = raw["systemInstruction"] = "system"
            raw["messages"] = raw["input"]
            if mode == "openai-completions":
                raw["tools"] = [dict(type="function", function={"name": n}) for n in gw.TOOLS]
            if mode == "anthropic-messages":
                raw["tools"] = [dict(name=n, input_schema={}) for n in gw.TOOLS]
            if mode == "google-generative-ai":
                raw["tools"] = [dict(functionDeclarations=[{"name": n} for n in gw.TOOLS])]
            body, names, _ = gw.prepare(raw, dict(CONFIG, mode=mode), "session")
            self.assertEqual(names, list(gw.TOOLS))
            self.assertNotIn("headers", body)
            raw["tools"].append({"type": "web_search"})
            with self.assertRaises(ValueError):
                gw.prepare(raw, dict(CONFIG, mode=mode), "session")

    def test_call_reconciliation_and_drift(self):
        self.assertEqual(self.send(), 200)
        rows = self.audit()
        step = dict(source="agent", model_name="harbor-endpoint/test-model",
                    tool_calls=[{"function_name": "submit_pcb"}],
                    metrics=dict(prompt_tokens=5, completion_tokens=2, cached_tokens=3))
        trace = dict(schema_version="ATIF-v1.7", agent=dict(version="1.3.0"), steps=[step])
        self.assertEqual(calls(rows, trace, CONFIG)["requests"], 1)
        for change in (dict(blocked_reason="auth"), dict(requested_model="other"), dict(returned_model="other"),
                       dict(tools=["read"]), dict(seq=7), dict(system_sha256="bad")):
            with self.assertRaises(ValueError):
                calls([dict(rows[0], **change)], trace, CONFIG)
        with self.assertRaises(ValueError):
            calls(rows * 2, trace, CONFIG)
        step["metrics"]["prompt_tokens"] = 4
        with self.assertRaises(ValueError):
            calls(rows, trace, CONFIG)


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=builder.RUNS)))

    def test_synthetic(self):
        self.assertEqual(builder.build(self.root, "synthetic"), ["unseen_demo"])
        task = self.root / "unseen_demo"
        cfg = tomllib.loads((task / "task.toml").read_text(encoding="utf8"))
        self.assertEqual(cfg["verifier"]["environment_mode"], "separate")
        self.assertEqual(cfg["environment"]["network_mode"], "no-network")
        self.assertEqual(builder.c.read(task / "environment/exam/challenge.json")["budget_s"], 3600)

    def test_quarantine_and_string_ids(self):
        core = (builder.HERE.parent / "core30/boards_core30.txt").read_text().split()
        ids = core + [f"demo{i}" for i in range(97)]
        self.assertEqual(builder.select("core30", ids), core)
        self.assertEqual(builder.select("wave1", ids)[0], "70")
        self.assertTrue({"05", "03", "H38"} <= set(core))
        with self.assertRaises(ValueError):
            builder.select("full127", [*ids[:-1], "59"])
        with self.assertRaises(ValueError):
            builder.select("wave1", ids, "59")

    def test_zip_and_member_hashes(self):
        archive = self.root / "bad.zip"
        with ZipFile(archive, "w") as z:
            z.writestr(builder.PREFIX + "cases.csv", "id\n" + "\n".join(map(str, range(100, 227))))
            z.writestr(builder.PREFIX + "SHA256SUMS", "bad  catalog/100/exam/input.kicad_pcb")
            z.writestr(builder.PREFIX + "catalog/100/exam/input.kicad_pcb", b"changed")
        with self.assertRaisesRegex(ValueError, "ZIP SHA-256"):
            builder.build(self.root, "full127", archive)
        with patch.object(builder.frozen, "EXAMS", builder.c.sha(archive)):
            with self.assertRaisesRegex(ValueError, "member SHA-256"):
                builder.build(self.root, "full127", archive)


if __name__ == "__main__":
    unittest.main()
