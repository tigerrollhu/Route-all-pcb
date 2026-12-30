"""Offline API fixtures and a local, isolated Python stdin/stdout bridge."""

import io
import json
import os
import subprocess
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import providers


MESSAGES = [
    {"role": "system", "content": "Only return a text action."},
    {"role": "user", "content": "检查连通性"},
]
SECRET = "test-only-never-a-real-key"


def api_config():
    return {
        "id": "api_1", "model": "test-model-v1", "channel": "api", "reasoning": "medium",
        "connection": {"type": "chat_completions", "url": "https://api.example.invalid/v1/chat/completions",
                       "api_key_env": "CORE30_TEST_KEY"},
    }


def bridge_config(program):
    return {
        "id": "bridge", "model": "test-model-v1", "channel": "subscription", "reasoning": "default",
        "connection": {"type": "command", "argv": [sys.executable, "-I", "-B", "-c", program]},
    }


class ProviderTests(unittest.TestCase):
    def test_bridge_refuses_plaintext_key_flags(self):
        for arg in ('--api-key=example', '--token', 'Authorization: Bearer dummy'):
            config = bridge_config("pass")
            config["connection"]["argv"].append(arg)
            with self.assertRaises(providers.ProviderError):
                providers.validate_config(config)

    def setUp(self):
        env = patch.dict(os.environ, {"CORE30_TEST_KEY": SECRET})
        env.start()
        self.addCleanup(env.stop)
        opener = patch("urllib.request.build_opener")
        self.open = opener.start().return_value.open
        self.addCleanup(opener.stop)

    def test_config_and_readiness_are_separate(self):
        del os.environ["CORE30_TEST_KEY"]
        cfg = api_config()
        providers.validate_config(cfg)
        with self.assertRaises(providers.ProviderError):
            providers.validate_config(cfg, require_ready=True)
        for name in ("../test", "CON", "file.", "a/b", "bad name"):
            with self.subTest(name=name), self.assertRaises(providers.ProviderError):
                providers.validate_config(dict(cfg, id=name))
        for url in ("http://outside.invalid/chat", "https://user:key@outside.invalid/",
                    "https://api.invalid/?key=secret", "https://api.invalid:bad"):
            cfg["connection"]["url"] = url
            with self.subTest(url=url), self.assertRaises(providers.ProviderError):
                providers.validate_config(cfg)
        self.open.assert_not_called()

    def test_api_payload_and_accounting(self):
        response = {
            "model": "test-model-v1", "choices": [{"message": {"content": "答复"}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 33,
                      "prompt_tokens_details": {"cached_tokens": 45},
                      "completion_tokens_details": {"reasoning_tokens": 11}},
        }
        self.open.return_value = io.BytesIO(json.dumps(response).encode())
        reply = providers.make_provider(api_config()).ask(MESSAGES, 1.5)
        request = self.open.call_args.args[0]
        self.assertEqual(self.open.call_args.kwargs["timeout"], 1.5)
        self.assertEqual(request.get_header("Authorization"), "Bearer " + SECRET)
        self.assertEqual(json.loads(request.data), {"messages": MESSAGES, "stream": False,
                         "model": "test-model-v1", "reasoning_effort": "medium"})
        self.assertEqual(reply, {"model": "test-model-v1", "text": "答复",
                                 "usage": {"input_tokens": 120, "output_tokens": 33,
                                           "cached_input_tokens": 45, "reasoning_tokens": 11}})

    def test_default_reasoning_and_missing_counts(self):
        self.open.return_value = io.BytesIO(
            b'{"model":"test-model-v1","choices":[{"message":{"content":"ok"}}]}'
        )
        reply = providers.make_provider(dict(api_config(), reasoning="default")).ask(MESSAGES, 3)
        self.assertNotIn("reasoning_effort", json.loads(self.open.call_args.args[0].data))
        self.assertEqual(list(reply["usage"].values()), [None] * 4)

    def test_reject_bad_replies_without_retry_or_body_disclosure(self):
        provider = providers.make_provider(api_config())
        for raw in (SECRET, '{"model":"fallback","choices":[{"message":{"content":"x"}}]}',
                    '{"model":"test-model-v1","choices":[{"message":{"tool_calls":[1]}}]}',
                    '{"model":"test-model-v1","choices":[{"message":{"content":"x"}}],'
                    '"usage":{"prompt_tokens":-4}}'):
            self.open.reset_mock()
            self.open.return_value = io.BytesIO(raw.encode())
            with self.assertRaises(providers.ProviderError) as caught:
                provider.ask(MESSAGES, 1)
            self.assertNotIn(SECRET, str(caught.exception))
            self.open.assert_called_once()

    def test_transport_failure_is_sanitized(self):
        self.open.side_effect = urllib.error.HTTPError("https://example.invalid", 429, SECRET, {}, None)
        with self.assertRaisesRegex(providers.ProviderError, "HTTP 429") as caught:
            providers.make_provider(api_config()).ask(MESSAGES, 2)
        self.assertNotIn(SECRET, str(caught.exception))
        self.open.assert_called_once()
        # Overload may be tried again, a refusal may not.
        self.assertIsInstance(caught.exception, providers.Unavailable)
        for code, named, again, wait in ((429, "17", True, 17), (503, "Wed, 21 Oct 2026 07:28:00 GMT", True, 0), (401, "5", False, None)):
            self.open.side_effect = urllib.error.HTTPError("https://example.invalid", code, SECRET, {"Retry-After": named}, None)
            with self.subTest(code=code), self.assertRaises(providers.ProviderError) as caught:
                providers.make_provider(api_config()).ask(MESSAGES, 2)
            self.assertEqual(isinstance(caught.exception, providers.Unavailable), again)
            if again:
                self.assertEqual(caught.exception.wait_s, wait)
        self.open.side_effect = ConnectionResetError()
        with self.assertRaises(providers.Unavailable):
            providers.make_provider(api_config()).ask(MESSAGES, 2)
        with self.assertRaisesRegex(providers.ProviderError, "redirect"):
            providers._NoRedirect().redirect_request(None, None, 307, None, {}, "https://example.invalid")

    def test_bridge_receives_only_selected_fields_and_environment(self):
        cfg = bridge_config("""
import json, os, sys
request = json.load(sys.stdin.buffer)
assert set(request) == {"model", "reasoning", "messages", "timeout_s"}
assert request["reasoning"] == "default" and request["timeout_s"] == 10
assert "CORE30_TEST_KEY" not in os.environ
assert os.environ["CORE30_TEST_ALLOWED"] == "allowed"
print(json.dumps({"model": request["model"], "text": request["messages"][-1]["content"],
                  "usage": {"output_tokens": 8}}))
""")
        cfg["connection"]["env_names"] = ["CORE30_TEST_ALLOWED"]
        with patch.dict(os.environ, {"CORE30_TEST_ALLOWED": "allowed"}):
            result = providers.make_provider(cfg).ask(MESSAGES, 10)
        self.assertEqual(result["text"], "检查连通性")
        self.assertEqual(result["usage"]["output_tokens"], 8)
        self.assertIsNone(result["usage"]["input_tokens"])
        self.open.assert_not_called()

    def test_bridge_timeout_model_and_input_guards(self):
        provider = providers.make_provider(bridge_config("pass"))
        with patch("subprocess.run") as run:
            with self.assertRaises(providers.ProviderError):
                provider.ask([{"role": "user", "content": "x", "path": "private"}], 1)
            with self.assertRaises(providers.ProviderError):
                provider.ask(MESSAGES, 0)
            run.assert_not_called()
            run.side_effect = subprocess.TimeoutExpired("test", 2)
            with self.assertRaisesRegex(providers.ProviderError, "timed out"):
                provider.ask(MESSAGES, 2)
            run.assert_called_once()
            run.side_effect = None
            run.return_value = subprocess.CompletedProcess([], 0, b'{"text":"x","model":"changed"}')
            with self.assertRaisesRegex(providers.ProviderError, "fallback"):
                provider.ask(MESSAGES, 2)

    def test_supplied_fake_bridge(self):
        cfg = bridge_config("")
        cfg["model"] = "core30-offline-demo"
        cfg["connection"]["argv"][-2:] = [str(Path(__file__).resolve().with_name("fake_bridge.py"))]
        provider = providers.make_provider(cfg)
        reply = provider.ask(MESSAGES, 10)
        self.assertEqual(reply["model"], "core30-offline-demo")
        self.assertEqual(json.loads(reply["text"])["purpose"], "offline transport probe")
        with self.assertRaisesRegex(providers.ProviderError, "exit 3"):
            provider.ask(MESSAGES + [{"role": "assistant", "content": reply["text"]}], 10)
        self.open.assert_not_called()


if __name__ == "__main__":
    unittest.main()
