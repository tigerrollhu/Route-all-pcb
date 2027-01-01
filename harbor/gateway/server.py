"""Organizer-only HTTP inference gateway. Never forward client headers or upstream errors."""
import argparse
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
import secrets
import socketserver
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

for logger in ("httpx", "httpcore"):
    logging.getLogger(logger).setLevel(logging.WARNING)

TOOLS = ("read", "write", "edit", "bash", "submit_pcb")
AUTH = Path("/mnt/c/Users/PC/.codex/auth.json")
ROUTES = {
    "openai-codex": ("/v1/responses", "https://chatgpt.com/backend-api/codex/responses", None),
    "openai-responses": ("/v1/responses", "https://api.openai.com/v1/responses", "OPENAI_API_KEY"),
    "openai-completions": ("/v1/chat/completions", "https://api.openai.com/v1/chat/completions", "OPENAI_API_KEY"),
    "anthropic-messages": ("/v1/messages", "https://api.anthropic.com/v1/messages", "ANTHROPIC_API_KEY"),
    "google-generative-ai": ("/v1beta/models/{model}:streamGenerateContent?alt=sse",
                             "https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse",
                             "GEMINI_API_KEY"),
}
MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}")
FIELDS = ("input", "output", "cached", "reasoning")
COMPACTION = dict(enabled=True, reserveTokens=16384, keepRecentTokens=20000)
# Pi 1.3.0 in the pinned /work image, FLAGS, and the built-in summary system prompt.
AGENT_SHA = "4c1df60a72b06e65fbd5ffbf891918c186bd9af22cb192e7d589af666340c5cf"
SUMMARY_SHA = "c464889dcfa60441e642f291445b49523f263e6fb2725d0c25075543a2ec3f8f"


def validate_context(value):
    # Round reserve + retained history + Pi's 4096 safety margin up to 40 Ki tokens.
    if type(value) is not int or value < 40960:
        raise ValueError("declare the native context window (at least 40960 tokens)")
    return value


def now():
    return datetime.now(timezone.utc).isoformat()


def redact(text, values=()):
    for value in values:
        if value:
            text = text.replace(value, "[REDACTED]")
    text = re.sub(r"(?i)\b(?:bearer\s+|sk-|eyJ[\w-]+\.)[\w./+=-]+", "[REDACTED]", text)
    return re.sub(r'(?i)((?:access_token|refresh_token|id_token|account_id|api[_-]?key|PCB_\w+_TOKEN)'
                  r'["\s]*[:=]\s*"?)(?!\[REDACTED\])[^"\\\s,}]+', r'\1[REDACTED]', text)


class Upstream:
    """Keep authentication in host memory. No redirects, ambient cookies or client URLs."""
    def __init__(self, mode, model, auth=AUTH):
        self.mode = mode
        self.model = model
        if not MODEL.fullmatch(model):
            raise ValueError("invalid model ID")
        path, url, key = ROUTES[mode]
        self.path = path.format(model=model)
        self.url = url.format(model=model)
        self.credentials = (json.loads(auth.read_bytes())["tokens"] if key is None
                            else {"access_token": os.environ[key]})
        self.session = secrets.token_hex(16)

    def headers(self):
        key = self.credentials["access_token"]
        headers = {"Accept": "text/event-stream"}
        if self.mode == "anthropic-messages":
            headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        elif self.mode == "google-generative-ai":
            headers["x-goog-api-key"] = key
        else:
            headers["Authorization"] = "Bearer " + key
        if self.mode == "openai-codex":
            headers.update({"ChatGPT-Account-Id": self.credentials["account_id"],
                            "OpenAI-Beta": "responses=experimental", "originator": "pi",
                            "session_id": self.session})
        return headers

    def refresh(self, client):
        response = client.post("https://auth.openai.com/oauth/token", json={
            "grant_type": "refresh_token", "client_id": "app_EMoamEEZ73f0CkXaXp7hrann",
            "refresh_token": self.credentials["refresh_token"]})
        response.raise_for_status()
        result = response.json()
        self.credentials["access_token"] = result["access_token"]
        if result.get("refresh_token"):
            self.credentials["refresh_token"] = result["refresh_token"]

    def stream(self, body, active):
        import httpx

        with httpx.Client(timeout=180, follow_redirects=False) as client:
            for attempt in range(2):
                if not active():
                    return
                with client.stream("POST", self.url, headers=self.headers(), json=body) as response:
                    if response.status_code != 401 or attempt or self.mode != "openai-codex":
                        yield response
                        return
                if active():
                    self.refresh(client)


