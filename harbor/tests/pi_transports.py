"""Exercise the real offline Pi clients against a local capture, with no upstream or auth files."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run_trial
from agents.pcb_pi import FLAGS, models
from build_tasks import AGENT, RUNS, c
from gateway.server import COMPACTION, Gateway, ROUTES, TOOLS, listen
from reconcile import reconcile


class Capture:
    session = "offline"
    credentials = {}

    def __init__(self, mode, model):
        self.path = ROUTES[mode][0].format(model=model)

    def stream(self, body, active):
        # Deliberately stop before generating a response. No upstream request is made.
        class Stop:
            status_code = 403
        yield Stop()


def test(mode):
    model = "gemini-2.5-pro" if mode == "google-generative-ai" else "test-model"
    cfg = dict(mode=mode, model=model, context=40960, max_output=16384, effort="medium", compaction=COMPACTION)
    with tempfile.TemporaryDirectory(dir="/dev/shm") as ipc, tempfile.TemporaryDirectory(dir=RUNS) as tmp:
        sock = Path(ipc) / "gateway.sock"
        gateway = Gateway(cfg, Path(tmp) / "audit", Capture(mode, model))
        gateway.deadline = time.perf_counter_ns() + 30 * 10**9
        with listen(gateway, sock) as server:
            threading.Thread(target=server.serve_forever, args=(0.025,), daemon=True).start()
            try:
                script = f"""set -eu
export PI_CODING_AGENT_DIR=/tmp/empty
mkdir /tmp/empty
printf %s "$MODELS" >/tmp/empty/models.json
printf %s '{{"retry":{{"enabled":false}},"compaction":{json.dumps(COMPACTION)}}}' >/tmp/empty/settings.json
python /opt/pcb-tools/gateway_bridge.py &
printf 'Test.' | timeout 20 pi --print --mode json --model {model} --provider harbor-endpoint --thinking medium {FLAGS}
"""
                subprocess.run(["docker", "run", "--rm", "--pull=never", "--network=none",
                                "--memory=8589934592", "--memory-swap=8589934592", "-v",
                                f"{sock}:/run/pcb-gateway/gateway.sock:ro", "-e", "MODELS", "-e",
                                "PCB_GATEWAY_TOKEN", AGENT, "bash", "-c", script],
                               env=dict(os.environ, MODELS=json.dumps(models(cfg)), PCB_GATEWAY_TOKEN=gateway.token),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=40)
            finally:
                server.shutdown()
        rows = [c.parse(s) for s in gateway.audit.read_text().splitlines()] if gateway.audit.exists() else []
        print(mode, [r["blocked_reason"] for r in rows], flush=True)
        return (len(rows) == 1 and rows[0]["kind"] == "turn" and rows[0]["blocked_reason"] == "upstream"
                and sorted(rows[0]["tools"]) == sorted(TOOLS))


# The synthetic board has eight aligned pairs. Route using only the public board.
ROUTE = """python - <<'PY'
import pcbnew
b = pcbnew.LoadBoard('/exam/input.kicad_pcb')
for net in {p.GetNetname() for p in b.GetPads()}:
    a, z = sorted((p for p in b.GetPads() if p.GetNetname() == net), key=lambda p: p.GetPosition().x)
    t = pcbnew.PCB_TRACK(b)
    t.SetLayer(pcbnew.F_Cu)
    t.SetNet(a.GetNet())
    t.SetWidth(pcbnew.FromMM(0.16))
    t.SetStart(a.GetPosition())
    t.SetEnd(z.GetPosition())
    b.Add(t)
