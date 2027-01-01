"""No subscriptions, credentials, internet or Docker needed."""
import base64
import copy
import hashlib
import http.client
import json
from pathlib import Path
import struct
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from unittest.mock import patch
from zipfile import ZipFile
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_tasks as builder
from gateway import server as gw
from reconcile import calls, check_calls

CONFIG = dict(mode="openai-codex", model="test-model", effort="medium", snapshots=["test-snapshot"],
              context=40960, max_output=16384, compaction=gw.COMPACTION,
              aliases=["test-alias"])
BODY = dict(model="test-model", input=[dict(role="developer", content="test system"),
                                      dict(role="user", content=[dict(type="input_text", text="test")])],
            stream=True, store=False, max_output_tokens=16384, reasoning=dict(effort="medium", summary="auto"),
            include=["reasoning.encrypted_content"], prompt_cache_key="local-key",
            tools=[dict(type="function", name=name, parameters={}) for name in gw.TOOLS])
SYSTEM = """You are a context summarization assistant. Your task is to read a conversation between a user and an AI assistant, then produce a structured summary following the exact format specified.

Do NOT continue the conversation. Do NOT respond to any questions in the conversation. ONLY output the structured summary."""
PREFIX = """# Conversation
[User]: Test.

# Instructions
The messages above are earlier context from an ongoing conversation. Later messages are stored separately and do not need to be reconstructed.

Create a concise checkpoint of the user's request and the progress shown above. This checkpoint will be placed before the later messages so the conversation can continue with the necessary context.

## Original Request
[What did the user ask for?]

## Progress So Far
- [Key decisions and work completed in these messages]

## Context Needed to Continue
- [Information from these messages needed to understand the later work]

Only summarize information explicitly present above. Do not infer or recreate later messages."""
SUMMARY = dict(model="test-model", stream=True, store=False, max_output_tokens=8192,
               reasoning=BODY["reasoning"], include=BODY["include"],
               input=[dict(role="developer", content=SYSTEM),
                      dict(role="user", content=[dict(type="input_text", text=PREFIX)])])


def setUpModule():
    builder.RUNS.mkdir(exist_ok=True)