def tool_names(tools, mode):
    names = []
    for tool in tools:
        if mode == "anthropic-messages":
            if tool.get("type", "custom") != "custom" or "input_schema" not in tool:
                raise ValueError
            names.append(tool["name"])
        elif mode == "google-generative-ai":
            if set(tool) != {"functionDeclarations"}:
                raise ValueError
            names.extend(f["name"] for f in tool["functionDeclarations"])
        else:
            if tool.get("type") != "function":
                raise ValueError
            names.append((tool["function"] if mode == "openai-completions" else tool)["name"])
    if sorted(names) != sorted(TOOLS):
        raise ValueError
    return names


def check(value):
    """Reject remote references even in fields we would otherwise discard."""
    if isinstance(value, list):
        for item in value:
            check(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            field = key.lower().replace("_", "")
            if field in {"url", "uri", "file", "fileid", "filedata", "fileurl", "fileuri", "imageurl",
                         "serverurl", "previousresponseid", "conversation", "vectorstoreids", "attachments",
                         "cachedcontent", "codeexecution", "urlcontext", "googlesearch", "googlesearchretrieval"
                         } or field.startswith(("mcp", "websearch", "webfetch", "filesearch", "connector", "remote")):
                raise ValueError("remote")
            if key == "type" and isinstance(item, str) and item.startswith(
                    ("web_search", "web_fetch", "file_search", "mcp", "computer_", "code_interpreter", "item_reference",
                     "input_file", "connector", "server_tool", "url_context", "google_search")):
                raise ValueError("remote")
            if key == "type" and item in ("function_call", "tool_use") and value.get("name") not in TOOLS:
                raise ValueError("tools")
            check(item)


def summary_cap(system, text, config):
    # Hash just the invariant instructions, never the variable conversation/previous summary.
    # These are Pi 1.3.0's split-turn, history and history-update prompts respectively.
    if text.startswith("# Conversation\n"):
        _, sep, instructions = text.rpartition("\n\n# Instructions\n")
        expected = "7b0a15be5e0fdcce338ce7c1ef1fdd386faed258cc25d03915a05b05e7a6a183"
        fraction = 0.5
    elif text.startswith("<conversation>\n"):
        _, sep, instructions = text.rpartition("\n</conversation>\n\n")
        expected = "9b00aa68df1a64279bc36e9093367f638701d48ec82e3d08436f65092a515f9b"
        if instructions.startswith("<previous-summary>\n"):
            _, sep, instructions = instructions.rpartition("\n</previous-summary>\n\n")
            expected = "240c52982209146eae47d73c7172f6ba1dab60f44520bcb6a6ec1a883fef2ec7"
        fraction = 0.8
    else:
        raise ValueError("compaction")
    if not sep or hashlib.sha256(instructions.encode()).hexdigest() != expected:
        raise ValueError("compaction")
    # simple-options.js clamps standalone summary output using ceil(JS length / 3.5)
    # separately for each message. Anthropic adds a shared thinking allowance first.
    available = max(1, config["context"] - 4096 - sum(
        (len(s.encode("utf-16-le")) + 6) // 7 for s in (system, text)))
    cap = int(config["compaction"]["reserveTokens"] * fraction)
    if config["mode"] == "anthropic-messages":
        cap += 8192 if config["effort"] == "medium" else 16384
    return min(cap, config["max_output"], available)


def google_thinking(model, effort):
    # Pi's custom Google endpoint otherwise falls back to an unlocked dynamic budget (-1).
    if re.search(r"gemini-3(?:\.\d+)?-(?:pro|flash)|gemini-(?:[4-9]|[1-9]\d)|gemma-?4", model.lower()) or (
            model in ("gemini-flash-latest", "gemini-flash-lite-latest")):
        return dict(includeThoughts=True, thinkingLevel=effort.upper())
    if "2.5-pro" in model or "2.5-flash" in model:
        high = 32768 if "2.5-pro" in model else 24576
        return dict(includeThoughts=True, thinkingBudget=8192 if effort == "medium" else high)
    raise ValueError("prompt_or_effort")


def prepare(raw, config, session):
    mode, model, effort = config["mode"], config["model"], config["effort"]
    google = mode == "google-generative-ai"
    responses = mode in ("openai-codex", "openai-responses")
    requested = raw.get("model", model if google else None)
    if requested != model and requested not in config.get("aliases", []):
        raise ValueError("model")
    check(raw)
    tools = raw.get("tools", [])
    summary = tools == []
    if summary:
        if not isinstance(config["compaction"], dict) or config["compaction"].get("enabled") is not True:
            raise ValueError("tools")
        names = []
    else:
        try:
            names = tool_names(tools, mode)
        except (AttributeError, TypeError, ValueError, KeyError):
            raise ValueError("tools") from None

    allowed = {"tools"}
    if not google:
        allowed.update(("model", "stream"))
        if raw.get("stream") is not True:
            raise ValueError("body")
    if responses or mode == "openai-completions":
        key = "input" if responses else "messages"
        limit_key = "max_output_tokens" if responses else "max_completion_tokens"
        allowed.update((key, limit_key, "store"))
        limit = raw[limit_key]
        first, *items = raw[key]
        system = first["content"]
        if first != dict(role="developer", content=system) or raw.get("store") is not False:
            raise ValueError("prompt_or_effort")
        body = dict(model=model, stream=True, store=False)
        if responses:
            allowed.update(("reasoning", "include"))
            if (raw.get("reasoning") != {"effort": effort, "summary": "auto"}
                    or raw.get("include") != ["reasoning.encrypted_content"]):
                raise ValueError("prompt_or_effort")
            body.update(instructions=system, input=items, reasoning=raw["reasoning"], include=raw["include"])
            if not summary:
                allowed.add("prompt_cache_key")
                body.update(tool_choice="auto", parallel_tool_calls=True, prompt_cache_key=session)
            # Like Pi's native Codex transport, omit the unsupported Responses output cap.
            if mode != "openai-codex":
                body[limit_key] = limit
        else:
            allowed.update(("reasoning_effort", "stream_options"))
            if raw.get("reasoning_effort") != effort or raw.get("stream_options") != {"include_usage": True}:
                raise ValueError("prompt_or_effort")
            body.update(messages=raw[key], reasoning_effort=effort, stream_options=raw["stream_options"],
                        max_completion_tokens=limit)
    elif google:
        allowed.update(("contents", "systemInstruction", "generationConfig"))
        items = raw["contents"]
        system = raw["systemInstruction"]["parts"][0]["text"]
        limit = raw["generationConfig"]["maxOutputTokens"]
        if (raw["systemInstruction"] != dict(role="user", parts=[dict(text=system)])
                or raw["generationConfig"] != dict(maxOutputTokens=limit, thinkingConfig=google_thinking(model, effort))):
            raise ValueError("prompt_or_effort")
        body = dict(contents=items, systemInstruction=raw["systemInstruction"], generationConfig=raw["generationConfig"])
    else:
        allowed.update(("system", "messages", "max_tokens", "thinking"))
        items = raw["messages"]
        system = raw["system"][0]["text"]
        limit = raw["max_tokens"]
        block = dict(type="text", text=system)
        if not summary:
            block["cache_control"] = {"type": "ephemeral"}
        budget = min(8192 if effort == "medium" else 16384, max(0, limit - 1024)) or 1024
        if raw["system"] != [block] or raw.get("thinking") != dict(
                type="enabled", budget_tokens=budget, display="summarized"):
            raise ValueError("prompt_or_effort")
        body = dict(model=model, stream=True, messages=items, system=[block], max_tokens=limit,
                    thinking=raw["thinking"])

    if set(raw) - allowed or type(limit) is not int or not 0 < limit <= config["max_output"]:
        raise ValueError("body")
    digest = hashlib.sha256(system.encode()).hexdigest()
    if digest != (SUMMARY_SHA if summary else AGENT_SHA) or any(
            m.get("role") in ("system", "developer") for m in items):
        raise ValueError("prompt_or_effort")
    if summary:
        content = "parts" if google else "content"
        text = items[0][content][0]["text"]
        part = {"text": text}
        if not google:
            part["type"] = "input_text" if responses else "text"
        if items != [{"role": "user", content: [part]}] or limit != summary_cap(system, text, config):
            raise ValueError("compaction")
    else:
        body["tools"] = tools
    # Deliberately loose runaway guard. Count decoded characters, not UTF-8/escaped JSON
    # bytes or opaque reasoning ciphertext. Provider usage is the authoritative check.
    def chars(value):
        if isinstance(value, dict):
            return sum(chars(v) for k, v in value.items() if k != "encrypted_content")
        if isinstance(value, list):
            return sum(map(chars, value))
        return len(value) if isinstance(value, str) else 0

    if chars(body) > 16 * config["context"]:
        raise ValueError("context_preflight")
    return body, names, digest, "compaction" if summary else "turn"


def observe(event, row, allowed):
    data = event.get("response") or event.get("message") or event
    model = data.get("model") or data.get("modelVersion")
    if model:
        if model not in allowed:
            raise ValueError("returned_model")
        row["returned_model"] = model
    usage = data.get("usage") or data.get("usageMetadata") or {}
    if not usage:
        return
    values = {
        "input": usage.get("input_tokens", usage.get("prompt_tokens", usage.get("promptTokenCount"))),
        "output": usage.get("output_tokens", usage.get("completion_tokens", usage.get("candidatesTokenCount"))),
        "cached": (usage.get("input_tokens_details") or usage.get("prompt_tokens_details") or {}).get(
            "cached_tokens", usage.get("cache_read_input_tokens", usage.get("cachedContentTokenCount"))),
        "reasoning": (usage.get("output_tokens_details") or usage.get("completion_tokens_details") or {}).get(
            "reasoning_tokens", (usage.get("output_tokens_details") or {}).get("thinking_tokens",
                                                                                  usage.get("thoughtsTokenCount"))),
    }
    if values["input"] is not None:
        values["input"] += usage.get("cache_read_input_tokens", 0) + usage.get("cache_creation_input_tokens", 0)
    if "thoughtsTokenCount" in usage and values["output"] is not None:
        values["output"] += usage["thoughtsTokenCount"]
    row["usage"].update({k: v for k, v in values.items() if type(v) is int and v >= 0})


def overflow(response):
    # Inspect only a bounded error body in memory. Never forward or log its contents.
    data = bytearray()
    for chunk in response.iter_bytes():
        data.extend(chunk[:65536 - len(data)])
        if len(data) >= 65536:
            break
    return bool(re.search(rb"context[_ ]length[_ ]exceeded|model_context_window_exceeded|"
                          rb"exceeds (?:the )?context window|maximum context length|prompt (?:is )?too long|"
                          rb"input token count.{0,100}exceeds the maximum", data, re.I))


class Gateway:
    def __init__(self, config, audit, upstream=None):
        self.config = config
        self.audit = Path(audit)
        self.upstream = upstream or Upstream(config["mode"], config["model"])
        self.allowed = {config["model"], *config.get("snapshots", [])}
        self.requested = {config["model"], *config.get("aliases", [])}
        if not all(MODEL.fullmatch(name) for name in self.allowed | self.requested):
            raise ValueError("invalid model mapping")
        self.token = secrets.token_urlsafe(32)
        self.deadline = 0
        self.revoked = threading.Event()
        self.lock = threading.Lock()
        self.busy = threading.Lock()
        self.seq = 0
        self.response = None

    def active(self):
        return not self.revoked.is_set() and time.perf_counter_ns() <= self.deadline

    def revoke(self):
        self.revoked.set()
        response = self.response
        if response is not None:
            response.close()

    def log(self, row):
        with self.lock, self.audit.open("a", encoding="utf8") as f:
            f.write(json.dumps(row, allow_nan=False) + "\n")


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def log_message(self, *args):
        pass

    def do_POST(self):
        g = self.server.gateway
        started = time.monotonic()
        with g.lock:
            g.seq += 1
            row = dict(seq=g.seq, started_at=now(), http_status=502, requested_model=None, kind=None,
                       upstream_status=None, context_exceeded=False,
                       returned_model=None, usage=dict.fromkeys(FIELDS), blocked_reason=None)
        def deny(code, reason):
            row.update(http_status=code, blocked_reason=reason)
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if reason == "upstream_context_overflow":
                self.wfile.write(b'{"error":{"message":"prompt is too long","code":"context_length_exceeded"}}')
            else:
                self.wfile.write(b'{"error":{"message":"request denied"}}')

        try:
            auth = self.headers.get_all("Authorization", [])
            if len(auth) != 1 or not hmac.compare_digest(auth[0].encode(), ("Bearer " + g.token).encode()):
                return deny(403, "auth")
            if not g.active():
                return deny(410, "revoked")
            paths = {g.upstream.path}
            if g.config["mode"] == "anthropic-messages":
                paths.add("/v1/messages?beta=true")
            if self.command != "POST" or self.path not in paths:
                return deny(404, "endpoint")
            lengths = self.headers.get_all("Content-Length", [])
            if (len(lengths) != 1 or "Transfer-Encoding" in self.headers or
                    not re.fullmatch("[0-9]{1,8}", lengths[0]) or int(lengths[0]) > 32 * 1024**2):
                return deny(400, "length")
            try:
                raw = json.loads(self.rfile.read(int(lengths[0])))
                row["kind"] = "compaction" if raw.get("tools", []) == [] else "turn"
                if raw.get("model", g.config["model"]) in g.requested:
                    row["requested_model"] = raw.get("model", g.config["model"])
                body, names, prompt, kind = prepare(raw, g.config, g.upstream.session)
            except (KeyError, IndexError, AttributeError, ValueError, TypeError, RecursionError) as error:
                reason = str(error)
                return deny(400, reason if reason in ("model", "tools", "remote", "prompt_or_effort",
                                                      "context_preflight", "compaction") else "body")
            row.update(kind=kind, tools=names, system_sha256=prompt)
            if not g.busy.acquire(False):
                return deny(409, "concurrent")
            try:
                if not g.active():
                    return deny(410, "revoked")
                for response in g.upstream.stream(body, g.active):
                    g.response = response
                    row["upstream_status"] = response.status_code
                    if response.status_code != 200:
                        if response.status_code == 400 and overflow(response):
                            return deny(400, "upstream_context_overflow")
                        return deny(response.status_code, "upstream")
                    # Validate the returned model before releasing any completion.
                    lines = []
                    for line in response.iter_lines():
                        if not g.active():
                            return deny(410, "revoked")
                        if line.startswith("data:") and (item := line[5:].strip()) and item != "[DONE]":
                            event = json.loads(item)
                            if event.get("type") in ("error", "response.failed"):
                                return deny(502, "provider_error")
                            try:
                                observe(event, row, g.allowed)
                            except ValueError:
                                return deny(502, "returned_model")
                            if (count := row["usage"]["input"]) is not None and count > g.config["context"]:
                                return deny(400, "context_exceeded")
                        if any(v and v in line for v in (*g.upstream.credentials.values(), g.token)
                               if isinstance(v, str)):
                            return deny(502, "sensitive_response")
                        lines.append(line)
                    if not g.active():
                        return deny(410, "revoked")
                    if not row["returned_model"]:
                        return deny(502, "unknown_model")
                    if row["usage"]["input"] is None or row["usage"]["output"] is None:
                        return deny(502, "missing_usage")
                    row["http_status"] = 200
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    self.wfile.write(("\n".join(lines) + "\n\n").encode())
            finally:
                g.response = None
                g.busy.release()
        except (ConnectionError, TimeoutError):
            row.update(http_status=502, blocked_reason="transport")
        except Exception:
            try:
                deny(502, "transport_or_response")
            except OSError:
                pass
        finally:
            count = row["usage"]["input"]
            row["context_exceeded"] = count is not None and count > g.config["context"]
            row.update(ended_at=now(), latency_s=round(time.monotonic() - started, 6))
            g.log(row)

    do_GET = do_PUT = do_DELETE = do_PATCH = do_CONNECT = do_HEAD = do_OPTIONS = do_TRACE = do_POST


def listen(gateway, address):
    class Unix(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    if isinstance(address, tuple):
        server = ThreadingHTTPServer(address, Handler)
    else:
        server = Unix(str(address), Handler)
        os.chmod(address, 0o666)
    server.gateway = gateway
    return server


def probe(model):
    upstream = Upstream("openai-codex", model)
    body = dict(model=model, store=False, stream=True, instructions="Answer briefly.",
                input=[{"role": "user", "content": "Reply OK."}], reasoning={"effort": "medium"})
    for response in upstream.stream(body, lambda: True):
        print("HTTP", response.status_code)
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("data:") and line[5:].strip() != "[DONE]":
                event = json.loads(line[5:])
                if event.get("type") == "response.completed":
                    actual = event["response"]["model"]
                    if actual == model or re.fullmatch(re.escape(model) + r"-\d{4}-\d{2}-\d{2}", actual):
                        row = {"usage": dict.fromkeys(FIELDS)}
                        observe(event, row, {actual})
                        print(json.dumps(row))
                        return
    raise RuntimeError


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", required=True)
    args = parser.parse_args()
    try:
        probe(args.probe)
    except Exception as exc:
        raise SystemExit("Probe failed: " + type(exc).__name__) from None