pcbnew.SaveBoard('/work/final.kicad_pcb', b)
PY
"""
DUMP = """python -c 'print(("pad trace 0123456789. " * 2100))'"""


class Stream:
    status_code = 200

    def __init__(self, seq, call, size):
        self.seq, self.call, self.size = seq, call, size

    def iter_lines(self):
        n = self.seq
        def event(kind, **values):
            yield "event: " + kind
            yield "data: " + json.dumps(dict(type=kind, **values))
            yield ""

        result = dict(id=f"resp_{n}", model="test-model", status="in_progress", output=[])
        yield from event("response.created", response=result)
        if self.call:
            name, args = self.call
            item = dict(type="function_call", name=name, call_id=f"call_{n}", id=f"fc_{n}", arguments="")
            yield from event("response.output_item.added", output_index=0, item=item)
            item["arguments"] = json.dumps(args)
            yield from event("response.function_call_arguments.delta", output_index=0, item_id=item["id"],
                             delta=item["arguments"])
        else:
            item = dict(type="message", role="assistant", id=f"msg_{n}", content=[])
            yield from event("response.output_item.added", output_index=0, item=item)
            part = dict(type="output_text", text="", annotations=[])
            yield from event("response.content_part.added", output_index=0, part=part, content_index=0)
            part["text"] = "PCB routed in /work/final.kicad_pcb. Submit the checked candidate."
            yield from event("response.output_text.delta", output_index=0, content_index=0,
                             item_id=item["id"], delta=part["text"])
            item["content"] = [part]
        item["status"] = "completed"
        yield from event("response.output_item.done", output_index=0, item=item)
        result.update(status="completed", output=[item], usage=dict(
            input_tokens=self.size, output_tokens=42, total_tokens=self.size + 42,
            input_tokens_details={"cached_tokens": 8}, output_tokens_details={"reasoning_tokens": 3}))
        yield from event("response.completed", response=result)


class Overflow:
    status_code = 400

    def iter_bytes(self):
        yield b'{"error":{"code":"context_length_exceeded","message":"secret-error-fixture"}}'


class Offline(Capture):
    def __init__(self, recover):
        super().__init__("openai-codex", "test-model")
        self.seq = self.turn = 0
        self.recover = recover

    def stream(self, body, active):
        self.seq += 1
        assert self.seq <= 8 and active() and body["model"] == "test-model" and body["store"] is False
        if "tools" not in body:
            assert "prompt_cache_key" not in body and "tool_choice" not in body
            yield Stream(self.seq, None, 1050)
            return
        self.turn += 1
        if self.turn == 3 and self.recover:
            yield Overflow()
            return
        if self.turn <= (2 if self.recover else 3):
            command = (ROUTE if self.turn == 1 else "test -s /work/final.kicad_pcb\n") + DUMP
            call = ("bash", {"command": command})
        else:
            call = ("submit_pcb", {"path": "/work/final.kicad_pcb"})
        # With 46,200 real characters of tool output, Pi crosses 40,960 - 16,384
        # after turn two. In the overflow case keep it below threshold until HTTP 400.
        size = 1800 if self.turn == 1 else (9200 if self.recover else 15000)
        yield Stream(self.seq, call, size)


def check_rejections(root):
    # Work on a copy. Re-sign its altered audit so the window check itself must fail.
    with tempfile.TemporaryDirectory(dir=RUNS) as tmp, patch.object(c, "DB", Path(tmp) / "copy/private"):
        copy = shutil.copytree(root, Path(tmp) / "copy")
        control = copy / "control/unseen_demo"
        audit, runtime = control / "gateway_audit.jsonl", control / "runtime.json"
        records = [c.parse(s) for s in audit.read_text().splitlines()]
        summary = next(r for r in records if r["kind"] == "compaction")
        summary["usage"]["input"] = 40961  # leave the flag false to test independent recomputation
        audit.write_text("".join(c.jdump(r) + "\n" for r in records))
        signed = c.opened("runtime", c.read(runtime))
        run_trial.publish(runtime, c.seal("runtime", dict(signed, audit_sha=c.sha(audit))), replace=True)

        def rejected(reason):
            try:
                reconcile(copy)
            except ValueError as error:
                assert reason in str(error), str(error)
            else:
                raise AssertionError("accepted inconsistent evidence")

        rejected("context window exceeded")
        for path in (audit, runtime):
            shutil.copyfile(root / path.relative_to(copy), path)
        agent = copy / "trials/pcb-unseen_demo/agent"
        for log, excluded in (("pi/sessions/session.jsonl", {"compaction"}),
                              ("pi.txt", {"compaction_start", "compaction_end"})):
            path = agent / log
            lines = path.read_text().splitlines(keepends=True)
            path.write_text("".join(s for s in lines if not s.startswith("{") or c.parse(s)["type"] not in excluded))
        rejected("unexplained LLM calls")
        print("Over-window usage and orphaned compaction calls rejected", flush=True)


def live(recover=False):
    root = Path(tempfile.mkdtemp(dir=RUNS, prefix="pi-smoke-")) / "trial"
    args = run_trial.parse_args(["--subset", "synthetic", "--model", "test-model",
                                 "--context", "40960", "--run", str(root)])
    with patch.object(run_trial.gateway, "Upstream", return_value=Offline(recover)):
        asyncio.run(run_trial.run(args))
    report, = c.opened("reconciliation", c.read(root / "reconciliation.json"))
    assert report["cp"] == 1 and report["rout"] == 100 and report["compactions"] == (1 if recover else 2)
    assert report["usage"] == (dict(input=21250, output=168, cached=32, reasoning=12) if recover else
                               dict(input=48900, output=252, cached=48, reasoning=18))
    assert report["max_input_tokens"] <= report["context_window"] == 40960
    assert report["overflow_recoveries"] == int(recover)
    rows = [c.parse(s) for s in (root / "control/unseen_demo/gateway_audit.jsonl").read_text().splitlines()]
    assert [r["blocked_reason"] for r in rows if r["blocked_reason"]] == ["upstream_context_overflow"] * recover
    assert [r["kind"] for r in rows].count("compaction") == report["compaction_calls"]
    assert not any("secret-error-fixture" in p.read_text() for p in
                   (root / "trials/pcb-unseen_demo/agent").rglob("*") if p.is_file())
    if not recover:
        check_rejections(root)
    print("Pi live", "overflow" if recover else "threshold", "PASS", flush=True)


if __name__ == "__main__":
    RUNS.mkdir(exist_ok=True)
    if not all([test(mode) for mode in ROUTES]):
        raise SystemExit(1)
    live()
    live(recover=True)