class MockResponse:
    status_code = 200
    tokens = 5

    def iter_bytes(self):
        yield b'{"error":{"code":"context_length_exceeded","message":"secret-fixture-value"}}'

    def iter_lines(self):
        yield "data: " + json.dumps(dict(type="response.completed", response=dict(
            model=self.model, usage=dict(input_tokens=self.tokens, output_tokens=2, input_tokens_details={"cached_tokens": 3}))))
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
        self.enterContext(patch.object(gw, "AGENT_SHA", hashlib.sha256(b"test system").hexdigest()))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=builder.RUNS)))
        self.fake = Fake()
        self.gateway = gw.Gateway(CONFIG.copy(), self.folder / "audit", self.fake)
        self.gateway.deadline = time.perf_counter_ns() + 30 * 10**9
        self.server = self.enterContext(gw.listen(self.gateway, ("127.0.0.1", 0)))
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def send(self, body=BODY, token=None, path="/v1/responses"):
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
        conn.request("POST", path, json.dumps(body), {"Authorization": "Bearer " + (token or self.gateway.token)})
        response = conn.getresponse()
        data = response.read()
        self.response = data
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
        for ref in ({"image_url": "https://example.invalid"}, {"image_url": "http://example.invalid"},
                    {"file_id": "file-test"}, {"file_url": "https://example.invalid"}):
            self.assertEqual(self.send(dict(BODY, input=[{"role": "user", "content": [ref]}])), 400)
            self.assertEqual(self.audit()[-1]["blocked_reason"], "remote")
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
        self.assertEqual(row["kind"], "turn")
        self.assertFalse(row["context_exceeded"])
        self.assertEqual(self.fake.forwarded["prompt_cache_key"], self.fake.session)

    def test_native_context(self):
        self.assertEqual(gw.validate_context(40960), 40960)
        for value in (0, -1, 32768, True, 40959):
            with self.assertRaises(ValueError):
                gw.validate_context(value)
        large = copy.deepcopy(BODY)
        large["input"][1]["content"][0]["text"] = "x" * (17 * CONFIG["context"])
        self.assertEqual(self.send(large), 400)
        self.assertIsNone(self.fake.forwarded)
        self.assertEqual(self.audit()[0]["blocked_reason"], "context_preflight")
        with patch.object(MockResponse, "tokens", CONFIG["context"]):
            self.assertEqual(self.send(), 200)
        for body in (BODY, SUMMARY):
            with patch.object(MockResponse, "tokens", CONFIG["context"] + 1):
                self.assertEqual(self.send(body), 400)
            row = self.audit()[-1]
            self.assertEqual(row["usage"]["input"], CONFIG["context"] + 1)
            self.assertTrue(row["context_exceeded"])
            self.assertEqual(row["upstream_status"], 200)
        with patch.object(MockResponse, "tokens", None):
            self.assertEqual(self.send(), 502)
        self.assertEqual(self.audit()[-1]["blocked_reason"], "missing_usage")

    def test_redacted_overflow(self):
        with patch.object(MockResponse, "status_code", 400):
            self.assertEqual(self.send(), 400)
        self.assertIn(b"context_length_exceeded", self.response)
        row, = self.audit()
        self.assertEqual(row["blocked_reason"], "upstream_context_overflow")
        self.assertFalse(row["context_exceeded"])
        self.assertIsNone(row["usage"]["input"])
        with patch.object(MockResponse, "status_code", 400), patch.object(
                MockResponse, "iter_bytes", return_value=[b"secret-fixture-value"]):
            self.assertEqual(self.send(), 400)
        self.assertEqual(self.audit()[-1]["blocked_reason"], "upstream")
        self.assertNotIn(b"context_length_exceeded", self.response)

    def test_only_frozen_compaction(self):
        for disabled in (False, dict(gw.COMPACTION, enabled=False)):
            self.gateway.config["compaction"] = disabled
            self.assertEqual(self.send(SUMMARY), 400)
        self.gateway.config["compaction"] = gw.COMPACTION
        for bad in (dict(BODY, tools=[]), dict(SUMMARY, model="other"), dict(SUMMARY, store=True),
                    dict(SUMMARY, tools=None), dict(SUMMARY, tools=BODY["tools"]),
                    dict(SUMMARY, tools=[dict(type="function", name="foreign")]),
                    dict(SUMMARY, tools=[dict(type="web_search")]), dict(SUMMARY, prompt_cache_key="spoof"),
                    dict(SUMMARY, max_output_tokens=8193), dict(SUMMARY, reasoning={"effort": "high"}),
                    dict(SUMMARY, reasoning={}), dict(SUMMARY, arbitrary_field={"connector_id": "x"}),
                    dict(SUMMARY, previous_response_id="x"), dict(SUMMARY, remote={"url": "x"}),
                    dict(SUMMARY, input=SUMMARY["input"] + [dict(type="input_file", file_id="x")]),
                    dict(SUMMARY, input=[SUMMARY["input"][0], BODY["input"][1]]),
                    dict(BODY, input=SUMMARY["input"]), dict(BODY, reasoning={}),
                    dict(BODY, input=BODY["input"] + [dict(type="function_call", name="web_search")]),
                    dict(BODY, input=BODY["input"] + [BODY["input"][0]])):
            self.assertEqual(self.send(bad), 400)
        self.assertIsNone(self.fake.forwarded)
        for body in (SUMMARY, dict(SUMMARY, tools=[])):
            self.assertEqual(self.send(body), 200)
            row = self.audit()[-1]
            self.assertEqual((row["kind"], row["tools"], row["system_sha256"]), ("compaction", [], gw.SUMMARY_SHA))
            self.assertFalse(self.fake.forwarded["store"])
            self.assertFalse({"tools", "tool_choice", "prompt_cache_key"} & self.fake.forwarded.keys())
        self.fake.model = "foreign"
        self.assertEqual(self.send(SUMMARY), 502)

    def test_redaction(self):
        for key in ("access_token", "refresh_token", "account_id", "id_token", "apiKey"):
            cleaned = gw.redact(json.dumps({key: "private-fixture"}))
            self.assertNotIn("private-fixture", cleaned)
            self.assertEqual(json.loads(cleaned)[key], "[REDACTED]")
        self.assertNotIn("private-fixture", gw.redact("Bearer private-fixture"))
        self.assertNotIn(self.gateway.token, gw.redact(self.gateway.token, [self.gateway.token]))

    def test_standard_modes(self):
        for mode in gw.ROUTES:
            for summary in (False, True):
                cfg = dict(CONFIG, mode=mode)
                system, text, cap = (SYSTEM, PREFIX, 8192) if summary else ("test system", "test", 16384)
                raw = copy.deepcopy(SUMMARY if summary else BODY)
                messages = [dict(role="user", content=[dict(type="text", text=text)])]
                if mode == "openai-completions":
                    raw = dict(model=cfg["model"], stream=True, store=False, stream_options={"include_usage": True},
                               max_completion_tokens=cap, reasoning_effort="medium",
                               messages=[dict(role="developer", content=system), *messages])
                    if not summary:
                        raw["tools"] = [dict(type="function", function={"name": n}) for n in gw.TOOLS]
                elif mode == "anthropic-messages":
                    raw = dict(model=cfg["model"], stream=True, max_tokens=16384, messages=messages,
                               system=[dict(type="text", text=system)],
                               thinking=dict(type="enabled", budget_tokens=8192, display="summarized"))
                    if not summary:
                        raw["system"][0]["cache_control"] = {"type": "ephemeral"}
                        raw["tools"] = [dict(name=n, input_schema={}) for n in gw.TOOLS]
                elif mode == "google-generative-ai":
                    cfg["model"] = "gemini-2.5-pro"
                    raw = dict(systemInstruction=dict(role="user", parts=[dict(text=system)]),
                               contents=[dict(role="user", parts=[dict(text=text)])],
                               generationConfig=dict(maxOutputTokens=cap, thinkingConfig=dict(
                                   includeThoughts=True, thinkingBudget=8192)))
                    if not summary:
                        raw["tools"] = [dict(functionDeclarations=[{"name": n} for n in gw.TOOLS])]
                body, names, _, kind = gw.prepare(raw, cfg, "session")
                self.assertEqual(names, [] if summary else list(gw.TOOLS))
                self.assertEqual(kind, "compaction" if summary else "turn")
                self.assertNotIn("headers", body)
                if mode == "openai-responses":
                    self.assertEqual(body["max_output_tokens"], cap)
                with self.assertRaises(ValueError):
                    gw.prepare(raw, dict(cfg, effort="high"), "session")
                raw.setdefault("tools", []).append({"type": "web_search"})
                with self.assertRaises(ValueError):
                    gw.prepare(raw, cfg, "session")

    def test_check_calls_scans_binary_images(self):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        def png(comment):
            return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
                    + chunk(b"tEXt", b"Comment\0" + comment) + chunk(b"IDAT", zlib.compress(b"\0\0"))
                    + chunk(b"IEND", b""))

        root = self.folder
        control, trial = root / "control/70", root / "trials/pcb-70"
        agent = trial / "agent"
        for folder in (control, agent / "pi/sessions", agent / "images", root / "tasks/70"):
            folder.mkdir(parents=True)
        self.enterContext(patch.object(builder.c, "DB", root))
        (root / "organizer.key").write_bytes(bytes(32))
        self.gateway.audit = control / "gateway_audit.jsonl"
        self.assertEqual(self.send(), 200)
        runtime = dict(audit_sha=builder.c.sha(self.gateway.audit), revoked=True)
        (control / "runtime.json").write_text(json.dumps(builder.c.seal("runtime", runtime)))
        (agent / "prompt.md").write_text("test")
        (root / "tasks/70/instruction.md").write_text("test")
        image = agent / "images/pi_image_1.png"
        image.write_bytes(png(b"board view"))
        usage = dict(input=2, output=2, cacheRead=3, cacheWrite=0, totalTokens=7)
        messages = [dict(role="system", content="test system", sections={}, toolsAdded=BODY["tools"]),
                    BODY["input"][1],
                    dict(role="assistant", model="test-model", provider="harbor-endpoint", thinkingLevel="medium",
                         content=[dict(type="toolCall", name="read")], usage=usage),
                    dict(role="toolResult", toolName="read", content=[dict(type="image", mimeType="image/png",
                         data=base64.b64encode(image.read_bytes()).decode())])]
        session = [dict(type="model_change", modelId="test-model"), dict(type="thinking_level_change", thinkingLevel="medium")]
        session.extend(dict(type="message", id=str(i), message=m) for i, m in enumerate(messages))
        (agent / "pi/sessions/session.jsonl").write_text("\n".join(map(json.dumps, session)))
        (agent / "pi.txt").write_text("\n".join(json.dumps(dict(type="message_end", message=m)) for m in messages))
        part = dict(type="image", source=dict(media_type="image/png", path="images/pi_image_1.png"))
        step = dict(source="agent", model_name="harbor-endpoint/test-model", llm_call_count=1,
                    extra=dict(pi_event_id="2"), tool_calls=[dict(function_name="read")],
                    observation=dict(results=[dict(content=[part])]),
                    metrics=dict(prompt_tokens=5, completion_tokens=2, cached_tokens=3,
                                 extra=dict(cache_write_tokens=0, reasoning_tokens=0, pi_total_tokens=7)))
        trace = dict(schema_version="ATIF-v1.7", agent=dict(version="1.3.0"), steps=[step],
                     final_metrics=dict(total_prompt_tokens=5, total_completion_tokens=2, total_cached_tokens=3))
        (agent / "trajectory.json").write_text(json.dumps(trace))
        result = dict(exception_info=None, verifier_environment_mode="separate", agent_info=dict(version="1.3.0"),
                      agent_result=dict(n_input_tokens=5, n_output_tokens=2, n_cache_tokens=3))
        (trial / "result.json").write_text(json.dumps(result))

        self.assertEqual(check_calls(root, "70", CONFIG, submitted=False)["used"], ["read"])
        for secret in (b"\xffsk-fixture", b"Bearer fixture", b"access_token=fixture"):
            with self.subTest(secret=secret):
                image.write_bytes(png(secret))
                with self.assertRaisesRegex(ValueError, "sensitive log content"):
                    check_calls(root, "70", CONFIG, submitted=False)

    def test_call_reconciliation_and_drift(self):
        for body in (BODY, SUMMARY, BODY):
            self.assertEqual(self.send(body), 200)
        rows = self.audit()
        usage = dict(input=2, output=2, cacheRead=3, cacheWrite=0, reasoning=0, totalTokens=7)
        metrics = dict(prompt_tokens=5, completion_tokens=2, cached_tokens=3,
                       extra=dict(cache_write_tokens=0, reasoning_tokens=0, pi_total_tokens=7))
        steps, session = [], []
        for i, name in enumerate(("bash", None, "submit_pcb")):
            step = dict(source="agent", model_name="harbor-endpoint/test-model", llm_call_count=1,
                        metrics=metrics, extra=dict(pi_event_id=str(i)))
            if name:
                step["tool_calls"] = [dict(function_name=name)]
                message = dict(role="assistant", model="test-model", provider="harbor-endpoint",
                               thinkingLevel="medium", content=[dict(type="toolCall", name=name)], usage=usage)
                session.append(dict(type="message", id=str(i), message=message))
            else:
                result = dict(summary="Checkpoint", firstKeptEntryId="0", tokensBefore=26100, usage=usage, details={})
                session.append(dict(type="compaction", id=str(i), fromHook=False, **result))
                step["message"] = result["summary"]
                step["extra"].update(pi_event_type="compaction", from_hook=False, tokens_before=26100)
            steps.append(step)
        events = [dict(type="compaction_start", reason="threshold"),
                  dict(type="compaction_end", reason="threshold", aborted=False, willRetry=False, result=result)]
        trace = dict(schema_version="ATIF-v1.7", agent=dict(version="1.3.0"), steps=steps)

        def audit(data, entries=session, log=events):
            return calls(data, trace, CONFIG, session=entries, events=log)

        report = audit(rows)
        self.assertEqual((report["requests"], report["compactions"], report["usage"]["input"]), (3, 1, 15))
        for change in (dict(blocked_reason="auth"), dict(requested_model="other"), dict(returned_model="other"),
                       dict(tools=["read"]), dict(seq=7), dict(system_sha256="bad"), dict(kind="other"),
                       dict(context_exceeded=True), dict(usage=dict(rows[1]["usage"], input=None))):
            with self.assertRaises(ValueError):
                audit([rows[0], dict(rows[1], **change), rows[2]])
        for i in range(3):
            data = copy.deepcopy(rows)
            data[i]["usage"]["input"] = CONFIG["context"] + 1
            with self.assertRaisesRegex(ValueError, "context window"):
                audit(data)
        with self.assertRaisesRegex(ValueError, "unexplained"):
            audit(rows, session[::2])
        with self.assertRaises(ValueError):
            audit(rows, log=[])
        with self.assertRaises(ValueError):
            audit(rows * 2)
        with self.assertRaises(ValueError):
            audit([rows[1], rows[0], rows[2]])
        drift = copy.deepcopy(session)
        drift[1]["usage"]["input"] += 1
        with self.assertRaises(ValueError):
            audit(rows, drift)
        steps[0]["metrics"]["prompt_tokens"] = 4
        with self.assertRaises(ValueError):
            audit(rows)


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=builder.RUNS)))

    def test_synthetic(self):
        self.assertEqual(builder.build(self.root, "synthetic"), ["unseen_demo"])
        task = self.root / "unseen_demo"
        prompt = (task / "instruction.md").read_bytes()
        self.assertEqual(prompt, builder.instruction().encode("utf8"))
        self.assertEqual(hashlib.sha256(prompt).hexdigest(),
                         "feeb9c5cdd64494aab8f0c0d2a1579bd1d6670ea3a268d953987032728257b8b")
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
