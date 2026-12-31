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


def prepare(raw, config, session):
    mode = config["mode"]
    google = mode == "google-generative-ai"
    model = raw.get("model", config["model"] if google else None)
    if model != config["model"] and model not in config.get("aliases", []):
        raise ValueError("model")
    model = config["model"]
    try:
        names = tool_names(raw.get("tools", []), mode)
    except (AttributeError, TypeError, ValueError, KeyError):
        raise ValueError("tools") from None
    # Only rebuild known inference fields. External files, prior responses, remote
    # media, server tools, MCP, background work and arbitrary connectors are out.
    def check(value):
        if isinstance(value, list):
            for item in value:
                check(item)
        elif isinstance(value, dict):
            if any(k in value for k in ("file_id", "file_data", "file_url", "image_url", "url",
                                        "fileData", "fileUri", "server_url", "mcp_servers",
                                        "previous_response_id", "conversation", "web_search_options")):
                raise ValueError("remote")
            kind = value.get("type")
            if isinstance(kind, str) and kind.startswith(("web_search", "file_search", "mcp_", "computer_",
                                                         "code_interpreter", "item_reference")):
                raise ValueError("remote")
            for item in value.values():
                check(item)
    check(raw)
    effort = config["effort"]
    system = raw.get("instructions") or raw.get("system") or raw.get("systemInstruction")
    if mode in ("openai-codex", "openai-responses"):
        items = list(raw["input"])
        if items and items[0].get("role") in ("developer", "system"):
            system = items.pop(0)["content"]
        if isinstance(system, list):
            system = "\n".join(item["text"] for item in system)
        if not system or raw.get("reasoning", {}).get("effort", effort) != effort:
            raise ValueError("prompt_or_effort")
        body = dict(model=model, stream=True, store=False, instructions=system, input=items,
                    reasoning={"effort": effort, "summary": "auto"}, include=["reasoning.encrypted_content"],
                    tools=raw["tools"], tool_choice="auto", parallel_tool_calls=True, prompt_cache_key=session)
    elif mode == "openai-completions":
        system = raw["messages"][0]["content"]
        body = dict(model=model, stream=True, messages=raw["messages"], tools=raw["tools"],
                    reasoning_effort=effort, stream_options={"include_usage": True})
    elif google:
        body = {k: raw[k] for k in ("contents", "tools", "systemInstruction", "generationConfig") if k in raw}
        thinking = body.get("generationConfig", {}).get("thinkingConfig", {})
        if thinking.get("thinkingLevel", effort).lower() != effort:
            raise ValueError("prompt_or_effort")
    else:
        body = {k: raw[k] for k in ("model", "messages", "tools", "system", "thinking", "max_tokens",
                                     "output_config") if k in raw}
        body["stream"] = True
        if body.get("output_config", {}).get("effort", effort) != effort:
            raise ValueError("prompt_or_effort")
    if not system:
        raise ValueError("prompt")
    data = system if isinstance(system, str) else json.dumps(system, sort_keys=True, ensure_ascii=False)
    return body, names, hashlib.sha256(data.encode()).hexdigest()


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
    if "cache_read_input_tokens" in usage and values["input"] is not None:
        values["input"] += usage["cache_read_input_tokens"] + usage.get("cache_creation_input_tokens", 0)
    if "thoughtsTokenCount" in usage and values["output"] is not None:
        values["output"] += usage["thoughtsTokenCount"]
    row["usage"].update({k: v for k, v in values.items() if type(v) is int and v >= 0})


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
            row = dict(seq=g.seq, started_at=now(), http_status=502, requested_model=None,
                       returned_model=None, usage=dict.fromkeys(FIELDS), blocked_reason=None)
        def deny(code, reason):
            row.update(http_status=code, blocked_reason=reason)
            self.send_response(code)
            self.end_headers()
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
                if raw.get("model", g.config["model"]) in g.requested:
                    row["requested_model"] = raw.get("model", g.config["model"])
                body, names, prompt = prepare(raw, g.config, g.upstream.session)
            except (KeyError, IndexError, AttributeError, ValueError, TypeError, RecursionError) as error:
                reason = str(error)
                return deny(400, reason if reason in ("model", "tools", "remote", "prompt_or_effort") else "body")
            row.update(tools=names, system_sha256=prompt)
            if not g.busy.acquire(False):
                return deny(409, "concurrent")
            try:
                if not g.active():
                    return deny(410, "revoked")
                for response in g.upstream.stream(body, g.active):
                    g.response = response
                    if response.status_code != 200:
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
                        if any(v and v in line for v in (*g.upstream.credentials.values(), g.token)
                               if isinstance(v, str)):
                            return deny(502, "sensitive_response")
                        lines.append(line)
                    if not g.active():
                        return deny(410, "revoked")
                    if not row["returned_model"]:
                        return deny(502, "unknown_model")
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
