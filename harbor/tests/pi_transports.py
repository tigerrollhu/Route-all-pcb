"""Exercise the real offline Pi clients against a local capture, with no upstream or auth files."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agents.pcb_pi import FLAGS, models
from build_tasks import AGENT, RUNS, c
from gateway.server import Gateway, ROUTES, TOOLS, listen


class Capture:
    session = "offline"
    credentials = {}

    def __init__(self, mode):
        self.path = ROUTES[mode][0].format(model="test-model")

    def stream(self, body, active):
        # Deliberately stop before generating a response. No upstream request is made.
        class Stop:
            status_code = 403
        yield Stop()


def test(mode):
    cfg = dict(mode=mode, model="test-model", context=128000, max_output=16384, effort="medium")
    with tempfile.TemporaryDirectory(dir="/dev/shm") as ipc, tempfile.TemporaryDirectory(dir=RUNS) as tmp:
        sock = Path(ipc) / "gateway.sock"
        gateway = Gateway(cfg, Path(tmp) / "audit", Capture(mode))
        gateway.deadline = time.perf_counter_ns() + 30 * 10**9
        with listen(gateway, sock) as server:
            threading.Thread(target=server.serve_forever, args=(0.025,), daemon=True).start()
            try:
                script = f"""set -eu
export PI_CODING_AGENT_DIR=/tmp/empty
mkdir /tmp/empty
printf %s "$MODELS" >/tmp/empty/models.json
printf %s '{{"retry":{{"enabled":false}}}}' >/tmp/empty/settings.json
python /opt/pcb-tools/gateway_bridge.py &
printf 'Test.' | timeout 20 pi --print --mode json --model test-model --provider harbor-endpoint --thinking medium {FLAGS}
"""
                subprocess.run(["docker", "run", "--rm", "--network=none", "-v",
                                f"{sock}:/run/pcb-gateway/gateway.sock:ro", "-e", "MODELS", "-e",
                                "PCB_GATEWAY_TOKEN", AGENT, "bash", "-c", script],
                               env=dict(os.environ, MODELS=json.dumps(models(cfg)), PCB_GATEWAY_TOKEN=gateway.token),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=40)
            finally:
                server.shutdown()
        rows = [c.parse(s) for s in gateway.audit.read_text().splitlines()] if gateway.audit.exists() else []
        print(mode, [r["blocked_reason"] for r in rows], flush=True)
        return (len(rows) == 1 and rows[0]["blocked_reason"] == "upstream"
                and sorted(rows[0]["tools"]) == sorted(TOOLS))


if __name__ == "__main__":
    RUNS.mkdir(exist_ok=True)
    raise SystemExit(int(not all([test(mode) for mode in ROUTES])))
