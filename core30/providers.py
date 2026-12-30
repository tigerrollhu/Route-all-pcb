"""Stateless text transports for one Core30 trial. No tool execution. dialogue.solve decides about repeats."""

import json
import math
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPException


class ProviderError(RuntimeError):
    """Safe to report without including the provider's response body or credentials."""


class Unavailable(ProviderError):
    """The service did not answer this time. The same request may be sent again, after wait_s if the service named a time."""
    def __init__(self, message, wait_s=0.):
        super().__init__(message)
        self.wait_s = wait_s


# Overload, gateway and proxy errors. Refusals such as 400, 401, 403 and 404 are final.
AGAIN = {408, 425, 429, 500, 502, 503, 504, *range(520, 530)}


def _require(condition, message):
    if not condition:
        raise ProviderError(message)


def _matches(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _check_env_name(name, ready):
    _require(_matches(name, r"[A-Za-z_][A-Za-z0-9_]*"), "Invalid credential environment variable name")
    if ready:
        _require(os.environ.get(name), "Required provider environment variable is missing or empty")


def validate_config(config: dict, *, require_ready: bool = False) -> None:
    _require(isinstance(config, dict), "Expected a provider configuration object")
    name = config.get("id")
    _require(
        _matches(name, r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")
        and ".." not in name and not name.endswith(".")
        and not _matches(name.split(".")[0].upper(), r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]"),
        "Invalid provider id",
    )
    _require(_matches(config.get("model"), r"[a-zA-Z0-9][a-zA-Z0-9._/@:+-]*"), "Invalid model id")
    _require(_matches(config.get("reasoning"), r"[a-zA-Z0-9_-]+"), "Invalid reasoning setting")
    conn = config.get("connection")
    _require(isinstance(conn, dict), "Missing provider connection")
    if config.get("channel") == "api":
        _require(conn.get("type") == "chat_completions" and set(conn) == {"type", "url", "api_key_env"},
                 "API connection requires type=chat_completions, url and api_key_env only")
        url = conn["url"]
        _require(isinstance(url, str) and not re.search(r"[\\\s\x00-\x1f]", url), "Invalid endpoint URL")
        try:
            parts = urllib.parse.urlsplit(url)
            port = parts.port
        except ValueError:
            raise ProviderError("Invalid endpoint URL") from None
        _require(
            parts.hostname and parts.username is None and not parts.query and not parts.fragment
            and port != 0 and (parts.scheme == "https" or
                               (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1"))),
            "Use HTTPS (HTTP only for loopback) without URL credentials, query or fragment",
        )
        _check_env_name(conn["api_key_env"], require_ready)
    elif config.get("channel") == "subscription" and conn.get("type") == "codex_app_server":
        _require(set(conn) == {"type", "exe", "sha256"} and isinstance(conn["exe"], str)
                 and os.path.isabs(conn["exe"]) and os.path.basename(conn["exe"]).lower() == "codex.exe"
                 and _matches(conn["sha256"], r"[0-9a-f]{64}"), "Expected a pinned Codex executable")
        if require_ready:
            from codex_transport import pin
            pin(conn)
    elif config.get("channel") == "subscription":
        _require(conn.get("type") == "command" and set(conn) <= {"type", "argv", "env_names"},
                 "Subscription connection requires type=command and argv, optionally env_names")
        args = conn.get("argv")
        _require(isinstance(args, list) and args and
                 all(isinstance(arg, str) and "\x00" not in arg for arg in args)
                 and os.path.isabs(args[0]) and not args[0].lower().endswith((".bat", ".cmd")),
                 "argv must start with the absolute path to an executable")
        # The public plan archives argv verbatim. Only env_names may identify
        # credentials. Reject common accidental attempts to supply literal keys.
        _require(not any(re.search(
            r"(?i)(?:^|\s)(?:--?(?:api[-_]?key|(?:access[-_]?|auth[-_]?)?token|password|secret)(?:[=\s]|$)|authorization\s*:|bearer\s+|sk-[\w-]{12,})",
            arg) for arg in args[1:]), "Keep credentials out of argv. Use env_names.")
        if require_ready:
            _require(os.path.isfile(args[0]) and os.access(args[0], os.X_OK),
                     "Subscription bridge executable is unavailable")
        names = conn.get("env_names", [])
        _require(isinstance(names, list), "env_names must be a list of environment variable names")
        for key in names:
            _check_env_name(key, require_ready)
    else:
        raise ProviderError("Expected provider channel api or subscription")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProviderError("API redirect refused")


def _api(conn, model, reasoning, messages, timeout_s):
    body = {"model": model, "messages": messages, "stream": False}
    if reasoning != "default":
        body["reasoning_effort"] = reasoning
    key = os.environ.get(conn["api_key_env"])
    _require(key and key.isascii() and key.isprintable(), "Missing or invalid API credential")
    request = urllib.request.Request(
        conn["url"], data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout_s) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        named = (exc.headers or {}).get("Retry-After") or ""
        exc.close()
        message = f"API request failed (HTTP {exc.code})"
        if exc.code in AGAIN:
            raise Unavailable(message, float(named) if re.fullmatch(r"\d{1,6}", named.strip()) else 0.) from None
        raise ProviderError(message) from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise ProviderError("API request timed out") from None
        raise Unavailable("API connection failed") from None
    except TimeoutError:
        raise ProviderError("API request timed out") from None
    except ValueError:
        raise ProviderError("API transport failed") from None
    except (OSError, HTTPException):
        raise Unavailable("API transport failed") from None
    return raw


def _command(conn, model, reasoning, messages, timeout_s):
    body = {"model": model, "reasoning": reasoning, "messages": messages, "timeout_s": timeout_s}
    env = {key: os.environ[key] for key in conn.get("env_names", []) if key in os.environ}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    try:
        with tempfile.TemporaryDirectory(prefix="core30-bridge-") as work:
            result = subprocess.run(
                conn["argv"], input=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, shell=False,
                env=env, cwd=work, timeout=timeout_s,
            )
    except subprocess.TimeoutExpired:
        raise ProviderError("Subscription bridge timed out") from None
    except (OSError, ValueError):
        raise ProviderError("Subscription bridge transport failed") from None
    if result.returncode:
        raise Unavailable(f"Subscription bridge failed (exit {result.returncode})")
    return result.stdout


def _decode(raw, model, channel):
    try:
        reply = json.loads(raw.decode("utf-8"))
        _require(isinstance(reply, dict) and "error" not in reply, "Provider returned an error or invalid object")
        _require(reply.get("model") == model, "Missing or mismatched response model, fallback refused")
        usage = reply.get("usage")
        if usage is None:
            usage = {}
        _require(isinstance(usage, dict), "Invalid provider usage")
        if channel == "api":
            message = reply["choices"][0]["message"]
            _require(not message.get("tool_calls") and not message.get("function_call"),
                     "Expected text only, native tool calls are disabled")
            text = message["content"]
            usage = {
                "input_tokens": usage.get("prompt_tokens"),
                "output_tokens": usage.get("completion_tokens"),
                "cached_input_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
                "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
            }
        else:
            text = reply["text"]
    except (ValueError, AttributeError, TypeError, KeyError, IndexError, RecursionError):
        raise ProviderError("Invalid provider JSON or response schema") from None
    if not isinstance(text, str) or not text.strip():
        raise Unavailable("Provider returned no assistant text")
    tokens = {}
    for field in ("input_tokens", "output_tokens", "cached_input_tokens", "reasoning_tokens"):
        count = usage.get(field)
        _require(count is None or (type(count) is int and count >= 0), "Invalid provider token count")
        tokens[field] = count
    return {"model": model, "text": text, "usage": tokens}


class _Provider:
    def __init__(self, config):
        self.model = config["model"]
        self.channel = config["channel"]
        self.reasoning = config["reasoning"]
        self.connection = config["connection"]

    def ask(self, messages: list[dict], timeout_s: float) -> dict:
        _require(isinstance(timeout_s, (int, float)) and math.isfinite(timeout_s) and timeout_s > 0,
                 "Expected a positive, finite request timeout")
        _require(isinstance(messages, list) and messages and all(
            isinstance(item, dict) and set(item) == {"role", "content"}
            and item["role"] in ("system", "user", "assistant") and isinstance(item["content"], str)
            for item in messages), "Expected role/content text messages only")
        send = _api if self.channel == "api" else _command
        raw = send(self.connection, self.model, self.reasoning, messages, timeout_s)
        return _decode(raw, self.model, self.channel)


def make_provider(config: dict) -> _Provider:
    validate_config(config, require_ready=True)
    if config["connection"]["type"] == "codex_app_server":
        from codex_transport import Codex
        return Codex(config)
    return _Provider(config)
